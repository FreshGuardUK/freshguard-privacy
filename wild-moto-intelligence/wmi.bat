@echo off
rem Command-line access, e.g.:  wmi.bat scan --all   |   wmi.bat backup   |   wmi.bat sources
cd /d "%~dp0"
"backend\.venv\Scripts\python.exe" -m wmi.cli %*
