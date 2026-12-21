#!/bin/bash
cd "$(dirname "$0")"
.venv/bin/python cartas_inpi.py --configurar
read -n1 -p "Pronto. Tecle algo para fechar."
