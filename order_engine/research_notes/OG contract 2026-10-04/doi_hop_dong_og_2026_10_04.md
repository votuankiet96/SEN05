# Đổi hợp đồng OG → OF10 (ctrader/) — 2026-10-04

Trạng thái: **OF10 đã chạy code mới trên cả 4 account từ 23:27–23:29Z (acc4 restart lại 00:06Z)**. OF11/OF12: chưa đụng (xem mục 6).

## 1. Chỗ phụ thuộc hợp đồng cũ (trước khi sửa)

| Nơi | Phụ thuộc cũ |
|---|---|
| `src/config.yaml`, `config.example.yaml` | `redis.key_prefix: L_SIGNAL`, `combo.pubsub_channel: og:events:signals`, `ma_cross.pubsub_channel`; mỗi account `risk.ksl` + `risk.legs_ktp` (hằng số cố định) |
| `src/configuration.py` | `RedisConfig.key_prefix`, `ComboConfig.pubsub_channel`, nhánh chọn kênh/`TBD` trong `load_config`, `ksl`/`legs_ktp` bắt buộc |
| `src/strategies/og_signal.py` | `SignalSpec.key_suffix` (`..._COMBO`/`..._MA_CROSS`), `poll_once` đọc trigger, `parse_trigger` (`symbol,timeframe,strategy,stamp`), tự dựng khoá `{prefix}_{SYM}_{TF}_{SUFFIX}:{stamp}` rồi **HGETALL**, lọc theo `strategy` vì kênh dùng chung |
| `src/strategies/combo.py`, `macross.py` | `_parse_trigger`, `key_suffix`, docstring |
| `src/main.py` | `adapter.subscribe(redis_client, config.combo.pubsub_channel)`, `pubsub.close()`, thông báo khởi động in `kSL/kTP` cố định |
| `src/engine/record/journal.py` | cột `og_ksl/og_ktp/og_stop_loss/og_take_profit` đọc từ `raw` (OG nay không gửi → luôn NULL), ngữ cảnh `ksl` cố định, comment `L_SIGNAL_*` |
| tests | `_parse_trigger`, `key_prefix`, `pubsub_channel`, khoá `L_SIGNAL_*`, `ComboConfig(pubsub_channel=…)`, `config.risk.ksl` |

Đã **không** phụ thuộc sẵn (nên không đổi): `parse_signal` vốn đã bỏ qua `stopLoss/takeProfit/ksl/ktp`; sizing/orders/posman đã tính SL/TP từ ATR (STOP: giá tuyệt đối từ `stopPrice`; MARKET: khoảng cách tương đối từ giá khớp).

## 2. Hợp đồng mới (đã xác minh trên Redis OG8 thật)

- OF10 đọc **OG8** (10.11.12.8, db 1; tên symbol OG8: DE40/GOLD/J225/US30…). OG18 là nguồn của OF11.
- Kênh = LIST = tiền tố HASH: `L_CHANNEL_{COMBO|MACROSS}_{SYMBOL}_{TF}`; HASH `{kênh}:{stamp}` (UTC, giờ mở nến, TTL 7 ngày); LIST dùng RPUSH → **stamp mới nhất ở cuối**. `L_OG_*` giữ cùng dữ liệu.
- Message = JSON đúng các field của HASH; mọi giá trị là chuỗi (`"atr":"52.85"`, `"expirationTimestamp":"1791165600"`).
- Đính chính của OG: tên kênh/key viết **MACROSS**; field `strategy` và `clientOrderId` vẫn `ma_cross`. Lúc 23:02Z Redis vẫn còn key `MA_CROSS`; đến 23:40Z chỉ còn `MACROSS`.

## 3. Thiết kế OF (file duy nhất biết Redis: `strategies/og_signal.py`)

