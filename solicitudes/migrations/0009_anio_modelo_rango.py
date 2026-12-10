"""Año modelo pasa de número a texto para aceptar rangos "2021-2026" (Dave, 10-dic-2026).

SQL que genera (python manage.py sqlmigrate ...):

    ALTER TABLE "solicitudes_detallealta" ALTER COLUMN "anio_modelo" TYPE varchar(9)
        USING "anio_modelo"::varchar(9), ALTER COLUMN "anio_modelo" SET DEFAULT '';
    UPDATE "solicitudes_detallealta" SET "anio_modelo" = '' WHERE "anio_modelo" IS NULL;
    ALTER TABLE "solicitudes_detallealta" ALTER COLUMN "anio_modelo" SET NOT NULL;
    ALTER TABLE "solicitudes_detallealta" ALTER COLUMN "anio_modelo" DROP DEFAULT;

Los datos se conservan: 2024 (número) queda como '2024' (texto) y los vacíos (NULL) como ''.
No tiene vuelta atrás si ya hay rangos guardados ('2021-2026' no cabe en un número).
"""

# Generado por Django 5.2.20 on 2026-12-10 23:43

import catalogo_sap.models
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("solicitudes", "0008_ubicacion_texto_libre"),
    ]

    operations = [
        migrations.AlterField(
            model_name="detallealta",
            name="anio_modelo",
            field=catalogo_sap.models.AnioModeloField(
                blank=True, default="", max_length=9, verbose_name="año modelo"
            ),
        ),
    ]
