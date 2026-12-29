@echo off
setlocal
reg delete "HKCU\Software\Classes\.lum" /f >nul 2>nul
reg delete "HKCU\Software\Classes\LumonoSource" /f >nul 2>nul
if exist "%SystemRoot%\System32\ie4uinit.exe" "%SystemRoot%\System32\ie4uinit.exe" -show >nul 2>nul
echo [lumono] Removed per-user .lum association.
exit /b 0
