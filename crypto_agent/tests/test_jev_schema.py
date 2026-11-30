import copy
import json
from pathlib import Path

import pytest

from jevtrader.candidates import load_candidates
from jevtrader.jev_client import choice_answer, noul_answer, score_answer
from jevtrader.jev_schema import (
    QUESTION_KINDS,
    JevAnswerError,
    SchemaError,
    build_request,
    compile_questions,
    parse_answers,
    render,
    validate_schema,
)
from jevtrader.types import Direction, Regime, RiskState

OPENAPI = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "typesafe_openapi_excerpt.json"


def good_answer(name, q, state):
    kind = name.split("__")[1]
    if kind == "regime":
        return choice_answer({"trending": 0.7, "mean_reverting": 0.1, "high_vol": 0.15, "crisis": 0.05})
    if kind == "direction":
        return choice_answer({"neutral": 0.05, "long": 0.92, "short": 0.03})
    if kind == "risk_state":
        return choice_answer({"safe": 0.9, "near_limit": 0.08, "reduce": 0.02})
    if kind == "toxic_flow":
        return noul_answer(0.1)
    return score_answer([0.02, 0.08, 0.3, 0.6])


def test_compiles_one_batched_request_for_all_candidates(schema):
    cands = load_candidates(schema)
    qs = compile_questions(schema, cands)
    assert len(qs) == len(cands) * len(QUESTION_KINDS)
    for name, q in qs.items():
        key, kind = name.split("__")
        assert f"state.{key}" in q["instructions"]
        assert q["type"] in ("choice", "score", "noul")
        if q["type"] == "choice":
            assert isinstance(q["criteria"], dict) and 1 <= len(q["criteria"]) <= 255
        if q["type"] == "score":
            assert isinstance(q["criteria"], list) and 1 <= len(q["criteria"]) <= 10
        assert "{" not in q["instructions"]
    req = build_request("jev-1.14.0", {"t": "x"}, qs)
    assert set(req) == {"model", "state", "questions"}
    json.dumps(req, allow_nan=False)


def test_request_matches_typesafe_openapi_required_fields(schema):
    spec = json.loads(OPENAPI.read_text())
    req_schema = spec["SystemOneRequest"]
    cands = load_candidates(schema)
    req = build_request("jev-1.14.0", {"t": "x"}, compile_questions(schema, cands))
    assert set(req_schema["required"]) <= set(req)
    for q in req["questions"].values():
        assert set(spec[q["type"]]["required"]) <= set(q)


def test_schema_rejects_changed_option_sets(schema):
    bad = copy.deepcopy(schema)
    bad["questions"]["direction"]["criteria"]["buy"] = "x"
    with pytest.raises(SchemaError):
        validate_schema(bad)
    bad = copy.deepcopy(schema)
    bad["questions"]["setup_quality"]["criteria"].append("level 4")
    with pytest.raises(SchemaError):
        validate_schema(bad)
    bad = copy.deepcopy(schema)
    del bad["questions"]["toxic_flow"]
    with pytest.raises(SchemaError):
        validate_schema(bad)


def test_render_only_fills_known_placeholders():
    out = render("{key} {key.__class__} {unknown} {symbol}", {"key": "BTC", "symbol": "BTCUSDT"})
    assert out == "BTC {key.__class__} {unknown} BTCUSDT"


def test_parse_typed_decisions(schema):
    cands = load_candidates(schema)
    qs = compile_questions(schema, cands)
    resp = {"model": "jev-1.14.0", "answers": {n: good_answer(n, q, {}) for n, q in qs.items()}}
    out = parse_answers(resp, cands)
    d = out["F1_BTC"]
    assert d.regime is Regime.TRENDING
    assert d.direction is Direction.LONG
    assert d.direction_confidence == pytest.approx((0.92 - 1 / 3) / (2 / 3))
    assert d.risk_state is RiskState.SAFE
    assert d.toxic_flow is False
    assert d.setup_score == pytest.approx(2.48)


def test_malformed_answer_fails_closed_for_that_candidate_only(schema):
    cands = load_candidates(schema)
    qs = compile_questions(schema, cands)
    answers = {n: good_answer(n, q, {}) for n, q in qs.items()}
    answers["BTC__direction"] = {"type": "choice", "choice": "buy", "probabilities": {"buy": 1.0}, "confidence": 1}
    answers["ETH__toxic_flow"] = {"type": "noul", "noul": float("nan")}
    del answers["HYPE__regime"]
    answers["PUMP__direction"]["probabilities"]["long"] = 0.5
    out = parse_answers({"model": "m", "answers": answers}, cands)
    for cid in ("F1_BTC", "F2_ETHBTC", "F3_HYPE", "F4_PUMP"):
        assert isinstance(out[cid], JevAnswerError)
    assert not isinstance(out["F5_SKY"], JevAnswerError)
    assert all(isinstance(v, JevAnswerError) for v in parse_answers({"error": "x"}, cands).values())
