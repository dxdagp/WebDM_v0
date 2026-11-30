"""Modelos generales del portal.

RegistroRespaldo (fase 5, aprobado por Dave el 30-nov-2026): la información general de
cada respaldo nocturno, para que ADMIN la vea en la pantalla Respaldos sin entrar al servidor.
Solo datos generales: fecha, resultado, tamaños, duración y el motivo si falló.
Los respaldos en sí (los archivos) siguen en /var/backups/webdm, no en la base.
"""

from django.db import models


class RegistroRespaldo(models.Model):
    class Resultado(models.TextChoices):
        OK = "OK", "OK"
        ERROR = "ERROR", "Error"

    inicio = models.DateTimeField()
    fin = models.DateTimeField()
    resultado = models.CharField(max_length=5, choices=Resultado.choices)
    # Tamaños en bytes. Nulos si ese archivo no se llegó a generar (por ejemplo, si pg_dump falló).
    tamano_base = models.BigIntegerField(null=True, blank=True)
    tamano_imagenes = models.BigIntegerField(null=True, blank=True)
    # Últimos renglones de la bitácora cuando falla (contraseña mala, disco lleno…). Vacío si fue OK.
    motivo = models.TextField(blank=True)

    class Meta:
        ordering = ["-inicio"]
        verbose_name = "registro de respaldo"
        verbose_name_plural = "registros de respaldo"

    def __str__(self):
        return f"{self.inicio:%Y-%m-%d %H:%M} {self.resultado}"

    @property
    def duracion(self):
        """Duración en segundos (entero)."""
        return int((self.fin - self.inicio).total_seconds())
