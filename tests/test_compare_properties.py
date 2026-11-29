"""Property-based tests for the pure comparison logic and report summary counts."""

from hypothesis import given, settings
from hypothesis import strategies as st

from rlsparity.compare import (
    GAP,
    OK,
    STRICTER,
    compare,
    compare_ids,
    compare_write,
    verdict,
)
from rlsparity.report import build_report

SETTINGS = settings(max_examples=200, deadline=None)

INT_ID = st.integers(min_value=0, max_value=9)
TEXT_ID = st.text(alphabet="abc", max_size=2)
INT_IDS = st.lists(INT_ID, max_size=6)
TEXT_IDS = st.lists(TEXT_ID, max_size=6)
ID_LISTS = st.one_of(INT_IDS, TEXT_IDS)
ID_PAIRS = st.one_of(st.tuples(INT_IDS, INT_IDS), st.tuples(TEXT_IDS, TEXT_IDS))


@st.composite
def nested_id_pairs(draw):
    """Two id lists where one is a subset of the other, so only one side can leak."""
    element = INT_ID if draw(st.booleans()) else TEXT_ID
    base = draw(st.lists(element, max_size=5))
    extra = draw(st.lists(element, max_size=3))
    if draw(st.booleans()):
        return base + extra, base
    return base, base + extra


CONTEXT = st.fixed_dictionaries(
    {
        "url": st.sampled_from(["/x/", "/notes/1/", ""]),
        "principal": st.one_of(st.none(), st.sampled_from(["alice", "bob"])),
        "method": st.one_of(st.none(), st.sampled_from(["GET", "POST", "patch"])),
        "view_status": st.one_of(st.none(), st.integers(min_value=100, max_value=599)),
    }
)


_flip = {GAP: STRICTER, STRICTER: GAP, OK: OK}.__getitem__


@SETTINGS
@given(view_allowed=st.booleans(), row_visible=st.booleans())
def test_verdict_truth_table(view_allowed, row_visible):
    if view_allowed and not row_visible:
        expected = GAP
    elif row_visible and not view_allowed:
        expected = STRICTER
    else:
        expected = OK

    assert verdict(view_allowed, row_visible) == expected
    finding = compare(view_allowed, row_visible, url="/x/")
    assert finding.verdict == expected
    assert finding.is_failure is (expected == GAP)


@SETTINGS
@given(
    view_allowed=st.booleans(),
    row_visible=st.booleans(),
    pair=nested_id_pairs(),
    policy_allowed=st.booleans(),
)
def test_swap_symmetry(view_allowed, row_visible, pair, policy_allowed):
    assert verdict(row_visible, view_allowed) == _flip(verdict(view_allowed, row_visible))

    forward = compare(view_allowed, row_visible, url="/x/")
    backward = compare(row_visible, view_allowed, url="/x/")
    assert backward.verdict == _flip(forward.verdict)

    view_ids, visible_ids = pair
    forward_ids = compare_ids(view_ids, visible_ids, url="/x/")
    backward_ids = compare_ids(visible_ids, view_ids, url="/x/")
    assert backward_ids.verdict == _flip(forward_ids.verdict)
    assert backward_ids.leaked == forward_ids.omitted
    assert backward_ids.omitted == forward_ids.leaked

    forward_write = compare_write(view_allowed, policy_allowed, url="/x/", operation="update")
    backward_write = compare_write(policy_allowed, view_allowed, url="/x/", operation="update")
    assert backward_write.verdict == _flip(forward_write.verdict)


@SETTINGS
@given(ids=ID_LISTS, allowed=st.booleans())
def test_agreement_means_no_failure(ids, allowed):
    listing = compare_ids(ids, ids, url="/x/")
    assert (listing.verdict, listing.leaked, listing.omitted) == (OK, [], [])
    assert not listing.is_failure

    detail = compare(allowed, allowed, url="/x/")
    assert (detail.verdict, detail.is_failure) == (OK, False)

    write = compare_write(allowed, allowed, url="/x/", operation="update")
    assert (write.verdict, write.is_failure) == (OK, False)


@SETTINGS
@given(pair=ID_PAIRS)
def test_list_verdict_aggregates_per_row_verdicts(pair):
    view_ids, visible_ids = pair
    view, visible = set(view_ids), set(visible_ids)
    per_row = [verdict(item in view, item in visible) for item in view | visible]

    if GAP in per_row:
        expected = GAP
    elif STRICTER in per_row:
        expected = STRICTER
    else:
        expected = OK

    assert compare_ids(view_ids, visible_ids, url="/x/").verdict == expected


@SETTINGS
@given(pair=ID_PAIRS)
def test_each_disagreement_is_in_exactly_one_bucket(pair):
    view_ids, visible_ids = pair
    finding = compare_ids(view_ids, visible_ids, url="/x/")
    view, visible = set(view_ids), set(visible_ids)

    assert finding.leaked == sorted(view - visible)
    assert finding.omitted == sorted(visible - view)
    assert set(finding.leaked).isdisjoint(finding.omitted)
    for item in view ^ visible:
        assert (item in finding.leaked) != (item in finding.omitted)
    for item in view & visible:
        assert item not in finding.leaked
        assert item not in finding.omitted


@SETTINGS
@given(view_allowed=st.booleans(), row_visible=st.booleans(), context=CONTEXT)
def test_message_is_empty_exactly_for_ok(view_allowed, row_visible, context):
    view_ids = [1, 2] if view_allowed else [1]
    visible_ids = [1, 2] if row_visible else [1]
    findings = [
        compare(view_allowed, row_visible, **context),
        compare_ids(view_ids, visible_ids, **context),
        compare_write(view_allowed, row_visible, operation="update", **context),
    ]

    for finding in findings:
        if finding.verdict == OK:
            assert finding.message == ""
        else:
            assert finding.message.startswith(finding.verdict)


@SETTINGS
@given(pair=ID_PAIRS, rng=st.randoms())
def test_order_and_duplicates_do_not_matter(pair, rng):
    view_ids, visible_ids = pair
    baseline = compare_ids(view_ids, visible_ids, url="/x/")

    shuffled_view = view_ids + view_ids
    shuffled_visible = visible_ids + visible_ids
    rng.shuffle(shuffled_view)
    rng.shuffle(shuffled_visible)
    changed = compare_ids(shuffled_view, shuffled_visible, url="/x/")

    assert changed.verdict == baseline.verdict
    assert changed.leaked == baseline.leaked
    assert changed.omitted == baseline.omitted


@SETTINGS
@given(
    flags=st.lists(st.tuples(st.booleans(), st.booleans()), max_size=8),
    pairs=st.lists(ID_PAIRS, max_size=8),
)
def test_report_summary_counts_match_findings(flags, pairs):
    findings = []
    for view_allowed, row_visible in flags:
        findings.append(compare(view_allowed, row_visible, url="/x/"))
        findings.append(compare_write(view_allowed, row_visible, url="/x/", operation="update"))
    for view_ids, visible_ids in pairs:
        findings.append(compare_ids(view_ids, visible_ids, url="/x/"))

    summary = build_report(findings)["summary"]
    assert summary["cases"] == len(findings)
    assert summary["gap"] + summary["stricter"] + summary["ok"] + summary["errored"] == len(
        findings
    )
    assert summary["errored"] == 0
    assert summary["gap"] == sum(finding.is_failure for finding in findings)
