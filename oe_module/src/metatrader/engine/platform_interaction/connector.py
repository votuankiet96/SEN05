"""Cổng ra vào của OE tới broker MetaTrader 5 qua mtapi.one (gói Python `pmt5api`, lõi .NET wmt5api — KHÔNG cần terminal MT5).

Việc duy nhất: nối và giữ phiên làm việc — nối thẳng tới máy chủ giao dịch của broker (host:port) kèm 1 lượt xin license ở dịch vụ mtapi.one, thử lại có lùi dần, xoay vòng nhiều host, kiểm điều kiện giao dịch,
nhịp kiểm "còn sống" — và lo MỌI cơ chế gọi SDK: mỗi lời gọi chạy tuần tự dưới 1 khoá toàn tiến trình trên 1 luồng daemon riêng với hạn chót, lỗi tầng nối đổi thành MỘT kiểu lỗi (`SdkError`), từ chối
trước khi gửi đổi thành `RequestRejected`. Giữ bộ nhớ tạm của lịch sử (tải lại khi có sự kiện đẩy / quá 30 giây) và hai bộ nhớ nhỏ mà hộp thư thông báo cần (`triggers`, `own_cancels`). Rồi trao cho phần còn lại của OE
đối tượng `Gateway` (một tài khoản, bốn điểm nghiệp vụ: account / market / orders / events).
Khác bản cTrader: KHÔNG có socket/giao thức tự viết, token OAuth hay heartbeat — pmt5api lo phần dây; ở đây chỉ có lời gọi hàm có hạn chót. Tự nối lại của SDK bị TẮT: khi mất phiên, `keep_alive` ném SdkError để
main.run dựng lại toàn bộ chuỗi khởi động + đối soát (sự kiện bị lỡ lúc offline KHÔNG được phát bù — đã đo).
Giao ước với lõi (lõi không biết ruột của MT5): `Gateway.open(account_id, strategies, timeframes, **khoá của mục "platform:")` dựng cổng và tự kiểm khoá/giá trị (ValueError); `FATAL_ERRORS` = lỗi thử lại vô ích (đăng nhập/license
bị từ chối, thiếu gói pmt5api) -> lõi dừng hẳn; `WEDGED_ERRORS` = SDK treo -> lõi thoát process để Scheduled Task dựng lại; `describe(settings)` = mô tả KHÔNG chứa bí mật cho `--print-channels` và tin khởi động.
Không làm: biết lệnh, mã giao dịch hay tín hiệu là gì — mọi việc nghiệp vụ nằm ở account_status.py / transaction_spec.py / order_preparation.py / event_transformation.py; quyết định giao dịch nằm ở các file logic ngoài nhóm.

Nhóm platform_interaction/ gồm sáu file, mỗi file một việc; mọi giao tiếp của OE với MT5 đi qua đây:
  connector.py         (file này) cổng ra vào + đối tượng `Gateway`
  data_types.py            kiểu dữ liệu thuần (không giữ đối tượng pmt5api nào), thang đo và đồng hồ broker
  event_transformation.py  nơi duy nhất dịch dữ liệu pmt5api -> dữ liệu thuần (vị thế/lệnh/deal, quy cách mã, giá, lỗi), và hộp thư `Events` suy tin vòng đời lệnh từ lịch sử
  account_status.py        số dư, lãi/lỗ đang treo, vị thế + lệnh chờ đang có, lịch sử lệnh/deal, loại tài khoản (hedging/netting)
  transaction_spec.py      hỏi quy cách mã, giá, lỗ/lot (`Market`); sổ quy cách và luật theo quy cách: làm tròn giá, khối lượng hợp lệ, mã dùng được không (`SymbolConverter`)
  order_preparation.py     soạn, gửi, huỷ, đóng lệnh; chỉ nói kết quả nào thuộc về lệnh nào
Các file logic (đặt lệnh, quản lý lệnh, chia rủi ro, tính lot...) nằm NGOÀI thư mục này; nhóm này không import file logic nào của OE (chỉ engine/record/log.py để ghi log) — có test canh.
"""

import logging
import queue
import random
import threading
import time
from datetime import datetime, timedelta
from typing import Callable, Dict, Optional, Sequence, Set, Tuple
from zoneinfo import ZoneInfo

