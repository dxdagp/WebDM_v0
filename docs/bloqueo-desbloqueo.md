# Bloqueo / desbloqueo de materiales (STAT_ZRA), Status y Petición de borrado

Pedido de Dave del 30-nov-2026. Es un flujo más, programado igual que los otros (sin motor genérico).

| Decisión | Cómo quedó |
| --- | --- |
| Status | Nueva columna **Status** en el catálogo de materiales, **por material + Centro**: `ZB` = bloqueado, vacío = desbloqueado. |
| Una sola solicitud | **STAT_ZRA** sirve para bloquear y para desbloquear (Dave eligió una sola). Folio `STAT_ZRA-2026-000001`. Menú: **Materiales → Bloquear / desbloquear**. |
| Captura | Material, Centro, **Movimiento** (Bloquear / Desbloquear) y **Motivo**, todos obligatorios. Descripción, Status actual y Status nuevo son automáticos. |
| Reglas | El material debe existir en ese Centro. Bloquear pide que hoy esté desbloqueado; desbloquear, que hoy esté en ZB. No se acepta si ya hay otra STAT_ZRA abierta del mismo material + Centro. Al **aprobar** y **reenviar** se vuelve a revisar el catálogo. |
| Flujo | Igual que AMPL: VAL_MAT aprueba, devuelve o cancela; lo que crea un validador va directo a DM; Centros autorizados; vencimientos de 15/30 días. |
| Datos Maestros | Desde la bandeja: **Exportar TXT** (`Status_Mat.txt`), **Excluir** con motivo, **Finalizar seleccionadas**: el Status nuevo se escribe en el catálogo y queda en el **Historial** del material. |
| `Status_Mat.txt` | Sin encabezados, separado por tabuladores: `Material  Centro  Status nuevo` (`ZB`, o vacío para desbloquear). |
| Importar | Columnas opcionales `STATUS` y `PETICION_BORRADO`. Si el material + Centro **ya existe**, el renglón ya no es error: **actualiza** el Status (y la Petición de borrado del material) y lo anota en el Historial. Sin esas columnas, la regla de antes sigue igual ("ya existe; no se cargó"). |
| Petición de borrado | Columna del **material** (todos sus Centros): `X` o vacío. Llega al importar y **solo ADMIN** la cambia, en la ficha del material. Solo aparece en el catálogo de materiales. Sin flujo. |

## 1. Probarlo en tu máquina (Windows)

```powershell
cd C:\proyectos\WebDM_v0
.\.venv\Scripts\Activate.ps1
git fetch origin
git checkout claude/project-thread-lrvgli
git pull
python manage.py migrate      # 2 migraciones: catalogo_sap 0010 y solicitudes 0007
python manage.py test         # 218 pruebas
python manage.py runserver
```

1. Entra como `dm` → **Importar catálogo SAP** y sube un TXT de materiales con la columna `STATUS` en `ZB` para un material que ya tengas en MTTU. En el resumen verás **Actualizados (Status / borrado)**.
2. **Consulta → Catálogo de materiales**: filtra la columna **Status** por `ZB`. Abre el material y su **Historial**: "Status / petición de borrado", de vacío a ZB.
3. Entra como `validador` → **Materiales → Bloquear / desbloquear**. Escribe el material, elige MTTU y **Desbloquear**: el Status actual dice ZB y el nuevo (vacío). Escribe el motivo y **Enviar**: como eres validador, va directo a DM.
4. Prueba pedir **Bloquear** en un Centro donde ya está ZB: la celda Movimiento sale en rojo, "El material ya está bloqueado en MTTU."
5. Entra como `dm` → **Pendientes → Datos Maestros**: el renglón dice "Desbloquear 310001 · …". Márcalo, **Exportar TXT** (Status_Mat.txt) y luego **Finalizar seleccionadas**. El catálogo ya lo muestra sin ZB.
6. Entra como ADMIN y abre la ficha de un material: en **Petición de borrado** elige `X` y **Guardar**. Como DM o solicitante solo se ve el valor.

## 2. Dónde se guarda (el SQL que genera Django)

```powershell
python manage.py sqlmigrate catalogo_sap 0010
python manage.py sqlmigrate solicitudes 0007
```

