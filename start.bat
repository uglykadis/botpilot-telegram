@echo off
if not "%~1"=="inner" (
  cmd /k ""%~f0" inner"
  exit /b
)
chcp 65001 >nul
cd /d "%~dp0"
echo Folder: %CD%
echo.

py -3.15 --version
if errorlevel 1 goto nopy

if not exist .venv\Scripts\python.exe goto mkvenv
.venv\Scripts\python.exe -c "import sys; sys.exit(0 if sys.version_info[:2]==(3,15) else 1)"
if errorlevel 1 goto rebuild
goto havevenv

:rebuild
echo Old environment uses another Python. Rebuilding...
rmdir /s /q .venv

:mkvenv
echo Creating environment with Python 3.15...
py -3.15 -m venv .venv
if errorlevel 1 goto fail

:havevenv
call .venv\Scripts\activate.bat
if exist .venv\installed3.flag goto haveinst
echo Installing packages, please wait 1-3 minutes...
set AIOHTTP_NO_EXTENSIONS=1
set MULTIDICT_NO_EXTENSIONS=1
set YARL_NO_EXTENSIONS=1
set FROZENLIST_NO_EXTENSIONS=1
set PROPCACHE_NO_EXTENSIONS=1
python -m pip install --upgrade pip
pip install -r requirements-local.txt
if errorlevel 1 goto fail
echo ok> .venv\installed3.flag

:haveinst
if not exist .env type nul > .env
findstr /b "SECRET_KEY=" .env >nul 2>nul
if errorlevel 1 python -c "import secrets; print('SECRET_KEY=' + secrets.token_urlsafe(48))" >> .env

echo.
echo ==============================================================
echo  BotPilot is starting.  Site:  http://localhost:8000
echo  Bots run inside this window. Keep it open. Ctrl+C to stop.
echo ==============================================================
start /b cmd /c "ping -n 6 127.0.0.1 >nul & start http://localhost:8000"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
echo.
echo The server stopped. Read the message above.
goto end

:nopy
echo.
echo Python 3.15 not found.
echo Install Python 3.15.2 from https://www.python.org/downloads/release/python-3152/
echo Tick "Add python.exe to PATH" and "py launcher", then run this file again.
goto end

:fail
echo.
echo FAILED. Send a screenshot of this window.

:end
echo.
echo This window stays open so you can read the text above.
