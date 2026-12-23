@echo off
setlocal EnableDelayedExpansion
chcp 65001 >nul

cd /d "%~dp0"

if not defined VSTEP_HOST set "VSTEP_HOST=127.0.0.1"
if not defined VSTEP_PORT set "VSTEP_PORT=8000"

if not exist ".venv\Scripts\activate.bat" (
    echo Loi: Chua tim thay .venv\Scripts\activate.bat. Hay tao moi truong ao va cai requirements.txt truoc.
    pause
    exit /b 1
)

if /I "%VSTEP_GROUP_MODE%"=="true" goto check_pw
if "%VSTEP_GROUP_MODE%"=="1" goto check_pw
goto run_personal

:check_pw
if "%VSTEP_ADMIN_PASSWORD%"=="" (
    echo Loi: VSTEP_GROUP_MODE=true yeu cau VSTEP_ADMIN_PASSWORD dai toi thieu 8 ky tu.
    pause
    exit /b 1
)
set "PW_LEN=0"
set "PW_TMP=%VSTEP_ADMIN_PASSWORD%"
:len_loop
if defined PW_TMP (
    set "PW_TMP=!PW_TMP:~1!"
    set /a PW_LEN+=1
    goto len_loop
)
if !PW_LEN! LSS 8 (
    echo Loi: VSTEP_GROUP_MODE=true yeu cau VSTEP_ADMIN_PASSWORD dai toi thieu 8 ky tu.
    pause
    exit /b 1
)
echo Khoi dong Phong luyen thi VSTEP o CHE DO NHOM KIN (http://%VSTEP_HOST%:%VSTEP_PORT%, quan tri: /admin.html)
goto launch

:run_personal
echo Khoi dong Phong luyen thi VSTEP o CHE DO CA NHAN (http://%VSTEP_HOST%:%VSTEP_PORT%)

:launch
call ".venv\Scripts\activate.bat"
uvicorn backend.main:app --host "%VSTEP_HOST%" --port "%VSTEP_PORT%"
