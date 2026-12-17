"""Pruebas de Cartas petición y de la tabla de dotaciones ZMMR109 (fase C1)."""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from cartas import importar, reglas
from cartas.models import Carta, Combustible, Dotacion, HistorialDotacion, Motivo, PartidaCarta

DIAS_HABILES = {"lunes": True, "martes": True, "miercoles": True, "jueves": True, "viernes": True}


def renglon(**datos):
    base = {c: "" for c in reglas.CAMPOS_CAPTURA}
    base.update(datos)
    return reglas.Renglon(linea=1, datos=base)


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        Usuario = get_user_model()
        cls.dm = Usuario.objects.create_user("dm", password="clave-segura-123")
        cls.dm.groups.add(Group.objects.get(name="DM"))
        cls.magna = Combustible.objects.get(codigo="260073")  # lo crea la migración 0002
        cls.diesel = Combustible.objects.get(codigo="260072")
        cls.motivo = Motivo.objects.create(nombre="DESCANSO")

    def setUp(self):
        self.d1304 = Dotacion.objects.create(centro="MTCU", equipo="MCV1304", combustible=self.magna, centro_coste="CC100",
                                             carga_maxima=Decimal("30"), **DIAS_HABILES)
        self.d1309 = Dotacion.objects.create(centro="MTCU", equipo="MCV1309", combustible=self.magna, centro_coste="CC100",
                                             carga_maxima=Decimal("40"), **DIAS_HABILES)

    def carta(self, *renglones, **cabecera):
        rs = reglas.revisar(list(renglones))
        self.assertEqual([r.errores for r in rs], [{}] * len(rs))
        datos = {"ticket": "T1", "fecha_carta": "2026-12-10", "motivo": self.motivo, **cabecera}
        return reglas.guardar(datos, rs, self.dm)


