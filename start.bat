@echo off
chcp 65001 >nul
title Home Server
cd /d "%~dp0"
rem  start.bat = start.  Extras:  start.bat stop | start.bat reset | start.bat update
set A=%~1
set ISO=1
where docker >nul 2>nul
if errorlevel 1 set ISO=0
if %ISO%==1 ( docker info >nul 2>nul
  if errorlevel 1 set ISO=0 )
if %ISO%==0 goto plain
if not exist data mkdir data
if not exist private mkdir private
if /i "%A%"=="stop" goto d_stop
if /i "%A%"=="reset" goto d_reset
if /i "%A%"=="update" goto d_update
echo Starting isolated server (Docker)...
set YTDLP_STAMP=%date: =_%
docker compose up -d --build
if errorlevel 1 ( echo Build failed. & pause & exit /b )
timeout /t 4 >nul
echo.
echo ---- admin password appears here on the very first run ----
docker compose logs --tail 20
echo.
echo Open: http://localhost:8083
start "" http://localhost:8083
pause
exit /b
:d_stop
docker compose down
pause
exit /b
:d_reset
docker compose run --rm app python app.py --reset-admin
pause
exit /b
:d_update
docker compose build --no-cache --pull
docker compose up -d
pause
exit /b
:plain
echo.
echo  [!] Docker is not running, so the server is starting WITHOUT isolation.
echo  [!] For isolation: install/open Docker Desktop and run start.bat again.
echo.
where python >nul 2>nul
if errorlevel 1 goto nopython
if /i "%A%"=="reset" ( python app.py --reset-admin & pause & exit /b )
if /i "%A%"=="update" ( python -m pip install -U "yt-dlp[default,curl-cffi]" & pause & exit /b )
if /i "%A%"=="stop" ( echo Close the server window to stop it. & pause & exit /b )
python -c "import flask, waitress, yt_dlp, curl_cffi" >nul 2>nul
if not errorlevel 1 goto deps_ok
echo Installing the needed packages, one time only...
python -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto deps_fail
:deps_ok
rem Keep the download engine fresh at every start, sites change often. Quiet, and it never blocks if you are offline.
python -m pip install -q -U --disable-pip-version-check --retries 1 --timeout 8 "yt-dlp[default,curl-cffi]" >nul 2>nul
:run
python app.py
if errorlevel 3 goto end
if errorlevel 1 ( echo Crashed, restarting in 3 seconds... & timeout /t 3 >nul & goto run )
:end
pause
exit /b
:deps_fail
echo.
echo Could not install the needed packages. Check the internet connection and run start.bat again.
pause
exit /b
:nopython
echo Python is not installed.
where winget >nul 2>nul
if errorlevel 1 goto nopython_manual
echo Installing Python with winget, please wait...
winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
echo.
echo Done. Close this window and run start.bat again.
pause
exit /b
:nopython_manual
echo Install Python 3.12 from python.org and tick "Add python.exe to PATH", then run start.bat again.
pause
exit /b
