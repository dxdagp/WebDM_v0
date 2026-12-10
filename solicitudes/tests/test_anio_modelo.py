"""Año modelo: un año o un rango "2021-2026" (pedido de Dave, 10-dic-2026)."""

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from catalogo_sap.models import MaterialSAP
from catalogo_sap.tests.test_masiva import Base as BaseMasiva, tabla
from solicitudes.models import DetalleAlta, Partida
from solicitudes.normalizar import anio_modelo

from .test_captura_amat import BaseCaptura
from .test_modificacion import Base as BaseMod


class NormalizarTests(SimpleTestCase):
    def test_validos(self):
        casos = {
            "2024": "2024", " 2024 ": "2024", "": "",
            "2021-2026": "2021-2026", "2021 - 2026": "2021-2026", "2021 -2026": "2021-2026",
            "2021–2026": "2021-2026",  # guion largo (lo pone Word o Excel)
            "2024-2024": "2024",       # rango de un solo año
        }
        for entrada, esperado in casos.items():
            with self.subTest(entrada=entrada):
                self.assertEqual(anio_modelo(entrada), (esperado, None))

    def test_invalidos(self):
        for entrada in ["20A4", "24", "1899", "2101", "2021-", "-2026", "2021-26", "2021-2024-2026", "2021/2026"]:
            with self.subTest(entrada=entrada):
                self.assertIsNotNone(anio_modelo(entrada)[1])

    def test_inicio_mayor_que_fin(self):
        self.assertEqual(anio_modelo("2026 - 2021"), ("2026-2021", "El año inicial (2026) es mayor que el final (2021)."))

    def test_campo_del_modelo_normaliza_y_valida(self):
        # Es lo que usa Administración (admin de Django) al guardar la ficha del material.
        campo = MaterialSAP._meta.get_field("anio_modelo")
        self.assertEqual(campo.clean("2021 - 2026", None), "2021-2026")
        with self.assertRaises(ValidationError):
            campo.clean("2026-2021", None)


class CapturaAmatTests(BaseCaptura):
    def test_rango_se_guarda_sin_espacios(self):
        self.post("guardar", self.fila(anio_modelo="2021 - 2026"))
        self.assertEqual(DetalleAlta.objects.get().anio_modelo, "2021-2026")

    def test_rango_al_reves_no_se_guarda(self):
        r = self.post("guardar", self.fila(anio_modelo="2026-2021"))
        self.assertContains(r, "es mayor que el final")
        self.assertFalse(DetalleAlta.objects.exists())


class ModificacionTests(BaseMod):
    def test_rango_en_modificacion(self):
        self.post(self.sol, "guardar", self.renglon(campo="ANIO_MODELO", valor="2021 - 2026"))
        self.assertEqual(Partida.objects.get().modificacion.valor_nuevo, "2021-2026")


class MasivaTests(BaseMasiva):
    def test_rango_en_masiva(self):
        r = self.ejecutar(tabla(["Material", "Año Modelo"], ["310001", "2021 - 2026"], ["310002", "2026-2021"]))
        self.assertContains(r, "es mayor que el final")  # un error: no se aplica nada
        self.ejecutar(tabla(["Material", "Año Modelo"], ["310001", "2021 - 2026"]))
        self.m1.refresh_from_db()
        self.assertEqual(self.m1.anio_modelo, "2021-2026")
