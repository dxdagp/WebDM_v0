"""Migración de DATOS: los 4 combustibles que dio Dave (14-dic-2026).

SQL equivalente:
    INSERT INTO cartas_combustible (codigo, descripcion, activo) VALUES
        ('260000', 'GAS LP', true), ('260072', 'DIESEL', true),
        ('260073', 'GASOLINA MAGNA', true), ('260074', 'GASOLINA PREMIUM', true)
    ON CONFLICT (codigo) DO NOTHING;
"""

from django.db import migrations

COMBUSTIBLES = [
    ("260000", "GAS LP"),
    ("260072", "DIESEL"),
    ("260073", "GASOLINA MAGNA"),
    ("260074", "GASOLINA PREMIUM"),
]


def crear(apps, schema_editor):
    Combustible = apps.get_model("cartas", "Combustible")
    for codigo, descripcion in COMBUSTIBLES:
        Combustible.objects.get_or_create(codigo=codigo, defaults={"descripcion": descripcion})


def borrar(apps, schema_editor):
    apps.get_model("cartas", "Combustible").objects.filter(codigo__in=[c for c, _ in COMBUSTIBLES]).delete()


class Migration(migrations.Migration):
    dependencies = [("cartas", "0001_inicial")]

    operations = [migrations.RunPython(crear, borrar)]
