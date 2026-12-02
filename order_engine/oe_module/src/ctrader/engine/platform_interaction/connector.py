"""Cổng ra vào của OE tới cTrader Open API (https://help.ctrader.com/open-api/).

Việc duy nhất: nối mạng và giữ phiên làm việc — TCP+TLS, đóng gói/mở gói message, xác thực ứng dụng + tài khoản, nhịp "còn sống", nối lại, đổi token — và lo MỌI cơ chế hỏi-đáp trên đường truyền:
gửi một yêu cầu (giữ dưới giới hạn tốc độ của cTrader — 50 request/giây cho mọi request, 5/giây cho request lịch sử), chờ ĐÚNG phản hồi của yêu cầu đó (khớp theo clientMsgId), đổi phản hồi lỗi thành MỘT kiểu lỗi
(`RequestRejected`). Rồi trao cho phần còn lại của OE đối tượng `Gateway` (một tài khoản, bốn điểm nghiệp vụ: account / market / orders / events).
Framing xác nhận từ source code SDK Spotware (OpenApiPy/tcpProtocol.py dùng Twisted Int32StringReceiver): 4 byte độ dài (big-endian, uint32) + payload là ProtoMessage đã serialize.
Giá (tick): cổng chỉ GIỮ giá bid/ask thô mới nhất theo symbolId, ghi ngay lúc bóc tin (để giá luôn mới dù code đang bận chờ việc khác) và đếm số tin giá; còn HIỂU giá — đăng ký nhận giá, chờ giá đầu tiên,
đổi thang, quy đổi tiền — là việc của transaction_spec.py (Market). Ranh giới: cổng giữ cơ chế, Market giữ ý nghĩa.
Không làm: biết lệnh, mã giao dịch hay tín hiệu là gì — mọi việc nghiệp vụ nằm ở account_status.py / transaction_spec.py / order_preparation.py / event_transformation.py; quyết định giao dịch nằm ở các file logic ngoài nhóm.

Nhóm platform_interaction/ gồm sáu file, mỗi file một việc; mọi giao tiếp của OE với cTrader đi qua đây:
  connector.py     (file này) cổng ra vào + đối tượng `Gateway`
  data_types.py            kiểu dữ liệu thuần (không giữ đối tượng protobuf nào) và thang đo của nền tảng
  event_transformation.py  nơi duy nhất dịch dạng dây -> dữ liệu thuần (tin gửi tới, vị thế/lệnh/deal, ảnh chụp tài khoản, quy cách mã, lệnh sắp gửi, mã/mô tả lỗi)
  account_status.py        số dư, lãi/lỗ đang treo, vị thế + lệnh chờ đang có, lịch sử lệnh/deal, tiền gốc + loại tài khoản
  transaction_spec.py      hỏi quy cách mã, giá bid, chuỗi + tỷ giá quy đổi tiền (`Market`); sổ quy cách và luật theo quy cách: làm tròn giá, khối lượng hợp lệ, giờ giao dịch (`SymbolConverter`)
  order_preparation.py     soạn, gửi, huỷ, đóng lệnh; chỉ nói phản hồi nào thuộc về lệnh nào (cơ chế chờ ở cổng)
Các file logic (đặt lệnh, quản lý lệnh, chia rủi ro, tính lot...) nằm NGOÀI thư mục này; nhóm này không import file logic nào của OE (chỉ engine/record/log.py để ghi log) — có test canh.
"""

import contextlib
import json
import logging
import os
import socket
import ssl
import struct
import sys
import time
import uuid
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from dataclasses import dataclass
from typing import Optional, Tuple

import certifi

_PROTO_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "proto", "generated")
if _PROTO_DIR not in sys.path:
    sys.path.insert(0, _PROTO_DIR)

import OpenApiCommonMessages_pb2 as common_messages  # noqa: E402
import OpenApiMessages_pb2 as messages  # noqa: E402

from engine.platform_interaction.account_status import Account
from engine.platform_interaction.data_types import SymbolIndex
from engine.platform_interaction.event_transformation import Events, error_of
from engine.platform_interaction.transaction_spec import Market, SymbolConverter
from engine.platform_interaction.order_preparation import Orders
from engine.record.log import log_event

_LOGGER = logging.getLogger(__name__)

CTRADER_HOSTS = {"demo": "demo.ctraderapi.com", "live": "live.ctraderapi.com"}  # máy chủ Open API theo loại tài khoản (ProtoOACtidTraderAccount.isLive): tài khoản live KHÔNG route được qua máy chủ demo (CANT_ROUTE_REQUEST)
WEDGED_ERRORS = ()  # lỗi nền tảng buộc thoát process để dựng lại: cTrader không có kiểu riêng

