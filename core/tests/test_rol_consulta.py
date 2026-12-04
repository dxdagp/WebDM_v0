"""Rol CONSULTA: solo ve los catálogos de materiales y servicios (Dave, 4-dic-2026)."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse


class RolConsultaTests(TestCase):
    def setUp(self):
        self.usuario = get_user_model().objects.create_user(username="luis", password="clave-segura-123")
        self.usuario.groups.add(Group.objects.get(name="CONSULTA"))  # lo crea la migración 0007
        self.client.login(username="luis", password="clave-segura-123")

    def test_menu_solo_muestra_los_catalogos(self):
        r = self.client.get(reverse("inicio"))
        etiquetas = [op["etiqueta"] for ops in r.context["menu_grupos"].values() for op in ops]
        self.assertEqual(etiquetas, ["Catálogo de materiales", "Catálogo de servicios"])

    def test_puede_consultar_los_catalogos(self):
        self.assertEqual(self.client.get(reverse("catalogo_sap:consulta")).status_code, 200)
        self.assertEqual(self.client.get(reverse("catalogo_sap:servicios")).status_code, 200)

    def test_no_puede_capturar_ni_importar_ni_entrar_al_panel(self):
        self.assertEqual(self.client.get(reverse("solicitudes:nueva_amat")).status_code, 403)
        self.assertEqual(self.client.get(reverse("solicitudes:pendientes")).status_code, 403)
        self.assertEqual(self.client.get(reverse("catalogo_sap:importar")).status_code, 403)
        self.assertNotEqual(self.client.get(reverse("admin:index")).status_code, 200)
