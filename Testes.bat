@echo off
chcp 65001 >nul
title Bem-te-vi - testes
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set "PY=.venv\Scripts\python.exe"
if exist "python\python.exe" set "PY=python\python.exe"
echo Bem-te-vi: testes
echo.
echo   1 - Testes rapidos de seguranca (segundos): RAW intocado, JPG identico, tags, estrelas, busca
echo   2 - Acerto da identificacao com as sugestoes atuais do catalogo (segundos)
echo   3 - Acerto identificando de novo as fotos do gabarito (alguns minutos)
echo.
set /p OP="Escolha 1, 2 ou 3: "
if "%OP%"=="1" "%PY%" testes\testes_rapidos.py
if "%OP%"=="2" "%PY%" testes\teste_acerto.py
if "%OP%"=="3" "%PY%" testes\teste_acerto.py --refazer
echo.
echo Os resultados ficam em testes\resultados (cada rodada e comparada com a anterior).
pause
