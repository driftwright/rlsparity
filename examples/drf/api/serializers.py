"""Note serializers: one trusts the request body, one ignores tenant and author."""

from django.contrib.auth.models import User
from rest_framework import serializers

from .models import Note, Tenant


class LeakyNoteSerializer(serializers.ModelSerializer):
    tenant = serializers.PrimaryKeyRelatedField(queryset=Tenant.objects.all())
    author = serializers.PrimaryKeyRelatedField(queryset=User.objects.all())

    class Meta:
        model = Note
        fields = ("id", "tenant", "author", "title")


class OwnNoteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Note
        fields = ("id", "tenant", "author", "title")
        read_only_fields = ("tenant", "author")
