# decision_engine — Kiến trúc & Quy chuẩn hệ thống

Tài liệu này là bản kiến trúc chung và quy chuẩn duy nhất của repo `decision_engine`
(hệ thống nội bộ, vận hành trên máy `og18`). Nó chỉ mô tả package còn tồn tại:
`de/` (DE chạy thật).
> [2026-12-22] Văn bản dưới đây mô tả máy `og18`; DE nay chạy trên máy `de8` (production, thay og18; DEC-DE-20261222-001). Nội dung nhắc og18 là lịch sử, không sửa.

> [2026-12-23] TASK-DE-20261223-002 (Pha 2, nhánh `de-config-hot`, chưa triển khai): config nay là các cụm trên Redis, mục 7.1 viết lại; các chỗ khác còn nhắc `upload_config`, `config_uploaded`, `keep_versions`, `L_CONFIG:{phiên bản}` hay sửa yaml rồi `--load-config` là mô tả của bản đang chạy trước Pha 2 (lịch sử), đọc theo 7.1.
> Tài liệu thiết kế đã duyệt của module DE, trước đây là `CLAUDE.md` (đổi tên ngày 2026-12-20, TASK-DE-20261220-001). Số mục 1-11 giữ nguyên: "CLAUDE.md mục X" trong hồ sơ cũ là mục X ở đây.
> Chỉ dẫn cho agent (quyền, quy trình, vai) thuộc AGE và `catchup.md`, không nằm ở đây. Nhật ký thay đổi theo ngày (16/11-06/12/2026) ở Phụ lục A; số đo bổ sung ở Phụ lục B; hệ thống liên quan ở Phụ lục C.
> Các dòng đánh dấu `[added from memory ...]` được thêm từ auto-memory lúc chuyển đổi; mọi chữ khác là nguyên văn bản cũ.

## Trạng thái lúc chuyển đổi (2026-12-20)

Nhãn: [V] đã kiểm ngày đó bằng cách ghi kèm; [I] suy ra; [U] chưa biết. Chỉ đọc, không sửa gì trên hệ thống.

- Kho git: nhánh `de-main` một commit `54c256e` [V `git log`, 2026-12-20]. Bản chuyển đổi nằm ở nhánh `de-migrate-claude-md` (chưa commit khi viết dòng này).
- Config đang chạy: phiên bản 23 [V dòng log `event=config_uploaded version=23 new_version=True` lúc 2026-12-03 14:26:16 UTC ở `de/logs/de_run_load_config.log` và `config_version=23` ở dòng khởi động của publisher]; `trading_hours.enforce: false` [V đọc đúng một khoá của `de_config.yaml`, 2026-12-20].
- Tiến trình: `de-publisher`, `de-runner@ma_cross`, `de-runner@combo`, `de-runner@macd`, `de-runner@sma20`, `de-chart` đều `active` [V `systemctl --user is-active`, 2026-12-20]; số lần restart và nội dung log chưa xem.
- Test: 699 test thu được [V `pytest de/tests --collect-only -q --tb=no`, 2026-12-20]; chưa chạy cả bộ.
- Chỗ bản văn bên dưới lệch hiện trạng (không sửa văn bản, xem `records/evidence/TASK-DE-20261220-001/findings.md`): mục 1 và 7.4 ghi config phiên bản 20 (kiểm 2026-11-25), hiện là 23 (F3); mục 3 và 10 nhắc `docs/DE_Workflow.html` và `docs/DE_Logic.html`, mục 3 và 7.1 nhắc `de/src/de_config.example.yaml`, cả ba KHÔNG có trong cây thư mục [V `ls`, `git ls-files`] (F1, F2).
## 1. Hệ thống này làm gì (và không làm gì)

**DE = Decision Engine.** Nhiệm vụ đúng 3 bước:

```text
nến ĐÃ ĐÓNG trong Redis  ->  chiến lược + yếu tố trend  ->  tín hiệu BUY/SELL cuối cùng trong Redis
```

1. Đọc nến (OHLC, mới nhất) mà hệ thống khác ghi vào Redis. DE **chỉ đọc** Redis nguồn. Từ 2026-12-03 DE còn đọc LỊCH GIAO DỊCH mà OE ghi (mục 4.6) trước khi phát tín hiệu; DE không nối sàn.
2. Mỗi chiến lược tìm nến có tín hiệu thô; mỗi yếu tố trend cho biết khung lớn đang
   ủng hộ hướng nào; `decision_engine.py` áp luật chốt (không nhìn trước tương lai,
   dời, hủy, bỏ).
3. Ghi tín hiệu cuối vào Redis đầu ra (LIST + HASH); **OE** (Order Engine,
   hệ thống khác, ngoài repo này) đọc bằng keyspace event `hset` của HASH đó và đặt lệnh (không còn kênh Pub/Sub: TASK-DE-20261223-001).

**Không làm trong repo này**: đọc SQL Server, đặt lệnh, tính khối lượng, đặt SL/TP,
Discord, xuất CSV, dashboard backtest. DE chỉ ghi `atr` để OE tự tính khối lượng.
Không có `sl_price`, `tp_price`, `ksl`, `ktp` ở bất kỳ đâu trong đầu ra.

**Một thứ trong repo** (DES, bản chạy thử trên nến ảo, đã chuyển khỏi repo ngày 2026-11-25: mục 6):

| Thư mục | Là gì | Nến lấy từ | Ghi vào |
|---|---|---|---|
| `de/` | DE chạy thật | Core AEN (`L_CANDLE_*` ở db0, Redis 6379), nguồn DUY NHẤT (nguồn OG8 đã bỏ 2026-11-17) | Redis `de` (127.0.0.1:6380) db0 |

**Hai chiến lược (mười profile), hai yếu tố trend đang đăng ký** (theo `de_config.yaml`
thật, phiên bản config 20, kiểm 2026-11-25; so với v19 chỉ bỏ mục `trade_chart:`, bảng dưới giữ nguyên):

| Chiến lược | Profile | Khung trigger | Loại lệnh | Hiệu lực | Dời tối đa | Cửa sổ chờ (timeout) | Yếu tố trend tham chiếu |
|---|---|---|---|---|---|---|---|
| `ma_cross` | `m5` | M5 | MARKET | `validity_seconds: 300` | `max_shift_bars: 3` | `trend_wait_seconds: 30` | `macd` @M10, `sma20` @M15 |
| `ma_cross` | `m10` | M10 | MARKET | `validity_seconds: 300` | `max_shift_bars: 3` | `trend_wait_seconds: 30` | `macd` @M15, `sma20` @M20 |
| `ma_cross` | `m15` | M15 | MARKET | `validity_seconds: 300` | `max_shift_bars: 3` (45 phút) | `trend_wait_seconds: 30` | `macd` @M20, `sma20` @M30 |
| `ma_cross` | `m20` | M20 | MARKET | `validity_seconds: 300` | `max_shift_bars: 3` | `trend_wait_seconds: 30` | `macd` @M30, `sma20` @M45 |
| `ma_cross` | `m30` | M30 | MARKET | `validity_seconds: 300` | `max_shift_bars: 3` | `trend_wait_seconds: 30` | `macd` @M45, `sma20` @H1 |
| `ma_cross` | `m45` | M45 | MARKET | `validity_seconds: 300` | `max_shift_bars: 3` | `trend_wait_seconds: 30` | `macd` @H1, `sma20` @H2 |
| `ma_cross` | `h1` | H1 | MARKET | `validity_seconds: 300` | `max_shift_bars: 3` (3 giờ) | `trend_wait_seconds: 30` | `macd` @H2, `sma20` @H3 |
| `ma_cross` | `h2` | H2 | MARKET | `validity_seconds: 300` | `max_shift_bars: 3` (6 giờ) | `trend_wait_seconds: 30` | `macd` @H3, `sma20` @H4 |
| `combo` | `m30` | M30 | STOP | `validity_bars: 3` (3 nến M30 = 90 phút) | `max_shift_bars: 0` (không dời) | `trend_wait_seconds: 30` | `macd` @H1 |
| `combo` | `m45` | M45 | STOP | `validity_bars: 3` (3 nến M45 = 135 phút) | `max_shift_bars: 0` (không dời) | `trend_wait_seconds: 30` | `macd` @H2 |

**Profile (2026-11-18):** một chiến lược là MỘT hàm `detect` với MỘT bộ tham số (`file`,
`params`, dùng chung), và có một hay nhiều **profile** (`profiles:` trong config), mỗi
profile là một cách chạy nó: khung trigger, symbol, `atr_period`, `max_shift_bars`,
hiệu lực, cửa sổ chờ nến trend (`trend_wait_seconds`), loại lệnh và các yếu tố trend tham chiếu. Phần khai ở mức chiến lược là giá trị
chung, mỗi profile ghi đè từng trường theo ý (hiệu lực: profile khai `validity_seconds`
hay `validity_bars` thì cách còn lại của phần chung bị bỏ). `profiles:` là BẮT BUỘC (từ 2026-11-26;
cách khai cũ không có `profiles:` đã bỏ). Mọi profile của một
chiến lược dùng chung tên trong key kết quả/kênh/`clientOrderId` (`ma_cross` →
`MACROSS`; khung phân biệt chúng). OE nghe kênh tín hiệu bằng SUBSCRIBE theo danh sách tên
(kiểm 2026-11-23), nên kênh của một khung mới (M5, M10, M15, M20, M30, M45, H1, H2) chỉ tới OE sau khi
OE khai thêm nó.

**Đa khung thời gian (2026-11-23):** mỗi yếu tố trend của một profile khai khung RIÊNG (`trend:
{macd: M10, sma20: M20}`), không bắt buộc cùng khung; epoch, cửa sổ chờ và bỏ tín hiệu tính riêng từng yếu tố
(`decision_engine` đã làm vậy từ trước, không đổi mã). Quy ước hiện hành do chủ hệ chốt: `macd` lấy khung kế,
`sma20` lấy khung kế nữa trong dãy M5, M10, M15, M20, M30, M45, H1, H2, H3, H4 (đúng các khung trong
`redis.candles.timeframes`), tức m5 (M10, M15), m10 (M15, M20), m15 (M20, M30), m20 (M30, M45), m30 (M45, H1),
m45 (H1, H2), h1 (H2, H3), h2 (H3, H4): mỗi profile dùng 3 khung khác nhau (1 trigger, 2 khung trend), mỗi yếu tố
được tham chiếu bằng cơ chế reality epoch riêng ở khung của nó. Combo không đổi (chỉ `macd` @H1 và @H2).

Yếu tố trend: `macd` (dấu MACD Histogram 5/25/5; MA Cross dùng ở M10, M15, M20, M30, M45, H1, H2 và H3,
Combo dùng ở H1 và H2, nên runner `macd` chạy ở tám khung M10, M15, M20, M30, M45, H1, H2, H3), `sma20`
(close so với SMA 20; MA Cross dùng ở M15, M20, M30, M45, H1, H2, H3 và H4 nên runner `sma20` chạy ở tám
khung đó). Loại yếu tố
`break` (chiều lần phá đỉnh/đáy của N nến trước) vẫn có trong code nhưng chưa chiến lược
nào tham chiếu; Combo từng dùng `break20` @M45 đến 2026-11-16. Hai chiến lược chạy trên 8 symbol của nguồn nến duy nhất (Core AEN: US30, US500,
US100, GER40, HK50, JP225, XAUUSD, BTCUSD). Nguồn `og8` (7 symbol EURUSD, GBPUSD,
USDCAD, USDJPY, FR40, SP35, UK100) đã bỏ khỏi DE ngày 2026-11-17: config, 5 dịch vụ và các
khoá của 7 symbol đó ở db0 đã xoá. Từ 2026-11-26 mã chỉ còn MỘT nguồn nến (khai thẳng ở `redis.candles`; bộ máy nhiều nguồn và
`test_sources.py` đã bỏ). Đây là **cấu hình**, không phải mã: đổi bằng
`de_config.yaml`, xem mục 5 và 7.

> [added from memory 2026-12-05, TASK-DE-20261220-001] Chiến lược (`ma_cross`, `combo`) và yếu tố trend (`macd`, `sma20`) hiện chỉ là module demo để hoàn thiện hệ thống; trọng tâm là nền tảng DE (kiến trúc, luồng sự kiện, luật chốt và epoch, phát hành, chịu lỗi, hiệu năng, vận hành). Trong tài liệu, báo cáo, audit: không phân tích luật chiến lược hay tỷ lệ tín hiệu theo chiến lược trừ khi được hỏi; nêu chúng một câu là module cắm vào hợp đồng `detect` / `bias_*`; số đo ưu tiên số đo hệ thống.

## 2. Nguyên tắc làm việc — bắt buộc tuân thủ khi sửa/thêm code

- **Mỗi file một trách nhiệm duy nhất** (bảng ở mục 3). Vai trò được khoá bằng mã
  trong `tests/test_architecture.py`, không chỉ bằng lời.
- **Phụ thuộc một chiều, không vòng lặp**. Sơ đồ cho phép nằm ở `ALLOWED_IMPORTS` của
  `test_architecture.py`; thêm file vào `src/` mà không khai ở đó thì test fail.
- **Chỉ `redis_connector.py` được nối Redis** (`redis.Redis(...)`, nghe keyspace,
  kiểm cờ, ghi nguyên tử bằng `eval`, hỏi một mốc đã ghi chưa bằng `exists` qua
  `hash_exists`, đọc/ghi config có phiên bản). `data_engine.py`
  chỉ đọc dữ liệu (`lrange`, `hmget`, `hgetall`) trên kết nối đã có. Mọi file khác
  không gọi lệnh Redis nào: quyết định ghi gì rồi giao cho `redis_connector`.
- **Tham số vận hành → `de_config.yaml`. Cấu trúc/logic → code.** Không có giá trị
  ngầm cho tham số vận hành: thiếu key thì `KeyError` nêu đúng đường dẫn, config sai
  thì không được nạp lên Redis. Tên chiến lược, tên yếu tố, khung, symbol, tham số, số
  nến dời, hiệu lực **không được viết cứng trong `.py`**. **Ngoại lệ đã biết** (giá trị KỸ THUẬT, chủ hệ chốt
  2026-11-26 giữ trong mã, không khai ở yaml): `configuration._REDIS_DEFAULTS` (socket timeout 5 s, connect timeout 5 s,
  health check 30 s, chờ nối lại 3 s; khai cùng tên ở `redis:` thì đè), `_SOURCE_MAX_BARS` = 1200 (số nến nguồn Core giữ;
  `redis.candles.source_max_bars` đè), `_RESULT_TTL_GAP_SECONDS` = 3 ngày (mục 4.5); kết nối cất config (`_store_client`) và
  kết nối nghe config (`_watcher_parts`) dùng mặc định của `redis_connector.make_client` (5 s / 5 s / 30 s); `_serve` chờ nối lại
  bằng hằng số 3 s của `_REDIS_DEFAULTS` (không theo `reconnect_delay_seconds` đè ở yaml).
- **Không có `__init__.py`** (package kiểu namespace). Chạy bằng
  `python -m de.src.<module>` từ đúng thư mục gốc repo. `tests/conftest.py`
  chèn gốc repo vào `sys.path`.
- **`strategies` (file trong `de_module/`) CHỈ quyết định khi nào có tín hiệu thô và
  hướng nào.** Không biết yếu tố trend, không dời, không tính giá vào lệnh/atr, không
  giữ tham số (nhận từ `configuration.py`).
- **`decision_engine.py` là thuần pandas**: không đọc/ghi Redis, không giữ tên chiến
  lược hay yếu tố nào. `decide` là hàm **xác định**: gọi lại với cùng dữ liệu cho cùng
  kết quả; chống ghi trùng là việc của `util.SignalWriter` + Lua script.
- **`indicator.py` chỉ tính chỉ báo thuần** (sma, ema, macd_hist, atr, prior_high,
  prior_low) và hai khối trạng thái (`last_break`, `alternating`), không import gì trong
  `src/`. Mỗi chỉ báo tự khai số nến warm-up của nó ngay trên hàm tính (`@warmup`); module
  chiến lược và yếu tố trend KHÔNG khai số nến nào (mục 4.5).
- **Test phải hermetic**: không Redis thật, không file log thật.
- **Không in nội dung `de_config.yaml` thật** (có mật khẩu Redis)
  ra terminal hay log; khi chạy test thì tránh traceback in repr config (dùng
  `--tb=no` nếu cần chạy thử).
- **Nội dung công cụ và giao diện nhìn thấy được bằng tiếng Anh.** [added from memory 2026-11-20] Launcher, dashboard, thông báo lỗi, lời nhắc `y/N` và bình luận trong script vận hành viết bằng tiếng Anh; tài liệu và bình luận trong `de/src` giữ tiếng Việt; câu trả lời cho chủ hệ trong trò chuyện bằng tiếng Việt.
- **Sửa code xong luôn chạy** `ruff`, `vulture`, `pytest` (mục 8) rồi **dọn artifact**
  (mục 9) trước khi coi là hoàn tất.

## 3. Kiến trúc — bảng trách nhiệm từng file

```text
de/
  deploy/
    de-runner@.service     Unit systemd user: --runner --lane %i (%i = tên module)
    de-publisher.service   Unit systemd user: --publisher
  src/
    main.py                Lối vào mỏng: đọc tham số dòng lệnh, bắt SIGTERM, giao cho
                           configuration.run_*. Ba vai trò: --runner, --publisher,
                           --load-config.
    configuration.py       Đọc + kiểm config, đăng ký chiến lược (và profile)/yếu tố, dựng việc cho
                           từng tiến trình, chạy vòng lặp sự kiện. Không chứa logic
                           tín hiệu.
    data_engine.py         Cửa vào DUY NHẤT của dữ liệu đọc vào: nến của nguồn và kết
                           quả module ở Redis đầu ra. Nghe keyspace theo đúng các cặp
                           cần, đọc cửa sổ nến có bộ đệm gia tăng. Đọc thêm `closing` và
                           `closingtime` của Core trên đúng những nến cần đối chiếu epoch
                           (`read_candle_close`; `closing` không vào bảng nến). `closingtime`
                           còn vào bảng nến thành cột `closingtime` (NaT nếu Core không ghi) và
                           `closing_times` cho giờ đóng THẬT của từng nến (mục 4.3 luật 1).
                           Giữ sổ chờ các cặp
                           nến mà event tới trước LIST của Core (`due_pairs`, `retry_in`,
                           `LIST_RETRY_DELAYS`, `LIST_WAIT_LIMIT_SECONDS`: mục 4.2). Đọc
    redis_connector.py     Cửa DUY NHẤT nối và ghi Redis: make_client, Link,
                           KeyspaceListener, keep_connected, write_list_hash(_many),
                           (không còn bản có sổ ghi nhận: bỏ ở TASK-DE-20261223-001),
                           hash_exists (chỉ đọc: một mốc đã ghi chưa),
                           trim_lists_before, write_config/read_config.
    util.py                Phía XUẤT BẢN: dựng tên key/kênh, nội dung HASH, hạn hiệu
                           lực; ModuleWriter (kết quả module), SignalWriter (tín hiệu
                           cuối, một lệnh Lua, không PUBLISH). Không tự gọi lệnh Redis.
    decision_engine.py     Sổ đăng ký ô quyết định + luật chốt tín hiệu (mục 4.3), kể cả
                           TrendWaits: sổ cửa sổ chờ nến trend (chỉ ở bộ nhớ, đồng hồ do
                           người gọi đưa vào), `Claim` (engine kết luận gì về từng yếu tố
                           ở mỗi nến đã quyết) và `confirm_epoch` (đối chiếu với `closing`/
                           `closingtime` của Core, mục 4.3). Thuần pandas; evaluate/decide
                           là hàm thuần.
    indicator.py           sma, ema, macd_hist, atr (Wilder seed bằng SMA, khớp
                           TradingView), prior_high, prior_low; khối trạng thái
                           last_break và alternating (bộ lọc xen kẽ của Combo); công
                           thức warm-up từng chỉ báo (@warmup, measure_warmup).
                           Không import gì trong src/.
    log.py                 Logging tập trung: MỘT RotatingFileHandler mỗi tiến trình.
    de_config.minimal.example.yaml Bản MẪU của de_config.yaml: không chiến lược, không bí mật, đẩy lên GitHub được (mục 7.1).
    de_module/
      mac_strategy.py      detect() của MA Cross.
      combo_strategy.py    detect() của Combo (kèm điều kiện xen kẽ).
      trend.py             Các yếu tố trend: bias_macd, bias_sma, bias_break.
    chart/                 Trình xem CHỈ ĐỌC, không phải tiến trình của DE (mục 7.4, 7.7): bật bằng `run_de.sh` mục 4
                           (unit tạm `de-chart`, cổng 8518). Không ghi, không nghe Redis, chỉ GỌI hàm đọc/tính của engine.
      chart_server.py      Flask: /, /audit, /stats và các /api/*; nạp config từ Redis mỗi 10 giây.
      chart_data.py        Trang Chart: nến, tín hiệu thô và cuối, các yếu tố trend; phần đọc tín hiệu dùng chung.
      audit_rules.py       Luật THUẦN của trang Audit: phép kiểm A-E, giờ ghi suy từ hạn lưu còn lại (PTTL),
                           giờ đóng nến trend mà DE đã dùng (`as_run_closes`, `CLOSE_TIME_LIVE_SINCE`).
      audit_data.py        Đọc Redis và dựng JSON cho trang Audit (kể cả phép F giờ giao dịch).
      stats_data.py        Đọc Redis và dựng JSON cho trang Thống kê: phễu thô, phát, epoch, OE (db3) và bảng chi tiết.
      chart_page.html, audit_page.html, stats_page.html   Ba trang; vendor/ giữ lightweight-charts.js v4.2.1.
  tests/                   Hermetic (mục 8).
  logs/                    Log thật (gitignored).

docs/DE_Workflow.html      Trang giải thích luồng DE từ nến vào tới tín hiệu ra (viết lại 2026-11-27:
                           16 hình, ví dụ tín hiệu thật).
docs/DE_Logic.html         Trang cơ chế quyết định, cách kiểm định và bằng chứng chạy 7 ngày (2026-11-28).
docs/DE_He_Thong.html      11 trang trình bày hệ thống DE (nút Trình chiếu hoặc phím F): kiến trúc, tiến trình và khoá Redis,
                           luồng xử lý, luật chốt và epoch, chịu lỗi, hiệu năng và độ chính xác 28/11-05/12/2026. Chiến
                           lược và yếu tố trend chỉ nêu là module demo. Là bản chụp ở config v23, không tự cập nhật; số
                           liệu và bộ dựng ở ~/de_backups/week_evidence_20261205/ (thư mục scripts/).
run_de.sh                  Launcher Linux cho DE: Start / Stop / Restart cả DE, mở Chart & Audit (mục 7.4).
.claude/settings.local.json  Cấu hình Claude Code cục bộ (không phải mã hệ thống).
graphify-out/              Đồ thị tri thức do /graphify sinh ra; không sửa tay.
```

