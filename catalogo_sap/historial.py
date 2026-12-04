"""Escribe el historial de un material del catálogo (HistorialMaterial).

Una función por momento en que el catálogo cambia. Cada una hace un INSERT en
catalogo_sap_historialmaterial; importar usa bulk_create (un INSERT con muchos VALUES).
"""

from .models import HistorialMaterial, MaterialSAP

H = HistorialMaterial.Tipo
WEBDM, IMPORT, ADMIN = MaterialSAP.Origen.WEBDM, MaterialSAP.Origen.IMPORT, MaterialSAP.Origen.ADMIN


def _de_partida(partida):
    """Folio, partida y solicitante de un movimiento que viene de una solicitud de WebDM."""
    return {"origen": WEBDM, "partida": partida, "folio": partida.solicitud.folio or "",
            "solicitante_id": partida.solicitud.solicitante_id}


def alta_webdm(material, usuario, partida):
    """DM terminó un alta (AMAT_ZRA o ASER_ZSA) con su Código SAP."""
    return HistorialMaterial.objects.create(
        material=material, tipo=H.ALTA, usuario=usuario, centro=partida.centro.codigo if partida.centro else "",
        **_de_partida(partida))


def _heredado(status):
    """Si el Centro nuevo nació bloqueado (heredó el ZB del material), el renglón de la ampliación lo dice."""
    return {"campo": "Status heredado", "despues": status} if status else {}


def ampliacion_webdm(material, usuario, partida, status=""):
    """DM finalizó una AMPL_ZRA: el material ya existe en el Centro nuevo (status = el que heredó)."""
    return HistorialMaterial.objects.create(
        material=material, tipo=H.AMPLIACION, usuario=usuario, centro=partida.centro.codigo, **_de_partida(partida),
        **_heredado(status))


def modificacion_webdm(material, usuario, partida, campo, antes, despues):
    """DM finalizó una MOD_ZRA / MOD_ZSA: el dato cambió en el catálogo."""
    return HistorialMaterial.objects.create(
        material=material, tipo=H.MODIFICACION, usuario=usuario, centro=partida.centro.codigo if partida.centro else "",
        campo=campo, antes=antes[:100], despues=despues[:100], **_de_partida(partida))


def status_webdm(material, usuario, partida, antes, despues):
    """DM finalizó un STAT_ZRA: el Status del material en el Centro de la partida cambió (ZB = bloqueado)."""
    return HistorialMaterial.objects.create(
        material=material, tipo=H.STATUS, usuario=usuario, centro=partida.centro.codigo, campo="Status",
        antes=antes, despues=despues, **_de_partida(partida))


def correccion_codigo(material, usuario, partida, antes, despues):
    """DM corrigió el Código SAP de un alta ya terminada."""
    return HistorialMaterial.objects.create(
        material=material, tipo=H.CORRECCION_CODIGO, usuario=usuario, campo="Código SAP", antes=antes, despues=despues,
        **_de_partida(partida))


def alta_admin(material, usuario, centros, nuevo, heredados=()):
    """Material o servicio dado de alta (nuevo=True) o ampliado a Centros en Administración.

    centros = códigos de los Centros agregados en la pantalla, en orden. En un alta, el primer
    Centro es el alta y los demás, ampliaciones; al editar, todos son ampliaciones.
    Solicitó = "Solicitado por" de la ficha; Atendió = el administrador que guardó.
    heredados = códigos de los Centros que nacieron con ZB heredado del material.
    Un solo INSERT ... VALUES (...), (...) para todos los renglones.
    """
    base = {"material": material, "origen": ADMIN, "folio": "ADMIN", "solicitante_id": material.creado_por_id,
            "usuario": usuario}
    tipos = [H.ALTA if nuevo and i == 0 else H.AMPLIACION for i in range(len(centros))]
    movimientos = [HistorialMaterial(tipo=tipo, centro=centro, **base, **_heredado("ZB" if centro in heredados else ""))
                   for tipo, centro in zip(tipos, centros)]
    if nuevo and not centros:  # servicio, o material guardado aún sin Centros
        movimientos.append(HistorialMaterial(tipo=H.ALTA, **base))
    return HistorialMaterial.objects.bulk_create(movimientos)


def borrado_admin(material, usuario, antes, despues):
    """ADMIN cambió la Petición de borrado en la ficha del material."""
    return HistorialMaterial.objects.create(material=material, tipo=H.STATUS, origen=WEBDM, usuario=usuario,
                                            campo="Petición de borrado", antes=antes, despues=despues)


def status_importado(importacion, cambios):
    """Importación que actualizó Status, Almacén o Petición de borrado de un Material + Centro que ya existía.

    cambios = [(id del material, código de Centro o "" si es del material, nombre del dato, antes, después)].
    El Almacén se anota como Modificación; Status y Petición de borrado, como Status.
    """
    HistorialMaterial.objects.bulk_create([
        HistorialMaterial(material_id=material_id, tipo=H.MODIFICACION if campo == "Almacén" else H.STATUS, origen=IMPORT, importacion=importacion,
                          folio=importacion.nombre_archivo[:30], usuario_id=importacion.usuario_id, fecha=importacion.fecha,
                          centro=centro, campo=campo, antes=antes, despues=despues)
        for material_id, centro, campo, antes, despues in cambios
    ], batch_size=1000)


def importados(importacion, nuevos, centros, heredados=()):
    """Importación del TXT de SAP.

    nuevos  = materiales creados por esta importación (ya con id).
    centros = [(material_id, código de Centro)] de cada renglón importado, en el orden del archivo.
    El primer Centro de un material nuevo es su alta; los siguientes, y los de materiales que ya
    existían, son ampliaciones.
    heredados = {(material_id, código de Centro)} que nacieron con ZB heredado del material.
    """
    base = {"origen": IMPORT, "importacion": importacion, "folio": importacion.nombre_archivo[:30],
            "usuario_id": importacion.usuario_id, "fecha": importacion.fecha}
    sin_alta = {m.pk for m in nuevos}
    movimientos = []
    for material_id, centro in centros:
        tipo = H.ALTA if material_id in sin_alta else H.AMPLIACION
        sin_alta.discard(material_id)
        movimientos.append(HistorialMaterial(material_id=material_id, tipo=tipo, centro=centro, **base,
                                             **_heredado("ZB" if (material_id, centro) in heredados else "")))
    # Servicios (sin Centro): solo su alta.
    movimientos += [HistorialMaterial(material_id=pk, tipo=H.ALTA, **base) for pk in sin_alta]
    HistorialMaterial.objects.bulk_create(movimientos, batch_size=1000)
