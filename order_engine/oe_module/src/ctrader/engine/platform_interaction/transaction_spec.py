"""Quy cách giao dịch của từng mã và giá thị trường: hỏi cTrader, rồi áp quy cách đó.

Việc duy nhất: hỏi cTrader về thị trường và áp quy cách mã giao dịch — hai lớp, mỗi lớp một nửa:
  `Market`          HỎI cTrader về thị trường: quy cách từng mã giao dịch (số lẻ, khối lượng tối thiểu/bước/tối đa, lịch giao dịch, ngày nghỉ; kèm điền bảng tên mã `SymbolIndex`), giá bid mới nhất đã nhận,
                    chuỗi mã cần đi qua để đổi giữa hai loại tiền (kèm đăng ký nhận giá cho từng chặng), tỷ giá quy đổi sống tính từ chuỗi đó, và từ đó LỖ CỦA MỘT ĐƠN VỊ KHỐI LƯỢNG khi giá đi tới SL
                    (`loss_per_volume`). Mọi thứ liên quan tới GIÁ (đăng ký nhận giá, chờ giá đầu tiên, đổi thang, quy đổi tiền) là việc của lớp này. Tiền gốc của tài khoản do cổng đưa vào dưới dạng một con số.
  `SymbolConverter` GIỮ quy cách các mã OE giao dịch và áp luật theo quy cách đó: làm tròn giá, khối lượng hợp lệ lớn nhất không vượt khối lượng cho trước, mã có đang giao dịch được không (chế độ giao dịch,
                    lịch, ngày nghỉ). Lớp này KHÔNG cầm đường truyền: quy cách được đưa vào từ `Market`.
Không làm: quyết định giao dịch (vào lệnh nào, rủi ro bao nhiêu, làm tròn lên hay xuống), đặt lệnh, hỏi số dư và thông tin tài khoản (account_status.py), dịch dạng dây (event_transformation.py).

Giá (tick): cổng connector.py chỉ GIỮ giá thô mới nhất theo symbolId; HIỂU giá là việc ở đây. Ranh giới: cổng giữ cơ chế, `Market` giữ ý nghĩa. Vì thế `Market` vẫn chờ tin giá qua `wait_for` của cổng
(tin giá là thông báo, không phải phản hồi của một yêu cầu nên không đi qua `ask`).

symbolId KHÔNG portable giữa broker — quy cách build lại từ đầu mỗi lần connect, không hard-code.

Quy đổi tỷ giá theo ĐÚNG hướng dẫn chính thức (help.ctrader.com/open-api/symbol-rate-conversion/):
lấy "conversion chain" CHỈ 1 LẦN rồi cache lại — tài liệu cảnh báo rõ gọi lại mỗi lần cần tính có thể phải gửi
request này "vài lần mỗi giây". Giá SỐNG (bid/ask) thì luôn lấy mới — cái được cache là "cần đi qua symbol nào", không phải giá.
"""

import logging
import math
import os
import sys
import time
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from typing import Dict, Iterable, List, Optional, Tuple
from zoneinfo import ZoneInfo

_PROTO_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "proto", "generated")
if _PROTO_DIR not in sys.path:
    sys.path.insert(0, _PROTO_DIR)

import OpenApiMessages_pb2 as messages  # noqa: E402

from engine.platform_interaction.data_types import VOLUME_SCALE, ConversionLeg, Holiday, SymbolIndex, SymbolSpec, price_from_wire
from engine.platform_interaction.event_transformation import spec_from_wire
from engine.record.log import log_event

_LOGGER = logging.getLogger(__name__)

_FLOOR_EPSILON = 1e-6  # đơn vị wire (= 1e-8 unit): chỉ chặn sai số dấu phẩy động khi làm tròn XUỐNG


class NoConversionPathFound(Exception):
    """cTrader trả về chain rỗng — broker không có đường quy đổi nào giữa 2 loại tiền này."""


