#!/bin/bash
# Gera o executável para ESTE Mac (Intel ou Apple Silicon) em dist/CartasINPI
set -e
cd "$(dirname "$0")"
PY=""
for v in 3.13 3.12 3.11 3.10; do
  c="/Library/Frameworks/Python.framework/Versions/$v/bin/python3"
  if [ -x "$c" ]; then PY="$c"; break; fi
done
[ -z "$PY" ] && PY="$(command -v python3)"
[ -x .venv/bin/python ] || "$PY" -m venv .venv
.venv/bin/python -m pip install -q -r requirements.txt pyinstaller
.venv/bin/pyinstaller --onefile --console --name CartasINPI --noconfirm cartas_inpi.py
CARTAS_INPI_DADOS="$(mktemp -d)" dist/CartasINPI --verificar
echo "Pronto: dist/CartasINPI"
