#!/usr/bin/env sh
# Builds dist/bo-extract for macOS/Linux (PyInstaller can't cross-compile: build the Windows exe on Windows).
set -e
cd "$(dirname "$0")"
python3 -m venv .venv
. .venv/bin/activate
pip install -q -r requirements.txt pyinstaller
pyinstaller --onefile --console --name bo-extract --hidden-import bo_pdf --collect-submodules pypdf bo_extract.py
echo "Built dist/bo-extract"
