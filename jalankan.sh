#!/usr/bin/env bash
# Linux / macOS
cd "$(dirname "$0")"
python3 -m pip install -r requirements.txt --quiet --disable-pip-version-check 2>/dev/null \
  || python3 -m pip install -r requirements.txt --quiet --break-system-packages
python3 app.py
