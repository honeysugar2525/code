import json

import pytest
from conftest import MIN, T0, book, feed_path

from jevtrader.brain import BrainVerdict, Escalator, sanitize_verdict
from jevtrader.broker import PaperBroker
from jevtrader.calibration import CalibrationMap
from jevtrader.candidates import load_candidates
from jevtrader.jev_client import FakeJev, JevError, choice_answer, noul_answer, score_answer
from jevtrader.journal import Journal
from jevtrader.loop import AccountTracker, BracketStore, TradingLoop
from jevtrader.policy import Policy
from jevtrader.risk import KillSwitch, RiskLayer
from jevtrader.state_engine import StateEngine


def answers(direction_probs, setup=(0.02, 0.08, 0.3, 0.6), risk=(0.9, 0.08, 0.02), regime="trending", toxic=0.1):
    def fn(name, q, state):
        kind = name.split("__")[1]
        if kind == "regime":
            p = {"trending": 0.1, "mean_reverting": 0.1, "high_vol": 0.1, "crisis": 0.1}
            p[regime] = 0.7
            return choice_answer(p)
        if kind == "direction":
            return choice_answer(dict(direction_probs))
        if kind == "risk_state":
            return choice_answer(dict(zip(("safe", "near_limit", "reduce"), risk)))
        if kind == "toxic_flow":
            return noul_answer(toxic)
        return score_answer(list(setup))
    return fn


LONG = {"neutral": 0.03, "long": 0.95, "short": 0.02}
UNSURE = {"neutral": 0.4, "long": 0.35, "short": 0.25}


class ScriptedBrain:
    model = "scripted"

    def __init__(self, out):
        self.out = out
        self.requests = []

    def escalate(self, req):
        self.requests.append(req)
        return sanitize_verdict(req, self.out, self.model)

    def rewrite_schema(self, review, schema):
        raise NotImplementedError


def make_loop(tmp_path, schema, limits, policy_cfg, costs, jev, brain=None, arm=True):
    ks = KillSwitch(tmp_path)
    if arm:
        ks.arm("op", "test")
    risk = RiskLayer(limits, ks)
    cands = load_candidates(schema)
    engines = {"BTCUSDT": StateEngine("BTCUSDT", "BTC")}
    pol = Policy(policy_cfg, costs, horizon_min=60, barrier_sigma=1.0)
    return TradingLoop(
        schema=schema, candidates=cands, engines=engines, jev=jev, policy=pol, risk=risk,
        broker=PaperBroker(100_000), journal=Journal(tmp_path / "journal", fsync=False),
        calibration=CalibrationMap(), escalator=Escalator(brain, synchronous=True),
        tracker=AccountTracker(tmp_path / "account.json"), brackets=BracketStore(tmp_path / "brackets.json"),
    )


def records(tmp_path, type_):
    out = []
    for p in (tmp_path / "journal").glob("*.jsonl"):
        out += [json.loads(line) for line in p.read_text().splitlines() if json.loads(line)["type"] == type_]
    return out


def warm(loop, minutes=300):
    mid = feed_path(loop.engines["BTCUSDT"], "BTCUSDT", T0, minutes, wiggle_bps=8.0)
    return T0 + (minutes - 1) * MIN + 1_000, mid


def test_one_batched_jev_call_and_open_then_take_profit(tmp_path, schema, limits, policy_cfg, costs):
    jev = FakeJev(answers(LONG))
    loop = make_loop(tmp_path, schema, limits, policy_cfg, costs, jev)
    t, mid = warm(loop)
    loop.step(t)
    assert len(jev.calls) == 1
    state, questions = jev.calls[0]
    assert set(state) == {"t", "BTC"} and all(k.startswith("BTC__") for k in questions)
    pos = loop.broker.positions()["BTCUSDT"]
    assert pos.qty > 0
    b = loop.brackets.d["BTCUSDT"]
    assert b["tp"] > mid > b["sl"]
    notional = pos.qty * mid
    assert notional <= limits.max_order_notional_pct / 100 * 100_000 + 1

    loop.jev = FakeJev(answers(UNSURE))
    up = b["tp"] * 1.001
    loop.engines["BTCUSDT"].on_book(book("BTCUSDT", t + MIN - 100, up))
    loop.step(t + MIN)
    assert loop.broker.positions() == {}
    fills = records(tmp_path, "fill")
    assert [f["reason"] for f in fills] == ["policy open", "take_profit"]


def test_jev_failure_places_no_orders(tmp_path, schema, limits, policy_cfg, costs):
    class Broken:
        model = "x"

        def evaluate(self, state, questions):
            raise JevError("timeout")

    loop = make_loop(tmp_path, schema, limits, policy_cfg, costs, Broken())
    t, _ = warm(loop)
    loop.step(t)
    assert loop.broker.positions() == {}
    assert records(tmp_path, "jev_error")


