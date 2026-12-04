# Ampliar un material bloqueado (Dave, 4-dic-2026)

**Regla:** cuando un material se amplía a un Centro nuevo, el Centro nuevo nace con el mismo bloqueo.

- **Status ZB** (es por Material + Centro): si el material está ZB en **cualquiera** de sus Centros,
  el Centro nuevo nace con ZB. Si no está ZB en ninguno, nace vacío (desbloqueado).
- **Petición de borrado X** (es del material, no del Centro): no hay que copiar nada; el Centro nuevo
  la muestra automáticamente porque es el mismo material.

## Dónde aplica

| Ruta | Archivo | Qué hace |
|---|---|---|
| AMPL_ZRA finalizada por DM | `solicitudes/ampliacion.py` (`finalizar_partidas`) | `status` del nuevo `MaterialCentro` = `material.status_al_ampliar()` |
| Importar TXT (Centro nuevo de material existente) | `catalogo_sap/importar.py` | Si el archivo no dice ZB pero el material ya está ZB en otro Centro, entra con ZB |
| Ficha del material en Administración | `catalogo_sap/admin.py` (`save_related`) | Centros agregados a un material ZB se guardan con ZB |

La regla vive en un solo lugar: `MaterialSAP.status_al_ampliar()` en `catalogo_sap/models.py`.

SQL que genera:

```sql
SELECT 1 FROM catalogo_sap_materialcentro
 WHERE material_id = 15 AND status = 'ZB'
 LIMIT 1;
```

En la importación no se consulta: ya se tiene en memoria el status de cada Centro existente.

## Historial

El renglón **Ampliación a Centro** del historial del material lleva Campo = `Status heredado` y
Valor nuevo = `ZB` cuando el Centro nació bloqueado por esta regla.

## Para desbloquear

El Centro nuevo se desbloquea como cualquier otro: con una solicitud STAT_ZRA (Desbloquear),
modificación masiva o importando el TXT con STATUS vacío para ese Material + Centro.

No hay migración: no cambia ninguna tabla.
