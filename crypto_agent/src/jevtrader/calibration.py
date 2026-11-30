from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

N_BINS = 10


@dataclass
class CalibrationMap:
    """Per-class reliability bins: p_cal = (hits + m * p_raw) / (n + m). Identity until data accumulates."""

    prior_strength: float = 50.0
    bins: dict[str, dict[str, list[list[float]]]] = field(default_factory=dict)
    fitted_on: int = 0

    @staticmethod
    def _bin(p: float) -> int:
        return min(N_BINS - 1, max(0, int(p * N_BINS)))

    def calibrate(self, question: str, label: str, p_raw: float) -> float:
        b = self.bins.get(question, {}).get(label)
        if not b:
            return p_raw
        n, hits = b[self._bin(p_raw)]
        return (hits + self.prior_strength * p_raw) / (n + self.prior_strength)

    def conservative(self, question: str, label: str, p_raw: float) -> float:
        return min(p_raw, self.calibrate(question, label, p_raw))

    @staticmethod
    def fit(samples: list[tuple[dict[str, float], str]], question: str, prior_strength: float = 50.0,
            base: "CalibrationMap | None" = None) -> "CalibrationMap":
        cm = CalibrationMap(prior_strength=prior_strength, bins=dict(base.bins) if base else {},
                            fitted_on=len(samples))
        labels = sorted({k for probs, _ in samples for k in probs})
        out: dict[str, list[list[float]]] = {}
        for k in labels:
            bins = [[0.0, 0.0] for _ in range(N_BINS)]
            for probs, y in samples:
                i = CalibrationMap._bin(probs[k])
                bins[i][0] += 1
                bins[i][1] += 1.0 if y == k else 0.0
            out[k] = bins
        cm.bins[question] = out
        return cm

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"prior_strength": self.prior_strength, "bins": self.bins, "fitted_on": self.fitted_on}))

    @staticmethod
    def load(path: Path) -> "CalibrationMap":
        if not path.exists():
            return CalibrationMap()
        d = json.loads(path.read_text())
        return CalibrationMap(prior_strength=d["prior_strength"], bins=d["bins"], fitted_on=d.get("fitted_on", 0))
