# Seguridad: intentos fallidos, IP real y Nginx (1-dic-2026; bloqueo hasta restablecer, 2-dic-2026)

Cuatro mejoras del diagnóstico de seguridad que pidió Dave:

| # | Qué | Dónde |
|---|-----|-------|
| 1 | Bloqueo tras 5 contraseñas equivocadas seguidas, hasta que ADMIN restablezca la contraseña, y registro de cada intento fallido | `usuarios/intentos.py`, tabla `usuarios_intentologin` |
| 4 | La bitácora guarda la IP real de la PC (antes siempre salía 127.0.0.1) | `usuarios/intentos.py` → `ip_cliente()` |
| 5 | Tope de subida: 200 MB (2 GB en importar y modificación masiva) | `deploy/nginx-webdm.conf` |
| 6 | HSTS y `server_tokens off` | `deploy/nginx-webdm.conf` |

## 1. Freno a la fuerza bruta

**El problema.** "Fuerza bruta" es probar contraseñas una tras otra hasta atinarle. Antes, la pantalla de login aceptaba intentos sin fin: un programa en cualquier PC de la red podía probar miles por minuto contra `/login/` o `/admin/login/`, y nadie se enteraba.

**La regla.** 5 intentos fallidos seguidos del **mismo usuario** desde la **misma IP** bloquean esa combinación **hasta que ADMIN restablezca su contraseña** (decisión de Dave, 2-dic-2026; la primera versión liberaba a los 15 minutos). Mientras está bloqueado, ni siquiera se revisa la contraseña: aunque escriba la correcta, no entra. El bloqueo no caduca con el tiempo.

- **Por qué usuario + IP.** Si fuera solo por usuario, alguien podría dejar sin acceso a otra persona a propósito, escribiendo mal su contraseña 5 veces. Así, el bloqueo solo afecta a la PC desde la que se estaba probando.
- **"Seguidos"** = desde su último inicio de sesión correcto o desde su último cambio de contraseña, lo que sea más reciente. Entrar bien reinicia la cuenta.
- **Restablecer la contraseña desbloquea** todas las PCs de ese usuario, porque los fallos anteriores al cambio ya no cuentan.
- **Mayúsculas.** `Ana`, `ana ` y `ANA` cuentan como el mismo usuario.
- **Los intentos durante el bloqueo** se registran (con "ya estaba bloqueado" = Sí), pero no alargan el bloqueo.

El número de intentos está en `config/settings.py`:

```python
LOGIN_INTENTOS = 5
```

**Cómo se ve.** En el login aparece un aviso amarillo: *"Tu usuario quedó bloqueado en esta PC por demasiados intentos fallidos. Pide a un ADMIN que restablezca tu contraseña para volver a entrar."* El panel (`/admin/`) tiene su propia pantalla de login y lleva el mismo freno.

**Cómo desbloquea ADMIN.** Panel → Usuarios. La lista tiene la columna **Bloqueado**, y la ficha del usuario dice *"BLOQUEADO desde 192.168.x.x"*. En la ficha, en **Contraseña**, el botón para restablecerla: se pone una contraseña temporal, el usuario entra con ella y WebDM le pide cambiarla (igual que siempre).

**Si el bloqueado es el único ADMIN** (nadie puede entrar al panel para restablecerla), en el servidor:

```bash
cd /srv/webdm
sudo -u webdm .venv/bin/python manage.py changepassword NOMBRE_DEL_USUARIO
```

`changepassword` también cuenta como cambio de contraseña, así que desbloquea.

### Cómo sabe WebDM cuándo cambió la contraseña

Campo nuevo `Usuario.password_cambiada` (migración `usuarios/0006_password_cambiada`):

```sql
ALTER TABLE "usuarios_usuario" ADD COLUMN "password_cambiada" timestamp with time zone NULL;
```

Django llama al método `set_password()` en **todos** los caminos para cambiar una contraseña: el panel, la pantalla Cambiar contraseña y `manage.py changepassword`. En `usuarios/models.py` ese método se amplía para anotar la fecha:

```python
def set_password(self, raw_password):
    super().set_password(raw_password)          # lo que Django ya hacía: guardar el hash
    self.password_cambiada = timezone.now()     # lo nuevo: anotar cuándo
```

`super()` llama a la versión original de Django; después se agrega una línea. La fecha se guarda en la base junto con la contraseña, en el mismo `save()`. Los usuarios que ya existían tienen el campo vacío (NULL) hasta su próximo cambio de contraseña. Mientras tanto cuentan desde su último inicio de sesión correcto.

**Dónde se consulta.** Panel → Usuarios → **Intentos fallidos de inicio de sesión**. Solo lectura (nadie puede editarlos ni borrarlos desde el panel). Muestra fecha, el usuario **tal como se escribió** (aunque no exista: eso también interesa), IP y navegador. Muchos renglones seguidos de una misma IP = alguien adivinando.

### Cómo funciona, paso a paso

`usuarios/intentos.py` tiene tres piezas:

