"""Roles y permisos de WebDM (Dave, 4-dic-2026: grupos editables desde el panel).

Un ROL es un grupo de Django (auth_group) que ADMIN crea, edita o elimina en
Administración > Grupos. Cada grupo lleva casillas = PERMISOS de Django
(filas de auth_permission ligadas al grupo en auth_group_permissions).

El código de WebDM no pregunta por el NOMBRE del grupo, sino por CAPACIDADES:
textos cortos como "VAL_MAT" o "DM" que salen de los permisos. Así ADMIN puede
llamar a un grupo como quiera ("Validadores Norte") y lo que vale son sus casillas.

    capacidad   permiso de Django                         qué deja hacer
    SOL_MAT     usuarios.solicitar_materiales             Crear, Ampliar, Modificar, Bloquear materiales
    SOL_SER     usuarios.solicitar_servicios              Crear y Modificar servicios
    VAL_MAT     usuarios.validar                          Aprobar / Devolver / Cancelar en "Por validar"
    DM          usuarios.terminar                         Bandeja de Datos Maestros
    CAT_MAT     catalogo_sap.ver_catalogo_materiales      Catálogo de materiales
    CAT_SER     catalogo_sap.ver_catalogo_servicios       Catálogo de servicios
    IMPORTAR    usuarios.importar_catalogo                Importar catálogo SAP y Modificación masiva
    ADMIN       usuarios.administrar                      Panel, Respaldos, Petición de borrado

Además, "SOL" se agrega si tiene SOL_MAT o SOL_SER: es "solicitante" en general
(Mis solicitudes, Por corregir, reenviar o cancelar lo propio).

Los Centros autorizados siguen siendo por usuario y aplican a todas sus capacidades.
"""

from django.contrib.auth.backends import ModelBackend

CAPACIDADES = {
    "SOL_MAT": ("usuarios", "solicitar_materiales"),
    "SOL_SER": ("usuarios", "solicitar_servicios"),
    "VAL_MAT": ("usuarios", "validar"),
    "DM": ("usuarios", "terminar"),
    "CAT_MAT": ("catalogo_sap", "ver_catalogo_materiales"),
    "CAT_SER": ("catalogo_sap", "ver_catalogo_servicios"),
    "IMPORTAR": ("usuarios", "importar_catalogo"),
    "ADMIN": ("usuarios", "administrar"),
}
# El superusuario puede todo lo de ADMIN, pero no es solicitante, validador ni DM (como antes).
CAPACIDADES_SUPERUSUARIO = {"ADMIN", "IMPORTAR", "CAT_MAT", "CAT_SER"}


def roles_de(usuario):
    """Capacidades del usuario según los permisos de TODOS sus grupos.

    SQL (una consulta):
        SELECT ct.app_label, p.codename
        FROM auth_permission p
        JOIN django_content_type ct ON ct.id = p.content_type_id
        JOIN auth_group_permissions gp ON gp.permission_id = p.id
        JOIN usuarios_usuario_groups ug ON ug.group_id = gp.group_id
        WHERE ug.usuario_id = %s;
    """
    from django.contrib.auth.models import Permission

    if not usuario.is_authenticated:
        return set()
    tiene = set(Permission.objects.filter(group__user=usuario).values_list("content_type__app_label", "codename"))
    roles = {cap for cap, permiso in CAPACIDADES.items() if permiso in tiene}
    if usuario.is_superuser:
        roles |= CAPACIDADES_SUPERUSUARIO
    if roles & {"SOL_MAT", "SOL_SER"}:
        roles.add("SOL")
    return roles


# --- Panel de administración ------------------------------------------------------------
#
# Django pide permisos por tabla (add, change, delete, view) para cada pantalla del panel.
# Quien tiene la casilla "Administrar WebDM" recibe esta lista fija, sin escoger casilla por
# casilla. Lo hace PermisosPanelBackend (config/settings.py, AUTHENTICATION_BACKENDS).
# Nada se elimina desde el panel salvo grupos sin usuarios: usuarios y catálogos se DESACTIVAN.

