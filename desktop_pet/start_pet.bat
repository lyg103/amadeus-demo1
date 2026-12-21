@echo off
setlocal
cd /d "%~dp0.."
set HF_HUB_OFFLINE=1
set PYTHONUTF8=1
start "" ".petenv\Scripts\pythonw.exe" "desktop_pet\pet_app.py" %*
endlocal
