# Fase 5: despliegue en Ubuntu dentro de la intranet

> Procedimiento completo de instalación tal como quedó en producción (incluida la CA interna, logos y actualizaciones): [guia-instalacion-servidor.md](guia-instalacion-servidor.md).

Decisión de Dave (30-nov-2026): por ahora WebDM se instala en un servidor Ubuntu **dentro de la intranet**. El acceso por internet queda para después (la opción recomendada entonces es Cloudflare Tunnel).

Supuestos de esta guía (cámbialos si tu caso es otro):

| Dato | Supuesto |
| --- | --- |
| Sistema | Ubuntu Server 24.04 LTS, servidor solo para WebDM (confirmado por Dave) |
| PostgreSQL | **18**, la misma versión que usas en Windows (ver paso 3) |
| Dirección | `https://192.168.107.1` (Dave, 30-nov-2026). Confirma con TI que esa IP es del servidor: una IP terminada en `.1` suele ser la puerta de enlace (router) de la red |
| HTTPS | **Sí**, dentro de la intranet (Dave, 30-nov-2026). Paso 9 |
| Carpeta | `/srv/webdm`, con un usuario del sistema llamado `webdm` |

## 0. Cómo queda armado

```
Navegador (PC de la intranet)
   │  https://192.168.107.1
   ▼
Nginx  (puerto 443; el 80 redirige a https)  ── /static/ ──► /srv/webdm/staticfiles  (CSS, JS, logos)
   │  todo lo demás
   ▼
Gunicorn (127.0.0.1:8000, varios procesos)  ◄── systemd lo arranca y lo vigila
   │
   ▼
Django (WebDM)  ──►  PostgreSQL 18 (localhost:5432)
   │
   └─► /srv/webdm/media (imágenes)    /srv/webdm/logs (bitácoras)

cron (usuario webdm): 00:30 respaldo.sh   01:00 vencimientos.sh
```

Por qué tres programas y no solo `runserver`:

- **`runserver`** es para desarrollo: atiende una petición a la vez, no se levanta solo si se cae, y Django mismo dice que no es seguro en producción.
- **Gunicorn** ejecuta Django con varios procesos en paralelo.
- **Nginx** es la puerta de entrada: recibe a los navegadores, sirve los archivos estáticos muy rápido y le pasa el resto a Gunicorn. También cifra la conexión (HTTPS).
- **systemd** es el administrador de servicios de Ubuntu: arranca Gunicorn al encender el servidor y lo reinicia si falla.

## 1. Lo que cambió en el repositorio

| Archivo | Para qué |
| --- | --- |
| `config/settings.py` | Bitácora de errores `logs/webdm.log` y opciones de HTTPS que se activan desde el `.env`. |
| `.env.example` | Variables nuevas para el servidor (comentadas). |
| `requirements.txt` | `gunicorn` (solo se instala en Linux; en Windows pip lo salta). |
| `static/vendor/bootstrap-5.3.3/` y `templates/base.html` | Bootstrap ya viene dentro del portal, no de internet (cdn.jsdelivr.net): funciona aunque las PCs no tengan salida a internet. |
| `deploy/gunicorn.conf.py` | Configuración de Gunicorn. |
| `deploy/webdm.service` | Servicio de systemd. |
| `deploy/nginx-webdm.conf` | Sitio de Nginx. |
| `deploy/logrotate-webdm` | Rotación semanal de las bitácoras. |
| `deploy/crontab-webdm` | Respaldo 00:30 y vencimientos 01:00. |
| `scripts/respaldo.sh` | Respaldo diario de la base y las imágenes. |
| `scripts/actualizar.sh` | Actualización: respaldo → git pull → migrate → collectstatic → reinicio. |

### 1.1 La bitácora de errores (`logs/webdm.log`)

Con `DEBUG=False` el usuario solo ve "Error del servidor (500)". Ya no aparece la página amarilla con el detalle, y está bien: esa página enseña código y configuración a cualquiera. El detalle ahora queda en `logs/webdm.log`. Lo que se escribe ahí:

| Logger | Qué registra |
| --- | --- |
| `django.request` (ERROR) | Cada error 500, con el traceback completo (archivo y línea). |
| `django.security` (WARNING) | Peticiones con un nombre de servidor no permitido, fallas de CSRF, etc. |
| `webdm` (INFO) | Libre para mensajes propios: `logging.getLogger("webdm").info("...")`. |