class ReglasTests(Base):
    def test_celda_vacia_toma_la_tabla_y_las_x_son_los_unicos_dias(self):
        (r,) = reglas.revisar([renglon(equipo="mcv1304", material="MAGNA", carga_maxima="40.000", jueves="x")])
        self.assertEqual(r.errores, {})
        self.assertEqual(r.datos["centro"], "MTCU")  # se tomó del único Centro donde está
        self.assertEqual(r.nuevo["carga_maxima"], "40.000")
        self.assertEqual(r.nuevo["centro_coste"], "CC100")
        self.assertEqual([r.nuevo[d] for d in ("lunes", "martes", "miercoles", "jueves", "viernes")], [False, False, False, True, False])
        self.assertEqual(r.cambios, "CARGA 30.000 → 40.000; DÍAS L M X J V → J")

    def test_material_por_codigo_o_nombre(self):
        for texto in ("260073", "000000000000260073", "gasolina magna", "Magna"):
            self.assertEqual(reglas.combustible(texto)[0], self.magna, texto)
        self.assertIsNone(reglas.combustible("GASOLINA")[0])  # MAGNA y PREMIUM: no se adivina

    def test_numero_con_decimales(self):
        self.assertEqual(reglas.numero("40.000")[0], Decimal("40.000"))
        self.assertEqual(reglas.numero("1,234.5")[0], Decimal("1234.500"))
        self.assertEqual(reglas.numero("40,5")[0], Decimal("40.500"))
        self.assertIsNotNone(reglas.numero("40.0001")[1])

    def test_equipo_que_no_existe_no_deja_pasar_sin_alta(self):
        (r,) = reglas.revisar([renglon(centro="MTCU", equipo="MCV9999", material="MAGNA", carga_maxima="10")])
        self.assertIn("X en Alta", r.errores["equipo"])

    def test_alta_pide_ceco_y_carga_y_se_guarda_en_la_tabla(self):
        (r,) = reglas.revisar([renglon(equipo="MCV9999", material="MAGNA", alta="X")])
        self.assertIn("centro_coste", r.errores)
        self.assertIn("carga_maxima", r.errores)
        # Sin columna Centro: sale de la Ruta (CC100 ya está en MTCU).
        carta = self.carta(renglon(equipo="MCV9999", material="MAGNA", alta="X", centro_coste="CC100",
                                   carga_maxima="25", lunes="X"))
        d = Dotacion.objects.get(equipo="MCV9999")
        self.assertEqual((d.centro, d.carga_maxima, d.lunes, d.martes, d.origen), ("MTCU", Decimal("25.000"), True, False, "CARTA"))
        p = carta.partidas.get()
        self.assertTrue(p.es_alta)
        self.assertEqual(p.duracion, "P")
        self.assertEqual(d.historial.get().origen, HistorialDotacion.Origen.ALTA_CARTA)

    def test_alta_con_ruta_nueva_toma_el_centro_del_sustituido(self):
        carta = self.carta(renglon(equipo="MCV9999", material="MAGNA", alta="X", centro_coste="CC777", carga_maxima="5",
                                   sustituye_a="MCV1304"))
        self.assertEqual(carta.partidas.first().dotacion.centro, "MTCU")
        (r,) = reglas.revisar([renglon(equipo="MCV8888", material="MAGNA", alta="X", centro_coste="CC888", carga_maxima="5")])
        self.assertIn("Centro", r.errores["centro_coste"])

    def test_alta_de_un_equipo_que_ya_existe(self):
        (r,) = reglas.revisar([renglon(equipo="MCV1304", material="MAGNA", alta="X", centro_coste="C", carga_maxima="1")])
        self.assertIn("Ya existe", r.errores["alta"])

    def test_centro_ambiguo(self):
        Dotacion.objects.create(centro="MTTU", equipo="MCV1304", combustible=self.magna, centro_coste="C", carga_maxima=1)
        (r,) = reglas.revisar([renglon(equipo="MCV1304", material="MAGNA")])
        self.assertIn("varios Centros", r.errores["equipo"])

    def test_sustitucion_con_bloqueo_crea_partida_del_sustituido(self):
        self.d1309.fuera_servicio = True
        self.d1309.save()
        carta = self.carta(renglon(equipo="MCV1309", material="MAGNA", sustituye_a="MCV1304", bloquear="X", permanente="X"))
        nueva, bloqueo = carta.partidas.order_by("numero")
        self.assertEqual((nueva.duracion, nueva.nuevo["fuera_servicio"], nueva.sustituye_a), ("P", False, self.d1304))
        self.assertEqual((bloqueo.dotacion, bloqueo.nuevo["fuera_servicio"], bloqueo.bloqueo_de), (self.d1304, True, nueva))

    def test_sustitucion_sin_bloqueo(self):
        carta = self.carta(renglon(equipo="MCV1309", material="MAGNA", sustituye_a="MCV1304"))
        self.assertEqual(carta.partidas.count(), 1)

    def test_sustitucion_temporal_bloquea_temporalmente(self):
        # El eco se queda en taller y el que lo sustituye no se queda en esa ruta (Dave, 15-dic-2026).
        carta = self.carta(renglon(equipo="MCV1309", material="MAGNA", sustituye_a="MCV1304", bloquear="X"))
        self.assertEqual([p.duracion for p in carta.partidas.all()], ["T", "T"])
        reglas.marcar_aplicadas([carta], self.dm)
        self.d1304.refresh_from_db()
        self.assertFalse(self.d1304.fuera_servicio)  # temporal: la tabla normal no cambia
        self.assertEqual(len(list(reglas.filas_sap([carta], "regresar"))), 2)

    def test_renglon_repetido(self):
        rs = reglas.revisar([renglon(equipo="MCV1304", material="MAGNA"), renglon(equipo="MCV1304", material="260073")])
        self.assertTrue(all("se repite" in r.errores[""] for r in rs))

    def test_la_carta_nueva_reemplaza_a_la_anterior(self):
        vieja = self.carta(renglon(equipo="MCV1304", material="MAGNA", jueves="X"), renglon(equipo="MCV1309", material="MAGNA", jueves="X"))
        nueva = self.carta(renglon(equipo="MCV1304", material="MAGNA", viernes="X"))
        p = vieja.partidas.get(dotacion=self.d1304)
        self.assertEqual((p.estado, p.reemplazada_por.carta), (PartidaCarta.Estado.REEMPLAZADA, nueva))
        self.assertEqual(vieja.partidas.get(dotacion=self.d1309).estado, PartidaCarta.Estado.PENDIENTE)

    def test_folio_consecutivo(self):
        a = self.carta(renglon(equipo="MCV1304", material="MAGNA"))
        b = self.carta(renglon(equipo="MCV1309", material="MAGNA"))
        self.assertRegex(a.folio, r"^CP-\d{4}-000001$")
        self.assertRegex(b.folio, r"^CP-\d{4}-000002$")


