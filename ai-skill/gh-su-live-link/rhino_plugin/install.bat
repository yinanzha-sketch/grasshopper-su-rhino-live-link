@echo off
setlocal
rem Install GhSuLink.rhp into the per-user Rhino plug-ins folder.
rem Close Rhino first if an older GhSuLink is already loaded.

set "SRC=%~dp0artifacts\Release\net7.0-windows"
set "DEST=%APPDATA%\McNeel\Rhinoceros\8.0\Plug-ins"

if not exist "%SRC%\GhSuLink.rhp" (
  echo ERROR: GhSuLink.rhp not found. Build it first:
  echo    dotnet build GhSuLink.csproj -c Release
  exit /b 1
)

if not exist "%DEST%" mkdir "%DEST%"

copy /Y "%SRC%\GhSuLink.rhp" "%DEST%\" >nul
if errorlevel 1 (
  echo ERROR: copy failed. Close Rhino 8 completely, then run this again.
  exit /b 1
)
copy /Y "%SRC%\GhSuLink.deps.json" "%DEST%\" >nul 2>&1
copy /Y "%SRC%\GhSuLink.runtimeconfig.json" "%DEST%\" >nul 2>&1

powershell -NoProfile -Command "Unblock-File -Path '%DEST%\GhSuLink.rhp' -ErrorAction SilentlyContinue" >nul 2>&1

echo Installed to:
echo   %DEST%\GhSuLink.rhp
echo.
echo Now start Rhino 8. The link starts by itself; type SuLinkStatus to check.
endlocal