_LENGTH_PREFIX = struct.Struct(">I")
# Giới hạn CHÍNH THỨC: 50 request/giây cho dữ liệu non-historical, tính THEO CONNECTION (không phải
# theo account) — help.ctrader.com/open-api/.
_MAX_REQUESTS_PER_SECOND = 50
# Request historical có trần riêng: "5 requests per second per connection for any historical data requests". Tài liệu không nói request nào thuộc loại đó — coi hai request OE dùng để tra lịch sử
# (chi tiết lệnh, deal theo vị thế) là thuộc, giãn cách >= 0,25 s giữa hai lần gửi (<= 4/giây, dưới trần 5).
_HISTORICAL_REQUESTS = (messages.ProtoOAOrderDetailsReq, messages.ProtoOADealListByPositionIdReq)
_HISTORICAL_REQUEST_INTERVAL_SECONDS = 0.25
# Access token sống ~30 ngày; refresh sớm trước hạn để không bị hết hạn giữa phiên chạy 24/7.
_TOKEN_REFRESH_MARGIN_SECONDS = 7 * 24 * 3600
# Người đang giữ khoá file token chỉ làm đúng 1 lệnh HTTP (timeout 10s) nên 30s là dư.
_TOKEN_LOCK_TIMEOUT_SECONDS = 30.0
# Server cTrader gửi gì đó (giá hoặc ProtoHeartbeatEvent) ít nhất mỗi ~30 s khi phiên sống: đo trên log 7 OE, khoảng cách giữa hai heartbeat server p50 = 30 s (khi giá đang chảy thì server không cần
# gửi heartbeat nên khoảng trống heartbeat dài hàng giờ là bình thường — vì vậy KHÔNG đo im lặng bằng heartbeat, mà bằng MỌI byte nhận được). 120 s không nhận byte nào = kết nối chết nửa vời. Chưa đo trực
# tiếp khoảng im lặng lớn nhất của byte (log không ghi từng tick): ngưỡng rộng gấp 4 lần chu kỳ 30 s để nối lại oan chỉ tốn 1 lần nối (RFC 1122 4.2.3.6: TCP keepalive mặc định tắt và >= 2 giờ, không thay được).
_INBOUND_SILENCE_LIMIT_SECONDS = 120.0
# Mã lỗi xác thực mà CHỜ KHÔNG làm khác đi (tên trong ProtoErrorCode / ProtoOAErrorCode, engine/proto/OpenApiModelMessages.proto): sai client id/secret, token sai/hết hạn, account không có/khoá/chặn.
# Mã khác (CONNECTIONS_LIMIT_EXCEEDED, REQUEST_FREQUENCY_EXCEEDED, SERVER_IS_UNDER_MAINTENANCE, CH_SERVER_NOT_REACHABLE, BLOCKED_PAYLOAD_TYPE...) là tạm thời: ConnectRefused, chờ theo gợi ý của server.
_PERMANENT_AUTH_CODES = frozenset({
    "CH_CLIENT_AUTH_FAILURE", "CH_OA_CLIENT_NOT_FOUND", "CH_ACCESS_TOKEN_INVALID", "OA_AUTH_TOKEN_EXPIRED", "CH_CTID_TRADER_ACCOUNT_NOT_FOUND",
    "RET_NO_SUCH_LOGIN", "RET_ACCOUNT_DISABLED", "ACCOUNT_NOT_AUTHORIZED", "CHANNEL_IS_BLOCKED",
})
_CLIENT_DISCONNECT_MIN_WAIT_SECONDS = 60.0  # ProtoOAClientDisconnectEvent = server HUỶ kết nối của ứng dụng: không nối lại ngay
_CLIENT_BLOCKED_WAIT_SECONDS = 900.0  # ... và lý do ghi "blocked" (vd "The application access was blocked by cTrader Administrator"): nối lại dồn dập chính là thứ làm ứng dụng/IP bị chặn lâu hơn

if os.name == "nt":
    import msvcrt

    def _try_lock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

    def _unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _try_lock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)

_RESPONSE_CLASSES = [
    messages.ProtoOAApplicationAuthRes,
    messages.ProtoOAAccountAuthRes,
    messages.ProtoOAExecutionEvent,
    messages.ProtoOAOrderErrorEvent,
    messages.ProtoOAErrorRes,
    messages.ProtoOASymbolsListRes,
    messages.ProtoOASymbolByIdRes,
    messages.ProtoOAReconcileRes,
    messages.ProtoOATraderRes,
    messages.ProtoOASymbolChangedEvent,
    messages.ProtoOASymbolsForConversionRes,
    messages.ProtoOASpotEvent,
    messages.ProtoOAGetPositionUnrealizedPnLRes,
    messages.ProtoOAOrderDetailsRes,
    messages.ProtoOADealListByPositionIdRes,
    messages.ProtoOAAccountsTokenInvalidatedEvent,
    messages.ProtoOAAccountDisconnectEvent,
    messages.ProtoOAClientDisconnectEvent,
    common_messages.ProtoErrorRes,
    common_messages.ProtoHeartbeatEvent,
]
_PAYLOAD_TYPE_TO_CLASS = {cls().payloadType: cls for cls in _RESPONSE_CLASSES}
# 3 tin server dùng để CẮT phiên (proto: "session ... is terminated by the server"; lý do gồm "token was
# refreshed"). TCP và heartbeat vẫn chạy bình thường sau đó nên không tự phát hiện được — phải nhận ra
# tin này và nối lại, nếu không process thành "xác sống": nhìn khỏe nhưng không còn nhận event/đặt lệnh.
_SESSION_TERMINATION_EVENTS = (
    messages.ProtoOAAccountsTokenInvalidatedEvent,
    messages.ProtoOAAccountDisconnectEvent,
    messages.ProtoOAClientDisconnectEvent,
)


@dataclass
class IncomingMessage:
    payload_type: int
    message: object  # đã parse đúng class, hoặc None nếu payload_type lạ (chưa biết/chưa cần)
    raw_payload: bytes
    client_msg_id: Optional[str]  # echo lại từ envelope — cách khớp response với request đã gửi


class AuthError(Exception):
    """Server TỪ CHỐI thông tin xác thực (client id/secret, access token, account không tồn tại/bị khoá): chờ không làm nó khác đi. Là FATAL_ERRORS -> lõi dừng hẳn, báo CRITICAL + Discord MỘT lần
    (không vào vòng nối lại: mỗi lần thử là một lượt xác thực bị từ chối — "Don't retry permanent errors", Google SRE ch.22). Ngoại lệ DUY NHẤT được thử lại một lần: token hết hạn lúc auth account
    (Gateway.sign_in đổi token rồi auth lại; còn lỗi nữa mới tới đây)."""


FATAL_ERRORS = (AuthError,)  # lỗi nền tảng buộc dừng hẳn, thử lại vô ích (lõi bắt cùng ConfigurationError)


class TokenRefreshRejected(AuthError):
    """Endpoint đổi token TỪ CHỐI refresh token (HTTP 4xx trừ 408/429, hoặc HTTP 200 kèm errorCode — xem _refresh_and_save). Refresh token dùng 1 lần nên thử lại chỉ gửi lại token đã chết.
    KHÔNG là ConnectionError: main.run bắt ConnectionError trong vòng nối lại, nên lớp này phải đi tới nhánh dừng hẳn."""


