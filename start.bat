@echo off
rem Запуск двойным щелчком. В первый раз ставит библиотеки, дальше интернет не нужен.
chcp 65001 >nul
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"

if not exist "%PY%" py -3 -m venv .venv 2>nul || python -m venv .venv
if not exist "%PY%" (
    echo Не нашёлся Python. Установите версию 3.11 или новее: https://www.python.org/downloads/
    pause
    exit /b 1
)
if not exist ".venv\ready" (
    echo Первый запуск: ставлю библиотеки, это займёт пару минут.
    "%PY%" -m pip install --disable-pip-version-check -r requirements.txt && echo ok>".venv\ready"
)
"%PY%" -m streamlit run app.py
if errorlevel 1 pause
