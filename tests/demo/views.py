"""Two note detail views; one will be deliberately leaky."""

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.urls import path

from .models import Note


@login_required
def leaky_note(request, pk):
    # GAP: the view relies on RLS and never checks the owner itself.
    note = get_object_or_404(Note, pk=pk)
    return HttpResponse(note.title)


@login_required
def correct_note(request, pk):
    note = get_object_or_404(Note, pk=pk, owner=request.user)
    return HttpResponse(note.title)


urlpatterns = [
    path("notes/<int:pk>/leaky/", leaky_note),
    path("notes/<int:pk>/correct/", correct_note),
]
