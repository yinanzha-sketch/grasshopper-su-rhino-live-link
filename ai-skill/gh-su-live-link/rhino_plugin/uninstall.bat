@echo off
chcp 65001 >nul
setlocal
rem Remove GhSuLink from Rhino: files, toolbar RUI, and the HKCU registration.
rem Close Rhino first, then run this script.

set "PLUGINS=%APPDATA%\McNeel\Rhinoceros\8.0\Plug-ins"
set "PLUGIN_GUID=9c4e1a2b-7d3f-4b58-8e61-a2c5f0d93b47"

for %%F in ("GhSuLink.rhp" "GhSuLink.deps.json" "GhSuLink.runtimeconfig.json" "GhSuLink.rui") do (
  if exist "%PLUGINS%\%%~F" del /Q "%PLUGINS%\%%~F"
)
reg delete "HKCU\Software\McNeel\Rhinoceros\8.0\Plug-Ins\%PLUGIN_GUID%" /f >nul 2>&1

echo Removed GhSuLink from the Rhino plug-ins folder and HKCU registration.
echo Unpacked scripts stay in %APPDATA%\McNeel\Rhinoceros\8.0\GhSuLink (delete by hand if you want).
endlocal
