from __future__ import annotations

import json
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable, Protocol

from .jev_schema import EXPECTED_CHOICES, QUESTION_KINDS, SCORE_LEVELS


class BrainError(RuntimeError):
    pass


@dataclass(frozen=True)
class EscalationRequest:
    candidate_id: str
    symbol: str
    reason: str
    ts_ms: int
    snapshot: dict
    decision: dict
    position: dict
    thesis: str


@dataclass(frozen=True)
class BrainVerdict:
    candidate_id: str
    symbol: str
    action: str
    reduce_fraction: float
    regime_read: str
    rationale: str
    model: str

    @staticmethod
    def hold(req: EscalationRequest, why: str, model: str = "none") -> "BrainVerdict":
        return BrainVerdict(req.candidate_id, req.symbol, "hold", 0.0, "unknown", why, model)


ESCALATION_SYSTEM = """You are the slow, careful reviewer for an automated crypto trading system.
A fast model flagged one market for a deeper read. You see a compact numeric snapshot computed by code,
the fast model's typed answers, the current position and the written thesis.
You may only keep the position as it is (hold), cut part of it (reduce, with reduce_fraction between 0 and 1),
or close it (flatten). You cannot open or add to positions, and you cannot change any limit.
If there is no position, answer hold. Prefer cutting risk when the snapshot shows a disorderly market
or the thesis no longer fits the data. Keep the rationale under 80 words."""

ESCALATION_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["hold", "reduce", "flatten"]},
        "reduce_fraction": {"type": "number"},
        "regime_read": {"type": "string", "enum": sorted(EXPECTED_CHOICES["regime"])},
        "rationale": {"type": "string"},
    },
    "required": ["action", "reduce_fraction", "regime_read", "rationale"],
    "additionalProperties": False,
}

REWRITE_SYSTEM = """You maintain the question wording for a fast typed decision model (TypeSafe Jev).
Jev answers Choice, Score and Noul questions about a compact JSON market snapshot. It reads text literally,
is weak at arithmetic and date comparison, and does best when each question names the exact snapshot
fields to look at. You get last session's calibration metrics, the worst mistakes and the current wording.
Rewrite instructions and criteria to fix the observed mistakes. Keep every option name and the number of
score levels unchanged, keep the placeholders {key}, {symbol}, {thesis}, {entry}, {horizon_min} and
{barrier_sigma} where they are useful, and never put trading thresholds, sizes or limits in the text:
code owns those. Also rewrite each candidate's thesis and entry text if the evidence calls for it.
List each change and the metric it targets in the changelog."""


def _q_schema(kind: str) -> dict:
    if kind in EXPECTED_CHOICES:
        crit = {"type": "object", "properties": {k: {"type": "string"} for k in sorted(EXPECTED_CHOICES[kind])},
                "required": sorted(EXPECTED_CHOICES[kind]), "additionalProperties": False}
    elif kind == "toxic_flow":
        crit = {"type": "object", "properties": {"true": {"type": "string"}, "false": {"type": "string"}},
                "required": ["true", "false"], "additionalProperties": False}
    else:
        crit = {"type": "array", "items": {"type": "string"}}
    return {"type": "object", "properties": {"instructions": {"type": "string"}, "criteria": crit},
            "required": ["instructions", "criteria"], "additionalProperties": False}


REWRITE_SCHEMA = {
    "type": "object",
    "properties": {
        "questions": {"type": "object", "properties": {k: _q_schema(k) for k in QUESTION_KINDS},
                      "required": list(QUESTION_KINDS), "additionalProperties": False},
        "candidates": {"type": "array", "items": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "thesis": {"type": "string"}, "entry": {"type": "string"}},
            "required": ["id", "thesis", "entry"], "additionalProperties": False}},
        "changelog": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["questions", "candidates", "changelog"],
    "additionalProperties": False,
}


class Brain(Protocol):
    model: str

    def escalate(self, req: EscalationRequest) -> BrainVerdict: ...

    def rewrite_schema(self, review: dict, schema: dict) -> dict: ...


