"""Status (ZB) por Centro y Petición de borrado por material en el catálogo (pedido de Dave, 30-nov-2026)."""

from io import BytesIO

from django.test import TestCase
from django.urls import reverse

from catalogo_sap.importar import importar
from catalogo_sap.models import HistorialMaterial, MaterialCentro, MaterialSAP
from solicitudes.tests.datos import crear_usuario

from .test_importar import catalogos_para_importar

CABECERA = ("CODIGO_SAP\tDESCRIPCION\tCENTRO\tTIPO_MATERIAL\tUMB\tGRUPO_COMPRAS\tGRUPO_ARTICULOS"
            "\tCATEGORIA_VALORACION\tCEBE\tALMACEN\tSTATUS\tPETICION_BORRADO")


def archivo(*renglones, cabecera=CABECERA):
    """Cada renglón: (código, Centro, status, petición de borrado). Lo demás es válido en WebDM."""
    lineas = [cabecera]
    for codigo, centro, status, borrado in renglones:
        datos = [codigo, "BALATA", centro, "ZRA", "PZA", "G01", "GA1", "CV1", f"CEBE-{centro}", "RC01", status, borrado]
        lineas.append("\t".join(datos[:len(cabecera.split("\t"))]))
    return BytesIO("\n".join(lineas).encode())


class ImportarStatusTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.c = catalogos_para_importar()
        cls.dm = crear_usuario("dm", "DM")

    def importa(self, *renglones, **kw):
        return importar(archivo(*renglones, **kw), "sap.txt", self.dm)

    def test_nuevo_trae_status_y_borrado(self):
        imp = self.importa(("310001", "MTTU", "ZB", "X"), ("310001", "MEIX", "", "X"))
        self.assertEqual((imp.importados, imp.errores), (2, 0))
        m = MaterialSAP.objects.get()
        self.assertEqual(m.peticion_borrado, "X")
        self.assertEqual(dict(m.centros.values_list("centro__codigo", "status")), {"MTTU": "ZB", "MEIX": ""})

    def test_valores_no_validos(self):
        imp = self.importa(("310001", "MTTU", "ZX", ""), ("310002", "MTTU", "", "S"))
        mensajes = list(imp.detalle_errores.values_list("mensaje", flat=True))
        self.assertIn("Status ZX no válido: debe ser ZB (bloqueado) o vacío (desbloqueado).", mensajes)
        self.assertIn("Petición de borrado S no válida: debe ser X o vacío.", mensajes)

    def test_borrado_distinto_en_el_mismo_codigo_no_sube_ninguno(self):
        imp = self.importa(("310001", "MTTU", "", "X"), ("310001", "MEIX", "", ""))
        self.assertEqual((imp.importados, imp.errores), (0, 2))

    def test_reimportar_actualiza_status_y_borrado_con_historial(self):
        self.importa(("310001", "MTTU", "", ""), ("310001", "MEIX", "", ""))
        imp = self.importa(("310001", "MTTU", "ZB", "X"), ("310001", "MEIX", "", "X"))
        self.assertEqual((imp.importados, imp.actualizados, imp.sin_cambios, imp.errores), (0, 1, 1, 0))
        # MTTU cambió su Status y, con él, la Petición de borrado del material; MEIX ya no trae nada nuevo.
        m = MaterialSAP.objects.get()
        self.assertEqual(m.peticion_borrado, "X")
        self.assertEqual(MaterialCentro.objects.get(centro__codigo="MTTU").status, "ZB")
        cambios = set(HistorialMaterial.objects.filter(tipo="STATUS").values_list("centro", "campo", "antes", "despues"))
        self.assertEqual(cambios, {("MTTU", "Status", "", "ZB"), ("", "Petición de borrado", "", "X")})
        imp = self.importa(("310001", "MTTU", "ZB", "X"))
        self.assertEqual((imp.actualizados, imp.sin_cambios, imp.errores), (0, 1, 0))

    def test_sin_las_columnas_no_se_tocan(self):
        # Sin STATUS ni PETICION_BORRADO en el archivo, esos datos se quedan como están.
        self.importa(("310001", "MTTU", "ZB", "X"))
        cabecera = CABECERA.rsplit("\tSTATUS", 1)[0]
        imp = self.importa(("310001", "MTTU", "", ""), cabecera=cabecera)
        self.assertEqual((imp.importados, imp.actualizados, imp.sin_cambios, imp.errores), (0, 0, 1, 0))
        self.assertEqual(MaterialCentro.objects.get().status, "ZB")
        self.assertEqual(MaterialSAP.objects.get().peticion_borrado, "X")


class PantallasTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.c = catalogos_para_importar()
        cls.admin = crear_usuario("admin1", "ADMIN")
        cls.dm = crear_usuario("dm", "DM")
        importar(archivo(("310001", "MTTU", "ZB", ""), ("310002", "MEIX", "", "X")), "sap.txt", cls.dm)
        cls.m = MaterialSAP.objects.get(codigo="310001")

    def test_consulta_filtra_y_muestra_columnas(self):
        self.client.force_login(self.dm)
        url = reverse("catalogo_sap:consulta")
        r = self.client.get(url, {"buscar": 1, "status": "ZB"})
        self.assertContains(r, "Petición de borrado")
        self.assertContains(r, "310001")
        self.assertNotContains(r, "310002")
        r = self.client.get(url, {"buscar": 1, "borrado": "X"})
        self.assertContains(r, "310002")
        self.assertNotContains(r, ">310001<")
        texto = b"".join(self.client.get(url, {"exportar": "txt", "status": "LIBRE"}).streaming_content).decode()
        self.assertIn("Status\tPetición de borrado", texto)
        self.assertIn("310002", texto)

    def test_solo_admin_cambia_la_peticion_de_borrado(self):
        url = reverse("catalogo_sap:peticion_borrado", args=[self.m.pk])
        self.client.force_login(self.dm)
        self.assertEqual(self.client.post(url, {"peticion_borrado": "X"}).status_code, 403)
        self.assertNotContains(self.client.get(reverse("catalogo_sap:material", args=[self.m.pk])), url)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("catalogo_sap:material", args=[self.m.pk])), url)
        self.client.post(url, {"peticion_borrado": "X"})
        self.m.refresh_from_db()
        self.assertEqual(self.m.peticion_borrado, "X")
        h = HistorialMaterial.objects.get(material=self.m, campo="Petición de borrado")
        self.assertEqual((h.antes, h.despues, h.usuario), ("", "X", self.admin))
