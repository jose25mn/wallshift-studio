@echo off
setlocal

pushd "%~dp0"
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8765" ^| findstr "LISTENING"') do taskkill /PID %%a /F >nul 2>nul
start "WallShift Studio" /MIN cmd /k ".venv\Scripts\python.exe run_web.py"
start "" "http://127.0.0.1:8765"
popd
