"""Chặng 5 · Kế hoạch: tính SL, TP và khối lượng cho CẢ NHÓM leg của 1 tín hiệu trong 1 lần gọi.

Việc duy nhất: với mỗi tín hiệu, lấy cơ sở rủi ro, tính SL = kSL × ATR, TP của từng leg = kTP × ATR, khối lượng theo ngân sách rủi ro, rồi ghi lại kế hoạch.
`risk_percent` của kênh đến đây là số ĐÃ chia sẵn (việc của `configuration` lúc nạp config); mỗi nhóm lại chia đều cho các chân, nên rủi ro 1 chân = risk_percent của kênh / số chân.
Không làm: chia hạn mức rủi ro cho các kênh, gửi lệnh, quyết định có vào lệnh hay không, import `configuration`. Mọi câu hỏi cho nền tảng (số dư, lỗ của một đơn vị khối lượng, quy cách mã) đi qua
platform_interaction; file này chỉ GỌI.

Kế hoạch của một tín hiệu: lệnh STOP (combo) có giá vào = stopPrice của tín hiệu nên SL/TP là giá tuyệt đối; lệnh MARKET (ma_cross, macd_break, ...) khớp ngay, không có giá vào trước, nên SL/TP là
KHOẢNG CÁCH tính từ giá khớp (nền tảng nào cần giá tuyệt đối thì order_booking dựng từ giá thị trường lúc gửi).
Mọi con số giá của lệnh (giá vào, SL, TP, khoảng cách) được làm tròn Ở ĐÂY theo quy cách của chính mã đó (lấy từ sàn): sàn TỪ CHỐI giá lệch quy cách chứ không tự làm tròn, nên chặng 6 gửi nguyên các số này.
Vì sao 1 lần gọi cho cả nhóm: mỗi lần tính phải hỏi sàn số dư + lỗ trên mỗi đơn vị khối lượng — N leg mà gọi N lần là N lần chờ mạng dư thừa. Các leg cùng ngân sách (tổng/N) và CHUNG 1 SL nên
cùng khối lượng; chỉ TP khác nhau (kTP_i × ATR).

Khối lượng là con số đúng ĐƠN VỊ CỦA NỀN TẢNG (cTrader: "0.01 unit"; MT5: lot) — lõi không đổi nó, chỉ chia ngân sách cho `lỗ trên mỗi đơn vị khối lượng` do nền tảng đo. Nền tảng có thể đo bằng nhiều cách
ĐỘC LẬP (MT5: hỏi broker order_profit và công thức tick value): lấy số LỚN nhất, nhưng thiếu một phép đo, hoặc các phép đo lệch nhau quá `max_discrepancy_percent`, thì KHÔNG đặt (bẫy đã ghi nhận:
tick value = 0/sai, quy ước mua-bán của order_profit; chưa có số liệu thật để nới lỏng nên mặc định thận trọng).
"""

import logging
import math
from dataclasses import dataclass
from typing import List, Optional, Sequence

from engine.platform_interaction.data_types import BUY, SELL
from engine.record import discord, journal
from engine.record.log import log_event

_LOGGER = logging.getLogger(__name__)

# --------------------------------------------------------------------------------------------------
# Kế hoạch của một tín hiệu
# --------------------------------------------------------------------------------------------------

@dataclass
class LegPlan:
    leg: int  # 1..N
    ktp: float
    take_profit: Optional[float]  # giá tuyệt đối đã làm tròn theo quy cách mã (lệnh STOP); None với lệnh MARKET (chỉ có khoảng cách)
    volume: float  # khối lượng gửi lên nền tảng (đơn vị của nền tảng); 0 = dưới mức tối thiểu, không đặt được
    risk_amount: float  # ngân sách rủi ro của leg này (= tổng nhóm / N)
    tp_distance_price: float = 0.0  # khoảng cách giá tới TP (đơn vị giá); lệnh MARKET gửi đúng giá trị này (đã làm tròn theo quy cách mã)