class ConnectRefused(ConnectionError):
    """Server TẠM TỪ CHỐI/cắt phiên (quá giới hạn kết nối, bảo trì, quá tần suất, bị cắt) — thử lại được nhưng phải chờ. `retry_after_seconds` = server dặn chờ ít nhất chừng đó
    (retryAfter / maintenanceEndTimestamp / lý do cắt): main.run đọc thuộc tính này (lõi không biết nền tảng) và không nối lại sớm hơn."""

    def __init__(self, message: str, retry_after_seconds: Optional[float] = None):
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class TokenRefreshError(ConnectionError):
    """Đổi token trả lời KHÔNG dùng được (HTML của proxy, body rỗng, thiếu trường) hoặc lỗi tạm (HTTP 5xx/408/429). CỐ Ý là ConnectionError: main.run bắt rồi ghi log + báo Discord + nối lại
    có backoff. (Bị từ chối thật là TokenRefreshRejected.)"""


class RequestRejected(RuntimeError):
    """cTrader trả lỗi (ProtoOAErrorRes) cho đúng yêu cầu vừa gửi. Là RuntimeError để nơi cũ bắt RuntimeError vẫn chạy."""

    def __init__(self, request_name: str, error_code: str, error_description: str):
        super().__init__(f"{request_name} failed: {error_code} {error_description}")
        self.request_name = request_name
        self.error_code = error_code
        self.error_description = error_description


class Conversation:
    """Cơ chế HỎI-ĐÁP trên một đường truyền: gửi một yêu cầu rồi chờ ĐÚNG phản hồi của nó. Dùng `send` và `wait_for` của đường truyền chứa nó — `Connection` kế thừa; bản giả trong test cũng kế thừa
    nên test chạy đúng code thật. Các điểm nghiệp vụ (account / market / orders) chỉ gọi `ask` / `ask_order` và nói phản hồi nào thuộc về mình; cách gửi, chờ, khớp clientMsgId và báo lỗi nằm ở đây."""

    def ask(self, request, reply_class, *, belongs=None):
        """Gửi `request`, trả về phản hồi kiểu `reply_class`. `belongs(phản_hồi) -> bool` lọc thêm khi nhiều phản hồi CÙNG KIỂU có thể bay về (vd chi tiết của lệnh khác). Lỗi mà cTrader trả về CHO ĐÚNG
        yêu cầu này (ProtoOAErrorRes cùng clientMsgId) -> RequestRejected; lỗi của việc khác đang bay về không bị nhận nhầm. Hết giờ chờ -> TimeoutError (từ wait_for)."""
        sent_msg_id = self.send(request)
        response = self.wait_for(
            reply_class, messages.ProtoOAErrorRes,
            predicate=lambda incoming: (isinstance(incoming.message, reply_class) and (belongs is None or belongs(incoming.message))) or incoming.client_msg_id == sent_msg_id,
        )
        if isinstance(response, messages.ProtoOAErrorRes):
            error_code, error_description = error_of(response)
            raise RequestRejected(type(request).__name__, error_code, error_description)
        return response

    def ask_order(self, request, matcher_for, *, settle=None):
        """Gửi một yêu cầu về LỆNH, trả về phản hồi THÔ đầu tiên mà hàm nhận biết nhận — ProtoOAExecutionEvent, ProtoOAOrderErrorEvent hoặc ProtoOAErrorRes. `matcher_for(sent_msg_id)` trả về hàm
        `matches(incoming) -> bool` (cổng đưa clientMsgId vừa dùng cho nơi gọi, vì chỉ có sau khi gửi). Khác `ask`: lỗi là một kết quả bình thường của việc đặt/huỷ/đóng lệnh (nơi gọi đọc bằng
        event_transformation.error_of) chứ không phải ngoại lệ, và cách nhận biết phản hồi (theo mã lệnh, mã vị thế...) là việc của nơi gọi.
        `settle(phản_hồi_đầu)` (tuỳ chọn): phản hồi đầu có thể chưa phải KẾT QUẢ (lệnh đóng được nhận rồi mới khớp hoặc bị từ chối). None = phản hồi đầu là kết quả; còn lại là `(predicate, keep)` của tin kết quả cần
        chờ tiếp — chờ ngay ở đây, cùng cách chờ và cùng hạn 15 s; `keep` như ở `wait_for`."""
        sent_msg_id = self.send(request)
        response = self.wait_for(
            messages.ProtoOAExecutionEvent, messages.ProtoOAOrderErrorEvent, messages.ProtoOAErrorRes,
            predicate=matcher_for(sent_msg_id),
        )
        outcome = settle(response) if settle is not None else None
        if outcome is not None:
            predicate, keep = outcome
            response = self.wait_for(messages.ProtoOAExecutionEvent, predicate=predicate, keep=keep)
        return response


def _retry_hint_seconds(response) -> Optional[float]:
    """Server dặn chờ bao lâu trong một phản hồi lỗi: `retryAfter` (giây, chỉ ProtoOAErrorRes) nếu có; không thì giờ hết bảo trì `maintenanceEndTimestamp` trừ giờ hiện tại
    (ProtoOAErrorRes: Unix GIÂY; ProtoErrorRes: Unix MILI GIÂY — đúng như chú thích trong .proto). None = server không dặn gì."""
    if isinstance(response, messages.ProtoOAErrorRes) and response.HasField("retryAfter") and response.retryAfter > 0:
        return float(response.retryAfter)
    if response.HasField("maintenanceEndTimestamp"):
        end = float(response.maintenanceEndTimestamp)
        remaining = (end / 1000.0 if isinstance(response, common_messages.ProtoErrorRes) else end) - time.time()
        if remaining > 0:
            return remaining
    return None


def _raise_auth_failure(step: str, response) -> None:
    """Phản hồi lỗi lúc xác thực -> đúng loại ngoại lệ: mã vĩnh viễn (_PERMANENT_AUTH_CODES) = AuthError (lõi dừng hẳn); mã khác = ConnectRefused kèm lời dặn chờ của server (nếu có)."""
    code, description = error_of(response)
    if code in _PERMANENT_AUTH_CODES:
        raise AuthError(f"{step} failed: {code} {description}")
    raise ConnectRefused(f"{step} refused: {code} {description}", _retry_hint_seconds(response))


def _json_object(raw: bytes) -> dict:
    """Body JSON của endpoint token; {} nếu không đọc được (HTML của proxy, body rỗng...)."""
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _describe_refresh_failure(http_status: int, body: dict) -> str:
    code = body.get("errorCode") or "no_error_code"
    description = body.get("description") or "no_description"
    return f"Token refresh failed: HTTP {http_status} {code} - {description}"