def test_unarmed_kill_switch_places_no_orders(tmp_path, schema, limits, policy_cfg, costs):
    loop = make_loop(tmp_path, schema, limits, policy_cfg, costs, FakeJev(answers(LONG)), arm=False)
    t, _ = warm(loop)
    loop.step(t)
    assert loop.broker.positions() == {}


def test_tripped_kill_switch_flattens_everything(tmp_path, schema, limits, policy_cfg, costs):
    loop = make_loop(tmp_path, schema, limits, policy_cfg, costs, FakeJev(answers(LONG)))
    t, _ = warm(loop)
    loop.step(t)
    assert loop.broker.positions()
    (tmp_path / "KILL").write_text("operator")
    loop.engines["BTCUSDT"].on_book(book("BTCUSDT", t + MIN - 100, loop.engines["BTCUSDT"].last_mid))
    loop.step(t + MIN)
    assert loop.broker.positions() == {}
    assert records(tmp_path, "halted")


def test_low_confidence_with_position_escalates_and_brain_can_only_cut(tmp_path, schema, limits, policy_cfg, costs):
    brain = ScriptedBrain({"action": "flatten", "reduce_fraction": 1.0, "regime_read": "crisis", "rationale": "x"})
    loop = make_loop(tmp_path, schema, limits, policy_cfg, costs, FakeJev(answers(LONG)), brain)
    t, _ = warm(loop)
    loop.step(t)
    assert loop.broker.positions()
    loop.jev = FakeJev(answers(UNSURE))
    e = loop.engines["BTCUSDT"]
    e.on_book(book("BTCUSDT", t + MIN - 100, e.last_mid))
    loop.step(t + MIN)
    assert brain.requests and brain.requests[0].reason == "low_direction_confidence"
    e.on_book(book("BTCUSDT", t + 2 * MIN - 100, e.last_mid))
    loop.step(t + 2 * MIN)
    assert loop.broker.positions() == {}
    assert records(tmp_path, "brain_verdict")[0]["action"] == "flatten"


def test_brain_output_cannot_open_or_enlarge():
    from jevtrader.brain import EscalationRequest
    req = EscalationRequest("F1", "BTCUSDT", "r", T0, {}, {}, {"qty": 0.0}, "t")
    v = sanitize_verdict(req, {"action": "open_long", "reduce_fraction": 5, "regime_read": "moon"}, "m")
    assert (v.action, v.reduce_fraction, v.regime_read) == ("hold", 0.0, "unknown")
    held = EscalationRequest("F1", "BTCUSDT", "r", T0, {}, {}, {"qty": 1.0}, "t")
    v = sanitize_verdict(held, {"action": "reduce", "reduce_fraction": 7, "regime_read": "crisis"}, "m")
    assert (v.action, v.reduce_fraction) == ("reduce", 1.0)


def test_escalator_cooldown_and_daily_cap():
    brain = ScriptedBrain({"action": "hold", "reduce_fraction": 0, "regime_read": "trending", "rationale": ""})
    esc = Escalator(brain, cooldown_ms=10 * MIN, max_per_day=2, synchronous=True)
    from jevtrader.brain import EscalationRequest

    def req(sym, t):
        return EscalationRequest("F", sym, "r", t, {}, {}, {"qty": 1}, "t")
    assert esc.maybe_submit(req("A", T0), "d") == "completed"
    assert esc.maybe_submit(req("A", T0 + MIN), "d") == "skipped: cooldown"
    assert esc.maybe_submit(req("B", T0), "d") == "completed"
    assert esc.maybe_submit(req("C", T0), "d") == "skipped: daily cap"
    assert len(esc.poll(T0)) == 2


def test_escalator_turns_brain_errors_into_hold():
    class Boom:
        model = "boom"

        def escalate(self, req):
            raise RuntimeError("api down")
    from jevtrader.brain import EscalationRequest
    esc = Escalator(Boom(), synchronous=True)
    esc.maybe_submit(EscalationRequest("F", "A", "r", T0, {}, {}, {"qty": 1}, "t"), "d")
    (v,) = esc.poll(T0)
    assert isinstance(v, BrainVerdict) and v.action == "hold"


def test_high_water_mark_survives_restart(tmp_path):
    p = tmp_path / "acct.json"
    AccountTracker(p).update(120_000, {}, T0)
    a = AccountTracker(p).update(100_000, {}, T0 + MIN)
    assert a.high_water_mark == 120_000
    assert a.drawdown_pct == pytest.approx(16.6667, rel=1e-3)
