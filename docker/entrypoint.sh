#!/bin/sh
# Start PicoChess in the test container: copy the code from the checkout
# mounted at /src, keep picochess.ini, games and logs in the /state volume.
set -eu

APP=/opt/picochess
ARCH=$(uname -m)

# Engines, books and runtime files are excluded: rsync neither copies nor
# deletes them, so the image's resources and the state links survive.
# Generated build output and release archives are skipped too; /build keeps
# only its tracked scripts.
rsync -a --delete \
    --exclude=/.git --exclude=/.claude --exclude=/.tox --exclude=/venv --exclude=/.venv \
    --exclude=/mcp-server/.venv --exclude=__pycache__ \
    --exclude=/dist --exclude=/build/*/ --exclude=/release-assets --exclude=/*.tar.gz \
    --include=/engines/pgn_engine/ --exclude=/engines/pgn_engine/pgn_audio --exclude=/engines/*/ \
    --exclude=/books --exclude=/gamesdb --exclude=/obooksrv \
    --exclude=/games --exclude=/logs --exclude=/picochess.ini --exclude=/talker/voices/voices.ini \
    /src/ "$APP/"

mkdir -p /state/games /state/logs
if [ ! -f /state/picochess.ini ]; then
    # The web examples already use board-type = noeboard, port 80 and this architecture's engines.
    cp "$APP/picochess.ini.example-web-$ARCH" /state/picochess.ini
    echo "Created picochess.ini from picochess.ini.example-web-$ARCH"
fi
ln -sfn /state/picochess.ini "$APP/picochess.ini"
ln -sfn /state/games "$APP/games"
ln -sfn /state/logs "$APP/logs"
[ -f "$APP/talker/voices/voices.ini" ] || cp "$APP/voices-example.ini" "$APP/talker/voices/voices.ini"

cd "$APP"
# A command instead of picochess.py options runs in the synced copy, e.g. the unit tests.
if [ $# -gt 0 ] && [ "${1#-}" = "$1" ]; then
    exec "$@"
fi
exec python picochess.py "$@"
