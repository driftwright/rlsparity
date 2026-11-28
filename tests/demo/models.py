"""The demo's unmanaged model; its table and RLS policy are built in conftest."""

from django.conf import settings
from django.db import models


class Note(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.CharField(max_length=80)

    class Meta:
        managed = False
        db_table = "rlsparity_demo_note"
        # The demo is not an installed app, so register the unmanaged model
        # under an app that is already installed.
        app_label = "contenttypes"
