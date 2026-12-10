# Modificar materiales sin Centro y No. Parte Original inactivo (10-dic-2026)

Pedido de Dave:

1. Quitar el campo **Centro** de la solicitud de modificación de materiales (MOD_ZRA).
2. Quitar lo **obligatorio** del **No. Parte Original** y dejarlo **invisible** en el catálogo y en la
   modificación de materiales, **inactivo** por si algún día se ocupa.

No hay migración: **ninguna tabla cambia**. Las columnas `centro_id` de `solicitudes_partida` y
`no_parte_original` de `catalogo_sap_materialsap` / `solicitudes_detallealta` siguen en la base con lo
que ya tenían.

---

## 1. MOD_ZRA sin Centro

La tabla de captura queda así (igual que la de servicios):

    Partida | Descripción (auto) | Material | Dato | Valor actual (auto) | Valor nuevo | Estado

### ¿Y grupo de compras, almacén y CeBe?

Esos tres datos **dependen del Centro** (un material tiene un almacén distinto en MTTU que en MEIX).
Sin Centro no hay forma de saber a qué renglón del catálogo aplican, así que **se quitaron de la lista
"Dato" de la solicitud**. Se siguen cambiando con la **Modificación masiva** (DM y ADMIN), que sí lleva
la columna Centro.

### Qué se cambió, paso a paso

| Archivo | Cambio |
|---|---|
| `solicitudes/modificacion.py` | `campos_de(flujo, masiva=False)`: para la solicitud MOD_ZRA quita los datos por Centro. `ModificacionForm` ya no tiene el campo `centro`. La llave de "dato repetido" pasa de *Material + Centro + Dato* a *Material + Dato*. El TXT `Mod_Mat.txt` queda con un renglón por material y sin columna Centro. |
| `catalogo_sap/masiva.py` | Usa `campos_de(..., masiva=True)` y `columnas_txt(..., masiva=True)`: la masiva **no cambia** (sigue con Centro, grupo de compras, almacén y CeBe). |
| `solicitudes/views.py` | El JSON de la captura ya no manda valores por Centro. |
| `static/js/modificacion.js` | Sin columna Centro; el pegado es *Material, Dato, Valor nuevo* (una columna "Centro" pegada se ignora). |
| Plantillas `capturar_mod`, `_fila_mod`, `atender`, `detalle` | Sin columna Centro. |

### Partidas que ya existían

Las partidas MOD_ZRA capturadas antes con grupo de compras, almacén o CeBe siguen funcionando al
**Finalizar** (el código de `finalizar_partidas` que escribe en `MaterialCentro` se conservó), pero ya no se
pueden corregir con esos datos ni salen en el TXT nuevo. Para saber si hay alguna abierta en producción:

```sql
SELECT s.folio, p.numero, d.campo, c.codigo AS centro, p.estado
FROM solicitudes_detallemodificacion d
JOIN solicitudes_partida p   ON p.id = d.partida_id
JOIN solicitudes_solicitud s ON s.id = p.solicitud_id
LEFT JOIN catalogos_centro c ON c.id = p.centro_id
WHERE d.campo IN ('GRUPO_COMPRAS', 'ALMACEN', 'CEBE', 'NO_PARTE')
  AND p.estado IN ('BORRADOR', 'EN_VALIDACION', 'DEVUELTA_SOL', 'EN_DM');
```

Si sale alguna, lo más simple es que DM la finalice (o la cancele) y se capture lo pendiente por la masiva.

---

## 2. No. Parte Original inactivo: un interruptor

En `config/settings.py`:

```python
MOSTRAR_NO_PARTE = False
```

Con `False` (hoy):

| Lugar | Qué pasa |
|---|---|
| Captura AMAT (crear materiales), corrección y ficha de la partida | Ya no es obligatorio y no se ve. El formulario borra el campo (`del self.fields[...]`), así que ni se dibuja ni se lee. El pegado desde Excel salta esa columna. |
| Ver solicitud (AMAT) | Sin columna No. Parte. |
| Consulta del catálogo y Exportar | Sin columna ni filtro. |
| Ficha del material (consulta) y ficha del admin de Django | No aparece; al guardar en el admin el valor que tenga se conserva. |
| Importar catálogo | La columna `NO_PARTE_ORIGINAL` del TXT se ignora (como cualquier columna desconocida). |
| Modificar materiales y Modificación masiva | "No. Parte Original" ya no está en la lista de datos. |
| Coincidencias / duplicados | Ver abajo. |

**Para reactivarlo:** poner `MOSTRAR_NO_PARTE = True` y reiniciar (en producción
`sudo systemctl restart webdm`; en Windows parar y volver a correr `python manage.py runserver`).
Todo vuelve a aparecer, pero ya **opcional** (lo obligatorio se quitó para siempre, como pidió Dave).

### ¿Cómo llega el interruptor a las plantillas?

Con un *context processor* nuevo, `core/campos.py` (igual que el menú, `core/menu.py`). Django lo llama
en cada página y deja `MOSTRAR_NO_PARTE` disponible en todas las plantillas:

```django
{% if MOSTRAR_NO_PARTE %}<th>No. Parte Original</th>{% endif %}
```

### Ojo: duplicados

La regla de Dave era: **DUPLICADO** (bloquea el envío) = misma descripción **y** mismo No. Parte.
Como las altas nuevas ya no traen No. Parte, la misma descripción queda como **ADVERTENCIA** (avisa
pero no bloquea). Si se quiere que la misma descripción bloquee, es un cambio de una línea en
`solicitudes/duplicados.py`.
