from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone


class Usuario(AbstractUser):
    """Usuario de WebDM.

    Hereda todo lo de un usuario normal de Django (username, contraseña con
    hash, nombre, correo, grupos, permisos). Los ROLES son grupos de Django con
    casillas de permisos (usuarios/permisos.py): dicen QUÉ puede hacer. Los CENTROS
    autorizados dicen DÓNDE, y aplican a todos sus roles (Revisión 3, sección 4).
    """

    centros = models.ManyToManyField(
        "catalogos.Centro",
        blank=True,
        related_name="usuarios",
        verbose_name="Centros autorizados",
    )
    # Se activa cuando ADMIN restablece la contraseña: al entrar, el usuario
    # debe cambiarla antes de hacer cualquier otra cosa.
    debe_cambiar_password = models.BooleanField("debe cambiar contraseña", default=False)
    # Cuándo cambió la contraseña por última vez (la cambie ADMIN, el propio usuario o
    # `manage.py changepassword`). Los intentos fallidos anteriores ya no cuentan para el
    # bloqueo: así, restablecer la contraseña desbloquea (usuarios/intentos.py).
    password_cambiada = models.DateTimeField("contraseña cambiada", null=True, blank=True, editable=False)

    class Meta:
        verbose_name = "usuario"
        verbose_name_plural = "usuarios"
        # Casillas de los grupos (Dave, 4-dic-2026). Ver usuarios/permisos.py, CAPACIDADES.
        permissions = [
            ("solicitar_materiales", "Solicitar materiales"),
            ("solicitar_servicios", "Solicitar servicios"),
            ("validar", "Validar solicitudes"),
            ("terminar", "Terminar partidas (Datos Maestros)"),
            ("importar_catalogo", "Importar catálogo y modificación masiva"),
            ("administrar", "Administrar WebDM (panel, respaldos, petición de borrado)"),
        ]

    def __str__(self):
        return self.get_full_name() or self.username

    def set_password(self, raw_password):
        """Django llama a set_password en TODOS los caminos para cambiar la contraseña
        (panel, pantalla Cambiar contraseña, manage.py changepassword); aquí se anota la fecha.
        Quien llama guarda después con save(), y la fecha se guarda junto con la contraseña."""
        super().set_password(raw_password)
        self.password_cambiada = timezone.now()

    def tiene_rol(self, rol):
        """True si el usuario tiene la capacidad `rol` (por ejemplo 'VAL_MAT'), según las casillas
        de sus grupos. Ver usuarios/permisos.py."""
        from .permisos import roles_de

        return rol in roles_de(self)


class BitacoraSesion(models.Model):
    """Registro de inicio y cierre de sesión (Revisión 3, sección 14)."""

    class TipoCierre(models.TextChoices):
        LOGOUT_MANUAL = "LOGOUT_MANUAL", "Cierre manual"
        TIMEOUT = "TIMEOUT", "Expiró por inactividad"
        SESION_INVALIDADA = "SESION_INVALIDADA", "Sesión invalidada"

    usuario = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name="sesiones")
    inicio = models.DateTimeField(auto_now_add=True)
    fin = models.DateTimeField(null=True, blank=True)
    tipo_cierre = models.CharField(max_length=20, choices=TipoCierre.choices, blank=True)
    ip = models.GenericIPAddressField("IP vista por el servidor", null=True, blank=True)
    user_agent = models.TextField(blank=True)
    # Opcional: un navegador normalmente no revela el nombre del equipo.
    nombre_equipo = models.CharField(max_length=100, blank=True)
    # Fase 3. Llave de la sesión de Django (tabla django_session) para saber si sigue viva,
    # y la última vez que el usuario hizo algo, para fechar el cierre por TIMEOUT.
    session_key = models.CharField(max_length=40, blank=True, db_index=True)
    ultima_actividad = models.DateTimeField("última actividad", null=True, blank=True)

    class Meta:
        verbose_name = "sesión"
        verbose_name_plural = "bitácora de sesiones"
        ordering = ["-inicio"]

    def __str__(self):
        return f"{self.usuario} · {self.inicio:%Y-%m-%d %H:%M}"


class IntentoLogin(models.Model):
    """Cada inicio de sesión fallido (pedido de Dave, 1-dic-2026). Lo escribe usuarios/intentos.py.

    Se guarda el nombre TAL COMO SE ESCRIBIÓ (en minúsculas) y no una liga a Usuario: muchas
    veces el nombre ni existe (alguien adivinando), y eso también interesa verlo.
    """

    fecha = models.DateTimeField(auto_now_add=True, db_index=True)
    usuario = models.CharField("usuario escrito", max_length=150)
    ip = models.GenericIPAddressField("IP", null=True, blank=True)
    user_agent = models.CharField("navegador", max_length=500, blank=True)
    # True = llegó mientras ese usuario + IP ya estaba bloqueado; ni se revisó la contraseña.
    bloqueado = models.BooleanField("ya estaba bloqueado", default=False)

    class Meta:
        verbose_name = "intento fallido de inicio de sesión"
        verbose_name_plural = "intentos fallidos de inicio de sesión"
        ordering = ["-fecha"]
        # Índice para la consulta del bloqueo: WHERE usuario = … AND ip = … AND fecha > …
        indexes = [models.Index(fields=["usuario", "ip", "fecha"], name="intento_usuario_ip_fecha")]

    def __str__(self):
        return f"{self.usuario} · {self.ip} · {self.fecha:%Y-%m-%d %H:%M}"
