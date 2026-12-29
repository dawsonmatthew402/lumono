@echo off
chcp 65001 >nul
rem usage: lumono.cmd program.lum [args...]
rem chain: native lumono_self.exe if present, else python bootstrap chain
set "ROOT=%~dp0"
if exist "%ROOT%lumono_self.exe" (
  "%ROOT%lumono_self.exe" %*
  exit /b %errorlevel%
)
where python >nul 2>nul
if errorlevel 1 (
  echo [lumono] error: neither lumono_self.exe nor python found
  exit /b 1
)
set "PYTHONIOENCODING=utf-8"
python "%ROOT%lumono_interp.py" "%ROOT%lumono_self.lum" %*
