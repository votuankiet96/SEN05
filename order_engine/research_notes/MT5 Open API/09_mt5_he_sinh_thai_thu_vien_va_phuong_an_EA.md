# 09 — MT5: hệ sinh thái thư viện/cầu nối và phương án EA (MQL5)

> Ngày nghiên cứu: 2026-10-02. **Chưa code.** Nhãn: **[DOC]** chính thức, **[GÓI]** đo trên `MetaTrader5 5.0.6231`, **[CĐ]** (GitHub/diễn đàn, kèm URL — số liệu GitHub/PyPI lấy bằng API thô ngày 2026-10-02), **[SUY LUẬN]**, **[CHƯA RÕ]**, **[THIẾT KẾ]**.

## 1. Bản đồ các phương án dựng OF trên MT5

| # | Phương án | Mô tả | Đánh giá sơ bộ |
|---|---|---|---|
| **A** | **Python + gói chính thức `MetaTrader5` + `redis-py`** | OF viết bằng Python như hiện nay; gọi terminal MT5 cục bộ qua gói của MetaQuotes | **Ứng viên mặc định**: tái dùng nhiều module hiện có (config, state SQLite, Discord, log, posman, listener logic); nhược: Windows-only, polling, phải giữ terminal+Python cùng phiên (file 02) |
| B | **EA thuần (MQL5)** | EA nối Redis bằng socket TCP, tự đặt lệnh bằng `CTrade`, nhận sự kiện bằng `OnTradeTransaction` | Có sự kiện đẩy và API giờ/phiên đầy đủ; nhưng phải **viết lại toàn bộ** bằng MQL5, tự cài RESP, khó kiểm thử |
| C | **Lai: Python (logic) + EA mỏng (thực thi/sự kiện)** | Python giữ Redis/logic; EA làm cầu thực thi, đẩy sự kiện, xuất giờ server/lịch phiên | Giải quyết các điểm yếu của A, nhưng thêm bộ phận chuyển động (kênh Python↔EA) |
| D | **Dịch vụ đám mây (MetaApi)** | Bên thứ ba giữ tài khoản và cung cấp REST/WebSocket | Phải đưa mật khẩu tài khoản cho bên thứ ba; phí; **không khuyến nghị** cho thử nghiệm đầu |
| E | **Linux + Wine (mt5linux)** | Chạy gói Windows qua Wine + RPyC | Không chính thức; thêm rủi ro; không cần thiết vì đã có host Windows |
| F | **Thư viện giao thức/gateway (PyMT5 của DevCartel)** | Cần *DevCartel MT5 gateway* cài phía máy chủ MT5 | **Không áp dụng** cho tài khoản broker lẻ |
| G | **VM Windows trong Docker/QEMU + REST (`mt5-httpapi`)** | Đóng gói terminal+SDK sau REST | Dự án mới (2026-07), chưa trưởng thành; thêm lớp ảo hoá |

## 2. Phương án A — gói Python chính thức (đã phân tích ở file 01, 02, 06, 07, 08)

- Chính thức của MetaQuotes, MIT, nhịp phát hành dày (file 01 §1). Trợ giúp chính thức cũng nêu cách dùng *"Python scripts … launched directly on platform charts"* và công tắc API (file 02 §2, §8) — tức đây là con đường được MetaQuotes chủ động hỗ trợ.
- Điểm yếu cốt lõi (đã ghi): chỉ Windows; singleton, không thread-safe (file 08 §1); không sự kiện đẩy (file 07 §1); thiếu `TimeGMT`/lịch phiên (file 07 §6, file 04 §8); không `clientOrderId` (file 06 §7); cập nhật terminal không tắt được (file 02 §4).

## 3. Phương án B/C — EA (MQL5)

