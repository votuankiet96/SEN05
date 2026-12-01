# Đối chứng: luồng theo sơ đồ của thầy ↔ luồng đã làm — 2026-10-05

**Mục đích:** để bạn chốt kế hoạch chuyển đổi/triển khai. **Tài liệu này không đổi gì**: không sửa code, không restart, không đụng hệ thống; chỉ đọc code/log và đo vài thứ chỉ-đọc trên Redis (mục 6).

**Nguồn "luồng thầy yêu cầu":** (1) sơ đồ "VM NODE (Lotus Lake LAN)" bạn gửi ngày 05/10; (2) brief hợp đồng OG ngày 04/10 (kênh `L_CHANNEL_*`, quét bù, bảng KSL/KTP — đã làm xong cho OF10, báo cáo ở `doi_hop_dong_og_2026_10_04.md`). Sơ đồ chỉ có hộp và mũi tên, không có chữ giải thích → nhiều chỗ tôi phải **giả định** (đánh dấu ⚠). Giả định của tôi: Master NODE = DP (nguồn nến/tick); Redis Instance 1 = Redis OG8; "Auto-Trading System" = OG (chiến lược) + OF (rủi ro + đặt lệnh).

## 1. Hai luồng cạnh nhau

```
THẦY (sơ đồ)
 Master NODE ──nến/tick──▶ Redis 1 (replica :6379) ──Listen Events──▶ ┌ Auto-Trading System ┐
 (nguồn nến)               nến/tick, stream,                            │ nghe tín hiệu        │
                           keyspace events, Pub/Sub tín hiệu            │ strategy · risk      │ ──▶ Broker API
                                                                        │ order placement      │
                           Redis 2 (trading :6380) ◀──Read/Write ~0ms──▶│ state / order queue  │
                           state, order queue, positions/risk           └──────────────────────┘
 Tất cả trong 1 VM NODE, Docker Compose, network_mode: host

ĐÃ LÀM (đo 05/10)
 DP ──nến──▶ Redis OG8 :6379 (master, 0 replica)        OG (VM Linux): strategy combo/ma_cross
             db0/2/3 dữ liệu · db1 tín hiệu    ◀────────  → PUBLISH L_CHANNEL_* + LIST/HASH ──┐
 OF10 (Windows, 4 task acc1–4) ◀── SUBSCRIBE kênh/tổ hợp + quét bù LIST 30 s ──────────────────┘
   → chống trùng → cửa sổ hiệu lực → bảng ksl_ktp.csv → posman/sizing → cTrader Open API (demo)
   state: SQLite trên đĩa (of.sqlite, journal.sqlite) · giám sát: Discord · chạy bằng Scheduled Task
 OF11 (đọc OG18) · OF12 — chưa chuyển hợp đồng
```

## 2. Đối chiếu từng khâu

Trạng thái: **Khớp** · **Khớp 1 phần** · **Khác** (khác cấu trúc, chưa chắc là sai) · **Chưa có**.

| # | Sơ đồ thầy | Đã làm | Trạng thái |
|---|---|---|---|
| 1 | Master NODE lấy nến/tick, chuẩn hoá, ghi Redis 1 | DP ghi Redis OG8, OG đọc nến; OF **không đọc nến/tick** (chỉ nhận tín hiệu + ATR) | Khớp ngoài phạm vi OF ⚠ mapping |
| 2 | Redis 1 = **replica** :6379 chứa nến/tick + stream + keyspace events + Pub/Sub tín hiệu | Redis OG8 :6379 là **master, 0 replica**, 1 instance chứa cả dữ liệu (db0/2/3) lẫn tín hiệu (db1); keyspace events đang bật (`g$hzK`); OG PUBLISH payload đầy đủ | Khớp 1 phần |
| 3 | Bot nghe sự kiện từ Redis 1 | OF SUBSCRIBE đúng kênh từng tổ hợp (acc4 = 44 kênh) + quét bù `LRANGE` 10 stamp/30 s; **không** dùng keyspace events | Khớp (khác cơ chế: Pub/Sub thay keyspace) |
| 4 | Quản lý **system state / order queue** trên Redis 2 :6380 | State là **SQLite trên đĩa** từng account (`of.sqlite`: orders, signals_seen; `journal.sqlite`: nhật ký phân tích). **Không có order queue**: lệnh gửi đồng bộ trong vòng lặp. Không có Redis :6380 nào (OG8, OG18, máy OF10 đều không) | **Chưa có** |
| 5 | Positions / Risk data trên Redis 2 | Vị thế dựng lại từ cTrader (`ProtoOAReconcileReq`) lúc khởi động, giữ trong RAM (`PositionBook`); số dư hỏi cTrader mỗi tín hiệu | Khác |
| 6 | Strategy Execution **trong** bot | Chiến lược nằm ở **OG** (tách khỏi OF); OF chỉ thi hành tín hiệu | Khác cấu trúc ⚠ |
| 7 | Risk Management | OF có: % rủi ro/lệnh theo số dư, trần số nhóm, 1 nhóm/(symbol, timeframe), đảo chiều, sizing theo SL = kSL×ATR | Khớp |
| 8 | Order Placement (Broker API) | cTrader Open API (TCP + protobuf), tài khoản demo FxPro | Khớp |
| 9 | Đọc/ghi Redis 2 ~0 ms | SQLite cục bộ cũng ~0 ms nhưng **không chia sẻ** giữa tiến trình/VM (mỗi account 1 file riêng) | Khác |
| 10 | Triển khai: Docker Compose, `network_mode: host`, **1 VM node** chứa Redis 1 + Redis 2 + bot | OF chạy trên **Windows Server 2022**, 4 Scheduled Task/VM (restart 999 lần/1 phút), **không có Docker**; Redis nằm máy OG riêng (Linux) | **Khác** |
| 11 | Python / Go / C# | Python 3.12 | Khớp |