```sql
-- catalogo_sap 0010
ALTER TABLE "catalogo_sap_materialcentro" ADD COLUMN "status" varchar(2) DEFAULT '' NOT NULL;
ALTER TABLE "catalogo_sap_materialcentro" ALTER COLUMN "status" DROP DEFAULT;
ALTER TABLE "catalogo_sap_materialsap" ADD COLUMN "peticion_borrado" varchar(1) DEFAULT '' NOT NULL;
ALTER TABLE "catalogo_sap_materialsap" ALTER COLUMN "peticion_borrado" DROP DEFAULT;
ALTER TABLE "catalogo_sap_importacion" ADD COLUMN "actualizados" integer DEFAULT 0 NOT NULL CHECK ("actualizados" >= 0);
ALTER TABLE "catalogo_sap_importacion" ADD COLUMN "sin_cambios" integer DEFAULT 0 NOT NULL CHECK ("sin_cambios" >= 0);
ALTER TABLE "catalogo_sap_materialcentro" ADD CONSTRAINT "materialcentro_status_valido" CHECK ("status" IN ('', 'ZB'));
ALTER TABLE "catalogo_sap_materialsap" ADD CONSTRAINT "materialsap_borrado_valido" CHECK ("peticion_borrado" IN ('', 'X'));

-- solicitudes 0007
CREATE TABLE "solicitudes_detallecambiostatus" (
    "partida_id" bigint NOT NULL PRIMARY KEY,      -- una fila por partida (OneToOne)
    "codigo_sap" varchar(6) NOT NULL,
    "movimiento" varchar(11) NOT NULL,             -- BLOQUEAR | DESBLOQUEAR
    "status_actual" varchar(2) NOT NULL,           -- foto del catálogo al capturar
    "motivo" varchar(200) NOT NULL,
    "material_id" bigint NULL REFERENCES "catalogo_sap_materialsap" ("id") DEFERRABLE INITIALLY DEFERRED
);
```

**¿Por qué `DEFAULT ''` y luego `DROP DEFAULT`?** Para agregar una columna `NOT NULL` a una tabla que ya tiene renglones, PostgreSQL necesita un valor para los que ya existen: Django pone `''` (desbloqueado) y después quita el default, porque los valores por omisión los maneja Django, no la base.

**¿Quién protege qué?** Los `CHECK` son de PostgreSQL: aunque alguien haga un `UPDATE` a mano con `'ZX'`, la base lo rechaza. Que el movimiento tenga sentido (no bloquear lo bloqueado) lo revisa Django, porque depende de otra tabla.

El Centro de la partida vive en `solicitudes_partida.centro_id`, igual que en AMPL: así las bandejas, los Centros autorizados y los vencimientos funcionan sin cambios.

## 3. El código, archivo por archivo

- `solicitudes/cambio_status.py`: todas las reglas del flujo, con los mismos nombres que `ampliacion.py` (`CambioStatusFormSet`, `validar_para_envio`, `enviar`, `faltantes`, `guardar_correcciones`, `texto_txt`, `finalizar_partidas`).
- `solicitudes/lotes.py`: STAT_ZRA entra a la lista de flujos que DM exporta y finaliza desde la bandeja.
- `solicitudes/flujo.py`: `faltantes()` manda a `cambio_status.faltantes()`; STAT_ZRA se puede excluir.
- `catalogo_sap/importar.py`: columnas `STATUS` y `PETICION_BORRADO`, y `_actualizar_existentes()`.
- `catalogo_sap/views.py`: columnas y filtros del catálogo; `peticion_borrado()` (solo ADMIN).
- `static/js/cambio_status.js`: la tabla tipo Excel (Status actual y nuevo, pegado desde Excel).

### Finalizar: un UPDATE por partida

```sql
SELECT ... FROM catalogo_sap_materialcentro WHERE material_id = 7 AND centro_id = 2 LIMIT 1;
UPDATE catalogo_sap_materialcentro SET status = '' WHERE id = 15;
INSERT INTO catalogo_sap_historialmaterial (material_id, tipo, campo, antes, despues, centro, folio, ...)
VALUES (7, 'STATUS', 'Status', 'ZB', '', 'MTTU', 'STAT_ZRA-2026-000001', ...);
```

Si el catálogo ya tenía el status pedido (por ejemplo, llegó así en una importación), la partida se termina igual y no se escribe historial: no hubo cambio.

### Importar: un UPDATE con CASE para muchos renglones

`bulk_update` arma un solo `UPDATE` por lote:

```sql
UPDATE catalogo_sap_materialcentro
SET status = CASE WHEN id = 15 THEN 'ZB' WHEN id = 16 THEN '' END
WHERE id IN (15, 16);
```

## 4. Ejercicios en `psql`

```sql
-- ¿Cuántos materiales están bloqueados en cada Centro?
SELECT c.codigo, count(*) FROM catalogo_sap_materialcentro mc
JOIN catalogos_centro c ON c.id = mc.centro_id
WHERE mc.status = 'ZB' GROUP BY c.codigo ORDER BY c.codigo;

-- Materiales con petición de borrado que siguen desbloqueados en algún Centro
SELECT DISTINCT m.codigo, m.descripcion FROM catalogo_sap_materialsap m
JOIN catalogo_sap_materialcentro mc ON mc.material_id = m.id
WHERE m.peticion_borrado = 'X' AND mc.status = '';

-- Intenta romper el CHECK (debe fallar):
UPDATE catalogo_sap_materialcentro SET status = 'ZX' WHERE id = 1;
```

Ejercicio: ¿qué pasaría si quitáramos la regla "no hay otra STAT_ZRA abierta del mismo material + Centro" y dos personas piden desbloquear el mismo material el mismo día? Piensa qué haría `finalizar_partidas` con la segunda.
