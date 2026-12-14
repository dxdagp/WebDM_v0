"""Reglas de las cartas petición: revisar la tabla capturada, guardar, aplicar, regresar y rechazar.

Todo lo que cambia datos corre dentro de transaction.atomic(): o se guarda todo o nada.

Cómo se lee un renglón capturado (pedido de Dave, 14-dic-2026):
  - Celda vacía = se toma lo que tiene la tabla espejo (Dotación).
  - Días: si algún día trae X, esos son los ÚNICOS días permitidos; los demás quedan sin permiso.
  - Fuera de servicio y Reserva: X = marcar, LIBRE = quitar, vacío = no se toca.
  - Ruta = Centro de coste.
  - Centro vacío: se busca el equipo + material en la tabla; si está en un solo Centro, se toma ese.
"""

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from solicitudes.normalizar import texto_sap

from .models import (CAMPOS_DIAS, CAMPOS_VALOR, DIAS, Carta, Combustible, ContadorCarta, Dotacion,
                     HistorialDotacion, PartidaCarta)

# Columnas de la tabla de captura, en orden. (campo, encabezado, ayuda)
COLUMNAS = [
    ("centro", "Centro", "Vacío = el de la tabla"),
    ("equipo", "Económico", ""),
    ("material", "Material", "Código o nombre: 260073 o MAGNA"),
    ("centro_coste", "Ruta (CeCo)", "Vacío = sin cambio"),
    ("carga_maxima", "Dotación", "Litros. Vacío = sin cambio"),
    ("fuera_servicio", "F. serv.", "X / LIBRE"),
    *[(campo, corto, nombre) for campo, corto, nombre in DIAS],
    ("reserva", "Reserva", "X / LIBRE"),
    ("duracion", "T/P", "T = temporal (vacío), P = permanente"),
    ("sustituye_a", "Sustituye a", "Económico sustituido"),
    ("bloquear", "Bloquear sust.", "X = fuera de servicio al sustituido"),
    ("alta", "Alta", "X = ya lo creé en SAP"),
    ("observacion", "Observación", ""),
]
CAMPOS_CAPTURA = [c[0] for c in COLUMNAS]
MAX_RENGLONES = 2000
ETIQUETAS = {"centro_coste": "CECO", "carga_maxima": "CARGA", "fuera_servicio": "F. SERV.", "reserva": "RESERVA"}


# --- Conversión de celdas ----------------------------------------------------------------------

def numero(texto):
    """'40', '40.000', '40,5' o '1,234.500' -> Decimal con 3 decimales. Devuelve (valor, error).

    Con un solo separador se toma como decimal (40.000 = 40 litros, como lo guarda ZMMR109).
    Con los dos (1,234.500 o 1.234,500), el ÚLTIMO es el decimal y el otro es de miles.
    """
    t = "".join(str(texto or "").split())
    if not t:
        return None, None
    if "." in t and "," in t:
        decimal = "." if t.rfind(".") > t.rfind(",") else ","
        miles = "," if decimal == "." else "."
        t = t.replace(miles, "").replace(decimal, ".")
    else:
        t = t.replace(",", ".")
    try:
        valor = Decimal(t)
    except InvalidOperation:
        return None, "Escribe un número de litros, por ejemplo 40 o 40.000."
    if valor < 0 or valor >= Decimal("10000000") or valor != valor.quantize(Decimal("0.001")):
        return None, "Máximo 3 decimales y no negativo."
    return valor.quantize(Decimal("0.001")), None


def marca(texto, permite_libre=True):
    """Casilla: 'X' (marcar), 'LIBRE' (quitar) o '' (no se toca). Devuelve (valor, error)."""
    t = texto_sap(texto)
    if t in ("", "X"):
        return t, None
    if permite_libre and t == "LIBRE":
        return t, None
    return t, "Escribe X" + (" o LIBRE." if permite_libre else ".")


def combustible(texto):
    """'260073', '000000000000260073', 'MAGNA' o 'GASOLINA MAGNA' -> Combustible. Devuelve (obj, error)."""
    t = texto_sap(texto)
    if not t:
        return None, "Escribe el material (código o nombre)."
    activos = list(Combustible.objects.filter(activo=True))
    if t.isdigit():
        por_codigo = [c for c in activos if c.codigo.lstrip("0") == t.lstrip("0")]
        if por_codigo:
            return por_codigo[0], None
    exactos = [c for c in activos if texto_sap(c.descripcion) == t]
    if exactos:
        return exactos[0], None
    parecidos = [c for c in activos if t in texto_sap(c.descripcion)]
    if len(parecidos) == 1:
        return parecidos[0], None
    return None, "No es un combustible del catálogo (" + ", ".join(f"{c.codigo} {c.descripcion}" for c in activos) + ")."


