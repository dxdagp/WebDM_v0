"""Qué partidas esperan a cada rol ("Pendientes de mi atención", Revisión 3, sección 15).

Una pestaña por rol. Cada función devuelve un QuerySet: una consulta que
todavía no se ejecuta. Así la misma función sirve para listar las partidas
(la tabla de la bandeja) y para contarlas (el número del menú lateral, con COUNT).
"""

from types import SimpleNamespace

from django.contrib.postgres.aggregates import StringAgg
from django.db.models import Count, Min, OuterRef, Subquery

from . import alcance
from .flujo import roles_de
from .models import Evento, ImagenPartida, Partida, Solicitud

E = Partida.Estado

# (clave en la URL, rol, título de la pestaña)
PESTANAS = [
    ("sol", "SOL_MAT", "Por corregir"),
    ("val", "VAL_MAT", "Por validar"),
    ("dm", "DM", "Datos Maestros"),
]


def partidas_de(usuario, clave):
    """Partidas de la pestaña `clave` para `usuario`, sin ejecutar la consulta."""
    if clave == "sol":
        # Lo que me devolvieron a mí, sin importar el Centro.
        return Partida.objects.filter(solicitud__solicitante=usuario, estado=E.DEVUELTA_SOL)
    estado = {"val": E.EN_VALIDACION, "dm": E.EN_DM}[clave]
    # Solo mis Centros autorizados (ver alcance.py: las modificaciones generales no tienen Centro).
    return Partida.objects.filter(alcance.de_mis_centros(usuario), estado=estado)


def pestanas_de(usuario):
    """Pestañas visibles para el usuario según sus roles."""
    roles = roles_de(usuario)
    return [(clave, titulo) for clave, rol, titulo in PESTANAS if rol in roles]


def contar_solicitudes(queryset):
    """Cuántas solicitudes distintas hay en un QuerySet de partidas.

    SQL: SELECT COUNT(*) FROM (SELECT DISTINCT solicitud_id FROM solicitudes_partida WHERE …)
    """
    return queryset.values("solicitud").distinct().count()


def contar(usuario):
    """Total de pendientes del usuario para el contador del menú: SOLICITUDES, no partidas
    (pedido de Dave, 2-dic-2026: la bandeja lista una fila por solicitud)."""
    return sum(contar_solicitudes(partidas_de(usuario, clave)) for clave, _ in pestanas_de(usuario))


def por_solicitud(partidas):
    """Agrupa las partidas pendientes en una fila por solicitud (pedido de Dave, 2-dic-2026).

    Django arma un GROUP BY. El SQL es más o menos:

        SELECT p.solicitud_id,
               COUNT(DISTINCT p.id)                         AS n,
               MIN(p.actualizada)                           AS desde,
               MIN(p.ultima_devolucion)                     AS devuelta,
               STRING_AGG(DISTINCT c.codigo, ', ' ORDER BY c.codigo) AS centros
        FROM solicitudes_partida p LEFT JOIN catalogos_centro c ON c.id = p.centro_id
        WHERE …(estado y mis Centros)…
        GROUP BY p.solicitud_id;

    STRING_AGG es propia de PostgreSQL: junta en un solo texto los Centros de la solicitud.
    Devuelve objetos Solicitud con esos datos pegados (s.n, s.desde, s.centros…), de la más
    antigua a la más nueva, igual que antes se ordenaban las partidas.
    """
    resumen = {
        r["solicitud"]: r
        # order_by() vacío: quita cualquier orden previo, que si no se metería en el GROUP BY.
        for r in partidas.order_by().values("solicitud").annotate(
            n=Count("pk", distinct=True),
            desde=Min("actualizada"),
            devuelta=Min("ultima_devolucion"),
            centros=StringAgg("centro__codigo", ", ", distinct=True, order_by="centro__codigo"),
        )
    }
    filas = list(Solicitud.objects.filter(pk__in=resumen).select_related("solicitante"))
    for s in filas:
        r = resumen[s.pk]
        s.n, s.desde, s.centros = r["n"], r["desde"], r["centros"]
        # Para el aviso de vencimiento (pestaña "Por corregir"): la devolución más antigua manda.
        s.para_aviso = SimpleNamespace(estado=Partida.Estado.DEVUELTA_SOL, ultima_devolucion=r["devuelta"])
    return sorted(filas, key=lambda s: s.desde)


def con_datos_de_tabla(queryset):
    """Agrega lo que muestra la tabla: datos del folio, del detalle y el último motivo."""
    ultimo_motivo = (
        Evento.objects.filter(partida=OuterRef("pk"), tipo=Evento.Tipo.DEVOLUCION).order_by("-fecha").values("motivo")[:1]
    )
    return (
        queryset.select_related("solicitud__solicitante", "centro", "alta__grupo_articulos", "alta__umb",
                                 # Todas las columnas que capturó el solicitante en AMAT (pedido de Dave, 2-dic-2026).
                                 "alta__tipo_material", "alta__grupo_compras", "alta__categoria_valoracion", "alta__almacen",
                                 "ampliacion__material", "ampliacion__centro_origen",
                                 "ampliacion__almacen_destino", "ampliacion__almacen_modelo", "ampliacion__planificador",
                                 "ampliacion__grupo_compras",
                                 "modificacion__material", "cambio_status__material", "servicio__umb", "servicio__tipo_servicio", "servicio__grupo_articulos")
        # Subquery = un SELECT dentro del SELECT: para cada partida trae el motivo de su devolución más reciente.
        .annotate(ultimo_motivo=Subquery(ultimo_motivo),
                  # Cuántas imágenes tiene cada partida. Subquery y no Count(): Count con JOIN
                  # obligaría a agrupar (GROUP BY) todas las columnas de arriba.
                  n_imagenes=Subquery(ImagenPartida.objects.filter(partida=OuterRef("pk")).order_by()
                                      .values("partida").annotate(n=Count("pk")).values("n")[:1]))
        .order_by("actualizada")
    )


def centros_sin_rol(ids, rol):
    """Centros de las partidas `ids` que no tienen ningún usuario activo con `rol`.

    Sirve para avisar, por ejemplo al aprobar, que nadie de DM verá esas partidas
    porque ningún usuario DM tiene ese Centro autorizado.
    """
    from catalogos.models import Centro
    from usuarios.models import Usuario

    # Centros que SÍ tienen a alguien: los de usuarios activos con ese rol.
    # centros__isnull=False importa: un NULL dentro de "NOT IN (…)" hace que SQL no devuelva NADA.
    atendidos = Usuario.objects.filter(groups__name=rol, is_active=True, centros__isnull=False).values("centros")
    return list(
        Centro.objects.filter(partida__pk__in=ids).exclude(pk__in=atendidos).distinct().values_list("codigo", flat=True)
    )
