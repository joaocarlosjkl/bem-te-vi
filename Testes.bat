@echo off
chcp 65001 >nul
title Bem-te-vi - testes
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo Bem-te-vi: testes
echo.
echo   1 - Testes rapidos de seguranca (segundos): RAW intocado, JPG identico, tags, estrelas, busca
echo   2 - Acerto da identificacao com as sugestoes atuais do catalogo (segundos)
echo   3 - Acerto identificando de novo as fotos do gabarito (alguns minutos)
echo.
set /p OP="Escolha 1, 2 ou 3: "
if "%OP%"=="1" .venv\Scripts\python.exe testes\testes_rapidos.py
if "%OP%"=="2" .venv\Scripts\python.exe testes\teste_acerto.py
if "%OP%"=="3" .venv\Scripts\python.exe testes\teste_acerto.py --refazer
echo.
echo Os resultados ficam em testes\resultados (cada rodada e comparada com a anterior).
pause
