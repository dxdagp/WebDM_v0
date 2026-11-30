"""Guarda la información general de un respaldo en la tabla core_registrorespaldo.

Lo llama scripts/respaldo.sh al terminar, haya salido bien o mal:

    python manage.py registrar_respaldo --inicio 1796106600 --resultado OK \
        --base /var/backups/webdm/webdm-20261201-0030.dump \
        --imagenes /var/backups/webdm/media

    python manage.py registrar_respaldo --inicio 1796106600 --resultado ERROR --motivo "pg_dump: error: ..."

El SQL que genera Django es un solo INSERT:
    INSERT INTO core_registrorespaldo (inicio, fin, resultado, tamano_base, tamano_imagenes, motivo)
    VALUES ('2026-12-01 06:30:00+00', '2026-12-01 06:30:08+00', 'OK', 145600, 1300000000, '');
"""

import os
from datetime import datetime, timezone

from django.core.management.base import BaseCommand
from django.utils import timezone as dj_tz

from core.models import RegistroRespaldo


def tamano(ruta):
    """Bytes del archivo, o de todo lo que hay dentro si es carpeta (la copia incremental
    de las imágenes). None si no se pasó o no existe."""
    if ruta and os.path.isfile(ruta):
        return os.path.getsize(ruta)
    if ruta and os.path.isdir(ruta):
        # os.walk recorre la carpeta y sus subcarpetas (imagenes/2026/11/...).
        return sum(os.path.getsize(os.path.join(raiz, f)) for raiz, _, archivos in os.walk(ruta) for f in archivos)
    return None


class Command(BaseCommand):
    help = "Registra el resultado de un respaldo (lo usa scripts/respaldo.sh)."

    def add_arguments(self, parser):
        parser.add_argument("--inicio", type=int, required=True, help="Hora de inicio en segundos Unix (date +%%s).")
        parser.add_argument("--resultado", choices=["OK", "ERROR"], required=True)
        parser.add_argument("--base", default="", help="Ruta del .dump de la base.")
        parser.add_argument("--imagenes", default="", help="Carpeta de la copia de las imágenes.")
        parser.add_argument("--motivo", default="", help="Texto del error cuando falla.")

    def handle(self, *args, **o):
        r = RegistroRespaldo.objects.create(
            inicio=datetime.fromtimestamp(o["inicio"], tz=timezone.utc),
            fin=dj_tz.now(),
            resultado=o["resultado"],
            tamano_base=tamano(o["base"]),
            tamano_imagenes=tamano(o["imagenes"]),
            motivo=o["motivo"][:2000],  # tope por si el error trae muchas líneas
        )
        self.stdout.write(f"Registrado: {r}")
