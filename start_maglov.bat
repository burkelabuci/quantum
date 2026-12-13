@echo off
setlocal
cd /d "%~dp0"

where curl.exe >nul 2>&1
if errorlevel 1 goto start_server
curl.exe --silent --fail http://127.0.0.1:5000/ >nul 2>&1
if not errorlevel 1 goto already_running

:start_server
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo The local environment is missing. Run:
  echo   py -m venv .venv
  echo   .venv\Scripts\python.exe -m pip install -r requirements-web.txt
  exit /b 1
)
start "MagLOV local server" /min "%~dp0.venv\Scripts\python.exe" "%~dp0maglov_web.py"
timeout /t 3 >nul

:already_running
echo MagLOV is running at http://127.0.0.1:5000/