# app, modelo, acciones permitidas
PERMISOS_ADMIN = [
    ("usuarios", "usuario", ["add", "change", "view"]),
    ("usuarios", "bitacorasesion", ["view"]),
    ("usuarios", "intentologin", ["view"]),
    ("auth", "group", ["add", "change", "delete", "view"]),  # ver usuarios/admin.py: GrupoAdmin
    *[("catalogos", m, ["add", "change", "view"]) for m in (
        "centro", "almacen", "grupocompras", "planificador", "umb",
        "grupoarticulos", "tipomaterial", "tiposervicio", "categoriavaloracion",
    )],
    *[("catalogo_sap", m, ["view"]) for m in (
        "materialsap", "materialcentro", "importacion", "errorimportacion", "historialmaterial",
        # Entradas separadas del panel (modelos proxy): materiales y servicios no se mezclan.
        "materialcatalogo", "serviciocatalogo", "importacionmateriales", "importacionservicios",
    )],
    *[("solicitudes", m, ["view"]) for m in (
        "solicitud", "partida", "evento", "detallealta", "detalleampliacion", "detallemodificacion",
        "detalleservicio", "detallecambiostatus", "imagenpartida", "contadorfolio",
    )],
]
PERMISOS_PANEL = {f"{app}.{accion}_{modelo}" for app, modelo, acciones in PERMISOS_ADMIN for accion in acciones}
APPS_PANEL = {app for app, _modelo, _acciones in PERMISOS_ADMIN}


class PermisosPanelBackend(ModelBackend):
    """Da los permisos del panel a quien tiene la capacidad ADMIN. No autentica a nadie:
    Django pregunta a cada backend de la lista y basta con que uno diga que sí."""

    def authenticate(self, request, **kwargs):
        return None

    def _es_admin(self, usuario):
        return usuario.is_active and "ADMIN" in roles_de(usuario)

    def has_perm(self, usuario, perm, obj=None):
        return perm in PERMISOS_PANEL and self._es_admin(usuario)

    def has_module_perms(self, usuario, app_label):
        return app_label in APPS_PANEL and self._es_admin(usuario)

    def get_all_permissions(self, usuario, obj=None):
        return set(PERMISOS_PANEL) if self._es_admin(usuario) else set()

    def get_user_permissions(self, usuario, obj=None):
        return set()

    def get_group_permissions(self, usuario, obj=None):
        return set()


def actualizar_staff(usuario):
    """Staff = puede entrar al panel. Lo tiene quien es superusuario o tiene la capacidad ADMIN."""
    staff = usuario.is_superuser or "ADMIN" in roles_de(usuario)
    if usuario.is_staff != staff:
        usuario.is_staff = staff
        usuario.save(update_fields=["is_staff"])


def al_cambiar_grupos(sender, instance, action, reverse, pk_set, **kwargs):
    """Cambiaron los grupos de un usuario (o los usuarios de un grupo): recalcula staff."""
    if action not in ("post_add", "post_remove", "post_clear"):
        return
    from .models import Usuario

    if not reverse:  # cambiaron los grupos de UN usuario: usuario.groups.add(...)
        actualizar_staff(instance)
    else:  # cambiaron los usuarios de UN grupo: grupo.user_set.add(...)
        for usuario in Usuario.objects.filter(pk__in=pk_set or []):
            actualizar_staff(usuario)


def al_cambiar_permisos_grupo(sender, instance, action, reverse, pk_set, **kwargs):
    """Cambiaron las casillas de un grupo: sus usuarios pueden ganar o perder la entrada al panel."""
    if action not in ("post_add", "post_remove", "post_clear") or reverse:
        return
    for usuario in instance.user_set.all():
        actualizar_staff(usuario)
