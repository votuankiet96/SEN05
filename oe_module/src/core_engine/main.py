"""OE (Order Engine) — điểm vào VÀ điều phối cả luồng chạy.

Hai việc, hai phần của file: (1) ĐIỂM VÀO — `main` kiểm đối số và tên account, nạp oe_config.yaml (việc của `configuration.py`), bật log, Discord và báo gom sự cố rồi giao cho `run`
(riêng `--print-channels` giao cho `print_channels` ngay sau khi nạp YAML, trước cả bật log); (2) ĐIỀU PHỐI — từ `run` trở xuống: mở sổ lệnh, khởi động (đăng nhập, nạp mã, phục hồi), vòng chính,
nối lại khi mất kết nối, các chế độ chạy tay (--check, --close-all, --init-state), báo cáo định kỳ.
Không làm: đọc/kiểm tra cấu hình (`configuration.py`), tự quyết định giao dịch (các chặng trong `engine/`), dựng bản tin Discord.
"""

import logging
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from typing import Optional

from configuration import Config, ConfigurationError, load_config, log_dir_for
from engine import de_signal, event_listener
from engine.order_booking import close_all
from engine.platform_interaction.connector import FATAL_ERRORS, WEDGED_ERRORS, Gateway, describe
from engine.position_management import PositionBook
from engine.record import alerts, discord, journal
from engine.record.log import configure_logging, log_event, safe_error
from engine.redis_connector import RedisConnectorError
from engine.state_redis import RedisStateStore, StateStoreError, ledger_list_name

_LOGGER = logging.getLogger(__name__)
_MODES = (None, "--check", "--close-all", "--init-state", "--print-channels")
_ACCOUNT_NAME = re.compile(r"[A-Za-z0-9_-]+")
SUMMARY_INTERVAL_SECONDS = 3600  # giây giữa hai bản báo cáo tài khoản định kỳ (SESSION_SUMMARY, xem _loop); mỗi báo cáo gọi sàn tới 3 lần, mỗi lần chờ tối đa 15 s
# Nối lại = backoff mũ có jitter theo đặc tả connection-backoff của gRPC (github.com/grpc/grpc/blob/master/doc/connection-backoff.md: nhân 1,6, jitter ±20 %, tối đa 120 s) cùng nguyên tắc AWS Builders' Library
# / Google SRE (chương 22: "Always use randomized exponential backoff"). Khác gRPC ở chỗ lần chờ đầu giữ 5 s như cũ (gRPC dùng 1 s; sau khi broker vừa đóng kết nối thì chậm hơn là an toàn hơn).
# Trước đây: cố định 5 s, không jitter -> 4 OE cTrader cùng rớt thì cùng nối lại mỗi 5 s (đo: đỉnh 10 lần nối/phút/OE, 21 đợt >= 3 OE rớt trong 10 s, bão 11-21).
_RECONNECT_DELAY_SECONDS = 5.0  # lần chờ đầu (và mốc sau một phiên ổn định)
_RECONNECT_MULTIPLIER = 1.6
_RECONNECT_JITTER = 0.2
_RECONNECT_MAX_SECONDS = 120.0
_RECONNECT_HINT_MAX_SECONDS = 3600.0  # server dặn chờ (retry_after_seconds của lỗi: Retry-After, giờ hết bảo trì...) thì nghe theo, nhưng không ngủ quá mức này
_STABLE_SESSION_SECONDS = 60.0  # phiên phải chạy vòng chính ít nhất chừng này giây mới đặt lại backoff (nối được rồi bị cắt ngay vẫn là lỗi: đúng cảnh broker từ chối app-auth rồi đóng socket)
_session_up_since: Optional[float] = None  # mốc (monotonic) phiên hiện tại vào vòng chính; None = chưa tới đó. Đặt trong _run_once, đọc và xoá trong run
EXIT_PLATFORM_WEDGED = 3  # khác 0 để Scheduled Task (restart on failure) dựng process mới — kết nối của nền tảng bị treo thì process này vô phương cứu