## 3. Những chỗ lệch có hậu quả thật (cần chốt trước khi lập kế hoạch)

1. **State (hàng 4, 5, 9) — lệch lớn nhất.** Chuyển state sang Redis 2 nghĩa là đổi nguồn sự thật của chống trùng/ghi sổ lệnh. Redis OG8 hiện **AOF tắt** (chỉ có RDB): nếu Redis 2 cũng cấu hình thế, một lần restart Redis làm mất `signals_seen`/trạng thái lệnh → nguy cơ **đặt trùng**. Muốn làm phải quy định persistence (AOF) và quyết định SQLite có còn là bản gốc không.
2. **"Replica" (hàng 2) mâu thuẫn trong chính sơ đồ:** Master NODE "Write to Redis Instance 1" nhưng Instance 1 ghi là "Replica". Replica thì chỉ đọc → ai ghi? Hiện OG8 là master không replica; OF đọc thẳng qua LAN.
3. **Docker + host network trên Windows (hàng 10).** Máy OF10 không có Docker; `network_mode: host` vốn thuộc Linux, và Redis không có bản Windows chính thức (cần Docker/WSL/Memurai). Triển khai "đúng sơ đồ" gần như đồng nghĩa dời OF sang Linux/Docker — đây là thay đổi vận hành lớn (token, Scheduled Task, giám sát).
4. **Chiến lược ở đâu (hàng 6).** Nếu "Auto-Trading System" là **một** chương trình gộp, thì OG + OF phải hợp lại; hiện chúng là 2 chương trình, 2–3 VM, nhiều account. Hợp lại đụng toàn bộ phân vai OG/OF, không chỉ hạ tầng.
5. **Keyspace events vs Pub/Sub (hàng 3).** Keyspace event chỉ báo "key X vừa `hset`" (không kèm dữ liệu) → phải HGETALL lại — đúng thiết kế cũ mà brief 04/10 đã bỏ. Trên OG8 cờ đang là `g$hzK`: có hash/string/zset, **không có `l`** nên `RPUSH` vào LIST không phát event. Hợp đồng mới (Pub/Sub kèm payload + quét bù) ổn hơn; giữ nguyên trừ khi thầy bắt buộc.
6. **Order queue (hàng 4).** Hiện lệnh gửi trực tiếp, kết quả đối chiếu bằng `clientOrderId`. Thêm hàng đợi = thêm tiến trình tiêu thụ + trạng thái trung gian; chỉ đáng làm nếu thầy cần tách "ra quyết định" khỏi "gửi lệnh".

## 4. Phần đã khớp — không cần làm lại dù chọn hướng nào

Hợp đồng kênh theo tổ hợp + payload đầy đủ; quét bù LIST; chống trùng bền theo `clientOrderId`; cửa sổ `valid_from ≤ now < expiration` kiểm lúc hành động; bảng KSL/KTP của OF + từ chối khi thiếu dòng; sizing/posman/orders/listener; Discord + journal. (Brief 04/10 đối chiếu từng điều khoản: xem `doi_hop_dong_og_2026_10_04.md`.)

**Khoảng cách còn lại so với brief 04/10** (độc lập với sơ đồ): bảng `ksl_ktp.csv` mới là bản khởi tạo 1.618/2.618, chưa phải bảng optimize của OG; dung sai 5 s ở đầu cửa sổ `valid_from`; `legs_ktp` ghi đè kTP của bảng (cách tôi chọn, chưa ai xác nhận); tín hiệu bị bỏ qua vì thị trường đóng là kết luận cuối (không thử lại dù cửa sổ còn mở); mục kiểm định a–e mới có bằng chứng thật cho a, b — c, d, e chạy offline; OF11/OF12 chưa chuyển.

