"""Datos Maestros atiende desde su bandeja las partidas que van a SAP por TXT (pedido de Dave).

Son las ampliaciones (AMPL_ZRA), las modificaciones (MOD_ZRA y MOD_ZSA) y los bloqueos / desbloqueos (STAT_ZRA). Se atienden
igual: DM marca partidas de uno o varios folios y

- Exporta un solo TXT con todo lo marcado (no cambia nada; se puede repetir),
- Excluye con motivo (flujo.aplicar "excluir"), o
- Finaliza: cada flujo escribe en el catálogo lo suyo y las partidas pasan a TERMINADA.

Un TXT es de un solo tipo: Amp_Mat.txt, Mod_Mat.txt, Mod_Ser.txt, Status_Mat.txt y Alta_Ser.txt tienen columnas distintas.

Las altas de servicios (ASER_ZSA, fase 4e) también se exportan desde aquí (Alta_Ser.txt, con el Código
SAP que DM escribió en su renglón), pero se terminan como las altas de materiales: con el código.
"""

import io

from django.db import transaction
from openpyxl import Workbook

from . import alcance, alta_servicio, ampliacion, cambio_status, modificacion
from .models import Flujo, Partida

E = Partida.Estado
FLUJOS = (Flujo.AMPL_ZRA, Flujo.MOD_ZRA, Flujo.MOD_ZSA, Flujo.STAT_ZRA)  # se finalizan con "Finalizar seleccionadas"
EXPORTAN = (*FLUJOS, Flujo.ASER_ZSA, Flujo.AMAT_ZRA)  # se exportan (TXT, portapapeles o Excel)

# AMAT_ZRA no tiene un TXT de SAP: se exportan las columnas que muestra la pantalla atender (Dave, 3-dic-2026).
NOMBRE_TXT_AMAT = "Alta_Mat.txt"
COLUMNAS_AMAT = ["Partida", "Tipo de Material", "Centro", "Descripción técnica", "UMB", "Grupo de artículos",
                 "Grupo de compras", "Categoría de valoración", "CeBe", "Código SAP"]


def texto_amat(partidas, codigos):
    """Con cabecera y tabuladores, en el orden de la pantalla. El Código SAP es el que DM escribió en el
    renglón (aunque aún no termine la partida) o el que ya tenía."""
    def cod(x):
        return x.codigo if x else ""
    lineas = [COLUMNAS_AMAT]
    for p in partidas:
        a = p.alta
        lineas.append([str(p.numero), cod(a.tipo_material), cod(p.centro), a.descripcion, cod(a.umb),
                       cod(a.grupo_articulos), cod(a.grupo_compras), cod(a.categoria_valoracion),
                       p.centro.centro_beneficio if p.centro else "",
                       (codigos.get(str(p.pk)) or a.codigo_sap or "").strip()])
    # Un tabulador o salto de línea dentro de un dato movería las columnas: se cambia por espacio.
    limpio = lambda v: " ".join(str(v).replace("\t", " ").splitlines())  # noqa: E731
    return "".join("\t".join(limpio(v) for v in linea) + "\r\n" for linea in lineas)


def pendientes(usuario, flujos=EXPORTAN):
    """Las partidas de estos flujos que esperan a este DM."""
    return Partida.objects.filter(alcance.de_mis_centros(usuario), solicitud__flujo__in=flujos, estado=E.EN_DM)


def seleccion(usuario, ids, flujos=EXPORTAN):
    """Lo que DM marcó. Todas o ninguna: si algo no es de estos flujos o no le toca, no se hace nada."""
    from .flujo import AccionNoPermitida

    ids = {int(i) for i in ids if str(i).isdigit()}
    if not ids:
        raise AccionNoPermitida("Selecciona al menos una partida.")
    partidas = list(
        pendientes(usuario, flujos).filter(pk__in=ids).select_related(
            "solicitud", "centro", "ampliacion__material", "ampliacion__centro_origen", "ampliacion__almacen_destino",
            "ampliacion__almacen_modelo", "ampliacion__planificador", "ampliacion__grupo_compras", "modificacion__material",
            "servicio__umb", "servicio__grupo_articulos", "servicio__tipo_servicio", "cambio_status__material",
            "alta__tipo_material", "alta__umb", "alta__grupo_articulos", "alta__grupo_compras", "alta__categoria_valoracion",
        ).order_by("solicitud__folio", "numero")
    )
    if len(partidas) != len(ids):
        sobran = Partida.objects.filter(pk__in=ids - {p.pk for p in partidas}).select_related("solicitud")
        nombres = ", ".join(f"{x.solicitud.folio or 'borrador'}/{x.numero}" for x in sobran[:5])
        que = ("se exportan o finalizan ampliaciones, modificaciones y bloqueos / desbloqueos" if flujos == FLUJOS
               else "se exportan ampliaciones, modificaciones, bloqueos / desbloqueos y altas")
        raise AccionNoPermitida(f"Solo {que} en Datos Maestros. Quita de la selección: {nombres}.")
    return partidas


