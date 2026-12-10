# Año modelo: un año o un rango (10-dic-2026)

Pedido de Dave: en el año de la unidad se puede escribir un año (`2024`) o un rango (`2021-2026`).

## Reglas

- Cada año: 4 dígitos, de 1900 a 2100.
- En un rango, el año inicial no puede ser mayor que el final (`2026-2021` es error).
- Se guarda y se exporta **sin espacios**: `2021-2026` (decisión de Dave).
- Al capturar se acepta `2021 - 2026`, `2021 -2026` o con guion largo (`2021–2026`, el que pone Word/Excel);
  todo se guarda como `2021-2026`. Un rango de un solo año (`2024-2024`) se guarda como `2024`.

## Dónde aplica

Captura AMAT_ZRA, modificación MOD_ZRA, modificación masiva, ficha del material en Administración,
filtros de Consulta del catálogo ("contiene", como los demás), exportaciones (.txt / Excel, como texto).

## Código

- `solicitudes/normalizar.py` → `anio_modelo(texto)`: la única regla; devuelve `(valor, error)`.
- `catalogo_sap/models.py` → `AnioModeloField`: columna `varchar(9)` que normaliza y valida en `full_clean()`
  (por eso también aplica en el admin). La usan `MaterialSAP.anio_modelo` y `DetalleAlta.anio_modelo`.
- `solicitudes/forms.py` → `CampoAnioModelo`: la celda de la captura AMAT.
- `solicitudes/modificacion.py` → `normalizar()`: MOD_ZRA y la masiva usan la misma regla.

## Migraciones

`catalogo_sap/0013_anio_modelo_rango` y `solicitudes/0009_anio_modelo_rango` cambian la columna de
`smallint` a `varchar(9)`. Los años que ya existen se conservan como texto (`2024` → `'2024'`), los vacíos
quedan como `''`. El SQL está en el comentario de cada migración.
