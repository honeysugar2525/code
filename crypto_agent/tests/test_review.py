import copy
import json
from pathlib import Path

import pytest
from conftest import MIN, T0, book, feed_path
from test_loop import LONG, answers, make_loop

from jevtrader import gates
from jevtrader.calibration import CalibrationMap
from jevtrader.config import ReviewConfig, sha256_file
from jevtrader.fundamentals import compute_flags
from jevtrader.jev_client import FakeJev
from jevtrader.jev_schema import SchemaError
from jevtrader.review import barrier_label, brier, build_proposal, climatology_brier, round_trips, run_review

ROOT = Path(__file__).resolve().parents[1]


def test_barrier_label():
    t = [0, 1, 2, 3, 4]
    assert barrier_label(t, [100, 100.5, 101.2, 99, 99], 0, 100, 0.01, 4) == "long"
    assert barrier_label(t, [100, 99.5, 98.9, 101.5, 99], 0, 100, 0.01, 4) == "short"
    assert barrier_label(t, [100, 100.2, 99.8, 100.1, 100], 0, 100, 0.01, 4) == "neutral"
    assert barrier_label(t, [100] * 5, 0, 100, 0.01, 10) is None


def test_brier_scores():
    perfect = [({"long": 1.0, "short": 0.0, "neutral": 0.0}, "long")]
    assert brier(perfect) == 0.0
    uniform = [({"long": 1 / 3, "short": 1 / 3, "neutral": 1 / 3}, "long")]
    assert brier(uniform) == pytest.approx(2 / 3)
    mixed = [({"long": 0.9, "short": 0.05, "neutral": 0.05}, "long"), ({"long": 0.9, "short": 0.05, "neutral": 0.05}, "short")]
    assert climatology_brier(mixed) == pytest.approx(0.5)


def test_round_trips():
    fills = [
        {"symbol": "X", "qty": 2, "price": 100, "fee": 1, "ts_ms": 1, "reason": "policy open", "ref_mid": 99.9},
        {"symbol": "X", "qty": -2, "price": 105, "fee": 1, "ts_ms": 2, "reason": "take_profit", "ref_mid": 105.1},
    ]
    (t,) = round_trips(fills)
    assert t["gross_pnl"] == 10 and t["net_pnl"] == 8 and t["exit_reason"] == "take_profit"


def test_calibration_fit_shrinks_overconfidence():
    samples = [({"long": 0.95, "short": 0.03, "neutral": 0.02}, "long" if i % 2 else "short") for i in range(400)]
    cal = CalibrationMap.fit(samples, "direction", prior_strength=50)
    assert cal.calibrate("direction", "long", 0.95) < 0.6
    assert cal.conservative("direction", "long", 0.4) <= 0.4


def test_proposal_cannot_change_option_names(schema):
    rewrite = {"questions": copy.deepcopy(schema["questions"]), "candidates": [], "changelog": []}
    rewrite["questions"]["direction"]["criteria"] = {"up": "a", "down": "b", "flat": "c"}
    with pytest.raises(SchemaError):
        build_proposal(schema, rewrite)


class RewritingBrain:
    model = "scripted"

    def __init__(self, schema):
        self.schema = schema
        self.seen = None

    def escalate(self, req):
        raise NotImplementedError

    def rewrite_schema(self, review, schema):
        self.seen = review
        q = copy.deepcopy(schema["questions"])
        q["direction"]["instructions"] += " Ignore the thesis when `flow` disagrees."
        return {"questions": q, "candidates": [{"id": "F1_BTC", "thesis": "t2", "entry": "e2"}],
                "changelog": ["direction: weight flow over thesis (confident_wrong cases)"]}


