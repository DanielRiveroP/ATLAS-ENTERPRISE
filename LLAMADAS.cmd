@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
call VOZ-ATLAS.cmd phone
if errorlevel 1 exit /b 1
if not exist "data\voz-env\Scripts\python.exe" exit /b 1
set "VPY=data\voz-env\Scripts\python.exe"
set "ATLAS_PIPER_MODEL=%CD%\data\voices\es_ES-davefx-medium.onnx"
if not exist "%ATLAS_PIPER_MODEL%" exit /b 1
if not exist "data\vosk-model-small-es-0.42\am\final.mdl" goto prepare
"%VPY%" -c "import vosk, qrcode" >nul 2>nul
if not errorlevel 1 goto run
:prepare
choice /C SN /N /M "Solo en casa. Descargar Vosk ES y qrcode en data para las llamadas? [S/N] "
if errorlevel 2 exit /b 1
if not errorlevel 1 exit /b 1
"%VPY%" -m pip install vosk==0.3.45 qrcode
if errorlevel 1 goto fail
"%VPY%" -m atlas.prepare_phone
if errorlevel 1 goto fail
:run
"%VPY%" -m atlas.phone
if errorlevel 1 goto fail
exit /b 0
:fail
echo Revisa el error anterior y LLAMADAS.md
pause
exit /b 1
