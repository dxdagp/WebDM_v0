"""Panel: ADMIN mantiene los catálogos de combustibles y de motivos de carta (se desactivan, no se borran)."""

from django.contrib import admin

from . import models


@admin.register(models.Combustible)
class CombustibleAdmin(admin.ModelAdmin):
    list_display = ("codigo", "descripcion", "activo")
    list_filter = ("activo",)
    search_fields = ("codigo", "descripcion")


@admin.register(models.Motivo)
class MotivoAdmin(admin.ModelAdmin):
    list_display = ("nombre", "activo")
    list_filter = ("activo",)
    search_fields = ("nombre",)