from engine.platform_interaction.account_status import Account
from engine.platform_interaction.data_types import BrokerClock, SessionInfo
from engine.platform_interaction.event_transformation import (  # noqa: F401 — các lớp lỗi định nghĩa ở event_transformation (để các file nghiệp vụ bắt được mà không import ngược cổng), cổng nhập lại và là nơi ném ra
    AUTH_LICENSE_REASONS, FATAL_CONFIG_ERRORS, LINK_ERRORS, NOT_FOUND_ERRORS, Events, LoginRejected, RequestRejected, SdkError, SdkUnavailable, SdkWedged, check_strategies_and_timeframes,
    error_of, exception_names, is_credential_rejection, is_pmt5api_error, session_from_wire,
)
from engine.platform_interaction.order_preparation import Orders
from engine.platform_interaction.transaction_spec import Market, SymbolConverter
from engine.record.log import log_event

_LOGGER = logging.getLogger(__name__)

FATAL_ERRORS = (LoginRejected, SdkUnavailable)  # broker/license từ chối đăng nhập, thiếu gói pmt5api/.NET: thử lại vô ích (lõi bắt cùng ConfigurationError: dừng hẳn, không vào vòng nối lại)
WEDGED_ERRORS = (SdkWedged,)  # lời gọi SDK vượt hạn chót, luồng gọi có thể kẹt vĩnh viễn: lõi thoát process với mã khác 0 để Scheduled Task dựng process mới

# Lõi wmt5api tối thiểu: 3.1.1 (2026-10-13) sửa Deal.Price/OpenPrice bị đảo ở deal đóng (deal vào có Price = 0) và thêm lệnh chờ bị huỷ/hết hạn/từ chối vào DownloadOrderHistory;
# đã đo lại trên 3.1.2 (research_notes/.../evidence/rerun_2026-10-15_v112_*.log).
_MIN_CORE_VERSION = (3, 1, 1)
_CONNECT_ATTEMPTS = 6
_CONNECT_CALL_TIMEOUT_SECONDS = 60.0  # measured SDK connect() failure: 32.1 s even with ConnectRetries=0
_BACKOFF_FIRST_SECONDS = 1.0
_BACKOFF_MAX_SECONDS = 30.0
_FAILED_CYCLE_COOLDOWN_FIRST_SECONDS = 60.0
_FAILED_CYCLE_COOLDOWN_MAX_SECONDS = 3600.0
_JITTER_FRACTION = 0.2  # ±20 % lên mọi lần chờ (gRPC connection-backoff, AWS "exponential backoff and jitter"): nhiều OE cùng rớt thì không nối lại cùng giây
_CREDENTIAL_REJECTION_HOSTS = 2  # login bị từ chối kiểu "không có login programs" từ chừng này host KHÁC NHAU trong một vòng -> dừng hẳn (LoginRejected), không thử các host còn lại
_HISTORY_DAYS = 8  # cửa sổ lịch sử mặc định — dư cho mọi nhu cầu thường ngày
_HISTORY_MAX_DAYS = 60  # engine offline lâu rồi hỏi lùi xa: mở rộng cửa sổ tới đây (xa hơn nữa thì cắt)
_HISTORY_MAX_AGE_SECONDS = 30.0  # tải lại lịch sử dù không có sự kiện nào (lưới an toàn cho sự kiện bị mất)
_HISTORY_MIN_REFRESH_SECONDS = 1.0  # tra 1 ticket chưa có trong bộ nhớ: tải lại nhiều nhất chừng này giây 1 lần

# Gói là singleton theo tiến trình -> 1 khoá DUY NHẤT cho cả process, dù có tạo nhiều Connection (reconnect). mtapi ghi rõ: lệnh giao dịch không được SDK xếp hàng hay tuần tự hoá giúp.
_SDK_LOCK = threading.Lock()
# A timed-out call may still be executing on its daemon thread. Never create a
# second SDK session in this process after that happens, even from a new Gateway.
_SDK_WEDGED = threading.Event()
_HOST_CURSOR_LOCK = threading.Lock()
_HOST_CURSORS: Dict[Tuple[int, Tuple[str, ...]], int] = {}
_FAILED_CONNECT_CYCLES: Dict[Tuple[int, Tuple[str, ...]], Tuple[int, float]] = {}


def _default_jitter(seconds: float) -> float:
    return seconds * (1.0 + random.uniform(-_JITTER_FRACTION, _JITTER_FRACTION))


