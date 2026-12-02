# Guía de instalación de WebDM en el servidor Ubuntu

Guía de implementación de WebDM en producción, tal como quedó instalado el 30-nov-2026 en el servidor de la empresa. Sirve para tres cosas:

1. **Reinstalar** el portal desde cero (servidor nuevo, desastre, otra planta).
2. **Presentar** a TI y a la dirección cómo está armado y qué hay que cuidar.
3. **Operarlo** día a día: actualizar, respaldar, renovar el certificado, cambiar logos.

Cada paso trae los comandos, lo que hacen y **cómo verificar** que salió bien antes de pasar al siguiente. Lo que se hace desde la PC de Windows está en **PowerShell**; lo del servidor, en **bash** (terminal de Ubuntu por SSH).

La explicación de por qué se eligió cada pieza (Gunicorn, Nginx, systemd, respaldos incrementales, pantalla Respaldos) está en [fase-5.md](fase-5.md). Esta guía es el procedimiento.

## Índice

0. [Datos de la instalación](#0-datos-de-la-instalación)
1. [Cómo queda armado](#1-cómo-queda-armado)
2. [Requisitos](#2-requisitos)
3. [Conectarse al servidor desde Windows](#3-conectarse-al-servidor-desde-windows)
4. [Preparar Ubuntu](#4-preparar-ubuntu)
5. [PostgreSQL 18](#5-postgresql-18)
6. [Usuario webdm, código y entorno virtual](#6-usuario-webdm-código-y-entorno-virtual)
7. [Archivo .env](#7-archivo-env)
8. [Base de datos, estáticos y administrador](#8-base-de-datos-estáticos-y-administrador)
9. [Servicio webdm (Gunicorn con systemd)](#9-servicio-webdm-gunicorn-con-systemd)
10. [CA interna y certificado HTTPS](#10-ca-interna-y-certificado-https)
11. [Nginx](#11-nginx)
12. [Instalar la CA en las PCs](#12-instalar-la-ca-en-las-pcs)
13. [Respaldar la llave de la CA](#13-respaldar-la-llave-de-la-ca)
14. [Logos del login](#14-logos-del-login)
15. [Respaldos, vencimientos y bitácoras](#15-respaldos-vencimientos-y-bitácoras)
16. [Arranque del portal: catálogos y usuarios](#16-arranque-del-portal-catálogos-y-usuarios)
17. [Actualizar WebDM](#17-actualizar-webdm)
18. [Renovar el certificado](#18-renovar-el-certificado)
19. [Restaurar un respaldo](#19-restaurar-un-respaldo)
20. [Dónde ver qué pasa](#20-dónde-ver-qué-pasa)
21. [Problemas comunes](#21-problemas-comunes)
22. [Lista final y pendientes](#22-lista-final-y-pendientes)

## 0. Datos de la instalación

| Dato | Valor |
| --- | --- |
| Servidor | `mtutisrv`, Ubuntu Server 24.04 LTS, 4 núcleos, 7.7 GB RAM, 98 GB de disco |
| Dirección del portal | **https://192.168.107.1** (puerta de enlace de la red: 192.168.106.200) |
| Usuario SSH | `davidti` (tiene `sudo`) |
| Carpeta de la aplicación | `/srv/webdm` (repositorio de GitHub, rama `main`) |
| Usuario del sistema | `webdm` (sin contraseña ni shell; solo ejecuta el portal) |
| Entorno virtual de Python | `/srv/webdm/.venv` |
| Base de datos | PostgreSQL 18, base `webdm`, usuario `webdm`, solo escucha en `localhost` |
| Servicio | `webdm` (systemd): Gunicorn en `127.0.0.1:8000` |
| Servidor web | Nginx, puerto 443 (HTTPS); el 80 redirige a HTTPS |
| Certificado | `/etc/ssl/webdm/webdm.crt` y `webdm.key`, firmados por la CA propia **WebDM CA Interna** |
| CA interna | `/root/ca` (`ca.key` con contraseña, `ca.crt` válido 10 años) |
| Tareas programadas | cron del usuario `webdm`: respaldo 00:30, vencimientos 01:00 |
| Respaldos | `/var/backups/webdm` |
| Actualizar | `sudo /srv/webdm/scripts/actualizar.sh` |

Si instalas en otro servidor, cambia la IP `192.168.107.1` en todos los comandos y en `deploy/nginx-webdm.conf`.

## 1. Cómo queda armado

```
PC de la intranet (Edge, Chrome, Firefox)
   │  https://192.168.107.1        confía en el certificado porque tiene instalada "WebDM CA Interna"
   ▼
Nginx  :443  (el :80 redirige a https) ── /static/ ──► /srv/webdm/staticfiles (CSS, JS, logos)
   │  todo lo demás
   ▼
Gunicorn  127.0.0.1:8000 (varios procesos)  ◄── systemd (servicio webdm) lo arranca y lo vigila
   │
   ▼
Django (WebDM)  ──►  PostgreSQL 18  (localhost:5432)
   │
   └─► /srv/webdm/media (imágenes)     /srv/webdm/logs (bitácoras)

cron (usuario webdm):  00:30 respaldo.sh  ──► /var/backups/webdm
                       01:00 vencimientos.sh
```

Desde la red solo están abiertos los puertos 22 (SSH), 80 y 443. PostgreSQL y Gunicorn no se ven desde fuera del servidor.

## 2. Requisitos

**Servidor:** Ubuntu Server 24.04 LTS, mínimo 4 vCPU, 8 GB de RAM y 80 GB de disco; IP fija en la intranet; salida a internet para `apt` y `git` (GitHub).

**PC de Windows del administrador:** Windows 10/11 (ya traen `ssh` y `scp`), PowerShell, y las imágenes de los logos.

**Datos que necesitas tener a la mano:**

- Contraseña del usuario `davidti` (para `sudo`).
- Una contraseña larga para la base de datos (usuario `webdm` de PostgreSQL).
- Una contraseña para la llave de la CA interna (guárdala en un lugar seguro, distinto de la llave misma).

## 3. Conectarse al servidor desde Windows

En **PowerShell**:

```powershell
ssh davidti@192.168.107.1
```

La primera vez pregunta si confías en la huella del servidor: escribe `yes`. Luego pide la contraseña de `davidti`.

**Verificación:** el prompt cambia a `davidti@mtutisrv:~$`. Para salir del servidor: `exit`.

Todos los comandos `bash` de esta guía se escriben en esa sesión SSH.

## 4. Preparar Ubuntu

```bash
sudo apt update && sudo apt upgrade -y
# Hora de México: cron, los respaldos y las fechas del portal usan la hora del servidor.
sudo timedatectl set-timezone America/Mexico_City
# Python, git, Nginx, rsync (respaldo de imágenes) y curl
sudo apt install -y python3-venv python3-pip git nginx rsync curl
```

Firewall: solo SSH, HTTP y HTTPS.

```bash
sudo ufw allow OpenSSH
sudo ufw allow 'Nginx Full'      # 80 y 443
sudo ufw enable                  # responde "y"
```

**Verificación:**

```bash
timedatectl | grep "Time zone"   # Time zone: America/Mexico_City (CST, -0600)
sudo ufw status                  # OpenSSH, Nginx Full: ALLOW. NO debe aparecer 5432.
```

Si el servidor ya tenía otras aplicaciones (en `mtutisrv` había PostgreSQL 16 con la base `inventario_sis` y una app Flask llamada Necuh), respalda lo que haya que conservar y deshabilítalas antes de seguir. Si existía una regla `ufw` para el puerto 5432, bórrala: `sudo ufw status numbered` y `sudo ufw delete <número>`.

## 5. PostgreSQL 18

Ubuntu 24.04 trae PostgreSQL 16. Usamos la 18 (la misma de Windows) del repositorio oficial de PostgreSQL (PGDG), porque `pg_restore` de una versión vieja no puede leer un respaldo de una nueva.

**Opción A (script oficial):**

```bash
sudo apt install -y postgresql-common
sudo /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh   # pide Enter
```

**Opción B (a mano; así se hizo en `mtutisrv`):**

```bash
sudo install -d /usr/share/postgresql-common/pgdg
sudo curl --fail -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
  https://www.postgresql.org/media/keys/ACCC4CF8.asc
echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt noble-pgdg main" \
  | sudo tee /etc/apt/sources.list.d/pgdg.list
sudo apt update
```

Con cualquiera de las dos:

```bash
sudo apt install -y postgresql-18
```

**Verificación:**

```bash
psql --version                   # psql (PostgreSQL) 18.x
pg_lsclusters                    # 18  main  5432 online
sudo ss -ltnp | grep 5432        # solo 127.0.0.1:5432 (y ::1), nunca 0.0.0.0
```

Si `pg_lsclusters` muestra también un cluster 16 en el puerto 5432 y el 18 en 5433, el 16 sobra: respáldalo (`sudo -u postgres pg_dumpall > ~/pg16.sql`) y quítalo con `sudo pg_dropcluster --stop 16 main` y `sudo apt purge postgresql-16`. Luego mueve el 18 al 5432 en `/etc/postgresql/18/main/postgresql.conf` (`port = 5432`) y `sudo systemctl restart postgresql`.

Crea el usuario y la base:

```bash
sudo -u postgres psql
```

```sql
CREATE ROLE webdm LOGIN PASSWORD 'una-contraseña-larga';
CREATE DATABASE webdm OWNER webdm ENCODING 'UTF8' TEMPLATE template0;
\q
```

`ENCODING 'UTF8'` guarda bien la Ñ y los acentos; `TEMPLATE template0` es necesario para poder elegir la codificación.

**Verificación** (pide la contraseña que acabas de poner):

```bash
psql -h localhost -U webdm webdm -c "SELECT version();"
```

## 6. Usuario webdm, código y entorno virtual

```bash
# Usuario del sistema: sin contraseña ni shell, nadie entra con él.
sudo adduser --system --group --no-create-home --home /srv/webdm webdm
sudo mkdir /srv/webdm
sudo chown webdm:webdm /srv/webdm
sudo chmod 755 /srv/webdm        # Nginx (www-data) necesita entrar a staticfiles

# Código (el repositorio es público, no pide contraseña)
sudo -u webdm git clone https://github.com/dxdagp/WebDM_v0.git /srv/webdm

# Entorno virtual y dependencias (en Linux sí se instala gunicorn)
sudo -u webdm python3 -m venv /srv/webdm/.venv
sudo -u webdm /srv/webdm/.venv/bin/pip install -r /srv/webdm/requirements.txt
```

`sudo -u webdm` significa "ejecuta esto como el usuario webdm": así todos los archivos quedan con dueño `webdm`.

**Verificación:**

```bash
ls -ld /srv/webdm                                    # drwxr-xr-x ... webdm webdm
sudo -u webdm git -C /srv/webdm log -1 --oneline     # último commit de main
/srv/webdm/.venv/bin/pip list | grep -iE "django|gunicorn|psycopg"
```

Si algún día el repositorio se vuelve privado, el servidor necesitará una *deploy key* de GitHub para `git pull`.

## 7. Archivo .env

Genera una SECRET_KEY nueva (no reutilices la de Windows):

```bash
sudo -u webdm /srv/webdm/.venv/bin/python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"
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

Guarda con `Ctrl+O`, `Enter`, y sal con `Ctrl+X`.

```bash
sudo chmod 600 /srv/webdm/.env   # solo webdm lo lee: tiene contraseñas
```

**Verificación:**

```bash
sudo ls -l /srv/webdm/.env                         # -rw------- ... webdm webdm
sudo grep -c "=" /srv/webdm/.env                   # 13 variables
```

- `DJANGO_DEBUG=false` es lo más importante: con `true` un error enseña código y configuración a cualquiera.
- Si después se da de alta un nombre en el DNS (p. ej. `webdm.empresa.local`), agrégalo separado por coma en `DJANGO_ALLOWED_HOSTS` y en `DJANGO_CSRF_TRUSTED_ORIGINS` (`https://webdm.empresa.local`), y también en el certificado (sección 18).

## 8. Base de datos, estáticos y administrador

La instalación de `mtutisrv` se hizo **en limpio** (sin datos de Windows). Si algún día quieres llevar los datos de Windows, sigue la sección 6 de [fase-5.md](fase-5.md) antes de este paso.

```bash
cd /srv/webdm
sudo -u webdm .venv/bin/python manage.py migrate
sudo -u webdm .venv/bin/python manage.py collectstatic --noinput
sudo -u webdm .venv/bin/python manage.py createsuperuser
sudo -u webdm .venv/bin/python manage.py check --deploy
```

- `migrate` crea las tablas en PostgreSQL.
- `collectstatic` copia CSS, JS e imágenes a `staticfiles/`, de donde Nginx los sirve.
- `createsuperuser` crea el primer ADMIN (pide usuario, correo y contraseña).
- `check --deploy` revisa la configuración de producción.

**Verificación:**

- `migrate` termina con renglones `OK` y sin errores.
- `check --deploy` muestra solo 2 avisos esperados: `W004` (HSTS, apagado a propósito) y `W008` (la redirección a https la hace Nginx).
- Prueba Gunicorn a mano:

```bash
sudo -u webdm .venv/bin/gunicorn -c deploy/gunicorn.conf.py config.wsgi
# En OTRA ventana de PowerShell: ssh davidti@192.168.107.1 y luego
curl -I http://127.0.0.1:8000/login/        # HTTP/1.1 200 OK
# Regresa a la primera ventana y detén Gunicorn con Ctrl+C
```

## 9. Servicio webdm (Gunicorn con systemd)

```bash
sudo cp /srv/webdm/deploy/webdm.service /etc/systemd/system/webdm.service
sudo systemctl daemon-reload
sudo systemctl enable --now webdm
```

`enable` lo arranca cada vez que se enciende el servidor; `--now` lo arranca ya. Si se cae, systemd lo levanta solo (`Restart=on-failure`).

**Verificación:**

```bash
systemctl status webdm --no-pager        # active (running); en mtutisrv, 9 workers
curl -I http://127.0.0.1:8000/login/     # HTTP/1.1 200 OK
```

## 10. CA interna y certificado HTTPS

### 10.1 Por qué una CA propia

HTTPS cifra la contraseña y los datos en la red. El navegador solo muestra el candado sin aviso si el certificado del servidor está firmado por alguien en quien la PC confía.

- **Certificado autofirmado** (lo que se puso primero): cifra igual, pero hay que instalar *ese* certificado en cada PC, y cada vez que se renueva hay que volver a instalarlo en todas.
- **CA interna propia** (lo que quedó): creamos una pequeña autoridad certificadora, "WebDM CA Interna", válida 10 años. Se instala **una sola vez** en las PCs (`ca.crt`). Con ella firmamos el certificado del servidor; cuando ese vence (825 días) se firma otro y las PCs no notan nada.
- Si TI ya tiene una CA corporativa (por ejemplo en Active Directory), también sirve: pídeles un certificado para `IP:192.168.107.1` y cópialo como `webdm.crt`/`webdm.key` (sección 10.4).

Dos archivos de la CA, muy distintos:

| Archivo | Qué es | Dónde va |
| --- | --- | --- |
| `ca.crt` | Certificado **público** de la CA | Se reparte a todas las PCs. No es secreto. |
| `ca.key` | Llave **privada** de la CA, con contraseña | Solo en `/root/ca` y en un respaldo fuera del servidor. Quien la tenga puede firmar certificados en los que confían todas las PCs. |

### 10.2 Crear la CA

Todo esto se hace como **root**. Primero entra como root con `sudo -i`:

```bash
sudo -i
mkdir -p /root/ca
cd /root/ca
```

> **Ojo:** `sudo cd /root/ca` **no funciona** (`cd` no es un programa, es parte del shell, y además `davidti` no puede entrar a `/root`). Por eso primero `sudo -i` y luego `cd`. El prompt cambia a `root@mtutisrv:~#`; para salir de root, `exit`.

Llave privada de la CA (RSA 4096, cifrada con AES-256). Pide la contraseña dos veces:

```bash
openssl genrsa -aes256 -out ca.key 4096
chmod 400 ca.key
```

Certificado de la CA, válido 10 años (3650 días). Pide la contraseña de `ca.key`:

```bash
openssl req -x509 -new -key ca.key -sha256 -days 3650 -out ca.crt -subj "/CN=WebDM CA Interna"
```

**Verificación:**

```bash
ls -l /root/ca                              # ca.crt y ca.key (-r--------)
openssl x509 -in ca.crt -noout -subject -issuer -enddate
#   subject=CN = WebDM CA Interna
#   issuer=CN = WebDM CA Interna
#   notAfter=... 2036 GMT
openssl x509 -in ca.crt -noout -ext basicConstraints    # CA:TRUE
```

### 10.3 Certificado del servidor

Seguimos como root, en `/root/ca`.

Llave del servidor (sin contraseña, porque Nginx la lee al arrancar) y solicitud de certificado (CSR):

```bash
openssl genrsa -out webdm.key 2048
chmod 600 webdm.key
openssl req -new -key webdm.key -out webdm.csr -subj "/CN=192.168.107.1"
```

Archivo de extensiones `webdm.ext`, que dice para qué sirve el certificado:

```bash
cat > webdm.ext <<'EOF'
basicConstraints = CA:FALSE
keyUsage = critical, digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = IP:192.168.107.1
EOF
```

| Renglón | Para qué |
| --- | --- |
| `basicConstraints = CA:FALSE` | Este certificado no puede firmar otros. |
| `keyUsage` | Usos criptográficos permitidos para HTTPS. |
| `extendedKeyUsage = serverAuth` | Sirve para identificar a un servidor web. |
| `subjectAltName = IP:192.168.107.1` | **Lo que el navegador compara con la dirección escrita.** Sin él, Chrome y Edge lo rechazan aunque el CN coincida. Si después hay nombre DNS: `subjectAltName = IP:192.168.107.1, DNS:webdm.empresa.local`. |

Firma con la CA, válido 825 días (pide la contraseña de `ca.key`):

```bash
openssl x509 -req -in webdm.csr -CA ca.crt -CAkey ca.key -CAcreateserial \
  -out webdm.crt -days 825 -sha256 -extfile webdm.ext
```

825 días (unos 2 años 3 meses) es el máximo que aceptan sin problema los navegadores y Apple para certificados de servidor de una CA privada. `-CAcreateserial` crea `ca.srl`, el contador de números de serie de la CA; no lo borres.

**Verificación:**

```bash
openssl verify -CAfile ca.crt webdm.crt     # webdm.crt: OK
openssl x509 -in webdm.crt -noout -subject -issuer -enddate -ext subjectAltName
#   issuer=CN = WebDM CA Interna
#   notAfter=Mar  4 ... 2029 GMT
#   IP Address:192.168.107.1
```

### 10.4 Ponerlo en Nginx

```bash
mkdir -p /etc/ssl/webdm
# Si ya había un certificado (p. ej. el autofirmado), guárdalo por si acaso:
[ -f /etc/ssl/webdm/webdm.crt ] && cp /etc/ssl/webdm/webdm.crt /etc/ssl/webdm/webdm.crt.autofirmado
[ -f /etc/ssl/webdm/webdm.key ] && cp /etc/ssl/webdm/webdm.key /etc/ssl/webdm/webdm.key.autofirmado

cp /root/ca/webdm.crt /root/ca/webdm.key /etc/ssl/webdm/
chmod 644 /etc/ssl/webdm/webdm.crt
chmod 600 /etc/ssl/webdm/webdm.key
```

Si Nginx ya está configurado (sección 11), recárgalo; si es instalación nueva, sigue con la sección 11 y vuelve aquí para verificar:

```bash
nginx -t                    # syntax is ok / test is successful
systemctl reload nginx
```

**Verificación** desde el propio servidor (debe decir `Verify return code: 0 (ok)`):

```bash
openssl s_client -connect 192.168.107.1:443 -CAfile /root/ca/ca.crt </dev/null 2>/dev/null \
  | grep -E "issuer=|Verify return code"
```

### 10.5 Copiar ca.crt a tu PC de Windows

`scp` entra como `davidti`, que no puede leer `/root`. Por eso primero se copia `ca.crt` a la carpeta de `davidti` (seguimos como root):

```bash
cp /root/ca/ca.crt /home/davidti/ca.crt
chown davidti:davidti /home/davidti/ca.crt
exit                        # sale de root, regresa a davidti
```

En **PowerShell** de tu PC (otra ventana, no la de SSH):

```powershell
cd $HOME\Downloads
scp davidti@192.168.107.1:ca.crt .
```

`ca.crt` sin ruta significa "en la carpeta de inicio de davidti"; el punto final es "aquí".

**Verificación:** compara la huella en los dos lados; deben ser iguales.

```powershell
(Get-PfxCertificate .\ca.crt) | Format-List Subject, NotAfter, Thumbprint
```

```bash
openssl x509 -in ~/ca.crt -noout -fingerprint -sha1    # misma huella, con ":" entre pares
```

> **Cuidado con `>` dentro de `/root/ca`.** Un comando como `openssl x509 ... > ca.crt` o `cat algo > ca.crt` estando en `/root/ca` **sobrescribe el certificado de la CA**. Para mostrar algo en pantalla no uses `>`; para guardar una copia, usa otro nombre o la ruta de `davidti` (`/home/davidti/ca.crt`).
>
> Si ya pasó, **no se pierde nada mientras `ca.key` esté bien**: se regenera con la misma llave y el mismo nombre, y sigue validando el `webdm.crt` ya firmado y las PCs donde ya se instaló:
>
> ```bash
> sudo -i
> cd /root/ca
> openssl req -x509 -new -key ca.key -sha256 -days 3650 -out ca.crt -subj "/CN=WebDM CA Interna"
> openssl verify -CAfile ca.crt webdm.crt     # webdm.crt: OK
> ```
>
> Después vuelve a copiarlo a `/home/davidti` y a tu PC (la huella cambia porque la fecha de emisión es otra; reparte el nuevo).
>
> Si lo que se perdió es `ca.key` (o su contraseña), hay que crear una CA nueva (10.2), firmar otro `webdm.crt` (10.3) y volver a instalar `ca.crt` en todas las PCs. Por eso la sección 13.

## 11. Nginx

`deploy/nginx-webdm.conf` ya trae la IP, el bloque 443 con el certificado de `/etc/ssl/webdm` y el bloque 80 que redirige a https.

```bash
sudo cp /srv/webdm/deploy/nginx-webdm.conf /etc/nginx/sites-available/webdm
sudo ln -s /etc/nginx/sites-available/webdm /etc/nginx/sites-enabled/webdm
sudo rm -f /etc/nginx/sites-enabled/default      # quita "Welcome to nginx"
sudo nginx -t
sudo systemctl reload nginx
```

**Verificación:**

```bash
sudo nginx -t                                    # syntax is ok / test is successful
curl -I http://192.168.107.1/login/              # 301 Moved Permanently → https://...
curl -I --cacert /home/davidti/ca.crt https://192.168.107.1/login/   # HTTP/1.1 200 OK
```

Lo que hace el archivo: `client_max_body_size 200m` sube el límite de 1 MB a 200 MB (2 GB solo en importar y modificación masiva del catálogo SAP); `server_tokens off` y HSTS son de seguridad (ver `docs/seguridad.md`); `proxy_read_timeout 300s` da 5 minutos a las importaciones grandes, igual que Gunicorn; `/static/` lo sirve Nginx directamente desde `staticfiles/`.

## 12. Instalar la CA en las PCs

### 12.1 Una PC (Edge y Chrome)

Edge y Chrome usan el almacén de certificados de Windows. En **PowerShell como administrador** (clic derecho en PowerShell → *Ejecutar como administrador*), en la carpeta donde está `ca.crt`:

```powershell
cd $HOME\Downloads
Import-Certificate -FilePath .\ca.crt -CertStoreLocation Cert:\LocalMachine\Root
```

`LocalMachine\Root` = "Entidades de certificación raíz de confianza" del equipo: vale para todos los usuarios de esa PC.

**Verificación:**

```powershell
Get-ChildItem Cert:\LocalMachine\Root | Where-Object Subject -like "*WebDM*" | Format-List Subject, NotAfter, Thumbprint
```

Cierra **todas** las ventanas del navegador, ábrelo y entra a `https://192.168.107.1`: debe salir el candado, sin "La conexión no es privada". Al hacer clic en el candado → *La conexión es segura* → *El certificado es válido*, el emisor debe ser **WebDM CA Interna**.

Para quitarla de una PC (si algún día se cambia la CA):

```powershell
Get-ChildItem Cert:\LocalMachine\Root | Where-Object Subject -like "*WebDM CA Interna*" | Remove-Item
```

### 12.2 Firefox

Firefox puede tener su propio almacén. Dos formas:

- **Que use el de Windows:** escribe `about:config` en la barra, busca `security.enterprise_roots.enabled` y ponlo en `true`. Reinicia Firefox.
- **Importarla en Firefox:** Ajustes → Privacidad y seguridad → Certificados → *Ver certificados* → pestaña *Autoridades* → *Importar* → elige `ca.crt` → marca *Confiar en esta CA para identificar sitios web*.

### 12.3 Todas las PCs de la empresa (GPO, lo hace TI)

En un dominio de Active Directory, TI lo reparte a todas las PCs con una directiva de grupo, sin tocar cada una:

1. Abrir **Administración de directivas de grupo** (`gpmc.msc`) en un controlador de dominio.
2. Crear (o editar) una GPO vinculada a la OU de las PCs.
3. *Configuración del equipo → Directivas → Configuración de Windows → Configuración de seguridad → Directivas de clave pública → Entidades de certificación raíz de confianza* → clic derecho → **Importar** → `ca.crt`.
4. En una PC de prueba: `gpupdate /force` y la verificación de 12.1.

Para Firefox en todas las PCs, TI puede activar la directiva de Firefox *Certificates → ImportEnterpriseRoots*.

Entrega a TI solo `ca.crt` (nunca `ca.key`).

## 13. Respaldar la llave de la CA

`ca.key` vive solo en el servidor. Si el disco falla y no hay copia, hay que crear otra CA y reinstalar `ca.crt` en todas las PCs. La llave está cifrada con su contraseña, así que la copia sirve de poco a quien no tenga la contraseña; aun así, trátala como secreta.

En el servidor:

```bash
sudo cp /root/ca/ca.key /root/ca/ca.crt /root/ca/ca.srl /home/davidti/
sudo chown davidti:davidti /home/davidti/ca.key /home/davidti/ca.crt /home/davidti/ca.srl
```

En **PowerShell** de tu PC:

```powershell
mkdir $HOME\Documents\webdm-ca
cd $HOME\Documents\webdm-ca
scp davidti@192.168.107.1:ca.key .
scp davidti@192.168.107.1:ca.crt .
scp davidti@192.168.107.1:ca.srl .
```

**Verificación** (en el servidor) y limpieza:

```bash
sudo cmp /root/ca/ca.key /home/davidti/ca.key && echo "copia idéntica"
rm /home/davidti/ca.key /home/davidti/ca.srl     # que no se quede en la carpeta de davidti
```

Después guarda la carpeta `webdm-ca` en una USB o carpeta de red con acceso restringido, y la **contraseña de `ca.key` en otro lugar** (gestor de contraseñas, sobre cerrado con dirección/TI). Borra la copia de `Documents` cuando esté en su lugar definitivo.

## 14. Logos del login

Los logos del pie del login **no van en git** (son de la empresa). Nombres exactos: `logo1.png`, `logo2.png`, `logo3.png`, `logo4.png` y `logo5.webp` (ver `static/img/logos/LEEME.md`).

En **PowerShell**, desde la carpeta donde los tienes:

```powershell
cd C:\proyectos\WebDM_v0\static\img\logos
scp logo1.png logo2.png logo3.png logo4.png logo5.webp davidti@192.168.107.1:~/
```

(Se listan uno por uno porque `scp` de Windows no expande `logo*`.)

En el servidor:

```bash
cd ~
sudo cp logo1.png logo2.png logo3.png logo4.png logo5.webp /srv/webdm/static/img/logos/
sudo chown webdm:webdm /srv/webdm/static/img/logos/logo*
cd /srv/webdm
sudo -u webdm /srv/webdm/.venv/bin/python manage.py collectstatic --noinput
sudo systemctl restart webdm
```

`collectstatic` se corre dentro de `/srv/webdm` porque ahí está `manage.py`; copia los logos a `staticfiles/`, que es de donde los sirve Nginx.

**Verificación:**

```bash
ls -l /srv/webdm/staticfiles/img/logos/          # los 5 archivos
curl -I --cacert ~/ca.crt https://192.168.107.1/static/img/logos/logo1.png   # 200 OK
```

En el navegador abre el login con **Ctrl+F5** (Nginx le dice al navegador que guarde los estáticos 7 días). Donde falte un archivo aparece un recuadro punteado. Ya copiados, puedes borrar los de `~`: `rm ~/logo*.png ~/logo5.webp`.

## 15. Respaldos, vencimientos y bitácoras

```bash
sudo mkdir -p /var/backups/webdm
sudo chown webdm:webdm /var/backups/webdm
sudo chmod 700 /var/backups/webdm

sudo crontab -u webdm /srv/webdm/deploy/crontab-webdm
sudo cp /srv/webdm/deploy/logrotate-webdm /etc/logrotate.d/webdm
```

**Verificación** (corre los dos trabajos ya, sin esperar a la noche):

```bash
sudo crontab -u webdm -l | grep -v "^#"        # 30 0 ... respaldo.sh  y  0 1 ... vencimientos.sh
sudo -u webdm /srv/webdm/scripts/respaldo.sh
sudo ls -lh /var/backups/webdm                  # webdm-AAAAMMDD-HHMM.dump y carpeta media/
tail -n 3 /srv/webdm/logs/respaldo.log          # termina en "OK respaldo ..."
sudo -u webdm /srv/webdm/scripts/vencimientos.sh
tail -n 5 /srv/webdm/logs/vencimientos.log
sudo logrotate -d /etc/logrotate.d/webdm        # simulación, no cambia nada
```

En el portal, como ADMIN: **Administración → Respaldos** muestra el respaldo recién hecho.

Reglas:

- 00:30 respaldo: un `.dump` de la base por día (se guardan 14) y la carpeta `media/` con las imágenes, **incremental** (solo agrega las nuevas, nunca borra).
- 01:00 vencimientos de 15/30 días naturales (va después del respaldo a propósito).
- Si el último respaldo falló o tiene más de 26 horas, ADMIN ve un aviso rojo en el inicio.
- **Un respaldo en el mismo disco no protege contra la falla del disco.** Copia `/var/backups/webdm` a otro equipo o carpeta de red con regularidad (pendiente, sección 22).

## 16. Arranque del portal: catálogos y usuarios

La base quedó vacía. Entra con el ADMIN de `createsuperuser` en `https://192.168.107.1` y, en este orden:

1. **Catálogos**: Centros y demás catálogos de ADMIN.
2. **Catálogo SAP**: importar el TXT de materiales y el de servicios (*Importar catálogo SAP*).
3. **Usuarios**: alta con sus roles (solicitante, validador, datos maestros, ADMIN) y centros.

**Verificación:** entra con un usuario de cada rol y revisa que el menú lateral muestre lo que le corresponde.

## 17. Actualizar WebDM

Cuando se fusione un PR nuevo a `main`:

```bash
sudo /srv/webdm/scripts/actualizar.sh
```

Hace, en orden, y se detiene al primer error: respaldo → `git pull --ff-only` → `pip install` → `migrate` → `collectstatic` → `check --deploy` → reinicio de `webdm`. Como el reinicio es lo último, si algo falla el portal sigue con la versión anterior.

### 17.1 Antes: descartar ediciones hechas a mano en el servidor

Si alguien editó en el servidor un archivo que viene de git (por ejemplo `templates/registration/login.html` para probar un logo), `git pull` se niega:

```
error: Your local changes to the following files would be overwritten by merge:
        templates/registration/login.html
```

Revisa qué cambió y descártalo (el cambio bueno debe llegar por un PR, no editarse en el servidor):

```bash
sudo -u webdm git -C /srv/webdm status --short        # " M archivo" = modificado a mano
sudo -u webdm git -C /srv/webdm diff                  # qué se cambió
sudo -u webdm git -C /srv/webdm checkout -- templates/registration/login.html
sudo /srv/webdm/scripts/actualizar.sh
```

Los logos (`static/img/logos/logo*`) **no** estorban: no están en git, así que `git pull` no los toca. `.env`, `media/`, `logs/` y `staticfiles/` tampoco (están en `.gitignore`).

**Verificación:** el script termina con `Listo. Versión instalada: <commit> <mensaje>` y `active (running)`. Compáralo con el último commit de `main` en GitHub. Si el cambio trae estáticos nuevos, abre el portal con Ctrl+F5.

## 18. Renovar el certificado

El certificado del servidor vence a los **825 días**: el actual, firmado el 30-nov-2026, vence alrededor del **4-mar-2029**. La CA vence en nov-2036. Pon un recordatorio un mes antes.

Para ver cuándo vence:

```bash
sudo openssl x509 -in /etc/ssl/webdm/webdm.crt -noout -enddate
```

Para renovar, se vuelve a firmar con la misma CA (las PCs no notan nada):

```bash
sudo -i
cd /root/ca
openssl x509 -req -in webdm.csr -CA ca.crt -CAkey ca.key -CAserial ca.srl \
  -out webdm.crt -days 825 -sha256 -extfile webdm.ext
openssl verify -CAfile ca.crt webdm.crt                  # webdm.crt: OK
cp webdm.crt /etc/ssl/webdm/webdm.crt
nginx -t && systemctl reload nginx
exit
```

Si cambió la IP o se agregó un nombre DNS, edita antes el renglón `subjectAltName` de `webdm.ext` (y `server_name` en Nginx, y el `.env`).

**Verificación:** la de 10.4 (`Verify return code: 0 (ok)`) y la nueva fecha con `-enddate`.

## 19. Restaurar un respaldo

```bash
sudo systemctl stop webdm
sudo -u postgres dropdb webdm
sudo -u postgres createdb -O webdm -E UTF8 -T template0 webdm
pg_restore -h localhost -U webdm -d webdm --no-owner --no-privileges /var/backups/webdm/webdm-20261201-0030.dump
# Imágenes, si hace falta (la copia tiene TODAS):
sudo rsync -a /var/backups/webdm/media/ /srv/webdm/media/
sudo chown -R webdm:webdm /srv/webdm/media
sudo systemctl start webdm
```

Cambia el nombre del `.dump` por el que quieras restaurar (`sudo ls /var/backups/webdm`).

**Verificación:** `systemctl status webdm` en *active (running)* y entra al portal: las solicitudes deben ser las del día del respaldo.

## 20. Dónde ver qué pasa

| Qué | Cómo verlo |
| --- | --- |
| Errores de Django (500, seguridad) | `tail -f /srv/webdm/logs/webdm.log` |
| Arranques y peticiones de Gunicorn | `sudo journalctl -u webdm -f` |
| Peticiones a Nginx | `sudo tail -f /var/log/nginx/webdm.access.log` |
| Errores de Nginx (502, 413, certificado) | `sudo tail /var/log/nginx/webdm.error.log` |
| Respaldos | `tail /srv/webdm/logs/respaldo.log` o *Administración → Respaldos* |
| Vencimientos | `tail /srv/webdm/logs/vencimientos.log` |
| Estado de todo | `systemctl status webdm nginx postgresql --no-pager` |

Detalle conocido: el renglón `Registrado:` de `respaldo.log` muestra la hora en UTC (el resto, hora de México).

## 21. Problemas comunes

| Síntoma | Causa probable | Qué hacer |
| --- | --- | --- |
| `sudo: cd: command not found` | `cd` no se puede usar con `sudo` | `sudo -i` y luego `cd /root/ca` (10.2). |
| `scp: /root/ca/ca.crt: Permission denied` | `davidti` no puede leer `/root` | Copia primero a `/home/davidti` con `chown` (10.5). |
| `unable to load CA private key` / `bad decrypt` | Contraseña de `ca.key` equivocada | Escríbela de nuevo; sin ella no se puede firmar (13). |
| `openssl verify`: `unable to get local issuer certificate` | `ca.crt` no es el que firmó `webdm.crt` (se sobrescribió) | Regenera `ca.crt` con la misma `ca.key` (recuadro de 10.5). |
| `nginx -t`: `key values mismatch` | `webdm.crt` y `webdm.key` no son pareja | Copia los dos de `/root/ca` juntos (10.4). |
| **NET::ERR_CERT_AUTHORITY_INVALID** | La PC no tiene instalada la CA | Sección 12. Cierra todas las ventanas del navegador. |
| **NET::ERR_CERT_COMMON_NAME_INVALID** | Se entró con una dirección que no está en `subjectAltName` | Usa `https://192.168.107.1` o agrega el nombre al certificado (18). |
| Firefox avisa y Edge no | Firefox no usa el almacén de Windows | 12.2. |
| **400 Bad Request** | Dirección no incluida en `DJANGO_ALLOWED_HOSTS` | `.env` y `sudo systemctl restart webdm`. |
| **403 CSRF** al enviar formularios | `DJANGO_CSRF_TRUSTED_ORIGINS` no coincide | Sección 7. |
| **502 Bad Gateway** | `webdm` no está corriendo | `systemctl status webdm`, `journalctl -u webdm -n 50`; suele ser el `.env`. |
| Página sin estilos o sin logos | Faltó `collectstatic` o caché del navegador | `collectstatic` (14) y Ctrl+F5. |
| `actualizar.sh` se detiene en el paso 2 | Archivos editados a mano en el servidor | 17.1. |
| **413 Request Entity Too Large** | El archivo pasa de 200 MB (o de 2 GB en importar/masiva) | Revisa `client_max_body_size` en `/etc/nginx/sites-available/webdm` (`docs/seguridad.md`). |
| "Tu usuario quedó bloqueado en esta PC" | 5 contraseñas equivocadas seguidas desde esa PC | ADMIN restablece su contraseña en el panel; si es el único ADMIN, `manage.py changepassword` (`docs/seguridad.md`). |
| **504** en una importación grande | Tardó más de 5 minutos | Sube `timeout` (Gunicorn) y `proxy_read_timeout` (Nginx). |

## 22. Lista final y pendientes

Instalación de `mtutisrv` (30-nov-2026):

- [x] Ubuntu actualizado, zona horaria de México, firewall 22/80/443.
- [x] PostgreSQL 18 solo en localhost; base `webdm`.
- [x] `/srv/webdm`, usuario `webdm`, `.env` con `DEBUG=false`.
- [x] Servicio `webdm` activo; Nginx con HTTPS.
- [x] CA "WebDM CA Interna" y certificado del servidor firmado por ella (825 días).
- [x] `ca.crt` instalado en la PC de Dave.
- [x] Cron de respaldo (00:30) y vencimientos (01:00) probados; logrotate.
- [x] Logos del login.
- [ ] Seguridad (1-dic-2026): bloqueo de intentos fallidos, IP real, Nginx con tope de subida, HSTS y `server_tokens off` (`docs/seguridad.md`); SSH solo con llave y fail2ban.

Pendientes:

- [ ] Repartir `ca.crt` a todas las PCs por GPO (TI) y activar Firefox (12.3).
- [ ] Respaldar `ca.key` fuera del servidor y guardar su contraseña aparte (13).
- [ ] Copia de `/var/backups/webdm` fuera del servidor.
- [ ] Alta de centros, catálogos SAP y usuarios en el portal (16).
- [ ] Recordatorio para renovar el certificado antes del 4-mar-2029 (18).
- [ ] Acceso desde internet, cuando se decida (recomendado: Cloudflare Tunnel).
