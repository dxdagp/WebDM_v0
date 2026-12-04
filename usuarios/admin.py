from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from . import intentos, permisos, sesiones
from .models import BitacoraSesion, IntentoLogin, Usuario


@admin.register(Usuario)
class UsuarioAdmin(UserAdmin):
    """Reutiliza la pantalla estándar de usuarios y agrega Centros y el cambio obligatorio."""

    # La ficha del usuario muestra solo lo que importa en WebDM. Se quitan las casillas
    # técnicas del panel de Django: "Es staff" se calcula solo a partir del rol ADMIN y los
    # "Permisos de usuario" por tabla no se usan (los da el rol). Ver usuarios/permisos.py.
    fieldsets = (
        (None, {"fields": ("username", "password")}),
        ("Datos personales", {"fields": ("first_name", "last_name", "email")}),
        ("Acceso a WebDM", {"fields": ("is_active", "bloqueo", "groups", "centros", "debe_cambiar_password")}),
        ("Solo superusuario", {"fields": ("is_superuser",)}),
        ("Fechas", {"fields": ("last_login", "date_joined", "password_cambiada")}),
    )
    # filter_horizontal dibuja dos listas (disponibles / elegidos) para escoger Centros.
    filter_horizontal = UserAdmin.filter_horizontal + ("centros",)
    list_display = ("username", "first_name", "last_name", "roles", "is_active", "bloqueado", "debe_cambiar_password")
    readonly_fields = ("bloqueo", "password_cambiada")
    list_filter = ("is_active", "groups", "centros")

    def get_fieldsets(self, request, obj=None):
        fieldsets = super().get_fieldsets(request, obj)
        if obj is not None and not request.user.is_superuser:
            # Un ADMIN no puede hacerse (ni hacer a nadie) superusuario.
            fieldsets = [f for f in fieldsets if f[0] != "Solo superusuario"]
        return fieldsets

    def get_queryset(self, request):
        # Un ADMIN no ve ni edita a los superusuarios (por ejemplo, no puede cambiarles la contraseña).
        qs = super().get_queryset(request)
        return qs if request.user.is_superuser else qs.filter(is_superuser=False)

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        textos = {
            "groups": "Roles de WebDM. SOL_MAT crea solicitudes; VAL_MAT además valida; DM asigna Código SAP; "
                      "ADMIN entra a este panel; CONSULTA solo ve los catálogos. Los grupos de consulta que "
                      "crees en Grupos dan las pantallas que marques ahí.",
            "is_active": "Desmárcalo para impedir que entre, en lugar de borrar al usuario: así se conserva su historia.",
            "is_superuser": "Puede todo en este panel sin importar su rol. Úsalo solo para el responsable del sistema.",
        }
        for campo, texto in textos.items():
            if campo in form.base_fields:
                form.base_fields[campo].help_text = texto
        return form

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        # Al quitar el último grupo, m2m_changed puede no avisar; se recalcula aquí también.
        permisos.actualizar_staff(form.instance)

    def user_change_password(self, request, id, form_url=""):
        """Restablecer contraseña (Revisión 3, sección 14).

        Es la pantalla estándar de Django ("Cambiar contraseña" en la ficha del usuario).
        Si la guarda ADMIN para OTRO usuario, ese usuario deberá cambiarla al entrar,
        y sus sesiones abiertas se anotan como SESION_INVALIDADA.
        """
        respuesta = super().user_change_password(request, id, form_url)
        if request.method == "POST" and respuesta.status_code == 302:  # 302 = se guardó y redirige
            usuario = self.get_object(request, id)
            if usuario and usuario.pk != request.user.pk:
                usuario.debe_cambiar_password = True
                usuario.save(update_fields=["debe_cambiar_password"])
                sesiones.invalidar(usuario)
        return respuesta

    # --- Bloqueo por intentos fallidos (usuarios/intentos.py) ---

    @admin.display(description="bloqueado", boolean=True)
    def bloqueado(self, obj):
        return bool(intentos.ips_bloqueadas(obj))

    @admin.display(description="bloqueo por intentos fallidos")
    def bloqueo(self, obj):
        ips = intentos.ips_bloqueadas(obj) if obj and obj.pk else []
        if not ips:
            return "No"
        return (f"BLOQUEADO desde {', '.join(ips)}. Para desbloquearlo, restablece su contraseña "
                "en el campo Contraseña de esta ficha.")

    @admin.display(description="roles")
    def roles(self, obj):
        return ", ".join(obj.groups.values_list("name", flat=True))


