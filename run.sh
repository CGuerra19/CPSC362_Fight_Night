#!/usr/bin/env bash
# Fight Night Analyzer launcher (Linux/macOS). Double-click or run: ./run.sh
cd "$(dirname "$0")"
if [ ! -d venv ]; then
  echo "First run: setting up (about a minute)..."
  python3 -m venv venv || { echo "Python 3 is required."; exit 1; }
  venv/bin/pip install -q -r requirements.txt
fi
( sleep 2; xdg-open http://127.0.0.1:5000 >/dev/null 2>&1 || open http://127.0.0.1:5000 >/dev/null 2>&1 ) &
echo "Fight Night Analyzer is running at http://127.0.0.1:5000  (Ctrl+C to stop)"
venv/bin/python main.py
