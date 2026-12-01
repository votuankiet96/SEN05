# evidence — tập lệnh đo OFFLINE gói `MetaTrader5` (không terminal, không mạng, không tài khoản)

Mục đích: tái hiện các phép đo ghi ở `..\06_mt5_dat_lenh_order_send_retcodes_idempotency.md` §2 và `..\04_...md` §5, và **chạy lại mỗi khi nâng phiên bản gói** để phát hiện thay đổi cách gói nhận tham số (rủi ro R3 ở `..\10_...md`). Đây là mã thăm dò dùng một lần, **không phải mã OF**.

Cách hoạt động: gọi `order_send()`/`order_check()`/hàm khác khi **không có terminal**. Tham số hợp lệ đi qua tầng phân tích và dừng ở `last_error() == (-10004, 'No IPC connection')`; tham số sai dừng sớm với `(-2, 'Invalid "<khoá>" argument')`. Không có lệnh nào có thể tới server. `initialize()` khi không có terminal trả `(-10003, 'IPC initialize failed, MetaTrader 5 x64 not found')`.

Chạy (Windows, Python 3.12 — gói chỉ có wheel `win_amd64`):

```powershell
python -m pip install --target C:\tmp\mt5env MetaTrader5      # cài cô lập, không đụng môi trường chính
$env:MT5ENV = "C:\tmp\mt5env"; $env:PYTHONIOENCODING = "utf-8"
python probe3_numeric_types_comment_chars.py
```
Bản đo đã ghi trong ghi chú: `MetaTrader5 5.0.6231` (PyPI, 2026-09-27) + `numpy 2.5.3`, ngày 2026-10-02.

| Tệp | Đo gì |
|---|---|
| `probe1_call_forms_and_errors.py` | dạng gọi (`dict` vị trí / `**dict` / `request=`), bộ lọc có tên của `positions_get`, lỗi `initialize()` |
| `probe2_comment_expiration_history_forms.py` | ngưỡng `comment`, kiểu của `expiration`, dạng gọi `history_*`, `order_calc_profit` chỉ nhận tham số vị trí |
| `probe3_numeric_types_comment_chars.py` | `comment` đếm theo ký tự hay byte, kiểu số của `volume/price/sl/tp/magic/deviation` |
| `probe4_magic_ranges_symbol_types.py` | dải `magic/expiration/deviation/position/order` và kiểu `symbol` (ngoại lệ `SystemError` khi âm/≥2^64) |
| `dump_symbol_constants.py` | liệt kê các hằng `SYMBOL_*` của gói (không có `SYMBOL_FILLING_*`, `SYMBOL_EXPIRATION_*`, `SYMBOL_ORDER_*`) |

Lưu ý: `probe3` dừng ở mục `magic = -1` vì lõi ném `SystemError` (đúng là một phát hiện); `probe4` bắt ngoại lệ và chạy hết.
