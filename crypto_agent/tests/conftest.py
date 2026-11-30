import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from jevtrader.config import CostConfig, PolicyConfig, RiskLimits, load_risk_limits  # noqa: E402
from jevtrader.types import Account, BookUpdate, Trade  # noqa: E402

T0 = 1_795_996_800_000  # 2026-11-30T00:00:00Z
MIN = 60_000


@pytest.fixture
def schema():
    return json.loads((ROOT / "config/schemas/candidates.v1.json").read_text())


@pytest.fixture
def limits() -> RiskLimits:
    return load_risk_limits(ROOT / "config/risk.toml")


@pytest.fixture
def policy_cfg() -> PolicyConfig:
    return PolicyConfig()


@pytest.fixture
def costs() -> CostConfig:
    return CostConfig()


def account(equity=100_000.0, hwm=None, day_start=None, positions=None, day="2026-11-30") -> Account:
    return Account(equity=equity, high_water_mark=hwm or equity, day_start_equity=day_start or equity, day=day,
                   positions=positions or {})


def book(symbol, ms, mid, spread_bps=1.0, bid_qty=5.0, ask_qty=5.0, levels=10, step_bps=1.0):
    half = mid * spread_bps / 2e4
    step = mid * step_bps / 1e4
    bids = tuple((mid - half - i * step, bid_qty) for i in range(levels))
    asks = tuple((mid + half + i * step, ask_qty) for i in range(levels))
    return BookUpdate(symbol, ms, ms, bids, asks)


def feed_path(engine, symbol, start_ms, minutes, mid0=60_000.0, drift_bps=0.0, wiggle_bps=5.0, buy_share=0.5,
              trade_quote=50_000.0):
    """Deterministic price path: one book update and two trades per minute."""
    mid = mid0
    for i in range(minutes):
        t = start_ms + i * MIN
        mid = mid * (1 + drift_bps / 1e4) * (1 + wiggle_bps / 1e4 * math.sin(i * 1.7))
        engine.on_book(book(symbol, t, mid))
        q = trade_quote / mid
        engine.on_trade(Trade(symbol, t + 10, t + 10, mid, q * buy_share * 2, True))
        engine.on_trade(Trade(symbol, t + 20, t + 20, mid, q * (1 - buy_share) * 2, False))
    return mid
