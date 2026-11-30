from __future__ import annotations

import math
from dataclasses import dataclass, field

from .calibration import CalibrationMap
from .candidates import Candidate
from .config import CostConfig, PolicyConfig
from .jev_schema import CandidateDecision
from .state_engine import Snapshot
from .types import Account, Direction, Regime, RiskState

MINUTES_PER_YEAR = 525_600


def kelly_three_outcome(p_win: float, p_loss: float, p_flat: float, win: float, loss: float, flat_cost: float) -> float:
    """Fraction of equity maximizing E[log wealth] for returns +win, -loss, -flat_cost."""
    if win <= 0 or loss <= 0:
        return 0.0

    def grad(f: float) -> float:
        g = p_win * win / (1 + f * win) - p_loss * loss / (1 - f * loss)
        if flat_cost > 0:
            g -= p_flat * flat_cost / (1 - f * flat_cost)
        return g

    if grad(0.0) <= 0:
        return 0.0
    hi = 1 / loss if flat_cost <= 0 else min(1 / loss, 1 / flat_cost)
    lo, hi = 0.0, hi * (1 - 1e-9)
    for _ in range(100):
        mid = (lo + hi) / 2
        if grad(mid) > 0:
            lo = mid
        else:
            hi = mid
    return lo


@dataclass(frozen=True)
class Intent:
    kind: str
    candidate_id: str
    symbol: str
    direction: Direction = Direction.NEUTRAL
    target_notional: float = 0.0
    reduce_fraction: float = 0.0
    take_profit: float | None = None
    stop_loss: float | None = None
    expires_ms: int | None = None
    reasons: tuple[str, ...] = ()
    escalate: str | None = None
    sizing: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "kind": self.kind, "candidate_id": self.candidate_id, "symbol": self.symbol,
            "direction": self.direction.value, "target_notional": self.target_notional,
            "reduce_fraction": self.reduce_fraction, "take_profit": self.take_profit, "stop_loss": self.stop_loss,
            "expires_ms": self.expires_ms, "reasons": list(self.reasons), "escalate": self.escalate, "sizing": self.sizing,
        }


@dataclass(frozen=True)
class Policy:
    cfg: PolicyConfig
    costs: CostConfig
    horizon_min: float
    barrier_sigma: float

    def barrier(self, snap: Snapshot) -> dict | None:
        if not snap.rv1h_ann or not snap.mid:
            return None
        sigma_h = snap.rv1h_ann * math.sqrt(self.horizon_min / MINUTES_PER_YEAR)
        half_spread = snap.half_spread_bps if snap.half_spread_bps is not None else self.costs.assumed_half_spread_bps
        cost = 2 * (self.costs.taker_fee_bps + self.costs.slippage_bps + half_spread) / 1e4
        b = self.barrier_sigma * sigma_h
        return {"barrier": b, "cost": cost, "win": b - cost, "loss": b + cost}

    def escalation_reason(self, d: CandidateDecision, account: Account, prev_regime: Regime | None) -> str | None:
        if d.regime is Regime.CRISIS and prev_regime is not Regime.CRISIS:
            return "regime_flipped_to_crisis"
        if d.direction_confidence < self.cfg.escalate_below_confidence:
            at_stake = account.position(d.symbol).qty != 0 or d.setup_score >= self.cfg.min_setup_quality
            if at_stake:
                return "low_direction_confidence"
        return None

    def decide(
        self,
        d: CandidateDecision,
        snap: Snapshot,
        cand: Candidate,
        account: Account,
        code_risk: RiskState,
        calibration: CalibrationMap,
        now_ms: int,
        prev_regime: Regime | None = None,
        escalation_pending: bool = False,
    ) -> Intent:
        escalate = self.escalation_reason(d, account, prev_regime)
        pos = account.position(cand.symbol)
        risk = RiskState.worst(code_risk, d.risk_state)
        base = dict(candidate_id=cand.id, symbol=cand.symbol, escalate=escalate)

        if risk is RiskState.REDUCE and pos.qty:
            return Intent("reduce", direction=pos.side, reduce_fraction=0.5, reasons=(f"risk_state={risk.value}",), **base)

        ctx = snap.payload.get("ctx", {})
        allowed = {Direction(x) for x in ctx.get("allowed", ())}
        reasons: list[str] = []
        if d.direction is Direction.NEUTRAL:
            reasons.append("direction=neutral")
        elif d.direction not in allowed:
            reasons.append(f"direction {d.direction.value} not allowed by candidate rules or invalidated")
        if d.setup_score < self.cfg.min_setup_quality:
            reasons.append(f"setup_quality {d.setup_score:.2f} < {self.cfg.min_setup_quality}")
        if not d.direction_confidence > self.cfg.min_direction_confidence:
            reasons.append(f"direction_confidence {d.direction_confidence:.2f} <= {self.cfg.min_direction_confidence}")
        if risk is not RiskState.SAFE:
            reasons.append(f"risk_state={risk.value}")
        if d.toxic_p >= self.cfg.toxic_block_p:
            reasons.append(f"toxic_flow p={d.toxic_p:.2f}")
        if d.regime is Regime.CRISIS:
            reasons.append("regime=crisis")
        if snap.crisis:
            reasons.append(f"crisis flags {list(snap.crisis)}")
        if escalation_pending or escalate:
            reasons.append("escalated to brain")

        # Open trades exit only via their barrier bracket, the risk layer or the brain: the direction question
        # asks about a fresh barrier from the current mid, not about the open trade's barrier.
        if pos.qty:
            return Intent("hold", reasons=("position already open; bracket manages exit",), **base)
        if reasons:
            return Intent("hold", reasons=tuple(reasons), **base)
        if cand.size_multiplier <= 0:
            return Intent("hold", reasons=("candidate is scoring-only",), **base)

        bar = self.barrier(snap)
        if bar is None:
            return Intent("hold", reasons=("no volatility estimate",), **base)
        if bar["win"] <= 0:
            return Intent("hold", reasons=("barrier smaller than round-trip cost",), sizing=bar, **base)

        opp = d.direction.opposite().value
        p_win = calibration.conservative("direction", d.direction.value, d.direction_probs[d.direction.value])
        p_loss = max(d.direction_probs[opp], calibration.calibrate("direction", opp, d.direction_probs[opp]))
        p_flat = max(0.0, 1 - p_win - p_loss)
        f_full = kelly_three_outcome(p_win, p_loss, p_flat, bar["win"], bar["loss"], bar["cost"])
        f = self.cfg.kelly_fraction * f_full * cand.size_multiplier
        sizing = {**bar, "p_win": p_win, "p_loss": p_loss, "p_flat": p_flat, "kelly_full": f_full, "fraction": f}
        if f <= 0:
            return Intent("hold", reasons=("no edge after costs",), sizing=sizing, **base)

        sign = d.direction.sign
        mid = snap.mid
        return Intent(
            "open", direction=d.direction, target_notional=f * account.equity,
            take_profit=mid * (1 + sign * bar["barrier"]), stop_loss=mid * (1 - sign * bar["barrier"]),
            expires_ms=now_ms + int(self.horizon_min * 60_000), reasons=("all gates passed",), sizing=sizing, **base,
        )
