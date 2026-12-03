"""Las ligas a estáticos llevan ?v=<fecha> para que el navegador no use un JS viejo (3-dic-2026)."""

import os
import tempfile

from django.test import SimpleTestCase

from core.estaticos import EstaticosConVersion


class EstaticosConVersionTests(SimpleTestCase):
    def test_con_y_sin_archivo(self):
        with tempfile.TemporaryDirectory() as carpeta:
            os.makedirs(os.path.join(carpeta, "js"))
            ruta = os.path.join(carpeta, "js", "a.js")
            open(ruta, "w").close()
            os.utime(ruta, (1000, 1000))
            almacen = EstaticosConVersion(location=carpeta, base_url="/static/")
            self.assertEqual(almacen.url("js/a.js"), "/static/js/a.js?v=1000")
            # Si no existe (desarrollo sin collectstatic), la liga queda como siempre.
            self.assertEqual(almacen.url("js/no.js"), "/static/js/no.js")
