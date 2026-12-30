@echo off
cd /d "%~dp0"
runtime\python.exe -X faulthandler app.py
pause
