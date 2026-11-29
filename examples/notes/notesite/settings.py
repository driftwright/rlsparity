"""Minimal settings for the example notes project."""

import os

SECRET_KEY = "example-only-placeholder-not-for-deployment"
DEBUG = True

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "notes.apps.NotesConfig",
]

MIDDLEWARE = [
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
]

SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"

ROOT_URLCONF = "notes.views"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("RLSPARITY_DB_NAME", "rlsparity_test"),
        "USER": os.environ.get("RLSPARITY_DB_USER", ""),
        "PASSWORD": os.environ.get("RLSPARITY_DB_PASSWORD", ""),
        "HOST": os.environ.get("RLSPARITY_DB_HOST", ""),
        "PORT": os.environ.get("RLSPARITY_DB_PORT", ""),
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.AutoField"
USE_TZ = True
