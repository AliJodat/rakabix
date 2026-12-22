import os
from pathlib import Path
from urllib.parse import urlsplit
from django.core.exceptions import ImproperlyConfigured
from django.core.management.utils import get_random_secret_key

BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = os.getenv('DEBUG') == '1'
SECRET_KEY = os.getenv('DJANGO_SECRET_KEY') or (get_random_secret_key() if DEBUG else '')
SITE_URL = os.getenv('SITE_URL', 'http://127.0.0.1:8000' if DEBUG else '').rstrip('/')
origin = urlsplit(SITE_URL)
if not origin.hostname or origin.path or (not DEBUG and origin.scheme != 'https'):
    raise ImproperlyConfigured('Set SITE_URL to the public HTTPS origin.')
if not DEBUG and len(SECRET_KEY) < 50:
    raise ImproperlyConfigured('Set a random DJANGO_SECRET_KEY of 50+ characters.')
ALLOWED_HOSTS = [origin.hostname] + (['localhost', '127.0.0.1'] if DEBUG else [])
CSRF_TRUSTED_ORIGINS = [SITE_URL]
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 86400
SECURE_REFERRER_POLICY = 'same-origin'
INSTALLED_APPS = [
    'django.contrib.admin', 'django.contrib.auth', 'django.contrib.contenttypes',
    'django.contrib.sessions', 'django.contrib.messages', 'django.contrib.staticfiles',
    'shop.apps.ShopConfig',
]
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware', 'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware', 'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware', 'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware', 'django.middleware.clickjacking.XFrameOptionsMiddleware',
]
ROOT_URLCONF = 'config.urls'
WSGI_APPLICATION = 'config.wsgi.application'
TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates', 'APP_DIRS': True,
    'OPTIONS': {'context_processors': [
        'django.template.context_processors.request', 'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages', 'shop.views.storefront',
    ]},
}]
DATABASES = {'default': {
    'ENGINE': 'django.db.backends.postgresql', 'NAME': os.getenv('POSTGRES_DB', 'rekabix'),
    'USER': os.getenv('POSTGRES_USER', 'rekabix'), 'PASSWORD': os.getenv('POSTGRES_PASSWORD', ''),
    'HOST': os.getenv('POSTGRES_HOST', 'db'), 'PORT': os.getenv('POSTGRES_PORT', '5432'),
    'CONN_MAX_AGE': 60, 'CONN_HEALTH_CHECKS': True,
}}
if DEBUG and not os.getenv('POSTGRES_HOST'):
    DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': BASE_DIR / 'local.sqlite3'}}
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.' + name} for name in (
        'UserAttributeSimilarityValidator', 'MinimumLengthValidator',
        'CommonPasswordValidator', 'NumericPasswordValidator')
]
LANGUAGE_CODE = 'fa-ir'
TIME_ZONE = 'Asia/Tehran'
USE_TZ = True
USE_I18N = True
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'
FILE_UPLOAD_PERMISSIONS = 0o644
ZARINPAL_MERCHANT_ID = os.getenv('ZARINPAL_MERCHANT_ID', '').strip()
ZARINPAL_SANDBOX = os.getenv('ZARINPAL_SANDBOX', '1') != '0'
if DEBUG and not ZARINPAL_SANDBOX:
    raise ImproperlyConfigured('Live payments are disabled in local debug mode.')
BALE_TOKEN = os.getenv('BALE_TOKEN', '').strip()
BALE_ADMIN_IDS = {int(s) for s in os.getenv('BALE_ADMIN_IDS', '').split(',') if s.strip()}
SHIPPING_TOMAN = int(os.getenv('SHIPPING_TOMAN', '0'))
if SHIPPING_TOMAN < 0:
    raise ImproperlyConfigured('Negative shipping charge')
