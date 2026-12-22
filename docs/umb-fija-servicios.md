# UMB fija en servicios (22-dic-2026)

Pedido de Dave: las solicitudes ASER_ZSA solo se hacen con la unidad **SER**. La celda UMB se ve en gris y no se
puede editar, pero la unidad se puede cambiar en el futuro sin tocar el código.

## Cómo cambiarla

En el archivo `.env` (en el servidor, `/srv/webdm/.env`):

| Renglón en `.env` | Resultado |
|---|---|
| (sin renglón) | SER, bloqueada |
| `UMB_FIJA_SERVICIOS=H` | H, bloqueada |
| `UMB_FIJA_SERVICIOS=` | Desbloqueada: se propone la UMB del tipo de servicio y el usuario puede elegir otra |

Después se reinicia: `sudo systemctl restart webdm` (en Windows, detener y volver a correr `runserver`).
La unidad debe existir y estar activa en **Administración → UMB**; si no, la captura lo avisa y no deja enviar.

## Qué pasa con lo que ya existe

- **Borradores y partidas devueltas** con otra UMB: cambian a SER al guardarlas (en correcciones queda en la historia).
- **Partidas ya enviadas** que nadie corrige: conservan la UMB con la que se enviaron.
- La UMB predeterminada de cada Tipo de servicio se conserva, pero no se usa mientras haya una UMB fija.
- La importación del catálogo y la ficha en Administración no cambian.

## Código, paso a paso

1. `config/settings.py` → `UMB_FIJA_SERVICIOS` lee el `.env`; si no hay renglón, vale `SER`.
2. `solicitudes/alta_servicio.py` → `umb_fija()` busca esa unidad en el catálogo:

   ```sql
   SELECT * FROM catalogos_umb WHERE activo AND codigo = 'SER' ORDER BY codigo LIMIT 1;
   ```

3. `ServicioForm.clean()` pone esa UMB en cada renglón e ignora lo que mande el navegador: el bloqueo está en el
   servidor, no solo en la pantalla. La consulta se hace una vez por tabla, no una por renglón.
4. `_fila_aser.html` muestra el código como celda gris, sin campo.
5. `static/js/alta_servicio.js`: al pegar desde Excel las columnas siguen siendo Tipo, Descripción, UMB y Grupo de
   artículos; lo que venga en UMB se ignora.

No hay migraciones.
