"""Pruebas del comando cargar_catalogos (carga masiva desde TXT/CSV de Excel)."""

import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import CommandError, call_command
from django.test import TestCase

from catalogos.models import Centro, GrupoArticulos, GrupoCompras


class CargarCatalogosTests(TestCase):
    def archivo(self, texto, codificacion="utf-8"):
        carpeta = Path(tempfile.mkdtemp())
        ruta = carpeta / "carga.txt"
        ruta.write_bytes(texto.encode(codificacion))
        return str(ruta)

    def cargar(self, catalogo, texto, codificacion="utf-8", **opciones):
        salida = StringIO()
        call_command("cargar_catalogos", catalogo, self.archivo(texto, codificacion),
                     stdout=salida, stderr=StringIO(), **opciones)
        return salida.getvalue()

    def test_centros_tabulado_cp1252_con_enie(self):
        salida = self.cargar("centros", "Centro\tNombre\tCeBe\nmttu\tMonterrey Peña\tCB01\n", "cp1252")
        centro = Centro.objects.get(codigo="MTTU")
        self.assertEqual(centro.nombre, "Monterrey Peña")
        self.assertEqual(centro.centro_beneficio, "CB01")
        self.assertIn("1 creados", salida)

    def test_actualiza_si_ya_existe(self):
        Centro.objects.create(codigo="MTTU", nombre="Viejo", centro_beneficio="X")
        salida = self.cargar("centros", "CENTRO,NOMBRE,CEBE\nMTTU,Nuevo,CB01\n")
        self.assertEqual(Centro.objects.get(codigo="MTTU").nombre, "Nuevo")
        self.assertIn("1 actualizados", salida)

    def test_grupos_articulos_utf16_y_csv_punto_y_coma(self):
        self.cargar("grupos_articulos", "CODIGO\tDESCRIPCION\nFRE01\tFrenos\n", "utf-16")
        self.cargar("grupos_articulos", "﻿CODIGO;DESCRIPCION\nmot01;Motor año\n")
        self.assertEqual(set(GrupoArticulos.objects.values_list("codigo", flat=True)), {"FRE01", "MOT01"})
        self.assertEqual(GrupoArticulos.objects.get(codigo="MOT01").descripcion, "Motor año")

    def test_un_error_no_guarda_nada(self):
        with self.assertRaises(CommandError):
            self.cargar("grupos_articulos", "CODIGO\tDESCRIPCION\nA1\tBien\nA2\t\nA1\tRepetido\n")
        self.assertEqual(GrupoArticulos.objects.count(), 0)

    def test_prueba_no_guarda(self):
        salida = self.cargar("grupos_articulos", "CODIGO\tDESCRIPCION\nA1\tUno\n", prueba=True)
        self.assertIn("se crearían 1", salida)
        self.assertEqual(GrupoArticulos.objects.count(), 0)

    def test_grupos_compras_centro_inexistente(self):
        with self.assertRaises(CommandError):
            self.cargar("grupos_compras", "CENTRO\tCODIGO\tDESCRIPCION\tPREDETERMINADO\nZZZZ\tG01\t\tX\n")

    def test_grupos_compras_cambia_predeterminado(self):
        mttu = Centro.objects.create(codigo="MTTU", nombre="M", centro_beneficio="CB")
        GrupoCompras.objects.create(centro=mttu, codigo="G01", predeterminado=True)
        self.cargar("grupos_compras", "CENTRO\tCODIGO\tDESCRIPCION\tPREDETERMINADO\nMTTU\tG02\tNuevo\tX\nMTTU\tG03\t\t\n")
        self.assertEqual(GrupoCompras.objects.get(predeterminado=True).codigo, "G02")
        self.assertEqual(GrupoCompras.objects.filter(centro=mttu).count(), 3)

    def test_grupos_compras_dos_predeterminados_es_error(self):
        Centro.objects.create(codigo="MTTU", nombre="M", centro_beneficio="CB")
        with self.assertRaises(CommandError):
            self.cargar("grupos_compras", "CENTRO\tCODIGO\tPREDETERMINADO\nMTTU\tG01\tX\nMTTU\tG02\tX\n")
        self.assertEqual(GrupoCompras.objects.count(), 0)
