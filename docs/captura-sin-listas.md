# Captura AMAT_ZRA sin listas desplegables (2-dic-2026)

Pedido de Dave: "quita las flechas para seleccionar, causa problemas a la hora de pegar la información.
Cuando haga la validación que ya hace dirá si existe el dato o no".

## Qué cambia

En **Crear materiales**, **Corregir partidas** y la **ficha de la partida**, las columnas Centro, UMB,
Grupo de compras, Grupo de artículos, Categoría de valoración y Almacén ya no son listas: son celdas
de texto donde se escribe o se pega el **código** (MTTU, PZA, G01…). Minúsculas también sirven.

Al **Guardar borrador**, **Enter** o **Enviar**, el servidor revisa cada código:

| Caso | Mensaje en la celda |
|---|---|
| El código no está en el catálogo (o está inactivo) | No existe en el catálogo. |
| Centro que no existe o que no es tuyo | No existe o no es uno de tus Centros. |
| Grupo de compras / almacén que no es del Centro de la partida | No es un grupo de compras de MTTU. / No es un almacén de MTTU. |
| Grupo de compras / almacén sin Centro capturado | Captura el Centro para revisar el … |

El mismo código puede existir en varios Centros (RC01 en MTTU y en MEIX): se toma el del Centro de la partida.
CeBe, Tipo de Material, grupo de compras y almacén predeterminados se siguen llenando solos en pantalla.

## Paso a paso del código

1. `solicitudes/rapido.py`: `compartir_catalogos()` ya cargaba cada catálogo UNA vez por tabla.
   Ahora, para los campos que el formulario nombra en `CAMPOS_TEXTO`, arma además un diccionario
   `{código: [objetos]}`, dibuja la celda con `CodigoTexto` (un `<input type="text">` que muestra el
   código) y convierte lo escrito en el objeto del catálogo. No hay consultas extra por renglón.
2. `solicitudes/forms.py`: `PartidaAltaForm.CAMPOS_TEXTO` lista las 6 columnas; `clean()` elige el
   grupo de compras y el almacén del Centro de la partida.
3. `solicitudes/views.py`: `_datos_automaticos()` manda los datos de llenado automático por código
   (`{"MTTU": "RC01"}`) en vez de por id.
4. `static/js/captura.js`: el pegado escribe el texto tal cual en cada celda (se quitó la búsqueda
   de opciones en las listas).

No hay migraciones: en la base se sigue guardando la llave foránea al catálogo.
