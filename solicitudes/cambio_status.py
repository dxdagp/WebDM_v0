"""STAT_ZRA: bloqueo y desbloqueo de un material en un Centro (pedido de Dave, 30-nov-2026).

El catálogo de materiales tiene un Status por material + Centro: ZB = bloqueado, vacío = desbloqueado.
Esta solicitud pide cambiarlo, en un sentido o en el otro (Dave eligió UNA sola solicitud para los dos):

    Captura:  Material | Centro | Movimiento (Bloquear / Desbloquear) | Motivo
              (Descripción, Status actual y Status nuevo son automáticos)

    TXT para SAP (siempre se llama Status_Mat.txt, sin encabezados, separado por tabuladores):
        1 Material  2 Centro  3 Status nuevo (ZB, o vacío para desbloquear)

Flujo: el mismo que AMPL_ZRA. SOL_MAT → VAL_MAT → DM (o VAL_MAT → DM si la crea un validador).
DM exporta el TXT las veces que quiera, excluye con motivo lo que SAP rechace y al Finalizar
las partidas pasan a TERMINADA y el Status nuevo queda en el catálogo de materiales.

Copia la estructura de ampliacion.py (mismos nombres de funciones), para que quien conozca
un flujo entienda el otro.
"""

from django import forms
from django.db import transaction
from django.utils import timezone

from catalogo_sap import historial
from catalogo_sap.models import MaterialCentro, MaterialSAP
from catalogos.models import Centro

from .folios import siguiente_folio
from .forms import LIMITE
from .models import DetalleCambioStatus, Evento, Flujo, Partida, Solicitud
from .rapido import FormsetCompartido, compartir_catalogos

E = Partida.Estado
M = DetalleCambioStatus.Movimiento
NOMBRE_TXT = "Status_Mat.txt"
# Partidas que todavía están en el flujo: con una de estas no se acepta otra solicitud del mismo Material + Centro.
ABIERTAS = [E.EN_VALIDACION, E.DEVUELTA_SOL, E.EN_DM]

# Campos del renglón, en el orden de la tabla (también el orden del pegado desde Excel).
CAMPOS = ["codigo_sap", "centro", "movimiento", "motivo"]
OBLIGATORIOS_ENVIO = CAMPOS
NOMBRES = {"codigo_sap": "Material", "centro": "Centro", "movimiento": "Movimiento", "motivo": "Motivo"}


def texto_status(status):
    return status or "(vacío)"


# --- Catálogo: material y su status por Centro ----------------------------------------------


def precargar(codigos, c):
    """Trae de una vez los materiales de la tabla y su status en cada Centro (2 consultas en total).

    c["status"] = {(material_id, centro_id): "ZB" o ""}. Si la llave no está, el material no existe en ese Centro.
    SQL:  SELECT material_id, centro_id, status FROM catalogo_sap_materialcentro WHERE material_id IN (…)
    """
    codigos = {x for x in codigos if x}
    materiales = {m.codigo: m for m in MaterialSAP.objects.filter(codigo__in=codigos, es_servicio=False)}
    c["materiales"] = materiales
    c["status"] = {(m, ce): st for m, ce, st in MaterialCentro.objects.filter(material__in=materiales.values())
                   .values_list("material_id", "centro_id", "status")}


def material_de(codigo, c=None):
    """El material (catálogo de MATERIALES, no servicios) con ese código, o None."""
    if not codigo:
        return None
    if c is not None and "materiales" in c:
        return c["materiales"].get(codigo)
    return MaterialSAP.objects.filter(codigo=codigo, es_servicio=False).first()


def status_en(material, centro, c=None):
    """El status del material en ese Centro: "ZB", "" o None si el material no existe ahí."""
    if not (material and centro):
        return None
    if c is not None and "status" in c:
        return c["status"].get((material.pk, centro.pk))
    return MaterialCentro.objects.filter(material=material, centro=centro).values_list("status", flat=True).first()


def otra_abierta(material, centro, excepto_solicitud=None):
    """Folio/partida de otra solicitud STAT_ZRA del mismo Material + Centro que sigue en el flujo, o None.

    SQL:  SELECT … FROM solicitudes_partida p JOIN solicitudes_detallecambiostatus d ON d.partida_id = p.id
          WHERE d.material_id = 7 AND p.centro_id = 2 AND p.estado IN ('EN_VALIDACION','DEVUELTA_SOL','EN_DM')
    """
    if not (material and centro):
        return None
    qs = Partida.objects.filter(solicitud__flujo=Flujo.STAT_ZRA, cambio_status__material=material, centro=centro,
                                estado__in=ABIERTAS).select_related("solicitud")
    if excepto_solicitud is not None:
        qs = qs.exclude(solicitud=excepto_solicitud)
    p = qs.first()
    return f"{p.solicitud.folio}/{p.numero}" if p else None


