"""Migración de DATOS: crea el rol CONSULTA_CARTAS (Dave, 14-dic-2026).

Ve las Cartas petición y la tabla de Dotaciones ZMMR109 en solo lectura. ADMIN se lo puede
asignar a cualquier usuario, junto con otros roles.

SQL equivalente:
    INSERT INTO auth_group (name) VALUES ('CONSULTA_CARTAS') ON CONFLICT (name) DO NOTHING;
"""

from django.db import migrations


def crear_rol(apps, schema_editor):
    apps.get_model("auth", "Group").objects.get_or_create(name="CONSULTA_CARTAS")


def borrar_rol(apps, schema_editor):
    apps.get_model("auth", "Group").objects.filter(name="CONSULTA_CARTAS").delete()


class Migration(migrations.Migration):
    dependencies = [("usuarios", "0007_rol_consulta")]

    operations = [migrations.RunPython(crear_rol, borrar_rol)]
