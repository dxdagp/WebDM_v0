# Ubicación de la refacción como texto libre (2-dic-2026)

Pedido de Dave: "quita la validación al campo de ubicación, debe ser un campo libre".

## Qué cambia para el usuario

| Pantalla | Antes | Ahora |
|---|---|---|
| Crear materiales (AMAT_ZRA) y corrección | Lista desplegable del catálogo de ubicaciones | Celda de texto: se escribe o se pega cualquier valor |
| Modificar materiales (MOD_ZRA), dato "Ubicación" | Error "No existe en el catálogo de ubicación de refacción" | Acepta cualquier texto |
| Modificación masiva (DM/ADMIN) | Igual que MOD_ZRA | Acepta cualquier texto |
| Panel de administración, Catálogos | Existía "Ubicaciones de refacción" | Ya no existe |

Reglas que se conservan: el texto se guarda en MAYÚSCULAS y sin acentos (la Ñ se queda), máximo
**20 caracteres** (el mismo largo de la columna `ubicacion` del catálogo de materiales).
Además **ya no es obligatoria** (pedido de Dave, mismo día): se puede Enviar una solicitud AMAT_ZRA
con la ubicación vacía. Se quitó `"ubicacion"` de `CAMPOS_OBLIGATORIOS_ENVIO` (`solicitudes/forms.py`),
la lista que revisan Enviar, Aprobar y Finalizar. No hay migración: la columna ya admitía vacío.

## Paso a paso del código

1. `solicitudes/models.py`: `DetalleAlta.ubicacion` pasa de `ForeignKey("catalogos.UbicacionRefaccion")`
   a `CharField(max_length=20, blank=True)`.
2. `solicitudes/forms.py`: el campo del formulario pasa de `Catalogo(...)` (lista) a
   `CampoTextoSAP(max_length=20)` (texto normalizado). `CampoTextoSAP` ahora acepta `max_length`
   (antes siempre era 40).
3. `solicitudes/modificacion.py`: `normalizar()` trata `UBICACION` como texto (mayúsculas, sin
   acentos, máx. 20) y `precargar()` ya no consulta el catálogo (una consulta menos).
4. `solicitudes/views.py`: la pantalla MOD ya no manda la lista de ubicaciones al navegador.
5. `solicitudes/flujo.py`: al Finalizar un alta, el catálogo de materiales recibe el texto directo
   (`ubicacion=alta.ubicacion`, antes `alta.ubicacion.codigo`).
6. `catalogos/models.py`, `catalogos/admin.py`, `usuarios/permisos.py`, `datos_demo`: se quita el
   modelo `UbicacionRefaccion`.

## Migraciones y el SQL que generan

`solicitudes/0008_ubicacion_texto_libre` (se conservan los valores capturados):

```sql
ALTER TABLE "solicitudes_detallealta" ADD COLUMN "ubicacion_texto" varchar(20) DEFAULT '' NOT NULL;
ALTER TABLE "solicitudes_detallealta" ALTER COLUMN "ubicacion_texto" DROP DEFAULT;
-- copia el CÓDIGO del catálogo (MOTOR, FRENOS…) a la columna de texto
UPDATE solicitudes_detallealta
   SET ubicacion_texto = (SELECT u.codigo FROM catalogos_ubicacionrefaccion u
                           WHERE u.id = solicitudes_detallealta.ubicacion_id)
 WHERE ubicacion_id IS NOT NULL;
ALTER TABLE "solicitudes_detallealta" DROP CONSTRAINT "solicitudes_detallea_ubicacion_id_…_fk_catalogos";
ALTER TABLE "solicitudes_detallealta" DROP COLUMN "ubicacion_id" CASCADE;
ALTER TABLE "solicitudes_detallealta" RENAME COLUMN "ubicacion_texto" TO "ubicacion";
```

`catalogos/0004_borrar_ubicacion_refaccion` (corre después de la anterior):

```sql
DROP TABLE "catalogos_ubicacionrefaccion" CASCADE;
```

El catálogo de materiales (`catalogo_sap_materialsap.ubicacion`) ya era texto: no cambia.
El archivo `sql/carga-ubicaciones.sql` de los archivos del proyecto ya no se necesita.

Revertir es posible (`migrate catalogos 0003` y `migrate solicitudes 0007`), pero la tabla del
catálogo regresa vacía, así que las partidas quedarían sin ubicación.