Ejemplo real de un renglón (probado con alguien entrando con un nombre no permitido):

```
2026-11-30 12:29:16 ERROR django.security.DisallowedHost Invalid HTTP_HOST header: 'evil.com'. You may need to add 'evil.com' to ALLOWED_HOSTS.
```

En Windows también lo vas a ver aparecer en `C:\proyectos\WebDM_v0\logs\webdm.log` (Python lo rota a los 5 MB). En Ubuntu lo rota `logrotate` cada semana.

La propuesta más amplia de bitácoras (pantalla Bitácora para ADMIN y registro de logins fallidos) sigue pendiente de tu respuesta; esto es solo la base.

### 1.2 Probar el cambio en Windows antes de subir al servidor

```powershell
cd C:\proyectos\WebDM_v0
.\.venv\Scripts\Activate.ps1
git fetch origin
git checkout claude/project-thread-sl8nk3
git pull
pip install -r requirements.txt   # no instala nada nuevo en Windows
python manage.py migrate          # tabla nueva de la pantalla Respaldos
python manage.py test             # 240 pruebas
python manage.py runserver
```

Abre `http://localhost:8000`, entra normalmente y luego revisa que exista `logs\webdm.log` (puede estar vacío: solo se llena con errores).

## 2. Preparar Ubuntu

Entra al servidor por SSH desde PowerShell (`ssh tu_usuario@192.168.107.1`) y ejecuta:

```bash
sudo apt update && sudo apt upgrade -y
# Hora de México: cron y las fechas de los respaldos usan la hora del servidor.
sudo timedatectl set-timezone America/Mexico_City
timedatectl                      # debe decir America/Mexico_City
# Python, git, Nginx y rsync (copia de las imágenes en el respaldo)
sudo apt install -y python3-venv python3-pip git nginx rsync
```

Firewall: solo dejamos entrar SSH (22) y HTTP (80).

```bash
sudo ufw allow OpenSSH
sudo ufw allow 'Nginx Full'      # puertos 80 (redirige) y 443 (HTTPS)
sudo ufw enable
sudo ufw status
```

PostgreSQL (5432) **no** se abre: solo Django, desde la misma máquina, habla con la base.

## 3. PostgreSQL 18

Ubuntu 24.04 trae PostgreSQL 16, pero tu respaldo sale de un PostgreSQL 18 de Windows, y `pg_restore` de una versión vieja no puede leer el respaldo de una nueva. Por eso instalamos la 18 del repositorio oficial de PostgreSQL (PGDG):

```bash
sudo apt install -y postgresql-common
sudo /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh   # pide Enter para continuar
sudo apt install -y postgresql-18
psql --version                   # psql (PostgreSQL) 18.x
```

Crea el usuario y la base de WebDM. `sudo -u postgres psql` entra como el superusuario de PostgreSQL:

```bash
sudo -u postgres psql
```

```sql
-- Usa una contraseña larga; la vas a poner en el .env (paso 5).
CREATE ROLE webdm LOGIN PASSWORD 'una-contraseña-larga';
CREATE DATABASE webdm OWNER webdm ENCODING 'UTF8' TEMPLATE template0;
\q
```

`ENCODING 'UTF8'` garantiza que la Ñ y los acentos se guarden bien. `TEMPLATE template0` es necesario para poder elegir la codificación.

## 4. Usuario `webdm` y el código

Un usuario del sistema sin contraseña ni shell de inicio: nadie entra con él, solo ejecuta WebDM.

```bash
sudo adduser --system --group --no-create-home --home /srv/webdm webdm
sudo mkdir /srv/webdm
sudo chown webdm:webdm /srv/webdm
sudo chmod 755 /srv/webdm        # Nginx (usuario www-data) necesita entrar a staticfiles

# El repositorio es público, así que se clona sin contraseña.
sudo -u webdm git clone https://github.com/dxdagp/WebDM_v0.git /srv/webdm

# Entorno virtual y dependencias (aquí sí se instala gunicorn)
sudo -u webdm python3 -m venv /srv/webdm/.venv
sudo -u webdm /srv/webdm/.venv/bin/pip install -r /srv/webdm/requirements.txt
```

`sudo -u webdm` significa "ejecuta este comando como el usuario webdm". Así todos los archivos quedan con dueño `webdm`.

Si algún día vuelves privado el repositorio, el servidor necesitará una "deploy key" de GitHub para hacer `git pull`.

## 5. El archivo `.env` del servidor

