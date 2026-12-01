# 12 — Kiến trúc file của OF-MT5 so với `src/` của OF-cTrader: giữ giống 1:1 được không?

> Ngày: 2026-10-02. **Chưa có code lúc viết (xem cập nhật 2026-10-03 ở cuối file).** Câu hỏi của người dùng: *"triển khai kiến trúc file có gần giống với src của ctrader dc ko?"* — **Được, và nên làm vậy.** Số liệu dưới đây đo trực tiếp trên `src/` hiện tại (không dựa vào memory cũ). Nhãn: **[ĐO]** đọc/đếm trực tiếp trên mã OF-cTrader hôm nay; **[THIẾT KẾ]** đề xuất; **[CHƯA QUYẾT]** cần người dùng chọn.

## 1. Hiện trạng `src/` của OF-cTrader [ĐO]

12 module Python, **2 838 dòng** (không tính protobuf sinh tự động); 3 tệp test **1 576 dòng**; protobuf: 4 `.proto` + 4 `_pb2.py` (~175 KB).

| File | Dòng | Phụ thuộc cTrader? (theo các dòng `import`) |
|---|---|---|
| `main.py` | 390 | có — `OpenApi*_pb2`, `AuthError`, `Connection`, `SymbolConverter` |
| `configuration.py` | 175 | **không** (chỉ `yaml`); có khối `CTraderConfig` |
| `engine/connection.py` | 484 | **là** tầng cTrader: `socket/ssl/struct`, protobuf, token OAuth (`urllib`), heartbeat |
| `engine/converter.py` | 299 | có — protobuf + `Connection` |
| `engine/sizing.py` | 152 | có — protobuf + `Connection` + `SymbolConverter` |
| `engine/exposure.py` | 160 | một phần — `Connection`, `orders` (không import protobuf trực tiếp) |
| `engine/orders.py` | 253 | có — protobuf + `Connection` |
| `engine/listener.py` | 293 | có — protobuf + `Connection`/`IncomingMessage` |
| `engine/state.py` | 179 | **không** (chỉ `sqlite3`) |
| `engine/discord.py` | 101 | **không** (chỉ `certifi` + `engine.log`) |
| `engine/log.py` | 87 | **không** |
| `strategies/combo/adapter.py` | 265 | nhẹ — enum `ProtoOATradeSide`/`ProtoOAOrderType`, `Connection`, `SymbolConverter` |

Phân loại theo mức dùng lại: **nguyên vẹn** (configuration, state, discord, log) = 542 dòng ≈ 19%; **sửa nhẹ** (main, adapter, exposure) = 815 dòng ≈ 29%; **viết lại bên trong nhưng giữ đúng "ô" file** (connection, converter, sizing, orders, listener) = 1 481 dòng ≈ 52%. Không file nào của OF-cTrader phải bỏ vai trò — chỉ có `engine/proto/` và `state/tokens.json` (OAuth) biến mất.

## 2. Cây thư mục đề xuất cho `metatrader/` [THIẾT KẾ]

```
metatrader/
  README.md
  of_mt5.bat                      ← y hệt of10.bat: cd src, OF_ACCOUNT, tham số check / close-all
  src/
    config.example.yaml           ← y hệt; khối `ctrader:` đổi thành `mt5:`; redis/combo/discord/logging/accounts giữ
    configuration.py              ← giữ loader (thay biến môi trường, khối accounts:); MT5Config thay CTraderConfig
    main.py                       ← giữ khung: --check / --close-all / reconcile / resolve pending / vòng lặp / snapshot
    engine/
      connection.py               ← VIẾT MỚI: cổng IPC tới terminal (khoá toàn tiến trình + deadline + kiểm sức khoẻ)
      converter.py                ← VIẾT LẠI: bản chụp đặc tả symbol, làm tròn tick size, lot floor/skip/cap, điều kiện bắt buộc
      sizing.py                   ← VIẾT LẠI: lot = risk / loss_per_lot (order_calc_profit + tick value)
      exposure.py                 ← giữ ExposureBook/reconcile_exposure; nguồn = positions_get/orders_get theo magic
      orders.py                   ← VIẾT LẠI phần gửi: order_check + order_send + phân loại retcode; giữ close_all/cancel/close
      listener.py                 ← VIẾT LẠI: polling + mốc deal.ticket + lịch sử (thay cho ExecutionEvent đẩy)
      state.py  discord.py  log.py   ← sao chép gần nguyên
    strategies/combo/adapter.py   ← sửa nhẹ: enum cTrader → "BUY"/"SELL" trung tính; luồng giữ nguyên
  tests/
    test_combo_adapter.py  test_connection.py  test_engine_smoke.py   ← cùng tên, nội dung thích ứng
```
Khác biệt cấu trúc duy nhất so với `src/`: **không có `engine/proto/`** và **không có `state/tokens.json`/khoá token**. Vẫn là *một luồng tuyến tính* (adapter → exposure → sizing → orders; listener + state cập nhật sau) và vẫn 12 module — đúng tinh thần "gọn, nhóm theo khái niệm giao dịch", không thêm lớp trừu tượng hay chia nhỏ thành hàng chục file (đã bị từ chối trước đó).

## 3. Phần "bên trong" khác ở đâu (để không ngạc nhiên khi so `diff`) [THIẾT KẾ]

