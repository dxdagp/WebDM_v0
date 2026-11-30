"""Pantalla Respaldos (fase 5, Dave 30-nov-2026): información general de cada respaldo, solo ADMIN."""

import tempfile
import time
from datetime import timedelta
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core import respaldos
from core.models import RegistroRespaldo
from solicitudes.tests.datos import crear_usuario


def registro(horas_atras=1, resultado="OK", **extra):
    inicio = timezone.now() - timedelta(hours=horas_atras)
    return RegistroRespaldo.objects.create(inicio=inicio, fin=inicio + timedelta(seconds=8), resultado=resultado, **extra)


class ComandoTests(TestCase):
    def test_registra_ok_con_tamanos(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d, "webdm.dump")
            base.write_bytes(b"x" * 1500)
            call_command("registrar_respaldo", "--inicio", str(int(time.time()) - 5), "--resultado", "OK",
                         "--base", str(base), "--imagenes", str(Path(d, "no-existe.tar.gz")), stdout=open("/dev/null", "w"))
        r = RegistroRespaldo.objects.get()
        self.assertEqual((r.resultado, r.tamano_base, r.tamano_imagenes), ("OK", 1500, None))
        self.assertGreaterEqual(r.duracion, 4)

    def test_imagenes_es_carpeta_suma_todo_lo_de_adentro(self):
        # La copia de imágenes es incremental: una carpeta con subcarpetas imagenes/AAAA/MM/.
        with tempfile.TemporaryDirectory() as d:
            sub = Path(d, "imagenes", "2026", "11")
            sub.mkdir(parents=True)
            Path(sub, "a.webp").write_bytes(b"x" * 300)
            Path(sub, "b.webp").write_bytes(b"x" * 700)
            call_command("registrar_respaldo", "--inicio", str(int(time.time())), "--resultado", "OK",
                         "--imagenes", d, stdout=open("/dev/null", "w"))
        self.assertEqual(RegistroRespaldo.objects.get().tamano_imagenes, 1000)

    def test_registra_error_con_motivo(self):
        call_command("registrar_respaldo", "--inicio", str(int(time.time())), "--resultado", "ERROR",
                     "--motivo", "pg_dump: error: password authentication failed", stdout=open("/dev/null", "w"))
        r = RegistroRespaldo.objects.get()
        self.assertEqual(r.resultado, "ERROR")
        self.assertIn("password", r.motivo)


class AlertaTests(TestCase):
    def test_sin_registros(self):
        self.assertIn("Todavía no hay", respaldos.alerta())

    def test_ultimo_ok_reciente_no_avisa(self):
        registro(horas_atras=30, resultado="ERROR")
        registro(horas_atras=2)
        self.assertIsNone(respaldos.alerta())

    def test_ultimo_con_error_avisa(self):
        registro(horas_atras=25)
        registro(horas_atras=1, resultado="ERROR")
        self.assertIn("falló", respaldos.alerta())

    def test_mas_de_26_horas_avisa(self):
        registro(horas_atras=27)
        self.assertIn("más de 26 horas", respaldos.alerta())


class PantallaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = crear_usuario("admin1", "ADMIN")
        cls.sol = crear_usuario("sol1", "SOL_MAT")

    def test_admin_ve_la_tabla_y_el_menu(self):
        registro(tamano_base=2 * 1024 * 1024, tamano_imagenes=None)
        registro(horas_atras=3, resultado="ERROR", motivo="disco lleno")
        self.client.force_login(self.admin)
        r = self.client.get(reverse("respaldos"))
        self.assertContains(r, "2.0\xa0MB")
        self.assertContains(r, "disco lleno")
        self.assertContains(r, 'href="/respaldos/"')  # opción del menú lateral

    def test_otros_roles_no_entran_ni_ven_el_menu(self):
        self.client.force_login(self.sol)
        self.assertEqual(self.client.get(reverse("respaldos")).status_code, 403)
        self.assertNotContains(self.client.get(reverse("inicio")), "/respaldos/")

    def test_aviso_en_inicio_solo_para_admin(self):
        registro(horas_atras=1, resultado="ERROR")
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("inicio")), "falló")
        self.client.force_login(self.sol)
        self.assertNotContains(self.client.get(reverse("inicio")), "falló")
