"""Sổ lệnh của OE trên Redis (cổng 6380; máy chủ theo khối `state_redis:` top-level) — nơi DUY NHẤT giữ sổ lệnh. Cũng giữ BỘ TỪ CHUNG của sổ: 8 trạng thái STATUS_* và OrderRecord (event_listener dùng chung).

Cách đặt tên theo kiểu DE (LIST tên X, mỗi mục là HASH tên X:{mốc}); mỗi account có:

  LIST  L_OE_{ACC}_{STRATEGY}_{SYMBOL}_{TF}              "mục lục" của MỘT (chiến lược, symbol, khung): mỗi mục là giờ MỞ nến của một tín hiệu ("2026-10-08 13:00:00"), cũ -> mới
  HASH  L_OE_{ACC}_{STRATEGY}_{SYMBOL}_{TF}:{giờ mở nến}  "thẻ" của MỘT tín hiệu — mọi leg của nó nằm trong thẻ này (xem dưới)
  HASH  L_OE_{ACC}_META                                   "thẻ kiểm tra": schema + account_id của account (xem check_ready)

Tên LIST/HASH cố định theo account (configuration._load_state_redis); phần {STRATEGY}/{SYMBOL}/{TF} và giờ mở nến suy ra từ chính clientOrderId của lệnh
(`combo:H1:US30:20261008T130000Z:L1` -> LIST L_OE_MC1_COMBO_US30_H1, thẻ "...:2026-10-08 13:00:00", leg 1; `ma_cross` -> MACROSS như tên key của DE).

Thẻ của một tín hiệu: dòng dùng chung `group_id` (id tín hiệu) và `symbol` (tên trên broker), cộng một cụm dòng cho MỖI leg, đặt tên theo số leg:
  L1_status L1_order_id L1_position_id L1_label L1_risk_amount L1_net_profit L1_created_at L1_updated_at   (L2_..., L3_..., L4_... tương tự)
Số leg do config của từng account quyết định (risk.legs_ktp): 1 leg thì thẻ chỉ có L1_, 3 leg thì có L1_ đến L3_ — không có công tắc nào khác, đổi từ 1 lên 3 leg cũng không phải chuyển dữ liệu.

Nguyên tắc (căn cứ và nguồn: ctrader/docs/redis_state_6380_de_xuat_2026_10_08.md):
  * LỖI Redis KHÔNG BAO GIỜ là "không có bản ghi": mọi lỗi mạng/Redis đổi thành StateStoreError (con của RedisConnectorError) rồi nổi lên tới main.run như mọi lỗi mất kết
    nối -> không đặt lệnh nữa, tự nối lại. ĐỪNG đổi sang lớp ngoại lệ khác: main.run và main._loop chỉ cho ConnectionError/OSError/TimeoutError/RedisConnectorError
    nổi lên để nối lại; lớp khác bị coi là lỗi bất ngờ (UNEXPECTED_ERROR: log + Discord rồi chạy tiếp, KHÔNG nối lại, không có tin STATE_STORE_DOWN).
  * Tạo lệnh theo thứ tự: (nếu thẻ chưa có) số mốc vào mục lục TRƯỚC, `group_id` vào thẻ, rồi "giành" leg bằng HSETNX trên dòng L<n>_status (chỉ 1 bên giành được — chống trùng
    ngay cả khi lỡ chạy 2 tiến trình cùng account), rồi mới ghi nốt các dòng và gửi lệnh. Chết giữa chừng chỉ để lại mục lục có mốc mà chưa có thẻ (vô hại), thẻ chỉ có group_id
    (vô hại: không có dòng status nào thì chưa tính là đã gửi) hoặc thẻ dở chỉ có L<n>_status=SENDING + group_id (đúng ca "chết sau mark_sending" mà
    event_listener.resolve_pending đã xử lý: UNRESOLVED + báo Discord). Thứ tự group_id -> status cố ý: thẻ có status mà không biết mình là tín hiệu nào thì không dựng lại được clientOrderId.
  * Không dùng MULTI/Lua: mỗi lệnh Redis tự nguyên tử, và sau khi tạo mọi thay đổi chỉ chạm các dòng của đúng 1 leg (nên 3 leg khớp/đóng cùng lúc không đè lên nhau).
  * KHÔNG xoá gì: mục lục và thẻ ở lại vĩnh viễn (đo thật: ≈ 424 B/thẻ, vài MB mỗi năm). Chỉ các lượt TRA (theo mã của sàn, khởi động, báo cáo) bị giới hạn: mỗi lần chỉ đọc
    `scan_depth` mục MỚI NHẤT của mỗi LIST — chi phí mỗi lần tra không tăng theo năm tháng. Chống trùng KHÔNG phụ thuộc cửa sổ này (has_sent đọc thẳng thẻ).
  * Không dùng SCAN/KEYS: tên các LIST suy ra từ danh sách (symbol, khung) của account trong config. Lệnh của một cặp đã bị gỡ khỏi config sẽ không còn được tra ra (chỉ
    ảnh hưởng sổ sách/báo cáo, không ảnh hưởng quyết định đặt lệnh — vị thế dựng lại từ sàn).
  * Kết nối sổ lệnh do engine/redis_connector.py (LedgerConnection) dựng và KHÔNG tự retry, timeout ngắn — lý do ghi ở docstring của file đó. File này không import redis.
"""

