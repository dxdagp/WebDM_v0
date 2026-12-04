from django.apps import AppConfig
from django.db.models.signals import m2m_changed


class UsuariosConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "usuarios"

    def ready(self):
        # ready() corre una vez al arrancar Django: buen lugar para conectar señales.
        from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed

        from . import intentos, permisos, sesiones
        from .models import Usuario

        user_logged_in.connect(sesiones.al_entrar, dispatch_uid="webdm_bitacora_entrar")
        user_logged_out.connect(sesiones.al_salir, dispatch_uid="webdm_bitacora_salir")
        # Cada contraseña equivocada queda en "Intentos fallidos" (usuarios/intentos.py).
        user_login_failed.connect(intentos.al_fallar, dispatch_uid="webdm_login_fallido")
        # La casilla "Administrar WebDM" da acceso al panel (usuarios/permisos.py): se recalcula
        # "staff" cuando cambian los grupos de un usuario o las casillas de un grupo.
        from django.contrib.auth.models import Group

        m2m_changed.connect(permisos.al_cambiar_grupos, sender=Usuario.groups.through, dispatch_uid="webdm_staff")
        m2m_changed.connect(permisos.al_cambiar_permisos_grupo, sender=Group.permissions.through,
                            dispatch_uid="webdm_staff_grupo")
