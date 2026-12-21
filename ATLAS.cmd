@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
where python >nul 2>nul
if errorlevel 1 (
  py -3 -m atlas desk
) else (
  python -m atlas desk
)
if errorlevel 1 pause
endlocal
