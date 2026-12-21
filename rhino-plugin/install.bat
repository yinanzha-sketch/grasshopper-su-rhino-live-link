@echo off
chcp 65001 >nul
setlocal
rem Install GhSuLink into Rhino 8: copy the plugin + toolbar RUI, then register
rem the plugin under HKCU so Rhino loads it on startup. Close Rhino first.

set "PLUGINS=%APPDATA%\McNeel\Rhinoceros\8.0\Plug-ins"
set "PLUGIN_GUID=9c4e1a2b-7d3f-4b58-8e61-a2c5f0d93b47"
set "SRC=%~dp0dist"
if not exist "%SRC%\GhSuLink.rhp" set "SRC=%~dp0artifacts\Release\net8.0-windows"

if not exist "%SRC%\GhSuLink.rhp" (
  echo ERROR: GhSuLink.rhp not found.
  echo Build first: dotnet build GhSuLink.csproj -c Release
  pause
  exit /b 1
)
if not exist "%SRC%\GhSuLink.rui" (
  echo ERROR: GhSuLink.rui not found next to GhSuLink.rhp.
  echo Regenerate it: dotnet run --project tools\IconGen
  pause
  exit /b 1
)

if not exist "%PLUGINS%" mkdir "%PLUGINS%"

copy /Y "%SRC%\GhSuLink.rhp" "%PLUGINS%\" >nul || goto copyfail
copy /Y "%SRC%\GhSuLink.deps.json" "%PLUGINS%\" >nul 2>&1
copy /Y "%SRC%\GhSuLink.runtimeconfig.json" "%PLUGINS%\" >nul 2>&1
copy /Y "%SRC%\GhSuLink.rui" "%PLUGINS%\" >nul || goto copyfail

powershell -NoProfile -Command "Unblock-File -Path '%PLUGINS%\GhSuLink.rhp','%PLUGINS%\GhSuLink.rui' -ErrorAction SilentlyContinue" >nul 2>&1

rem Rhino only loads a .rhp that is registered under Plug-Ins\<assembly guid>.
rem The GUID comes from Plugin.cs; RuiFile points at the toolbar file.
set "REGKEY=HKCU\Software\McNeel\Rhinoceros\8.0\Plug-Ins\%PLUGIN_GUID%"
reg add "%REGKEY%" /v Name /t REG_SZ /d "GhSuLink" /f >nul
reg add "%REGKEY%" /v EnglishName /t REG_SZ /d "GhSuLink" /f >nul
reg add "%REGKEY%" /v Description /t REG_SZ /d "Grasshopper / SketchUp live link for Rhino 8" /f >nul
reg add "%REGKEY%" /v Type /t REG_DWORD /d 16 /f >nul
reg add "%REGKEY%" /v LoadMode /t REG_DWORD /d 1 /f >nul
reg add "%REGKEY%" /v IsDotNETPlugIn /t REG_DWORD /d 1 /f >nul
reg add "%REGKEY%" /v AddToHelpMenu /t REG_DWORD /d 0 /f >nul
reg add "%REGKEY%" /v DirectoryInstall /t REG_DWORD /d 0 /f >nul
reg add "%REGKEY%" /v FileName /t REG_SZ /d "%PLUGINS%\GhSuLink.rhp" /f >nul
reg add "%REGKEY%" /v RuiFile /t REG_SZ /d "%PLUGINS%\GhSuLink.rui" /f >nul
reg add "%REGKEY%" /v RegPath /t REG_SZ /d "\Software\McNeel\Rhinoceros\8.0\Plug-ins\%PLUGIN_GUID%" /f >nul
if errorlevel 1 goto regfail

echo.
echo Installed GhSuLink to %PLUGINS%
echo   - GhSuLink.rhp / GhSuLink.rui / deps / runtimeconfig
echo   - registered HKCU ...\8.0\Plug-Ins\%PLUGIN_GUID%
echo.
echo Start Rhino 8: the "GhSuLink" toolbar appears, and command SuLinkStatus works.
echo.
pause
exit /b 0

:copyfail
echo.
echo ERROR: could not write into %PLUGINS%
echo Close Rhino 8 completely, then run install.bat again.
echo.
pause
exit /b 1

:regfail
echo.
echo ERROR: could not write the Rhino plug-in registration under HKCU.
echo Run PluginManager in Rhino and install this file manually:
echo   %PLUGINS%\GhSuLink.rhp
echo.
pause
exit /b 1
