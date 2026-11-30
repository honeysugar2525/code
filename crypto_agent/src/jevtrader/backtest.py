from __future__ import annotations

import io
import math
import random
import statistics
from collections import Counter
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from .brain import Escalator
from .broker import PaperBroker
from .calibration import CalibrationMap
from .candidates import load_candidates
from .config import CostConfig, PolicyConfig, RiskLimits
from .feeds import kline_events, read_binance_klines, run_replay
from .jev_client import FakeJev, choice_answer, noul_answer, score_answer
from .journal import Journal
from .loop import AccountTracker, BracketStore, TradingLoop
from .policy import Policy
from .review import barrier_label, round_trips
from .risk import KillSwitch, RiskLayer
from .state_engine import StateEngine

ARCHIVE = "https://data.binance.vision/data/futures/um/daily/klines"
MINUTES_PER_YEAR = 525_600


def download_klines(symbol: str, start: date, end: date, cache: Path) -> list[list[str]]:
    cache.mkdir(parents=True, exist_ok=True)
    rows: list[list[str]] = []
    d = start
    while d <= end:
        f = cache / f"{symbol}-1m-{d}.zip"
        if not f.exists():
            url = f"{ARCHIVE}/{symbol}/1m/{symbol}-1m-{d}.zip"
            with urllib.request.urlopen(url, timeout=60) as r:
                data = r.read()
            zipfile.ZipFile(io.BytesIO(data)).testzip()
            f.write_bytes(data)
        rows += read_binance_klines(f)
        d += timedelta(days=1)
    return rows


def closes(rows: list[list[str]]) -> tuple[list[int], list[float]]:
    rows = sorted(rows, key=lambda r: int(r[0]))
    return [int(r[0]) + 60_000 for r in rows], [float(r[4]) for r in rows]


def breakeven_table(times: list[int], mids: list[float], costs: CostConfig, horizons=(15, 60, 240),
                    barrier_sigma: float = 1.0, sample_every: int = 15) -> list[dict]:
    rets = [math.log(b / a) for a, b in zip(mids, mids[1:])]
    cost = 2 * (costs.taker_fee_bps + costs.slippage_bps + costs.assumed_half_spread_bps) / 1e4
    out = []
    for h in horizons:
        barriers, labels = [], []
        for i in range(60, len(mids) - h, sample_every):
            rv = statistics.pstdev(rets[i - 60:i]) * math.sqrt(MINUTES_PER_YEAR)
            b = barrier_sigma * rv * math.sqrt(h / MINUTES_PER_YEAR)
            if b <= 0:
                continue
            y = barrier_label(times, mids, times[i], mids[i], b, h * 60_000)
            if y:
                barriers.append(b)
                labels.append(y)
        med = statistics.median(barriers)
        n = len(labels)
        out.append({
            "horizon_min": h, "samples": n, "median_barrier_bps": med * 1e4, "round_trip_cost_bps": cost * 1e4,
            "breakeven_hit_rate": (med + cost) / (2 * med) if med > cost else None,
            "p_up_first": labels.count("long") / n, "p_down_first": labels.count("short") / n,
            "p_neither": labels.count("neutral") / n,
        })
    return out


@dataclass
class SweepResult:
    accuracy: float
    reported_p: float
    trades: int
    hit_rate: float | None
    net_pnl_pct: float
    fees_pct: float
    max_dd_pct: float
    kill_switch: bool
    exit_reasons: dict


