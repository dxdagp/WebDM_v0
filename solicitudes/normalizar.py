"""Normalización de texto para SAP: MAYÚSCULAS y sin acentos (Revisión 3, sección 7.2).

Ejemplo: "  Filtro de  aire óptimo " -> "FILTRO DE AIRE OPTIMO"
"""

import unicodedata


def texto_sap(valor):
    """Convierte a mayúsculas, quita acentos y deja un solo espacio entre palabras.

    Cómo se quitan los acentos: la forma NFD de Unicode separa cada letra de
    su acento ("Ó" se vuelve "O" + "◌́"). Luego descartamos los caracteres de
    categoría "Mn" (marcas que se combinan con la letra anterior).

    La Ñ se conserva: no es una letra acentuada sino una letra propia del
    español, y SAP la acepta (confirmado por Dave el 27-nov-2026).
    """
    if valor is None:
        return ""
    texto = " ".join(str(valor).split()).upper()  # split() sin argumentos también quita tabuladores y saltos
    texto = texto.replace("Ñ", "\0")  # protege la Ñ con un carácter temporal
    sin_acentos = "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")
    return sin_acentos.replace("\0", "Ñ")


# --- Año modelo: un año o un rango (pedido de Dave, 10-dic-2026) -----------------------------------
# Se guarda como texto: "2024" o "2021-2026" (sin espacios, como lo eligió Dave; así se exporta a SAP).
# Al capturar se acepta "2021 - 2026", "2021 -2026" o "2021–2026" (guion largo de Word/Excel) y se
# deja como "2021-2026". Un rango de un solo año ("2024-2024") se guarda como "2024".
ANIO_MIN, ANIO_MAX = 1900, 2100
ANIO_MODELO_LARGO = 9  # "2021-2026"
ERROR_ANIO_MODELO = "Escribe un año (2024) o un rango (2021-2026), de 1900 a 2100."


def anio_modelo(valor):
    """Valida y normaliza el año modelo. Devuelve (texto_normalizado, mensaje_de_error_o_None).

    Pasos:
      1. Quita espacios y cambia guiones largos (– —) por "-".
      2. Parte por el guion: 1 pedazo = un año; 2 pedazos = rango.
      3. Cada pedazo: 4 dígitos entre 1900 y 2100.
      4. En un rango, el inicio no puede ser mayor que el fin.
    """
    texto = "".join(str(valor or "").split()).replace("–", "-").replace("—", "-")
    if not texto:
        return "", None
    partes = texto.split("-")
    if len(partes) > 2 or not all(len(p) == 4 and p.isdigit() and ANIO_MIN <= int(p) <= ANIO_MAX for p in partes):
        return texto, ERROR_ANIO_MODELO
    if len(partes) == 2:
        inicio, fin = partes
        if int(inicio) > int(fin):
            return texto, f"El año inicial ({inicio}) es mayor que el final ({fin})."
        if inicio == fin:
            return inicio, None
    return texto, None
