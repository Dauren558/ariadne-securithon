@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" (
  py -3.11 -m venv .venv
  if errorlevel 1 goto fail
)
.venv\Scripts\python.exe -c "import fastapi,psutil,pydantic,httpx,uvicorn" >nul 2>&1
if errorlevel 1 (
  .venv\Scripts\python.exe -m pip install -r requirements.txt
  if errorlevel 1 goto fail
)
if not exist "web\dist\index.html" (
  call npm.cmd --prefix web ci --no-audit --no-fund
  if errorlevel 1 goto fail
  call npm.cmd --prefix web run build
  if errorlevel 1 goto fail
)
if not defined SOC_PORT set SOC_PORT=8765
echo ARIADNE - http://127.0.0.1:%SOC_PORT%/
.venv\Scripts\python.exe app.py
if errorlevel 1 goto fail
exit /b 0
:fail
echo Startup failed. See README.md.
pause
exit /b 1
