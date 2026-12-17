"""Importar el TXT que se descarga de la transacción ZMMR109 a la tabla espejo (Dotación).

El archivo puede venir separado por tabuladores (Excel, "Hoja de cálculo") o por barras | (formato
"no convertido" de SAP). Las columnas se reconocen por su ENCABEZADO, en cualquier orden, con
varios nombres posibles (por ejemplo Equipo, Económico o EQUNR). Las líneas de guiones se ignoran.

Para cada renglón:
  - Si la llave (Centro + Equipo + Material) no existe, se crea.
  - Si existe y algo cambió, se actualiza y queda en el historial.
  - Si el equipo tiene una partida TEMPORAL aplicada sin regresar, NO se toca: el TXT trae el valor
    temporal de SAP, no el normal.
Un renglón con error no detiene a los demás; al final se muestra la lista de errores.
"""

from dataclasses import dataclass, field

from django.db import transaction

from solicitudes.normalizar import texto_sap

from .models import CASILLAS, Dotacion, HistorialDotacion, PartidaCarta
from .reglas import combustible, numero

MAX_RENGLONES = 100_000

# campo -> nombres de encabezado aceptados (ya en mayúsculas, sin acentos, espacios ni signos)
ENCABEZADOS = {
    "centro": ["CENTRO", "CE", "CEN", "WERKS", "IWERK", "CENTROPLANIFICACION", "CENTRODEPLANIFICACION", "CEPL", "CENTROPLAN"],
    "equipo": ["EQUIPO", "ECONOMICO", "NOECONOMICO", "EQUNR", "EQUIPOECONOMICO"],
    "material": ["MATERIAL", "MATNR", "COMBUSTIBLE", "TIPODECOMBUSTIBLE", "TIPOCOMBUSTIBLE"],
    "centro_coste": ["CENTRODECOSTE", "CENTROCOSTE", "CECO", "KOSTL", "RUTA", "CENTRODECOSTO", "CENTROCOSTO"],
    "carga_maxima": ["CARGAMAXIMA", "CARGAMAX", "CARGA", "DOTACION", "LITROS"],
    "fuera_servicio": ["FUERADESERVICIO", "FUERASERVICIO", "FS", "FSERV"],
    "lunes": ["LUNES", "LU"],
    "martes": ["MARTES", "MA"],
    "miercoles": ["MIERCOLES", "MI"],
    "jueves": ["JUEVES", "JU"],
    "viernes": ["VIERNES", "VI"],
    "sabado": ["SABADO", "SA"],
    "domingo": ["DOMINGO", "DO"],
    "reserva": ["RESERVA", "RES"],
}
OBLIGATORIAS = ["centro", "equipo", "material", "centro_coste", "carga_maxima"]


class ArchivoInvalido(Exception):
    pass


@dataclass
class Resultado:
    creados: int = 0
    actualizados: int = 0
    sin_cambio: int = 0
    con_temporal: list = field(default_factory=list)  # equipos que no se tocaron
    errores: list = field(default_factory=list)  # (línea, equipo, mensaje)


def _clave(texto):
    return "".join(ch for ch in texto_sap(texto) if ch.isalnum())


def _celdas(linea, separador):
    partes = linea.split(separador)
    if separador == "|":  # "|CENTRO|EQUIPO|" trae una celda vacía al principio y al final
        partes = partes[1:-1] if linea.startswith("|") and linea.endswith("|") else partes
    return [p.strip() for p in partes]


