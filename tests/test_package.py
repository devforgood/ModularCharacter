import os
import subprocess
import sys
from pathlib import Path

from modularcharacter import __version__

SRC = Path(__file__).resolve().parents[1] / "src"
# Imports every module that runs outside Blender in an interpreter that has no numpy.
WITHOUT_NUMPY = """
import importlib, pathlib, sys
sys.modules["numpy"] = None
root = pathlib.Path(sys.argv[1])
names = [".".join(path.relative_to(root).with_suffix("").parts)
         for path in sorted((root / "modularcharacter").rglob("*.py"))
         if path.name not in ("__init__.py", "__main__.py")]
inside_blender = "modularcharacter.adapters.blender."
names = [name for name in names
         if not name.startswith(inside_blender) or name == inside_blender + "runner"]
for name in names:
    importlib.import_module(name)
print(len(names), "modularcharacter.cli" in names)
"""


def test_package_has_version() -> None:
    assert __version__ == "0.1.0"


def test_nothing_outside_blender_needs_numpy() -> None:
    """numpy is there for the tests. Who installs the package does not get it, and only
    code that runs in Blender's own Python may use it."""
    done = subprocess.run([sys.executable, "-c", WITHOUT_NUMPY, str(SRC)], capture_output=True,
                          text=True, env={**os.environ, "PYTHONPATH": str(SRC)}, check=False)
    assert done.returncode == 0, done.stderr
    count, has_cli = done.stdout.split()
    assert int(count) > 50 and has_cli == "True"