import functools
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional, Tuple

from configuration import ConfigurationError, StateRedisConfig, strategy_token
from engine.order_booking import leg_client_order_id
from engine.record.log import log_event
from engine.redis_connector import LedgerConnection, RedisConnectorError

_LOGGER = logging.getLogger(__name__)

STATUS_SENDING = "SENDING"
STATUS_ACCEPTED = "ACCEPTED"
STATUS_FILLED = "FILLED"
STATUS_REJECTED = "REJECTED"
STATUS_CANCELLED = "CANCELLED"
STATUS_EXPIRED = "EXPIRED"
STATUS_CLOSED = "CLOSED"
STATUS_UNRESOLVED = "UNRESOLVED"  # dở dang từ lần chạy trước, không đối chiếu được với server


@dataclass
class OrderRecord:
    client_order_id: str
    order_id: Optional[int]
    position_id: Optional[int]
    status: str
    symbol: str
    label: str
    risk_amount: float
    created_at: str
    updated_at: str
    group_id: Optional[str] = None  # id tín hiệu chung của các leg
    leg: Optional[int] = None  # 1..N trong nhóm


SCHEMA_VERSION = "3"  # ghi trong thẻ META; đổi cấu trúc key/field thì tăng số này để bản cũ từ chối chạy trên dữ liệu mới (1 = 1 thẻ cho mỗi LEG, tên OE10_*; 2 = 1 thẻ cho mỗi TÍN HIỆU, tên L_OE_*; 3 = thẻ META ghi `account_id` thay cho `ctid`)
_SCAN_CHUNK = 200  # tra theo mã của sàn: lật các thẻ mới nhất theo từng cụm này (mới nhất trước) để dừng sớm khi đã thấy thẻ cần tìm
_REPORT_CHUNK = 500  # quét cả cửa sổ (báo cáo, khôi phục lúc khởi động): mỗi pipeline tối đa chừng này lệnh

