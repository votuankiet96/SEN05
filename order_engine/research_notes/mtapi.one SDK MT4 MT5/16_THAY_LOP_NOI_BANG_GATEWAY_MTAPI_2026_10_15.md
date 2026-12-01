# 16 — Thay lớp nối của `metatrader/` bằng gateway mtapi.one và kiểm chứng thật (2026-10-15)

Ký hiệu như file 14: **[N]** nhà cung cấp tự nói · **[Đ]** tôi đo/quan sát khi chạy thật (kèm log trong `evidence/`) · **[M]** đọc từ mã (gói Python đã cài hoặc mã OE).
Mọi lệnh thật chỉ trên **demo FxPro #592096639** (Hedging, USD, đòn bẩy 30), GOLD 0,01 lot, gói `pmt5api 1.1.2` + lõi `wmt5api 3.1.2.0` (phát hành 2026-10-15 / 2026-10-14), Windows Server 2022 (OE10).

## 1. Quyết định và phạm vi
- mtapi.one thay **đúng một thứ**: đường nối tới MT5 của `metatrader/` (file `metatrader/src/engine/connection.py`, trước đây gọi gói `MetaTrader5` chính thức qua terminal). **Không** đụng `ctrader/`. Người dùng xác nhận ("Đúng, vậy tôi muốn bạn tiến hành thay nhé").
- Cách làm (A): giữ nguyên bề mặt hàm + tên trường dữ liệu mà engine dùng, để `orders`, `listener`, `converter`, `sizing`, `posman`, `main`, `adapter` và gần hết test cũ vẫn đúng; thêm lớp dịch `engine/mtapi_sdk.py` (`MtapiSdk`) đứng dưới `Connection`.
- API key: **không cần lấy lại**. Key hiện tại vẫn qua dịch vụ license ở mọi lần nối hôm nay (E2E 2 lần = 2 phản hồi 200; chaos, CLI và các lần đo khác đều nối được). "API mới" thực chất là bản SDK `pmt5api 1.1.2`/lõi `3.1.2` ([N] changelog); tôi không đăng nhập được dashboard nên không tự cấp/xoay key — nếu người dùng xoay key thì dán key mới vào biến môi trường `WMTAPI_KEY`.

## 2. Đính chính các điều đã ghi ở file 10, 13, 14, 15
| Điều đã ghi | Sự thật sau khi kiểm thêm |
|---|---|
| File 10 §4 / 14 §6.1 #2 và §6.4 / 15 B3: "`Deal.price` không phải giá khớp… **không đảo**, đã audit lại" | **Diễn giải quá tay.** Số đo đúng (lõi ≤ 3.1.0: deal vào `price`=0, deal ra `price`=giá mở vị thế, giá khớp ở `open_price`) nhưng nhà cung cấp **xác nhận đó là LỖI của họ** và đã sửa ở lõi **3.1.1 (2026-10-13)**: "`Deal.Price` and `Deal.OpenPrice` were swapped on a closing deal… on an opening deal `Price` was 0… They now mean what the documentation says. Code that read them the other way round must be changed" **[N]** `nguon/pmt5api_1.1.2_core_3.1.2/CHANGELOG_wmt5api_3.1.2.md`. Trên lõi 3.1.2 **[Đ]** `rerun_2026-10-15_v112_tickets.log`: deal vào `price`=`open_price`=giá khớp (4157,81); deal ra `price`=giá khớp của deal ra (4156,99), `open_price`=giá mở vị thế (4157,81). Cách nói đúng ban đầu ("đảo") đúng với dữ liệu; chỉ lời giải thích "tên trường gây hiểu lầm" là sai. **Gateway yêu cầu lõi ≥ 3.1.1 và dùng `Deal.price` làm giá khớp.** |
| File 14 §6.1 #3: `close()` trả `Order` ticket 0 | Trên 1.1.2: `close()` trả bản ghi của **chính vị thế** (ticket vị thế); lệnh đóng mới chỉ lộ ra ở deal ra (`order_ticket` khác) **[Đ]** `rerun_2026-10-15_v112_open_position_history.log` (đóng #360689979 → ticket trả về 360689979, deal ra thuộc lệnh #360690108); [N] changelog gói 1.1.x |
| File 14 §6.1 / 15: lịch sử thiếu lệnh chờ không khớp | Lõi 3.1.1+ có đủ Cancelled/Expired/Rejected trong `history()` **[N]** changelog 3.1.1 **[Đ]** `rerun_2026-10-15_v112_tickets.log` (`Cancelled` + comment `deleted [no money]`, `Expired` + `expired [2026.10.13 13:49]`) |
| File 14 §8: "`connection.py` là file duy nhất `import MetaTrader5`" | Không còn: `connection.py` không import gói nào; `mtapi_sdk.py` nạp `pmt5api` muộn (lúc `initialize()`) |
| File 14 §9 #6: "chưa có lệnh chờ nào khớp" | Đã đo hôm 2026-10-15: 3 lệnh chờ khớp thật (2 lệnh bằng gói 1.0.0 — `…adhoc_pending_fill_probe.log`, còn dính lỗi đảo giá deal; 1 lệnh bằng gói 1.1.2 qua engine mới — `…oe_live_e2e_demo.log`) |