**Chiều phụ thuộc cho phép** (đúng bằng `ALLOWED_IMPORTS`, đã được test khoá):

| File | Chỉ được import |
|---|---|
| `indicator`, `log`, `redis_connector`, `trading_hour` | không file nào |
| `data_engine` | `redis_connector` |
| `util` | `data_engine`, `redis_connector` |
| `decision_engine`, `de_module/*` | `indicator` |
| `configuration` | `data_engine`, `de_module`, `decision_engine`, `indicator`, `redis_connector`, `trading_hour`, `util`, `log` |
| `main` | `configuration` |
| `chart/chart_data` | `configuration`, `data_engine`, `decision_engine`, `indicator`, `util` |
| `chart/audit_rules` | `decision_engine` |
| `chart/audit_data`, `chart/stats_data` | `chart`, `configuration`, `data_engine`, `decision_engine`, `trading_hour`, `util` |
| `chart/chart_server` | `chart`, `configuration`, `redis_connector` |

## 4. Luồng dữ liệu và quy tắc quyết định

### 4.1 Hai loại tiến trình, chỉ nói chuyện qua Redis

```text
Redis nguồn (nến đã đóng)
   |  keyspace notification
   v
runner   (mỗi chiến lược HOẶC yếu tố trend một tiến trình)
   |  ghi kết quả module vào Redis đầu ra
   v
L_DE_*  (tín hiệu thô của chiến lược)    L_MODULE_TREND_*  (kết quả yếu tố trend)   [tên lấy từ redis.output.keys]
   |  keyspace notification (cả hai) + nến khung trigger của nguồn
   v
publisher  (MỘT tiến trình)
   |  epoch / cửa sổ chờ nến trend / dời / hủy / bỏ -> ghi tín hiệu cuối (không PUBLISH)
   v
L_CHANNEL_{CHIẾN LƯỢC}_{SYMBOL}_{KHUNG}  (LIST + HASH)   ->   OE đọc bằng keyspace event hset
```

- **runner** (`--runner --lane <tên>`): `<tên>` là khoá ở `strategies:` hoặc
  `trends:`. Mỗi nến mới của một cặp: đọc cửa sổ `snapshot_bars` cộng số nến warm-up của
  CHÍNH module (mục 4.5), chạy hàm đã đăng ký (`detect` của file chiến lược, hoặc
  `bias_<type>`), ghi các dòng của cửa sổ ghi (sau số nến warm-up đầu). Cặp có không quá
  số nến warm-up của module thì không ghi (log `warmup_incomplete`). Runner của một
  chiến lược chạy MỌI profile của nó (mỗi khung trigger một nhóm cặp, chung `detect` và
  `params`); runner của một yếu tố trend chạy mọi khung mà các profile tham chiếu nó.
- **publisher** (`--publisher`, MỘT tiến trình): với mỗi ô quyết định (chiến lược,
  symbol), đọc kết quả chiến lược, kết quả từng yếu tố trend và nến khung
  trigger rồi gọi `TrendWaits.decide` (bên trong là `evaluate`: epoch, dời, hủy; thêm cửa
  sổ chờ nến trend, mục 4.3 luật 5); sự kiện của bất kỳ ba loại dữ liệu đó đều đánh dấu ô
  cần đánh giá lại, và ô có nến vừa hết cửa sổ chờ cũng được đánh giá lại dù không có sự
  kiện nào (mục 4.2).
- Chết hay restart một tiến trình không kéo theo tiến trình khác; mất Redis thì tiến trình chờ rồi nối lại.
- Tên tiến trình systemd: `de-runner@<tên>.service`, `de-publisher.service` (từ 2026-11-26; trước đó
  `de-runner@<tên>.default`, `de-publisher@default`).

**Ai nghe cái gì, ghi vào đâu** (kiểm trực tiếp ở Redis bằng `CLIENT LIST` ngày 2026-11-22;
mỗi tiến trình có MỘT kết nối đọc và các kết nối nghe riêng vì một kết nối đã nghe thì không
đọc được):

| Tiến trình | Nghe keyspace (PSUBSCRIBE) | Đọc khi có sự kiện | Ghi |
|---|---|---|---|
| runner `ma_cross` | Core (127.0.0.1:6379 db0): mỗi (symbol, khung trigger) một mẫu `__keyspace@0__:L_CANDLE_{SYMBOL}_{KHUNG}:*` = 64 mẫu (8 symbol x M5, M10, M15, M20, M30, M45, H1, H2) | cửa sổ nến của cặp vừa đổi | `L_DE_MACROSS_*` ở Redis `de` (127.0.0.1:6380) db0 |
| runner `combo` | Core: 16 mẫu (8 symbol x M30, M45) | như trên | `L_DE_COMBO_*` |
| runner `macd`, `sma20` | Core: 64 mẫu mỗi runner (8 symbol x 8 khung: `macd` M10, M15, M20, M30, M45, H1, H2, H3; `sma20` M15, M20, M30, M45, H1, H2, H3, H4) | như trên | `L_MODULE_TREND_MACD_*`, `L_MODULE_TREND_SMA20_*` |
| publisher | Core: 64 mẫu nến khung trigger (8 symbol x M5, M10, M15, M20, M30, M45, H1, H2); Redis `de` db0: MỘT mẫu mỗi module `__keyspace@0__:L_DE_{MODULE}_*:*` (2 chiến lược) và `__keyspace@0__:L_MODULE_TREND_{MODULE}_*:*` (2 yếu tố) | nến khung trigger, kết quả chiến lược và kết quả các yếu tố trend của ô vừa đổi | `L_DE_*` + PUBLISH `L_CHANNEL_*` ở Redis `de` db0 |
| mọi tiến trình | Redis `de` db0: `__keyspace@0__:L_CONFIG:*` (1 mẫu) | phiên bản config mới | không ghi (nạp config bằng `--load-config`) |

Điều cần nhớ: (1) publisher KHÔNG nghe nến của yếu tố trend ở Core; nó biết một nến trend
đã đóng khi runner của yếu tố đó ghi dòng kết quả vào `L_MODULE_TREND_*` (sự kiện HSET ở Redis
`de`). (2) Chỉ sự kiện `hset` được xử lý và nó chỉ nói "HASH này vừa được ghi": mọi dữ liệu
đều đọc lại từ Redis. (3) Ngoài bộ đệm đọc và sổ cửa sổ chờ (mục 4.3 luật 5), các tiến trình không
giữ trạng thái nào: trạng thái nằm ở Redis (nến của Core, `L_DE_*` (thô), `L_MODULE_TREND_*`,
`L_CHANNEL_*` (tín hiệu cuối), `L_CONFIG`). (4) OE (ngoài repo) từng nghe kênh `L_CHANNEL_*` bằng SUBSCRIBE (quan sát 2026-11-23, trước TASK-DE-20261223-001, ghi ở mục "OE" cuối tài liệu); từ TASK-DE-20261223-001 không còn kênh: OE đăng ký keyspace event `hset` trên `L_CHANNEL_*` ở Redis `de` db0 (mục 5). (5) Từ 2026-11-26 publisher còn đọc thêm (HMGET) `closing` và `closingtime` trên nến Core của những nến VỪA được quyết
để đối chiếu epoch (mục 4.3): không nghe thêm gì, mỗi nến một lần, sau khi tín hiệu đã ghi. (6) Event `hset` của nến chỉ nói "HASH nến vừa được ghi", không nói LIST đã có mốc đó: Core ghi HASH rồi mới LPUSH và nến tới máy này qua replica (mục 4.2, 5).

### 4.2 Vòng lặp sự kiện (`configuration._run_loop`)

- Redis báo keyspace (HSET trên HASH của một mốc) → cặp bị đánh dấu "bẩn" → vòng lặp
  lấy từng việc bẩn và xử lý trên dữ liệu **mới nhất**. Nhiều sự kiện của cùng một
  cặp (ghi bù) gộp thành một lần xử lý.
- Lúc khởi động (`redis.candles.process_on_startup: true`) quét toàn bộ việc **một
  lần** để bù những gì đã tới khi tiến trình tắt. **Không có nhịp quét định kỳ**:
  thông báo rơi mất thì cặp đó chỉ được xử lý lại ở sự kiện kế tiếp hoặc lần khởi
  động lại. Một ngoại lệ có điều kiện: event nến tới TRƯỚC LIST (bullet kế).
- **Event tới trước LIST của Core (2026-12-02, dự phòng; chủ hệ chốt cách 1).** Redis 6379 là bản sao (replica)
  của Redis master Core AEN qua ZeroTier; mỗi nến Core ghi bốn lệnh rời `HMSET` (event `hset` bắn ở đây), `LPUSH`, `LTRIM`,
  `UNLINK`, nên LIST chỉ có nến sau lệnh thứ hai. Đo trên bản sao (MONITOR, 184 nến): khe hở `HMSET` tới `LPUSH` trung vị 0,04 ms,
  lớn nhất 0,5 ms, còn runner đọc LIST sau event khoảng 0,6 ms; thỉnh thoảng khe hở lớn hơn thì runner thấy HASH mà LIST chưa
  có nến, trả bảng cũ và bỏ qua im lặng, nến chỉ được xử lý khi nến kế tới (trễ đúng một khung): 8 ca từ 26/11 tới 01/12, mất 3 tín
  hiệu và 1 tín hiệu quyết bằng nến trend cũ. DE không được giả định event nghĩa là LIST đã có nến. Cách xử lý ở `DataEngine` (chỉ
  với nến; kết quả module do Lua ghi nguyên khối nên không có cuộc đua này): `_handle_message` nhớ mốc event mới nhất của mỗi cặp;
  sau mỗi `snapshot`, `_settle` so với nến mới nhất trong bảng: chưa bắt kịp thì cặp vào sổ chờ (giữ giờ LẦN ĐẦU thấy thiếu) và
  `due_pairs` báo lúc đọc lại theo `LIST_RETRY_DELAYS` (0,05, 0,1, 0,2, 0,5, 1, 2, 5 giây, rồi lặp 5 giây); thấy rồi thì ghi
  `candle_list_lagged` (kèm `waited_ms`, khe hở thật); quá `LIST_WAIT_LIMIT_SECONDS` (60 giây) thì ghi `candle_not_in_list` rồi bỏ.
  Vòng lặp nhận cặp tới hạn qua móc `due` (như `TrendWaits.due_cells`) và `wake` (số giây tới lần đọc lại gần nhất, để thức đúng lúc
  thay vì chờ trọn `wait_seconds`): runner dùng `engine.due_pairs`, `engine.retry_in`; publisher thêm các cặp nến khung trigger vào `due`
  qua `job.routes`. Không có nhịp quét: chỉ cặp đã phát hiện hụt mới có hẹn giờ, lúc bình thường không thêm lệnh Redis nào.
  Các hằng số là giá trị kỹ thuật để trong mã (như `_REDIS_DEFAULTS`), không phải khoá config.
- Publisher có thêm một lý do đánh dấu ô "bẩn" (2026-11-23): ô có nến vừa **hết cửa sổ chờ**
  (mục 4.3 luật 5) được đánh giá lại dù không có sự kiện nào, qua móc tuỳ chọn `due` của
  `_run_loop` (`TrendWaits.due_cells`). Vòng lặp publisher thức mỗi 0,1 giây
  (`_DECISION_WAIT_SECONDS`) nên hết cửa sổ được thấy đúng lúc. Runner không dùng móc này.
- Cần `notify-keyspace-events` có lớp `K` + `h` trên Redis nguồn, Redis đầu ra và
  Redis cất config. Thiếu thì `RuntimeError` nêu đúng lệnh `CONFIG SET` ngay lúc
  khởi động. Ngoại lệ (RISK-DE-026): Redis NẾN (mirror của AEN) cấm `CONFIG GET` nên không kiểm được cờ: DE ghi `WARNING event=notify_flags_unverified` rồi chạy tiếp; đọc được mà thiếu cờ thì vẫn lỗi; Redis đầu ra và config giữ kiểm chặt. Nếu cờ trên mirror thật sự bị tắt thì DE không nhận event nào và chỉ có cảnh báo này: sau khi bật phải thấy hàng module của nến đóng sau lúc Start. Menu không tính riêng cảnh báo này là lỗi.
- Mất Redis (`redis.RedisError`): ghi `event=redis_connection_lost`, đợi rồi nối lại
  (`redis_connector.keep_connected`). Lỗi của riêng một việc được cô lập
  (`event=process_failed`), không làm chết tiến trình.
- Có phiên bản config mới trên Redis → vòng lặp raise `_Reload`, tiến trình dựng lại
  việc từ phiên bản đó **không restart**. Chạy mà cấu hình sai thì thoát mã 1
  (`event=config_error`). (Công tắc `redis.enabled` đã bỏ 2026-11-26: muốn tắt DE thì dùng Stop DE của launcher.)
- **Công cụ canh cũng theo sự kiện, không polling.** [added from memory 2026-11-29] Muốn canh một sự kiện (log, Redis, tệp) thì dùng cơ chế đẩy (`tail -F`, keyspace notification, Pub/Sub), không `sleep` trong vòng lặp, không hẹn giờ tự dừng bằng vòng kiểm giờ. Đo một lần (replay, quét dữ liệu quá khứ) thì được. Muốn đổi DE để có sự kiện mới phải chờ chủ hệ chốt.

### 4.3 Luật chốt tín hiệu (`decision_engine.py`)

1. **Reality epoch (không nhìn trước tương lai).** Nến trigger đóng lúc `Ce` chỉ được
   nhìn nến của một yếu tố trend **đã đóng**, giờ đóng `<= Ce` (bằng nhau vẫn tính).
   `merge_closed_reference` chọn và ghép nến theo luật đó cho từng yếu tố: nến đã đóng gần
   nhất, không bao giờ nến đóng sau `Ce`. `reference_state` nói nến trend của một yếu tố lúc
   `Ce` đang ở đâu: `PRESENT` (đã có nến đóng đúng `Ce`: dùng nó), `DUE` (chưa có nến đóng
   đúng `Ce` mà nến trend mới nhất đã về cách `Ce` ĐÚNG MỘT độ dài khung, tức nến kế tiếp
   đáng lẽ vừa đóng: đây là **điểm epoch** của yếu tố đó, phải có nến) hoặc `NONE` (không
   phải điểm epoch, kể cả sang tuần mới hay nghỉ giữa phiên: dùng nến đã đóng gần nhất). Bảng
   trend rỗng cũng là `DUE`. DE tự sở hữu epoch: không có lịch giờ đóng/mở cửa và không nhờ
   Core; điểm epoch chỉ suy từ các nến trend đã về, và khi nến trend mới nhất cách xa hơn một
   độ dài khung thì KHÔNG suy gì (chỉ quan sát trong cửa sổ chờ, luật 5).
   **Giờ đóng của nến trend (2026-12-05).** `close_time` của mỗi dòng kết quả yếu tố là giờ đóng THẬT: trường
   `closingtime` Core ghi trên nến khi hợp lệ (sau giờ mở và không muộn hơn giờ mở cộng độ dài khung), ngược
   lại giờ mở cộng độ dài khung (`data_engine.closing_times`; nến Core ghi trước 26/11 04:10 UTC chưa có trường
   này). Nến cuối ngày bị CẮT lúc nghỉ phiên (22:00 UTC: nến H2 mở 21:00 đóng 22:00 chứ không phải 23:00; H3, H4
   và M45 cũng vậy; H1 trở xuống thì không vì 22:00 là ranh giới nến) nên đóng sớm hơn lưới. `PRESENT` và việc
   chọn nến dùng giờ đóng thật; `DUE`/`NONE` vẫn suy theo LƯỚI (giờ mở của nến trend mới nhất cộng độ dài khung),
   vì sau nến bị cắt khung vẫn mở nến kế theo lưới (dùng giờ thật ở đó thì nến H1 đóng 00:00 bị coi nhầm là điểm
   epoch của H2 và tín hiệu bị bỏ oan). `comment` ghi giờ MỞ thật của nến đã dùng (cột `open_time_<yếu tố>`
   mang từ kết quả yếu tố, không suy từ giờ đóng trừ độ dài). Trước đó `close_time` luôn là giờ mở cộng độ dài khung:
   nến cuối ngày bị coi là chưa đóng và nến trigger đóng lúc 22:00 dùng nến trend cũ hơn (5 nến từ 26/11, trong đó
   2 tín hiệu phát: Combo US500 M45 30/11 và MA Cross XAUUSD H1 04/12). Hệ quả khác: nến trigger đóng 23:00
   trùng giờ đóng THEO LƯỚI của nến bị cắt (21:00 + 2 giờ) nay là `NONE` (chờ cửa sổ rồi dùng nến bị cắt) thay vì
   `PRESENT` nhầm như trước. Phía trigger KHÔNG đổi: giờ đóng nến trigger vẫn là giờ mở cộng độ dài khung (trigger M45,
   H2 bị cắt lúc 22:00 chỉ làm `valid_from` lệch, không làm DE chọn sai nến trend).
2. **Mọi yếu tố cùng chiều thì phát; lệch thì dời.** Tín hiệu phát ở nến mà mọi yếu
   tố tham chiếu cùng chiều với nó. Có yếu tố ngược chiều thì xét tiếp nến kế, tối đa
   `max_shift_bars` nến sau nến tín hiệu, phát ở nến đầu tiên mọi yếu tố cùng chiều.
   `max_shift_bars` khai riêng từng profile: **MA Cross dời (3, ở cả năm profile)**,
   **Combo KHÔNG dời (0)**. Tín hiệu thô của Combo rất nhiều nên nến tín hiệu lệch trend thì bỏ
   luôn; MA Cross hiếm và theo trend thuần (mất tín hiệu đầu xu hướng là mất cả chuỗi)
   nên được chờ trend.
   Giá vào lệnh và `atr` lấy từ **nến phát**, không phải nến tín hiệu thô.
3. **Tín hiệu thô ngược chiều xuất hiện giữa chừng thì hủy** tín hiệu đang chờ.
4. **Hết số nến dời mà vẫn lệch thì bỏ.** Nến không có `atr` thì không phát.
5. **Cửa sổ chờ TỐI ĐA (2026-11-23; sửa 2026-11-29: luật B, chủ hệ chọn).** Epoch được xác định
   TRƯỚC: lúc đánh giá một nến cần quyết (nến tín hiệu thô và các nến dời của nó), `reference_state`
   cho từng yếu tố `PRESENT` / `DUE` / `NONE`. Nến mà MỌI yếu tố đã `PRESENT` được quyết NGAY (nến
   trend đóng đúng giờ đã về nên nến phải dùng đã chắc chắn, chờ thêm không đổi kết quả; không ghi
   mốc chờ). Mọi nến còn lại (còn yếu tố `DUE` chưa về, hoặc `NONE`: DE không biết thế nào là đủ
   vì nến đóng đúng giờ mà DE không suy ra trước vẫn có thể về) chờ TỐI ĐA `trend_wait_seconds` của
   profile (30 giây; timeout chỉnh trong config) kể từ LẦN ĐẦU DE đánh giá nến đó, kể cả khi không
   phải điểm epoch, rồi mới được quyết MỘT lần (`TrendWaits`; đã chờ đúng bằng hạn là hết cửa sổ);
   trong lúc chờ, nến trend về làm mọi yếu tố thành `PRESENT` thì quyết ngay lúc đó.
   Nến trend đóng đúng giờ đóng nến trigger mà DE không suy ra trước (đầu tuần, sau nghỉ phiên,
   nhịp nến đổi) vẫn kịp về trong cửa sổ và được dùng: DE quan sát chứ không đoán. Lúc quyết:
   yếu tố `PRESENT` dùng nến đó; yếu tố `NONE` dùng nến đã đóng gần nhất; **yếu tố `DUE` mà nến
   đóng đúng giờ đó chưa về thì bỏ hẳn tín hiệu thô**: nến về sau cũng không phát, không dời
   sang nến kế; log `event=signal_skipped reason=trend_late` đúng một lần (`waited_s` đo từ lúc
   bắt đầu chờ). Tín hiệu thô đã bỏ vẫn đứng trong bảng nên vẫn hủy được tín hiệu NGƯỢC chiều
   đứng trước nó. Nến trend đóng đúng giờ đó về SAU khi đã quyết bằng nến cũ hơn (yếu tố `NONE`)
   thì log WARNING `event=trend_arrived_after_decision` một lần: tín hiệu đã phát không rút lại
   được; nếu lần quyết trước chưa phát thì lần đánh giá sau theo nến đúng epoch có thể phát
   muộn trong hiệu lực. Nến cũ hơn nến mới nhất trong bảng nến coi như đã hết cửa sổ (khi độ
   dài khung trigger không ngắn hơn cửa sổ), nên restart không phải chờ lại cả chuỗi nến.
   Hệ quả: tín hiệu của nến còn yếu tố `DUE` / `NONE` phát muộn thêm cửa sổ chờ, khoảng 40-45 giây
   sau giờ đóng nến thay vì khoảng 13 giây (mô phỏng 2026-11-23 trên tín hiệu thật, khi luật còn chờ
   ĐỦ cho mọi nến: trung vị 39,2 giây, từ 34,5 tới 46,6); tín hiệu của nến mà mọi yếu tố đã `PRESENT`
   phát ngay khi nến trend cuối về (replay chỉ-đọc 2026-11-23 15:40 → 2026-11-29 14:41 UTC: nến trend
   cuối về sau nến trigger trung vị 2,1 giây, p95 4,9, lớn nhất 6,9; chỉ 212/1.040 nến đã quyết
   (20,4%) và 140/571 tín hiệu (24,5%) thuộc nhóm này; 571/571 tín hiệu phát lại khớp tín hiệu đã
   lưu; quyết sớm không phát hay bỏ thêm tín hiệu nào so với quyết sau cửa sổ). Đồng hồ là đồng hồ THẬT (`time.monotonic`, do `_run_decision_forever` đưa vào
   `TrendWaits`), không phải giờ nến hay giờ ảo: ở DES (bản chạy thử, đã chuyển khỏi repo, mục 6) giờ ảo nhảy 10 phút ảo mỗi mốc (khoảng 2
   giây thật) nên đo bằng giờ ảo thì một lần chờ vài trăm mili giây thật bị tính thành 600 giây
   (đã xảy ra 2026-11-22). Sổ (`decision_engine.TrendWaits`: mỗi ô một mốc "lần đầu thấy" cho
   mỗi nến đang chờ, các tín hiệu thô đã bỏ, các nến trend đang canh) chỉ ở bộ nhớ: restart
   hoặc nạp lại config thì mất và cửa sổ đếm lại (nối lại Redis thì còn). Hẹn giờ:
   `TrendWaits.due_cells` báo ô vừa hết cửa sổ cho vòng lặp (mục 4.2), vì không có sự kiện nào
   đánh thức ô đúng lúc đó.

