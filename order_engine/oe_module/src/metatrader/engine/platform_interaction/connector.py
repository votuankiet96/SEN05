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
import threading
import time
from datetime import datetime, timedelta
from typing import Callable, Dict, Optional, Sequence, Set, Tuple
from zoneinfo import ZoneInfo

from engine.platform_interaction.account_status import Account
from engine.platform_interaction.data_types import BrokerClock, SessionInfo
from engine.platform_interaction.event_transformation import (  # noqa: F401 — các lớp lỗi định nghĩa ở event_transformation (để các file nghiệp vụ bắt được mà không import ngược cổng), cổng nhập lại và là nơi ném ra
    AUTH_LICENSE_REASONS, FATAL_CONFIG_ERRORS, LINK_ERRORS, NOT_FOUND_ERRORS, Events, LoginRejected, RequestRejected, SdkError, SdkUnavailable, SdkWedged, check_strategies_and_timeframes,
    error_of, exception_names, is_pmt5api_error, session_from_wire,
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
_BACKOFF_FIRST_SECONDS = 1.0
_BACKOFF_MAX_SECONDS = 30.0
_HISTORY_DAYS = 8  # cửa sổ lịch sử mặc định — dư cho mọi nhu cầu thường ngày
_HISTORY_MAX_DAYS = 60  # engine offline lâu rồi hỏi lùi xa: mở rộng cửa sổ tới đây (xa hơn nữa thì cắt)
_HISTORY_MAX_AGE_SECONDS = 30.0  # tải lại lịch sử dù không có sự kiện nào (lưới an toàn cho sự kiện bị mất)
_HISTORY_MIN_REFRESH_SECONDS = 1.0  # tra 1 ticket chưa có trong bộ nhớ: tải lại nhiều nhất chừng này giây 1 lần

# Gói là singleton theo tiến trình -> 1 khoá DUY NHẤT cho cả process, dù có tạo nhiều Connection (reconnect). mtapi ghi rõ: lệnh giao dịch không được SDK xếp hàng hay tuần tự hoá giúp.
_SDK_LOCK = threading.Lock()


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
        raise ValueError("host phải là \"host:port\" của server broker (hoặc danh sách nhiều điểm truy cập) — lấy từ servers.dat của MT5, mtapi không tự tra tên server")
    return hosts


def describe(settings: dict) -> str:
    """Mô tả ngắn, KHÔNG chứa bí mật, của thông số `platform:` cho người vận hành (`--print-channels`, tin khởi động): các điểm truy cập của server broker và múi giờ của server."""
    return f"mt5={','.join(_hosts_of(settings.get('host')))} timezone={settings.get('server_timezone', 'UTC')}"


def _default_client_factory() -> Callable:
    try:
        import pmt5api
    except ImportError as exc:
        raise SdkUnavailable(
            "Gói pmt5api chưa được cài (cần bản >= 1.1.2 và .NET 8 runtime; đặt biến môi trường DOTNET_ROOT nếu runtime không cài trong hệ thống): pip install \"pmt5api>=1.1.2\""
        ) from exc
    return pmt5api.Client


class Connection:
    """Một phiên của một tài khoản MT5. `ask` là cơ chế hỏi-đáp duy nhất: các điểm nghiệp vụ (account / market / orders / events) đưa vào một hàm nhận client pmt5api và nói kết quả nghĩa là gì."""

    def __init__(
        self, *, hosts: Sequence[str], login: int, password: str, api_key: str, server_timezone: str = "UTC", call_timeout_seconds: float = 30.0,
        health_interval_seconds: float = 5.0, client_factory: Optional[Callable] = None, sleep=time.sleep, monotonic=time.monotonic, utc_now=time.time,
    ):
        if not hosts:
            raise SdkUnavailable("cần ít nhất 1 host:port của server broker (accounts.<acc>.host)")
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
        delay = _BACKOFF_FIRST_SECONDS
        last_error = None
        for attempt in range(1, _CONNECT_ATTEMPTS + 1):
            host = self._hosts[(attempt - 1) % len(self._hosts)]
            try:
                self._client = self._run("connect", lambda host=host: self._open_client(host))
            except (SdkWedged, SdkUnavailable):
                raise
            except Exception as exc:  # noqa: BLE001
                names = exception_names(exc)
                if names & FATAL_CONFIG_ERRORS:
                    raise SdkUnavailable(str(exc)) from exc
                if not is_pmt5api_error(exc):
                    raise
                reason = getattr(exc, "reason", None)
                if "LoginRejectedError" in names or ("LicenseError" in names and reason in AUTH_LICENSE_REASONS):
                    raise LoginRejected(
                        f"Broker hoặc dịch vụ license từ chối đăng nhập ({type(exc).__name__}{f' ({reason})' if reason else ''}: {exc}) — kiểm login/mật khẩu/host của account và API key."
                    ) from exc
                last_error = f"{type(exc).__name__}: {exc}"
                log_event(_LOGGER, "WARNING", "BROKER_CONNECT_FAILED", "MEDIUM", component="connection", host=host, attempt=attempt, max_attempts=_CONNECT_ATTEMPTS, error=last_error)
                if attempt < _CONNECT_ATTEMPTS:
                    self._sleep(delay)
                    delay = min(delay * 2, _BACKOFF_MAX_SECONDS)
                continue
            self._host = host
            log_event(_LOGGER, "INFO", "BROKER_CONNECTED", "NONE", component="connection", host=host, attempt=attempt)
            return
        raise SdkError(f"connect() thất bại sau {_CONNECT_ATTEMPTS} lần thử: {last_error}")

    def _open_client(self, host: str):
        """Chạy TRÊN luồng SDK. Mọi hạn chót bên trong SDK suy từ call_timeout_seconds để luôn NHỎ HƠN hạn chót của lời gọi (nếu SDK chạy quá hạn đó thì process bị coi là treo và thoát)."""
        factory = self._client_factory or _default_client_factory()
        name, port = _split_host(host)
        budget = self._call_timeout
        client = None
        try:
            client = factory(
                int(self._login), self._password, name, port, api_key=self._api_key, connect_timeout=budget * 0.6, cluster_member_timeout=budget * 0.3,
                token_timeout=budget * 0.25, execution_timeout=budget * 0.6, quote_timeout=2.0, history_timeout=budget * 0.5, auto_reconnect=False,
            )
            client.on_order_update(self._on_update)
            client.connect()
        except Exception:
            self._dispose(client)
            raise
        version = _version_tuple(getattr(client, "core_version", "0"))
        if version < _MIN_CORE_VERSION:
            self._dispose(client)
            raise SdkUnavailable(
                f"Lõi wmt5api {'.'.join(map(str, version))} quá cũ (cần >= {'.'.join(map(str, _MIN_CORE_VERSION))}): bản cũ đảo giá của deal đóng lệnh và không có lệnh chờ bị huỷ/hết hạn trong lịch sử — "
                f"cập nhật: pip install -U \"pmt5api>=1.1.2\""
            )
        return client

    def _on_update(self, _update) -> None:  # chạy trên luồng phát sự kiện của pmt5api: chỉ đặt cờ "có thay đổi, tải lại lịch sử"
        self._dirty.set()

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
            raise SdkError("mất kết nối tới máy chủ giao dịch của broker")

    def close(self) -> None:
        client, self._client = self._client, None
        if client is not None and not self._wedged:
            try:
                self._run("disconnect", lambda: self._dispose(client))
            except Exception:  # noqa: BLE001 — đóng chỉ là best-effort
                pass
        self._history, self._history_loaded_at, self._history_from = None, 0.0, None
        self._dirty.clear()
        self.triggers.clear()
        self.own_cancels.clear()
        if self._worker is not None and not self._wedged:
            self._worker.stop()
            self._worker = None

    # --- hỏi-đáp: 1 chỗ duy nhất thực thi lời gọi SDK -------------------------------------------

    def _run(self, name: str, function):
        with _SDK_LOCK:
            if self._wedged:
                raise SdkWedged("lời gọi SDK trước đó đã vượt hạn chót — process này phải khởi động lại")
            if self._worker is None:
                self._worker = _Worker()
            try:
                return self._worker.run(function, self._call_timeout)
            except _DeadlineExceeded:
                self._wedged = True
                raise SdkWedged(f"lời gọi SDK '{name}' vượt hạn chót {self._call_timeout:g}s") from None

    def ask(self, name: str, function):
        """Chạy `function(client)` trên luồng SDK (tuần tự, có hạn chót) và trả kết quả. Lỗi tầng nối / chưa nối -> SdkError; pmt5api từ chối trước khi gửi (InvalidRequestError, NoQuoteError) -> RequestRejected;
        mọi ngoại lệ khác (ServerError, RequestTimeout... — nơi gọi lệnh phân loại) và lỗi lập trình nổi lên nguyên vẹn. Hết hạn chót -> SdkWedged."""
        client = self._client
        if client is None:
            raise SdkError(f"{name}: chưa nối server broker")
        try:
            return self._run(name, lambda: function(client))
        except (SdkWedged, SdkError):
            raise
        except Exception as exc:  # noqa: BLE001
            names = exception_names(exc)
            if "WmtError" in names and names & LINK_ERRORS:
                raise SdkError(f"{name}: {type(exc).__name__}: {exc}") from exc
            if "WmtError" in names and names & NOT_FOUND_ERRORS:
                code, description = error_of(exc)
                raise RequestRejected(name, code, description) from exc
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
                kind = "để trống" if secret is None or secret == "" else f"kiểu {type(secret).__name__}"
                raise ValueError(f"{name} phải là chuỗi — đặt trong dấu nháy, đang {kind}")  # chỉ nêu kiểu, KHÔNG in giá trị: đây là bí mật
        server_timezone = str(server_timezone).strip()
        if server_timezone != "UTC":
            try:
                ZoneInfo(server_timezone)
            except Exception:  # noqa: BLE001
                raise ValueError(f"server_timezone không phải múi giờ IANA: {server_timezone!r} (vd UTC, Europe/Athens)") from None
        call_timeout, health_interval, deviation, max_quote_age = float(call_timeout_seconds), float(health_interval_seconds), int(deviation_points), float(max_quote_age_seconds)
        if call_timeout < 5 or health_interval <= 0 or deviation < 0 or max_quote_age <= 0:
            raise ValueError("call_timeout_seconds phải >= 5; health_interval_seconds, max_quote_age_seconds phải > 0; deviation_points phải >= 0")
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
            raise SdkError("phiên tới máy chủ giao dịch của broker không còn sống")
        self.account.load()  # số hiệu đăng nhập, tiền tệ, loại tài khoản: hỏi một lần ngay sau khi vào được
        login = self.account.get_login()
        log_event(_LOGGER, "INFO", "BROKER_SESSION", "NONE", component="connection", login=login, server_utc_offset_seconds=session.utc_offset_seconds, can_trade=session.can_trade)
        problems = []
        if login != self._login:
            problems.append(f"phiên đang đăng nhập tài khoản {login}, không phải {self._login}")
        if not session.can_trade:
            reasons = [text for flag, text in (
                (session.is_investor, "đang dùng mật khẩu investor (chỉ đọc)"),
                (session.trading_disabled_by_server, "máy chủ broker tắt giao dịch cho tài khoản này"),
                (not session.is_confirmed, "tài khoản chưa được broker xác nhận"),
            ) if flag]
            problems.append("tài khoản không được phép giao dịch" + (f": {'; '.join(reasons)}" if reasons else ""))
        if problems:
            raise LoginRejected("; ".join(problems))
        self.events.start()

    def keep_alive(self) -> None:
        """Kiểm phiên còn sống nếu đã đến hạn (mỗi vòng lặp chính gọi một lần)."""
        self._link.check_health()

    def close(self) -> None:
        self._link.close()