def error_de_status(material, centro, movimiento, c=None):
    """El mensaje para la celda Movimiento si no se puede pedir, o None si está bien.

    Bloquear pide que hoy esté desbloqueado (vacío); desbloquear, que hoy esté bloqueado (ZB).
    """
    status = status_en(material, centro, c)
    if status is None:
        return f"El material no existe en {centro.codigo}."
    if movimiento and status == DetalleCambioStatus.STATUS_NUEVO[movimiento]:
        return f"El material ya está {'bloqueado' if status else 'desbloqueado'} en {centro.codigo}."
    return None


# --- Formulario: un renglón de la tabla ----------------------------------------------------


class CambioStatusForm(forms.Form):
    numero = forms.IntegerField(min_value=1, required=False, label="Partida")
    codigo_sap = forms.CharField(max_length=6, required=False, label="Material")
    centro = forms.ModelChoiceField(queryset=Centro.objects.none(), required=False, empty_label="", label="Centro")
    movimiento = forms.ChoiceField(choices=[("", "")] + M.choices, required=False, label="Movimiento")
    motivo = forms.CharField(max_length=200, required=False, label="Motivo")

    def __init__(self, *args, centros=None, compartido=None, **kwargs):
        super().__init__(*args, **kwargs)
        # Solo se puede pedir en uno de los Centros autorizados del usuario.
        self.fields["centro"].queryset = centros if centros is not None else Centro.objects.none()
        self.material = None
        self.compartido = compartido
        if compartido is not None:
            compartir_catalogos(self, compartido)

    @property
    def vacio(self):
        datos = getattr(self, "cleaned_data", {})
        return all(datos.get(c) in (None, "") for c in CAMPOS)

    def clean_codigo_sap(self):
        codigo = self.cleaned_data["codigo_sap"].strip()
        if codigo and not (len(codigo) == 6 and codigo.isdigit()):
            raise forms.ValidationError("Debe tener 6 dígitos.")
        return codigo

    def clean_motivo(self):
        return self.cleaned_data["motivo"].strip()

    def clean(self):
        datos = super().clean()
        if not self.vacio and not datos.get("numero"):
            self.add_error("numero", "Falta el número de partida.")
        codigo = datos.get("codigo_sap")
        if codigo:
            self.material = material_de(codigo, self.compartido)
            if self.material is None:
                self.add_error("codigo_sap", "No existe en el catálogo de materiales.")
        return datos

    def faltantes(self):
        return [c for c in OBLIGATORIOS_ENVIO if self.cleaned_data.get(c) in (None, "")]


class BaseCambioStatusFormSet(FormsetCompartido, forms.BaseFormSet):
    default_error_messages = {
        **forms.BaseFormSet.default_error_messages,
        "too_many_forms": "Máximo %(num)d partidas por solicitud. Divide la captura en varias solicitudes.",
    }

    def __init__(self, *args, centros=None, solicitud=None, **kwargs):
        self.centros = centros
        self.solicitud = solicitud  # la propia: sus partidas no cuentan como "otra solicitud abierta"
        super().__init__(*args, **kwargs)

    @property
    def compartido(self):
        """Además de la lista de Centros, precarga los materiales de la tabla y su status por Centro."""
        if not hasattr(self, "_compartido"):
            self._compartido = {}
            if self.is_bound:
                codigos = [v.strip() for k, v in self.data.items() if k.endswith("-codigo_sap")]
            else:
                codigos = [f.get("codigo_sap") for f in (self.initial or [])]
            precargar(codigos, self._compartido)
        return self._compartido

    def get_form_kwargs(self, index):
        return {**super().get_form_kwargs(index), "centros": self.centros}

    @property
    def renglones(self):
        return [f for f in self.forms if f.is_valid() and not f.vacio]

    def clean(self):
        """Entre renglones: no se repite el número de partida ni la combinación Material + Centro."""
        if any(self.errors):
            return
        numeros, combinaciones = set(), {}
        for form in self.renglones:
            d = form.cleaned_data
            if d.get("numero") in numeros:
                form.add_error("numero", "Número de partida repetido.")
            numeros.add(d.get("numero"))
            llave = (d.get("codigo_sap"), d.get("centro"))
            if all(llave):
                if llave in combinaciones:
                    form.add_error("codigo_sap", f"Material y Centro repetidos (partida {combinaciones[llave]}).")
                combinaciones.setdefault(llave, d.get("numero"))

    def validar_para_envio(self):
        """Obligatorios; que el movimiento tenga sentido con el status actual y que no haya otra solicitud abierta."""
        if not self.is_valid():
            return False
        if not self.renglones:
            self._non_form_errors = self.error_class(["Agrega al menos una partida antes de enviar."])
            return False
        ok = True
        for form in self.renglones:
            for campo in form.faltantes():
                form.add_error(campo, "Obligatorio para enviar.")
                ok = False
            d = form.cleaned_data
            centro = d.get("centro")
            if form.material and centro:
                error = error_de_status(form.material, centro, d.get("movimiento"), self.compartido)
                folio = None if error else otra_abierta(form.material, centro, self.solicitud)
                if folio:
                    error = f"Ya hay una solicitud en proceso para este material y Centro: {folio}."
                if error:
                    form.add_error("centro" if "no existe" in error else "movimiento", error)
                    ok = False
        return ok


