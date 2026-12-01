"""Câu hỏi về TÀI KHOẢN MetaTrader 5.

Việc duy nhất: hỏi broker số dư, vốn, lãi/lỗ đang treo của từng vị thế, ảnh chụp vị thế + lệnh chờ đang có, trạng thái một lệnh và mọi deal của một vị thế; trả về dữ liệu thuần của data_types.py.
Cũng nhớ tiền tệ gốc, số hiệu đăng nhập và loại tài khoản (HEDGED/NETTED) — hỏi một lần lúc khởi động vì không đổi giữa phiên.
Không làm: tính khối lượng, quyết định vào lệnh, ghi sổ (các file logic dùng số liệu này); gửi/chờ, hạn chót, báo lỗi tầng nối (cổng connector.py làm qua `ask`); dịch dữ liệu pmt5api (event_transformation.py).

Khác bản cTrader: lãi/lỗ đang treo không do server tính mà do pmt5api tính từ giá đã nhận (`update_profits`) — CHỈ dùng cho báo cáo, không dùng cho quyết định vào lệnh nào.
"""

from datetime import datetime
from typing import Dict, List, Optional

from engine.platform_interaction.data_types import AccountSnapshot, Deal, OrderHistory, TraderInfo
from engine.platform_interaction.event_transformation import deal_from_wire, order_history_from_wire, snapshot_from_wire, trader_from_wire

_DEALS_LOOKBACK_SECONDS = 3600  # `created_at` là mốc sớm nhất vị thế có thể đã mở (nơi gọi biết); lùi thêm 1 giờ cho chắc


class Account:
    """Các câu hỏi về MỘT tài khoản MT5, gửi qua đường truyền `link`."""

    def __init__(self, link, strategies):
        self._link = link
        self._strategies = tuple(strategies)
        self._cached: Optional[TraderInfo] = None

    def trader(self) -> TraderInfo:
        """Số dư + vốn + thông tin tài khoản, hỏi MỚI mỗi lần gọi."""
        return self._read_trader(refresh=True)

    def _read_trader(self, *, refresh: bool) -> TraderInfo:
        return self._link.ask("account", lambda client: trader_from_wire(client.account(refresh=refresh), client))

    def load(self) -> None:
        """Gọi 1 lần lúc đăng nhập (cổng gọi) — tiền tệ, số hiệu đăng nhập và loại tài khoản (HEDGED/NETTED) không đổi giữa chừng phiên chạy, nên cache thẳng ở đây để mọi nơi cần (lúc báo cáo, lúc cổng kiểm đăng nhập)
        tra được, và nơi khởi động chặn account không HEDGED."""
        if self._cached is None:
            # connect() already loaded the account. Refreshing here asks the broker
            # for open orders, quotes and profits before startup needs any of them.
            self._cached = self._read_trader(refresh=False)

    def _loaded(self) -> TraderInfo:
        if self._cached is None:
            raise RuntimeError("load() was not called at sign-in")
        return self._cached

    def get_account_type(self) -> str:
        """"HEDGED" | "NETTED"."""
        return self._loaded().account_type

    def get_login(self) -> int:
        return self._loaded().login

    def balance(self) -> float:
        """Số dư PHẢI lấy mới mỗi lần gọi (đổi liên tục theo lệnh) — khác tiền tệ gốc của account (không đổi, cache bởi load)."""
        return self.trader().balance

    def equity(self) -> float:
        """Vốn (số dư + lãi/lỗ đang treo) hỏi mới mỗi lần gọi."""
        return self.trader().equity

    def unrealized_pnl(self) -> Dict[int, float]:
        """{positionId: lãi/lỗ đang treo (profit + swap) theo tiền tài khoản} — pmt5api tính từ giá đã nhận, CHỈ dùng cho báo cáo."""
        def run(client):
            client.update_profits()
            return {int(o.ticket): float(o.profit) + float(o.swap) for o in client.positions()}
        return self._link.ask("unrealized_pnl", run)

    def snapshot(self) -> AccountSnapshot:
        """Ảnh chụp sự thật phía server: vị thế đang mở + lệnh chờ."""
        return snapshot_from_wire(self._link.positions(), self._link.orders(), self._link.clock, self._strategies)

    def order_history(self, order_id: int) -> OrderHistory:
        """Trạng thái hiện tại, loại lệnh và các vị thế mà deal của một lệnh đã chạm tới. Không tìm thấy gì trong lịch sử/vị thế đang mở -> status UNKNOWN (nơi gọi không kết luận được)."""
        orders, deals = self._link.history(want_order=order_id)
        record = next((o for o in orders if int(o.ticket) == order_id), None)
        open_position = next((p for p in self._link.positions() if int(p.ticket) == order_id), None)
        deals_in = [d for d in deals if int(d.order_ticket) == order_id and d.direction == "In"]
        return order_history_from_wire(order_id, record, open_position, deals_in, self._link.triggers, self._link.clock)

    def position_deals(self, position_id: int, created_at_iso: str) -> Optional[List[Deal]]:
        """Mọi deal giao dịch (mở + đóng) của một vị thế, cũ -> mới."""
        since = datetime.fromisoformat(created_at_iso).timestamp() - _DEALS_LOOKBACK_SECONDS
        _, wire_deals = self._link.history(since_utc=since)
        deals = [deal_from_wire(d, self._link.clock) for d in wire_deals if int(d.position_ticket) == position_id]
        return sorted((d for d in deals if d is not None), key=lambda d: (d.execution_timestamp, d.deal_id))
