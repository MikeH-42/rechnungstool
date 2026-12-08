#!/bin/bash
# Baut die Windows-Installationsdatei Rechnungstool-Setup-<Version>.exe (unter Linux, mit NSIS).
# Benötigt: makensis (apt install nsis), python3.13 mit pip und markdown, curl, unzip. Internet für Python und Pakete.
# Aufruf: installer/bauen.sh [Zielordner]
set -euo pipefail
QUELLE="$(cd "$(dirname "$0")/.." && pwd)"
ZIEL="${1:-$QUELLE/..}"
PY_VERSION="3.13.17"          # offizielles CPython für Windows x64 (NuGet-Paket "python" der Python Software Foundation)
VERSION="$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$QUELLE/config.py")"
ARBEIT="$(mktemp -d)"
trap 'rm -rf "$ARBEIT"' EXIT
PAKET="$ARBEIT/paket"
mkdir -p "$PAKET/python" "$PAKET/app"

echo "== Python $PY_VERSION (Windows x64) holen"
curl -sSfL -o "$ARBEIT/python.nupkg" "https://api.nuget.org/v3-flatcontainer/python/$PY_VERSION/python.$PY_VERSION.nupkg"
mkdir "$ARBEIT/nupkg" && unzip -q "$ARBEIT/python.nupkg" -d "$ARBEIT/nupkg"
cp -r "$ARBEIT/nupkg/tools/." "$PAKET/python/"
rm -rf "$PAKET/python/include" "$PAKET/python/libs" "$PAKET/python/Lib/ensurepip" "$PAKET/python/Lib/idlelib" \
       "$PAKET/python/Lib/turtledemo" "$PAKET/python/Lib/site-packages/"pip* "$PAKET/python/Lib/site-packages/README.txt"

echo "== Pakete für Windows (cp313, win_amd64) installieren"
python3 -m pip install -q --no-compile --target "$PAKET/python/Lib/site-packages" --platform win_amd64 \
    --python-version 3.13 --implementation cp --abi cp313 --only-binary=:all: -r "$QUELLE/requirements.txt"
rm -rf "$PAKET/python/Lib/site-packages/bin"

# Pfade fest vorgeben: keine Einflüsse durch ein evtl. installiertes System-Python oder PYTHONPATH
printf 'Lib\r\nDLLs\r\nLib\\site-packages\r\n..\\app\r\nimport site\r\n' > "$PAKET/python/python313._pth"

echo "== Programm kopieren"
cp "$QUELLE"/*.py "$QUELLE/LIESMICH.md" "$QUELLE/requirements.txt" "$PAKET/app/"
cp -r "$QUELLE/static" "$QUELLE/templates" "$PAKET/app/"
rm -f "$PAKET/app/static/logo.png" "$PAKET/app/static/logo_rgb.png"
python3 - "$QUELLE/LIESMICH.md" "$PAKET/app/static/anleitung.html" <<'PY'
import sys, markdown
text = open(sys.argv[1], encoding="utf-8").read()
html = markdown.markdown(text, extensions=["tables", "sane_lists"])
open(sys.argv[2], "w", encoding="utf-8").write(
    '<!doctype html><html lang="de"><head><meta charset="utf-8"><title>Rechnungstool – Anleitung</title>'
    '<style>body{font-family:"Segoe UI",Arial,sans-serif;max-width:860px;margin:30px auto;padding:0 20px;'
    'line-height:1.5;color:#222}code{background:#eef1f5;padding:1px 4px;border-radius:3px}h1,h2{color:#1f3a5f}'
    '</style></head><body>' + html + '</body></html>')
PY
find "$PAKET" -name "__pycache__" -prune -exec rm -rf {} +

echo "== Vorkompilieren (schnellerer erster Start)"
python3 -m compileall -q -j0 --invalidation-mode checked-hash "$PAKET/python/Lib" "$PAKET/app" >/dev/null || true

echo "== Installer bauen"
makensis -V2 -INPUTCHARSET UTF8 -DVERSION="$VERSION" -DPAKET="$PAKET" -DQUELLE="$QUELLE" \
    -DAUSGABE="$ZIEL/Rechnungstool-Setup-$VERSION.exe" "$QUELLE/installer/rechnungstool.nsi"
ls -la "$ZIEL/Rechnungstool-Setup-$VERSION.exe"