Giá: MARKET → HASH không có field giá; STOP → `stopPrice` = High của nến phát (BUY)
hoặc Low của nến phát (SELL). `atr` là ATR (Wilder, chu kỳ `atr_period` của chiến
lược) tính từ chính nến phát.

Chờ không có hàng đợi riêng: cửa sổ chờ là một mốc trong sổ `TrendWaits`, và vòng lặp đánh giá
lại ô khi có sự kiện (nến hoặc kết quả mới về) hoặc khi mốc tới hạn. Publisher **không nhớ** đã
phát tín hiệu nào: mỗi lần đánh giá nó tính lại từ đầu, nên một tín hiệu đã phát vẫn được
tính lại ở các nến sau và ra cùng kết quả; `SignalWriter.publish` chặn ghi trùng. Điều
duy nhất nó nhớ là sổ cửa sổ chờ của luật 5.

**Cửa sổ xét lại (`lookback_bars`, 2026-11-17).** `decide` xét lại một tín hiệu tới
`lookback_bars` nến sau nến tín hiệu = số nến dời + số nến còn hiệu lực sau nến phát
(`configuration._lookback_bars`: `max_shift_bars + ceil(hiệu lực / độ dài khung) - 1`):
MA Cross 3 ở cả năm profile (dời 3, hiệu lực 300 giây không quá 1 nến), Combo 2 ở cả hai
profile (không dời, hiệu lực 3 nến); tính riêng cho từng profile. Nhờ vậy tín hiệu
mà publisher bỏ lỡ lúc nến đóng (tắt, restart, tồn đọng) vẫn được phát nếu còn hiệu lực
(chủ hệ chốt: còn hiệu lực thì vẫn phát), đúng một lần. Việc DỜI vẫn chỉ tối đa
`max_shift_bars` nến: xét lại không làm tín hiệu nào phát ở nến khác nến đáng phát, và
Combo vẫn bỏ luôn nếu trend không ủng hộ ngay nến tín hiệu. Quét lại hàng loạt nến cũ khi
restart đã bị chủ hệ bác (OE đang nghe có thể bị dồn tín hiệu).

Ba kết cục của một lần `SignalWriter.publish` (mỗi cái một event ở log): chưa có trong db
và còn hạn → ghi và báo kênh (`signal_published`); đã có trong db, còn hạn hay hết hạn →
không làm gì (`signal_already_published`); chưa có và đã quá hạn → bỏ thật
(`signal_expired`, chỉ khi tín hiệu tới quá muộn).

**Giới hạn đã biết của luật epoch (2026-11-23).** Điểm epoch suy từ nến trend đã về, nên: (a) ngày
đổi giờ mùa hè/đông của symbol chạy 24/7, nhịp nến khung dài đổi giờ đóng và nến kế tiếp có thể bị
coi là đến hạn một lần rồi bị bỏ oan (đã thấy 2 lần trong 3 tuần: nến D1 của BTCUSD ngày
2026-11-02, D1 đóng 21:00 chuyển sang 22:00); (b) nến trend đóng cùng giờ mà DE không suy ra trước
về trễ hơn cửa sổ chờ thì DE đã quyết bằng nến cũ (có cảnh báo, không rút được tín hiệu); (c) tín
hiệu của nến còn yếu tố DUE/NONE phát muộn thêm cửa sổ chờ (nến mà mọi yếu tố đã PRESENT quyết sớm); (d) Core từng ghi nến ĐẦU TIÊN của nhịp mới sau 22:00 thứ Hai
trễ (02/11 và 09/11: khoảng 15 phút với M45, 1 giờ với H2, H3, H4, ở 6 chỉ số; 16/11 đúng giờ, 11-19 giây):
với cặp H1->H3 và H2->H4 DE khi đó quyết bằng nến trend cũ và ghi cảnh báo `trend_arrived_after_decision`
(đo trên nến Core 3 tuần từ 02/11: 13 ca mỗi cặp, 0 bỏ oan, 0 tín hiệu bị bỏ vì trễ); cặp M45->H2 không bị
vì nến H2 về sau nến M45 khoảng 17 giây, trong cửa sổ 30 giây. Các cặp đa khung nạp ở config v18/v19 M20->M30, M30->M45,
M45->H1, H1->H2, H2->H3 CHƯA được đo trước khi nạp (chủ hệ bảo không cần đo): theo dõi bằng log
(`trend_arrived_after_decision`, `signal_skipped`). Đã đo (nến Core, dữ liệu M5 khoảng 4 ngày, M10 khoảng 8 ngày): M5->M15
0 bỏ oan, nến M15 về sau nến M5 tối đa 29,1 giây (sát cửa sổ 30 giây: cặp dễ bị bỏ vì trễ nhất); M10->M15 0 bỏ oan;
M10->M20 0 bỏ oan, một lần nến M20 về trễ 34,5 giây (09/11, sẽ bị bỏ); M15->M20 và M15->M30 0 bỏ oan, về sau tối đa
8,6 và 11,5 giây.

**Đối chiếu với Core (2026-11-26, chủ hệ: "confirmation bên cạnh engine hiện tại").** Core ghi hai trường trên mỗi nến: `closing` (các khung đóng đúng lúc đó, vd `M5,M10,M15`; có từ khoảng
2026-11-23 08:10 UTC, vắng ở một số nến M5 trong giờ nghỉ 22:05-22:45) và `closingtime` (giờ ĐÓNG nến; chỉ có trên nến Core ghi từ 2026-11-26 04:10 UTC). DE vẫn TỰ suy epoch như các luật trên và quyết một mình;
bên cạnh đó có một phép đối chiếu chỉ để XÁC NHẬN và CẢNH BÁO, không đổi một tín hiệu, một cửa sổ chờ hay một quyết định nào. Với mỗi nến trigger được quyết lần đầu (đã hết cửa sổ chờ, mỗi nến một lần,
`Decision.claims`), `evaluate` ghi `Claim` cho từng yếu tố trend (trạng thái PRESENT/DUE/NONE và nến trend đã dùng); SAU khi tín hiệu đã ghi, `configuration._confirm_epoch` đọc `closing` và `closingtime` của
nến trigger và `closingtime` của nến trend đã dùng và của nến trend KẾ TIẾP đã về ở Core rồi gọi `decision_engine.confirm_epoch`, ba phép kiểm:

| Phép kiểm | Khớp khi | Lệch (mismatch) khi |
|---|---|---|
| `epoch_point` | engine coi là điểm epoch (PRESENT, DUE) và `closing` có khung trend; hoặc engine không coi (NONE) và `closing` không có khung đó | NONE mà Core nói khung đóng (`engine_missed_epoch_point`); PRESENT mà Core nói không đóng (`engine_extra_epoch_point`); DUE mà Core nói không đóng, tức engine đang chờ nến sẽ không có (`engine_waits_for_candle_core_denies`) |
| `trigger_close_time` | `closingtime` của nến trigger = giờ DE tự tính (giờ mở + độ dài khung) | khác giờ đó |
| `trend_close_time` | `closingtime` của nến trend đã dùng = giờ đóng engine tin | lệch khi: SAU giờ đóng nến trigger (`look_ahead`: nhìn trước tương lai), hoặc Core nói nến trend KẾ TIẾP đã về đóng trước hoặc đúng giờ đóng nến trigger trong khi engine dùng nến cũ hơn (`newer_candle_closed`, có hại thật). Core ghi giờ khác giờ engine tin mà hai điều trên đều ổn thì nến engine dùng vẫn là nến phải dùng: `time_differs` (không phải lệch; `unknown` nếu có nến kế tiếp mà Core không ghi giờ đóng của nó). Chưa dùng nến trend nào thì `n/a`. Từ 2026-12-05 engine dùng chính `closingtime` của Core khi hợp lệ nên nến cắt ngắn lúc nghỉ phiên không còn là `time_differs` |

Core không cho đủ dữ liệu (trường thiếu; `closing` rỗng hoặc không chứa chính khung trigger; HASH đã hết) thì phép đó là `unknown`, không phải lệch. Mỗi (nến, yếu tố) ghi MỘT dòng log: `epoch_confirmed` (INFO, không phép
nào lệch hay thiếu), `epoch_confirmed_time_differs` (INFO, có phép `time_differs`, không có phép lệch hay thiếu), `epoch_unconfirmed` (INFO, có phép `unknown`) hoặc `epoch_mismatch` (WARNING, có phép lệch); đọc Core hỏng thì chỉ ghi `epoch_confirmation_failed` (WARNING) và tín hiệu vẫn ra như thường (mục 7.5).
`closing` KHÔNG đảm bảo nến sẽ có (trong 3 ngày đo, 15/6.725 nhóm `closing` nói có khung mà không có nến: giờ nghỉ), nên lớp này không thay cửa sổ chờ hay luật bỏ tín hiệu; nó chỉ cho biết engine và Core có cùng ý không.
Replay chỉ-đọc trên dữ liệu thật 2026-11-26 (config v20, 80 ô, 1.650 nến đã quyết, 2.894 cặp nến x yếu tố): 0 lệch; `epoch_point` 1.923 khớp (736 điểm epoch được Core xác nhận, 1.187 không phải điểm epoch) và 971 `unknown` (nến cũ chưa có
`closing`); `closingtime` 197 khớp và khoảng 2.700 `unknown` (nến cũ chưa có trường). Tín hiệu tính lại giống hệt khi có và không có phần đối chiếu. Thử đột biến 13/13 bị test bắt.
**Tinh lại 2026-11-27.** Ca đầu tiên `epoch_mismatch` (27/11 01:00:44 UTC, XAUUSD H2 nến mở 26/11 23:00 với `sma20@H4`): Core ghi nến H4 mở 19:00 `closingtime` 22:00 (nến 3 giờ vì nghỉ phiên hằng ngày), engine tính 19:00 + 4 giờ = 23:00; không đổi quyết định nào
(nến H4 nào cũng đóng trước 01:00; H4 chỉ là trend của profile `h2` và XAUUSD H2 không có nến đóng 22:00) nên không đáng WARNING: nay là `time_differs`. Quét Core 27/11: 1/4.799 nến có `closingtime` khác giờ mở + độ dài khung (đúng nến này). Cái CÓ HẠI duy nhất là nến trigger đóng đúng giờ
đóng thật của một nến trend bị cắt ngắn (vd 22:00) mà engine tin nến đó đóng muộn hơn: engine dùng nến cũ hơn, Core ghi `closingtime` của nến kế tiếp <= Ce nên lớp này báo `newer_candle_closed` (WARNING) kể cả khi `closing` để trống quanh giờ nghỉ. Chỉ xác nhận: engine vẫn tự quyết
(chủ hệ chọn KHÔNG để Core đổi quyết định vì sẽ nới luật điểm epoch ở các ca như H2 mở 01:00 đóng 03:00 trùng nến H4 đầu tiên sau giờ nghỉ). Replay chỉ-đọc 27/11 (80 ô, 1.682 nến đã quyết, 2.954 cặp): 0 lệch, 1 `time_differs` (ca XAUUSD), không có `newer_candle_closed`; tín hiệu tính lại giống hệt bản trước (4.410 nến, 3.693 tín hiệu); đột biến 11/11 bị test bắt.

**Vì sao luật cũ bị thay.** Luật cũ (`reference_ready`) coi là có nến đóng đúng `Ce` khi `Ce` trừ giờ
đóng nến trend mới nhất đã về chia hết độ dài khung. Core đặt lại nhịp nến các khung M45, M90, H2,
H3, H4, H6 lúc mở cửa tuần (CN 23:00 UTC; 22:00 trong tháng 10) và lúc T2 22:00 (nến mới mở 22:00 khi
nến cũ còn chạy tới 23:00), nên suy từ nhịp cũ thì sai: SÓT (không chờ nến có thật, dùng nến cũ) và
NHẦM (chờ nến không có, rồi bỏ tín hiệu). M5, M10, M20, M30 và H1 chia hết 60 phút nên không bao giờ
lệch.

Số đo (chỉ đọc Redis Core; 8 symbol; mỗi lần `Ce` của khung trigger là một phép thử):

- Nhịp nến Core, 3 tuần từ 2026-11-02: 6 chỉ số và XAUUSD mở cửa đúng CN 23:00 UTC cả 4 lần
  (BTCUSD chạy 24/7); nến đầu tiên của MỌI khung mở đúng giờ mở cửa và đóng sau đúng một độ dài khung
  (294/294), hiện ra ở Redis sau giờ đóng 6-24 giây (M5 6-9, M30 9-12, H1 12-18, H4 14-18, H6 18-24):
  H1 chỉ có từ T2 00:00, H2 từ 01:00, H3 từ 02:00, H4 từ 03:00. Nến trend về sau nến trigger khi cùng giờ
  đóng: trung vị 2-5 giây, tối đa 14 giây ở các cặp đo; 7 ngày trên 28.817 lần: tối đa 33,1 giây, chỉ 1
  lần quá 30 giây.
- Luật cũ, 3 tuần: 5 cặp đang chạy (M5 -> M10, M10 -> M30, M20 -> M45, M30 -> H1, M45 -> H2) 0 sót, 0
  nhầm; cặp chưa dùng sai ở 3 mốc mỗi tuần (ngay trước nến đầu tuần của khung trend, chính nến đó, và nến
  đầu tiên sau T2 22:00): vd M30 -> H4 sót 44 nhầm 25, M30 -> H2 38/19, M30 -> H3 44/25.
- Luật mới (cùng dữ liệu; 441.105 phép thử mọi cặp trigger x trend trong các khung của DE, 103.197
  lần có nến đóng cùng giờ): bỏ oan 2 (cả hai là nến D1 của BTCUSD ngày 2026-11-02), trong khi luật cũ bỏ oan
  590 và sót 1.379; 1.877 lần nến đóng cùng giờ mà luật mới không suy ra trước đều do cửa sổ chờ bắt (nến về sau
  nến trigger trung vị 2,8 giây, tối đa 14,1 giây, 0 ca quá 30 giây trong 1.474 lần đo được); 5 cặp đang chạy 0 bỏ oan.
- Mô phỏng trên tín hiệu thật (2026-11-20 12:00 -> 2026-11-23 06:00 UTC, dữ liệu về theo đúng giờ Core ghi):
  luật mới phát lại đúng 88/88 tín hiệu cuối DE đã phát, cùng nến trend đã dùng (comment giống hệt).
- Core ghi sẵn trong mỗi nến trường `closing` (các khung đóng đúng lúc đó; có từ khoảng 2026-11-18, thiếu ở
  khoảng 0,4% nến). Chủ hệ chốt 2026-11-23 rằng epoch phải do DE tự sở hữu, nên DE KHÔNG dùng `closing`.
- Hệ past-signal WE trên OG8 (đọc chỉ-đọc 2026-11-23, `core_engine/src/decision_engine.py`) dùng đúng
  `merge_closed_reference` này trên lịch sử SQL đã đủ: không có bước chờ nào, vì dữ liệu đã đủ.
- Đối chiếu DE với đáp án WE (2026-11-23 11:49 UTC; đọc chỉ-đọc Redis OG8, nhánh `ma_cross_de` = đúng 4 profile
  MA Cross của DE, key `L_PastSignal_RAW_MACROSSDE_*`; tên symbol WE DE40/J225/GOLD là GER40/JP225/XAUUSD của DE):
  119 tín hiệu cuối của DE (M10 65, M20 36, M30 11, M45 7; tính từ khi mỗi profile chạy: M10/M20 từ 18/11 08:00,
  M30/M45 từ 20/11 06:00; nến đóng tới 23/11 11:00) trùng 119/119 với WE: cùng nến phát, cùng chiều, cùng ATR; 0 tín
  hiệu chỉ có ở WE, 0 chỉ có ở DE. Trong 119 tín hiệu đó: 24 bị dời nến, 55 rơi đúng điểm epoch (nến trend đóng
  cùng giờ đóng nến phát), 17 là tín hiệu M20/M30/M45 sau mở cửa tuần (CN 22/11 23:00 UTC). Chạy mô phỏng luật mới
  trên 20/11 12:00 -> 23/11 06:00: 51/51 tín hiệu M10..M45 trùng WE (đó là phần MA Cross M10..M45 trong tập 88 ở trên). Trong log publisher
  16/11 -> 23/11 11:45: 0 WARNING/ERROR, 0 `signal_skipped`, 0 `trend_arrived_after_decision`, và `signal_expired` của MA
  Cross chỉ có ở 16-17/11 (trước cửa sổ so). Lưu ý phạm vi: đoạn này phần lớn chạy luật cũ, chỉ vài tín hiệu cuối (từ
  09:42:10 ngày 23/11) do luật mới phát thật, luật mới được kiểm chủ yếu bằng mô phỏng; chưa phủ M5 và Combo (WE
  không chạy hai thứ này ở các khung của DE) và ngày đổi giờ mùa hè/đông.

### 4.4 Ba chiến lược/yếu tố trong code

- **MA Cross** (`de_module/mac_strategy.py`): BUY khi nến trước `fast_ma <= slow_ma`,
  nến này `fast_ma > slow_ma` và `macd_h > 0`; SELL đối xứng (`>=`, `<`, `macd_h < 0`).
  Không lọc lặp cùng chiều: lần cắt không được MACD xác nhận thì không có tín hiệu.
  Là chiến lược theo trend thuần nên được dời tối đa 3 nến chờ trend (`max_shift_bars: 3`).
  `detect` raise nếu `fast_ma >= slow_ma` hoặc `macd_fast >= macd_slow`.
- **Combo** (`de_module/combo_strategy.py`): BUY khi nến tăng (`close > open`),
  `close > ma`, `macd_h > 0` và **vừa cắt lên** = MỘT trong hai: `open < ma` (nến tự cắt
  lên ngay trong thân nến) hoặc `prev_close < prev_ma` (close nến trước dưới ma CỦA NẾN
  TRƯỚC, cắt thật giữa hai lần đóng cửa); SELL đối xứng (`open > ma` hoặc
  `prev_close > prev_ma`). Chủ hệ chốt 2026-11-16: trước đó là `prev_close < ma` của nến
  HIỆN TẠI (hệ cũ cũng thế) nên khi ma dốc vài điểm trong một nến thì nến cắt thật bị bỏ
  lỡ, và luật xen kẽ biến một lần bỏ lỡ thành mất cả tín hiệu ngược chiều kế tiếp (HK50
  10/08/2022 10:30, US30 15/08/2022 02:30 và 13:30). Có thêm **điều kiện xen kẽ**: một setup chỉ thành tín hiệu khi setup gần nhất trước
  đó không cùng chiều (hoặc chưa có setup nào trong bảng), nên tín hiệu luôn xen kẽ
  BUY, SELL. Trạng thái chỉ nhớ trong bảng nến được truyền vào, nên setup đầu bảng
  luôn thành tín hiệu. Không dời tín hiệu (`max_shift_bars: 0`): tín hiệu thô đã nhiều,
  nến tín hiệu lệch trend thì bỏ luôn.
- **Yếu tố trend** (`de_module/trend.py`): hàm `bias_<type>(frame, *, ...)` trả mảng
  `+1/-1/0` theo từng nến. Tham số keyword-only, không có giá trị mặc định (config
  khai thừa hoặc thiếu thì bị từ chối).

`signal_reason` thành field `comment` của tín hiệu cuối, **dành cho người đọc; OE không đọc
comment** (chủ hệ xác nhận 2026-11-18). Nội dung do `decision_engine._reference_comment` dựng
(2026-11-18, thay đuôi cố định cũ `; aligned with trend reference`): lý do của chiến lược;
nếu tín hiệu bị dời thì thêm `signal bar <giờ mở nến tín hiệu thô>, fired +N bar(s)`; rồi
`trend: <yếu tố>@<khung> bar <giờ MỞ nến trend đã dùng theo epoch> <UP|DOWN>` cho từng yếu tố
tham chiếu theo thứ tự khai (mọi yếu tố đều cùng chiều tín hiệu mới được phát nên chỉ có UP cho
BUY, DOWN cho SELL). Ví dụ: `fast SMA crossed above slow SMA; signal bar 2026-11-17 22:00,
fired +2 bar(s); trend: macd@M30 bar 2026-11-17 22:00 UP, sma20@M30 bar 2026-11-17 22:00 UP`.
Comment chỉ được ghi một lần cùng HASH của tín hiệu, nên tín hiệu đã lưu từ trước vẫn mang
đuôi cũ.

### 4.5 Kích thước cửa sổ