1. **`al_fallar()`**: Django manda la señal `user_login_failed` cada vez que el usuario o la contraseña no coinciden. La conectamos en `usuarios/apps.py` (igual que ya se hacía con `user_logged_in` para la bitácora de sesiones) y guarda un renglón en `IntentoLogin`. Django ya tapa la contraseña en esa señal: **nunca se guarda lo que se escribió como contraseña**.
2. **`FrenoMixin`**: un *mixin* es una clase que se "mezcla" con otra para agregarle comportamiento. Se mezcla con los dos formularios de login de Django (`AuthenticationForm` del portal y `AdminAuthenticationForm` del panel). Su `clean()` corre **antes** de comparar la contraseña: si la combinación usuario + IP está bloqueada, corta ahí.
3. **`config/urls.py`** le dice a cada pantalla qué formulario usar:
   ```python
   path("login/", auth_views.LoginView.as_view(authentication_form=FormularioLogin), name="login"),
   admin.site.login_form = FormularioLoginAdmin
   ```

### La tabla nueva (migración `usuarios/0005_intentos_login`)

SQL que genera Django (`python manage.py sqlmigrate usuarios 0005`):

```sql
CREATE TABLE "usuarios_intentologin" (
    "id" bigint NOT NULL PRIMARY KEY GENERATED BY DEFAULT AS IDENTITY,
    "fecha" timestamp with time zone NOT NULL,
    "usuario" varchar(150) NOT NULL,
    "ip" inet NULL,
    "user_agent" varchar(500) NOT NULL,
    "bloqueado" boolean NOT NULL
);
CREATE INDEX "usuarios_intentologin_fecha_3076258b" ON "usuarios_intentologin" ("fecha");
CREATE INDEX "intento_usuario_ip_fecha" ON "usuarios_intentologin" ("usuario", "ip", "fecha");
```

- `inet` es el tipo de PostgreSQL para direcciones IP: rechaza texto que no sea una IP y permite buscar por red (ver ejercicios).
- El índice `intento_usuario_ip_fecha` es justo el de la consulta del bloqueo, que corre en cada intento de login:
  ```sql
  SELECT count(*) FROM usuarios_intentologin
   WHERE usuario = 'ana' AND ip = '192.168.106.25' AND NOT bloqueado
     AND fecha > GREATEST(<último inicio correcto>, <usuarios_usuario.password_cambiada>);
  ```

Consultas útiles en `psql`:

```sql
-- Últimos 20 intentos fallidos
SELECT fecha AT TIME ZONE 'America/Mexico_City' AS fecha, usuario, ip, bloqueado
  FROM usuarios_intentologin ORDER BY fecha DESC LIMIT 20;

-- ¿Quién está bloqueado? (5 o más fallos seguidos). La columna "Bloqueado" del panel hace lo mismo.
SELECT i.usuario, i.ip, count(*) AS fallos, max(i.fecha) AT TIME ZONE 'America/Mexico_City' AS ultimo
  FROM usuarios_intentologin i
  JOIN usuarios_usuario u ON lower(u.username) = i.usuario
 WHERE NOT i.bloqueado
   AND i.fecha > GREATEST(
         COALESCE(u.password_cambiada, '-infinity'),
         COALESCE((SELECT max(b.inicio) FROM usuarios_bitacorasesion b WHERE b.usuario_id = u.id), '-infinity'))
 GROUP BY i.usuario, i.ip HAVING count(*) >= 5;

-- IPs con más fallos en la última semana
SELECT ip, count(*) FROM usuarios_intentologin
 WHERE fecha > now() - interval '7 days' GROUP BY ip ORDER BY 2 DESC;
```

**Desbloquear SIN cambiar la contraseña** (solo para pruebas; lo normal es restablecerla). Se mueve la fecha de "contraseña cambiada" a ahora, y así los fallos anteriores dejan de contar sin borrar el registro:

```sql
UPDATE usuarios_usuario SET password_cambiada = now() WHERE username = 'ana';
```

## 4. La IP real detrás de Nginx

En el servidor, el navegador habla con **Nginx**, y Nginx le pasa la petición a **Gunicorn** (Django) en `127.0.0.1:8000`. Por eso Django siempre veía como IP `127.0.0.1` (la propia máquina): la bitácora de sesiones no servía para saber desde qué PC entró alguien, y el bloqueo de arriba habría bloqueado a **todos** a la vez.

Nginx ya mandaba la IP verdadera en la cabecera `X-Real-IP`:

```nginx
proxy_set_header X-Real-IP $remote_addr;
```

`ip_cliente()` la usa **solo si la petición viene de 127.0.0.1** (o sea, de Nginx). Si una PC cualquiera mandara su propia cabecera `X-Real-IP` inventada, se ignora. Y Nginx siempre la sobrescribe con la IP real, así que tampoco se puede colar a través de él. En Windows con `runserver` no hay Nginx ni cabecera, y se usa la IP directa como antes.

Las sesiones viejas en la bitácora siguen con `127.0.0.1`; las nuevas ya traen la IP de la PC.

## 5. Tope de subida en Nginx

