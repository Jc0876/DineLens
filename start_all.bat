@echo off
setlocal
cd /d "%~dp0"

if exist "var\admin_env.bat" call "var\admin_env.bat"

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv\Scripts\python.exe not found.
  echo Create the environment first:
  echo   python -m venv .venv
  echo   .venv\Scripts\python.exe -m pip install -r requirements-dev.txt
  pause
  exit /b 1
)

if not exist "var\logs" mkdir "var\logs"

if "%DINELENS_ADMIN_TOKEN%"=="" (
  echo DINELENS_ADMIN_TOKEN is not configured.
  set /p DINELENS_ADMIN_TOKEN=Enter admin token:
)
if "%DINELENS_ADMIN_TOKEN%"=="" (
  echo [WARN] No admin token. The panel will open but its API will return 503.
)

set "PY=%~dp0.venv\Scripts\python.exe"
set "ADMIN_PORT=%DINELENS_ADMIN_PORT%"
if "%ADMIN_PORT%"=="" set "ADMIN_PORT=8765"
set "SUPERVISOR_PORT=%DINELENS_SUPERVISOR_PORT%"
if "%SUPERVISOR_PORT%"=="" set "SUPERVISOR_PORT=8766"

"%PY%" -c "import socket,sys; s=socket.socket(); s.settimeout(0.5); sys.exit(0 if s.connect_ex(('127.0.0.1',%SUPERVISOR_PORT%))==0 else 1)" >nul 2>&1
if errorlevel 1 (
  echo Starting backend supervisor on http://127.0.0.1:%SUPERVISOR_PORT% ...
  start "DineLens Supervisor" /min "%PY%" -m uvicorn admin.backend_supervisor:app --host 127.0.0.1 --port %SUPERVISOR_PORT%
  "%PY%" admin\wait_port.py %SUPERVISOR_PORT% >nul 2>&1
) else (
  echo Backend supervisor already listening on 127.0.0.1:%SUPERVISOR_PORT%.
)

"%PY%" -c "import socket,sys; s=socket.socket(); s.settimeout(0.5); sys.exit(0 if s.connect_ex(('127.0.0.1',8000))==0 else 1)" >nul 2>&1
if not errorlevel 1 goto backend_running
echo Requesting supervisor to start backend on http://127.0.0.1:8000 ...
"%PY%" -c "import os,urllib.request; r=urllib.request.Request('http://127.0.0.1:%SUPERVISOR_PORT%/api/backend/start', method='POST', headers={'X-Admin-Token':os.environ.get('DINELENS_ADMIN_TOKEN','')}); urllib.request.urlopen(r, timeout=40).read()" >nul 2>&1
if not errorlevel 1 goto backend_started
echo Supervisor unavailable, starting backend directly ...
start "DineLens Backend" /min "%PY%" -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
goto backend_started
:backend_running
echo Backend already listening on 127.0.0.1:8000.
:backend_started

"%PY%" -c "import socket,sys; s=socket.socket(); s.settimeout(0.5); sys.exit(0 if s.connect_ex(('127.0.0.1',%ADMIN_PORT%))==0 else 1)" >nul 2>&1
if errorlevel 1 (
  echo Starting control panel on http://127.0.0.1:%ADMIN_PORT% ...
  start "DineLens Admin" /min "%PY%" -m uvicorn admin.server:app --host 127.0.0.1 --port %ADMIN_PORT%
) else (
  echo Control panel already listening on 127.0.0.1:%ADMIN_PORT%.
)

"%PY%" admin\wait_port.py %ADMIN_PORT% >nul 2>&1
if errorlevel 1 echo [WARN] Control panel is not answering on 127.0.0.1:%ADMIN_PORT% yet.

set "EDGE=%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
if not exist "%EDGE%" set "EDGE=%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"
if exist "%EDGE%" (
  start "" "%EDGE%" --app=http://127.0.0.1:%ADMIN_PORT%
) else (
  start "" http://127.0.0.1:%ADMIN_PORT%
)

endlocal
