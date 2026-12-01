# Redis làm kênh dữ liệu và sổ trạng thái cho việc đặt lệnh — research có dẫn chứng (2026-10-05)

**Viết cho:** bạn (người vận hành), để chốt cách dùng Redis theo luồng mentor đề xuất (Instance 1 = tín hiệu → bot ↔ Instance 2 = trạng thái). Có thể đem trao đổi với mentor.
**Không có code nào được viết hay chạy trên hệ thống thật để làm tài liệu này.** Tôi chỉ đọc tài liệu/mã nguồn công khai, đọc dữ liệu OF10 và Redis OG8/OG18 (chỉ-đọc), và đo tạm bằng file trong thư mục scratch (đã xoá).

**Nhãn bằng chứng:** **[Doc]** tài liệu chính thức (redis.io, sqlite.org) tôi tự đọc · **[Src]** mã nguồn Redis nhánh 8.0 tôi tự đọc · **[Đo]** đo/đọc trực tiếp trên VM OF10 hoặc Redis OG (chỉ-đọc) · **[TL]** do tác tử tra cứu phụ báo, tôi chưa kiểm lại từng chữ · **[Suy luận]** tôi suy ra từ các bằng chứng trên.

---

## 1. Kết luận

1. **Redis trong luồng mentor đóng 3 vai khác nhau, mỗi vai cần một cơ chế khác nhau:**
   - *Kênh tín hiệu OG → OF:* Pub/Sub chỉ giao **tối đa 1 lần** [Doc]; keyspace events còn yếu hơn ("fire and forget", không mang dữ liệu) [Doc]. Thiết kế đang chạy (Pub/Sub kèm payload + quét bù LIST) là đúng hướng. Cơ chế "đúng bài" của Redis cho yêu cầu không được mất tin là **Streams + consumer group** [Doc], nhưng đó là thay đổi phía OG.
   - *Sổ lệnh / trạng thái (Instance 2):* dùng HASH + SET/ZSET theo tiền tố account, ghi nguyên tử bằng Lua hoặc MULTI/EXEC (Redis **không rollback**) [Doc]. Điểm sống còn là **độ bền của lần ghi "SENDING" trước khi gửi lệnh**.
   - *"Order queue":* chỉ đáng dựng khi bên ra quyết định và bên gửi lệnh là hai process khác nhau. OF10 gửi lệnh đồng bộ trong một vòng lặp nên cái cần lưu là **trạng thái thực thi**, không phải hàng đợi.
2. **Tốc độ KHÔNG phải ràng buộc.** [Đo] Từ lúc OF nhận tín hiệu tới khi cTrader ACCEPTED: p50 **679 ms** (riêng vòng đi-về tới cTrader p50 **283 ms**). Tín hiệu tới OF trễ p50 **73 s** sau khi nến đóng (nến mới tới replica OG18 sau ~**9 s**). Một lệnh ghi Redis/SQLite chỉ tốn vài ms. Redis không rút ngắn được đường này; chỗ dài nhất nằm ở phía OG.
3. **Ràng buộc thật là độ bền và tính đúng (không đặt trùng, không mất sổ).** Với `appendfsync always`, Redis chỉ trả lời sau khi đã fsync [Doc][Src] và **tự thoát nếu fsync lỗi** [Src]. [Đo] Trên chính đĩa của VM OF10, mỗi lần ghi bền tốn **p50 2,6 ms**; OF10 chỉ ghi sổ 13–51 lần/ngày/account, đỉnh ≤10 lần trong 10 giây → `always` gần như miễn phí. `everysec` có thể mất tới 1 giây ghi [Doc] — đúng lúc có thể là dòng "SENDING" → nguy cơ **đặt trùng lệnh** sau crash. **Đề nghị: AOF + RDB, `appendfsync always`** (lệch yêu cầu `everysec` của OG; lý do ở mục 5.4).
4. **SQLite hiện tại yếu hơn ta tưởng.** [Doc] Tài liệu SQLite: *"FULL is not necessarily durable across a power loss in rollback mode"*; chỉ **WAL + FULL** mới là ACID đầy đủ. [Đo] `of.sqlite` đang ở chế độ rollback journal (DELETE) + FULL: commit p50 **~10 ms**; **WAL + FULL: 2,7 ms** — bằng Redis `always` (2,6 ms). Nghĩa là: *về độ bền và tốc độ*, chuyển Redis không hơn một thay đổi 1 dòng của SQLite; lợi ích của Instance 2 là **kiến trúc** (state dùng chung/quan sát được từ ngoài, tách khỏi OG18, đúng sơ đồ mentor), không phải hiệu năng. Hai điều này nên nói thẳng với mentor.
5. **Cài Redis 6380 lên VM này không làm được theo đúng sơ đồ.** Windows Server 2022, không có Docker/WSL, Hyper-V và Containers đang tắt [Đo]; Redis chính thức chỉ có trên Windows qua Docker [TL]; Docker không hỗ trợ Windows Server và `network_mode: host` không dùng được với container Windows [TL]. Khả thi thật sự: **Memurai bản trả phí** (bản Developer *cấm dùng production*) [TL], hoặc **WSL2** (cần bật nested virtualization trên host Hyper-V — VM này chạy trên Microsoft Hyper-V [Đo] — và khởi động lại VM), hoặc đặt Instance 2 trên một máy Linux khác trong LAN. Chi tiết mục 6.
6. **DB1 của OG18 (nơi OF quét bù) nằm trên replica ghi được, AOF tắt** [Đo]. Tài liệu Redis: ghi vào replica *"will be discarded if the replica and the master resync or if the replica is restarted"* [Doc]. Tức lưới an toàn quét bù chỉ là *best-effort*; cần mentor/OG biết (mục 3.3).
7. **Trước khi cài/chuyển bất cứ thứ gì, nên chạy bộ thí nghiệm E1–E8 (mục 9)** trên đúng build Redis sẽ dùng.

