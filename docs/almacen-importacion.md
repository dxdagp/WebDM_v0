# Almacén en la importación de materiales

Pedido de Dave (1-dic-2026): "Importar catálogo SAP" de **materiales** no pedía el almacén.

## Qué cambia

1. El TXT de materiales lleva una columna obligatoria más: **`ALMACEN`**.
2. El valor debe existir, **activo**, en el catálogo de Almacenes **del Centro de ese renglón**
   (igual que el grupo de compras). `RC02` en MEIX es error si RC02 solo está dado de alta en MTTU.
3. Se guarda en `catalogo_sap_materialcentro.almacen`: un almacén por **Material + Centro**.
   La columna ya existía (la llenan el alta AMAT_ZRA y la ampliación AMPL_ZRA); la importación era la
   única que la dejaba vacía. **No hay migración**: la base no cambia.
4. Si el Material + Centro **ya existe** en WebDM, el renglón no se carga de nuevo pero **se actualiza su
   almacén** si el archivo trae otro (SAP manda), y queda en el historial del material como
   *Modificación* (campo "Almacén", antes → después). Si trae el mismo, cuenta como *sin cambios*.

   Antes, un Material + Centro existente era **error** ("ya existe… no se cargó") cuando el archivo no
   traía STATUS ni PETICION_BORRADO. Como ahora siempre viene ALMACEN, ese renglón ya no es error: cuenta
   como actualizado o sin cambios. STATUS y PETICION_BORRADO siguen igual: si la columna no viene, no se tocan.

Servicios no cambian: no tienen Centro, así que tampoco almacén.

## Encabezados de materiales

```
CODIGO_SAP	DESCRIPCION	CENTRO	TIPO_MATERIAL	UMB	GRUPO_COMPRAS	GRUPO_ARTICULOS	CATEGORIA_VALORACION	CEBE	ALMACEN
```

Opcionales: `NO_PARTE_ORIGINAL`, `STATUS`, `PETICION_BORRADO`. Las columnas pueden ir en cualquier orden.

## El código, paso a paso (`catalogo_sap/importar.py`)

1. **`COLUMNAS["MATERIALES"]["obligatorias"]`** agrega `"ALMACEN"`. Con eso, si el archivo no trae el
   encabezado se rechaza completo ("Faltan columnas obligatorias: ALMACEN"), y si un renglón lo trae
   vacío es error de ese renglón ("Faltan datos obligatorios: ALMACEN.").
2. **`LARGO_MAXIMO["ALMACEN"] = 20`**: el mismo largo que la columna en la base; además hace que el valor
   se lea en mayúsculas junto con los demás códigos.
3. **`Referencias.cargar`** trae UNA vez todos los almacenes activos como pares `(id de Centro, código)`:

   ```sql
   SELECT "catalogos_almacen"."centro_id", "catalogos_almacen"."codigo"
     FROM "catalogos_almacen"
    WHERE "catalogos_almacen"."activo";
   ```

   Preguntar "¿existe RC01 en MTTU?" es buscar en un `set` en memoria: no hay una consulta por renglón.
4. **`_contra_catalogos`** agrega `Almacén RC02 en MEIX` a la lista de lo que no existe, en el mismo
   mensaje que los demás catálogos.
5. **Material + Centro nuevo**: el `bulk_create` de `MaterialCentro` ya manda `almacen`:

   ```sql
   INSERT INTO "catalogo_sap_materialcentro"
          ("material_id", "centro_id", "grupo_compras", "categoria_valoracion", "cebe", "almacen", "status", "agregado")
   VALUES (15, 1, 'G01', 'CV01', 'CEBE-MTTU', 'RC01', '', NOW()), (15, 2, …), …
   RETURNING "id";
   ```
6. **Material + Centro existente** (`_actualizar_existentes`): se compara el almacén (y el Status, si
   viene la columna) contra lo que ya tiene. Los que cambian se mandan en un solo UPDATE por lote:

   ```sql
   UPDATE "catalogo_sap_materialcentro"
      SET "status"  = CASE WHEN id = 40 THEN ''     WHEN id = 41 THEN 'ZB'   END,
          "almacen" = CASE WHEN id = 40 THEN 'RC02' WHEN id = 41 THEN 'RC01' END
    WHERE id IN (40, 41);
   ```

   Se mandan las dos columnas con su valor final aunque solo una haya cambiado, para que `bulk_update`
   no deje la otra en vacío.
7. **Historial** (`historial.status_importado`): el cambio de almacén se guarda con tipo `MODIFICACION`;
   Status y Petición de borrado siguen como `STATUS`.

   ```sql
   INSERT INTO "catalogo_sap_historialmaterial"
          ("material_id", "fecha", "tipo", "origen", "folio", "importacion_id", "usuario_id", "centro", "campo", "antes", "despues", …)
   VALUES (15, '2026-12-01 13:40', 'MODIFICACION', 'IMPORT', 'sap.txt', 7, 3, 'MTTU', 'Almacén', 'RC02', 'RC01', …);
   ```

## Probar en Windows (desarrollo)

```powershell
cd C:\proyectos\WebDM_v0
git fetch origin
git checkout claude/project-thread-5fxa48
git pull
.\.venv\Scripts\Activate.ps1
python manage.py test catalogo_sap
python manage.py runserver
```

Luego, en *Importar catálogo SAP*, elige **Materiales** y sube `docs\ejemplos\catalogo-materiales-ejemplo.txt`
(ya trae la columna ALMACEN). Resultado esperado: 2 importados y 3 con error, igual que antes.

Para ver los materiales que ya importaste sin almacén:

```sql
SELECT m.codigo, c.codigo AS centro
  FROM catalogo_sap_materialcentro mc
  JOIN catalogo_sap_materialsap m ON m.id = mc.material_id
  JOIN catalogos_centro c ON c.id = mc.centro_id
 WHERE mc.almacen = '';
```

Volver a importar el TXT de SAP (ahora con ALMACEN) les llena el almacén.

## Producción

No hay migración. Después de fusionar:

```bash
sudo /srv/webdm/scripts/actualizar.sh
```
