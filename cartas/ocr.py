"""Leer la imagen de una carta petición (pedido de Dave, 14-dic-2026).

Funciona con cartas que traen una TABLA CON LÍNEAS (escaneo o captura de pantalla), como el formato
"CARTA PETICION <lugar>": arriba el combustible y la FECHA; columnas Económico, Ruta, Dotación y
Lunes … Domingo con X.

Pasos:
  1. Blanco y negro: cada pixel es tinta (True) o papel (False). Se usa numpy (matrices rápidas).
  2. Buscar las líneas de la tabla: un renglón de pixeles con una corrida larga de tinta es una línea
     horizontal; igual para las verticales. Así salen las celdas.
  3. Encabezados: se leen con Tesseract (OCR) y dicen qué columna es cuál.
  4. Económico, Ruta y Dotación: Tesseract lee cada celda por separado (más preciso que la hoja completa).
  5. Días: no se "lee" la X: se mide cuánta tinta hay en el centro de la celda.
  6. Arriba de la tabla: se busca el combustible (MAGNA, PREMIUM, DIESEL, GAS LP) y la fecha.

El resultado es solo una PROPUESTA para la tabla de captura: DM la revisa antes de guardar.
Necesita Tesseract instalado (ver docs/cartas-fase-c1.md).
"""

import difflib
import io
import re
from datetime import date

from django.conf import settings

from solicitudes.normalizar import texto_sap

try:
    import numpy as np
    import pytesseract
    from PIL import Image, ImageOps
except ImportError:  # pragma: no cover - se avisa al usarlo
    np = pytesseract = None

MESES = ["ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO", "JUNIO", "JULIO", "AGOSTO", "SEPTIEMBRE", "OCTUBRE",
         "NOVIEMBRE", "DICIEMBRE"]
COMBUSTIBLES = [("GAS LP", "GAS LP"), ("DIESEL", "DIESEL"), ("PREMIUM", "PREMIUM"), ("MAGNA", "MAGNA")]
DIAS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]
# Encabezado leído -> columna. Se compara el inicio de la palabra para tolerar errores del OCR.
ENCABEZADOS = [("ECON", "equipo"), ("EQUI", "equipo"), ("RUTA", "centro_coste"), ("CECO", "centro_coste"),
               ("CENT", "centro_coste"), ("OBS", "observacion"),
               ("DOTA", "carga_maxima"), ("CARG", "carga_maxima"), ("LUN", "lunes"), ("MAR", "martes"),
               ("MIE", "miercoles"), ("JUE", "jueves"), ("VIE", "viernes"), ("SAB", "sabado"), ("DOM", "domingo"), ("OBS", "observacion"), ("MOTI", "observacion")]
NOMBRES_COMPLETOS = [("ECONOMICO", "equipo"), ("RUTA", "centro_coste"), ("DOTACION", "carga_maxima"),
                     ("LUNES", "lunes"), ("MARTES", "martes"), ("MIERCOLES", "miercoles"), ("JUEVES", "jueves"),
                     ("VIERNES", "viernes"), ("SABADO", "sabado"), ("DOMINGO", "domingo"),
                     ("OBSERVACIONES", "observacion"), ("CENTRODECOSTE", "centro_coste")]
ORDEN_TIPICO = ["equipo", "centro_coste", "carga_maxima", *DIAS]
ECONOMICO = re.compile(r"^[A-Z]{1,6}-?\d{2,8}[A-Z]?$")
MAX_LADO = 3000  # una foto enorme se reduce: más pixeles no mejoran la lectura y tardan más


class NoSePudoLeer(Exception):
    pass


def disponible():
    """True si están instalados pytesseract, numpy y el programa Tesseract."""
    if pytesseract is None:
        return False
    # En Windows Tesseract no suele quedar en el PATH: TESSERACT_CMD en el .env dice dónde está.
    ruta = getattr(settings, "TESSERACT_CMD", "")
    if ruta:
        pytesseract.pytesseract.tesseract_cmd = ruta
    try:
        pytesseract.get_tesseract_version()
    except Exception:
        return False
    return True


