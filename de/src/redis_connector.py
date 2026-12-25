"""Mọi việc NỐI và GHI-qua-Redis dùng chung của DE nằm ở file này, và chỉ ở đây: tạo kết nối, ping, đóng, kiểm cờ keyspace, đăng ký nghe và lấy message, nối lại khi mất kết nối, và cách ghi List–Hash
nguyên tử mà mọi đầu ra của DE dùng chung.

Các file khác chỉ làm việc nghiệp vụ trên kết nối đã có: data_engine đọc nến và kết quả module; util quyết định GHI GÌ rồi giao cho ``write_list_hash`` ghi; configuration giao cho ``write_config`` /
``read_config`` nạp và đọc config; không file nào tự gọi ``redis.Redis(...)`` hay tự chứa script ghi.
  * ``make_client`` – chỗ DUY NHẤT tạo ``redis.Redis`` (host, port, db, mật khẩu, timeout, health check).
  * ``Link`` – một kết nối tới một db: ``client``, ``ping``, ``close``.
  * ``KeyspaceListener`` – kết nối chuyên NGHE keyspace notification: kiểm cờ ``K`` + ``h``, đăng ký mẫu và chờ xác nhận, lấy message đang chờ.
  * ``keep_connected`` – vòng "nối, chạy, mất Redis thì ghi log, đợi rồi nối lại" dùng chung cho mọi loại tiến trình.
  * ``write_list_hash`` / ``write_list_hash_many`` – ghi List–Hash nguyên tử: LIST ``{list_key}`` giữ các mốc (cũ đứng trước), HASH ``{list_key}:{mốc}`` giữ dữ liệu của mốc đó; ghi đúng một lần, tự chống trùng, không PUBLISH.
  * ``hash_exists`` – HASH của một mốc đã ghi chưa (chỉ đọc): để biết một tín hiệu đã được phát từ trước.
  * ``trim_lists_before`` – bỏ khỏi một LIST (và xoá HASH) các mốc cũ hơn một mốc cho trước: dành cho danh sách chỉ giữ sự kiện.
  * `purge_list_hash` – dọn các mốc của LIST kết quả module mà HASH có cfg khác cfg mong đợi (hoặc thiếu cfg), kèm HASH; có `dry_run` chỉ đếm. Idempotent.
  * ``read_clusters`` / ``edit_clusters`` / ``read_version`` – config THEO CỤM: mỗi cụm một HASH ``{prefix}:{NHÃN}``, ``{prefix}:CHANGED`` là thông báo đổi (một field mỗi cụm cộng ``_version``), ``{prefix}:LOG`` là sổ thay đổi.
    Đọc là một script chỉ-đọc nguyên tử; sửa là một script nguyên tử lấy ``_changed_at`` từ Redis ``TIME``.
Tham số kết nối do configuration.py đưa vào, file này không tự đọc config.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable, Sequence
from typing import Any

import redis

LOGGER = logging.getLogger(__name__)
SUBSCRIBE_TIMEOUT_SECONDS = 10.0


def make_client(
    *, host: str, port: int, password: str, db: int, socket_timeout: float = 5.0, connect_timeout: float = 5.0, healthcheck_interval: int = 30
) -> redis.Redis:
    """Tạo kết nối tới một db của một Redis (chưa nối thật cho tới lệnh đầu tiên). Mật khẩu rỗng = không xác thực."""
    return redis.Redis(
        host=host,
        port=int(port),
        db=int(db),
        password=password or None,
        decode_responses=True,
        socket_timeout=float(socket_timeout),
        socket_connect_timeout=float(connect_timeout),
        health_check_interval=int(healthcheck_interval),
    )


class Link:
    """Một kết nối tới một db của một Redis. ``client`` cho test thay bằng bản giả; không truyền thì tự tạo bằng ``make_client``."""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        password: str,
        db: int,
        socket_timeout: float = 5.0,
        connect_timeout: float = 5.0,
        healthcheck_interval: int = 30,
        client: redis.Redis | None = None,
    ) -> None:
        self.client = client if client is not None else make_client(
            host=host, port=port, password=password, db=db,
            socket_timeout=socket_timeout, connect_timeout=connect_timeout, healthcheck_interval=healthcheck_interval,
        )

    def ping(self) -> None:
        self.client.ping()

    def close(self) -> None:
        self.client.close()


class KeyspaceListener(Link):
    """Kết nối chuyên nghe keyspace notification (một kết nối nghe không dùng để đọc được, nên tách riêng với kết nối đọc)."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._pubsub: Any = None

    @property
    def subscribed(self) -> bool:
        return self._pubsub is not None

    def check_flags(self, *, allow_denied: bool = False) -> str:
        """Redis phải bật đúng lớp 'K' + 'h' của notify-keyspace-events: thiếu thì raise RuntimeError rõ ràng ngay (không âm thầm chạy mà không bao giờ nhận event nào).
        ``allow_denied`` (CHỈ cho Redis nến, là mirror của AEN cấm ``config``): Redis trả NOPERM thì không kiểm được cờ, ghi WARNING ``event=notify_flags_unverified`` rồi chạy tiếp, trả "unverified".
        Đọc được mà thiếu cờ, hay lỗi khác, vẫn raise như cũ."""
        try:
            flags = str(self.client.config_get("notify-keyspace-events").get("notify-keyspace-events", ""))
        except redis.exceptions.NoPermissionError:
            if not allow_denied:
                raise
            LOGGER.warning("event=notify_flags_unverified reason=config_denied: cannot check notify-keyspace-events of the candle Redis; if K and h are off no candle event will arrive")
            return "unverified"
        missing = [c for c in ("K", "h") if c not in flags]
        if missing:
            raise RuntimeError(
                f"Redis notify-keyspace-events thiếu lớp {missing} (hiện tại: '{flags}') -- chạy CONFIG SET notify-keyspace-events "
                f"'{flags}{''.join(missing)}' rồi CONFIG REWRITE để lưu bền."
            )
        return flags

    def subscribe(self, patterns: Sequence[str]) -> int:
        """PSUBSCRIBE các mẫu và chờ Redis xác nhận ĐỦ (quá ``SUBSCRIBE_TIMEOUT_SECONDS`` thì ``redis.exceptions.TimeoutError``), để event tới trong lúc quét khởi động được đệm lại."""
        pubsub = self.client.pubsub()
        pubsub.psubscribe(*patterns)
        self._pubsub = pubsub
        confirmed = 0
        deadline = time.monotonic() + SUBSCRIBE_TIMEOUT_SECONDS
        while confirmed < len(patterns):
            message = pubsub.get_message(timeout=1)
            if message and message.get("type") == "psubscribe":
                confirmed += 1
            elif time.monotonic() > deadline:
                raise redis.exceptions.TimeoutError(f"keyspace subscribe confirmed {confirmed}/{len(patterns)} patterns")
        return len(patterns)

    def poll(self, timeout: float) -> list[dict[str, Any]]:
        """Chờ tối đa ``timeout`` giây cho message đầu tiên rồi hút hết message đang chờ (không chờ thêm). Chưa ``subscribe`` thì RuntimeError."""
        if self._pubsub is None:
            raise RuntimeError("poll before subscribe")
        messages: list[dict[str, Any]] = []
        message = self._pubsub.get_message(ignore_subscribe_messages=True, timeout=timeout)
        while message is not None:
            messages.append(message)
            message = self._pubsub.get_message(ignore_subscribe_messages=True, timeout=0)
        return messages

    def close(self) -> None:
        if self._pubsub is not None:
            self._pubsub.close()
            self._pubsub = None
        super().close()


