"""Interruptores de campos que se pueden ocultar sin borrarlos de la base (Dave, 10-dic-2026).

Es un *context processor* (igual que core/menu.py): Django lo llama en cada página y lo que
devuelve queda disponible en TODAS las plantillas. Así cualquier plantilla puede escribir

    {% if MOSTRAR_NO_PARTE %} … {% endif %}

sin que cada vista lo tenga que mandar. El valor vive en config/settings.py.
"""

from django.conf import settings


def campos(request):
    return {"MOSTRAR_NO_PARTE": settings.MOSTRAR_NO_PARTE}
