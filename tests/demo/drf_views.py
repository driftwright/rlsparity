"""DRF viewsets over the demo Note model: leaky, owner-scoped and token auth."""

from django.contrib.auth.models import User
from django.urls import include, path
from rest_framework import serializers, viewsets
from rest_framework.authentication import TokenAuthentication
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.routers import SimpleRouter

from .models import Note


class TwoPerPage(PageNumberPagination):
    page_size = 2


class NoteSerializer(serializers.ModelSerializer):
    owner = serializers.PrimaryKeyRelatedField(queryset=User.objects.all())

    class Meta:
        model = Note
        fields = ("id", "owner", "title")


class OwnNoteSerializer(NoteSerializer):
    owner = serializers.PrimaryKeyRelatedField(read_only=True)


class LeakyNoteViewSet(viewsets.ModelViewSet):
    # GAP: the view returns and writes every row, relying on RLS that is bypassed.
    queryset = Note.objects.order_by("id")
    serializer_class = NoteSerializer
    pagination_class = TwoPerPage
    permission_classes = (IsAuthenticated,)


class OwnNoteViewSet(viewsets.ModelViewSet):
    serializer_class = OwnNoteSerializer
    pagination_class = TwoPerPage
    permission_classes = (IsAuthenticated,)

    def get_queryset(self):
        return Note.objects.filter(owner=self.request.user).order_by("id")

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)


class TokenNoteViewSet(viewsets.ReadOnlyModelViewSet):
    # TokenAuthentication sends an authenticate_header, so anonymous gets 401.
    queryset = Note.objects.order_by("id")
    serializer_class = NoteSerializer
    authentication_classes = (TokenAuthentication,)
    permission_classes = (IsAuthenticated,)


router = SimpleRouter()
router.register("notes-leaky", LeakyNoteViewSet, basename="notes-leaky")
router.register("notes-own", OwnNoteViewSet, basename="notes-own")
router.register("token-notes", TokenNoteViewSet, basename="token-notes")

urlpatterns = [path("api/", include(router.urls))]
