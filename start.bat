@echo off
cd /d "%~dp0"
call .venv\Scripts\activate.bat
start "" http://localhost:8000
python chat_server.py
pause