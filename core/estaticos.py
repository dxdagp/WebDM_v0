"""Que el navegador baje la versión NUEVA de un CSS o JS después de actualizar (bug del 3-dic-2026).

Nginx le dice al navegador que guarde /static/ una semana (expires 7d). Al cambiar exportar.js,
las PCs siguieron usando la copia vieja y "Copiar al portapapeles" no hacía nada.

Solución: cada liga a un estático lleva ?v=<fecha del archivo>. collectstatic copia los archivos que
cambiaron, su fecha cambia, la liga cambia y el navegador lo baja de nuevo. Los que no cambiaron
siguen saliendo de la memoria del navegador.

En desarrollo (sin carpeta staticfiles) el archivo no existe ahí y la liga queda igual que antes.
"""

import os

from django.contrib.staticfiles.storage import StaticFilesStorage


class EstaticosConVersion(StaticFilesStorage):
    def url(self, name):
        url = super().url(name)
        try:
            version = int(os.path.getmtime(self.path(name)))
        except (OSError, ValueError):
            return url
        return f"{url}?v={version}"
