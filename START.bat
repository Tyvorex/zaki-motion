@echo off
chcp 65001 >nul
title ZAKI Motion
cd /d %~dp0

REM Try ComfyUI's embedded python first (no install needed), then system python
if exist "%~dp0python_embeded\python.exe" (
    "%~dp0python_embeded\python.exe" server.py
    goto :eof
)
if exist "%~dp0..\python_embeded\python.exe" (
    "%~dp0..\python_embeded\python.exe" server.py
    goto :eof
)
where python >nul 2>nul
if %errorlevel%==0 (
    python server.py
    goto :eof
)
where py >nul 2>nul
if %errorlevel%==0 (
    py -3 server.py
    goto :eof
)
echo.
echo لم أنجد بايثون. حط هاد المجلد جمب مجلد ComfyUI، أو نزّل بايثون من python.org
echo.
pause
