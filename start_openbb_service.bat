@echo off
REM Launch the OpenBB data micro-service in its ISOLATED openbb venv (port 6901).
REM The main dashboard (webapp\app.py) calls this over HTTP and falls back to
REM yfinance if it is not running.
cd /d "%~dp0"
set PYTHONUTF8=1
".\openbb_service\venv\Scripts\python.exe" ".\openbb_service\service.py"
