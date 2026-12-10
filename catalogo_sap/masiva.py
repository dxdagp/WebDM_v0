"""Modificación masiva del catálogo, directa y sin flujo (pedido de Dave, 30-nov-2026).

Solo DM y ADMIN. Lo que definió Dave:

    - Cambia el catálogo de WebDM DIRECTO: sin solicitud, sin folio, sin validación de VAL_MAT.
    - Se pega una tabla desde Excel (o se sube un .txt) con el mismo formato que Mod_Mat.txt / Mod_Ser.txt:
          Materiales: Material | Centro | Descripción técnica | Grupo de artículos | … | Almacén | CeBe
          Servicios:  Servicio | Descripción técnica | Grupo de artículos
      Celda vacía = ese dato no se toca.
    - NO hay vista previa de "valor anterior → valor nuevo". Al Ejecutar se revisa todo:
          * si hay errores, se muestran SOLO los errores y no se aplica nada;
          * si no hay errores, se aplica todo de una vez (una transacción) y cada cambio queda en el
            Historial del material (HistorialMaterial, tipo Modificación, folio "MASIVA").
    - Al terminar se puede descargar el TXT de lo aplicado, por si se carga en SAP.
    - Materiales también cambian Status y Petición de borrado (Dave, 30-nov-2026). El Centro NO se modifica:
      es solo la llave que dice a qué Centro aplica el Status (y grupo de compras, almacén, CeBe).
          Status:              ZB = bloquear, LIBRE = desbloquear. Centro vacío = en TODOS los Centros del material.
          Petición de borrado: X = marcar,    LIBRE = quitar. Es del material (no usa Centro).
      Se escribe LIBRE porque la celda vacía significa "no se toca" (igual que el filtro del catálogo).

Las reglas de cada dato (catálogos, 40 caracteres, año de 4 dígitos, mayúsculas sin acentos con Ñ)
son las mismas de MOD_ZRA / MOD_ZSA: se reutilizan de solicitudes/modificacion.py.
"""

from dataclasses import dataclass, field

from django.conf import settings
from django.db import transaction

from catalogos.models import Centro
from solicitudes.models import Flujo
from solicitudes.modificacion import ATRIBUTO, POR_CENTRO, C, campos_de, columnas_txt, normalizar, precargar, valor_actual
from solicitudes.normalizar import texto_sap

from .models import HistorialMaterial, MaterialCentro, MaterialSAP

FOLIO = "MASIVA"
MAX_RENGLONES = settings.MAX_PARTIDAS
FLUJO = {"materiales": Flujo.MOD_ZRA, "servicios": Flujo.MOD_ZSA}
NOMBRE_TXT = {"materiales": "Mod_Mat.txt", "servicios": "Mod_Ser.txt"}


# Datos que no son de MOD_ZRA (no están en DetalleModificacion.Campo): solo en la masiva de materiales.
STATUS, BORRADO = "STATUS", "BORRADO"
EXTRA = {STATUS: ("Status", "status", "ZB"), BORRADO: ("Petición de borrado", "peticion_borrado", "X")}
LIBRE = "LIBRE"


def etiqueta(dato):
    return EXTRA[dato][0] if dato in EXTRA else C(dato).label


def atributo(dato):
    return EXTRA[dato][1] if dato in EXTRA else ATRIBUTO[dato]


def datos_de(catalogo):
    """Los datos que se pueden cambiar, en el orden de las columnas."""
    datos = list(campos_de(FLUJO[catalogo], masiva=True))
    return datos if catalogo == "servicios" else datos + [STATUS, BORRADO]


class ArchivoInvalido(Exception):
    """El texto no se puede leer como tabla (sin renglones, columnas desconocidas, demasiados renglones)."""


@dataclass
class Cambio:
    linea: int
    codigo: str
    centro: str
    campo: str           # valor de DetalleModificacion.Campo
    nuevo: str
    destino: object      # MaterialSAP (dato general) o MaterialCentro (dato por Centro)
    material: MaterialSAP


@dataclass
class Resultado:
    errores: list = field(default_factory=list)   # [(línea, código, mensaje)]
    cambios: list = field(default_factory=list)   # [Cambio] que sí cambian algo
    sin_cambio: int = 0                          # celdas con el mismo valor que ya tiene el catálogo
    renglones: int = 0


def _llave(texto):
    """Encabezado comparable: "Descripción técnica" == "DESCRIPCION TECNICA" == "descripcion  tecnica"."""
    return texto_sap(texto).replace(".", "")


def columnas(catalogo):
    """Encabezados esperados, en orden: los del TXT de MOD_ZRA / MOD_ZSA; en materiales, más Centro
    (que la solicitud MOD_ZRA ya no lleva desde el 10-dic-2026) y sus datos por Centro."""
    extra = [] if catalogo == "servicios" else [EXTRA[STATUS][0], EXTRA[BORRADO][0]]
    return columnas_txt(FLUJO[catalogo], masiva=True) + extra