def a_texto(valores):
    """Los valores de un renglón en el formato de ZMMR109: casillas como 'X' o ''."""
    return {k: ("X" if v is True else "" if v is False else v) for k, v in valores.items()}


def resumen(antes, nuevo):
    """'CARGA 30.000 → 40.000; DÍAS L M X J V → J' (lo que cambia), o 'Sin cambio'."""
    partes = []
    for campo in ("centro_coste", "carga_maxima", "fuera_servicio", "reserva"):
        if antes[campo] != nuevo[campo]:
            a, n = a_texto({campo: antes[campo]})[campo] or "vacío", a_texto({campo: nuevo[campo]})[campo] or "vacío"
            partes.append(f"{ETIQUETAS[campo]} {a} → {n}")
    if any(antes[d] != nuevo[d] for d in CAMPOS_DIAS):
        dias = lambda v: " ".join(corto for campo, corto, _ in DIAS if v[campo]) or "ninguno"  # noqa: E731
        partes.append(f"DÍAS {dias(antes)} → {dias(nuevo)}")
    return "; ".join(partes) or "Sin cambio"


# --- Revisión de la tabla capturada ---------------------------------------------------------------

@dataclass
class Renglon:
    """Un renglón de la tabla con lo que escribió DM, sus errores y lo que se calculó."""

    linea: int
    datos: dict
    errores: dict = field(default_factory=dict)  # campo -> mensaje ("" = error del renglón)
    dotacion: Dotacion = None
    comb: Combustible = None
    sustituido: Dotacion = None
    antes: dict = None
    nuevo: dict = None
    cambios: str = ""
    duracion: str = PartidaCarta.Duracion.TEMPORAL
    alta: bool = False
    bloquear: bool = False

    @property
    def vacio(self):
        return not any(str(v).strip() for v in self.datos.values())

    @property
    def actual(self):
        """Lo que tiene hoy la tabla espejo, para mostrarlo junto al renglón."""
        if not self.dotacion:
            return ""
        d = self.dotacion
        estado = " · FUERA DE SERVICIO" if d.fuera_servicio else ""
        reserva = " · RESERVA" if d.reserva else ""
        return f"CeCo {d.centro_coste} · {d.carga_maxima:.3f} L · {d.dias_texto()}{estado}{reserva}"


def renglones_de_post(post):
    """Toma las columnas del formulario (una lista por campo, en el orden de la tabla) y arma renglones."""
    listas = {c: post.getlist(c) for c in CAMPOS_CAPTURA}
    total = max((len(v) for v in listas.values()), default=0)
    filas = []
    for i in range(total):
        datos = {c: (listas[c][i] if i < len(listas[c]) else "").strip() for c in CAMPOS_CAPTURA}
        filas.append(Renglon(linea=i + 1, datos=datos))
    return [r for r in filas if not r.vacio]


def _buscar_dotacion(r, centro, comb):
    """Encuentra el renglón de la tabla. Sin Centro, lo busca por equipo + material."""
    equipo = r.datos["equipo"]
    if centro:
        return Dotacion.objects.filter(centro=centro, equipo=equipo, combustible=comb).first(), centro
    # SELECT ... FROM cartas_dotacion WHERE equipo = %s AND combustible_id = %s
    encontrados = list(Dotacion.objects.filter(equipo=equipo, combustible=comb))
    if len(encontrados) == 1:
        return encontrados[0], encontrados[0].centro
    if len(encontrados) > 1:
        r.errores["centro"] = "Está en varios Centros (" + ", ".join(d.centro for d in encontrados) + "): escribe el Centro."
    return None, ""


