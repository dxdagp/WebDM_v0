"""Grupos de consulta creados por ADMIN en el panel (Dave, 4-dic-2026)."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.test import TestCase
from django.urls import reverse


class GruposConsultaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.admin_rol = User.objects.create_user("lucia", password="clave-segura-123")
        cls.admin_rol.groups.add(Group.objects.get(name="ADMIN"))
        cls.luis = User.objects.create_user("luis", password="clave-segura-123")

    def setUp(self):
        self.client.force_login(self.admin_rol)

    def _perm(self, codename):
        return Permission.objects.get(content_type__app_label="catalogo_sap", codename=codename)

    def test_admin_crea_grupo_y_el_menu_muestra_solo_su_pantalla(self):
        r = self.client.post(reverse("admin:auth_group_add"), {
            "name": "CONSULTA_SERVICIOS", "permissions": [self._perm("ver_catalogo_servicios").pk]})
        self.assertEqual(r.status_code, 302)
        self.luis.groups.add(Group.objects.get(name="CONSULTA_SERVICIOS"))
        self.client.force_login(self.luis)
        r = self.client.get(reverse("inicio"))
        etiquetas = [op["etiqueta"] for ops in r.context["menu_grupos"].values() for op in ops]
        self.assertEqual(etiquetas, ["Catálogo de servicios"])
        self.assertFalse(get_user_model().objects.get(pk=self.luis.pk).is_staff)

    def test_ficha_solo_ofrece_permisos_de_pantalla(self):
        r = self.client.get(reverse("admin:auth_group_add"))
        opciones = list(r.context["adminform"].form.fields["permissions"].queryset.values_list("codename", flat=True))
        self.assertCountEqual(opciones, ["ver_catalogo_materiales", "ver_catalogo_servicios"])

    def test_roles_fijos_en_solo_lectura_y_nombre_reservado(self):
        admin = Group.objects.get(name="ADMIN")
        antes = admin.permissions.count()
        self.client.post(reverse("admin:auth_group_change", args=[admin.pk]), {"name": "ADMIN", "permissions": []})
        self.assertEqual(admin.permissions.count(), antes)  # no se pudo vaciar
        r = self.client.post(reverse("admin:auth_group_add"), {"name": "dm", "permissions": []})
        self.assertContains(r, "Ese nombre es de un rol fijo")

    def test_no_se_eliminan_grupos(self):
        g = Group.objects.create(name="CONSULTA_X")
        r = self.client.post(reverse("admin:auth_group_delete", args=[g.pk]), {"post": "yes"})
        self.assertEqual(r.status_code, 403)
        self.assertTrue(Group.objects.filter(pk=g.pk).exists())

    def test_rol_fijo_muestra_sus_pantallas_del_menu(self):
        dm = Group.objects.get(name="DM")
        r = self.client.get(reverse("admin:auth_group_change", args=[dm.pk]))
        self.assertContains(r, "Pendientes de mi atención")
        self.assertContains(r, "Importar catálogo SAP")
        self.assertNotContains(r, "Crear materiales")
