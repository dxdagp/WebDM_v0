from django.apps import AppConfig


class CartasConfig(AppConfig):
    """Cartas petición y tabla de dotaciones ZMMR109 (diseño aprobado por Dave, 14-dic-2026)."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "cartas"
    verbose_name = "Cartas petición"