---

## 2. Redis ở 3 vai trong luồng mentor (và cái gì KHÔNG nên đổi)

```
OG (strategy) ──PUBLISH payload + RPUSH/HSET bản lưu──▶ Instance 1 (OG18, 6379)
                                                          │ SUBSCRIBE (tối đa 1 lần) + quét bù LIST/HASH
                                                          ▼
                                  OF bot (mỗi account 1 process) ──ghi sổ lệnh, dedup, trạng thái──▶ Instance 2 (OF10, 6380)
                                          │
                                          └── gửi lệnh trực tiếp tới cTrader (nguồn sự thật về vị thế)
```
- Vị thế thật nằm ở cTrader; `PositionBook` dựng lại từ `ProtoOAReconcileReq` mỗi lần khởi động. Bản trong Redis chỉ là gương [Suy luận từ code].
- Không đổi vào Redis: `journal.sqlite` (engine không đọc để quyết định), `tokens.json` (khoá file kiểu OS, refresh token dùng 1 lần, 4 process dùng chung), log.

---

## 3. Kênh tín hiệu: Pub/Sub vs keyspace events vs LIST vs Streams

| | Pub/Sub (đang dùng) | Keyspace events (sơ đồ mentor ghi) | LIST "reliable queue" | Streams + consumer group |
|---|---|---|---|---|
| Giao hàng | **tối đa 1 lần**; mất khi lỗi/ngắt mạng [Doc] | **fire and forget**; sự kiện lúc ngắt kết nối mất hết [Doc] | consumer lấy và đẩy sang list xử lý cùng lúc (`LMOVE`); tự xây timeout/retry [TL] | lưu bền; **ít nhất 1 lần**: `XREADGROUP` → `XACK`; PEL; `XAUTOCLAIM`; đếm số lần giao [Doc] |
| Mang dữ liệu | có (payload) | **không** — chỉ tên key + loại sự kiện (`hset`) [Đo] | có | có |
| Mặc định / chi phí | bật | **tắt mặc định, tốn CPU** [Doc]; OG đang bật `hK` [Đo] | — | AOF cần fsync mạnh nếu muốn bền [Doc] |
| Phát lại | không | không | thủ công | có (đọc lịch sử, PEL của từng consumer) |
| Ghi chú | OF đang bù bằng quét LIST/HASH | node-specific [Doc]; **có phát trên replica** (xem dưới) | không có ack thật | "không thể đạt đúng 1 lần nói chung" [Doc]; Redis ≥ **8.6** có `XADD … IDMP` chống trùng phía producer [Doc] — OG18/OG8 chạy **8.0.5** [Đo] nên chưa dùng được |