CambioStatusFormSet = forms.formset_factory(CambioStatusForm, formset=BaseCambioStatusFormSet, extra=0, can_delete=False, **LIMITE)


class CambioStatusCorreccionForm(CambioStatusForm):
    """Corrección de partidas devueltas o en validación: lleva el id de su partida y no se renumera."""

    pid = forms.IntegerField(widget=forms.HiddenInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["numero"].disabled = True


class BaseCambioStatusCorreccionFormSet(BaseCambioStatusFormSet):
    @property
    def renglones(self):
        return [f for f in self.forms if f.is_valid()]


CambioStatusCorreccionFormSet = forms.formset_factory(
    CambioStatusCorreccionForm, formset=BaseCambioStatusCorreccionFormSet, extra=0, can_delete=False, **LIMITE
)


# --- Guardar y enviar ------------------------------------------------------------------------


def fila(partida):
    """Los valores de una partida guardada como renglón de la tabla."""
    d = partida.cambio_status
    return {"numero": partida.numero, "codigo_sap": d.codigo_sap, "centro": partida.centro_id,
            "movimiento": d.movimiento, "motivo": d.motivo}


def filas_iniciales(solicitud):
    return [fila(p) for p in solicitud.partidas.select_related("cambio_status").order_by("numero")]


def _guardar_detalle(partida, form):
    d = form.cleaned_data
    detalle = getattr(partida, "cambio_status", None) or DetalleCambioStatus(partida=partida)
    detalle.codigo_sap = d["codigo_sap"]
    detalle.material = form.material
    detalle.movimiento = d["movimiento"]
    detalle.motivo = d["motivo"]  # no va a SAP: se guarda tal como lo escribió el usuario
    detalle.status_actual = status_en(form.material, d.get("centro"), form.compartido) or ""
    detalle.save()


@transaction.atomic
def guardar_borrador(usuario, formset, solicitud=None):
    """Crea o actualiza el borrador: las partidas quedan igual que la tabla (por número de partida)."""
    if solicitud is None:
        solicitud = Solicitud.objects.create(flujo=Flujo.STAT_ZRA, solicitante=usuario)
        Evento.objects.create(solicitud=solicitud, usuario=usuario, tipo=Evento.Tipo.CREACION)
    existentes = {p.numero: p for p in solicitud.partidas.select_related("cambio_status")}
    for form in formset.renglones:
        numero = form.cleaned_data["numero"]
        partida = existentes.pop(numero, None)
        if partida is None:
            partida = Partida.objects.create(solicitud=solicitud, numero=numero, centro=form.cleaned_data["centro"])
        else:
            partida.centro = form.cleaned_data["centro"]
            partida.save(update_fields=["centro", "actualizada"])
        _guardar_detalle(partida, form)
    for sobrante in existentes.values():
        sobrante.delete()  # un borrador nunca entró al flujo: se vale borrar
    return solicitud


@transaction.atomic
def enviar(usuario, formset, solicitud=None):
    """Primer envío. Se llama solo si validar_para_envio() pasó."""
    solicitud = guardar_borrador(usuario, formset, solicitud)

    from .flujo import roles_de  # quien tiene la casilla "Validar" manda directo a DM

    directo_a_dm = "VAL_MAT" in roles_de(usuario)
    estado_nuevo = E.EN_DM if directo_a_dm else E.EN_VALIDACION
    solicitud.folio = siguiente_folio(Flujo.STAT_ZRA)
    solicitud.estado = Solicitud.Estado.EN_PROCESO
    solicitud.enviada = timezone.now()
    solicitud.save()
    for partida in solicitud.partidas.all():
        partida.estado = estado_nuevo
        partida.save(update_fields=["estado", "actualizada"])
        Evento.objects.create(
            solicitud=solicitud, partida=partida, usuario=usuario, tipo=Evento.Tipo.ENVIO,
            estado_anterior=E.BORRADOR, estado_nuevo=estado_nuevo,
        )
    return solicitud


def faltantes(partida):
    """Lo que le falta a una partida STAT ya guardada para aprobarse o reenviarse (lo usa flujo.aplicar).

    Además de los obligatorios, vuelve a revisar el catálogo: mientras la partida esperaba, alguien
    pudo importar el TXT de SAP con el material ya en el status pedido.
    """
    d = partida.cambio_status
    valores = {"codigo_sap": d.codigo_sap, "centro": partida.centro_id, "movimiento": d.movimiento, "motivo": d.motivo}
    vacios = [NOMBRES[c] for c in CAMPOS if valores[c] in (None, "")]
    if d.material_id is None and d.codigo_sap:
        vacios.append("un material que exista en el catálogo")
    elif d.material_id and partida.centro_id:
        error = error_de_status(d.material, partida.centro, d.movimiento)
        if error:
            vacios.append(f"que tenga sentido con el catálogo ({error[:-1]})")
    return vacios


@transaction.atomic
def guardar_correcciones(usuario, forms_, solicitud):
    """Como ampliacion.guardar_correcciones: un Evento CAMBIO_CAMPO por cada campo que cambió."""
    from .servicios import partidas_editables

    permitidas = {p.pk: p for p in partidas_editables(usuario, solicitud).select_related("cambio_status")
                  .select_for_update(of=("self",))}
    cambios = 0
    for form in forms_:
        partida = permitidas.get(form.cleaned_data["pid"])
        if partida is None:
            raise PermissionError("Una de las partidas ya no está disponible para corregir. Recarga la página.")
        d = partida.cambio_status
        for campo in CAMPOS:
            destino = partida if campo == "centro" else d
            actual, nuevo = getattr(destino, campo), form.cleaned_data.get(campo)
            if actual == nuevo or (actual in (None, "") and nuevo in (None, "")):
                continue
            Evento.objects.create(
                solicitud=solicitud, partida=partida, usuario=usuario, tipo=Evento.Tipo.CAMBIO_CAMPO,
                estado_anterior=partida.estado, estado_nuevo=partida.estado,
                detalle={"campo": NOMBRES[campo], "antes": "" if actual is None else str(actual),
                         "despues": "" if nuevo is None else str(nuevo)},
            )
            setattr(destino, campo, nuevo)
            cambios += 1
        d.material = form.material
        d.status_actual = status_en(form.material, partida.centro, form.compartido) or ""
        partida.save()
        d.save()
    return cambios


# --- Datos Maestros: exportar y finalizar (desde la bandeja, igual que AMPL y MOD) -----------


def renglon_txt(partida):
    """Las 3 columnas del TXT: Material, Centro y el Status nuevo (ZB, o vacío para desbloquear)."""
    d = partida.cambio_status
    return [d.codigo_sap, partida.centro.codigo, d.status_nuevo]


def texto_txt(partidas):
    """Sin encabezados, separado por tabuladores, un renglón por partida. Exportar NO cambia estados."""
    return "".join("\t".join(renglon_txt(p)) + "\r\n" for p in partidas)


def finalizar_partidas(usuario, partidas):
    """Escribe el Status nuevo del material en el Centro de cada partida y la pasa a TERMINADA.

    Las partidas ya vienen bloqueadas (SELECT … FOR UPDATE) por lotes.finalizar.
    SQL por partida:  UPDATE catalogo_sap_materialcentro SET status = 'ZB' WHERE id = 15
    Si el catálogo ya tenía ese status (p. ej. llegó así en una importación), se termina igual
    y no se escribe historial: el catálogo no cambió.
    """
    from .flujo import AccionNoPermitida, _registrar

    for p in partidas:
        d = p.cambio_status
        material = d.material or material_de(d.codigo_sap)
        mc = MaterialCentro.objects.filter(material=material, centro=p.centro).first() if material else None
        if mc is None:
            raise AccionNoPermitida(
                f"Partida {p.solicitud.folio}/{p.numero}: el material {d.codigo_sap} ya no existe en {p.centro.codigo}. Exclúyela.")
        if mc.status != d.status_nuevo:
            antes = mc.status
            mc.status = d.status_nuevo
            mc.save(update_fields=["status"])
            historial.status_webdm(material, usuario, p, antes, d.status_nuevo)
        anterior = p.estado
        p.estado = E.TERMINADA
        p.save(update_fields=["estado", "actualizada"])
        _registrar(p, usuario, Evento.Tipo.TERMINACION, anterior)
