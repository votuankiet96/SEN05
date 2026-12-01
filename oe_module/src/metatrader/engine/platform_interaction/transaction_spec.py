"""Quy cách giao dịch của từng mã và giá thị trường: hỏi broker, rồi áp quy cách đó.

Việc duy nhất: hỏi MetaTrader 5 về thị trường và áp quy cách mã giao dịch — hai lớp, mỗi lớp một nửa:
  `Market`          HỎI broker về thị trường: quy cách từng mã (số lẻ, tick, khối lượng tối thiểu/bước/tối đa, chế độ giao dịch), giá bid/ask mới nhất, và lỗ của MỘT ĐƠN VỊ KHỐI LƯỢNG (1 lot) khi giá đi
                    một khoảng tới SL — bằng 2 cách ĐỘC LẬP (hỏi broker `order_profit`; công thức tick value) để position_sizing đối chiếu.
  `SymbolConverter` GIỮ quy cách các mã OE giao dịch và áp luật theo quy cách đó: làm tròn giá theo tick size, khối lượng hợp lệ lớn nhất không vượt số lot cho trước, mã có đang giao dịch được không
                    (chế độ giao dịch, tuổi của quote), giá vào của lệnh STOP có còn đúng phía thị trường không (cùng một câu hỏi "tín hiệu này đặt được lúc này không": `unavailable_reason`). Lớp này KHÔNG cầm
                    đường truyền: quy cách và giá được đưa vào từ `Market`. Quy cách của mã nạp lúc khởi động rồi được hỏi lại cho MỖI tín hiệu (`Market.symbol_spec` -> `refresh`): tick value đổi từng giây, mức dừng tối thiểu / chế độ giao dịch đổi bất cứ lúc nào mà mtapi không báo.
Không làm: quyết định giao dịch (vào lệnh nào, rủi ro bao nhiêu, làm tròn lên hay xuống), đặt lệnh, hỏi số dư và thông tin tài khoản (account_status.py), dịch dữ liệu pmt5api (event_transformation.py).

Khác bản cTrader: khối lượng là LOT (số thực, không có thang "0.01 unit"), giá làm tròn theo tick size chứ không chỉ theo số lẻ, tiền tệ do broker quy đổi (`order_profit`, tick value) nên không có chuỗi quy đổi tự dựng,
và mtapi KHÔNG có lịch phiên giao dịch/ngày nghỉ — "thị trường đang đóng" chỉ suy ra được từ tuổi của quote mới nhất (xem `unavailable_reason`).
"""

import logging
import math
from dataclasses import replace
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Dict, Iterable, List, Optional, Tuple

from engine.platform_interaction.data_types import BUY, Quote, SymbolSpec
from engine.platform_interaction.event_transformation import RequestRejected, is_pmt5api_error, quote_from_wire, spec_from_wire
from engine.record.log import log_event

_LOGGER = logging.getLogger(__name__)

_FUTURE_QUOTE_TOLERANCE_SECONDS = 60.0  # quote "ở tương lai" quá mức này = sai múi giờ cấu hình, không phải nhiễu đồng hồ