1. `subscribe`: đúng 1 kênh cho mỗi (symbol, timeframe) đã đăng ký của account (acc4 = 44 kênh).
2. Message → `decode_message` → `process_signal` (không HGETALL để lấy dữ liệu).
3. Quét bù (`reconcile`): pipeline `LRANGE kênh -10 -1` mỗi 30 s (lần đầu ngay sau subscribe, nên không có khe hở giữa subscribe và quét), `HGETALL` chỉ HASH chưa thấy. Tín hiệu đã xử lý hoặc đã hết hạn bị bỏ qua **lặng lẽ** (1 dòng log `SIGNAL_RECONCILE` tổng hợp).
4. Chống trùng theo `clientOrderId`: bộ nhớ trong `SignalFeed.handled_ids` + bảng bền `signals_seen` trong `state/<acc>/of.sqlite` (+ `has_sent_group` có sẵn). "Đã xử lý" được đặt sau mọi kết luận cuối (đặt / bỏ qua / từ chối); **không** đặt khi lỗi kết nối (sau reconnect quét bù thử lại) và **không** đặt khi chưa tới `valid_from` (đợi lượt quét sau).
5. Cửa sổ `valid_from <= now < expirationTimestamp` kiểm 3 lần: adapter, `posman.handle_signal`, `orders` ngay trước khi gửi từng leg. Dung sai 5 s ở **đầu** cửa sổ (lệch đồng hồ VM–OG) là hành vi cũ giữ nguyên; cuối cửa sổ không dung sai.
6. Message hỏng/thiếu/sai kiểu/NaN/`expirationTimestamp` tính bằng ms/channel không khớp payload → bỏ qua + log (`SIGNAL_MESSAGE_UNREADABLE` hoặc `SIGNAL_SKIPPED` kèm lý do), không ném lỗi.
7. SL/TP: `src/ksl_ktp.csv` (strategy,symbol,timeframe,ksl,ktp) — SL = giá vào ∓ kSL × ATR, TP = giá vào ± kTP × ATR. STOP: giá vào = `stopPrice`. MARKET: gửi khoảng cách tương đối, cTrader áp lên **giá khớp thật**. Thiếu dòng → `KSL_KTP_MISSING` (ERROR) + Discord, **không** đặt và **không** đảo chiều nhóm đang mở; cảnh báo ngay lúc khởi động (`KSL_KTP_TABLE_INCOMPLETE`).
8. `risk.ksl` trong config nay là **lỗi cấu hình** (không âm thầm bỏ qua); `risk.legs_ktp` chỉ dành cho account scale-out nhiều leg (2–4 phần tử, thay kTP của bảng; kSL vẫn từ bảng); account 1 leg bỏ dòng này.

## 4. File đã sửa/thêm (`ctrader/`, SHA-256 16 ký tự đầu)

| File | Hash | Ghi chú |
|---|---|---|
| `src/strategies/og_signal.py` | da4f700084d98afc | viết lại phần Redis (kênh, quét bù, chống trùng, bảng kSL/kTP) |
| `src/strategies/combo.py` | 6249983ad7c8cf29 | `key_token=COMBO`, `subscribe(client, config)`, bỏ `_parse_trigger` |
| `src/strategies/macross.py` | d82b1c5c8bd8aa01 | `key_token=MACROSS` |
| `src/configuration.py` | 444b1014c78e25a0 | `load_ksl_ktp`, `SlTpLevels`, `levels_for`, `missing_ksl_ktp`, `RedisConfig` mới, bỏ `pubsub_channel`/`key_prefix`, `risk.ksl` bị cấm |
| `src/main.py` | 2b20add31fea5b6f | `SignalFeed`, thông báo khởi động + cảnh báo thiếu dòng |
| `src/engine/state.py` | e773496f28abd21a | bảng `signals_seen` (thêm bảng, không đổi bảng cũ), `signal_handled`, `mark_signal_handled` |
| `src/engine/orders.py` | f881a229f0fb696b | tiền tố `WINDOW_EXPIRED`/`WINDOW_NOT_STARTED` (hành vi giữ nguyên) |
| `src/engine/record/journal.py` | 01de5c1272b9b45e | `signal_levels` ghi kSL/kTP thật dùng; bỏ `ksl` cố định khỏi ngữ cảnh |
| `src/ksl_ktp.csv` (mới) | aa133105167e728d | 44 dòng combo, mọi dòng 1.618/2.618 |
| `src/config.yaml`, `src/config.example.yaml` | (config thật có secret) / 816089b345004ad3 | mục `redis` mới, `ksl_ktp_file`, bỏ `ksl`/`legs_ktp` khỏi 4 account |
| `tests/test_og_contract.py` (mới) | 741b281301341ac8 | 47 test hợp đồng (a–e) |
| `tests/test_{posman,ma_cross,hardening,journal,combo_adapter,engine_smoke}.py` | — | cập nhật cho hợp đồng mới |

Giữ nguyên: sizing, posman, listener, converter, connection, proto, `of_ctrader.bat`, Scheduled Tasks, token, SQLite hiện có.

## 5. Kiểm định