def revisar(renglones):
    """Valida cada renglón y calcula cómo debe quedar. No guarda nada. Devuelve la misma lista."""
    for r in renglones:
        d = r.datos
        for campo in ("centro", "equipo", "material", "centro_coste", "sustituye_a", "duracion"):
            d[campo] = texto_sap(d[campo])
        d["observacion"] = texto_sap(d["observacion"])[:200]
        if not d["equipo"]:
            r.errores["equipo"] = "Escribe el económico."
        r.comb, error = combustible(d["material"])
        if error:
            r.errores["material"] = error
        if len(d["centro"]) > 4:
            r.errores["centro"] = "El Centro tiene 4 caracteres."
        if len(d["centro_coste"]) > 10:
            r.errores["centro_coste"] = "Máximo 10 caracteres."

        carga, error = numero(d["carga_maxima"])
        if error:
            r.errores["carga_maxima"] = error
        marcas = {}
        for campo in ("fuera_servicio", "reserva", "bloquear", "alta", *CAMPOS_DIAS):
            libre = campo in ("fuera_servicio", "reserva")
            marcas[campo], error = marca(d[campo], permite_libre=libre)
            d[campo] = marcas[campo]
            if error:
                r.errores[campo] = error
        r.alta, r.bloquear = marcas["alta"] == "X", marcas["bloquear"] == "X"

        if d["duracion"] in ("", "T", "TEMPORAL"):
            r.duracion = PartidaCarta.Duracion.TEMPORAL
        elif d["duracion"] in ("P", "PERMANENTE"):
            r.duracion = PartidaCarta.Duracion.PERMANENTE
        else:
            r.errores["duracion"] = "Escribe T (temporal) o P (permanente)."
        # Un alta y una sustitución siempre son permanentes (cambian la tabla normal).
        if (r.alta or d["sustituye_a"]) and r.duracion == PartidaCarta.Duracion.TEMPORAL:
            if d["duracion"]:
                r.errores["duracion"] = "Un alta o una sustitución es permanente: escribe P."
            r.duracion = PartidaCarta.Duracion.PERMANENTE

        if r.errores.get("equipo") or r.errores.get("material") or r.errores.get("centro"):
            continue
        r.dotacion, centro = _buscar_dotacion(r, d["centro"], r.comb)
        if r.errores.get("centro"):
            continue
        d["centro"] = centro or d["centro"]

        if r.alta:
            if r.dotacion:
                r.errores["alta"] = "Ya existe en la tabla de dotaciones: quita la X de Alta."
                continue
            if not d["centro"]:
                r.errores["centro"] = "Para darlo de alta escribe el Centro."
            if not d["centro_coste"]:
                r.errores["centro_coste"] = "Para darlo de alta escribe la Ruta (centro de coste)."
            if carga is None and not r.errores.get("carga_maxima"):
                r.errores["carga_maxima"] = "Para darlo de alta escribe la dotación."
            if r.errores:
                continue
            base = {"centro_coste": "", "carga_maxima": "0.000", **{c: False for c in ("fuera_servicio", *CAMPOS_DIAS, "reserva")}}
        elif not r.dotacion:
            r.errores["equipo"] = ("No existe en la tabla de dotaciones" + (f" del Centro {d['centro']}" if d["centro"] else "")
                                   + ". Si ya lo creaste en SAP, escribe X en Alta.")
            continue
        else:
            base = r.dotacion.valores()

        nuevo = dict(base)
        if d["centro_coste"]:
            nuevo["centro_coste"] = d["centro_coste"]
        if carga is not None:
            nuevo["carga_maxima"] = f"{carga:.3f}"
        for campo in ("fuera_servicio", "reserva"):
            if marcas[campo]:
                nuevo[campo] = marcas[campo] == "X"
        if any(marcas[dia] == "X" for dia in CAMPOS_DIAS):
            # Las X son los ÚNICOS días permitidos (Dave, 14-dic-2026).
            for dia in CAMPOS_DIAS:
                nuevo[dia] = marcas[dia] == "X"

        if d["sustituye_a"]:
            if d["sustituye_a"] == d["equipo"]:
                r.errores["sustituye_a"] = "Un equipo no se sustituye a sí mismo."
            else:
                r.sustituido = Dotacion.objects.filter(centro=d["centro"], equipo=d["sustituye_a"], combustible=r.comb).first()
                if not r.sustituido:
                    r.errores["sustituye_a"] = f"{d['sustituye_a']} no está en la tabla con el Centro {d['centro']} y ese material."
            nuevo["fuera_servicio"] = False  # el equipo que entra queda habilitado
        elif r.bloquear:
            r.errores["bloquear"] = "Bloquear solo aplica si escribes a quién sustituye."

        r.antes = None if r.alta else base
        r.nuevo = nuevo
        r.cambios = "ALTA" if r.alta else resumen(base, nuevo)

    _duplicados(renglones)
    return renglones