@dataclass
class SizingPlan:
    stop_loss: Optional[float]  # giá tuyệt đối, CHUNG cho mọi leg (lệnh STOP); None với lệnh MARKET (dùng sl_distance_price)
    sl_distance_price: float
    balance: float  # cơ sở rủi ro đã dùng (số dư hoặc vốn, theo risk_basis)
    risk_amount: float  # ngân sách rủi ro CẢ NHÓM
    loss_per_volume: Optional[float]  # lỗ (tiền tài khoản) của MỘT đơn vị khối lượng khi giá đi tới SL; None nếu không đo được đáng tin
    raw_volume: float  # khối lượng thật của MỖI leg, trước khi chuẩn hoá theo bước của mã (đơn vị của nền tảng)
    legs: List[LegPlan]
    entry_price: Optional[float] = None  # giá vào đã làm tròn theo quy cách mã (lệnh STOP); None với lệnh MARKET
    problem: Optional[str] = None  # khác None = KHÔNG đặt (lý do đã được log + báo Discord)

    @property
    def placeable(self) -> bool:
        """Nhóm luôn đủ N leg hoặc không đặt gì: 1 leg dưới khối lượng tối thiểu (các leg cùng khối lượng nên là cả nhóm) hoặc không đo được lỗ đáng tin -> không đặt, không đặt thiếu leg."""
        return self.problem is None and all(leg.volume > 0 for leg in self.legs)


def _risk_base(gateway, risk_basis: str) -> float:
    """Số tiền mà `risk_percent` được tính trên đó, lấy từ account_status: `balance` = số dư của các lệnh đã đóng; `floating_equity` = vốn (số dư + lãi/lỗ đang treo). Đổi liên tục theo lệnh nên phải hỏi mới mỗi lần."""
    return gateway.account.equity() if risk_basis == "floating_equity" else gateway.account.balance()


def _levels_problem(stop_loss: Optional[float], take_profits: List[Optional[float]]) -> Optional[str]:
    """Mức SL/TP phải là số dương hữu hạn: 0.0 có nơi hiểu là "không đặt" nên 1 mức giá rơi về 0 (ATR quá lớn so với giá) sẽ cho ra vị thế không có SL/TP mà không báo lỗi nào; mức âm bị server từ chối giữa chừng nhóm leg."""
    levels = [level for level in (stop_loss, *take_profits) if level is not None]
    if all(math.isfinite(level) and level > 0 for level in levels):
        return None
    return f"stop levels not usable (stop_loss={stop_loss}, take_profits={take_profits})"


def _choose_loss(measurements: Sequence[Optional[float]], max_discrepancy_percent: float):
    """(lỗ trên mỗi đơn vị khối lượng dùng để tính, lý do không dùng được). Cần ĐỦ mọi phép đo nền tảng đưa (một phép đo hỏng/không dương thì không đối chiếu được) và chúng phải khớp nhau trong
    ngưỡng; lấy số LỚN nhất. Nền tảng chỉ có một cách đo thì một phép đo là đủ."""
    if not measurements or any(value is None or not value > 0 for value in measurements):
        shown = ", ".join("n/a" if value is None else f"{value:.6g}" for value in measurements)
        return None, f"loss per volume unavailable ({shown}): cross-check impossible"
    highest, lowest = max(measurements), min(measurements)
    discrepancy = (highest - lowest) / highest * 100.0
    if discrepancy > max_discrepancy_percent:
        shown = " vs ".join(f"{value:.6g}" for value in measurements)
        return None, f"loss per volume disagrees: {shown} ({discrepancy:.1f}% > {max_discrepancy_percent:g}%)"
    return highest, None


