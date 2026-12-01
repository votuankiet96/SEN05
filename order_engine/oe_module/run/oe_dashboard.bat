@echo off
rem OE dashboard (oe_module) - bang dieu khien mini: xem / dung / chay / chay lai tung acc, xem config va log. Chi nghe tren 127.0.0.1.
rem   oe_dashboard.bat [port]     mac dinh 8765 -> mo http://127.0.0.1:8765 tren VM nay. Ctrl+C de tat; cac OE dang chay khong bi anh huong.
set "PYTHON_EXE=C:\Program Files\Python312\python.exe"
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONUTF8=1"
rem Dung o thu muc cha cua oe_module de dashboard khong giu thu muc nao cua OE (con dung doi ten duoc thu muc).
cd /d "%ROOT%\.."
"%PYTHON_EXE%" -B "%ROOT%\src\dashboard\dashboard.py" %*