def keep_connected(
    connect: Callable[[Callable[[Any], Any]], Any], run: Callable[[Any], None], *, retry_delay_seconds: float
) -> None:
    """Chạy ``run(connect(register))`` mãi mãi. ``connect`` tạo từng phần (kết nối) và đưa qua ``register`` NGAY khi tạo (``register`` trả lại chính phần đó), nên phần nào đã tạo thì được đóng
    dù bước nối sau đó lỗi. Mất Redis (``redis.RedisError``, kể cả lúc đăng ký nghe): ghi ``event=redis_connection_lost``, đợi ``retry_delay_seconds`` giây rồi nối lại từ đầu; mọi phần luôn được đóng.
    Lỗi khác (cấu hình sai, tắt tiến trình) nổi lên cho người gọi."""
    while True:
        opened: list[Any] = []

        def register(part: Any, opened: list[Any] = opened) -> Any:
            opened.append(part)
            return part

        try:
            run(connect(register))
        except redis.RedisError as exc:
            LOGGER.error("event=redis_connection_lost error=%s retry_in_s=%s", exc, retry_delay_seconds)
            time.sleep(retry_delay_seconds)
        finally:
            for part in opened:
                part.close()


# -- ghi List–Hash nguyên tử ---------------------------------------------------------------------------------------------------------------------------

