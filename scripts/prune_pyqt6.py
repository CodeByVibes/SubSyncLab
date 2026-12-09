"""Trim the PyQt6 install down to QtCore.

Upstream (`assy`) lists PyQt6 as a dependency because its GUI uses it, and its
`utils` module imports `PyQt6.QtCore` at load time. The sync path needs nothing
beyond QtCore (upstream's cli.py documents this); the rest of PyQt6 is about
220 MB that the image never uses (QtGui/QtWidgets cannot even load without
libEGL). This keeps the real QtCore, so upstream behaves exactly as it does
with the full package, and deletes the rest.

Used by the Dockerfile and by CI, so the real-engine tests run against the same
trimmed install that ships. It exits non-zero if the trimmed package no longer
imports, which is how a new PyQt6 layout or a new upstream Qt dependency on the
sync path gets noticed.

Usage: python prune_pyqt6.py
"""

import importlib.util
import pathlib
import shutil
import subprocess
import sys

KEEP_TOP = {"__init__.py", "QtCore.abi3.so", "Qt6"}
KEEP_TOP_PREFIX = ("sip",)
KEEP_LIB_PREFIX = ("libQt6Core.so", "libicu")


def mb(path: pathlib.Path) -> float:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) / 1e6


def remove(path: pathlib.Path) -> None:
    shutil.rmtree(path) if path.is_dir() and not path.is_symlink() else path.unlink()


def main() -> int:
    spec = importlib.util.find_spec("PyQt6")
    if spec is None or not spec.submodule_search_locations:
        print("PyQt6 is not installed", file=sys.stderr)
        return 1
    root = pathlib.Path(list(spec.submodule_search_locations)[0])
    before = mb(root)

    for entry in root.iterdir():
        if entry.name in KEEP_TOP or entry.name.startswith(KEEP_TOP_PREFIX):
            continue
        remove(entry)
    qt = root / "Qt6"
    for entry in qt.iterdir():
        if entry.name != "lib":
            remove(entry)
    for entry in (qt / "lib").iterdir():
        if not entry.name.startswith(KEEP_LIB_PREFIX):
            remove(entry)

    # Prove the trimmed package still works: QtCore, and upstream's CLI module
    # (which pulls in QtCore through utils/constants).
    check = "import PyQt6.QtCore; from main import cli"
    result = subprocess.run([sys.executable, "-c", check], capture_output=True, text=True)
    if result.returncode != 0:
        print(f"trimmed PyQt6 no longer imports:\n{result.stderr}", file=sys.stderr)
        return 1
    print(f"PyQt6 trimmed to QtCore: {before:.0f} MB -> {mb(root):.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
