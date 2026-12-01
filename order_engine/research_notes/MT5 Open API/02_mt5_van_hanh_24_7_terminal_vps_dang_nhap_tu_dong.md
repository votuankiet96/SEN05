# 02 — MT5: vận hành 24/7 — terminal, phiên Windows, đăng nhập tự động, cập nhật, VPS

> Ngày nghiên cứu: 2026-10-02. **Chưa code, chưa cài MT5 lên máy nào.** Nhãn: **[DOC]** trang trợ giúp chính thức của MetaQuotes (metatrader5.com, đã lấy bản thô); **[GÓI]** đọc/đo trên gói `MetaTrader5 5.0.6231`; **[CĐ]** cộng đồng/nhà cung cấp (có URL); **[SUY LUẬN]**; **[CHƯA RÕ]** phải thử trên demo; **[THIẾT KẾ]** đề xuất của tôi.

## 1. Mô hình chạy: cái gì phải chạy cùng nhau

Một OF-MT5 (nhánh Python) cần **hai tiến trình cùng một máy Windows, cùng một phiên đăng nhập**:

1. `terminal64.exe` (terminal MT5 của đúng tài khoản), và
2. tiến trình Python (OF) dùng gói `MetaTrader5` để gọi vào terminal đó (file 01 §2: IPC qua named pipe, không có kết nối mạng tới broker từ Python).

Hệ quả vận hành (khác OF-cTrader, vốn chỉ là một process Python tự nối TCP tới cTrader):
- Phải **giữ terminal sống** + **giữ Python sống** + **giữ cả hai trong cùng phiên**; một trong hai chết là OF mù/điếc.
- Mô hình "1 tiến trình/1 tài khoản" của OF hiện tại giữ nguyên, nhưng mỗi tài khoản cần **một terminal riêng ở thư mục cài riêng**: *"Two copies of the platform cannot run from the same directory. If you need to run multiple copies at the same time, install the appropriate number of programs in different directories."* — [DOC] <https://www.metatrader5.com/en/terminal/help/start_advanced/start>. Gói Python là singleton theo tiến trình (file 01 §2) nên mỗi terminal gắn đúng một tiến trình OF.

## 2. Điều kiện để Python được phép giao dịch (hai công tắc, phải kiểm lúc khởi động)