def leer(texto, catalogo):
    """Convierte el texto pegado en [(número de línea, {columna: valor})].

    El primer renglón puede ser el encabezado (las columnas pueden venir en cualquier orden)
    o ya un dato: si su primera celda son 6 dígitos, se asume el orden de columnas() sin encabezado.
    """
    lineas = [(n, linea.rstrip("\r")) for n, linea in enumerate(texto.split("\n"), start=1)]
    lineas = [(n, linea) for n, linea in lineas if linea.strip()]
    if not lineas:
        raise ArchivoInvalido("No hay renglones. Pega la tabla con su encabezado.")
    esperadas = columnas(catalogo)
    primera = lineas[0][1].split("\t")
    if primera[0].strip().isdigit():
        orden = esperadas  # sin encabezado
    else:
        por_llave = {_llave(c): c for c in esperadas}
        # "Código SAP" o "Codigo" también valen para la primera columna.
        por_llave.update({"CODIGO SAP": esperadas[0], "CODIGO": esperadas[0], "CODIGO_SAP": esperadas[0]})
        orden = []
        for celda in primera:
            if not celda.strip():
                orden.append(None)  # columna sin título: se ignora
                continue
            if _llave(celda) not in por_llave:
                raise ArchivoInvalido(f"Columna desconocida: «{celda.strip()}». Usa: {' | '.join(esperadas)}.")
            orden.append(por_llave[_llave(celda)])
        if esperadas[0] not in orden:
            raise ArchivoInvalido(f"Falta la columna {esperadas[0]}.")
        lineas = lineas[1:]
    if len(lineas) > MAX_RENGLONES:
        raise ArchivoInvalido(f"Máximo {MAX_RENGLONES} renglones por ejecución; trae {len(lineas)}. Divide el archivo.")
    filas = []
    for n, linea in lineas:
        celdas = linea.split("\t")
        filas.append((n, {col: (celdas[i].strip() if i < len(celdas) else "") for i, col in enumerate(orden) if col}))
    return filas


def revisar(texto, catalogo):
    """Valida TODO sin escribir nada. Devuelve un Resultado con errores y los cambios a aplicar."""
    flujo = FLUJO[catalogo]
    servicio = catalogo == "servicios"
    filas = leer(texto, catalogo)
    datos = datos_de(catalogo)
    etiqueta_de = {d: etiqueta(d) for d in datos}
    col_codigo = columnas(catalogo)[0]
    # Todo lo que hace falta se consulta UNA vez, no una vez por renglón (ver modificacion.precargar).
    c = precargar([f.get(col_codigo, "") for _, f in filas], flujo)
    centros = {x.codigo: x for x in Centro.objects.all()}
    c["codigo_centro"] = {x.pk: x.codigo for x in centros.values()}
    res = Resultado(renglones=len(filas))
    vistos = {}  # (código, centro, dato) -> línea, para detectar el mismo dato dos veces
    for n, fila in filas:
        codigo = fila.get(col_codigo, "")
        cod_centro = "" if servicio else fila.get("Centro", "").upper()
        con_valor = [d for d in datos if fila.get(etiqueta_de[d], "")]
        if not codigo:
            res.errores.append((n, "", f"Falta {col_codigo}."))
            continue
        if not (len(codigo) == 6 and codigo.isdigit()):
            res.errores.append((n, codigo, "El código debe tener 6 dígitos."))
            continue
        material = c["materiales"].get(codigo)
        if material is None:
            res.errores.append((n, codigo, f"No existe en el catálogo de {catalogo}."))
            continue
        if not con_valor:
            res.errores.append((n, codigo, "No trae ningún dato a modificar."))
            continue
        centro = centros.get(cod_centro) if cod_centro else None
        mc = None
        if cod_centro:
            if centro is None:
                res.errores.append((n, codigo, f"El Centro {cod_centro} no existe."))
                continue
            mc = c["material_centro"].get((material.pk, centro.pk))
        for dato in con_valor:
            if dato in EXTRA:
                _revisar_extra(res, vistos, c, n, codigo, material, cod_centro, mc, dato, fila[etiqueta_de[dato]])
                continue
            por_centro = dato in POR_CENTRO
            if por_centro and not cod_centro:
                res.errores.append((n, codigo, f"{etiqueta_de[dato]}: necesita Centro."))
                continue
            if por_centro and mc is None:
                res.errores.append((n, codigo, f"{etiqueta_de[dato]}: el material no existe en {cod_centro}."))
                continue
            nuevo, error = normalizar(dato, fila[etiqueta_de[dato]], centro, c)
            if error:
                res.errores.append((n, codigo, f"{etiqueta_de[dato]} «{nuevo}»: {error}"))
                continue
            llave = (codigo, cod_centro if por_centro else "", dato)
            if llave in vistos:
                res.errores.append((n, codigo, f"{etiqueta_de[dato]}: ya viene en la línea {vistos[llave]}."))
                continue
            vistos[llave] = n
            if nuevo == valor_actual(material, dato, mc):
                res.sin_cambio += 1  # no es error: simplemente no hay nada que cambiar
                continue
            res.cambios.append(Cambio(n, codigo, llave[1], dato, nuevo, mc if por_centro else material, material))
    return res


