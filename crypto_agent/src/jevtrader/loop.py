from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .brain import BrainVerdict, EscalationRequest, Escalator
from .broker import Broker, BrokerError
from .calibration import CalibrationMap
from .candidates import Candidate
from .jev_client import JevClient, JevError
from .jev_schema import CandidateDecision, JevAnswerError, compile_questions, parse_answers
from .journal import Journal
from .policy import Intent, Policy
from .risk import Rejection, RiskLayer
from .state_engine import LookaheadError, Snapshot, SnapshotTooLarge, StateEngine, iso, utc_day
from .types import Account, Direction, OrderRequest, Position, Regime


class AccountTracker:
    """Persists the high-water mark and the UTC day's opening equity, so restarts cannot reset drawdown."""

    def __init__(self, path: Path):
        self._path = path
        self._d = json.loads(path.read_text()) if path.exists() else {}

    def reset_high_water_mark(self) -> None:
        self._d.pop("hwm", None)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(self._d))

    def update(self, equity: float, positions: dict[str, Position], now_ms: int) -> Account:
        day = utc_day(now_ms)
        hwm = max(self._d.get("hwm", equity), equity)
        if self._d.get("day") != day:
            self._d["day"], self._d["day_start"] = day, equity
        self._d["hwm"] = hwm
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._d))
        os.replace(tmp, self._path)
        return Account(equity=equity, high_water_mark=hwm, day_start_equity=self._d["day_start"], day=day,
                       positions=positions)


class BracketStore:
    def __init__(self, path: Path):
        self._path = path
        self.d: dict[str, dict] = json.loads(path.read_text()) if path.exists() else {}

    def set(self, symbol: str, **kw) -> None:
        self.d[symbol] = kw
        self._save()

    def clear(self, symbol: str) -> None:
        if self.d.pop(symbol, None) is not None:
            self._save()

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(self.d))


