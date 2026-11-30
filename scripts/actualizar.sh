#!/bin/sh
# Actualiza WebDM en el servidor Ubuntu con lo último de la rama main (fase 5, docs/fase-5.md).
# Se corre con un usuario que tenga sudo:
#     sudo /srv/webdm/scripts/actualizar.sh
# Pasos: respaldo -> git pull -> dependencias -> migrate -> collectstatic -> revisión -> reinicio.
# Si un paso falla, el script se detiene ahí (set -e) y el portal sigue con la versión anterior
# corriendo, porque el reinicio es el último paso.
set -eu
cd "$(dirname "$0")/.."

# Todo lo de Python y git corre como el usuario webdm, dueño de /srv/webdm.
como_webdm() { sudo -u webdm "$@"; }

echo "1/7 Respaldo previo de la base de datos e imágenes (detalle en logs/respaldo.log)..."
como_webdm scripts/respaldo.sh

echo "2/7 Descargando cambios de GitHub (rama main)..."
como_webdm git pull --ff-only origin main

echo "3/7 Instalando dependencias nuevas (si las hay)..."
como_webdm .venv/bin/pip install -q -r requirements.txt

echo "4/7 Aplicando migraciones de la base de datos..."
como_webdm .venv/bin/python manage.py migrate --noinput

echo "5/7 Copiando archivos estáticos..."
como_webdm .venv/bin/python manage.py collectstatic --noinput

echo "6/7 Revisando la configuración..."
como_webdm .venv/bin/python manage.py check --deploy --fail-level ERROR

echo "7/7 Reiniciando WebDM..."
systemctl restart webdm
sleep 2
systemctl --no-pager --lines=0 status webdm
echo "Listo. Versión instalada: $(como_webdm git log -1 --format='%h %s')"
