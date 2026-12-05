"""Atomic writes for encrypted files."""

import os
from tempfile import TemporaryDirectory
from pathlib import Path


def write_atomic(path, data):
    with TemporaryDirectory(dir=path.parent) as temp:
        staging = Path(temp) / "data"
        with staging.open("xb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(staging, path)
