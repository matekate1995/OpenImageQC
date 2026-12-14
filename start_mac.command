#!/bin/bash
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv || { echo "Установите Python 3 с tkinter: python.org"; read -r; exit 1; }
fi
.venv/bin/python -m pip install -r requirements.txt || { echo "Не удалось установить библиотеки"; read -r; exit 1; }
.venv/bin/python stock_qc.py
