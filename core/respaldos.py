"""Reglas de la pantalla Respaldos (fase 5)."""

from datetime import timedelta

from django.utils import timezone

from .models import RegistroRespaldo

# El respaldo corre cada noche a las 00:30. Si el último OK tiene más de 26 horas,
# es que anoche no corrió o falló (24 h + 2 h de holgura).
HORAS_ALERTA = 26


def alerta():
    """Texto del aviso rojo para ADMIN, o None si todo está bien.

    SQL (una consulta): SELECT ... FROM core_registrorespaldo ORDER BY inicio DESC LIMIT 1;
    """
    ultimo = RegistroRespaldo.objects.first()  # ordering = ["-inicio"]: el más reciente
    if ultimo is None:
        return "Todavía no hay ningún respaldo registrado."
    if ultimo.resultado == RegistroRespaldo.Resultado.ERROR:
        return f"El último respaldo ({timezone.localtime(ultimo.inicio):%d/%m/%Y %H:%M}) falló."
    if timezone.now() - ultimo.inicio > timedelta(hours=HORAS_ALERTA):
        return f"El último respaldo es del {timezone.localtime(ultimo.inicio):%d/%m/%Y %H:%M}: tiene más de {HORAS_ALERTA} horas."
    return None
