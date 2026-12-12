@echo off
rem Builds dist\Grabbit.exe: one file with the app, yt-dlp, ffmpeg and the Playwright driver.
rem Run it from an activated Python environment (venv, or conda activate) with requirements.txt installed
rem and ffmpeg on PATH. With conda the env must be activated: PyInstaller needs its Library\bin on PATH
rem to find the Tcl/Tk DLLs. Re-run whenever sites stop working: it pulls the latest yt-dlp first.
cd /d "%~dp0"
if not defined PYTHON set PYTHON=python
for /f "delims=" %%i in ('where ffmpeg 2^>nul') do if not defined FFMPEG set "FFMPEG=%%i"
if not defined FFMPEG (echo ffmpeg not found on PATH & exit /b 1)
%PYTHON% -m pip install -q -U yt-dlp || exit /b 1
rem yt-dlp only accepts the yt-dlp-ejs version it pins (YouTube breaks otherwise): install exactly that one
%PYTHON% -c "import subprocess, sys; from importlib.metadata import requires; pin = next(r.split(';')[0] for r in requires('yt-dlp') if r.startswith('yt-dlp-ejs')); subprocess.check_call([sys.executable, '-m', 'pip', 'install', '-q', pin])" || exit /b 1
rem the release workflow sets GRABBIT_VERSION (shown in the title bar, used for the update check)
if exist grabbit_version.py del grabbit_version.py
if defined GRABBIT_VERSION echo VERSION = "%GRABBIT_VERSION%"> grabbit_version.py
%PYTHON% -m PyInstaller --noconfirm --onefile --windowed --name Grabbit ^
  --add-binary "%FFMPEG%;." --add-data "fonts;fonts" --collect-data playwright --collect-data customtkinter downloader.py || exit /b 1
%PYTHON% update_notices.py "%FFMPEG%" || exit /b 1
echo Built dist\Grabbit.exe
