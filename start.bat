@echo off
rem Double-click to start the advisor. Keep this window open while you use the site.
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1

if not exist ".venv\Scripts\activate.bat" (
    echo [X] No .venv folder here. Create it once with:
    echo     python -m venv .venv
    echo     .venv\Scripts\python -m pip install -r requirements.txt
    goto end
)
call .venv\Scripts\activate.bat

rem Rebuild the website so the newest code is used (needs npm; skipped if it is missing).
where npm >nul 2>nul
if errorlevel 1 (
    echo [!] npm not found: using the website that was built before.
) else (
    if not exist "frontend\node_modules" (
        echo Installing the website packages, first time only ...
        call npm --prefix frontend install
    )
    echo Building the website ...
    call npm --prefix frontend run build >nul
    if errorlevel 1 echo [!] Website build failed: using the one built before.
)
if not exist "frontend\dist\index.html" (
    echo [X] The website is not built. Run: cd frontend, npm install, npm run build
    goto end
)

rem The server opens the browser itself once it is ready (OPEN_BROWSER=1).
set OPEN_BROWSER=1
python chat_server.py
if errorlevel 1 (
    echo.
    echo [X] The server stopped with an error. Take a screenshot of this window and send it.
)

:end
pause
