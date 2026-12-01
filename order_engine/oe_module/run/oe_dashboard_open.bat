@echo off
rem OE dashboard - bam dup file nay la mo luon: bat dashboard (neu chua chay) roi tu mo trinh duyet toi http://127.0.0.1:8765
rem   Dashboard da chay san (vd. tu Scheduled Task OE-Dashboard) thi chi mo trinh duyet, KHONG bat ban thu hai.
rem   Dong cua so nay (hoac Ctrl+C) de tat dashboard do file nay bat; cac OE dang chay khong bi anh huong. Chi mo duoc tren chinh VM nay (127.0.0.1).
setlocal
set "PORT=8765"
powershell -NoProfile -Command "try { [Net.Sockets.TcpClient]::new('127.0.0.1', %PORT%).Close(); exit 0 } catch { exit 1 }"
if not errorlevel 1 (
  start "" "http://127.0.0.1:%PORT%"
  exit /b 0
)
start "" /b powershell -NoProfile -Command "for ($i = 0; $i -lt 60; $i++) { try { [Net.Sockets.TcpClient]::new('127.0.0.1', %PORT%).Close(); Start-Process 'http://127.0.0.1:%PORT%'; break } catch { Start-Sleep 1 } }"
call "%~dp0oe_dashboard.bat" %PORT%
if errorlevel 1 pause
