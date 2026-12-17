@echo off
setlocal
rem 把 SketchUp 侧插件拷进用户 Plugins 目录。
rem 装完重启 SketchUp，菜单 Extensions > GH Sync 应出现。

set "DEST=%APPDATA%\SketchUp\SketchUp 2026\SketchUp\Plugins"

if not exist "%DEST%" (
  echo ERROR: 找不到 SketchUp 插件目录:
  echo   %DEST%
  echo 如果装在别的版本下，改本文件里的 DEST。
  pause
  exit /b 1
)

copy /Y "%~dp0gh_sync_su.rb" "%DEST%\" >nul
copy /Y "%~dp0zz_gh_sync_autostart.rb" "%DEST%\" >nul

if not exist "%DEST%\gh_sync_su" mkdir "%DEST%\gh_sync_su"
copy /Y "%~dp0gh_sync_su\*.rb" "%DEST%\gh_sync_su\" >nul

echo.
echo 已安装到:
echo   %DEST%
echo.
echo 重启 SketchUp 后，Ruby 控制台执行 GHSyncSUAuto.status 验证:
echo   {server: true, push: true, watch: {watching: true}, auto_started: true}
echo.
pause
endlocal
