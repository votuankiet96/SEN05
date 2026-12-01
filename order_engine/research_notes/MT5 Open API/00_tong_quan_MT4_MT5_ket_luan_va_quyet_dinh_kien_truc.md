# 00 — Tổng quan, kết luận và quyết định kiến trúc: OF dùng MT5 (và MT4) thay cho cTrader

> Ngày: 2026-10-02. **Chưa viết dòng mã OF nào.** Đây là cửa vào của bộ ghi chú nghiên cứu; đọc file này trước. Yêu cầu của người dùng: nghiên cứu *tất tần tật* để dựng một OF đặt lệnh, nhận tín hiệu Redis, chạy 24/7 như OF-cTrader, dựa vào tài liệu chính thức và cộng đồng của MetaTrader; lưu lại trong `research_notes`; chỉ code khi bài toán triển khai đã hoàn toàn rõ.
> Nhãn mức tin cậy dùng xuyên suốt: **[DOC]** chính thức (đã đọc bản thô hoặc qua tóm tắt — ghi rõ), **[GÓI]** đo/đọc trực tiếp trên gói `MetaTrader5 5.0.6231`, **[CĐ]** cộng đồng, **[SUY LUẬN]**, **[CHƯA RÕ]** (phải thử trên demo), **[THIẾT KẾ]** đề xuất của tôi.

## 1. Bản đồ tài liệu

