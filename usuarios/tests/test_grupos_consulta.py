"""Grupos (roles) editables desde el panel con casillas de permisos (Dave, 4-dic-2026)."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.test import TestCase
from django.urls import reverse

from usuarios.permisos import roles_de


def perm(codename):
    return Permission.objects.get(codename=codename)


class GruposEditablesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.admin_rol = User.objects.create_user("lucia", password="clave-segura-123")
        cls.admin_rol.groups.add(Group.objects.get(name="ADMIN"))
        cls.luis = User.objects.create_user("luis", password="clave-segura-123")

    def setUp(self):
        self.client.force_login(self.admin_rol)

    def _menu(self, usuario):
        self.client.force_login(usuario)
        r = self.client.get(reverse("inicio"))
        return [op["etiqueta"] for ops in r.context["menu_grupos"].values() for op in ops]

    def test_roles_actuales_conservan_lo_que_hacian(self):
        casos = {
            "SOL_MAT": {"SOL", "SOL_MAT", "SOL_SER", "CAT_MAT", "CAT_SER"},
            "VAL_MAT": {"SOL", "SOL_MAT", "SOL_SER", "VAL_MAT", "CAT_MAT", "CAT_SER"},
            "DM": {"DM", "IMPORTAR", "CAT_MAT", "CAT_SER"},
            "ADMIN": {"ADMIN", "IMPORTAR", "CAT_MAT", "CAT_SER"},
            "CONSULTA": {"CAT_MAT", "CAT_SER"},
        }
        for nombre, esperado in casos.items():
            u = get_user_model().objects.create_user(f"u_{nombre}", password="x")
            u.groups.add(Group.objects.get(name=nombre))
            self.assertEqual(roles_de(u), esperado, nombre)

    def test_ficha_ofrece_solo_las_casillas_de_webdm(self):
        r = self.client.get(reverse("admin:auth_group_add"))
        opciones = list(r.context["adminform"].form.fields["permissions"].queryset.values_list("codename", flat=True))
        self.assertEqual(opciones, [
            "solicitar_materiales", "solicitar_servicios", "validar", "terminar",
            "ver_catalogo_materiales", "ver_catalogo_servicios", "importar_catalogo", "administrar",
        ])

    def test_admin_crea_grupo_y_el_menu_lo_respeta(self):
        r = self.client.post(reverse("admin:auth_group_add"), {
            "name": "Solo servicios", "permissions": [perm("solicitar_servicios").pk, perm("ver_catalogo_servicios").pk]})
        self.assertEqual(r.status_code, 302)
        self.luis.groups.add(Group.objects.get(name="Solo servicios"))
        self.assertEqual(self._menu(self.luis), [
            "Pendientes de mi atención", "Mis solicitudes", "Crear servicios", "Modificar servicios",
            "Catálogo de servicios",
        ])
        self.assertEqual(self.client.get(reverse("solicitudes:nueva_aser")).status_code, 200)
        self.assertEqual(self.client.get(reverse("solicitudes:nueva_amat")).status_code, 403)
        self.assertEqual(self.client.get(reverse("catalogo_sap:consulta")).status_code, 403)

    def test_el_nombre_no_importa_solo_las_casillas(self):
        val = Group.objects.get(name="VAL_MAT")
        val.name = "Validadores Norte"
        val.save()
        self.luis.groups.add(val)
        self.assertIn("VAL_MAT", roles_de(self.luis))

    def test_casilla_administrar_da_y_quita_el_panel(self):
        g = Group.objects.create(name="Mesa de ayuda")
        self.luis.groups.add(g)
        g.permissions.add(perm("administrar"))
        self.luis.refresh_from_db()
        self.assertTrue(self.luis.is_staff)
        self.client.force_login(self.luis)
        self.assertEqual(self.client.get(reverse("admin:usuarios_usuario_changelist")).status_code, 200)
        g.permissions.remove(perm("administrar"))
        self.luis.refresh_from_db()
        self.assertFalse(self.luis.is_staff)

    def test_grupo_con_usuarios_no_se_elimina(self):
        g = Group.objects.create(name="Temporal")
        self.luis.groups.add(g)
        r = self.client.post(reverse("admin:auth_group_delete", args=[g.pk]), {"post": "yes"})
        self.assertRedirects(r, reverse("admin:auth_group_change", args=[g.pk]))
        self.assertTrue(Group.objects.filter(pk=g.pk).exists())
        self.luis.groups.remove(g)
        self.client.post(reverse("admin:auth_group_delete", args=[g.pk]), {"post": "yes"})
        self.assertFalse(Group.objects.filter(pk=g.pk).exists())

    def test_editar_casillas_conserva_otros_permisos(self):
        g = Group.objects.create(name="Mixto")
        otro = Permission.objects.get(codename="view_centro")
        g.permissions.add(otro)
        self.client.post(reverse("admin:auth_group_change", args=[g.pk]),
                         {"name": "Mixto", "permissions": [perm("validar").pk]})
        self.assertCountEqual(g.permissions.values_list("codename", flat=True), ["view_centro", "validar"])