**3.1 Khuyến nghị cho OF10 hiện tại:** giữ Pub/Sub kèm payload + quét bù (đã chạy, có chống trùng theo `clientOrderId`). **Không** dùng keyspace events làm kênh đặt lệnh: không kèm dữ liệu (phải đọc lại key — chính là thiết kế cũ OG đã bỏ), lỡ khi ngắt mạng, tốn CPU.
**3.2 Nếu mentor muốn độ tin cậy "chuẩn Redis":** Streams, mỗi account OF là **một consumer group riêng** trên cùng stream (mỗi group có con trỏ + PEL độc lập → 4 account không giẫm nhau), ack sau khi có kết luận (đặt/bỏ qua/từ chối), `XAUTOCLAIM` để nhận lại tin đang dở sau crash, `MAXLEN ~`/`MINID` để cắt. Điều kiện: OG đổi publisher; Redis chứa stream phải **bền** (xem 3.3); hiệu lực `expirationTimestamp` vẫn kiểm lúc hành động.
**3.3 Điểm yếu của nguồn quét bù hiện tại** [Đo][Doc][Src]: OG18 là `role:slave` của `10.222.10.1:6688`, `slave_read_only:0`, AOF tắt; db1 chỉ 67 key (OG ghi trực tiếp lên replica). Tài liệu: *"writable replicas exist only for historical reasons"*; mã nguồn: *"writes to replicas are just local and are not propagated"*. Hệ quả [Suy luận]: resync hoặc restart OG18 có thể xoá `L_OG_*` → OF mất lưới quét bù đúng lúc cần nhất. Đề nghị OG: đặt DB1 (bản lưu tín hiệu) trên Redis master có AOF, hoặc bật AOF + `replica-read-only` đúng nghĩa và ghi tín hiệu ở nơi bền.
**3.4 Keyspace events có phát trên replica** [Đo]: trong 270 giây nghe trên node `role=slave` của OG18 thấy 16 sự kiện `hset` của các key `L_CANDLE_*`; mỗi nến đóng tới replica sau **7,3–10,5 s** (trung vị 8,8 s). Tức OG nghe event DB0 trên replica là chạy được, nhưng ~9 s đã mất trước khi OG bắt đầu tính (còn lại tới ~73 s là xử lý phía OG, tôi chưa đo bên trong).

---

## 4. Sổ trạng thái Instance 2: cách dùng tối ưu

**4.1 Mô hình dữ liệu (đề xuất, chưa code).** Mọi key có tiền tố `of10:{account}:`; mỗi account **đúng một process ghi** nên không cần khoá phân tán.
- `o:{clientOrderId}` HASH: status, order_id, position_id, symbol, label, risk_amount, group_id, leg, net_profit, created_at, updated_at.
- Chỉ mục: HASH `idx:order` (order_id → clientOrderId), HASH `idx:pos` (position_id → clientOrderId), SET `grp:{group_id}` (các leg) — để thay `get_by_order_id`, `get_by_position_id`, `group_status_counts`, `has_sent_group`.
- SET `open` (SENDING/ACCEPTED) = **"order queue / execution state"** để khởi động đối soát; ZSET `upd` (điểm = thời gian cập nhật) cho báo cáo theo kỳ.
- SET (hoặc HASH có thời điểm) `seen` = tín hiệu đã xử lý (chống trùng theo `clientOrderId`).
- Bản gương quan sát (ghi best-effort, **không bao giờ dùng để quyết định**): HASH `risk`, `sys`, `pos`.
- Kích cỡ: vài chục–vài trăm lệnh × ~1–2 KB ≈ dưới 1 MB [Suy luận] → `maxmemory` 256–512 MB là dư.

**4.2 Ghi nguyên tử và idempotency.**
- Redis không rollback khi lệnh trong MULTI lỗi [Doc]; script Lua chạy nguyên khối nhưng "không nên chạy script chậm" [TL]. Mỗi bước vòng đời (ghi SENDING + vào `open` + `grp` + `upd`) là **một script ngắn hoặc một MULTI/EXEC** → một lần fsync, không để chỉ mục lệch khi crash giữa chừng. Dùng `register_script` (client có sẵn) [Đo].
- "Giành quyền gửi" bằng thao tác nguyên tử kiểu `HSETNX`/`SET NX` hoặc kiểm tồn tại trong script; trả về 0 nghĩa là đã có → không gửi.
- Nguyên tắc **ghi ý định trước khi gửi** (write-ahead intent) là mẫu chuẩn: Stripe *"side effects only occur once"* + khoá idempotency và "recovery points" [TL]; FIX: `ClOrdID` phải duy nhất, hồi phục bằng `OrderStatusRequest` [TL]. Với cTrader: `clientOrderId` *"similar to FIX ClOrderID. MaxLength = 50"* [Đo: proto cục bộ] — proto **không nói server chống trùng theo id này**, nên sổ của OF là lớp chống trùng duy nhất.
- Lưới an toàn bổ sung (bất kể Redis hay SQLite): sau crash, đối soát bằng `ProtoOAOrderListReq` (lọc theo thời gian) / `ProtoOAOrderDetailsReq` để tìm lệnh đã tới broker mà sổ không có [Đo: proto]. Giới hạn khoảng thời gian của request này chưa xác minh (tài liệu chỉ nói rõ giới hạn 1 tuần cho dữ liệu tick) [TL].