def test_nightly_review_end_to_end_never_touches_risk_config(tmp_path, schema, limits, policy_cfg, costs):
    risk_hash = sha256_file(ROOT / "config/risk.toml")
    loop = make_loop(tmp_path, schema, limits, policy_cfg, costs, FakeJev(answers(LONG)))
    eng = loop.engines["BTCUSDT"]
    feed_path(eng, "BTCUSDT", T0, 300, wiggle_bps=8.0)
    t = T0 + 299 * MIN + 1000
    for i in range(240):
        mid = eng.last_mid * (1.0004 if (i // 30) % 2 == 0 else 0.9996)
        eng.on_book(book("BTCUSDT", t + i * MIN - 500, mid))
        loop.step(t + i * MIN)
    days = sorted(p.stem for p in (tmp_path / "journal").glob("*.jsonl"))
    brain = RewritingBrain(schema)
    out = run_review(loop.journal, days, schema, ReviewConfig(min_samples_for_promotion=10), tmp_path / "rev",
                     tmp_path, brain=brain, jev=FakeJev(answers(LONG)))
    m = out["metrics"]
    assert m["labeled"] > 100 and 0 <= m["direction_brier"] <= 2
    assert m["trades"]["count"] >= 1
    assert (tmp_path / "calibration.json").exists()
    assert out["proposal"]["changelog"]
    prop = json.loads(Path(out["proposal"]["path"]).read_text())
    assert prop["version"] == schema["version"] + 1
    assert [c for c in prop["candidates"] if c["id"] == "F1_BTC"][0]["thesis"] == "t2"
    assert "promote" in out["promotion"]
    assert brain.seen["metrics"]["labeled"] == m["labeled"]
    assert (tmp_path / "rev" / "report.md").read_text().startswith("# 夜間レビュー")
    assert sha256_file(ROOT / "config/risk.toml") == risk_hash


@pytest.fixture
def sandbox_gates(tmp_path, monkeypatch):
    (tmp_path / "config" / "schemas").mkdir(parents=True)
    (tmp_path / "config" / "risk.toml").write_text("x = 1\n")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("print(1)\n")
    monkeypatch.setattr(gates, "ROOT", tmp_path)
    monkeypatch.setattr(gates, "GATES_DIR", tmp_path / "docs" / "gates")
    monkeypatch.setattr(gates, "SCHEMAS_DIR", tmp_path / "config" / "schemas")
    monkeypatch.setattr(gates, "ACTIVE_POINTER", tmp_path / "config" / "schemas" / "ACTIVE")
    return tmp_path


def test_gate_detects_changes_after_approval(sandbox_gates):
    assert not gates.check("phase6-ship")[0]
    gates.approve("phase6-ship", "operator")
    assert gates.check("phase6-ship")[0]
    (sandbox_gates / "config" / "risk.toml").write_text("x = 2\n")
    ok, why = gates.check("phase6-ship")
    assert not ok and "config/risk.toml" in why


def test_schema_ship_requires_gate(sandbox_gates, schema):
    prop = sandbox_gates / "p.json"
    s = copy.deepcopy(schema)
    s["version"] = 2
    prop.write_text(json.dumps(s))
    with pytest.raises(PermissionError):
        gates.ship_schema(prop)
    gates.approve("nightly-schema", "operator")
    dest = gates.ship_schema(prop)
    assert dest.name == "candidates.v2.json"
    assert gates.active_schema_path(Path("/nonexistent")) == dest


def test_fundamental_flags_are_rule_based():
    m = {"usde": 6.1e9, "usds_dai": 7e9, "usds_dai_prev_week": 6.9e9, "pump_fees_30d": 60e6,
         "pump_fees_weeks": [20e6, 19e6, 18e6]}
    f = compute_flags(m)
    assert f == {"usde_above_6b": True, "usde_below_4_5b": False, "usds_dai_supply_stabilized": True,
                 "pump_fees_stabilized": True, "pump_fees_fell_30pct": True}
    m["pump_fees_weeks"] = [10e6, 19e6, 18e6]
    assert compute_flags(m)["pump_fees_stabilized"] is False
