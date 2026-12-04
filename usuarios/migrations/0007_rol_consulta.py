"""Migración de DATOS: crea el rol CONSULTA (Dave, 4-dic-2026).

CONSULTA solo ve el Catálogo de materiales y el Catálogo de servicios (menú
"Consulta"). No captura, no valida, no importa ni entra al panel de administración.
Igual que 0003_roles_iniciales: inserta una fila en auth_group.

SQL equivalente:
    INSERT INTO auth_group (name) VALUES ('CONSULTA') ON CONFLICT (name) DO NOTHING;
"""

from django.db import migrations


def crear_rol(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Group.objects.get_or_create(name="CONSULTA")


def borrar_rol(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Group.objects.filter(name="CONSULTA").delete()


class Migration(migrations.Migration):
    dependencies = [("usuarios", "0006_password_cambiada")]

    operations = [migrations.RunPython(crear_rol, borrar_rol)]
