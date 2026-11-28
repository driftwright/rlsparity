"""Following a list endpoint's next links across pages."""

import json
from types import SimpleNamespace

import pytest
from django.db import connection
from django.http import HttpResponse, HttpResponseForbidden
from django.urls import path
from tests.demo.conftest import set_user_context
from tests.demo.models import Note

from rlsparity import ListCase, ParityFailure, Principal, probe_view, probe_view_ids
from rlsparity.probes.view import UnclassifiedStatusError


def paged_list(request):
    if not request.user.is_authenticated:
        return HttpResponseForbidden()
    page = int(request.GET.get("page", 1))
    size = 2
    notes = list(Note.objects.order_by("id"))
    start = (page - 1) * size
    results = [{"id": str(note.pk), "title": note.title} for note in notes[start : start + size]]
    next_page = page + 1 if start + size < len(notes) else None
    payload = {
        "results": results,
        "next": f"/notes/paged/?page={next_page}" if next_page is not None else None,
    }
    return HttpResponse(json.dumps(payload), content_type="application/json")


urlpatterns = [path("notes/paged/", paged_list)]


@pytest.fixture
def paged(demo, settings):
    settings.ROOT_URLCONF = __name__


def test_leaky_paged_list_is_a_gap_only_when_following_pages(demo, paged, checked):
    with pytest.raises(ParityFailure) as info:
        checked.check(
            ListCase(
                principal=Principal(demo.alice, label="alice"),
                url="/notes/paged/",
                model=Note,
                ids="results.*.id",
                next_url=lambda response: response.json().get("next"),
            )
        )

    finding = info.value.findings[0]
    assert finding.verdict == "GAP"
    assert finding.leaked == [demo.bob_note_pk]
    assert finding.view_ids == sorted([demo.note_pk, demo.draft_pk, demo.bob_note_pk])
    assert finding.view_status == 200


def test_paged_list_without_next_url_misses_the_leak(demo, paged, checked):
    finding = checked.check(
        ListCase(
            principal=Principal(demo.alice, label="alice"),
            url="/notes/paged/",
            model=Note,
            ids="results.*.id",
        )
    )

    assert finding.verdict == "OK"
    assert finding.view_ids == [demo.note_pk, demo.draft_pk]


def test_denied_first_page_is_not_followed(demo, paged, checked):
    followed = []

    def next_url(response):
        followed.append(response.status_code)
        return "/notes/paged/?page=2"

    finding = checked.check(
        ListCase(
            principal=Principal(None, label="anonymous"),
            url="/notes/paged/",
            model=Note,
            ids="results.*.id",
            next_url=next_url,
        )
    )

    assert finding.verdict == "OK"
    assert finding.view_status == 403
    assert finding.view_ids == []
    assert followed == []


def test_page_cap_raises_a_clear_error(demo, paged, client):
    with pytest.raises(RuntimeError, match="next_url kept returning"):
        probe_view_ids(
            client,
            connection,
            Principal(demo.alice, label="alice"),
            "/notes/paged/",
            context=set_user_context,
            extract_ids=lambda response: [item["id"] for item in response.json()["results"]],
            next_url=lambda response: "/notes/paged/?page=2",
        )


def test_a_failing_later_page_is_an_error_not_a_partial_list(demo, paged, client):
    with pytest.raises(UnclassifiedStatusError, match="page 2 of /notes/paged/"):
        probe_view_ids(
            client,
            connection,
            Principal(demo.alice, label="alice"),
            "/notes/paged/",
            context=set_user_context,
            extract_ids=lambda response: [item["id"] for item in response.json()["results"]],
            next_url=lambda response: "/notes/missing/",
        )


class RecordingClient:
    def __init__(self):
        self.calls = []

    def force_login(self, user):
        self.calls.append(("force_login", user))

    def force_authenticate(self, user=None):
        self.calls.append(("force_authenticate", user))

    def logout(self):
        self.calls.append(("logout",))

    def get(self, url):
        return SimpleNamespace(status_code=200)


def test_probe_view_calls_force_authenticate_when_available(demo):
    client = RecordingClient()
    probe_view(
        client,
        connection,
        Principal(demo.alice, label="alice"),
        "/notes/paged/",
        context=set_user_context,
    )

    assert ("force_login", demo.alice) in client.calls
    assert ("force_authenticate", demo.alice) in client.calls

    anonymous = RecordingClient()
    probe_view(
        anonymous,
        connection,
        Principal(None, label="anonymous"),
        "/notes/paged/",
        context=set_user_context,
    )

    assert anonymous.calls == [("logout",)]
