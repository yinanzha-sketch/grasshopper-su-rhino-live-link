@echo off
setlocal
rem Install GhSuLink.rhp into the Rhino 8 user plug-ins folder and register it.
rem Close Rhino first, then run this script.

set "DEST=%APPDATA%\McNeel\Rhinoceros\8.0\Plug-ins"

rem Prefer the prebuilt copy; fall back to the last build output.
set "SRC=%~dp0dist"
if not exist "%SRC%\GhSuLink.rhp" set "SRC=%~dp0artifacts\Release\net7.0-windows"

if not exist "%SRC%\GhSuLink.rhp" (
  echo ERROR: GhSuLink.rhp not found.
  echo Build it first: dotnet build GhSuLink.csproj -c Release
  pause
  exit /b 1
)

if not exist "%DEST%" mkdir "%DEST%"

copy /Y "%SRC%\GhSuLink.rhp" "%DEST%\" >nul
if errorlevel 1 (
  echo ERROR: copy failed. Close Rhino 8 completely and try again.
  pause
  exit /b 1
)
copy /Y "%SRC%\GhSuLink.deps.json" "%DEST%\" >nul 2>&1
copy /Y "%SRC%\GhSuLink.runtimeconfig.json" "%DEST%\" >nul 2>&1

powershell -NoProfile -Command "Unblock-File -Path '%DEST%\GhSuLink.rhp' -ErrorAction SilentlyContinue" >nul 2>&1

rem Rhino 8 does not auto-load an .rhp just because it sits in the Plug-ins
rem folder: the user registry needs Name + FileName (GUID from Plugin.cs).
set "PLUGIN_KEY=HKCU:\Software\McNeel\Rhinoceros\8.0\Plug-ins\9C4E1A2B-7D3F-4B58-8E61-A2C5F0D93B47"
powershell -NoProfile -Command "New-Item -Path '%PLUGIN_KEY%' -Force | Out-Null; Set-ItemProperty -Path '%PLUGIN_KEY%' -Name 'Name' -Value 'GhSuLink'; Set-ItemProperty -Path '%PLUGIN_KEY%' -Name 'FileName' -Value '%DEST%\GhSuLink.rhp'"
if errorlevel 1 (
  echo.
  echo WARN: could not write the registry entry; Rhino may not load the plugin.
  echo       Run PluginManager in Rhino and Install this file manually:
  echo       %DEST%\GhSuLink.rhp
)

echo.
echo Installed to:
echo   %DEST%\GhSuLink.rhp
echo.
echo Start Rhino 8 and run the command SuLinkStatus to check.
echo.
pause
endlocal
