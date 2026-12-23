@echo off
setlocal
cd /d "%~dp0"
REM Bridge :8787 also starts the Decision Controller (python_brain -> gateway :8788).
set "PY=C:\Python314\python.exe"
if not exist "%PY%" set "PY=python"
start "PU Prime Bridge + Python Brain Controller" cmd /k ""%PY%" -m src.webhook_server"
start "Vela Signal Gateway" cmd /k ""%PY%" -m src.execution_gateway"
cd /d "%~dp0vela_workspace"
start "BTC Vela Workspace" cmd /k "npm.cmd run dev"
timeout /t 3 /nobreak >nul
start "" "http://127.0.0.1:5173/"
endlocal
