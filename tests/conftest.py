"""Exercise this checkout even when a different cookbook version is installed."""

import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "impresso_cookbook", Path(__file__).resolve().parents[1] / "lib/__init__.py"
)
package = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = package
spec.loader.exec_module(package)
