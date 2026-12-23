@echo off
title FlowCaptchaPT - Launcher
echo ============================================================
echo   FlowCaptchaPT - Starting 10 instances + Cloudflare Tunnel
echo   Browser: Microsoft Edge
echo ============================================================
echo.

set BASE_DIR=e:\DockerContainer\Python\FlowCaptchaPT
set BACKEND_DIR=%BASE_DIR%\backend
set VENV=%BACKEND_DIR%\venv\Scripts\python.exe
set EDGE_PATH=C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe
set CHROME_PATH=C:\Program Files (x86)\Google\Chrome\Application\chrome.exe
:: Shared mint service: 2 logged-in Google Chrome + token pool for all instances.
:: Empty MINT_URL = each instance mints with its own browser (old behaviour).
:: Login once per profile (service stopped): %VENV% -m app.mint_service.login 1
set MINT_URL=http://127.0.0.1:8950
:: Measured 2026-09-25: headless tokens pass IMAGE generation but get UNUSUAL_ACTIVITY on VIDEO.
:: So: profile 1 headed (serves video + images), profile 2 headless (images only, lighter).
:: Both headed = safest; both headless = images only.
set MINT_PROFILES=mint-chrome-01:headed,mint-chrome-02:headless
set MINT_HEADLESS=false
:: Clear cache/site data of the mint browsers every N minutes (login kept). 0 = off.
:: Instances also trigger a clear on PUBLIC_ERROR_UNUSUAL_ACTIVITY_TOO_MUCH_TRAFFIC (min gap 60s).
set MINT_CLEAR_INTERVAL_MIN=10

:: Mint service :8950
start "Mint-Service :8950" cmd /k "cd /d %BACKEND_DIR% && set FM_PROFILES=%MINT_PROFILES%&& set FM_HEADLESS=%MINT_HEADLESS%&& set FM_CLEAR_INTERVAL_MIN=%MINT_CLEAR_INTERVAL_MIN%&& set FM_BROWSER_PATH=%CHROME_PATH%&& %VENV% -m uvicorn app.mint_service.main:app --host 127.0.0.1 --port 8950"
timeout /t 3 /nobreak >nul

:: Instance 01 - captcha.autosdvn.top
start "Captcha-01 :8899" cmd /k "cd /d %BACKEND_DIR% && set FC_PORT=8899&& set FC_LOG_FILE=logs\captcha-01.log&& set FC_DB_PATH=data/flowcaptcha.db&& set FC_CHROME_PROFILE_DIR=edge-profile-01&& set FC_BASE_CDP_PORT=19284&& set FC_CLEAR_DATA_INTERVAL=1&& set FC_MINT_SERVICE_URL=%MINT_URL%&& set FC_BROWSER_PATH=%EDGE_PATH%&& %VENV% -m uvicorn app.main:app --host 0.0.0.0 --port 8899"
timeout /t 2 /nobreak >nul

:: Instance 02 - captcha02.autosdvn.top
start "Captcha-02 :8900" cmd /k "cd /d %BACKEND_DIR% && set FC_PORT=8900&& set FC_LOG_FILE=logs\captcha-02.log&& set FC_DB_PATH=data/flowcaptcha_02.db&& set FC_CHROME_PROFILE_DIR=edge-profile-02&& set FC_BASE_CDP_PORT=19384&& set FC_CLEAR_DATA_INTERVAL=1&& set FC_MINT_SERVICE_URL=%MINT_URL%&& set FC_BROWSER_PATH=%EDGE_PATH%&& %VENV% -m uvicorn app.main:app --host 0.0.0.0 --port 8900"
timeout /t 2 /nobreak >nul

:: Instance 03 - captcha03.autosdvn.top
start "Captcha-03 :8901" cmd /k "cd /d %BACKEND_DIR% && set FC_PORT=8901&& set FC_LOG_FILE=logs\captcha-03.log&& set FC_DB_PATH=data/flowcaptcha_03.db&& set FC_CHROME_PROFILE_DIR=edge-profile-03&& set FC_BASE_CDP_PORT=19484&& set FC_CLEAR_DATA_INTERVAL=1&& set FC_MINT_SERVICE_URL=%MINT_URL%&& set FC_BROWSER_PATH=%EDGE_PATH%&& %VENV% -m uvicorn app.main:app --host 0.0.0.0 --port 8901"
timeout /t 2 /nobreak >nul

:: Instance 04 - captcha04.autosdvn.top
start "Captcha-04 :8902" cmd /k "cd /d %BACKEND_DIR% && set FC_PORT=8902&& set FC_LOG_FILE=logs\captcha-04.log&& set FC_DB_PATH=data/flowcaptcha_04.db&& set FC_CHROME_PROFILE_DIR=edge-profile-04&& set FC_BASE_CDP_PORT=19584&& set FC_CLEAR_DATA_INTERVAL=1&& set FC_MINT_SERVICE_URL=%MINT_URL%&& set FC_BROWSER_PATH=%EDGE_PATH%&& %VENV% -m uvicorn app.main:app --host 0.0.0.0 --port 8902"
timeout /t 2 /nobreak >nul

