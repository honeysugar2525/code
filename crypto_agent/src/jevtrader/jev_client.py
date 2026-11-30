from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, Protocol

RETRYABLE = {429, 500, 502, 503, 504, 529}


class JevError(RuntimeError):
    pass


@dataclass(frozen=True)
class JevResult:
    response: dict
    latency_ms: float
    attempts: int


class JevClient(Protocol):
    model: str

    def evaluate(self, state: dict, questions: dict[str, dict]) -> JevResult: ...


class TypeSafeJev:
    """POST /v1/systemone per https://api.typesafe.ai/openapi.json (Bearer auth)."""

    def __init__(
        self,
        model: str = "jev-1.14.0",
        endpoint: str = "https://api.typesafe.ai/v1/systemone",
        timeout_s: float = 2.0,
        max_retries: int = 2,
        api_key: str | None = None,
        opener: Callable = urllib.request.urlopen,
        sleep: Callable[[float], None] = time.sleep,
    ):
        key = api_key or os.environ.get("TYPESAFE_API_KEY")
        if not key:
            raise JevError("TYPESAFE_API_KEY is not set")
        self.model = model
        self._endpoint = endpoint
        self._timeout = timeout_s
        self._retries = max_retries
        self._key = key
        self._open = opener
        self._sleep = sleep

    def evaluate(self, state: dict, questions: dict[str, dict]) -> JevResult:
        body = json.dumps({"model": self.model, "state": state, "questions": questions}, allow_nan=False).encode()
        deadline = time.monotonic() + self._timeout * (self._retries + 1)
        last_err: Exception | None = None
        for attempt in range(1, self._retries + 2):
            req = urllib.request.Request(
                self._endpoint, data=body, method="POST",
                headers={"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"},
            )
            t0 = time.perf_counter()
            try:
                with self._open(req, timeout=self._timeout) as r:
                    data = json.loads(r.read())
                return JevResult(data, (time.perf_counter() - t0) * 1000, attempt)
            except urllib.error.HTTPError as e:
                last_err = JevError(f"HTTP {e.code}: {e.read()[:300]!r}")
                if e.code not in RETRYABLE:
                    raise last_err from e
                try:
                    wait = float(e.headers.get("retry-after"))
                except (TypeError, ValueError):
                    wait = 0.1 * 2 ** (attempt - 1)
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
                last_err = JevError(f"{type(e).__name__}: {e}")
                wait = 0.1 * 2 ** (attempt - 1)
            if time.monotonic() + wait >= deadline:
                break
            self._sleep(wait)
        raise last_err or JevError("Jev call failed")


class FakeJev:
    """Deterministic stand-in for tests and offline replays. `answer_fn(name, question, state) -> answer`."""

    def __init__(self, answer_fn: Callable[[str, dict, dict], dict], model: str = "fake-jev"):
        self.model = model
        self._fn = answer_fn
        self.calls: list[tuple[dict, dict]] = []

    def evaluate(self, state: dict, questions: dict[str, dict]) -> JevResult:
        self.calls.append((state, questions))
        t0 = time.perf_counter()
        answers = {name: self._fn(name, q, state) for name, q in questions.items()}
        return JevResult({"model": self.model, "answers": answers, "usage": {"input_tokens": 0, "output_tokens": 0}},
                         (time.perf_counter() - t0) * 1000, 1)


def choice_answer(probs: dict[str, float]) -> dict:
    n = len(probs)
    top = max(probs, key=probs.get)
    return {"type": "choice", "choice": top, "probabilities": probs,
            "confidence": (probs[top] - 1 / n) / (1 - 1 / n)}


def score_answer(probs: list[float]) -> dict:
    n = len(probs)
    m = probs.index(max(probs))
    spread = sum(p * abs(i - m) for i, p in enumerate(probs))
    even = sum(abs(i - (n - 1) / 2) for i in range(n)) / n
    return {"type": "score", "score": sum(i * p for i, p in enumerate(probs)),
            "confidence": max(0.0, 1 - spread / even),
            "legend": {str(i): f"level {i}" for i in range(n)},
            "probabilities": {str(i): p for i, p in enumerate(probs)}}


def noul_answer(p: float) -> dict:
    return {"type": "noul", "noul": p}