Genera una SECRET_KEY nueva (no reutilices la de Windows):

```bash
sudo -u webdm /srv/webdm/.venv/bin/python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"
```

```bash
sudo -u webdm nano /srv/webdm/.env
```

```ini
DJANGO_SECRET_KEY=pega-aquí-la-clave-generada
DJANGO_DEBUG=false
DJANGO_ALLOWED_HOSTS=192.168.107.1
DJANGO_HTTPS=true
DJANGO_CSRF_TRUSTED_ORIGINS=https://192.168.107.1
DJANGO_TIME_ZONE=America/Mexico_City
DJANGO_MEDIA_ROOT=/srv/webdm/media
DJANGO_LOG_DIR=/srv/webdm/logs

DB_NAME=webdm
DB_USER=webdm
DB_PASSWORD=una-contraseña-larga
DB_HOST=localhost
DB_PORT=5432
```

```bash
sudo chmod 600 /srv/webdm/.env   # solo webdm puede leerlo (tiene contraseñas)
```

- **`DJANGO_DEBUG=false`** es lo más importante: con `true` cualquier error enseña código y configuración.
- **`DJANGO_HTTPS=true`** y **`DJANGO_CSRF_TRUSTED_ORIGINS`**: ver el paso 9.
- **`DJANGO_ALLOWED_HOSTS`** lista la IP y/o el nombre con los que entran los usuarios. Si alguien entra con otro, Django responde 400 (Bad Request). Es una protección contra un ataque llamado "Host header injection".

## 6. Pasar los datos de Windows a Ubuntu

Si prefieres empezar en limpio, salta este paso y en el paso 7 crea el administrador con `createsuperuser`.

### 6.1 En Windows (PowerShell)

```powershell
cd C:\proyectos\WebDM_v0
# Respaldo de la base en formato "custom" (-Fc): comprimido, se restaura con pg_restore.
& "C:\Program Files\PostgreSQL\18\bin\pg_dump.exe" -h localhost -U webdm -Fc -f webdm.dump webdm
# Copia el respaldo y la carpeta de imágenes al servidor (Windows 10/11 ya trae scp).
scp webdm.dump tu_usuario@192.168.107.1:/tmp/
scp -r media tu_usuario@192.168.107.1:/tmp/media
```

Si en tu `.env` de Windows `DJANGO_MEDIA_ROOT` apunta a otra carpeta, copia esa en lugar de `media`.

### 6.2 En Ubuntu

```bash
# Restaura conectándose como webdm: todas las tablas quedan con dueño webdm.
#   --no-owner      no intenta poner los dueños de Windows
#   --no-privileges no copia permisos de usuarios que aquí no existen
pg_restore -h localhost -U webdm -d webdm --no-owner --no-privileges /tmp/webdm.dump
# (pide la contraseña de webdm)

# Imágenes
sudo mv /tmp/media /srv/webdm/media
sudo chown -R webdm:webdm /srv/webdm/media
rm /tmp/webdm.dump
```

Revisa que llegaron los datos:

```bash
psql -h localhost -U webdm webdm -c "SELECT flujo, count(*) FROM solicitudes_solicitud GROUP BY flujo;"
psql -h localhost -U webdm webdm -c "SELECT count(*) FROM usuarios_usuario;"
```

Los usuarios y contraseñas viajan con la base: entras con los mismos de Windows.

## 7. Migrar, juntar estáticos y revisar

```bash
cd /srv/webdm
sudo -u webdm .venv/bin/python manage.py migrate          # con datos de Windows al día: "No migrations to apply"
sudo -u webdm .venv/bin/python manage.py collectstatic --noinput
sudo -u webdm .venv/bin/python manage.py check --deploy
# Solo si empezaste en limpio:
# sudo -u webdm .venv/bin/python manage.py createsuperuser
```

- **`collectstatic`** copia el CSS, JS y logos de todas las apps a `staticfiles/` para que Nginx los sirva. Con `DEBUG=False` Django ya no los sirve.
- **`check --deploy`** revisa la configuración de producción. Con `DJANGO_HTTPS=true` quedan 2 avisos normales: `W008` (redirigir a https) lo resuelve Nginx, y `W004` (HSTS) lo dejamos apagado a propósito: en una intranet es fácil equivocarse con él y no se puede deshacer en los navegadores.

Prueba Gunicorn a mano antes de crear el servicio:

