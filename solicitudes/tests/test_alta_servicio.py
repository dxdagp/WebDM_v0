"""Fase 4e: ASER_ZSA, alta de servicios (decisiones de Dave, 28-nov-2026)."""

import io

from django.test import TestCase, override_settings
from django.urls import reverse
from openpyxl import load_workbook

from catalogo_sap.models import MaterialSAP
from catalogos.models import TipoServicio, UMB
from solicitudes import bandejas, flujo
from solicitudes.models import Evento, Partida, Solicitud

from .datos import crear_catalogos, crear_usuario

E = Partida.Estado


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.c = c = crear_catalogos()  # UMB PZA, grupo de artículos GA1
        cls.ser = UMB.objects.create(codigo="SER", descripcion="Servicio")
        # Catálogo propio de tipos de servicio (no son los tipos de material); cada uno con su UMB.
        cls.mo = TipoServicio.objects.create(codigo="MO", descripcion="Mano de obra", umb_predeterminada=cls.ser)
        cls.se = TipoServicio.objects.create(codigo="SE", descripcion="Servicio externo", umb_predeterminada=c["umb"])
        cls.sol = crear_usuario("sol", "SOL_MAT", centros=[c["mttu"]])
        cls.val = crear_usuario("val", "VAL_MAT", centros=[c["meix"]])  # sin el Centro del solicitante: igual lo ve
        cls.dm = crear_usuario("dm", "DM", centros=[c["meix"]])
        MaterialSAP.objects.create(codigo="900001", descripcion="MANO DE OBRA FRENOS", tipo_material="ZSA",
                                   es_servicio=True, origen="IMPORT", creado_por=cls.dm)
        # Un MATERIAL con el código que usará el servicio: no choca, son catálogos distintos.
        MaterialSAP.objects.create(codigo="900002", descripcion="BALATA", tipo_material="ZRA", origen="IMPORT", creado_por=cls.dm)

    def post(self, usuario, accion, *renglones, url=None):
        datos = {"form-TOTAL_FORMS": str(len(renglones)), "form-INITIAL_FORMS": "0", "accion": accion}
        for i, r in enumerate(renglones):
            for k, v in r.items():
                datos[f"form-{i}-{k}"] = v
        self.client.force_login(usuario)
        return self.client.post(url or reverse("solicitudes:nueva_aser"), datos, follow=True)

    def renglon(self, numero=10, descripcion="Alineación y balanceo", umb="", grupo=None, tipo=None):
        return {"numero": numero, "tipo_servicio": (tipo or self.mo).pk, "descripcion": descripcion, "umb": umb,
                "grupo_articulos": (grupo or self.c["grupo_art"]).pk}


