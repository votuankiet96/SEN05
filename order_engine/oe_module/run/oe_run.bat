@echo off
rem OE (oe_module) - khoi dong mot nhanh nen tang cung voi core_engine dung chung.
rem   oe_run.bat BRANCH ACCOUNT                  chay that (vao vong lap chinh)
rem   oe_run.bat BRANCH ACCOUNT check            kiem tra ket noi/cau hinh roi thoat, khong dat lenh gi
rem   oe_run.bat BRANCH ACCOUNT print-channels   chi in bang kenh (offline)
rem   oe_run.bat BRANCH ACCOUNT close-all        KHAN CAP: dong het vi the + huy het lenh cho cua ACCOUNT roi thoat
rem   oe_run.bat BRANCH ACCOUNT init-state       khoi tao so lenh (Redis)
rem BRANCH = ctrader | metatrader. File cau hinh cua nhanh = src\ctrader\ctrader_config.yaml | src\metatrader\mt5_config.yaml (truyen qua OE_CONFIG; chua mat khau that). Thu muc chay = run\BRANCH\ (state\, logs\, token file).
rem Hai nhanh nen tang cung co engine.platform_interaction nen moi lan 1 nhanh: PYTHONPATH = core_engine + nhanh (+ proto).     
set "PYTHON_EXE=C:\Program Files\Python312\python.exe"
if "%~2"=="" goto usage
set "BRANCH=%~1"
if /i not "%BRANCH%"=="ctrader" if /i not "%BRANCH%"=="metatrader" goto usage
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
set "CONFIG_NAME=%BRANCH%_config.yaml"
if /i "%BRANCH%"=="metatrader" set "CONFIG_NAME=mt5_config.yaml"
if not defined OE_CONFIG set "OE_CONFIG=%ROOT%\src\%BRANCH%\%CONFIG_NAME%"
if not exist "%OE_CONFIG%" (
    echo Missing %OE_CONFIG%
    exit /b 1
)
set "OE_ACCOUNT=%~2"
rem Nhanh metatrader noi broker bang goi pmt5api (python.NET + .NET 8 runtime) nam trong venv rieng, khong co trong Python312 he thong.
rem Bi mat (mat khau broker, WMTAPI_KEY, mat khau Redis) khai thang trong src\metatrader\mt5_config.yaml nhu ctrader_config.yaml - khong can bien moi truong.
if /i "%BRANCH%"=="metatrader" set "PYTHON_EXE=C:\Users\Administrator\mtapi_env\venv361\Scripts\python.exe"
if /i "%BRANCH%"=="metatrader" set "DOTNET_ROOT=C:\Users\Administrator\mtapi_env\dotnet"
set "PYTHONPATH=%ROOT%\src\core_engine;%ROOT%\src\%BRANCH%;%ROOT%\src\%BRANCH%\engine\proto\generated"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONUTF8=1"
set "MODE="
if "%~3"=="check" set "MODE=--check"
if "%~3"=="close-all" set "MODE=--close-all"
if "%~3"=="init-state" set "MODE=--init-state"
if "%~3"=="print-channels" set "MODE=--print-channels"
if not "%~3"=="" if "%MODE%"=="" (
    echo Unrecognized mode: %~3
    exit /b 1
)
cd /d "%~dp0%BRANCH%"
"%PYTHON_EXE%" -B "%ROOT%\src\core_engine\main.py" %MODE%
goto :eof

:usage
echo Usage: oe_run.bat ctrader^|metatrader ACCOUNT [check^|print-channels^|close-all^|init-state]
exit /b 1
