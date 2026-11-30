#!/bin/sh
# Respaldo diario de WebDM (fase 5, docs/fase-5.md). cron lo corre a las 00:30 con el usuario webdm.
# Guarda dos archivos por día en /var/backups/webdm:
#   webdm-AAAAMMDD-HHMM.dump    la base de datos (pg_dump, formato "custom", se restaura con pg_restore)
#   media-AAAAMMDD-HHMM.tar.gz  las imágenes de las partidas (carpeta media)
# y borra los que tengan más de DIAS días.
set -eu
cd "$(dirname "$0")/.."

DESTINO="${RESPALDO_DIR:-/var/backups/webdm}"
DIAS="${RESPALDO_DIAS:-14}"

# Lee un valor del archivo .env sin ejecutarlo (la SECRET_KEY puede traer símbolos como $ o &).
leer_env() { grep "^$1=" .env | tail -n 1 | cut -d= -f2-; }

DB_NAME=$(leer_env DB_NAME);  DB_NAME=${DB_NAME:-webdm}
DB_USER=$(leer_env DB_USER);  DB_USER=${DB_USER:-webdm}
DB_HOST=$(leer_env DB_HOST);  DB_HOST=${DB_HOST:-localhost}
DB_PORT=$(leer_env DB_PORT);  DB_PORT=${DB_PORT:-5432}
MEDIA=$(leer_env DJANGO_MEDIA_ROOT); MEDIA=${MEDIA:-media}
# pg_dump toma la contraseña de la variable PGPASSWORD (así no la pide en pantalla).
PGPASSWORD=$(leer_env DB_PASSWORD); export PGPASSWORD

mkdir -p "$DESTINO" logs
FECHA=$(date +%Y%m%d-%H%M)
LOG=logs/respaldo.log
echo "==== $(date) respaldo $FECHA" >> "$LOG"
# Todo lo que escriban los comandos (incluidos los mensajes de error) va también a la bitácora.
exec >> "$LOG" 2>&1
# Al salir: si algo falló (set -e detiene el script), deja un renglón ERROR claro.
trap 'c=$?; if [ $c -ne 0 ]; then echo "ERROR respaldo $FECHA (código $c): revisa los mensajes de arriba"; fi' EXIT

# 1) Base de datos. -Fc = formato custom: comprimido y permite restaurar tablas sueltas.
pg_dump -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -Fc -f "$DESTINO/webdm-$FECHA.dump" "$DB_NAME"

# 2) Imágenes (si la carpeta ya existe).
if [ -d "$MEDIA" ]; then
    tar -czf "$DESTINO/media-$FECHA.tar.gz" -C "$(dirname "$MEDIA")" "$(basename "$MEDIA")"
fi

# 3) Limpieza: borra respaldos de más de DIAS días.
find "$DESTINO" -maxdepth 1 \( -name 'webdm-*.dump' -o -name 'media-*.tar.gz' \) -mtime +"$DIAS" -delete

ls -lh "$DESTINO"/*"$FECHA"*
echo "OK respaldo $FECHA"
