from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Iterator

from .state_engine import utc_day


class Journal:
    """Append-only JSONL, one file per UTC day. Every record has `type` and `ts_ms`."""

    def __init__(self, directory: Path, fsync: bool = True):
        self.dir = directory
        self.dir.mkdir(parents=True, exist_ok=True)
        self._fsync = fsync

    def write(self, type_: str, ts_ms: int, **payload) -> None:
        rec = {"type": type_, "ts_ms": ts_ms, **payload}
        line = json.dumps(rec, separators=(",", ":"), default=str, allow_nan=False)
        path = self.dir / f"{utc_day(ts_ms)}.jsonl"
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
            if self._fsync:
                f.flush()
                os.fsync(f.fileno())

    def read_day(self, day: str) -> Iterator[dict]:
        path = self.dir / f"{day}.jsonl"
        if not path.exists():
            return
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    yield json.loads(line)

    def read_days(self, days: list[str]) -> Iterator[dict]:
        for d in days:
            yield from self.read_day(d)