`snapshot_bars` (500) = số nến gần nhất mà module ghi kết quả. Số nến tính thêm phía
trước để chỉ báo kịp "ấm" (không ghi ra) KHÔNG còn là một số chung: mỗi chỉ báo khai công
thức của nó ở `indicator.py` (`@warmup`), hằng số ở cụm `warmup:` của config, theo chuẩn
TA-Lib PREC_4 (4 chữ số có nghĩa không còn phụ thuộc điểm bắt đầu dữ liệu): `sma` 1n,
`ema` 5n, `macd_hist` 5 x (slow + signal), `atr` 20n (ATR được làm tròn rồi OE dùng tính
volume; PREC_4 làm lệch số lẻ cuối ~11% nến ở số đo của OG8), `prior_high`/`prior_low` n+1;
khối trạng thái `last_break`, `alternating` (không có chuẩn ngành, khoảng giữa hai lần xảy
ra do giá quyết định) cố định 150 nến và CỘNG vào mức cửa sổ. Lúc nạp config hệ thống
chạy thử từng module trong `indicator.measure_warmup`; mức của module = chỉ báo cửa sổ lớn
nhất + bộ nhớ khối trạng thái: hiện `ma_cross` 150, `combo` 300 (MACD 150 + xen kẽ 150),
yếu tố `macd` 150, `sma20` 20, ATR của tín hiệu cuối 100. Runner đọc `snapshot_bars` + mức
của module (650/800/650/520 nến); publisher đọc nến khung trigger `snapshot_bars` + mức
ATR (600). Thiết kế này chuyển từ `we_refactor` của OG8 (2026-11-16); số đo trên nến thật
của Core AEN (2026-11-17): với đúng các cửa sổ đó 24 chuỗi (500 nến cuối) không lệch nến
nào và ATR làm tròn 2 số lẻ lệch 0/8.000 điểm. Ràng buộc: module cần `snapshot_bars` +
warm-up <= 1200 (số nến nguồn giữ), kiểm lúc nạp config; `max_shift_bars < snapshot_bars`.
Giới hạn đã biết: hằng số của khối trạng thái là số cố định (đo ở OG8: khoảng giữa hai
setup combo thường vài nến, lớn nhất từng thấy 345); chỉ báo EMA/Wilder chu kỳ lớn hoặc
yếu tố `break` với lookback > 100 phải nâng hằng số, nếu không config bị từ chối khi vượt
nến nguồn giữ. Mỗi `L_DE_*`/`L_MODULE_TREND_*` LIST giữ `snapshot_bars`
mốc (mốc cũ hơn đầu cửa sổ bị bỏ, xoá luôn HASH); mỗi HASH của module hết hạn sau
`2 x snapshot_bars x độ dài khung` giây CỘNG 3 ngày (`_RESULT_TTL_GAP_SECONDS`, từ 2026-11-26): không có 3 ngày đó thì HASH M5 (83,3 giờ) hết hạn
trước khi mốc rời cửa sổ 500 nến khi cửa sổ vắt qua cuối tuần (khoảng 90 giờ), runner ghi lại dòng và đẩy mốc vào LIST lần hai. HASH đã ghi trước
đó giữ hạn cũ (Lua chỉ đặt hạn lúc ghi lần đầu).

### 4.6 Giờ giao dịch (`GLOBAL:TRADING_HOURS`, Pha 3, 2026-12-24)

Một chuẩn cố định thay cho lịch OE: cửa sổ UTC `[start, end)` (mặc định `00:00` đến `21:00`) tính theo giờ ĐÓNG của nến phát (`valid_from`, mở + độ dài khung), không theo đồng hồ máy nên NTP không quyết định kết quả. Đóng đúng `end` là NGOÀI, đóng đúng `start` là TRONG; không vắt qua nửa đêm; không lịch cuối tuần hay ngày lễ.

- **Một hàm duy nhất** `configuration.inside_window(hours, symbol, close_time)` (thuần): True khi công tắc tắt, symbol nằm trong `exempt_symbols`, hoặc giờ trong ngày của `close_time` thuộc cửa sổ. Publisher, Thống kê, Audit và test cùng gọi nó; có test chặn bản sao thứ hai.
- **Bốn trường, tất cả nóng** (không trường nào là kết nối hay tên key): `enabled` (công tắc, mặc định và hiện GIỮ `false`), `start`, `end` (chuỗi `"HH:MM"` có dấu nháy; `end` sau `start`), `exempt_symbols` (danh sách tên viết hoa không trùng, mặc định `["BTCUSD"]`, không đối chiếu với symbol nguồn nến nuôi: tên không được nuôi vô hại và dòng log khởi động liệt kê chúng ở `exempt_not_fed`). Bảy trường cũ của Pha 1 và 2 bị loader từ chối kèm câu "the OE schedule is no longer read; use enabled, start, end, exempt_symbols"; cụm phải viết lại bằng bốn trường mới (`--config-set` hoặc sửa file rồi `--load-config`); công cụ chuyển đổi yaml đã bị xoá (cài mới ở de8, TASK-DE-20261224-001).
- **Công tắc TẮT** (đang chạy): publisher phát mọi tín hiệu; đầu ra giống từng byte bản trước (golden `golden_hours.json`). **BẬT**: tín hiệu thường mà nến phát đóng ngoài cửa sổ và symbol không được miễn thì KHÔNG ghi (bỏ hẳn, không hoãn, không dời), log `event=signal_blocked_trading_hour`. Tín hiệu đã quá hạn không bị tính là bị chặn (`SignalWriter` xử lý như cũ). FLAT (đóng vị thế ngoài giờ) là 3b, chưa làm.
- **Chặn bật nhầm:** `--config-set GLOBAL:TRADING_HOURS enabled=true` và `--load-config` một file bật công tắc (khoá `enabled` đặt thành bật) khi Redis đang tắt hoặc chưa có đều bị từ chối nếu thiếu `--yes`; thông báo nói bật nghĩa là gì. `--yes` đủ (đây là chốt chặn thao tác nhầm, không phải ranh giới: quyền quyết là việc D3 của Owner). Mỗi lần publisher khởi động ghi `event=trading_hours enabled=… start=… end=… exempt=… exempt_not_fed=…`.
- **Đổi nóng:** đổi cụm này không đổi `cfg` của hàng nào nên mọi runner ghi `config_reload_skipped` và không tính lại gì; chỉ publisher dựng job mới. Cụm nằm trong tập phụ thuộc D1(a) của mọi ô: sau một lần đổi chỉ phát tín hiệu của nến đóng tại hoặc sau lúc đổi (không phát lại tín hiệu đã quyết theo luật cũ; tắt công tắc cũng không phát lại tín hiệu đã bị chặn). Đo ở A10 (tiến trình thật, Redis tạm, 3 lần chạy): từ lúc `--config-set` bắt đầu đến khi publisher ghi `config_changed` là 0,74-0,87 s (log xuất hiện 0,05-0,1 s sau khi lệnh trả về), hai runner ghi `config_reload_skipped` cùng lúc, hàng module và `cfg` giữ nguyên, không tiến trình nào dừng. Chưa đo: nến đóng đúng trong 0,8 s đó (A10 không tạo tình huống này).
- **Thống kê và Audit:** vẫn đếm tín hiệu cuối đóng TRONG và NGOÀI cửa sổ, kể cả khi công tắc tắt (khi đó chỉ ghi nhận); hạng mục "Outside the trading hours" của thống kê chỉ tính khi công tắc bật. DE không còn đọc lịch OE, nên Thống kê không còn trạng thái OE `closed` ("thị trường đóng ở broker"): **lệnh vắng lúc sàn đóng nay hiện là `missing`**.
- **Giới hạn đã biết:** cửa sổ cố định không phủ nghỉ giữa phiên (nến bị cắt, RISK-DE-016), đóng sớm và ngày lễ; phiên HK50 và JP225 khác 00:00-21:00 UTC (chưa kiểm [U]); OE vẫn tự từ chối khi sàn đóng (PA-OE xác nhận). Điều kiện trước khi BẬT ở TASK-DE-20261223-003 mục 7.

## 5. Hợp đồng Redis

**Nến (đầu vào, do Core AEN ghi, DE chỉ đọc):** LIST `{key_prefix}_{SYMBOL}_{KHUNG}`
(vd `L_CANDLE_US30_M10`; SYMBOL trước, KHUNG sau), mới nhất đứng **đầu**; HASH
`<key LIST>:{mốc}` giữ `open/high/low/close/volume` (chuỗi thập phân). Mốc là
`YYYY-MM-DD HH:MM:SS` (UTC, giờ **mở** nến, rộng cố định nên so chuỗi đúng thứ tự thời
gian). Phân biệt LIST và HASH bằng **sự hiện diện** của `:`. `data_engine` vẫn xin
`volume` để bảng nến cùng hình dạng OHLCV; không module nào đọc nó. Core ghi HASH rồi mới LPUSH mốc vào LIST (hai lệnh rời, qua replica): event `hset` KHÔNG đảm bảo LIST đã có mốc, nên bên đọc phải
tự kiểm (mục 4.2).

**Đầu ra của DE: một Redis (`de`), MỘT db (db0), bốn loại key** (khai ở
`redis.output`, prefix phải khác nhau):

| Key | Nội dung |
|---|---|
| LIST `{strategy_signal}_{CHIẾN LƯỢC}_{SYMBOL}_{KHUNG}` (mẫu `L_DE_...`) + HASH `<LIST>:{mốc}` | **Tín hiệu thô** của chiến lược, chỉ có dòng ở nến **có tín hiệu**: `close_time`, `signal` (+1 BUY, -1 SELL), `reason`. Mới nhất đứng **cuối**. Tên do `redis.output.keys.strategy_signal`. |
| LIST `{trend_result}_{YẾU TỐ}_{SYMBOL}_{KHUNG}` (mẫu `L_MODULE_TREND_...`) + HASH | Kết quả yếu tố trend, có dòng ở **mọi nến** của khung của nó: `close_time` (giờ đóng THẬT của nến, mục 4.3 luật 1; hàng ghi trước 2026-12-05 18:01:12 UTC mang giờ mở cộng độ dài khung), `trend_bias`. |
| LIST `{final_signal}_{CHIẾN LƯỢC}_{SYMBOL}_{KHUNG}` (mẫu `L_CHANNEL_...`) + HASH `<LIST>:{mốc}` | **Tín hiệu cuối cho OE** (từ TASK-DE-20261223-001; trước đó key này là `L_DE_*` và có thêm kênh Pub/Sub cùng sổ ghi nhận, đã bỏ). Key có tên chiến lược (viết hoa, bỏ gạch dưới: `L_CHANNEL_MACROSS_US30_M30`, `L_CHANNEL_COMBO_US30_M30`) nên nhiều chiến lược chạy chung một (symbol, khung trigger) được; mỗi (chiến lược, symbol, khung trigger) chỉ có đúng một profile (config kiểm). **Dấu vết của lần phát chính là HASH này**; OE đọc bằng keyspace event `hset` (xem dưới). Tên do `redis.output.keys.final_signal`. |

Trong tên key/kênh, tên chiến lược hay yếu tố viết hoa và **bỏ gạch dưới**
(`ma_cross` → `MACROSS`), nên không hai tên nào được trùng sau phép đổi đó (config
kiểm). Field `strategy` và `clientOrderId` trong HASH vẫn giữ tên thật.

**HASH tín hiệu cuối** (`util.to_hash_fields`), tên field theo `ProtoOANewOrderReq` của
cTrader nơi khớp được:

| Nhóm | Field |
|---|---|
| Định danh | `symbol`, `timeframe`, `strategy` (chữ thường), `bartime` (ISO, giờ **mở** nến) |
| Đặt lệnh | `tradeSide` (**số** theo `redis.output.side_codes`, mẫu BUY `1`, SELL `2`; ở tín hiệu thô `signal` vẫn là +1/-1), `orderType` (`MARKET`/`STOP`, chọn trong `redis.output.order_types`), `stopPrice` (chỉ lệnh STOP), `expirationTimestamp` (epoch **giây**), `clientOrderId` (`{chiến lược}:{KHUNG}:{SYMBOL}:{YYYYMMDDTHHMMSSZ}`), `comment` |
| Hỗ trợ OE | `atr`, `valid_from` (ISO, giờ **đóng** nến = sớm nhất được vào lệnh) |

`entry` và `atr` làm tròn theo `live.price_decimals` của symbol (không khai thì 2 số
lẻ; forex phải khai 5 hoặc 3, nếu không giá bị hỏng). `symbol` của DE **không** khớp
`symbolId` của cTrader; `orderType` vẫn là chuỗi, OE tự map.

**Hiệu lực:** tín hiệu chỉ được ghi khi `now` còn trong `[giờ nến đóng, hạn chót)`,
hạn chót = giờ nến đóng + `validity_seconds` (hoặc `validity_bars` x độ dài khung
trigger). Chưa phát mà quá hạn → bỏ, log `signal_expired` (đã phát rồi thì chỉ ghi
`signal_already_published`). DE chỉ **công bố** khoảng hiệu lực;
OE quyết định làm gì trong đó.

**Ghi một lần, nguyên tử** (`redis_connector._WRITE_LIST_HASH_SCRIPT`, Lua): nếu HASH
của mốc đã tồn tại thì không làm gì (nên bên nhận không bao giờ
thấy hai lần `hset` về cùng một mốc do DE ghi, log `signal_already_published`); nếu chưa thì HSET + EXPIRE + RPUSH, bỏ mốc
cũ nhất (và xoá HASH của nó) khi LIST dài quá `retention_max_entries`. **Không PUBLISH** và không có sổ ghi nhận.
Hạn lưu mỗi tín hiệu `redis.output.retention_seconds` **tối đa 7 ngày** (khai lớn hơn
thì từ chối lúc nạp config); LIST `L_CHANNEL_*` giữ tối đa `retention_max_entries` mốc
(500).

**Keyspace event không lưu gì (at-most-once)**: OE phải vừa nghe vừa tự quét lại `L_CHANNEL_*` định kỳ và khi nối lại để không bỏ sót; `expirationTimestamp` chặn việc đặt lệnh quá hạn. DE sinh ra các event `hset` (ghi mốc), `expire`, `del` (cắt mốc cũ), `expired` (hết hạn): OE chỉ lọc `hset`. Phụ thuộc: Redis `de` bật `notify-keyspace-events` có lớp `K` và `h` (`Kh`). Event `hset` có thể được phát lại khi Redis có AOF khởi động lại (đã thấy ở og18, trên de8 mới là suy luận); chống trùng là việc của OE (`clientOrderId`).
Đổi tên key đầu ra hoặc mã chiều lệnh ở config thì **restart mọi tiến trình DE cùng lúc** cho tới khi một task sau quyết cách khác (key đã ghi dưới tên cũ nằm lại tới khi hết hạn lưu; OE phải chuyển sang tên mới cùng lúc).

**Lịch giao dịch OE ghi:** DE KHÔNG còn đọc (Pha 3, 2026-12-24); phía OE tự quyết có giữ ghi hay không (ghi chú gửi OE ở TASK-DE-20261223-003).

## 6. DES — đã chuyển khỏi repo (2026-11-25)

DES (Decision Engine Simulator) từng là bản sao của `de/` chạy cùng một engine trên nến quá khứ do DFS (Datafeed
Simulator) phát: nến ở Redis 6380 db10 (prefix `L_DFS`), kết quả ở db11, kênh `S_CHANNEL_*`, giờ ảo `dfs:clock`, kèm
một chart chỉ đọc ở cổng 8518. Ngày 2026-11-25 chủ hệ cho xoá thư mục `des/` khỏi repo này vì WE đã kéo nó về OG8 để
triển khai tiếp. Đã làm theo thứ tự: sao lưu, dừng publisher rồi bốn runner rồi chart, tắt tự khởi động (`disable`),
xoá hai file unit `des-*` đã cài ở `~/.config/systemd/user/`, rồi xoá thư mục. Bản cuối của DES nằm ở
`~/de_backups/de_des_pre_removal_20261125.tar.gz` (quyền 600 vì có file config chứa mật khẩu) và log của nó ở
`~/de_backups/des_logs_20261125.tar.gz`.

Từ nay `de/` không còn quy tắc đồng bộ với bản nào khác trong repo và không đọc hay ghi db10, db11. Kết quả cũ của DES
ở Redis `de` db11 đã xoá ngày 2026-11-25 (106.352 key; chỉ db11, không đụng db3 và db10). Điều rút ra từ DES còn đúng cho DE: đồng hồ của cửa sổ chờ nến trend
là đồng hồ THẬT, không phải giờ nến hay giờ ảo (mục 4.3 luật 5). Đừng dùng tài liệu cũ của DES để suy ra cách `de` chạy.

## 7. `de_config.yaml`, vận hành và launcher

### 7.1 Config "nóng" theo cụm trên Redis (TASK-DE-20261223-002, Pha 2)

**Redis là nguồn config.** Tiến trình DE KHÔNG đọc yaml lúc chạy và không bao giờ tự nạp yaml: khởi động mà Redis chưa có config thì ghi `event=config_error` ("no config on Redis") và dừng. Yaml chỉ vào Redis qua lệnh `--load-config`.

- **Cụm.** Mỗi cụm là một HASH phẳng `{prefix}:{NHÃN}` (prefix = `redis.store.key_prefix`, `L_CONFIG`) gồm các field `tên=chuỗi`:
  - `GLOBAL:CANDLES|OUTPUT|WARMUP|LIVE|TRADING_HOURS`;
  - `TRIGGER:<id>` (chiến lược sinh tín hiệu thô: `type`, `file`, `rev`, tham số), `MODULE:<id>` (yếu tố trend: `name`, `type`, `rev`, tham số), `DEPLOY:<id>` (một trigger triển khai cùng các MODULE nó tham chiếu: `enabled`, `trigger`, `trends`, `order_type`, `atr_period`, `max_shift_bars`, `trend_wait_seconds`, `validity_seconds` hoặc `validity_bars`);
  - id có dạng `<TOKEN>_<SYMBOL>_<KHUNG>` (vd `MACROSS_US30_M10`); `DEPLOY:<id>.trigger` phải đúng `TRIGGER:<id>`;
  - field bắt đầu bằng `_` là của hệ thống (`_changed_at` = giờ Redis `TIME` của lần sửa cuối), bị bỏ qua khi kiểm và khi tính dấu vân tay.
- **Thông báo.** `{prefix}:CHANGED` là HASH: một field cho mỗi cụm (số phiên bản của lần đổi cuối) và `_version`. Mỗi lần sửa ghi đúng MỘT `HSET` lên nó trong cùng lệnh nguyên tử (Lua `edit_clusters`) với dữ liệu; tiến trình chỉ nghe `__keyspace@db__:{prefix}:CHANGED` (sự kiện `hset`). `{prefix}:LOG` là LIST (`version|giờ|cụm|field|cũ|mới`, tối đa 10 000 dòng). Đọc config là MỘT script Lua chỉ đọc (ảnh chụp nguyên tử). Sự kiện phát lại (nạp AOF, nghe lại) vô hại: tiến trình so `_version` và bỏ qua phiên bản không mới hơn.
- **Đổi nóng.** Tiến trình thấy `CHANGED` thì đọc ảnh chụp, kiểm trọn nó (`parse_plan`); sai thì giữ việc đang chạy và ghi `config_error action=keep_running_job`. Hợp lệ thì chỉ cặp nào có `cfg` mới được dọn và tính lại (`config_reload_skipped` cho phần còn lại). `cfg` = 16 hex đầu của SHA-256 trên các dòng `field=giá trị` đã sắp của cụm TRIGGER/MODULE (không có field `_`) cùng quy tắc warm-up và `snapshot_bars`; mọi hàng `L_DE_*` và `L_MODULE_TREND_*` mang `cfg`, bộ đọc bỏ hàng có `cfg` khác (`module_rows_stale`). Tín hiệu cuối `L_CHANNEL_*` không bao giờ bị dọn. **Quy tắc D1(a):** sau một thay đổi chỉ phát tín hiệu của nến ĐÓNG tại hoặc sau `_changed_at` muộn nhất của các cụm ô đó phụ thuộc (DEPLOY, TRIGGER, MODULE tham chiếu, `GLOBAL:WARMUP`, `GLOBAL:CANDLES`).
- **Trường LẠNH** (`configuration.COLD_FIELDS`): `GLOBAL:OUTPUT` (`server, db, key_trend, key_raw, key_final, side_BUY, side_SELL`), `GLOBAL:CANDLES` (`server, db, key_prefix, symbols, timeframes`), `GLOBAL:TRADING_HOURS` (`server, db, key_prefix`). Chúng chỉ đổi qua: DỪNG mọi tiến trình DE, `--load-config FILE --replace`, rồi bật lại tất cả. `--config-set` từ chối chúng (kể cả có `--yes`); tiến trình đang chạy mà thấy chúng đổi thì ghi `config_error` và thoát mã 1. Trường RỘNG (`GLOBAL:WARMUP`, `GLOBAL:CANDLES.snapshot_bars`) đổi làm tính lại gần như mọi cặp nên `--config-set` đòi `--yes`.
- **Thứ tự đăng ký cố định**, không phụ thuộc thứ tự khoá của tài liệu: DEPLOY theo (độ dài khung, thứ tự symbol trong `GLOBAL:CANDLES.symbols`, id); chiến lược theo tên; yếu tố trend theo (tên, khung, symbol).
- **Yaml chỉ giữ hai mục** `redis.servers` (địa chỉ và mật khẩu mọi Redis) và `redis.store` (`server`, `db`, `key_prefix`): không lên Redis, đọc từ file mỗi lần cần nối. Phần còn lại của yaml (`global`, `triggers`, `modules`, `deploys`) chỉ được nạp bằng `--load-config`.

**Lệnh** (`./.venv/bin/python -m de.src.main ...`): `--load-config [FILE] [--replace]` (FILE là yaml hoặc file `--config-export`; Redis đã có cụm thì bắt buộc `--replace`; kiểm trọn trước khi ghi); `--config-list`; `--config-show CỤM [FIELD]`; `--config-set CỤM field=giá_trị... [--yes]` (kiểm trọn kết quả bằng `parse_plan`, một lần ghi nguyên tử; giá trị không đổi thì không ghi); `--config-copy DEPLOY:<id> --to DEPLOY:<id mới>` (chép luôn TRIGGER cùng id và các MODULE tham chiếu đổi sang symbol mới) hoặc chép một MODULE; `--config-export FILE` (mọi cụm, không có bí mật); `--purge-stale [--dry-run]` (đếm hoặc xoá hàng kết quả module có `cfg` khác cfg đang chạy). Cài mới: sao `de/src/de_config.minimal.example.yaml` (dạng cụm, không bí mật, không chiến lược) thành `de/src/de_config.yaml` (git bỏ qua), điền `redis.servers` (host, port, password; để trống thì loader từ chối kèm "fill redis.servers.<tên> in de_config.yaml"), rồi mục Start của `run_de.sh` (Redis trống thì nạp một lần, Redis đã có config thì không nạp; menu không bao giờ dùng `--replace`; chưa cài unit thì báo rõ và không làm gì). `--list-processes` (tên các runner theo config trên Redis) và `--status` (phiên bản config, công tắc giờ giao dịch) chỉ đọc, `run_de.sh` dùng chúng; mã thoát 3 là Redis chưa có config, 4 là không đọc được. Mẫu có bốn trường đầu ra của Pha 1 (`keys`, `side_codes`, `order_types`, `default_price_decimals`); chiến lược thêm sau bằng trang cấu hình hoặc `--config-add`. Sửa tay bằng `redis-cli` KHÔNG qua CHANGED nên không được hỗ trợ.

