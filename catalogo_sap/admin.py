from django.contrib import admin

from . import historial
from .models import (ErrorImportacion, HistorialMaterial, Importacion, ImportacionMateriales, ImportacionServicios,
                     MaterialCatalogo, MaterialCentro, MaterialSAP, ServicioCatalogo)


class MaterialCentroInline(admin.TabularInline):
    model = MaterialCentro
    extra = 0
    readonly_fields = ("agregado",)


class HistorialInline(admin.TabularInline):
    """Historial del material: solo lectura, lo escribe WebDM."""

    model = HistorialMaterial
    fk_name = "material"
    extra = 0
    can_delete = False
    fields = ("fecha", "tipo", "origen", "folio", "centro", "campo", "antes", "despues", "solicitante", "usuario")
    readonly_fields = fields
    ordering = ("fecha", "id")

    def has_add_permission(self, request, obj=None):
        return False


class CatalogoAdminBase(admin.ModelAdmin):
    """Base para el catálogo de materiales y el de servicios: la misma tabla, filtrada por es_servicio.

    SQL de la lista:  SELECT ... FROM catalogo_sap_materialsap WHERE es_servicio = false|true ORDER BY codigo

    Alta a mano (pedido de Dave, 1-dic-2026): el formulario va en dos columnas, datos generales a la
    izquierda y los de la unidad a la derecha. Origen, Folio, Partida e Importación ya no se capturan:
    al guardar quedan origen ADMIN y folio "ADMIN", y el historial anota el alta como creada por administrador.
    """

    es_servicio = False
    generales = ()  # columna izquierda
    unidad = ()     # columna derecha: refacción y unidad (solo materiales)
    # Datos de dónde vino el registro: no se capturan; al editar se muestran de solo lectura.
    datos_origen = ("origen", "folio_origen", "partida_origen", "importacion", "solicitado_por", "creado")

    class Media:
        css = {"all": ["css/admin_catalogo.css"]}

    def get_queryset(self, request):
        return super().get_queryset(request).filter(es_servicio=self.es_servicio)

    def get_fieldsets(self, request, obj=None):
        # En el alta, "Solicitado por" se captura; al editar ya es parte del origen (solo lectura).
        generales = list(self.generales) + ([] if obj else ["creado_por"])
        fieldsets = [("Datos generales", {"fields": generales, "classes": ["wd-columna"]})]
        if self.unidad:
            fieldsets.append(("Refacción y unidad", {"fields": self.unidad, "classes": ["wd-columna"]}))
        if obj:
            fieldsets.append(("Origen", {"fields": self.datos_origen, "classes": ["wd-ancho"]}))
        return fieldsets

    def get_readonly_fields(self, request, obj=None):
        return self.datos_origen if obj else ()

    @admin.display(description="solicitado por")
    def solicitado_por(self, obj):
        return obj.creado_por

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        campo = super().formfield_for_dbfield(db_field, request, **kwargs)
        if db_field.name == "creado_por":
            campo.label = "Solicitado por"
            # Sin los iconos de editar / agregar / eliminar / ver usuario junto a la lista (Dave, 1-dic-2026):
            # aquí solo se elige quién lo pidió; los usuarios se administran en su propia pantalla.
            # (Django envuelve la lista en RelatedFieldWidgetWrapper DESPUÉS de formfield_for_foreignkey;
            # por eso se apaga aquí, ya envuelta.)
            w = campo.widget
            w.can_add_related = w.can_change_related = w.can_delete_related = w.can_view_related = False
        return campo

    def get_changeform_initial_data(self, request):
        # Propone al administrador como solicitante; se puede cambiar por quien lo pidió.
        return {"creado_por": request.user.pk, **super().get_changeform_initial_data(request)}

    def save_model(self, request, obj, form, change):
        obj.es_servicio = self.es_servicio  # lo que se guarde aquí queda en su catálogo
        if not change:
            obj.origen = MaterialSAP.Origen.ADMIN
            obj.folio_origen = "ADMIN"
        super().save_model(request, obj, form, change)

    def save_related(self, request, form, formsets, change):
        """Después de guardar los Centros (los inlines), escribe el historial del alta o de los Centros nuevos."""
        super().save_related(request, form, formsets, change)
        nuevos = [mc for fs in formsets if fs.model is MaterialCentro for mc in fs.new_objects]
        # Si el material ya estaba bloqueado (ZB) en un Centro que tenía ANTES de guardar, los Centros
        # agregados ahora nacen con ZB (Dave, 4-dic-2026).  UPDATE ... SET status = 'ZB' WHERE id = %s
        heredados = []
        if change and form.instance.status_al_ampliar(excepto=[mc.pk for mc in nuevos]):
            for mc in nuevos:
                if mc.status != MaterialCentro.Status.BLOQUEADO:
                    mc.status = MaterialCentro.Status.BLOQUEADO
                    mc.save(update_fields=["status"])
                    heredados.append(mc.centro.codigo)
        centros = [mc.centro.codigo for mc in nuevos]
        if not change or centros:
            historial.alta_admin(form.instance, request.user, centros, nuevo=not change, heredados=heredados)


@admin.register(MaterialCatalogo)
class MaterialCatalogoAdmin(CatalogoAdminBase):
    list_display = ("codigo", "descripcion", "tipo_material", "umb", "grupo_articulos", "origen", "folio_origen")
    list_filter = ("origen", "tipo_material")
    search_fields = ("codigo", "descripcion", "no_parte_original")
    generales = ("codigo", "descripcion", "tipo_material", "umb", "grupo_articulos", "peticion_borrado")
    # Columna derecha (Dave, 1-dic-2026): No. parte arriba y Ubicación debajo de Año modelo.
    unidad = ("no_parte_original", "tipo_unidad", "marca", "version", "anio_modelo", "ubicacion", "compatibilidad")
    inlines = [MaterialCentroInline, HistorialInline]


@admin.register(ServicioCatalogo)
class ServicioCatalogoAdmin(CatalogoAdminBase):
    es_servicio = True
    list_display = ("codigo", "descripcion", "tipo_material", "umb", "grupo_articulos", "origen", "folio_origen")
    list_filter = ("origen", "tipo_material")
    search_fields = ("codigo", "descripcion")
    # Los servicios no tienen Centro, datos de refacción, de unidad ni petición de borrado.
    generales = ("codigo", "descripcion", "tipo_material", "umb", "grupo_articulos")
    inlines = [HistorialInline]


class ErrorImportacionInline(admin.TabularInline):
    model = ErrorImportacion
    extra = 0
    can_delete = False
    readonly_fields = ("linea", "codigo_sap", "centro", "mensaje")

    def has_add_permission(self, request, obj=None):
        return False


class ImportacionAdminBase(admin.ModelAdmin):
    """Una importación es un registro histórico: nada se edita ni se borra (pedido de Dave, 28-nov-2026)."""

    catalogo = Importacion.Catalogo.MATERIALES
    list_display = ("fecha", "usuario", "nombre_archivo", "importados", "errores")
    readonly_fields = ("catalogo", "usuario", "fecha", "nombre_archivo", "importados", "errores")
    inlines = [ErrorImportacionInline]

    def get_queryset(self, request):
        return super().get_queryset(request).filter(catalogo=self.catalogo)

    def has_add_permission(self, request):
        # Las importaciones se hacen desde su pantalla (fase 4), no a mano aquí.
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ImportacionMateriales)
class ImportacionMaterialesAdmin(ImportacionAdminBase):
    pass


@admin.register(ImportacionServicios)
class ImportacionServiciosAdmin(ImportacionAdminBase):
    catalogo = Importacion.Catalogo.SERVICIOS
