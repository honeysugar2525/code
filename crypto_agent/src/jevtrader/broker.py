from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from .risk import ApprovedOrder, verify
from .state_engine import Snapshot
from .types import Fill, Position


class BrokerError(RuntimeError):
    pass


class Broker(Protocol):
    def submit(self, approved: ApprovedOrder, snap: Snapshot | None) -> Fill: ...

    def positions(self) -> dict[str, Position]: ...

    def equity(self, mids: dict[str, float]) -> float: ...


@dataclass
class PaperBroker:
    """Perp-style paper account: collateral plus mark-to-market PnL, taker fills at touch + slippage."""

    collateral: float
    taker_fee_bps: float = 4.5
    slippage_bps: float = 2.0
    assumed_half_spread_bps: float = 0.5
    _pos: dict[str, Position] = field(default_factory=dict)
    fills: list[Fill] = field(default_factory=list)

    def submit(self, approved: ApprovedOrder, snap: Snapshot | None) -> Fill:
        if not verify(approved):
            raise BrokerError("order was not approved by the risk layer")
        o = approved.order
        mid = snap.mid if (snap and snap.mid) else o.ref_price
        half = snap.half_spread_bps if (snap and snap.half_spread_bps is not None) else self.assumed_half_spread_bps
        sign = 1 if o.qty > 0 else -1
        price = mid * (1 + sign * (half + self.slippage_bps) / 1e4)
        fee = abs(o.qty) * price * self.taker_fee_bps / 1e4
        p = self._pos.setdefault(o.symbol, Position(o.symbol))
        new_qty = p.qty + o.qty
        if p.qty == 0 or (p.qty > 0) == (o.qty > 0):
            p.avg_price = (p.avg_price * abs(p.qty) + price * abs(o.qty)) / abs(new_qty)
        else:
            closed = min(abs(o.qty), abs(p.qty))
            self.collateral += closed * (price - p.avg_price) * (1 if p.qty > 0 else -1)
            if abs(o.qty) > abs(p.qty):
                p.avg_price = price
        p.qty = new_qty if abs(new_qty) > 1e-12 else 0.0
        if p.qty == 0:
            p.avg_price = 0.0
        self.collateral -= fee
        fill = Fill(o.symbol, o.qty, price, fee, approved.approved_ms, o.reason)
        self.fills.append(fill)
        return fill

    def positions(self) -> dict[str, Position]:
        return {s: Position(s, p.qty, p.avg_price) for s, p in self._pos.items() if p.qty}

    def equity(self, mids: dict[str, float]) -> float:
        upnl = sum(p.qty * (mids.get(s, p.avg_price) - p.avg_price) for s, p in self._pos.items() if p.qty)
        return self.collateral + upnl


def ccxt_symbol(symbol: str) -> str:
    if not symbol.endswith("USDT"):
        raise ValueError(f"unsupported symbol {symbol}")
    return f"{symbol[:-4]}/USDT:USDT"


class CcxtBroker:
    """Live adapter over a ccxt exchange object (USDT-margined perps). Market orders only."""

    def __init__(self, exchange, quote: str = "USDT", taker_fee_bps: float = 4.5):
        self._ex = exchange
        self._quote = quote
        self._fee_bps = taker_fee_bps

    def submit(self, approved: ApprovedOrder, snap: Snapshot | None) -> Fill:
        if not verify(approved):
            raise BrokerError("order was not approved by the risk layer")
        o = approved.order
        params = {"reduceOnly": True} if o.reduce_only else {}
        side = "buy" if o.qty > 0 else "sell"
        try:
            res = self._ex.create_order(ccxt_symbol(o.symbol), "market", side, abs(o.qty), None, params)
        except Exception as e:
            raise BrokerError(f"create_order failed: {e}") from e
        filled = float(res.get("filled") or 0.0)
        if filled <= 0:
            raise BrokerError(f"order not filled: status={res.get('status')}")
        price = float(res.get("average") or res.get("price") or o.ref_price)
        fee_info = res.get("fee") or {}
        fee = float(fee_info.get("cost") or filled * price * self._fee_bps / 1e4)
        return Fill(o.symbol, filled if o.qty > 0 else -filled, price, fee, approved.approved_ms, o.reason)

    def positions(self) -> dict[str, Position]:
        out: dict[str, Position] = {}
        for p in self._ex.fetch_positions():
            contracts = float(p.get("contracts") or 0.0)
            if not contracts:
                continue
            sym = p["symbol"].split("/")[0] + self._quote
            qty = contracts * float(p.get("contractSize") or 1.0)
            out[sym] = Position(sym, qty if p.get("side") == "long" else -qty, float(p.get("entryPrice") or 0.0))
        return out

    def equity(self, mids: dict[str, float]) -> float:
        bal = self._ex.fetch_balance()
        total = bal.get("total", {}).get(self._quote)
        if total is None:
            raise BrokerError("balance has no quote currency total")
        upnl = sum(float(p.get("unrealizedPnl") or 0.0) for p in self._ex.fetch_positions())
        # Exchanges differ on whether `total` includes unrealized PnL; take the lower reading so drawdown is never understated.
        return min(float(total), float(total) + upnl)
