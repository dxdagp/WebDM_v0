"""Pantallas de Cartas petición y de la tabla de dotaciones ZMMR109.

Quién entra (Dave, 14-dic-2026):
  - DM: registra, rechaza, exporta, marca aplicadas/regresadas e importa el TXT.
  - ADMIN y CONSULTA_CARTAS: solo consultan cartas y dotaciones.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from solicitudes.normalizar import texto_sap

from . import exportar, importar as importador, ocr, reglas
from .models import CAMPOS_DIAS, DIAS, Carta, Dotacion, Motivo, PartidaCarta

ROLES_VER = {"DM", "ADMIN", "CONSULTA_CARTAS"}
# Columnas angostas de la captura (casillas X y T/P).
CORTAS = ["fuera_servicio", *CAMPOS_DIAS, "reserva", "permanente", "bloquear", "alta"]
POR_PAGINA = 1000


def es_dm(usuario):
    return usuario.is_superuser or usuario.groups.filter(name="DM").exists()


def puede_ver(usuario):
    return usuario.is_superuser or usuario.groups.filter(name__in=ROLES_VER).exists()


def _exigir_dm(request):
    if not es_dm(request.user):
        raise PermissionDenied("Las cartas petición las registra solo Datos Maestros (DM).")


def _exigir_ver(request):
    if not puede_ver(request.user):
        raise PermissionDenied("No tienes acceso a Cartas petición.")


# --- Registrar ------------------------------------------------------------------------------------

def _cabecera(post):
    """Lee y valida los datos del memo. Devuelve (datos, errores)."""
    errores = {}
    datos = {
        "ticket": texto_sap(post.get("ticket"))[:30],
        "folio_memo": texto_sap(post.get("folio_memo"))[:40],
        "observaciones": post.get("observaciones", "").strip()[:2000],
    }
    if not datos["ticket"]:
        errores["ticket"] = "Escribe el número de ticket."
    fecha = parse_date(post.get("fecha_carta", ""))
    if not fecha:
        errores["fecha_carta"] = "Escribe la fecha de la carta."
    datos["fecha_carta"] = fecha
    motivo = Motivo.objects.filter(pk=post.get("motivo") or 0, activo=True).first() if str(post.get("motivo", "")).isdigit() else None
    if not motivo:
        errores["motivo"] = "Elige el motivo."
    datos["motivo"] = motivo
    return datos, errores


@login_required
def registrar(request):
    _exigir_dm(request)
    contexto = {"columnas": reglas.COLUMNAS, "motivos": Motivo.objects.filter(activo=True),
                "vacia": [(c, "", "") for c in reglas.CAMPOS_CAPTURA], "cortas": CORTAS,
                "url_leer_imagen": reverse("cartas:leer_imagen"),
                "renglones": [], "cabecera": {}, "errores_cabecera": {}, "max_renglones": reglas.MAX_RENGLONES}
    if request.method == "POST":
        cabecera, errores_cabecera = _cabecera(request.POST)
        renglones = reglas.renglones_de_post(request.POST)
        if not renglones:
            messages.error(request, "La carta no tiene renglones: pega o escribe al menos un económico.")
        elif len(renglones) > reglas.MAX_RENGLONES:
            messages.error(request, f"Máximo {reglas.MAX_RENGLONES} renglones por carta.")
        else:
            reglas.revisar(renglones)
            con_error = sum(1 for r in renglones if r.errores)
            if not con_error and not errores_cabecera:
                carta = reglas.guardar(cabecera, renglones, request.user)
                messages.success(request, f"Carta {carta.folio} registrada con {carta.partidas.count()} partida(s).")
                return redirect("cartas:detalle", pk=carta.pk)
            if con_error:
                messages.error(request, f"No se guardó: {con_error} renglón(es) con error. Corrígelos (en rojo) y vuelve a guardar.")
        contexto.update(renglones=renglones, cabecera=request.POST, errores_cabecera=errores_cabecera)
    contexto["filas"] = _filas_captura(contexto["renglones"])
    return render(request, "cartas/registrar.html", contexto)


def _filas_captura(renglones, vacias=10):
    """Para la plantilla: cada renglón como lista de celdas (campo, valor, error) + lo automático."""
    filas = [{
        "celdas": [(c, r.datos.get(c, ""), r.errores.get(c, "")) for c in reglas.CAMPOS_CAPTURA],
        "cambios": "" if r.errores else r.cambios, "error": r.errores.get(""),
    } for r in renglones]
    vacia = {"celdas": [(c, "", "") for c in reglas.CAMPOS_CAPTURA], "cambios": "", "error": ""}
    return filas + [vacia] * max(vacias - len(filas), 1)


MAX_IMAGEN = 15 * 1024 * 1024  # 15 MB


@login_required
@require_POST
def leer_imagen(request):
    """Lee la imagen de la carta (pegada con Ctrl+V o elegida) y devuelve los renglones en JSON.

    No guarda nada: el JavaScript llena la tabla de captura y DM la revisa antes de guardar.
    """
    _exigir_dm(request)
    imagen = request.FILES.get("imagen")
    if not imagen:
        return JsonResponse({"error": "No llegó ninguna imagen."}, status=400)
    if imagen.size > MAX_IMAGEN:
        return JsonResponse({"error": "La imagen pesa más de 15 MB."}, status=400)
    try:
        resultado = ocr.leer(imagen.read())
    except ocr.NoSePudoLeer as e:
        return JsonResponse({"error": str(e)}, status=400)
    resultado["avisos"] += _comparar_con_dotacion(resultado["renglones"])
    return JsonResponse(resultado)


def _comparar_con_dotacion(renglones):
    """Avisos cuando la Ruta o la Dotación leídas no son las de la tabla de dotaciones (espejo).

    El OCR a veces lee mal un número sin darse cuenta (95 -> 955, MTER0048 -> MTER0043). Si el
    económico ya está en la tabla, se compara: puede ser un error de lectura o un cambio que pide
    la carta, DM decide. Solo se compara si el económico tiene una sola Ruta y Dotación en la tabla.
    """
    en_tabla = {}
    for d in Dotacion.objects.filter(equipo__in=[r["equipo"] for r in renglones]):
        en_tabla.setdefault(d.equipo, set()).add((d.centro_coste, d.carga_maxima))
    rutas, dotaciones = [], []
    for r in renglones:
        valores = en_tabla.get(r["equipo"], set())
        if len(valores) != 1:
            continue
        ruta, carga = next(iter(valores))
        if r["centro_coste"] and ruta and r["centro_coste"] != ruta:
            rutas.append(f"{r['equipo']} (leí {r['centro_coste']}, la tabla tiene {ruta})")
        leida, _ = reglas.numero(r["carga_maxima"])
        if leida is not None and carga is not None and leida != carga:
            dotaciones.append(f"{r['equipo']} (leí {r['carga_maxima']}, la tabla tiene {carga.normalize():f})")
    avisos = []
    if rutas:
        avisos.append("Ruta distinta a la tabla de dotaciones: " + "; ".join(rutas) + ". ¿Error de lectura o cambio?")
    if dotaciones:
        avisos.append("Dotación distinta a la tabla de dotaciones: " + "; ".join(dotaciones)
                      + ". ¿Error de lectura o cambio?")
    return avisos


# --- Lista y detalle -------------------------------------------------------------------------------

FILTROS = [
    ("folio", "folio__icontains", "Folio"),
    ("ticket", "ticket__icontains", "Ticket"),
    ("folio_memo", "folio_memo__icontains", "Folio memo"),
    ("motivo", "motivo__nombre__icontains", "Motivo"),
    ("estado", "estado__icontains", "Estado"),
    ("equipo", "partidas__dotacion__equipo__icontains", "Económico"),
]


def _cartas_filtradas(request):
    cartas = Carta.objects.select_related("motivo", "registrada_por")
    valores = {}
    for nombre, busqueda, _ in FILTROS:
        valor = request.GET.get(nombre, "").strip()
        valores[nombre] = valor
        if valor:
            cartas = cartas.filter(**{busqueda: valor})
    for nombre, busqueda in (("desde", "registrada__date__gte"), ("hasta", "registrada__date__lte")):
        valores[nombre] = request.GET.get(nombre, "")
        fecha = parse_date(valores[nombre])
        if fecha:
            cartas = cartas.filter(**{busqueda: fecha})
    return cartas.annotate(n_partidas=Count("partidas", distinct=True)).order_by("-registrada", "-id"), valores


@login_required
def lista(request):
    _exigir_ver(request)
    cartas, valores = _cartas_filtradas(request)
    filtros = request.GET.copy()
    filtros.pop("pagina", None)
    return render(request, "cartas/lista.html", {
        "pagina": Paginator(cartas, POR_PAGINA).get_page(request.GET.get("pagina")),
        "filtros": FILTROS, "valores": valores, "filtros_url": filtros.urlencode(), "es_dm": es_dm(request.user),
    })


@login_required
def detalle(request, pk):
    _exigir_ver(request)
    carta = get_object_or_404(Carta.objects.select_related("motivo", "registrada_por"), pk=pk)
    partidas = carta.partidas.select_related("dotacion__combustible", "sustituye_a", "reemplazada_por__carta")
    return render(request, "cartas/detalle.html", {
        "carta": carta, "partidas": partidas, "es_dm": es_dm(request.user),
        "hay_pendientes": partidas.filter(estado=PartidaCarta.Estado.PENDIENTE).exists(),
        "hay_por_regresar": reglas.por_regresar([carta]).exists(),
    })


def _cartas_elegidas(datos):
    ids = [i for i in datos.getlist("cartas") if str(i).isdigit()]
    return list(Carta.objects.filter(pk__in=ids))


@login_required
def exportar_sap(request):
    """Renglones listos para ZMMR109: tipo=aplicar (pendientes) o tipo=regresar (temporales aplicadas)."""
    _exigir_dm(request)
    cartas = _cartas_elegidas(request.GET)
    # Desde la lista llega exportar=aplicar-txt (un botón solo manda un valor); desde el detalle, tipo y formato.
    tipo, _, formato = request.GET.get("exportar", "").partition("-")
    tipo = tipo or request.GET.get("tipo")
    formato = formato or request.GET.get("formato")
    tipo = "regresar" if tipo == "regresar" else "aplicar"
    formato = formato if formato in exportar.FORMATOS else "txt"
    nombre = "zmmr109-regresar" if tipo == "regresar" else "zmmr109-aplicar"
    return exportar.respuesta(formato, reglas.ENCABEZADOS_SAP, reglas.filas_sap(cartas, tipo), nombre)


@login_required
@require_POST
def acciones(request):
    """Marcar aplicadas en SAP o regresadas a la normalidad (una o varias cartas)."""
    _exigir_dm(request)
    cartas = _cartas_elegidas(request.POST)
    accion = request.POST.get("accion")
    if not cartas:
        messages.error(request, "Elige al menos una carta.")
    elif accion == "aplicadas":
        n = reglas.marcar_aplicadas(cartas, request.user)
        messages.success(request, f"{n} partida(s) marcadas como aplicadas en SAP.")
    elif accion == "regresadas":
        n = reglas.marcar_regresadas(cartas)
        messages.success(request, f"{n} partida(s) temporales regresadas a la normalidad.")
    destino = request.POST.get("volver")
    if destino and destino.startswith("/cartas/"):
        return redirect(destino)
    return redirect("cartas:lista")


@login_required
@require_POST
def rechazar(request, pk):
    _exigir_dm(request)
    carta = get_object_or_404(Carta, pk=pk)
    motivo = request.POST.get("motivo_rechazo", "").strip()
    numeros = [int(n) for n in request.POST.getlist("partidas") if n.isdigit()]
    if not motivo:
        messages.error(request, "Escribe el motivo del rechazo.")
    elif request.POST.get("todo") != "1" and not numeros:
        messages.error(request, "Marca las partidas a rechazar, o usa Rechazar carta completa.")
    else:
        n = reglas.rechazar(carta, [] if request.POST.get("todo") == "1" else numeros, motivo)
        messages.success(request, f"{n} partida(s) rechazadas.")
    return redirect("cartas:detalle", pk=carta.pk)


# --- Tabla de dotaciones ----------------------------------------------------------------------------

COLUMNAS_DOTACION = [
    ("centro", "centro__icontains", "Centro"),
    ("equipo", "equipo__icontains", "Económico"),
    ("material", "combustible__codigo__icontains", "Material"),
    ("descripcion", "combustible__descripcion__icontains", "Combustible"),
    ("centro_coste", "centro_coste__icontains", "Centro de coste"),
    ("carga_maxima", None, "Carga máxima"),
    ("fuera_servicio", None, "F. serv."),
    *[(campo, None, corto) for campo, corto, _ in DIAS],
    ("reserva", None, "Reserva"),
]


def _fila_dotacion(d):
    v = reglas.a_texto(d.valores())
    return [d.centro, d.equipo, d.combustible.codigo, d.combustible.descripcion, v["centro_coste"], v["carga_maxima"],
            v["fuera_servicio"], *[v[dia] for dia in CAMPOS_DIAS], v["reserva"]]


@login_required
def dotacion(request):
    _exigir_ver(request)
    filas = Dotacion.objects.select_related("combustible")
    columnas = []
    for nombre, busqueda, titulo in COLUMNAS_DOTACION:
        valor = request.GET.get(nombre, "").strip()
        if busqueda and valor:
            filas = filas.filter(**{busqueda: valor})
        columnas.append({"nombre": nombre, "titulo": titulo, "filtra": bool(busqueda), "valor": valor})
    formato = request.GET.get("exportar")
    if formato in exportar.FORMATOS:
        return exportar.respuesta(formato, [c[2] for c in COLUMNAS_DOTACION], (_fila_dotacion(d) for d in filas), "dotaciones")
    filtros = request.GET.copy()
    filtros.pop("pagina", None)
    filtros.pop("exportar", None)
    pagina = Paginator(filas, POR_PAGINA).get_page(request.GET.get("pagina"))
    return render(request, "cartas/dotacion.html", {
        "columnas": columnas, "pagina": pagina, "filas": [(d, _fila_dotacion(d)) for d in pagina],
        "filtros_url": filtros.urlencode(), "es_dm": es_dm(request.user), "total": pagina.paginator.count,
    })


@login_required
def historial(request, pk):
    _exigir_ver(request)
    d = get_object_or_404(Dotacion.objects.select_related("combustible"), pk=pk)
    movimientos = d.historial.select_related("usuario", "carta")
    partidas = d.partidas.select_related("carta").order_by("-carta__registrada", "-numero")[:200]
    return render(request, "cartas/historial.html", {"d": d, "movimientos": movimientos, "partidas": partidas})


@login_required
def importar_txt(request):
    _exigir_dm(request)
    contexto = {"encabezados": importador.ENCABEZADOS}
    if request.method == "POST":
        archivo = request.FILES.get("archivo")
        if not archivo:
            messages.error(request, "Elige el archivo .txt descargado de ZMMR109.")
        else:
            crudo = archivo.read()
            try:
                texto = crudo.decode("utf-8-sig")
            except UnicodeDecodeError:
                texto = crudo.decode("cp1252", errors="replace")  # TXT de SAP GUI en Windows
            try:
                contexto["resultado"] = importador.importar(texto, request.user)
            except importador.ArchivoInvalido as e:
                messages.error(request, f"No se importó nada: {e}")
    return render(request, "cartas/importar.html", contexto)
