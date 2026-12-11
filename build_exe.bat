@echo off
setlocal
cd /d "%~dp0"
set "APP_PY=%~dp0win_sayver_poc\venv\Scripts\python.exe"
if not exist "%APP_PY%" (
    echo Run run_win_sayver.bat once to create the application environment.
    exit /b 1
)
"%APP_PY%" -m pip install -r requirements-dev.txt
if errorlevel 1 exit /b 1
"%APP_PY%" scripts\build_release.py
exit /b %errorlevel%