# KEYS[1]=hash KEYS[2]=list; ARGV[1]=mốc ARGV[2]=retention_seconds ARGV[3]=max_entries ARGV[4..]=field1 value1 ...
# "Đã ghi chưa?" được trả lời bằng việc HASH có tồn tại không: một bản trùng (event ghi lại, restart) không ghi gì, nên bên nhận không bao giờ thấy hai lần ``hset`` về cùng một mốc do DE ghi.
# Nếu chưa có, trong MỘT vòng gọi nguyên tử: HASH (TTL retention_seconds) và LIST được ghi trước; LIST dài quá max_entries thì bỏ mốc CŨ NHẤT khỏi LIST VÀ xoá luôn HASH của mốc đó (không để HASH mồ côi
# sống tới hết TTL: key trong Redis luôn đúng bằng số mốc đang giữ). Không PUBLISH: bên nhận (OE) đọc bằng keyspace event ``hset`` của HASH; keyspace event không lưu gì nên bên nhận lỡ thì đọc lại từ LIST/HASH.
_WRITE_LIST_HASH_SCRIPT = """
if redis.call('EXISTS', KEYS[1]) == 1 then
  return 0
end
redis.call('HSET', KEYS[1], unpack(ARGV, 4))
redis.call('EXPIRE', KEYS[1], ARGV[2])
redis.call('RPUSH', KEYS[2], ARGV[1])
local excess = redis.call('LLEN', KEYS[2]) - tonumber(ARGV[3])
while excess > 0 do
  local oldest = redis.call('LPOP', KEYS[2])
  redis.call('DEL', KEYS[2] .. ':' .. oldest)
  excess = excess - 1
end
return 1
"""


def _eval_args(
    list_key: str, stamp: str, fields: dict[str, str], retention_seconds: int, max_entries: int
) -> tuple[Any, ...]:
    args: list[str] = [stamp, str(int(retention_seconds)), str(int(max_entries))]
    for field, value in fields.items():
        args.append(field)
        args.append(value)
    return (_WRITE_LIST_HASH_SCRIPT, 2, f"{list_key}:{stamp}", list_key, *args)


def write_list_hash(
    client: redis.Redis,
    *,
    list_key: str,
    stamp: str,
    fields: dict[str, str],
    retention_seconds: int,
    max_entries: int,
) -> bool:
    """Ghi MỘT mốc theo List–Hash, nguyên tử và đúng một lần: HASH ``{list_key}:{stamp}`` (hết hạn sau ``retention_seconds``), mốc nối cuối LIST ``list_key`` (giữ tối đa ``max_entries`` mốc mới nhất).
    Không PUBLISH. Mốc đã có sẵn thì không làm gì. Trả về True chỉ khi nó thật sự ghi."""
    return bool(int(client.eval(*_eval_args(list_key, stamp, fields, retention_seconds, max_entries))))


