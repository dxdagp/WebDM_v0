"""Alta de materiales y servicios a mano en Administración (pedido de Dave, 1-dic-2026).

Origen ADMIN y folio "ADMIN" se ponen solos; el historial anota el alta como creada por administrador.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from catalogo_sap.models import HistorialMaterial, MaterialSAP
from solicitudes.tests.datos import crear_catalogos, crear_usuario

# Formularios vacíos de los inlines (Centros e Historial) que el admin espera en el POST.
INLINES_VACIOS = {f"{p}-{k}": v for p in ("centros", "historial") for k, v in
                  (("TOTAL_FORMS", "0"), ("INITIAL_FORMS", "0"), ("MIN_NUM_FORMS", "0"), ("MAX_NUM_FORMS", "1000"))}


class AltaAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.c = crear_catalogos()
        cls.sol = crear_usuario("sol", "SOL_MAT", centros=[cls.c["mttu"]])
        cls.admin = get_user_model().objects.create_superuser("admin", "", "clave-de-prueba-123")

    def setUp(self):
        self.client.force_login(self.admin)

    def test_formulario_sin_datos_de_origen_y_en_dos_columnas(self):
        html = self.client.get(reverse("admin:catalogo_sap_materialcatalogo_add")).content.decode()
        for campo in ("origen", "folio_origen", "partida_origen", "importacion"):
            self.assertNotIn(f'name="{campo}"', html)
        self.assertIn("Solicitado por", html)
        self.assertNotIn("Creado por:", html)
        # Sin iconos para editar / agregar / eliminar / ver usuarios junto a "Solicitado por".
        for accion in ("change_", "add_", "delete_", "view_"):
            self.assertNotIn(f'id="{accion}id_creado_por"', html)
        self.assertEqual(html.count("wd-columna"), 2)  # Datos generales | Tipo de unidad

    def test_alta_de_material_con_dos_centros(self):
        datos = {"codigo": "500001", "descripcion": "BALATA", "tipo_material": "ZRA", "umb": "PZA", "marca": "NISSAN",
                 "creado_por": self.sol.pk, **INLINES_VACIOS,
                 "centros-TOTAL_FORMS": "2", "centros-0-centro": self.c["mttu"].pk, "centros-1-centro": self.c["meix"].pk}
        r = self.client.post(reverse("admin:catalogo_sap_materialcatalogo_add"), datos)
        self.assertEqual(r.status_code, 302, r.content.decode()[:3000])
        m = MaterialSAP.objects.get(codigo="500001", es_servicio=False)
        self.assertEqual((m.origen, m.folio_origen, m.creado_por), ("ADMIN", "ADMIN", self.sol))
        movs = list(HistorialMaterial.objects.filter(material=m).order_by("id").values_list(
            "tipo", "origen", "folio", "centro", "solicitante", "usuario"))
        self.assertEqual(movs, [("ALTA", "ADMIN", "ADMIN", self.c["mttu"].codigo, self.sol.pk, self.admin.pk),
                                ("AMPLIACION", "ADMIN", "ADMIN", self.c["meix"].codigo, self.sol.pk, self.admin.pk)])

    def test_servicio_sin_iconos_de_usuario(self):
        html = self.client.get(reverse("admin:catalogo_sap_serviciocatalogo_add")).content.decode()
        self.assertIn("Solicitado por", html)
        for accion in ("change_", "add_", "delete_", "view_"):
            self.assertNotIn(f'id="{accion}id_creado_por"', html)

    def test_alta_de_servicio(self):
        datos = {"codigo": "900001", "descripcion": "LAVADO", "tipo_material": "ZSA", "creado_por": self.sol.pk,
                 **INLINES_VACIOS}
        r = self.client.post(reverse("admin:catalogo_sap_serviciocatalogo_add"), datos)
        self.assertEqual(r.status_code, 302, r.content.decode()[:3000])
        s = MaterialSAP.objects.get(codigo="900001", es_servicio=True)
        self.assertEqual((s.origen, s.folio_origen), ("ADMIN", "ADMIN"))
        self.assertEqual(list(s.historial.values_list("tipo", "origen", "centro")), [("ALTA", "ADMIN", "")])
        # Al editar, el origen se ve pero no se captura.
        html = self.client.get(reverse("admin:catalogo_sap_serviciocatalogo_change", args=[s.pk])).content.decode()
        self.assertIn("Creado por administrador", html)
        self.assertNotIn('name="origen"', html)