## 3. Sự thật mới đo được (lõi 3.1.2)
### 3.1 Lịch sử và lệnh
- **`history()` KHÔNG liệt kê lệnh của vị thế đang mở** (chỉ có sau khi vị thế đóng); **deal vào có ngay**. Mua thị trường 0,01 lot: `orders_total` 83 → 83, `deals_total` 140 → 141, `order_listed_for_open_position=False` ở +2 s và +4 s; sau khi đóng, bản ghi lệnh xuất hiện với `close_time` **[Đ]** `…open_position_history.log`. Hệ quả cho OE: `listener._handle_entry` tra lệnh vừa khớp ngay khi xử lý deal vào, và `main._resolve_pending` tra lệnh khớp lúc offline — cả hai sẽ không thấy gì (mất giá kích hoạt/báo nhầm "cần kiểm tay") nếu không xử lý; gateway dựng bản ghi lịch sử FILLED từ chính vị thế đang mở (đã kiểm: mục 4).
- Lệnh chờ đã khớp: bản ghi chuyển thành loại `Buy`/`Sell`, `open_price` = **giá khớp** (giá kích hoạt không còn) **[Đ]** `rerun_2026-10-15_adhoc_pending_fill_probe.log`, `…v112_tickets.log`. Trượt giá đo thật: kích hoạt 4156,68 → khớp 4156,69 (1 điểm) **[Đ]** `…oe_live_e2e_demo.log`.
- `Order.state` của vị thế đang mở có thể là `Started` (mua thị trường) hoặc `Filled` (lệnh chờ khớp): không dùng được để phân biệt; dùng `order_type` (`Buy`/`Sell` = vị thế) — trùng lời khuyên ở [N] changelog 3.1.0.
- Hoa hồng ghi ở **cả** deal vào và deal ra (−0,04 USD mỗi 0,01 lot GOLD mỗi chiều); deal ra do engine đóng mang `magic` của vị thế và `comment` do engine đặt **[Đ]**.
- Tải lịch sử (cửa sổ ~8 ngày, ~140 deal): ≈ 0,8 s/lần; **không tốn license** (5 lần tải trong 73 s, license chỉ 2 request = 2 lần nối) **[Đ]** `…oe_live_e2e_demo.log`.

