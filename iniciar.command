#!/bin/bash
cd "$(dirname "$0")"
PY=""
for v in 3.13 3.12 3.11 3.10; do
  c="/Library/Frameworks/Python.framework/Versions/$v/bin/python3"
  if [ -x "$c" ]; then PY="$c"; break; fi
done
[ -z "$PY" ] && PY="$(command -v python3)"
if [ ! -x ".venv/bin/python" ]; then
  echo "Preparando o ambiente (somente na primeira vez)..."
  "$PY" -m venv .venv && .venv/bin/python -m pip install -q -r requirements.txt || { echo "Falha na instalação."; read -n1; exit 1; }
fi
if [ ! -f ".env" ]; then
  .venv/bin/python cartas_inpi.py --configurar || exit 1
fi
if [ ! -s "processos.txt" ]; then
  echo "Coloque os processos em processos.txt (um por linha) e abra de novo."; open -e processos.txt; read -n1; exit 1
fi
.venv/bin/python cartas_inpi.py processos.txt "$@"