**Vận hành.** Hàng kết quả module ghi trước Pha 2 không có `cfg`: lần khởi động đầu sau triển khai dọn hết và tính lại từ nến nguồn (thời gian trên dữ liệu thật chưa đo: mục kiểm của D3). Đồng hồ máy Redis là đồng hồ của `_changed_at` (K1): de8 hiện KHÔNG đồng bộ NTP, phải đồng bộ trước khi triển khai. Đổi mã làm đổi kết quả của một module thì phải tăng `rev` của cụm đó (vào dấu vân tay), nếu không hàng cũ vẫn hợp lệ.

**Nạp tối thiểu, thêm và xoá khi đang chạy (TASK-DE-20261225-001).**
- Config không có `triggers`, `modules`, `deploys` là hợp lệ (cả ba cùng vắng). Mẫu: `de/src/de_config.minimal.example.yaml`.
- Không có việc là trạng thái hợp lệ: publisher không có gì để phát, hay runner mà module đã tắt hoặc đã xoá, bỏ job cũ, không ghi gì, ghi `event=startup config_version=N` và `event=idle_no_work`, tiếp tục nghe config. Tắt hết mọi deploy thì DE ngừng phát.
- Mọi lệnh sửa (`--config-add`, `--config-remove`, `--config-set`, `--config-copy`) đi qua MỘT hàm `apply_change_set`: kiểm trọn kết quả, ghi nguyên tử, so phiên bản ngay trong script Lua (đã đổi thì từ chối), chỉ cụm bị chạm đổi `_changed_at`.
- `--config-add FILE`: chỉ cụm mới; nêu runner cần bật. `--config-remove DEPLOY:<id>...`: xoá DEPLOY, TRIGGER cùng id và MODULE không còn ai dùng. `--load-config` một file không có chiến lược lên config đang có chiến lược cần `--yes`.
- Sau một lần đổi nóng, tiến trình chỉ dọn hàng của cặp đổi `cfg`, rồi quét MỌI cặp hoặc ô một lượt (việc đang chờ không bị mất). Publisher giữ sổ cửa sổ chờ của ô không đổi, nên tín hiệu đã bỏ vì trend trễ không sống lại. Tín hiệu bị chặn hoặc bỏ do đổi luật vẫn bị D1(a) chặn vì nến của nó đóng trước lần đổi.
- TẮT khác XOÁ: `--list-processes` nêu mọi module được một DEPLOY tham chiếu, bật hay tắt. Module bị xoá thì Start/Restart của `run_de.sh` dừng và tắt runner của nó.
- **Lệnh đang mở:** xoá hoặc tắt chiến lược không huỷ tín hiệu cuối đã phát (còn hiệu lực tới khi hết hạn) và DE không gửi tín hiệu đóng; OE xử lý ra sao chưa biết.

**Trang cấu hình (TASK-DE-20261225-002).** `de/src/admin/` (tiến trình riêng, `run_de.sh` mục 6/7, chỉ 127.0.0.1:8519; chart vẫn chỉ đọc).
- Chỉ cho CHỌN: symbol và khung từ `GLOBAL:CANDLES`; chiến lược là file de_module/ khai `STRATEGY_TYPE`, `DEFAULTS`, `DEPLOY_DEFAULTS`; loại trend là các hàm `bias_*`, mặc định ở `TREND_DEFAULTS`. Tên module trend được suy ra (`macd`, `sma20`, `break20`).
- Mọi lần ghi: xem trước (cụm đổi, mọi DEPLOY bị ảnh hưởng, runner chưa chạy hoặc không rõ, nến bị bỏ qua theo D1(a), lệnh đang mở), xác nhận, xuất config cũ vào `de/config_history/`, rồi `apply_change_set` đúng phiên bản đã xem.
- Hoàn tác lần ghi gần nhất bằng thay đổi đảo ngược; chỉ nhớ khi tiến trình trang còn chạy. Không đụng `GLOBAL:*`, địa chỉ Redis, tiến trình DE.
- Trạng thái runner đọc từ `systemctl --user is-active`. Không có đăng nhập: chỉ loopback, kiểm Host mọi yêu cầu, yêu cầu ghi cần Origin và mã riêng.

**Giao diện trang cấu hình (TASK-DE-20261226-001, chỉ đổi trang; máy chủ, API và cách ghi giữ nguyên).** Bảng gộp theo symbol; ngăn bên phải đi theo Add/Edit/Clone → Preview → Confirm. Trang không tự kiểm số, không tự tính thay đổi: hiện đủ cụm, trường và `notes` máy chủ trả. Luật của giao diện (máy chủ không ép): chỉ Remove dòng đã TẮT; hỏi trước khi bỏ phần đang sửa; Clone là `add` chép sẵn (luôn tạo BẬT); câu nêu trend dùng chung tính cả dòng TẮT; cột tham số chỉ ghi `default` khi mọi trường bằng mặc định; Preview trả về muộn sau khi người dùng đã sửa thì bỏ; Confirm mất câu trả lời (hoặc 503) thì nói KHÔNG BIẾT đã ghi chưa và không tự gửi lại; trang không tự làm mới theo giờ.

File config mẫu: `de/src/de_config.minimal.example.yaml` (chỉ kết nối và các cụm `GLOBAL`, không chiến lược, khối `redis` để trống); mục 7.2 dưới đây là dạng LỒNG của Pha 1, chỉ còn là mô tả các trường (không còn công cụ nào đọc dạng này; các test dựng nó rồi đổi sang cụm bằng `to_clusters` trong `de/tests/engine_support.py`).

**Khôi phục khi Redis trống.** Chiến lược chỉ nằm trên Redis (`de_config.yaml` có thể không có chiến lược nào): Start lúc Redis trống nạp yaml đó và DE chạy mà không phát gì. Sau mỗi lần đổi config hãy xuất bản mới (`--config-export FILE`) và giữ ngoài Redis. Khôi phục: TRƯỚC khi Start, chạy `./.venv/bin/python -m de.src.main --load-config <bản xuất mới nhất>` (địa chỉ Redis lấy từ `de_config.yaml`). Nếu đã lỡ Start thì Redis đang có config không chiến lược: Stop DE, chạy lệnh trên thêm `--replace`, rồi Start.

### 7.2 Cấu trúc config (dạng lồng của Pha 1: chỉ để mô tả các trường, test đổi sang cụm bằng `to_clusters`; dạng chạy thật là các cụm của 7.1)

```yaml
redis:
  servers: {aen: {host, port, password}, de: {...}}   # mật khẩu "" = không AUTH
  store:   {server: de, db: 0, key_prefix: L_CONFIG, keep_versions: 20}
  candles:
    timeframes: [M5, M10, M15, M20, M30, M45, H1, H2, H3, H4]   # mọi khung của module phải nằm trong đây
    snapshot_bars: 500
    process_on_startup: true
    server: aen                  # nguồn nến DUY NHẤT (Core AEN): tên ở redis.servers
    db: 0
    key_prefix: L_CANDLE
    symbols: [...]
  output:                        # MỘT db cho mọi đầu ra
    server: de
    db: 0
    keys:                        # tên (tiền tố) ba loại key; phải khác nhau và không cái nào là cái khác cộng '_...'
      trend_result: L_MODULE_TREND
      strategy_signal: L_DE
      final_signal: L_CHANNEL
    side_codes: {BUY: 1, SELL: 2}  # số của tradeSide ở tín hiệu cuối (nguyên dương, khác nhau)
    order_types: [MARKET, STOP]    # chọn trong những loại mà mã làm được
    default_price_decimals: 2      # symbol không khai ở live.price_decimals
    retention_seconds: 604800    # tối đa 7 ngày
    retention_max_entries: 500
warmup:                          # ĐÚNG các tên chỉ báo của indicator.WARMUP_NAMES, mỗi tên {factor, extra}
  sma:          {factor: 1,  extra: 0}      # số nến cần = factor x chu kỳ + extra
  ema:          {factor: 5,  extra: 0}
  atr:          {factor: 20, extra: 0}
  macd_hist:    {factor: 5,  extra: 0}      # chu kỳ của macd_hist là slow + signal
  prior_high:   {factor: 1,  extra: 1}
  prior_low:    {factor: 1,  extra: 1}
  last_break:   {factor: 0,  extra: 150}    # khối trạng thái: số nến cố định, cộng vào mức cửa sổ
  alternating:  {factor: 0,  extra: 150}
trends:                          # tên -> {type: <bias_type>, tham số}
  macd:    {type: macd, fast: 5, slow: 25, signal: 5}
  sma20:   {type: sma, period: 20}
strategies:                      # tên -> file trong de_module/ có hàm detect + params (chung) + profiles
  ma_cross:
    file: mac_strategy
    params: {fast_ma: 13, slow_ma: 34, macd_fast: 5, macd_slow: 25, macd_signal: 5}   # file và params CHỈ khai ở mức chiến lược
    symbols: all                 # hoặc danh sách symbol
    atr_period: 5
    max_shift_bars: 3
    validity_seconds: 300        # khai ĐÚNG MỘT trong validity_seconds / validity_bars
    trend_wait_seconds: 30       # cửa sổ chờ TỐI ĐA (timeout, giây) sau MỖI tín hiệu thô: nến mà mọi yếu tố đã có nến đóng đúng giờ (PRESENT) quyết ngay, nến còn lại chờ tối đa chừng này giây rồi mới quyết; điểm epoch mà nến trend chưa về khi hết hạn thì BỎ HẲN tín hiệu thô; khai bắt buộc, phải NHỎ HƠN hiệu lực
    order_type: MARKET
    profiles:                    # các trường trên là giá trị CHUNG; mỗi profile ghi đè từng trường theo ý
      m5:  {trigger: M5,  trend: {macd: M10, sma20: M15}}   # trend: yếu tố -> khung của yếu tố; mỗi yếu tố một khung RIÊNG (đa khung)
      m10: {trigger: M10, trend: {macd: M15, sma20: M20}}   # vd thêm symbols: [US30, BTCUSD] để profile này chỉ chạy vài symbol
      m15: {trigger: M15, trend: {macd: M20, sma20: M30}}   # khung trigger M15 phải có trong redis.candles.timeframes
      m20: {trigger: M20, trend: {macd: M30, sma20: M45}}
      m30: {trigger: M30, trend: {macd: M45, sma20: H1}}
      m45: {trigger: M45, trend: {macd: H1,  sma20: H2}}
      h1:  {trigger: H1,  trend: {macd: H2,  sma20: H3}}
      h2:  {trigger: H2,  trend: {macd: H3,  sma20: H4}}
  # profiles: là BẮT BUỘC (cách khai cũ không có profiles: đã bỏ 2026-11-26).
  # combo (cùng cách khai): max_shift_bars: 0, validity_bars: 3, trend_wait_seconds: 30, order_type: STOP,
  # profiles m30 {trigger: M30, trend: {macd: H1}} và m45 {trigger: M45, trend: {macd: H2}}.
trading_hours:                   # giờ giao dịch (mục 4.6); bắt buộc, đủ bốn khoá, TẤT CẢ nóng
  enabled: false                 # công tắc: false = phát mọi tín hiệu (hiện giữ false); bật cần --yes
  start: "00:00"                 # UTC, tính ở giờ ĐÓNG nến; phải có dấu nháy
  end: "21:00"                   # UTC, loại trừ; sau start
  exempt_symbols: [BTCUSD]       # không bao giờ bị chặn
live:
  log_level: INFO
  price_decimals: {}             # symbol không khai = 2 số lẻ; thêm forex thì PHẢI khai 5 hoặc 3
```

`parse_plan` từ chối config khi: thiếu key bất kỳ (kể cả `trend_wait_seconds`); `trend_wait_seconds`
không phải số nguyên `>= 1` hoặc không NHỎ HƠN hiệu lực của profile (một cửa sổ chờ dài bằng hiệu lực thì
tín hiệu luôn hết hạn trước khi được quyết); tham số của `detect`/`bias_*` không
phải số nguyên `>= 1` hoặc không khớp chữ ký hàm hoặc làm hàm raise khi chạy thử trên nến
giả; yếu tố khung **nhỏ hơn** khung trigger; chiến lược không tham chiếu yếu tố nào;
yếu tố khai ở `trends:` mà không chiến lược nào dùng; hai profile của cùng một chiến
lược cùng chạy một (symbol, khung trigger) (hai chiến lược khác nhau thì được); trong `profiles:`: một
profile khai `file`/`params` (chỉ khai ở mức chiến lược), khoá lạ (ở profile hoặc ở mức
chiến lược có `profiles:`, để gõ sai tên một trường ghi đè không âm thầm dùng giá trị
chung), `profiles` rỗng hoặc một profile không phải mapping; tên trùng sau khi bỏ gạch
dưới; module cần `snapshot_bars` + warm-up > 1200; cụm `warmup` thiếu hoặc thừa chỉ báo, hoặc
một chỉ báo không khai đúng `factor` + `extra`; `max_shift_bars >= snapshot_bars`; thiếu `profiles:`;
`retention_seconds > 604800`; `price_decimals` cho symbol không thuộc DE hoặc ngoài 0..8;
`redis.output.keys` thiếu, thừa, trùng nhau hoặc cái này là cái kia cộng `_...`; khoá cũ `strategy_prefix`/`trend_prefix`/`signal_prefix`/`channel_prefix` (bị từ chối, có chỗ thay thế); `side_codes` không đúng hai chiều BUY và SELL, số không nguyên dương hoặc trùng; `order_types` ngoài MARKET, STOP; `default_price_decimals` ngoài 0..8; thiếu `trading_hours` hoặc một trong bốn khoá của nó, bảy khoá cũ của Pha 1-2 (từ chối kèm chỉ dẫn thay thế), `enabled` không phải true/false, `start` hoặc `end` không phải chuỗi `"HH:MM"` có dấu nháy, `end` không sau `start`, `exempt_symbols` không phải danh sách tên viết hoa không trùng.

### 7.3 Cài đặt

Không có `requirements.txt`/`pyproject.toml`; cài trực tiếp vào `.venv` (Python 3.14):

```bash
python3 -m venv .venv
./.venv/bin/pip install pandas numpy pyyaml redis              # chạy hệ thống
./.venv/bin/pip install pytest ruff vulture                    # phát triển/test
```

### 7.4 Chạy

```bash
./run_de.sh                       # menu: Start / Stop / Restart cả DE, mở Chart & Audit (mô tả bên dưới)

# Chạy tay một tiến trình (chạy từ gốc repo):
./.venv/bin/python -m de.src.main --runner --lane ma_cross
./.venv/bin/python -m de.src.main --publisher
./.venv/bin/python -m de.src.main --load-config
```

(`--symbols` đã bỏ 2026-11-26: chưa từng dùng; publisher không nhận `--lane`.)

Nếu bỏ một yếu tố khỏi `trends:` thì dừng và tắt (`disable --now`) runner của nó TRƯỚC khi nạp config.

**Menu của `run_de.sh`** (đơn giản hoá 2026-11-26 theo lệnh chủ hệ: chỉ còn việc cần thật; bản trước có Status, View logs, Load config, restart một tiến trình, chạy tay, journal; 1.011 dòng, nay
548 dòng; **toàn bộ nội dung launcher (menu, lời nhắc, thông báo, bình luận trong script) bằng tiếng Anh**; mở bằng terminal, không có lối tắt `.desktop`; nếu chạy mà không có terminal thì tự mở một cửa sổ
terminal chứa menu). Đầu menu có dòng trạng thái: số tiến trình DE chạy, phiên bản config trên Redis, chart đang chạy hay tắt. Mọi thông tin khác về DE (có ổn không, tín hiệu có đúng không) xem ở trang Audit
và trang Chart mà mục 4 mở.

| Mục | Làm gì |
|---|---|
| 1 Start DE | theo thứ tự: (1) unit DE phải ĐÃ cài, chưa cài thì báo rõ, không bật gì, không đụng Redis; (2) từ chối nếu còn tiến trình BẢN CŨ; (3) hỏi `y/N` kèm cảnh báo `process_on_startup` (quét lại và có thể phát ngay tín hiệu còn hiệu lực); (4) Redis chưa có config thì `--load-config de/src/de_config.yaml` MỘT lần (loader từ chối thì dừng, không bật gì), đã có thì không nạp, không bao giờ `--replace`; (5) bật runner trước rồi publisher, kiểm sau |
| 2 Stop DE | không dựa vào Redis: xử lý mọi unit DE đang chạy, đang tự bật lại (`activating`), đã lỗi (`failed`) hoặc còn enabled; hỏi `y/N`, nói rõ OE không nhận tín hiệu mới khi DE tắt, `disable --now` publisher trước rồi runner |
| 3 Restart DE | luôn là CẢ DE: dừng publisher trước rồi runner; bật runner, chờ 5 giây, bật publisher; chờ ra khỏi 45 giây đầu của mỗi mốc 10 phút (`DE_SAFE_WAIT=off` để bỏ chờ); kiểm sau: chạy, đã dựng việc lại, đúng bản config, không cảnh báo/lỗi |
| 4 Open Chart & Audit | bật trình xem `python -m de.src.chart.chart_server` (unit tạm `de-chart` bằng `systemd-run`, không có file unit, mất khi đăng xuất, chỉ ĐỌC Redis, mặc định 127.0.0.1:8518) nếu chưa chạy, rồi mở Chrome (profile riêng, đúng màn hình xrdp) vào trang chart; ba trang Chart, Audit và Thống kê có liên kết sang nhau; cổng bị chương trình khác chiếm thì báo và dừng (`DE_CHART_PORT` để đổi) |
| 5 Stop Chart & Audit | chỉ hiện khi chart đang chạy; dừng unit `de-chart` |

Danh sách runner lấy từ config **trên Redis** (`--list-processes`) và **đọc lại mỗi lần chọn mục**: mỗi module một runner, thêm một publisher.
Biến môi trường: `DE_LAUNCH_MODE=current` (không mở cửa sổ mới), `DE_SAFE_WAIT=off`, `DE_VERIFY_WAIT=<giây>`, `DE_START_WAIT=<giây>`, `DE_CHART_PORT=<cổng>`.

**Cài unit (thuộc triển khai D3, menu KHÔNG làm, chỉ làm khi Owner duyệt):** đường dẫn trong hai file unit là `~/Desktop/decision_engine`, rồi chạy ở gốc repo:

```bash
install -D -m 0644 de/deploy/de-runner@.service ~/.config/systemd/user/de-runner@.service
install -D -m 0644 de/deploy/de-publisher.service ~/.config/systemd/user/de-publisher.service
systemctl --user daemon-reload
```

Sau đó dùng mục 1 (Start DE). Sửa file trong `de/deploy/` thì phải chép lại và `daemon-reload`.

Hệ quả của việc bỏ các mục khác: (a) bỏ một chiến lược hoặc yếu tố trend khỏi config thì launcher KHÔNG còn đề nghị dừng runner của nó: phải tự dừng và tắt (`disable --now`) TRƯỚC khi nạp config; (b) thêm
chiến lược/yếu tố MỚI thì sau `--load-config` dùng mục 1 (Start DE) để bật runner còn thiếu; (c) log nằm ở `de/logs/de_run_*.log`, log của chart ở journal (`journalctl --user -u de-chart`).
Bash không chạy đoạn Python nào riêng: phiên bản config cho dòng trạng thái và bước kiểm sau lấy từ `--status`. Test tự động: `de/tests/test_run_de.py` (`systemctl` giả, Redis tạm); chưa chạy với unit thật.

Hiện trạng kiểm 2026-11-25: DE chạy **5 tiến trình** (4 module `ma_cross`, `combo`,
`macd`, `sma20` = 4 runner + 1 publisher; từ 2026-11-26 15:26 UTC tên unit là `de-runner@<module>` và `de-publisher`). Dashboard cũ `de-trade-chart` đã tắt và DES đã dừng, gỡ
(mục 6). Mọi unit `Restart=on-failure`,
`RestartSec=5`, tối đa 20 lần trong 300 giây. `loginctl` báo `Linger=no`: service user
chỉ sống khi còn phiên đăng nhập; muốn sống khi chưa đăng nhập thì
`loginctl enable-linger <user>`. Từ 2026-11-23 15:34 UTC (config v19, sửa `m5` và `m10`, nạp bằng `--load-config`,
không restart; trước đó v18 lúc 15:24 UTC đa khung và profile `m15`, v17 lúc 14:41 UTC thêm `h1`, `h2`): publisher 80 ô
quyết định, runner `ma_cross` 64 cặp, runner `macd` và `sma20` 64 cặp mỗi runner; vẫn 5 tiến trình. Config v20 (2026-11-25 04:31 UTC) chỉ
bỏ mục `trade_chart:`; số ô và cặp không đổi.

[added from memory 2026-11-26, TASK-DE-20261220-001] **Thử mã chart:** chart đang chạy (unit `de-chart`, cổng 8518) là thứ chủ hệ có thể đang xem. Trước khi thử: `ss -ltn | grep :8518` và `systemctl --user is-active de-chart`; thử ở cổng khác (`--port 8519`) và dọn đúng cổng đó; không dừng tiến trình theo cổng 8518 hay unit `de-chart` trừ khi chủ hệ bảo; sửa mã chart xong thì chart đang chạy vẫn là mã cũ trong bộ nhớ: báo chủ hệ nạp lại trang và dừng rồi mở lại chart.

### 7.5 Log

