@echo off
setlocal
set "HERE=%~dp0artifacts\Release\net7.0-windows\GhSuLink.rhp"
if not exist "%HERE%" set "HERE="
for %%F in ("%APPDATA%\McNeel\Rhinoceros\8.0\Plug-ins\GhSuLink.rhp") do set "DEST=%%~fF"
if exist "%DEST%" del /Q "%DEST%"
for %%F in ("%APPDATA%\McNeel\Rhinoceros\8.0\Plug-ins\GhSuLink.deps.json") do if exist "%%~fF" del /Q "%%~fF"
if exist "%APPDATA%\McNeel\Rhinoceros\8.0\Plug-ins\GhSuLink.runtimeconfig.json" del /Q "%APPDATA%\McNeel\Rhinoceros\8.0\Plug-ins\GhSuLink.runtimeconfig.json"
powershell -NoProfile -Command "Remove-Item -Path 'HKCU:\Software\McNeel\Rhinoceros\8.0\Plug-ins\9C4E1A2B-7D3F-4B58-8E61-A2C5F0D93B47' -Recurse -Force -ErrorAction SilentlyContinue" >nul 2>&1
echo Removed GhSuLink from the Rhino plug-ins folder and its registry entry.
echo Unpacked scripts stay in %APPDATA%\McNeel\Rhinoceros\8.0\GhSuLink (delete by hand if you want).
endlocal