### 3.2 Hành vi của client (mã gói [M] `_trading.py`, `errors.py` + đo)
- `symbol("lạ")` ném `InvalidRequestError` ("Symbol not found") **[Đ]**; client chưa nối: mọi lời gọi dữ liệu/giao dịch ném `NotConnectedError`, `connected=False`, `can_trade=True`, `is_confirmed=True` **[Đ]** (`test_sdk_contract.py` kiểm lại mỗi lần nâng gói); `account_method` trước khi nối ném `NullReferenceException` của .NET (không được dịch thành `WmtError`) **[Đ]** — gateway luôn gọi `account()` trước nên gặp `NotConnectedError` trước.
- `ServerError` có `code_value` = mã MT5 (10019 NO_MONEY, 10024, 10030…) khi broker trả lời; **không có mã** khi `OrderSend` không trả gì: "the server did not confirm the order; check orders() before sending again" **[M]** `_trading.py:_confirmed`. Gateway coi trường hợp này là **chưa rõ** (như `RequestTimeout`), không bao giờ là từ chối.
- `close()` đợi tới ~2 s sau xác nhận để đọc deal đóng **[M]** `_closing_record`; giá đóng lấy từ quote hiện tại (bán ở bid cho vị thế mua) và `deviation` chỉ truyền khi ≠ 0.
- Từ điển chuỗi hợp lệ [M] `_trading.py`: `kind` ∈ {buy_limit, sell_limit, buy_stop, sell_stop, buy_stop_limit, sell_stop_limit}; `fill_policy` ∈ {fok, ioc, flash, any}; `expiration` ∈ {None, "gtc", "today", datetime (giờ server), date}.
- Lõi 3.1.2 có số hiệu enum (OrderType 0–7, OrderState 0–6, DealType, Direction In/Out/InOut/OutBy = 0–3, GTCMode, TradeMode, ExpirationType) **bằng đúng hằng MT5** mà engine dùng **[Đ]** (đọc enum công khai của lõi bằng phản chiếu .NET, không dịch ngược; `enum_mismatches(...)==[]`); gateway kiểm lại mỗi lần `initialize()`.

### 3.3 Nối, mất mạng, hết hạn chót (qua `Connection` + `MtapiSdk` thật)
| Phép đo | Kết quả | Log |
|---|---|---|
| Nối lần đầu / nối lại | 5,0–5,7 s (gồm nạp .NET) / 2,0–3,2 s; **1 request license mỗi lần nối** (3 lần nối = 3 request, đều 200) | `…oe_live_e2e_demo.log`, `…oe_live_chaos_demo.log` |
| `initialize()` tới host không tới được (ngân sách 30 s) | host im lặng 19,17 s (= `connect_timeout` 18 s + license); từ chối 2,02 s; DNS lỗi 0,05 s — **đều dưới hạn chót 30 s** của `Connection._call` (quá hạn = `SdkWedged`, process thoát) | `…initialize_unreachable_host.log` |
| Cắt mạng giữa phiên (proxy SOCKS5 cục bộ) | `check_health` ném `SdkError` sau **5,01 s** (= chu kỳ kiểm 5 s; SDK biết mất kết nối ngay); mọi lời gọi trong lúc mất mạng báo lỗi nối **0,00 s** (không treo); nối lại 2,03 s, số dư/lệnh còn nguyên | `…oe_live_chaos_demo.log` S-A |
| Lệnh chờ tới broker, xác nhận bị nuốt (proxy nuốt chiều broker→SDK) | `RequestTimeout` sau **18,0 s** (= `execution_timeout` 0,6×30 s, < 30 s nên không bị coi là treo); engine: `ORDER_OUTCOME_UNKNOWN`, record `SENDING`, **đúng 1 lần `place_order`**, không gửi lại; nối lại → trên sàn có **đúng 1 lệnh** (4180,85, comment `combo_H1_L1.d5f36b`) → `_resolve_pending` khớp symbol + comment → `ACCEPTED`; dọn xong tài khoản sạch | `…oe_live_chaos_demo.log` S-B |
| Tài nguyên 1 process nhàn rỗi (1 account, 1 symbol, không vị thế; thăm dò 1 lần/giây) | RSS 135–148 MB (gồm runtime .NET), 20–22 luồng, CPU ≈ **0,74 s/phút** (~1,2% một nhân), 3 lần tải lịch sử trong 90 s | `…oe_idle_resources.log` |

