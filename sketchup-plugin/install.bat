@echo off
setlocal enabledelayedexpansion
rem Install the SketchUp-side plugin into the user Plugins folder.
rem Picks the newest installed SketchUp version (2025 / 2026 / ...).
rem Restart SketchUp afterwards; Extensions > GH Sync should appear.

set "DEST="
for /f "delims=" %%D in ('dir /b /ad /o-n "%APPDATA%\SketchUp\SketchUp *" 2^>nul') do (
  if not defined DEST if exist "%APPDATA%\SketchUp\%%D\SketchUp\Plugins" (
    set "DEST=%APPDATA%\SketchUp\%%D\SketchUp\Plugins"
  )
)

if not defined DEST (
  echo ERROR: SketchUp Plugins folder not found.
  echo   Looked for: %APPDATA%\SketchUp\SketchUp *\SketchUp\Plugins
  echo   Start that SketchUp version once, then run this script again.
  pause
  exit /b 1
)

echo Installing SketchUp plugin to:
echo   %DEST%

copy /Y "%~dp0gh_sync_su.rb" "%DEST%\" >nul
copy /Y "%~dp0zz_gh_sync_autostart.rb" "%DEST%\" >nul

if not exist "%DEST%\gh_sync_su" mkdir "%DEST%\gh_sync_su"
copy /Y "%~dp0gh_sync_su\*.rb" "%DEST%\gh_sync_su\" >nul
if exist "%~dp0gh_sync_su\icons" (
  if not exist "%DEST%\gh_sync_su\icons" mkdir "%DEST%\gh_sync_su\icons"
  copy /Y "%~dp0gh_sync_su\icons\*.svg" "%DEST%\gh_sync_su\icons\" >nul
)

echo.
echo Installed to:
echo   %DEST%
echo.
echo Restart SketchUp, then check in the Ruby console:
echo   GHSyncSUAuto.status
echo   {server: true, push: true, watch: {watching: true}, auto_started: true}
echo.
pause
endlocal
