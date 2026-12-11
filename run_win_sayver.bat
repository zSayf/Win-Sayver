@echo off
setlocal
cd /d "%~dp0"
set "APP_PY=%~dp0win_sayver_poc\venv\Scripts\python.exe"
if not exist "%APP_PY%" (
    python -m venv "%~dp0win_sayver_poc\venv"
    if errorlevel 1 goto :failed
)
"%APP_PY%" -c "import sys; assert sys.version_info >= (3,11), 'Python 3.11 or newer is required'"
if errorlevel 1 goto :failed
"%APP_PY%" -m pip install -r "%~dp0requirements.txt"
if errorlevel 1 goto :failed
"%APP_PY%" "%~dp0win_sayver_poc\main_gui.py"
exit /b %errorlevel%
:failed
echo Win Sayver could not start. Review the error above and try again.
pause
exit /b 1
