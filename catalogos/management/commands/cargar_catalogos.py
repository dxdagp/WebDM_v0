"""Comando `python manage.py cargar_catalogos <catalogo> <archivo>`: carga masiva de catálogos.

Sirve para llenar de una vez, desde un archivo hecho en Excel, los catálogos que
en el portal se capturan uno por uno (Administración de Django):

    centros           CENTRO, NOMBRE, CEBE
    grupos_articulos  CODIGO, DESCRIPCION
    grupos_compras    CENTRO, CODIGO, DESCRIPCION, PREDETERMINADO (X o vacío)

El Centro Beneficio (CeBe) NO es una tabla aparte: es una columna del Centro
(cada Centro tiene exactamente un CeBe), por eso viene en el archivo de centros.

Reglas:
- Primer renglón = encabezados (en cualquier orden, sin importar mayúsculas).
- Separado por tabuladores (TXT de Excel) o por comas / punto y coma (CSV).
- Codificación: UTF-8 (con o sin BOM), UTF-16 ("Texto Unicode" de Excel) o
  Windows-1252 ("Texto delimitado por tabulaciones" de Excel). La Ñ funciona en las tres.
- Los códigos se guardan en MAYÚSCULAS y sin espacios sobrantes.
- Si el código ya existe se ACTUALIZA (nombre/descripción/CeBe/predeterminado);
  si no existe se CREA activo. Nunca se borra nada. Por eso se puede correr varias veces.
- TODO O NADA: si un solo renglón tiene error, no se guarda ningún renglón.
- Con --prueba valida y dice qué haría, pero no guarda nada.
"""

import csv
import io
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from catalogos.models import Centro, GrupoArticulos, GrupoCompras

# Columnas de cada catálogo y su largo máximo (el mismo de models.py).
CATALOGOS = {
    "centros": {"CENTRO": 4, "NOMBRE": 100, "CEBE": 20},
    "grupos_articulos": {"CODIGO": 20, "DESCRIPCION": 100},
    "grupos_compras": {"CENTRO": 4, "CODIGO": 20, "DESCRIPCION": 100, "PREDETERMINADO": 1},
}
# Columnas que pueden faltar o venir vacías.
OPCIONALES = {"grupos_compras": {"DESCRIPCION", "PREDETERMINADO"}}
# Columnas que son códigos: se pasan a mayúsculas.
CODIGOS = {"CENTRO", "CEBE", "CODIGO", "PREDETERMINADO"}


def decodificar(datos):
    """Convierte los bytes del archivo a texto probando las codificaciones que produce Excel."""
    if datos.startswith((b"\xff\xfe", b"\xfe\xff")):  # BOM de UTF-16 ("Texto Unicode")
        return datos.decode("utf-16")
    try:
        return datos.decode("utf-8-sig")  # UTF-8 con o sin BOM
    except UnicodeDecodeError:
        return datos.decode("cp1252")  # ANSI de Windows en español


def leer(texto, catalogo):
    """Devuelve [(número de línea, {COLUMNA: valor}), ...]."""
    primera = texto.split("\n", 1)[0]
    separador = max(["\t", ";", ","], key=primera.count)  # el que más aparece en los encabezados
    lector = csv.reader(io.StringIO(texto, newline=""), delimiter=separador)
    try:
        encabezados = [h.strip().upper() for h in next(lector)]
    except StopIteration:
        raise CommandError("El archivo está vacío.")
    columnas = CATALOGOS[catalogo]
    faltan = [c for c in columnas if c not in encabezados and c not in OPCIONALES.get(catalogo, set())]
    if faltan:
        raise CommandError(
            f"Faltan columnas: {', '.join(faltan)}. Encabezados leídos: {encabezados}. "
            f"Se esperaban: {', '.join(columnas)}."
        )
    renglones = []
    for linea, valores in enumerate(lector, start=2):
        if not any(v.strip() for v in valores):
            continue  # renglón en blanco (Excel a veces deja algunos al final)
        fila = {}
        for col in columnas:
            i = encabezados.index(col) if col in encabezados else None
            valor = " ".join(valores[i].split()) if i is not None and i < len(valores) else ""
            fila[col] = valor.upper() if col in CODIGOS else valor
        renglones.append((linea, fila))
    return renglones


