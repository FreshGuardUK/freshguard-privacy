@echo off
rem Wild Moto Intelligence - one-time installer for Windows.
rem Requires Python 3.11+ (python.org, tick "Add python.exe to PATH") and Node.js 20+ (nodejs.org).
rem Optional: set WMI_PYTHON to the Python command to use (e.g. "py -3.12") if you have several.
setlocal
cd /d "%~dp0"
if defined CI set "WMI_NO_PAUSE=1"
echo.
echo === Wild Moto Intelligence installer ===
echo.
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
if defined WMI_PYTHON set "PY=%WMI_PYTHON%"
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" 2>nul
if errorlevel 1 goto :need_python
if not exist "backend\.venv\Scripts\python.exe" (
  echo Creating Python virtual environment...
  %PY% -m venv "backend\.venv"
  if errorlevel 1 goto :failed
)
echo Installing Python packages...
"backend\.venv\Scripts\python.exe" -m pip install --upgrade pip
"backend\.venv\Scripts\python.exe" -m pip install -r "backend\requirements.txt"
if errorlevel 1 goto :failed
"backend\.venv\Scripts\python.exe" -m pip install --no-deps -e "backend"
if errorlevel 1 goto :failed
where node >nul 2>nul
if errorlevel 1 goto :need_node
echo Building the dashboard...
pushd frontend
call npm install --no-audit --no-fund
if errorlevel 1 goto :failed_popd
call npm run build
if errorlevel 1 goto :failed_popd
popd
echo Preparing the database...
"backend\.venv\Scripts\python.exe" -m wmi.cli init
if errorlevel 1 goto :failed
echo.
echo Installation complete. Double-click start.bat to launch Wild Moto Intelligence.
if not defined WMI_NO_PAUSE pause
exit /b 0
:need_python
echo Python 3.11 or newer was not found. Install it from https://www.python.org/downloads/
echo and tick "Add python.exe to PATH" during setup, then run install.bat again.
if not defined WMI_NO_PAUSE pause
exit /b 1
:need_node
echo Node.js was not found. Install the LTS version from https://nodejs.org/ then run install.bat again.
if not defined WMI_NO_PAUSE pause
exit /b 1
:failed_popd
popd
:failed
echo.
echo Installation failed - see the messages above and docs\TROUBLESHOOTING.md.
if not defined WMI_NO_PAUSE pause
exit /b 1
