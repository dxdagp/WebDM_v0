"""Freno a la fuerza bruta en el inicio de sesión (pedido de Dave, 1-dic-2026).

"Fuerza bruta" = probar contraseñas una tras otra hasta atinarle. Sin freno, un programa
puede probar miles por minuto. La regla de WebDM es simple:

    5 intentos fallidos del MISMO usuario desde la MISMA IP en 15 minutos
    -> esa combinación queda bloqueada hasta que pasen los 15 minutos.

Por qué usuario + IP y no solo usuario: si fuera solo por usuario, alguien podría dejar
bloqueada a otra persona a propósito escribiendo mal su contraseña 5 veces desde su PC.
Así, el bloqueo solo afecta a la PC desde la que se estaba probando.

Cada fallo queda en la tabla usuarios_intentologin (panel: "Intentos fallidos de inicio
de sesión"), con la IP y el navegador. Los números se cambian en config/settings.py
(LOGIN_INTENTOS y LOGIN_BLOQUEO_MINUTOS).

Tres piezas:
1. ip_cliente(): la IP real de la PC, aunque la petición llegue a Django a través de Nginx.
2. al_fallar(): se conecta a la señal user_login_failed de Django y guarda cada fallo.
3. FrenoMixin: se mezcla con los formularios de login (portal y panel) y revisa el bloqueo
   ANTES de comparar la contraseña. Bloqueado = ni siquiera se prueba la contraseña.
"""

import ipaddress
import math
from datetime import timedelta

from django import forms
from django.conf import settings
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.forms import AuthenticationForm
from django.db.models import Max
from django.utils import timezone

from .models import BitacoraSesion, IntentoLogin

# Las únicas direcciones desde las que se acepta la cabecera X-Real-IP: la propia máquina,
# o sea, Nginx. Si la petición viene de otro lado, la cabecera la pudo inventar cualquiera.
PROXIES_CONFIABLES = {"127.0.0.1", "::1"}


def ip_cliente(request):
    """IP de la PC del usuario.

    En el servidor, el navegador habla con Nginx y Nginx con Gunicorn, así que
    REMOTE_ADDR (quien le habla directo a Django) siempre es 127.0.0.1. Nginx escribe la IP
    verdadera en la cabecera X-Real-IP (proxy_set_header en deploy/nginx-webdm.conf), y
    Django la recibe como request.META["HTTP_X_REAL_IP"].

    En Windows con runserver no hay Nginx ni cabecera: se usa REMOTE_ADDR tal cual.
    """
    directa = request.META.get("REMOTE_ADDR") or ""
    real = request.META.get("HTTP_X_REAL_IP", "").strip()
    if real and directa in PROXIES_CONFIABLES:
        try:
            return str(ipaddress.ip_address(real))  # valida que de verdad sea una IP
        except ValueError:
            pass
    return directa or None


def _limpiar(usuario):
    """El nombre se compara sin mayúsculas ni espacios: "Ana", "ana " y "ANA" son el mismo intento."""
    return (usuario or "").strip().lower()[:150]


def _fallos_recientes(usuario, ip):
    """Fallos que cuentan para el bloqueo: los de los últimos 15 minutos, y solo los posteriores
    al último inicio de sesión correcto de ese usuario (entrar bien "limpia" el contador).

    SQL aproximado:
        SELECT fecha FROM usuarios_intentologin
         WHERE usuario = 'ana' AND ip = '10.0.0.7' AND NOT bloqueado
           AND fecha > GREATEST(now() - interval '15 minutes', <último inicio correcto>)
         ORDER BY fecha;
    """
    desde = timezone.now() - timedelta(minutes=settings.LOGIN_BLOQUEO_MINUTOS)
    ultimo_ok = BitacoraSesion.objects.filter(usuario__username__iexact=usuario).aggregate(m=Max("inicio"))["m"]
    if ultimo_ok and ultimo_ok > desde:
        desde = ultimo_ok
    # Los intentos hechos mientras ya estaba bloqueado no cuentan: si contaran, quien siga
    # intentando alargaría su propio bloqueo para siempre (se registran, pero aparte).
    return IntentoLogin.objects.filter(usuario=usuario, ip=ip, bloqueado=False, fecha__gt=desde).order_by("fecha")


def minutos_de_bloqueo(usuario, ip):
    """0 si puede intentar; si no, cuántos minutos le faltan (redondeado hacia arriba)."""
    fallos = list(_fallos_recientes(_limpiar(usuario), ip).values_list("fecha", flat=True))
    if len(fallos) < settings.LOGIN_INTENTOS:
        return 0
    # Se desbloquea 15 minutos después del fallo que completó el límite.
    libre = fallos[-settings.LOGIN_INTENTOS] + timedelta(minutes=settings.LOGIN_BLOQUEO_MINUTOS)
    return max(1, math.ceil((libre - timezone.now()).total_seconds() / 60))


def registrar(request, usuario, bloqueado=False):
    IntentoLogin.objects.create(
        usuario=_limpiar(usuario),
        ip=ip_cliente(request) if request else None,
        user_agent=(request.META.get("HTTP_USER_AGENT", "")[:500] if request else ""),
        bloqueado=bloqueado,
    )


def al_fallar(sender, credentials, request=None, **kwargs):
    """Django manda la señal user_login_failed cuando el usuario o la contraseña no coinciden.
    `credentials` trae lo que se escribió, con la contraseña ya tapada por Django."""
    registrar(request, credentials.get("username"))


class FrenoMixin:
    """Se agrega a un formulario de login de Django. Antes de revisar la contraseña,
    consulta si ese usuario + IP está bloqueado. `self.bloqueado` lo usa la plantilla."""

    bloqueado = 0

    def clean(self):
        usuario = self.data.get("username", "")
        ip = ip_cliente(self.request)
        self.bloqueado = minutos_de_bloqueo(usuario, ip)
        if self.bloqueado:
            registrar(self.request, usuario, bloqueado=True)
            raise self._error_bloqueo()
        try:
            return super().clean()
        except forms.ValidationError:
            # Este fallo ya lo guardó al_fallar(). Si fue el 5.º, se avisa de una vez.
            self.bloqueado = minutos_de_bloqueo(usuario, ip)
            if self.bloqueado:
                raise self._error_bloqueo()
            raise

    def _error_bloqueo(self):
        return forms.ValidationError(
            f"Demasiados intentos fallidos. Por seguridad, espera {self.bloqueado} minuto(s) "
            "e intenta de nuevo. Si olvidaste tu contraseña, pide a un ADMIN que la restablezca mientras tanto.",
            code="bloqueado",
        )


class FormularioLogin(FrenoMixin, AuthenticationForm):
    """Login del portal (/login/)."""


class FormularioLoginAdmin(FrenoMixin, AdminAuthenticationForm):
    """Login del panel (/admin/login/): tiene su propia pantalla, así que también necesita el freno."""
