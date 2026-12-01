@echo off
if not "%~1"=="inner" (
  cmd /k ""%~f0" inner"
  exit /b
)
chcp 65001 >nul
cd /d "%~dp0"

set ADMIN_EMAIL=
set ADMIN_PASSWORD=
set COMPANY_NAME=
set BOT_TOKEN=
set OWNER_CHAT_ID=

if not exist local.settings.bat goto askdata
call local.settings.bat
echo Saved data found:  email = %ADMIN_EMAIL%   company = %COMPANY_NAME%
set USESAVED=
set /p "USESAVED=Use saved data? Press Enter = yes, type n = enter new data: "
if /i "%USESAVED%"=="n" goto askdata
goto dataready

:askdata
echo.
echo ---- Enter your data (it is saved in local.settings.bat on this PC only) ----
set /p "ADMIN_EMAIL=Cabinet email: "
set /p "ADMIN_PASSWORD=Cabinet password (8+ characters): "
set /p "COMPANY_NAME=Company name: "
set /p "BOT_TOKEN=Bot token from BotFather: "
set /p "OWNER_CHAT_ID=Your Telegram id (send /myid to the bot, or press Enter to skip): "
> local.settings.bat echo set "ADMIN_EMAIL=%ADMIN_EMAIL%"
>> local.settings.bat echo set "ADMIN_PASSWORD=%ADMIN_PASSWORD%"
>> local.settings.bat echo set "COMPANY_NAME=%COMPANY_NAME%"
>> local.settings.bat echo set "BOT_TOKEN=%BOT_TOKEN%"
>> local.settings.bat echo set "OWNER_CHAT_ID=%OWNER_CHAT_ID%"

:dataready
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
