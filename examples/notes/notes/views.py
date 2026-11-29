"""Tenant-scoped note views; the leaky ones are deliberately unfiltered."""

import json

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.urls import path

from .models import Note


def _user_tenant(request):
    return request.user.tenants.get()


@login_required
def leaky_list(request):
    # GAP: no tenant filter, so the view relies on RLS.
    notes = Note.objects.order_by("id")
    results = [{"id": note.pk, "title": note.title} for note in notes]
    return HttpResponse(json.dumps({"results": results}), content_type="application/json")


@login_required
def correct_list(request):
    notes = Note.objects.filter(tenant=_user_tenant(request)).order_by("id")
    results = [{"id": note.pk, "title": note.title} for note in notes]
    return HttpResponse(json.dumps({"results": results}), content_type="application/json")


@login_required
def leaky_detail(request, pk):
    # GAP: no tenant filter, so the view relies on RLS.
    note = get_object_or_404(Note, pk=pk)
    return HttpResponse(note.title)


@login_required
def correct_detail(request, pk):
    note = get_object_or_404(Note, pk=pk, tenant=_user_tenant(request))
    return HttpResponse(note.title)


urlpatterns = [
    path("notes/leaky/", leaky_list),
    path("notes/correct/", correct_list),
    path("notes/<int:pk>/leaky/", leaky_detail),
    path("notes/<int:pk>/correct/", correct_detail),
]
