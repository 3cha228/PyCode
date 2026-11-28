@echo off
chcp 65001 >nul
cd /d "%~dp0"

where python >nul 2>nul
if %errorlevel%==0 goto runpython

where py >nul 2>nul
if %errorlevel%==0 goto runpy

echo Python not found. Install Python 3.10+ from https://www.python.org/downloads/
echo Important: check "Add Python to PATH" during installation.
pause
exit /b 1

:runpython
python editor.py
goto end

:runpy
py -3 editor.py

:end
if errorlevel 1 pause
