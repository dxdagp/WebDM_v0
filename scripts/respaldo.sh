#!/bin/sh
# Respaldo diario de WebDM (fase 5, docs/fase-5.md). cron lo corre a las 00:30 con el usuario webdm.
# En /var/backups/webdm deja:
#   webdm-AAAAMMDD-HHMM.dump  la base de datos de ese día (pg_dump, formato "custom", se restaura con
#                             pg_restore). Se conservan DIAS días.
#   media/                    copia de las imágenes, INCREMENTAL (Dave, 30-nov-2026): cada noche solo
#                             se copian las imágenes nuevas. Una imagen ya guardada nunca cambia, así
#                             que no hace falta copiarla otra vez; y las que se quitan en el portal
#                             se conservan en la copia (no se usa --delete). Al final registra la información general
# (fecha, OK/ERROR, tamaños, duración, motivo) en la base: pantalla Respaldos de ADMIN.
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

mkdir -p logs
FECHA=$(date +%Y%m%d-%H%M)
INICIO=$(date +%s)
LOG=logs/respaldo.log
echo "==== $(date) respaldo $FECHA" >> "$LOG"
LINEA=$(wc -l < "$LOG")  # dónde empieza esta corrida en la bitácora
# Todo lo que escriban los comandos (incluidos los mensajes de error) va también a la bitácora.
exec >> "$LOG" 2>&1

# Guarda la información general en la base (manage.py registrar_respaldo). Si la base
# misma no responde, no se puede registrar: el aviso de "más de 26 horas" lo hará notar.
registrar() { .venv/bin/python manage.py registrar_respaldo --inicio "$INICIO" "$@" || true; }

# Al salir: si algo falló (set -e detiene el script), deja un renglón ERROR claro
# y registra el error con los últimos renglones de la bitácora como motivo.
al_salir() {
    c=$?
    if [ $c -ne 0 ]; then
        MOTIVO=$(tail -n +"$((LINEA + 1))" "$LOG" | tail -n 5)  # solo renglones de esta corrida
        echo "ERROR respaldo $FECHA (código $c): revisa los mensajes de arriba"
        registrar --resultado ERROR --motivo "$MOTIVO"
    fi
}
trap al_salir EXIT

mkdir -p "$DESTINO"

# 1) Base de datos. -Fc = formato custom: comprimido y permite restaurar tablas sueltas.
pg_dump -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -Fc -f "$DESTINO/webdm-$FECHA.dump" "$DB_NAME"

# 2) Imágenes, incremental (si la carpeta ya existe). rsync compara nombre, tamaño y fecha
#    y solo copia lo que falta. La barra final en "$MEDIA/" significa "el contenido de la carpeta".
if [ -d "$MEDIA" ]; then
    rsync -a "$MEDIA/" "$DESTINO/media/"
fi

# 3) Limpieza: borra respaldos de más de DIAS días.
# (media/ no se limpia: es una sola copia que va creciendo con las imágenes nuevas.)
find "$DESTINO" -maxdepth 1 -name 'webdm-*.dump' -mtime +"$DIAS" -delete

ls -lh "$DESTINO/webdm-$FECHA.dump"
echo "OK respaldo $FECHA"
registrar --resultado OK --base "$DESTINO/webdm-$FECHA.dump" --imagenes "$DESTINO/media"