def hash_exists(client: redis.Redis, key: str) -> bool:
    """HASH ``key`` có tồn tại không (một mốc List–Hash đã ghi chưa). Chỉ đọc, không ghi gì."""
    return bool(client.exists(key))


# KEYS[1]=list; ARGV[1]=mốc sớm nhất còn giữ. LIST chỉ có mốc tăng dần (RPUSH), nên lấy dần từ đầu: mốc nào CŨ HƠN ARGV[1] thì bỏ khỏi LIST và xoá luôn HASH của nó, dừng ở mốc đầu tiên không cũ hơn.
# Trả về số mốc đã bỏ. Mốc có dạng ``YYYY-MM-DD HH:MM:SS`` (rộng cố định) nên so sánh chuỗi đúng thứ tự thời gian.
_TRIM_LIST_BEFORE_SCRIPT = """
local removed = 0
while true do
  local head = redis.call('LINDEX', KEYS[1], 0)
  if (not head) or head >= ARGV[1] then
    break
  end
  redis.call('LPOP', KEYS[1])
  redis.call('DEL', KEYS[1] .. ':' .. head)
  removed = removed + 1
end
return removed
"""


def trim_lists_before(client: redis.Redis, cutoffs: Iterable[tuple[str, str]]) -> int:
    """Với mỗi ``(list_key, mốc)``: bỏ khỏi LIST (và xoá HASH) mọi mốc CŨ HƠN ``mốc``, trong MỘT lượt gửi lên Redis. Trả về tổng số mốc đã bỏ. Dùng cho danh sách chỉ có mốc ở một số nến (kết quả chiến lược: chỉ nến có tín hiệu):
    LIST không có mốc nào cho từng nến nên đếm số mốc (LTRIM) không giữ được đúng "chỉ trong cửa sổ nến gần nhất"; phải bỏ theo giờ nến."""
    pipe = client.pipeline(transaction=False)
    for list_key, cutoff in cutoffs:
        pipe.eval(_TRIM_LIST_BEFORE_SCRIPT, 1, list_key, cutoff)
    return sum(int(removed) for removed in pipe.execute())  # pipeline rỗng: redis-py trả [] mà không gửi gì


# KEYS[1]=list; ARGV[1]=cfg mong đợi, ARGV[2]='1' (chỉ đếm) hoặc '0' (xoá). Mỗi mốc của LIST mà HASH ``KEYS[1]:mốc`` có cfg khác ARGV[1] (kể cả thiếu cfg hay HASH đã mất) bị bỏ khỏi LIST và xoá HASH. Trả về số mốc bị bỏ (hoặc sẽ bị bỏ).
# Chỉ đọc key suy ra từ KEYS[1] (Redis 8 đơn lẻ cho phép); chạy lại thì trả 0.
_PURGE_LIST_HASH_SCRIPT = """
local stale = 0
for _, stamp in ipairs(redis.call('LRANGE', KEYS[1], 0, -1)) do
  local key = KEYS[1] .. ':' .. stamp
  if redis.call('HGET', key, 'cfg') ~= ARGV[1] then
    stale = stale + 1
    if ARGV[2] == '0' then
      redis.call('LREM', KEYS[1], 0, stamp)
      redis.call('DEL', key)
    end
  end
end
return stale
"""


def purge_list_hash(client: redis.Redis, list_key: str, cfg: str, *, dry_run: bool = False) -> int:
    """Dọn (hoặc, với ``dry_run``, chỉ đếm) các mốc của MỘT LIST kết quả module mà HASH có cfg khác ``cfg``. Trả về số mốc bị bỏ."""
    return int(client.eval(_PURGE_LIST_HASH_SCRIPT, 1, list_key, cfg, "1" if dry_run else "0"))


def write_list_hash_many(client: redis.Redis, rows: Iterable[dict[str, Any]]) -> int:
    """Ghi nhiều mốc (mỗi phần tử là các tham số của ``write_list_hash`` trừ ``client``) trong MỘT lượt gửi lên Redis, theo đúng thứ tự. Trả về số mốc thật sự được ghi mới."""
    pipe = client.pipeline(transaction=False)
    for row in rows:
        pipe.eval(*_eval_args(
            row["list_key"], row["stamp"], row["fields"], row["retention_seconds"], row["max_entries"],
        ))
    return sum(int(created) for created in pipe.execute())