class _DeadlineExceeded(Exception):
    pass


class _Worker:
    """1 luồng daemon DUY NHẤT chạy mọi lời gọi SDK, để người gọi chờ có hạn chót. Daemon: luồng kẹt trong SDK sẽ không chặn process thoát."""

    def __init__(self):
        self._jobs = queue.Queue()
        threading.Thread(target=self._run, name="mt5-sdk", daemon=True).start()

    def _run(self):
        while True:
            job = self._jobs.get()
            if job is None:
                return
            function, done, box = job
            try:
                box.append((True, function()))
            except BaseException as exc:  # noqa: BLE001 — mọi ngoại lệ của SDK phải về lại luồng gọi
                box.append((False, exc))
            done.set()

    def run(self, function, timeout: float):
        done = threading.Event()
        box: list = []
        self._jobs.put((function, done, box))
        if not done.wait(timeout):
            raise _DeadlineExceeded()
        ok, payload = box[0]
        if not ok:
            raise payload
        return payload

    def stop(self):
        self._jobs.put(None)


def _version_tuple(text: str) -> Tuple[int, ...]:
    parts = []
    for piece in str(text).split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def _split_host(host: str) -> Tuple[str, int]:
    name, separator, port = str(host).strip().rpartition(":")
    if separator and port.isdigit():
        return name.strip("[]"), int(port)
    return str(host).strip(), 443


def _hosts_of(host) -> Tuple[str, ...]:
    """`host` của thông số `platform:` (một "host:port" hoặc danh sách nhiều điểm truy cập của cùng server) -> tuple không rỗng. ValueError nếu không có điểm nào."""
    hosts = tuple(str(item).strip() for item in (host if isinstance(host, (list, tuple)) else [host]) if item is not None and str(item).strip())
    if not hosts:
        raise ValueError("host must be a broker host:port (or a list of access servers) from MT5 servers.dat")
    return hosts


def describe(settings: dict) -> str:
    """Mô tả ngắn, KHÔNG chứa bí mật, của thông số `platform:` cho người vận hành (`--print-channels`, tin khởi động): các điểm truy cập của server broker và múi giờ của server."""
    return f"mt5={','.join(_hosts_of(settings.get('host')))} timezone={settings.get('server_timezone', 'UTC')}"


def _default_client_factory() -> Callable:
    try:
        import pmt5api
    except ImportError as exc:
        raise SdkUnavailable(
            "pmt5api is not installed (requires version >= 1.1.2 and .NET 8; set DOTNET_ROOT if needed): pip install \"pmt5api>=1.1.2\""
        ) from exc
    return pmt5api.Client


