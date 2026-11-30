"""Configuración de Gunicorn para WebDM en Ubuntu (fase 5, docs/fase-5.md).

Gunicorn es el programa que ejecuta Django en producción. `runserver` solo sirve
para desarrollo: atiende una petición a la vez y no es seguro. Gunicorn arranca
varios procesos ("workers") y cada uno atiende peticiones en paralelo.

systemd lo arranca así (deploy/webdm.service):
    .venv/bin/gunicorn -c deploy/gunicorn.conf.py config.wsgi
"""

import multiprocessing

# Solo escucha en la propia máquina (127.0.0.1). Desde la red nadie llega directo a
# Gunicorn: entran por Nginx en el puerto 80, y Nginx le pasa la petición aquí.
bind = "127.0.0.1:8000"

# Regla común: 2 workers por núcleo + 1. Con 2 núcleos son 5 procesos.
# Para una intranet con decenas de usuarios sobra; el tope evita usar demasiada memoria.
workers = min(multiprocessing.cpu_count() * 2 + 1, 9)

# Segundos que puede tardar una petición antes de que Gunicorn la corte.
# Importar el catálogo SAP o guardar una solicitud de 2,000 partidas puede tardar,
# así que damos 5 minutos (el valor normal es 30 s). Nginx usa el mismo tiempo.
timeout = 300

# Cada worker se reinicia tras ~1,000 peticiones: libera memoria que se haya ido acumulando.
max_requests = 1000
max_requests_jitter = 100  # al azar, para que no se reinicien todos a la vez

# Bitácoras de Gunicorn. "-" = a la salida estándar, que systemd guarda en el journal:
#   sudo journalctl -u webdm -f
# Los errores de Django van aparte, a logs/webdm.log (ver LOGGING en config/settings.py).
accesslog = "-"
errorlog = "-"
