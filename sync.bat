@echo off
rem Double-click: sync every new take from the folders in config.ini.
rem Drag and drop: drop phone videos and OBS recordings onto this file.
setlocal
chcp 65001 >nul
set "ROOT=%~dp0"
set "PY=%ROOT%.venv\Scripts\python.exe"
set "PYTHONIOENCODING=utf-8"
set "PYTHONPATH=%ROOT%"

if not exist "%PY%" (
    echo First run: setting up Python environment...
    where py >nul 2>nul && (py -3 -m venv "%ROOT%.venv") || (python -m venv "%ROOT%.venv")
    if not exist "%PY%" (
        echo.
        echo Python 3.10+ is needed. Get it from https://www.python.org/downloads/
        echo and tick "Add python.exe to PATH" during installation.
        goto :end
    )
    "%PY%" -m pip install --quiet --disable-pip-version-check -r "%ROOT%requirements.txt"
    if errorlevel 1 (
        echo Could not install dependencies.
        goto :end
    )
    echo.
)

"%PY%" -m obs_phone_sync %*

:end
echo.
pause
