"""Mapa de direcciones (URLs) de WebDM: qué vista atiende cada ruta."""

from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from core.views import inicio, respaldos
from usuarios.intentos import FormularioLogin, FormularioLoginAdmin
from usuarios.views import CambiarPassword

urlpatterns = [
    path("", inicio, name="inicio"),
    path("respaldos/", respaldos, name="respaldos"),
    path("solicitudes/", include("solicitudes.urls")),
    path("catalogo-sap/", include("catalogo_sap.urls")),
    path("cartas/", include("cartas.urls")),
    # Vistas de inicio y cierre de sesión que ya trae Django.
    # Con freno a la fuerza bruta: 5 fallos en 15 minutos bloquean (usuarios/intentos.py).
    path("login/", auth_views.LoginView.as_view(authentication_form=FormularioLogin), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("cuenta/contrasena/", CambiarPassword.as_view(), name="cambiar_password"),
    # Panel de administrador.
    path("admin/", admin.site.urls),
]

# Textos del panel de administrador.
admin.site.site_header = "WebDM · Administración"
admin.site.site_title = "WebDM"
admin.site.index_title = "Datos maestros"
# El panel tiene su propia pantalla de login: lleva el mismo freno que la del portal.
admin.site.login_form = FormularioLoginAdmin
