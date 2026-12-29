@echo off
setlocal
cd /d "%~dp0"
if "%~1"=="" (
  echo Usage: lumono_open.cmd ^<file.lum^>
  pause
  exit /b 1
)
call "%~dp0lumono.cmd" %*
set "RC=%ERRORLEVEL%"
echo.
pause
exit /b %RC%
