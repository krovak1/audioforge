@echo off
rem AudioForge - sestaveni pro Windows: dist\AudioForge-X.Y.Z-portable.exe, -portable.zip a dist\AudioForge-X.Y.Z-setup.exe
rem Potreba: Python 3.12+ (python.org) a NSIS pro instalator (winget install NSIS.NSIS).
setlocal
chcp 65001 >nul
cd /d "%~dp0"
where python >nul 2>&1 || ( echo Chybi Python: winget install Python.Python.3.13 & exit /b 1 )
python -c "import sys;sys.exit(sys.version_info<(3,12))" || ( echo Je potreba Python 3.12 nebo novejsi. & exit /b 1 )
python -c "import PyQt6,PyInstaller,numpy,mutagen,yt_dlp,keyring,imageio_ffmpeg,winrt.windows.media.playback" >nul 2>&1 || python -m pip install PyQt6 pyinstaller numpy mutagen yt-dlp keyring imageio-ffmpeg winrt-Windows.Media winrt-Windows.Media.Playback winrt-Windows.Media.Control winrt-Windows.Foundation winrt-Windows.Foundation.Collections winrt-Windows.Storage winrt-Windows.Storage.Streams || exit /b 1
for /f %%v in ('python -c "import sys;sys.path.insert(0,'.');from audioforge_app.config import VERSION;print(VERSION)"') do set VER=%%v
if "%VER%"=="" ( echo Nelze precist verzi & exit /b 1 )
echo == AudioForge %VER%
if exist build rmdir /s /q build
if exist dist\AudioForge rmdir /s /q dist\AudioForge
python -m PyInstaller --noconfirm --clean --distpath dist --workpath build packaging\windows\audioforge-win.spec || exit /b 1
copy /y LICENSE dist\AudioForge\LICENSE.txt >nul
python -c "import shutil;shutil.make_archive(r'dist\AudioForge-%VER%-portable','zip','dist','AudioForge')" || exit /b 1
echo OK dist\AudioForge-%VER%-portable.exe
echo OK dist\AudioForge-%VER%-portable.zip
set NSIS=
for %%p in ("%ProgramFiles(x86)%\NSIS\makensis.exe" "%ProgramFiles%\NSIS\makensis.exe") do if exist %%p set NSIS=%%p
if not defined NSIS ( echo NSIS neni nainstalovany - instalator se nesestavil ^(winget install NSIS.NSIS^). & exit /b 0 )
%NSIS% /V2 /INPUTCHARSET UTF8 /DVER=%VER% "/DSRC=%CD%\dist\AudioForge" "/DOUT=%CD%\dist\AudioForge-%VER%-setup.exe" packaging\windows\audioforge.nsi || exit /b 1
echo OK dist\AudioForge-%VER%-setup.exe
endlocal
