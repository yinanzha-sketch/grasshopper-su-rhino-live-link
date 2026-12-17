@echo off
setlocal
rem 把 GhSuLink.rhp 装进 Rhino 的用户插件目录。
rem 先关掉 Rhino，再双击本文件。

set "DEST=%APPDATA%\McNeel\Rhinoceros\8.0\Plug-ins"

rem 优先用现成成品；没有就用刚编译出来的
set "SRC=%~dp0dist"
if not exist "%SRC%\GhSuLink.rhp" set "SRC=%~dp0artifacts\Release\net7.0-windows"

if not exist "%SRC%\GhSuLink.rhp" (
  echo ERROR: 找不到 GhSuLink.rhp
  echo 先在本目录执行: dotnet build GhSuLink.csproj -c Release
  pause
  exit /b 1
)

if not exist "%DEST%" mkdir "%DEST%"

copy /Y "%SRC%\GhSuLink.rhp" "%DEST%\" >nul
if errorlevel 1 (
  echo ERROR: 复制失败，请彻底关闭 Rhino 8 后重试。
  pause
  exit /b 1
)
copy /Y "%SRC%\GhSuLink.deps.json" "%DEST%\" >nul 2>&1
copy /Y "%SRC%\GhSuLink.runtimeconfig.json" "%DEST%\" >nul 2>&1

powershell -NoProfile -Command "Unblock-File -Path '%DEST%\GhSuLink.rhp' -ErrorAction SilentlyContinue" >nul 2>&1

echo.
echo 已安装到:
echo   %DEST%\GhSuLink.rhp
echo.
echo 启动 Rhino 8 后，命令行输入 SuLinkStatus 检查。
echo.
pause
endlocal
