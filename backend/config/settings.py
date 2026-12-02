"""
Django settings for the PokéSearcher backend.

The backend is a pure JSON API (Django REST Framework) that the React
single-page app talks to, and it also serves that built JS bundle. All
secrets and per-environment values come from environment variables (a `.env`
file next to manage.py for local development; real env vars on the server).
"""

import sys
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

import environ

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent


# Secrets and per-environment configuration are read from environment
# variables. For local development they can live in a .env file next to
# manage.py (see .env.example); real environment variables take precedence.
env = environ.Env()
environ.Env.read_env(BASE_DIR / '.env')

# SECURITY WARNING: keep the secret key used in production secret!
_DEV_KEY = 'django-insecure-development-only-change-me'
SECRET_KEY = env('SECRET_KEY', default=_DEV_KEY)

# SECURITY WARNING: don't run with debug turned on in production!
# The default is off; local development sets DEBUG=True in the .env file
# (see .env.example), and the production service leaves it unset so it
# stays off.
DEBUG = env.bool('DEBUG', default=False)

# Refuse to run in production with the public development key (tests exempt).
if not DEBUG and SECRET_KEY == _DEV_KEY and 'test' not in sys.argv:
    raise ImproperlyConfigured('Set SECRET_KEY in the environment.')

ALLOWED_HOSTS = env.list('ALLOWED_HOSTS',
                         default=['localhost', '127.0.0.1'])

# Django's test client issues requests with the host "testserver", which is not
# in the list above. Allow it unconditionally so the automated test suite can
# run against the real URL configuration (it is harmless in production).
ALLOWED_HOSTS.append('testserver')

CSRF_TRUSTED_ORIGINS = env.list('CSRF_TRUSTED_ORIGINS', default=[])

# Only send the session and CSRF cookies over HTTPS when not in debug mode.
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG

# Favourites belong to a real account, so keep the login session for a year
# instead of Django's default two weeks.
SESSION_COOKIE_AGE = 60 * 60 * 24 * 365


# Application definition

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'rest_framework',
    'pokedex',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        # No app templates are used: the SPA's index.html is the one Vite
        # generates at build time (pokedex/static/dist/index.html), served by
        # pokedex.views.spa_index.
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'


# Database

DATABASES = {
    'default': env.db('DATABASE_URL',
                      default=f'sqlite:///{BASE_DIR / "db.sqlite3"}'),
}


# Password validation

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME':
        'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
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

TIME_ZONE = 'UTC'

USE_I18N = True

USE_TZ = True


# Django REST Framework

REST_FRAMEWORK = {
    # The SPA is same-origin, so cookie session auth is the natural fit. The
    # browser sends the session cookie and an X-CSRFToken header on the
    # state-changing (POST/DELETE) favourite and login calls.
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework.authentication.SessionAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.AllowAny',
    ],
}


# Static files (CSS, JavaScript, Images)
#
# The built React bundle is written into pokedex/static/dist by the frontend
# build (see frontend/vite.config.ts). collectstatic copies everything under
# static/ into STATIC_ROOT, and WhiteNoise serves it.

STATIC_URL = 'static/'

STATIC_ROOT = env.path('STATIC_ROOT', default=BASE_DIR / 'staticfiles')

STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    # Compresses and serves the collected static files (including the built
    # React bundle). The non-manifest storage keeps the Vite build's
    # content-hashed names intact, and `whitenoise.postman` (postprocess) turns
    # them into long, immutable Cache-Control headers.
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedStaticFilesStorage',
    },
}

# WhiteNoise compresses and caches static files in production.
#
# The built bundle's asset names are content-hashed (assets/index-<hash>.js,
# assets/*-<hash>.png/…), and a hash only changes when a file's contents
# change. WhiteNoise detects those versioned names itself and serves them with
# an immutable Cache-Control header (verified: True for index-<hash>.js, False
# for the non-hashed favicon). The root index.html is NOT a static file — it
# comes from the spa_index view, which sends no-cache — so it is never
# long-cached.
WHITENOISE_COMPRESS = True
WHITENOISE_AUTOREFRESH = DEBUG


# Email (unused by the app; kept as a console backend)

MAILERS = {
    'default': {
        'BACKEND': 'django.core.mail.backends.console.EmailBackend',
    },
}
