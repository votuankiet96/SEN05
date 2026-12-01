"""Nơi DUY NHẤT trong OE làm việc với máy chủ Redis: dựng kết nối, gửi lệnh, nghe hộp thư, và đổi mọi lỗi mạng/Redis thành MỘT loại lỗi.

OE dùng Redis ở hai vai trò chính (cộng một vai trò đọc config tuỳ chọn), nên có các loại kết nối với cùng một cách làm việc:

  SignalConnection  nhận tín hiệu từ DE — CHỈ ĐỌC: đăng ký nghe hộp thư, đọc đuôi một danh sách, đọc thẻ. Lớp này không có lệnh ghi nào, nên OE không thể
                    ghi gì lên Redis của DE.
  ConfigConnection  đọc thẻ cấu hình acc (OE_CFG_<ACC>) khi accounts.<acc>.config_source là redis — CHỈ ĐỌC, có thể dùng user ACL riêng.
  LedgerConnection  sổ ghi chép lệnh của OE — đọc và ghi thẻ (HASH) và danh sách mục lục, kèm hai thao tác gộp trong MỘT lượt mạng (claim_field, hash_add_float).

File này chỉ biết "máy chủ", "danh sách", "thẻ" (HASH), "hộp thư" và lỗi. Tên kênh, tên key, ý nghĩa của trạng thái, luật chống trùng, tín hiệu hợp lệ hay không...
KHÔNG nằm ở đây: nơi gọi tự quyết định, file này chỉ thực hiện và báo lỗi. File này không import module nào khác của OE.

Chính sách kết nối (khác nhau giữa hai vai trò, cố ý, và chỉ ghi ở đây):
  * Tín hiệu: chờ tối đa SIGNAL_SOCKET_TIMEOUT_SECONDS mỗi thao tác, kiểm tra kết nối sống mỗi SIGNAL_HEALTH_CHECK_SECONDS, thử lại SIGNAL_RETRIES lần. Lý do: Redis hoặc
    đường mạng chết mà KHÔNG kèm FIN/RST (máy ảo treo, NAT bỏ phiên) thì không có lỗi nào nổi lên — hộp thư chỉ trả "chưa có tin" mãi (OE "điếc", không ai biết) và đọc thẻ
    có thể treo vô hạn. Có timeout + giữ kết nối + kiểm tra định kỳ thì lỗi nổi lên thành RedisConnectorError và main.run làm lại từ đầu như mọi lần mất kết nối. redis-py
    mới mặc định thử lại 10 lần (mỗi lần chờ hết timeout): đo thật với máy chủ im lặng, đọc thẻ treo ~59 giây và trong lúc đó vòng chính không gửi được tin "còn sống"
    cho sàn. Thử lại 1 lần thì lỗi thoáng qua vẫn được che, tối đa chừng 10 giây là lỗi nổi lên.
  * Sổ lệnh: timeout và chu kỳ kiểm tra do nơi gọi đưa vào (từ nội quy), KHÔNG thử lại (LEDGER_RETRIES = 0). Lý do: RPUSH và HINCRBYFLOAT không an toàn khi lặp lại (thử lại
    sau một timeout có thể chạy lệnh hai lần), và mỗi lệnh Redis chặn vòng chính, kể cả tin "còn sống" cho sàn.

Quy ước lỗi: mọi lỗi mạng/Redis trong một phương thức công khai (kể cả server từ chối ghi vì hết bộ nhớ, sai kiểu key, giá trị ghi sai kiểu) đổi thành RedisConnectorError,
giữ lỗi gốc ở __cause__. main.run và main._loop chỉ cho ConnectionError/OSError/TimeoutError/RedisConnectorError nổi lên để nối lại; lỗi lớp khác bị coi là
lỗi bất ngờ (UNEXPECTED_ERROR: log + Discord rồi chạy tiếp, KHÔNG nối lại). RedisConnectorError là con của redis.RedisError (test_redis_connector.py khoá điều này). Lỗi của
chính người gọi (ví dụ truyền sai đối số) đi qua nguyên vẹn. Lỗi Redis KHÔNG BAO GIỜ được đổi thành "không có dữ liệu".
"""

import functools
from dataclasses import dataclass
from typing import Dict, Iterable, List, Mapping, Optional, Sequence

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry

SIGNAL_SOCKET_TIMEOUT_SECONDS = 5
SIGNAL_HEALTH_CHECK_SECONDS = 15
SIGNAL_RETRIES = 1
LEDGER_RETRIES = 0


class RedisConnectorError(redis.RedisError):
    """Không làm việc được với máy chủ Redis: mất kết nối, hết thời gian chờ, server từ chối (hết bộ nhớ, sai kiểu key), giá trị ghi sai kiểu...

    Là con của redis.RedisError; nơi bắt lỗi này để nối lại là main.run/_loop — xem docstring module."""


