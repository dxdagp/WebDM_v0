# Movimiento tipo Excel en las tablas (2-dic-2026)

Pedido de Dave: moverse entre celdas con tabulador, Enter y flechas en todas las pantallas con
tablas, y poder copiar el valor de una celda (sobre todo en Datos Maestros).

| Tecla | Qué hace |
|---|---|
| ↑ ↓ | Renglón de arriba / abajo |
| ← → | Columna izquierda / derecha. Dentro de un texto primero mueve el cursor; al llegar al borde del texto salta de celda |
| Tab / Shift+Tab | Celda derecha / izquierda; al final del renglón sigue en el siguiente |
| Enter / Shift+Enter | Celda de abajo / arriba |
| Ctrl+Enter | Lo que antes hacía Enter: Validar (capturas), Finalizar o Terminar (DM), Aprobar (validador) |
| Ctrl+C | En una celda que no se edita, copia su valor (la celda parpadea en verde) |

Al llegar a una celda con texto, el texto queda seleccionado: lo que escribas lo reemplaza, como en Excel.
Un clic en una celda de solo lectura la deja activa (borde verde) para copiar o moverse desde ahí.

## Código

- `static/js/celdas.js`: un solo script para todas las tablas (`.wd-contenido table`), cargado en
  `templates/base.html` para usuarios con sesión. Escucha las teclas en todo el documento
  ("delegación de eventos"), así funciona también con renglones agregados después.
- `static/css/webdm.css`: borde verde de la celda activa y el parpadeo al copiar.

No cambia nada en el servidor ni en la base de datos.
