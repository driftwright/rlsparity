"""Pytest plugin providing the ``rlsparity`` fixture."""

import pytest
from django.conf import settings
from django.db import connection, transaction

from rlsparity.compare import compare
from rlsparity.preconditions import check_preconditions
from rlsparity.probes import (
    DEFAULT_ALLOWED_STATUSES,
    DEFAULT_DENIED_STATUSES,
    probe_view,
    row_visible,
)


class ParityFailure(AssertionError):
    """A parity check found a failing case."""

    def __init__(self, *findings):
        self.findings = list(findings)
        super().__init__("\n\n".join(f.message for f in findings if f.is_failure))


class ParityChecker:
    """Run RLS parity checks for one test client and database connection."""

    def __init__(self, client, connection, config):
        self.client = client
        self.connection = connection
        self.config = config

    def check(self, case):
        config = self.config
        context = config.get("context")
        principal = case.principal
        meta = getattr(case.model, "_meta", None)
        model = getattr(meta, "label", None) or getattr(case.model, "__name__", str(case.model))
        who = principal.label or (
            "anonymous" if principal.user is None else f"user pk {principal.user.pk}"
        )

        conn, user = self.connection, principal.user
        allowed = config.get("allowed_statuses", DEFAULT_ALLOWED_STATUSES)
        denied = config.get("denied_statuses", DEFAULT_DENIED_STATUSES)
        with transaction.atomic(using=conn.alias):
            check_preconditions(conn, case.model, case.pk, context=context, user=user)
            visible = row_visible(case.model, case.pk, principal, connection=conn, context=context)
            outcome = probe_view(
                self.client, conn, principal, case.url,
                context=context, allowed_statuses=allowed, denied_statuses=denied,
            )  # fmt: skip
            finding = compare(
                outcome.allowed, visible, url=case.url, principal=who, method="GET",
                view_status=outcome.status, model=model, pk=case.pk,
            )  # fmt: skip

        if finding.is_failure:
            raise ParityFailure(finding)
        return finding

    def check_all(self, cases):
        raise NotImplementedError("rlsparity.check_all arrives in a later task")


@pytest.fixture
def rlsparity(db, client):
    return ParityChecker(client, connection, getattr(settings, "RLSPARITY", {}))
