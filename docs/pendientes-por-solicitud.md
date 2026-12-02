# Pendientes de mi atención: una fila por solicitud

Pedido de Dave (2-dic-2026): la bandeja lista **solicitudes**, no partidas. Al abrir una
solicitud aparecen sus partidas pendientes con los botones de tu rol.

## Qué cambió, paso a paso

1. **`solicitudes/bandejas.py` → `por_solicitud()`**: toma las partidas pendientes (las mismas de
   antes: estado + mis Centros) y las agrupa con `GROUP BY solicitud_id`. Por cada solicitud calcula:
   - `COUNT(DISTINCT id)` → cuántas partidas esperan mi atención,
   - `MIN(actualizada)` → desde cuándo espera la más antigua,
   - `STRING_AGG(DISTINCT centro, ', ')` → sus Centros (función propia de PostgreSQL).
2. **`views.pendientes`**: aplica los filtros (folio, Centro, texto) a las partidas y luego agrupa.
   Una solicitud sale si al menos una de sus partidas cumple el filtro.
3. **`views.atender`** (nueva, URL `/solicitudes/pendientes/<id>/`): la tabla de partidas de antes,
   pero solo de esa solicitud. Aquí están Aprobar / Devolver / Cancelar (validador) y Terminar con
   Código SAP / Devolver a VAL_MAT / Exportar TXT / Excluir / Finalizar seleccionadas (DM).
   La casilla del encabezado marca toda la solicitud. Enter sigue siendo Finalizar (DM) o Aprobar
   (validador). La historia queda abajo, plegada.
4. Después de una acción regresas a la misma solicitud; si ya no te queda nada en ella, vuelves a la lista.
5. El contador del menú y de las pestañas cuenta **solicitudes**.
6. El detalle de una solicitud muestra **Atender pendientes** si tienes partidas suyas en tu bandeja.

## SQL para verlo a mano (psql)

```sql
-- Lo que muestra la pestaña Datos Maestros (sin el filtro de Centros del usuario):
SELECT s.folio, COUNT(DISTINCT p.id) AS partidas, MIN(p.actualizada) AS desde,
       STRING_AGG(DISTINCT c.codigo, ', ' ORDER BY c.codigo) AS centros
FROM solicitudes_partida p
JOIN solicitudes_solicitud s ON s.id = p.solicitud_id
LEFT JOIN catalogos_centro c ON c.id = p.centro_id
WHERE p.estado = 'EN_DM'
GROUP BY s.folio
ORDER BY desde;
```

Sin migraciones: solo cambian consultas y pantallas.
