"""Cartas petición y tabla de dotaciones ZMMR109 (diseño aprobado por Dave, 14-dic-2026).

Piezas:
  - Combustible y Motivo: catálogos (se desactivan, no se borran).
  - Dotacion: el ESPEJO de la tabla Z ZMMR109 de SAP en su estado NORMAL (base). La llave es
    Centro + Equipo + Material (combustible): un económico tiene un renglón por combustible.
  - HistorialDotacion: cada cambio a la base, con el valor de antes y el de después.
  - Carta: la cabecera del memo (ticket, fecha, folio del memo, motivo).
  - PartidaCarta: un renglón de la carta = un Centro + Equipo + Material, con lo que pide cambiar.

Los cambios TEMPORALES no tocan la base: viven solo en la partida. Los PERMANENTES actualizan la
base cuando DM marca la carta como aplicada en SAP. Ver docs/cartas-fase-c1.md.
"""

from django.conf import settings
from django.db import models

# Los 7 días en el orden de la tabla ZMMR109. (campo, encabezado corto, nombre)
DIAS = [
    ("lunes", "L", "Lunes"),
    ("martes", "M", "Martes"),
    ("miercoles", "X", "Miércoles"),
    ("jueves", "J", "Jueves"),
    ("viernes", "V", "Viernes"),
    ("sabado", "S", "Sábado"),
    ("domingo", "D", "Domingo"),
]
CAMPOS_DIAS = [d[0] for d in DIAS]
# Las 9 casillas de ZMMR109, en su orden: Fuera de servicio, los 7 días y Reserva (Dave, 14-dic-2026).
CASILLAS = ["fuera_servicio", *CAMPOS_DIAS, "reserva"]
# Los datos de un renglón que se pueden cambiar (todo menos la llave).
CAMPOS_VALOR = ["centro_coste", "carga_maxima", *CASILLAS]


class Combustible(models.Model):
    """El "Material" de ZMMR109. Ej.: 260073 = GASOLINA MAGNA. Lo llena la migración 0002."""

    codigo = models.CharField("código de material", max_length=18, unique=True)
    descripcion = models.CharField("descripción", max_length=60)
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ["codigo"]

    def __str__(self):
        return f"{self.codigo} · {self.descripcion}"


class Motivo(models.Model):
    """Agrupador de las cartas (Dave, 14-dic-2026: "una lista creada previamente")."""

    nombre = models.CharField(max_length=80, unique=True)
    activo = models.BooleanField(default=True, help_text="Desmarca para ocultarlo en cartas nuevas sin borrarlo.")

    class Meta:
        ordering = ["nombre"]
        verbose_name = "motivo de carta"
        verbose_name_plural = "motivos de carta"

    def __str__(self):
        return self.nombre


class Dotacion(models.Model):
    """Un renglón de la tabla ZMMR109 en su estado normal.

    El equipo no tiene que existir en el maestro de equipos de SAP (Dave): solo vive en esta tabla.
    """

    class Origen(models.TextChoices):
        IMPORTACION = "IMPORTACION", "Importado del TXT de ZMMR109"
        CARTA = "CARTA", "Alta desde una carta petición"

    centro = models.CharField(max_length=4)
    equipo = models.CharField("equipo (económico)", max_length=30)
    combustible = models.ForeignKey(Combustible, on_delete=models.PROTECT, verbose_name="material (combustible)")
    centro_coste = models.CharField("centro de coste", max_length=10)
    # Litros con hasta 3 decimales, como en ZMMR109: 40.000 = 40 litros.
    carga_maxima = models.DecimalField("carga máxima", max_digits=10, decimal_places=3)
    fuera_servicio = models.BooleanField("fuera de servicio", default=False)
    lunes = models.BooleanField(default=False)
    martes = models.BooleanField(default=False)
    miercoles = models.BooleanField("miércoles", default=False)
    jueves = models.BooleanField(default=False)
    viernes = models.BooleanField(default=False)
    sabado = models.BooleanField("sábado", default=False)
    domingo = models.BooleanField(default=False)
    reserva = models.BooleanField(default=False)
    origen = models.CharField(max_length=12, choices=Origen.choices, default=Origen.IMPORTACION)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "dotación (ZMMR109)"
        verbose_name_plural = "dotaciones (ZMMR109)"
        ordering = ["centro", "equipo", "combustible__codigo"]
        constraints = [
            # La llave de ZMMR109 (Dave): PostgreSQL rechaza un segundo renglón con la misma llave.
            models.UniqueConstraint(fields=["centro", "equipo", "combustible"], name="dotacion_llave_zmmr109"),
        ]

    def __str__(self):
        return f"{self.centro} · {self.equipo} · {self.combustible.codigo}"

    def valores(self):
        """Los datos del renglón como diccionario (lo que se guarda como 'antes' y 'nuevo')."""
        return {
            "centro_coste": self.centro_coste,
            "carga_maxima": f"{self.carga_maxima:.3f}",
            **{c: getattr(self, c) for c in CASILLAS},
        }

    def dias_texto(self):
        """'L M X J V S D' con solo los días permitidos, por ejemplo 'L M X J V'."""
        return " ".join(corto for campo, corto, _ in DIAS if getattr(self, campo)) or "Ninguno"


