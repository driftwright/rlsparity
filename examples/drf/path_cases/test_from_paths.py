"""Build parity cases from the DRF URL conf by inferring each view's model."""

import pytest

from api.models import Note
from rlsparity import ListCase, ParityFailure, Principal
from rlsparity.discover import cases_from_paths
from rlsparity.drf import drf_ids, drf_next_url

pytest_plugins = ["tests.conftest"]


def test_cases_from_paths_infers_models(drf_example, checked):
    skipped = []
    cases = cases_from_paths(
        "drfsite.urls",
        [Principal(drf_example.alice, label="alice")],
        pks=[drf_example.alice_note.pk, drf_example.bob_note.pk],
        ids=drf_ids(),
        infer_models=True,
        skipped=skipped,
    )

    assert skipped == []
    assert all(case.model is Note for case in cases)
    for case in cases:
        if isinstance(case, ListCase):
            case.next_url = drf_next_url

    assert len(cases) == 6
    with pytest.raises(ParityFailure) as info:
        checked.check_all(cases)

    assert len(info.value.findings) == 2
    assert all(finding.verdict == "GAP" for finding in info.value.findings)
