"""Modificación masiva directa al catálogo, solo DM y ADMIN (pedido de Dave, 30-nov-2026)."""

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from catalogo_sap.models import HistorialMaterial, MaterialCentro, MaterialSAP
from catalogos.models import GrupoArticulos, GrupoCompras
from solicitudes.tests.datos import crear_catalogos, crear_usuario

URL_MAT = reverse("catalogo_sap:masiva_materiales")
URL_SER = reverse("catalogo_sap:masiva_servicios")


def tabla(*renglones):
    return "\n".join("\t".join(r) for r in renglones)


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.c = c = crear_catalogos()  # MTTU (G01, RC01), MEIX (RC01); GA1; ubicación MOTOR
        GrupoArticulos.objects.create(codigo="GA2", descripcion="Frenos")
        GrupoCompras.objects.create(centro=c["mttu"], codigo="G02")
        cls.dm = crear_usuario("dm", "DM")
        cls.admin = crear_usuario("admin", "ADMIN")
        cls.val = crear_usuario("val", "VAL_MAT", centros=[c["mttu"]])
        cls.m1 = MaterialSAP.objects.create(codigo="310001", descripcion="BALATA", tipo_material="ZRA", marca="FORD",
                                            grupo_articulos="GA1", origen="IMPORT", creado_por=cls.dm)
        cls.m2 = MaterialSAP.objects.create(codigo="310002", descripcion="FILTRO", tipo_material="ZRA",
                                            grupo_articulos="GA1", origen="IMPORT", creado_por=cls.dm)
        MaterialCentro.objects.create(material=cls.m1, centro=c["mttu"], grupo_compras="G01", almacen="RC01")
        cls.s1 = MaterialSAP.objects.create(codigo="310001", descripcion="MANO DE OBRA", tipo_material="ZSA",
                                            grupo_articulos="GA1", es_servicio=True, origen="IMPORT", creado_por=cls.dm)

    def ejecutar(self, texto, url=URL_MAT, usuario=None):
        self.client.force_login(usuario or self.dm)
        return self.client.post(url, {"tabla": texto})


class PermisosTests(Base):
    def test_solo_dm_y_admin(self):
        self.client.force_login(self.val)
        self.assertEqual(self.client.get(URL_MAT).status_code, 403)
        self.assertEqual(self.client.get(URL_SER).status_code, 403)
        for usuario in (self.dm, self.admin):
            self.client.force_login(usuario)
            r = self.client.get(URL_MAT)
            self.assertContains(r, "Modificación masiva de materiales")
            self.assertContains(r, URL_SER)  # la opción del menú de servicios


class AplicarTests(Base):
    def test_aplica_varios_datos_con_historial_y_txt(self):
        r = self.ejecutar(tabla(
            ["Material", "Centro", "Descripción técnica", "Marca", "Año Modelo", "Grupo de compras"],
            ["310001", "MTTU", "balata trasera", "nissán", "2024", "g02"],
            ["310002", "", "", "", "2020", ""],
        ))
        self.assertContains(r, "<strong>5</strong> cambio(s) aplicado(s)")
        self.m1.refresh_from_db()
        self.assertEqual((self.m1.descripcion, self.m1.marca, self.m1.anio_modelo), ("BALATA TRASERA", "NISSAN", "2024"))
        self.assertEqual(MaterialCentro.objects.get(material=self.m1).grupo_compras, "G02")
        h = HistorialMaterial.objects.get(material=self.m1, campo="Marca")
        self.assertEqual((h.tipo, h.folio, h.usuario, h.antes, h.despues), ("MODIFICACION", "MASIVA", self.dm, "FORD", "NISSAN"))
        self.assertEqual(HistorialMaterial.objects.get(campo="Grupo de compras").centro, "MTTU")
        self.assertContains(r, 'download="Mod_Mat.txt"')

    def test_sin_encabezado_usa_el_orden_del_txt(self):
        self.ejecutar(tabla(["310002", "", "AMORTIGUADOR"]))
        self.m2.refresh_from_db()
        self.assertEqual(self.m2.descripcion, "AMORTIGUADOR")

    def test_mismo_valor_no_es_error_ni_cambio(self):
        r = self.ejecutar(tabla(["Material", "Marca"], ["310001", "ford"]))
        self.assertContains(r, "No hubo nada que cambiar")
        self.assertFalse(HistorialMaterial.objects.exists())

    def test_servicios_solo_su_catalogo(self):
        r = self.ejecutar(tabla(["Servicio", "Descripción técnica", "Grupo de artículos"], ["310001", "Mano de obra frenos", "GA2"]),
                          url=URL_SER)
        self.assertContains(r, "<strong>2</strong> cambio(s)")
        self.s1.refresh_from_db()
        self.m1.refresh_from_db()
        self.assertEqual((self.s1.descripcion, self.s1.grupo_articulos), ("MANO DE OBRA FRENOS", "GA2"))
        self.assertEqual(self.m1.descripcion, "BALATA")  # el material con el mismo código no se toca
        r = self.ejecutar(tabla(["Servicio", "Marca"], ["310001", "X"]), url=URL_SER)
        self.assertContains(r, "Columna desconocida")

    def test_archivo_txt(self):
        self.client.force_login(self.admin)
        archivo = SimpleUploadedFile("mod.txt", "Material\tMarca\r\n310002\tTOYOTA\r\n".encode("utf-8-sig"))
        self.client.post(URL_MAT, {"archivo": archivo, "tabla": ""})
        self.m2.refresh_from_db()
        self.assertEqual(self.m2.marca, "TOYOTA")


