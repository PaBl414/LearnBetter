#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd -- "$root"
if [[ ! -x .venv-linux/bin/python || ! -f web/dist/index.html ]]; then
    echo "Najpierw uruchom: bash packaging/setup.sh" >&2
    exit 1
fi
exec .venv-linux/bin/python -m desktop.panel "$@"
