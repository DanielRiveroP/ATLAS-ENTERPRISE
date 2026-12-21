@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "ATLAS_CINEMA=1"
set "VENV=data\voz-env"
set "VPY=%VENV%\Scripts\python.exe"
set "ATLAS_PIPER_MODEL=%CD%\data\voices\es_ES-davefx-medium.onnx"
if not exist "%VPY%" goto setup
if not exist "%ATLAS_PIPER_MODEL%" goto setup
if not exist "%ATLAS_PIPER_MODEL%.json" goto setup
"%VPY%" -c "from piper_tts import PiperVoice" >nul 2>nul
if not errorlevel 1 goto start
:setup
echo Solo para tu PC personal. Prepara Piper 1.9.2 y la voz de Espana DaveFX
echo desde PyPI y Hugging Face dentro de data. Requiere Internet la primera vez.
choice /C SN /N /M "Descargar e instalar en un entorno local de este proyecto? [S/N] "
if errorlevel 2 exit /b 1
if not errorlevel 1 exit /b 1
if exist "%VPY%" goto packages
python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul
if errorlevel 1 (
  py -3 -m venv "%VENV%"
) else (
  python -m venv "%VENV%"
)
if errorlevel 1 goto fail
:packages
"%VPY%" -m pip install --only-binary=:all: piper-tts==1.9.2
if errorlevel 1 goto fail
"%VPY%" -m piper_tts.download_voices --download-dir data\voices es_ES-davefx-medium
if errorlevel 1 goto fail
:start
if /I "%~1"=="phone" exit /b 0
"%VPY%" -m atlas desk
if errorlevel 1 goto fail
exit /b 0
:fail
echo Comprueba Python 3.11 o superior de 64 bits, la conexion y el mensaje anterior.
echo ATLAS.cmd sigue disponible con la voz del sistema.
pause
exit /b 1