def calculate_plan(
    *,
    gateway,
    converter,
    symbol_name: str,
    direction: int,  # +1 Buy, -1 Sell
    entry_price: Optional[float],  # stopPrice của lệnh STOP; None với lệnh MARKET (khớp ngay, không có giá đặt trước)
    atr: float,
    ksl: float,
    legs_ktp: List[float],
    risk_percent: float,  # TỔNG cả nhóm; mỗi leg nhận risk_percent / len(legs_ktp)
    client_order_id: str,
    display: str,  # tên hiển thị của mã trong tin Discord (Config.display_name)
    order_type: str = "STOP",  # "STOP" (combo: SL/TP là giá tuyệt đối) | "MARKET" (ma_cross...: SL/TP là khoảng cách từ giá khớp)
    risk_basis: str = "balance",
    quote=None,  # giá thị trường nền tảng đưa (None nếu nền tảng không có): giá tham chiếu để đo lỗ của lệnh MARKET
    max_discrepancy_percent: float = 5.0,
) -> SizingPlan:
    market = order_type == "MARKET"
    if not market and entry_price is None:
        raise ValueError("lệnh STOP cần entry_price")
    info = converter.get(symbol_name)
    side = BUY if direction == 1 else SELL

    sl_distance_price = ksl * atr
    if market:
        # Lệnh MARKET gửi SL/TP dạng KHOẢNG CÁCH từ giá khớp nên khối lượng phải tính theo ĐÚNG khoảng cách sẽ gửi (đã làm tròn theo quy cách mã), không phải giá trị chưa làm tròn — nếu không
        # rủi ro thật có thể vượt ngân sách khi làm tròn lên.
        sl_distance_price = converter.round_price(symbol_name, sl_distance_price)
        if sl_distance_price <= 0:
            raise ValueError(f"khoảng cách SL làm tròn về 0 (atr={atr}, ksl={ksl}) — không thể tính khối lượng")
    stop_loss = None if market else converter.round_price(symbol_name, entry_price - direction * sl_distance_price)
    # Giá vào đến thẳng từ DE (DE làm tròn 2 số lẻ theo quy ước riêng, không biết quy cách thật của mã); sàn từ chối giá lệch quy cách nên làm tròn cùng chỗ với SL/TP.
    stop_price = None if market else converter.round_price(symbol_name, entry_price)

    take_profits: List[Optional[float]] = []
    tp_distances: List[float] = []
    for number, ktp in enumerate(legs_ktp, start=1):
        if market:
            distance = converter.round_price(symbol_name, ktp * atr)
            if distance <= 0:
                raise ValueError(f"khoảng cách TP của leg {number} làm tròn về 0 (atr={atr}, ktp={ktp})")
            take_profits.append(None)
        else:
            distance = ktp * atr
            take_profits.append(converter.round_price(symbol_name, entry_price + direction * ktp * atr))
        tp_distances.append(distance)

    balance = _risk_base(gateway, risk_basis)
    leg_count = len(legs_ktp)
    risk_amount = balance * risk_percent / 100.0
    leg_risk_amount = risk_amount / leg_count

    problem = None if market else _levels_problem(stop_loss, take_profits)
    loss = None
    if problem is None:
        reference = stop_price if not market else (None if quote is None else (quote.ask if side == BUY else quote.bid))
        loss, problem = _choose_loss(gateway.market.loss_per_volume(info, side, reference, sl_distance_price), max_discrepancy_percent)
    raw_volume = leg_risk_amount / loss if loss else 0.0
    volume = converter.largest_valid_volume(symbol_name, raw_volume) if loss else 0  # luật khối lượng hợp lệ là của nền tảng; 0 = dưới mức tối thiểu

    if problem is not None:
        log_event(
            _LOGGER, "WARNING", "SIZE_UNRELIABLE", "MEDIUM", component="sizing", client_order_id=client_order_id,
            symbol=symbol_name, reason=problem, entry=stop_price, stop_loss=stop_loss,
        )
        discord.notify(
            "SIZE_UNRELIABLE",
            f"⚠️ **{discord.escape_markdown(display)}** — Could not size the trade reliably, skipped\n"
            f"{discord.escape_markdown(problem)}\n`{discord.escape_markdown(client_order_id)}`",
        )
    elif volume == 0:
        log_event(
            _LOGGER, "WARNING", "SIZE_TOO_SMALL", "LOW", component="sizing",
            client_order_id=client_order_id, symbol=symbol_name, risk_percent=risk_percent, legs=leg_count,
            risk_amount=risk_amount, leg_risk_amount=leg_risk_amount, sl_distance=sl_distance_price,
            requested_volume=raw_volume, min_volume=info.min_volume,
        )
        discord.notify(
            "SIZE_TOO_SMALL",
            f"⚠️ **{discord.escape_markdown(display)}** — Volume too small, skipped\n"
            f"{info.lots(raw_volume):.4f} lot per leg < minimum {info.lots(info.min_volume):g} ({leg_count} leg(s))\n"
            f"`{discord.escape_markdown(client_order_id)}`",
        )
    elif raw_volume > info.max_volume:
        log_event(
            _LOGGER, "WARNING", "SIZE_CAPPED", "LOW", component="sizing",
            client_order_id=client_order_id, symbol=symbol_name,
            requested_volume=raw_volume, max_volume=info.max_volume,
        )
        discord.notify(
            "SIZE_CAPPED",
            f"⚠️ **{discord.escape_markdown(display)}** — Volume capped\n"
            f"{info.lots(raw_volume):.4f} lot per leg > maximum {info.lots(info.max_volume):g}\n"
            f"`{discord.escape_markdown(client_order_id)}`",
        )

    legs = [
        LegPlan(leg=number, ktp=ktp, take_profit=take_profit, volume=volume, risk_amount=leg_risk_amount, tp_distance_price=distance)
        for number, (ktp, take_profit, distance) in enumerate(zip(legs_ktp, take_profits, tp_distances), start=1)
    ]
    return SizingPlan(
        stop_loss=stop_loss,
        sl_distance_price=sl_distance_price,
        balance=balance,
        risk_amount=risk_amount,
        loss_per_volume=loss,
        raw_volume=raw_volume,
        legs=legs,
        entry_price=stop_price,
        problem=problem,
    )