class Market:
    """Các câu hỏi về thị trường của MỘT tài khoản MT5, gửi qua đường truyền `link`."""

    def __init__(self, link):
        self._link = link

    def symbol_specs(self, names: Iterable[str]) -> Dict[str, SymbolSpec]:
        """Chọn từng mã vào danh sách theo dõi rồi lấy đầy đủ quy cách; khoá kết quả là tên broker. ValueError nếu có tên không có trên account này (liệt kê TẤT CẢ một lượt)."""
        def run(client):
            found, missing = {}, []
            for name in names:
                if not client.has_symbol(name):
                    missing.append(name)
                    continue
                client.subscribe(name)
                found[name] = self._read_spec(client, name)
            return found, missing
        specs, missing = self._link.ask("symbol_specs", run)
        if missing:
            raise ValueError(f"Symbol(s) not found on this account: {sorted(missing)}")
        return specs

    def symbol_spec(self, name: str) -> SymbolSpec:
        """Hỏi lại quy cách một mã — tick value đổi theo tỷ giá từng giây, còn stops level / chế độ giao dịch có thể đổi bất cứ lúc nào. ValueError nếu broker không còn biết mã."""
        def run(client):
            if not client.has_symbol(name):
                return None
            return self._read_spec(client, name)
        spec = self._link.ask("symbol_spec", run)
        if spec is None:
            raise ValueError(f"Symbol not found on this account: {name}")
        return spec

    @staticmethod
    def _read_spec(client, name: str) -> SymbolSpec:
        return spec_from_wire(client.symbol(name), tick_value_ask=Market._tick_value(client, name, "ask"), tick_value_bid=Market._tick_value(client, name, "bid"))

    @staticmethod
    def _tick_value(client, name: str, side: str) -> float:
        try:
            return float(client.tick_value(name, side))
        except Exception as exc:  # noqa: BLE001
            if not is_pmt5api_error(exc):
                raise
            return 0.0  # 0 = "cách tính này không dùng được"; position_sizing từ chối đặt lệnh khi thiếu một trong hai cách

    def quote(self, name: str) -> Optional[Quote]:
        """Giá bid/ask mới nhất; None nếu chưa có giá."""
        try:
            return self._link.ask("quote", lambda client: quote_from_wire(client.quote(name), self._link.clock))
        except RequestRejected:
            return None

    def loss_per_volume(self, spec: SymbolSpec, side: int, entry_price: Optional[float], stop_distance: float) -> Tuple[Optional[float], Optional[float]]:
        """Lỗ của 1 lot khi giá đi `stop_distance` (đơn vị giá) ngược chiều vị thế mở ở `entry_price`, theo tiền tài khoản, bằng 2 cách ĐỘC LẬP (None = cách đó không dùng được):
        (A) hỏi chính broker bằng order_profit — nó tự lo loại symbol và tỷ giá quy đổi; cần giá vào, không có (lệnh thị trường mà chưa có giá) thì không dùng được;
        (B) công thức tick value: khoảng giá / tick size × tick value, lấy tick value LỚN HƠN trong hai phía (lãi và lỗ dùng phía giá khác nhau của cặp quy đổi) để thận trọng.
        Việc chọn/đối chiếu 2 số này là chính sách của position_sizing."""
        from_order_calc = None
        if entry_price is not None:
            stop_price = entry_price - (1 if side == BUY else -1) * stop_distance
            try:
                profit = self._link.ask("order_profit", lambda client: float(client.order_profit(spec.name, entry_price, stop_price, 1.0, buy=(side == BUY))))
            except Exception as exc:  # noqa: BLE001
                if not isinstance(exc, RequestRejected) and not is_pmt5api_error(exc):
                    raise  # lỗi tầng nối (SdkError) và lỗi lập trình nổi lên; broker không tính được thì chỉ là "cách này không dùng được"
                profit = None
            from_order_calc = abs(profit) if profit is not None and profit < 0 else None
        best_tick_value = max(spec.tick_value, spec.tick_value_loss)
        from_tick_value = None
        if best_tick_value > 0 and spec.tick_size > 0:
            from_tick_value = stop_distance / spec.tick_size * best_tick_value
        return from_order_calc, from_tick_value


def spec_problems(spec: SymbolSpec) -> List[str]:
    """Những điều trong quy cách khiến OE KHÔNG ĐƯỢC giao dịch mã này (khác trạng thái tạm thời như đóng cửa). mtapi không cho biết mặt nạ loại lệnh/kiểu hết hạn nên chỉ kiểm được phần có dữ liệu."""
    problems = []
    if spec.gtc_mode != "GTC":
        problems.append(
            f"order_gtc_mode={spec.gtc_mode} (lệnh chờ{' và SL/TP của vị thế' if spec.gtc_mode == 'DAILY' else ''} bị xoá cuối ngày giao dịch — OE cần GTC)"
        )
    if spec.tick_size <= 0 or spec.step_volume <= 0 or spec.min_volume <= 0 or spec.max_volume < spec.min_volume:
        problems.append(
            f"quy cách khối lượng/tick bất thường (tick_size={spec.tick_size}, volume_min={spec.min_volume}, volume_step={spec.step_volume}, volume_max={spec.max_volume})"
        )
    return problems


