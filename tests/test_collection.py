"""Tests for opt-in implicit collection, without a database."""

from types import SimpleNamespace

import pytest

from rlsparity import Principal
from rlsparity.discover import PathCandidate, cases_from_paths
from rlsparity.plugin import _collection_cases, _run_collection

pytest_plugins = ["pytester"]

MODEL = type("Note", (), {})
ALICE = Principal(None, label="alice")
CANDIDATES = [PathCandidate("/notes/", "notes:note-list", "list", "notes.views.note_list")]
SPEC = {
    "source": CANDIDATES,
    "principals": [ALICE],
    "models": {"notes:note-list": MODEL},
    "ids": "results.*.id",
}


def test_project_without_the_fixture_gets_no_extra_item(pytester):
    pytester.makepyfile(test_existing="def test_existing(): pass")

    result = pytester.runpytest_subprocess("--collect-only", "-q", "-p", "no:django")

    assert not any("rlsparity_collection" in line for line in result.stdout.lines)
    result.stdout.fnmatch_lines(["test_existing.py::test_existing"])


def test_fixture_with_principals_adds_a_collection_item(pytester):
    pytester.makeconftest(
        """
        import pytest
        from rlsparity import Principal
        from rlsparity.discover import PathCandidate

        MODEL = type("Note", (), {})

        @pytest.fixture
        def rlsparity_collection():
            return {
                "source": [
                    PathCandidate("/notes/", "notes:note-list", "list", "notes.views.note_list")
                ],
                "principals": [Principal(None, label="alice")],
                "models": {"notes:note-list": MODEL},
                "ids": "results.*.id",
            }
        """
    )
    pytester.makepyfile(test_existing="def test_existing(): pass")

    result = pytester.runpytest_subprocess("--collect-only", "-q", "-p", "no:django")

    result.stdout.fnmatch_lines(["test_existing.py::test_existing", "*test_rlsparity_collection*"])


@pytest.mark.parametrize(
    "body",
    [
        'return {"source": Exploding()}',
        'return {"source": Exploding(), "principals": []}',
        'return {"source": Exploding(), "principals": [], "checker": object()}',
        'return {"source": Exploding(), "checker": object()}',
        'return {"principals": [object()], "checker": object()}',
    ],
)
def test_missing_or_empty_principals_skip_without_reading_the_source(pytester, body):
    pytester.makeconftest(
        f"""
        import pytest

        class Exploding:
            def __iter__(self):
                raise AssertionError("source was read")

        @pytest.fixture
        def rlsparity_collection():
            {body}
        """
    )
    pytester.makepyfile(test_existing="def test_existing(): pass")

    result = pytester.runpytest_subprocess("-q", "-p", "no:django")

    result.assert_outcomes(passed=1, skipped=1)


def test_collection_spec_builds_the_expected_cases_and_runs_check_all():
    expected = cases_from_paths(
        CANDIDATES,
        [ALICE],
        models={"notes:note-list": MODEL},
        ids="results.*.id",
    )
    assert _collection_cases(SPEC) == expected
    assert _collection_cases(None) == []

    class Checker:
        def __init__(self):
            self.checked = None

        def check_all(self, cases):
            self.checked = list(cases)

    checker = Checker()
    request = SimpleNamespace(getfixturevalue=lambda name: checker)

    _run_collection(request, SPEC)

    assert checker.checked == expected


def test_collection_spec_runs_an_explicit_checker_without_loading_a_fixture():
    expected = cases_from_paths(
        CANDIDATES,
        [ALICE],
        models={"notes:note-list": MODEL},
        ids="results.*.id",
    )

    class Checker:
        def __init__(self):
            self.checked = None

        def check_all(self, cases):
            self.checked = list(cases)

    checker = Checker()
    spec = {**SPEC, "checker": checker}

    def getfixturevalue(name):
        raise AssertionError(f"loaded fixture {name!r}")

    request = SimpleNamespace(getfixturevalue=getfixturevalue)

    _run_collection(request, spec)

    assert checker.checked == expected
    assert _collection_cases(spec) == expected