def _log_refresh_failed(http_status: int, body: dict) -> None:
    log_event(_LOGGER, "ERROR", "TOKEN_REFRESH_FAILED", "HIGH", component="connection",
              http_status=http_status, error_code=body.get("errorCode") or "none",
              description=body.get("description") or "none")


def _ssl_context() -> ssl.SSLContext:
    """Context TLS dùng cho MỌI kết nối ra ngoài của file này (socket tới API server + HTTP đổi token): kho chứng chỉ của hệ
    điều hành CỘNG THÊM bộ CA của certifi. Lý do (thật, 2026-10-01 trên VM OE12): kho Windows ở đó chỉ có 16 CA nên không dựng
    được chuỗi Let's Encrypt (intermediate YR2) của *.ctraderapi.com -> CERTIFICATE_VERIFY_FAILED, vòng thử kết nối lại khi đó lặp vô
    hạn. Cùng cách engine/record/discord.py đã xử lý cho Discord; ở đây giữ cả kho hệ điều hành để máy nào đang chạy được vẫn chạy
    được (OE10/OE11)."""
    context = ssl.create_default_context()
    context.load_verify_locations(cafile=certifi.where())
    return context


class Connection(Conversation):
    def __init__(self, host: str, port: int, heartbeat_seconds: int, token_file: str,
                 oauth_token_url: str, client_id: str, client_secret: str):
        self._host = host
        self._port = port
        self._heartbeat_seconds = heartbeat_seconds
        self._token_file = token_file
        self._oauth_token_url = oauth_token_url
        self._client_id = client_id
        self._client_secret = client_secret
        self._sock: Optional[ssl.SSLSocket] = None
        self._recv_buffer = b""
        self._last_sent_at = 0.0
        self._last_received_at = time.monotonic()  # lần cuối nhận BẤT KỲ byte nào từ server (xem check_alive)
        # Message đọc được trong lúc wait_for() đang chờ thứ khác — KHÔNG được vứt đi (sẽ mất
        # ORDER_FILLED/CANCELLED vĩnh viễn). Giữ lại đây, receive() trả ra trước khi đọc socket,
        # nên vòng lặp chính vẫn xử lý được chúng ở lượt sau.
        self._deferred: list = []
        self._send_times: deque = deque()  # mốc thời gian các request đã gửi trong 1 giây gần nhất
        self._last_historical_sent_at: Optional[float] = None  # lần gửi request lịch sử gần nhất (xem _HISTORICAL_REQUESTS)
        # Giá spot mới nhất theo symbolId — cập nhật ở ĐÚNG 1 chỗ (_extract_one_message), bất kể
        # lúc đó code đang wait_for() loại message nào khác. Lý do bắt buộc: nếu chỉ cập nhật giá
        # trong nhánh "đây đúng là cái tôi đang chờ", một ProtoOASpotEvent tới đúng lúc position_sizing.py/
        # order_booking.py đang bận wait_for() một phản hồi khác sẽ bị coi là "không khớp" và bị bỏ qua —
        # tỷ giá dùng để tính risk sẽ cũ hơn thực tế đúng vào những lúc bận rộn nhất (lúc xử lý lệnh).
        self._latest_spot_raw: dict[int, tuple[Optional[int], Optional[int]]] = {}
        # Account đã auth thành công trên kết nối này — để biết tin "server cắt phiên" có phải của mình không.
        self._ctid_trader_account_id: Optional[int] = None
        # Access token vừa dùng để auth — nếu auth lỗi, refresh_access_token() so với file để biết process
        # khác đã đổi token chưa (refresh token chỉ dùng được 1 lần).
        self._last_auth_access_token: Optional[str] = None

    # --- Kết nối vật lý ---

    def connect(self) -> None:
        raw_sock = socket.create_connection((self._host, self._port), timeout=10)
        context = _ssl_context()
        self._sock = context.wrap_socket(raw_sock, server_hostname=self._host)
        # Timeout ngắn để receive() không chặn vô hạn — vòng lặp chính còn phải kiểm tra heartbeat.
        self._sock.settimeout(1.0)
        self._recv_buffer = b""
        self._last_received_at = time.monotonic()
        log_event(_LOGGER, "INFO", "CONNECTED", "NONE", component="connection", host=self._host, port=self._port)

    def close(self) -> None:
        if self._sock is not None:
            self._sock.close()
            self._sock = None
            log_event(_LOGGER, "INFO", "DISCONNECTED", "NONE", component="connection")

    # --- Gửi/nhận message có framing ---

    def send(self, message, client_msg_id: Optional[str] = None) -> str:
        """Trả về clientMsgId đã dùng — caller giữ lại để khớp đúng phản hồi của CHÍNH request này,
        thay vì nhận nhầm 1 message cùng kiểu của việc khác."""
        if client_msg_id is None:
            client_msg_id = uuid.uuid4().hex
        self._throttle(message)
        envelope = common_messages.ProtoMessage()
        envelope.payloadType = int(message.payloadType)
        envelope.payload = message.SerializeToString()
        envelope.clientMsgId = client_msg_id
        data = envelope.SerializeToString()
        self._sock.sendall(_LENGTH_PREFIX.pack(len(data)) + data)
        self._last_sent_at = time.monotonic()
        log_event(_LOGGER, "INFO", "MESSAGE_SENT", "NONE", component="connection",
                  message_type=type(message).__name__, size_bytes=len(data))
        return client_msg_id

    def _throttle(self, message) -> None:
        """Giữ dưới giới hạn tốc độ của cTrader: 50 request/giây cho mọi request, và request lịch sử cách nhau >= 0,25 s (5/giây là trần). Vượt sẽ nhận REQUEST_FREQUENCY_EXCEEDED —
        tự chặn ở đây rẻ hơn nhiều so với để server từ chối 1 lệnh thật."""
        if isinstance(message, _HISTORICAL_REQUESTS):
            if self._last_historical_sent_at is not None:
                wait = _HISTORICAL_REQUEST_INTERVAL_SECONDS - (time.monotonic() - self._last_historical_sent_at)
                if wait > 0:
                    time.sleep(wait)
            self._last_historical_sent_at = time.monotonic()
        now = time.monotonic()
        while self._send_times and now - self._send_times[0] >= 1.0:
            self._send_times.popleft()
        if len(self._send_times) >= _MAX_REQUESTS_PER_SECOND:
            time.sleep(1.0 - (now - self._send_times[0]))
            self._send_times.popleft()
        self._send_times.append(time.monotonic())

    def receive(self) -> Optional[IncomingMessage]:
        """Trả về 1 message hoàn chỉnh, hoặc None nếu chưa có gì mới (None KHÔNG phải lỗi).

        Thứ tự ưu tiên: message đã hoãn lại từ wait_for() -> message đã nằm sẵn trong buffer ->
        mới đọc socket. Chỉ chờ socket khi buffer thật sự chưa đủ 1 message, nếu không mỗi message
        đều phải tốn trọn 1 giây timeout dù dữ liệu đã nằm sẵn trong bộ nhớ.
        """
        if self._deferred:
            return self._deferred.pop(0)
        buffered = self._extract_one_message()
        if buffered is not None:
            return buffered
        self._pump_socket()
        return self._extract_one_message()

    def _pump_socket(self) -> None:
        try:
            chunk = self._sock.recv(65536)
        except (socket.timeout, ssl.SSLWantReadError):  # SSLWantReadError = "chưa đủ byte của bản ghi TLS": cùng nghĩa với hết 1 s chờ (đo 2026-12-01 14:46:19Z ở MC3), không phải mất kết nối
            return
        if not chunk:
            raise ConnectionError("cTrader closed the connection")
        self._last_received_at = time.monotonic()
        self._recv_buffer += chunk

    def _extract_one_message(self) -> Optional[IncomingMessage]:
        if len(self._recv_buffer) < _LENGTH_PREFIX.size:
            return None
        (length,) = _LENGTH_PREFIX.unpack(self._recv_buffer[:_LENGTH_PREFIX.size])
        total = _LENGTH_PREFIX.size + length
        if len(self._recv_buffer) < total:
            return None
        body = self._recv_buffer[_LENGTH_PREFIX.size:total]
        self._recv_buffer = self._recv_buffer[total:]

        envelope = common_messages.ProtoMessage()
        envelope.ParseFromString(body)
        cls = _PAYLOAD_TYPE_TO_CLASS.get(envelope.payloadType)
        parsed = None
        if cls is not None:
            parsed = cls()
            parsed.ParseFromString(envelope.payload)
            if isinstance(parsed, messages.ProtoOASpotEvent):
                # Ghi ngay tại đây, KHÔNG đợi caller xử lý message — xem lý do ở __init__.
                # bid/ask đều OPTIONAL — tài liệu: "you may not necessarily see ProtoOASpotEvent
                # messages where both are specified" (help.ctrader.com/open-api/symbol-data/), code
                # mẫu Spotware kiểm HasBid/HasAsk. Chỉ cập nhật field CÓ MẶT, giữ nguyên phía còn lại
                # — ghi thẳng (bid, ask) sẽ biến field vắng thành 0 (mặc định proto) và làm tỷ giá
                # dùng tính lot bằng 0 / chia 0.
                prev_bid, prev_ask = self._latest_spot_raw.get(parsed.symbolId, (None, None))
                self._latest_spot_raw[parsed.symbolId] = (
                    parsed.bid if parsed.HasField("bid") else prev_bid,
                    parsed.ask if parsed.HasField("ask") else prev_ask,
                )
        # Không ghi 1 dòng log/tick: subscribe spot cho conversion leg là cách Spotware hướng dẫn (help.ctrader.com/open-api/symbol-rate-conversion/)
        # và luồng tick đẩy theo MỖI cập nhật giá của LP — log từng tick làm RotatingFileHandler (10MB x 5) xoay mất lịch sử giao dịch chỉ sau vài giờ.
        if not isinstance(parsed, messages.ProtoOASpotEvent):
            log_event(_LOGGER, "INFO", "MESSAGE_RECEIVED", "NONE", component="connection",
                      message_type=type(parsed).__name__ if parsed is not None else "unknown",
                      payload_type=envelope.payloadType, size_bytes=len(body))
        if isinstance(parsed, _SESSION_TERMINATION_EVENTS):
            self._raise_if_session_terminated(parsed)
        return IncomingMessage(
            payload_type=envelope.payloadType,
            message=parsed,
            raw_payload=envelope.payload,
            client_msg_id=envelope.clientMsgId if envelope.HasField("clientMsgId") else None,
        )

    def _raise_if_session_terminated(self, event) -> None:
        """Server báo phiên của MÌNH bị cắt thì ném ConnectionError để main.run nối lại + auth lại (đọc
        token mới từ file). Tin về account khác trên cùng kết nối thì bỏ qua. Chưa auth xong (chưa biết
        account của mình) thì coi như của mình — nối lại rẻ hơn là bỏ sót."""
        mine = self._ctid_trader_account_id
        reason = ""
        wait = None  # server HUỶ kết nối của cả ứng dụng: không nối lại ngay (xem _CLIENT_DISCONNECT_MIN_WAIT_SECONDS)
        if isinstance(event, messages.ProtoOAClientDisconnectEvent):
            affects_us = True
            reason = event.reason
            wait = _CLIENT_BLOCKED_WAIT_SECONDS if "block" in reason.lower() else _CLIENT_DISCONNECT_MIN_WAIT_SECONDS
        elif isinstance(event, messages.ProtoOAAccountsTokenInvalidatedEvent):
            affects_us = mine is None or mine in event.ctidTraderAccountIds
            reason = event.reason
        else:  # ProtoOAAccountDisconnectEvent
            affects_us = mine is None or event.ctidTraderAccountId == mine
        if not affects_us:
            return
        name = type(event).__name__
        log_event(_LOGGER, "WARNING", "SESSION_TERMINATED", "MEDIUM", component="connection",
                  message_type=name, reason=reason or "not_given")
        raise ConnectRefused(f"{name}: {reason or 'session terminated by cTrader'}", wait)

    def get_latest_spot(self, symbol_id: int) -> Optional[Tuple[Optional[int], Optional[int]]]:
        """Giá (bid, ask) THÔ (chưa chia 1/100000) mới nhất từng nhận cho symbol này, hoặc None
        nếu chưa từng nhận event nào — luôn mới bất kể lúc nhận nó code đang bận wait_for() việc
        khác. Từng phần tử có thể là None nếu chưa từng nhận field đó (bid/ask đều optional)."""
        return self._latest_spot_raw.get(symbol_id)

    # --- Heartbeat ---

    def maybe_send_heartbeat(self) -> None:
        if time.monotonic() - self._last_sent_at >= self._heartbeat_seconds:
            self.send(common_messages.ProtoHeartbeatEvent())

    def check_alive(self) -> None:
        """Phía NHẬN của nhịp sống: gửi heartbeat đều chỉ chứng minh mình còn ghi được, không chứng minh server còn nghe (kết nối chết nửa vời: Windows có thể chờ hàng chục phút mới báo lỗi). Quá
        _INBOUND_SILENCE_LIMIT_SECONDS không nhận byte nào -> ConnectionError để main.run nối lại có backoff."""
        quiet = time.monotonic() - self._last_received_at
        if quiet > _INBOUND_SILENCE_LIMIT_SECONDS:
            raise ConnectionError(f"cTrader sent nothing for {quiet:.0f}s (limit {_INBOUND_SILENCE_LIMIT_SECONDS:.0f}s; a live session carries prices or a heartbeat at least every ~30s)")

    # --- Xác thực ---
    # Luồng OAuth2 lấy access_token/refresh_token lần đầu (qua trình duyệt, có thể có 2FA) là bước
    # setup thủ công 1 lần, KHÔNG nằm trong file này — connector.py chỉ dùng token đã có sẵn.

    def authenticate(self, ctid_trader_account_id: int) -> None:
        access_token = self._load_tokens()["access_token"]
        self._last_auth_access_token = access_token

        app_auth = messages.ProtoOAApplicationAuthReq()
        app_auth.clientId = self._client_id
        app_auth.clientSecret = self._client_secret
        self.send(app_auth)
        # ProtoOAErrorRes cũng phải được chờ ở đây: ngày 2026-11-21 server trả ProtoOAErrorRes (payload 2142) rồi đóng socket, tin bị hoãn lại không ai đọc nên mã lỗi mất và OE nối lại mỗi 5 s như lỗi mạng.
        response = self.wait_for(messages.ProtoOAApplicationAuthRes, common_messages.ProtoErrorRes, messages.ProtoOAErrorRes)
        if isinstance(response, (common_messages.ProtoErrorRes, messages.ProtoOAErrorRes)):
            _raise_auth_failure("App auth", response)
        log_event(_LOGGER, "INFO", "AUTH_APP_OK", "NONE", component="connection")

        account_auth = messages.ProtoOAAccountAuthReq()
        account_auth.ctidTraderAccountId = ctid_trader_account_id
        account_auth.accessToken = access_token
        self.send(account_auth)
        response = self.wait_for(
            messages.ProtoOAAccountAuthRes, common_messages.ProtoErrorRes, messages.ProtoOAErrorRes
        )
        if isinstance(response, (common_messages.ProtoErrorRes, messages.ProtoOAErrorRes)):
            _raise_auth_failure("Account auth", response)
        self._ctid_trader_account_id = ctid_trader_account_id
        log_event(_LOGGER, "INFO", "AUTH_ACCOUNT_OK", "NONE", component="connection",
                  ctid_trader_account_id=ctid_trader_account_id)

    def refresh_access_token_if_expiring(self) -> bool:
        """Refresh TRƯỚC khi token hết hạn thay vì đợi lỗi giữa phiên. Trả True nếu đã refresh.

        Chỉ chạy khi `expires_at` có trong file token (được ghi từ lần refresh trước); token lấy
        lần đầu bằng tay qua trình duyệt có thể chưa có field này — khi đó bỏ qua, đường phản ứng
        (AuthError -> refresh -> auth lại) vẫn là lưới an toàn.

        Nhiều process dùng chung 1 file token nên phải kiểm tra lại SAU KHI giữ khoá: process khác vừa
        refresh xong thì file đã mới, đổi lần nữa bằng refresh token đã chết sẽ bị server từ chối.
        """
        if not self._is_expiring(self._load_tokens()):
            return False
        with self._token_lock():
            tokens = self._read_tokens_unlocked()
            if not self._is_expiring(tokens):
                return False
            self._refresh_and_save(tokens)
            return True

    def refresh_access_token(self) -> bool:
        """Đổi token ngay — đường phản ứng khi authenticate() vừa báo lỗi. Trả False nếu KHÔNG đổi vì
        process khác đã đổi rồi: token trong file khác token vừa bị từ chối, chỉ cần auth lại."""
        with self._token_lock():
            tokens = self._read_tokens_unlocked()
            rejected = self._last_auth_access_token
            if rejected is not None and tokens.get("access_token") != rejected:
                log_event(_LOGGER, "INFO", "TOKEN_REFRESH_SKIPPED", "NONE", component="connection",
                          reason="already_refreshed_by_another_process")
                return False
            self._refresh_and_save(tokens)
            return True

    @staticmethod
    def _is_expiring(tokens: dict) -> bool:
        expires_at = tokens.get("expires_at")
        return expires_at is not None and time.time() >= float(expires_at) - _TOKEN_REFRESH_MARGIN_SECONDS

    def _refresh_and_save(self, tokens: dict) -> None:
        """Gọi HTTP đổi token rồi ghi file. CHỈ gọi khi đang giữ _token_lock().

        POST đúng ví dụ chính thức (help.ctrader.com/open-api/account-authentication/). Thử trực tiếp
        2026-10-01 với refresh token giả: server trả HTTP 200 kèm {"errorCode":"ACCESS_DENIED",
        "description":"Access denied. Make sure the credentials are valid."} — KHÔNG phải mã lỗi HTTP,
        nên bắt buộc kiểm errorCode trong body (bản cũ đọc thẳng accessToken -> KeyError, process chết
        không báo gì). File token chỉ bị ghi khi có đủ cặp token mới: refresh token dùng 1 lần, ghi
        nhầm là mất, phải xin quyền lại bằng trình duyệt."""
        params = urllib.parse.urlencode({
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": self._client_id,
            "client_secret": self._client_secret,
        })
        request = urllib.request.Request(
            f"{self._oauth_token_url}?{params}", data=b"", method="POST",
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=10, context=_ssl_context()) as response:
                body = _json_object(response.read())
        except urllib.error.HTTPError as exc:
            body = _json_object(exc.read())
            _log_refresh_failed(exc.code, body)
            if 400 <= exc.code < 500 and exc.code not in (408, 429):
                raise TokenRefreshRejected(_describe_refresh_failure(exc.code, body)) from None  # server từ chối refresh token: dừng hẳn, không gửi lại token chết mỗi lần nối lại
            raise  # 5xx/408/429: tạm thời, để main.run thử lại như mọi lỗi mạng khác
        if body.get("errorCode"):
            _log_refresh_failed(200, body)
            raise TokenRefreshRejected(_describe_refresh_failure(200, body))  # lỗi THẬT về dạng HTTP 200 + errorCode (đo 2026-10-01, refresh token giả -> ACCESS_DENIED)
        if not body.get("accessToken") or not body.get("refreshToken"):
            _log_refresh_failed(200, body)
            raise TokenRefreshError(_describe_refresh_failure(200, body))  # trả lời không dùng được (không errorCode, thiếu token): coi như lỗi mạng, thử lại có backoff
        new_tokens = {"access_token": body["accessToken"], "refresh_token": body["refreshToken"]}
        expires_in = None
        try:
            expires_in = float(body["expiresIn"])
            new_tokens["expires_at"] = time.time() + expires_in
        except (KeyError, TypeError, ValueError):
            pass  # thiếu hạn dùng thì vẫn LƯU token mới (mất chúng là mất quyền), chỉ không refresh trước được
        self._write_tokens_unlocked(new_tokens)
        log_event(_LOGGER, "INFO", "TOKEN_REFRESHED", "NONE", component="connection",
                  expires_in_seconds=int(expires_in) if expires_in is not None else None)

    @contextlib.contextmanager
    def _token_lock(self):
        """Khoá độc quyền kiểu hệ điều hành (tự nhả khi process chết, không để lại khoá mồ côi) trên
        `<token_file>.lock`; MỌI lần đọc/ghi file token đều đi qua đây. Lý do: các process OE dùng chung
        1 file token và refresh token chỉ dùng được 1 lần — 2 process cùng đổi thì 1 bên gửi refresh
        token đã chết, hoặc đọc đúng lúc bên kia đang ghi."""
        lock_path = self._token_file + ".lock"
        directory = os.path.dirname(lock_path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT)
        try:
            deadline = time.monotonic() + _TOKEN_LOCK_TIMEOUT_SECONDS
            while True:
                try:
                    _try_lock(fd)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(
                            f"Could not lock {lock_path} within {_TOKEN_LOCK_TIMEOUT_SECONDS:.0f}s"
                        ) from None
                    time.sleep(0.1)
            try:
                yield
            finally:
                _unlock(fd)
        finally:
            os.close(fd)

    def _load_tokens(self) -> dict:
        with self._token_lock():
            return self._read_tokens_unlocked()

    def _read_tokens_unlocked(self) -> dict:
        with open(self._token_file, "r", encoding="utf-8") as f:
            return json.load(f)

    def _write_tokens_unlocked(self, tokens: dict) -> None:
        """Ghi đủ ra file tạm rồi os.replace: process chết giữa chừng (vd bị Stop-Process -Force đúng
        lúc) không để lại file token cụt — đây là dữ liệu duy nhất không tạo lại được. Chỉ gọi khi giữ khoá."""
        directory = os.path.dirname(self._token_file)
        if directory:
            os.makedirs(directory, exist_ok=True)
        tmp_path = f"{self._token_file}.{os.getpid()}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(tokens, f)
            f.flush()
            os.fsync(f.fileno())

        def save_failed(exc: OSError) -> None:
            # File tạm GIỮ NGUYÊN (chứa token mới) để người vận hành khôi phục tay nếu cần.
            log_event(_LOGGER, "CRITICAL", "TOKEN_SAVE_FAILED", "CRITICAL", component="connection",
                      recovery_file=tmp_path, error=exc)

        for _ in range(5):
            try:
                os.replace(tmp_path, self._token_file)
                return
            except PermissionError:
                time.sleep(0.2)  # Windows: chương trình khác đang mở file đích, thử lại
            except OSError as exc:
                save_failed(exc)
                raise
        try:
            with open(self._token_file, "w", encoding="utf-8") as f:  # cách cũ, khi không thay thế được
                json.dump(tokens, f)
        except OSError as exc:
            save_failed(exc)
            raise
        with contextlib.suppress(OSError):
            os.remove(tmp_path)

    def wait_for(self, *expected_classes, predicate=None, timeout_seconds: float = 15.0, keep=None):
        """Chờ đúng response của request vừa gửi.

        `predicate(IncomingMessage) -> bool` để lọc thêm ngoài kiểu message — bắt buộc dùng khi
        nhiều message CÙNG KIỂU có thể bay về (vd ProtoOAExecutionEvent của lệnh cũ khớp đúng lúc
        đang chờ ACCEPTED của lệnh mới); chỉ lọc theo kiểu sẽ nhận nhầm.

        Mọi message không khớp đều được ĐẨY LẠI vào hàng đợi (không vứt) để vòng lặp chính vẫn xử
        lý được — nếu vứt, một ORDER_FILLED bay về đúng lúc đây đang chờ ProtoOATraderRes sẽ mất
        vĩnh viễn, state_redis.py và sổ của position_management.py không bao giờ biết lệnh đã khớp.

        `keep(IncomingMessage) -> bool`: tin khớp mà `keep` trả True thì ngoài việc trả cho nơi gọi còn được ĐẨY LẠI hàng đợi như tin không khớp — dùng khi nơi gọi chỉ cần BIẾT tin đó đã tới
        (vd lệnh đóng đã khớp) còn việc ghi sổ lãi/lỗ vẫn là của event_listener.
        """
        deferred = []
        try:
            deadline = time.monotonic() + timeout_seconds
            while time.monotonic() < deadline:
                # Chờ tới 15s mà không gửi gì là quá nhịp 10s của Spotware (log live: khoảng trống
                # heartbeat tới 22s đúng lúc chờ số dư/đặt lệnh) — giữ nhịp ngay trong lúc chờ.
                self.maybe_send_heartbeat()
                incoming = self.receive()
                if incoming is None:
                    continue
                if isinstance(incoming.message, expected_classes) and (
                    predicate is None or predicate(incoming)
                ):
                    if keep is not None and keep(incoming):
                        deferred.append(incoming)
                    return incoming.message
                deferred.append(incoming)
            raise TimeoutError(f"Expected response not received within {timeout_seconds}s")
        finally:
            self._deferred.extend(deferred)


