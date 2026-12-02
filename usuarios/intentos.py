"""Freno a la fuerza bruta en el inicio de sesión (pedido de Dave, 1-dic-2026).

"Fuerza bruta" = probar contraseñas una tras otra hasta atinarle. Sin freno, un programa
puede probar miles por minuto. La regla de WebDM es simple:

    5 intentos fallidos seguidos del MISMO usuario desde la MISMA IP
    -> esa combinación queda bloqueada hasta que ADMIN restablezca la contraseña
       (pedido de Dave, 2-dic-2026; antes eran 15 minutos).

"Seguidos" = desde su último inicio de sesión correcto o desde el último cambio de
contraseña, lo que sea más reciente. No caducan con el tiempo.

Por qué usuario + IP y no solo usuario: si fuera solo por usuario, alguien podría dejar
bloqueada a otra persona a propósito escribiendo mal su contraseña 5 veces desde su PC.
Así, el bloqueo solo afecta a la PC desde la que se estaba probando. Al restablecer la
contraseña se liberan todas las PCs de ese usuario.

Cada fallo queda en la tabla usuarios_intentologin (panel: "Intentos fallidos de inicio
de sesión"), con la IP y el navegador. El número de intentos se cambia en config/settings.py
(LOGIN_INTENTOS). La ficha del usuario en el panel dice si está bloqueado y desde qué IP.

Tres piezas:
1. ip_cliente(): la IP real de la PC, aunque la petición llegue a Django a través de Nginx.
2. al_fallar(): se conecta a la señal user_login_failed de Django y guarda cada fallo.
3. FrenoMixin: se mezcla con los formularios de login (portal y panel) y revisa el bloqueo
   ANTES de comparar la contraseña. Bloqueado = ni siquiera se prueba la contraseña.
"""

import ipaddress

from django import forms
from django.conf import settings
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.forms import AuthenticationForm
from django.db.models import Count, Max

from .models import BitacoraSesion, IntentoLogin, Usuario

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


def _desde(usuario):
    """Desde cuándo cuentan los fallos de `usuario` (ya limpio): su último inicio de sesión
    correcto o su último cambio de contraseña, el más reciente. None = desde siempre
    (por ejemplo, un nombre que ni existe)."""
    cuenta = Usuario.objects.filter(username__iexact=usuario).first()
    if cuenta is None:
        return None
    ultimo_ok = BitacoraSesion.objects.filter(usuario=cuenta).aggregate(m=Max("inicio"))["m"]
    fechas = [f for f in (ultimo_ok, cuenta.password_cambiada) if f]
    return max(fechas) if fechas else None


def _fallos(usuario, desde):
    """Fallos que cuentan para el bloqueo.

    SQL aproximado:
        SELECT ... FROM usuarios_intentologin
         WHERE usuario = 'ana' AND NOT bloqueado
           AND fecha > GREATEST(<último inicio correcto>, <último cambio de contraseña>);
    """
    # Los intentos hechos mientras ya estaba bloqueado no cuentan (se registran, pero aparte).
    fallos = IntentoLogin.objects.filter(usuario=usuario, bloqueado=False)
    return fallos.filter(fecha__gt=desde) if desde else fallos


def esta_bloqueado(usuario, ip):
    """True si ese usuario ya juntó LOGIN_INTENTOS fallos seguidos desde esa IP."""
    usuario = _limpiar(usuario)
    return _fallos(usuario, _desde(usuario)).filter(ip=ip).count() >= settings.LOGIN_INTENTOS


def ips_bloqueadas(cuenta):
    """IPs desde las que `cuenta` (un Usuario) está bloqueado. Para la ficha del panel.

    SQL aproximado: SELECT ip FROM usuarios_intentologin WHERE ... GROUP BY ip HAVING count(*) >= 5;
    """
    usuario = _limpiar(cuenta.username)
    return [
        str(f["ip"]) for f in _fallos(usuario, _desde(usuario)).values("ip").annotate(n=Count("id"))
        .filter(n__gte=settings.LOGIN_INTENTOS).order_by("ip")
    ]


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

    bloqueado = False

    def clean(self):
        usuario = self.data.get("username", "")
        ip = ip_cliente(self.request)
        self.bloqueado = esta_bloqueado(usuario, ip)
        if self.bloqueado:
            registrar(self.request, usuario, bloqueado=True)
            raise self._error_bloqueo()
        try:
            return super().clean()
        except forms.ValidationError:
            # Este fallo ya lo guardó al_fallar(). Si fue el 5.º, se avisa de una vez.
            self.bloqueado = esta_bloqueado(usuario, ip)
            if self.bloqueado:
                raise self._error_bloqueo()
            raise

    def _error_bloqueo(self):
        return forms.ValidationError(
            "Tu usuario quedó bloqueado en esta PC por demasiados intentos fallidos. "
            "Pide a un ADMIN que restablezca tu contraseña para volver a entrar.",
            code="bloqueado",
        )


class FormularioLogin(FrenoMixin, AuthenticationForm):
    """Login del portal (/login/)."""


class FormularioLoginAdmin(FrenoMixin, AdminAuthenticationForm):
    """Login del panel (/admin/login/): tiene su propia pantalla, así que también necesita el freno."""
