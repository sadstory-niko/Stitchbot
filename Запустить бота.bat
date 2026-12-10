@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo Бот запускается. Не закрывайте это окно, пока бот должен работать.
".venv\Scripts\python.exe" main.py
pause