# -- config theo cụm -----------------------------------------------------------------------------------------------------------------------------------
# Mỗi cụm là một HASH ``{prefix}:{NHÃN}`` (NHÃN dạng ``TRIGGER:<id>``, ``GLOBAL:CANDLES``...) gồm các field ``tên=chuỗi``. ``{prefix}:CHANGED`` là HASH thông báo: một field cho mỗi cụm đang có (giá trị là số phiên bản của lần đổi
# cuối) và ``_version``; mọi lần sửa ghi nó TRONG CÙNG lệnh nguyên tử với dữ liệu, bằng đúng MỘT lệnh HSET, nên có đúng một event ``hset`` trên key này. ``{prefix}:LOG`` là LIST mỗi dòng một thay đổi.
CONFIG_LOG_LIMIT = 10_000
CHANGED_FIELD_VERSION = "_version"

# KEYS[1]=CHANGED; ARGV[1]=prefix. CHỈ ĐỌC, một lần gọi nguyên tử (K2): danh sách cụm lấy từ chính CHANGED, rồi HGETALL từng cụm, nên một cụm tạo ra giữa chừng nằm trọn trong ảnh chụp hoặc không có trong nó.
# Redis ở đây là bản đơn lẻ nên script được đọc key do chính nó suy ra.
_READ_CLUSTERS_SCRIPT = """
local changed = redis.call('HGETALL', KEYS[1])
local out = {changed}
for i = 1, #changed, 2 do
  local label = changed[i]
  if string.sub(label, 1, 1) ~= '_' then
    out[#out + 1] = {label, redis.call('HGETALL', ARGV[1] .. ':' .. label)}
  end
end
return out
"""

# KEYS[1]=CHANGED, KEYS[2]=LOG; ARGV[1]=prefix, ARGV[2]=1 nếu thay thế toàn bộ, ARGV[3]=số dòng LOG tối đa, ARGV[4]=JSON {nhãn: {field: giá trị}}. Trong MỘT lần gọi: (thay thế: xoá mọi cụm cũ), ghi các field, ``_changed_at`` lấy từ
# ``redis.call('TIME')`` (đồng hồ của máy Redis, không phải của client: K1), một dòng LOG cho mỗi field đổi (version, giờ, nhãn, field, giá trị cũ, giá trị mới), rồi đúng MỘT HSET lên CHANGED (mỗi cụm đã ghi = số phiên bản mới, và ``_version``).
# Trả về số phiên bản mới.
_EDIT_CLUSTERS_SCRIPT = """
local edits = cjson.decode(ARGV[4])
local t = redis.call('TIME')
local now = string.format('%d.%06d', tonumber(t[1]), tonumber(t[2]))
local current = tonumber(redis.call('HGET', KEYS[1], '_version') or '0')
if ARGV[5] ~= '' and current ~= tonumber(ARGV[5]) then
  return -1
end
local version = current + 1
local replace = ARGV[2] == '1'
local pairs_out = {}
if replace then
  local old = redis.call('HGETALL', KEYS[1])
  for i = 1, #old, 2 do
    if string.sub(old[i], 1, 1) ~= '_' then
      redis.call('DEL', ARGV[1] .. ':' .. old[i])
      if edits[old[i]] == nil then
        redis.call('HDEL', KEYS[1], old[i])
        redis.call('LPUSH', KEYS[2], table.concat({version, now, old[i], '-', 'removed', '-'}, '|'))
      end
    end
  end
end
for _, label in ipairs(cjson.decode(ARGV[6])) do
  redis.call('DEL', ARGV[1] .. ':' .. label)
  redis.call('HDEL', KEYS[1], label)
  redis.call('LPUSH', KEYS[2], table.concat({version, now, label, '-', 'removed', '-'}, '|'))
end
for label, fields in pairs(edits) do
  local key = ARGV[1] .. ':' .. label
  if ARGV[7] == '1' then
    for _, field in ipairs(redis.call('HKEYS', key)) do
      if fields[field] == nil and string.sub(field, 1, 1) ~= '_' then
        redis.call('LPUSH', KEYS[2], table.concat({version, now, label, field, redis.call('HGET', key, field), '-'}, '|'))
        redis.call('HDEL', key, field)
      end
    end
  end
  for field, value in pairs(fields) do
    local before = redis.call('HGET', key, field)
    if before ~= value then
      redis.call('LPUSH', KEYS[2], table.concat({version, now, label, field, before or '-', value}, '|'))
    end
    redis.call('HSET', key, field, value)
  end
  redis.call('HSET', key, '_changed_at', now)
  pairs_out[#pairs_out + 1] = label
  pairs_out[#pairs_out + 1] = version
end
pairs_out[#pairs_out + 1] = '_version'
pairs_out[#pairs_out + 1] = version
redis.call('HSET', KEYS[1], unpack(pairs_out))
redis.call('LTRIM', KEYS[2], 0, tonumber(ARGV[3]) - 1)
return version
"""