[DOC] <https://www.metatrader5.com/en/terminal/help/algotrading/trade_robots_indicators>:
- **Nút AutoTrading** (toolbar) / *Options → Expert Advisors → Allow Auto Trading*: *"If you turn it off, automated trading is disabled for all Expert Advisors"*. Ở API, trạng thái này thấy qua `terminal_info().trade_allowed` [GÓI: trường có trong `TerminalInfo`]; khi tắt, `order_send` trả `retcode 10027 CLIENT_DISABLES_AT` và gói có mã lỗi riêng `-8 RES_E_AUTO_TRADING_DISABLED` [GÓI].
- **Tuỳ chọn "Disable automatic trading through the external Python API"** (Options → Expert Advisors): tài liệu nêu hai câu **dễ gây hiểu lầm khi đứng riêng**: *"…this possibility is disabled by default for security reasons. You should explicitly enable auto trading by ticking off this option."* và (cuối trang) *"Python scripts can only perform trading operations when this option is disabled."* → Theo câu cuối: **ô này phải BỎ TICK** để Python giao dịch được. Trạng thái thấy qua `terminal_info().tradeapi_disabled` [GÓI: trường có trong `TerminalInfo`]. Cùng câu "disabled by default… ticking off this option" xuất hiện nguyên văn ở trang *Settings → Expert Advisors* [DOC <https://www.metatrader5.com/en/terminal/help/startworking/settings>] — tức **chính tài liệu tự mâu thuẫn về giá trị mặc định** (tên ô là "Disable…", nhưng câu mô tả bảo phải "bật" để cho phép). **[CHƯA RÕ] giá trị mặc định thực tế của ô này trên bản terminal hiện hành — kiểm trên demo (E1).**
- Các ô liên quan khác [DOC]: *Disable automated trading when switching accounts / profiles / chart symbols or period* — bảo vệ khi đổi tài khoản/profile; đáng biết vì đổi tài khoản trong terminal sẽ **tắt giao dịch tự động** (nguồn gây "lệnh đột nhiên bị 10027 sau khi ai đó đăng nhập tài khoản khác").
- **[THIẾT KẾ]** Lúc khởi động OF phải kiểm `terminal_info()`: `connected`, `trade_allowed`, `tradeapi_disabled`, `build` và `account_info()` (`login`, `server`, `trade_allowed`, `trade_expert`, `margin_mode`); sai bất kỳ điều kiện nào → không đặt lệnh + báo Discord (tương đương `STARTUP_FAILED`).

## 3. Cách khởi động terminal không cần người (dòng lệnh + file cấu hình) — [DOC] trang `start`

Các khoá dòng lệnh: `/login:<số>`, `/config:<file.ini>`, `/profile:<tên>`, `/portable`. File cấu hình tuỳ biến được dùng ở chế độ chỉ-đọc. Các khối quan trọng:
- `[Common]`: `Login`, `Server` (địa chỉ:cổng), `Password`, `CertPassword` (khi server bật xác thực mở rộng), `KeepPrivate`, proxy (`ProxyEnable/Type/Address/Login/Password`).
- `[Experts]`: `AllowLiveTrading` (bật/tắt giao dịch tự động bằng EA), `AllowDllImport`, `Enabled`, `Account`, `Profile`.
- `[StartUp]`: `Expert` / `Script` + `Symbol` + `Period` + `Template` + `ExpertParameters` — mở sẵn một biểu đồ và chạy EA/script khi khởi động; `ShutdownTerminal` chỉ dùng cho script.
- Gói Python tự khởi động terminal nếu cần: `initialize(path, login, password, server, timeout, portable)` — *"If required, the MetaTrader 5 terminal is launched to establish connection when executing the initialize() call"* (file 01 §2). Lưu ý các **tham số `login/password/server` của `initialize()` truyền mật khẩu lúc chạy** — hợp với quy tắc của dự án (bí mật nằm trong biến môi trường/tệp bị loại khỏi repo, không ghi vào tài liệu).
- **Chế độ chính vs portable.** Cài vào *Program Files* thì chạy ở "main mode" (dữ liệu nằm ở `C:\Users\<user>\AppData\Roaming\MetaQuotes\Terminal\<instance_id>\`; `instance_id` sinh từ đường dẫn cài); main mode cũng được dùng khi UAC bật hoặc khi kết nối qua RDP. Portable (`/portable`) lưu mọi thứ ngay trong thư mục cài; điều kiện: nếu cài trong *Program Files* thì người dùng phải là admin **và UAC tắt**; nếu cài thư mục khác thì cần quyền ghi vào thư mục đó. [DOC start]. **[THIẾT KẾ]** cài mỗi terminal vào thư mục riêng ngoài *Program Files* (ví dụ `D:\MT5\acc1`) và chạy `/portable` — để mỗi tài khoản có dữ liệu/nhật ký/cấu hình tách biệt, dễ sao lưu và dễ xoá sạch.

## 4. Cập nhật tự động — rủi ro số 1 của vận hành lâu dài

[DOC] <https://www.metatrader5.com/en/terminal/help/start_advanced/autoupdate>:
- *"A system of automatic updates is built into the platform… This system can not be deactivated."*
- Khi kết nối server giao dịch, hệ thống kiểm tra và **tải bản mới ở nền**; sau đó hiện hộp thoại **Restart** (đóng, cập nhật, mở lại) hoặc **Later** (*"the platform is updated automatically later with the next start"*). Cập nhật lỗi thì thử lại sau 1 giờ. Nếu bật UAC, hộp thoại xin quyền xuất hiện khi cập nhật.
- Gói pip chỉ đổi khi ta nâng; lõi có thông báo `Terminal: Incompatible versions, please install the latest version of Terminal and Python module` (`last_error` −5) [GÓI, file 01]. Số hiệu gói `5.0.NNNN` có vẻ trùng số build terminal [SUY LUẬN].
- **Kịch bản rủi ro [SUY LUẬN từ hai tài liệu trên]:** terminal tải bản mới → vào lần khởi động kế tiếp (do OF/ai đó khởi động lại terminal, hoặc máy khởi động lại) terminal lên build mới → gói pip cũ báo −5 → OF không `initialize()` được. Ngược lại nâng gói trước khi terminal lên bản mới cũng có thể lệch.
- **[THIẾT KẾ] Quy trình đề xuất:** (a) ghi `version()` và `__version__` mỗi lần khởi động; (b) có cảnh báo Discord ngay khi `initialize()` trả lỗi −5; (c) có cửa sổ bảo trì định kỳ: cập nhật terminal trên DEMO trước, chạy thử, rồi nâng gói pip và terminal ở môi trường thật đồng bộ; (d) chặn tự khởi động lại ngoài giờ bảo trì để không lên build mới trong lúc không ai theo dõi — **[CHƯA RÕ] cách thực tế chặn terminal tự thoát/cài bản mới; tài liệu nói rõ không tắt được cập nhật, nên chỉ có thể kiểm soát thời điểm khởi động lại.**

## 5. Phiên Windows (điểm dễ vỡ nhất khi chuyển từ OF-cTrader)

OF-cTrader hiện chạy bằng **Scheduled Task** không cần phiên tương tác. Với MT5 thì:
- Terminal là ứng dụng GUI. Tiến trình Python và terminal phải ở **cùng một "IPC domain"**. Bằng chứng cộng đồng: dự án YarTrader chạy bot bằng NSSM dưới **LocalSystem (Session 0)** còn terminal chạy trong **phiên Administrator tương tác (Session 2)** → *"A real LocalSystem reproduction using the same venv returned MT5 error -10003 / terminal not found"*; họ phải viết một "Session Agent" cầu nối. [CĐ] <https://github.com/sohrabinia/YarTrader/pull/321>. Phù hợp với việc gói trả `(-10003, 'IPC initialize failed, MetaTrader 5 x64 not found')` khi không tìm thấy terminal (đo offline [GÓI]).
- Cách đúng theo cộng đồng/nhà cung cấp VPS: **đăng nhập tự động một tài khoản Windows → Scheduled Task "At log on" (chạy khi người dùng đã đăng nhập) khởi động terminal rồi OF** trong **cùng phiên đó**. Với RDP: *không bấm "Sign out"*, chỉ ngắt kết nối (disconnect) để phiên và chương trình tiếp tục chạy. [CĐ] <https://valebyte.com/en/guides/metatrader-5-on-a-windows-vps-install-autostart-and-latency-to-broker/>. **[CHƯA RÕ] chính sách "kết thúc phiên bị ngắt kết nối sau X phút" (Group Policy) trên Windows Server 2022 phải kiểm tra trên máy dùng thật.**
- Cách thay thế: chạy terminal như dịch vụ Windows (Session 0, không giao diện) bằng AlwaysUp/NSSM — [CĐ] <https://www.coretechnologies.com/products/AlwaysUp/Apps/InstallMetaTrader5WindowsService.html>: *"When MT5 runs as a service, it will be running invisibly in the isolated Session 0"*. Lúc đó **chính tiến trình Python cũng phải ở Session 0** (cùng dịch vụ/cùng miền), không được trộn Session 0 với phiên tương tác [CĐ + GÓI]. **[CHƯA RÕ] có chạy ổn định với tài khoản cụ thể và build hiện tại không** — chưa có bằng chứng trực tiếp từ MetaQuotes.
- Kết luận **[THIẾT KẾ]**: phương án A (đăng nhập tự động + Task "At log on" cho cả terminal lẫn OF) là ứng viên mặc định; phương án B (dịch vụ Session 0 cho cả hai) chỉ thử sau khi A chạy được. Cả hai cần máy có thể giữ một phiên đăng nhập liên tục (không phải máy dùng chung với người thao tác bằng RDP "Sign out").

## 6. Xác thực: những tài khoản KHÔNG tự động hoá được

- **2FA/TOTP**: *"A one-time password will be required for each connection to the account. Each OTP is valid for 30 seconds."* [DOC] <https://www.metatrader5.com/en/terminal/help/start_advanced/otp>. Mỗi lần kết nối lại (kể cả sau mất mạng) có thể cần OTP → **tài khoản bật OTP bắt buộc không dùng được cho robot chạy không người trông**. Chính MetaQuotes viết: *"Accounts with one-time password authentication cannot be used on a VPS."* [DOC] <https://www.metatrader5.com/en/terminal/help/virtual_hosting/virtual_hosting_migration>.
- **Xác thực mở rộng (chứng chỉ SSL)**: khi server bật, mỗi lần kết nối cần mật khẩu chứng chỉ (`CertPassword` trong `[Common]`; file `.pfx` ở `config/certificates/`). Chứng chỉ **không cần** khi đăng nhập bằng *investor password* [DOC] <https://www.metatrader5.com/en/terminal/help/start_advanced/extended_authorization>. Khi chứng chỉ chưa được xác nhận chỉ vào được chế độ investor (không giao dịch).
- **[THIẾT KẾ]** Điều kiện chọn broker/tài khoản: không OTP bắt buộc; nếu có xác thực mở rộng thì phải lưu được mật khẩu chứng chỉ vào cấu hình khởi động. Mật khẩu *investor* (chỉ đọc) có thể dùng cho một tiến trình giám sát chỉ đọc (không giao dịch).

## 7. Virtual Hosting của MetaQuotes: KHÔNG chạy được nhánh Python

[DOC] <https://www.metatrader5.com/en/terminal/help/virtual_hosting/virtual_hosting_migration> và <…/virtual_hosting_terminal>:
- Chỉ **chuyển** biểu đồ, EA, chỉ báo, cấu hình tín hiệu; *"Scripts cannot be moved during migration"*; *"DLL calls are completely forbidden in the virtual platform"*; biểu đồ có timeframe/symbol không chuẩn không được chuyển; *"Automated trading is always allowed in the virtual platform"*.
- Máy ảo chỉ lưu và chạy **chính terminal** cùng EA/chỉ báo; không có cơ chế chạy tiến trình Python bên ngoài [SUY LUẬN từ phạm vi những gì được "migrate"; tài liệu không liệt kê Python vì nó nằm ngoài terminal].
- → **Nhánh Python không thể dùng VPS của MetaQuotes.** Cần Windows host riêng (VM/VPS tự quản) — đúng với tình huống đang có (OF10 là máy cục bộ, OF12 là VM).
- Nhánh EA (MQL5) thì chạy được trên VPS MetaQuotes nếu thoả hạn chế (không DLL, mọi `WebRequest/Socket` phải khai địa chỉ cho phép — xem file 09).

## 8. Chạy Python script *bên trong* terminal (tính năng chính thức, cần tìm hiểu thêm)

[DOC] <https://www.metatrader5.com/en/terminal/help/algotrading/trade_robots_indicators> (mục *Python scripts*): *"Python scripts can be launched directly on platform charts, similarly to regular MQL5 programs. These scripts are marked with special icons in the Navigator… Script messages are displayed under the Toolbox \ Experts section… To stop a script with a looped execution, remove it from the chart."* và *"Python scripts can only perform trading operations when [the Python API restriction] option is disabled."*
- Nếu terminal tự khôi phục script gắn trên biểu đồ khi khởi động (như EA), thì đây là cách **buộc vòng đời Python vào vòng đời terminal** (một thành phần thay vì hai). **[CHƯA RÕ]**: có khôi phục tự động không, Python lấy từ môi trường nào, có chạy được không cần phiên tương tác. Cần tra thêm ghi chú phát hành (release notes) và thử trên demo — ghi vào file 10.

## 9. Giám sát sức khoẻ (để OF tự phát hiện sự cố)

[GÓI] trường: `terminal_info().connected` (kết nối server broker), `.ping_last`, `.trade_allowed`, `.tradeapi_disabled`, `.build`; `account_info()` (None khi chưa kết nối [CHƯA RÕ]); `symbol_info_tick(symbol).time` (độ tươi của giá). Gói đã nói kết nối lại broker là tự động ở terminal [CĐ, file 01]. **[THIẾT KẾ]** vòng giám sát mỗi N giây: `connected` (false kéo dài → báo), tuổi tick của symbol đang theo dõi (ngoài giờ giao dịch tick đứng là bình thường → cần lịch phiên, xem file 04), `ping_last`, và nhịp heartbeat của chính OF lên Discord.
Nhật ký: nhật ký nền tảng ở `<data>\Logs\yyyymmdd.log` (mỗi ngày một file) và nhật ký EA ở `<data>\MQL5\Logs\yyyymmdd.log`; `<data>` là `…\AppData\Roaming\MetaQuotes\Terminal\<id>` ở main mode hoặc chính thư mục cài ở portable [DOC] <https://www.metatrader5.com/en/terminal/help/start_advanced/structure>. OF nên giữ nhật ký riêng như hiện nay (file `of.log` key=value) và coi nhật ký terminal là nguồn đối chiếu thứ hai.

## 10. Việc phải thử trên terminal demo (đưa vào file 10)

1. Trạng thái mặc định của hai công tắc (AutoTrading, Python API) trên bản terminal cài mới; thứ tự phải làm để Python đặt được lệnh.
2. Khởi động terminal bằng `/portable /config:<ini>` với `[Common] Login/Server/Password`; kiểm tra terminal có tự đăng nhập không; sau đó `initialize()` có bắt đúng terminal không (đặc biệt khi có 2 terminal chạy cùng lúc, `path=` có bắt buộc không).
3. Hành vi khi **terminal bị kill** giữa chừng (Python gọi tiếp: lỗi gì, có tự khởi động lại terminal bằng `initialize()` không), và khi **Python bị kill** (terminal có sống không, lệnh chờ đã đặt vẫn nằm ở server — [DOC performing_deals]: *"the broker will perform it, even if the trading platform is closed"*).
4. Phiên: Task "At log on" + auto-logon hoạt động sau reboot không người; RDP disconnect vs sign out; chính sách phiên bị ngắt trên Windows Server 2022.
5. Một lần cập nhật build thật của terminal (trên demo) và phản ứng của gói pip (lỗi −5? tự lành?).
6. Chạy Python script trong terminal (§8): có khôi phục sau khởi động lại không.