def main() -> int:
    # Kiểm đối số TRƯỚC mọi việc có tác dụng phụ (tạo thư mục log/state): gõ nhầm đối số không được để lại gì.
    mode = sys.argv[1] if len(sys.argv) > 1 else None
    if mode not in _MODES:
        print(f"Unrecognized argument: {mode!r} (only --check, --close-all, --init-state or --print-channels are supported)")
        return 1
    account = os.environ.get("OE_ACCOUNT")
    if not account:
        print("Missing required environment variable: OE_ACCOUNT (the name of an account listed under accounts: in oe_config.yaml)")
        return 1
    try:
        config = load_config(path=os.environ.get("OE_CONFIG") or "oe_config.yaml", account=account)  # OE_CONFIG: đường dẫn file cấu hình của nhánh (oe_run.bat đặt); không đặt = oe_config.yaml trong thư mục chạy
    except Exception as exc:  # cú pháp YAML, thiếu mục, giá trị sai, thiếu biến môi trường, không đọc được file...
        return _config_not_loadable(account, mode, exc)
    if mode == "--print-channels":
        return print_channels(config, account)  # offline: trước cả log/Discord/state — không tạo hay đụng gì
    configure_logging(config.log_dir)
    # Mô hình đa-account: nhiều process cùng account_id VÔ TÌNH (Scheduled Task gõ nhầm Arguments)
    # sẽ cùng đặt lệnh lên 1 tài khoản sàn — log rõ ngay dòng đầu để soát log/Discord phát hiện được ngay.
    log_event(_LOGGER, "INFO", "ACCOUNT_STARTUP", "NONE", component="runtime",
              account=account, account_id=config.account_id, config_source=config.config_source, config_version=config.config_version)
    discord_label = f"{account}·{config.account_tag}" if config.account_tag else account
    discord.configure(config.discord.webhook_url, config.discord.thread_id, discord_label)
    alerts.configure(repeat_minutes=config.discord.alert_repeat_minutes, recovery_stable_seconds=config.discord.alert_recovery_stable_seconds)
    return run(config, account, mode)


def _config_not_loadable(account: str, mode: Optional[str], error: Exception) -> int:
    """oe_config.yaml không nạp được. Trước đây lỗi này thoát khỏi main() thành traceback ra stderr: không một dòng nào trong log file, mã
    thoát 1 -> Scheduled Task (restart on failure, mỗi phút) lặp mãi trong im lặng. Giờ: log CRITICAL vào ./logs/<account>/oe.log + in ra
    console, rồi thoát theo `configuration_error_exit_code` — cùng hàm main.run dùng cho CONFIGURATION_ERROR (chạy thật 0, mọi chế độ chạy tay 2).
    Chưa có config nên chưa có webhook Discord — chỉ log + console.
    `--print-channels` là chế độ OFFLINE (dashboard dùng nó để thử cấu hình mới trước khi áp): chỉ in ra màn hình, KHÔNG ghi vào log của tài khoản — 2026-12-01 13:49Z một lần thử giá trị sai trên dashboard đã để
    lại 2 dòng CRITICAL CONFIGURATION_ERROR trong log của 2 OE đang chạy thật."""
    if mode != "--print-channels":
        configure_logging(log_dir_for(account if _ACCOUNT_NAME.fullmatch(account) else "invalid_account"))
        log_event(_LOGGER, "CRITICAL", "CONFIGURATION_ERROR", "CRITICAL", component="runtime", account=account, error=error)
    print(f"Configuration error: {safe_error(error)}")
    return configuration_error_exit_code(mode)


# --------------------------------------------------------------------------------------------------
# Điều phối cả luồng chạy
# --------------------------------------------------------------------------------------------------

def configuration_error_exit_code(mode: Optional[str]) -> int:
    """Mã thoát khi lỗi cấu hình làm OE dừng — `run` (ConfigurationError) và main.py (oe_config.yaml không nạp được) cùng gọi hàm này. Chạy thật (mode None) thoát 0: Scheduled Task của OE
    đặt "restart on failure" (RestartCount=999, mỗi 1 phút), thoát khác 0 thì task khởi động lại MỖI PHÚT và báo lại đúng lỗi đó mỗi phút, trong khi lỗi cấu hình cần
    người sửa. Mọi chế độ chạy tay (--check, --close-all, --init-state, --print-channels) thoát 2: người vận hành cần mã lỗi thật."""
    return 0 if mode is None else 2