class UmbFijaTests(Base):
    """22-dic-2026: ASER_ZSA solo con UMB SER (settings.UMB_FIJA_SERVICIOS), sin poder elegir otra."""

    def test_se_muestra_bloqueada(self):
        self.client.force_login(self.sol)
        r = self.client.get(reverse("solicitudes:nueva_aser"))
        self.assertContains(r, '<td class="auto">SER</td>')
        self.assertNotContains(r, '-umb"')  # no hay campo que editar, tampoco en los renglones nuevos
        self.assertContains(r, "La UMB siempre es SER")

    def test_ignora_otra_umb_y_la_del_tipo(self):
        # Aunque el navegador mande PZA y el tipo SE tenga PZA de predeterminada, se guarda SER.
        r = self.post(self.sol, "enviar", self.renglon(umb=self.c["umb"].pk, tipo=self.se), self.renglon(20, descripcion="Lavado", tipo=self.se))
        self.assertContains(r, "ASER_ZSA-")
        self.assertEqual({p.servicio.umb for p in Partida.objects.all()}, {self.ser})

    def test_borrador_anterior_con_otra_umb_cambia_al_guardar(self):
        with override_settings(UMB_FIJA_SERVICIOS=""):
            self.post(self.sol, "guardar", self.renglon(umb=self.c["umb"].pk))
        s = Solicitud.objects.get()
        self.assertEqual(s.partidas.get().servicio.umb, self.c["umb"])
        self.post(self.sol, "guardar", self.renglon(), url=reverse("solicitudes:editar_aser", args=[s.pk]))
        self.assertEqual(s.partidas.get().servicio.umb, self.ser)

    def test_correccion_cambia_a_la_fija_y_queda_en_historia(self):
        with override_settings(UMB_FIJA_SERVICIOS=""):
            self.post(self.sol, "enviar", self.renglon(umb=self.c["umb"].pk))
        p = Partida.objects.get()
        flujo.aplicar(self.val, "devolver", [p.pk], {str(p.pk): "UMB"})
        self.client.force_login(self.sol)
        datos = {"form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "1", "accion": "reenviar", "form-0-pid": p.pk,
                 **{f"form-0-{k}": v for k, v in self.renglon().items()}}
        r = self.client.post(reverse("solicitudes:corregir", args=[p.solicitud_id]), datos, follow=True)
        self.assertContains(r, "Partidas reenviadas (1 campo(s) corregido(s))")
        p.refresh_from_db()
        self.assertEqual(p.servicio.umb, self.ser)
        self.assertEqual(Evento.objects.get(partida=p, tipo=Evento.Tipo.CAMBIO_CAMPO).detalle["campo"], "UMB")

    def test_si_falta_en_el_catalogo_no_se_envia(self):
        self.ser.activo = False
        self.ser.save()
        self.client.force_login(self.sol)
        self.assertContains(self.client.get(reverse("solicitudes:nueva_aser")), "La UMB SER no existe o está inactiva")
        r = self.post(self.sol, "enviar", self.renglon())
        self.assertContains(r, "No existe en el catálogo.")
        self.assertFalse(Solicitud.objects.filter(folio__isnull=False).exists())

    @override_settings(UMB_FIJA_SERVICIOS="PZA")
    def test_se_puede_cambiar_por_otra(self):
        self.post(self.sol, "guardar", self.renglon())
        self.assertEqual(Partida.objects.get().servicio.umb, self.c["umb"])


class CapturaTests(Base):
    @override_settings(UMB_FIJA_SERVICIOS="")  # UMB libre
    def test_pantalla_propone_umb_y_menu(self):
        self.client.force_login(self.sol)
        r = self.client.get(reverse("solicitudes:nueva_aser"))
        self.assertContains(r, f'"{self.se.pk}": "{self.c["umb"].pk}"')  # la pantalla sabe la UMB de cada tipo
        self.assertNotContains(r, f'<option value="{self.mo.pk}" selected>')  # con dos tipos, se elige
        self.assertContains(r, 'href="/solicitudes/aser/nueva/" class="activa"')
        self.assertEqual(r.content.decode().count('value="validar"'), 1)

    @override_settings(UMB_FIJA_SERVICIOS="")  # UMB libre
    def test_un_solo_tipo_ya_viene_propuesto(self):
        self.se.activo = False
        self.se.save()
        self.client.force_login(self.sol)
        r = self.client.get(reverse("solicitudes:nueva_aser"))
        self.assertContains(r, f'<option value="{self.mo.pk}" selected>')
        self.assertContains(r, f'<option value="{self.ser.pk}" selected>')

    def test_guarda_normalizado_con_umb_propuesta(self):
        r = self.post(self.sol, "guardar", self.renglon())
        self.assertContains(r, "Todo está correcto")
        d = Partida.objects.get().servicio
        self.assertEqual((d.descripcion, d.umb, d.partida.centro), ("ALINEACION Y BALANCEO", self.ser, None))

    @override_settings(UMB_FIJA_SERVICIOS="")  # UMB libre
    def test_umb_depende_del_tipo(self):
        self.post(self.sol, "guardar", self.renglon(tipo=self.se), self.renglon(20, descripcion="Lavado", umb=self.ser.pk, tipo=self.se))
        d10, d20 = (p.servicio for p in Partida.objects.order_by("numero"))
        self.assertEqual((d10.tipo_servicio, d10.umb), (self.se, self.c["umb"]))  # vacía: la de SE
        self.assertEqual(d20.umb, self.ser)  # la que eligió el usuario no se cambia

    def test_obligatorios_y_repetidos(self):
        r = self.post(self.sol, "enviar", {"numero": 10, "descripcion": "Lavado", "grupo_articulos": self.c["grupo_art"].pk})
        self.assertContains(r, "Obligatorio para enviar")  # falta el tipo (y sin tipo no hay UMB propuesta)
        r = self.post(self.sol, "guardar", self.renglon(10), self.renglon(20))
        self.assertContains(r, "Descripción repetida (partida 10)")

    def test_duplicado_en_catalogo_de_servicios(self):
        r = self.post(self.sol, "enviar", self.renglon(descripcion="mano de obra frenos"))
        self.assertContains(r, "Ya existe el servicio 900001 con esta descripción")
        self.assertFalse(Solicitud.objects.filter(folio__isnull=False).exists())
        r = self.post(self.sol, "enviar", self.renglon(descripcion="Mano de obra de frenos traseros"))
        self.assertContains(r, "se parece al servicio 900001")
        self.assertContains(r, "ASER_ZSA-")  # un parecido solo avisa

    @override_settings(UMB_FIJA_SERVICIOS="")  # UMB libre
    def test_sin_umb_predeterminada_avisa(self):
        TipoServicio.objects.update(umb_predeterminada=None)
        self.client.force_login(self.sol)
        self.assertContains(self.client.get(reverse("solicitudes:nueva_aser")), "Ningún tipo de servicio tiene UMB predeterminada")
        r = self.post(self.sol, "enviar", self.renglon())
        self.assertContains(r, "Obligatorio para enviar")


