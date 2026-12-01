"""Câu hỏi về TÀI KHOẢN cTrader.

Việc duy nhất: hỏi cTrader số dư, lãi/lỗ đang treo của từng vị thế (do SERVER tính), ảnh chụp vị thế + lệnh chờ đang có, trạng thái một lệnh và mọi deal của một vị thế;
trả về dữ liệu thuần của data_types.py. Cũng nhớ tiền gốc và loại tài khoản (HEDGED/NETTED/SPREAD_BETTING) — hỏi một lần lúc khởi động vì không đổi giữa phiên.
Không làm: tính khối lượng, quyết định vào lệnh, ghi sổ (các file logic dùng số liệu này); gửi/chờ phản hồi, giãn cách request, báo lỗi (cổng connector.py làm qua `ask`); dịch dạng dây (event_transformation.py).
"""

import os
import sys
import time
from datetime import datetime
from typing import Dict, List, Optional

_PROTO_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "proto", "generated")
if _PROTO_DIR not in sys.path:
    sys.path.insert(0, _PROTO_DIR)

import OpenApiMessages_pb2 as messages  # noqa: E402
import OpenApiModelMessages_pb2 as model_messages  # noqa: E402

from engine.platform_interaction.event_transformation import close_reason_of, deal_from_wire, snapshot_from_wire
from engine.platform_interaction.data_types import AccountSnapshot, Deal, OrderHistory, SymbolIndex, TraderInfo, money_scale


