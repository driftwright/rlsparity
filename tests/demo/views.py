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


@login_required
def leaky_update(request, pk):
    # GAP: the view updates any row and relies on RLS that is bypassed.
    Note.objects.filter(pk=pk).update(title="updated")
    return HttpResponse(status=204)


@login_required
def correct_update(request, pk):
    note = get_object_or_404(Note, pk=pk, owner=request.user)
    note.title = "updated"
    note.save(update_fields=["title"])
    return HttpResponse(status=204)


@login_required
def strict_update(request, pk):
    # STRICTER than the policy: this view always denies updates.
    return HttpResponseForbidden()


@login_required
def leaky_reassign(request, pk, owner_pk):
    # GAP: the view reassigns any row to any owner.
    Note.objects.filter(pk=pk).update(owner_id=owner_pk)
    return HttpResponse(status=204)


@login_required
def leaky_delete(request, pk):
    # GAP: the view deletes any row and relies on RLS that is bypassed.
    Note.objects.filter(pk=pk).delete()
    return HttpResponse(status=204)


@login_required
def correct_delete(request, pk):
    note = get_object_or_404(Note, pk=pk, owner=request.user)
    note.delete()
    return HttpResponse(status=204)


@login_required
def leaky_create(request, owner_pk):
    # GAP: the view creates a row for any owner.
    Note.objects.create(owner_id=owner_pk, title="new")
    return HttpResponse(status=201)


@login_required
def correct_create(request):
    Note.objects.create(owner=request.user, title="new")
    return HttpResponse(status=201)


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
    path("notes/<int:pk>/leaky-update/", leaky_update),
    path("notes/<int:pk>/correct-update/", correct_update),
    path("notes/<int:pk>/strict-update/", strict_update),
    path("notes/<int:pk>/leaky-reassign/<int:owner_pk>/", leaky_reassign),
    path("notes/<int:pk>/leaky-delete/", leaky_delete),
    path("notes/<int:pk>/correct-delete/", correct_delete),
    path("notes/create/<int:owner_pk>/leaky/", leaky_create),
    path("notes/create/correct/", correct_create),
    path("notes/leaky/", leaky_list),
    path("notes/own/", own_list),
    path("notes/partial/", partial_list),
]
