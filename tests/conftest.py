import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "tests.settings")

import django

django.setup()


def pytest_configure(config):
    # An installed rlsparity registers itself through its entry point; load the
    # source tree's plugin only when that did not happen.
    if not config.pluginmanager.has_plugin("rlsparity"):
        config.pluginmanager.import_plugin("rlsparity.plugin")
