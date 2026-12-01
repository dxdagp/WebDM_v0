# Carga masiva de catálogos auxiliares

Llena **centros (con su CeBe)**, **grupos de artículos** y **grupos de compras** desde un archivo
de Excel, en vez de capturarlos uno por uno en la Administración.

```
python manage.py cargar_catalogos <catalogo> <archivo> [--prueba]
    catalogo = centros | grupos_articulos | grupos_compras
```

## 1. Por qué un comando y no `\copy` directo a la tabla

`\copy` de `psql` mete renglones tal cual, pero en estas tablas eso falla o deja datos malos:

| Problema con `\copy` | Qué hace el comando |
|---|---|
| `activo` es `NOT NULL` **sin default en PostgreSQL** (el `default=True` vive en Django, no en la base). | Lo pone en `TRUE` al crear. |
| `catalogos_grupocompras` guarda `centro_id` (un número), no `MTTU`. Habría que cruzar a mano con `catalogos_centro`. | Busca el Centro por su código. |
| Si un código ya existe, `\copy` truena con *duplicate key* y no carga nada. | Lo **actualiza** (se puede correr varias veces). |
| Solo un predeterminado por Centro (índice único parcial). | Quita el predeterminado anterior y avisa si el archivo trae dos X en el mismo Centro. |
| Excel guarda en Windows-1252 o UTF-16, no en UTF-8. | Acepta las tres; la Ñ llega bien. |

Igual que `\copy`, el comando es **todo o nada**: corre en una sola transacción
(`BEGIN … COMMIT`); si un solo renglón tiene error, no se guarda ninguno.

## 2. Plantillas (primer renglón = encabezados, en cualquier orden)

| Catálogo | Columnas | Tabla en PostgreSQL |
|---|---|---|
| `centros` | `CENTRO` (4 car.), `NOMBRE` (100), `CEBE` (20) | `catalogos_centro (codigo, nombre, centro_beneficio, activo)` |
| `grupos_articulos` | `CODIGO` (20), `DESCRIPCION` (100) | `catalogos_grupoarticulos (codigo, descripcion, activo)` |
| `grupos_compras` | `CENTRO`, `CODIGO` (20), `DESCRIPCION` (100, opcional), `PREDETERMINADO` (`X` o vacío) | `catalogos_grupocompras (centro_id, codigo, descripcion, predeterminado, activo)` |

- El **Centro Beneficio no es tabla aparte**: es una columna del Centro (un CeBe por Centro).
- Los códigos se guardan en MAYÚSCULAS; los nombres y descripciones tal como vienen (solo se quitan espacios sobrantes).
- Ejemplos listos en `docs/ejemplos/carga-*.txt`.
- **Orden obligatorio:** primero `centros`, después `grupos_compras` (necesita que el Centro exista).

## 3. Preparar el archivo en Excel

1. Una hoja por catálogo, encabezados en la fila 1, sin filas vacías intermedias.
2. Si un código parece número (por ejemplo `001`), formatea la columna como **Texto** antes de pegar, o Excel le quita los ceros.
3. **Archivo → Guardar como → "Texto (delimitado por tabulaciones) (*.txt)"**. Excel avisa que solo guarda la hoja activa: Aceptar / Sí.
   (También sirven "CSV UTF-8" y "Texto Unicode".)
4. Nombres sugeridos: `centros.txt`, `grupos_articulos.txt`, `grupos_compras.txt`.

## 4. Subir al servidor (PowerShell en tu PC)

```powershell
cd C:\ruta\donde\guardaste
scp centros.txt grupos_articulos.txt grupos_compras.txt davidti@192.168.107.1:/tmp/
```

## 5. En el servidor (ssh davidti@192.168.107.1)