def oracle_jev(times: list[int], mids: list[float], accuracy: float, reported_p: float, horizon_min: float,
               barrier_sigma: float, seed: int) -> FakeJev:
    """Stand-in decider for the accuracy sweep. It peeks at the future label and answers correctly with
    probability `accuracy`. Only this sweep looks ahead; the state engine and policy never do."""
    rng = random.Random(seed)
    cache: dict[tuple, str] = {}

    def fn(name: str, q: dict, state: dict) -> dict:
        key, kind = name.split("__")
        s = state[key]
        if kind == "direction":
            t_ms = _parse_t(state["t"])
            ck = (key, t_ms)
            if ck not in cache:
                rv = (s["vol"]["rv1h_pct"] or 0) / 100
                b = barrier_sigma * rv * math.sqrt(horizon_min / MINUTES_PER_YEAR)
                truth = barrier_label(times, mids, t_ms, s["px"]["mid"], b, int(horizon_min * 60_000)) or "neutral"
                if truth == "neutral":
                    truth = rng.choice(["long", "short"])
                cache[ck] = truth if rng.random() < accuracy else ("short" if truth == "long" else "long")
            pick = cache[ck]
            rest = (1 - reported_p) / 2
            return choice_answer({"long": rest, "short": rest, "neutral": rest} | {pick: reported_p})
        if kind == "regime":
            return choice_answer({"trending": 0.7, "mean_reverting": 0.1, "high_vol": 0.15, "crisis": 0.05})
        if kind == "risk_state":
            return choice_answer({"safe": 0.9, "near_limit": 0.08, "reduce": 0.02})
        if kind == "toxic_flow":
            return noul_answer(0.1)
        return score_answer([0.02, 0.08, 0.3, 0.6])

    return FakeJev(fn, model=f"oracle-acc{accuracy}")


def _parse_t(s: str) -> int:
    from .candidates import parse_iso

    return parse_iso(s)


def run_sweep(symbol: str, rows: list[list[str]], schema: dict, limits: RiskLimits, policy_cfg: PolicyConfig,
              costs: CostConfig, accuracies: list[float], reported_p: float = 0.92, candle_ms: int = 900_000,
              equity: float = 100_000.0, seed: int = 7) -> list[SweepResult]:
    times, mids = closes(rows)
    cand = [c for c in load_candidates(schema) if c.symbol == symbol]
    if not cand:
        raise ValueError(f"no candidate for {symbol}")
    horizon_min = schema["horizon_candles"] * schema["candle_seconds"] / 60
    results = []
    for acc in accuracies:
        tmp = Path(tempfile.mkdtemp(prefix="jevbt-"))
        ks = KillSwitch(tmp)
        ks.arm("backtest", "automatic arm for replay")
        engines = {symbol: StateEngine(symbol, cand[0].state_key, limits.max_snapshot_age_ms, limits.max_drawdown_pct)}
        broker = PaperBroker(equity, costs.taker_fee_bps, costs.slippage_bps, costs.assumed_half_spread_bps)
        loop = TradingLoop(
            schema=schema, candidates=cand, engines=engines,
            jev=oracle_jev(times, mids, acc, reported_p, horizon_min, schema["barrier_sigma"], seed),
            policy=Policy(policy_cfg, costs, horizon_min, schema["barrier_sigma"]),
            risk=RiskLayer(limits, ks), broker=broker, journal=Journal(tmp / "journal", fsync=False),
            calibration=CalibrationMap(), escalator=Escalator(None),
            tracker=AccountTracker(tmp / "account.json"), brackets=BracketStore(tmp / "brackets.json"),
        )
        curve = []

        def step(t: int) -> None:
            loop.step(t)
            m = engines[symbol].last_mid
            curve.append(broker.equity({symbol: m} if m else {}))

        run_replay(kline_events(symbol, rows), engines, step, candle_ms)
        peak, mdd = equity, 0.0
        for e in curve:
            peak = max(peak, e)
            mdd = max(mdd, (peak - e) / peak)
        trades = round_trips([{**f.__dict__, "ts_ms": f.ts_ms, "reason": f.order_reason} for f in broker.fills])
        wins = sum(t["gross_pnl"] > 0 for t in trades)
        results.append(SweepResult(
            accuracy=acc, reported_p=reported_p, trades=len(trades),
            hit_rate=wins / len(trades) if trades else None,
            net_pnl_pct=(curve[-1] / equity - 1) * 100 if curve else 0.0,
            fees_pct=sum(f.fee for f in broker.fills) / equity * 100, max_dd_pct=mdd * 100,
            kill_switch=ks.status["tripped"],
            exit_reasons=dict(Counter(t["exit_reason"].split(":")[0] for t in trades)),
        ))
    return results
