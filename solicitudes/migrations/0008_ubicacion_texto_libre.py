"""Ubicación de la refacción: de llave foránea al catálogo a texto libre (pedido de Dave, 2-dic-2026).

Se hace en 4 pasos para NO perder lo que ya está capturado:
  1. Columna nueva de texto "ubicacion_texto".
  2. Copiar ahí el CÓDIGO del catálogo de cada partida (MOTOR, FRENOS...).
  3. Borrar la llave foránea vieja "ubicacion_id".
  4. Renombrar "ubicacion_texto" a "ubicacion".
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("solicitudes", "0007_bloqueo_desbloqueo"),
        ("catalogos", "0003_tipo_servicio"),
    ]

    operations = [
        migrations.AddField(
            model_name="detallealta",
            name="ubicacion_texto",
            field=models.CharField("ubicación de la refacción", max_length=20, blank=True, default=""),
            preserve_default=False,  # el default "" solo sirve para llenar los renglones que ya existen
        ),
        migrations.RunSQL(
            # Hacia adelante: el código del catálogo pasa a ser el texto.
            sql="""
                UPDATE solicitudes_detallealta
                   SET ubicacion_texto = (SELECT u.codigo FROM catalogos_ubicacionrefaccion u
                                           WHERE u.id = solicitudes_detallealta.ubicacion_id)
                 WHERE ubicacion_id IS NOT NULL;
            """,
            # Hacia atrás (solo si se revierte): el texto vuelve a buscar su renglón del catálogo.
            reverse_sql="""
                UPDATE solicitudes_detallealta
                   SET ubicacion_id = (SELECT u.id FROM catalogos_ubicacionrefaccion u
                                        WHERE u.codigo = solicitudes_detallealta.ubicacion_texto)
                 WHERE ubicacion_texto <> '';
            """,
        ),
        migrations.RemoveField(model_name="detallealta", name="ubicacion"),
        migrations.RenameField(model_name="detallealta", old_name="ubicacion_texto", new_name="ubicacion"),
    ]