def _duplicados(renglones):
    """El mismo equipo (o el mismo sustituido) no puede ir dos veces en una carta."""
    vistos = {}
    for r in renglones:
        if r.errores:
            continue
        llaves = [(r.datos["centro"], r.datos["equipo"], r.comb.pk)]
        if r.sustituido and r.bloquear:
            llaves.append((r.sustituido.centro, r.sustituido.equipo, r.comb.pk))
        for llave in llaves:
            if llave in vistos:
                otro = vistos[llave]
                mensaje = f"{llave[1]} se repite en los renglones {otro.linea} y {r.linea}."
                r.errores[""] = mensaje
                otro.errores[""] = mensaje
            vistos[llave] = r


# --- Guardar --------------------------------------------------------------------------------------

SQL_FOLIO = f"""
    INSERT INTO {ContadorCarta._meta.db_table} (anio, ultimo) VALUES (%s, 1)
    ON CONFLICT (anio) DO UPDATE SET ultimo = {ContadorCarta._meta.db_table}.ultimo + 1
    RETURNING ultimo
"""


def siguiente_folio(anio=None):
    """CP-2026-000001. Igual que solicitudes/folios.py: un INSERT ... ON CONFLICT atómico."""
    anio = anio or timezone.localdate().year
    with connection.cursor() as cursor:
        cursor.execute(SQL_FOLIO, [anio])
        (n,) = cursor.fetchone()
    return f"CP-{anio}-{n:06d}"


def _vivas(dotacion):
    """Partidas de otras cartas que la nueva reemplaza: pendientes, o temporales aplicadas sin regresar."""
    return PartidaCarta.objects.filter(dotacion=dotacion).filter(
        Q(estado=PartidaCarta.Estado.PENDIENTE)
        | Q(estado=PartidaCarta.Estado.APLICADA, duracion=PartidaCarta.Duracion.TEMPORAL)
    )


def _reemplazar(partida, tocadas):
    """Gana la carta nueva (Dave, 14-dic-2026): lo anterior para el mismo equipo pasa a Reemplazada."""
    for vieja in _vivas(partida.dotacion).exclude(carta=partida.carta).select_related("carta"):
        vieja.estado = PartidaCarta.Estado.REEMPLAZADA
        vieja.reemplazada_por = partida
        vieja.save(update_fields=["estado", "reemplazada_por"])
        tocadas.add(vieja.carta)


@transaction.atomic
def guardar(cabecera, renglones, usuario):
    """Crea la carta con sus partidas. `renglones` ya revisados y sin errores."""
    carta = Carta.objects.create(folio=siguiente_folio(), registrada_por=usuario, **cabecera)
    tocadas, numero_partida = set(), 0
    for r in renglones:
        if r.alta:
            # "Al guardar se debe guardar también en esa tabla espejo" (Dave, 14-dic-2026).
            r.dotacion = Dotacion.objects.create(
                centro=r.datos["centro"], equipo=r.datos["equipo"], combustible=r.comb,
                origen=Dotacion.Origen.CARTA, **_a_modelo(r.nuevo))
            HistorialDotacion.objects.create(dotacion=r.dotacion, usuario=usuario, carta=carta,
                                             origen=HistorialDotacion.Origen.ALTA_CARTA, antes=None, despues=r.nuevo)
        numero_partida += 10
        p = PartidaCarta.objects.create(
            carta=carta, numero=numero_partida, dotacion=r.dotacion, duracion=r.duracion, es_alta=r.alta,
            antes=r.antes, nuevo=r.nuevo, cambios=r.cambios[:300], sustituye_a=r.sustituido,
            observacion=r.datos["observacion"])
        _reemplazar(p, tocadas)
        if r.sustituido and r.bloquear:
            base = r.sustituido.valores()
            nuevo = {**base, "fuera_servicio": True}
            numero_partida += 10
            b = PartidaCarta.objects.create(
                carta=carta, numero=numero_partida, dotacion=r.sustituido, duracion=PartidaCarta.Duracion.PERMANENTE,
                antes=base, nuevo=nuevo, cambios=resumen(base, nuevo), bloqueo_de=p,
                observacion=f"SUSTITUIDO POR {r.datos['equipo']}")
            _reemplazar(b, tocadas)
    for otra in tocadas:
        recalcular_estado(otra)
    return carta


def _a_modelo(valores):
    """Del diccionario guardado (texto) a los campos del modelo Dotacion."""
    return {k: (Decimal(v) if k == "carga_maxima" else v) for k, v in valores.items() if k in CAMPOS_VALOR}


# --- Después de registrar -----------------------------------------------------------------------