### 3.4 Ký quỹ — vẫn sai trên lõi 3.1.2
SDK `margin_1lot / (giá trị 1 lot)` = 1e-6 (GOLD, BITCOIN, #US30, #USNDAQ100), 0,002 (#USSPX500, #Germany40, #UK100, #Japan225, #France40, #HongKong50), 0,005 (#Spain35) so với 1/đòn bẩy = 0,0333; Forex (EURUSD) đúng 0,0333 **[Đ]** `rerun_2026-10-15_v112_margin_table.log`. Gateway **không đưa ký quỹ cho engine**; engine không đọc ký quỹ.

## 4. Mã đã đổi (`metatrader/`)
- **Mới** `src/engine/mtapi_sdk.py` (≈620 dòng): `MtapiSdk` — nối (timeout dẫn xuất từ ngân sách, `auto_reconnect=False`, kiểm lõi ≥ 3.1.1 + bảng enum), phân loại lỗi theo tên lớp, dịch vị thế/lệnh/deal/symbol/tick, `order_send` cho 3 hành động engine dùng (đặt lệnh chờ, huỷ, đóng vị thế), bộ nhớ lịch sử 8–60 ngày với cờ "bẩn" do sự kiện, bộ nhớ giá kích hoạt, bản ghi lịch sử dựng từ vị thế đang mở.
- **Sửa** `engine/connection.py` (nối nhiều host, `verify_ready`/`check_health`/`connection_info` thay cho kiểm terminal; khoá, hạn chót, hằng số giữ nguyên), `engine/listener.py` (giá kích hoạt chỉ tin khi bản ghi lịch sử còn là lệnh chờ STOP), `configuration.py`/`main.py`/`config.example.yaml` (`host`, `api_key`; bỏ `terminal_path`, `portable`, `timeout_ms`), `README.md`, `of_mt5.bat`.
- **Test**: 724 xanh trong Python hệ thống, 795 xanh trong venv có `pmt5api` (gồm 72 test hợp đồng với gói thật). Mới: `fake_mtapi.py`, `test_mtapi_sdk.py` (147), `test_mtapi_pipeline.py` (37), `test_sdk_contract.py` (72, viết lại cho `pmt5api`), `test_connection.py` (viết lại). Kiểm đột biến: **62/62** đột biến vào `mtapi_sdk.py`/`connection.py`/`listener.py` làm test đỏ.
- Kịch bản thật đã lưu ở `metatrader/tools/adhoc/`: `adhoc_v112_open_position_history.py`, `adhoc_v112_initialize_unreachable_host.py`, `adhoc_oe_live_e2e_demo.py`, `adhoc_oe_live_chaos_demo.py`, `adhoc_oe_idle_resources.py` (đọc đăng nhập từ biến môi trường `MT_LOGIN`/`MT_PASSWORD`/`WMTAPI_KEY`).

## 5. Đã chạy thật qua toàn bộ engine mới (2026-10-15) — `…oe_live_e2e_demo.log`, `…oe_cli_check_closeall_wrongcreds.log`
Nối (host xoay vòng) → hedging → nạp symbol GOLD → BUY STOP gần giá → "restart" (đóng + nối lại + `_resolve_pending`: lệnh còn sống, không báo nhầm) → khớp (trượt giá 1 điểm; giá kích hoạt vẫn biết nhờ ảnh chụp lúc khởi động) → `ORDER_FILLED` → engine tự đóng bằng lệnh thị trường → `POSITION_CLOSED` ("closed by an expert/script", −0,14 USD gồm 2 hoa hồng) → tài khoản sạch.
CLI thật: `--check` thoát 0 sau ≈3 s (`STARTUP_COMPLETE`); `--close-all` khi không có gì thoát 0; **sai mật khẩu** → `LoginRejectedError (INVALID_ACCOUNT)` → báo lỗi cấu hình, thoát 2, không thử lại; **sai API key** → `LicenseError (Invalid)` → thoát 2.

## 6. Chưa kiểm / giới hạn còn lại
1. Chưa chạy cùng **Redis/OG/Discord thật** và chưa chạy **24 giờ+** (soak); chưa kiểm bộ nhớ `_triggers` của gateway qua nhiều ngày (mỗi lệnh chờ thêm 1 mục; xoá khi nối lại).
2. Stop-out `[so …]` chưa quan sát; lý do đóng deal suy từ comment (`[sl`, `[tp` đã đo) và magic.
3. **(2026-10-21: `AccountLimitReached` đã gặp thật — mục 8.)** Phản hồi license cho `Expired`/`Revoked`/`LoginNotAllowed`/`RateLimited` vẫn chưa gặp thật (gateway coi 4 lý do đầu + `AccountLimitReached` là cấu hình — dừng, `RateLimited`/`Unknown` là tạm thời — thử lại); giới hạn request/phút của license chưa biết.
4. Kiểm tra trước lệnh yếu hơn gói chính thức (không có mặt nạ kiểu khớp/loại lệnh/hết hạn, freeze level, giới hạn khối lượng tổng) — broker từ chối bằng mã rõ ràng.
5. Giá kích hoạt không biết với lệnh chờ khớp lúc OF tắt (tiến trình mới chưa từng thấy nó còn sống) → không báo trượt giá lần đó.
6. Mới chạy trên Windows Server 2022: README 1.1.2 của nhà cung cấp vẫn ghi "Linux x86-64 verified; Windows and macOS are not verified yet" (và hướng dẫn cài .NET 8 runtime cho Windows) [N] — các phép đo ở file này là kiểm chứng độc lập của tôi cho Windows, trên một máy/một broker.
7. Netting/tài khoản thật/nhiều login khác nhau chưa thử (engine từ chối netting).

## 7. Việc nên làm với nhà cung cấp (người dùng quyết định có gửi không)
Báo lỗi ký quỹ còn nguyên ở 3.1.2: `Account.margin`/`free_margin`/`margin_level`/`required_margin()` sai 500–1 000 000 lần với CFD của FxPro (bảng ở mục 3.4; `rerun_2026-10-15_v112_margin_table.log`; bản ghi tài khoản thô của server không có trường ký quỹ nên con số do SDK tự tính). Hỏi giới hạn request/phút của license và SLA `auth5.mtapi.one`.

## 8. Thử nối tài khoản FTMO demo (2026-10-21) — bị license chặn vì hạn mức số login
- Người dùng tạo FTMO Free Trial (MT5, server `FTMO-Demo`, login 1515037287) và gửi `servers (1).dat`; FTMO-Demo có 5 điểm truy cập (193.30.23.133, 34.105.253.13, 34.89.51.27, 34.140.33.92, 185.212.82.24, cổng 443) **[Đ]** đọc bằng `pmt5api.load_servers_dat`.
- Nối bằng key trial hiện tại: cả 5 host trả `LicenseError`: "this licence's account limit is reached — its maximum number of distinct broker logins is already in use. Connect an already-enrolled login, or upgrade your plan" **[Đ]** `evidence/rerun_2026-10-21_ftmo_demo_licence_account_limit.log`. Login đã đăng ký trước đó chỉ có FxPro demo 592096639 (tôi không xem được dashboard để biết còn login nào khác). Suy ra đo được: **key trial này không nhận thêm login khác** ngoài login đã đăng ký.
- Engine mới phản ứng đúng với lỗi thật này (lần đầu gặp `AccountLimitReached` thật): `Connection` dừng sau **1 lượt license / 1,9 s**, không thử lại các host còn lại, báo `ConfigurationError` (mã -6). Test đơn vị trước đó đã khẳng định đúng phân loại; nay đã đối chiếu với lỗi thật.
- Chưa xem được tài khoản/symbol FTMO, chưa đặt lệnh nào (đồng hồ 14 ngày của FTMO Free Trial chưa bắt đầu). Còn chưa biết: server FTMO có chấp nhận client này không, tài khoản có hedging không, tên symbol.
- Cách gỡ (người dùng quyết): xem dashboard mtapi.one có cho xoá login đã đăng ký không / hỏi nhà cung cấp hạn mức của trial; hoặc nâng gói (Solo: tối đa 3 login [N] trang giá).