def run(config: Config, account: str, mode: Optional[str]) -> int:
    """Chạy account `account` (đã nạp `config`) theo `mode` (None = chạy thật; hoặc --check / --close-all / --init-state) và trả mã thoát. `--print-channels` là `print_channels`,
    chạy trước cả log nên không đi qua đây."""
    state = None

    try:
        state = _open_state(config)
        if mode == "--check":
            problem = _state_problem(state)
            if problem is not None:
                print(f"State store problem: {problem}")
                return 2
            return _run_check(config)
        if mode == "--close-all":
            return _run_close_all(config)
        if mode == "--init-state":
            return _run_init_state(state)

        # Chỉ chế độ chạy thật ghi nhật ký giao dịch (--check không được sửa gì; --close-all không chạy listener nên không có
        # deal đóng để ghi). Mở không được thì OE vẫn chạy, chỉ thiếu nhật ký (journal tự log JOURNAL_UNAVAILABLE).
        journal.configure(config.journal_db_path, account=account,
                          account_id=config.account_id,
                          strategies=config.strategies, risk=config.risk, protection=config.protection)
        failures = 0  # số lần hỏng LIÊN TIẾP; một phiên ổn định (>= _STABLE_SESSION_SECONDS trong vòng chính) đặt lại
        while True:
            try:
                _run_once(config, state)
            except KeyboardInterrupt:
                log_event(_LOGGER, "INFO", "SHUTDOWN", "NONE", component="runtime", reason="ctrl_c")
                discord.notify("SHUTDOWN", "⏹️ **OE shutting down** — Ctrl+C")
                return 0
            except (ConnectionError, OSError, TimeoutError, RedisConnectorError) as exc:
                failures = 1 if _session_was_stable() else failures + 1
                delay = _reconnect_delay(failures, getattr(exc, "retry_after_seconds", None))
                log_event(_LOGGER, "ERROR", "CONNECTION_LOST", "MEDIUM", component="runtime",
                          error=exc, retry_seconds=round(delay, 1), failures=failures)
                journal.connection_lost(exc)
                _alert_connection_problem(exc, delay)
                time.sleep(delay)
    except WEDGED_ERRORS as exc:
        # Nền tảng báo chính nó không còn chạy tiếp an toàn được trong process này (vd MT5: lời gọi SDK vượt hạn chót, luồng gọi có thể kẹt vĩnh viễn): thoát mã khác 0 để Scheduled Task (restart on failure) dựng
        # process mới; không nằm trong vòng reconnect.
        log_event(_LOGGER, "CRITICAL", "PLATFORM_WEDGED", "CRITICAL", component="runtime", error=exc)
        discord.notify("PLATFORM_WEDGED", f"🛑 **The broker connection stopped answering** — OE exits so the task can restart it\n{discord.escape_markdown(exc)}")
        print(f"Platform wedged: {exc}")
        return EXIT_PLATFORM_WEDGED
    except (ConfigurationError,) + FATAL_ERRORS as exc:
        # Sai cấu hình/điều kiện chạy (vd account không HEDGED; nền tảng báo đăng nhập/license bị từ chối hay thiếu gói): thử lại vô ích nên KHÔNG nằm trong vòng
        # reconnect ở trên — dừng hẳn, ghi CRITICAL + báo Discord đúng 1 lần.
        log_event(_LOGGER, "CRITICAL", "CONFIGURATION_ERROR", "CRITICAL", component="runtime", error=exc)
        discord.notify(
            "CONFIGURATION_ERROR",
            f"🛑 **Configuration error** — OE stopped, nothing was traded\n{discord.escape_markdown(exc)}",
        )
        print(f"Configuration error: {exc}")
        return configuration_error_exit_code(mode)
    finally:
        if state is not None:
            state.close()
        journal.close()


def _open_state(config: Config):
    """Sổ lệnh của account trên Redis 6380. Không chạm mạng ở đây — lỗi kết nối Redis chỉ nổi lên bên trong vòng reconnect (_run_once -> _ensure_state_ready), nơi nó được thử lại mỗi 5 s và báo Discord không bão tin."""
    # Mỗi (chiến lược, symbol, khung) của account là 1 LIST trong sổ: tên suy từ danh sách này (symbol theo tên DE, như trong clientOrderId của tín hiệu), không cần SCAN.
    pairs = [(channel.strategy, channel.symbol, channel.timeframe) for channel in config.channels]
    return RedisStateStore.connect(config.state_redis, account_id=config.account_id, pairs=pairs)


