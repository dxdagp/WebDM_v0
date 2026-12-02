"""STAT_ZRA: bloqueo y desbloqueo de materiales por Centro (pedido de Dave, 30-nov-2026)."""

from django.test import TestCase
from django.urls import reverse

from catalogo_sap.models import HistorialMaterial, MaterialCentro, MaterialSAP
from solicitudes import cambio_status, flujo, lotes
from solicitudes.models import Evento, Flujo, Partida, Solicitud

from .datos import crear_catalogos, crear_usuario

E = Partida.Estado


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.c = c = crear_catalogos()  # MTTU y MEIX
        cls.sol = crear_usuario("sol", "SOL_MAT", centros=[c["mttu"], c["meix"]])
        cls.val = crear_usuario("val", "VAL_MAT", centros=[c["mttu"], c["meix"]])
        cls.dm = crear_usuario("dm", "DM", centros=[c["mttu"], c["meix"]])
        cls.material = MaterialSAP.objects.create(codigo="310001", descripcion="BALATA", tipo_material="ZRA",
                                                  no_parte_original="ABC-9", origen="IMPORT", creado_por=cls.dm)
        # Bloqueado en MTTU, desbloqueado en MEIX.
        cls.en_mttu = MaterialCentro.objects.create(material=cls.material, centro=c["mttu"], status="ZB")
        cls.en_meix = MaterialCentro.objects.create(material=cls.material, centro=c["meix"])

    def post(self, usuario, accion, *renglones, url=None):
        datos = {"form-TOTAL_FORMS": str(len(renglones)), "form-INITIAL_FORMS": "0", "accion": accion}
        for i, r in enumerate(renglones):
            for k, v in r.items():
                datos[f"form-{i}-{k}"] = v
        self.client.force_login(usuario)
        return self.client.post(url or reverse("solicitudes:nueva_stat"), datos, follow=True)

    def renglon(self, numero=10, codigo="310001", centro=None, movimiento="DESBLOQUEAR", motivo="YA SE PUEDE COMPRAR"):
        return {"numero": numero, "codigo_sap": codigo, "centro": (centro or self.c["mttu"]).pk,
                "movimiento": movimiento, "motivo": motivo}


class CapturaTests(Base):
    def test_enviar_desbloqueo_y_bloqueo_en_la_misma_solicitud(self):
        r = self.post(self.sol, "enviar", self.renglon(10),
                      self.renglon(20, centro=self.c["meix"], movimiento="BLOQUEAR", motivo="DESCONTINUADO"))
        s = Solicitud.objects.get()
        self.assertContains(r, "Solicitud enviada con folio")
        self.assertEqual((s.flujo, s.folio), ("STAT_ZRA", "STAT_ZRA-2026-000001"))
        d10, d20 = [p.cambio_status for p in s.partidas.order_by("numero")]
        self.assertEqual((d10.status_actual, d10.status_nuevo, d10.material), ("ZB", "", self.material))
        self.assertEqual((d20.status_actual, d20.status_nuevo), ("", "ZB"))
        self.assertEqual(set(s.partidas.values_list("estado", flat=True)), {E.EN_VALIDACION})

    def test_movimiento_sin_sentido_es_error(self):
        r = self.post(self.sol, "enviar", self.renglon(movimiento="BLOQUEAR"))  # MTTU ya está ZB
        self.assertContains(r, "El material ya está bloqueado en MTTU.")
        r = self.post(self.sol, "enviar", self.renglon(centro=self.c["meix"]))  # MEIX ya está desbloqueado
        self.assertContains(r, "El material ya está desbloqueado en MEIX.")
        self.assertFalse(Solicitud.objects.exclude(folio=None).exists())

    def test_material_inexistente_o_sin_el_centro(self):
        r = self.post(self.sol, "guardar", self.renglon(codigo="999999"))
        self.assertContains(r, "No existe en el catálogo de materiales")
        self.en_meix.delete()
        r = self.post(self.sol, "enviar", self.renglon(centro=self.c["meix"], movimiento="BLOQUEAR"))
        self.assertContains(r, "El material no existe en MEIX.")

    def test_obligatorios_al_enviar(self):
        r = self.post(self.sol, "enviar", self.renglon(motivo="", movimiento=""))
        self.assertContains(r, "Obligatorio para enviar.", count=2)

    def test_no_se_repite_con_otra_solicitud_abierta(self):
        self.post(self.sol, "enviar", self.renglon())
        r = self.post(self.sol, "enviar", self.renglon())
        self.assertContains(r, "Ya hay una solicitud en proceso para este material y Centro: STAT_ZRA-2026-000001/10.")

    def test_validador_va_directo_a_dm(self):
        self.post(self.val, "enviar", self.renglon())
        self.assertEqual(Partida.objects.get().estado, E.EN_DM)

    def test_json_del_material(self):
        self.client.force_login(self.sol)
        r = self.client.get(reverse("solicitudes:material_stat"), {"codigo": "310001"}).json()
        self.assertEqual(r["status"], {str(self.c["mttu"].pk): "ZB", str(self.c["meix"].pk): ""})

    def test_menu(self):
        self.client.force_login(self.sol)
        self.assertContains(self.client.get(reverse("solicitudes:nueva_stat")), "Bloquear / desbloquear")