| Slot | OF-cTrader (theo chỗ dùng trong code) | OF-MT5 |
|---|---|---|
| `connection.py` | `Connection.send(req)` → `wait_for(*loại, predicate=…)`, `get_latest_spot`, `AuthError`, `IncomingMessage` — **mô hình thông điệp, bất đồng bộ** | **gọi–trả về** qua một khoá + deadline (`call(fn, …)`), `initialize/shutdown`, kiểm `terminal_info/account_info`; lỗi SDK treo ⇒ thoát mã≠0 (quy tắc exit-code của Scheduled Task giữ nguyên); **bỏ** heartbeat, token, TLS |
| `converter.py` | `symbolId`, `pip_position`, `lotSize`, volume ×100, `unavailable_reason` từ `schedule/holiday`, chuỗi quy đổi tiền | tên symbol broker, `digits/tick size`, volume theo **lot**, `order_gtc_mode/filling/expiration` bắt buộc; **không có lịch phiên** (dùng `trade_mode` + tuổi tick + retcode 10018) |
| `sizing.py` | `risk / (sl_pips × pip_value)`, `converter.get_live_conversion_rate` | `risk / loss_per_lot`, `loss_per_lot = max(A, B)` (file 05); cùng `SizingResult`, cùng quy tắc skip<min / cap>max |
| `orders.py` | `ProtoOANewOrderReq` + khớp phản hồi theo `clientMsgId` | dict `TRADE_ACTION_PENDING` + `order_check` + `order_send(**req)`; kết quả không rõ ⇒ đối soát, không gửi lại (file 06) |
| `listener.py` | nhận `ExecutionEvent` đẩy → `filled/dropped/closed` | polling: ảnh chụp `orders_get/positions_get` + `history_deals_get` từ mốc đã lưu (file 07) — **phần mới lớn nhất** |
| `exposure.py` | seed từ `ProtoOAReconcileRes`; `reconcile_exposure(connection=…)` | seed từ `positions_get()/orders_get()` lọc `magic`; giữ chữ ký (truyền gateway thay `connection`) |
| `state.py` | `client_order_id`, `order_id`, `position_id` | giữ cột/logic; `order_id` = ticket lệnh chờ, `position_id` = `position.identifier`; **lưu ý** SQLite `INTEGER` là số nguyên có dấu 64-bit — `magic` (uint64) chỉ nên giữ < 2^63 hoặc lưu dạng chuỗi |

## 4. Dùng chung mã hay sao chép? [THIẾT KẾ — khuyến nghị: sao chép và thích ứng, không dùng chung]

- Cách OF11 và OF12 đang tồn tại đã là **bản sao riêng** (có `strategies/ma_cross`, có `posman`). `metatrader/src/` làm tương tự: **không `import` chéo** sang `src/`, không đụng OF10/OF11/OF12, có `config.yaml`, SQLite, log riêng.
- Đổi lại: sửa lỗi ở 3 file trung tính (`state/discord/log`) phải áp dụng ở cả hai nơi — đã chấp nhận với OF11/OF12 (ví dụ vá 429/Retry-After cho Discord vẫn đang chờ quyết định).
- Không đề xuất lớp lõi dùng chung hay giao diện trừu tượng "venue": nó đi ngược nguyên tắc gọn của dự án và OF-cTrader đang chạy tiền thật không nên bị kéo vào một lần tái cấu trúc.

## 5. Chưa quyết định [CHƯA QUYẾT]

1. **Một leg hay nhiều leg**: bản thử MT5 dùng `exposure.py` (như OF10) hay `posman.py` (multi-leg của OF12)? Phụ thuộc phạm vi bản thử (file 10 §7). Chưa kiểm xem `posman.py` có gắn chặt vào kiểu dữ liệu cTrader tới mức nào.
2. **Tên `connection.py` vs `gateway.py`**: giữ `connection.py` để cây file giống hệt (khuyến nghị); đổi tên chỉ khi muốn nhấn mạnh khác biệt mô hình.
3. **Kiểm thử**: giữ ba tệp test cùng tên; `test_connection.py` (413 dòng, kiểm giao thức cTrader) được thay bằng kiểm thử cổng MT5 (SDK giả nghiêm ngặt + kiểm tham số bằng **chính gói `MetaTrader5` chạy offline** — xem `evidence\README.md`).

**Cập nhật 2026-10-03 — đã có mã.** Người dùng cho phép viết MÃ từ 2026-10-02 (không cho chạy): "triển khai `posman.py` thay thế, mặc định 1 leg; giữ tên `connection`; việc tài khoản và trade bàn sau". Mã nằm ở `..\..\metatrader\` (README ở đó), đúng cây file đề xuất ở trên với 3 quyết định mục 5 đã chốt: dùng `posman.py` (mặc định 1 leg, tối đa 4), giữ tên `connection.py`, test = SDK giả nghiêm ngặt + `test_sdk_contract.py` đối chiếu với **chính gói thật** chạy offline (33/33 khớp, gói 5.0.6231). Kết quả: `src` ≈ 3 000 dòng (12 module; `connection`, `converter`, `sizing`, `orders`, `listener`, `posman`, `state`, `main`, `adapter` viết lại trong cùng khung, `log` sao nguyên, `discord` sao nguyên + vài hàm cho MT5), 535 test offline xanh, 122/122 đột biến bị bắt.
Cùng ngày, theo yêu cầu của người dùng, cây OF-cTrader đã được chuyển từ `src\`, `tests\`, `of10.bat` ở gốc sang `ctrader\src\`, `ctrader\tests\`, `ctrader\of_ctrader.bat` (mọi chỗ trong file này viết `src/` cho OF-cTrader nay đọc là `ctrader/src/`) để hai bản có cùng bố cục thư mục.
**NO-GO còn nguyên cho việc CHẠY với terminal/Redis thật** cho tới khi xong E1–E5 (file 10 §8); danh sách giả định chưa kiểm chứng nằm ở README của `metatrader\`.
