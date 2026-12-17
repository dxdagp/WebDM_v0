# Cartas petición · Fase C1: tabla de dotaciones ZMMR109 y registro de cartas

Diseño aprobado por Dave el 14-dic-2026 (documento "Diseño del módulo Cartas petición (ZMMR109)").
En la fase C1 DM registra las cartas, las aplica en SAP **a mano** (con el TXT o el Excel que da el
portal) y marca lo que ya aplicó. El script `.vbs` y el proceso diario de las 8:50 son la fase C2.

## Qué hay de nuevo

| Pantalla (menú "Cartas petición") | Quién | Qué hace |
| --- | --- | --- |
| Registrar carta | DM | Cabecera (ticket, fecha, folio del memo, motivo) + tabla tipo Excel |
| Cartas | DM, ADMIN, CONSULTA_CARTAS | Lista con filtros; DM marca varias y exporta / marca aplicadas / regresadas |
| Detalle de una carta | igual | Partidas, exportar para aplicar o para regresar, rechazar |
| Dotaciones ZMMR109 | DM, ADMIN, CONSULTA_CARTAS | La tabla normal, filtros, exportar, historial por económico |
| Importar TXT de ZMMR109 | DM | Carga inicial y actualización de la tabla espejo |

Rol nuevo: **CONSULTA_CARTAS** (migración `usuarios/0008`). ADMIN lo asigna a quien quiera, junto con otros roles.
Catálogos nuevos en el panel (ADMIN): **Combustibles** (ya trae 260000 GAS LP, 260072 DIESEL,
260073 GASOLINA MAGNA y 260074 GASOLINA PREMIUM) y **Motivos de carta** (vacío: hay que darlos de alta).

## Cómo se lee la tabla de captura

- **Celda vacía = lo que tiene la tabla de dotaciones.**
- **Centro**: no se captura (Dave, 15-dic-2026). Sale de la tabla por económico + material. En un
  alta, del Centro donde ya está esa Ruta (centro de coste) o, si es nueva, del equipo al que sustituye.
- **Material**: código (`260073`) o nombre (`MAGNA`, `GASOLINA MAGNA`).
- **Ruta** = centro de coste.
- **Días (L M X J V S D)**: si algún día trae X, esos son los **únicos** días permitidos.
- **F. serv.** y **Reserva**: `X` marca, `LIBRE` quita.
- **Perm.**: `X` = permanente; vacío = temporal. Un alta siempre es permanente.
- **Sustituye a**: el económico que sale. Con **Bloquear sust.** = `X`, la carta lleva otra partida
  que le pone Fuera de servicio al sustituido. El equipo que entra queda habilitado. La sustitución
  puede ser temporal (por ejemplo, el eco se queda en taller y el sustituto no se queda en esa ruta):
  el bloqueo dura lo mismo que la sustitución.
- **Alta**: si el económico no está en la tabla, no deja guardar. Cuando ya lo creaste en SAP,
  escribe `X` en Alta (con Centro, Ruta y Dotación): al guardar la carta también se crea en la tabla espejo.
- Si una carta nueva pide algo para un equipo que ya tenía una partida viva (pendiente, o temporal
  aplicada sin regresar), **gana la nueva**: la anterior queda *Reemplazada por CP-…*.

## Leer la imagen de la carta

En Registrar carta: botón **Leer imagen de la carta…** o copia la imagen (recorte de pantalla o
escaneo) y pégala en la página con **Ctrl+V**. El portal lee el combustible y la fecha de arriba y
cada renglón de la tabla (Económico, Ruta, Dotación y las X de los días), y llena la tabla a partir
del primer renglón vacío. **No guarda nada**: revisas contra la carta, eliges el motivo y guardas.

Funciona con cartas que traen una tabla **con líneas** (como el formato "CARTA PETICION"), derecha y
nítida. Una foto chueca o borrosa puede leerse mal o no leerse: el portal avisa.

También lee (desde el 17-dic-2026):

- **Fotos o escaneos con líneas claras o un poco chuecos**: si no encuentra la tabla a la primera,
  calcula solo el tono de la tinta (Otsu), endereza la imagen y vuelve a buscar las líneas.
- **Encabezado con fondo oscuro** (letras blancas): lo lee invertido.
- **Un recorte a media tabla sin el renglón de títulos**: supone el orden de siempre (Económico,
  Ruta, Dotación, Lunes … Domingo) y **avisa que revises en qué día quedó cada X**. Si faltan
  columnas de días o el combustible, también avisa. Lo mejor es copiar la carta completa.
- **Escaneos con líneas horizontales muy tenues**: los renglones ya no salen de las líneas sino de
  la columna Económico: se lee completa de un jalón y Tesseract dice a qué altura quedó cada
  económico; las líneas solo afinan dónde empieza y termina cada renglón. Un hueco del doble de
  alto entre dos económicos se toma como un renglón que el OCR no vio (y se lee celda por celda).
- **Días con una sola letra** (L M M J V S): la primera M es martes y la segunda miércoles; un
  día no reconocido se deduce por su lugar. Cartas de lunes a sábado: el domingo queda sin X.
- **Dotación como "100 LTS" o "137 lts"**: toma solo el número.
- **Columna ancha de motivo por renglón**: su texto pasa a *Observación* (revísalo, el OCR de letra
  chica comete errores).
