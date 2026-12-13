#!/bin/sh
# Builds dist/Grabbit.dmg on an Apple Silicon Mac: Grabbit.app with its window (ui/), yt-dlp, ffmpeg and the Playwright driver inside.
# Run it from a Python environment with requirements.txt installed and a static ffmpeg on PATH.
# Re-run whenever sites stop working: it pulls the latest yt-dlp first.
set -e
cd "$(dirname "$0")"
PYTHON=${PYTHON:-python3}
FFMPEG=${FFMPEG:-$(command -v ffmpeg || true)}
[ -n "$FFMPEG" ] || { echo "ffmpeg not found on PATH"; exit 1; }
"$PYTHON" -m pip install -q -U yt-dlp
# yt-dlp only accepts the yt-dlp-ejs version it pins (YouTube breaks otherwise): install exactly that one
"$PYTHON" -c "import subprocess, sys; from importlib.metadata import requires; pin = next(r.split(';')[0] for r in requires('yt-dlp') if r.startswith('yt-dlp-ejs')); subprocess.check_call([sys.executable, '-m', 'pip', 'install', '-q', pin])"
# the release workflow sets GRABBIT_VERSION (shown in the title bar, used for the update check)
rm -f grabbit_version.py
[ -z "$GRABBIT_VERSION" ] || echo "VERSION = \"$GRABBIT_VERSION\"" > grabbit_version.py
"$PYTHON" -m PyInstaller --noconfirm --windowed --name Grabbit \
  --add-binary "$FFMPEG:." --add-data "ui:ui" --icon icon/grabbit.icns --collect-data playwright downloader.py
"$PYTHON" update_notices.py "$FFMPEG" dist/THIRD_PARTY_NOTICES-macOS.md
rm -rf build/dmg dist/Grabbit.dmg
mkdir -p build/dmg
cp -R dist/Grabbit.app build/dmg/
ln -s /Applications build/dmg/Applications  # drag-to-install
hdiutil create -volname Grabbit -srcfolder build/dmg -format UDZO dist/Grabbit.dmg
echo "Built dist/Grabbit.dmg"
