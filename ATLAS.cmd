@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul
if errorlevel 1 (
  py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul
  if errorlevel 1 (
    echo ATLAS requiere Python 3.11 o posterior en este equipo.
    pause
    exit /b 1
  )
  py -3 -m atlas desk
) else (
  python -m atlas desk
)
if errorlevel 1 pause
endlocal
