# 04 — MT4: vận hành 24/7, cập nhật, khởi động không người, VPS

> Ngày nghiên cứu: 2026-10-02. **Chưa code, chưa cài MT4.** Nhãn như file `00`. Mọi trích dẫn [DOC] lấy từ trang trợ giúp MT4 chính thức (bản thô).

## 1. Nền tảng và vòng đời sản phẩm

- *"The Client Terminal can operate under Microsoft Windows 10/11."* [DOC <https://www.metatrader4.com/en/trading-platform/help>].
- MetaQuotes ngừng cấp license MT4 mới cho broker từ 2022-01-12; MT4 ở chế độ *bảo trì* (vá lỗi/bảo mật), không phát triển thêm [CĐ <https://financefeeds.com/metatrader-4s-imminent-discontinuation-ambiguity-fallout-researched/>]. Hệ quả vận hành: ít thay đổi build (tốt cho ổn định) nhưng **nguồn broker/tài khoản MT4 mới có thể hẹp dần**; thư viện cộng đồng cho MT4 ngày càng cũ (file 01).
- FTMO vẫn cung cấp cả MT4 và MT5 [DOC <https://ftmo.com/en/trading-platforms/>].

## 2. Khởi động không cần người

- **File cấu hình khi khởi động** [DOC <https://www.metatrader4.com/en/trading-platform/help/service/start_conf_file>]: `terminal.exe config\start.ini` (đường dẫn tương đối tìm trong thư mục dữ liệu của terminal). Dạng `[Parameter]=[Value]`, chú thích bằng `;`. Khoá quan trọng:
  - Chung: `Profile`, `MarketWatch` (tập symbol), `Login`, `Password` (*"ignored if the client terminal stores personal data on the disk and the account to be connected is in the list"*), `Server` (tên khớp tệp `.srv` trong `/config`), proxy (`ProxyEnable/Server/Type/Login/Password`), `MQL5Login/MQL5Password`.
  - EA: `ExpertsEnable`, `ExpertsDllImport`, `ExpertsExpImport`, `ExpertsTrades`.
  - Chạy một EA/script ngay khi khởi động: `Symbol`, `Period`, `Template`, `Expert`, `ExpertParameters` (tệp preset trong `MQL4\Presets`), `Script`, `ScriptParameters`. Quy tắc: EA chạy trên biểu đồ mở theo `Symbol/Period`; *"After the client terminal has been closed, the information about this extra chart is not saved"* — tức nếu muốn EA tự chạy lại mỗi lần khởi động thì **phải truyền file cấu hình mỗi lần** (hoặc lưu EA trong profile biểu đồ).
- **Cho phép giao dịch**: các tuỳ chọn *Allow Auto Trading* (nút trên thanh công cụ), *Disable Auto Trading when the account/profile/chart symbol or period has been changed*, *Allow DLL imports*, *Allow WebRequest for listed URL* — đều là giá trị **mặc định cho chương trình mới gắn**, *"They do not influence the operation of expert advisors… already running"* [DOC <https://www.metatrader4.com/en/trading-platform/help/setup/setup_experts>]. Lỗi tương ứng khi tắt: `4109` *"Trade is not allowed. Enable checkbox 'Allow live trading' in the Expert Advisor properties"* và `4112` *"Automated trading by Expert Advisors/Scripts disabled by trade server"* [DOC errorcodes].
- **Hai bản terminal không chạy cùng một thư mục**; muốn nhiều tài khoản → cài vào nhiều thư mục (*"Two copies of the Client Terminal are prohibited to be started from the same directory simultaneously"*) [DOC <https://www.metatrader4.com/en/trading-platform/help/userguide/start_comm>]. Chế độ dữ liệu: *main mode* (dữ liệu ở `C:\Users\<user>\AppData\Roaming\MetaQuotes\Terminal\<instance_id>`, dùng khi UAC bật/quyền hạn chế/RDP) hoặc *portable* (`/portable`, trên Windows 8+ **không dùng được trong Program Files**; ở thư mục không phải hệ thống cần quyền ghi); bản thân tài liệu nói không khuyến nghị portable nếu đã cài vào Program Files [DOC cùng trang]. Thư mục dữ liệu có `MQL4\Files` (sandbox tệp — nơi cầu nối tệp trao đổi với Python), `MQL4\Logs`, `MQL4\Presets`, `MQL4\Experts`.

## 3. Cập nhật tự động

- *"A system of automatic updates is built into the terminal… This system is always enabled, it is impossible to disable it."* Terminal kiểm tra khi kết nối server; tải ở nền; nhật ký ghi `LiveUpdate: new version 4.00 build … is available` / `LiveUpdate: finished`; *"To apply the updates, the terminal should be restarted."*; khi UAC bật sẽ hiện hộp thoại xin quyền [DOC <https://www.metatrader4.com/en/trading-platform/help/userguide/liveupdate>].
- Với nhánh EA+tệp (R2, file 01) **không có gói pip cần ghép phiên bản với terminal** (khác MT5); rủi ro cập nhật chỉ là việc terminal khởi động lại và EA phải tự chạy lại (cần file cấu hình/profile đúng) — **[THIẾT KẾ]** vẫn nên kiểm soát thời điểm khởi động lại và có giám sát "EA còn sống" (heartbeat qua tệp).

## 4. Phiên Windows

- Nhánh R2 (EA + tệp): Python và EA **không dùng IPC chung**, chỉ chia sẻ thư mục `MQL4\Files` → **không gặp ràng buộc "cùng phiên/IPC domain" như `MetaTrader5` của MT5** (file 02 của MT5 §5) [SUY LUẬN — cần xác nhận: hai tiến trình khác phiên vẫn đọc/ghi được cùng tệp nếu quyền truy cập tương thích]. Terminal vẫn là ứng dụng GUI cần một phiên đang chạy hoặc dịch vụ bao (AlwaysUp/NSSM) — cách làm giống MT5 [CĐ <https://www.coretechnologies.com/products/AlwaysUp/Apps/InstallMetaTrader5WindowsService.html> (trang dành cho MT5; MT4 **[CHƯA RÕ]**)].
- Xác thực: MT4 cũng có OTP/2FA (mục *OTP* trong phần *Getting Started* của trợ giúp MT4) → tài khoản bắt buộc OTP không dùng được cho chạy không người (cùng nguyên tắc như MT5, file 02 của MT5 §6) [DOC mục OTP có trong điều hướng trợ giúp MT4; nội dung chi tiết tôi chưa đọc cho MT4].

## 5. VPS của MetaQuotes cho MT4

[DOC <https://www.metatrader4.com/en/trading-platform/help/virtual_hosting/virtual_hosting_migration>]: cùng cơ chế "migration" như MT5 — chỉ chuyển biểu đồ + EA + chỉ báo (+ cấu hình tín hiệu); *"DLL calls are completely forbidden in the virtual terminal. During the first attempt to call a function from DLL, the launched program is stopped with the critical error"*; *"Scripts cannot be moved"*; *"Automated trading is always allowed in the Virtual terminal"*; biểu đồ có symbol/timeframe không chuẩn không được chuyển; `WebRequest` phải khai URL. Khác trang MT5: danh sách "Migration Features" của MT4 **không** nêu hạn chế về tài khoản OTP (**[CHƯA RÕ]** có áp dụng không).
→ Với kiến trúc R2 (Python + EA + tệp) **VPS MetaQuotes không dùng được** (không có Python); và Redis của OG nằm ở mạng riêng `10.11.12.8` nên VPS đám mây của MetaQuotes không với tới [SUY LUẬN từ topology, cần người dùng xác nhận]. Host Windows riêng là hướng thực tế.

## 6. Giám sát

- EA tự ghi **heartbeat** (thời điểm, `TimeCurrent()`, số lệnh, `IsConnected()`, `IsTradeAllowed()`) ra tệp mỗi vài giây; Python coi quá hạn là "EA chết" và báo Discord. `IsConnected()`/`IsTradeAllowed()`/`IsTradeContextBusy()` có trong MQL4 [DOC `IsTradeAllowed`/`IsTradeContextBusy`; `IsConnected` — **[CHƯA RÕ] chưa mở trang riêng**].
- Nhật ký: nhật ký terminal ở `<data>\logs`, nhật ký EA ở `MQL4\Logs` [DOC start_comm]; OF giữ nhật ký riêng như hiện nay.

## 7. Việc phải thử trên demo MT4

1. Khởi động bằng `terminal.exe /portable config\start.ini` với `Login/Server` và `Expert=...`; kiểm tra EA tự chạy và có quyền giao dịch.
2. Kill terminal giữa chừng → khởi động lại tự động (Scheduled Task) → EA tự chạy lại, đối soát lệnh.
3. Một lần cập nhật build thật của terminal (trên demo): EA có tự chạy lại không.
4. Tranh chấp tệp giữa Python và EA khi cả hai đọc/ghi liên tục (file 01 §2, R2).
