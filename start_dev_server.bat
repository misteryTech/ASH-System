@echo off
setlocal
cd /d "%~dp0"

echo ============================================
echo   POS System - DEVELOPMENT server (not for daily use)
echo ============================================
echo.

REM Always run the venv's own python.exe by full path. venv\Scripts\activate.bat
REM hardcodes the folder the venv was created in, so it breaks when the project
REM is moved or copied to another drive/folder.
set "PY=%~dp0venv\Scripts\python.exe"

REM Recreate the venv if it is missing or its python no longer starts
REM (e.g. the Python it was built from was uninstalled).
"%PY%" -c "import sys" >nul 2>&1
if errorlevel 1 (
    echo Virtual environment missing or broken. Creating a new one...
    if exist venv rmdir /s /q venv
    py -3 -m venv venv >nul 2>&1 || python -m venv venv
    if not exist "%PY%" (
        echo Failed to create the virtual environment. Install Python from python.org
        echo and tick "Add python.exe to PATH" during setup, then run this again.
        pause
        exit /b 1
    )
)

echo.
echo Installing/updating dependencies from requirements.txt...
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 (
    echo Dependency installation failed.
    pause
    exit /b 1
)

echo.
echo Applying database migrations...
"%PY%" manage.py migrate
if errorlevel 1 (
    echo Migration failed. Check your MySQL connection and .env settings.
    pause
    exit /b 1
)

set PORT=8000

REM Allow any host header so other devices can reach the server by IP.
REM (Environment variables set here take priority over the .env file.)
set ALLOWED_HOSTS=*

REM Open the firewall port for the local network (needs Administrator; skipped if it fails).
netsh advfirewall firewall show rule name="POS System %PORT%" >nul 2>&1
if errorlevel 1 (
    netsh advfirewall firewall add rule name="POS System %PORT%" dir=in action=allow protocol=TCP localport=%PORT% profile=private,domain >nul 2>&1
    if errorlevel 1 (
        echo NOTE: Could not open firewall port %PORT%. Right-click this file and
        echo       "Run as administrator" once if other devices cannot connect.
        echo.
    )
)

echo.
echo Collecting static files check skipped (DEBUG mode serves static automatically).
echo.
echo ============================================
echo   Starting Django development server
echo   This computer : http://127.0.0.1:%PORT%/   (full system)
echo   Other devices on the same network see ONLY the Shop and queue display
echo   (add staff PCs to STAFF_DEVICE_IPS in .env to give them the full system):
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /c:"IPv4"') do (
    for /f "tokens=* delims= " %%b in ("%%a") do echo       http://%%b:%PORT%/
)
echo   Queue display for a TV: add  queue/  to the address above.
echo   Press CTRL+C to stop the server.
echo ============================================
echo.

"%PY%" manage.py runserver 0.0.0.0:%PORT%

endlocal
pause