class Market:
    """Các câu hỏi về thị trường của MỘT tài khoản cTrader, gửi qua đường truyền `link`. `index` là bảng tên mã (dữ liệu thuần) mà `symbol_specs` điền."""

    def __init__(self, link, ctid_trader_account_id: int, index: SymbolIndex):
        self._link = link
        self._ctid = ctid_trader_account_id
        self._index = index
        self._deposit_asset_id: Optional[int] = None
        self._conversion_chains: Dict[Tuple[int, int], List[ConversionLeg]] = {}

    def use_deposit_asset(self, asset_id: int) -> None:
        """Cổng đưa tiền gốc của tài khoản vào (một con số, không đổi giữa phiên) để `loss_per_volume` biết đổi tiền về đâu."""
        self._deposit_asset_id = asset_id

    def symbol_specs(self, names: Iterable[str]) -> Dict[str, SymbolSpec]:
        """Tra symbolId theo tên broker rồi lấy đầy đủ quy cách; khoá kết quả là tên broker. ValueError nếu có tên không có trên account này. Cũng điền bảng tên mã `SymbolIndex` từ danh sách ĐẦY ĐỦ mã của tài khoản."""
        symbol_names = set(names)
        light_req = messages.ProtoOASymbolsListReq()
        light_req.ctidTraderAccountId = self._ctid
        light_res = self._link.ask(light_req, messages.ProtoOASymbolsListRes)
        self._index.fill({light.symbolId: light.symbolName for light in light_res.symbol})

        name_to_light = {light.symbolName: light for light in light_res.symbol if light.symbolName in symbol_names}
        missing = symbol_names - set(name_to_light)
        if missing:
            raise ValueError(f"Symbol(s) not found on this account: {missing}")

        by_id_req = messages.ProtoOASymbolByIdReq()
        by_id_req.ctidTraderAccountId = self._ctid
        by_id_req.symbolId.extend(light.symbolId for light in name_to_light.values())
        by_id_res = self._link.ask(by_id_req, messages.ProtoOASymbolByIdRes)

        id_to_name = {light.symbolId: name for name, light in name_to_light.items()}
        specs = {}
        for full in by_id_res.symbol:
            name = id_to_name[full.symbolId]
            specs[name] = spec_from_wire(full, name_to_light[name].quoteAssetId, name)
        return specs

    def symbol_spec(self, name: str) -> SymbolSpec:
        """Hỏi lại quy cách một mã (khi cTrader báo "symbol đã đổi" — tin đó không kèm nội dung — và cho mỗi tín hiệu). `quote_asset_id` = None: field đó chỉ có ở danh sách nhẹ (SymbolConverter.refresh giữ lại bản cũ).
        ValueError nếu tài khoản không còn mã đó."""
        try:
            symbol_id = self._index.id_of(name)
        except KeyError:
            raise ValueError(f"Symbol not found on this account: {name}") from None
        by_id_req = messages.ProtoOASymbolByIdReq()
        by_id_req.ctidTraderAccountId = self._ctid
        by_id_req.symbolId.append(symbol_id)
        by_id_res = self._link.ask(by_id_req, messages.ProtoOASymbolByIdRes)
        if not by_id_res.symbol:
            raise ValueError(f"Symbol not found on this account: {name}")
        return spec_from_wire(by_id_res.symbol[0], None, name)

    def quote(self, name: str) -> None:
        """cTrader không đưa giá của mã giao dịch cho lõi (lệnh MARKET dùng SL/TP tương đối, giờ giao dịch lấy từ lịch của mã): luôn None. Chỉ giá các mã dùng để quy đổi tiền được giữ (xem latest_bid)."""
        return None

    def loss_per_volume(self, spec: SymbolSpec, side: int, entry_price: Optional[float], stop_distance: float) -> Tuple[float, ...]:
        """Lỗ (tiền tài khoản) của MỘT đơn vị khối lượng (1/100 unit) khi giá đi `stop_distance` (đơn vị giá) ngược chiều vị thế — các phép đo ĐỘC LẬP để lõi đối chiếu; cTrader chỉ có một: số pip của khoảng
        giá nhân giá trị 1 pip cho 1 unit (pip_size × tỷ giá quy đổi từ tiền yết giá về tiền gốc, đúng định nghĩa Symbol.PipValue của cAlgo) chia VOLUME_SCALE. `side` và `entry_price` không dùng tới:
        khoảng giá một mình đã đủ để tính lỗ. Quy đổi theo chuỗi mã 1 lần cho mỗi cặp tiền (ensure_conversion_chain); NoConversionPathFound nếu broker không có đường quy đổi."""
        deposit_asset_id = self._deposit_asset_id
        if deposit_asset_id is None:
            raise RuntimeError("use_deposit_asset() was not called at sign-in")
        if spec.quote_asset_id != deposit_asset_id:
            self.ensure_conversion_chain(spec.quote_asset_id, deposit_asset_id)
        conversion_rate = self.get_live_conversion_rate(spec.quote_asset_id, deposit_asset_id)
        log_event(_LOGGER, "INFO", "FX_CONVERSION_APPLIED", "NONE", component="converter", symbol=spec.name, quote_asset=spec.quote_asset_id,
                  account_asset=deposit_asset_id, factor=conversion_rate)
        pip_value = spec.pip_size * conversion_rate
        return ((stop_distance / spec.pip_size) * pip_value / VOLUME_SCALE,)

    def conversion_chain(self, from_asset_id: int, to_asset_id: int) -> List[ConversionLeg]:
        """Chuỗi mã cần đi qua để đổi giữa 2 loại tiền, và đăng ký nhận giá (chờ có giá mua đầu tiên) cho từng chặng chưa có giá. NoConversionPathFound nếu broker không có đường quy đổi."""
        req = messages.ProtoOASymbolsForConversionReq()
        req.ctidTraderAccountId = self._ctid
        req.firstAssetId = from_asset_id
        req.lastAssetId = to_asset_id
        res = self._link.ask(req, messages.ProtoOASymbolsForConversionRes)

        if len(res.symbol) == 0:
            raise NoConversionPathFound(f"No conversion path from asset {from_asset_id} to {to_asset_id}")

        chain = [ConversionLeg(s.symbolId, s.baseAssetId, s.quoteAssetId) for s in res.symbol]
        for leg in chain:
            if self._link.get_latest_spot(leg.symbol_id) is not None:
                continue
            subscribe_req = messages.ProtoOASubscribeSpotsReq()
            subscribe_req.ctidTraderAccountId = self._ctid
            subscribe_req.symbolId.append(leg.symbol_id)
            self._link.send(subscribe_req)
            self._wait_until_spot_available(leg.symbol_id)
        return chain

    def latest_bid(self, symbol_id: int) -> Optional[float]:
        """Giá mua (bid) mới nhất đã nhận cho mã này, hoặc None nếu chưa có. Luôn mới bất kể lúc nhận tin code đang bận chờ việc khác (Connection ghi nhận ngay lúc bóc tin).
        bid là field OPTIONAL của proto — chưa có bid thì None (không phải 0)."""
        raw = self._link.get_latest_spot(symbol_id)
        bid_raw = raw[0] if raw is not None else None
        return price_from_wire(bid_raw) if bid_raw else None

    def _wait_until_spot_available(self, symbol_id: int, timeout_seconds: float = 15.0) -> None:
        """Tài liệu chính thức xác nhận: "After successful subscription you'll receive technical ProtoOASpotEvent with latest price" — chờ đúng event đầu tiên của mã này.

        Bắt buộc đi qua wait_for() chứ KHÔNG tự gọi receive() rồi bỏ kết quả: receive() có thể trả ra message đang nằm trong hàng đợi hoãn (vd ORDER_FILLED), bỏ đi là mất
        vĩnh viễn. Chờ tới khi có BID (thứ quy đổi dùng), không chỉ "có event": event có thể chỉ mang ask (bid/ask đều optional)."""
        deadline = time.monotonic() + timeout_seconds
        while True:
            if self.latest_bid(symbol_id) is not None:
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"No bid received for symbolId={symbol_id} within {timeout_seconds}s")
            self._link.wait_for(
                messages.ProtoOASpotEvent,
                predicate=lambda incoming: incoming.message.symbolId == symbol_id,
                timeout_seconds=remaining,
            )

    def ensure_conversion_chain(self, from_asset_id: int, to_asset_id: int) -> None:
        """Gọi 1 lần cho mỗi cặp (from, to) cần dùng — đúng khuyến nghị chính thức: lấy chain 1 lần
        lúc đầu, không lấy lại mỗi lần tính tỷ giá. Giá SỐNG của từng chặng không cache ở đây —
        luôn đọc trực tiếp qua latest_bid()."""
        key = (from_asset_id, to_asset_id)
        if key in self._conversion_chains:
            return
        chain = self.conversion_chain(from_asset_id, to_asset_id)  # NoConversionPathFound nếu broker không có đường quy đổi
        self._conversion_chains[key] = chain
        log_event(_LOGGER, "INFO", "CONVERSION_CHAIN_RESOLVED", "NONE", component="converter",
                  from_asset=from_asset_id, to_asset=to_asset_id, hops=len(chain))

    def get_live_conversion_rate(self, from_asset_id: int, to_asset_id: int) -> float:
        """Thuật toán CHÍNH THỨC, dịch nguyên từ ví dụ C# tại
        help.ctrader.com/open-api/symbol-rate-conversion/: duyệt từng chặng trong chain, base asset
        khớp asset hiện tại thì NHÂN giá, ngược lại thì CHIA — không phải tự nghĩ ra. Đọc giá trực
        tiếp từ latest_bid() mỗi lần gọi — luôn là giá mới nhất nhận được, kể cả khi nó tới đúng
        lúc nơi khác đang chờ một message hoàn toàn khác."""
        if from_asset_id == to_asset_id:
            return 1.0
        chain = self._conversion_chains.get((from_asset_id, to_asset_id))
        if chain is None:
            raise RuntimeError(
                f"ensure_conversion_chain({from_asset_id}, {to_asset_id}) was not called before use"
            )
        rate = 1.0
        current_asset = from_asset_id
        for leg in chain:
            bid = self.latest_bid(leg.symbol_id)
            # Chưa có giá bid (field optional) -> báo lỗi rõ ràng thay vì chia cho 0 hay tính sai khối lượng.
            if not bid:
                raise RuntimeError(f"No valid bid yet for symbolId={leg.symbol_id} — cannot convert rate")
            if leg.base_asset_id == current_asset:
                rate *= bid
                current_asset = leg.quote_asset_id
            else:
                rate *= 1.0 / bid
                current_asset = leg.base_asset_id
        return rate


