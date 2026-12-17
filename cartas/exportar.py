"""Exportar una tabla: portapapeles (texto con tabuladores), .txt o Excel (.xlsx), todo como texto.

Igual que el Exportar del catálogo (catalogo_sap/exportar.py), pero para cualquier lista de renglones.
"""

import io

from django.http import HttpResponse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font

FORMATOS = ("portapapeles", "txt", "xlsx")


def _limpio(valor):
    return str(valor if valor is not None else "").replace("\t", " ").replace("\r", " ").replace("\n", " ")


def respuesta(formato, encabezados, filas, nombre):
    nombre = f"{nombre}-{timezone.localtime():%Y%m%d-%H%M}"
    filas = list(filas)
    if formato in ("portapapeles", "txt"):
        texto = "\r\n".join("\t".join(_limpio(v) for v in fila) for fila in [encabezados, *filas]) + "\r\n"
        if formato == "portapapeles":
            return HttpResponse(texto, content_type="text/plain; charset=utf-8")
        r = HttpResponse("﻿" + texto, content_type="text/plain; charset=utf-8")  # BOM: Excel reconoce UTF-8
        r["Content-Disposition"] = f'attachment; filename="{nombre}.txt"'
        return r
    libro = Workbook(write_only=True)
    hoja = libro.create_sheet("Datos")
    hoja.freeze_panes = "A2"
    titulos = []
    for t in encabezados:
        celda = WriteOnlyCell(hoja, value=t)
        celda.font = Font(bold=True)
        titulos.append(celda)
    hoja.append(titulos)
    for fila in filas:
        hoja.append([_limpio(v) for v in fila])  # todo como texto: Excel no le quita ceros a un código
    salida = io.BytesIO()
    libro.save(salida)
    r = HttpResponse(salida.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    r["Content-Disposition"] = f'attachment; filename="{nombre}.xlsx"'
    return r
