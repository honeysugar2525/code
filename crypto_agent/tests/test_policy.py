import dataclasses

import pytest
from conftest import T0, account

from jevtrader.calibration import CalibrationMap
from jevtrader.candidates import load_candidates
from jevtrader.config import ConfigError, PolicyConfig
from jevtrader.jev_schema import CandidateDecision
from jevtrader.policy import Policy, kelly_three_outcome
from jevtrader.state_engine import Snapshot
from jevtrader.types import Direction, Position, Regime, RiskState


def snap(symbol="BTCUSDT", mid=60_000.0, rv=0.45, spread_bps=1.0, allowed=("long", "short"), crisis=()):
    return Snapshot(symbol, "BTC", T0, T0, T0, mid, spread_bps, rv, -1.0, tuple(crisis),
                    {"ctx": {"allowed": list(allowed)}}, 300)


def decision(direction="long", p=0.93, setup=2.5, risk="safe", toxic=0.1, regime="trending", symbol="BTCUSDT",
             conf=None):
    others = [d for d in ("long", "short", "neutral") if d != direction]
    probs = {direction: p, others[0]: (1 - p) * 0.3, others[1]: (1 - p) * 0.7}
    conf = (p - 1 / 3) / (2 / 3) if conf is None else conf
    return CandidateDecision("F1_BTC", symbol, Regime(regime), {}, Direction(direction), probs, conf, toxic,
                             setup, 0.8, {}, RiskState(risk), {}, "test")


@pytest.fixture
def pol(policy_cfg, costs):
    return Policy(policy_cfg, costs, horizon_min=240, barrier_sigma=1.0)


@pytest.fixture
def btc(schema):
    return load_candidates(schema)[0]


def test_all_gates_pass_opens_with_bracket(pol, btc):
    i = pol.decide(decision(), snap(), btc, account(), RiskState.SAFE, CalibrationMap(), T0)
    assert i.kind == "open" and i.direction is Direction.LONG
    assert i.take_profit > 60_000 > i.stop_loss
    assert i.target_notional > 0
    assert i.sizing["fraction"] == pytest.approx(0.25 * i.sizing["kelly_full"] * btc.size_multiplier)


@pytest.mark.parametrize("kw,needle", [
    ({"setup": 1.9}, "setup_quality"),
    ({"p": 0.86}, "direction_confidence"),
    ({"risk": "near_limit"}, "risk_state"),
    ({"toxic": 0.6}, "toxic_flow"),
    ({"direction": "neutral"}, "neutral"),
    ({"regime": "crisis"}, "crisis"),
])
def test_each_gate_blocks(pol, btc, kw, needle):
    i = pol.decide(decision(**kw), snap(), btc, account(), RiskState.SAFE, CalibrationMap(), T0)
    assert i.kind == "hold"
    assert any(needle in r for r in i.reasons)


def test_confidence_threshold_is_strictly_greater_than_080(pol, btc):
    i = pol.decide(decision(p=0.87, conf=0.80), snap(), btc, account(), RiskState.SAFE, CalibrationMap(), T0)
    assert i.kind == "hold"
    j = pol.decide(decision(p=0.87, conf=0.8001), snap(), btc, account(), RiskState.SAFE, CalibrationMap(), T0)
    assert j.kind == "open"


def test_code_risk_state_overrides_model(pol, btc):
    i = pol.decide(decision(risk="safe"), snap(), btc, account(), RiskState.NEAR_LIMIT, CalibrationMap(), T0)
    assert i.kind == "hold"


def test_direction_not_allowed_by_candidate(pol, btc):
    i = pol.decide(decision(), snap(allowed=("short",)), btc, account(), RiskState.SAFE, CalibrationMap(), T0)
    assert i.kind == "hold"


def test_no_trade_when_barrier_is_smaller_than_costs(pol, btc):
    i = pol.decide(decision(), snap(rv=0.02), btc, account(), RiskState.SAFE, CalibrationMap(), T0)
    assert i.kind == "hold"
    assert any("cost" in r for r in i.reasons)


def test_reduce_state_cuts_open_position(pol, btc):
    acct = account(positions={"BTCUSDT": Position("BTCUSDT", 1.0, 60_000)})
    i = pol.decide(decision(), snap(), btc, acct, RiskState.REDUCE, CalibrationMap(), T0)
    assert i.kind == "reduce" and i.reduce_fraction == 0.5


def test_quarter_kelly_is_the_ceiling():
    with pytest.raises(ConfigError):
        PolicyConfig(kelly_fraction=0.3)
    with pytest.raises(ConfigError):
        PolicyConfig(min_direction_confidence=0.7)
    with pytest.raises(ConfigError):
        PolicyConfig(min_setup_quality=1.5)


def test_kelly_three_outcome():
    assert kelly_three_outcome(0.5, 0.5, 0.0, 0.01, 0.01, 0.0) == 0.0
    assert kelly_three_outcome(0.4, 0.6, 0.0, 0.01, 0.01, 0.0) == 0.0
    f = kelly_three_outcome(0.6, 0.4, 0.0, 0.01, 0.01, 0.0)
    assert f == pytest.approx((0.6 - 0.4) / 0.01, rel=0.05)
    assert kelly_three_outcome(0.55, 0.40, 0.05, 0.008, 0.012, 0.002) == 0.0


def test_calibration_can_only_shrink_win_probability(pol, btc):
    cal = CalibrationMap.fit([({"long": 0.95, "short": 0.03, "neutral": 0.02}, "short")] * 500, "direction")
    i = pol.decide(decision(p=0.95), snap(), btc, account(), RiskState.SAFE, cal, T0)
    assert i.kind == "hold"
    assert "no edge after costs" in i.reasons


def test_escalation_on_low_confidence_only_when_something_is_at_stake(pol, btc):
    flat = pol.decide(decision(p=0.5, setup=1.0), snap(), btc, account(), RiskState.SAFE, CalibrationMap(), T0)
    assert flat.escalate is None
    acct = account(positions={"BTCUSDT": Position("BTCUSDT", 1.0, 60_000)})
    held = pol.decide(decision(p=0.5, setup=1.0), snap(), btc, acct, RiskState.SAFE, CalibrationMap(), T0)
    assert held.escalate == "low_direction_confidence"


def test_escalation_on_regime_flip_to_crisis(pol, btc):
    i = pol.decide(decision(regime="crisis"), snap(), btc, account(), RiskState.SAFE, CalibrationMap(), T0,
                   prev_regime=Regime.TRENDING)
    assert i.escalate == "regime_flipped_to_crisis"
    j = pol.decide(decision(regime="crisis"), snap(), btc, account(), RiskState.SAFE, CalibrationMap(), T0,
                   prev_regime=Regime.CRISIS)
    assert j.escalate is None


def test_scoring_only_candidate_never_opens(pol, schema):
    ena = [c for c in load_candidates(schema) if c.id == "F6_ENA"][0]
    ena = dataclasses.replace(ena, symbol="BTCUSDT")
    i = pol.decide(decision(), snap(), ena, account(), RiskState.SAFE, CalibrationMap(), T0)
    assert i.kind == "hold"
