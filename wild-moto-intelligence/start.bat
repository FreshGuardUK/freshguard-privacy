@echo off
rem Wild Moto Intelligence - start the app and open the dashboard in your browser.
rem Keep this window open while you use the app; close it (or press Ctrl+C) to stop.
cd /d "%~dp0"
if not exist "backend\.venv\Scripts\python.exe" goto :not_installed
"backend\.venv\Scripts\python.exe" -m wmi.cli serve
pause
exit /b 0
:not_installed
echo Wild Moto Intelligence is not installed yet. Run install.bat first.
pause
exit /b 1
