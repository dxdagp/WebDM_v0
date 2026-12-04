"""Pantallas del Catálogo SAP: consulta (todos) e importación del TXT (ADMIN y DM)."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST


from . import exportar
from . import historial as historial_material
from .importar import COLUMNAS, ArchivoInvalido, importar
from .models import Importacion, MaterialCentro, MaterialSAP

from usuarios.permisos import roles_de


def puede_importar(usuario):
    """Casilla "Importar catálogo y modificación masiva" (usuarios/permisos.py)."""
    return "IMPORTAR" in roles_de(usuario)


CATALOGOS = {
    "materiales": {"titulo": "Catálogo de materiales", "servicio": False, "capacidad": "CAT_MAT"},
    "servicios": {"titulo": "Catálogo de servicios", "servicio": True, "capacidad": "CAT_SER"},
}


def exigir_catalogo(usuario, es_servicio):
    """Casilla "Ver catálogo de materiales" / "Ver catálogo de servicios" (Dave, 4-dic-2026)."""
    capacidad = "CAT_SER" if es_servicio else "CAT_MAT"
    if capacidad not in roles_de(usuario):
        raise PermissionDenied("Tu rol no tiene acceso a este catálogo.")


# Filtros de la consulta de materiales, uno por columna (pedido de Dave: todos menos Almacén, UMB,
# Grupo de compras y CeBe; None = sin filtro).
# (parámetro GET, búsqueda de Django sobre MaterialCentro, encabezado). El orden es el de la tabla,
# igual que la captura AMAT_ZRA.
COLUMNAS_MATERIALES = [
    ("codigo", "material__codigo__startswith", "Código SAP"),
    ("tipo", "material__tipo_material__icontains", "Tipo de material"),
    # Centro se escribe (Dave, 4-dic-2026: sin listas desplegables): se busca en el código del Centro.
    ("centro", "centro__codigo__icontains", "Centro"),
    ("descripcion", "material__descripcion__icontains", "Descripción"),
    ("umb", None, "UMB"),
    ("grupo_compras", None, "Grupo de compras"),
    ("grupo_articulos", "material__grupo_articulos__icontains", "Grupo de artículos"),
    ("categoria", "categoria_valoracion__icontains", "Categoría de valoración"),
    ("ubicacion", "material__ubicacion__icontains", "Ubicación"),
    ("no_parte", "material__no_parte_original__icontains", "No. Parte Original"),
    ("tipo_unidad", "material__tipo_unidad__icontains", "Tipo de unidad"),
    ("marca", "material__marca__icontains", "Marca"),
    ("version", "material__version__icontains", "Versión"),
    ("anio", "material__anio_modelo", "Año modelo"),
    ("compatibilidad", "material__compatibilidad__icontains", "Compatibilidad"),
    ("almacen", None, "Almacén"),
    ("cebe", None, "CeBe"),
    # Status en el Centro (Dave, 30-nov-2026): ZB = bloqueado, vacío = desbloqueado.
    ("status", "status__icontains", "Status"),
    # Petición de borrado (Dave, 30-nov-2026): es del material, X o vacío; solo en el catálogo de materiales.
    ("borrado", "material__peticion_borrado__icontains", "Petición de borrado"),
    ("origen", "material__origen__icontains", "Origen"),
]
# Todos los filtros son texto libre (Dave, 4-dic-2026). Un filtro vacío significa "sin filtro", así que
# para buscar los renglones con Status o Petición de borrado VACÍOS se escribe LIBRE (igual que en la
# modificación masiva). Estos son los filtros que entienden esa palabra: (parámetro GET -> campo exacto).
FILTROS_LIBRE = {"status": "status", "borrado": "material__peticion_borrado"}

# Servicios: mismo formato que materiales (pedido de Dave), un renglón por código y sin Centro.
COLUMNAS_SERVICIOS = [
    ("codigo", "codigo__startswith", "Código SAP"),
    ("descripcion", "descripcion__icontains", "Descripción"),
    ("tipo", "tipo_material__icontains", "Tipo de material"),
    ("umb", None, "UMB"),
    ("grupo_articulos", "grupo_articulos__icontains", "Grupo de artículos"),
    ("origen", "origen__icontains", "Origen"),
]


# Renglones por página en la consulta del catálogo (materiales y servicios comparten la vista).
# Dave pidió 1000 en lugar de 50 (1-dic-2026). Más de esto hace pesada la página: para todo, Exportar.
POR_PAGINA = 1000


def _sin_pagina(request):
    """Los filtros actuales como texto de URL, para que la paginación no los pierda."""
    filtros = request.GET.copy()
    filtros.pop("pagina", None)
    filtros.pop("exportar", None)
    return filtros.urlencode()


def _filtrar(request, servicio):
    """El queryset del catálogo con los filtros de la URL aplicados. Lo usan la consulta y la exportación."""
    if servicio:
        # Servicios: un renglón por código (no dependen de un Centro).
        renglones = MaterialSAP.objects.filter(es_servicio=True).select_related("creado_por", "importacion")
        definicion, orden = COLUMNAS_SERVICIOS, ["codigo"]
    else:
        # Materiales: un renglón por Material + Centro (pedido de Dave). La consulta parte de
        # MaterialCentro y trae su material y su Centro con JOIN (select_related).
        renglones = MaterialCentro.objects.filter(material__es_servicio=False).select_related(
            "centro", "material__creado_por", "material__importacion")
        definicion, orden = COLUMNAS_MATERIALES, ["material__codigo", "centro__codigo"]
    columnas, hay_filtros = [], False
    for nombre, busqueda, titulo in definicion:
        valor = request.GET.get(nombre, "").strip()
        if busqueda and valor:
            if nombre == "anio" and not valor.isdigit():
                valor = ""  # el año es un número exacto: si no es número se ignora en vez de tronar
            elif nombre in FILTROS_LIBRE and valor.upper() == "LIBRE":
                # WHERE status = ''   (o peticion_borrado = ''): los que NO tienen marca.
                renglones = renglones.filter(**{FILTROS_LIBRE[nombre]: ""})
                hay_filtros = True
            else:
                # Cada filtro con valor agrega un AND al WHERE. Con __icontains Django genera
                # UPPER(campo::text) LIKE UPPER('%valor%'): "contiene", sin distinguir mayúsculas.
                renglones = renglones.filter(**{busqueda: valor})
                hay_filtros = True
        columnas.append({"nombre": nombre, "titulo": titulo, "filtra": bool(busqueda), "valor": valor})
    return renglones.order_by(*orden), columnas, hay_filtros


@login_required
def consulta(request, catalogo="materiales"):
    """Catálogo de consulta global (Revisión 3: todos ven todos los Centros).

    Materiales y servicios se consultan por separado (pedido de Dave). Por dentro es la misma
    tabla con la columna es_servicio; el código es único dentro de cada catálogo, no entre los dos.
    """
    datos_catalogo = CATALOGOS[catalogo]
    exigir_catalogo(request.user, datos_catalogo["servicio"])
    renglones, columnas, hay_filtros = _filtrar(request, datos_catalogo["servicio"])
    # Pedido de Dave: al entrar no se carga nada. Primero se filtra; con los filtros vacíos, todo.
    # El formulario de filtros siempre manda "buscar=1". Un enlace con algún filtro o exportar también cuenta.
    # Al entrar (sin nada en la URL) la consulta no se ejecuta.
    buscado = any(k in request.GET for k in ["buscar", "exportar", *(c["nombre"] for c in columnas)])
    if not buscado:
        renglones = renglones.none()  # .none() no va a la base: cero consultas
    formato = request.GET.get("exportar")
    if formato in exportar.FORMATOS:
        # Exporta TODO lo que dejan los filtros, no solo la página actual.
        return exportar.respuesta(formato, renglones, columnas, datos_catalogo["servicio"], catalogo)
    return render(request, "catalogo_sap/consulta.html", {
        "catalogo": catalogo, "titulo": datos_catalogo["titulo"], "es_servicios": datos_catalogo["servicio"],
        "puede_importar": puede_importar(request.user), "filtros_url": _sin_pagina(request),
        "columnas": columnas, "hay_filtros": hay_filtros, "buscado": buscado,
        "pagina": Paginator(renglones, POR_PAGINA).get_page(request.GET.get("pagina")),
    })


@login_required
def material(request, pk):
    """Todos los datos de un material: generales, por Centro, y las imágenes de su alta en WebDM."""
    m = get_object_or_404(MaterialSAP.objects.select_related("creado_por", "importacion", "partida_origen__solicitud"), pk=pk)
    exigir_catalogo(request.user, m.es_servicio)
    imagenes = m.partida_origen.imagenes.order_by("orden") if m.partida_origen else []
    return render(request, "catalogo_sap/material.html", {
        "m": m, "centros": m.centros.select_related("centro").order_by("centro__codigo"), "imagenes": imagenes,
        "puede_marcar_borrado": es_admin(request.user),
    })


def es_admin(usuario):
    return "ADMIN" in roles_de(usuario)


@login_required
@require_POST
def peticion_borrado(request, pk):
    """Solo ADMIN marca o quita la Petición de borrado de un material (pedido de Dave, 30-nov-2026).

    SQL:  UPDATE catalogo_sap_materialsap SET peticion_borrado = 'X' WHERE id = %s
    y un INSERT en el historial del material con el valor anterior y el nuevo.
    """
    if not es_admin(request.user):
        raise PermissionDenied("Solo ADMIN puede cambiar la Petición de borrado.")
    m = get_object_or_404(MaterialSAP, pk=pk, es_servicio=False)
    nuevo = request.POST.get("peticion_borrado", "").strip().upper()
    if nuevo not in ("", "X"):
        messages.error(request, "La Petición de borrado solo puede ser X o vacía.")
    elif nuevo == m.peticion_borrado:
        messages.info(request, "Sin cambios.")
    else:
        with transaction.atomic():
            antes = m.peticion_borrado
            m.peticion_borrado = nuevo
            m.save(update_fields=["peticion_borrado"])
            historial_material.borrado_admin(m, request.user, antes, nuevo)
        messages.success(request, "Petición de borrado " + ("marcada (X)." if nuevo else "quitada."))
    return redirect("catalogo_sap:material", pk=m.pk)


@login_required
def historial(request, pk):
    """Bitácora de un material o servicio: alta, ampliaciones y modificaciones, con folio y usuarios.

    SQL (una sola consulta gracias a select_related, que agrega los JOIN):
        SELECT h.*, sol.*, usr.* FROM catalogo_sap_historialmaterial h
        LEFT JOIN usuarios_usuario sol ON sol.id = h.solicitante_id
        LEFT JOIN usuarios_usuario usr ON usr.id = h.usuario_id
        WHERE h.material_id = %s ORDER BY h.fecha, h.id
    """
    m = get_object_or_404(MaterialSAP, pk=pk)
    exigir_catalogo(request.user, m.es_servicio)
    movimientos = m.historial.select_related("solicitante", "usuario").order_by("fecha", "id")
    return render(request, "catalogo_sap/historial.html", {"m": m, "movimientos": movimientos})


@login_required
def importar_txt(request):
    if not puede_importar(request.user):
        raise PermissionDenied("Importar el catálogo SAP es solo para ADMIN y DM.")
    if request.method == "POST":
        archivo = request.FILES.get("archivo")
        catalogo = request.POST.get("catalogo")
        if catalogo not in Importacion.Catalogo.values:
            messages.error(request, "Elige a qué catálogo va el archivo: materiales o servicios.")
        elif not archivo:
            messages.error(request, "Elige el archivo .txt.")
        else:
            try:
                imp = importar(archivo.file, archivo.name, request.user, catalogo)
            except ArchivoInvalido as e:
                messages.error(request, f"No se importó nada: {e}")
            else:
                actualizados = f"{imp.actualizados} actualizado(s), " if imp.actualizados else ""
                messages.success(request, f"Importación terminada: {imp.importados} renglón(es) importado(s), "
                                          f"{actualizados}{imp.errores} con error.")
                return redirect("catalogo_sap:importacion", pk=imp.pk)
    return render(request, "catalogo_sap/importar.html", {
        "historial": Importacion.objects.select_related("usuario")[:20],
        "catalogos": Importacion.Catalogo.choices,
        "columnas": COLUMNAS,
        "elegido": request.POST.get("catalogo") or request.GET.get("catalogo", ""),
    })


@login_required
def importacion(request, pk):
    if not puede_importar(request.user):
        raise PermissionDenied("Solo ADMIN y DM.")
    imp = get_object_or_404(Importacion.objects.select_related("usuario"), pk=pk)
    errores = Paginator(imp.detalle_errores.all(), 100).get_page(request.GET.get("pagina"))
    return render(request, "catalogo_sap/importacion.html", {"imp": imp, "errores": errores})


@login_required
def masiva(request, catalogo):
    """Modificación masiva directa al catálogo (solo DM y ADMIN; pedido de Dave, 30-nov-2026).

    GET  → la pantalla para pegar la tabla o subir el .txt.
    POST → revisa todo; si hay errores muestra SOLO los errores y no cambia nada. Si no hay,
           aplica todo y muestra cuántos cambios se hicieron, con el TXT para descargar.
    """
    from . import masiva as m

    if not puede_importar(request.user):
        raise PermissionDenied("La modificación masiva es solo para DM y ADMIN.")
    contexto = {"catalogo": catalogo, "es_servicios": catalogo == "servicios", "columnas": m.columnas(catalogo),
                "nombre_txt": m.NOMBRE_TXT[catalogo], "max_renglones": m.MAX_RENGLONES}
    if request.method == "POST":
        texto = request.POST.get("tabla", "")
        archivo = request.FILES.get("archivo")
        if archivo:
            crudo = archivo.read()
            try:
                texto = crudo.decode("utf-8-sig")
            except UnicodeDecodeError:
                texto = crudo.decode("cp1252", errors="replace")  # .txt guardado desde Excel en Windows
        contexto["tabla"] = request.POST.get("tabla", "")
        try:
            resultado = m.revisar(texto, catalogo)
        except m.ArchivoInvalido as e:
            messages.error(request, f"No se aplicó nada: {e}")
        else:
            contexto["resultado"] = resultado
            if not resultado.errores and resultado.cambios:
                contexto["aplicados"] = m.aplicar(resultado, request.user)
                contexto["txt"] = m.texto_txt(resultado, catalogo)
                contexto["tabla"] = ""
    return render(request, "catalogo_sap/masiva.html", contexto)