def _corrida_maxima(m):
    """Para cada renglón de la matriz booleana, la corrida más larga de True seguidos."""
    # Truco con numpy: los cambios de False->True y True->False marcan dónde empieza y termina cada corrida.
    rellena = np.pad(m.astype(np.int8), ((0, 0), (1, 1)))
    cambios = np.diff(rellena, axis=1)
    resultado = np.zeros(m.shape[0], dtype=int)
    for i in range(m.shape[0]):
        inicios, finales = np.where(cambios[i] == 1)[0], np.where(cambios[i] == -1)[0]
        if len(inicios):
            resultado[i] = (finales - inicios).max()
    return resultado


def _umbral_otsu(gris):
    """Método de Otsu: el tono que mejor separa tinta de papel (maximiza la varianza entre los dos)."""
    hist = np.bincount(gris.ravel(), minlength=256).astype(float)
    total, suma = hist.sum(), (np.arange(256) * hist).sum()
    peso_b = suma_b = 0.0
    mejor, umbral = 0.0, 160
    for t in range(256):
        peso_b += hist[t]
        if peso_b == 0 or peso_b == total:
            continue
        suma_b += t * hist[t]
        m_b, m_f = suma_b / peso_b, (suma - suma_b) / (total - peso_b)
        var = peso_b * (total - peso_b) * (m_b - m_f) ** 2
        if var > mejor:
            mejor, umbral = var, t
    return umbral


def _inclinacion(imagen, umbral):
    """Ángulo (grados, de -4 a 4) que endereza la tabla.

    Idea: con la tabla derecha, cada línea horizontal cae en UN renglón de pixeles, así que la suma
    de tinta por renglón tiene picos muy altos. Se prueba cada ángulo y gana el de picos más altos
    (suma de cuadrados). Se hace en una copia chica para que sea rápido.
    """
    chica = imagen.copy()
    chica.thumbnail((900, 900))
    bn = chica.point(lambda p: 255 if p < umbral else 0)

    def picos(a):
        perfil = np.array(bn.rotate(a, resample=Image.BILINEAR)).sum(axis=1).astype(float)
        return (perfil ** 2).sum()

    gruesa = max((a / 2 for a in range(-8, 9)), key=picos)
    fina = max((gruesa + a / 10 for a in range(-5, 6)), key=picos)
    return round(fina, 2)


def _cerrar(m, hueco):
    """Rellena huecos horizontales de hasta `hueco` pixeles en cada renglón (una línea cortada a pedazos)."""
    acum = np.cumsum(np.pad(m.astype(np.int32), ((0, 0), (hueco, hueco))), axis=1)
    medio = hueco // 2
    dil = (acum[:, hueco + medio:-hueco + medio] - acum[:, hueco - medio - 1:-hueco - medio - 1]) > 0
    acum = np.cumsum(np.pad((~dil).astype(np.int32), ((0, 0), (hueco, hueco))), axis=1)
    return (acum[:, hueco + medio:-hueco + medio] - acum[:, hueco - medio - 1:-hueco - medio - 1]) == 0


def _agrupar(indices, separacion=3, rangos=False):
    """Varias filas de pixeles seguidas son UNA línea gruesa: se toma su centro.

    Con rangos=True regresa (inicio, fin) de cada línea: sirve para reconocer un encabezado con
    fondo oscuro, que se ve como una "línea" muy gruesa.
    """
    grupos = []
    for i in indices:
        if grupos and i - grupos[-1][-1] <= separacion:
            grupos[-1].append(i)
        else:
            grupos.append([i])
    if rangos:
        return [(int(g[0]), int(g[-1])) for g in grupos]
    return [int(sum(g) / len(g)) for g in grupos]