Log CHỈ ra **file**, không ra stdout/stderr (journald gần như trống): thư mục
`de/logs/`, mỗi tiến trình một file vì `RotatingFileHandler`
không an toàn khi nhiều tiến trình cùng xoay vòng một file (5 MB x 3 bản).
`de_run_runner_<module>.log`, `de_run_publisher.log`, `de_run_load_config.log`. Dòng log:
`thời gian MỨC tiến-trình[pid] module.hàm:dòng: event=...`. Các event chính:
`startup`, `config_uploaded`, `config_reload`, `redis_connected`, `subscribed`,
`reconcile_start`/`reconcile_end`, `signal_published`, `signal_already_published`,
`signal_expired`, `signal_skipped` (luật 5 mục 4.3: nến trend ở điểm epoch không về kịp cửa sổ; kèm
`reason=trend_late`, `strategy`, `symbol`, `timeframe`, `bartime` của tín hiệu thô bị bỏ, `waited_s`,
`limit_s`), `trend_arrived_after_decision` (WARNING; nến trend đóng cùng giờ về sau khi đã quyết bằng
nến cũ; kèm `strategy`, `symbol`, `timeframe`, `bartime`, `trend=<tên>@<khung>`, `used_close`, `late_s`,
`limit_s`), `epoch_confirmed` / `epoch_confirmed_time_differs` / `epoch_unconfirmed` (INFO) và `epoch_mismatch` (WARNING) (đối chiếu epoch với Core, mục 4.3; kèm `strategy`, `symbol`,
`timeframe`, `bartime`, `trend=<tên>@<khung>`, `engine=<present|due|none>`, `core_closes=<yes|no|unknown>`, `checks=<phép>:<kết quả>,...`, `details`), `epoch_confirmation_failed` (WARNING; đọc Core hoặc
đối chiếu hỏng, tín hiệu không bị ảnh hưởng; kèm `error`, `detail`), `warmup_incomplete`,
`candle_list_lagged` (INFO; event nến tới trước LIST của Core rồi LIST bắt kịp, mục 4.2; kèm `symbol`, `timeframe`, `bartime`, `waited_ms`, `retries`), `candle_not_in_list` (WARNING; chờ quá 60 giây vẫn chưa thấy mốc trong LIST, bỏ cặp
khỏi sổ chờ; kèm `symbol`, `timeframe`, `bartime`, `waited_s`, `retries`, `limit_s`),
`trading_hour_outside` (INFO; quy chuẩn giờ tắt, tín hiệu ngoài cửa sổ vẫn phát) / `signal_blocked_trading_hour` (INFO; quy chuẩn bật, tín hiệu bị bỏ) kèm `strategy`, `symbol`, `timeframe`, `bartime`, `entry`, `judged`, `blocking=<tài khoản>:<lý do>;...`, `trading_hour_calendar` (INFO; symbol bắt đầu có lịch dùng được, một lần), `trading_hour_unknown` (WARNING; chưa có lịch dùng được hoặc đọc lỗi, một lần mỗi symbol; kèm `reason`, `ignored`, `enforce`) (mục 4.6),
`process_failed`, `redis_connection_lost`, `config_error`, `stopped`.

**Cảnh báo trước lần Start đầu tiên hoặc sau khi tắt lâu:** `process_on_startup: true` quét
lại mọi cặp nến ngay lúc khởi động và có thể ghi + báo kênh tín hiệu còn trong cửa sổ
hiệu lực. Nếu OE đang nghe thì nó nhận ngay. Kiểm payload hợp lý trước khi để OE nghe.


### 7.6 Triển khai một thay đổi (thứ tự đã dùng ngày 2026-11-22 và 2026-11-23)

- **Chỉ đổi giá trị config** mà mã đang chạy đã hiểu: sửa `de_config.yaml`, `--load-config`; mọi
  tiến trình dựng lại việc, không restart.
- **Đổi mã** (hoặc thêm khoá config mới): (1) sao lưu `de/` và file config vào
  `~/de_backups/` (quyền 600, config có mật khẩu); (2) `pytest de/tests`, `ruff`,
  `vulture` (mục 8); (3) chọn lúc yên giữa hai mốc nến, vd phút chia 5 dư 1, giây 10 tới
  40 (Core ghi nến sau giờ đóng thường 8-24 giây, tối đa 47 giây trong 7 ngày đo); (4) dừng publisher TRƯỚC, rồi runner; (5) có khoá config mới: sửa yaml rồi `--load-config` bằng MÃ MỚI khi mọi
  tiến trình còn dừng (mã cũ từ chối khoá lạ, mã mới từ chối config thiếu khoá bắt buộc); (6) bật runner,
  chờ 5 giây, bật publisher; (7) kiểm: mọi unit `active` và `NRestarts=0`, dòng `event=startup
  ... config_version=N` đúng bản vừa nạp, `reconcile_end`, 0 dòng WARNING/ERROR, `signal_published`
  chạy tiếp; (8) dọn artifact (mục 11). Chỉ publisher dùng luật quyết định, nên đổi riêng luật đó chỉ
  cần restart publisher; runner đổi khi hàm chiến lược/yếu tố hoặc chỉ báo đổi.
- **Ví dụ 2026-11-23 (đổi luật epoch, không có khoá config mới):** chỉ publisher dùng luật quyết định
  nên chỉ restart `de-publisher@default` (lúc phút chia 5 dư 2, giây >= 10); runner không động tới. Sửa riêng chú thích trong yaml không tạo phiên bản config mới (`--load-config` báo
  `new_version=False`) và không làm tiến trình nạp lại.
- **Ví dụ 2026-11-26 (lớp đối chiếu epoch với Core, mục 4.3; đổi mã, không có khoá config mới):** sao lưu `~/de_backups/de_pre_core_confirm_20261126.tar.gz` (quyền 600); test, ruff, vulture sạch; thử đột biến trên bản sao;
  replay chỉ-đọc trên dữ liệu thật; chỉ restart `de-publisher@default` lúc 12:46:12 UTC (phút chia 5 dư 1, giây 12); runner không động tới (`data_engine.py` đổi nhưng hành vi runner không đổi). Kiểm sau: `active`, `NRestarts=0`,
  `config_version=20` (`new_version=False`), `reconcile_end written=0` (không phát lại tín hiệu nào), 0 dòng WARNING/ERROR, các dòng `epoch_confirmed` đầu tiên xuất hiện ngay lúc quét khởi động.
- **Ví dụ 2026-11-29 (luật B: quyết sớm khi mọi yếu tố `PRESENT`, mục 4.3 luật 5; đổi mã, không có khoá config mới):** sao lưu `~/de_backups/de_pre_epoch_early_exit_20261129.tar.gz` (+ `de_config.yaml.pre_epoch_early_exit_20261129`, quyền 600); 510 test, ruff, vulture sạch; thử đột biến 6/6 bị bắt trên bản sao; replay chỉ-đọc trên dữ liệu thật (571/571); chỉ restart `de-publisher` lúc 14:56:12 UTC (phút chia 5 dư 1, giây 12); runner không động tới. Kiểm sau: các unit `active`, `NRestarts=0`, `config_version=22`, `reconcile_end written=0`, 0 ERROR; cảnh báo `module_stamp_missing` của XAUUSD M5 (2 mốc cũ 26/11 hết hạn HASH trong cuối tuần, ghi trước bản cộng 3 ngày) có từ trước, không liên quan. Ca thật mà MỌI yếu tố `PRESENT` (kỳ vọng quyết sau 2-7 giây) chưa gặp tính tới 15:07 UTC.
- **Ví dụ 2026-12-03 (quy chuẩn giờ giao dịch, mục 4.6; đổi mã, CÓ khoá config mới `trading_hours`):** sao lưu `~/de_backups/de_pre_trading_hour_20261203.tar.gz` (+ `de_config.yaml.pre_trading_hour_20261203`, quyền 600); 674 test, ruff, vulture sạch; thử đột biến 25/25 bị bắt; dừng publisher rồi bốn runner (14:26:15 UTC), `--load-config` bằng mã mới (v23), bật runner, chờ 5 giây, bật publisher, bật lại `de-chart`. Kiểm sau: các unit `active`, `NRestarts=0`, `config_version=23`, `reconcile_end written=0`. Lưu ý: nạp phiên bản config mới làm trang Thống kê đếm lại từ lúc đó.
- **Ví dụ 2026-12-05 (giờ đóng thật của nến trend, mục 4.3 luật 1; đổi mã, KHÔNG có khoá config mới):** sao lưu `~/de_backups/de_pre_candle_close_time_20261205.tar.gz` (+ `de_config.yaml.pre_candle_close_time_20261205`, quyền 600); 689 test, ruff, vulture sạch; thử đột biến 16/16 bị bắt; replay chỉ-đọc trên nến Core 26/11-05/12 (80 ô, 90 nến trend bị cắt ngắn): luật cũ tái hiện 737/737 tín hiệu đã phát, luật mới 736/737, 1.178 quyết định tại hạn chờ không khác, khác biệt duy nhất là một tín hiệu MA Cross M20 XAUUSD (nến 23:00 theo luật cũ, nến 21:40 theo luật mới); dừng publisher rồi bốn runner lúc 18:01:12 UTC (phút chia 5 dư 1, giây 12), không `--load-config`, bật runner, chờ 5 giây, bật publisher (18:01:17), dừng và bật lại `de-chart` (đổi mốc `CLOSE_TIME_LIVE_SINCE` của Audit). Kiểm sau: 5 unit `active`, `NRestarts=0`, `config_version=23`, `reconcile_end written=0` ở cả năm tiến trình, 0 dòng WARNING/ERROR mới. Lần đầu có nến cắt ngắn thật sau triển khai là 22:00 UTC thứ Hai 07/12: xem log `epoch_confirmed` của các ô có tín hiệu thô quanh giờ đó.
- **Ví dụ 2026-12-06 (sổ ghi nhận, mục 5; đổi mã, KHÔNG có khoá config mới):** sao lưu `~/de_backups/de_pre_signal_ledger_20261206.tar.gz` (+ `de_config.yaml.pre_signal_ledger_20261206`, quyền 600); 699 test (689 + 10), ruff, vulture sạch; thử đột biến 10/10 bị bắt; script Lua kiểm trên Redis TẠM cổng 6399 (không phải Redis của DE; test hermetic không chạy được Lua thật): 15/15 phép kiểm đạt (ghi mới, ghi lại cùng mốc, tín hiệu có trước sổ, HASH sổ có sẵn, cắt mốc cũ xoá cả HASH, PUBLISH) rồi chạy `SignalWriter` thật từ đầu đến cuối trên Redis tạm; chỉ publisher dùng `SignalWriter` nên chỉ restart `de-publisher` lúc 16:16:12 UTC (phút chia 5 dư 1, giây 12), không `--load-config`, runner không động tới. Kiểm sau: 5 unit `active`, `NRestarts=0`, `config_version=23` (`new_version=False`), `reconcile_end written=0` (tín hiệu có từ trước không được ghi sổ bù), 0 dòng WARNING/ERROR.
- **Quay lui**: giải nén bản sao lưu mã, khôi phục file config, rồi `--load-config` (khi đó mọi tiến
  trình phải đang dừng nếu bản cũ không biết khoá mới).

### 7.7 Chart, Audit và Thống kê (trình xem chỉ đọc)

Ba trang của `de/src/chart/`, mở bằng mục 4 của `run_de.sh`. Đổi mã chart thì chỉ cần dừng rồi bật lại unit `de-chart` (mục 5 rồi mục 4, hoặc `systemctl --user stop de-chart` rồi `systemd-run` như launcher); DE không bị đụng.

- **Chart** (`/`): nến, tín hiệu thô và cuối, các yếu tố trend của một khung nhìn (chiến lược.profile x symbol).
- **Audit** (`/audit`; từ 2026-12-06 không còn mục "Things to look at", mỗi phép tự có bảng chứng minh và mỗi tín hiệu có thẻ riêng): sáu phép kiểm cho một khung nhìn, đọc Redis rồi tính lại bằng chính hàm của engine: A keyspace (nến Core nào cũng có kết quả, runner ghi trong 0,5 s), B tính lại ra cùng kết quả, C quyết định giống, D nến trend đúng luật epoch, E cửa sổ chờ. **Phép E (sửa 2026-11-30):** DE không được ghi tín hiệu cuối sớm hơn `trend_wait_seconds` sau lúc thấy tín hiệu thô, TRỪ khi mọi yếu tố trend đều đã dùng nến đóng đúng giờ đóng nến trigger (đọc từ comment, `decided_at_epoch`): luật B cho quyết ngay, và khi đó quyết sau 0 tới 30 s đều đúng. Giờ DE ghi một hàng suy từ hạn lưu còn lại: tín hiệu cuối một hạn duy nhất (`retention_seconds`); kết quả module hai hạn (cũ `2 x snapshot_bars x khung`, mới cộng thêm 3 ngày), hàng ghi TRƯỚC 2026-11-26 13:51 UTC mang hạn cũ, SAU mang hạn mới (`RESULT_TTL_CHANGED_AT`; đo trên 33.164 hàng trend: hạn cũ ghi muộn nhất 13:50:10, hạn mới sớm nhất 14:00:05). Không có mốc này thì hàng hạn mới quá 3 ngày tuổi bị hiểu muộn hơn thật 3 ngày. Hàng hạn cũ của khung H2 sống 83 ngày nên mốc còn cần tới khoảng giữa tháng 2/2027. `RULE_LIVE_SINCE` (2026-11-23 15:34 UTC, tín hiệu quyết trước đó không bị phán xét) hết tác dụng từ 2026-11-30 vì tín hiệu cuối chỉ lưu 7 ngày. **Giờ đóng nến trend (2026-12-05):** Audit và Thống kê dùng giờ đóng THẬT của nến Core (`data_engine.closing_times`) cho luật epoch (`audit_data.candle_closes`, `audit_rules.trend_reference`, `decided_at_epoch`), nhưng nến đóng trước 2026-12-05 18:01:12 UTC được chấm theo giờ mở cộng độ dài khung vì DE lúc đó dùng giờ ấy (`CLOSE_TIME_LIVE_SINCE`, `as_run_closes`); mốc này hết tác dụng khi các kết quả cũ hết hạn. Phép C còn báo `bad` cho vài tín hiệu cũ hơn 7 ngày (có từ trước, không liên quan).
- **Thống kê** (`/stats`, `stats_data.py`): đếm CẢ HỆ THỐNG từ lần nạp config mới nhất (không chọn khung nhìn), không tự làm mới: tính khi mở trang và khi bấm Refresh, mỗi lần khoảng 8 giây. Bốn bước: (1) tín hiệu thô, (2) được phát (có tín hiệu cuối nêu nó làm gốc, đọc từ comment), (3) tại điểm epoch (nến trigger của tín hiệu cuối có nến trend nào đóng đúng giờ đóng: mọi yếu tố / một phần / không), (4) OE đặt lệnh đúng lúc. Số liệu 2026-11-30 04:42 UTC (config v22 nạp 26/11 15:26:21, 3,55 ngày): thô 287, phát 226 (210 MA Cross, 16 Combo mà OE không nghe), epoch mọi yếu tố 49 / một phần 96 / không 81, OE đúng lúc 182 trên 196 tín hiệu OE phải đặt (trung vị 0,0 s, chậm nhất 5,8 s; tài khoản chậm nhất 8,6 s).
  - **Mốc đếm:** Redis không lưu giờ nạp config (`L_CONFIG:{phiên bản}` chỉ có văn bản), nên đọc từ dòng log `event=config_uploaded version=N new_version=True` (cách A, chủ hệ chốt; giờ log là giờ máy, đổi sang UTC). Cửa sổ không quá `retention_seconds` (7 ngày: chủ hệ chốt 7 ngày gần nhất là đủ); không thấy dòng log thì đếm 7 ngày và trang ghi rõ.
  - **Tín hiệu thô được TÍNH LẠI từ nến Core** (`detect` của engine, như phép B của Audit), không đọc `L_DE_*` (thô): Redis chỉ giữ kết quả thô của 500 nến cuối mỗi khung (M5 chỉ khoảng 1,7 ngày). Chỉ đếm từ nến đã ấm (sau warm-up của chiến lược và của yếu tố trend); ô nào nến Core (1200 nến) chưa đủ thì đếm từ muộn hơn mốc config (`window.laterStarts`). Cửa sổ vượt khoảng 3,6 ngày thì các profile M5 bị cắt.
  - **Số phận của tín hiệu thô không được phát** (chạy `evaluate` trên đoạn nến ngắn quanh nó, mọi nến trend đã về): trend không đồng thuận, bị hủy bởi tín hiệu ngược chiều, nến epoch không về, nến epoch về trễ hơn cửa sổ chờ (theo thiết kế, đọc `tmu` của Core), hoặc luật nói phát mà DE không phát (cần xem). Ngày 2026-11-30: 60 không đồng thuận, 1 còn đang chờ, 0 ca khác.
  - **Sổ lệnh OE** (Redis `de` db3, schema "3"): key `L_OE_{TÀI KHOẢN}_{CHIẾN LƯỢC}_{SYMBOL}_{KHUNG}:{mốc nến phát}`, `group_id` = `clientOrderId`. Vị trí (db 3, tiền tố `L_OE`) viết cứng trong `stats_data.py`, KHÔNG ở `de_config.yaml`, vì sửa config tạo phiên bản mới và làm dịch mốc đếm. "Đúng lúc" (chủ hệ chốt): lệnh tạo trong [giờ đóng nến, hạn hiệu lực] và trong 10 s sau khi DE ghi tín hiệu; nhiều tài khoản thì tài khoản CHẬM nhất quyết định; đồng hồ OE là máy khác nên cho lệch 2 s. Kết quả: đúng lúc, chậm, quá hạn, sớm bất thường, không có lệnh, chờ (tín hiệu vừa phát), OE bỏ qua, không nghe.
  - **OE bỏ qua (`held`):** tín hiệu không có lệnh nào mà OE đã có vị thế MỞ cùng chiều ở kênh (chiến lược, symbol, khung) ở MỌI tài khoản đang giao dịch kênh. Luật của OE (đọc mã OE 22/11): đã có chân cùng chiều thì bỏ, không ghi gì ở sổ lệnh. Kiểm lại trên dữ liệu 30/11: 14 trong 28 tín hiệu không lệnh khớp luật này. Chiến lược mà OE không có lệnh nào trong cửa sổ (Combo) là "không nghe", không tính là thiếu. Vị thế mở từ tín hiệu cũ hơn cửa sổ đếm vẫn được xét.
  - **Tín hiệu không lệnh đã được giải thích (2026-12-03, đọc log OE):** 31/31 ca trong 6,7 ngày: 13 ngoài giờ giao dịch của sàn (đều 22:00-22:55 UTC), 13 ngày lễ đóng sớm 26-27/11, 3 đã có vị thế cùng chiều ở cả 7 tài khoản, 2 (JP225) sáu tài khoản cùng chiều và một tài khoản khối lượng dưới tối thiểu. OE tự kiểm lịch cTrader và ghi `SIGNAL_SKIPPED` / `EXPOSURE_DECISION` / `SIZE_TOO_SMALL` ở log của nó; trang Thống kê không đọc được log đó.
  - **Giờ giao dịch (2026-12-03, mục 4.6):** Audit thêm phép F (mỗi tín hiệu cuối đã phát có vào lệnh trong cửa sổ cho phép không, theo lịch OE ĐANG ghi: quy chuẩn tắt thì ngoài giờ là NOTE, bật mà vẫn phát thì CHECK, không có lịch thì không phán; phép C không coi tín hiệu bị quy chuẩn bật chặn là lỗi). Thống kê thêm: kết quả OE "Market closed at the broker" (không lệnh và lịch của MỌI tài khoản nói đang đóng lúc đó), số phận thô "Outside the trading hours" (chỉ khi quy chuẩn bật), mục "Trading hours" theo symbol, cột và bộ lọc "Trading hours" ở bảng chi tiết. Audit và Thống kê chấm quá khứ bằng lịch hiện tại.
  - **Bảng chi tiết** ("Every signal, with timestamps"): mỗi tín hiệu thô một dòng, mới nhất trước, mọi giờ UTC: nến thô, chiều, kết cục, nến phát (kèm số nến dời), giờ DE ghi tới mili giây, epoch từng yếu tố, kết quả OE, giờ lệnh đầu tiên, độ trễ lệnh đầu và tài khoản chậm nhất, số tài khoản, trạng thái các chân; lọc theo chiến lược, symbol, kết cục, epoch và kết quả OE; tối đa 3000 dòng. Số dòng theo từng kết cục bằng đúng các bảng phía trên. **Tô sáng điểm epoch:** dòng nào có nến ở điểm epoch (nến phát nếu đã phát, ngược lại nến thô) được tô tím (đậm hơn nếu mọi yếu tố trend đều ở điểm epoch) và ô giờ nến đó in đậm; bộ lọc Epoch chọn: ở điểm epoch (bất kỳ yếu tố nào), mọi yếu tố, một phần, không ở điểm epoch, không biết. Epoch của nến thô tính cho MỌI dòng (`rawEpoch`), nên cả tín hiệu không được phát cũng lọc được.
  - **"Things to look at" có dòng "Why":** mỗi mục kèm một dòng giải thích vì sao bị xếp FAIL, CHECK hoặc NOTE. Với "đã phát mà OE không có lệnh" (FAIL), dòng đó nêu tín hiệu gần nhất của kênh mà OE đã đặt lệnh (OE vẫn nghe chiến lược), và vị thế các tài khoản đang giao dịch kênh lúc đó (`positions_at`): cùng chiều thì có thể bỏ qua, ngược chiều thì OE phải đóng rồi vào lệnh mới, không có vị thế thì OE phải mở lệnh; kết luận là không tài khoản nào có lệnh.

**Tổng quan `/overview` (TASK-DE-20261225-006).** Trang chỉ đọc trên cùng máy chủ chart: tiến trình, nến mới nhất của từng symbol, mọi lần triển khai (kể cả đang tắt); làm mới 15 s, máy chủ nhớ 10 s. Số liệu: `chart/overview_data.py` (Redis: script đọc config và sáu pipeline đọc); phần phụ thuộc máy (`systemctl --user show`, file log) ở `chart/host_state.py`, chạy kiểu khác thì chỉ thay file này.

