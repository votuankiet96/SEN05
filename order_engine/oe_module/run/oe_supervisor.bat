@echo off
rem OE supervisor (oe_module) - giu moi acc co cau hinh tren Redis (OE_CFG_<ACC>) co dung MOT OE chay theo cau hinh moi nhat: tu bat khi khoi dong, tu chay lai khi cau hinh doi hoac OE sap.
rem   oe_supervisor.bat      chay den khi Ctrl+C / tat cua so; cac OE dang chay KHONG bi anh huong khi supervisor tat. Chi mot supervisor mot luc (ban thu hai thoat).
set "PYTHON_EXE=C:\Program Files\Python312\python.exe"
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONUTF8=1"
rem Dung o thu muc cha cua oe_module de supervisor khong giu thu muc nao cua OE (con dung doi ten duoc thu muc).
cd /d "%ROOT%\.."
"%PYTHON_EXE%" -B "%ROOT%\src\dashboard\supervisor.py"  %*