# clientOrderId của một leg = <chiến lược>:<khung>:<SYMBOL>:<giờ mở nến>:L<n>, vd combo:H1:US30:20261008T130000Z:L1. Phần giờ mở nến thật luôn là 20261008T130000Z; chấp nhận mọi chuỗi không
# khoảng trắng/dấu hai chấm để các id thử nghiệm ngắn gọn trong test vẫn dùng được (khi đó thẻ mang nguyên chuỗi đó làm mốc). Id không có hậu tố :L<n> thì không có chỗ trong sổ.
_ORDER_ID = re.compile(r"(?P<group>(?P<strategy>[^:\s]+):(?P<tf>[^:\s]+):(?P<symbol>[^:\s]+):(?P<stamp>[^:\s]+)):L(?P<leg>[1-9]\d?)")
_COMPACT_STAMP = re.compile(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z")
_LEG_STATUS_FIELD = re.compile(r"L(\d+)_status")
MAX_LEGS = 4  # số ô leg của một thẻ trong sổ (L1_status … L4_status) — giữ nguyên để không đổi cách đọc dữ liệu cũ; số chân cấu hình được (configuration.MAX_CONFIG_LEGS) nhỏ hơn
_SLOTS = tuple(range(1, MAX_LEGS + 1))  # số leg 1..MAX_LEGS


class StateStoreError(RedisConnectorError):
    """Sổ lệnh trên Redis không dùng được (mất kết nối, timeout, server từ chối ghi như hết bộ nhớ, sai kiểu key...).

    PHẢI là con của RedisConnectorError — xem docstring module: main.run/_loop chỉ cho loại lỗi này nổi lên để nối lại. Tách riêng khỏi lỗi của kết nối tín hiệu để main._alert_connection_problem báo đúng là "sổ lệnh" (STATE_STORE_DOWN)."""


class OrderAlreadyRecorded(Exception):
    """mark_sending gặp leg đã có trong thẻ (clientOrderId trùng) — lệnh này đã được ghi/gửi bởi tiến trình khác hoặc lần trước, KHÔNG được gửi nữa.
    Cố ý KHÔNG phải RedisConnectorError (đây là xung đột logic chứ không phải mất kết nối)."""


class UnsupportedOrderId(ValueError):
    """clientOrderId không có dạng `<chiến lược>:<khung>:<SYMBOL>:<giờ mở nến>:L<n>` (hoặc group_id/leg truyền kèm không khớp id) nên không biết ghi vào LIST/thẻ nào.

    Chỉ ném khi GHI (mark_sending), TRƯỚC khi lệnh được gửi: lệnh không có chỗ ghi sổ thì không được gửi (fail-closed, ồn ào — người vận hành thấy ngay trên Discord).
    Các hàm tra/cập nhật với id lạ chỉ trả "không có" như với mọi id chưa ghi."""


@dataclass(frozen=True)
class _Slot:
    """Chỗ của một clientOrderId trong sổ: LIST nào, thẻ nào, và cụm dòng L<n>_ nào của thẻ."""
    list_name: str
    entry: str  # mục trong LIST = giờ mở nến "2026-10-08 13:00:00"
    card: str  # tên HASH của thẻ = list_name + ":" + entry
    group: str  # id tín hiệu (clientOrderId bỏ hậu tố :L<n>)
    leg: int

    def field(self, name: str) -> str:
        return f"L{self.leg}_{name}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _stamp_text(stamp: str) -> str:
    """20261008T130000Z -> "2026-10-08 13:00:00" (cùng dạng DE đặt trong tên HASH của họ); chuỗi khác giữ nguyên."""
    match = _COMPACT_STAMP.fullmatch(stamp)
    return f"{match[1]}-{match[2]}-{match[3]} {match[4]}:{match[5]}:{match[6]}" if match else stamp


def ledger_list_name(orders_pattern: str, strategy: str, symbol: str, timeframe: str) -> str:
    """Tên LIST sổ lệnh của một (chiến lược, symbol, khung) theo mẫu `orders_pattern` của account — quy tắc DUY NHẤT: sổ ghi đúng tên này và
    `--print-channels` (main.print_channels) in đúng tên này."""
    token = strategy_token(strategy)
    return orders_pattern.format(STRATEGY=token, strategy=token.lower(), SYMBOL=symbol.upper(), symbol=symbol.lower(), TF=timeframe.upper(), tf=timeframe.lower())


def _guarded(method):
    """Mọi lỗi mạng/Redis trong 1 phương thức công khai (redis_connector đã đổi thành RedisConnectorError) -> StateStoreError, giữ nguyên lỗi gốc ở __cause__. Lỗi logic của chính lớp này đi qua nguyên vẹn."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except (StateStoreError, OrderAlreadyRecorded, UnsupportedOrderId, ConfigurationError):
            raise
        except RedisConnectorError as exc:
            raise StateStoreError(f"{method.__name__}: {exc}") from exc
    return wrapper


def _int_or_none(value: Optional[str]) -> Optional[int]:
    return int(value) if value not in (None, "") else None


def _leg_slots(card: Dict[str, str]) -> List[int]:
    """Các cụm L<n>_ có dòng status trong thẻ, theo số leg tăng dần."""
    return sorted(int(match[1]) for field in card if (match := _LEG_STATUS_FIELD.fullmatch(field)))


def _record(card: Dict[str, str], leg: int) -> Optional[OrderRecord]:
    """Một cụm L<leg>_ của thẻ -> OrderRecord. Thẻ dở (chỉ có status + group_id, do chết giữa 2 bước của mark_sending) vẫn đọc được: dòng thiếu = None.
    None nếu thẻ không biết mình là tín hiệu nào (không dựng được clientOrderId)."""
    group = card.get("group_id")
    if not group:
        return None
    p = f"L{leg}_"
    risk = card.get(p + "risk_amount")
    return OrderRecord(
        client_order_id=leg_client_order_id(group, leg),
        order_id=_int_or_none(card.get(p + "order_id")),
        position_id=_int_or_none(card.get(p + "position_id")),
        status=card.get(p + "status"),
        symbol=card.get("symbol"),
        label=card.get(p + "label"),
        risk_amount=float(risk) if risk not in (None, "") else None,
        created_at=card.get(p + "created_at"),
        updated_at=card.get(p + "updated_at"),
        group_id=group,
        leg=leg,
    )


class RedisStateStore:
    def __init__(self, connection: LedgerConnection, *, orders_pattern: str, meta_key: str,
                 pairs: Iterable[Tuple[str, str, str]] = (), scan_depth: int = 50, account_id: int = 0):
        """`orders_pattern`: mẫu tên LIST đã thay phần account, còn các chỗ trống {STRATEGY} {SYMBOL} {TF} (và bản chữ thường) — vd "L_OE_MC1_{STRATEGY}_{SYMBOL}_{TF}".
        `pairs`: (tên chiến lược trong clientOrderId, symbol, khung) mà account theo dõi — để biết có những LIST nào mà không cần SCAN.
        Không chạm mạng ở đây (kết nối kiểu lười) — lỗi kết nối chỉ xuất hiện ở lần gọi đầu, bên trong vòng nối lại của main.run."""
        self._conn = connection
        self._pattern = orders_pattern
        self._meta_key = meta_key
        self._scan_depth = scan_depth
        self._account_id = account_id
        self._pairs = list(pairs)

    @classmethod
    def connect(cls, config: StateRedisConfig, *, account_id: int, pairs: Iterable[Tuple[str, str, str]]) -> "RedisStateStore":
        connection = LedgerConnection.connect(config.host, config.port, config.db, config.password, socket_timeout_seconds=config.socket_timeout_seconds,
                                              health_check_interval_seconds=config.health_check_interval_seconds)
        return cls(connection, orders_pattern=config.orders_pattern, meta_key=config.meta_key,
                   pairs=pairs, scan_depth=config.scan_depth, account_id=account_id)

    # ----------------------------------------------------------------------------------------------
    # Tên key
    # ----------------------------------------------------------------------------------------------

    def _list_name(self, strategy: str, symbol: str, timeframe: str) -> str:
        return ledger_list_name(self._pattern, strategy, symbol, timeframe)

    def _lists(self) -> List[str]:
        """Các LIST của account (suy từ config, không SCAN). Tách riêng để test bộ cũ trên Redis giả có thể thay bằng 'mọi LIST đang có'."""
        return list(dict.fromkeys(self._list_name(*pair) for pair in self._pairs))

    def _slot(self, client_order_id: str) -> Optional[_Slot]:
        """Chỗ của clientOrderId (của một leg) trong sổ, hoặc None nếu id không đúng dạng (khi đó không thể đã được ghi)."""
        match = _ORDER_ID.fullmatch(client_order_id) if isinstance(client_order_id, str) else None
        if match is None:
            return None
        leg = int(match["leg"])
        if leg > MAX_LEGS:
            return None
        list_name = self._list_name(match["strategy"], match["symbol"], match["tf"])
        entry = _stamp_text(match["stamp"])
        return _Slot(list_name=list_name, entry=entry, card=f"{list_name}:{entry}", group=match["group"], leg=leg)

    # ----------------------------------------------------------------------------------------------
    # Chốt an toàn lúc khởi động
    # ----------------------------------------------------------------------------------------------

    @_guarded
    def check_ready(self, *, initialize: bool = False) -> bool:
        """Gọi MỖI lần main._run_once bắt đầu (qua _ensure_state_ready), TRƯỚC khi chạm cTrader. Trả True nếu vừa TẠO thẻ META (chỉ khi initialize=True, tức `--init-state`).

        Lỗi kết nối -> StateStoreError (main.run nối lại, báo Discord 1 lần). Sai cấu hình -> ConfigurationError (main.run dừng hẳn, không thử lại): thiếu thẻ META ở lần chạy
        thường nghĩa là sổ trống hoặc bị xoá/khôi phục bản cũ — chạy tiếp là không có chống trùng; schema/account_id lạ nghĩa là cấu hình nhầm tiền tố giữa các account."""
        meta = self._conn.hash_all(self._meta_key)
        account_id = str(self._account_id)
        if not meta:
            if not initialize:
                raise ConfigurationError(
                    f"the order ledger on Redis has no META card ({self._meta_key}): it is empty or was wiped, and trading on an empty ledger would lose the duplicate "
                    f"protection. If this is the first run for this account, run `main.py --init-state` once."
                )
            self._conn.hash_set(self._meta_key, {"schema": SCHEMA_VERSION, "account_id": account_id, "created_at": _now()})
            log_event(_LOGGER, "INFO", "STATE_META_CREATED", "NONE", component="state", meta_key=self._meta_key, schema=SCHEMA_VERSION, account_id=account_id)
            return True
        if meta.get("schema") != SCHEMA_VERSION:
            raise ConfigurationError(f"{self._meta_key}: schema {meta.get('schema')!r}, this build expects {SCHEMA_VERSION!r}")
        if meta.get("account_id") != account_id:
            raise ConfigurationError(
                f"{self._meta_key}: the ledger belongs to account {meta.get('account_id')!r}, this account is {account_id} — two accounts are pointing at the same keys (check state_redis.keys)"
            )
        return False

    @_guarded
    def ping(self) -> None:
        """Sổ còn sống không? main._loop gọi định kỳ cả khi không có việc, để sự cố báo SỚM — không phải đợi tới tín hiệu/sự kiện kế tiếp (có thể hàng giờ sau)."""
        self._conn.ping()

    # ----------------------------------------------------------------------------------------------
    # Chống trùng
    # ----------------------------------------------------------------------------------------------

    @_guarded
    def has_sent(self, client_order_id: str) -> bool:
        slot = self._slot(client_order_id)
        return slot is not None and self._conn.hash_has(slot.card, slot.field("status"))

    # ----------------------------------------------------------------------------------------------
    # Vòng đời lệnh
    # ----------------------------------------------------------------------------------------------

    @_guarded
    def mark_sending(self, client_order_id: str, symbol: str, label: str, risk_amount: float,
                     group_id: Optional[str] = None, leg: Optional[int] = None) -> None:
        slot = self._slot(client_order_id)
        if slot is None:
            raise UnsupportedOrderId(
                f"clientOrderId {client_order_id!r} is not of the form <strategy>:<timeframe>:<SYMBOL>:<bar open time>:L<n> (n = 1..{MAX_LEGS}): there is no place for it in the ledger, "
                f"so it must not be sent"
            )
        if (group_id is not None and group_id != slot.group) or (leg is not None and leg != slot.leg):
            raise UnsupportedOrderId(f"group_id={group_id!r} leg={leg!r} do not match clientOrderId {client_order_id!r} (expected group {slot.group!r}, leg {slot.leg})")
        is_new_card = not self._conn.key_exists(slot.card)
        # 1 lượt mạng: (thẻ mới) mốc vào mục lục, group_id vào thẻ, rồi GIÀNH leg. HSETNX là chỗ DUY NHẤT quyết định ai được gửi lệnh này.
        claimed = self._conn.claim_field(slot.card, slot.field("status"), STATUS_SENDING, also_set={"group_id": slot.group},
                                         index_list=slot.list_name if is_new_card else None, index_entry=slot.entry if is_new_card else None)
        if not claimed:
            raise OrderAlreadyRecorded(f"{client_order_id} is already in the order card ({slot.card}) — it must not be recorded or sent again")
        now = _now()
        self._conn.hash_set(slot.card, {
            "symbol": symbol,
            slot.field("label"): label, slot.field("risk_amount"): float(risk_amount), slot.field("net_profit"): 0,
            slot.field("created_at"): now, slot.field("updated_at"): now,
        })

    @_guarded
    def mark_accepted(self, client_order_id: str, order_id: int) -> None:
        self._update(client_order_id, {"status": STATUS_ACCEPTED, "order_id": order_id})

    @_guarded
    def mark_rejected(self, client_order_id: str) -> None:
        self._update(client_order_id, {"status": STATUS_REJECTED})

    @_guarded
    def mark_unresolved(self, client_order_id: str) -> None:
        """Chốt sổ 1 record không đối chiếu được (xem event_listener.resolve_pending). Có trạng thái riêng để nó không bị coi là "đang chờ" ở mọi lần khởi động sau — nhưng has_sent()
        vẫn trả True nên clientOrderId đó vĩnh viễn không bị gửi lại."""
        self._update(client_order_id, {"status": STATUS_UNRESOLVED})

    @_guarded
    def mark_filled(self, order_id: int, position_id: int) -> None:
        self._update_found("order_id", order_id, {"status": STATUS_FILLED, "position_id": position_id})

    @_guarded
    def mark_cancelled(self, order_id: int) -> None:
        self._update_found("order_id", order_id, {"status": STATUS_CANCELLED})

    @_guarded
    def mark_expired(self, order_id: int) -> None:
        self._update_found("order_id", order_id, {"status": STATUS_EXPIRED})

    @_guarded
    def mark_closed(self, position_id: int) -> None:
        self._update_found("position_id", position_id, {"status": STATUS_CLOSED})

    def _write_leg(self, card: str, leg: int, fields: Dict[str, object]) -> None:
        self._conn.hash_set(card, {**{f"L{leg}_{name}": value for name, value in fields.items()}, f"L{leg}_updated_at": _now()})

    def _update(self, client_order_id: str, fields: Dict[str, object]) -> None:
        """Như UPDATE ... WHERE client_order_id=?: leg chưa có trong sổ thì KHÔNG làm gì (HSET một mình sẽ tạo ra "dòng ma" — thẻ có L2_status mà không ai giành)."""
        slot = self._slot(client_order_id)
        if slot is not None and self._conn.hash_has(slot.card, slot.field("status")):
            self._write_leg(slot.card, slot.leg, fields)

    def _update_found(self, field: str, value: int, fields: Dict[str, object]) -> None:
        found = self._find(field, value)
        if found is not None:
            self._write_leg(found[0], found[1], fields)

    # ----------------------------------------------------------------------------------------------
    # Tra cứu
    # ----------------------------------------------------------------------------------------------

    def _window(self) -> List[Tuple[str, str]]:
        """[(LIST, mục)] của `scan_depth` mục MỚI NHẤT mỗi LIST, bỏ trùng, MỚI NHẤT TRƯỚC (giờ mở nến là chuỗi "YYYY-MM-DD HH:MM:SS" nên so sánh chuỗi = so sánh thời gian)."""
        names = self._lists()
        window = {(name, entry) for name, entries in zip(names, self._conn.list_tails(names, self._scan_depth)) for entry in entries}  # RPUSH: mốc mới nhất ở CUỐI list
        return sorted(window, key=lambda item: (item[1], item[0]), reverse=True)

    def _find(self, field: str, value: int) -> Optional[Tuple[str, int]]:
        """(thẻ, số leg) của lệnh/vị thế có `field` (order_id | position_id) == value, hoặc None. Lật thẻ MỚI NHẤT trước theo cụm _SCAN_CHUNK, mỗi cụm 1 pipeline, dừng khi thấy."""
        wanted = str(value)
        window = self._window()
        names = [f"L{n}_{field}" for n in _SLOTS]
        for start in range(0, len(window), _SCAN_CHUNK):
            chunk = window[start:start + _SCAN_CHUNK]
            rows = self._conn.hashes_fields([f"{list_name}:{entry}" for list_name, entry in chunk], names)
            for (list_name, entry), values in zip(chunk, rows):
                for leg, found in zip(_SLOTS, values):
                    if found == wanted:
                        return f"{list_name}:{entry}", leg
        return None

    def _cards(self) -> List[Tuple[str, Dict[str, str]]]:
        """[(tên thẻ, nội dung)] của MỌI thẻ trong cửa sổ, CŨ -> MỚI; mục lục có mốc mà chưa có thẻ (chết giữa chừng) bị bỏ qua. Cho khôi phục lúc khởi động và báo cáo định kỳ."""
        window = list(reversed(self._window()))
        cards: List[Tuple[str, Dict[str, str]]] = []
        for start in range(0, len(window), _REPORT_CHUNK):
            chunk = window[start:start + _REPORT_CHUNK]
            rows = self._conn.hashes_all([f"{list_name}:{entry}" for list_name, entry in chunk])
            cards += [(f"{list_name}:{entry}", card) for (list_name, entry), card in zip(chunk, rows) if card]
        return cards

    def _records(self) -> List[OrderRecord]:
        """MỌI leg trong cửa sổ, CŨ -> MỚI (trong 1 thẻ: leg tăng dần)."""
        records: List[OrderRecord] = []
        for name, card in self._cards():
            for leg in _leg_slots(card):
                record = _record(card, leg)
                if record is None:
                    log_event(_LOGGER, "WARNING", "STATE_CARD_WITHOUT_GROUP", "MEDIUM", component="state", card=name, leg=leg)
                else:
                    records.append(record)
        return records

    def _load(self, found: Optional[Tuple[str, int]]) -> Optional[OrderRecord]:
        if found is None:
            return None
        return _record(self._conn.hash_all(found[0]), found[1])

    @_guarded
    def get_by_order_id(self, order_id: int) -> Optional[OrderRecord]:
        return self._load(self._find("order_id", order_id))

    @_guarded
    def get_by_position_id(self, position_id: int) -> Optional[OrderRecord]:
        return self._load(self._find("position_id", position_id))

    def _group_values(self, group_id: str, field: str) -> List[Optional[str]]:
        slot = self._slot(leg_client_order_id(group_id, 1))  # mọi leg của một tín hiệu nằm chung một thẻ: lấy tên thẻ qua leg 1
        if slot is None:
            return []
        return self._conn.hash_fields(slot.card, [f"L{n}_{field}" for n in _SLOTS])

    @_guarded
    def group_status_counts(self, group_id: str) -> Dict[str, int]:
        """{trạng thái: số leg} của 1 nhóm — listener dùng để biết "còn leg nào chờ/mở không" và để chốt tổng kết khi leg cuối đóng."""
        counts: Dict[str, int] = {}
        for status in self._group_values(group_id, "status"):
            if status is not None:
                counts[status] = counts.get(status, 0) + 1
        return counts

    @_guarded
    def group_net_profit(self, group_id: str) -> float:
        return sum(float(value) for value in self._group_values(group_id, "net_profit") if value is not None)

    # ----------------------------------------------------------------------------------------------
    # Lãi/lỗ
    # ----------------------------------------------------------------------------------------------

    @_guarded
    def accumulate_net_profit(self, position_id: int, net_profit_delta: float) -> None:
        """CỘNG DỒN (không ghi đè) — 1 position có thể đóng qua NHIỀU deal khớp từng phần, mỗi deal có lãi/lỗ riêng. HINCRBYFLOAT cộng ngay
        trên server nên không có chuyện đọc-sửa-ghi lệch nhau; vì không lặp-an-toàn nên client này cố ý không tự retry."""
        found = self._find("position_id", position_id)
        if found is None:
            return
        card, leg = found
        self._conn.hash_add_float(card, f"L{leg}_net_profit", float(net_profit_delta), also_set={f"L{leg}_updated_at": _now()})

    @_guarded
    def get_net_profit(self, position_id: int) -> float:
        found = self._find("position_id", position_id)
        if found is None:
            return 0.0
        value = self._conn.hash_field(found[0], f"L{found[1]}_net_profit")
        return float(value) if value not in (None, "") else 0.0

    # ----------------------------------------------------------------------------------------------
    # Khởi động và báo cáo
    # ----------------------------------------------------------------------------------------------

    @_guarded
    def pending_since_last_run(self) -> List[OrderRecord]:
        """Leg còn SENDING/ACCEPTED lúc khởi động — lần chạy trước bị ngắt giữa chừng, cần đối chiếu ProtoOAReconcileReq trước khi làm gì tiếp, không suy đoán."""
        return [r for r in self._records() if r.status in (STATUS_SENDING, STATUS_ACCEPTED)]

    @_guarded
    def unresolved_with_order_id(self) -> List[OrderRecord]:
        """Leg đã chốt UNRESOLVED nhưng CÓ orderId — vẫn tra được lịch sử lệnh trên server để khôi phục ở lần khởi động sau."""
        return [r for r in self._records() if r.status == STATUS_UNRESOLVED and r.order_id is not None]

    @_guarded
    def filled_records(self) -> List[OrderRecord]:
        """Leg đang FILLED (vị thế đang mở theo sổ) — lúc khởi động/nối lại, vị thế không còn trên sàn là đã đóng lúc OE không nghe."""
        return [r for r in self._records() if r.status == STATUS_FILLED]

    @_guarded
    def count_by_status_since(self, since_iso: str) -> dict:
        """Đếm số leg theo trạng thái, chỉ tính leg cập nhật từ `since_iso` trở đi (so sánh chuỗi ISO UTC như SQL) — nguồn số liệu báo cáo định kỳ."""
        counts: Dict[str, int] = {}
        for record in self._records():
            if record.status is not None and record.updated_at is not None and record.updated_at >= since_iso:
                counts[record.status] = counts.get(record.status, 0) + 1
        return counts

    @_guarded
    def sum_net_profit_since(self, since_iso: str) -> float:
        """Tổng lãi/lỗ THẬT của các position đã đóng HOÀN TOÀN (CLOSED) trong kỳ."""
        total = 0.0
        for _, card in self._cards():
            for leg in _leg_slots(card):
                updated_at, net_profit = card.get(f"L{leg}_updated_at"), card.get(f"L{leg}_net_profit")
                if card.get(f"L{leg}_status") == STATUS_CLOSED and updated_at is not None and updated_at >= since_iso and net_profit not in (None, ""):
                    total += float(net_profit)
        return total

    def close(self) -> None:
        self._conn.close()
