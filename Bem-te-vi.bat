@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
rem Instalado: usa o Python que veio com o instalador; em desenvolvimento: o .venv
set "PY=.venv\Scripts\python.exe"
if exist "python\python.exe" set "PY=python\python.exe"
if exist "python\python.exe" if not exist "instalado.ok" "%PY%" preparar.py
title Bem-te-vi - catalogo de fotos (deixe esta janela aberta)
"%PY%" confirmar.py
pause