@admin.register(BitacoraSesion)
class BitacoraSesionAdmin(admin.ModelAdmin):
    """Solo consulta: la bitácora la escribe el sistema, nadie la edita a mano."""

    list_display = ("usuario", "inicio", "ultima_actividad", "fin", "tipo_cierre", "ip")
    list_filter = ("tipo_cierre", "usuario")
    date_hierarchy = "inicio"
    search_fields = ("usuario__username", "ip")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(IntentoLogin)
class IntentoLoginAdmin(admin.ModelAdmin):
    """Solo consulta. Muchos fallos seguidos de un mismo usuario o IP = alguien adivinando contraseñas."""

    list_display = ("fecha", "usuario", "ip", "bloqueado", "user_agent")
    list_filter = ("bloqueado",)
    date_hierarchy = "fecha"
    search_fields = ("usuario", "ip")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


# --- Grupos de consulta creados por ADMIN (Dave, 4-dic-2026) ---
#
# Los roles fijos (SOL_MAT, VAL_MAT, DM, ADMIN, CONSULTA) los crean las migraciones y su lógica está
# programada: en el panel se ven pero no se editan. ADMIN sí puede crear grupos NUEVOS y marcarles
# solo los permisos de pantalla de PERMISOS_PANTALLA. Ningún grupo se elimina (se le quitan las
# casillas o se quita a sus usuarios).

from django import forms  # noqa: E402
from django.contrib.auth.admin import GroupAdmin  # noqa: E402
from django.contrib.auth.models import Group, Permission  # noqa: E402

ROLES_FIJOS = {"SOL_MAT", "VAL_MAT", "DM", "ADMIN", "CONSULTA"}
PERMISOS_PANTALLA = ["ver_catalogo_materiales", "ver_catalogo_servicios"]  # catalogo_sap/models.py

admin.site.unregister(Group)


class GrupoForm(forms.ModelForm):
    class Meta:
        model = Group
        fields = ("name", "permissions")

    def clean_name(self):
        # Nadie crea ni renombra un grupo con el nombre de un rol fijo (le daría su lógica programada).
        nombre = self.cleaned_data["name"].strip()
        if nombre.upper() in ROLES_FIJOS:
            raise forms.ValidationError("Ese nombre es de un rol fijo de WebDM.")
        return nombre


@admin.register(Group)
class GrupoAdmin(GroupAdmin):
    form = GrupoForm
    list_display = ("name", "tipo", "pantallas")

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        if db_field.name == "permissions":
            # SQL: SELECT ... FROM auth_permission JOIN django_content_type ...
            #      WHERE app_label = 'catalogo_sap' AND codename IN ('ver_catalogo_materiales', ...)
            kwargs["queryset"] = Permission.objects.filter(
                content_type__app_label="catalogo_sap", codename__in=PERMISOS_PANTALLA)
        field = super().formfield_for_manytomany(db_field, request, **kwargs)
        if db_field.name == "permissions":
            field.label = "Pantallas que puede ver"
            field.help_text = "Marca las pantallas de consulta que verán los usuarios de este grupo."
        return field

    def has_change_permission(self, request, obj=None):
        if obj is not None and obj.name in ROLES_FIJOS:
            return False  # se abre en solo lectura
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return False

    def get_fields(self, request, obj=None):
        # Un rol fijo no usa permisos de Django (su lógica está programada), así que la casilla
        # "Permisos" saldría vacía. En su lugar se listan las pantallas del menú que ve el rol.
        if obj is not None and obj.name in ROLES_FIJOS:
            return ("name", "pantallas_del_rol")
        return super().get_fields(request, obj)

    def get_readonly_fields(self, request, obj=None):
        if obj is not None and obj.name in ROLES_FIJOS:
            return ("name", "pantallas_del_rol")
        return super().get_readonly_fields(request, obj)

    @admin.display(description="pantallas del menú")
    def pantallas_del_rol(self, obj):
        from django.utils.html import format_html_join

        from core.menu import OPCIONES
        opciones = [(f"{grupo} › {etiqueta}",) for grupo, etiqueta, _ruta, roles in OPCIONES if obj.name in roles]
        if not opciones:
            return "Ninguna"
        return format_html_join("", "<div>{}</div>", opciones)

    @admin.display(description="tipo")
    def tipo(self, obj):
        return "Rol fijo" if obj.name in ROLES_FIJOS else "Grupo de consulta"

    @admin.display(description="pantallas")
    def pantallas(self, obj):
        if obj.name in ROLES_FIJOS:
            return "(programadas)"
        return ", ".join(p.name for p in obj.permissions.filter(codename__in=PERMISOS_PANTALLA)) or "Ninguna"