:: Instance 05 - captcha05.autosdvn.top
start "Captcha-05 :8903" cmd /k "cd /d %BACKEND_DIR% && set FC_PORT=8903&& set FC_LOG_FILE=logs\captcha-05.log&& set FC_DB_PATH=data/flowcaptcha_05.db&& set FC_CHROME_PROFILE_DIR=edge-profile-05&& set FC_BASE_CDP_PORT=19684&& set FC_CLEAR_DATA_INTERVAL=1&& set FC_MINT_SERVICE_URL=%MINT_URL%&& set FC_BROWSER_PATH=%EDGE_PATH%&& %VENV% -m uvicorn app.main:app --host 0.0.0.0 --port 8903"
timeout /t 2 /nobreak >nul

:: Instance 06 - captcha06.autosdvn.top
start "Captcha-06 :8904" cmd /k "cd /d %BACKEND_DIR% && set FC_PORT=8904&& set FC_LOG_FILE=logs\captcha-06.log&& set FC_DB_PATH=data/flowcaptcha_06.db&& set FC_CHROME_PROFILE_DIR=edge-profile-06&& set FC_BASE_CDP_PORT=19784&& set FC_CLEAR_DATA_INTERVAL=1&& set FC_MINT_SERVICE_URL=%MINT_URL%&& set FC_BROWSER_PATH=%EDGE_PATH%&& %VENV% -m uvicorn app.main:app --host 0.0.0.0 --port 8904"
timeout /t 2 /nobreak >nul

:: Instance 07 - captcha07.autosdvn.top
start "Captcha-07 :8905" cmd /k "cd /d %BACKEND_DIR% && set FC_PORT=8905&& set FC_LOG_FILE=logs\captcha-07.log&& set FC_DB_PATH=data/flowcaptcha_07.db&& set FC_CHROME_PROFILE_DIR=edge-profile-07&& set FC_BASE_CDP_PORT=19884&& set FC_CLEAR_DATA_INTERVAL=1&& set FC_MINT_SERVICE_URL=%MINT_URL%&& set FC_BROWSER_PATH=%EDGE_PATH%&& %VENV% -m uvicorn app.main:app --host 0.0.0.0 --port 8905"
timeout /t 2 /nobreak >nul

:: Instance 08 - captcha08.autosdvn.top
start "Captcha-08 :8906" cmd /k "cd /d %BACKEND_DIR% && set FC_PORT=8906&& set FC_LOG_FILE=logs\captcha-08.log&& set FC_DB_PATH=data/flowcaptcha_08.db&& set FC_CHROME_PROFILE_DIR=edge-profile-08&& set FC_BASE_CDP_PORT=19984&& set FC_CLEAR_DATA_INTERVAL=1&& set FC_MINT_SERVICE_URL=%MINT_URL%&& set FC_BROWSER_PATH=%EDGE_PATH%&& %VENV% -m uvicorn app.main:app --host 0.0.0.0 --port 8906"
timeout /t 2 /nobreak >nul

:: Instance 09 - captcha09.autosdvn.top
start "Captcha-09 :8907" cmd /k "cd /d %BACKEND_DIR% && set FC_PORT=8907&& set FC_LOG_FILE=logs\captcha-09.log&& set FC_DB_PATH=data/flowcaptcha_09.db&& set FC_CHROME_PROFILE_DIR=edge-profile-09&& set FC_BASE_CDP_PORT=20084&& set FC_CLEAR_DATA_INTERVAL=1&& set FC_MINT_SERVICE_URL=%MINT_URL%&& set FC_BROWSER_PATH=%EDGE_PATH%&& %VENV% -m uvicorn app.main:app --host 0.0.0.0 --port 8907"
timeout /t 2 /nobreak >nul

:: Instance 10 - captcha10.autosdvn.top
start "Captcha-10 :8908" cmd /k "cd /d %BACKEND_DIR% && set FC_PORT=8908&& set FC_LOG_FILE=logs\captcha-10.log&& set FC_DB_PATH=data/flowcaptcha_10.db&& set FC_CHROME_PROFILE_DIR=edge-profile-10&& set FC_BASE_CDP_PORT=20184&& set FC_CLEAR_DATA_INTERVAL=1&& set FC_MINT_SERVICE_URL=%MINT_URL%&& set FC_BROWSER_PATH=%EDGE_PATH%&& %VENV% -m uvicorn app.main:app --host 0.0.0.0 --port 8908"
timeout /t 3 /nobreak >nul

:: Cloudflare Tunnel
echo.
echo Starting Cloudflare Tunnel...
start "Cloudflared Tunnel" cmd /k "cloudflared tunnel --config %BASE_DIR%\cloudflared.yml run"

echo.
echo ============================================================
echo   All 10 instances + Cloudflare Tunnel started!
echo ============================================================
echo.
echo   Mint-Service :8950  127.0.0.1 only
echo   Captcha-01  :8899  captcha.autosdvn.top
echo   Captcha-02  :8900  captcha02.autosdvn.top
echo   Captcha-03  :8901  captcha03.autosdvn.top
echo   Captcha-04  :8902  captcha04.autosdvn.top
echo   Captcha-05  :8903  captcha05.autosdvn.top
echo   Captcha-06  :8904  captcha06.autosdvn.top
echo   Captcha-07  :8905  captcha07.autosdvn.top
echo   Captcha-08  :8906  captcha08.autosdvn.top
echo   Captcha-09  :8907  captcha09.autosdvn.top
echo   Captcha-10  :8908  captcha10.autosdvn.top
echo.
pause
