"""Menú lateral según los roles del usuario (pedido de Dave, 27-nov-2026).

Un *context processor* es una función que Django llama en CADA página y cuyo
resultado queda disponible en todas las plantillas. Así base.html puede
dibujar el menú sin que cada vista lo tenga que mandar.

Cada opción dice qué roles la ven. Si `url` es None, la pantalla aún no existe
y se muestra como "próximamente".
"""

from django.urls import reverse

from solicitudes import bandejas

OPCIONES = [
    # (grupo, etiqueta, nombre de la ruta o None, roles que la ven)
    ("Mi trabajo", "Pendientes", "solicitudes:pendientes", {"SOL_MAT", "VAL_MAT", "DM"}),
    ("Mi trabajo", "Mis solicitudes", "solicitudes:mis_solicitudes", {"SOL_MAT", "VAL_MAT"}),
    ("Materiales", "Crear materiales", "solicitudes:nueva_amat", {"SOL_MAT", "VAL_MAT"}),
    ("Materiales", "Ampliar a Centro", "solicitudes:nueva_ampl", {"SOL_MAT", "VAL_MAT"}),
    ("Materiales", "Modificar materiales", ("solicitudes:nueva_mod", "materiales"), {"SOL_MAT", "VAL_MAT"}),
    ("Materiales", "Bloquear / desbloquear", "solicitudes:nueva_stat", {"SOL_MAT", "VAL_MAT"}),
    # Modificación masiva directa al catálogo, sin flujo (Dave, 30-nov-2026): solo DM y ADMIN.
    ("Materiales", "Modificación masiva", "catalogo_sap:masiva_materiales", {"DM", "ADMIN"}),
    ("Servicios", "Crear servicios", "solicitudes:nueva_aser", {"SOL_MAT", "VAL_MAT"}),
    ("Servicios", "Modificar servicios", ("solicitudes:nueva_mod", "servicios"), {"SOL_MAT", "VAL_MAT"}),
    ("Servicios", "Modificación masiva", "catalogo_sap:masiva_servicios", {"DM", "ADMIN"}),
    # CONSULTA (Dave, 4-dic-2026): rol que solo ve estos dos catálogos (usuarios/migrations/0007).
    ("Consulta", "Catálogo de materiales", "catalogo_sap:consulta", {"SOL_MAT", "VAL_MAT", "DM", "ADMIN", "CONSULTA"}),
    ("Consulta", "Catálogo de servicios", "catalogo_sap:servicios", {"SOL_MAT", "VAL_MAT", "DM", "ADMIN", "CONSULTA"}),
    # Cartas petición (Dave, 14-dic-2026): solo DM registra; CONSULTA_CARTAS y ADMIN consultan.
    ("Cartas petición", "Registrar carta", "cartas:registrar", {"DM"}),
    ("Cartas petición", "Cartas", "cartas:lista", {"DM", "ADMIN", "CONSULTA_CARTAS"}),
    ("Cartas petición", "Dotaciones ZMMR109", "cartas:dotacion", {"DM", "ADMIN", "CONSULTA_CARTAS"}),
    ("Administración", "Usuarios, roles y catálogos", "admin:index", {"ADMIN"}),
    ("Administración", "Importar catálogo SAP", "catalogo_sap:importar", {"ADMIN", "DM"}),
    # Información general de los respaldos nocturnos (fase 5, Dave 30-nov-2026).
    ("Administración", "Respaldos", "respaldos", {"ADMIN"}),
]


# Permisos de pantalla (Dave, 4-dic-2026): además de los roles fijos, una opción se muestra a quien
# tenga este permiso de Django, por ejemplo por un grupo que ADMIN creó en el panel (usuarios/admin.py).
PERMISO_OPCION = {
    "catalogo_sap:consulta": "catalogo_sap.ver_catalogo_materiales",
    "catalogo_sap:servicios": "catalogo_sap.ver_catalogo_servicios",
}


def menu(request):
    if not request.user.is_authenticated:
        return {}
    roles = set(request.user.groups.values_list("name", flat=True))
    if request.user.is_superuser:
        roles.add("ADMIN")

    grupos = {}  # dict conserva el orden de inserción: los grupos salen en el orden de OPCIONES
    for grupo, etiqueta, ruta, visibles_para in OPCIONES:
        # & = intersección de conjuntos: ¿comparte algún rol? Si no, ¿tiene el permiso de la pantalla?
        # has_perm consulta auth_user_groups + auth_group_permissions + auth_permission (una vez por
        # petición: Django guarda los permisos del usuario en caché).
        permiso = PERMISO_OPCION.get(ruta) if isinstance(ruta, str) else None
        if not roles & visibles_para and not (permiso and request.user.has_perm(permiso)):
            continue
        # Una ruta con argumento se escribe como tupla: ("solicitudes:nueva_mod", "materiales").
        url = (reverse(ruta[0], args=ruta[1:]) if isinstance(ruta, tuple) else reverse(ruta)) if ruta else None
        grupos.setdefault(grupo, []).append({
            "etiqueta": etiqueta,
            "url": url,
            "activa": False,
            # Contador de pendientes (fase 3): un COUNT por rol en cada página.
            "contador": bandejas.contar(request.user) if ruta == "solicitudes:pendientes" else None,
        })
    # Marca como activa la opción cuya URL coincide más largo con la página actual
    # (así /solicitudes/amat/nueva/ activa "Crear materiales" y no "Mis solicitudes").
    # Un borrador (/solicitudes/mod/materiales/7/) también activa su opción (/solicitudes/mod/materiales/nueva/).
    base = lambda url: url.removesuffix("nueva/")  # noqa: E731
    candidatas = [op for ops in grupos.values() for op in ops if op["url"] and request.path.startswith(base(op["url"]))]
    if candidatas:
        max(candidatas, key=lambda op: len(base(op["url"])))["activa"] = True
    return {"menu_grupos": grupos, "menu_roles": " · ".join(sorted(roles))}
