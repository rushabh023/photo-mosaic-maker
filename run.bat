@echo off
rem Windows launcher: double-click to start Photo Mosaic Maker.
rem First run creates a private Python environment and installs what's needed.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo First run: setting up, this takes a minute...
  py -3 -m venv .venv || python -m venv .venv || goto :error
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || goto :error
)
".venv\Scripts\pythonw.exe" mosaic.py
goto :eof
:error
echo Setup failed. Install Python 3 from https://www.python.org and try again.
pause
