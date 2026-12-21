#!/usr/bin/env bash
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd -- "$root"

if [[ "$(uname -s)" != Linux || "$(uname -m)" != x86_64 ]]; then
    echo "Ten skrypt obsługuje Linuksa x86_64." >&2
    exit 1
fi

python="${PYTHON:-python3}"
if ! command -v "$python" >/dev/null || ! "$python" -c 'import sys, tkinter; assert sys.implementation.name == "cpython" and (3, 12) <= sys.version_info[:2] < (3, 15); tkinter.Tcl().eval("info patchlevel")'; then
    echo "Zainstaluj CPython 3.12–3.14 z Tcl/Tk i venv. Zobacz sekcję Linux w README." >&2
    exit 1
fi
if ! command -v npm >/dev/null || ! command -v node >/dev/null || ! node -e 'const [major, minor] = process.versions.node.split(".").map(Number); process.exit(major > 22 || (major === 22 && minor >= 12) ? 0 : 1)'; then
    echo "Zainstaluj Node.js 22.12 lub nowszy oraz npm." >&2
    exit 1
fi

"$python" -m venv .venv-linux
.venv-linux/bin/python -m pip --isolated install --only-binary=:all: -r packaging/requirements-linux.txt
.venv-linux/bin/python -m pip check
.venv-linux/bin/python -m server.diagnostics
npm --prefix web ci
npm --prefix web run build
echo "Gotowe. Uruchom: python3 desktop/launch.py"
