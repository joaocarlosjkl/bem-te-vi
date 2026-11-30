@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set HF_HUB_DISABLE_SYMLINKS_WARNING=1
set "PY=.venv\Scripts\python.exe"
if exist "python\python.exe" set "PY=python\python.exe"
echo Bem-te-vi - catalogo de fotos - identificar
echo.
set /p PASTA="Pasta das fotos (pode arrastar a pasta para esta janela): "
set PASTA=%PASTA:"=%
"%PY%" -W ignore identificar.py "%PASTA%"
echo.
pause
