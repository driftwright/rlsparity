"""Note detail and list views; some are deliberately leaky."""

import json

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseForbidden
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


def _notes_json(notes):
    results = [{"id": str(note.pk), "title": note.title} for note in notes]
    return HttpResponse(json.dumps({"results": results}), content_type="application/json")


def leaky_list(request):
    if not request.user.is_authenticated:
        return HttpResponseForbidden()
    return _notes_json(Note.objects.order_by("id"))


def own_list(request):
    if not request.user.is_authenticated:
        return HttpResponseForbidden()
    return _notes_json(Note.objects.filter(owner=request.user).order_by("id"))


def partial_list(request):
    if not request.user.is_authenticated:
        return HttpResponseForbidden()
    notes = Note.objects.filter(owner=request.user).exclude(title__icontains="draft")
    return _notes_json(notes.order_by("id"))


urlpatterns = [
    path("notes/<int:pk>/leaky/", leaky_note),
    path("notes/<int:pk>/correct/", correct_note),
    path("notes/leaky/", leaky_list),
    path("notes/own/", own_list),
    path("notes/partial/", partial_list),
]
