from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .candidates import Candidate
from .types import Direction, Regime, RiskState

QUESTION_KINDS = ("regime", "direction", "toxic_flow", "setup_quality", "risk_state")
SCORE_LEVELS = 4
EXPECTED_CHOICES = {
    "regime": {r.value for r in Regime},
    "direction": {d.value for d in Direction},
    "risk_state": {r.value for r in RiskState},
}
EXPECTED_TYPES = {
    "regime": "choice",
    "direction": "choice",
    "toxic_flow": "noul",
    "setup_quality": "score",
    "risk_state": "choice",
}
SEP = "__"
_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
PROB_SUM_TOLERANCE = 0.05


class SchemaError(ValueError):
    pass


class JevAnswerError(ValueError):
    pass


def render(template: str, values: dict[str, object]) -> str:
    return _PLACEHOLDER.sub(lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0), template)


def validate_schema(schema: dict) -> None:
    qs = schema.get("questions")
    if not isinstance(qs, dict) or set(qs) != set(QUESTION_KINDS):
        raise SchemaError(f"questions must be exactly {QUESTION_KINDS}")
    for kind, q in qs.items():
        if q.get("type") != EXPECTED_TYPES[kind]:
            raise SchemaError(f"{kind}: type must be {EXPECTED_TYPES[kind]}")
        if not isinstance(q.get("instructions"), str) or not q["instructions"].strip():
            raise SchemaError(f"{kind}: instructions must be a non-empty string")
        crit = q.get("criteria")
        if kind in EXPECTED_CHOICES:
            if not isinstance(crit, dict) or set(crit) != EXPECTED_CHOICES[kind]:
                raise SchemaError(f"{kind}: options must be exactly {sorted(EXPECTED_CHOICES[kind])}")
        elif kind == "setup_quality":
            if not isinstance(crit, list) or len(crit) != SCORE_LEVELS:
                raise SchemaError(f"setup_quality must have {SCORE_LEVELS} levels")
        elif kind == "toxic_flow":
            if not isinstance(crit, dict) or set(crit) - {"true", "false"}:
                raise SchemaError("toxic_flow criteria keys must be true/false")
        texts = [q["instructions"]] + (list(crit.values()) if isinstance(crit, dict) else list(crit))
        if any(not isinstance(t, str) or len(t) > 1200 for t in texts):
            raise SchemaError(f"{kind}: every text must be a string of at most 1200 characters")
    for k in ("horizon_candles", "candle_seconds", "barrier_sigma"):
        if not isinstance(schema.get(k), (int, float)) or schema[k] <= 0:
            raise SchemaError(f"{k} must be a positive number")


def question_name(c: Candidate, kind: str) -> str:
    return f"{c.state_key}{SEP}{kind}"


def compile_questions(schema: dict, candidates: list[Candidate]) -> dict[str, dict]:
    validate_schema(schema)
    horizon_min = int(schema["horizon_candles"] * schema["candle_seconds"] / 60)
    out: dict[str, dict] = {}
    for c in candidates:
        vals = {"key": c.state_key, "symbol": c.symbol, "thesis": c.thesis, "entry": c.entry,
                "horizon_min": horizon_min, "barrier_sigma": schema["barrier_sigma"]}
        for kind, q in schema["questions"].items():
            crit = q["criteria"]
            if isinstance(crit, dict):
                crit = {k: render(v, vals) for k, v in crit.items()}
            else:
                crit = [render(v, vals) for v in crit]
            out[question_name(c, kind)] = {"type": q["type"], "instructions": render(q["instructions"], vals), "criteria": crit}
    return out


def build_request(model: str, state: dict, questions: dict[str, dict]) -> dict:
    return {"model": model, "state": state, "questions": questions}