Antes: `client_max_body_size 0` = sin límite. Nginx guarda en disco **todo** lo que le mandan antes de pasárselo a Django, así que alguien, **aun sin iniciar sesión**, podía mandar un archivo enorme y llenar el disco del servidor.

Ahora:

- **200 MB** para todo el portal. Alcanza de sobra para capturas grandes con imágenes (cada imagen, máximo 10 MB).
- **2 GB** solo en `/catalogo-sap/importar/` y `/catalogo-sap/masiva/` (TXT del catálogo SAP, que pueden ser muy grandes). Django igual exige ADMIN o DM ahí.

Si un archivo pasa del tope, el navegador muestra **413 Request Entity Too Large**. Para cambiarlo, edita el número en `/etc/nginx/sites-available/webdm` y recarga Nginx (pasos de abajo).

De paso, las cabeceras `proxy_set_header` y los tiempos `proxy_*_timeout` se subieron al nivel del `server`: así los heredan los dos `location` sin repetirlos.

## 6. HSTS y `server_tokens off`

- **`server_tokens off`**: Nginx deja de anunciar su versión (`Server: nginx/1.24.0` → `Server: nginx`) en las cabeceras y en sus páginas de error. Saber la versión exacta le ahorra trabajo a un atacante.
- **HSTS** (`Strict-Transport-Security`): le dice al navegador "durante un año, este sitio va solo por https://; no aceptes http:// ni dejes saltarse un error de certificado".
  **Ojo:** por norma, los navegadores **ignoran HSTS cuando se entra por IP** (`https://192.168.107.1`). Empieza a funcionar el día que haya un nombre en el DNS (por ejemplo `webdm.empresa.local`). No estorba dejarlo desde ya; y como el navegador solo lo toma si el certificado es válido, las PCs que aún no tienen `ca.crt` no se ven afectadas.

## Probar en Windows (desarrollo)

En PowerShell, dentro de `C:\proyectos\WebDM_v0` con el entorno activado:

```powershell
git fetch origin
git checkout claude/project-thread-nsvc70
python manage.py migrate
python manage.py test usuarios
python manage.py runserver
```

Debe decir `Ran 24 tests ... OK`. Luego abre `http://127.0.0.1:8000/login/`, escribe 5 veces mal la contraseña de un usuario de prueba y, a la sexta, aunque sea la correcta, verás el aviso amarillo. En el panel → **Intentos fallidos de inicio de sesión** aparecen los 5 (y el sexto con "ya estaba bloqueado").

Para desbloquearlo: Panel → Usuarios → ese usuario → restablece su contraseña. Revisa antes que la lista muestre la palomita en **Bloqueado**.

## Instalar en el servidor (después de fusionar el PR)

Por SSH en `mtutisrv`:

**1. Código y base de datos** (respalda, baja `main`, aplica las migraciones 0005 y 0006 y reinicia):

```bash
sudo /srv/webdm/scripts/actualizar.sh
```

**2. Nginx.** `actualizar.sh` no toca Nginx: su archivo vive en `/etc/nginx`. Se copia el nuevo, se revisa y se recarga:

```bash
sudo cp /srv/webdm/deploy/nginx-webdm.conf /etc/nginx/sites-available/webdm
sudo nginx -t                    # syntax is ok / test is successful
sudo systemctl reload nginx
```

Si `nginx -t` marca error, **no recargues**: Nginx sigue funcionando con el archivo anterior en memoria. Copia el mensaje y revisamos.

**3. Verificar las cabeceras:**

```bash
curl -sI --cacert /home/davidti/ca.crt https://192.168.107.1/login/ | grep -i -E "^server|strict-transport"
```

Debe mostrar `Server: nginx` (sin número) y `Strict-Transport-Security: max-age=31536000`.

**4. Verificar la IP real.** Entra al portal desde tu PC y revisa en el panel → **Bitácora de sesiones**: la IP debe ser la de tu PC (en PowerShell, `ipconfig`), ya no `127.0.0.1`. O en `psql`:

```sql
SELECT inicio AT TIME ZONE 'America/Mexico_City', ip FROM usuarios_bitacorasesion ORDER BY inicio DESC LIMIT 3;
```

**5. Verificar el bloqueo:** igual que en Windows, con un usuario de prueba.

## Ejercicios

1. En `psql`, ¿qué pasa con `INSERT INTO usuarios_intentologin (fecha, usuario, ip, user_agent, bloqueado) VALUES (now(), 'x', 'no-soy-ip', '', false);`? ¿Quién lo rechaza, Django o PostgreSQL?
2. Con el tipo `inet` se puede buscar por red: `SELECT * FROM usuarios_intentologin WHERE ip << '192.168.106.0/24';` ¿Qué significa `<<`?
3. Cambia `LOGIN_INTENTOS` a 3 en `config/settings.py` y corre las pruebas. ¿Cuáles fallan y por qué?
4. Corre `EXPLAIN SELECT count(*) FROM usuarios_intentologin WHERE usuario = 'ana' AND ip = '10.0.0.7' AND fecha > now() - interval '1 day';` con la tabla vacía y luego con muchos renglones. ¿Cuándo usa PostgreSQL el índice `intento_usuario_ip_fecha`?
