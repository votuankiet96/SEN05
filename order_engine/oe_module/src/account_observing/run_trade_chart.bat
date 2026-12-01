@echo off
rem OE Account Snapshot (trade_chart.py): trang xem ket qua dat lenh cua OE tren tung tai khoan. CHI DOC Redis.
rem   Bam dup file nay la tu mo trinh duyet toi trang, khong hoi gi. Dia chi lay tu trade_chart.yaml (hien 127.0.0.1:8766); --host/--port chi doi server, khong doi dia chi tu mo.
rem   Dong cua so nay (hoac Ctrl+C) de tat. Khong anh huong cac OE dang chay.
rem   Mat khau Redis: doc tu config_redis trong ..\ctrader\ctrader_config.yaml (chinh mat khau OE dang dung), chi dua cho tien trinh server qua bien OE_REDIS_PASSWORD. KHONG ghi ra file nao khac.
rem   Python o .venv ngay trong thu muc nay (flask, pandas, redis, pyyaml); khong dung Python he thong.
setlocal
set "HERE=%~dp0"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONUTF8=1"
cd /d "%HERE%"
for /f "usebackq tokens=1,2" %%H in (`.venv\Scripts\python.exe -c "import yaml; s = yaml.safe_load(open('trade_chart.yaml', encoding='utf-8'))['trade_chart']['serve']; print(s['host'], s['port'])"`) do start "" /b powershell -NoProfile -Command "for ($i = 0; $i -lt 60; $i++) { try { [Net.Sockets.TcpClient]::new('%%H', %%I).Close(); Start-Process 'http://%%H:%%I'; break } catch { Start-Sleep 1 } }"
for /f "usebackq delims=" %%P in (`.venv\Scripts\python.exe -c "import yaml; print(yaml.safe_load(open(r'..\ctrader\ctrader_config.yaml', encoding='utf-8'))['config_redis']['password'])"`) do set "OE_REDIS_PASSWORD=%%P"
"%HERE%.venv\Scripts\python.exe" -B trade_chart.py %*
if errorlevel 1 pause
