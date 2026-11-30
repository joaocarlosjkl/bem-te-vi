@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
title Bem-te-vi - catalogo de fotos (deixe esta janela aberta)
".venv\Scripts\python.exe" confirmar.py
pause
