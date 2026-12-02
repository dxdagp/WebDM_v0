"""Pruebas del freno a la fuerza bruta y de la IP real detrás de Nginx (usuarios/intentos.py)."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from usuarios.intentos import ip_cliente
from usuarios.models import BitacoraSesion, IntentoLogin

CLAVE = "clave-segura-123"


class IpClienteTests(TestCase):
    def ip(self, **meta):
        return ip_cliente(RequestFactory().get("/", **meta))

    def test_detras_de_nginx_usa_x_real_ip(self):
        self.assertEqual(self.ip(REMOTE_ADDR="127.0.0.1", HTTP_X_REAL_IP="192.168.106.25"), "192.168.106.25")

    def test_sin_nginx_usa_remote_addr(self):
        self.assertEqual(self.ip(REMOTE_ADDR="10.0.0.7"), "10.0.0.7")

    def test_cabecera_inventada_desde_otra_pc_se_ignora(self):
        # Solo Nginx (127.0.0.1) puede decir cuál es la IP real; una PC cualquiera no.
        self.assertEqual(self.ip(REMOTE_ADDR="10.0.0.7", HTTP_X_REAL_IP="1.2.3.4"), "10.0.0.7")

    def test_cabecera_que_no_es_ip_se_ignora(self):
        self.assertEqual(self.ip(REMOTE_ADDR="127.0.0.1", HTTP_X_REAL_IP="hola"), "127.0.0.1")


class FrenoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = get_user_model().objects.create_user("ana", password=CLAVE)

    def entrar(self, clave, ip="10.0.0.7", usuario="ana", url=None):
        return self.client.post(url or reverse("login"), {"username": usuario, "password": clave},
                                REMOTE_ADDR="127.0.0.1", HTTP_X_REAL_IP=ip)

    def fallar(self, veces, **kw):
        for _ in range(veces):
            respuesta = self.entrar("mala", **kw)
        return respuesta

    def test_cada_fallo_queda_registrado_con_la_ip_real(self):
        self.entrar("mala")
        intento = IntentoLogin.objects.get()
        self.assertEqual((intento.usuario, intento.ip, intento.bloqueado), ("ana", "10.0.0.7", False))

    def test_cuatro_fallos_no_bloquean(self):
        self.fallar(4)
        self.assertRedirects(self.entrar(CLAVE), reverse("inicio"), fetch_redirect_response=False)

    def test_quinto_fallo_bloquea_aunque_la_clave_sea_correcta(self):
        respuesta = self.fallar(5)
        self.assertContains(respuesta, "quedó bloqueado")
        respuesta = self.entrar(CLAVE)
        self.assertEqual(respuesta.status_code, 200)  # sigue en el login: no entró
        self.assertContains(respuesta, "restablezca tu contraseña")
        self.assertTrue(IntentoLogin.objects.filter(bloqueado=True).exists())
        self.assertFalse(BitacoraSesion.objects.exists())

    def test_mayusculas_cuentan_como_el_mismo_usuario(self):
        self.fallar(3, usuario="ANA")
        self.fallar(2, usuario="ana ")
        self.assertContains(self.entrar(CLAVE), "quedó bloqueado")

    def test_el_bloqueo_es_solo_para_esa_ip(self):
        self.fallar(5, ip="10.0.0.66")
        self.assertRedirects(self.entrar(CLAVE, ip="10.0.0.7"), reverse("inicio"), fetch_redirect_response=False)

    def test_el_bloqueo_no_caduca_con_el_tiempo(self):
        self.fallar(5)
        IntentoLogin.objects.update(fecha=timezone.now() - timedelta(days=30))
        self.assertContains(self.entrar(CLAVE), "quedó bloqueado")

    def test_admin_restablece_la_contrasena_y_se_desbloquea(self):
        self.fallar(5)
        admin = get_user_model().objects.create_superuser("jefe", "", "clave-de-jefe-123")
        self.client.force_login(admin)
        url = reverse("admin:auth_user_password_change", args=[self.usuario.pk])
        respuesta = self.client.post(url, {"password1": "nueva-clave-456", "password2": "nueva-clave-456",
                                           "usable_password": "true"})
        self.assertEqual(respuesta.status_code, 302)
        self.client.logout()
        self.assertRedirects(self.entrar("nueva-clave-456"), reverse("inicio"), fetch_redirect_response=False)

    def test_changepassword_tambien_desbloquea(self):
        # Por si el bloqueado es el único ADMIN: en el servidor, manage.py changepassword.
        self.fallar(5)
        self.usuario.set_password(CLAVE)
        self.usuario.save()
        self.assertRedirects(self.entrar(CLAVE), reverse("inicio"), fetch_redirect_response=False)

    def test_la_ficha_del_panel_dice_desde_que_ip_esta_bloqueado(self):
        self.fallar(5, ip="10.0.0.66")
        self.fallar(2, ip="10.0.0.7")
        admin = get_user_model().objects.create_superuser("jefe", "", "clave-de-jefe-123")
        self.client.force_login(admin)
        ficha = self.client.get(reverse("admin:usuarios_usuario_change", args=[self.usuario.pk]))
        self.assertContains(ficha, "BLOQUEADO desde 10.0.0.66.")
        lista = self.client.get(reverse("admin:usuarios_usuario_changelist"))
        self.assertContains(lista, 'field-bloqueado"><img src="/static/admin/img/icon-yes.svg"', count=1)  # solo ana

    def test_entrar_bien_reinicia_el_contador(self):
        self.fallar(4)
        self.entrar(CLAVE)
        self.client.post(reverse("logout"))
        self.fallar(1)
        self.assertRedirects(self.entrar(CLAVE), reverse("inicio"), fetch_redirect_response=False)

    def test_el_panel_tambien_bloquea(self):
        url = reverse("admin:login")
        self.fallar(5, url=url)
        self.assertContains(self.entrar(CLAVE, url=url), "quedó bloqueado")

    def test_bitacora_de_sesiones_guarda_la_ip_real(self):
        self.entrar(CLAVE, ip="192.168.106.25")
        self.assertEqual(BitacoraSesion.objects.get().ip, "192.168.106.25")