def _ensure_state_ready(state) -> None:
    """Sổ lệnh Redis phải dùng được và đúng của account này TRƯỚC khi chạm cTrader: lỗi kết nối -> StateStoreError (vòng reconnect thử lại, báo 1 lần); thẻ META
    thiếu/sai -> ConfigurationError (dừng hẳn, báo 1 lần)."""
    state.check_ready()


def _state_problem(state) -> Optional[str]:
    """`--check`: sổ lệnh Redis kết nối được và thẻ META đúng không (thuần đọc). None = ổn."""
    try:
        _ensure_state_ready(state)
    except (StateStoreError, ConfigurationError) as exc:
        return safe_error(exc)
    return None


def _run_init_state(state) -> int:
    """`--init-state`: chạy tay MỘT LẦN cho mỗi account lúc bắt đầu dùng sổ — tạo thẻ META (schema + account_id). Không đụng cTrader, không
    gửi lệnh. Thẻ META đã có và đúng thì không làm gì."""
    try:
        created = state.check_ready(initialize=True)
    except StateStoreError as exc:
        print(f"State store unavailable: {safe_error(exc)}")
        return 2
    print("META card created" if created else "META card already present and valid — nothing to do")
    return 0


def _session_was_stable() -> bool:
    """Phiên vừa rồi có chạy vòng chính đủ _STABLE_SESSION_SECONDS không? Đọc rồi xoá mốc (mỗi phiên một mốc). Chưa từng vào vòng chính (hỏng lúc nối/đăng nhập) = không ổn định."""
    global _session_up_since
    since, _session_up_since = _session_up_since, None
    return since is not None and time.monotonic() - since >= _STABLE_SESSION_SECONDS


def _reconnect_delay(failures: int, hint: Optional[float] = None) -> float:
    """Giây chờ trước lần nối lại thứ `failures` liên tiếp: 5 s x 1,6^(n-1) tối đa 120 s, rồi jitter ±20 %. `hint` (server dặn chờ, giây) thì chờ ÍT NHẤT chừng đó (tối đa _RECONNECT_HINT_MAX_SECONDS)."""
    base = min(_RECONNECT_DELAY_SECONDS * _RECONNECT_MULTIPLIER ** (max(failures, 1) - 1), _RECONNECT_MAX_SECONDS)
    delay = base * (1.0 + random.uniform(-_RECONNECT_JITTER, _RECONNECT_JITTER))
    if hint is not None and hint > 0:
        delay = max(delay, min(float(hint), _RECONNECT_HINT_MAX_SECONDS))
    return delay


def _alert_connection_problem(exc: BaseException, retry_seconds: float = _RECONNECT_DELAY_SECONDS) -> None:
    """Báo Discord về lần mất kết nối này — GOM theo sự cố (engine/record/alerts.py): tin đầu ngay, nhắc thưa, 1 tin khi hết lỗi. Vòng reconnect thử lại liên tục nên báo từng
    lần = hàng trăm tin/giờ khi hỏng lâu. Lỗi từ sổ lệnh Redis (6380) tách riêng khỏi lỗi cTrader/Redis tín hiệu để người vận hành thấy ngay là cái nào."""
    detail = discord.escape_markdown(safe_error(exc))
    wait = f"Retrying in ~{retry_seconds:.0f}s (backing off, up to {_RECONNECT_MAX_SECONDS:.0f}s)"
    if isinstance(exc, StateStoreError):
        alerts.failure(
            "STATE_STORE", "STATE_STORE_DOWN", "Order ledger (Redis 6380) unavailable — new orders are paused",
            f"{wait}. Fix Redis 6380 or restart OE if this persists.\n{detail}",
            recovered_event="STATE_STORE_RECOVERED", recovered_headline="Order ledger (Redis 6380) is back — trading resumed",
        )
        return
    alerts.failure(
        "CONNECTION", "CONNECTION_LOST", "Connection lost", f"{wait}\n{detail}",
        recovered_event="CONNECTION_RECOVERED", recovered_headline="Connection restored",
    )


def _new_gateway(config: Config) -> Gateway:
    """Dựng cổng của nền tảng từ thông số `platform:` (nền tảng tự kiểm khoá và giá trị). Khoá lạ/thiếu (TypeError) hay giá trị sai (ValueError) là sai cấu hình: dừng hẳn, không thử lại."""
    try:
        return Gateway.open(account_id=config.account_id, strategies=config.strategies, timeframes=config.timeframes, **config.platform)
    except (TypeError, ValueError) as exc:
        raise ConfigurationError(f"platform: {exc}") from exc


