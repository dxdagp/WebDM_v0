"""
Configuración principal de WebDM.

Regla de oro: nada secreto ni nada que cambie entre servidores (contraseñas,
modo DEBUG, nombre del servidor) se escribe aquí. Todo eso se lee de variables
de entorno, que en desarrollo vienen del archivo .env (ver .env.example).
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

# BASE_DIR es la carpeta raíz del proyecto (donde está manage.py).
# __file__ = config/settings.py -> .parent = config/ -> .parent = raíz.
BASE_DIR = Path(__file__).resolve().parent.parent

# Carga el archivo .env (si existe) a las variables de entorno del proceso.
# En producción normalmente no hay .env: systemd define las variables.
load_dotenv(BASE_DIR / ".env")


def env(nombre, default=None, obligatoria=False):
    """Lee una variable de entorno. Si es obligatoria y falta, detiene el arranque
    con un mensaje claro en vez de fallar más adelante de forma confusa."""
    valor = os.environ.get(nombre, default)
    if obligatoria and not valor:
        raise ImproperlyConfigured(f"Falta la variable de entorno {nombre}. Revisa tu archivo .env")
    return valor


def env_bool(nombre, default=False):
    """Convierte textos como 'true', '1', 'si' en True."""
    return str(env(nombre, default)).lower() in ("1", "true", "si", "sí", "yes")


# --- Seguridad básica -------------------------------------------------------

# Clave usada para firmar sesiones y tokens. Debe ser larga, aleatoria y secreta.
SECRET_KEY = env("DJANGO_SECRET_KEY", obligatoria=True)

# DEBUG muestra errores detallados en el navegador. Solo en desarrollo.
DEBUG = env_bool("DJANGO_DEBUG", False)

# Nombres de servidor desde los que se acepta tráfico, separados por coma.
ALLOWED_HOSTS = [h.strip() for h in env("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]

# --- Producción detrás de Nginx (fase 5) -------------------------------------
# En el servidor, el navegador habla con Nginx y Nginx le pasa la petición a Gunicorn.
# Estas opciones solo cambian algo si las activas en el .env del servidor.

# Direcciones completas (con http:// o https://) desde las que se aceptan formularios.
# Django la exige cuando el portal se abre por HTTPS. Ejemplo: https://webdm.empresa.local
CSRF_TRUSTED_ORIGINS = [o.strip() for o in env("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]

# DJANGO_HTTPS=true cuando el portal ya se abre con https:// (paso opcional de la guía).
HTTPS = env_bool("DJANGO_HTTPS", False)
if HTTPS:
    # Nginx atiende el HTTPS y le avisa a Django con la cabecera X-Forwarded-Proto.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    # Las cookies de sesión y de formularios solo viajan cifradas.
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True


# --- Aplicaciones -----------------------------------------------------------

INSTALLED_APPS = [
    # Aplicaciones que trae Django
    "django.contrib.admin",  # panel de administrador
    "django.contrib.auth",  # usuarios, grupos y permisos
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Aplicaciones de WebDM
    "usuarios",  # usuario propio, Centros autorizados, bitácora de sesiones
    "catalogos",  # Centros, almacenes, UMB, grupos… (catálogos de ADMIN)
    "catalogo_sap",  # catálogo SAP interno e importaciones
    "solicitudes",  # solicitudes, partidas, detalles por flujo y eventos
    "core",  # páginas generales (inicio)
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "usuarios.sesiones.SesionMiddleware",  # bitácora de actividad y cambio obligatorio de contraseña
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        # Carpeta templates/ en la raíz para plantillas compartidas (base.html, login).
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.menu.menu",  # menú lateral según roles (core/menu.py)
                "core.campos.campos",  # campos inactivos, p. ej. MOSTRAR_NO_PARTE (core/campos.py)
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


# --- Base de datos: PostgreSQL ----------------------------------------------

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("DB_NAME", "webdm"),
        "USER": env("DB_USER", "webdm"),
        "PASSWORD": env("DB_PASSWORD", obligatoria=True),
        "HOST": env("DB_HOST", "localhost"),
        "PORT": env("DB_PORT", "5432"),
        # Reutiliza la conexión hasta 60 s en vez de abrir una por petición.
        "CONN_MAX_AGE": 60,
    }
}


# --- Usuarios ---------------------------------------------------------------

# Usamos un modelo de usuario propio desde el primer día. Cambiarlo después de
# la primera migración es muy difícil; definirlo ahora cuesta casi nada.
AUTH_USER_MODEL = "usuarios.Usuario"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    # Revisión 3, sección 14: mínimo 8 caracteres.
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# La sesión expira tras 2 horas SIN actividad (Dave, 4-dic-2026; antes 30 minutos).
# SESSION_COOKIE_AGE fija la duración; SESSION_SAVE_EVERY_REQUEST reinicia el
# reloj en cada petición, así que solo expira si el usuario deja de usar WebDM.
SESSION_COOKIE_AGE = 2 * 60 * 60  # 7200 segundos
SESSION_SAVE_EVERY_REQUEST = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = True

# Freno a la fuerza bruta (usuarios/intentos.py): tantos intentos fallidos seguidos del mismo
# usuario desde la misma IP bloquean esa combinación hasta que ADMIN restablezca la contraseña.
LOGIN_INTENTOS = 5

# A dónde mandar al usuario para iniciar sesión, y a dónde después de entrar o salir.
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "inicio"
LOGOUT_REDIRECT_URL = "login"


# --- Idioma y zona horaria --------------------------------------------------

LANGUAGE_CODE = "es-mx"
TIME_ZONE = env("DJANGO_TIME_ZONE", "America/Mexico_City")
USE_I18N = True
# Las fechas se guardan en UTC en la base y se muestran en TIME_ZONE.
USE_TZ = True


# --- Archivos estáticos y adjuntos ------------------------------------------

# Estáticos = CSS, JS, imágenes del propio portal.
STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
# En producción, `collectstatic` copia todo aquí y Nginx lo sirve directamente.
STATIC_ROOT = BASE_DIR / "staticfiles"
# Las ligas a estáticos llevan ?v=<fecha del archivo> para que el navegador no use un JS viejo (core/estaticos.py).
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "core.estaticos.EstaticosConVersion"},
}

# Media = archivos que suben los usuarios (adjuntos de solicitudes).
MEDIA_URL = "media/"
MEDIA_ROOT = Path(env("DJANGO_MEDIA_ROOT", BASE_DIR / "media"))

# Las pruebas guardan sus imágenes en una carpeta temporal (ver config/test_runner.py).
TEST_RUNNER = "config.test_runner.Runner"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Tamaño de las capturas (pedido de Dave, 28-nov-2026) --------------------
# Django rechaza por seguridad un formulario con más de 1,000 campos (DATA_UPLOAD_MAX_NUMBER_FIELDS).
# Cada partida de la tabla manda ~16 campos en AMAT y ~8 en AMPL, así que el tope real era de
# ~60 partidas en AMAT y ~120 en AMPL. Ahora el tope es MAX_PARTIDAS por solicitud, y los límites
# de Django se calculan a partir de él (25 campos por partida, con holgura).
MAX_PARTIDAS = 2000
DATA_UPLOAD_MAX_NUMBER_FIELDS = MAX_PARTIDAS * 25
DATA_UPLOAD_MAX_MEMORY_SIZE = 20 * 1024 * 1024  # 20 MB de texto en el formulario (los archivos no cuentan)


# --- Campos inactivos (pedido de Dave, 10-dic-2026) ---------------------------
# "No. Parte Original" queda oculto y opcional en todo el portal: captura AMAT, consulta y ficha
# del catálogo, importación, modificación de materiales y modificación masiva. La columna NO se
# borra de la base (catalogo_sap_materialsap.no_parte_original y solicitudes_detallealta.no_parte_original):
# lo que ya tenga se conserva. Para reactivarlo algún día basta poner True y reiniciar el servicio.
MOSTRAR_NO_PARTE = False


# --- UMB fija de los servicios (pedido de Dave, 22-dic-2026) -------------------
# Las solicitudes ASER_ZSA solo se hacen con esta unidad: la celda UMB se ve pero no se edita.
# Para cambiarla no se toca el código: en el archivo .env se escribe otra (UMB_FIJA_SERVICIOS=H) o
# se deja vacía (UMB_FIJA_SERVICIOS=) para que cada quien vuelva a elegirla, y se reinicia WebDM.
# El código debe existir y estar activo en el catálogo de UMB.
UMB_FIJA_SERVICIOS = env("UMB_FIJA_SERVICIOS", "SER").strip().upper()


# --- Bitácora de errores: logs/webdm.log (fase 5) ----------------------------
# Con DEBUG=False el navegador solo muestra "Error del servidor (500)". El detalle
# (qué pasó, en qué archivo y línea) queda aquí para que lo revise el administrador.
# La carpeta se puede cambiar con DJANGO_LOG_DIR; por omisión es logs/ junto a manage.py.
LOG_DIR = Path(env("DJANGO_LOG_DIR", BASE_DIR / "logs"))
LOG_DIR.mkdir(parents=True, exist_ok=True)

LOGGING = {
    "version": 1,
    # Conserva los avisos que Django ya imprime en la consola (runserver).
    "disable_existing_loggers": False,
    "formatters": {
        # Ejemplo de renglón: 2026-11-30 18:40:12 ERROR django.request Internal Server Error: /solicitudes/
        "renglon": {"format": "{asctime} {levelname} {name} {message}", "style": "{", "datefmt": "%Y-%m-%d %H:%M:%S"},
    },
    "handlers": {
        "archivo": {
            "level": "WARNING",
            "formatter": "renglon",
            "encoding": "utf-8",
            # En Ubuntu el archivo lo rota logrotate (deploy/logrotate-webdm) y WatchedFileHandler
            # lo vuelve a abrir solo. En Windows (desarrollo) Python lo rota al llegar a 5 MB.
            **(
                {"class": "logging.handlers.RotatingFileHandler", "maxBytes": 5 * 1024 * 1024, "backupCount": 5}
                if os.name == "nt"
                else {"class": "logging.handlers.WatchedFileHandler"}
            ),
            "filename": LOG_DIR / "webdm.log",
        },
    },
    "loggers": {
        # Errores 500 (excepciones no atrapadas) y avisos 4xx de las vistas.
        "django.request": {"handlers": ["archivo"], "level": "ERROR", "propagate": True},
        # Ataques o configuraciones malas: nombre de servidor no permitido, CSRF, etc.
        "django.security": {"handlers": ["archivo"], "level": "WARNING", "propagate": True},
        # Cualquier logger propio de WebDM (logging.getLogger("webdm")).
        "webdm": {"handlers": ["archivo"], "level": "INFO", "propagate": True},
    },
}