def leer(texto):
    """Del texto a (columnas, renglones). Lanza ArchivoInvalido si no reconoce el encabezado."""
    lineas = [ln.rstrip("\r") for ln in texto.split("\n")]
    lineas = [ln for ln in lineas if ln.strip() and not set(ln.strip()) <= set("-|+ ")]
    if not lineas:
        raise ArchivoInvalido("El archivo está vacío.")
    separador = "\t" if "\t" in lineas[0] else "|" if "|" in lineas[0] else ";" if ";" in lineas[0] else None
    if not separador:
        raise ArchivoInvalido("No encontré columnas: el archivo debe venir separado por tabuladores o por |.")
    encabezado = [_clave(c) for c in _celdas(lineas[0], separador)]
    posicion = {}
    for campo, nombres in ENCABEZADOS.items():
        for i, titulo in enumerate(encabezado):
            if titulo in nombres and campo not in posicion:
                posicion[campo] = i
    faltan = [c for c in OBLIGATORIAS if c not in posicion]
    if faltan:
        raise ArchivoInvalido("Faltan columnas en el encabezado: " + ", ".join(faltan) + ".")
    if len(lineas) - 1 > MAX_RENGLONES:
        raise ArchivoInvalido(f"Máximo {MAX_RENGLONES} renglones por archivo.")
    renglones = []
    for n, linea in enumerate(lineas[1:], start=2):
        celdas = _celdas(linea, separador)
        renglones.append((n, {campo: (celdas[i] if i < len(celdas) else "") for campo, i in posicion.items()}))
    return posicion, renglones


def _casilla(valor):
    t = texto_sap(valor)
    if t in ("", "0", "NO"):
        return False, None
    if t in ("X", "1", "SI"):
        return True, None
    return None, f"'{valor}' no es una casilla (X o vacío)."


@transaction.atomic
def importar(texto, usuario):
    _, renglones = leer(texto)
    r = Resultado()
    # Equipos con un temporal aplicado sin regresar: su valor en SAP NO es el normal.
    con_temporal = set(PartidaCarta.objects.filter(
        estado=PartidaCarta.Estado.APLICADA, duracion=PartidaCarta.Duracion.TEMPORAL).values_list("dotacion_id", flat=True))
    existentes = {(d.centro, d.equipo, d.combustible_id): d for d in Dotacion.objects.all()}
    vistos = set()
    for linea, celdas in renglones:
        centro, equipo = texto_sap(celdas["centro"]), texto_sap(celdas["equipo"])
        comb, error = combustible(celdas["material"])
        errores = [error] if error else []
        if not centro or len(centro) > 4:
            errores.append("Centro vacío o de más de 4 caracteres.")
        if not equipo or len(equipo) > 30:
            errores.append("Equipo vacío o de más de 30 caracteres.")
        ceco = texto_sap(celdas["centro_coste"])
        if len(ceco) > 10:
            errores.append("Centro de coste de más de 10 caracteres.")
        carga, error = numero(celdas["carga_maxima"])
        if error or carga is None:
            errores.append(error or "Carga máxima vacía.")
        valores = {"centro_coste": ceco, "carga_maxima": f"{carga:.3f}" if carga is not None else ""}
        for campo in CASILLAS:
            valores[campo], error = _casilla(celdas.get(campo, ""))
            if error:
                errores.append(f"{campo}: {error}")
        if errores:
            r.errores.append((linea, equipo, " ".join(errores)))
            continue
        llave = (centro, equipo, comb.pk)
        if llave in vistos:
            r.errores.append((linea, equipo, "Renglón repetido en el archivo (misma llave Centro + Equipo + Material)."))
            continue
        vistos.add(llave)
        d = existentes.get(llave)
        if d is None:
            d = Dotacion.objects.create(centro=centro, equipo=equipo, combustible=comb, origen=Dotacion.Origen.IMPORTACION,
                                        **{**valores, "carga_maxima": carga})
            HistorialDotacion.objects.create(dotacion=d, usuario=usuario, origen=HistorialDotacion.Origen.IMPORTACION,
                                             antes=None, despues=d.valores())
            r.creados += 1
            continue
        if d.pk in con_temporal:
            r.con_temporal.append(f"{centro} {equipo}")
            continue
        antes = d.valores()
        nuevo = {**valores, "carga_maxima": f"{carga:.3f}"}
        if antes == nuevo:
            r.sin_cambio += 1
            continue
        for campo, valor in valores.items():
            setattr(d, campo, carga if campo == "carga_maxima" else valor)
        d.save()
        HistorialDotacion.objects.create(dotacion=d, usuario=usuario, origen=HistorialDotacion.Origen.IMPORTACION,
                                         antes=antes, despues=nuevo)
        r.actualizados += 1
    return r