class FlujoTests(Base):
    def enviada(self):
        self.post(self.sol, "enviar", self.renglon(10), self.renglon(20, descripcion="Lavado de motor"))
        return Solicitud.objects.get(folio__isnull=False)

    def test_cualquier_validador_la_ve(self):
        s = self.enviada()
        self.assertEqual(bandejas.partidas_de(self.val, "val").filter(solicitud=s).count(), 2)
        self.client.force_login(self.val)
        r = self.client.get(reverse("solicitudes:pendientes"), {"tab": "val"})
        self.assertContains(r, s.folio)  # la lista: una fila por solicitud
        r = self.client.get(reverse("solicitudes:atender", args=[s.pk]), {"tab": "val"})
        self.assertContains(r, "<td>ALINEACION Y BALANCEO</td>", html=True)
        self.assertContains(r, "<th>Grupo de artículos</th>", html=True)

    def test_dm_exporta_y_termina_con_codigo(self):
        s = self.enviada()
        p10, p20 = s.partidas.order_by("numero")
        flujo.aplicar(self.val, "aprobar", [p10.pk, p20.pk])
        self.client.force_login(self.dm)
        r = self.client.get(reverse("solicitudes:atender", args=[s.pk]), {"tab": "dm"})
        self.assertContains(r, f'name="codigo-{p10.pk}"')
        self.assertContains(r, "Exportar ▾")
        self.assertContains(r, 'name="formato" value="xlsx"')
        self.assertContains(r, "data-portapapeles-form")
        # TXT con el código que DM escribió en el renglón (aún sin terminar).
        r = self.client.post(reverse("solicitudes:exportar_dm"), {"partidas": [p10.pk, p20.pk], f"codigo-{p10.pk}": "900002"})
        self.assertEqual(r["Content-Disposition"], 'attachment; filename="Alta_Ser.txt"')
        self.assertEqual(r.content.decode().split("\r\n")[:3], [
            "Código SAP\tTipo de servicio\tDescripción\tUMB\tGrupo de artículos",
            "900002\tMO\tALINEACION Y BALANCEO\tSER\tGA1",
            "\tMO\tLAVADO DE MOTOR\tSER\tGA1",
        ])
        # Portapapeles: el mismo texto, sin descarga.
        datos = {"partidas": [p10.pk, p20.pk], f"codigo-{p10.pk}": "900002"}
        r = self.client.post(reverse("solicitudes:exportar_dm"), {**datos, "formato": "portapapeles"})
        self.assertNotIn("Content-Disposition", r)
        self.assertTrue(r.content.decode().startswith("Código SAP\tTipo de servicio"))
        # Excel: las mismas filas, todo como texto.
        r = self.client.post(reverse("solicitudes:exportar_dm"), {**datos, "formato": "xlsx"})
        self.assertEqual(r["Content-Disposition"], 'attachment; filename="Alta_Ser.xlsx"')
        hoja = load_workbook(io.BytesIO(r.content)).active
        self.assertEqual([c.value for c in hoja[2]], ["900002", "MO", "ALINEACION Y BALANCEO", "SER", "GA1"])
        self.assertEqual(hoja.max_row, 3)
        # Sin partidas marcadas, el portapapeles recibe el motivo como texto (400), no una página.
        r = self.client.post(reverse("solicitudes:exportar_dm"), {"formato": "portapapeles"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("Selecciona al menos una partida", r.content.decode())
        p10.refresh_from_db()
        self.assertEqual(p10.estado, E.EN_DM)  # exportar no cambia nada

        r = self.client.post(reverse("solicitudes:terminar_dm"), {f"codigo-{p10.pk}": "900001", "tab": "dm"}, follow=True)
        self.assertContains(r, "Este Código SAP ya existe en servicios")
        # 900002 es un MATERIAL, no un servicio: sí se puede.
        r = self.client.post(reverse("solicitudes:terminar_dm"), {f"codigo-{p10.pk}": "900002", "tab": "dm"}, follow=True)
        self.assertContains(r, "1 partida(s) terminada(s)")
        servicio = MaterialSAP.objects.get(codigo="900002", es_servicio=True)
        self.assertEqual((servicio.descripcion, servicio.tipo_material, servicio.umb, servicio.grupo_articulos, servicio.origen),
                         ("ALINEACION Y BALANCEO", "ZSA", "SER", "GA1", "WEBDM"))
        self.assertFalse(servicio.centros.exists())
        self.assertTrue(Evento.objects.filter(partida=p10, tipo=Evento.Tipo.CODIGO_SAP).exists())

    def test_aprobar_revisa_duplicados(self):
        s = self.enviada()
        MaterialSAP.objects.create(codigo="900003", descripcion="LAVADO DE MOTOR", tipo_material="ZSA",
                                   es_servicio=True, origen="IMPORT", creado_por=self.dm)
        with self.assertRaisesMessage(flujo.AccionNoPermitida, "900003"):
            flujo.aplicar(self.val, "aprobar", list(s.partidas.values_list("pk", flat=True)))

    def test_devuelta_se_corrige_y_reenvia(self):
        s = self.enviada()
        p = s.partidas.get(numero=10)
        flujo.aplicar(self.val, "devolver", [p.pk], {str(p.pk): "Falta detalle"})
        self.client.force_login(self.sol)
        datos = {"form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "1", "accion": "reenviar", "form-0-pid": p.pk,
                 "form-0-numero": "10", "form-0-tipo_servicio": self.mo.pk, "form-0-descripcion": "Alineación 3D", "form-0-umb": self.ser.pk,
                 "form-0-grupo_articulos": self.c["grupo_art"].pk}
        r = self.client.post(reverse("solicitudes:corregir", args=[s.pk]), datos, follow=True)
        self.assertContains(r, "Partidas reenviadas (1 campo(s) corregido(s))")
        p.refresh_from_db()
        self.assertEqual((p.estado, p.servicio.descripcion), (E.EN_VALIDACION, "ALINEACION 3D"))

    def test_detalle(self):
        s = self.enviada()
        self.client.force_login(self.sol)
        r = self.client.get(reverse("solicitudes:detalle", args=[s.pk]))
        self.assertContains(r, "LAVADO DE MOTOR")
        self.assertContains(r, "<td>SER</td>", html=False)
        self.assertContains(r, "<td>MO</td>", html=False)
