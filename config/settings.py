"""
AttendSync - Settings Configuration
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

# Load environment variables from .env
load_dotenv(BASE_DIR / '.env')

# Detect Vercel serverless runtime environment
IS_VERCEL = os.getenv('VERCEL', '').lower() in ('1', 'true', 'yes')

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.getenv(
    'SECRET_KEY',
    'django-insecure-attendsync-default-development-key-change-in-production-2026'
)

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = os.getenv('DEBUG', 'False' if IS_VERCEL else 'True').lower() in ('true', '1', 'yes')

if not DEBUG and SECRET_KEY == 'django-insecure-attendsync-default-development-key-change-in-production-2026':
    from django.core.exceptions import ImproperlyConfigured
    raise ImproperlyConfigured("CRITICAL: A secure, unique SECRET_KEY environment variable must be set in production!")


def _normalize_host(raw_value: str) -> str:
    """Extract a clean hostname from a domain or URL string."""
    host = raw_value.strip().lower()
    for prefix in ('https://', 'http://'):
        if host.startswith(prefix):
            host = host[len(prefix):]
    return host.split('/', 1)[0].strip()


def _unique_non_empty(values: list[str]) -> list[str]:
    """Preserve order while removing empty and duplicate entries."""
    seen: set[str] = set()
    result: list[str] = []
    for item in values:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


_env_hosts = [
    _normalize_host(host)
    for host in os.getenv('ALLOWED_HOSTS', 'localhost,127.0.0.1,testserver').split(',')
    if host.strip()
]

_vercel_hosts = [
    _normalize_host(os.getenv(var_name, ''))
    for var_name in ('VERCEL_PROJECT_PRODUCTION_URL', 'VERCEL_URL', 'VERCEL_BRANCH_URL')
]
_vercel_hosts.append('attend-sync-flame.vercel.app')

ALLOWED_HOSTS = _unique_non_empty(_env_hosts + _vercel_hosts)

# CSRF Trusted Origins for reverse proxies / domains
_env_csrf_origins = [
    origin.strip().rstrip('/')
    for origin in os.getenv('CSRF_TRUSTED_ORIGINS', 'http://localhost,http://127.0.0.1').split(',')
    if origin.strip()
]
_vercel_csrf_origins = [
    f'https://{host}'
    for host in _vercel_hosts
    if host and host != '*'
]

CSRF_TRUSTED_ORIGINS = _unique_non_empty(_env_csrf_origins + _vercel_csrf_origins)


# Application definition
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    
    # AttendSync Apps
    'core.apps.CoreConfig',
    'accounts.apps.AccountsConfig',
    'academic.apps.AcademicConfig',
    'attendance.apps.AttendanceConfig',
    'benefits.apps.BenefitsConfig',
    'events.apps.EventsConfig',
    'medical.apps.MedicalConfig',
    'integrity.apps.IntegrityConfig',
    'reports.apps.ReportsConfig',
    'notifications.apps.NotificationsConfig',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'accounts.middleware.AccountAuthorizationMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'core.context_processors.app_info',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'


# Custom User Model
AUTH_USER_MODEL = 'accounts.User'


# Database Configuration
# Default is SQLite for initial local development.
# Prepared for PostgreSQL in production (via DB_ENGINE=postgresql or DATABASE_URL/POSTGRES_URL).
DATABASE_URL = os.getenv('DATABASE_URL') or os.getenv('POSTGRES_URL')
DB_ENGINE = os.getenv('DB_ENGINE', '').lower()

if DB_ENGINE == 'postgresql' or (
    not DB_ENGINE and DATABASE_URL and DATABASE_URL.startswith(('postgres://', 'postgresql://'))
):
    if DATABASE_URL and DATABASE_URL.startswith(('postgres://', 'postgresql://')):
        from urllib.parse import parse_qs, unquote, urlparse

        parsed_db = urlparse(DATABASE_URL)
        query_params = parse_qs(parsed_db.query)
        db_options = {}
        if query_params.get('sslmode'):
            db_options['sslmode'] = query_params['sslmode'][0]

        DATABASES = {
            'default': {
                'ENGINE': 'django.db.backends.postgresql',
                'NAME': unquote(parsed_db.path.lstrip('/')) or os.getenv('DB_NAME', 'attendsync'),
                'USER': unquote(parsed_db.username or '') or os.getenv('DB_USER', 'postgres'),
                'PASSWORD': unquote(parsed_db.password or '') or os.getenv('DB_PASSWORD', 'postgres'),
                'HOST': parsed_db.hostname or os.getenv('DB_HOST', 'localhost'),
                'PORT': str(parsed_db.port or os.getenv('DB_PORT', '5432')),
                'OPTIONS': db_options,
            }
        }
    else:
        DATABASES = {
            'default': {
                'ENGINE': 'django.db.backends.postgresql',
                'NAME': os.getenv('DB_NAME', 'attendsync'),
                'USER': os.getenv('DB_USER', 'postgres'),
                'PASSWORD': os.getenv('DB_PASSWORD', 'postgres'),
                'HOST': os.getenv('DB_HOST', 'localhost'),
                'PORT': os.getenv('DB_PORT', '5432'),
            }
        }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }


# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS': {
            'min_length': 8,
        }
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# Internationalization
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Asia/Kolkata'
USE_I18N = True
USE_TZ = True


# Static files (CSS, JavaScript, Images)
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'

# Media files (Private & Document Storage)
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'


# Authentication URL redirects
LOGIN_URL = 'accounts:login'
LOGIN_REDIRECT_URL = 'core:dashboard_router'
LOGOUT_REDIRECT_URL = 'accounts:login'

# Session Configuration
SESSION_ENGINE = 'django.contrib.sessions.backends.db'
SESSION_COOKIE_AGE = 86400 * 7  # 7 days standard
SESSION_COOKIE_HTTPONLY = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = False

# Security Headers & Cookie protection
X_FRAME_OPTIONS = 'DENY'
SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True

# Production SSL / HTTPS toggles from environment
_default_https_security = 'True' if (IS_VERCEL or not DEBUG) else 'False'
if IS_VERCEL or not DEBUG:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

SECURE_SSL_REDIRECT = os.getenv('SECURE_SSL_REDIRECT', _default_https_security).lower() in ('true', '1', 'yes')
SESSION_COOKIE_SECURE = os.getenv('SESSION_COOKIE_SECURE', _default_https_security).lower() in ('true', '1', 'yes')
CSRF_COOKIE_SECURE = os.getenv('CSRF_COOKIE_SECURE', _default_https_security).lower() in ('true', '1', 'yes')
CSRF_COOKIE_HTTPONLY = False  # Allows JS to read for AJAX fetch headers when needed

# HTTP Strict Transport Security (HSTS)
SECURE_HSTS_SECONDS = int(os.getenv('SECURE_HSTS_SECONDS', '31536000' if IS_VERCEL else '0'))
SECURE_HSTS_INCLUDE_SUBDOMAINS = os.getenv('SECURE_HSTS_INCLUDE_SUBDOMAINS', _default_https_security).lower() in ('true', '1', 'yes')
SECURE_HSTS_PRELOAD = os.getenv('SECURE_HSTS_PRELOAD', 'False').lower() in ('true', '1', 'yes')

# Gracefully enable WhiteNoise middleware for production static file serving if available
try:
    import whitenoise  # noqa: F401
    if 'whitenoise.middleware.WhiteNoiseMiddleware' not in MIDDLEWARE:
        MIDDLEWARE.insert(1, 'whitenoise.middleware.WhiteNoiseMiddleware')
    WHITENOISE_USE_FINDERS = True
except ImportError:
    pass

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Email Notification Architecture (Phase 9)
EMAIL_BACKEND = os.getenv('EMAIL_BACKEND', 'django.core.mail.backends.console.EmailBackend')
EMAIL_HOST = os.getenv('EMAIL_HOST', '')
EMAIL_PORT = int(os.getenv('EMAIL_PORT', 587))
EMAIL_HOST_USER = os.getenv('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.getenv('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_TLS = os.getenv('EMAIL_USE_TLS', 'True').lower() in ('true', '1', 'yes')
DEFAULT_FROM_EMAIL = os.getenv('DEFAULT_FROM_EMAIL', 'AttendSync Notifications <no-reply@attendsync.edu>')
# Safe email toggle: disabled by default if credentials or host not set
EMAIL_ENABLED = os.getenv('EMAIL_ENABLED', 'False').lower() in ('true', '1', 'yes')

# Production Structured Logging
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '[{asctime}] {levelname} [{name}:{lineno}] {message}',
            'style': '{',
        },
        'simple': {
            'format': '{levelname} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': os.getenv('LOG_LEVEL', 'INFO'),
    },
    'loggers': {
        'django': {
            'handlers': ['console'],
            'level': os.getenv('DJANGO_LOG_LEVEL', 'INFO'),
            'propagate': False,
        },
        'django.security': {
            'handlers': ['console'],
            'level': 'WARNING',
            'propagate': False,
        },
    },
}

