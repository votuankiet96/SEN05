# 11 — Nguồn tham khảo cho nghiên cứu MT5 (kèm mức tin cậy và cách đã đọc)

> Ngày lập: 2026-10-02. **[BẢN THÔ]** = đã tải trực tiếp (PowerShell/GitHub API/PyPI) và đọc nguyên văn; **[TÓM TẮT]** = chỉ đọc qua bản tóm tắt của công cụ (WebFetch/WebSearch) vì mql5.com trả HTTP 403 cho truy cập tự động — **không vượt rào**, nên mọi khẳng định dựa vào các trang này đều được gắn nhãn thấp hơn ở file con. **[ĐO]** = tôi đo trực tiếp trên gói phát hành, không terminal, không mạng.

## A. Chính thức (MetaQuotes)

| URL | Dùng cho | Cách đọc |
|---|---|---|
| gói `MetaTrader5 5.0.6231` (wheel `win_amd64`, SHA256 khớp PyPI) <https://pypi.org/pypi/MetaTrader5/json> | bề mặt hàm, hằng số, mã lỗi, quy tắc tham số (M5-01, M5-06) | [BẢN THÔ] + [ĐO] |
| <https://www.metatrader5.com/en/terminal/help/trading/general_concept> | order/deal/position, netting/hedging, loại lệnh chờ, kế thừa SL/TP, trạng thái lệnh, kiểu thực thi, kiểu khớp | [BẢN THÔ] |
| <https://www.metatrader5.com/en/terminal/help/trading/performing_deals> | đặt lệnh chờ, hết hạn, comment ≤31, lịch sử tài khoản, thời gian theo server | [BẢN THÔ] |
| <https://www.metatrader5.com/en/terminal/help/trading/market_watch> | đặc tả symbol (stops level, volume limit, loại lệnh GTC/DAILY, phiên) | [BẢN THÔ] |
| <https://www.metatrader5.com/en/terminal/help/trading_advanced/margin_forex> | công thức ký quỹ, quy đổi sang tiền tài khoản, ký quỹ khi hedging | [BẢN THÔ] |
| <https://www.metatrader5.com/en/terminal/help/algotrading/trade_robots_indicators> | AutoTrading, tuỳ chọn Python API, Python script trong terminal, Services | [BẢN THÔ] |
| <https://www.metatrader5.com/en/terminal/help/start_advanced/start> (+ `/structure`, `/autoupdate`, `/otp`, `/extended_authorization`) | dòng lệnh, file cấu hình, portable, thư mục dữ liệu, cập nhật tự động, OTP, chứng chỉ | [BẢN THÔ] |
| <https://www.metatrader5.com/en/terminal/help/virtual_hosting> (+ `/virtual_hosting_migration`, `/virtual_hosting_terminal`) | VPS MetaQuotes: DLL cấm, script không chuyển, OTP không dùng được | [BẢN THÔ] |
| <https://www.metatrader5.com/en/releasenotes/terminal/1325> | chọn hedging khi mở tài khoản; vị thế ở cấp tài khoản | [TÓM TẮT] |
| <https://www.mql5.com/en/docs/constants/environment_state/marketinfoconstants> | mặt nạ `SYMBOL_FILLING/EXPIRATION/ORDER_MODE`, công thức lợi nhuận theo kiểu tính | [TÓM TẮT] (WebFetch thành công trước đó) |
| <https://www.mql5.com/en/docs/constants/errorswarnings/enum_trade_return_codes> | bảng `retcode` | [TÓM TẮT] (file 01 §8) |
| <https://www.mql5.com/en/articles/2555> | stops level, freeze level, volume, ký quỹ | [TÓM TẮT] (WebFetch thành công trước đó) |
| <https://www.mql5.com/en/docs/python_metatrader5/mt5ordercalcprofit_py>, `/mt5ordercheck_py`, `/mt5historydealsget_py`, `/mt5historyordersget_py`, <https://www.mql5.com/en/book/automation/experts/experts_execution_filling>, `/experts_ontradetransaction`, <https://www.mql5.com/en/book/advanced/python/python_history_deals>, <https://www.mql5.com/en/docs/network/socketsend> | chữ ký/ý nghĩa hàm, filling cho lệnh chờ, `OnTradeTransaction`, socket | [TÓM TẮT] |
| docs.mql4.com (nhiều trang, xem `MT4 Automation\06_nguon_tham_khao_mt4.md`) | bằng chứng gián tiếp cho lệnh chờ/stops level (MT4) | [BẢN THÔ] |

## B. Cộng đồng / bên thứ ba