class ClaudeBrain:
    def __init__(self, model: str = "claude-opus-5-5", escalation_effort: str = "high", review_effort: str = "high",
                 client=None):
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self._client = client
        self.model = model
        self._esc_effort = escalation_effort
        self._rev_effort = review_effort

    def _call(self, system: str, payload: dict, schema: dict, effort: str, max_tokens: int) -> dict:
        resp = self._client.beta.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            thinking={"type": "adaptive"},
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
            system=system,
            messages=[{"role": "user", "content": json.dumps(payload, default=str)}],
        )
        if resp.stop_reason == "refusal":
            raise BrainError(f"refused: {getattr(resp, 'stop_details', None)}")
        if resp.stop_reason == "max_tokens":
            raise BrainError("hit max_tokens")
        text = next((b.text for b in resp.content if b.type == "text"), None)
        if text is None:
            raise BrainError("no text block in response")
        return json.loads(text)

    def escalate(self, req: EscalationRequest) -> BrainVerdict:
        out = self._call(ESCALATION_SYSTEM, {
            "reason": req.reason, "symbol": req.symbol, "thesis": req.thesis, "snapshot": req.snapshot,
            "fast_model_answers": req.decision, "position": req.position,
        }, ESCALATION_SCHEMA, self._esc_effort, 16000)
        return sanitize_verdict(req, out, self.model)

    def rewrite_schema(self, review: dict, schema: dict) -> dict:
        payload = {
            "metrics": review.get("metrics"), "mistakes": review.get("mistakes", [])[:5],
            "current_questions": schema["questions"],
            "current_candidates": [{"id": c["id"], "thesis": c["thesis"], "entry": c["entry"]} for c in schema["candidates"]],
        }
        return self._call(REWRITE_SYSTEM, payload, REWRITE_SCHEMA, self._rev_effort, 32000)


def sanitize_verdict(req: EscalationRequest, out: dict, model: str) -> BrainVerdict:
    action = out.get("action")
    if action not in ("hold", "reduce", "flatten"):
        action = "hold"
    try:
        frac = float(out.get("reduce_fraction", 0.0))
    except (TypeError, ValueError):
        frac = 0.0
    frac = min(1.0, max(0.0, frac))
    if action == "flatten":
        frac = 1.0
    elif action == "hold":
        frac = 0.0
    if not req.position.get("qty"):
        action, frac = "hold", 0.0
    regime = out.get("regime_read") if out.get("regime_read") in EXPECTED_CHOICES["regime"] else "unknown"
    return BrainVerdict(req.candidate_id, req.symbol, action, frac, regime, str(out.get("rationale", ""))[:600], model)


@dataclass
class Escalator:
    """Runs brain escalations off the candle loop with per-symbol cooldown and a daily cap."""

    brain: Brain | None
    cooldown_ms: int = 1_800_000
    max_per_day: int = 24
    timeout_ms: int = 300_000
    synchronous: bool = False
    clock: Callable[[], float] = time.time
    _pool: ThreadPoolExecutor | None = None
    _pending: dict[str, tuple[EscalationRequest, Future, int]] = field(default_factory=dict)
    _last: dict[str, int] = field(default_factory=dict)
    _day: str = ""
    _count: int = 0
    _done: list[BrainVerdict] = field(default_factory=list)

    def pending(self, symbol: str) -> bool:
        return symbol in self._pending

    def maybe_submit(self, req: EscalationRequest, day: str) -> str:
        if self.brain is None:
            return "skipped: no brain configured"
        if day != self._day:
            self._day, self._count = day, 0
        if req.symbol in self._pending:
            return "skipped: already pending"
        if req.ts_ms - self._last.get(req.symbol, -10**15) < self.cooldown_ms:
            return "skipped: cooldown"
        if self._count >= self.max_per_day:
            return "skipped: daily cap"
        self._count += 1
        self._last[req.symbol] = req.ts_ms
        if self.synchronous:
            self._done.append(self._run(req))
            return "completed"
        if self._pool is None:
            self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="brain")
        self._pending[req.symbol] = (req, self._pool.submit(self._run, req), req.ts_ms)
        return "submitted"

    def _run(self, req: EscalationRequest) -> BrainVerdict:
        try:
            return self.brain.escalate(req)
        except Exception as e:
            return BrainVerdict.hold(req, f"brain error: {type(e).__name__}: {e}"[:600], getattr(self.brain, "model", "?"))

    def poll(self, now_ms: int) -> list[BrainVerdict]:
        out, self._done = self._done, []
        for sym, (req, fut, t0) in list(self._pending.items()):
            if fut.done():
                out.append(fut.result())
                del self._pending[sym]
            elif now_ms - t0 > self.timeout_ms:
                fut.cancel()
                out.append(BrainVerdict.hold(req, "brain timeout", getattr(self.brain, "model", "?")))
                del self._pending[sym]
        return out