def _guarded(method):
    """Mọi lỗi mạng/Redis trong một phương thức công khai -> RedisConnectorError (lỗi gốc ở __cause__). OSError gồm ConnectionError/TimeoutError dựng sẵn của Python."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except RedisConnectorError:
            raise
        except (redis.RedisError, OSError) as exc:
            raise RedisConnectorError(f"{method.__name__}: {type(exc).__name__}: {exc}") from exc
    return wrapper


@dataclass(frozen=True)
class Message:
    """Một tin thật nhận được từ hộp thư (không gồm tin xác nhận đăng ký)."""
    channel: str
    data: str


class Subscription:
    """Một lần đăng ký nghe các hộp thư (một kết nối nghe chung cho mọi kênh)."""

    def __init__(self, pubsub):
        self._pubsub = pubsub

    @_guarded
    def next_message(self, timeout: float) -> Optional[Message]:
        """Chờ tối đa `timeout` giây. Trả tin kế tiếp, hoặc None nếu chưa có tin thật nào (None KHÔNG phải lỗi)."""
        message = self._pubsub.get_message(ignore_subscribe_messages=True, timeout=timeout)
        if message is None or message.get("type") != "message":
            return None
        return Message(channel=message.get("channel"), data=message.get("data"))

    def close(self) -> None:
        try:
            self._pubsub.close()
        except (redis.RedisError, OSError):
            pass  # đang tắt: lỗi đóng kết nối không được che lỗi thật


class _Connection:
    """Phần dùng chung của hai loại kết nối: chỉ có thao tác ĐỌC. Thao tác ghi chỉ có ở LedgerConnection."""

    def __init__(self, client):
        """`client`: đối tượng redis.Redis (hoặc bản giả trong test). Không chạm mạng ở đây — redis-py kết nối lười, lỗi kết nối chỉ xuất hiện ở lần gọi đầu."""
        self._client = client

    @staticmethod
    def _make_client(host: str, port: int, db: int, password: Optional[str], *, socket_timeout: float, health_check_interval: float, retries: int, username: Optional[str] = None):
        return redis.Redis(
            host=host,
            port=port,
            db=db,
            username=username or None,
            password=password or None,
            decode_responses=True,
            socket_timeout=socket_timeout,
            socket_connect_timeout=socket_timeout,
            socket_keepalive=True,
            health_check_interval=health_check_interval,
            retry=Retry(NoBackoff(), retries),
        )

    def close(self) -> None:
        try:
            self._client.close()
        except (redis.RedisError, OSError):
            pass  # đang tắt: lỗi đóng kết nối không được che lỗi thật

    @_guarded
    def ping(self) -> None:
        """Máy chủ còn sống không?"""
        self._client.ping()

    @_guarded
    def key_exists(self, key: str) -> bool:
        return bool(self._client.exists(key))

    @_guarded
    def hash_has(self, key: str, field: str) -> bool:
        """Thẻ `key` có dòng `field` không?"""
        return bool(self._client.hexists(key, field))

    @_guarded
    def hash_field(self, key: str, field: str) -> Optional[str]:
        """Giá trị một dòng của thẻ, hoặc None nếu không có."""
        return self._client.hget(key, field)

    @_guarded
    def hash_fields(self, key: str, fields: Sequence[str]) -> List[Optional[str]]:
        """Giá trị nhiều dòng của một thẻ, theo đúng thứ tự `fields` (dòng không có = None)."""
        return self._client.hmget(key, list(fields))

    @_guarded
    def hash_all(self, key: str) -> Dict[str, str]:
        """Toàn bộ thẻ (rỗng nếu thẻ không có)."""
        return self._client.hgetall(key)

    @_guarded
    def hashes_all(self, keys: Sequence[str]) -> List[Dict[str, str]]:
        """Toàn bộ nhiều thẻ trong MỘT lượt mạng, theo đúng thứ tự `keys`."""
        if not keys:
            return []
        pipe = self._client.pipeline(transaction=False)
        for key in keys:
            pipe.hgetall(key)
        return pipe.execute()

    @_guarded
    def hashes_fields(self, keys: Sequence[str], fields: Sequence[str]) -> List[List[Optional[str]]]:
        """Cùng các dòng `fields` của nhiều thẻ trong MỘT lượt mạng, theo đúng thứ tự `keys`."""
        if not keys:
            return []
        pipe = self._client.pipeline(transaction=False)
        for key in keys:
            pipe.hmget(key, list(fields))
        return pipe.execute()

    @_guarded
    def list_tails(self, names: Sequence[str], count: int) -> List[List[str]]:
        """`count` mục CUỐI của mỗi danh sách (mục mới nhất ở cuối, vì người ghi dùng RPUSH), trong MỘT lượt mạng, theo đúng thứ tự `names`."""
        if not names:
            return []
        pipe = self._client.pipeline(transaction=False)
        for name in names:
            pipe.lrange(name, -count, -1)
        return pipe.execute()


class SignalConnection(_Connection):
    """Kết nối nhận tín hiệu từ DE. CHỈ ĐỌC: không có phương thức ghi nào."""

    @classmethod
    def connect(cls, host: str, port: int, db: int, password: Optional[str]) -> "SignalConnection":
        client = cls._make_client(host, port, db, password, socket_timeout=SIGNAL_SOCKET_TIMEOUT_SECONDS,
                                  health_check_interval=SIGNAL_HEALTH_CHECK_SECONDS, retries=SIGNAL_RETRIES)
        return cls(client)

    @_guarded
    def subscribe(self, channels: Iterable[str]) -> Subscription:
        """Đăng ký nghe các hộp thư. Hộp thư chỉ giao tin MỘT lần cho người đang nghe — tin phát lúc không nghe chỉ còn trong danh sách bản sao của người phát."""
        pubsub = self._client.pubsub()
        pubsub.subscribe(*channels)
        return Subscription(pubsub)


class ConfigConnection(_Connection):
    """Kết nối đọc CẤU HÌNH acc từ Redis (thẻ `OE_CFG_<ACC>` do dashboard ghi, xem configuration.py `config_source: redis`). CHỈ ĐỌC: không có phương thức ghi nào.
    `username` (user ACL riêng chỉ có quyền đọc OE_CFG_*) có thể để trống: khi đó dùng user mặc định như hai loại kết nối kia. Chính sách kết nối như SignalConnection."""

    @classmethod
    def connect(cls, host: str, port: int, db: int, password: Optional[str], *, username: Optional[str] = None) -> "ConfigConnection":
        client = cls._make_client(host, port, db, password, socket_timeout=SIGNAL_SOCKET_TIMEOUT_SECONDS,
                                  health_check_interval=SIGNAL_HEALTH_CHECK_SECONDS, retries=SIGNAL_RETRIES, username=username)
        return cls(client)


class LedgerConnection(_Connection):
    """Kết nối sổ ghi chép lệnh của OE: đọc và ghi."""

    @classmethod
    def connect(cls, host: str, port: int, db: int, password: Optional[str], *, socket_timeout_seconds: float,
                health_check_interval_seconds: float) -> "LedgerConnection":
        client = cls._make_client(host, port, db, password, socket_timeout=socket_timeout_seconds,
                                  health_check_interval=health_check_interval_seconds, retries=LEDGER_RETRIES)
        return cls(client)

    @_guarded
    def hash_set(self, key: str, mapping: Mapping[str, object]) -> None:
        """Ghi (đè) các dòng vào thẻ; thẻ chưa có thì được tạo. Giá trị phải là chuỗi, số nguyên hoặc số thực."""
        self._client.hset(key, mapping=dict(mapping))

    @_guarded
    def claim_field(self, key: str, field: str, value: object, *, also_set: Optional[Mapping[str, object]] = None,
                    index_list: Optional[str] = None, index_entry: Optional[str] = None) -> bool:
        """"Giành" một dòng của thẻ trong MỘT lượt mạng, theo thứ tự: (nếu có `index_list`) thêm `index_entry` vào cuối danh sách; ghi các dòng `also_set`; rồi ghi `field`
        bằng HSETNX. True nếu giành được; False nếu dòng đã có người giành trước. HSETNX là chỗ DUY NHẤT quyết định ai thắng — kể cả khi có hai tiến trình chạy cùng lúc."""
        pipe = self._client.pipeline(transaction=False)
        if index_list is not None:
            pipe.rpush(index_list, index_entry)
        if also_set:
            pipe.hset(key, mapping=dict(also_set))
        pipe.hsetnx(key, field, value)
        return bool(pipe.execute()[-1])

    @_guarded
    def hash_add_float(self, key: str, field: str, delta: float, *, also_set: Optional[Mapping[str, object]] = None) -> None:
        """CỘNG `delta` vào một dòng số thực (HINCRBYFLOAT, cộng ngay trên máy chủ nên không có chuyện đọc-sửa-ghi lệch nhau), kèm ghi các dòng `also_set`, trong MỘT lượt mạng.
        Không lặp-an-toàn: gọi hai lần là cộng hai lần."""
        pipe = self._client.pipeline(transaction=False)
        pipe.hincrbyfloat(key, field, float(delta))
        if also_set:
            pipe.hset(key, mapping=dict(also_set))
        pipe.execute()
