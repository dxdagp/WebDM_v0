from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import render

from . import respaldos as reglas_respaldo
from .models import RegistroRespaldo


def es_admin(usuario):
    from usuarios.permisos import roles_de

    return "ADMIN" in roles_de(usuario)


@login_required  # si no hay sesión, redirige a LOGIN_URL
def inicio(request):
    """Página de inicio. Confirma quién eres y, a ADMIN, le avisa si el respaldo falló."""
    grupos = request.user.groups.values_list("name", flat=True)
    alerta = reglas_respaldo.alerta() if es_admin(request.user) else None
    return render(request, "core/inicio.html", {"grupos": grupos, "alerta_respaldo": alerta})


@login_required
def respaldos(request):
    """Pantalla Respaldos (solo ADMIN): los últimos 30 respaldos nocturnos.

    SQL: SELECT ... FROM core_registrorespaldo ORDER BY inicio DESC LIMIT 30;
    """
    if not es_admin(request.user):
        raise PermissionDenied("La pantalla Respaldos es solo para ADMIN.")
    return render(request, "core/respaldos.html", {
        "registros": RegistroRespaldo.objects.all()[:30],
        "alerta_respaldo": reglas_respaldo.alerta(),
    })