| URL | Dùng cho | Cách đọc |
|---|---|---|
| <https://github.com/szlaufai/mt5-httpapi> | không thread-safe, wedge, RAM, múi giờ broker, multi-terminal portable | [BẢN THÔ] README |
| <https://github.com/emerzon/mt-data-mcp/blob/main/docs/TIMESTAMPS.md> | epoch UTC vs epoch giờ-server, DST fold | [BẢN THÔ] |
| <https://github.com/sohrabinia/YarTrader/pull/321> | `-10003` khi service Session 0 và terminal ở phiên tương tác | [TÓM TẮT] |
| <https://github.com/darwinex/dwxconnect> (README) và GitHub API cho các repo ở M5-09 §6 | cầu nối tệp, số liệu bảo trì | [BẢN THÔ] |
| <https://pypi.org/pypi/mt5linux/json>, `/bbstrader/json`, `/metaapi-cloud-sdk/json` | số liệu phát hành | [BẢN THÔ] |
| <https://www.mql5.com/en/forum/515951> (*MetaQuotes-Demo build 6182: Python timestamps appear 3 hours ahead of UTC*, 2026-09-10), <https://www.mql5.com/en/forum/369602>, `/375461`, `/462107`, `/485630`, `/497637`, `/472828`, `/516531`, `/516958` | thời gian Python lệch UTC | [TÓM TẮT] |
| <https://www.mql5.com/en/forum/464502>, `/459175`, `/327108` | `POSITION_IDENTIFIER` vs `POSITION_TICKET`, liên hệ lệnh–deal–vị thế | [TÓM TẮT] |
| <https://www.mql5.com/en/forum/439319> (+ `/45109291`), `/487298`, `/474348`, `/441959`, `/460784`, `/blogs/post/772571`, `/blogs/post/774187` | `order_calc_profit` và tick value | [TÓM TẮT] |
| <https://www.mql5.com/en/forum/278174>, `/445490`, `/440517`, `/479007` | lỗi `10015/10016` với lệnh STOP | [TÓM TẮT] |
| <https://www.mql5.com/en/forum/454011>, `/469195` | thứ tự deal/order; độ trễ `history_deals_get` | [TÓM TẮT] (chỉ tiêu đề/tóm tắt) |
| <https://www.mql5.com/en/forum/517169>, `/428075`, <https://mql5.com/en/job/211247> | `IPC timeout (-10005)` | [TÓM TẮT] (chỉ tiêu đề) |
| <https://www.mql5.com/en/forum/413668/37280938>, `/349124`, `/476159`, `/43794`, `/164549` | `OnTradeTransaction`, socket, `expiration` theo giờ server | [TÓM TẮT] |
| <https://gitlab.com/psyb0t/mt5-httpapi/-/tags/v4.3.1> | hành vi nhận tham số ở bản 5.0.5735 | [TÓM TẮT]; không tái hiện trên 5.0.6231 [ĐO] |
| <https://pymt5.readthedocs.io/en/latest/python_api_detailed_comparison.html> | các hàm của gói chính thức là đồng bộ | [TÓM TẮT] |
| <https://valebyte.com/en/guides/metatrader-5-on-a-windows-vps-install-autostart-and-latency-to-broker/>, <https://www.coretechnologies.com/products/AlwaysUp/Apps/InstallMetaTrader5WindowsService.html> | auto-start, RDP disconnect vs sign out, chạy như dịch vụ Session 0 | [TÓM TẮT] |
| <https://pineify.app/mql5-error/10024> | `10024` do broker quyết định | [TÓM TẮT] |
| <https://alfatactix.com/academy/mql5-ea/mt5-error-10016-invalid-stops> | `10016` (đã mở lại: **không** chứa công thức khoảng cách lệnh chờ) | [TÓM TẮT] |
| <https://FXPro.com/press-releases/fxpro-launches-new-mt5-account-types> | FxPro có MT5 hedging/netting | **chỉ tiêu đề qua tìm kiếm** — kết nối bị đóng khi mở; chi tiết [CHƯA RÕ] |

## C. FTMO (nếu chọn làm broker thử)

| URL | Nội dung | Cách đọc |
|---|---|---|
| <https://ftmo.oanda.com/blog/trading-updates/trading-update-jan-28-2026/> | tài khoản mới sau 2026-01-30 là Hedging; tài khoản cũ chuyển 2026-02-13; bỏ FIFO; giờ MetaTrader GMT+2 | [TÓM TẮT] (WebFetch trước đó) |
| <https://ftmo.com/en/faq/which-instruments-can-i-trade-and-what-strategies-am-i-allowed-to-use/> | EA được phép; 200 lệnh/2000 vị thế mỗi ngày; hyperactivity | [TÓM TẮT] |
| <https://ftmo.com/en/trading-platforms/> | MT4, MT5, cTrader, TradingView | [TÓM TẮT] |

## D. Đã thử nhưng KHÔNG đọc được (HTTP 403/404/đóng kết nối) — ghi lại để không ai tưởng đã kiểm

- mql5.com: trang tài liệu `docs.mql5.com/...`, diễn đàn, sách, bài viết khi dùng WebFetch/PowerShell → 403 (nhiều lần). Không dùng web.archive.org (công cụ không cho phép) và không giả danh trình duyệt để vượt chặn.
- `https://FXPro.com/press-releases/...` (đóng kết nối), `https://ftmo.com/en/trading-platforms/` ở lần thử thứ hai (đóng kết nối; nội dung lần đầu đã có).
- Các đường dẫn đoán sai trên metatrader5.com (`trading_advanced/order_types`, `/pending_order`, `/trading/positions`, …) → 404; đã lấy lại bằng chỉ mục thật.