def _require_hedged_account(gateway: Gateway, config: Config) -> None:
    """OE chỉ chạy trên account HEDGED. Nhóm nhiều leg = nhiều vị thế CÙNG chiều trên CÙNG symbol, và mỗi
    (symbol, timeframe) là 1 nhóm độc lập; account NETTED chỉ cho 1 vị thế mỗi symbol ("Only one position per
    symbol is allowed" — proto ProtoOAAccountType) nên các leg/timeframe sẽ bị GỘP thành 1 vị thế và SL/TP từng
    leg không còn độc lập. Chặn ngay lúc khởi động (cả --check) thay vì để lệnh thật chạy sai âm thầm."""
    account_type = gateway.account.get_account_type()
    if account_type != "HEDGED":
        raise ConfigurationError(
            f"account {config.account_id} is {account_type}, "
            f"not HEDGED: the legs of one signal (and different timeframes of one symbol) would be merged into a "
            f"single position and could not hit their own SL/TP independently. Use a HEDGED account."
        )


def _open_session(gateway: Gateway, config: Config):
    """Đăng nhập (cổng tự nạp thông tin tài khoản không đổi giữa phiên: tiền gốc, loại tài khoản), chặn account không phải HEDGED (TRƯỚC khi nạp mã: account sai thì không đụng thêm gì), rồi nạp quy cách mã của
    các kênh vào sổ quy cách của cổng (`gateway.converter`). Trả về sổ quy cách đó. `_run_check` và `_run_once` cùng dùng."""
    gateway.sign_in()
    _require_hedged_account(gateway, config)
    converter = gateway.converter
    try:
        converter.load(gateway.market.symbol_specs(config.symbol_names()))
    except ValueError as exc:  # tên mã không có trên broker (broker_symbol sai tên?), hoặc quy cách khiến OE không dùng được mã: sai cấu hình, thử lại vô ích
        raise ConfigurationError(str(exc)) from None
    return converter


def _startup_complete(config: Config, snapshot, gateway: Gateway) -> None:
    symbol_count = len(config.symbol_names())
    position_count = len(snapshot.positions)
    pending_order_count = len(snapshot.orders)
    account_type = gateway.account.get_account_type()
    risk, protection = config.risk, config.protection
    strategies = ",".join(config.strategies)
    risks = [channel.risk_percent for channel in config.channels]
    risk_low, risk_high = min(risks), max(risks)
    risk_text = f"{risk_low:g}%" if risk_low == risk_high else f"{risk_low:g}-{risk_high:g}%"
    leg_text = f"{risk_low / protection.leg_count:.4g}%" if risk_low == risk_high else "per channel"
    ktp = "/".join(f"{value:g}" for value in protection.legs_ktp)
    state_text = f" | State: Redis ({config.state_redis.orders_prefix}*)"
    platform_text = describe(config.platform)  # máy chủ nào (vd cTrader live) phải nhìn thấy ngay trên Discord; mô tả không chứa bí mật
    log_event(_LOGGER, "INFO", "STARTUP_COMPLETE", "NONE", component="runtime",
              symbol_count=symbol_count, position_count=position_count, pending_order_count=pending_order_count,
              account_type=account_type, platform=platform_text, strategy=strategies, channels=len(config.channels), legs=protection.leg_count,
              total_risk_percent=risk.total_percent, risk_percent_min=risk_low, risk_percent_max=risk_high, ksl=protection.ksl, ktp=ktp,
              max_groups=risk.max_concurrent_trades)
    journal.run_started(account_type=account_type, symbol_count=symbol_count, position_count=position_count,
                        pending_order_count=pending_order_count)
    alerts.up_notice(
        "STARTUP_COMPLETE",
        f"✅ **OE started** ({account_type})\n"
        f"{symbol_count} symbol(s) loaded | {position_count} open position(s) | {pending_order_count} pending order(s)\n"
        f"Strategies: {discord.escape_markdown(strategies)} | {len(config.channels)} channel(s) | Risk: total {risk.total_percent:g}% = {risk_text} per channel group "
        f"({protection.leg_count} leg(s) of {leg_text}) | kSL {protection.ksl:g} x ATR, kTP {discord.escape_markdown(ktp)} x ATR{state_text} | {discord.escape_markdown(platform_text)}",
    )


