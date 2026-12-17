@echo off
rem Wild Moto Intelligence - start the app and open the dashboard in your browser.
rem Keep this window open while you use the app; close it (or press Ctrl+C) to stop.
rem Options are passed through, e.g.:  start.bat --no-browser
cd /d "%~dp0"
if defined CI set "WMI_NO_PAUSE=1"
if not exist "backend\.venv\Scripts\python.exe" goto :not_installed
"backend\.venv\Scripts\python.exe" -m wmi.cli serve %*
if not defined WMI_NO_PAUSE pause
exit /b 0
:not_installed
echo Wild Moto Intelligence is not installed yet. Run install.bat first.
if not defined WMI_NO_PAUSE pause
exit /b 1
