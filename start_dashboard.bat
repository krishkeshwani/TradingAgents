@echo off
REM Launch the TradingAgents web dashboard. Double-click this file.
cd /d C:\Users\krish\TradingAgents
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
set TRADINGAGENTS_LLM_MAX_RETRIES=8
echo Starting TradingAgents dashboard...
echo Open the http URL shown below in your browser. It listens on this PC only;
echo to use it from your phone on a trusted Wi-Fi, run "set HOST=0.0.0.0" first.
echo Press Ctrl+C in this window to stop.
echo.
venv\Scripts\python.exe webapp\app.py
pause
