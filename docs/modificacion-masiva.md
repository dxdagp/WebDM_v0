# Modificación masiva (DM y ADMIN)

Pedido de Dave (30-nov-2026): cambiar muchos materiales o servicios de una vez, **directo al catálogo**,
sin solicitud ni folio. Solo la ven DM y ADMIN (menú *Materiales → Modificación masiva* y
*Servicios → Modificación masiva*).

## Cómo se usa

1. Pega la tabla desde Excel (o sube un `.txt` separado por tabuladores). Mismo formato que `Mod_Mat.txt` / `Mod_Ser.txt`:
   - Materiales: `Material · Centro · Descripción técnica · Grupo de artículos · Ubicación de refacción · No. Parte Original · Tipo de Unidad · Marca · Versión · Año Modelo · Compatibilidad · Grupo de compras · Almacén · CeBe · Status · Petición de borrado`
   - Servicios: `Servicio · Descripción técnica · Grupo de artículos`
   - Las columnas pueden ir en cualquier orden y las que no uses se pueden quitar. Sin encabezado se asume el orden de arriba.
   - **Celda vacía = no se toca.** Grupo de compras, Almacén y CeBe son por Centro y piden la columna Centro.
2. **Ejecutar**:
   - Si hay **cualquier** error, se muestran **solo los errores** (línea, código, motivo) y **no se aplica nada**.
   - Si no hay errores, se aplica todo en una sola transacción y aparece *Descargar Mod_Mat.txt* con lo aplicado.
   - No hay vista previa de valor anterior → nuevo (Dave la descartó): el antes y el después quedan en el **Historial** del material.
3. Un dato que ya tiene ese valor no es error: solo no cuenta como cambio.

### Status y Petición de borrado (solo materiales; Dave, 30-nov-2026)

El **Centro no se modifica**: es solo la llave que dice a qué Centro aplica el cambio.

| Columna | Valores | Alcance |
|---|---|---|
| `Status` | `ZB` = bloquear, `LIBRE` = desbloquear | Material + Centro. **Centro vacío = todos los Centros del material.** |
| `Petición de borrado` | `X` = marcar, `LIBRE` = quitar | Del material (no usa Centro). |

Se escribe `LIBRE` porque la celda vacía significa "no se toca". En el historial quedan como tipo
*Status / petición de borrado*, con el Centro en el caso del Status.

```sql
-- Bloquear 310001 en todos sus Centros (lo que hace un renglón con Centro vacío y Status ZB):
UPDATE catalogo_sap_materialcentro SET status = 'ZB' WHERE id = 40;   -- uno por Centro que cambia
UPDATE catalogo_sap_materialcentro SET status = 'ZB' WHERE id = 41;
-- La CHECK constraint materialcentro_status_valido rechaza cualquier otro valor: CHECK (status IN ('', 'ZB')).
```

## Archivos

| Archivo | Qué hace |
|---|---|
| `catalogo_sap/masiva.py` | `leer()` convierte el texto en renglones; `revisar()` valida sin escribir; `aplicar()` escribe catálogo + historial; `texto_txt()` arma el TXT. |
| `catalogo_sap/views.py` → `masiva()` | La pantalla. Revisa permisos (mismo `puede_importar`: DM o ADMIN). |
| `catalogo_sap/templates/catalogo_sap/masiva.html` | Tabla de errores, resultado y formulario. |
| `core/menu.py` | Las dos opciones del menú, solo `{"DM", "ADMIN"}`. |
| `catalogo_sap/tests/test_masiva.py` | 11 pruebas: permisos, aplicar, sin encabezado, servicios, archivo, errores, Status y Petición de borrado. |

Las reglas de cada dato **no se duplicaron**: se reutilizan `precargar()`, `normalizar()` y `valor_actual()`
de `solicitudes/modificacion.py` (las mismas de MOD_ZRA / MOD_ZSA). No hay tablas ni migraciones nuevas.

## Paso a paso de `revisar()` (por qué es rápido con 2,000 renglones)

1. `precargar()` trae **en ~6 consultas** todos los materiales de la tabla, sus renglones por Centro y los catálogos
   (grupos de artículos, grupos de compras, almacenes; la ubicación es texto libre). Luego todo se valida en memoria con diccionarios.
2. Por cada renglón: el código existe, el Centro existe, el material está en ese Centro (si el dato es por Centro),
   el valor es válido, y el mismo dato del mismo material no viene dos veces.
3. Lo que pasa queda en una lista de `Cambio` (qué objeto, qué atributo, qué valor). Nada se escribe todavía.

## El SQL que corre al aplicar

`aplicar()` está decorada con `@transaction.atomic`: todo va entre `BEGIN` y `COMMIT`; si algo falla, `ROLLBACK`.

```sql
BEGIN;
-- Un UPDATE por material (o material+Centro) que cambia, solo con las columnas que cambiaron (update_fields):
UPDATE catalogo_sap_materialsap   SET anio_modelo = 2024, descripcion = 'BALATA TRASERA', marca = 'NISSAN' WHERE id = 15;
UPDATE catalogo_sap_materialcentro SET grupo_compras = 'G02' WHERE id = 40;
-- UN solo INSERT con muchos VALUES para el historial (bulk_create):
INSERT INTO catalogo_sap_historialmaterial (material_id, fecha, tipo, origen, folio, usuario_id, centro, campo, antes, despues, ...)
VALUES (15, now(), 'MODIFICACION', 'WEBDM', 'MASIVA', 3, '', 'Marca', 'FORD', 'NISSAN', ...),
       (15, now(), 'MODIFICACION', 'WEBDM', 'MASIVA', 3, 'MTTU', 'Grupo de compras', 'G01', 'G02', ...);
COMMIT;
```

### Consultas para `psql`

```sql
-- Todas las modificaciones masivas, las más recientes primero
SELECT h.fecha, m.codigo, h.centro, h.campo, h.antes, h.despues, u.username
FROM catalogo_sap_historialmaterial h
JOIN catalogo_sap_materialsap m ON m.id = h.material_id
LEFT JOIN usuarios_usuario u ON u.id = h.usuario_id
WHERE h.folio = 'MASIVA'
ORDER BY h.fecha DESC, h.id DESC;

-- Cuántos cambios hizo cada usuario por día
SELECT date(h.fecha) AS dia, u.username, count(*)
FROM catalogo_sap_historialmaterial h JOIN usuarios_usuario u ON u.id = h.usuario_id
WHERE h.folio = 'MASIVA' GROUP BY 1, 2 ORDER BY 1 DESC;
```

## Probarlo en Windows

```bat
cd C:\ruta\a\WebDM_v0
git checkout main
git pull
.venv\Scripts\activate
python manage.py test catalogo_sap.tests.test_masiva
python manage.py runserver
```

Entra con un usuario DM o ADMIN → *Materiales → Modificación masiva*. No hay migraciones en esta fase.

## Ejercicios

1. Pega una tabla con un error a propósito (Centro `XXXX`) y confirma en `psql` que el historial no cambió.
2. Corre la consulta de arriba después de una ejecución buena y compara `antes` / `despues` con el catálogo.
3. ¿Por qué `aplicar()` hace un UPDATE por objeto y no uno por dato? (Pista: `por_objeto` y `update_fields`.)
