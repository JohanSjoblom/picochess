#!/bin/bash
set -u
cd "$(dirname "$0")" || exit 1
python="${PICOCHESS_TEST_PYTHON:-$HOME/PicoChess Mac Test/venv/bin/python}"
if [ ! -x "$python" ]; then
    python="$(command -v python3.11 || true)"
fi
if [ -z "$python" ]; then
    echo 'Python 3.11 fehlt. Die Testumgebung im PicoChess-Projekt installieren.'
    exit 2
fi
if [ "$#" -gt 0 ]; then
    exec "$python" -B Tests/android_regression.py "$@"
fi
mkdir -p Tests/Pruefberichte || exit 2
report="Tests/Pruefberichte/Android-$(date '+%Y-%m-%d_%H-%M-%S').json"
echo 'Lokale Tests und neueste gebaute APK; Geräte bleiben unverändert.'
echo 'Für den optionalen Gerätetest mit --device aufrufen (siehe Tests/Android-Prüfsuite.md).'
exec "$python" -B Tests/android_regression.py --host --latest-apk --report "$report"