def _centros_economicos(imagen, x0, x1, umbral):
    """Lee de un jalón una columna y regresa [(altura del centro, texto)] de lo que parece económico."""
    columna = imagen.crop((x0 + 3, 0, x1 - 3, imagen.height))
    escala = 3 if imagen.height < 1500 else 2 if imagen.height < 2500 else 1
    columna = columna.resize((columna.width * escala, columna.height * escala), Image.LANCZOS)
    columna = ImageOps.expand(columna.point(lambda p: 255 if p > umbral else 0), 20, fill=255)
    datos = pytesseract.image_to_data(columna, config="--psm 6", output_type=pytesseract.Output.DICT)
    centros = []
    for texto, arriba, alto in zip(datos["text"], datos["top"], datos["height"]):
        m = re.search(r"[A-Z]{1,6}-?\d{3,8}", _clave(texto))
        if m:
            centro = (arriba - 20 + alto // 2) // escala
            if not centros or centro - centros[-1][0] > 5:
                centros.append((centro, m.group(0)))
    return centros


def _dotacion(imagen, caja, umbral, texto_chico=False):
    """Lee la dotación de una celda: "40.000", "100 LTS", "90 LYTS" -> solo el número."""
    leido = _celda_ocr(imagen, caja, "--psm 7 -c tessedit_char_whitelist=0123456789.,LTSYltsy", umbral,
                       texto_chico=texto_chico)
    # Se quita la unidad y lo que quede de letras se corrige a número ("9SLTS" -> 95).
    # La unidad también sale confundida: "LTS" leído como "1TS", "LT5" o "175" ("125LTS" -> "12515").
    leido = re.sub(r"(?<=\d)\s*(L[YI]?[T71][S5]?|[1I][YI]?[T71][S5]|LITROS?)\s*$", "", leido.upper()).translate(CONFUSIONES)
    numero = re.search(r"\d+(?:[.,]\d+)?", leido)
    return numero.group(0) if numero else ""


def _celda_ocr(gris, caja, config, umbral=150, invertir=False, texto_chico=False):
    x0, y0, x1, y1 = caja
    margen = 3
    recorte = gris.crop((x0 + margen, y0 + margen, x1 - margen, y1 - margen))
    if texto_chico and "psm 6" in config:
        # Se recorta a lo que tiene tinta: así no entran pedazos de las líneas de la celda, que
        # Tesseract lee como letras ("4ABILITAR", "(ABILITAR").
        tinta_c = np.array(recorte) < umbral
        cols = np.where(tinta_c.mean(axis=0) < 0.6)[0]
        filas_c = np.where(tinta_c.mean(axis=1) < 0.6)[0]
        if len(cols) and len(filas_c):
            recorte = recorte.crop((cols[0], filas_c[0], cols[-1] + 1, filas_c[-1] + 1))
    if invertir:
        # Letra clara sobre fondo oscuro (encabezado sombreado): se invierte y el umbral se calcula
        # solo con esa celda.
        recorte = ImageOps.invert(recorte)
        umbral = _umbral_otsu(np.array(recorte))
    if texto_chico:
        # Texto de varias líneas y letra chica (observaciones): más aumento y en gris con contraste,
        # sin pasarlo a blanco y negro, que borra la letra delgada (Dave, 17-dic-2026).
        recorte = recorte.resize((recorte.width * 5, recorte.height * 5), Image.LANCZOS)
        recorte = ImageOps.autocontrast(recorte)
        return pytesseract.image_to_string(ImageOps.expand(recorte, 20, fill=255), config=config).strip()
    escala = max(1, round(80 / max(1, recorte.height)))  # que la letra mida unos 40-80 pixeles
    recorte = recorte.resize((recorte.width * escala, recorte.height * escala), Image.LANCZOS)
    recorte = recorte.point(lambda p: 255 if p > umbral else 0)
    recorte = ImageOps.expand(recorte, 20, fill=255)
    return pytesseract.image_to_string(recorte, config=config).strip()


def _fecha(texto):
    m = re.search(r"(\d{1,2})\s*(?:DE\s+)?(" + "|".join(MESES) + r")\s*(?:DE\s+|DEL\s+)?(\d{4})", texto)
    if m:
        try:
            return date(int(m.group(3)), MESES.index(m.group(2)) + 1, int(m.group(1))).isoformat()
        except ValueError:
            return ""
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", texto)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
        except ValueError:
            return ""
    return ""


def leer(contenido):
    """Bytes de la imagen -> {"material", "fecha", "renglones": [...], "avisos": [...]}."""
    if not disponible():
        raise NoSePudoLeer("El servidor no tiene instalado Tesseract (el lector de imágenes). Ver la guía.")
    try:
        imagen = Image.open(io.BytesIO(contenido))
        imagen.load()
    except Exception:
        raise NoSePudoLeer("No es una imagen (usa PNG o JPG; un PDF se convierte a imagen primero).")
    imagen = ImageOps.exif_transpose(imagen).convert("RGB")
    # La tinta de color (firma en pluma azul, sellos) no es de la tabla: se pinta de blanco. Se
    # queda solo lo negro o gris (los tres canales parecidos). Dave, 17-dic-2026: una firma azul
    # sobre la tabla se tomaba como columnas.
    rgb = np.array(imagen).astype(int)
    color = rgb.max(axis=2) - rgb.min(axis=2) > 60
    rgb[color] = 255
    imagen = Image.fromarray(rgb.astype(np.uint8)).convert("L")
    if max(imagen.size) > MAX_LADO:
        imagen.thumbnail((MAX_LADO, MAX_LADO))
    gris = np.array(imagen)
    tinta = gris < 160
    umbral = 150  # blanco y negro de cada celda antes de leerla
    alto, ancho = tinta.shape

    # 2. Líneas de la tabla: primero como siempre (carta escaneada o captura de pantalla).
    horizontales = _agrupar(np.where(_corrida_maxima(tinta) > 0.25 * ancho)[0])
    verticales = _agrupar(np.where(_corrida_maxima(tinta.T) > 0.20 * alto)[0])
    if len(horizontales) < 3 or len(verticales) < 4:
        # Segundo intento (Dave, 17-dic-2026), para fotos o escaneos con líneas claras o cortadas:
        # umbral automático (Otsu), huecos chicos cerrados y corridas más cortas.
        otsu = max(_umbral_otsu(gris), 100)
        # Una foto o escaneo un poco chueco rompe las líneas largas: primero se endereza.
        angulo = _inclinacion(imagen, otsu)
        if angulo:
            imagen = imagen.rotate(angulo, resample=Image.BICUBIC, fillcolor=255)
            gris = np.array(imagen)
        tinta, umbral = gris < otsu, otsu - 10
        for minimo in (0.18, 0.12):
            horizontales = _agrupar(np.where(_corrida_maxima(_cerrar(tinta, max(2, ancho // 300))) > minimo * ancho)[0])
            verticales = _agrupar(np.where(_corrida_maxima(_cerrar(tinta.T, max(2, alto // 300))) > (minimo - 0.04) * alto)[0])
            if len(horizontales) >= 3 and len(verticales) >= 4:
                break
        else:
            raise NoSePudoLeer("No encontré una tabla con líneas en la imagen. Recorta solo la carta (derecha, "
                               "con todas sus líneas y bordes) y vuelve a intentar.")
    # Una "línea" que no cruza casi toda la tabla no es línea: son letras gruesas de un renglón que,
    # al cerrar huecos, parecen raya (Dave, 17-dic-2026: partía en dos el renglón de MTE3874).
    x0, x1 = verticales[0], verticales[-1]
    if x1 - x0 > 20:
        cerrada = _cerrar(tinta, max(2, ancho // 300))

        def cubre(y):
            return cerrada[max(0, y - 2):y + 3, x0:x1].any(axis=0).mean()

        horizontales = [y for y in horizontales if cubre(y) >= 0.6]
    # Lo mismo con las verticales de en medio: un trazo de firma o de letra no cruza todos los
    # renglones (Dave, 17-dic-2026: una firma sobre un recorte chico movía las columnas). Las
    # orillas se quedan siempre (en un escaneo suelen salir cortadas).
    y0, y1 = horizontales[0], horizontales[-1]
    if y1 - y0 > 20 and len(verticales) > 4:
        cerrada_v = _cerrar(tinta.T, max(2, alto // 300))

        def cubre_v(x):
            return cerrada_v[max(0, x - 2):x + 3, y0:y1].any(axis=0).mean()

        verticales = [verticales[0]] + [x for x in verticales[1:-1] if cubre_v(x) >= 0.8] + [verticales[-1]]
        if len(horizontales) < 2:
            raise NoSePudoLeer("No encontré una tabla con líneas en la imagen. Recorta solo la carta (derecha, "
                               "con todas sus líneas y bordes) y vuelve a intentar.")

    total = len(verticales) - 1
    if total < 4:
        raise NoSePudoLeer("No encontré las columnas de la tabla. Recorta solo la carta y vuelve a intentar.")
    grupos = _agrupar(np.where(_corrida_maxima(tinta) > 0.18 * ancho)[0], rangos=True)

    # 3. Renglones (Dave, 17-dic-2026): en los escaneos las líneas horizontales salen tan claras que
    # se pierden y se juntan renglones. Por eso los renglones se sacan de la columna Económico: se lee
    # completa de un jalón y Tesseract dice a qué altura quedó cada económico. Las líneas solo se
    # usan para afinar dónde empieza y termina cada renglón.
    col_equipo, centros = 0, []
    for i in range(min(3, total)):
        encontrados = _centros_economicos(imagen, verticales[i], verticales[i + 1], umbral)
        if len(encontrados) > len(centros):
            col_equipo, centros = i, encontrados
    if not centros:
        raise NoSePudoLeer("Encontré la tabla pero ningún económico. Revisa que la imagen se vea nítida.")
    ys = [c for c, _ in centros]
    pasos = sorted(b - a for a, b in zip(ys, ys[1:])) or [max(20, alto // 20)]
    paso = pasos[len(pasos) // 2]
    # Un hueco del doble de alto: ahí hay un económico que el OCR de la columna no vio.
    completos = []
    for k, (c, texto) in enumerate(centros):
        if completos:
            hueco = c - completos[-1][0]
            if hueco >= 1.6 * paso:
                faltan = round(hueco / paso) - 1
                completos += [(completos[-1][0] + hueco * j // (faltan + 1), "") for j in range(1, faltan + 1)]
        completos.append((c, texto))
    # Líneas: su centro; de una franja gruesa (encabezado oscuro) también sus orillas.
    lineas = sorted(set(horizontales) | {y for a, b in grupos if b - a >= 6 for y in (a, b)})

    def borde(c, vecino, sentido):
        # La línea de la tabla más cercana entre este renglón y el vecino; si no hay, la mitad.
        limite = vecino if vecino is not None else c + sentido * paso
        cerca = [y for y in lineas if 0 < (y - c) * sentido < 0.85 * paso and (y - limite) * sentido <= 0]
        if cerca:
            return min(cerca, key=lambda y: abs(y - c))
        if vecino is not None and abs(vecino - c) < 1.6 * paso:
            return (c + vecino) // 2
        return int(c + sentido * paso / 2)

    # Abajo del último económico leído puede haber renglones que el OCR de la columna no vio.
    fondo = max(lineas) if lineas else alto
    x_a, x_b = verticales[col_equipo], verticales[col_equipo + 1]
    while fondo - completos[-1][0] >= paso:
        c = int(min(completos[-1][0] + paso, fondo - paso / 2))
        franja_y = tinta[int(c - paso / 4):int(c + paso / 4), x_a + (x_b - x_a) // 6:x_b - (x_b - x_a) // 6]
        if franja_y.size == 0 or franja_y.mean() < 0.02:
            break
        completos.append((c, ""))
    filas_y = []
    for k, (c, texto) in enumerate(completos):
        antes = completos[k - 1][0] if k else None
        despues = completos[k + 1][0] if k + 1 < len(completos) else None
        filas_y.append((max(0, borde(c, antes, -1)), min(alto, borde(c, despues, 1)), texto))

    # 4. Encabezados: lo que está justo arriba del primer renglón (puede tener fondo oscuro). No se
    # sabe bien dónde empieza, así que se prueban las líneas de arriba y gana la que reconoce más.
    arriba = filas_y[0][0]
    techos = [y for y in lineas if arriba - 1.8 * paso <= y <= arriba - 0.4 * paso] + [max(0, int(arriba - 1.2 * paso))]
    techos = sorted(set(techos), key=lambda y: abs(arriba - y - paso))[:4]
    columnas, letras = {}, []
    for techo in techos:
        if arriba - techo < 8:
            continue
        prueba, prueba_letras = {}, []
        for i in range(total):
            caja_t = (verticales[i], techo, verticales[i + 1], arriba)
            for invertir in (False, True):
                texto = _clave(_celda_ocr(imagen, caja_t, "--psm 7", umbral, invertir=invertir))
                campo = campo_de_encabezado(texto)
                if campo:
                    prueba.setdefault(campo, i)
                    break
                if len(texto) == 1 and texto in "LMXJVSD":
                    prueba_letras.append((i, texto))
                    break
        if len(prueba) + len(prueba_letras) > len(columnas) + len(letras):
            columnas, letras = prueba, prueba_letras
        if "equipo" in columnas and len(columnas) + len(letras) >= 6:
            break
    # Días con una sola letra (L M M J V S D): la primera M es martes y la segunda miércoles.
    if letras and not any(d in columnas for d in DIAS):
        por_letra = {"L": ["lunes"], "M": ["martes", "miercoles"], "X": ["miercoles"], "J": ["jueves"],
                     "V": ["viernes"], "S": ["sabado"], "D": ["domingo"]}
        for i, letra in letras:
            libres = [d for d in por_letra[letra] if d not in columnas]
            if libres:
                columnas[libres[0]] = i
    avisos = []
    anchos = [verticales[i + 1] - verticales[i] for i in range(total)]
    if "equipo" not in columnas:
        # Sin encabezado reconocible (por ejemplo un recorte a media tabla, Dave 17-dic-2026): se
        # supone el orden de siempre. Una columna mucho más ancha que las de los días es la de
        # observaciones (motivo por renglón), no un día.
        c0 = col_equipo
        dias_ancho = sorted(anchos[c0 + 3:]) or [0]
        normal = dias_ancho[len(dias_ancho) // 2]
        posiciones = [i for i in range(c0 + 3, total) if anchos[i] <= 1.6 * normal]
        anchas = [i for i in range(c0 + 3, total) if anchos[i] > 1.6 * normal]
        columnas = {"equipo": c0, "centro_coste": c0 + 1, "carga_maxima": c0 + 2}
        for dia, i in zip(DIAS, posiciones):
            columnas[dia] = i
        if anchas:
            columnas["observacion"] = anchas[0]
        avisos.append("La imagen no trae el renglón de encabezados (Económico, Ruta, Dotación, Lunes … Domingo): "
                      "supuse ese orden. REVISA EN QUÉ DÍA QUEDÓ CADA X.")
        if len(posiciones) != 7:
            avisos.append(f"Encontré {len(posiciones)} columnas de días en lugar de 7: las X pueden quedar en otro día.")
        sin_encabezado = True
    else:
        sin_encabezado = False
        # Ruta y Dotación que no se reconocieron: van justo después de Económico, si ese lugar está libre.
        for k, campo in enumerate(("centro_coste", "carga_maxima"), start=1):
            lugar = columnas["equipo"] + k
            if campo not in columnas and lugar < total and lugar not in columnas.values():
                columnas[campo] = lugar
        if "observacion" not in columnas:
            ultimas = [i for i in range(total) if i not in columnas.values() and anchos[i] > 2 * min(anchos)]
            if ultimas and ultimas[-1] > max(columnas.values()):
                columnas["observacion"] = ultimas[-1]
    # Un día que no se reconoció (por ejemplo "Jueves" leído como "tueves"): si los días que sí se
    # reconocieron están seguidos, el que falta se deduce por su lugar (Lunes, Martes, … en orden).
    encontrados = [(DIAS.index(d), columnas[d]) for d in DIAS if d in columnas]
    if not sin_encabezado and encontrados and len(encontrados) < len(DIAS):
        n, i = encontrados[0]
        inicio = i - n  # columna donde estaría el Lunes
        ocupadas = {v for k, v in columnas.items() if k not in DIAS}
        if all(col == inicio + k for k, col in encontrados):
            deducidos = [d for d in DIAS if d not in columnas and inicio + DIAS.index(d) < total
                         and inicio + DIAS.index(d) not in ocupadas]
            for d in deducidos:
                columnas[d] = inicio + DIAS.index(d)
            if deducidos:
                avisos.append("Deduje por su lugar la columna de: " + ", ".join(deducidos) + ". Revisa las X.")
    faltan = [d for d in DIAS if d not in columnas]
    if faltan and not sin_encabezado and len(faltan) == 1 and faltan[0] == "domingo":
        pass  # cartas de lunes a sábado: el domingo queda sin X
    elif faltan:
        avisos.append("No encontré la columna de: " + ", ".join(faltan) + ". Marca esas X a mano.")

    # 5. Cada renglón, celda por celda.
    renglones = []
    ilegibles = []  # renglones con algo escrito en Económico que no se pudo leer
    dudosas = []  # dotaciones que conviene revisar
    for y0, y1, texto_columna in filas_y:
        if y1 - y0 < 8:
            continue

        def caja(campo):
            i = columnas[campo]
            return (verticales[i], y0, verticales[i + 1], y1)

        def vacia(campo):
            # Solo se mira el centro de la celda: así no cuentan las líneas de la tabla, que en un
            # escaneo chueco se meten a la celda. La X de los días va centrada.
            x0, _, x1, _ = caja(campo)
            ax, ay = (x1 - x0) // 4, (y1 - y0) // 4
            return tinta[y0 + ay:y1 - ay, x0 + ax:x1 - ax].mean() < 0.02

        if vacia("equipo"):
            continue
        equipo = _clave(_celda_ocr(imagen, caja("equipo"), "--psm 7 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-", umbral)).strip("-")
        if not ECONOMICO.match(equipo) and ECONOMICO.match(texto_columna):
            equipo = texto_columna
        if not ECONOMICO.match(equipo):
            ilegibles.append(len(renglones) + 1)
            continue
        fila = {"equipo": equipo, "centro_coste": "", "carga_maxima": "", "observacion": ""}
        if "centro_coste" in columnas and not vacia("centro_coste"):
            fila["centro_coste"] = _clave(_celda_ocr(imagen, caja("centro_coste"), "--psm 7", umbral))
            fila["_caja_ruta"] = caja("centro_coste")
        if "carga_maxima" in columnas and not vacia("carga_maxima"):
            # "40.000", "100 LTS" o "137 lts": se toma solo el número. Se lee tres veces con distinto
            # tratamiento; si no coinciden al menos dos, la lectura es dudosa (Dave, 17-dic-2026: una
            # firma encima convertía 100 en 180 o 1002).
            lecturas = [_dotacion(imagen, caja("carga_maxima"), u) for u in (umbral, umbral - 35)]
            lecturas.append(_dotacion(imagen, caja("carga_maxima"), umbral, texto_chico=True))
            votos = [v for v in lecturas if v]
            ganador = max(set(votos), key=votos.count) if votos else ""
            fila["carga_maxima"] = ganador
            valor = float(ganador.replace(",", ".")) if ganador else 0
            if ganador and (votos.count(ganador) < 2 or not 0 < valor <= 999):
                dudosas.append(equipo)
        if "observacion" in columnas and not vacia("observacion"):
            fila["observacion"] = texto_sap(_celda_ocr(imagen, caja("observacion"), "--psm 6", umbral, texto_chico=True))[:200]
        for dia in DIAS:
            fila[dia] = "X" if dia in columnas and not vacia(dia) else ""
        renglones.append(fila)
    if not renglones:
        raise NoSePudoLeer("Encontré la tabla pero ningún económico. Revisa que la imagen se vea nítida.")
    for campo in ("equipo", "centro_coste"):
        _corregir_digitos(renglones, campo)
    largos = [len(f["centro_coste"]) for f in renglones if f["centro_coste"]]
    if largos:
        comun = max(set(largos), key=largos.count)
        # Una ruta con distinto largo que las demás se vuelve a leer con otros tonos; se queda la
        # lectura que sí tiene el largo de siempre.
        inicios = [f["centro_coste"][:3] for f in renglones if f["centro_coste"]]
        letras = max(set(inicios), key=inicios.count)
        for f in renglones:
            if f["centro_coste"] and len(f["centro_coste"]) != comun:
                for otro in (umbral - 40, umbral - 20, umbral + 20):
                    prueba = [{"centro_coste": _clave(_celda_ocr(imagen, f["_caja_ruta"], "--psm 7", otro))},
                              *({"centro_coste": g["centro_coste"]} for g in renglones if g is not f)]
                    _corregir_digitos(prueba, "centro_coste")
                    nuevo = prueba[0]["centro_coste"]
                    if len(nuevo) == comun and re.fullmatch(r"[A-Z]+\d+", nuevo) and nuevo[:3] == letras:
                        f["centro_coste"] = prueba[0]["centro_coste"]
                        break
        raros = [f["equipo"] for f in renglones if f["centro_coste"]
                 and (len(f["centro_coste"]) != comun or f["centro_coste"][:3] != letras)]
        if raros:
            avisos.append("Revisa la Ruta de: " + ", ".join(raros) + " (no se parece a las demás).")
    for f in renglones:
        f.pop("_caja_ruta", None)
    if dudosas:
        avisos.append("Revisa la Dotación de: " + ", ".join(dudosas) + " (la lectura no es segura).")
    if ilegibles:
        avisos.append(f"No pude leer el Económico de {len(ilegibles)} renglón(es) (después del renglón "
                      + ", ".join(str(n - 1) for n in ilegibles) + " de la tabla): agrégalo(s) a mano.")

    # 6. Lo de arriba de la tabla: combustible y fecha.
    recorte = imagen.crop((0, 0, ancho, max(arriba, 1)))
    encabezado = texto_sap(pytesseract.image_to_string(recorte, lang=_idioma()))
    material = next((nombre for clave, nombre in COMBUSTIBLES if clave in encabezado), "")
    if not material and arriba > 10:
        # Foto con fondo gris: se intenta otra vez en blanco y negro.
        bn = recorte.point(lambda p: 255 if p > umbral else 0)
        encabezado += " " + texto_sap(pytesseract.image_to_string(bn, lang=_idioma()))
        material = next((nombre for clave, nombre in COMBUSTIBLES if clave in encabezado), "")
    if not material:
        avisos.append("No encontré el combustible arriba de la tabla: escríbelo en la columna Material.")
    fecha = _fecha(encabezado)
    return {"material": material, "fecha": fecha, "renglones": renglones, "avisos": avisos}


def campo_de_encabezado(texto):
    """'ECONOMICO' -> 'equipo', 'TUEVES' -> 'jueves'. Tolera errores del OCR comparando por parecido."""
    if not texto:
        return None
    for prefijo, campo in ENCABEZADOS:
        if texto.startswith(prefijo):
            return campo
    # difflib mide qué tan parecidas son dos palabras (0 a 1). "TUEVES" vs "JUEVES" = 0.83.
    mejor, parecido = None, 0.0
    for nombre, campo in NOMBRES_COMPLETOS:
        r = difflib.SequenceMatcher(None, texto[:len(nombre) + 2], nombre).ratio()
        if r > parecido:
            mejor, parecido = campo, r
    return mejor if parecido >= 0.7 else None


CONFUSIONES = str.maketrans({"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "S": "5", "B": "8", "Z": "2", "G": "6"})


LETRAS_PARECIDAS = {frozenset(p) for p in ("CE", "EF", "CG", "OD", "OQ", "IL", "UV", "PR", "EB")}


def _corregir_digitos(renglones, campo):
    """'MTEROO4S' -> 'MTER0045'. En una columna los códigos comparten letras al inicio (MTER) y
    luego números; el OCR a veces confunde 0 con O o 5 con S. Se toma el prefijo de letras más común
    de la columna y lo que sigue se pasa a números."""
    valores = [r[campo] for r in renglones if r[campo]]
    # Una "O" pegada a los números casi siempre es un cero: MTEROO75 -> prefijo MTER.
    prefijos = [re.match(r"[A-Z]*?(?=[OQ]*\d)", v).group(0) for v in valores if re.fullmatch(r"[A-Z]+\d+", v)]
    if not prefijos:
        return
    prefijo = max(set(prefijos), key=prefijos.count)
    for r in renglones:
        v = r[campo]
        inicio = v[:len(prefijo)]
        # Una letra del prefijo confundida por otra parecida (MTC3887 -> MTE3887, MTCR0020 -> MTER0020).
        # Solo letras que el OCR confunde: MTEV0001 NO se vuelve MTER0001.
        distintas = [(a, b) for a, b in zip(inicio, prefijo) if a != b]
        if (len(v) > len(prefijo) and len(distintas) == 1 and frozenset(distintas[0]) in LETRAS_PARECIDAS):
            v = prefijo + v[len(prefijo):]
        if v.startswith(prefijo) and len(v) > len(prefijo):
            r[campo] = prefijo + v[len(prefijo):].translate(CONFUSIONES)


def _clave(texto):
    return "".join(ch for ch in texto_sap(texto) if ch.isalnum() or ch == "-")


def _idioma():
    """Español si está instalado (acentos y Ñ); si no, el idioma por omisión."""
    try:
        return "spa" if "spa" in pytesseract.get_languages(config="") else "eng"
    except Exception:
        return "eng"