def _server_of(environment, host) -> Tuple[str, str]:
    """(loại máy chủ, host) từ thông số `platform:`: host mặc định theo loại máy chủ (account live khai `environment: live`), hoặc khai thẳng `host`. ValueError nếu loại máy chủ lạ."""
    environment = str(environment).strip().lower()
    if environment not in CTRADER_HOSTS:
        raise ValueError(f"environment phải là một trong {', '.join(CTRADER_HOSTS)}, đang là {environment!r}")
    return environment, str(host or CTRADER_HOSTS[environment]).strip()


def describe(settings: dict) -> str:
    """Mô tả ngắn, KHÔNG chứa bí mật, của thông số `platform:` cho người vận hành (`--print-channels`, tin khởi động): máy chủ, cổng, loại máy chủ, file token."""
    environment, host = _server_of(settings.get("environment"), settings.get("host"))
    return f"ctrader={host}:{settings.get('port')}({environment}) token={settings.get('token_file')}"


class Gateway:
    """Cổng của OE tới MỘT tài khoản cTrader — thứ DUY NHẤT phần còn lại của OE cầm. Bọc một Connection (hoặc bản giả trong test), gắn với tài khoản `ctid_trader_account_id`, và mở ra bốn
    điểm nghiệp vụ dùng chung đường truyền đó:
      gateway.account  số dư, lãi/lỗ đang treo, vị thế + lệnh chờ, lịch sử        (account_status.py)
      gateway.market   quy cách mã, chuỗi quy đổi tiền, giá bid                    (transaction_spec.py)
      gateway.orders   soạn / gửi / huỷ / đóng lệnh                                (order_preparation.py)
      gateway.events   thông báo cTrader gửi tới                                   (event_transformation.py)
    Sổ quy cách và các luật làm tròn / khối lượng hợp lệ / giờ giao dịch là `SymbolConverter` (transaction_spec.py): đứng riêng, không cầm đường truyền, cổng giữ nó ở `gateway.converter`; nơi khởi động nạp quy cách
    cho nó từ gateway.market. Nơi gọi không phải truyền id tài khoản vào từng yêu cầu. `strategies` = tên các chiến lược của account: để đọc nhãn lệnh/vị thế ra định danh. Bảng tên mã `SymbolIndex` là dữ liệu thuần dùng chung,
    chỉ `Market` điền; cổng chỉ phát nó cho bốn điểm nghiệp vụ."""

    def __init__(self, link, ctid_trader_account_id: int, strategies):
        self._link = link
        self._ctid = ctid_trader_account_id
        index = SymbolIndex()
        self.account = Account(link, ctid_trader_account_id, index, strategies)
        self.market = Market(link, ctid_trader_account_id, index)
        self.orders = Orders(link, ctid_trader_account_id, index)
        self.events = Events(link, index, strategies)
        self.converter = SymbolConverter()

    @classmethod
    def open(cls, *, account_id: int, strategies, timeframes, environment: str, port: int, heartbeat_seconds: int, token_file: str, oauth_token_url: str, client_id: str,
             client_secret: str, host: Optional[str] = None) -> "Gateway":
        """Dựng cổng từ thông số `platform:` của cấu hình (lõi đưa nguyên các khoá, đã thay biến môi trường). `account_id` = ctidTraderAccountId; `host` bỏ trống thì suy từ `environment` (demo | live);
        `timeframes` cTrader không cần (nhãn nhận mọi khung). ValueError nếu `environment` lạ."""
        environment, host = _server_of(environment, host)
        link = Connection(host=host, port=int(port), heartbeat_seconds=int(heartbeat_seconds), token_file=str(token_file), oauth_token_url=oauth_token_url,
                          client_id=client_id, client_secret=client_secret)
        return cls(link, int(account_id), strategies)

    def connect(self) -> None:
        """Thử kết nối MỘT lần. Lỗi (OSError: mạng, DNS, TLS/chứng chỉ...) nổi lên để main.run thử lại sau 5 s và báo Discord, có nhắc lại khi kéo dài —
        không có vòng thử lại thứ hai ở đây (vòng cũ thử vô hạn bên trong nên run không biết, không có tin nhắc)."""
        self._link.connect()

    def sign_in(self) -> None:
        """Access token sống ~30 ngày. Refresh CHỦ ĐỘNG khi sắp hết hạn (an toàn hơn: tránh token chết giữa phiên khi thị trường đang mở), và refresh BỊ ĐỘNG đúng 1 lần nếu auth
        vẫn báo lỗi. Auth lỗi tiếp sau khi refresh là lỗi cấu hình thật (client_id/secret sai, refresh token cũng hết hạn...), không phải sự cố mạng — không nên lặp lại vô hạn
        với đúng credential hỏng."""
        self._link.refresh_access_token_if_expiring()
        try:
            self._link.authenticate(self._ctid)
        except AuthError:
            self._link.refresh_access_token()
            self._link.authenticate(self._ctid)
        # Tiền gốc + loại tài khoản không đổi giữa phiên: hỏi một lần ngay sau khi vào được, rồi đưa tiền gốc (một con số) cho Market tính lỗ trên mỗi đơn vị khối lượng.
        self.account.load()
        self.market.use_deposit_asset(self.account.get_deposit_asset_id())

    def keep_alive(self) -> None:
        """Nhịp sống hai chiều (mỗi vòng lặp chính gọi một lần): gửi heartbeat nếu đã đến hạn, và kiểm server còn gửi gì về không (ConnectionError nếu im quá lâu)."""
        self._link.maybe_send_heartbeat()
        self._link.check_alive()

    def close(self) -> None:
        self._link.close()
