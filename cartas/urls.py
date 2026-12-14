from django.urls import path

from . import views

app_name = "cartas"

urlpatterns = [
    path("", views.lista, name="lista"),
    path("registrar/", views.registrar, name="registrar"),
    path("buscar/", views.buscar, name="buscar"),
    path("<int:pk>/", views.detalle, name="detalle"),
    path("<int:pk>/rechazar/", views.rechazar, name="rechazar"),
    path("exportar/", views.exportar_sap, name="exportar"),
    path("acciones/", views.acciones, name="acciones"),
    path("dotacion/", views.dotacion, name="dotacion"),
    path("dotacion/<int:pk>/", views.historial, name="historial"),
    path("dotacion/importar/", views.importar_txt, name="importar"),
]