- **0 leído como O** en Económico y Ruta (MTEROO45 → MTER0045): se corrige con las letras que
  comparten todos los renglones de la columna.

Cómo lo hace (`cartas/ocr.py`): encuentra las líneas de la tabla midiendo la tinta de cada renglón y
columna de pixeles (numpy), lee los encabezados para saber qué columna es cuál, lee cada celda por
separado con **Tesseract** (OCR libre que corre en el propio servidor: la imagen no sale de la
empresa) y para los días no lee la X: mide si hay tinta en el centro de la celda.

### Instalar Tesseract

- **Servidor (Ubuntu):** `sudo apt install tesseract-ocr tesseract-ocr-spa` y luego
  `sudo /srv/webdm/scripts/actualizar.sh` (instala `numpy` y `pytesseract` de requirements.txt).
- **Windows (desarrollo):** instala Tesseract de <https://github.com/UB-Mannheim/tesseract/wiki>
  (marca el idioma *Spanish*), `pip install -r requirements.txt` y en tu `.env`:
  `TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe`.

Sin Tesseract el resto del módulo funciona; solo el botón avisa que falta.

## El ciclo de una carta

1. **Registrar** → folio `CP-2026-000001`, partidas *Pendiente*.
2. **Exportar para aplicar** (portapapeles, .txt o Excel): un renglón por partida con las columnas de
   ZMMR109 (Centro, Equipo, Material, Centro de coste, Carga máxima, Fuera de servicio, 7 días, Reserva)
   ya con el valor que debe quedar. Lo capturas en la transacción ZMMR109.
3. **Marcar aplicada en SAP** → partidas *Aplicada*. Las **permanentes** cambian la tabla normal y
   dejan historial. Las **temporales** no la tocan.
4. **Exportar para regresar a la normalidad** → los temporales aplicados, con su valor normal.
   Lo capturas en SAP y **Marcar regresada** → *Regresada a la normalidad*.
5. **Rechazar**: partidas marcadas o la carta completa, con motivo. Solo las pendientes.

Estado de la carta (automático): *Registrada* si queda alguna pendiente, *Rechazada* si todas se
rechazaron, *Aplicada* en otro caso.

## Importar el TXT de ZMMR109

Separado por tabuladores o por `|` (formato de SAP), con encabezado. Las columnas se reconocen por su
nombre en cualquier orden (por ejemplo *Equipo*, *Económico* o *EQUNR*). Casillas: `X` o vacío.
Si un equipo tiene un temporal aplicado sin regresar, **no se actualiza**: el TXT trae el valor
temporal, no el normal. **Pendiente:** Dave manda un TXT real para ajustar los nombres de columna.

## El SQL detrás (para el tutor)

La llave de ZMMR109 la protege PostgreSQL, no solo Django:

```sql
ALTER TABLE "cartas_dotacion" ADD CONSTRAINT "dotacion_llave_zmmr109"
    UNIQUE ("centro", "equipo", "combustible_id");
```

El folio usa el mismo truco atómico que las solicitudes (`solicitudes/folios.py`):

```sql
INSERT INTO cartas_contadorcarta (anio, ultimo) VALUES (2026, 1)
ON CONFLICT (anio) DO UPDATE SET ultimo = cartas_contadorcarta.ultimo + 1
RETURNING ultimo;
```

`antes` y `nuevo` de cada partida son columnas `jsonb`: guardan el renglón completo. Para verlo en psql:

```sql
SELECT c.folio, d.equipo, p.estado, p.nuevo->>'carga_maxima' AS carga, p.cambios
FROM cartas_partidacarta p
JOIN cartas_carta c ON c.id = p.carta_id
JOIN cartas_dotacion d ON d.id = p.dotacion_id
ORDER BY c.folio, p.numero;
```

¿Cuántas cartas llegan por día y por motivo? (adelanto del reporte de la fase C3):

```sql
SELECT c.registrada::date AS dia, m.nombre AS motivo, count(*) AS cartas
FROM cartas_carta c JOIN cartas_motivo m ON m.id = c.motivo_id
GROUP BY 1, 2 ORDER BY 1 DESC, 3 DESC;
```

Para ver todo el SQL de las tablas: `python manage.py sqlmigrate cartas 0001`.

## Archivos

- `cartas/models.py`: Combustible, Motivo, Dotacion, HistorialDotacion, Carta, PartidaCarta.
- `cartas/reglas.py`: cómo se lee la tabla, guardar, reemplazo, aplicar, regresar, rechazar, exportar.
- `cartas/importar.py`: el TXT de ZMMR109.
- `cartas/views.py`, `cartas/templates/cartas/`, `static/js/cartas.js`: pantallas.
- `cartas/tests/test_cartas.py`: pruebas.

## Instalar (Windows, desarrollo)

```powershell
cd C:\proyectos\WebDM_v0
git pull
python manage.py migrate
python manage.py test cartas
python manage.py runserver
```

En producción: `sudo /srv/webdm/scripts/actualizar.sh`. Después, en el panel: da de alta los
**Motivos de carta** y asigna el rol **CONSULTA_CARTAS** a quien deba consultar. Luego importa el TXT
de ZMMR109 desde *Dotaciones ZMMR109 → Importar*.

## Siguiente (fase C2)

Lote diario a las 8:45 / 8:50, el `.vbs` de SAP GUI Scripting (necesita la grabación de la macro en
ZMMR109) y la conciliación con el TXT. Después: el reporte (C3).