class ErroresTests(Base):
    def test_un_error_no_aplica_nada(self):
        r = self.ejecutar(tabla(
            ["Material", "Centro", "Marca", "Grupo de artículos", "Almacén", "Año Modelo"],
            ["310001", "", "NISSAN", "", "", ""],      # bueno
            ["999999", "", "NISSAN", "", "", ""],      # no existe
            ["310002", "", "", "GA9", "", ""],         # grupo inválido
            ["310002", "", "", "", "RC01", ""],        # dato por Centro sin Centro
            ["310002", "MEIX", "", "", "RC01", ""],    # no existe en ese Centro
            ["310002", "", "", "", "", "20A4"],        # año
            ["310001", "", "TOYOTA", "", "", ""],      # mismo dato dos veces
            ["310002", "", "", "", "", ""],            # sin datos
        ))
        for texto in ["No existe en el catálogo de materiales", "No existe en el catálogo de grupo de artículos",
                      "Almacén: necesita Centro", "el material no existe en MEIX", "un rango (2021-2026)", "ya viene en la línea 2",
                      "No trae ningún dato", "No se aplicó nada: 7 error(es)"]:
            self.assertContains(r, texto)
        self.m1.refresh_from_db()
        self.assertEqual(self.m1.marca, "FORD")
        self.assertFalse(HistorialMaterial.objects.exists())
        self.assertNotContains(r, "valor anterior")

    def test_columna_desconocida_o_vacio(self):
        self.assertContains(self.ejecutar(tabla(["Material", "Planta"], ["310001", "ZB"])), "Columna desconocida: «Planta»")
        r = self.ejecutar(tabla(["Servicio", "Status"], ["310001", "ZB"]), url=URL_SER)
        self.assertContains(r, "Columna desconocida: «Status»")  # servicios no tienen Status
        self.assertContains(self.ejecutar(""), "No hay renglones")


class StatusBorradoTests(Base):
    """Status (por Centro) y Petición de borrado (del material); el Centro solo es la llave (Dave, 30-nov-2026)."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        MaterialCentro.objects.create(material=cls.m1, centro=cls.c["meix"])

    def status(self):
        return dict(MaterialCentro.objects.filter(material=self.m1).values_list("centro__codigo", "status"))

    def test_status_en_un_centro_y_borrado(self):
        r = self.ejecutar(tabla(["Material", "Centro", "Status", "Petición de borrado"], ["310001", "MEIX", "zb", "x"]))
        self.assertContains(r, "<strong>2</strong> cambio(s)")
        self.assertEqual(self.status(), {"MTTU": "", "MEIX": "ZB"})
        self.m1.refresh_from_db()
        self.assertEqual(self.m1.peticion_borrado, "X")
        h = HistorialMaterial.objects.get(campo="Status")
        self.assertEqual((h.tipo, h.centro, h.antes, h.despues, h.folio), ("STATUS", "MEIX", "", "ZB", "MASIVA"))
        self.assertTrue(HistorialMaterial.objects.filter(campo="Petición de borrado", centro="").exists())

    def test_centro_vacio_bloquea_todos_y_libre_desbloquea(self):
        self.ejecutar(tabla(["Material", "Status"], ["310001", "ZB"]))
        self.assertEqual(self.status(), {"MTTU": "ZB", "MEIX": "ZB"})
        r = self.ejecutar(tabla(["Material", "Centro", "Status"], ["310001", "MTTU", "LIBRE"]))
        self.assertContains(r, "LIBRE")  # el TXT lleva LIBRE para el desbloqueo
        self.assertEqual(self.status(), {"MTTU": "", "MEIX": "ZB"})

    def test_errores_de_status(self):
        r = self.ejecutar(tabla(["Material", "Centro", "Status", "Petición de borrado"],
                                ["310001", "", "ZX", ""], ["310002", "", "ZB", ""], ["310002", "", "", "S"],
                                ["310001", "MTTU", "ZB", ""], ["310001", "", "LIBRE", ""]))
        for texto in ["Status «ZX»: escribe ZB o LIBRE", "el material no tiene Centros", "escribe X o LIBRE",
                      "Status en MTTU: ya viene en la línea 5"]:
            self.assertContains(r, texto)
        self.assertEqual(self.status(), {"MTTU": "", "MEIX": ""})