- **Trạng thái:** `ERROR` (unit không `active`, `CRITICAL`, `config_error` chưa được thay bằng config mới hơn, runner trend thiếu hàng quá 120 s kể từ lúc Core ghi nến), `CHECK` (khởi động lại, cảnh báo trong 60 phút, phiên bản config lệch quá 60 s, thiếu nến warm-up), `UNKNOWN` (không đọc được, hoặc còn trong 120 s chờ), `IDLE (turned off)`, `OK` (chỉ runner trend: mọi cặp có hàng của nến mới nhất), `RUNNING` (runner chiến lược và publisher: chỉ biết unit đang chạy; tiến trình treo vẫn hiện `RUNNING`).
- **Khung chung (TASK-DE-20261225-007):** `chart/frame.css` (chỉ biến `--de-*` và các lớp dưới `.de-bar`) được máy chủ chèn vào chỗ `/*de-frame*/` của bốn trang Overview, Chart, Audit, Stats; thanh điều hướng giống nhau. Trang Config (cổng 8519, TASK-DE-20261226-001) dùng cùng khung; khác bốn trang kia, `config_server` đọc `config_page.html` và `chart/frame.css` từ đĩa ở MỖI lần mở trang, nên sửa một trong hai tệp đổi ngay trang đang chạy (tắt de-config trước khi gộp).
- **Trường `strategies[].last` của `/api/overview`:** `{side, time (ISO UTC), valid}` hoặc `null` (chưa có tín hiệu, hoặc không đọc được; khi đó `signal` là `unknown`). Người dùng duy nhất: trang Overview.
- **"Needs attention" do trang tính:** mỗi tiến trình `ERROR`/`CHECK`/`UNKNOWN` (cùng lý do thì gộp), lỗi config, nến không đọc được, MỌI symbol đều không có nến mới, tín hiệu không đọc được, hàng trend thiếu mà không tiến trình nào nhận. Một hoặc vài symbol đứng nến chỉ làm mờ hàng đó, không đếm (chủ hệ chốt: không có lịch thị trường).
- **Màu BUY/SELL** ở Overview (xanh dương / tím) tạm thời khác Chart và Audit (xanh lá / đỏ).
- **Sau khi mở trang (hoặc bật lại `de-chart`)** cặp đang trễ hiện `UNKNOWN` trong 120 s đầu rồi mới thành `ERROR`.
- **Không có lịch thị trường:** nến đứng hiện `no new candle since`, không suy ra đóng cửa. Unit của module đã xoá khỏi config không được liệt kê.
- **Mọi route của máy chủ chart:** header `Host` phải là `127.0.0.1`, `localhost`, `::1` hoặc đúng `--host`; lỗi trả câu cố định, không kèm nguyên văn ngoại lệ (trừ lời tham số sai).

## 8. Test và công cụ kiểm

```bash
./.venv/bin/python -m pytest de/tests -q        # 699 test (kiểm 2026-12-06)
./.venv/bin/python -m ruff check de
./.venv/bin/python -m vulture de --min-confidence 80
```

- Hiện trạng kiểm 2026-12-06: `pytest` qua hết (699 test); `vulture` và `ruff` sạch (thư mục
  `archived/` đã xoá 2026-11-23; mã cũ của nó chỉ còn ở bản nén ngoài repo
  `~/de_backups/core_engine_src_archived_20261117.tar.gz`, vì thư mục này chưa từng nằm trong git).
  Mục tiêu là cả 3 lệnh luôn sạch.
- Test **hermetic**: Redis giả (`tests/engine_support.py`: `FakeCore`, `RecordingRedis`,
  `FakeSnapshots`, `FakeClock`, `LoopEngine`...), không Redis thật, không file log thật.
- Phần lớn test là **characterization**: giá trị mong đợi tính từ đúng logic thật.
  Khi đổi logic có chủ đích thì tính lại giá trị mới bằng pipeline thật rồi cập nhật
  test, không tự đoán số.

| File test | Khoá cái gì |
|---|---|
| `test_architecture.py` | Vai trò file: ai được nối/đọc/ghi Redis, chiều import, mọi file trong `src/` phải khai ở `ALLOWED_IMPORTS` |
| `test_config_guards.py` | `parse_plan` (kể cả `profiles:` kế thừa/ghi đè/từ chối, khoá bắt buộc `trend_wait_seconds` và quan hệ với hiệu lực), nạp/đọc config có phiên bản, dựng việc từng tiến trình (mỗi profile một nhóm cặp) |
| `test_core_engine.py` | `indicator` (ATR seed SMA khớp TradingView), MA Cross, Combo |
| `test_trend_methods.py` | `bias_macd`, `bias_sma`, `bias_break` |
| `test_trading_window.py` | Giờ giao dịch (Pha 3): biên cửa sổ (20:59:59, 21:00:00, 00:00:00, 23:50), BTCUSD miễn, bảy trường cũ bị từ chối, trường nóng, runner bỏ qua khi đổi cụm, chặn bật nhầm (`--yes`), quét file git-tracked, D1(a) |
| `test_config_template.py` | Mẫu `de_config.minimal.example.yaml`: được git theo dõi, khối redis chỉ có chỗ trống, không mật khẩu, bản điền giá trị TEST nạp được (cả khi thêm chiến lược do test dựng) và cho cùng `cfg`; chỉ file yaml này được theo dõi |
| `test_run_de.py` | `--list-processes`/`--status` (chỉ đọc, mã thoát 3 và 4), `load_servers` từ chối host trống/cổng 0, menu `run_de.sh` với `systemctl` giả: Start nạp một lần rồi bật publisher cuối, không nạp lại, từ chối yaml dạng cũ, báo rõ khi chưa có unit, Stop chạy được khi Redis trống, không có `--replace` |
| `test_notify_flags.py` | RISK-DE-026: Redis nến cấm `CONFIG GET` (hai redis-server tạm): ba tiến trình thật chạy, cảnh báo một lần mỗi engine nến, ra tín hiệu cuối; Redis đầu ra/config giữ kiểm chặt; đọc được mà thiếu cờ vẫn lỗi |
| `test_golden_hours.py` | Golden công tắc TẮT: đầu ra `process_decision` giống từng byte bản ec52eca (`data/golden_hours.json`), kể cả khi cửa sổ đổi |
| `test_e2e_hours.py` | A10: ba tiến trình thật (hai runner, publisher) trên Redis tạm; công tắc TẮT phát cả tín hiệu ngoài cửa sổ; BẬT (chỉ trong test, cần `--yes`) chặn tín hiệu ngoài cửa sổ, vẫn phát trong cửa sổ; TẮT lại phát tiếp; mỗi lần đổi cụm runner ghi `config_reload_skipped`, hàng và `cfg` không đổi |
| `test_epoch_rule.py` | `merge_closed_reference`, `reference_state` (`PRESENT`, `DUE`, `NONE`) |
| `test_signal_publisher.py` | `decision_engine` (đăng ký, dời, hủy, `evaluate`, sổ cửa sổ chờ `TrendWaits` với đồng hồ giả: chờ tối đa một cửa sổ, quyết sớm khi mọi yếu tố `PRESENT`, bỏ khi điểm epoch thiếu nến, nến về sau, hẹn giờ; `Claim`, `Decision.claims` và `confirm_epoch` đối chiếu với Core: mọi trạng thái x `closing` có/không/thiếu, giờ đóng, nhìn trước) và `util` (tên key, nội dung, hạn, ghi db) |
| `test_epoch_exhaustive.py` | Luật epoch và cửa sổ chờ so với một MÔ HÌNH LUẬT số nguyên độc lập (không dùng pandas): `reference_state` + `merge_closed_reference` trên mọi tập nến trend đã về (không giả định lưới đều), `evaluate` trên miền thu nhỏ nhiều tín hiệu mỗi lần gọi (kể cả nến chưa hết cửa sổ, quyết sớm khi mọi yếu tố `PRESENT`, và tín hiệu thô bị bỏ), cộng mẫu ngẫu nhiên hạt 2311; quyết sớm luôn là tập con của quyết sau cửa sổ và không bỏ tín hiệu nào; kiểm cả `claims` (một claim cho mỗi nến đã quyết x yếu tố, trạng thái và nến trend đã dùng đúng mô hình, hạt 2611); khoảng 30 giây |
| `test_data_engine.py` | Đọc nến/kết quả module, bộ đệm gia tăng phải giống hệt đọc đầy đủ, nghe keyspace; `read_candle_close` / `DataEngine.candle_close` (chuẩn hoá `closing`, thiếu/rỗng/sai khuôn thì không biết, bảng nến không đổi cột); sổ chờ LIST (event tới trước LIST: cặp vào sổ chờ, nhịp giãn dần, đọc lại thấy nến và ghi `candle_list_lagged`, quá hạn ghi `candle_not_in_list` và bỏ, event mới hơn giữ giờ lần đầu, ghi bù nến cũ và engine module không vào sổ) |
| `test_redis_connector.py` | Nối, nghe, nối lại, ghi List–Hash nguyên tử; script ghi List–Hash (đúng thứ tự đối số, không PUBLISH, không có bản có sổ; đã có thì dừng) và các test khác; chỉ ghi khi chưa có, PUBLISH sau cả hai lần ghi) |
| `test_lane.py` | Xử lý một việc (kể cả cửa sổ chờ nến trend qua `process_decision`: đồng hồ giả, log `signal_skipped` và `trend_arrived_after_decision`, giờ ảo nhảy mà đồng hồ thật không, quyết sớm; móc `wake`/`due` của vòng lặp (thức đúng giờ hẹn, runner và publisher đọc lại cặp nến chờ LIST, kể cả một vòng thật với `DataEngine` + `FakeCore` tái hiện đúng sự cố 30/11-01/12); đối chiếu epoch với Core qua `process_decision`: `epoch_confirmed` / `epoch_unconfirmed` / `epoch_mismatch` / `epoch_confirmation_failed`, mỗi nến một lần, tín hiệu giống hệt), vòng lặp sự kiện, nạp lại config không restart, `main.py` |
| `test_log.py` | File log riêng mỗi tiến trình, quy ước logger |
| `test_chart.py` | Trang Chart và máy chủ: dựng khung nhìn từ Redis giả, gốc của tín hiệu cuối đọc từ comment, chỉ GET, chart không ghi/nghe Redis và chỉ import phần đọc/tính của engine |
| `test_audit.py` | Trang Audit: kịch bản một DE đúng thì cả năm phép xanh; mỗi test cố ý làm sai MỘT thứ và đòi đúng ô, đúng mức, đúng lý do; phép E (quyết ngay khi mọi yếu tố ở điểm epoch, hạn lưu hai chế độ và mốc đổi hạn, hàng cũ hơn 3 ngày) |
| `test_stats.py` | Trang Thống kê: kịch bản một DE đúng cộng sổ lệnh OE giả (hai tài khoản); mốc nạp config đọc từ log (kể cả múi giờ), cửa sổ 7 ngày, tín hiệu thô tính lại, số phận từng tín hiệu thô, epoch (cả của nến thô), OE đúng lúc/chậm/thiếu/bỏ qua/không nghe, bảng chi tiết và bộ lọc epoch, dòng "Why" của từng mục cần xem, chỉ đọc, câu chữ; đột biến 28/28 bị bắt |

## 9. Thêm chiến lược / yếu tố trend

**Thêm một chiến lược** (đã được khoá bởi test: tên không viết cứng trong mã):

1. `de_module/<tên>.py`: hàm `detect(frame, *, <tham số>)` nhận nến khung trigger
   (cột `bartime, open, high, low, close, volume`, tăng dần) và trả bản sao có thêm
   `signal` (+1/-1/0) và `signal_reason`. Tham số keyword-only, không giá trị mặc
   định. Chỉ chứa luật "khi nào, hướng nào", công thức chỉ báo mới thì thêm vào
   `indicator.py`.
2. `tests/test_architecture.py`: thêm `"de_module/<tên>": {"indicator"}` vào
   `ALLOWED_IMPORTS` (không thì test fail vì file ngoài sơ đồ).
3. `de_config.yaml`: thêm `strategies.<tên>` (`file`, `params`, phần chung, và `profiles:` bắt buộc; mỗi profile có đủ
   `trigger`, `symbols`, `atr_period`, `max_shift_bars`, `validity_seconds` hoặc `validity_bars`, `trend_wait_seconds`,
   `order_type`, `trend`, tự khai hoặc kế thừa phần chung) rồi `--load-config`.
   Mỗi (chiến lược, symbol, khung trigger) chỉ một profile; chiến lược khác nhau chạy chung một (symbol, khung trigger) được.
4. Bật runner cho module mới: mục 1 (Start DE) trong `run_de.sh` (tự thêm
   `de-runner@<tên>` theo config). Publisher đang chạy tự dựng lại việc khi
   config đổi.
5. Thêm test hermetic cho luật mới.
6. Loại lệnh mới ngoài `MARKET`/`STOP` thì phải sửa `util.ORDER_TYPES` và
   `util.to_hash_fields` (và báo OE).

**Thêm một profile cho chiến lược có sẵn** (chỉ đổi config, không sửa mã): khai nó trong
`strategies.<tên>.profiles` với khung trigger khác (hoặc cùng khung nhưng symbol tách
rời), rồi `--load-config`. Các tiến trình đang chạy tự dựng lại việc, KHÔNG cần runner
hay unit mới vì runner của chiến lược chạy mọi profile của nó, và runner yếu tố trend tự
chạy thêm khung mà profile mới tham chiếu. Kênh và key kết quả dùng chung tên chiến lược
(khung phân biệt), nên OE nghe theo mẫu tên sẽ nhận luôn khung mới. Chú ý hiệu lực của
profile mới so với độ trễ ghi nến của khung trend nó tham chiếu (mục 10). Không cần thêm
file. Profile mới
thừa kế `trend_wait_seconds` của phần chung (hoặc khai riêng, vẫn phải nhỏ hơn hiệu lực của nó).

**Thêm một yếu tố trend:** thêm hàm `bias_<type>(frame, *, ...)` vào `de_module/trend.py`
(trả mảng int64 `+1/-1/0` đúng độ dài frame), khai ở `trends:` (`type: <type>` và tham
số), rồi cho chiến lược tham chiếu nó ở `strategies.<tên>.trend` với khung **không nhỏ
hơn** khung trigger và thuộc `redis.candles.timeframes`. Bật runner của yếu tố mới như
trên. Không phải sửa file nào khác.

## 10. Hạn chế đã biết

- Luật epoch của DE suy từ nến trend đã về (mục 4.3): ngày đổi giờ mùa hè/đông của symbol chạy 24/7
  có thể bỏ oan một nến khung dài; nến cùng giờ mà DE không suy ra trước, về trễ hơn cửa sổ chờ, thì DE
  dùng nến cũ (có cảnh báo `trend_arrived_after_decision`, không rút được tín hiệu); tín hiệu của nến còn
  yếu tố `DUE` / `NONE` phát muộn thêm cửa sổ chờ (khoảng 40-45 giây sau giờ đóng nến), nến mà mọi yếu tố đã
  `PRESENT` quyết sớm (khoảng 1/4 số tín hiệu trong replay 6 ngày).
- Core ghi nến ĐẦU TIÊN của nhịp mới sau 22:00 thứ Hai trễ ở hai tuần 02/11 và 09/11 (khoảng 15 phút với
  M45, 1 giờ với H2, H3, H4, ở 6 chỉ số; BTCUSD luôn đúng giờ, XAUUSD không có nến 22:00), tuần 16/11 đúng
  giờ; chưa biết các tuần sau. Các profile có yếu tố trend ở M45, H2, H3 hoặc H4 (m20, m30, m45, h1, h2; `h1` và `h2` cả hai yếu tố)
  dính việc này (mục 4.3, giới hạn d). Đó là chuyện phía Core ghi nến; DE không tự bù.
- Sau khi nạp một profile mới hoặc đổi trend của profile, publisher xét lại 3 nến cuối của các ô đó: tín hiệu đã
  quá hạn thì ghi `signal_expired` (không phát) và dòng này LẶP LẠI ở mỗi nến mới tới cho tới khi tín hiệu rời cửa
  sổ xét lại (vd JP225 H1 nến 13:00: 14:41:43 lúc nạp `h1`, `h2`, rồi 15:00:11, 15:24:32 lúc nạp v18, 15:34:32 lúc nạp v19, dự kiến 16:00).
  Khi nạp một khung trend MỚI, publisher có thể xét lại nến cũ trước khi runner kịp ghi kết quả trend của khung đó,
  nên ghi `signal_skipped reason=trend_late waited_s=0.0` cho tín hiệu thô cũ (đã quá hạn, không mất tín hiệu còn
  hiệu lực): lúc nạp v18 có đúng 1 dòng (HK50 M15 nến 14:15); lúc nạp v19 (thêm khung trend M15) không có dòng nào.
- Sổ cửa sổ chờ nến trend chỉ ở bộ nhớ (mục 4.3 luật 5): restart hoặc nạp lại config thì mất, cửa sổ
  đếm lại (tín hiệu chậm tối đa một cửa sổ sau restart) và một tín hiệu thô đã bị bỏ có thể được phát
  nếu lúc đó còn hiệu lực.
- Nến trend bị cắt ngắn lúc nghỉ phiên (XAUUSD H4 mở 19:00 đóng 22:00, H2 mở 21:00 đóng 22:00...): từ 2026-12-05 DE dùng giờ đóng thật Core ghi (`closingtime`, mục 4.3 luật 1) nên dùng đúng nến đó. Phụ thuộc Core ghi `closingtime` (có từ 2026-11-26 04:10 UTC; thiếu hoặc ngoài khoảng hợp lệ thì rơi về giờ mở cộng độ dài khung, như trước). Kết quả module ghi trước 18:01:12 UTC ngày 2026-12-05 vẫn mang giờ cũ (HASH chỉ ghi một lần): Audit và Thống kê chấm chúng theo giờ cũ (`CLOSE_TIME_LIVE_SINCE`, tự hết tác dụng khi các hàng cũ hết hạn, khung H2 khoảng 83 ngày). Giờ đóng NẾN TRIGGER chưa đổi (giờ mở cộng độ dài khung): trigger M45, H2 bị cắt lúc 22:00 có `valid_from` muộn hơn giờ đóng thật.
- Lớp đối chiếu epoch với Core (mục 4.3) chỉ phủ nến CẦN QUYẾT (có tín hiệu thô) và phụ thuộc hai trường Core ghi: `closingtime` mới có từ 2026-11-26 04:10 UTC và chưa từng được ghi qua một tuần đặt lại nhịp nến
  (CN 23:00, T2 22:00 UTC), nên chưa biết nó ghi gì ở các mốc đó (đo lại ngày 29/11 và 30/11); `closing` vắng ở khoảng 0,8% nến M5 (chủ yếu giờ nghỉ) và nói có khung mà không có nến ở giờ nghỉ. Sổ "đã đối chiếu" chỉ ở bộ nhớ:
  restart thì một nến còn trong cửa sổ xét lại có thể được đối chiếu và ghi log lần nữa (không ảnh hưởng tín hiệu).
- Giờ giao dịch (mục 4.6) là một cửa sổ UTC cố định: không phủ nghỉ giữa phiên, đóng sớm, ngày lễ, và lệch với phiên của một số symbol (HK50, JP225 chưa kiểm). Công tắc đang TẮT; bật cần FLAT (3b) và điều kiện ở TASK-DE-20261223-003 mục 7. Audit và Thống kê chấm quá khứ bằng cửa sổ hiện tại.
- Dự phòng event tới trước LIST (mục 4.2) chỉ phủ trường hợp CÓ event: lúc link replication tới Core đứt rồi đồng bộ đầy đủ (29/11 10:38-10:50 UTC, 12 phút, 59 MB) không có event nào cho các nến trong bản đồng bộ, nên DE vẫn chỉ xử lý ở event kế
  tiếp. Tín hiệu đã mất trước 2026-12-02 (GER40 M10 30/11 08:10, US30 M5 30/11 23:30, JP225 M5 01/12 15:40) không lấy lại được. Chưa bắt trực tiếp lần nào khe hở lớn hơn 0,6 ms, nên nguyên nhân khe hở (Core tạm dừng giữa hai lệnh hay luồng replication bị cắt đoạn)
  là giả thuyết; dòng `candle_list_lagged` sẽ cho số đo thật.
- Sổ ghi nhận (`L_CHANNEL_*` cũ, 2026-12-06) và kênh Pub/Sub đã bỏ ở TASK-DE-20261223-001; `L_CHANNEL_*` nay là tín hiệu cuối (mục 5). Dữ liệu cũ dưới tên cũ (nếu có) không được chuyển; chưa có DE nào chạy trên de8.
- Đổi tham số của một chiến lược đang chạy **chưa** tự xoá kết quả cũ trong `L_DE_*` (tín hiệu thô):
  cần chọn giữa xoá rồi tính lại, hoặc đặt tên mới cho chiến lược.
- Tham số của chiến lược/yếu tố hiện chỉ nhận **số nguyên >= 1** (`_bind_params`).
- Nến về Redis nguồn **sau** giờ đóng (không tức thì), và độ trễ khác nhau theo nguồn
  và khung: ghi chú trong bản mẫu config (đã xoá 2026-11-18, còn ở `~/de_backups/`) nêu
  Core AEN ghi nến M45 chậm đều khoảng 310-373 giây nên `ma_cross` từng dùng
  `validity_seconds: 600` thay vì 180. Hạn hiệu
  lực quá hẹp thì tín hiệu bị bỏ (`signal_expired`). Từ 2026-11-18 chủ hệ chốt 300 giây cho
  mọi profile của `ma_cross`; profile `m20` tham chiếu M45 nên cứ 3 giờ lại có một nến M20 đóng
  trùng đúng lúc nến M45 đóng, publisher phải chờ nến M45 (epoch). Số đo 2026-11-22 (7 ngày, mọi cặp
  khung của Core): nến về sau giờ đóng từ 7,7 giây (trung vị, M5) tới 18 giây (H3), lớn nhất 47 giây,
  không nến nào trễ quá 60 giây; trong 28.088 lần nến trigger và nến yếu tố đóng cùng giờ, nến yếu tố
  về sau nến trigger tối đa 33,1 giây và chỉ 1 lần quá 30 giây. Tức không còn thấy mức 310-373 giây
  của ghi chú cũ.
- Trong một chiến lược nhiều profile, `file` và `params` dùng chung: runner chạy một hàm
  với một bộ tham số cho mọi profile, nên chưa có profile nào đổi được chu kỳ SMA/MACD
  riêng (muốn vậy phải thêm tham số theo cặp ở `ModuleJob`).
- Trang Thống kê và Audit (mục 7.7): kết quả thô và kết quả trend ở Redis chỉ giữ 500 nến cuối mỗi khung nên phải tính lại từ nến Core (1200 nến); `RESULT_TTL_CHANGED_AT` là hằng viết cứng, còn cần tới khoảng giữa 2/2027; vị trí sổ lệnh OE (db 3, tiền tố `L_OE`, schema "3") viết cứng ở `stats_data.py`, OE đổi khuôn thì phải sửa; "OE bỏ qua" suy ra từ luật của OE đọc ngày 22/11 và dữ liệu sổ lệnh, không phải từ log của OE.
- `docs/DE_Workflow.html` và `docs/DE_Logic.html` là tài liệu viết tay: khi đổi hành vi (luật chốt, tên key, hạn
  hiệu lực, cửa sổ chờ) phải cập nhật chúng cùng lúc.

## 11. Dọn dẹp sau khi chạy thật/test

Sau mỗi lần chạy thật hoặc kiểm bằng `pytest`/`ruff`/`vulture`:

```bash
rm -rf .ruff_cache .pytest_cache
find . -name "__pycache__" -not -path "./.venv/*" -exec rm -rf {} +
```