```bash
sudo -u webdm .venv/bin/gunicorn -c deploy/gunicorn.conf.py config.wsgi
# En otra terminal SSH:  curl -I http://127.0.0.1:8000/login/   → HTTP/1.1 200 OK
# Ctrl+C para detenerlo
```

## 8. systemd: Gunicorn como servicio

```bash
sudo cp /srv/webdm/deploy/webdm.service /etc/systemd/system/webdm.service
sudo systemctl daemon-reload            # systemd lee el archivo nuevo
sudo systemctl enable --now webdm       # lo activa al arrancar y lo inicia ya
sudo systemctl status webdm             # debe decir "active (running)"
```

Lee `deploy/webdm.service`: cada renglón está comentado. Lo esencial es `User=webdm` (no corre como root), `WorkingDirectory=/srv/webdm` y `Restart=on-failure`.

## 9. Certificado HTTPS y Nginx

Con HTTPS la contraseña y los datos viajan cifrados por la red interna. Hace falta un certificado, de una de dos fuentes:

- **De la CA interna de la empresa** (si TI tiene una, p. ej. con Active Directory). Es lo mejor: los navegadores de la empresa ya confían en ella y no sale ningún aviso. Pídele a TI un certificado para la IP `192.168.107.1` (y para el nombre, si después lo dan de alta en el DNS). Te entregan dos archivos: el certificado (`.crt`) y su llave privada (`.key`).
- **Autofirmado** (mientras TI lo entrega, o si no hay CA interna). Funciona y cifra igual, pero cada navegador mostrará "La conexión no es privada" hasta que se instale el certificado en las PCs (TI puede hacerlo por directiva de grupo).

Los dos van en la misma ruta, `/etc/ssl/webdm/`. Autofirmado, válido 3 años:

```bash
sudo mkdir -p /etc/ssl/webdm
sudo openssl req -x509 -newkey rsa:2048 -nodes -days 1095 \
  -keyout /etc/ssl/webdm/webdm.key -out /etc/ssl/webdm/webdm.crt \
  -subj "/CN=192.168.107.1" -addext "subjectAltName=IP:192.168.107.1"
sudo chmod 600 /etc/ssl/webdm/webdm.key       # la llave privada solo la lee root
```

`subjectAltName=IP:...` es lo que el navegador compara con la dirección que escribiste; sin él, Chrome y Edge rechazan el certificado aunque el CN coincida. Si TI te da el suyo, cópialo encima con los mismos nombres (`webdm.crt`, `webdm.key`) y recarga Nginx.

Ahora Nginx. `deploy/nginx-webdm.conf` ya trae la IP `192.168.107.1`, el bloque del puerto 443 con el certificado y el del puerto 80 que redirige a https:

```bash
sudo cp /srv/webdm/deploy/nginx-webdm.conf /etc/nginx/sites-available/webdm
sudo ln -s /etc/nginx/sites-available/webdm /etc/nginx/sites-enabled/webdm
sudo rm /etc/nginx/sites-enabled/default        # quita la página "Welcome to nginx"
sudo nginx -t                                   # revisa la sintaxis
sudo systemctl reload nginx
```

Desde cualquier PC de la intranet abre `https://192.168.107.1` (y prueba también `http://192.168.107.1`: debe pasarte a https). Debe aparecer el login de WebDM con sus estilos y logos.

Qué hacen las dos variables del `.env` (paso 5) en `config/settings.py`: `DJANGO_HTTPS=true` activa `SECURE_PROXY_SSL_HEADER`, que le dice a Django que confíe en la cabecera `X-Forwarded-Proto` que pone Nginx (entre Nginx y Gunicorn la conexión es HTTP dentro del mismo servidor), y `SESSION_COOKIE_SECURE`/`CSRF_COOKIE_SECURE`, que hacen que las cookies solo viajen por HTTPS. `DJANGO_CSRF_TRUSTED_ORIGINS` es obligatorio en Django 4+ para aceptar formularios enviados desde `https://`.

`client_max_body_size 0` quita el límite de 1 MB que Nginx trae por omisión (importar el TXT del catálogo SAP, imágenes). `proxy_read_timeout 300s` da 5 minutos a las importaciones grandes, igual que el `timeout` de Gunicorn.

## 10. Tareas programadas: respaldos y vencimientos