## 5. Câu hỏi cần thầy trả lời (không nên đoán)

1. Instance 1 "Replica" của Redis nào? Master NODE ghi thẳng vào nó, hay ghi vào Redis riêng rồi replicate sang VM node?
2. "Auto-Trading System" là một chương trình hay là tên chung cho OG + OF? Có phải gộp lại không?
3. Redis 2 (:6380) lưu chính xác cái gì, và có thay SQLite làm nguồn sự thật không? Persistence yêu cầu gì (AOF/RDB)? Dùng chung cho mọi account/OF hay riêng từng OF?
4. "Order Queue" là hàng đợi thật (producer → worker) hay chỉ là bảng trạng thái lệnh?
5. Giữ Pub/Sub kèm payload (như brief 04/10) hay bắt buộc dùng keyspace events?
6. VM NODE là máy nào, hệ điều hành gì? OF Windows hiện nay có phải dời sang Docker/Linux không? Một VM node cho tất cả OG/OF, hay mỗi OF một node?
7. Bảng KSL/KTP đã optimize: lấy từ đâu, ai cập nhật, tần suất?

## 6. Bằng chứng đo (chỉ-đọc, 05/10 ~04:00Z)

- Redis `10.11.12.8:6379`: Redis 8.0.5 trên Linux, `role:master`, `connected_slaves:0`, AOF tắt (có RDB), `notify-keyspace-events = g$hzK`; db0 191.652 key (191.325 có TTL), db1 842 key (728 có TTL — tín hiệu), db2 72.648 key và db3 32.503 key không TTL (nội dung chưa kiểm). Cổng 6380: không mở.
- `10.11.12.18`: 6379 mở, 6380 không. Máy OF10: không có Redis ở `127.0.0.1:6379/6380`, không có lệnh `docker`.
- OF10: 4 tiến trình `main.py` (acc1–4) chạy code hợp đồng mới; state là 8 file SQLite (`of.sqlite` + `journal.sqlite` × 4 account).

## 7. Các hướng chuyển đổi (bạn chọn, tôi chưa làm gì)

| | Nội dung | Được | Giá phải trả / chặn bởi |
|---|---|---|---|
| **A** | Giữ kiến trúc hiện tại; chỉ hoàn tất hợp đồng: bảng KSL/KTP thật, chuyển OF11/OF12, quan sát lệnh thật đầu tiên | Nhanh, rủi ro thấp, OF10 đã chạy | Không tiến gần sơ đồ; cần câu 7 + truy cập VM OF11/OF12 |
| **B** | A + thêm Redis 2 **chỉ để ghi gương** (vị thế, rủi ro, trạng thái lệnh cho dashboard), SQLite vẫn là nguồn sự thật | Có hình dạng "Redis 2" mà không đổi cơ chế chống trùng; hợp với ý định dashboard riêng | Cần Redis chạy được trên/gần VM OF (Windows: Docker/WSL/Memurai hoặc 1 Redis chung qua LAN); câu 3, 4 |
| **C** | B + đưa Redis 2 thành nguồn sự thật của state (bỏ/ghép SQLite) | Chia sẻ state giữa account/VM, đúng sơ đồ hơn | Rủi ro lớn nhất: persistence AOF, di trú `signals_seen`/orders, đổi cách phục hồi sau restart; cần kiểm thử restart/mất Redis |
| **D** | Toàn bộ theo sơ đồ: 1 VM node, Docker Compose host-network, Redis 1 replica + Redis 2 + bot | Đúng sơ đồ | Dời OF khỏi Windows/Task Scheduler, gộp/định lại vai OG–OF, tạo replica; chỉ làm sau khi trả lời câu 1, 2, 6 |

**Gợi ý thứ tự (để bạn cân nhắc, không bắt buộc):** làm A trước vì không phụ thuộc thầy (trừ bảng KSL/KTP); gửi thầy 7 câu hỏi ở mục 5 song song; sau khi có trả lời mới chọn B/C/D. Cổng quyết định: (i) bảng KSL/KTP thật đã nạp và OF10 đặt được ≥1 lệnh STOP thật đúng SL/TP; (ii) OF11/OF12 chạy ổn ≥24 h trên hợp đồng mới; (iii) thầy chốt câu 1–3 trước khi đụng hạ tầng. Mọi bước thay đổi live đều nên theo quy trình restart theo PID (xem bộ nhớ `of-token-chain-and-task-settings`) và chụp ảnh vị thế trước/sau.
