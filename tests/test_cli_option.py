import subprocess
import sys
from importlib.metadata import entry_points

import pytest

installed = any(point.name == "rlsparity" for point in entry_points(group="pytest11"))


@pytest.mark.skipif(not installed, reason="the plugin entry point needs an installed package")
def test_options_are_listed_in_the_pytest_help(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--help"],
        capture_output=True, text=True, cwd=tmp_path, check=True,
    )  # fmt: skip

    assert "--rlsparity-report=PATH" in result.stdout
    assert "--rlsparity-all" in result.stdout
    assert "--rlsparity-fail-on-stricter" in result.stdout
    assert "--rlsparity-fail-on-unused" in result.stdout
    assert "--rlsparity-unused=URLCONF" in result.stdout
    assert "--rlsparity-unused-ignore=PREFIX" in result.stdout
    assert "--rlsparity-unused-stubs" in result.stdout