```bash
# Carpeta de respaldos
sudo mkdir -p /var/backups/webdm
sudo chown webdm:webdm /var/backups/webdm
sudo chmod 700 /var/backups/webdm

# Carga las dos tareas en el crontab del usuario webdm
sudo crontab -u webdm /srv/webdm/deploy/crontab-webdm
sudo crontab -u webdm -l

# Pruébalas ya, sin esperar a la noche
sudo -u webdm /srv/webdm/scripts/respaldo.sh
ls -lh /var/backups/webdm               # y en el portal: Administración → Respaldos
sudo -u webdm /srv/webdm/scripts/vencimientos.sh
tail /srv/webdm/logs/vencimientos.log
```

- `respaldo.sh` corre a las **00:30**. Deja `webdm-AAAAMMDD-HHMM.dump` (la base de ese día; se conservan 14 días) y actualiza la carpeta `media/` con las imágenes (copia **incremental**, decisión de Dave del 30-nov-2026):
    - La primera noche copia todas las imágenes; cada noche siguiente agrega solo las nuevas a esa misma carpeta (`rsync -a`).
    - De `media/` nunca se borra nada: la limpieza de 14 días solo toca los `.dump`, y si alguien quita una imagen en el portal, su copia se queda. Así **todas** las imágenes están siempre en una sola carpeta.
    - Antes se guardaba un `.tar.gz` completo cada noche (14 copias de todo); así el disco necesario baja de 150 a 80 GB.
- Lee la contraseña del `.env` sin ejecutarlo. Cada corrida termina en `logs/respaldo.log` con un renglón `OK respaldo …` o `ERROR respaldo …` con el mensaje del error justo arriba (contraseña mala, disco lleno, etc.).
- `vencimientos.sh` corre a la **1:00**, como en Windows (fase 4f). Va después del respaldo a propósito: si el job hiciera algo inesperado, el respaldo de esa noche está justo antes.

**Importante:** un respaldo en el mismo disco no sirve si el disco falla. Copia `/var/backups/webdm` a otra máquina o carpeta de red con regularidad (por ejemplo, con `rsync` o WinSCP desde Windows).

### 10.1 Pantalla Respaldos (solo ADMIN)

Aprobada por Dave el 30-nov-2026: guarda solo la información general de cada respaldo.

- Menú **Administración → Respaldos** (`/respaldos/`): los últimos 30, con fecha y hora, resultado (OK / Error), tamaño de la base, tamaño de las imágenes, duración y el motivo si falló.
- En la página de inicio, ADMIN ve un aviso rojo si el último respaldo falló o tiene más de 26 horas (24 h + 2 de holgura).
- Cómo llega el dato: al terminar, `respaldo.sh` corre `manage.py registrar_respaldo`, que hace un solo `INSERT INTO core_registrorespaldo (...)`. Si falló, manda como motivo los últimos 5 renglones de esa corrida en `logs/respaldo.log`.
- Si lo que falla es la propia base de datos, no se puede registrar nada en ella. Por eso existe el aviso de 26 horas: al día siguiente ADMIN ve que falta el respaldo.
- Código: `core/models.py` (modelo `RegistroRespaldo`), `core/management/commands/registrar_respaldo.py`, `core/respaldos.py` (regla del aviso), `core/views.py` y `core/templates/core/respaldos.html`. Migración nueva: `core/migrations/0001_initial.py` (la aplica `migrate`).

Para verla en tu Windows sin esperar a la noche (el script es de Linux, así que registra uno a mano):

```powershell
python manage.py migrate
python manage.py registrar_respaldo --inicio 1796106600 --resultado ERROR --motivo "prueba: disco lleno"
```

### 10.2 Rotación de bitácoras

```bash
sudo cp /srv/webdm/deploy/logrotate-webdm /etc/logrotate.d/webdm
sudo logrotate -d /etc/logrotate.d/webdm        # simulación: no cambia nada
```

Cada semana `webdm.log` pasa a `webdm.log.1`, las viejas se comprimen y se guardan 8 semanas.

## 11. Dónde ver qué pasa

| Qué | Dónde | Cómo verlo |
| --- | --- | --- |
| Errores de Django (500, seguridad) | `/srv/webdm/logs/webdm.log` | `tail -f /srv/webdm/logs/webdm.log` |
| Cada petición y arranques de Gunicorn | journal de systemd | `sudo journalctl -u webdm -f` |
| Peticiones que llegan a Nginx | `/var/log/nginx/webdm.access.log` | `sudo tail -f /var/log/nginx/webdm.access.log` |
| Errores de Nginx (502, 413…) | `/var/log/nginx/webdm.error.log` | `sudo tail /var/log/nginx/webdm.error.log` |
| Job de vencimientos | `/srv/webdm/logs/vencimientos.log` | `tail /srv/webdm/logs/vencimientos.log` |
| Respaldos | `/srv/webdm/logs/respaldo.log` | `tail /srv/webdm/logs/respaldo.log` |

