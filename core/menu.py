"""Menú lateral según los roles del usuario (pedido de Dave, 27-nov-2026).

Un *context processor* es una función que Django llama en CADA página y cuyo
resultado queda disponible en todas las plantillas. Así base.html puede
dibujar el menú sin que cada vista lo tenga que mandar.

Cada opción dice qué roles la ven. Si `url` es None, la pantalla aún no existe
y se muestra como "próximamente".
"""

from django.urls import reverse

from solicitudes import bandejas
from usuarios.permisos import roles_de

OPCIONES = [
    # (grupo, etiqueta, nombre de la ruta o None, capacidades que la ven)
    # Las capacidades salen de las casillas de los grupos (usuarios/permisos.py, Dave 4-dic-2026).
    ("Mi trabajo", "Pendientes de mi atención", "solicitudes:pendientes", {"SOL", "VAL_MAT", "DM"}),
    ("Mi trabajo", "Mis solicitudes", "solicitudes:mis_solicitudes", {"SOL"}),
    ("Materiales", "Crear materiales", "solicitudes:nueva_amat", {"SOL_MAT"}),
    ("Materiales", "Ampliar a Centro", "solicitudes:nueva_ampl", {"SOL_MAT"}),
    ("Materiales", "Modificar materiales", ("solicitudes:nueva_mod", "materiales"), {"SOL_MAT"}),
    ("Materiales", "Bloquear / desbloquear", "solicitudes:nueva_stat", {"SOL_MAT"}),
    # Modificación masiva directa al catálogo, sin flujo (Dave, 30-nov-2026).
    ("Materiales", "Modificación masiva", "catalogo_sap:masiva_materiales", {"IMPORTAR"}),
    ("Servicios", "Crear servicios", "solicitudes:nueva_aser", {"SOL_SER"}),
    ("Servicios", "Modificar servicios", ("solicitudes:nueva_mod", "servicios"), {"SOL_SER"}),
    ("Servicios", "Modificación masiva", "catalogo_sap:masiva_servicios", {"IMPORTAR"}),
    ("Consulta", "Catálogo de materiales", "catalogo_sap:consulta", {"CAT_MAT"}),
    ("Consulta", "Catálogo de servicios", "catalogo_sap:servicios", {"CAT_SER"}),
    ("Administración", "Usuarios, roles y catálogos", "admin:index", {"ADMIN"}),
    ("Administración", "Importar catálogo SAP", "catalogo_sap:importar", {"IMPORTAR"}),
    # Información general de los respaldos nocturnos (fase 5, Dave 30-nov-2026).
    ("Administración", "Respaldos", "respaldos", {"ADMIN"}),
]


def menu(request):
    if not request.user.is_authenticated:
        return {}
    roles = roles_de(request.user)

    grupos = {}  # dict conserva el orden de inserción: los grupos salen en el orden de OPCIONES
    for grupo, etiqueta, ruta, visibles_para in OPCIONES:
        if not roles & visibles_para:  # & = intersección de conjuntos: ¿comparte alguna capacidad?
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
    # Arriba se muestran los NOMBRES de sus grupos (como los escribió ADMIN), no las capacidades.
    nombres = list(request.user.groups.order_by("name").values_list("name", flat=True))
    if request.user.is_superuser:
        nombres.append("Superusuario")
    return {"menu_grupos": grupos, "menu_roles": " · ".join(nombres)}
