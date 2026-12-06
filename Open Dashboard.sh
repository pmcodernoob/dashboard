#!/bin/sh
set -eu
umask 077
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
python=${DASHBOARD_PYTHON:-python3}
if ! "$python" -I -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
    echo "Dashboard requires Python 3.9 or newer. Install python3 using your package manager, then reopen Dashboard." >&2
    exit 1
fi
if [ ! -f "$here/bridge.py" ] || [ ! -f "$here/web/index.html" ]; then
    echo "Extract the entire Dashboard download into one folder before opening it." >&2
    exit 1
fi
exec "$python" -E -s "$here/bridge.py" "$@"
