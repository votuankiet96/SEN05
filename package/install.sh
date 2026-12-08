#!/bin/sh
# AGE installer for Linux. Run from the folder the approved zip was unzipped into:
#   sh install.sh <zip> <zip_sha256> <manifest_sha256> <source_commit>
set -eu
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
py=$(command -v python3) || { echo "AGE install refused: python3 (3.9 or newer) not found" >&2; exit 1; }
"$py" -I -c 'import sys; sys.exit(sys.version_info < (3, 9))' || { echo "AGE install refused: $py is older than 3.9" >&2; exit 1; }
exec "$py" -I "$here/age.py" install "$@"
