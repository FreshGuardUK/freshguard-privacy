# Installing on Windows

Tested target: Windows 10/11 on a modest PC (the app needs no GPU and typically
uses well under 300 MB of RAM).

> **Status:** the scripts below were written for Windows but could not be run on
> Windows during development (the development environment was Linux). The same
> steps were verified end to end on Linux from a clean copy using `install.sh`.
> If anything fails, see [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

## 1. Prerequisites

| Software | Version | Notes |
|---|---|---|
| Python | 3.11, 3.12 or 3.13 | <https://www.python.org/downloads/> — on the first installer screen tick **Add python.exe to PATH**. |
| Node.js | 20 LTS or newer | <https://nodejs.org/> — only used to build the dashboard during installation. |

Check in a new Command Prompt:

```
python --version
node --version
```

## 2. Get the files

Copy (or `git clone`) the `wild-moto-intelligence` folder somewhere you have write
access, e.g. `C:\WildMoto\wild-moto-intelligence`. Avoid OneDrive-synced folders
for the `data` directory (SQLite files and sync clients do not mix well).

## 3. Install

Double-click **`install.bat`**. It will:

1. create a private Python environment in `backend\.venv`;
2. install the pinned Python packages from `backend\requirements.txt`;
3. build the dashboard (`frontend\dist`);
4. create the database in `data\wmi.db` and add the verified Honda, Yamaha and Triumph sources.

Running it again is safe (it updates packages and rebuilds).

## 4. Start

Double-click **`start.bat`**. A console window opens (keep it open) and your
browser opens <http://127.0.0.1:8765/>. Close the window or press Ctrl+C to stop.

Scheduled scans run only while the app is running. To start it automatically
(minimised, no browser) when you log in, run `scripts\register-startup-task.bat`
once. Remove it with `schtasks /Delete /TN "Wild Moto Intelligence" /F`.

## 5. Optional configuration

Copy `.env.example` to `.env` in the same folder and edit it, for example to move
the data folder (`WMI_DATA_DIR=D:\WildMotoData`) or change the port. Restart the
app afterwards.

## 6. Updating

Replace the program files (keep your `data` folder and `.env`), then run
`install.bat` again. Database migrations run automatically on start-up. Take a
backup first (Settings → Back up now).

## 7. Running the tests (optional)

```
cd backend
.venv\Scripts\python -m pip install pytest respx
.venv\Scripts\python -m pytest
.venv\Scripts\python -m pytest -m live
cd ..\frontend
npx playwright install chromium
npm run build
npm run e2e
```
