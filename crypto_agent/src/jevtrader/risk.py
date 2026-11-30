from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from .config import RiskLimits
from .state_engine import Snapshot
from .types import Account, OrderRequest, RiskState

_SEAL_KEY = os.urandom(32)


def _seal(order: OrderRequest, approved_ms: int) -> str:
    msg = json.dumps([order.symbol, order.qty, order.reduce_only, order.ref_price, approved_ms]).encode()
    return hmac.new(_SEAL_KEY, msg, hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class ApprovedOrder:
    order: OrderRequest
    approved_ms: int
    seal: str


def verify(approved: ApprovedOrder) -> bool:
    return isinstance(approved, ApprovedOrder) and hmac.compare_digest(approved.seal, _seal(approved.order, approved.approved_ms))


@dataclass(frozen=True)
class Rejection:
    order: OrderRequest
    reason: str


class KillSwitch:
    """Latched switch persisted on disk. Trading needs it armed and not tripped; a KILL file trips it."""

    def __init__(self, state_dir: Path):
        self._path = state_dir / "killswitch.json"
        self._kill_file = state_dir / "KILL"
        state_dir.mkdir(parents=True, exist_ok=True)
        if not self._path.exists():
            self._write({"armed": False, "tripped": False, "reason": "never armed", "ts": int(time.time() * 1000)})

    def _read(self) -> dict:
        return json.loads(self._path.read_text())

    def _write(self, d: dict) -> None:
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(d))
        os.replace(tmp, self._path)

    @property
    def status(self) -> dict:
        if self._kill_file.exists():
            d = self._read()
            if not d["tripped"]:
                self.trip("operator KILL file present")
        return self._read()

    @property
    def can_add_risk(self) -> bool:
        s = self.status
        return s["armed"] and not s["tripped"]

    def trip(self, reason: str) -> None:
        d = self._read()
        if d["tripped"]:
            return
        self._write({"armed": d["armed"], "tripped": True, "reason": reason, "ts": int(time.time() * 1000)})

    def arm(self, operator: str, reason: str) -> None:
        if not operator.strip() or not reason.strip():
            raise ValueError("arming needs an operator name and a reason")
        if self._kill_file.exists():
            raise RuntimeError("remove the KILL file before arming")
        self._write({"armed": True, "tripped": False, "reason": f"armed by {operator}: {reason}",
                     "ts": int(time.time() * 1000)})


class RiskLayer:
    def __init__(self, limits: RiskLimits, kill_switch: KillSwitch):
        self.limits = limits
        self.kill = kill_switch
        self._order_times: deque[int] = deque()
        self._broker_errors = 0
        self._halted_day: str | None = None

    # account-level state ---------------------------------------------------------
    def update(self, account: Account) -> list[str]:
        events = []
        if account.drawdown_pct >= self.limits.max_drawdown_pct:
            self.kill.trip(f"max drawdown {account.drawdown_pct:.2f}% >= {self.limits.max_drawdown_pct}%")
            events.append("kill_switch_tripped:max_drawdown")
        if -account.day_pnl_pct >= self.limits.max_daily_loss_pct and self._halted_day != account.day:
            self._halted_day = account.day
            events.append("daily_loss_halt")
        return events

    def deterministic_state(self, account: Account, mids: dict[str, float]) -> RiskState:
        if not self.kill.can_add_risk or self._halted_day == account.day:
            return RiskState.REDUCE
        dd_frac = account.drawdown_pct / self.limits.max_drawdown_pct
        day_frac = max(0.0, -account.day_pnl_pct) / self.limits.max_daily_loss_pct
        gross_frac = (account.gross_notional(mids) / account.equity * 100 / self.limits.max_gross_notional_pct
                      if account.equity > 0 and self.limits.max_gross_notional_pct > 0 else 1.0)
        worst = max(dd_frac, day_frac, gross_frac)
        if worst >= self.limits.reduce_fraction:
            return RiskState.REDUCE
        if worst >= self.limits.near_limit_fraction:
            return RiskState.NEAR_LIMIT
        return RiskState.SAFE

    def record_broker_result(self, ok: bool) -> None:
        self._broker_errors = 0 if ok else self._broker_errors + 1
        if self._broker_errors >= self.limits.max_consecutive_broker_errors:
            self.kill.trip(f"{self._broker_errors} consecutive broker errors")

    # per-order check ----------------------------------------------------------------
    def check(self, order: OrderRequest, account: Account, snap: Snapshot | None, mids: dict[str, float],
              now_ms: int) -> ApprovedOrder | Rejection:
        def reject(reason: str) -> Rejection:
            return Rejection(order, reason)

        pos = account.position(order.symbol)
        if order.qty == 0 or order.ref_price <= 0:
            return reject("empty order or bad reference price")
        if order.reduce_only:
            if pos.qty == 0 or (pos.qty > 0) == (order.qty > 0) or abs(order.qty) > abs(pos.qty) + 1e-12:
                return reject("reduce-only order does not reduce the position")
            return self._approve(order, now_ms, count=False)

        if not self.kill.can_add_risk:
            return reject(f"kill switch: {self.kill.status['reason']}")
        if account.drawdown_pct >= self.limits.max_drawdown_pct:
            self.kill.trip(f"max drawdown {account.drawdown_pct:.2f}%")
            return reject("max drawdown reached")
        if self._halted_day == account.day or -account.day_pnl_pct >= self.limits.max_daily_loss_pct:
            self._halted_day = account.day
            return reject("daily loss limit reached")
        if order.symbol not in self.limits.allowed_symbols:
            return reject(f"{order.symbol} not allowed")
        if snap is None or snap.mid is None:
            return reject("no market snapshot")
        if snap.age_ms(now_ms) > self.limits.max_snapshot_age_ms:
            return reject(f"stale market data ({snap.age_ms(now_ms)} ms)")
        dev_bps = abs(order.ref_price / snap.mid - 1) * 1e4
        if dev_bps > self.limits.max_price_deviation_bps:
            return reject(f"reference price {dev_bps:.1f} bps from mid")
        if account.equity <= 0:
            return reject("no equity")

        eq = account.equity
        order_notional = abs(order.qty) * snap.mid
        if order_notional / eq * 100 > self.limits.max_order_notional_pct + 1e-9:
            return reject(f"order notional {order_notional / eq * 100:.1f}% > {self.limits.max_order_notional_pct}%")
        new_pos_notional = abs(pos.qty + order.qty) * snap.mid
        cap = self.limits.position_cap_pct(order.symbol)
        if new_pos_notional / eq * 100 > cap + 1e-9:
            return reject(f"position would be {new_pos_notional / eq * 100:.1f}% of equity > cap {cap}%")
        m = dict(mids)
        m[order.symbol] = snap.mid
        gross_after = account.gross_notional(m) - abs(pos.qty) * snap.mid + new_pos_notional
        if gross_after / eq * 100 > self.limits.max_gross_notional_pct + 1e-9:
            return reject(f"gross exposure would be {gross_after / eq * 100:.1f}% > {self.limits.max_gross_notional_pct}%")
        while self._order_times and now_ms - self._order_times[0] > 60_000:
            self._order_times.popleft()
        if len(self._order_times) >= self.limits.max_orders_per_minute:
            return reject("order rate limit")
        return self._approve(order, now_ms, count=True)

    def _approve(self, order: OrderRequest, now_ms: int, count: bool) -> ApprovedOrder:
        if count:
            self._order_times.append(now_ms)
        return ApprovedOrder(order, now_ms, _seal(order, now_ms))
