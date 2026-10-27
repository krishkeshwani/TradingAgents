@echo off
title Margin Club Launcher
cd /d C:\Users\krish\TradingAgents

REM --- If the dashboard is already running, just open the browser (no error) ---
netstat -ano | findstr ":8080" | findstr LISTENING >nul
if %errorlevel%==0 (
  echo.
  echo  Margin Club is ALREADY running on port 8080.
  echo  Opening your browser...
  start "" http://localhost:8080
  timeout /t 2 >nul
  exit /b
)

echo ============================================================
echo   Starting Margin Club  (dashboard + OpenBB data service)
echo ============================================================
echo.
echo  [1/2] OpenBB data service  -^> http://localhost:6901
start "OpenBB Data Service" cmd /k "cd /d C:\Users\krish\TradingAgents && openbb_service\venv\Scripts\python.exe openbb_service\service.py"
echo  [2/2] Dashboard            -^> http://localhost:8080
start "Margin Club Dashboard" cmd /k "cd /d C:\Users\krish\TradingAgents && set PYTHONUTF8=1 && set PYTHONIOENCODING=utf-8 && venv\Scripts\python.exe webapp\app.py"
echo.
echo  Waiting for the dashboard to come up, then opening your browser...
timeout /t 6 >nul
start "" http://localhost:8080
echo.
echo  Two windows opened (OpenBB + Dashboard). Keep them open while you use it.
echo  Phone (Tailscale on): http://100.100.97.70:8080
echo  You can close THIS window now.
timeout /t 4 >nul
