#!/usr/bin/env bash
set -euo pipefail
HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
python3 -m venv "$HERE/.venv"
"$HERE/.venv/bin/python" -m pip install --cache-dir "$HERE/.state/pip-cache" -r "$HERE/requirements.txt"
