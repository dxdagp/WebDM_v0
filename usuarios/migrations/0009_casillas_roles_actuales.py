"""Migración de DATOS: los roles de siempre reciben sus casillas (Dave, 4-dic-2026).

Desde ahora el código pregunta por PERMISOS, no por el nombre del grupo. Para que al
instalar nadie note diferencia, cada grupo existente recibe las casillas que equivalen
a lo que hacía:

    SOL_MAT   solicitar materiales y servicios + ver ambos catálogos
    VAL_MAT   lo mismo + validar (antes VAL_MAT también podía solicitar)
    DM        terminar partidas + importar/masiva + ver ambos catálogos
    ADMIN     administrar + importar/masiva + ver ambos catálogos
    CONSULTA  ver ambos catálogos

A ADMIN se le quitan los permisos por tabla del panel: ahora se los da la casilla
"Administrar WebDM" (usuarios/permisos.py, PermisosPanelBackend).

Los permisos normalmente los crea Django DESPUÉS de las migraciones (señal post_migrate).
En una base nueva aún no existirían, así que aquí se crean con get_or_create; luego Django
los encuentra y no los duplica.

SQL de ejemplo (VAL_MAT recibe "validar"):
    INSERT INTO auth_group_permissions (group_id, permission_id)
    SELECT g.id, p.id FROM auth_group g, auth_permission p
    WHERE g.name = 'VAL_MAT' AND p.codename = 'validar' ON CONFLICT DO NOTHING;
"""

from django.db import migrations

PERMISOS = {
    ("usuarios", "usuario"): {
        "solicitar_materiales": "Solicitar materiales",
        "solicitar_servicios": "Solicitar servicios",
        "validar": "Validar solicitudes",
        "terminar": "Terminar partidas (Datos Maestros)",
        "importar_catalogo": "Importar catálogo y modificación masiva",
        "administrar": "Administrar WebDM (panel, respaldos, petición de borrado)",
    },
    ("catalogo_sap", "materialsap"): {
        "ver_catalogo_materiales": "Ver catálogo de materiales",
        "ver_catalogo_servicios": "Ver catálogo de servicios",
    },
}
CATALOGOS = ["ver_catalogo_materiales", "ver_catalogo_servicios"]
SOLICITAR = ["solicitar_materiales", "solicitar_servicios"]
CASILLAS = {
    "SOL_MAT": SOLICITAR + CATALOGOS,
    "VAL_MAT": SOLICITAR + ["validar"] + CATALOGOS,
    "DM": ["terminar", "importar_catalogo"] + CATALOGOS,
    "ADMIN": ["administrar", "importar_catalogo"] + CATALOGOS,
    "CONSULTA": CATALOGOS,
}


def dar_casillas(apps, schema_editor):
    ContentType = apps.get_model("contenttypes", "ContentType")
    Permission = apps.get_model("auth", "Permission")
    Group = apps.get_model("auth", "Group")
    permisos = {}
    for (app, modelo), lista in PERMISOS.items():
        ct, _ = ContentType.objects.get_or_create(app_label=app, model=modelo)
        for codename, nombre in lista.items():
            permisos[codename], _ = Permission.objects.get_or_create(
                content_type=ct, codename=codename, defaults={"name": nombre})
    for nombre, casillas in CASILLAS.items():
        grupo = Group.objects.filter(name=nombre).first()
        if grupo is None:
            continue
        if nombre == "ADMIN":
            grupo.permissions.clear()  # los del panel ahora vienen de "Administrar WebDM"
        grupo.permissions.add(*[permisos[c] for c in casillas])


def quitar_casillas(apps, schema_editor):
    Permission = apps.get_model("auth", "Permission")
    Group = apps.get_model("auth", "Group")
    codenames = [c for lista in PERMISOS.values() for c in lista if c not in CATALOGOS]
    for grupo in Group.objects.filter(name__in=CASILLAS):
        grupo.permissions.remove(*Permission.objects.filter(codename__in=codenames))


class Migration(migrations.Migration):
    dependencies = [
        ("contenttypes", "0002_remove_content_type_name"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("usuarios", "0008_permisos_por_grupo"),
        ("catalogo_sap", "0012_permisos_pantalla"),
    ]

    operations = [migrations.RunPython(dar_casillas, quitar_casillas)]
