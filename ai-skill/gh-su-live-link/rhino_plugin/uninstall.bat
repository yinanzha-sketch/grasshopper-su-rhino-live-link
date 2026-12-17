@echo off
setlocal
set "HERE=%~dp0artifacts\Release\net7.0-windows\GhSuLink.rhp"
if not exist "%HERE%" set "HERE="
for %%F in ("%APPDATA%\McNeel\Rhinoceros\8.0\Plug-ins\GhSuLink.rhp") do set "DEST=%%~fF"
if exist "%DEST%" del /Q "%DEST%"
for %%F in ("%APPDATA%\McNeel\Rhinoceros\8.0\Plug-ins\GhSuLink.deps.json") do if exist "%%~fF" del /Q "%%~fF"
for %%F in ("%APPDATA%\McNeel\Rhinoceros\8.0\Plug-ins\GhSuLink.runtimeconfig.json") do if exist "%%~fF" del /Q "%%~fF"
echo Removed GhSuLink from the Rhino plug-ins folder.
echo Unpacked scripts stay in %APPDATA%\McNeel\Rhinoceros\8.0\GhSuLink (delete by hand if you want).
endlocal
