@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" goto setup
if not exist "var\core-db.json" goto setup
echo JIWARAK GIS - Open http://127.0.0.1:8765/ when ready. Press Ctrl+C to stop the web server.
".venv\Scripts\python.exe" -B -m app.run --model 4b
exit /b %errorlevel%
:setup
echo Setup is incomplete. See README.md before running this launcher.
exit /b 1
