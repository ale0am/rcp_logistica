@echo off
title Servidor RCP LOGISTICA - Puerto 5000
cd /d "%~dp0"
set RCP_HOST=127.0.0.1
echo Iniciando RCP LOGISTICA en http://127.0.0.1:5000 ...
"%~dp0venv\Scripts\python.exe" app.py
pause
