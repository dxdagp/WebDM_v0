"""Se elimina el catálogo de ubicaciones de refacción: la ubicación ya es texto libre (2-dic-2026).

Corre DESPUÉS de solicitudes 0008, que ya copió los códigos a las partidas y quitó la llave foránea.
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("catalogos", "0003_tipo_servicio"),
        ("solicitudes", "0008_ubicacion_texto_libre"),
    ]

    operations = [
        migrations.DeleteModel(name="UbicacionRefaccion"),
    ]