def changed_key(prefix: str) -> str:
    return f"{prefix}:CHANGED"


def read_version(client: redis.Redis, prefix: str) -> int | None:
    """``_version`` của CHANGED (số lần sửa đã ghi), hoặc None nếu chưa có config nào."""
    value = client.hget(changed_key(prefix), CHANGED_FIELD_VERSION)
    return None if value is None else int(value)


def read_clusters(client: redis.Redis, prefix: str) -> tuple[int, dict[str, dict[str, str]]] | None:
    """Ảnh chụp NGUYÊN TỬ của mọi cụm: ``(số phiên bản, {nhãn: {field: giá trị}})``, hoặc None nếu chưa có config (không có CHANGED). Field ``_changed_at`` có trong từng cụm."""
    raw = client.eval(_READ_CLUSTERS_SCRIPT, 1, changed_key(prefix), prefix)
    header = raw[0]
    if not header:
        return None
    listed = dict(zip(header[0::2], header[1::2], strict=True))
    clusters = {label: dict(zip(flat[0::2], flat[1::2], strict=True)) for label, flat in raw[1:]}
    return int(listed.get(CHANGED_FIELD_VERSION, 0)), clusters


class StaleConfig(RuntimeError):
    """Config đã sang phiên bản khác với phiên bản mà thay đổi được dựng trên đó."""


def edit_clusters(
    client: redis.Redis, prefix: str, edits: dict[str, dict[str, str]], *, replace: bool = False, remove: Sequence[str] = (), expected_version: int | None = None, whole: bool = False
) -> int:
    """Ghi các field của một hay nhiều cụm trong MỘT lệnh nguyên tử (xem ``_EDIT_CLUSTERS_SCRIPT``): ``_changed_at`` từ Redis ``TIME``, LOG, và một HSET lên CHANGED. ``replace`` xoá mọi cụm không có trong ``edits``
    và mọi field cũ của cụm có trong ``edits``. Trả về số phiên bản mới. Giá trị phải là chuỗi (``configuration.encode_value``)."""
    import json

    for label, fields in edits.items():
        if not fields or not all(isinstance(value, str) for value in fields.values()):
            raise ValueError(f"cluster '{label}': every field value must be text")
    version = int(
        client.eval(
            _EDIT_CLUSTERS_SCRIPT, 2, changed_key(prefix), f"{prefix}:LOG", prefix, "1" if replace else "0", str(CONFIG_LOG_LIMIT), json.dumps(edits, ensure_ascii=False),
            "" if expected_version is None else str(expected_version), json.dumps(list(remove)), "1" if whole else "0",
        )
    )
    if version < 0:
        raise StaleConfig(f"the config changed since version {expected_version} was read")
    return version
