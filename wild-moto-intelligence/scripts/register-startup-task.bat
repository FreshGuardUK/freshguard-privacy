@echo off
rem OPTIONAL: start Wild Moto Intelligence automatically (minimised, no browser) when you log in,
rem so scheduled scans run without you remembering to launch it. Remove with:
rem   schtasks /Delete /TN "Wild Moto Intelligence" /F
set "ROOT=%~dp0.."
for %%I in ("%ROOT%") do set "ROOT=%%~fI"
schtasks /Create /TN "Wild Moto Intelligence" /SC ONLOGON /RL LIMITED /F /TR "cmd /c start \"Wild Moto Intelligence\" /min \"%ROOT%\backend\.venv\Scripts\python.exe\" -m wmi.cli serve --no-browser"
if errorlevel 1 (echo Could not create the scheduled task. & pause & exit /b 1)
echo Done. The app will start at your next log-in and be available at http://127.0.0.1:8765/
pause
