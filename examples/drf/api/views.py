"""Note viewsets: the leaky one is deliberately unfiltered."""

from rest_framework import viewsets
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated

from .models import Note
from .serializers import LeakyNoteSerializer, OwnNoteSerializer


class TwoPerPage(PageNumberPagination):
    page_size = 2


class LeakyNoteViewSet(viewsets.ModelViewSet):
    # GAP: the view returns and writes every row, relying on RLS that is bypassed.
    queryset = Note.objects.order_by("id")
    serializer_class = LeakyNoteSerializer
    pagination_class = TwoPerPage
    permission_classes = (IsAuthenticated,)


class OwnNoteViewSet(viewsets.ModelViewSet):
    model = Note
    serializer_class = OwnNoteSerializer
    pagination_class = TwoPerPage
    permission_classes = (IsAuthenticated,)

    def get_queryset(self):
        return Note.objects.filter(tenant=self.request.user.tenants.get()).order_by("id")

    def perform_create(self, serializer):
        tenant = self.request.user.tenants.get()
        serializer.save(tenant=tenant, author=self.request.user)