class CicloTests(Base):
    def test_aplicar_temporal_no_toca_la_base_y_regresar(self):
        carta = self.carta(renglon(equipo="MCV1304", material="MAGNA", carga_maxima="40", jueves="X"))
        filas = list(reglas.filas_sap([carta], "aplicar"))
        self.assertEqual(filas, [["MTCU", "MCV1304", "260073", "CC100", "40.000", "", "", "", "", "X", "", "", "", ""]])
        reglas.marcar_aplicadas([carta], self.dm)
        carta.refresh_from_db()
        self.assertEqual(carta.estado, Carta.Estado.APLICADA)
        self.d1304.refresh_from_db()
        self.assertEqual(self.d1304.carga_maxima, Decimal("30"))  # temporal: la base no cambia
        regreso = list(reglas.filas_sap([carta], "regresar"))
        self.assertEqual(regreso, [["MTCU", "MCV1304", "260073", "CC100", "30.000", "", "X", "X", "X", "X", "X", "", "", ""]])
        self.assertEqual(reglas.marcar_regresadas([carta]), 1)
        self.assertEqual(carta.partidas.get().estado, PartidaCarta.Estado.REVERTIDA)
        self.assertEqual(list(reglas.filas_sap([carta], "regresar")), [])

    def test_aplicar_permanente_cambia_la_base_con_historial(self):
        carta = self.carta(renglon(equipo="MCV1304", material="MAGNA", centro_coste="CC200", permanente="X"))
        reglas.marcar_aplicadas([carta], self.dm)
        self.d1304.refresh_from_db()
        self.assertEqual(self.d1304.centro_coste, "CC200")
        h = self.d1304.historial.get()
        self.assertEqual((h.antes["centro_coste"], h.despues["centro_coste"], h.carta), ("CC100", "CC200", carta))

    def test_rechazar_partidas_y_carta_completa(self):
        carta = self.carta(renglon(equipo="MCV1304", material="MAGNA"), renglon(equipo="MCV1309", material="MAGNA"))
        self.assertEqual(reglas.rechazar(carta, [10], "no procede"), 1)
        carta.refresh_from_db()
        self.assertEqual(carta.estado, Carta.Estado.REGISTRADA)
        reglas.rechazar(carta, [], "no procede")
        carta.refresh_from_db()
        self.assertEqual(carta.estado, Carta.Estado.RECHAZADA)
        self.assertEqual(carta.partidas.first().motivo_rechazo, "NO PROCEDE")

    def test_rechazar_sustitucion_rechaza_tambien_el_bloqueo(self):
        carta = self.carta(renglon(equipo="MCV1309", material="MAGNA", sustituye_a="MCV1304", bloquear="X"))
        self.assertEqual(reglas.rechazar(carta, [10], "x"), 2)