**4.3 Độ bền — các lựa chọn và bằng chứng**
| Lựa chọn | Mất tối đa | Chi phí / điều kiện | Bằng chứng |
|---|---|---|---|
| `appendfsync always` | 0 lệnh đã được trả lời OK | 1 fsync/lần ghi (nhóm nhiều client chung 1 fsync); đo 2,6 ms | trả lời sau fsync [Doc][Src]; lỗi fsync → Redis thoát [Src]; "very slow" là với đĩa chậm, doc khuyên đĩa nhanh [Doc] |
| `everysec` | ~1 giây | gần như miễn phí; fsync ở thread nền | [Doc]; có trường hợp ghi bị trễ tới 2 giây nếu fsync chậm [Doc] |
| `everysec` + `WAITAOF 1 0 t` sau lần ghi SENDING | 0 nếu `WAITAOF` thành công | chờ tới fsync kế tiếp (≤ ~1 s) [Suy luận từ Src: không ép fsync]; cần Redis ≥ 7.2 [Doc]; **bản 7.4.0–7.4.2 có lỗi trả về sớm** (PR #13793) [Doc/GitHub] | `WAITAOF` "does not make Redis a strongly-consistent store" [Doc] |
| `everysec` + sửa sổ từ broker khi khởi động | ≤1 giây dòng sổ, nhưng phát hiện lại lệnh đã gửi | cần code đối soát bằng `ProtoOAOrderListReq` | [Đo: proto]; chưa xác minh giới hạn thời gian |
| Giữ SQLite làm sổ cái, Redis chỉ gương | 0 | thêm 1 nơi ghi | SQLite WAL+FULL ACID [Doc]; đo 2,7 ms |

- **Đề nghị: AOF + RDB, `appendfsync always`**, `no-appendfsync-on-rewrite no`. Lý do: ghi rất ít (13–51 lần/ngày/account; đỉnh ≤10 lần/10 s → ~26 ms/đợt), trả lời sau fsync, fail-stop khi lỗi. `no-appendfsync-on-rewrite yes` làm độ bền tụt về `no` trong lúc rewrite (*"possible to lose up to 30 seconds"*) [Src: redis.conf] — giữ `no`.
- AOF+RDB cùng bật là khuyến nghị cho "mức an toàn so được với PostgreSQL"; khi cả hai bật, khởi động dùng AOF [Doc]. Bật AOF trên instance đã có dữ liệu phải theo quy trình (`CONFIG SET appendonly yes`, không chỉ sửa file rồi restart — *"can result in data loss"*) [Doc].
- Sao lưu: RDB sao chép an toàn khi chạy; AOF nhiều file (Redis ≥7) phải tạm tắt rewrite khi sao [Doc].

**4.4 Fail-closed (6380 hỏng ⇒ dừng đặt lệnh mới, không bỏ chống trùng)**
- Redis báo lỗi ghi qua **các câu trả lời lỗi**, không chỉ mất kết nối [Src]: `-LOADING` (đang nạp AOF), `-MISCONF` (lỗi ghi RDB *hoặc* AOF), `-OOM` (hết `maxmemory` với `noeviction`), `-READONLY`, `-NOAUTH`, `-BUSY` (script chạy lâu). Client phải gom **tất cả** thành một lỗi "state unavailable", không chỉ bắt `ConnectionError`.
- Tín hiệu không được xử lý khi sổ hỏng cũng **không được đánh dấu đã xử lý** (đã có sẵn nguyên tắc này ở lớp tín hiệu) để quét bù thử lại sau khi hồi phục.
- Khởi động: chờ Redis sống và kiểm cấu hình bền (`appendonly yes`, `appendfsync always`) **trước khi** nối cTrader/nhận tín hiệu; không chạy với state rỗng.

**4.5 Cấu hình client (redis-py)** [Đo: bản 8.1.0 đang cài]
- Mặc định: `socket_timeout=5`, `socket_connect_timeout=5`, **Retry 10 lần backoff mũ có jitter** (ConnectionError/Timeout), `health_check_interval=0`, pool tối đa 100, `pipeline()` mặc định `transaction=True`. (Tài liệu redis.io nói "3 lần" [TL] — **bản đang cài là 10**, tin phép đo.) Server im lặng ⇒ treo cả phút (đã đo ~59 s ở client tín hiệu) ⇒ vòng lặp ngừng gửi heartbeat cTrader.
- Cho state: timeout 1–2 s, `Retry(NoBackoff(), 1)`, `health_check_interval` ~15 s, `socket_keepalive`, 1 kết nối/process; gom nhiều lệnh bằng pipeline/Lua để giảm vòng đi-về [Doc].
- Độ trễ vòng đi-về loopback: p50 **0,04 ms** (Python echo) [Đo]; doc: ~200 µs trên mạng 1 Gbit, ~30 µs với Unix socket [Doc].

**4.6 Bảo mật** [Doc]: Redis *"designed to be accessed by trusted clients inside trusted environments"*; `bind 127.0.0.1` + `protected-mode yes` (mặc định) + ACL: tắt `default`, tạo user riêng giới hạn khoá `~of10:*` và loại nhóm `-@dangerous`; tách user quản trị (INFO/CONFIG) khỏi user giao dịch. Mật khẩu để ở đâu do bạn quyết (hiện mọi secret nằm trong `config.yaml`).

**4.7 Khi nào mới dùng hàng đợi thật:** chỉ khi tách process (ví dụ OG đẩy "ý định lệnh" cho nhiều OF). Khi đó Streams hơn LIST (có ack/PEL/claim sẵn) [Doc][TL]. Với 1 process đồng bộ như OF10, queue chỉ thêm trạng thái trung gian mà không giảm rủi ro.

---

## 5. Số đo trên VM OF10 (2026-10-05, chỉ đo tạm; có nhiễu vì 4 bot đang chạy)

| Phép đo | Kết quả |
|---|---|
| Nền | Windows Server 2022 build 20348; **Microsoft Hyper-V Gen2** ("Virtual Machine", BIOS Hyper-V UEFI v4.1), đĩa "Msft Virtual Disk" SAS; 2 vCPU; RAM 6,0 GB (còn 3,2); C: còn 13 GB |
| Ghi bền kiểu AOF `always` (append 120 B + `fsync`, 600 lần) | p50 **2,55 ms**, p95 3,31, p99 5,22, max 11,2 |
| Ghi không fsync (kiểu `everysec` trên đường lệnh) | p50 0,004 ms |
| SQLite commit — rollback journal DELETE + FULL (đang dùng) | p50 **9,8–10,1 ms**; p95 11,5–18 ms khi yên, có đợt p95 233 ms / p99 346 ms khi nhiễu |
| SQLite — WAL + FULL | p50 **2,74 ms**, p95 3,42 |
| SQLite — WAL + NORMAL (không fsync mỗi commit; **không bền** khi mất điện [Doc]) | p50 0,05 ms |
| TCP loopback request/response | p50 0,039 ms, p95 0,15 ms |
| Ghi sổ thực tế của OF10 (xấp xỉ bằng sự kiện nhật ký) | 13–51 lần/ngày/account; đỉnh 1 giây: 4–6; đỉnh 10 giây: 4–10 |
| Lệnh → cTrader ACCEPTED (21 lệnh) | p50 **283 ms**, p95 314 ms |
| Nhận tín hiệu → ACCEPTED trong OF | p50 **679 ms**, p95 1787 ms (trước khi gửi p50 396 ms — gồm 1 vòng hỏi số dư tới cTrader [Suy luận]) |
| Tín hiệu tới OF sau khi nến đóng | p50 **73 s** (n=29); nến tới replica OG18 sau 7,3–10,5 s (n=16) |
| Redis OG8 / OG18 | 8.0.5 Linux; OG8 `master` 0 replica, AOF tắt; OG18 `slave` của AEN, ghi được, AOF tắt, `notify-keyspace-events=hK` |

Giới hạn của phép đo: dùng `os.fsync` (Windows → `FlushFileBuffers`, cùng nguyên thủy mà một Redis native dùng, nhưng chưa chạy Redis thật); đĩa ảo VHDX; nhiễu từ 4 bot; mỗi phép đo 300–600 mẫu; đuôi (p99) không ổn định.

Quan sát phụ (không thuộc Redis): nếu mục tiêu là đặt lệnh nhanh hơn, khoản lớn nhất trước khi gửi là vòng hỏi số dư tới cTrader (~280 ms/lệnh) — là giả thuyết, chưa profile.

---

## 6. Chạy Redis 6380 trên Windows Server 2022 — các hướng và bằng chứng [TL trừ khi có ghi chú]

| Hướng | Bằng chứng | Đánh giá cho VM này |
|---|---|---|
| **Memurai** (Janea) | Bản 8.2.0 GA ngày 2026-09-23, "on par with Redis Open Source 8.2.10"; Windows Server 2016 trở lên; chạy như Windows service; "same data persistence options as Redis 7 with the AOF and RDB"; redis.io gọi là *official Redis partner for Windows*. **Bản Developer: "Usage … in a production environment is prohibited"**, tự tắt sau 10 ngày; có trial Enterprise 90 ngày; **giá chưa tìm thấy**; bản 4.x hết hỗ trợ 2026-11-30 | Khả thi nhất về kỹ thuật, nhưng **cần giấy phép trả phí**, bản GA mới 2 tuần (độ trưởng thành), và phải tự kiểm `appendfsync always`/`WAITAOF`/ACL (E1–E5). Nên thử bằng trial 90 ngày |
| **WSL2** | WSL cài được trên Server 2019+ (`wsl.exe --install` + restart); WSL2 trong VM cần **nested virtualization**; trên Hyper-V host: `Set-VMProcessor -VMName <VM> -ExposeVirtualizationExtensions $true` (host admin làm; thường phải tắt VM). Khởi động WSL lúc boot không cần đăng nhập: *không có tài liệu*; issue microsoft/WSL#9346 "not planned"; VM WSL dừng khi "no open file handles" | Host là Hyper-V [Đo] nên có đường đi, nhưng **phụ thuộc admin host**, cần restart VM (4 bot dừng), có rủi ro tự dừng/khởi động. Phương án B nếu Memurai không đạt |
| **Docker** | Docker Desktop *"not supported on server versions of Windows"*; engine trên Server chạy container **Windows**; image Redis chính thức là Linux; *"Host networking does not work with Windows containers"* | **Không khả thi** theo đúng sơ đồ Docker Compose + host network |
| **Cổng Redis không chính thức** (tporadowski 5.0.14.1, 2022-02; Microsoft Open Tech 3.2, lưu trữ 2021) | Không còn bảo trì; Redis 5 không ACL/`WAITAOF`; CVE-2025-49844 ảnh hưởng *"All"* phiên bản | **Không khuyến nghị** cho sổ lệnh |
| **Garnet** (Microsoft, MIT, chạy native Windows, v2.2.0 2026-10-01) | `WAIT`/`WAITAOF` và Streams **không hỗ trợ**; có cờ `--aof-commit-wait` | Chỉ cân nhắc nếu chấp nhận bộ lệnh hạn chế và tự kiểm độ bền khi crash; chưa có bằng chứng về độ bền |
| **Valkey / Dragonfly** | Valkey "not officially supported on Windows"; Dragonfly cần Linux | Loại |
| **Máy Linux khác trong LAN** (Redis chính thức, AOF `always`) | — [Suy luận] | Độ trễ thêm ~0,2 ms (không đáng kể so với 283 ms) nhưng trái ý "cùng máy", thêm phụ thuộc mạng và một máy phải vận hành; có thể phục vụ chung OF10/11/12 |

Ghi chú: giá Memurai, hỗ trợ chính thức Server 2022 cho Memurai 8.2, độ bền qua VHDX/hypervisor, Redis trên WSL1 — **chưa xác minh**.

---

## 7. Đối chứng thẳng thắn: Redis 6380 vs chỉnh SQLite

| Tiêu chí | SQLite hiện tại | SQLite WAL+FULL (đổi 1 dòng) | Redis 6380 `always` |
|---|---|---|---|
| Độ bền khi mất điện | *"not necessarily durable"* ở chế độ rollback [Doc] | ACID đầy đủ [Doc] | ghi trả lời sau fsync [Doc][Src]; AOF cắt cụt vẫn nạp được [Doc] |
| Commit p50 [Đo] | ~10 ms | **2,7 ms** | **~2,6 ms** (+ ~0,05 ms RTT) |
| Phụ thuộc thêm | không | không | một dịch vụ (và giấy phép nếu Memurai); hỏng ⇒ phải dừng đặt lệnh |
| Chia sẻ / quan sát từ ngoài | không | không | **có** (dashboard, nhiều account/VM) |
| Đúng sơ đồ mentor | không | không | **có** |
| Chi phí vận hành | thấp | thấp | cao hơn (dịch vụ, ACL, AOF, giám sát) |

Kết luận trung thực: nếu mục tiêu chỉ là *bền hơn và nhanh hơn*, SQLite WAL+FULL đạt ngang Redis với rủi ro/chi phí thấp nhất. Nếu mục tiêu là *đúng kiến trúc mentor và dùng chung state*, Redis 6380 là đúng hướng — khi đó áp dụng 4.1–4.6.

---

## 8. Cấu hình Instance 2 đề xuất (để kiểm chứng ở E1–E6, chưa áp dụng)

```
bind 127.0.0.1 -::1
port 6380
protected-mode yes
user default off
# user of10 on >(mật khẩu do bạn quyết) ~of10:* +@all -@dangerous    ; user quản trị riêng cho INFO/CONFIG
appendonly yes
appendfsync always
no-appendfsync-on-rewrite no
aof-use-rdb-preamble yes
aof-load-truncated yes
save 900 1 300 10 60 10000
stop-writes-on-bgsave-error yes
maxmemory 512mb
maxmemory-policy noeviction
tcp-keepalive 300
latency-monitor-threshold 50
dir <thư mục riêng trên C:, loại khỏi quét antivirus>
```
Các giá trị mặc định đã đối chiếu với `redis.conf` nhánh 8.0 [Src]; bản Windows (Memurai) có thể khác tên/giá trị — phải đối chiếu tài liệu Memurai.

---

## 9. Thí nghiệm kiểm chứng trước khi quyết (chưa chạy — cần có Redis)

- **E1** `redis-benchmark`/script: độ trễ ghi `always` vs `everysec` trên đúng đĩa này (p50/p99), 1 và 4 client song song (xem group commit).
- **E2** Giết tiến trình Redis đột ngột trong lúc ghi liên tục: `always` không mất lệnh đã OK; `everysec` mất ≤1 s (đếm).
- **E3** Reset cứng một bản sao VM (nhờ admin Hyper-V) để mô phỏng mất điện; kiểm số lệnh còn lại.
- **E4** Đầy đĩa / lỗi ghi AOF → client nhận `-MISCONF` hoặc Redis thoát; OF phải fail-closed và tự hồi phục.
- **E5** `maxmemory` thấp + `noeviction` → `-OOM`; `-LOADING` khi nạp AOF lớn; xác nhận phân loại lỗi ở client.
- **E6** Khởi động lại dịch vụ và cả VM: tự lên, dữ liệu còn, thời gian nạp AOF.
- **E7** Test song song hai backend (SQLite/Redis) cùng kịch bản trước khi chuyển account nào.
- **E8** Diễn tập di trú trên bản sao 4 file SQLite: so từng bản ghi, chạy lại được, SQLite nguyên vẹn làm đường lui.
- **E9** (nếu mentor chọn Streams) mô phỏng ngắt consumer giữa chừng: PEL giữ tin, `XAUTOCLAIM` nhận lại, không đặt trùng.
- **E10** Xác nhận `WAITAOF` có trên build được chọn và đã vá PR #13793.

---

## 10. Rủi ro và điều chưa biết

1. Chưa chạy được Redis thật trên VM này; mọi số "Redis" ở mục 5 là xấp xỉ qua `fsync`.
2. Memurai: giá, hỗ trợ Server 2022 chính thức, `appendfsync always`/`WAITAOF`/ACL/Streams/Lua chỉ gián tiếp [TL].
3. Phép đo `WAITAOF` dưới `everysec` (chờ ≤ ~1 s) là suy luận từ mã nguồn, chưa đo.
4. `ProtoOAOrderListReq`: giới hạn khoảng thời gian chưa xác minh.
5. Nhiều trích dẫn của tác tử phụ đi qua bộ tóm tắt của công cụ fetch, chưa kiểm từng byte; trích dẫn quyết định (persistence, `WAITAOF`, Pub/Sub, keyspace, replica ghi được, PR #13793, SQLite synchronous) tôi đã tự đọc lại.
6. Không tìm thấy bài viết kỹ thuật uy tín nào mô tả dùng Redis Streams/hash làm sổ lệnh giao dịch; phần "thực tế ngành" là khoảng trống bằng chứng. Bằng chứng gần nhất về mất dữ liệu: *"acknowledged updates can be lost"* (AWS, về Redis tự quản) và Jepsen về Sentinel/Redis-Raft [TL].
7. Dữ liệu đo bị nhiễu bởi 4 bot đang chạy; đuôi p99 không đáng tin.

## 11. Câu hỏi cho mentor
1. Mục tiêu chính của Instance 2: chia sẻ/quan sát state, hay độ bền/hiệu năng? (vì SQLite WAL+FULL đạt ngang về bền/tốc độ.)
2. Chấp nhận `appendfsync always` (lệch `everysec`) cho Instance 2 không?
3. DB1 (bản lưu tín hiệu) có thể đặt trên Redis master có AOF, thay vì replica ghi được không AOF?
4. Hosting trên Windows: chấp nhận Memurai trả phí / bật nested virtualization + WSL2 / đặt Instance 2 trên máy Linux?
5. Có muốn chuyển kênh tín hiệu sang Streams + consumer group (cần Redis phía OG bền)?

---

## 12. Nguồn
**Tài liệu/mã nguồn tôi tự đọc:**
- Persistence: https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/
- WAITAOF: https://redis.io/docs/latest/commands/waitaof/ · PR sửa lỗi: https://github.com/redis/redis/pull/13793
- Latency: https://redis.io/docs/latest/operate/oss_and_stack/management/optimization/latency/
- Pub/Sub: https://redis.io/docs/latest/develop/pubsub/ · Keyspace notifications: https://redis.io/docs/latest/develop/pubsub/keyspace-notifications/
- Streams: https://redis.io/docs/latest/develop/data-types/streams/ · Idempotency (8.6): https://redis.io/docs/latest/develop/data-types/streams/idempotency/
- Replication: https://redis.io/docs/latest/operate/oss_and_stack/management/replication/ · Security: https://redis.io/docs/latest/operate/oss_and_stack/management/security/ · ACL: https://redis.io/docs/latest/operate/oss_and_stack/management/security/acl/
- redis.conf 8.0: https://raw.githubusercontent.com/redis/redis/8.0/redis.conf · mã nguồn: https://github.com/redis/redis/blob/8.0/src/aof.c , `server.c`, `replication.c`
- SQLite: https://www.sqlite.org/pragma.html#pragma_synchronous · https://www.sqlite.org/wal.html
- Cục bộ: `ctrader/src/engine/proto/OpenApiMessages.proto` (dòng 101, `clientOrderId`), `OpenApiModelMessages.proto` (dòng 384), thư viện `redis-py 8.1.0` đang cài.

**Do tác tử phụ báo (chưa kiểm từng chữ):**
- Redis trên Windows: https://redis.io/docs/latest/operate/oss_and_stack/install/
- Memurai: https://www.memurai.com/get-memurai · https://docs.memurai.com/en/check-aof-rdb · https://dist.memurai.com/releases/Memurai-Developer/8.2.0/MemuraiDeveloperFiles/Release-Notes.txt
- Cổng không chính thức: https://github.com/microsoftarchive/redis · https://github.com/tporadowski/redis/releases.atom · https://github.com/redis/redis/security/advisories/GHSA-4789-qfc9-5f9q
- WSL trên Server: https://learn.microsoft.com/en-us/windows/wsl/install-on-server · https://github.com/microsoft/WSL/issues/9346
- Docker: https://docs.docker.com/desktop/setup/install/windows-install/ · https://docs.docker.com/engine/network/drivers/host/
- Garnet: https://microsoft.github.io/garnet/docs/commands/api-compatibility · Valkey: https://valkey.io/topics/installation/
- LMOVE: https://redis.io/docs/latest/commands/lmove/ · Transactions: https://redis.io/docs/latest/develop/using-commands/transactions/
- Stripe: https://stripe.com/blog/idempotency · https://brandur.org/idempotency-keys · FIX ClOrdID: https://orchimate.org/fixtrading/fix-latest/fields/ClOrdID
- Độ bền/replication: https://redis.io/docs/latest/operate/oss_and_stack/management/sentinel/ · https://jepsen.io/analyses/redis-raft-1b3fbf6 · https://www.allthingsdistributed.com/2021/11/amazon-memorydb-for-redis-speed-consistency.html
