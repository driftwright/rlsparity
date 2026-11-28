"""Test-only Django settings; no real secrets or deployment values."""

import os

SECRET_KEY = "test-only-placeholder-not-for-deployment"  # noqa: S105
DEBUG = True

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("RLSPARITY_DB_NAME", "rlsparity_test"),
        "USER": os.environ.get("RLSPARITY_DB_USER", ""),
        "PASSWORD": os.environ.get("RLSPARITY_DB_PASSWORD", ""),
        "HOST": os.environ.get("RLSPARITY_DB_HOST", ""),
        "PORT": os.environ.get("RLSPARITY_DB_PORT", ""),
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.AutoField"
USE_TZ = True