class Connection:
    """Một phiên của một tài khoản MT5. `ask` là cơ chế hỏi-đáp duy nhất: các điểm nghiệp vụ (account / market / orders / events) đưa vào một hàm nhận client pmt5api và nói kết quả nghĩa là gì."""

    def __init__(
        self, *, hosts: Sequence[str], login: int, password: str, api_key: str, server_timezone: str = "UTC", call_timeout_seconds: float = 30.0,
        health_interval_seconds: float = 5.0, client_factory: Optional[Callable] = None, sleep=time.sleep, monotonic=time.monotonic, utc_now=time.time,
        connect_cooldown: bool = True, jitter: Optional[Callable[[float], float]] = None,
    ):
        if not hosts:
            raise SdkUnavailable("at least one broker host:port is required (accounts.<acc>.host)")
        self._hosts = tuple(hosts)
        self._login = login
        self._password = password
        self._api_key = api_key
        self._call_timeout = float(call_timeout_seconds)
        self._health_interval = float(health_interval_seconds)
        self._client_factory = client_factory
        self._sleep = sleep
        self._monotonic = monotonic
        self._utc_now = utc_now
        self._connect_cooldown = connect_cooldown
        self._jitter = jitter or _default_jitter  # test đưa hàm tất định
        self._worker: Optional[_Worker] = None
        self._wedged = False
        self._client = None
        self._last_health = float("-inf")  # chưa kiểm lần nào: lần keep_alive đầu tiên luôn hỏi SDK
        self.clock = BrokerClock(server_timezone)
        # Giá kích hoạt của mọi lệnh chờ mà tiến trình này đã thấy còn sống (ticket -> giá): lệnh đã khớp chỉ còn trong lịch sử dưới dạng Buy/Sell với GIÁ KHỚP, có bộ nhớ này mới tính được trượt giá.
        self.triggers: Dict[int, float] = {}
        # Ticket các lệnh chờ do CHÍNH OE vừa huỷ thành công: hộp thư thông báo không sinh tin "bị huỷ" cho chúng (xem Events).
        self.own_cancels: Set[int] = set()
        self._dirty = threading.Event()  # có sự kiện mới từ server -> phải tải lại lịch sử
        self._history: Optional[Tuple[list, list]] = None
        self._history_loaded_at = 0.0
        self._history_from: Optional[datetime] = None  # đầu cửa sổ của lần tải gần nhất (giờ server, naive)

    # --- vòng đời -------------------------------------------------------------------------------

    def connect(self) -> None:
        """Nối server broker (đăng nhập + 1 lượt xin license), thử lại có lùi dần; mỗi lần thử dùng host kế tiếp trong danh sách (mất 1 điểm truy cập vẫn nối được bằng điểm khác). Đăng nhập hoặc license bị từ chối
        vì lý do thử lại vô ích: LoginRejected, dừng ngay (đăng nhập sai nhiều lần có thể bị broker khoá). Hết số lần thử mà vẫn không nối được: SdkError (main.run sẽ nối lại)."""
        try:
            self._connect_with_retries()
        except BaseException:
            # Core calls gateway.connect() before entering its finally block. A failed
            # startup must release this connection's worker before the next retry.
            self.close()
            raise

    def _connect_with_retries(self) -> None:
        delay = _BACKOFF_FIRST_SECONDS
        last_error = None
        host_key = (self._login, self._hosts)
        if self._connect_cooldown:
            with _HOST_CURSOR_LOCK:
                _, retry_at = _FAILED_CONNECT_CYCLES.get(host_key, (0, 0.0))
            remaining = max(0.0, retry_at - self._monotonic())
            if remaining:
                log_event(_LOGGER, "WARNING", "BROKER_CONNECT_COOLDOWN", "LOW", component="connection", retry_seconds=round(remaining, 1))
                while remaining > 0:
                    self._sleep(remaining)
                    remaining = retry_at - self._monotonic()
        with _HOST_CURSOR_LOCK:
            start = _HOST_CURSORS.get(host_key, 0)
            # The core builds a new Gateway after a failed cycle. Advance the next
            # cycle past this one's six hosts so every configured host is reachable.
            _HOST_CURSORS[host_key] = (start + _CONNECT_ATTEMPTS) % len(self._hosts)
        rejections = []  # host đã trả lời kiểu "login bị từ chối" trong vòng này
        for attempt in range(1, _CONNECT_ATTEMPTS + 1):
            host_index = (start + attempt - 1) % len(self._hosts)
            host = self._hosts[host_index]
            try:
                self._client = self._run("connect", lambda host=host: self._open_client(host), timeout=max(self._call_timeout, _CONNECT_CALL_TIMEOUT_SECONDS))
            except (SdkWedged, SdkUnavailable):
                raise
            except Exception as exc:  # noqa: BLE001
                names = exception_names(exc)
                if names & FATAL_CONFIG_ERRORS:
                    raise SdkUnavailable(self._redact(exc)) from None
                if not is_pmt5api_error(exc):
                    raise
                reason = getattr(exc, "reason", None)
                if "LoginRejectedError" in names or ("LicenseError" in names and reason in AUTH_LICENSE_REASONS):
                    raise LoginRejected(
                        f"Broker or licence service rejected the login ({type(exc).__name__}{f' ({reason})' if reason else ''}: {self._redact(exc)}); check the account login, password, host and API key."
                    ) from None
                last_error = f"{type(exc).__name__}: {self._redact(exc)}"
                log_event(_LOGGER, "WARNING", "BROKER_CONNECT_FAILED", "MEDIUM", component="connection", host=host, attempt=attempt, max_attempts=_CONNECT_ATTEMPTS, error=last_error)
                if is_credential_rejection(exc):
                    # Broker từ chối login (dạng lõi không đặt tên, xem CREDENTIAL_REJECTION_TEXT): thử lại cùng login/mật khẩu không bao giờ khác đi, còn mỗi lần là một lượt đăng nhập
                    # bị từ chối ghi vào log của broker (SRE: "Don't retry permanent errors"). Chờ đủ 2 host KHÁC NHAU cùng trả lời vậy (1 host thì 2 lần) để không dừng oan vì 1 điểm truy cập hỏng.
                    rejections.append(host)
                    if len(rejections) >= _CREDENTIAL_REJECTION_HOSTS and len(set(rejections)) >= min(_CREDENTIAL_REJECTION_HOSTS, len(self._hosts)):
                        raise LoginRejected(
                            f"The broker rejected the login on {len(rejections)} attempts across {len(set(rejections))} access server(s) with '{last_error}' — this is how a wrong login, password or server "
                            f"shows up (measured on FxPro: wrong password gave exactly this on every host, the right one connected). Check the account login, password and host, then restart OE; "
                            f"OE stops here instead of repeating rejected logins."
                        ) from None
                if "LicenseError" in names and reason == "RateLimited":
                    break  # retrying immediately across access servers only adds more licence requests
                if attempt < _CONNECT_ATTEMPTS:
                    self._sleep(self._jitter(delay))
                    delay = min(delay * 2, _BACKOFF_MAX_SECONDS)
                continue
            self._host = host
            with _HOST_CURSOR_LOCK:
                _HOST_CURSORS[host_key] = host_index  # reconnect starts with the last proven host
                _FAILED_CONNECT_CYCLES.pop(host_key, None)
            log_event(_LOGGER, "INFO", "BROKER_CONNECTED", "NONE", component="connection", host=host, attempt=attempt)
            return
        if self._connect_cooldown:
            with _HOST_CURSOR_LOCK:
                failed_cycles = _FAILED_CONNECT_CYCLES.get(host_key, (0, 0.0))[0] + 1
                cooldown = self._jitter(min(_FAILED_CYCLE_COOLDOWN_FIRST_SECONDS * (2 ** min(failed_cycles - 1, 6)), _FAILED_CYCLE_COOLDOWN_MAX_SECONDS))
                _FAILED_CONNECT_CYCLES[host_key] = (failed_cycles, self._monotonic() + cooldown)
            log_event(_LOGGER, "WARNING", "BROKER_CONNECT_COOLDOWN", "LOW", component="connection", failed_cycles=failed_cycles, retry_seconds=cooldown)
        raise SdkError(f"connect() failed after {_CONNECT_ATTEMPTS} attempts: {last_error}")

    def _open_client(self, host: str):
        """Chạy trên luồng SDK. Bắt tay có hạn chót riêng 60 s; các lời gọi khác dùng call_timeout_seconds."""
        factory = self._client_factory or _default_client_factory()
        name, port = _split_host(host)
        budget = self._call_timeout
        client = None
        try:
            client = factory(
                int(self._login), self._password, name, port, api_key=self._api_key, connect_timeout=max(30.0, budget * 0.6), cluster_member_timeout=max(10.0, budget * 0.3),
                token_timeout=max(10.0, budget * 0.25), execution_timeout=budget * 0.6, quote_timeout=2.0, history_timeout=budget * 0.5, auto_reconnect=False,
            )
            # Lõi >= 4.0.0 mặc định ConnectRetries=2. Đặt 0 để OE điều phối các lần thử theo host;
            # lõi vẫn có thể tự bắt tay lại bên trong một lời gọi (đo 32,1 s trên Exness), nên
            # connect() có hạn chót riêng 60 s ở _connect_with_retries thay vì báo wedge giả ở 30 s.
            if hasattr(client.raw, "ConnectRetries"):
                client.raw.ConnectRetries = 0
            client.on_order_update(self._on_update)
            client.on_connect_progress(lambda event, host=host: self._log_connect_progress(host, event))  # từng bước nối + LÝ DO phiên rớt (stage Disconnect/Exception) — trước đây mất hẳn
            client.connect()
        except Exception:
            self._dispose(client)
            raise
        version = _version_tuple(getattr(client, "core_version", "0"))
        if version < _MIN_CORE_VERSION:
            self._dispose(client)
            raise SdkUnavailable(
                f"wmt5api {'.'.join(map(str, version))} is too old (requires >= {'.'.join(map(str, _MIN_CORE_VERSION))}): older cores swap closing-deal prices and omit cancelled or expired pending orders from history; "
                f"update: pip install -U \"pmt5api>=1.1.2\""
            )
        return client

    def _on_update(self, _update) -> None:  # chạy trên luồng phát sự kiện của pmt5api: chỉ đặt cờ "có thay đổi, tải lại lịch sử"
        self._dirty.set()

    def _redact(self, value) -> str:
        detail = str(value)
        for secret in (self._password, self._api_key):
            if secret:
                detail = detail.replace(secret, "[REDACTED]")
        return detail

    def _log_connect_progress(self, host: str, event) -> None:
        """Chạy trên luồng phát sự kiện của pmt5api (không phải luồng SDK): ghi mỗi bước nối của lõi (SendLogin, RequestTradeInfo, Connected...) và mỗi lần lõi báo lỗi/rớt (stage Exception/Disconnect) kèm lý do —
        cả khi phiên ĐANG sống rồi rớt. Lõi 4.x có thể tự bắt tay lại nhiều lần trong 1 lần connect(); nhật ký này là thứ duy nhất cho thấy lõi đã đi tới đâu khi 1 lời gọi bị coi là treo."""
        error = getattr(event, "error", None)
        fields = {"host": host, "stage": str(getattr(event, "stage", "?"))}
        if error is not None:
            fields["error"] = f"{type(error).__name__}: {' '.join(self._redact(error).split())[:300]}"
            stack = getattr(error, "StackTrace", None)  # lỗi .NET thô (vd NullReferenceException trong luồng nhận của lõi): vài khung đầu đủ để gửi nhà cung cấp
            if isinstance(stack, str) and stack.strip():
                fields["stack"] = self._redact(" | ".join(line.strip() for line in stack.splitlines() if line.strip()))[:300]
        log_event(_LOGGER, "WARNING" if error is not None else "INFO", "BROKER_CONNECT_PROGRESS", "MEDIUM" if error is not None else "NONE", component="connection", **fields)

    @staticmethod
    def _dispose(client) -> None:
        if client is not None:
            try:
                client.disconnect()
            except Exception:  # noqa: BLE001 — đóng chỉ là best-effort
                pass

    def session(self) -> SessionInfo:
        return self.ask("session", session_from_wire)

    def check_health(self) -> None:
        """Gọi mỗi vòng lặp chính (thay heartbeat của cTrader): chỉ thật sự hỏi SDK mỗi `health_interval` giây. Mất phiên broker (socket chết hoặc máy chủ im lặng quá hạn của SDK) -> SdkError để main.run nối lại + đối soát."""
        now = self._monotonic()
        if now - self._last_health < self._health_interval:
            return
        self._last_health = now
        if not self.session().connected:
            raise SdkError("lost connection to the broker trade server")

    def close(self) -> None:
        client, self._client = self._client, None
        wedge = None
        if client is not None and not self._wedged and not _SDK_WEDGED.is_set():
            try:
                self._run("disconnect", lambda: self._dispose(client))
            except SdkWedged as exc:
                wedge = exc
            except Exception:  # noqa: BLE001 — đóng chỉ là best-effort
                pass
        self._history, self._history_loaded_at, self._history_from = None, 0.0, None
        self._last_health = float("-inf")
        self._dirty.clear()
        self.triggers.clear()
        self.own_cancels.clear()
        if self._worker is not None and not self._wedged:
            self._worker.stop()
            self._worker = None
        if wedge is not None:
            raise wedge

    # --- hỏi-đáp: 1 chỗ duy nhất thực thi lời gọi SDK -------------------------------------------

    def _run(self, name: str, function, *, timeout: Optional[float] = None):
        deadline = self._call_timeout if timeout is None else timeout
        with _SDK_LOCK:
            if self._wedged or _SDK_WEDGED.is_set():
                self._wedged = True
                raise SdkWedged("a previous SDK call exceeded its deadline; this process must restart")
            if self._worker is None:
                self._worker = _Worker()
            try:
                return self._worker.run(function, deadline)
            except _DeadlineExceeded:
                self._wedged = True
                _SDK_WEDGED.set()
                raise SdkWedged(f"SDK call '{name}' exceeded the {deadline:g}s deadline") from None

    def ask(self, name: str, function):
        """Chạy `function(client)` trên luồng SDK (tuần tự, có hạn chót) và trả kết quả. Lỗi tầng nối / chưa nối -> SdkError; pmt5api từ chối trước khi gửi (InvalidRequestError, NoQuoteError) -> RequestRejected;
        mọi ngoại lệ khác (ServerError, RequestTimeout... — nơi gọi lệnh phân loại) và lỗi lập trình nổi lên nguyên vẹn. Hết hạn chót -> SdkWedged."""
        client = self._client
        if client is None:
            raise SdkError(f"{name}: broker session is not connected")
        try:
            return self._run(name, lambda: function(client))
        except (SdkWedged, SdkError):
            raise
        except Exception as exc:  # noqa: BLE001
            names = exception_names(exc)
            if "WmtError" in names and names & LINK_ERRORS:
                raise SdkError(f"{name}: {type(exc).__name__}: {self._redact(exc)}") from None
            if "WmtError" in names and names & NOT_FOUND_ERRORS:
                code, description = error_of(exc)
                raise RequestRejected(name, code, self._redact(description)) from None
            raise

    # --- dữ liệu thô cần cho hộp thư thông báo (dịch ở event_transformation) ---------------------

    def positions(self) -> list:
        """Vị thế đang mở (đối tượng pmt5api)."""
        return self.ask("positions", lambda client: list(client.positions()))

    def orders(self) -> list:
        """Lệnh CHỜ đang sống (đối tượng pmt5api); client.orders() gồm cả vị thế nên lọc."""
        return self.ask("orders", lambda client: [o for o in client.orders() if o.order_type not in ("Buy", "Sell")])

    def history(self, *, since_utc: Optional[float] = None, want_order: Optional[int] = None) -> Tuple[list, list]:
        """(lệnh, deal) của 8 ngày gần nhất — hoặc lùi xa tới `since_utc` (tối đa 60 ngày) khi cần. Tải lại khi: chưa có; có sự kiện mới từ server; quá 30 giây; cửa sổ đang giữ chưa phủ tới `since_utc`; hoặc
        đang tra 1 lệnh chưa có trong bộ nhớ (nhiều nhất 1 giây 1 lần). Cờ bẩn xoá TRƯỚC khi tải: sự kiện đến giữa lúc tải sẽ đặt lại cờ và lần đọc sau tải lại."""
        def run(client):
            now = self._monotonic()
            age = now - self._history_loaded_at
            server_now = client.server_time or self.clock.to_wall(self._utc_now())
            window_from = server_now - timedelta(days=_HISTORY_DAYS)
            if since_utc is not None:
                window_from = max(server_now - timedelta(days=_HISTORY_MAX_DAYS), min(window_from, self.clock.to_wall(since_utc)))
            stale = (
                self._history is None or self._dirty.is_set() or age > _HISTORY_MAX_AGE_SECONDS
                or (self._history_from is not None and window_from < self._history_from)
            )
            if not stale and want_order is not None and age > _HISTORY_MIN_REFRESH_SECONDS:
                stale = all(int(o.ticket) != want_order for o in self._history[0])
            if stale:
                self._dirty.clear()
                data = client.history(window_from, server_now + timedelta(days=1))
                self._history, self._history_loaded_at, self._history_from = (list(data.orders), list(data.deals)), now, window_from
            return self._history
        return self.ask("history", run)