def recalcular_estado(carta):
    """Registrada si hay alguna pendiente; Rechazada si todas se rechazaron; si no, Aplicada."""
    estados = set(carta.partidas.values_list("estado", flat=True))
    if PartidaCarta.Estado.PENDIENTE in estados:
        nuevo = Carta.Estado.REGISTRADA
    elif estados and estados <= {PartidaCarta.Estado.RECHAZADA}:
        nuevo = Carta.Estado.RECHAZADA
    else:
        nuevo = Carta.Estado.APLICADA
    if carta.estado != nuevo:
        carta.estado = nuevo
        carta.save(update_fields=["estado"])


def deltas(partida):
    """Solo lo que la partida cambia respecto a la base que había al registrarla."""
    if partida.antes is None:
        return dict(partida.nuevo)
    return {k: v for k, v in partida.nuevo.items() if partida.antes.get(k) != v}


def objetivo(partida):
    """Cómo debe quedar el renglón en SAP al aplicar: la base ACTUAL más lo que pide la partida."""
    return {**partida.dotacion.valores(), **deltas(partida)}


@transaction.atomic
def marcar_aplicadas(cartas, usuario):
    """DM ya capturó en SAP: las pendientes pasan a Aplicada; las permanentes cambian la base."""
    ahora, total = timezone.now(), 0
    partidas = PartidaCarta.objects.filter(carta__in=cartas, estado=PartidaCarta.Estado.PENDIENTE).select_related("dotacion", "carta")
    for p in partidas.order_by("carta__registrada", "numero"):
        if p.duracion == PartidaCarta.Duracion.PERMANENTE and not p.es_alta:
            d = p.dotacion
            antes, nuevo = d.valores(), objetivo(p)
            if antes != nuevo:
                for campo, valor in _a_modelo(nuevo).items():
                    setattr(d, campo, valor)
                d.save()
                HistorialDotacion.objects.create(dotacion=d, usuario=usuario, carta=p.carta,
                                                 origen=HistorialDotacion.Origen.CARTA, antes=antes, despues=nuevo)
        p.estado, p.aplicada = PartidaCarta.Estado.APLICADA, ahora
        p.save(update_fields=["estado", "aplicada"])
        total += 1
    for c in cartas:
        recalcular_estado(c)
    return total


def por_regresar(cartas):
    """Temporales aplicadas que aún no regresan a la normalidad."""
    return PartidaCarta.objects.filter(carta__in=cartas, estado=PartidaCarta.Estado.APLICADA,
                                       duracion=PartidaCarta.Duracion.TEMPORAL)


@transaction.atomic
def marcar_regresadas(cartas):
    """DM ya regresó en SAP los temporales de estas cartas a su dotación normal."""
    return por_regresar(cartas).update(estado=PartidaCarta.Estado.REVERTIDA, revertida=timezone.now())


@transaction.atomic
def rechazar(carta, numeros, motivo):
    """Rechaza partidas pendientes (todas si `numeros` está vacío). El bloqueo de un sustituido va con su partida."""
    pendientes = carta.partidas.filter(estado=PartidaCarta.Estado.PENDIENTE)
    if numeros:
        elegidas = pendientes.filter(numero__in=numeros)
        pendientes = pendientes.filter(Q(pk__in=elegidas) | Q(bloqueo_de__in=elegidas))
    total = pendientes.update(estado=PartidaCarta.Estado.RECHAZADA, motivo_rechazo=texto_sap(motivo)[:200])
    recalcular_estado(carta)
    return total


# --- Exportar -------------------------------------------------------------------------------------

ENCABEZADOS_SAP = ["Centro", "Equipo", "Material", "Centro de coste", "Carga máxima", "Fuera de servicio",
                   *[nombre for _, _, nombre in DIAS], "Reserva"]


def filas_sap(cartas, tipo):
    """Renglones en el orden de ZMMR109. tipo='aplicar' (pendientes) o 'regresar' (temporales aplicadas)."""
    if tipo == "regresar":
        partidas = por_regresar(cartas)
    else:
        partidas = PartidaCarta.objects.filter(carta__in=cartas, estado=PartidaCarta.Estado.PENDIENTE)
    for p in partidas.select_related("dotacion__combustible").order_by("carta__registrada", "carta_id", "numero"):
        d = p.dotacion
        valores = a_texto(d.valores() if tipo == "regresar" else objetivo(p))
        yield [d.centro, d.equipo, d.combustible.codigo, valores["centro_coste"], valores["carga_maxima"],
               valores["fuera_servicio"], *[valores[dia] for dia in CAMPOS_DIAS], valores["reserva"]]
