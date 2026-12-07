# Ampliar un material bloqueado (Dave, 7-dic-2026)

Reemplaza la regla del PR #39 (el Centro nuevo heredaba el ZB del Centro modelo).

**Regla:** al finalizar DM una partida AMPL_ZRA como correcta, el Material + Centro nuevo nace con
**Status vacío** (sin ZB), aunque el Centro modelo esté bloqueado.

- **Status ZB** (por Material + Centro): el Centro nuevo siempre nace vacío. El Centro modelo y los
  demás Centros no cambian.
- **Petición de borrado X** (del material): no se toca. Si el material la tiene, la sigue teniendo.
- Si el Material + Centro ya existía (p. ej. llegó antes por una importación), no se modifica nada.

## Dónde

`solicitudes/ampliacion.py` → `finalizar_partidas`:

```sql
INSERT INTO catalogo_sap_materialcentro (material_id, centro_id, ..., status) VALUES (15, 7, ..., '');
```

El historial (Ampliación a Centro) ya no lleva "Status heredado". No hay migración.