def _revisar_extra(res, vistos, c, n, codigo, material, cod_centro, mc, dato, texto):
    """Status (por Centro; Centro vacío = todos los Centros del material) o Petición de borrado (del material)."""
    nombre, _, marca = EXTRA[dato]
    valor = texto.strip().upper()
    if valor not in (marca, LIBRE):
        res.errores.append((n, codigo, f"{nombre} «{valor}»: escribe {marca} o {LIBRE}."))
        return
    nuevo = "" if valor == LIBRE else marca
    if dato == BORRADO:
        destinos = [("", material)]
    elif cod_centro:
        if mc is None:
            res.errores.append((n, codigo, f"{nombre}: el material no existe en {cod_centro}."))
            return
        destinos = [(cod_centro, mc)]
    else:
        # Todos los Centros del material, ya precargados (sin otra consulta).
        destinos = sorted(((c["codigo_centro"][x.centro_id], x) for (m_id, _), x in c["material_centro"].items() if m_id == material.pk),
                          key=lambda par: par[0])
        if not destinos:
            res.errores.append((n, codigo, f"{nombre}: el material no tiene Centros."))
            return
    for centro, destino in destinos:
        llave = (codigo, centro, dato)
        if llave in vistos:
            res.errores.append((n, codigo, f"{nombre}{' en ' + centro if centro else ''}: ya viene en la línea {vistos[llave]}."))
            continue
        vistos[llave] = n
        if getattr(destino, EXTRA[dato][1]) == nuevo:
            res.sin_cambio += 1
            continue
        res.cambios.append(Cambio(n, codigo, centro, dato, nuevo, destino, material))


@transaction.atomic
def aplicar(resultado, usuario):
    """Escribe los cambios en el catálogo y en el historial. Todo o nada (una transacción).

    SQL, por cada material o material-Centro que cambia (un UPDATE con todas sus columnas):
        UPDATE catalogo_sap_materialsap SET marca = 'NISSAN', anio_modelo = 2024 WHERE id = 15;
        UPDATE catalogo_sap_materialcentro SET almacen = 'RC02' WHERE id = 40;
    y al final UN solo INSERT con muchos VALUES en catalogo_sap_historialmaterial (bulk_create).
    """
    if resultado.errores:
        raise ValueError("No se aplica nada si hay errores.")
    por_objeto, historial = {}, []
    for cambio in resultado.cambios:
        attr = atributo(cambio.campo)
        antes = getattr(cambio.destino, attr)
        setattr(cambio.destino, attr, int(cambio.nuevo) if cambio.campo == C.ANIO_MODELO else cambio.nuevo)
        por_objeto.setdefault(id(cambio.destino), (cambio.destino, set()))[1].add(attr)
        tipo = HistorialMaterial.Tipo.STATUS if cambio.campo in EXTRA else HistorialMaterial.Tipo.MODIFICACION
        historial.append(HistorialMaterial(
            material=cambio.material, tipo=tipo, origen=MaterialSAP.Origen.WEBDM,
            folio=FOLIO, usuario=usuario, centro=cambio.centro, campo=etiqueta(cambio.campo),
            antes=("" if antes is None else str(antes))[:100], despues=cambio.nuevo[:100]))
    for objeto, atributos in por_objeto.values():
        objeto.save(update_fields=sorted(atributos))
    HistorialMaterial.objects.bulk_create(historial, batch_size=1000)
    return len(historial)


def texto_txt(resultado, catalogo):
    """El TXT de lo aplicado, igual que Mod_Mat.txt / Mod_Ser.txt: cabecera, un renglón por material
    (y Centro, si el dato es por Centro), solo los valores nuevos y vacío lo que no cambió."""
    datos = datos_de(catalogo)
    renglones = {}
    for cambio in resultado.cambios:
        renglones.setdefault((cambio.codigo, cambio.centro), {})[cambio.campo] = cambio.nuevo
    lineas = [columnas(catalogo)]
    for (codigo, centro), valores in renglones.items():
        inicio = [codigo] if catalogo == "servicios" else [codigo, centro]
        lineas.append(inicio + [_celda(d, valores) for d in datos])
    return "".join("\t".join(linea) + "\r\n" for linea in lineas)


def _celda(dato, valores):
    """En el TXT, quitar un Status o una Petición de borrado se escribe LIBRE (vacío = sin cambio)."""
    if dato not in valores:
        return ""
    return valores[dato] or (LIBRE if dato in EXTRA else "")
