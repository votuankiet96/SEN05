#!/usr/bin/env bash
# Uninstall AGE for this Linux user: removes the AGE hooks and release; settings outside AGE are kept.
# Run: bash Uninstall_AGE.sh   (from any folder; no sudo)
# Checks age_kit.py (next to this file) against its approved SHA-256, then runs `age_kit.py uninstall` with python3.
set -u
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)" || { echo "STOPPED: cannot determine the folder of this script"; exit 1; }
HELPER_SHA="8674a30467ae8697b2c227477bd5e0e26fd34bc8c8202ee260b3cbba075115bc"
PY="$(command -v python3)" || { echo "STOPPED: python3 was not found; install Python 3.9 or newer, then run again."; exit 1; }
command -v sha256sum >/dev/null || { echo "STOPPED: sha256sum (coreutils) was not found."; exit 1; }
[ -f "$DIR/age_kit.py" ] || { echo "STOPPED: age_kit.py is missing in $DIR; extract the whole kit zip, then run again."; exit 1; }
HAVE="$(sha256sum "$DIR/age_kit.py" | cut -d' ' -f1)"
[ "$HAVE" = "$HELPER_SHA" ] || { echo "STOPPED: $DIR/age_kit.py differs from the approved SHA-256 $HELPER_SHA; download the kit again."; exit 1; }
cd "$DIR" && exec "$PY" -I "$DIR/age_kit.py" uninstall