class HistorialDotacion(models.Model):
    """Bitácora de la base: alta, importación o cambio permanente por carta."""

    class Origen(models.TextChoices):
        IMPORTACION = "IMPORTACION", "Importación del TXT"
        ALTA_CARTA = "ALTA_CARTA", "Alta desde carta"
        CARTA = "CARTA", "Cambio permanente por carta"

    dotacion = models.ForeignKey(Dotacion, on_delete=models.CASCADE, related_name="historial")
    fecha = models.DateTimeField(auto_now_add=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    origen = models.CharField(max_length=12, choices=Origen.choices)
    carta = models.ForeignKey("Carta", on_delete=models.PROTECT, null=True, blank=True)
    antes = models.JSONField(null=True, blank=True)  # null = era alta
    despues = models.JSONField()

    class Meta:
        verbose_name = "historial de dotación"
        verbose_name_plural = "historial de dotaciones"
        ordering = ["-fecha", "-id"]


class ContadorCarta(models.Model):
    """Último consecutivo de folio CP por año (mismo truco que solicitudes/folios.py)."""

    anio = models.PositiveSmallIntegerField("año", unique=True)
    ultimo = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "contador de folios de cartas"
        verbose_name_plural = "contadores de folios de cartas"

    def __str__(self):
        return f"CP {self.anio}: {self.ultimo}"


class Carta(models.Model):
    """Cabecera de la carta petición. Solo DM la registra (no se solicita por el portal)."""

    class Estado(models.TextChoices):
        REGISTRADA = "REGISTRADA", "Registrada"  # alguna partida pendiente de aplicar en SAP
        APLICADA = "APLICADA", "Aplicada"  # ninguna pendiente
        RECHAZADA = "RECHAZADA", "Rechazada"  # todas rechazadas

    folio = models.CharField(max_length=20, unique=True)
    ticket = models.CharField("No. de ticket", max_length=30)
    # La fecha del memo es INFORMATIVA (Dave): suele llegar días después, con la factura.
    fecha_carta = models.DateField("fecha de la carta")
    folio_memo = models.CharField("folio del memo", max_length=40, blank=True)
    motivo = models.ForeignKey(Motivo, on_delete=models.PROTECT)
    observaciones = models.TextField(blank=True)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.REGISTRADA)
    registrada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="cartas")
    registrada = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-registrada", "-id"]
        verbose_name = "carta petición"
        verbose_name_plural = "cartas petición"

    def __str__(self):
        return self.folio


class PartidaCarta(models.Model):
    """Un renglón de la carta: un Centro + Equipo + Material y lo que pide.

    `antes` = la base en el momento de registrar; `nuevo` = cómo debe quedar en SAP.
    Para regresar a la normalidad un temporal se usa la base ACTUAL de la dotación.
    """

    class Duracion(models.TextChoices):
        TEMPORAL = "T", "Temporal"  # hasta las 8:50 del día siguiente a aplicarse
        PERMANENTE = "P", "Permanente"  # cambia la base

    class Estado(models.TextChoices):
        PENDIENTE = "PENDIENTE", "Pendiente"
        APLICADA = "APLICADA", "Aplicada"
        RECHAZADA = "RECHAZADA", "Rechazada"
        REEMPLAZADA = "REEMPLAZADA", "Reemplazada"  # una carta posterior pidió lo mismo (gana la nueva)
        REVERTIDA = "REVERTIDA", "Regresada a la normalidad"

    carta = models.ForeignKey(Carta, on_delete=models.CASCADE, related_name="partidas")
    numero = models.PositiveIntegerField()
    dotacion = models.ForeignKey(Dotacion, on_delete=models.PROTECT, related_name="partidas")
    duracion = models.CharField(max_length=1, choices=Duracion.choices, default=Duracion.TEMPORAL)
    es_alta = models.BooleanField("alta en la tabla", default=False)
    antes = models.JSONField(null=True, blank=True)  # null en un alta
    nuevo = models.JSONField()
    cambios = models.CharField(max_length=300, blank=True)  # resumen legible: "CARGA 30.000 → 40.000; DÍAS J"
    # Sustitución (Dave): este equipo sustituye a otro; si se pidió bloquear, la carta lleva otra
    # partida para el sustituido con Fuera de servicio, que apunta aquí con `bloqueo_de`.
    sustituye_a = models.ForeignKey(Dotacion, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    bloqueo_de = models.ForeignKey("self", on_delete=models.CASCADE, null=True, blank=True, related_name="bloqueos")
    observacion = models.CharField("observación", max_length=200, blank=True)
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.PENDIENTE)
    motivo_rechazo = models.CharField(max_length=200, blank=True)
    reemplazada_por = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    aplicada = models.DateTimeField(null=True, blank=True)
    revertida = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["carta", "numero"]
        verbose_name = "partida de carta"
        verbose_name_plural = "partidas de carta"
        constraints = [models.UniqueConstraint(fields=["carta", "numero"], name="partida_carta_numero_unico")]

    def __str__(self):
        return f"{self.carta.folio} · {self.numero}"
