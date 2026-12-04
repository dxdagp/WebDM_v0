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
            "groups": "Roles de WebDM. Lo que puede hacer cada uno se marca en Administración > Grupos; "
                      "si tiene varios, suma lo de todos. Los Centros (abajo) dicen DÓNDE.",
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


# --- Grupos (roles) editables desde el panel (Dave, 4-dic-2026) ---
#
# ADMIN crea, edita y elimina grupos. Cada grupo muestra solo las casillas de WebDM
# (usuarios/permisos.py, CAPACIDADES), no los cientos de permisos internos del panel.
# Un grupo con usuarios no se elimina: primero hay que quitárselos (así nadie pierde
# acceso sin darse cuenta).

from django import forms  # noqa: E402
from django.contrib import messages  # noqa: E402
from django.contrib.auth.admin import GroupAdmin  # noqa: E402
from django.contrib.auth.models import Group, Permission  # noqa: E402
from django.db.models import Case, Count, Q, When  # noqa: E402
from django.shortcuts import redirect  # noqa: E402


def permisos_webdm():
    """Las casillas de WebDM, en el orden de permisos.CAPACIDADES.

    SQL: SELECT ... FROM auth_permission p JOIN django_content_type ct ON ...
         WHERE (ct.app_label = 'usuarios' AND p.codename = 'solicitar_materiales') OR (...)
         ORDER BY CASE WHEN ... THEN 0 WHEN ... THEN 1 ... END
    """
    llaves = list(permisos.CAPACIDADES.values())
    filtro = Q()
    for app, codename in llaves:
        filtro |= Q(content_type__app_label=app, codename=codename)
    orden = Case(*[When(content_type__app_label=app, codename=c, then=n) for n, (app, c) in enumerate(llaves)])
    return Permission.objects.filter(filtro).order_by(orden)


class CasillasPermisos(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        return obj.name  # "Validar solicitudes", sin "usuarios | usuario |" delante


class GrupoForm(forms.ModelForm):
    permissions = CasillasPermisos(
        queryset=Permission.objects.none(), required=False, widget=forms.CheckboxSelectMultiple,
        label="Qué puede hacer",
        help_text="Los Centros se asignan a cada usuario y aplican a todo lo que marques aquí.",
    )

    class Meta:
        model = Group
        fields = ("name", "permissions")
        labels = {"name": "Nombre del grupo"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["permissions"].queryset = permisos_webdm()

    def _save_m2m(self):
        # El formulario solo maneja las casillas de WebDM: cualquier otro permiso que tuviera
        # el grupo se conserva tal cual.
        otros = list(self.instance.permissions.exclude(pk__in=permisos_webdm()))
        super()._save_m2m()
        if otros:
            self.instance.permissions.add(*otros)


admin.site.unregister(Group)


@admin.register(Group)
class GrupoAdmin(GroupAdmin):
    form = GrupoForm
    filter_horizontal = ()
    list_display = ("name", "casillas", "num_usuarios")
    actions = None  # sin "eliminar seleccionados": cada grupo se elimina desde su ficha

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(n_usuarios=Count("user", distinct=True))

    @admin.display(description="qué puede hacer")
    def casillas(self, obj):
        nombres = permisos_webdm().filter(group=obj).values_list("name", flat=True)
        return ", ".join(nombres) or "Nada"

    @admin.display(description="usuarios", ordering="n_usuarios")
    def num_usuarios(self, obj):
        return obj.n_usuarios

    def delete_view(self, request, object_id, extra_context=None):
        grupo = self.get_object(request, object_id)
        if grupo is not None:
            n = grupo.user_set.count()
            if n:
                messages.error(request, f"El grupo {grupo.name} tiene {n} usuario(s). Quítaselos primero "
                                        "(en Usuarios, campo Roles) y luego elimínalo.")
                return redirect("admin:auth_group_change", grupo.pk)
        return super().delete_view(request, object_id, extra_context)