**Khả năng của EA, bằng chứng:**
- **Sự kiện giao dịch đẩy**: hàm `OnTradeTransaction` — *"Expert Advisors and indicators can receive notifications about trading events if their code contains a special processing function OnTradeTransaction"*; nhưng *"One trade request can generate several consecutive transactions… the priority of these transactions' arrival at the terminal is not guaranteed"*, *"there is no guarantee to receive an OnTradeTransaction event for each server event, and transactions can be lost during delivery"*, và có báo cáo `TRADE_TRANSACTION_DEAL_ADD` đến nhiều lần [CĐ/DOC qua tóm tắt: <https://www.mql5.com/en/book/automation/experts/experts_ontradetransaction>, <https://www.mql5.com/en/forum/413668/37280938>]. ⇒ **ngay cả EA cũng phải đối soát bằng lịch sử**, sự kiện đẩy chỉ làm giảm độ trễ.
- **Socket TCP**: *"MQL5 provides client TCP sockets only"*; hàm socket **chỉ gọi được từ EA và script** (chỉ báo gọi sẽ báo lỗi 4014); mỗi chương trình tối đa **128 socket** (lỗi 5271); địa chỉ kết nối phải được thêm vào danh sách cho phép ở *Tools → Options → Expert Advisors* ("Allow WebRequest for listed URL") [DOC qua tìm kiếm: <https://www.mql5.com/en/docs/network/socketsend>, <https://www.mql5.com/en/forum/349124>, <https://www.mql5.com/en/forum/476159>]; có hàm TLS (`SocketTlsHandshake`) [DOC].
- **WebRequest**: chỉ HTTP/HTTPS, cũng cần khai URL cho phép; EA gửi Discord được qua đường này [DOC trang help `trade_robots_indicators` — *Allow WebRequest for listed URL*].
- **Redis**: tìm trong tài liệu và kết quả tìm kiếm **không thấy thư viện Redis cho MQL5**; muốn dùng phải tự cài giao thức RESP trên socket (SUBSCRIBE/PING/AUTH, đọc bulk string, nối lại) [CĐ + SUY LUẬN]. Dự án `dingmaotu/mt4-server` ("Turn MetaTrader Terminal into a Redis compatible server with ZMQ sockets") là *ngược chiều* (MT làm server) và đã ngừng từ 2018-02 [CĐ GitHub].
- **ZeroMQ trong MQL**: `dingmaotu/mql-zmq` (Apache-2.0, 699 sao, đẩy lần cuối 2023-12-19) cần DLL (`libzmq`) → **bị cấm trên VPS của MetaQuotes** (*"DLL calls are completely forbidden in the virtual platform"* [DOC]); `darwinex/dwx-zeromq-connector` (374 sao) lần cuối 2022-05 [CĐ GitHub].
- **Cầu nối đã có**: `darwinex/dwxconnect` — *"Seamlessly link any Trading Strategy in ANY programming language to Darwinex liquidity via MetaTrader 4 or 5"*, BSD-3-Clause, 232 sao, lần cuối 2025-05-25, giao tiếp bằng tệp giữa Python và EA [CĐ GitHub <https://github.com/darwinex/dwxconnect>]; chạy cho cả MT4 và MT5, **là mẫu tham khảo tốt cho phương án C** (không phải để dùng nguyên xi — độ trưởng thành vừa phải).
- **Giờ/phiên**: EA có hàm giờ máy chủ/GMT và lịch phiên (điều Python thiếu) [CĐ/SUY LUẬN — tài liệu mql5 bị chặn; cần xác nhận khi đi sâu]; đây là lý do chính để cân nhắc EA mỏng (phương án C).
- **Hạn chế topology (quan trọng)**: Redis của OG nằm ở **10.11.12.8 (mạng riêng)**. VPS của MetaQuotes nằm trên đám mây, **không với tới mạng riêng này** trừ khi mở Redis ra internet (rủi ro bảo mật lớn) hoặc dựng đường hầm — **[SUY LUẬN từ topology, cần xác nhận với người dùng]**. Vì vậy dù EA có chạy được trên VPS MetaQuotes về mặt kỹ thuật, **host Windows riêng trong cùng mạng với Redis là hướng thực tế** cho cả A lẫn B.

## 4. So sánh A (Python) và B (EA) theo tiêu chí của OF

| Tiêu chí | A — Python | B — EA |
|---|---|---|
| Tái dùng mã OF hiện có (config, SQLite state, Discord, log, posman, kiểm thử pytest) | **Rất cao** | Gần như viết lại 100% bằng MQL5 |
| Nhận tín hiệu Redis Pub/Sub | `redis-py` quen thuộc, đã có mẫu trong OF | Tự cài RESP trên socket (2 kết nối: subscribe + lệnh) |
| Sự kiện lệnh/vị thế | polling + lịch sử (file 07) | `OnTradeTransaction` (không đảm bảo thứ tự/đủ) + vẫn cần lịch sử |
| Giờ máy chủ/UTC, lịch phiên | thiếu → phải đo/ước lượng (file 07 §6, file 04 §8) | có API giờ và phiên [CHƯA RÕ chi tiết] |
| Idempotency | magic+comment+SQLite (file 06 §7) | tương tự (cùng `magic`/`comment`); thêm `OnTradeTransaction` |
| Kiểm thử trước khi chạy thật | pytest offline, giả lập SDK | Strategy Tester chủ yếu cho chiến lược, khó giả lập Redis/sự kiện |
| Vận hành 24/7 | cần giữ terminal + Python cùng phiên (file 02) | chỉ cần terminal (EA chạy trong terminal), đơn giản hơn ở điểm này |
| Rủi ro lệch phiên bản | gói ↔ terminal (−5) | không có (EA biên dịch trong terminal) |
| Host | Windows riêng (bắt buộc) | Windows riêng (để với tới Redis riêng), hoặc VPS MetaQuotes nếu Redis public (không khuyến nghị) |
| Mức độ kinh nghiệm hiện có của đội | Python | MQL5 (chưa có) |

## 5. Khuyến nghị sơ bộ [THIẾT KẾ] — chốt ở file 00

1. **Bản thử đầu tiên: phương án A** (Python + gói chính thức) — vì tái dùng tối đa, kiểm thử được, và mọi thiếu sót đã biết đều có cách xử lý hoặc đo được.
2. **Chỉ chuyển sang C (thêm EA mỏng)** nếu thử nghiệm cho thấy: (a) polling lịch sử quá trễ/không ổn định; (b) không đo/ước lượng được offset giờ đáng tin; (c) thiếu lịch phiên gây lệnh bị từ chối nhiều. EA mỏng chỉ xuất: offset giờ server, lịch phiên, sự kiện giao dịch (qua tệp hoặc Redis).
3. **Không chọn B ngay**: chi phí viết lại lớn, và Redis Pub/Sub trong MQL5 chưa có thư viện trưởng thành.
4. **Không dùng D/E/F/G** cho bản thử (lý do ở bảng §1).

## 6. Số liệu bảo trì của các thư viện (lấy 2026-10-02)

| Thư viện | Nguồn | Giấy phép | Sao | Lần đẩy/phát hành cuối |
|---|---|---|---|---|
| `MetaTrader5` (chính thức) | PyPI | MIT | — | **5.0.6231 (2026-09-27)** |
| `dwxconnect` | github.com/darwinex/dwxconnect | BSD-3 | 232 | 2025-05-25 |
| `dwx-zeromq-connector` | github.com/darwinex/dwx-zeromq-connector | BSD-3 | 374 | 2022-05-25 |
| `mql-zmq` | github.com/dingmaotu/mql-zmq | Apache-2.0 | 699 | 2023-12-19 |
| `mt4-server` | github.com/dingmaotu/mt4-server | Apache-2.0 | 180 | 2018-02-12 |
| `mt5linux` | github.com/lucas-campagna/mt5linux; PyPI | MIT | 226 | repo 2026-08-14; PyPI 1.1.1 (2026-08-04) |
| `bbstrader` | github.com/bbalouki/bbstrader; PyPI | MIT | 16 | repo 2026-08-10; PyPI 2.3.0 (2026-06-30) |
| `mt-data-mcp` | github.com/emerzon/mt-data-mcp | MIT | 21 | 2026-09-10 |
| `mt5-httpapi` | github.com/szlaufai/mt5-httpapi | WTFPL | 0 | 2026-09-22 (tạo 2026-07-22) |
| `PyMT5` (DevCartel) | github.com/devcartel/pymt5 | MIT | 148 | 2023-02-02 (v1.4.0, 2022-10-30) |
| `metaapi-cloud-sdk` | PyPI | — | — | 29.1.1 (2025-11-20) |

## 7. Việc cần kiểm chứng (đưa vào file 10)

1. Nếu đi tới phương án C: tên và hành vi chính xác của API giờ/phiên của EA (cần tài liệu mql5 hoặc thử trực tiếp trong MetaEditor).
2. Xác nhận topology mạng với người dùng: host Windows cho OF-MT5 nằm ở đâu, có với tới `10.11.12.8:6379` không (OF10 hiện chạy ở máy cục bộ; OF12 ở VM `10.11.12.12`).
3. Thử chạy một Python script **trong terminal** (tính năng Navigator, file 02 §8) và xem có đáng đánh đổi so với hai tiến trình tách rời.
