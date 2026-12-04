# Ampliar un material bloqueado (Dave, 4-dic-2026)

**Regla:** en una ampliación AMPL_ZRA, el Centro nuevo nace con el **Status del Centro modelo**.

- **Status ZB** (es por Material + Centro): si el Centro modelo está ZB, el Centro nuevo nace con ZB;
  si el modelo está vacío, el nuevo nace vacío. El status de los demás Centros no cuenta.
- **Petición de borrado X** (es del material, no del Centro): no hay que copiar nada; el Centro nuevo
  la muestra automáticamente porque es el mismo material.

## Dónde aplica

Solo en AMPL_ZRA, que es la única ampliación con Centro modelo:
`solicitudes/ampliacion.py` → `finalizar_partidas`. El Centro modelo ya se leía ahí para copiar la
categoría de valoración; ahora también se copia su `status`:

```sql
SELECT * FROM catalogo_sap_materialcentro WHERE material_id = 15 AND centro_id = 3 LIMIT 1;  -- el modelo
INSERT INTO catalogo_sap_materialcentro (material_id, centro_id, ..., status) VALUES (15, 7, ..., 'ZB');
```

Las otras dos formas de agregar un Centro no tienen Centro modelo y no cambian:
- **Importar TXT**: el Centro entra con la columna STATUS del archivo (lo que diga SAP).
- **Ficha del material en Administración**: el Centro entra con el Status que el administrador elija.

## Historial

El renglón **Ampliación a Centro** del historial del material lleva Campo = `Status heredado` y
Valor nuevo = `ZB` cuando el Centro nació bloqueado por esta regla.

No hay migración: no cambia ninguna tabla.