def print_channels(config: Config, account: str) -> int:
    """`--print-channels`: in từng kênh của account — chiến lược, symbol, khung, NGUỒN tín hiệu, rủi ro, tên kênh Pub/Sub và LIST sổ lệnh — rồi thoát.
    Thuần offline: không nối cTrader, không nối Redis, không tạo log/state/journal. Dùng để soát tên trước khi chạy thật (gõ nhầm nguồn = kênh không bao giờ có tín hiệu)."""
    redis_config, state_config = config.redis, config.state_redis
    ledger_where = f"redis {state_config.host}:{state_config.port}/db{state_config.db}"
    source_note = f" config=redis@v{config.config_version}" if config.config_source == "redis" else ""
    print(f"account={account} account_id={config.account_id} {describe(config.platform)} "
          f"signals={redis_config.host}:{redis_config.port}/db{redis_config.db} ledger={ledger_where}{source_note}")
    for channel in config.channels:
        spec = config.strategy_specs[channel.strategy]
        ledger = ledger_list_name(state_config.orders_pattern, channel.strategy, channel.symbol, channel.timeframe)
        pubsub = de_signal.channel_name(config, spec, channel.symbol, channel.timeframe, channel.source)
        print(f"{channel.strategy:<10} {channel.symbol:<7} {channel.timeframe:<4} source={channel.source:<8} risk={channel.risk_percent:g}%  "
              f"channel={pubsub}  ledger={ledger}")
    print(f"channels={len(config.channels)} sources={','.join(dict.fromkeys(c.source for c in config.channels))}")
    return 0


def _run_check(config: Config) -> int:
    """`--check`: chạy đúng chuỗi khởi động thật (kết nối, đăng nhập, nạp symbol, đọc vị thế/lệnh của sàn) rồi THOÁT NGAY — không vào vòng lặp, không nghe tín hiệu,
    không gửi lệnh. Trước đó `run` đã mở và kiểm sổ lệnh (chỉ ĐỌC thẻ META). Có gửi 1 tin
    "OE started" lên Discord (qua `_startup_complete`).
    Dùng để xác nhận credential/cấu hình còn sống trước khi để chạy 24/7 không ai trông."""
    gateway = _new_gateway(config)
    gateway.connect()
    try:
        _open_session(gateway, config)
        snapshot = gateway.account.snapshot()
        _startup_complete(config, snapshot, gateway)
        return 0
    finally:
        gateway.close()


def _run_close_all(config: Config) -> int:
    """`--close-all`: tình huống khẩn cấp — đóng NGAY mọi vị thế + huỷ mọi lệnh chờ của các chiến lược account chạy, rồi thoát. KHÔNG phải luồng tự động — chỉ chạy khi người vận hành chủ động gọi qua CLI."""
    gateway = _new_gateway(config)
    gateway.connect()
    try:
        gateway.sign_in()
        close_all(gateway.account.snapshot(), gateway=gateway)
        return 0
    finally:
        gateway.close()


def _run_once(config: Config, state) -> None:
    """1 lượt chạy đầy đủ: khởi động lại từ đầu rồi chạy vòng lặp chính tới khi có lỗi kết nối.
    Bất kỳ lỗi kết nối nào (cTrader hoặc Redis) đều làm hàm này thoát ra — run() phía trên sẽ
    gọi lại từ đầu, đúng nguyên tắc "reconnect thì làm lại toàn bộ chuỗi xác thực + reconcile"
    (không có tài liệu nào xác nhận resume session được — xem report gốc)."""
    global _session_up_since
    _session_up_since = None
    _ensure_state_ready(state)  # sổ lệnh Redis hỏng/sai thì không chạm cTrader — vòng reconnect thử lại, đặt lệnh không bao giờ chạy trên sổ không dùng được
    gateway = _new_gateway(config)
    gateway.connect()
    try:
        converter = _open_session(gateway, config)

        snapshot = gateway.account.snapshot()
        book = PositionBook()
        book.seed_from_reconcile(snapshot)
        event_listener.resolve_pending(snapshot, state=state, gateway=gateway)

        # Redis TRƯỚC khi báo "OE started": Redis chết lúc khởi động mà đã báo started thì sai sự thật, và mỗi vòng reconnect lại lặp tin đó.
        signals = de_signal.connect_signals(config)
        feed = de_signal.subscribe(signals, config)  # 1 kênh Pub/Sub cho mỗi kênh (chiến lược, symbol, timeframe) đã đăng ký — mọi chiến lược chung 1 pubsub
        try:
            _startup_complete(config, snapshot, gateway)
            _session_up_since = time.monotonic()  # từ đây phiên được tính là "đang chạy" cho backoff (_session_was_stable)
            _loop(gateway, converter, book, state, feed, config)
        finally:
            feed.close()
            signals.close()
    finally:
        gateway.close()