def validar(renglones, catalogo):
    """Lista de errores "Línea N: ..." (vacía si todo está bien)."""
    columnas = CATALOGOS[catalogo]
    obligatorias = [c for c in columnas if c not in OPCIONALES.get(catalogo, set())]
    errores, vistos, predeterminados = [], {}, {}
    centros = set(Centro.objects.values_list("codigo", flat=True)) if catalogo == "grupos_compras" else set()
    for linea, fila in renglones:
        for col in obligatorias:
            if not fila[col]:
                errores.append(f"Línea {linea}: {col} está vacío.")
        for col, largo in columnas.items():
            if len(fila[col]) > largo:
                errores.append(f"Línea {linea}: {col} '{fila[col]}' pasa de {largo} caracteres.")
        if catalogo == "grupos_compras":
            if fila["CENTRO"] and fila["CENTRO"] not in centros:
                errores.append(f"Línea {linea}: el Centro '{fila['CENTRO']}' no existe; carga primero los centros.")
            if fila["PREDETERMINADO"] not in ("", "X"):
                errores.append(f"Línea {linea}: PREDETERMINADO debe ser X o vacío.")
            elif fila["PREDETERMINADO"] == "X":
                if fila["CENTRO"] in predeterminados:
                    errores.append(f"Línea {linea}: el Centro {fila['CENTRO']} ya tiene predeterminado "
                                   f"en la línea {predeterminados[fila['CENTRO']]}; solo puede haber uno.")
                predeterminados.setdefault(fila["CENTRO"], linea)
            llave = (fila["CENTRO"], fila["CODIGO"])
        else:
            llave = fila["CENTRO"] if catalogo == "centros" else fila["CODIGO"]
        if llave in vistos:
            errores.append(f"Línea {linea}: {llave} está repetido (ya viene en la línea {vistos[llave]}).")
        vistos.setdefault(llave, linea)
    return errores


def guardar(renglones, catalogo):
    """Crea o actualiza cada renglón. Devuelve (creados, actualizados)."""
    creados = actualizados = 0
    if catalogo == "grupos_compras":
        centros = {c.codigo: c for c in Centro.objects.all()}
        # Primero se quita el predeterminado anterior de los centros que traen uno nuevo; si no,
        # el índice único "un predeterminado por centro" de PostgreSQL rechazaría el cambio.
        nuevos = {fila["CENTRO"] for _, fila in renglones if fila["PREDETERMINADO"] == "X"}
        GrupoCompras.objects.filter(centro__codigo__in=nuevos, predeterminado=True).update(predeterminado=False)
    for _, fila in renglones:
        if catalogo == "centros":
            _, nuevo = Centro.objects.update_or_create(
                codigo=fila["CENTRO"], defaults={"nombre": fila["NOMBRE"], "centro_beneficio": fila["CEBE"]})
        elif catalogo == "grupos_articulos":
            _, nuevo = GrupoArticulos.objects.update_or_create(
                codigo=fila["CODIGO"], defaults={"descripcion": fila["DESCRIPCION"]})
        else:
            _, nuevo = GrupoCompras.objects.update_or_create(
                centro=centros[fila["CENTRO"]], codigo=fila["CODIGO"],
                defaults={"descripcion": fila["DESCRIPCION"], "predeterminado": fila["PREDETERMINADO"] == "X"})
        creados += nuevo
        actualizados += not nuevo
    return creados, actualizados


class Command(BaseCommand):
    help = "Carga masiva de centros, grupos de artículos o grupos de compras desde un TXT/CSV de Excel."

    def add_arguments(self, parser):
        parser.add_argument("catalogo", choices=sorted(CATALOGOS))
        parser.add_argument("archivo")
        parser.add_argument("--prueba", action="store_true", help="Valida y cuenta, pero no guarda nada.")

    def handle(self, *args, catalogo, archivo, prueba, **opciones):
        ruta = Path(archivo)
        if not ruta.is_file():
            raise CommandError(f"No encuentro el archivo {ruta}.")
        renglones = leer(decodificar(ruta.read_bytes()), catalogo)
        if not renglones:
            raise CommandError("El archivo solo tiene encabezados.")
        errores = validar(renglones, catalogo)
        if errores:
            for e in errores:
                self.stderr.write(e)
            raise CommandError(f"{len(errores)} error(es). No se guardó nada.")
        # transaction.atomic = BEGIN ... COMMIT. Si algo falla adentro, PostgreSQL hace ROLLBACK de todo.
        with transaction.atomic():
            creados, actualizados = guardar(renglones, catalogo)
            if prueba:
                transaction.set_rollback(True)  # en modo prueba: ROLLBACK aunque todo salió bien
        if prueba:
            msg = f"PRUEBA (no se guardó nada): se crearían {creados} y se actualizarían {actualizados}."
        else:
            msg = f"Listo: {creados} creados y {actualizados} actualizados."
        self.stdout.write(self.style.SUCCESS(f"{catalogo}: {len(renglones)} renglones leídos. {msg}"))
