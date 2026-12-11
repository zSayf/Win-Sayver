@echo off
setlocal
cd /d "%~dp0"
"%~dp0win_sayver_poc\venv\Scripts\python.exe" scripts\prepare_release.py
exit /b %errorlevel%
