# MT4 Automation — tổng quan và kết luận (research, CHƯA code)

> Ngày nghiên cứu: 2026-10-02. Người dùng yêu cầu: *"Hãy tìm luôn mt4 nhé"* — song song với nghiên cứu MT5 (thư mục `..\MT5 Open API\`). Mục tiêu: có đủ nền tảng để quyết định **có nên dựng OF trên MT4 hay không** và nếu có thì bằng đường nào.
> Nhãn mức tin cậy: **[DOC]** tài liệu chính thức MetaQuotes (docs.mql4.com và metatrader4.com help — đã lấy bản thô bằng PowerShell, không qua tóm tắt); **[CĐ]** cộng đồng (diễn đàn mql4/mql5, GitHub, bài báo ngành — kèm URL; mql5.com chặn truy cập tự động nên nhiều thread chỉ đọc được tiêu đề/tóm tắt tìm kiếm); **[SUY LUẬN]**; **[CHƯA RÕ]**; **[THIẾT KẾ]** đề xuất của tôi.

## Các file trong thư mục này

| File | Nội dung |
|---|---|
| `01_mt4_cac_duong_tu_dong_hoa_va_cau_noi_python_redis.md` | Các đường tự động hoá MT4 (EA MQL4, cầu nối Python), cách nối Redis, bảng ánh xạ module OF → MT4 |
| `02_mt4_mo_hinh_lenh_mql4_dinh_danh_loi_lich_su.md` | Mô hình lệnh MQL4, định danh (ticket/magic/comment), mã lỗi, lịch sử, thời gian, sự kiện |
| `03_mt4_tinh_lot_quy_doi_tien_te.md` | Tính lot theo % rủi ro, `MarketInfo`, quy đổi tiền tệ, các bẫy |
| `04_mt4_van_hanh_24_7_cap_nhat_dang_nhap_vps.md` | Khởi động không người, cập nhật, VPS MetaQuotes, phiên Windows |
| `05_so_sanh_mt4_vs_mt5_va_khuyen_nghi.md` | Bảng so sánh với MT5 và khuyến nghị |
| `06_nguon_tham_khao_mt4.md` | Danh sách nguồn kèm mức tin cậy |

## Kết luận chính (mỗi dòng đều có bằng chứng ở file con)

1. **Không có API Python chính thức cho MT4 ở phía người dùng.** Gói `MetaTrader5` trên PyPI mô tả đúng là *"API Connector to MetaTrader 5 Terminal"* [GÓI, đã đọc METADATA]; trang trợ giúp MT4 chỉ có mục "MetaTrader 4 API" nằm dưới *For Brokers* (API phía máy chủ của broker) [DOC] <https://www.metatrader4.com/en/trading-platform/help>. Mọi tự động hoá phía trader đi qua **EA/script MQL4** (và các cầu nối bên thứ ba).
2. **MQL4 không có hàm socket.** Danh sách *Common Functions* chính thức chỉ gồm `WebRequest`, `SendFTP`, `SendMail`, `SendNotification`, … (không có `Socket*`), và đường dẫn `docs.mql4.com/network` không tồn tại (HTTP 404) [DOC, đã kiểm ngày 2026-10-02]. → EA MQL4 **không thể nối Redis bằng TCP trực tiếp**.
3. **`WebRequest` (HTTP/HTTPS) là kênh mạng duy nhất** của EA, và nó **đồng bộ** (chặn luồng của EA), chỉ gọi được từ EA/script, URL phải khai trong *Options → Expert Advisors*, không chạy trong Strategy Tester [DOC <https://docs.mql4.com/common/webrequest>].
4. **Không có sự kiện đẩy cho giao dịch**: EA MQL4 chạy theo sự kiện khởi tạo/kết thúc, tick mới, timer, độ sâu thị trường, biểu đồ và sự kiện tuỳ chỉnh [DOC <https://docs.mql4.com/>] → theo dõi lệnh = quét `OrdersTotal()` và lịch sử.
5. **Lịch sử đóng lệnh phụ thuộc cài đặt tab "Account history"** của terminal [DOC <https://docs.mql4.com/trading/ordershistorytotal>]; và danh sách có cả các dòng nạp/rút tiền [CĐ].
6. **Định danh yếu hơn MT5**: `magic` là `int` (32-bit) [DOC]; `comment` chỉ khoảng 31 ký tự và *"Last part of the comment may be changed by server"* [DOC <https://docs.mql4.com/trading/ordersend>]; khi đóng một phần lệnh, phần còn lại thành **ticket mới** và comment đổi thành "from #…" [CĐ].
7. **Một luồng giao dịch chung** trong terminal: `IsTradeContextBusy()` — *"true if a thread for trading is occupied by another Expert Advisor"*; lỗi `146` [DOC].
8. **Rủi ro nền tảng**: MetaQuotes ngừng cấp license MT4 mới cho broker từ 2022-01-12 (chỉ bảo trì/vá lỗi) [CĐ: <https://financefeeds.com/metatrader-4s-imminent-discontinuation-ambiguity-fallout-researched/>]. Terminal MT4 chạy trên Windows 10/11 [DOC <https://www.metatrader4.com/en/trading-platform/help>]. FTMO vẫn cung cấp cả MT4 lẫn MT5 [DOC <https://ftmo.com/en/trading-platforms/>].
9. **Cầu nối Python↔MT4 đang có**: DWX Connect (giao tiếp bằng **tệp** giữa Python và một EA, BSD-3, 232 sao, đẩy lần cuối 2025-05-25, dùng cho cả MT4/MT5), cầu nối ZeroMQ qua DLL (đã cũ: 2022–2023), dịch vụ đám mây MetaApi (bên thứ ba giữ mật khẩu).
10. **Khuyến nghị sơ bộ [THIẾT KẾ]**: MT4 chỉ nên dùng khi **bắt buộc** (broker/tài khoản chỉ có MT4). Nếu buộc phải dùng, kiến trúc khả thi duy nhất không viết lại toàn bộ là **Python (Redis + logic + sizing + Discord) + một EA MQL4 mỏng làm bộ thực thi, nói chuyện bằng tệp** (mô hình DWX Connect). MT5 vượt trội ở mọi tiêu chí quan trọng của OF (API Python chính thức, `order_check`/`order_calc_profit`, lịch sử có cấu trúc, định danh 64-bit) — chi tiết ở file 05.

## Việc chưa làm được (và vì sao)

- Chưa thử gì trên terminal MT4 thật (không cài MT4 trên máy production, chưa có tài khoản demo MT4 do người dùng chọn).
- Không đọc được nội dung đầy đủ các thread mql5.com (HTTP 403 với công cụ tự động); mọi trích dẫn từ đó đều ghi rõ là qua tóm tắt tìm kiếm.