def record_plan(plan: SizingPlan, *, signal_id: str, symbol_name: str, side: int, timeframe: str, order_type: str, atr: float, ksl: float, risk_percent: float, spec) -> None:
    """Ghi kế hoạch vào nhật ký và log. PLAN_COMPUTED chỉ ghi file log (trace tính toán nội bộ) — không đẩy Discord."""
    leg_volume = plan.legs[0].volume  # các leg cùng ngân sách, cùng SL -> cùng khối lượng
    leg_count = len(plan.legs)
    expected_loss = expected_profit = None
    if plan.loss_per_volume is not None:
        expected_loss = leg_volume * leg_count * plan.loss_per_volume
        expected_profit = sum(leg_volume * plan.loss_per_volume * leg.tp_distance_price / plan.sl_distance_price for leg in plan.legs)
    journal.signal_planned(signal_id, plan, spec, expected_loss=expected_loss, expected_profit=expected_profit)
    log_event(
        _LOGGER, "INFO", "PLAN_COMPUTED", "NONE", component="posman",
        client_order_id=signal_id, symbol=symbol_name, side=side,
        timeframe=timeframe, order_type=order_type, balance=plan.balance, risk_percent=risk_percent,
        risk_budget=plan.risk_amount, legs=leg_count, atr=atr, ksl=ksl,
        ktp="/".join(f"{leg.ktp:g}" for leg in plan.legs), stop_loss=plan.stop_loss, sl_distance=plan.sl_distance_price,
        loss_per_volume=plan.loss_per_volume, raw_volume=plan.raw_volume, placed_volume=leg_volume, volume_step=spec.step_volume,
        expected_loss=expected_loss, expected_profit=expected_profit, problem=plan.problem,
    )
