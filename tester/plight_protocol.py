"""The P-Light protocol, loaded from the integration so there is only one copy.

``custom_components/plight/protocol.py`` is pure Python (standard library only),
so it is loaded by file path: importing it as ``custom_components.plight.protocol``
would run the integration's ``__init__.py`` and need Home Assistant installed.
"""

import importlib.util
from pathlib import Path
import sys

_PATH = Path(__file__).resolve().parent.parent / "custom_components" / "plight" / "protocol.py"

_spec = importlib.util.spec_from_file_location(__name__, _PATH)
_module = importlib.util.module_from_spec(_spec)
# Replace this shim with the real module before running it (dataclasses look it up here).
sys.modules[__name__] = _module
_spec.loader.exec_module(_module)