- **Offline**: 300 test pass (253 cũ đã chuyển + 47 mới). Mutation: 16/16 đột biến bị test bắt (bỏ chống trùng, thiếu dòng→mặc định, đọc sai đầu LIST, tiêu thụ tín hiệu chưa tới giờ, bỏ chặn hết hạn, lỗi kết nối đánh dấu đã xử lý, subscribe kênh cũ, tên MA_CROSS, SL/TP sai phía, tra sai timeframe, kSL=0, expiration ms, kênh/payload lệch, bộ nhớ quét bù, mất dấu bền).
- **a)** Redis thật: bộ ghi chỉ-đọc PSUBSCRIBE `L_CHANNEL_*` bắt 3 message ma_cross thật (23:40Z, kênh `L_CHANNEL_MACROSS_*`); cả 3 **bằng HASH cùng tên từng field** (diff rỗng), mọi giá trị là chuỗi, stamp suy từ `bartime` = stamp trong tên HASH; 2/3 đã chạy qua `parse_signal` của OF cho cùng kết quả với HASH. COMBO: chưa có message mới nào trong lúc theo dõi (00:00Z không có tín hiệu combo); tín hiệu combo thật duy nhất (HK50 H1 22:00) đã qua đường quét bù.
- **b)** acc4 (44 kênh) khởi động 23:28Z: quét bù nhặt HASH `HK50 H1 BUY` còn hiệu lực → xử lý 1 lần (bị bỏ qua: `outside_symbol_trading_hours`, CN tối HK50 đóng cửa) → lưu `signals_seen`. Restart 00:06Z: `SIGNAL_RECONCILE duplicate=1 processed=0`, không xử lý lại, không báo lại. Offline: placed → restart ×2 (cả quét bù lẫn message kênh gửi lại) → đúng 1 lệnh.
- **c)** Offline: hết hạn → không gửi request nào (không hỏi số dư), báo 1 lần, không đảo chiều nhóm đang mở; kiểm lại ngay trước khi gửi từng leg; chưa tới giờ → đợi rồi đặt ở lượt quét sau; lệch đồng hồ ≤5 s vẫn đặt.
- **d)** Offline: dòng thiếu → không order/không hỏi số dư/không đóng nhóm cũ, `KSL_KTP_MISSING`, báo 1 lần; tổ hợp có dòng vẫn chạy; khởi động cảnh báo `KSL_KTP_TABLE_INCOMPLETE`; file CSV hỏng (cột thiếu, trùng khoá, 0, âm, NaN, inf, strategy lạ) bị từ chối lúc nạp config; thiếu file → không khởi động.
- **e)** Offline (proto thật): STOP BUY: SL < stopPrice < TP; STOP SELL: TP < stopPrice < SL; số lấy đúng dòng bảng (H1 1.618/2.618, H4 1.272/3.330) × ATR. MARKET BUY/SELL: chỉ `relativeStopLoss/relativeTakeProfit` dương (không có stopPrice/stopLoss/takeProfit tuyệt đối), làm tròn theo digits. Chạy thử với Redis thật + broker giả: HK50 BUY STOP 23866.0, ATR 52.85 → SL 23780.5, TP 24004.4 (đúng 23866 ∓ 1.618×52.85, + 2.618×52.85). **Chưa** thấy 1 lệnh STOP thật nào do tín hiệu mới đặt trên demo (chưa có tín hiệu combo placeable từ lúc chuyển); MARKET không có account ma_cross nào trên OF10 nên chưa chạy thật (đã chạy thật ở OF12 trước đó).
- **Triển khai live**: `--check` acc2 OK trước; sau đó acc2 → acc1 → acc3 → acc4 (+ acc4 lần 2); vị thế sau khởi động khớp ảnh chụp trước (acc1 1, acc2 1, acc3 0, acc4 10); SQLite `integrity_check = ok` ×8.
- **Sự cố nhỏ trong triển khai** (đã sửa, không ảnh hưởng giao dịch): lần đầu tôi match python↔account qua `cmd` cha **sau** `Stop-ScheduledTask` nên không match được gì; 5 python cũ (đang nghe hợp đồng đã chết) chạy song song ~3 phút với bản mới; không có sự kiện giao dịch nào trong khoảng đó; đã kill đúng 5 PID, xác nhận còn 4 python (1/account). Bài học ghi trong bộ nhớ.

## 6. OF11 / OF12 — chưa áp dụng (cần bạn quyết định)