def exportar(usuario, ids, codigos=None):
    """(nombre del archivo, texto) del TXT de lo marcado. `codigos`: los Códigos SAP escritos en la bandeja."""
    from .flujo import AccionNoPermitida

    partidas = seleccion(usuario, ids)
    flujos = {p.solicitud.flujo for p in partidas}
    if len(flujos) > 1:
        raise AccionNoPermitida(
            "Exporta un tipo a la vez (" + ", ".join(sorted(flujos)) + "): cada uno lleva su propio TXT. Filtra por folio, por ejemplo MOD_ZRA."
        )
    tipo = flujos.pop()
    if tipo == Flujo.AMAT_ZRA:
        return NOMBRE_TXT_AMAT, texto_amat(partidas, codigos or {})
    if tipo == Flujo.ASER_ZSA:
        return alta_servicio.NOMBRE_TXT, alta_servicio.texto_txt(partidas, codigos or {})
    if tipo == Flujo.AMPL_ZRA:
        return ampliacion.NOMBRE_TXT, ampliacion.texto_txt(partidas)
    if tipo == Flujo.STAT_ZRA:
        return cambio_status.NOMBRE_TXT, cambio_status.texto_txt(partidas)
    return modificacion.NOMBRE_TXT[tipo], modificacion.texto_txt(partidas, tipo)


def libro_excel(texto, hoja="Exportar"):
    """El mismo contenido del TXT, pero como Excel (.xlsx): cada tabulador es una columna y cada
    renglón una fila. Todo se escribe como TEXTO, así Excel no le quita ceros a un código ("05100")
    ni convierte un No. de parte en número o fecha. Devuelve los bytes del archivo."""
    libro = Workbook(write_only=True)  # escribe renglón por renglón, sin cargar todo a memoria
    h = libro.create_sheet(hoja[:31])  # Excel no acepta nombres de hoja de más de 31 letras
    for linea in texto.split("\r\n"):
        if linea:
            h.append(linea.split("\t"))
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


@transaction.atomic
def finalizar(usuario, ids):
    """Termina lo marcado, de uno o varios flujos. Devuelve cuántas partidas terminó."""
    from .flujo import AccionNoPermitida, actualizar_cabecera, roles_de

    if "DM" not in roles_de(usuario):
        raise AccionNoPermitida("Necesitas el rol DM.")
    seleccion(usuario, ids, FLUJOS)  # revisa todo lo marcado antes de bloquear
    # SELECT … FOR UPDATE de las partidas (solo de su tabla: of=("self",)), y se vuelven a leer ya bloqueadas.
    bloqueadas = [p.pk for p in Partida.objects.select_for_update(of=("self",)).filter(pk__in=ids).order_by("pk")]
    partidas = seleccion(usuario, bloqueadas, FLUJOS)
    de = lambda *flujos: [p for p in partidas if p.solicitud.flujo in flujos]  # noqa: E731
    ampliacion.finalizar_partidas(usuario, de(Flujo.AMPL_ZRA))
    modificacion.finalizar_partidas(usuario, de(Flujo.MOD_ZRA, Flujo.MOD_ZSA))
    cambio_status.finalizar_partidas(usuario, de(Flujo.STAT_ZRA))
    for cabecera in {p.solicitud_id: p.solicitud for p in partidas}.values():
        actualizar_cabecera(cabecera, usuario)  # cada folio pasa a TERMINADA si ya no le queda nada
    return len(partidas)