@dataclass
class TradingLoop:
    schema: dict
    candidates: list[Candidate]
    engines: dict[str, StateEngine]
    jev: JevClient
    policy: Policy
    risk: RiskLayer
    broker: Broker
    journal: Journal
    calibration: CalibrationMap
    escalator: Escalator
    tracker: AccountTracker
    brackets: BracketStore
    flags: Callable[[], dict[str, bool]] = dict
    extra_crisis: Callable[[], tuple[str, ...]] = tuple
    prev_regime: dict[str, Regime] = field(default_factory=dict)
    _questions: dict | None = None

    def questions_for(self, cands: list[Candidate]) -> dict:
        if self._questions is None:
            self._questions = compile_questions(self.schema, self.candidates)
        keys = {c.state_key for c in cands}
        return {k: v for k, v in self._questions.items() if k.split("__")[0] in keys}

    # helpers ---------------------------------------------------------------------
    def _mids(self) -> dict[str, float]:
        return {sym: e.last_mid for sym, e in self.engines.items() if e.last_mid is not None}

    def _account(self, now_ms: int, mids: dict[str, float]) -> Account:
        positions = self.broker.positions()
        for sym, p in positions.items():
            b = self.brackets.d.get(sym)
            if b:
                p.take_profit, p.stop_loss, p.expires_ms = b.get("tp"), b.get("sl"), b.get("expires_ms")
                p.opened_ms, p.candidate_id = b.get("opened_ms", 0), b.get("candidate_id")
        for sym in list(self.brackets.d):
            if sym not in positions:
                self.brackets.clear(sym)
        return self.tracker.update(self.broker.equity(mids), positions, now_ms)

    def _send(self, req: OrderRequest, account: Account, snap: Snapshot | None, mids: dict[str, float],
              now_ms: int) -> bool:
        verdict = self.risk.check(req, account, snap, mids, now_ms)
        if isinstance(verdict, Rejection):
            self.journal.write("order_rejected", now_ms, symbol=req.symbol, qty=req.qty, reason=verdict.reason,
                               order_reason=req.reason)
            return False
        try:
            fill = self.broker.submit(verdict, snap)
        except BrokerError as e:
            self.risk.record_broker_result(False)
            self.journal.write("broker_error", now_ms, symbol=req.symbol, error=str(e))
            return False
        self.risk.record_broker_result(True)
        self.journal.write("fill", now_ms, symbol=fill.symbol, qty=fill.qty, price=fill.price, fee=fill.fee,
                           reason=fill.order_reason, candidate_id=req.candidate_id,
                           ref_mid=snap.mid if snap else req.ref_price)
        pos = self.broker.positions().get(req.symbol)
        if pos is None:
            self.brackets.clear(req.symbol)
        elif not req.reduce_only:
            self.brackets.set(req.symbol, tp=req.take_profit, sl=req.stop_loss, expires_ms=req.expires_ms,
                              opened_ms=now_ms, candidate_id=req.candidate_id)
        return True

    def _reduce(self, pos: Position, fraction: float, reason: str, account: Account, snap: Snapshot | None,
                mids: dict[str, float], now_ms: int, candidate_id: str | None = None) -> None:
        qty = -pos.qty * min(1.0, max(0.0, fraction))
        if qty:
            ref = (snap.mid if snap and snap.mid else None) or mids.get(pos.symbol) or pos.avg_price
            self._send(OrderRequest(pos.symbol, qty, True, ref, reason, candidate_id), account, snap, mids, now_ms)

    def _size(self, intent: Intent, account: Account, snap: Snapshot, mids: dict[str, float]) -> float:
        lim = self.risk.limits
        eq = account.equity
        gross_room = lim.max_gross_notional_pct / 100 * eq - account.gross_notional(mids)
        notional = min(intent.target_notional, lim.max_order_notional_pct / 100 * eq,
                       lim.position_cap_pct(intent.symbol) / 100 * eq, gross_room)
        return max(0.0, notional) / snap.mid * intent.direction.sign

    # main step ---------------------------------------------------------------------
    def step(self, now_ms: int) -> None:
        mids = self._mids()
        account = self._account(now_ms, mids)
        for ev in self.risk.update(account):
            self.journal.write("risk_event", now_ms, event=ev, equity=account.equity, dd_pct=account.drawdown_pct,
                               day_pnl_pct=account.day_pnl_pct)
        ks = self.risk.kill.status
        if ks["tripped"]:
            for pos in list(account.positions.values()):
                self._reduce(pos, 1.0, f"kill switch: {ks['reason']}", account, None, mids, now_ms)
            self.journal.write("halted", now_ms, reason=ks["reason"])
            return

        snaps_by_symbol: dict[str, Snapshot] = {}
        flags = self.flags()
        closes = {s: c for s, e in self.engines.items() if (c := self._close(e, now_ms)) is not None}
        live_cands: list[Candidate] = []
        for cand in self.candidates:
            eng = self.engines.get(cand.symbol)
            if eng is None:
                continue
            try:
                snap = eng.snapshot(now_ms, account, cand.context(now_ms, closes, flags), self.extra_crisis(), mids)
            except (SnapshotTooLarge, LookaheadError) as e:
                self.journal.write("snapshot_error", now_ms, candidate_id=cand.id, error=str(e))
                continue
            snaps_by_symbol[cand.symbol] = snap
            live_cands.append(cand)
            self.journal.write("snapshot", now_ms, candidate_id=cand.id, symbol=cand.symbol, tokens=snap.tokens,
                               mid=snap.mid, rv1h=snap.rv1h_ann, payload=snap.payload)

        for pos in list(account.positions.values()):
            self._check_bracket(pos, account, snaps_by_symbol.get(pos.symbol), mids, now_ms)
        account = self._account(now_ms, mids)

        for v in self.escalator.poll(now_ms):
            self._apply_verdict(v, account, snaps_by_symbol.get(v.symbol), mids, now_ms)
        account = self._account(now_ms, mids)

        if not live_cands:
            return
        state = {"t": iso(now_ms), **{snaps_by_symbol[c.symbol].state_key: snaps_by_symbol[c.symbol].payload
                                      for c in live_cands}}
        try:
            res = self.jev.evaluate(state, self.questions_for(live_cands))
        except JevError as e:
            self.journal.write("jev_error", now_ms, error=str(e))
            return
        usage = res.response.get("usage", {})
        self.journal.write("jev_call", now_ms, latency_ms=res.latency_ms, attempts=res.attempts,
                           model=res.response.get("model"), input_tokens=usage.get("input_tokens"))
        decisions = parse_answers(res.response, live_cands)
        code_risk = self.risk.deterministic_state(account, mids)

        for cand in live_cands:
            d = decisions[cand.id]
            snap = snaps_by_symbol[cand.symbol]
            if isinstance(d, JevAnswerError):
                self.journal.write("jev_answer_error", now_ms, candidate_id=cand.id, error=str(d))
                continue
            intent = self.policy.decide(d, snap, cand, account, code_risk, self.calibration, now_ms,
                                        self.prev_regime.get(cand.id), self.escalator.pending(cand.symbol))
            self.prev_regime[cand.id] = d.regime
            self.journal.write("decision", now_ms, candidate_id=cand.id, symbol=cand.symbol, mid=snap.mid,
                               rv1h=snap.rv1h_ann, code_risk=code_risk.value, answers=d.to_dict(),
                               intent=intent.to_dict())
            if intent.escalate:
                self._escalate(intent.escalate, cand, d, snap, account, now_ms)
            self._execute(intent, account, snap, mids, now_ms)
            account = self._account(now_ms, mids)

    @staticmethod
    def _close(engine: StateEngine, now_ms: int) -> float | None:
        c = engine.last_daily_close(before_day=utc_day(now_ms))
        return c[1] if c else None

    def _check_bracket(self, pos: Position, account: Account, snap: Snapshot | None, mids: dict[str, float],
                       now_ms: int) -> None:
        mid = snap.mid if snap and snap.mid else mids.get(pos.symbol)
        if mid is None:
            return
        reason = None
        if pos.qty > 0 and pos.take_profit and mid >= pos.take_profit:
            reason = "take_profit"
        elif pos.qty > 0 and pos.stop_loss and mid <= pos.stop_loss:
            reason = "stop_loss"
        elif pos.qty < 0 and pos.take_profit and mid <= pos.take_profit:
            reason = "take_profit"
        elif pos.qty < 0 and pos.stop_loss and mid >= pos.stop_loss:
            reason = "stop_loss"
        elif pos.expires_ms and now_ms >= pos.expires_ms:
            reason = "time_exit"
        elif pos.take_profit is None and pos.stop_loss is None and pos.expires_ms is None:
            reason = "no_bracket_found"
        if reason:
            self._reduce(pos, 1.0, reason, account, snap, mids, now_ms, pos.candidate_id)

    def _escalate(self, reason: str, cand: Candidate, d: CandidateDecision, snap: Snapshot, account: Account,
                  now_ms: int) -> None:
        pos = account.position(cand.symbol)
        req = EscalationRequest(cand.id, cand.symbol, reason, now_ms, snap.payload, d.to_dict(),
                                {"qty": pos.qty, "avg_price": pos.avg_price, "side": pos.side.value}, cand.thesis)
        status = self.escalator.maybe_submit(req, utc_day(now_ms))
        self.journal.write("escalation", now_ms, candidate_id=cand.id, symbol=cand.symbol, reason=reason, status=status)

    def _apply_verdict(self, v: BrainVerdict, account: Account, snap: Snapshot | None, mids: dict[str, float],
                       now_ms: int) -> None:
        self.journal.write("brain_verdict", now_ms, candidate_id=v.candidate_id, symbol=v.symbol, action=v.action,
                           reduce_fraction=v.reduce_fraction, regime_read=v.regime_read, rationale=v.rationale,
                           model=v.model)
        pos = account.positions.get(v.symbol)
        if pos and v.action in ("reduce", "flatten") and v.reduce_fraction > 0:
            self._reduce(pos, v.reduce_fraction, f"brain {v.action}", account, snap, mids, now_ms, v.candidate_id)

    def _execute(self, intent: Intent, account: Account, snap: Snapshot, mids: dict[str, float], now_ms: int) -> None:
        pos = account.positions.get(intent.symbol)
        if intent.kind in ("reduce", "close") and pos:
            self._reduce(pos, intent.reduce_fraction, f"policy {intent.kind}: {'; '.join(intent.reasons)}",
                         account, snap, mids, now_ms, intent.candidate_id)
        elif intent.kind == "open" and intent.direction is not Direction.NEUTRAL:
            qty = self._size(intent, account, snap, mids)
            if qty == 0:
                self.journal.write("order_skipped", now_ms, candidate_id=intent.candidate_id, reason="no room under caps")
                return
            req = OrderRequest(intent.symbol, qty, False, snap.mid, "policy open", intent.candidate_id,
                               intent.take_profit, intent.stop_loss, intent.expires_ms)
            self._send(req, account, snap, mids, now_ms)
