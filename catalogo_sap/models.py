"""Catálogo SAP interno (Revisión 3, secciones 9 y 12).

Es una copia de consulta de los materiales y servicios que ya existen en SAP:
qué código tienen y en qué Centros existen. Se llena de dos formas:
1. Importando un TXT exportado de SAP (origen IMPORT).
2. Cuando DM termina una partida de alta en WebDM (origen WEBDM).
3. A mano, en Administración (origen ADMIN, folio "ADMIN"; pedido de Dave, 1-dic-2026).
"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

# Un Código SAP son exactamente 6 dígitos. Lo validamos en dos niveles:
# - Este validador da un mensaje claro en formularios (nivel Django).
# - La CheckConstraint de abajo impide que entre basura aunque alguien
#   inserte directo en la base (nivel PostgreSQL).
validar_codigo_sap = RegexValidator(r"^\d{6}$", "El Código SAP debe tener exactamente 6 dígitos.")


class AnioModeloField(models.CharField):
    """Año modelo de la unidad: un año ("2024") o un rango ("2021-2026"). Pedido de Dave, 10-dic-2026.

    Antes era un número (PositiveSmallIntegerField). Ahora es texto de 9 caracteres porque un
    rango no cabe en un número. En la base es un varchar(9) NOT NULL; vacío = "".

    to_python normaliza ("2021 - 2026" -> "2021-2026") y valida (4 dígitos, 1900-2100, inicio <= fin).
    Django lo llama en full_clean(), así que aplica también en Administración (admin de Django).
    """

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("max_length", 9)
        kwargs.setdefault("blank", True)
        kwargs.setdefault("default", "")
        super().__init__(*args, **kwargs)

    def to_python(self, value):
        from solicitudes.normalizar import anio_modelo  # módulo sin modelos: no hay importación circular

        valor, error = anio_modelo(super().to_python(value))
        if error:
            raise ValidationError(error, code="anio_modelo")
        return valor

    def formfield(self, **kwargs):
        # En Administración la caja acepta 11 caracteres para poder escribir "2021 - 2026";
        # to_python lo deja en "2021-2026" (9) antes de guardar.
        return super().formfield(**{"max_length": 11, **kwargs})


class MaterialSAP(models.Model):
    class Origen(models.TextChoices):
        IMPORT = "IMPORT", "Importado de SAP"
        WEBDM = "WEBDM", "Alta en WebDM"
        # Alta a mano en Administración (Dave, 1-dic-2026): no viene de una solicitud ni de un TXT.
        ADMIN = "ADMIN", "Creado por administrador"

    codigo = models.CharField("Código SAP", max_length=6, validators=[validar_codigo_sap])
    descripcion = models.CharField("descripción", max_length=40)
    # Texto y no llave foránea: el TXT de SAP puede traer tipos o UMB que aún
    # no existen en los catálogos de WebDM, y la importación no debe fallar por eso.
    tipo_material = models.CharField("tipo de material", max_length=10)
    umb = models.CharField("UMB", max_length=10, blank=True)
    no_parte_original = models.CharField("No. Parte Original", max_length=40, blank=True)
    grupo_articulos = models.CharField("grupo de artículos", max_length=20, blank=True)
    # Resto de los datos del alta AMAT_ZRA (pedido de Dave): el catálogo muestra TODAS las columnas.
    # El TXT de SAP no los trae, así que en lo importado quedan vacíos; el alta en WebDM los llena.
    ubicacion = models.CharField("ubicación de la refacción", max_length=20, blank=True)
    tipo_unidad = models.CharField("tipo de unidad", max_length=40, blank=True)
    marca = models.CharField("marca de la unidad", max_length=40, blank=True)
    version = models.CharField("versión de la unidad", max_length=40, blank=True)
    anio_modelo = AnioModeloField("año modelo")  # "2024" o "2021-2026" (texto desde el 10-dic-2026)
    compatibilidad = models.CharField("compatibilidad entre unidades", max_length=40, blank=True)
    # Petición de borrado (Dave, 30-nov-2026): X = marcado para borrado, vacío = no. Es del MATERIAL (todos sus
    # Centros). Llega al importar el TXT y solo ADMIN la cambia en la ficha del material. Sin flujo; servicios no la usan.
    peticion_borrado = models.CharField("petición de borrado", max_length=1, blank=True)
    es_servicio = models.BooleanField(default=False)
    origen = models.CharField(max_length=10, choices=Origen.choices)
    folio_origen = models.CharField("folio de origen", max_length=30, blank=True,
                                    help_text='Folio de la solicitud (WEBDM) o "ADMIN" si se creó en Administración.')
    # La partida que dio de alta el material (origen WEBDM): de ahí salen sus imágenes.
    partida_origen = models.OneToOneField("solicitudes.Partida", on_delete=models.SET_NULL, null=True, blank=True,
                                          related_name="material_catalogo")
    importacion = models.ForeignKey("Importacion", on_delete=models.PROTECT, null=True, blank=True)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "material SAP"
        verbose_name_plural = "catálogo SAP"
        ordering = ["codigo"]
        # Permisos de PANTALLA (Dave, 4-dic-2026): ADMIN los marca en un grupo creado en el panel
        # (Administración > Grupos) para dar acceso de consulta sin programar. Ver core/menu.py.
        permissions = [
            ("ver_catalogo_materiales", "Ver catálogo de materiales"),
            ("ver_catalogo_servicios", "Ver catálogo de servicios"),
        ]
        constraints = [
            # `codigo ~ '^\d{6}$'` en SQL: el operador ~ de PostgreSQL compara con una expresión regular.
            models.CheckConstraint(condition=Q(codigo__regex=r"^\d{6}$"), name="materialsap_codigo_6_digitos"),
            # Materiales y servicios son catálogos independientes (Dave, 28-nov-2026): el mismo
            # código puede existir como material ZRA y como servicio. Único DENTRO de cada catálogo.
            models.UniqueConstraint(fields=["codigo", "es_servicio"], name="materialsap_codigo_unico_por_catalogo"),
            models.CheckConstraint(condition=Q(peticion_borrado__in=["", "X"]), name="materialsap_borrado_valido"),
        ]

    def __str__(self):
        return f"{self.codigo} · {self.descripcion}"


class MaterialCentro(models.Model):
    """En qué Centros existe cada material. Código SAP + Centro no se repite (sección 17.1)."""

    class Status(models.TextChoices):
        # Status del material en el Centro (pedido de Dave, 30-nov-2026): ZB = bloqueado, vacío = desbloqueado.
        DESBLOQUEADO = "", "Desbloqueado"
        BLOQUEADO = "ZB", "Bloqueado (ZB)"

    material = models.ForeignKey(MaterialSAP, on_delete=models.CASCADE, related_name="centros")
    centro = models.ForeignKey("catalogos.Centro", on_delete=models.PROTECT)
    # Datos que en SAP dependen del Centro (pedido de Dave, 28-nov-2026). Texto, como TIPO y UMB:
    # vienen del TXT de SAP y no deben fallar si aún no existen en los catálogos de WebDM.
    grupo_compras = models.CharField("grupo de compras", max_length=20, blank=True)
    categoria_valoracion = models.CharField("categoría de valoración", max_length=20, blank=True)
    cebe = models.CharField("Centro de Beneficio (CeBe)", max_length=20, blank=True)
    almacen = models.CharField("almacén", max_length=20, blank=True)
    # Se cambia importando el TXT de SAP o cuando DM finaliza un bloqueo / desbloqueo (STAT_ZRA).
    status = models.CharField("status", max_length=2, choices=Status.choices, blank=True, default=Status.DESBLOQUEADO)
    agregado = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "material por Centro"
        verbose_name_plural = "materiales por Centro"
        constraints = [
            models.UniqueConstraint(fields=["material", "centro"], name="material_centro_unico"),
            # PostgreSQL rechaza cualquier otro valor: CHECK (status IN ('', 'ZB')).
            models.CheckConstraint(condition=Q(status__in=["", "ZB"]), name="materialcentro_status_valido"),
        ]

    def __str__(self):
        return f"{self.material.codigo} en {self.centro.codigo}"


class Importacion(models.Model):
    """Una carga del TXT de SAP: quién, cuándo, qué archivo y el resumen."""

    class Catalogo(models.TextChoices):
        # Pedido de Dave (28-nov-2026): materiales y servicios son catálogos distintos,
        # con su propia importación, consulta y reportes.
        MATERIALES = "MATERIALES", "Materiales"
        SERVICIOS = "SERVICIOS", "Servicios"

    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    catalogo = models.CharField("catálogo", max_length=10, choices=Catalogo.choices, default=Catalogo.MATERIALES)
    fecha = models.DateTimeField(auto_now_add=True)
    nombre_archivo = models.CharField(max_length=255)
    importados = models.PositiveIntegerField(default=0)
    # Material + Centro que ya existían: se actualiza su Status y su Petición de borrado (Dave, 30-nov-2026).
    actualizados = models.PositiveIntegerField(default=0)
    sin_cambios = models.PositiveIntegerField("sin cambios", default=0)
    errores = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "importación"
        verbose_name_plural = "importaciones"
        ordering = ["-fecha"]

    def __str__(self):
        return f"{self.nombre_archivo} ({self.fecha:%Y-%m-%d %H:%M})"


class ErrorImportacion(models.Model):
    """Cada renglón del TXT que no se pudo importar, con su motivo."""

    importacion = models.ForeignKey(Importacion, on_delete=models.CASCADE, related_name="detalle_errores")
    linea = models.PositiveIntegerField("línea")
    codigo_sap = models.CharField(max_length=20, blank=True)
    centro = models.CharField(max_length=10, blank=True)
    mensaje = models.CharField(max_length=255)

    class Meta:
        verbose_name = "error de importación"
        verbose_name_plural = "errores de importación"
        ordering = ["linea"]


class HistorialMaterial(models.Model):
    """Bitácora de cada material o servicio del catálogo (pedido de Dave, 28-nov-2026):
    su alta, las ampliaciones a otros Centros y cada modificación, con folio y usuarios.

    Se escribe en el mismo momento en que cambia el catálogo (importar, terminar un alta,
    finalizar una ampliación o una modificación, corregir un código). Ver catalogo_sap/historial.py.
    """

    class Tipo(models.TextChoices):
        ALTA = "ALTA", "Alta"
        AMPLIACION = "AMPLIACION", "Ampliación a Centro"
        MODIFICACION = "MODIFICACION", "Modificación"
        CORRECCION_CODIGO = "CORRECCION_CODIGO", "Corrección de Código SAP"
        STATUS = "STATUS", "Status / petición de borrado"

    material = models.ForeignKey(MaterialSAP, on_delete=models.CASCADE, related_name="historial")
    fecha = models.DateTimeField(default=timezone.now)
    tipo = models.CharField(max_length=20, choices=Tipo.choices)
    origen = models.CharField(max_length=10, choices=MaterialSAP.Origen.choices)
    # De dónde vino: un folio de WebDM (partida) o una importación del TXT de SAP.
    folio = models.CharField(max_length=30, blank=True)
    partida = models.ForeignKey("solicitudes.Partida", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    importacion = models.ForeignKey(Importacion, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    solicitante = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="+", verbose_name="solicitó")
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                related_name="+", verbose_name="atendió", help_text="Quien lo aplicó al catálogo (DM o quien importó).")
    centro = models.CharField(max_length=4, blank=True)
    campo = models.CharField(max_length=40, blank=True)
    antes = models.CharField("valor anterior", max_length=100, blank=True)
    despues = models.CharField("valor nuevo", max_length=100, blank=True)

    class Meta:
        verbose_name = "movimiento del material"
        verbose_name_plural = "historial de materiales"
        ordering = ["material", "fecha", "id"]

    def __str__(self):
        return f"{self.material.codigo} · {self.get_tipo_display()}"


# --- Administración: materiales y servicios por separado (pedido de Dave, 28-nov-2026) -------------
# Son modelos "proxy": NO crean tablas nuevas. Usan las mismas tablas (catalogo_sap_materialsap y
# catalogo_sap_importacion) y solo sirven para que el panel muestre cada catálogo en su propia entrada.

class MaterialCatalogo(MaterialSAP):
    class Meta:
        proxy = True
        verbose_name = "material"
        verbose_name_plural = "catálogo de materiales"


class ServicioCatalogo(MaterialSAP):
    class Meta:
        proxy = True
        verbose_name = "servicio"
        verbose_name_plural = "catálogo de servicios"


class ImportacionMateriales(Importacion):
    class Meta:
        proxy = True
        verbose_name = "importación de materiales"
        verbose_name_plural = "importaciones de materiales"


class ImportacionServicios(Importacion):
    class Meta:
        proxy = True
        verbose_name = "importación de servicios"
        verbose_name_plural = "importaciones de servicios"