class SymbolConverter:
    """Sổ quy cách các mã OE giao dịch (nạp một lần lúc khởi động) và các phép tính theo quy cách đó. Không cầm đường truyền: quy cách và giá do `Market` hỏi rồi đưa vào."""

    def __init__(self, *, max_quote_age_seconds: float = 300.0):
        self._symbols: Dict[str, SymbolSpec] = {}
        self._max_quote_age = max_quote_age_seconds

    def load(self, specs: Dict[str, SymbolSpec]) -> None:
        """Gọi 1 lần lúc khởi động với quy cách các mã OE giao dịch, KHOÁ theo tên broker — đúng thứ `Market.symbol_specs` trả về. Quy cách khiến OE không dùng được mã (xem spec_problems) là sai cấu hình:
        liệt kê TẤT CẢ rồi báo ValueError, không chạy với tập symbol thiếu."""
        problems = [f"{name}: {problem}" for name, spec in specs.items() for problem in spec_problems(spec)]
        if problems:
            raise ValueError("Symbol(s) OE không dùng được: " + "; ".join(problems))
        self._symbols.update(specs)
        log_event(_LOGGER, "INFO", "SYMBOLS_LOADED", "NONE", component="converter", symbol_count=len(self._symbols), symbols=",".join(sorted(self._symbols)))

    def refresh(self, spec: SymbolSpec) -> None:
        """Thay quy cách một mã bằng bản mới hỏi lại từ broker (gọi cho MỖI tín hiệu: tick value, stops level, chế độ giao dịch đổi theo thời gian). Bỏ qua mã không thuộc OE."""
        if spec.name in self._symbols:
            self._symbols[spec.name] = replace(spec)

    def get(self, symbol_name: str) -> SymbolSpec:
        return self._symbols[symbol_name]

    def find(self, symbol_name: str) -> Optional[SymbolSpec]:
        """Như get() nhưng trả None thay vì raise — cho nơi có thể nhận tin của mã mà OE không hề nạp (lệnh tay của người dùng, chiến lược khác trên cùng account). Ở đó raise sẽ làm sập cả tiến trình đang chạy 24/7."""
        return self._symbols.get(symbol_name)

    def names(self) -> List[str]:
        return list(self._symbols)

    def unavailable_reason(self, symbol_name: str, quote: Optional[Quote], now: float, side: Optional[int] = None, entry_price: Optional[float] = None) -> Optional[str]:
        """None nếu tín hiệu này đặt được lúc này; ngược lại trả lý do (để log rồi bỏ qua tín hiệu). mtapi KHÔNG có lịch phiên/ngày lễ nên "đang đóng cửa" chỉ suy ra từ tuổi của quote mới nhất (`quote`, do nơi gọi hỏi
        qua Market.quote) so với `max_quote_age_seconds`; `now` là epoch UTC hiện tại. Lệnh STOP (có `entry_price`) còn phải nằm đúng phía và đủ xa thị trường (`entry_problem`); lệnh MARKET thì không có giá vào."""
        spec = self.get(symbol_name)
        problems = spec_problems(spec)
        if problems:
            return "symbol_spec_changed: " + "; ".join(problems)
        if spec.trading_mode != "FULL":
            return f"trading_mode={spec.trading_mode}"
        if quote is None:
            return "no_quote"
        age = now - quote.time_utc
        if age > self._max_quote_age:
            return f"no_recent_quote_age_{age:.0f}s_max_{self._max_quote_age:g}s"
        if age < -_FUTURE_QUOTE_TOLERANCE_SECONDS:
            return f"quote_time_{-age:.0f}s_in_the_future_check_server_timezone"
        if entry_price is not None and side is not None:
            return self.entry_problem(symbol_name, side, entry_price, quote)
        return None

    def stops_problem(self, symbol_name: str, sl_distance: float, quote: Optional[Quote]) -> Optional[str]:
        """Lệnh MARKET: SL cách giá thị trường đủ xa để broker nhận không (None = được). MT5 đo SL của lệnh MUA với giá Bid và của lệnh BÁN với giá Ask (metatrader5.com/en/terminal/help/trading/general_concept),
        còn OE dựng SL từ giá phía kia (Ask khi mua, Bid khi bán) lùi `sl_distance` — nên khoảng cách THẬT tới giá bị đo = sl_distance − spread, và phải đạt mức dừng tối thiểu của mã (`stops_level` điểm).
        Đo 2026-12-01 12:05Z ở FxPro: HK50 SL 29,66 − spread 11,50 = 18,16 < mức tối thiểu 20,00 -> INVALID_STOPS, và lúc đó nhóm cũ đã bị đóng vì đảo chiều (tài khoản trắng tay). Hỏi TRƯỚC khi đảo chiều.
        TP không cần kiểm: nó cách giá bị đo sl_distance-lớn-hơn + spread (xa hơn), và mức tối thiểu của TP là 0 ở mọi mã đã đo."""
        if quote is None:
            return "no_quote"
        spec = self.get(symbol_name)
        spread = quote.ask - quote.bid
        reach = sl_distance - spread
        minimum = spec.stops_level * spec.point
        if reach <= 0 or reach < minimum:
            return f"sl_distance_{sl_distance:g}_minus_spread_{round(spread, spec.digits):g}_is_{round(reach, spec.digits):g}_below_min_stop_distance_{minimum:g}"
        return None

    def entry_problem(self, symbol_name: str, side: int, entry_price: float, quote: Optional[Quote]) -> Optional[str]:
        """Lệnh STOP phải nằm đúng phía và đủ xa thị trường: BUY STOP > ask + stops_level, SELL STOP < bid − stops_level. Giá đã chạy qua trong lúc OE xử lý thì server từ chối (10015/10016) — chặn trước để không đảo chiều
        đóng nhóm cũ rồi mới phát hiện không đặt được nhóm mới."""
        if quote is None:
            return "no_quote"
        spec = self.get(symbol_name)
        distance = spec.stops_level * spec.point
        if side == BUY:
            if entry_price <= quote.ask:
                return f"buy_stop_price_{entry_price}_not_above_ask_{quote.ask}_price_already_crossed"
            if entry_price < quote.ask + distance:
                return f"buy_stop_price_{entry_price}_inside_stops_level_of_{spec.stops_level}_points"
        else:
            if entry_price >= quote.bid:
                return f"sell_stop_price_{entry_price}_not_below_bid_{quote.bid}_price_already_crossed"
            if entry_price > quote.bid - distance:
                return f"sell_stop_price_{entry_price}_inside_stops_level_of_{spec.stops_level}_points"
        return None

    def round_price(self, symbol_name: str, price: float) -> float:
        """Làm tròn về bội GẦN NHẤT của tick size (không chỉ theo số lẻ: chỉ số/cổ phiếu có tick 0.5, 0.25...), bằng số học thập phân để không dính sai số nhị phân. Server từ chối giá không phải bội tick (10015)."""
        spec = self.get(symbol_name)
        tick = Decimal(str(spec.tick_size))
        steps = (Decimal(str(price)) / tick).to_integral_value(rounding=ROUND_HALF_UP)
        return float(round(steps * tick, spec.digits))

    def largest_valid_volume(self, symbol_name: str, volume: float) -> float:
        """Khối lượng THÔ (lot) -> khối lượng hợp lệ LỚN NHẤT không vượt nó, hoặc 0.0 nếu không có khối lượng hợp lệ nào nhỏ hơn hay bằng nó (ngay cả mức tối thiểu cũng vượt). Hạ XUỐNG bội của bước lot (tính từ
        volume_min) để tổng rủi ro không bao giờ vượt ngân sách; dưới volume_min trả 0.0 (KHÔNG nâng lên min — làm vậy là âm thầm đặt rủi ro lớn hơn mức đã định); trên volume_max thì cắt xuống max. Hàm chỉ áp luật
        đó — nơi gọi (position_sizing) tự quyết định làm gì với kết quả 0."""
        spec = self.get(symbol_name)
        if not math.isfinite(volume) or volume <= 0:
            return 0.0
        raw, lowest, highest, step = (Decimal(str(value)) for value in (volume, spec.min_volume, spec.max_volume, spec.step_volume))
        if raw < lowest:
            return 0.0
        steps = ((min(raw, highest) - lowest) / step).to_integral_value(rounding=ROUND_FLOOR)
        return float(lowest + steps * step)