- Tôi không truy cập VM OF11/OF12 (và SSH tới OG8 để đọc `ksl_ktp.csv` mới nhất đã bị bộ phân loại chặn: "Production Reads", tôi không tìm đường vòng).
- OF12 chạy cùng nhánh code với `ctrader/` hiện tại (OF10 đồng bộ từ OF12 ngày 2026-10-03) → bộ file ở mục 4 áp được nguyên xi; **OF11 chạy nhánh cũ hơn** (còn `exposure.py`) nên cần đồng bộ cả nhánh trước, không chỉ riêng hợp đồng.
- Việc cần làm trên mỗi VM: (1) chép file mục 4 (kèm `ksl_ktp.csv` **của OG đó**: OG18 dùng GER40/XAUUSD/JP225…, OG8 dùng DE40/GOLD/J225…), (2) sửa `config.yaml`: xoá `risk.ksl` mọi account (bắt buộc, loader từ chối nếu còn), xoá `combo.pubsub_channel`/`key_prefix`/`ma_cross.pubsub_channel` (bị bỏ qua nhưng gây hiểu nhầm), thêm `channel_prefix`/`reconcile_*`/`ksl_ktp_file` nếu muốn khác mặc định; account OF12 3 leg giữ `legs_ktp: [2.618, 3.330, 4.236]` (kTP của bảng bị ghi đè bởi danh sách này — đây là ngữ nghĩa tôi chọn, cần bạn xác nhận), (3) restart bằng đúng quy trình kill PID (xem bộ nhớ `of-token-chain-and-task-settings`), (4) `--check` trước.
- Tổ hợp mỗi OF đang chạy: **OF10** (đọc từ config.yaml thật): acc1 combo × {US30,J225,GOLD,BTCUSD} H1; acc2 combo US30 × {H1,H2,H3,H4}; acc3 combo US30/H1, J225/H2, GOLD/H3, BTCUSD/H4; acc4 combo × 11 symbol × H1–H4 = 44. **OF11/OF12**: chưa biết (config nằm trên VM của chúng).

## 7. Việc còn mở

- `ksl_ktp.csv` của OF10 là bản khởi tạo từ clone OG ngày 2026-09-30 (mọi dòng 1.618/2.618, trùng hằng số OF10 đang dùng) — **không** phải bảng walk-forward-optimize mới nhất của OG. Cần nhận bảng thật từ bạn/OG rồi thay file (restart acc).
- Chưa commit/push git (dual-push theo quy trình cũ chưa làm).
- Cần quan sát lệnh STOP thật đầu tiên do tín hiệu combo mới đặt (SL/TP/hết hạn trên server) và lần restart có lệnh vừa đặt.

---

## Cập nhật 2026-10-05 — thông báo OG#2 và chuyển OF10 từ OG8 sang OG18 (đã làm, 06:34Z)

**Thông báo OG#2 (OG18, ~06:16Z):** LIST/HASH chỉ còn `L_OG_*`; `L_CHANNEL_*` chỉ là tên kênh (không còn key); `og:events:signals` và `L_SIGNAL_*` bỏ hẳn; hạn hiệu lực combo = 3 nến sau khi nến đóng, ma_cross = 600 s; OG18 có 8 symbol (US30, US500, US100, GER40, HK50, JP225, XAUUSD, BTCUSD).

**Đo trước khi làm (06:22Z, chỉ-đọc):** 0 key `L_CHANNEL_*` trên OG8 lẫn OG18 → quét bù của OF10 bị mù; OG8 db1 chỉ còn `L_PastSignal_*` (32.505 key); OG8 ngừng giao tín hiệu live sau 04:01Z (tín hiệu BTCUSD H1 lúc 05:00Z có trên OG18 nhưng OF10 không nhận được); OG18 còn 6 subscriber trên `og:events:signals` (OF khác chưa chuyển).

**Đã đổi (bạn duyệt: "cứ stop OF10 và hiệu chỉnh trực tiếp"):**
- `configuration.py`: `redis.og_prefix` (mặc định `L_OG`, bắt buộc KHÁC `channel_prefix`), `redis.ignore_signals_before` (mốc UTC đổi nguồn).
- `strategies/og_signal.py`: `list_name`, `new_feed`; quét bù đọc LIST `L_OG_*` (HASH `<LIST>:<stamp>`), kênh Pub/Sub vẫn `L_CHANNEL_*`; bỏ qua tín hiệu có `valid_from` < mốc đổi nguồn (log `SIGNAL_BEFORE_CUTOVER`, không Discord, đánh dấu đã xử lý).
- `config.yaml`: host → `10.11.12.18`; symbol DE40→GER40, J225→JP225, GOLD→XAUUSD (acc1, acc3, acc4); `ignore_signals_before: 2026-10-05T04:02:00Z` (= ngay sau tín hiệu cuối OG8 giao, 04:01:25Z — KHÔNG phải lúc chuyển, để không bỏ sót tín hiệu BTCUSD 05:00Z còn hiệu lực); UK100/FR40/SP35 giữ đăng ký (OG18 không phát) chỉ để listener xử lý các vị thế đang mở.
- `ksl_ktp.csv`: 44 dòng combo theo tên OG18 (vẫn 1.618/2.618).
- Test: 300 → 316 (thêm 16: tên LIST/kênh, mốc đổi nguồn, validate config), toàn bộ pass.