| Thư mục | File | Nội dung |
|---|---|---|
| `MT5 Open API\` | `01` | gói Python `MetaTrader5`: kiến trúc kết nối (IPC tới terminal), bề mặt hàm, cấu trúc dữ liệu, hằng số, mã lỗi |
| | `02` | vận hành 24/7: hai công tắc giao dịch, khởi động không người, cập nhật tự động, phiên Windows, OTP, VPS MetaQuotes |
| | `03` | tài khoản netting/hedging, giới hạn, ánh xạ khái niệm, broker/tài khoản ứng viên |
| | `04` | symbol, digits/tick size, volume, stops/freeze level, filling, hết hạn, **bẫy `order_gtc_mode`**, lịch phiên |
| | `05` | tính lot theo % rủi ro và quy đổi tiền tệ (3 cách A/B/C), ví dụ minh hoạ, bẫy |
| | `06` | `order_send`: quy tắc tham số **đo trực tiếp**, retcode, STOP sai phía, idempotency |
| | `07` | theo dõi lệnh bằng polling, đối soát sau khởi động lại, lịch sử, **múi giờ** |
| | `08` | độ tin cậy: thread-safety, treo, IPC timeout, RAM, rate limit, danh mục bẫy |
| | `09` | hệ sinh thái thư viện/cầu nối, phương án EA (MQL5), so sánh Python vs EA |
| | `10` | **ánh xạ module-by-module từ OF-cTrader, luồng một tín hiệu, sổ rủi ro, kế hoạch thử E0–E10, câu hỏi mở, go/no-go** |
| | `11` | nguồn tham khảo + những gì không đọc được |
| | `12` | **cây file của OF-MT5 giữ 1:1 với `src/` của OF-cTrader** (số dòng đo live, mức dùng lại từng file) |
| | `evidence\` | 5 tập lệnh đo offline gói `MetaTrader5` + README (chạy lại mỗi khi nâng phiên bản gói) |
| `MT4 Automation\` | `00`–`06` | toàn bộ nghiên cứu MT4 song song (kết luận: chỉ là phương án dự phòng) |

## 2. Kết luận ngắn

1. **Khả thi về nguyên tắc.** MetaQuotes cung cấp gói Python chính thức (`MetaTrader5`, MIT, bản 5.0.6231 ngày 2026-09-27, chỉ Windows) và trợ giúp chính thức mô tả việc chạy Python cùng terminal — OF-MT5 có thể giữ nguyên mô hình "Python + Redis Pub/Sub" hiện có; **phần phải viết mới chủ yếu là "đầu thực thi"** (gateway MT5, gửi lệnh, listener polling, bản chụp đặc tả symbol, sizing mới). Phần còn lại (adapter Redis, SQLite state, Discord, log, cấu hình, Scheduled Task) tái dùng gần như nguyên vẹn (file 10 §3).
2. **Phương án khuyến nghị cho bản thử đầu: A — Python + gói chính thức** (file 09). EA thuần (MQL5) và lai (EA mỏng) là hướng dự phòng nếu thử nghiệm cho thấy polling/thời gian/lịch phiên không đạt. **MT4 chỉ dùng nếu bắt buộc** (không có API Python, không có socket, định danh yếu, sản phẩm ở chế độ bảo trì) — `MT4 Automation\05`.
3. **Những khác biệt cấu trúc so với cTrader mà thiết kế phải xử lý** (mỗi cái có file/bằng chứng):
   - Không có kết nối mạng trực tiếp tới broker: Python nói chuyện với **một terminal cục bộ qua IPC**; một tiến trình = một terminal; cùng máy, **cùng phiên Windows**; gói **không thread-safe** (01, 02, 08).
   - **Không có sự kiện đẩy** → listener polling dựa trên lịch sử có mốc (07).
   - **Không có `clientOrderId`** → `magic` (uint64) + `comment` (≤29 ký tự, server có thể sửa) + SQLite; kết quả không rõ thì đối soát chứ không gửi lại (06).
   - **Thời gian**: tài liệu nói UTC nhưng cộng đồng thấy epoch theo giờ server tuỳ broker/terminal → phải đo; `expiration` nên tính tương đối theo trục thời gian của tick (07).
   - **Tick size ≠ digits, kiểu khớp lệnh (`10030`), stops level, STOP sai phía (`10015/10016`)** (04, 06).
   - **`order_gtc_mode` kiểu DAILY có thể xoá SL/TP cuối ngày** — phải từ chối symbol như vậy (04).
   - **Không có lịch phiên trong Python** (04); **cập nhật terminal không tắt được** và lệch phiên bản gói gây `-5` (02).
   - Lot/quy đổi: dùng `order_calc_profit` làm chính, đối chiếu tick value, bỏ qua tín hiệu khi lệch (05).
4. **Gói đã được kiểm chứng offline** (không terminal): kiểu dữ liệu bắt buộc (`expiration` phải `int`, `volume`/`price` phải `float`, `comment` ≤29 ký tự, `magic` không âm và <2^64…) — dùng được để viết test đơn vị bằng chính gói (06 §2).

## 3. Những gì CHƯA biết (và không thể biết nếu không có terminal)

Bảy điểm chặn trước khi code: mặc định hai công tắc giao dịch (E1); `order_gtc_mode`/`expiration_mode`/`order_mode` thực của 11 symbol (E2); `retcode` thật của STOP sai phía/gần giá và kiểu khớp hợp lệ (E3); trục thời gian của `expiration` và việc `magic`/`comment` có giữ nguyên (E4); SL/TP kế thừa, deal/`reason`/phí, tổn thất thực vs dự kiến (E5). Chi tiết, tiêu chí đạt và go/no-go: **file 10 §6–§8**.

## 4. Cần người dùng quyết định (trước giai đoạn thử nghiệm)

Broker/tài khoản thử (FxPro, FTMO demo, hay MetaQuotes-Demo) và loại tài khoản (hedging, không OTP); host Windows và quyền cài MT5 lên đó (và kết nối tới Redis `10.11.12.8`); MT4 có bắt buộc không; chính sách "stop bị giá vượt"; phạm vi bản thử. Danh sách đầy đủ ở file 10 §7.

## 5. Nếu phiên làm việc bị gián đoạn — cách tiếp tục

1. Đọc file này, rồi file 10 (§6 kế hoạch E0–E10, §8 go/no-go).
2. Không cài MT5/MT4 lên máy production và không chạm OF10/OF11/OF12 khi chưa có đồng ý.
3. Bước kế tiếp tự nhiên (khi được đồng ý): E1–E3 chỉ-đọc/`order_check` trên demo, rồi E4–E5 với khối lượng tối thiểu; sau đó cập nhật các nhãn **[CHƯA RÕ]** trong file 02–07 bằng kết quả đo, và chốt thiết kế.
