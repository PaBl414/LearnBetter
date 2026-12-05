"""Assemble relocatable CPython 3.12 x64 from an installed builder and locked wheels."""

import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig


def build_runtime(destination):
    if sys.version_info[:2] != (3, 12) or sysconfig.get_platform() != "win-amd64":
        raise ValueError("Budowanie wymaga Pythona 3.12 x64 dla Windows.")
    source = Path(sys.base_prefix)
    destination.mkdir(parents=True, exist_ok=False)
    for folder in ("Lib", "DLLs", "tcl"):
        shutil.copytree(source / folder, destination / folder,
                        ignore=shutil.ignore_patterns("__pycache__", "site-packages", "test"))
    for item in ("python.exe", "pythonw.exe", "python312.dll", "python3.dll",
                 "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt"):
        shutil.copy2(source / item, destination / item)
    packaging = Path(__file__).resolve().parent
    subprocess.run([sys.executable, "-m", "pip", "--disable-pip-version-check", "install", "--no-index",
                    "--require-hashes", "--find-links", str(packaging / "wheelhouse"), "-r",
                    str(packaging / "requirements-win.lock"), "--target", str(destination / "Lib/site-packages"),
                    "--no-compile"], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    build_runtime(parser.parse_args().destination.resolve())
