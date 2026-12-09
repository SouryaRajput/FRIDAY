#!/usr/bin/env bash
set -eu
export TEAM_X_USER_DATA_DIR="${TEAM_X_USER_DATA_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/friday-team/homiq-teamx}"
export FRIDAY_TEAMX_BRIDGE=1
desktop="${FRIDAY_TEAMX_DESKTOP:-${XDG_DATA_HOME:-$HOME/.local/share}/friday-teamx/apps/desktop}"
if [[ ! -f "$TEAM_X_USER_DATA_DIR/team-x/team-x.sqlite" ]]; then
    echo "HOMIQ's Team-X profile is missing." >&2
    exit 1
fi
cd "$desktop"
umask 077
exec flock --exclusive --nonblock "$TEAM_X_USER_DATA_DIR/desktop.lock" bash -c '
python3 - "$TEAM_X_USER_DATA_DIR/meetings.sock" <<\PY
import errno
import os
from pathlib import Path
import socket
import stat
import sys

path = Path(sys.argv[1])
try:
    info = path.lstat()
except FileNotFoundError:
    sys.exit(0)
if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
    sys.exit("Team-X bridge path is occupied by something other than our socket")
with socket.socket(socket.AF_UNIX) as client:
    client.settimeout(0.5)
    try:
        client.connect(str(path))
    except OSError as exc:
        if exc.errno not in (errno.ECONNREFUSED, errno.ENOENT):
            raise
    else:
        sys.exit(3)
path.unlink(missing_ok=True)
PY
status=$?
case "$status" in
    0) exec ./node_modules/.bin/electron . ;;
    3) exit 0 ;;
    *) exit "$status" ;;
esac
'