class Account:
    """Các câu hỏi về MỘT tài khoản cTrader, gửi qua đường truyền `link`. `index` (bảng tên mã) và `strategies` (tên các chiến lược của account) là dữ liệu thuần do cổng đưa vào, để dịch vị thế/lệnh/deal ra tiếng của lõi."""

    def __init__(self, link, ctid_trader_account_id: int, index: SymbolIndex, strategies):
        self._link = link
        self._ctid = ctid_trader_account_id
        self._index = index
        self._strategies = tuple(strategies)
        self._deposit_asset_id: Optional[int] = None
        self._account_type: Optional[str] = None

    def trader(self) -> TraderInfo:
        req = messages.ProtoOATraderReq()
        req.ctidTraderAccountId = self._ctid
        res = self._link.ask(req, messages.ProtoOATraderRes)
        trader = res.trader
        return TraderInfo(
            balance=trader.balance / money_scale(trader.moneyDigits),  # scale bằng moneyDigits, KHÔNG phải hằng số cố định ×100 như volume (xác nhận từ comment field moneyDigits trong proto gốc)
            deposit_asset_id=trader.depositAssetId,
            account_type=model_messages.ProtoOAAccountType.Name(trader.accountType),
        )

    def load(self) -> None:
        """Gọi 1 lần lúc đăng nhập (cổng gọi) — tiền tệ gốc của account không đổi giữa chừng phiên chạy, nên
        cache thẳng ở đây để mọi nơi cần (lúc tính khối lượng, lúc lệnh khớp rất lâu sau đó)
        tra được, không phải truyền qua tay từng lớp hàm. Cùng câu trả lời còn cho
        loại tài khoản (HEDGED/NETTED/SPREAD_BETTING) — cache luôn để nơi khởi động chặn account không HEDGED."""
        if self._deposit_asset_id is not None:
            return
        trader = self.trader()
        self._deposit_asset_id = trader.deposit_asset_id
        self._account_type = trader.account_type

    def get_deposit_asset_id(self) -> int:
        if self._deposit_asset_id is None:
            raise RuntimeError("load() was not called at sign-in")
        return self._deposit_asset_id

    def get_account_type(self) -> str:
        """"HEDGED" | "NETTED" | "SPREAD_BETTING". Proto đặt default = HEDGED nên field vắng cũng ra HEDGED; server luôn gửi
        tường minh giá trị khác default (xác nhận trên account FxPro thật: has_accountType_field=True, HEDGED)."""
        if self._account_type is None:
            raise RuntimeError("load() was not called at sign-in")
        return self._account_type

    def balance(self) -> float:
        """Số dư PHẢI lấy mới mỗi lần gọi (đổi liên tục theo lệnh) — khác tiền tệ gốc của account (không đổi, cache bởi load)."""
        return self.trader().balance

    def equity(self) -> float:
        """Vốn = số dư + lãi/lỗ đang treo của MỌI vị thế trên tài khoản (do SERVER tính, xem unrealized_pnl), hỏi mới mỗi lần gọi."""
        return self.balance() + sum(self.unrealized_pnl().values())

    def unrealized_pnl(self) -> Dict[int, float]:
        """{positionId: net unrealized P&L theo tiền tệ tài khoản} — do SERVER cTrader tự tính, CHỈ dùng cho báo cáo, không dùng cho quyết định vào lệnh nào.

        Đúng khuyến nghị chính thức (help.ctrader.com/open-api/profit-loss-calculation/): "simply ask the cTrader backend to calculate P&L for you", "Manually calculating P&L is a
        difficult process". Không cần subscribe giá sống. netUnrealizedPnL: "does not include potential closing commission". Scale bằng moneyDigits của response."""
        req = messages.ProtoOAGetPositionUnrealizedPnLReq()
        req.ctidTraderAccountId = self._ctid
        res = self._link.ask(req, messages.ProtoOAGetPositionUnrealizedPnLRes)  # nhận theo kiểu (chỉ 1 request loại này tại 1 thời điểm)
        scale = money_scale(res.moneyDigits)
        return {item.positionId: item.netUnrealizedPnL / scale for item in res.positionUnrealizedPnL}

    def snapshot(self) -> AccountSnapshot:
        """Ảnh chụp sự thật phía server: vị thế đang mở + lệnh chờ."""
        req = messages.ProtoOAReconcileReq()
        req.ctidTraderAccountId = self._ctid
        return snapshot_from_wire(self._link.ask(req, messages.ProtoOAReconcileRes), self._index, self._strategies)

    def order_history(self, order_id: int) -> OrderHistory:
        """Trạng thái hiện tại, loại lệnh và các vị thế mà deal của một lệnh đã chạm tới ("Request for getting Order and its related Deals")."""
        req = messages.ProtoOAOrderDetailsReq()
        req.ctidTraderAccountId = self._ctid
        req.orderId = order_id
        details = self._link.ask(req, messages.ProtoOAOrderDetailsRes, belongs=lambda res: res.order.orderId == order_id)
        order = details.order
        order_type = model_messages.ProtoOAOrderType.Name(order.orderType)
        is_stop_out = bool(order.isStopOut) if order.HasField("isStopOut") else False
        return OrderHistory(
            status=model_messages.ProtoOAOrderStatus.Name(order.orderStatus),
            position_ids=frozenset(deal.positionId for deal in details.deal if deal.positionId),
            order_type=order_type,
            is_stop_out=is_stop_out,
            close_reason=close_reason_of(order_type, is_stop_out),
        )

    def position_deals(self, position_id: int, created_at_iso: str) -> Optional[List[Deal]]:
        """Mọi deal (mở + đóng) của một vị thế (ProtoOADealListByPositionIdReq). None nếu sàn báo còn trang sau (hasMore) — danh sách chưa đủ."""
        req = messages.ProtoOADealListByPositionIdReq()
        req.ctidTraderAccountId = self._ctid
        req.positionId = position_id
        # `created_at_iso` = mốc sớm nhất vị thế có thể đã mở (nơi gọi biết); lùi thêm 1 giờ cho chắc.
        req.fromTimestamp = int((datetime.fromisoformat(created_at_iso).timestamp() - 3600) * 1000)
        req.toTimestamp = int(time.time() * 1000)
        res = self._link.ask(req, messages.ProtoOADealListByPositionIdRes)
        if res.hasMore:
            return None
        return [deal_from_wire(deal, self._index) for deal in res.deal if deal.positionId == position_id]