class Gateway:
    """Cổng của OE tới MỘT tài khoản MT5 — thứ DUY NHẤT phần còn lại của OE cầm. Bọc một Connection (hoặc bản giả trong test) và mở ra bốn điểm nghiệp vụ dùng chung đường truyền đó:
      gateway.account  số dư, lãi/lỗ đang treo, vị thế + lệnh chờ, lịch sử, loại tài khoản   (account_status.py)
      gateway.market   quy cách mã, giá, lỗ/lot                                                (transaction_spec.py)
      gateway.orders   soạn / gửi / huỷ / đóng lệnh                                            (order_preparation.py)
      gateway.events   thông báo vòng đời lệnh (suy từ lịch sử của broker)                     (event_transformation.py)
    Sổ quy cách và các luật làm tròn / khối lượng hợp lệ / mã dùng được không là `SymbolConverter` (transaction_spec.py): đứng riêng, không cầm đường truyền, cổng giữ nó ở `gateway.converter`; nơi khởi động nạp quy cách
    cho nó từ gateway.market."""

    def __init__(self, link, login: int, strategies, *, deviation_points: int = 10, max_quote_age_seconds: float = 300.0):
        self._link = link
        self._login = login
        self.account = Account(link, strategies)
        self.market = Market(link)
        self.orders = Orders(link, deviation_points=deviation_points)
        self.events = Events(link, strategies)
        self.converter = SymbolConverter(max_quote_age_seconds=max_quote_age_seconds)

    @classmethod
    def open(cls, *, account_id: int, strategies, timeframes, host, password: str, api_key: str, server_timezone: str = "UTC", call_timeout_seconds: float = 30,
             health_interval_seconds: float = 5, deviation_points: int = 10, max_quote_age_seconds: float = 300) -> "Gateway":
        """Dựng cổng từ thông số `platform:` của cấu hình (lõi đưa nguyên các khoá, đã thay biến môi trường). `account_id` = số đăng nhập MT5; `host` = "host:port" (hoặc danh sách) của server broker; `timeframes`
        và `strategies` được kiểm vì định danh nằm trong magic (xem check_strategies_and_timeframes). ValueError nếu thông số sai."""
        hosts = _hosts_of(host)
        for name, secret in (("password", password), ("api_key", api_key)):
            if not isinstance(secret, str) or not secret.strip():
                kind = "empty" if secret is None or secret == "" else f"type {type(secret).__name__}"
                raise ValueError(f"{name} must be a non-empty string (currently {kind})")  # chỉ nêu kiểu, KHÔNG in giá trị: đây là bí mật
        server_timezone = str(server_timezone).strip()
        if server_timezone != "UTC":
            try:
                ZoneInfo(server_timezone)
            except Exception:  # noqa: BLE001
                raise ValueError(f"server_timezone is not an IANA time zone: {server_timezone!r} (for example UTC or Europe/Athens)") from None
        call_timeout, health_interval, deviation, max_quote_age = float(call_timeout_seconds), float(health_interval_seconds), int(deviation_points), float(max_quote_age_seconds)
        if call_timeout < 5 or health_interval <= 0 or deviation < 0 or max_quote_age <= 0:
            raise ValueError("call_timeout_seconds must be >= 5; health_interval_seconds and max_quote_age_seconds must be > 0; deviation_points must be >= 0")
        check_strategies_and_timeframes(strategies, timeframes)
        link = Connection(hosts=hosts, login=int(account_id), password=password, api_key=api_key, server_timezone=server_timezone, call_timeout_seconds=call_timeout,
                          health_interval_seconds=health_interval)
        return cls(link, int(account_id), strategies, deviation_points=deviation, max_quote_age_seconds=max_quote_age)

    def connect(self) -> None:
        """Nối broker (đăng nhập + license, thử lại có lùi dần bên trong). Lỗi tạm thời nổi lên thành SdkError để main.run thử lại sau 5 s và báo Discord, có nhắc lại khi kéo dài."""
        self._link.connect()

    def sign_in(self) -> None:
        """Kiểm kết nối này THẬT SỰ giao dịch được trước khi đụng tới lệnh nào, rồi bắt đầu nghe thông báo. Phiên chưa sống: SdkError (thử lại được). Còn lại là lỗi cấu hình cần người sửa
        (đăng nhập nhầm tài khoản, mật khẩu investor chỉ đọc, broker tắt giao dịch, tài khoản chưa xác nhận): LoginRejected, liệt kê TẤT CẢ vấn đề một lượt."""
        session = self._link.session()
        if not session.connected:
            raise SdkError("broker session is no longer live")
        self.account.load()  # số hiệu đăng nhập, tiền tệ, loại tài khoản: hỏi một lần ngay sau khi vào được
        login = self.account.get_login()
        log_event(_LOGGER, "INFO", "BROKER_SESSION", "NONE", component="connection", login=login, server_utc_offset_seconds=session.utc_offset_seconds, can_trade=session.can_trade)
        problems = []
        if login != self._login:
            problems.append(f"session login is {login}, expected {self._login}")
        if not session.can_trade:
            reasons = [text for flag, text in (
                (session.is_investor, "investor password is read-only"),
                (session.trading_disabled_by_server, "broker disabled trading for this account"),
                (not session.is_confirmed, "broker has not confirmed this account"),
            ) if flag]
            problems.append("account cannot trade" + (f": {'; '.join(reasons)}" if reasons else ""))
        if problems:
            raise LoginRejected("; ".join(problems))
        self.events.start()

    def keep_alive(self) -> None:
        """Kiểm phiên còn sống nếu đã đến hạn (mỗi vòng lặp chính gọi một lần)."""
        self._link.check_health()

    def close(self) -> None:
        self._link.close()