Chạy kiểm với `PYTHONDONTWRITEBYTECODE=1`, `pytest -p no:cacheprovider` và
`ruff --no-cache` thì không sinh artifact. **Không xoá `de/logs/`** (đó là log vận hành thật, không phải cache). Service tự sinh lại
`__pycache__` mỗi lần restart; dọn rồi kiểm `find` rỗng.


## Phụ lục A. Lịch sử thay đổi (nguyên văn phần đầu CLAUDE.md, 16/11 - 06/12/2026)

Khối này không có trong lịch sử git của nhánh `de-main` (một commit) và không có trong `catchup.md ## Log` (bắt đầu 09/12); chuyển nguyên văn.

**Mọi khẳng định trong file này phải khớp code thật.** Bản này được viết lại ngày
2026-11-16 bằng cách đọc lại từng file trong `de/src/`, `des/src/`, hai bộ
`tests/`, hai file `run_*.sh`, các unit systemd, và đối chiếu với `de_config.yaml`
đang chạy (lúc đó repo còn cả `des/`). Cập nhật ngày 2026-11-22 (theo lệnh chủ hệ): thêm các profile `m30`, `m45`,
`m5` của MA Cross và `m45` của Combo, hạn chờ nến trend `trend_wait_seconds` (mục 4.3,
luật 5), bảng "ai nghe cái gì, ghi vào đâu" (mục 4.1), `trade_chart.py` (đã chuyển khỏi repo ngày 2026-11-25), và phần giới hạn
"DE chưa tự biết nến nào đóng" (nay đã thay bằng luật ngày 2026-11-23). Cập nhật ngày 2026-11-23
(theo lệnh chủ hệ): luật epoch của DE đổi từ "đoán bằng phép chia dư rồi chờ có điều kiện" sang
"mọi tín hiệu thô chờ đủ cửa sổ `trend_wait_seconds` rồi mới quyết; điểm epoch suy từ nến trend đã
về" (mục 4.3 luật 1 và 5); số đo ghi rõ ngày đo.
Cập nhật tiếp cùng ngày 2026-11-23 (theo lệnh chủ hệ): thêm hai profile `h1` (trigger H1, trend H3) và
`h2` (trigger H2, trend H4) của MA Cross, config v17 (mục 1, 4.1, 4.3, 7.2, 10). Cập nhật tiếp (theo lệnh
chủ hệ, config v18 lúc 15:24 UTC rồi v19 lúc 15:34 UTC): ĐA KHUNG THỜI GIAN cho MA Cross, mỗi profile dùng `macd` và
`sma20` ở hai khung khác nhau (`macd` khung kế, `sma20` khung kế nữa trong dãy M5, M10, M15, M20, M30, M45, H1, H2,
H3, H4, tức mỗi profile dùng 3 khung khác nhau: 1 trigger và 2 khung trend), và thêm profile `m15` (mục 1, 4.1, 7.2,
10); v19 sửa m5 và m10 về đúng dãy này (v18 nạp theo một ví dụ nhầm của chủ hệ).
Cập nhật ngày 2026-11-25 (theo lệnh chủ hệ): xoá `de/src/vendor/` (dashboard "OE Account Snapshot": `trade_chart.py` và thư
viện biểu đồ đi kèm; OE đã tự chép về máy họ để triển khai tiếp) và xoá thư mục `des/` (DES; WE đã kéo về OG8, mục 6); bỏ
các mục dashboard khỏi `run_de.sh` và đánh số lại menu (mục 7.4); `de/tests` còn 404 test. Bản sao lưu cuối trước khi xoá:
`~/de_backups/de_des_pre_removal_20261125.tar.gz` (`de/`, `des/` không kèm log, `run_de.sh`, CLAUDE.md, `docs/`, hai unit `des-*`)
và `~/de_backups/des_logs_20261125.tar.gz` (log của `des/`). Cùng ngày (theo lệnh chủ hệ, sau khi xong việc trên): tắt dashboard cũ
`de-trade-chart`; xoá db11 của Redis `de` (kết quả cũ của DES, 106.352 key; db3 là sổ lệnh OE và db10 là nến DFS không đụng); bỏ mục
`trade_chart:` khỏi `de_config.yaml` và nạp config v20 lúc 04:31:11 UTC (so với v19 chỉ bỏ mục đó; 5 tiến trình tự nạp lại, không restart;
bản sao lưu config: `~/de_backups/de_config.yaml.pre_trade_chart_removal_20261125`). Cũng ngày đó (theo lệnh chủ hệ): tạo lại file config mẫu
`de/src/de_config.example.yaml` để đẩy lên GitHub (mục 7.1). Cập nhật 2026-11-26 (theo lệnh chủ hệ): launcher `run_de.sh` đơn giản hoá còn Start / Stop / Restart cả DE và mở / tắt Chart & Audit (mục 7.4). Cập nhật tiếp 2026-11-26 (theo lệnh chủ hệ): thêm lớp ĐỐI CHIẾU epoch với hai trường `closing` và `closingtime` mà Core ghi trên mỗi nến,
chạy cạnh luật epoch tự suy, chỉ để xác nhận và cảnh báo (mục 4.3, 7.5, 7.6); `de/tests` còn 514 test; cùng ngày audit vòng 1 bỏ 16 dòng phòng thủ thừa ở `data_engine.py` và `redis_connector.py` (còn 513 test), rồi audit vòng 2 bỏ 5 dòng thừa ở `configuration.py` (khoá cũ `warmup_bars` không còn bị từ chối riêng, `live.price_decimals` thành khoá bắt buộc, mã khung phải kèm số; còn 512 test). Cùng ngày audit vòng 2 (`configuration.py`): hạn lưu HASH kết quả module cộng thêm 3 ngày (mục 4.5); bỏ hẳn `--symbols`, `redis.enabled`, cách khai chiến lược không có `profiles:` và warm-up dạng `{window}` (config v21 lúc 13:52 UTC chỉ bỏ dòng `enabled`); ghi rõ các giá trị kỹ thuật ngầm còn giữ (mục 2); còn 508 test. Cuối ngày (theo lệnh chủ hệ) bỏ luôn NHIỀU NGUỒN NẾN: nguồn khai thẳng ở `redis.candles` (config v22 lúc 15:26 UTC), unit thành `de-runner@<module>` và `de-publisher` (file mới `de/deploy/de-publisher.service` thay `de-publisher@.service`), launcher theo đó; còn 502 test; sửa Audit đọc đúng hạn lưu mới và cũ của kết quả module (còn 504 test). Ngày 2026-11-27 (theo lệnh chủ hệ) audit vòng 3 bỏ 7 dòng thừa ở `decision_engine.py` (guard danh sách yếu tố rỗng trong `register` vì configuration đã chặn, guard `lookback_bars < max_shift_bars`, guard bảng nến rỗng của `TrendWaits`, `float()` lặp) và câu docstring còn nhắc DES; thêm test cho bước `_forget` thôi canh nến trend khi nến trigger ra khỏi bảng (trước đó không test nào chạy tới); replay chỉ-đọc trên dữ liệu thật 80 ô cho kết quả giống hệt bản cũ; còn 503 test. Cũng ngày 2026-11-27 (theo lệnh chủ hệ) tinh lại lớp đối chiếu epoch: giờ đóng Core ghi khác giờ engine tin mà nến engine dùng vẫn đúng nến phải dùng (vd nến XAUUSD H4 mở 19:00 đóng 22:00 vì nghỉ phiên) chỉ còn là INFO `epoch_confirmed_time_differs`; `epoch_mismatch` WARNING dành cho ca có hại (Core nói nến trend KẾ TIẾP đã đóng kịp mà engine dùng nến cũ hơn: `newer_candle_closed`); mục 4.3, 7.5, 8, 10; còn 507 test. Ngày 2026-11-29 (theo lệnh chủ hệ) đổi luật cửa sổ chờ từ "mọi nến chờ ĐỦ 30 giây" thành "chờ TỐI ĐA 30 giây, epoch xác định TRƯỚC, nến mà MỌI yếu tố đã `PRESENT` quyết SỚM" (luật B; mục 4.3 luật 5, 7.2, 7.6, 8, 10): chỉ `decision_engine.py` đổi, chỉ restart publisher lúc 14:56:12 UTC, config vẫn v22; `de/tests` còn 510 test; tài liệu `docs/DE_Logic.html` (thêm 2026-11-28) và `docs/DE_Workflow.html` (viết lại 2026-11-27) được cập nhật theo luật mới (mục 3). Ngày 2026-11-30 (theo lệnh chủ hệ) ba thay đổi, tất cả chỉ ở `de/src/chart/` (mã engine 0 byte đổi, DE không restart, chỉ dừng rồi bật lại unit `de-chart`): (a) thêm trang THỐNG KÊ `/stats` (mục 3, 7.4, 7.7): đếm tín hiệu từ lần nạp config mới nhất qua bốn bước thô, được phát, tại điểm epoch, OE đặt lệnh đúng lúc (sổ lệnh OE ở db3), kèm bảng chi tiết mỗi tín hiệu thô một dòng với giờ UTC tới mili giây; (b) sửa phép E của trang Audit: hạn lưu HASH kết quả module đổi lúc 2026-11-26 13:51 UTC làm giờ ghi của hàng cũ hơn 3 ngày bị suy sai đúng 3 ngày (64 FAIL oan, hằng `RESULT_TTL_CHANGED_AT`), và quyết sớm theo luật B nay đúng khi mọi yếu tố ở điểm epoch (mục 7.7); (c) `de/tests` còn 581 test; sao lưu `~/de_backups/chart_pre_stats_20261130/` và `~/de_backups/audit_pre_e_fix_20261130/`. Ngày 2026-12-02 (theo lệnh chủ hệ) thêm cơ chế DỰ PHÒNG cho nến tới TRƯỚC LIST của Core (mục 4.2, 5, 7.5, 10): event `hset` báo nến mà LIST chưa có mốc đó thì `DataEngine` đưa cặp vào sổ chờ và đọc lại theo nhịp giãn dần (0,05 tới 5 giây, tối đa 60 giây) thay vì bỏ qua im lặng như trước (sự cố 30/11 tới 01/12: 8 nến trượt một nhịp, 3 tín hiệu mất, 1 tín hiệu quyết bằng nến trend cũ); sửa `data_engine.py` và `configuration.py` (móc `due` và `wake` của `_run_loop`, cho cả runner lẫn publisher), không có khoá config mới; `de/tests` còn 593 test; sao lưu `~/de_backups/de_pre_candle_list_wait_20261202.tar.gz`. Ngày 2026-12-03 (theo lệnh chủ hệ, cách B) thêm QUY CHUẨN GIỜ GIAO DỊCH (mục 4.6, 5, 7.2, 7.5, 7.7, 10): file mới `de/src/trading_hour.py` (thuần), khối config bắt buộc `trading_hours`, publisher đọc lịch OE ghi (`L_SCHEDULE_{SYMBOL}`, db3) trước khi phát; đang chạy với `enforce: false` (chỉ ghi log, vẫn phát); Audit thêm phép F, Thống kê thêm loại "sàn đóng" và "ngoài giờ"; phần OE ghi lịch là việc của phía OE (ngoài repo); `de/tests` còn 674 test; sao lưu `~/de_backups/de_pre_trading_hour_20261203.tar.gz` (+ `de_config.yaml.pre_trading_hour_20261203`). Ngày 2026-12-05 (theo lệnh chủ hệ) GIỜ ĐÓNG THẬT của nến trend (mục 4.3 luật 1, 4.5, 5, 7.6, 7.7, 10): `close_time` của kết quả module lấy từ `closingtime` Core ghi trên nến (khi hợp lệ) thay cho giờ mở cộng độ dài khung, nên nến cuối ngày bị cắt lúc nghỉ phiên (vd H2 mở 21:00 đóng 22:00) được coi là đã đóng và nến trigger đóng lúc đó dùng đúng nến ấy (trước đó dùng nến cũ hơn: 5 nến từ 26/11, 2 tín hiệu phát); `DUE`/`NONE` vẫn suy theo lưới; sửa `data_engine.py` (cột `closingtime` của bảng nến, `closing_times`), `util.py`, `decision_engine.py` (`reference_state`, `merge_closed_reference(ref_open_name)`, `comment` ghi giờ mở thật) và `chart/` (Audit, Thống kê, mốc `CLOSE_TIME_LIVE_SINCE`); không có khoá config mới, config vẫn v23; restart runner lúc 18:01:12 UTC và publisher lúc 18:01:17 UTC, `de-chart` bật lại; `de/tests` còn 689 test; sao lưu `~/de_backups/de_pre_candle_close_time_20261205.tar.gz` (+ `de_config.yaml.pre_candle_close_time_20261205`). Ngày 2026-12-06 (theo lệnh chủ hệ, phương án 1) bỏ mục "Things to look at" khỏi trang AUDIT (chỉ `chart/audit_page.html`: mục, CSS `.ex` và `.empty`, hàm `renderExceptions`; mã engine 0 byte đổi, chỉ dừng rồi bật lại unit `de-chart`; `de/tests` vẫn 689 test); trang Thống kê giữ mục đó (mục 7.7); phía `audit_data.py` vẫn trả JSON `exceptions` vì test_audit dùng nó làm chuẩn đối chiếu; sao lưu `~/de_backups/chart_pre_audit_no_exceptions_20261206.tar.gz`. Cùng ngày 2026-12-06 (theo lệnh chủ hệ, theo đề xuất của Mentor; sổ có tên chiến lược, timestamp là giờ mở nến) thêm SỔ GHI NHẬN mỗi tín hiệu đã publish (mục 4.1, 5, 7.6, 10): LIST và HASH mang ĐÚNG TÊN KÊNH `L_CHANNEL_{CHIẾN LƯỢC}_{SYMBOL}_{KHUNG}` + HASH `<LIST>:{mốc}` (symbol, khung, chiến lược, giờ mở nến phát, `tradeSide` BUY 1 / SELL 2, `clientOrderId`), ghi cùng lệnh Lua nguyên tử với tín hiệu `L_DE_*` (script mới `_WRITE_LIST_HASH_RECORD_SCRIPT`, hàm `redis_connector.write_list_hash_with_record`; script ghi kết quả module KHÔNG đổi), cùng hạn lưu và số mốc tối đa với tín hiệu; không có khoá config mới (tận dụng `redis.output.channel_prefix`, nay phải khác ba tiền tố còn lại); chỉ restart publisher lúc 16:16:12 UTC, config vẫn v23; `de/tests` còn 699 test; sao lưu `~/de_backups/de_pre_signal_ledger_20261206.tar.gz` (+ `de_config.yaml.pre_signal_ledger_20261206`).

> Bản trước của file này mô tả `core_python` / `og_signal` / `order_gateway` /
> `strategy_lab` (đọc nến từ SQL Server, xuất CSV, dashboard). Các thư mục đó **không
> còn trong working tree** (đã xoá, chưa commit). Muốn xem lại thì đọc git history,
> commit `60d08a9` là bản cuối còn đủ chúng. Đừng dùng bất cứ điều gì của kiến trúc đó
> để suy ra cách `de` chạy.


## Phụ lục B. Số đo chưa có trong thân tài liệu

Hai phép đo chỉ đọc của ngày 2026-12-05, chép từ auto-memory lúc chuyển đổi (TASK-DE-20261220-001). Script đo nằm ở thư mục tạm của phiên cũ và có thể đã mất; chưa đo lại ngày chuyển đổi.

**B1. Lịch sàn không dùng để biết trước điểm epoch [V 2026-12-05].** Chủ hệ hỏi nếu làm theo lịch sàn thì DE có biết thời điểm epoch không; trả lời: không, epoch vẫn theo nến Core (`reference_state`), lịch chỉ lọc giờ vào lệnh (mục 4.6); chủ hệ nói "chưa cần làm gì". Đo tuần 29/11-04/12, so `closingtime` Core của M45, H1, H2, H3, H4 với giờ đóng suy từ lịch ở db3 (neo lưới tại mỗi lúc sàn mở, cắt lúc sàn đóng), làm tròn giờ sàn tới 60 phút, chọn tài khoản khớp nhất mỗi symbol: XAUUSD 100%, BTCUSD 100% (chỉ MC3 và làm tròn tới giờ; làm tròn 5 phút chỉ 44%), JP225 80%, HK50 54%, US30, US500, US100, GER40 46%. Ví dụ: Core mở nến US30 H4 22:00 ngày 01/12 khi lịch cả 7 tài khoản đang đóng (mở lại 23:00-23:05). Hệ quả: không thay luật epoch bằng lịch sàn.

**B2. Phép trừ DUE/NONE trên 16 cặp khung đang chạy [V 2026-12-05].** Đo nến Core từ 02/11 12:00 tới 05/12 05:50 UTC, 8 symbol, 16 cặp trigger-trend của config v23 (gồm các cặp v18/v19 mà mục 4.3 ghi "chưa đo"), gọi chính `reference_state` với bảng chưa có nến trend của giờ đó và coi các nến trước đã về: DUE và có nến 43.222; DUE mà không có nến 0 (không bỏ oan); NONE và không có nến 79.203; NONE mà có nến 310, trong đó 274 về trong 30 giây sau nến trigger theo `tmu` và 36 trễ khoảng 1 giờ (H1->H2, H1->H3, H2->H4 của 6 chỉ số, đêm 02/11 và 09/11). Không nến DUE nào về trễ quá 30 giây. Tổng 122.735 phép thử. Đo lại nếu đổi cặp khung.


## Phụ lục C. Hệ thống liên quan (tham chiếu, [U] cho tới khi kiểm lại, S12)

Chép từ auto-memory lúc chuyển đổi. Các dòng ghi ngày quan sát gốc; chưa kiểm lại (nhiệm vụ chuyển đổi không được SSH hay đọc Redis). Không có thông tin đăng nhập: hỏi chủ hệ khi cần, không lưu vào tài liệu. Địa chỉ và trạng thái máy khác thuộc về registry và hồ sơ của module tương ứng, không phải thiết kế của DE.

- **OE** (máy Windows 10.11.12.10; quan sát 2026-11-22 và 2026-12-03, TRƯỚC TASK-DE-20261223-001: lúc đó nghe kênh `L_CHANNEL_*` bằng SUBSCRIBE và đọc HASH `L_DE_...:{mốc}`; từ task này OE đọc keyspace event `hset` trên `L_CHANNEL_*` và `tradeSide` là số; phía OE chưa kiểm): nghe kênh `L_CHANNEL_*` bằng SUBSCRIBE theo danh sách tên, đọc HASH `L_DE_{CHIẾN LƯỢC}_{SYMBOL}_{KHUNG}:{mốc}`; dùng `tradeSide`, `stopPrice` (STOP), `atr`, `valid_from`, `expirationTimestamp`, `clientOrderId`, `comment`; không kiểm lại dữ liệu của DE (không chống trùng, không kiểm hợp lệ). Đặt lệnh: SL bằng 2,618 ATR, ba chân TP ở 2,618, 3,330 và 4,236 ATR, mỗi chân một phần ba ngân sách rủi ro; rủi ro tổng chia đều cho số kênh. Cấu hình nóng ở Redis db4 (`OE_CFG_<tài khoản>`). OE lấy lịch giao dịch từ cTrader và bỏ tín hiệu khi sàn đóng; MetaTrader (mtapi) không có lịch phiên. Tham số và cách đặt lệnh là việc của chủ hệ.
- **BO** (máy Windows 10.11.12.20; 2026-11-22): hệ thống backtest; nhận tín hiệu từ Redis của WE, chạy cTrader CLI trên tick thật, lưu kết quả ở SQL Server `bo_research` và dashboard cục bộ. Không đọc trực tiếp từ DE.
- **DF** (máy Windows 10.11.12.6; 2026-12-02): chương trình datafeed lấy nến từ TradingView và SenApi (nội bộ qua ZeroTier, 8 symbol x 14 khung từ 12/11, TradingView dự phòng); ghi Redis `L_CANDLE_{SYMBOL}_{KHUNG}`, tức nguồn nến Core AEN mà DE đọc qua bản sao. DF bỏ qua tin mô tả symbol trả lời `resolve_symbol` (chứa phiên, múi giờ, ngày lễ [U]); muốn dùng giờ giao dịch từ DF thì sửa ở DF, không ở DE.
- **Đường tới Core AEN** (og18 = máy ảo Hyper-V 10.11.12.18; 2026-10-15): Redis 6379 là bản sao của master Core qua mạng ZeroTier `Global_Redis_Overlay`; đường đi qua relay nước ngoài, RTT khoảng 186 ms do NAT đối xứng của nhà mạng; DE đọc bản sao cục bộ nên không nhân RTT. Log Redis 11 ngày (04-15/10): 24 khoảng đứt tổng khoảng 154 phút, dài nhất 96 phút, 18 trên 21 lần nối lại bằng partial resync, 4 lần full resync 25 giây tới 749 giây trong lúc DE đọc dữ liệu cũ. Ghi chú an ninh chưa xử lý [U, kiểm 2026-10-15]: Redis 6379 trên og18 không mật khẩu, nghe trên 10.11.12.18, `slave_read_only:0`, tường lửa tắt; thiết bị cùng LAN đọc và ghi được nến mà DE dùng. Kiểm lại bằng `zerotier-cli peers` trước khi tin trạng thái relay.
- **[2026-12-22]** Đoạn trên mô tả og18. Trên `de8` đường tới Core AEN (ZeroTier hoặc nguồn khác) chưa được xác định [U]; Owner sẽ quyết sau.
- **Nội dung Redis nguồn** (Core AEN, 127.0.0.1:6379 db0; đo 2026-10-29, 2026-11-01 và 2026-12-04): đúng 8 symbol (BTCUSD, GER40, HK50, JP225, US100, US30, US500, XAUUSD); khung M5, M10, M15, M20, M30, M45, H1, M90, H2, H3, H4, H6, D1 và W (tuần); mỗi LIST 1200 nến, chỉ nến đã đóng; HASH nến có `timestamp`, `open`, `high`, `low`, `close`, `volume`, `status`, `hisid`, `tmu` (giờ Core ghi) và từ 2026-11-26 `closingtime`. 04/12: 112 LIST nến (8 x 14), chưa có symbol mới; `L_VFP_*` (volume footprint, DE không đọc) khoảng 58.928 khoá, dừng từ 10/11. Core từng ghi bù hàng loạt khi thị trường mở lại (01/11, 02/11) làm DE tồn đọng; chưa biết các tuần sau.