def _signed_money(value: float) -> str:
    return f"{'+' if value >= 0 else '-'}${abs(value):.2f}"


def _build_account_snapshot(gateway, converter, config: Config, state, since_iso: str) -> str:
    """Account snapshot — số dư, vị thế đang mở của OE (kèm floating P&L do SERVER tính), hoạt
    động trong kỳ (kèm lãi/lỗ thật đã đóng). Thay bản cũ chỉ đếm status ("nothing new" vô nghĩa).
    KHÔNG có MDD (đã bàn, quyết định bỏ). Chỉ ĐỌC — không đụng sổ lệnh / PositionBook của engine; con số được ghi thêm 1 dòng vào
    bảng snapshots của nhật ký giao dịch (đường vốn theo thời gian)."""
    balance = gateway.account.balance()
    snapshot = gateway.account.snapshot()
    unrealized = gateway.account.unrealized_pnl()

    # Chỉ tính vị thế/lệnh chờ của OE (nền tảng đã nhận ra định danh: `strategy` khác None) — account có thể có lệnh tay/chiến lược khác,
    # cùng nguyên tắc lọc như event_listener._belongs_to_us và PositionBook.seed_from_reconcile.
    positions = [p for p in snapshot.positions if p.strategy is not None]
    pending = [o for o in snapshot.orders if o.strategy is not None]
    total_floating = sum(unrealized.get(p.position_id, 0.0) for p in positions)
    # Nhóm = kênh (chiến lược, symbol, timeframe) có ít nhất 1 vị thế/lệnh chờ — cùng cách đếm với PositionBook.group_count().
    groups = {(h.symbol, h.strategy, h.timeframe) for h in (*positions, *pending)}
    journal.account_snapshot(balance=balance, floating_pnl=total_floating, positions=len(positions),
                             pending_orders=len(pending), groups=len(groups))

    lines = [
        "📊 **Account snapshot**",
        f"Balance: ${balance:.2f} | Floating: {_signed_money(total_floating)}",
        f"Open: {len(positions)} position(s), {len(pending)} pending order(s)" +
        (f" in {len(groups)} group(s)" if groups else ""),
    ]
    for p in positions:
        info = converter.find(p.symbol)
        name = config.display_name(info.name) if info is not None else str(p.symbol)
        if len(config.strategies) > 1:
            name = f"{p.strategy} {name}"  # account chạy nhiều chiến lược: ghi rõ chiến lược của vị thế (account 1 chiến lược giữ nguyên dạng cũ)
        # Số lot do quy cách mã đổi từ khối lượng của nền tảng (SymbolSpec.lots); mã OE không nạp thì không đổi được -> hiện số gốc.
        size = discord.size_label(info.lots(p.volume)) if info is not None else f"{p.volume} (volume)"
        floating = unrealized.get(p.position_id)
        floating_text = _signed_money(floating) if floating is not None else "n/a"
        # Cùng thứ tự với tin khớp lệnh (event_listener._handle_filled): symbol, chiều, rồi timeframe + leg.
        title = " ".join(part for part in (
            discord.escape_markdown(name), discord.side_label(p.trade_side),
            p.timeframe, f"L{p.leg}" if p.leg else None,
        ) if part)
        lines.append(f"  • {title} {size} (floating {floating_text})")

    counts = state.count_by_status_since(since_iso)
    period_net = state.sum_net_profit_since(since_iso)
    activity = ", ".join(f"{k.lower()} {v}" for k, v in sorted(counts.items())) or "no activity"
    lines.append("──────")
    lines.append(f"This period: {activity} | closed net: {_signed_money(period_net)}")
    return "\n".join(lines)


