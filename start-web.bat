@echo off
setlocal

pushd "%~dp0"
start "WallShift Studio" /MIN cmd /k ".venv\Scripts\python.exe run_web.py"
start "" "http://127.0.0.1:8765"
popd