@dataclass(frozen=True)
class CandidateDecision:
    candidate_id: str
    symbol: str
    regime: Regime
    regime_probs: dict[str, float]
    direction: Direction
    direction_probs: dict[str, float]
    direction_confidence: float
    toxic_p: float
    setup_score: float
    setup_confidence: float
    setup_probs: dict[str, float]
    risk_state: RiskState
    risk_probs: dict[str, float]
    model: str

    @property
    def toxic_flow(self) -> bool:
        return self.toxic_p >= 0.5

    def to_dict(self) -> dict:
        return {
            "candidate_id": self.candidate_id, "symbol": self.symbol, "model": self.model,
            "regime": self.regime.value, "regime_probs": self.regime_probs,
            "direction": self.direction.value, "direction_probs": self.direction_probs,
            "direction_confidence": self.direction_confidence, "toxic_p": self.toxic_p,
            "setup_score": self.setup_score, "setup_confidence": self.setup_confidence, "setup_probs": self.setup_probs,
            "risk_state": self.risk_state.value, "risk_probs": self.risk_probs,
        }


def _prob(x: object) -> float:
    if not isinstance(x, (int, float)) or not math.isfinite(x) or not 0 <= x <= 1:
        raise JevAnswerError(f"bad probability {x!r}")
    return float(x)


def _probs(d: object, expected: set[str]) -> dict[str, float]:
    if not isinstance(d, dict) or set(d) != expected:
        raise JevAnswerError(f"probabilities keys {sorted(d) if isinstance(d, dict) else d} != {sorted(expected)}")
    out = {k: _prob(v) for k, v in d.items()}
    if abs(sum(out.values()) - 1) > PROB_SUM_TOLERANCE:
        raise JevAnswerError(f"probabilities sum to {sum(out.values()):.3f}")
    return out


def _choice(ans: object, expected: set[str]) -> tuple[str, dict[str, float], float]:
    if not isinstance(ans, dict) or ans.get("type") != "choice" or ans.get("choice") not in expected:
        raise JevAnswerError(f"bad choice answer {ans!r}")
    return ans["choice"], _probs(ans.get("probabilities"), expected), _prob(ans.get("confidence"))


def parse_candidate(answers: dict, c: Candidate, model: str) -> CandidateDecision:
    def get(kind: str) -> dict:
        a = answers.get(question_name(c, kind))
        if a is None:
            raise JevAnswerError(f"missing answer {question_name(c, kind)}")
        return a

    regime, regime_p, _ = _choice(get("regime"), EXPECTED_CHOICES["regime"])
    direction, dir_p, dir_conf = _choice(get("direction"), EXPECTED_CHOICES["direction"])
    risk, risk_p, _ = _choice(get("risk_state"), EXPECTED_CHOICES["risk_state"])
    tox = get("toxic_flow")
    if tox.get("type") != "noul":
        raise JevAnswerError("toxic_flow answer is not a noul")
    sq = get("setup_quality")
    if sq.get("type") != "score":
        raise JevAnswerError("setup_quality answer is not a score")
    levels = {str(i) for i in range(SCORE_LEVELS)}
    sq_probs = _probs(sq.get("probabilities"), levels)
    score = sq.get("score")
    if not isinstance(score, (int, float)) or not math.isfinite(score) or not 0 <= score <= SCORE_LEVELS - 1:
        raise JevAnswerError(f"bad score {score!r}")
    return CandidateDecision(
        candidate_id=c.id, symbol=c.symbol,
        regime=Regime(regime), regime_probs=regime_p,
        direction=Direction(direction), direction_probs=dir_p, direction_confidence=dir_conf,
        toxic_p=_prob(tox.get("noul")),
        setup_score=float(score), setup_confidence=_prob(sq.get("confidence")), setup_probs=sq_probs,
        risk_state=RiskState(risk), risk_probs=risk_p,
        model=model,
    )


def parse_answers(response: dict, candidates: list[Candidate]) -> dict[str, CandidateDecision | JevAnswerError]:
    answers = response.get("answers") if isinstance(response, dict) else None
    model = response.get("model", "?") if isinstance(response, dict) else "?"
    out: dict[str, CandidateDecision | JevAnswerError] = {}
    for c in candidates:
        try:
            if not isinstance(answers, dict):
                raise JevAnswerError("response has no answers")
            out[c.id] = parse_candidate(answers, c, model)
        except JevAnswerError as e:
            out[c.id] = e
    return out
