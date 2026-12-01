@echo off
if not "%~1"=="inner" (
  cmd /k ""%~f0" inner"
  exit /b
)
chcp 65001 >nul
echo This opens a free public HTTPS address for your local site (needed for the Telegram Mini App).
echo.
where cloudflared >nul 2>nul
if errorlevel 1 goto install
echo Keep this window open. Find the line with https://....trycloudflare.com below,
echo copy it into the file .env as:  PUBLIC_URL=https://....trycloudflare.com
echo Then restart start.bat. (The address changes every time you start this tunnel.)
echo.
cloudflared tunnel --url http://localhost:8000
goto end
:install
echo cloudflared is not installed. Install it once with this command, then run this file again:
echo.
echo     winget install Cloudflare.cloudflared
echo.
echo (or download it from https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/ )
:end
echo.
echo This window stays open so you can read the text above.
