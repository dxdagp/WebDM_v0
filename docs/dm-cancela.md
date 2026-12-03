# DM cancela partidas (3-dic-2026)

Pedido de Dave: en la pantalla **atender** de la bandeja de Datos Maestros hay un botón **Cancelar**
junto a **Devolver a VAL_MAT**. Funciona igual que devolver: marcas las partidas, escribes el motivo
de cada una en su renglón y presionas Cancelar. Sale en **todos los tipos** (AMAT_ZRA, AMPL_ZRA,
MOD_ZRA, MOD_ZSA, STAT_ZRA y ASER_ZSA). La ficha de una partida AMAT también muestra "Cancelar partida" para DM.

Esto cambia una regla anterior: hasta el PR #27, DM no podía cancelar.

## Paso a paso: qué se cambió

1. **`solicitudes/flujo.py`**: un renglón nuevo en la tabla `TRANSICIONES`:

   ```python
   "cancelar_dm": Transicion("DM", E.EN_DM, E.CANCELADA, Evento.Tipo.CANCELACION, pide_motivo=True),
   ```

   Se lee así: quien tiene el rol **DM** puede pasar partidas que están en **EN_DM** a **CANCELADA**;
   se registra un evento **CANCELACION** y el **motivo es obligatorio**. No se reutiliza `"cancelar"`
   porque esa es la del validador (desde EN_VALIDACION). Todo lo demás (todo o nada, `SELECT … FOR UPDATE`,
   Centros autorizados, cabecera TERMINADA cuando ya no queda nada abierto) lo hace `flujo.aplicar` como siempre.

2. **`solicitudes/templates/solicitudes/atender.html`**: el botón

   ```html
   <button name="accion" value="cancelar_dm" ... data-verbo="cancelar" data-motivo>Cancelar</button>
   ```

   `data-motivo` hace que `bandeja.js` exija motivo en los renglones marcados y `data-verbo` arma la
   confirmación "Vas a cancelar N partida(s)…".

3. **`solicitudes/views.py`**: el texto del mensaje ("N partida(s) cancelada(s).") y la etiqueta del
   botón en la ficha de la partida.

## Diferencia con Excluir

| | Excluir (AMPL, MOD, STAT) | Cancelar |
|---|---|---|
| Estado final | EXCLUIDA | CANCELADA |
| Tipos | solo los que van a SAP por TXT | todos |
| Significado | SAP rechazó la línea del TXT | la partida no procede |

## El SQL que corre (por partida)

```sql
BEGIN;
SELECT * FROM solicitudes_partida WHERE id IN (...) ORDER BY id FOR UPDATE;
UPDATE solicitudes_partida SET estado = 'CANCELADA', actualizada = now() WHERE id = 123;
INSERT INTO solicitudes_evento (solicitud_id, partida_id, usuario_id, tipo, estado_anterior, estado_nuevo, motivo, ...)
VALUES (..., 'CANCELACION', 'EN_DM', 'CANCELADA', 'YA EXISTE EN SAP', ...);
COMMIT;
```

Para ver en `psql` quién canceló desde DM:

```sql
SELECT s.folio, p.numero, e.fecha, e.motivo
FROM solicitudes_evento e
JOIN solicitudes_partida p ON p.id = e.partida_id
JOIN solicitudes_solicitud s ON s.id = e.solicitud_id
WHERE e.tipo = 'CANCELACION' AND e.estado_anterior = 'EN_DM'
ORDER BY e.fecha DESC;
```

## Probar en Windows

```bat
cd C:\proyectos\WebDM_v0
git pull
python manage.py test solicitudes.tests.test_flujo solicitudes.tests.test_bandejas
python manage.py runserver
```

No hay migración. En producción: `sudo /srv/webdm/scripts/actualizar.sh`.