**Vì sao cần mốc đổi nguồn:** cùng một tín hiệu, tên symbol khác (DE40 ↔ GER40) → `clientOrderId` khác → chống trùng theo id không nhận ra. Dry-run với OG18 thật (broker giả, không mốc) cho thấy OF sẽ vào lại US500/GER40 lúc 03:00 vừa được OG8 giao; DE40 vừa chạm SL lúc 06:07Z nên sẽ vào lệnh lần 2. Có mốc → GER40/US500 bị bỏ qua (`SIGNAL_BEFORE_CUTOVER`), US30/US500 (cùng tên ở hai OG) bị chống trùng theo id, BTCUSD được vào.

**Kết quả (06:33:51Z stop, 06:34:02–06:34:45Z start):** kill đúng 4 PID đã ghi trước (còn 1 python/account); SQLite backup 8 file trước khi dừng; vị thế trước/sau khớp (acc1 2, acc2 2, acc3 1, acc4 12 = 13 − DE40 đóng 06:07Z); 44 kênh subscribe trên OG18 (`PUBSUB NUMSUB` ≥ 1 cho cả 44; `L_CHANNEL_COMBO_US30_H1` = 4 account), OG8 = 0; quét bù lần đầu: BTCUSD H1 SELL STOP 85386.25 (SL 86157.5 trên, TP 84138.33 dưới) đặt ở acc1 và acc4; không lỗi nào.

### Nháp phản hồi gửi OG (mục 5 của thông báo) — bạn xem rồi gửi

> **[OF10 → OG] Phản hồi chuyển luồng tín hiệu — 2026-10-05**
> 1. **Kênh đã subscribe:** OF10 (4 account) SUBSCRIBE theo tên đầy đủ trên Redis og18 (10.11.12.18), từ 06:34:06–06:34:49 UTC ngày 2026-10-05: `L_CHANNEL_COMBO_{US30,US500,US100,GER40,HK50,JP225,XAUUSD,BTCUSD,UK100,FR40,SP35}_{H1,H2,H3,H4}` = 44 kênh (OF10 chỉ chạy combo, không subscribe MACROSS). `PUBSUB NUMSUB` hiện cho ≥1 trên cả 44 (vd `L_CHANNEL_COMBO_US30_H1` = 4). UK100, FR40, SP35 (12 kênh) OF chỉ giữ để xử lý vị thế cũ — xin OG xác nhận OG18 không phát cho 3 symbol này.
> 2. **Đã ngừng** nghe `og:events:signals` và đọc `L_SIGNAL_*`. OF10 cũng đã rời og8: OG8 ngừng phát tín hiệu live sau ~04:01 UTC hôm nay (tín hiệu cuối OF10 nhận từ OG8: 04:01:25Z) và DB1 og8 giờ chỉ còn `L_PastSignal_*` — xin xác nhận đây là chủ ý.
> 3. **Idempotent theo `clientOrderId`** (lưu bền trong SQLite, sống qua restart) và **reconcile mỗi 30 s**: đọc 10 stamp mới nhất của mỗi LIST `L_OG_*` (cũ nhất ở đầu), HGETALL chỉ HASH chưa thấy, bỏ qua HASH đã hết hạn. Luôn kiểm `valid_from` (dung sai 5 s ở đầu cửa sổ do lệch đồng hồ) ≤ now < `expirationTimestamp` tại lúc hành động; không đặt bù tín hiệu đã quá hạn; message hỏng/thiếu field bị bỏ qua và log.
> 4. **Đối chiếu message ↔ HASH:** 04/10 (OG8) đã so 3 message thật với HASH cùng tên — khớp từng field, mọi value là chuỗi. Với `L_OG_*` trên og18, OF sẽ đối chiếu ở tín hiệu thật tiếp theo và báo lại nếu lệch.
> 5. **Đề nghị/câu hỏi cho OG:** (a) bảng KSL/KTP đã optimize cho OF — hiện OF dùng 1.618/2.618 cho mọi tổ hợp; (b) `expirationTimestamp` combo = 3 nến sau khi đóng: OF đọc thẳng từ field, không cần đổi gì; (c) nếu đổi tên field/kênh nữa xin báo trước để OF chuyển cùng lúc.