class ImportarTests(Base):
    TXT = ("Centro\tEquipo\tMaterial\tCentro de coste\tCarga máxima\tFuera de servicio\tLunes\tMartes\tMiércoles\tJueves\tViernes\tSábado\tDomingo\tReserva\n"
           "MTCU\tMCV1304\t260073\tCC100\t35.000\t\tX\tX\tX\tX\tX\t\t\t\n"
           "MTCU\tMCV2000\t000000000000260072\tCC300\t1,234.500\tX\t\t\t\t\t\t\t\tX\n"
           "MTCU\tMCV2001\tTURBOSINA\tCC300\t10\t\t\t\t\t\t\t\t\t\n")

    def test_crea_actualiza_y_reporta_errores(self):
        r = importar.importar(self.TXT, self.dm)
        self.assertEqual((r.creados, r.actualizados, len(r.errores)), (1, 1, 1))
        self.d1304.refresh_from_db()
        self.assertEqual(self.d1304.carga_maxima, Decimal("35.000"))
        nuevo = Dotacion.objects.get(equipo="MCV2000")
        self.assertEqual((nuevo.combustible, nuevo.carga_maxima, nuevo.fuera_servicio, nuevo.reserva),
                         (self.diesel, Decimal("1234.500"), True, True))

    def test_formato_con_barras_de_sap(self):
        txt = ("----------------------------\n|Ce. |Equipo  |Material|CeCo |Carga|FS|Lu|Ma|Mi|Ju|Vi|Sa|Do|Res|\n"
               "----------------------------\n|MTCU|MCV1309 |260073  |CC100|40.000|  |X |X |X |X |X |  |  |   |\n")
        r = importar.importar(txt, self.dm)
        self.assertEqual((r.creados, r.actualizados, r.sin_cambio, r.errores), (0, 0, 1, []))

    def test_no_toca_equipos_con_temporal_aplicado(self):
        carta = self.carta(renglon(equipo="MCV1304", material="MAGNA", carga_maxima="35"))
        reglas.marcar_aplicadas([carta], self.dm)
        r = importar.importar(self.TXT, self.dm)
        self.assertEqual(r.con_temporal, ["MTCU MCV1304"])
        self.d1304.refresh_from_db()
        self.assertEqual(self.d1304.carga_maxima, Decimal("30"))

    def test_encabezado_incompleto(self):
        with self.assertRaises(importar.ArchivoInvalido):
            importar.importar("Equipo\tCarga\nMCV1\t10\n", self.dm)


class PantallasTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.dm)

    def test_registrar_por_la_pantalla(self):
        datos = {"ticket": "inc123", "fecha_carta": "2026-12-10", "motivo": self.motivo.pk}
        for c in reglas.CAMPOS_CAPTURA:
            datos[c] = ["", ""]
        datos["equipo"], datos["material"], datos["jueves"] = ["MCV1304", "MCV1309"], ["MAGNA", "MAGNA"], ["X", "X"]
        r = self.client.post(reverse("cartas:registrar"), datos)
        carta = Carta.objects.get()
        self.assertRedirects(r, reverse("cartas:detalle", args=[carta.pk]))
        self.assertEqual((carta.ticket, carta.partidas.count()), ("INC123", 2))
        self.assertContains(self.client.get(reverse("cartas:detalle", args=[carta.pk])), "MCV1309")

    def test_registrar_con_error_no_guarda(self):
        datos = {"ticket": "1", "fecha_carta": "2026-12-10", "motivo": self.motivo.pk, **{c: "" for c in reglas.CAMPOS_CAPTURA}}
        datos.update(equipo="NOEXISTE", material="MAGNA")
        r = self.client.post(reverse("cartas:registrar"), datos)
        self.assertContains(r, "X en Alta")
        self.assertFalse(Carta.objects.exists())

    def test_lista_exportar_y_acciones(self):
        carta = self.carta(renglon(equipo="MCV1304", material="MAGNA", jueves="X"))
        self.assertContains(self.client.get(reverse("cartas:lista") + "?equipo=1304"), carta.folio)
        r = self.client.get(reverse("cartas:exportar") + f"?cartas={carta.pk}&exportar=aplicar-txt")
        self.assertIn("MCV1304", r.content.decode("utf-8-sig"))
        r = self.client.get(reverse("cartas:exportar") + f"?cartas={carta.pk}&tipo=aplicar&formato=xlsx")
        self.assertEqual(r["Content-Type"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.client.post(reverse("cartas:acciones"), {"cartas": carta.pk, "accion": "aplicadas"})
        self.assertEqual(carta.partidas.get().estado, PartidaCarta.Estado.APLICADA)
        self.client.post(reverse("cartas:acciones"), {"cartas": carta.pk, "accion": "regresadas"})
        self.assertEqual(carta.partidas.get().estado, PartidaCarta.Estado.REVERTIDA)

    def test_rechazar_por_la_pantalla(self):
        carta = self.carta(renglon(equipo="MCV1304", material="MAGNA"))
        self.client.post(reverse("cartas:rechazar", args=[carta.pk]), {"motivo_rechazo": "duplicada", "todo": "1"})
        carta.refresh_from_db()
        self.assertEqual(carta.estado, Carta.Estado.RECHAZADA)

    def test_dotacion_e_importar(self):
        self.assertContains(self.client.get(reverse("cartas:dotacion") + "?equipo=1309"), "MCV1309")
        self.assertContains(self.client.get(reverse("cartas:historial", args=[self.d1304.pk])), "MCV1304")
        archivo = SimpleUploadedFile("z.txt", ImportarTests.TXT.encode("utf-8"))
        self.assertContains(self.client.post(reverse("cartas:importar"), {"archivo": archivo}), "actualizado")


class PermisosTests(Base):
    def test_consulta_cartas_solo_ve(self):
        u = get_user_model().objects.create_user("ana", password="clave-segura-123")
        u.groups.add(Group.objects.get(name="CONSULTA_CARTAS"))  # lo crea la migración usuarios 0008
        self.client.force_login(u)
        r = self.client.get(reverse("inicio"))
        etiquetas = [op["etiqueta"] for ops in r.context["menu_grupos"].values() for op in ops]
        self.assertEqual(etiquetas, ["Cartas", "Dotaciones ZMMR109"])
        self.assertEqual(self.client.get(reverse("cartas:lista")).status_code, 200)
        self.assertEqual(self.client.get(reverse("cartas:dotacion")).status_code, 200)
        self.assertNotContains(self.client.get(reverse("cartas:lista")), "Registrar carta")
        for url in ("cartas:registrar", "cartas:importar", "cartas:exportar"):
            self.assertEqual(self.client.get(reverse(url)).status_code, 403, url)
        self.assertEqual(self.client.post(reverse("cartas:acciones"), {"accion": "aplicadas"}).status_code, 403)

    def test_sin_rol_no_entra(self):
        u = get_user_model().objects.create_user("sol", password="clave-segura-123")
        u.groups.add(Group.objects.get(name="SOL_MAT"))
        self.client.force_login(u)
        self.assertEqual(self.client.get(reverse("cartas:lista")).status_code, 403)

    def test_dm_ve_las_tres_opciones(self):
        self.client.force_login(self.dm)
        r = self.client.get(reverse("inicio"))
        self.assertEqual([op["etiqueta"] for op in r.context["menu_grupos"]["Cartas petición"]],
                         ["Registrar carta", "Cartas", "Dotaciones ZMMR109"])


def _carta_dibujada():
    """Una carta sintética: encabezado con combustible y fecha, y una tabla con líneas."""
    import io as _io

    from PIL import Image, ImageDraw, ImageFont

    fuente = ImageFont.load_default(size=22)
    img = Image.new("L", (1400, 420), 255)
    dib = ImageDraw.Draw(img)
    dib.text((30, 20), "DIESEL        FECHA: JUEVES 10 DICIEMBRE 2026", fill=0, font=fuente)
    titulos = ["Economico", "Ruta", "Dotacion", "Lunes", "Martes", "Miercoles", "tueves", "Viernes", "Sabado", "Domingo"]
    xs = [20 + 136 * i for i in range(11)]
    datos = [["MCV1304", "", "40.000", "", "", "", "X", "", "", ""], ["MCV1309", "", "8.500", "X", "", "", "", "", "", "X"]]
    ys = [80 + 60 * i for i in range(len(datos) + 2)]
    for x in xs:
        dib.line((x, ys[0], x, ys[-1]), fill=0, width=2)
    for y in ys:
        dib.line((xs[0], y, xs[-1], y), fill=0, width=2)
    for fila, textos in enumerate([titulos, *datos]):
        for col, t in enumerate(textos):
            x = xs[col] + (60 if t == "X" else 12)  # la X va centrada, como en las cartas reales
            dib.text((x, ys[fila] + 16), t, fill=0, font=fuente)
    salida = _io.BytesIO()
    img.save(salida, format="PNG")
    return salida.getvalue()


def _recorte_sin_encabezados():
    """Un recorte a media carta (como el que pegó Dave el 17-dic-2026): sin títulos, con "100 LTS"
    y una columna ancha de motivo por renglón."""
    import io as _io

    from PIL import Image, ImageDraw, ImageFont

    fuente = ImageFont.load_default(size=22)
    img = Image.new("L", (1700, 260), 255)
    dib = ImageDraw.Draw(img)
    xs = [20, 170, 340, 490] + [490 + 90 * i for i in range(1, 8)] + [1650]
    datos = [["MTE3875", "MTER1175", "100 LTS", "", "", "", "", "X", "", "", "HABILITAR CARGA"],
             ["MTE3868", "MTER1328", "95 LTS", "", "", "", "", "X", "", "", "APOYA A LA RUTA"]]
    ys = [40 + 70 * i for i in range(len(datos) + 1)]
    for x in xs:
        dib.line((x, ys[0], x, ys[-1]), fill=0, width=2)
    for y in ys:
        dib.line((xs[0], y, xs[-1], y), fill=0, width=2)
    for fila, textos in enumerate(datos):
        for col, t in enumerate(textos):
            x = xs[col] + (35 if t == "X" else 12)
            dib.text((x, ys[fila] + 22), t, fill=0, font=fuente)
    salida = _io.BytesIO()
    img.save(salida, format="PNG")
    return salida.getvalue()


class CompararConDotacionTests(Base):
    def test_avisa_ruta_y_dotacion_distintas(self):
        from cartas.views import _comparar_con_dotacion

        r = {"equipo": "MCV1304", "centro_coste": self.d1304.centro_coste, "carga_maxima": "955"}
        avisos = _comparar_con_dotacion([r, {"equipo": "NOEXISTE", "centro_coste": "X", "carga_maxima": "1"}])
        self.assertEqual(len(avisos), 1)
        self.assertIn("MCV1304 (leí 955", avisos[0])
        r = {"equipo": "MCV1304", "centro_coste": "CC999", "carga_maxima": str(self.d1304.carga_maxima)}
        avisos = _comparar_con_dotacion([r])
        self.assertEqual(len(avisos), 1)
        self.assertIn("Ruta distinta", avisos[0])


class EncabezadosTests(TestCase):
    def test_tolera_errores_del_ocr(self):
        from cartas.ocr import campo_de_encabezado

        # "Jueves" leído como "tueves" en una PC con Tesseract en inglés (15-dic-2026).
        casos = {"TUEVES": "jueves", "ECONOMICO": "equipo", "ECONOMIC0": "equipo", "MIERCOLES": "miercoles",
                 "5ABADO": "sabado", "DOTACION": "carga_maxima", "": None, "XYZ": None}
        for texto, campo in casos.items():
            self.assertEqual(campo_de_encabezado(texto), campo, texto)


class LeerImagenTests(Base):
    def setUp(self):
        super().setUp()
        from cartas import ocr

        if not ocr.disponible():
            self.skipTest("Tesseract no está instalado en esta máquina.")
        self.ocr = ocr

    def test_lee_la_tabla_el_combustible_y_la_fecha(self):
        r = self.ocr.leer(_carta_dibujada())
        self.assertEqual((r["material"], r["fecha"]), ("DIESEL", "2026-12-10"))
        self.assertEqual([f["equipo"] for f in r["renglones"]], ["MCV1304", "MCV1309"])
        self.assertEqual([f["carga_maxima"] for f in r["renglones"]], ["40.000", "8.500"])
        self.assertEqual([d for d in self.ocr.DIAS if r["renglones"][1][d]], ["lunes", "domingo"])
        self.assertEqual([d for d in self.ocr.DIAS if r["renglones"][0][d]], ["jueves"])  # "tueves" = Jueves

    def test_recorte_sin_encabezados(self):
        r = self.ocr.leer(_recorte_sin_encabezados())
        self.assertEqual([f["equipo"] for f in r["renglones"]], ["MTE3875", "MTE3868"])
        self.assertEqual([f["centro_coste"] for f in r["renglones"]], ["MTER1175", "MTER1328"])
        self.assertEqual([f["carga_maxima"] for f in r["renglones"]], ["100", "95"])
        self.assertEqual([d for d in self.ocr.DIAS if r["renglones"][0][d]], ["viernes"])
        self.assertIn("HABILITAR", r["renglones"][0]["observacion"])
        self.assertTrue(any("no trae el renglón de encabezados" in a for a in r["avisos"]))

    def _imagen(self, nombre):
        import os

        with open(os.path.join(os.path.dirname(__file__), "imagenes", nombre), "rb") as f:
            return self.ocr.leer(f.read())

    def test_cartas_reales_de_dave(self):
        # Escaneos que mandó Dave el 17-dic-2026: líneas horizontales tan claras que se juntaban renglones.
        r = self._imagen("escaneo_lineas_tenues.png")
        self.assertEqual(len(r["renglones"]), 29)
        self.assertTrue(all(f["viernes"] == "X" and not f["sabado"] for f in r["renglones"]))
        self.assertIn("MTE3886", [f["equipo"] for f in r["renglones"]])
        r = self._imagen("recorte_sin_encabezados.png")
        equipos = [f["equipo"] for f in r["renglones"]]
        self.assertEqual(len(equipos), 15)
        self.assertIn("MTE3874", equipos)
        self.assertIn("MTE3873", equipos)
        # Carta completa de 33 (Dave, 17-dic-2026): dotaciones "100 LTS", "90 LYTS" y una firma abajo.
        r = self._imagen("carta_completa_con_firma.png")
        self.assertEqual(len(r["renglones"]), 33)
        dot = {f["equipo"]: f["carga_maxima"] for f in r["renglones"]}
        # Cada versión de Tesseract lee un poco distinto (Windows 5.5 vs Linux 5.3): se exige que la
        # gran mayoría salga bien, no todas.
        esperadas = {"MTE3898": "90", "MTE3888": "119", "MTE3891": "125", "MTE3879": "100",
                     "MTE3878": "100", "MTE3880": "50", "MTE3630": "50", "MTE3914": "100"}
        bien = [e for e, litros in esperadas.items() if dot.get(e) == litros]
        self.assertGreaterEqual(len(bien), 6, dot)
        self.assertIn("MTE3887", dot)
        # Firma en pluma encima de la tabla: no debe crear columnas ni tapar el último renglón.
        r = self._imagen("recorte_con_firma.png")
        self.assertEqual([f["equipo"] for f in r["renglones"]], ["MTE3881", "MTE3880", "MTE3879", "MTE3878"])
        self.assertEqual([f["centro_coste"] for f in r["renglones"]], ["MTER3002", "MTER3000", "MTER0072", "MTER0070"])
        self.assertTrue(all([d for d in self.ocr.DIAS if f[d]] == ["viernes"] for f in r["renglones"]))

    def test_pantalla_y_errores(self):
        self.client.force_login(self.dm)
        archivo = SimpleUploadedFile("carta.png", _carta_dibujada(), content_type="image/png")
        r = self.client.post(reverse("cartas:leer_imagen"), {"imagen": archivo}).json()
        self.assertEqual(len(r["renglones"]), 2)
        archivo = SimpleUploadedFile("nada.png", b"no soy imagen", content_type="image/png")
        self.assertIn("No es una imagen", self.client.post(reverse("cartas:leer_imagen"), {"imagen": archivo}).json()["error"])