## 12. Renovar el certificado

El autofirmado del paso 9 dura 3 años; el de la CA interna, lo que diga TI. Para ver cuándo vence:

```bash
sudo openssl x509 -in /etc/ssl/webdm/webdm.crt -noout -enddate
```

Para renovarlo, repite el comando de creación (o copia el nuevo de TI) y `sudo systemctl reload nginx`.

## 13. Actualizar WebDM

Cuando se fusione un PR nuevo a `main`:

```bash
sudo /srv/webdm/scripts/actualizar.sh
```

Hace, en orden y deteniéndose al primer error:

1. Respaldo (`respaldo.sh`).
2. `git pull --ff-only origin main` (falla si alguien editó archivos a mano en el servidor; no se pierde nada).
3. `pip install -r requirements.txt`.
4. `migrate`.
5. `collectstatic`.
6. `check --deploy`.
7. `systemctl restart webdm`.

Como el reinicio es lo último, si algo falla antes el portal sigue funcionando con la versión anterior. La excepción es el paso 4: si una migración se aplicó y luego algo falla, restaura el respaldo del paso 1 (siguiente sección).

## 14. Restaurar un respaldo

```bash
sudo systemctl stop webdm
sudo -u postgres dropdb webdm
sudo -u postgres createdb -O webdm -E UTF8 -T template0 webdm
pg_restore -h localhost -U webdm -d webdm --no-owner --no-privileges /var/backups/webdm/webdm-20261201-0030.dump
# Imágenes (si hace falta): la copia de respaldo tiene TODAS; rsync devuelve las que falten.
sudo rsync -a /var/backups/webdm/media/ /srv/webdm/media/
sudo chown -R webdm:webdm /srv/webdm/media
sudo systemctl start webdm
```

## 15. Problemas comunes

| Síntoma | Causa probable | Qué hacer |
| --- | --- | --- |
| **400 Bad Request** | Entraste con una IP o nombre que no está en `DJANGO_ALLOWED_HOSTS` | Agrégalo al `.env` y `sudo systemctl restart webdm`. `webdm.log` dice cuál fue. |
| **502 Bad Gateway** | Gunicorn no está corriendo | `sudo systemctl status webdm` y `sudo journalctl -u webdm -n 50`. Suele ser un error en el `.env`. |
| **Página sin estilos** | Faltó `collectstatic` o Nginx no puede leer `staticfiles` | Corre `collectstatic`; revisa `sudo chmod 755 /srv/webdm`. |
| **413 Request Entity Too Large** | Falta `client_max_body_size 0` | Revisa el sitio de Nginx. |
| **504 Gateway Timeout** en una importación | Tardó más de 5 minutos | Sube `timeout` en `deploy/gunicorn.conf.py` y `proxy_read_timeout` en Nginx. |
| **403 CSRF** al enviar formularios | Falta `DJANGO_CSRF_TRUSTED_ORIGINS` o no coincide con la dirección | Paso 5. |
| **"La conexión no es privada"** | Certificado autofirmado no instalado en la PC | Paso 9: certificado de la CA interna o instalar el autofirmado en las PCs. |

## 16. Pruebas que hice

En un Ubuntu con PostgreSQL, Nginx y Gunicorn reales, usando estos mismos archivos:

- Las 240 pruebas pasan con la configuración nueva (10 nuevas de la pantalla Respaldos).
- Gunicorn arranca con `deploy/gunicorn.conf.py`; `/login/` responde 200 a través de Nginx y los estáticos (`/static/css/webdm.css`) también.
- Un nombre de servidor no permitido responde 400 y queda registrado en `logs/webdm.log`.
- `nginx -t` acepta `deploy/nginx-webdm.conf`.
- `respaldo.sh` genera el `.dump` y `pg_restore -l` lo lee (37 tablas con datos).

## 17. Lo que sigue

- Tu respuesta a la propuesta de bitácoras (pantalla Bitácora para ADMIN y logins fallidos).
- Acceso desde internet, cuando lo decidas (recomendado: Cloudflare Tunnel, sin abrir puertos del router).