def _send_account_snapshot(gateway, converter, config: Config, state, since_iso: str) -> bool:
    """True nếu đã gửi. Báo cáo KHÔNG được phép làm sập/reconnect engine giao dịch: nó gọi mạng
    (balance/reconcile/unrealized P&L, mỗi cái chờ tối đa 15s) và TimeoutError là lớp con của OSError
    — để lan ra, run() coi là CONNECTION_LOST và khởi động lại toàn bộ. Nuốt MỌI lỗi ở đây; nếu kết
    nối thật sự đã chết, event_listener.poll_once ngay sau đó vẫn tự raise như bình thường."""
    try:
        text = _build_account_snapshot(gateway, converter, config, state, since_iso)
    except Exception as exc:
        log_event(_LOGGER, "WARNING", "SESSION_SUMMARY_FAILED", "LOW", component="runtime", error=exc)
        discord.notify(
            "SESSION_SUMMARY_FAILED",
            f"⚠️ **Account snapshot unavailable** — will retry next cycle\n"
            f"{discord.escape_markdown(safe_error(exc))}",
        )
        return False
    log_event(_LOGGER, "INFO", "SESSION_SUMMARY", "NONE", component="runtime", summary=text.replace("\n", " | "))
    discord.notify("SESSION_SUMMARY", text)
    return True


def _loop(gateway, converter, book, state, feed, config: Config) -> None:
    last_summary_at = time.monotonic()
    last_summary_iso = datetime.now(timezone.utc).isoformat()
    # Sổ lệnh Redis: hỏi "còn sống không" định kỳ cả khi vắng việc — 6380 chết lúc im ắng thì báo ngay (vòng reconnect làm phần còn lại), không đợi tín hiệu kế tiếp.
    ledger_ping_seconds = config.state_redis.ping_interval_seconds
    last_ledger_ping_at = time.monotonic()
    while True:
        gateway.keep_alive()
        alerts.tick()  # sự cố (mất kết nối / sổ lệnh Redis) đã ổn định đủ lâu -> báo "hết lỗi" đúng 1 lần
        if time.monotonic() - last_ledger_ping_at >= ledger_ping_seconds:
            last_ledger_ping_at = time.monotonic()
            state.ping()  # lỗi nổi lên thành StateStoreError (con của RedisConnectorError) -> thoát _loop -> run() báo + thử lại

        if time.monotonic() - last_summary_at >= SUMMARY_INTERVAL_SECONDS:
            # Luôn dời mốc TRƯỚC khi thử — lỗi lặp lại cũng chỉ thử lại sau 1 chu kỳ, không thử lại
            # mỗi vòng lặp (sẽ chặn vòng lặp liên tục vì mỗi lần có thể chờ tới 15s/request).
            last_summary_at = time.monotonic()
            now_iso = datetime.now(timezone.utc).isoformat()
            if _send_account_snapshot(gateway, converter, config, state, last_summary_iso):
                last_summary_iso = now_iso  # lỗi thì giữ mốc cũ để lần thành công sau phủ trọn kỳ bị lỡ

        # Lỗi kết nối phải nổi lên trên để _run_once thoát ra và làm lại toàn bộ; mọi lỗi khác chỉ
        # log rồi chạy tiếp — 1 message dị dạng không được phép làm sập tiến trình 24/7. Đúng mẫu
        # DE tự dùng cho họ (live_worker.process(): except RedisError: raise / except Exception: log).
        for step, run in (
            ("listener", lambda: event_listener.poll_once(
                gateway=gateway, converter=converter, book=book,
                state=state, config=config,
            )),
            ("adapter", lambda: de_signal.poll_once(
                feed, config=config, gateway=gateway,
                converter=converter, book=book, state=state,
            )),
        ):
            try:
                run()
            except (ConnectionError, OSError, TimeoutError, RedisConnectorError):
                raise
            except Exception as exc:
                log_event(_LOGGER, "ERROR", "UNEXPECTED_ERROR", "HIGH", component="runtime", step=step, error=exc)
                discord.notify(
                    "UNEXPECTED_ERROR",
                    f"🔴 **Unexpected error** in step '{discord.escape_markdown(step)}'\n"
                    f"{discord.escape_markdown(safe_error(exc))}",
                )


if __name__ == "__main__":
    raise SystemExit(main())