def _is_within_holiday(holiday: Holiday, now_utc: datetime) -> bool:
    local = now_utc.astimezone(ZoneInfo(holiday.time_zone))
    holiday_date = date(1970, 1, 1) + timedelta(days=holiday.date_days)
    if holiday.is_recurring:
        same_day = (local.month, local.day) == (holiday_date.month, holiday_date.day)
    else:
        same_day = local.date() == holiday_date
    if not same_day:
        return False
    if holiday.start_second is None or holiday.end_second is None:
        return True  # không khai giờ cụ thể = nghỉ trọn ngày
    second_of_day = local.hour * 3600 + local.minute * 60 + local.second
    return holiday.start_second <= second_of_day < holiday.end_second


class SymbolConverter:
    """Sổ quy cách các mã OE giao dịch (nạp một lần lúc khởi động) và các phép tính theo quy cách đó. Không cầm đường truyền: quy cách do `Market` hỏi rồi đưa vào."""

    def __init__(self):
        self._symbols: Dict[str, SymbolSpec] = {}

    def load(self, specs: Dict[str, SymbolSpec]) -> None:
        """Gọi 1 lần lúc khởi động với quy cách các mã OE giao dịch, KHOÁ theo tên broker — đúng thứ `Market.symbol_specs` trả về. Tập symbol được load luôn đúng bằng
        mọi tên broker mà nơi gọi đã hỏi."""
        self._symbols.update(specs)
        log_event(_LOGGER, "INFO", "SYMBOLS_LOADED", "NONE", component="converter",
                  symbol_count=len(self._symbols), symbols=",".join(sorted(self._symbols)))

    def refresh(self, spec: SymbolSpec) -> None:
        """Gọi khi nhận thông báo "symbol đã đổi" — tin chỉ báo "symbol này đã đổi", không kèm nội dung gì, nên nơi gọi tự hỏi lại quy cách (`Market.symbol_spec`; chỉ cần hỏi khi
        `find` có mã đó) rồi đưa vào đây. Khớp theo tên; bỏ qua symbol không thuộc OE."""
        old = self._symbols.get(spec.name)
        if old is None:
            return
        # quote_asset_id chỉ có ở danh sách nhẹ, không có khi tra lại một mã — giữ lại từ bản cũ.
        self._symbols[spec.name] = replace(spec, quote_asset_id=old.quote_asset_id)
        log_event(_LOGGER, "INFO", "SYMBOL_REFRESHED", "NONE", component="converter", symbol=spec.name)

    def get(self, symbol_name: str) -> SymbolSpec:
        return self._symbols[symbol_name]

    def find(self, symbol_name: Optional[str]) -> Optional[SymbolSpec]:
        """Như get() nhưng trả None thay vì raise — cho nơi có thể nhận tin của symbol mà OE không hề load
        (lệnh tay của người dùng, chiến lược khác trên cùng account). Ở đó raise sẽ làm sập cả tiến trình đang chạy 24/7."""
        return self._symbols.get(symbol_name)

    def stops_problem(self, symbol_name: str, sl_distance: float, quote) -> Optional[str]:
        """Luôn None: lệnh MARKET của cTrader gửi SL/TP dạng KHOẢNG CÁCH tương đối từ giá khớp (relativeStopLoss) và chính server kiểm mức tối thiểu (TRADING_BAD_STOPS / PROTECTION_IS_TOO_CLOSE_TO_MARKET).
        Từ 2026-11-29 không một lệnh cTrader nào của 7 tài khoản bị từ chối vì khoảng SL/TP; phía MT5 mới có luật máy phải tự kiểm (xem transaction_spec của MT5)."""
        return None

    def unavailable_reason(self, symbol_name: str, quote, now: float, side: Optional[int] = None, entry_price: Optional[float] = None) -> Optional[str]:
        """None nếu symbol đang giao dịch được; ngược lại trả lý do (để log rồi bỏ qua tín hiệu). `now` là epoch giây hiện tại. `quote`, `side`, `entry_price` (giá đặt trước của lệnh STOP) cTrader
        không dùng tới: giờ giao dịch lấy hết từ quy cách mã, và sàn tự kiểm giá đặt trước.

        Open API KHÔNG có RPC kiểu "symbol này giao dịch được không" (khác cAlgo có
        Symbol.MarketHours.IsOpened()) — phải tự tính từ 3 field của quy cách mã: `tradingMode`,
        `schedule` (giây kể từ CHỦ NHẬT 00:00 theo `scheduleTimeZone`, proto dòng 197-198) và
        `holiday` (`holidayDate` = số ngày kể từ 1/1/1970, proto dòng 698).
        """
        info = self.get(symbol_name)
        if info.trading_mode != "ENABLED":
            return f"trading_mode={info.trading_mode}"
        if not info.schedule_time_zone:
            # Broker không khai timezone -> không có căn cứ tính giờ. Cho qua thay vì đoán bừa rồi
            # chặn nhầm mọi tín hiệu; server vẫn là chốt chặn cuối nếu thị trường thật sự đóng.
            return None

        now = datetime.fromtimestamp(now, tz=timezone.utc)
        local = now.astimezone(ZoneInfo(info.schedule_time_zone))
        second_of_week = (
            ((local.weekday() + 1) % 7) * 86400 + local.hour * 3600 + local.minute * 60 + local.second
        )
        if not any(start <= second_of_week < end for start, end in info.schedule):
            return "outside_symbol_trading_hours"

        for holiday in info.holidays:
            if _is_within_holiday(holiday, now):
                return f"holiday_{holiday.name}"
        return None

    def round_price(self, symbol_name: str, price: float) -> float:
        """Server từ chối chứ không tự làm tròn — bắt buộc làm trước khi gửi (xác nhận qua lỗi thật
        đã ghi nhận: "has more digits than symbol allows")."""
        return round(price, self.get(symbol_name).digits)

    def largest_valid_volume(self, symbol_name: str, volume: float) -> int:
        """Khối lượng THÔ (cùng đơn vị với min/max/step của mã: "0.01 of a unit") -> giá trị `volume` hợp lệ LỚN NHẤT không vượt nó, hoặc 0 nếu không có volume hợp lệ nào nhỏ hơn hay bằng nó (ngay cả mức tối thiểu cũng vượt).

        Luật nền tảng: mọi field volume là "0.01 of a unit" (VOLUME_SCALE = 100), KHÔNG dính tới `lotSize` (`lotSize` — "Lot size of the Symbol (in cents)" — chỉ dùng khi quy đổi từ LOT). Volume hợp lệ
        là `minVolume` + một số nguyên lần `stepVolume`, không quá `maxVolume`. Hàm chỉ áp luật đó — nó KHÔNG chọn chính sách: nơi gọi tự quyết định làm gì với kết quả 0 và vì sao
        cần "lớn nhất không vượt" thay vì "gần nhất" (xem position_sizing.py).

        `_FLOOR_EPSILON` chỉ để sai số dấu phẩy động (28.999999999999996 thay vì 29) không làm mất 1 đơn vị.
        """
        info = self.get(symbol_name)
        raw_volume = math.floor(volume + _FLOOR_EPSILON)
        if raw_volume < info.min_volume:
            return 0
        capped = min(raw_volume, info.max_volume)
        steps = (capped - info.min_volume) // info.step_volume
        return int(info.min_volume + steps * info.step_volume)
