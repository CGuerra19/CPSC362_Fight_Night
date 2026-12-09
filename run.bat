@echo off
REM Fight Night Analyzer launcher (Windows). Double-click to run.
cd /d "%~dp0"
if not exist venv (
  echo First run: setting up, about a minute...
  python -m venv venv || (echo Python 3 is required: https://www.python.org/downloads/ & pause & exit /b 1)
  venv\Scripts\pip install -q -r requirements.txt
)
start "" http://127.0.0.1:5000
echo Fight Night Analyzer is running at http://127.0.0.1:5000  - close this window to stop
venv\Scripts\python main.py
pause
