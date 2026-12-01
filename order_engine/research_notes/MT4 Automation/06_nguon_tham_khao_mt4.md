# 06 — Nguồn tham khảo cho nghiên cứu MT4 (kèm mức tin cậy)

> Ngày lập: 2026-10-02. Ký hiệu: **[DOC]** tài liệu chính thức MetaQuotes/nhà cung cấp, bản thô đã đọc bằng PowerShell; **[CĐ]** cộng đồng; **(tóm tắt)** = chỉ đọc qua bản tóm tắt của công cụ tìm kiếm/WebFetch (mql5.com trả HTTP 403 cho truy cập tự động; không vượt rào).

## A. Tài liệu chính thức MT4 / MQL4 (đã đọc bản thô)

| URL | Dùng cho | Mức |
|---|---|---|
| <https://docs.mql4.com/> | danh sách chương trình MQL4, sự kiện EA | [DOC] |
| <https://docs.mql4.com/trading/ordersend> | tham số `OrderSend`, lỗi 129/130/138/147/148, comment/magic | [DOC] |
| <https://docs.mql4.com/trading/orderselect>, `/ordermodify`, `/orderclose`, `/orderdelete`, `/ordercomment`, `/ordermagicnumber`, `/orderexpiration`, `/ordershistorytotal` | mô hình lệnh, pool trading/history | [DOC] |
| <https://docs.mql4.com/constants/tradingconstants/orderproperties> | `OP_BUY…OP_SELLSTOP` | [DOC] |
| <https://docs.mql4.com/constants/environment_state/marketinfoconstants> | `MarketInfo` `MODE_*`, thuộc tính symbol (kể cả "Not supported") | [DOC] |
| <https://docs.mql4.com/constants/errorswarnings/errorcodes> | bảng lỗi (128–150, 4105–4112, …) | [DOC] |
| <https://docs.mql4.com/common/webrequest> | `WebRequest` (đồng bộ, EA/script, URL cho phép) | [DOC] |
| <https://docs.mql4.com/check/istradeallowed>, `/istradecontextbusy` | quyền giao dịch, luồng giao dịch chung | [DOC] |
| <https://docs.mql4.com/dateandtime/timecurrent>, `/timegmt`, `/timegmtoffset`, `/timedaylightsavings`, và chỉ mục `/dateandtime` | giờ server vs GMT từ đồng hồ máy | [DOC] |
| <https://docs.mql4.com/account> | hàm tài khoản (`AccountFreeMarginCheck`, …) | [DOC] |
| <https://docs.mql4.com/network/socketcreate> | **HTTP 404** (không có socket trong MQL4) | [DOC — bằng chứng âm] |
| <https://www.metatrader4.com/en/trading-platform/help> | giới thiệu terminal (Windows 10/11), mục "MetaTrader 4 API" thuộc *For Brokers* | [DOC] |
| <https://www.metatrader4.com/en/trading-platform/help/service/start_conf_file> | file cấu hình khi khởi động | [DOC] |
| <https://www.metatrader4.com/en/trading-platform/help/userguide/start_comm> | cấu trúc dữ liệu, portable, hai bản không cùng thư mục | [DOC] |
| <https://www.metatrader4.com/en/trading-platform/help/userguide/liveupdate> | cập nhật tự động không tắt được | [DOC] |
| <https://www.metatrader4.com/en/trading-platform/help/setup/setup_experts>, `/autotrading/experts/experts_setup` | tuỳ chọn EA (Allow Auto Trading, DLL, WebRequest) | [DOC] |
| <https://www.metatrader4.com/en/trading-platform/help/virtual_hosting/virtual_hosting_migration> | VPS: DLL cấm, script không chuyển | [DOC] |
| <https://ftmo.com/en/trading-platforms/> | FTMO cung cấp MT4, MT5, cTrader, TradingView | [DOC] (đã đọc qua WebFetch trước đó) |

## B. Cộng đồng / bên thứ ba

| URL | Dùng cho | Mức |
|---|---|---|
| <https://github.com/darwinex/dwxconnect> (README thô + GitHub API) | cầu nối Python↔MT4/MT5 bằng tệp; BSD-3; 232 sao; đẩy cuối 2025-05-25 | [CĐ] đọc bản thô |
| <https://github.com/dingmaotu/mql-zmq>, <https://github.com/darwinex/dwx-zeromq-connector>, <https://github.com/dingmaotu/mt4-server> | ZeroMQ/Redis-server trong MT4 (cũ) | [CĐ] số liệu GitHub API |
| <https://pypi.org/project/metaapi-cloud-sdk/> | MetaApi (đám mây, MT4+MT5) | [CĐ] PyPI |
| <https://financefeeds.com/metatrader-4s-imminent-discontinuation-ambiguity-fallout-researched/> | MetaQuotes ngừng cấp license MT4 mới từ 2022-01-12 | [CĐ] (tóm tắt) |
| <https://forum.mql4.com/4483>, <https://forum.mql4.com/73482>, <https://mql5.com/en/forum/157353/3806374> | comment ≤31 ký tự, server đổi phần cuối | [CĐ] (tóm tắt) |
| <https://forum.mql4.com/62765>, <https://mql5.com/en/forum/159488> | đóng một phần → ticket mới, comment "from #" | [CĐ] (tóm tắt) |
| <https://www.mql5.com/en/forum/175172/4275318>, <https://forum.mql4.com/8816> | ECN/market execution: SL/TP phải đặt sau bằng `OrderModify` | [CĐ] (tóm tắt) |
| <https://forum.mql4.com/64360/page2>, <https://forum.mql4.com/13704/page3>, <https://forum.mql4.com/59734>, <https://www.mql5.com/en/forum/242198/7311558>, <https://www.mql5.com/en/forum/113276/3096914>, <https://www.mql5.com/en/blogs/post/772571> | bẫy `MODE_TICKVALUE`, công thức `lossPerLot` | [CĐ] (tóm tắt) |
| <https://www.coretechnologies.com/products/AlwaysUp/Apps/InstallMetaTrader5WindowsService.html> | chạy terminal như dịch vụ (trang cho MT5) | [CĐ] (tóm tắt) |
