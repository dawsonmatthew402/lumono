@echo off
setlocal
set "ROOT=%~dp0"
set "LAUNCHER=%ROOT%lumono_open.cmd"
if not exist "%LAUNCHER%" (
  echo [lumono] error: lumono_open.cmd not found
  exit /b 1
)
reg add "HKCU\Software\Classes\.lum" /ve /t REG_SZ /d "LumonoSource" /f >nul
if errorlevel 1 goto fail
reg add "HKCU\Software\Classes\LumonoSource" /ve /t REG_SZ /d "Lumono source file" /f >nul
if errorlevel 1 goto fail
reg add "HKCU\Software\Classes\LumonoSource\shell\open\command" /ve /t REG_SZ /d "\"%LAUNCHER%\" \"%%1\"" /f >nul
if errorlevel 1 goto fail
if exist "%SystemRoot%\System32\ie4uinit.exe" "%SystemRoot%\System32\ie4uinit.exe" -show >nul 2>nul
echo [lumono] Registered .lum -^> LumonoSource
echo [lumono] Double-click runs: "%LAUNCHER%"
exit /b 0
:fail
echo [lumono] Registration failed; you can still use lumono_open.cmd manually.
exit /b 1
