import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "tests.settings")

import django  # noqa: E402 - settings must be chosen first

django.setup()  # noqa: E402

pytest_plugins = ["rlsparity.plugin"]