```bash
# 5.1 Respaldo antes de tocar la base (el mismo script del cron de las 00:30)
sudo -u webdm /srv/webdm/scripts/respaldo.sh

# 5.2 Los archivos deben poder leerse por el usuario webdm
chmod 644 /tmp/centros.txt /tmp/grupos_articulos.txt /tmp/grupos_compras.txt
cd /srv/webdm

# 5.3 Ensayo: valida y dice cuántos crearía/actualizaría, sin guardar
sudo -u webdm .venv/bin/python manage.py cargar_catalogos centros /tmp/centros.txt --prueba
sudo -u webdm .venv/bin/python manage.py cargar_catalogos grupos_articulos /tmp/grupos_articulos.txt --prueba

# 5.4 Carga real (centros PRIMERO)
sudo -u webdm .venv/bin/python manage.py cargar_catalogos centros /tmp/centros.txt
sudo -u webdm .venv/bin/python manage.py cargar_catalogos grupos_articulos /tmp/grupos_articulos.txt
sudo -u webdm .venv/bin/python manage.py cargar_catalogos grupos_compras /tmp/grupos_compras.txt --prueba
sudo -u webdm .venv/bin/python manage.py cargar_catalogos grupos_compras /tmp/grupos_compras.txt
```

Salida esperada: `centros: 25 renglones leídos. Listo: 25 creados y 0 actualizados.`
Si hay errores salen como `Línea 7: CEBE está vacío.` y **no se guarda nada**: corrige en Excel,
vuelve a guardar, sube y repite.

> El ensayo (`--prueba`) hace `ROLLBACK`, pero PostgreSQL no regresa los números de `id` que
> ya repartió; por eso los `id` reales pueden empezar en 3 o en 26. Es normal y no afecta nada.

## 6. Verificar con SQL

```bash
sudo -u postgres psql webdm
```

```sql
-- Conteos por tabla
SELECT 'centros' AS catalogo, count(*) FROM catalogos_centro
UNION ALL SELECT 'grupos_articulos', count(*) FROM catalogos_grupoarticulos
UNION ALL SELECT 'grupos_compras',   count(*) FROM catalogos_grupocompras;

-- Centros con su CeBe
SELECT codigo, nombre, centro_beneficio, activo FROM catalogos_centro ORDER BY codigo;

-- Grupos de compras por Centro (el JOIN convierte centro_id en el código)
SELECT c.codigo AS centro, g.codigo, g.descripcion, g.predeterminado
FROM catalogos_grupocompras g
JOIN catalogos_centro c ON c.id = g.centro_id
ORDER BY 1, 2;

-- Centros SIN grupo de compras predeterminado (la captura no propondrá ninguno)
SELECT c.codigo FROM catalogos_centro c
WHERE NOT EXISTS (SELECT 1 FROM catalogos_grupocompras g
                  WHERE g.centro_id = c.id AND g.predeterminado);

-- ¿Se guardó bien la Ñ?
SELECT codigo, nombre FROM catalogos_centro WHERE nombre LIKE '%Ñ%' OR nombre LIKE '%ñ%';
```

`\q` para salir. Al final borra los archivos: `rm /tmp/centros.txt /tmp/grupos_*.txt`.

## 7. El SQL que genera el comando

Por cada renglón, `update_or_create` hace (dentro de la transacción):

```sql
SELECT ... FROM catalogos_centro WHERE codigo = 'MTTU' FOR UPDATE;      -- ¿existe? (y lo bloquea)
-- si NO existe:
INSERT INTO catalogos_centro (codigo, nombre, centro_beneficio, activo)
VALUES ('MTTU', 'Taller Monterrey', 'CB_MTTU', TRUE);
-- si SÍ existe:
UPDATE catalogos_centro SET nombre = 'Taller Monterrey', centro_beneficio = 'CB_MTTU' WHERE id = 3;
```

En grupos de compras, antes del ciclo:

```sql
UPDATE catalogos_grupocompras SET predeterminado = FALSE
WHERE predeterminado AND centro_id IN (SELECT id FROM catalogos_centro WHERE codigo IN ('MTTU','MEIX'));
```

**Ejercicio:** corre el ensayo con un archivo que tenga dos `X` en el mismo Centro y lee el error;
luego intenta lo mismo a mano en `psql` con dos `UPDATE ... SET predeterminado = TRUE` y mira cómo
el índice `grupocompras_un_predeterminado_por_centro` lo rechaza.

## 8. Qué NO hace

- No borra ni desactiva: un código que no venga en el archivo se queda igual. Para desactivar usa la Administración.
- No toca `activo` de los que ya existen.
- Almacenes y planificadores no están incluidos (se pueden agregar igual si los necesitas).
