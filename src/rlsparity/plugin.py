"""Pytest plugin providing the ``rlsparity`` fixture."""

import pytest


class ParityChecker:
    """Entry point for parity checks; implementation arrives in a later task."""

    def check(self, case):
        raise NotImplementedError("rlsparity.check arrives in a later task")

    def check_all(self, cases):
        raise NotImplementedError("rlsparity.check_all arrives in a later task")


@pytest.fixture
def rlsparity():
    return ParityChecker()