class DatosMaestrosTests(Base):
    def setUp(self):
        self.post(self.val, "enviar", self.renglon(10),
                  self.renglon(20, centro=self.c["meix"], movimiento="BLOQUEAR", motivo="DESCONTINUADO"))
        self.s = Solicitud.objects.get()
        self.ids = list(self.s.partidas.order_by("numero").values_list("pk", flat=True))

    def test_exportar_txt(self):
        nombre, texto = lotes.exportar(self.dm, self.ids)
        self.assertEqual(nombre, "Status_Mat.txt")
        self.assertEqual(texto, "310001\tMTTU\t\r\n310001\tMEIX\tZB\r\n")

    def test_finalizar_escribe_el_catalogo_y_el_historial(self):
        self.assertEqual(lotes.finalizar(self.dm, self.ids), 2)
        self.en_mttu.refresh_from_db()
        self.en_meix.refresh_from_db()
        self.assertEqual((self.en_mttu.status, self.en_meix.status), ("", "ZB"))
        h = HistorialMaterial.objects.filter(material=self.material, tipo="STATUS").order_by("centro")
        self.assertEqual([(x.centro, x.antes, x.despues, x.folio) for x in h],
                         [("MEIX", "", "ZB", self.s.folio), ("MTTU", "ZB", "", self.s.folio)])
        self.s.refresh_from_db()
        self.assertEqual(self.s.estado, Solicitud.Estado.TERMINADA)

    def test_excluir_y_devolver(self):
        flujo.aplicar(self.dm, "excluir", [self.ids[0]], "SAP LO RECHAZO")
        flujo.aplicar(self.dm, "devolver_a_validacion", [self.ids[1]], "REVISAR")
        self.assertEqual(list(Partida.objects.filter(pk__in=self.ids).order_by("numero").values_list("estado", flat=True)),
                         [E.EXCLUIDA, E.EN_VALIDACION])

    def test_enter_en_la_bandeja_de_dm_es_finalizar(self):
        # Pedido de Dave: Enter "presiona" el primer botón del formulario; en DM debe ser Finalizar, no Devolver.
        self.client.force_login(self.dm)
        html = self.client.get(reverse("solicitudes:atender", args=[self.s.pk]) + "?tab=dm").content.decode()
        form = html[html.index('id="form-bandeja"'):]
        primero = form[form.index("<button"):form.index("</button>")]
        self.assertIn(reverse("solicitudes:finalizar_dm"), primero)
        self.assertIn("wd-enter", primero)

    def test_bandeja_muestra_el_movimiento(self):
        self.client.force_login(self.dm)
        r = self.client.get(reverse("solicitudes:atender", args=[self.s.pk]) + "?tab=dm")
        self.assertContains(r, "<th>Status nuevo</th>", html=True)  # columnas propias de STAT
        self.assertContains(r, "<td>BALATA</td>", html=True)
        self.assertNotContains(r, "Status «")  # el No. Parte ya no lleva el texto del status (reporte de Dave)
        self.client.force_login(self.val)
        flujo.aplicar(self.dm, "devolver_a_validacion", self.ids, "REVISAR")
        r = self.client.get(reverse("solicitudes:atender", args=[self.s.pk]) + "?tab=val")
        self.assertContains(r, "<td>DESCONTINUADO</td>", html=True)
        r = self.client.get(reverse("solicitudes:detalle", args=[self.s.pk]))
        self.assertContains(r, "DESCONTINUADO")


class ValidacionTests(Base):
    def test_aprobar_revisa_el_catalogo_otra_vez(self):
        self.post(self.sol, "enviar", self.renglon())
        p = Partida.objects.get()
        MaterialCentro.objects.filter(pk=self.en_mttu.pk).update(status="")  # llegó desbloqueado por importación
        with self.assertRaisesMessage(flujo.AccionNoPermitida, "ya está desbloqueado en MTTU"):
            flujo.aplicar(self.val, "aprobar", [p.pk])

    def test_devuelta_se_corrige_y_reenvia(self):
        self.post(self.sol, "enviar", self.renglon())
        s = Solicitud.objects.get()
        p = s.partidas.get()
        flujo.aplicar(self.val, "devolver", [p.pk], "OTRO MOTIVO")
        datos = {"form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "1", "accion": "reenviar",
                 "form-0-pid": p.pk, "form-0-codigo_sap": "310001", "form-0-centro": self.c["mttu"].pk,
                 "form-0-movimiento": "DESBLOQUEAR", "form-0-motivo": "PROVEEDOR AUTORIZADO"}
        self.client.force_login(self.sol)
        r = self.client.post(reverse("solicitudes:corregir", args=[s.pk]), datos, follow=True)
        self.assertContains(r, "Partidas reenviadas (1 campo(s) corregido(s))")
        p.refresh_from_db()
        self.assertEqual((p.estado, p.cambio_status.motivo), (E.EN_VALIDACION, "PROVEEDOR AUTORIZADO"))
        self.assertTrue(Evento.objects.filter(partida=p, tipo=Evento.Tipo.CAMBIO_CAMPO).exists())

    def test_borrador_se_puede_reabrir(self):
        self.post(self.sol, "guardar", self.renglon())
        s = Solicitud.objects.get()
        self.assertEqual((s.flujo, s.estado), (Flujo.STAT_ZRA, "BORRADOR"))
        self.client.force_login(self.sol)
        r = self.client.get(reverse("solicitudes:editar_stat", args=[s.pk]))
        self.assertContains(r, 'value="310001"')
        self.assertEqual(cambio_status.filas_iniciales(s)[0]["movimiento"], "DESBLOQUEAR")
