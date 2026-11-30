from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from .types import Direction

HOUR_MS = 3_600_000


def parse_iso(s: str) -> int:
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc).timestamp() * 1000)


def event_bucket(delta_ms: int) -> str:
    if delta_ms < HOUR_MS:
        return "<1h"
    if delta_ms < 24 * HOUR_MS:
        return "1-24h"
    if delta_ms < 72 * HOUR_MS:
        return "1-3d"
    if delta_ms < 168 * HOUR_MS:
        return "3-7d"
    return ">7d"


@dataclass(frozen=True)
class DirectionRule:
    directions: tuple[Direction, ...]
    from_ms: int | None
    until_ms: int | None
    requires_flags: tuple[str, ...]

    def allows(self, now_ms: int, flags: dict[str, bool]) -> tuple[Direction, ...]:
        if self.from_ms is not None and now_ms < self.from_ms:
            return ()
        if self.until_ms is not None and now_ms >= self.until_ms:
            return ()
        if any(flags.get(f) is not True for f in self.requires_flags):
            return ()
        return self.directions


@dataclass(frozen=True)
class Invalidation:
    direction: Direction
    type: str
    level: float | None = None
    numerator: str | None = None
    denominator: str | None = None
    name: str | None = None
    value: bool | None = None

    def triggered(self, daily_closes: dict[str, float], flags: dict[str, bool], symbol: str) -> bool:
        if self.type == "daily_close_above":
            c = daily_closes.get(symbol)
            return c is not None and c > self.level
        if self.type == "daily_close_below":
            c = daily_closes.get(symbol)
            return c is not None and c < self.level
        if self.type == "ratio_close_above":
            n, d = daily_closes.get(self.numerator), daily_closes.get(self.denominator)
            return n is not None and d is not None and d > 0 and n / d > self.level
        if self.type == "flag":
            return flags.get(self.name) is self.value
        raise ValueError(f"unknown invalidation type {self.type}")


@dataclass(frozen=True)
class Catalyst:
    name: str
    at_ms: int
    status: str


@dataclass(frozen=True)
class Candidate:
    id: str
    symbol: str
    state_key: str
    bias: str
    size_multiplier: float
    thesis: str
    entry: str
    direction_rules: tuple[DirectionRule, ...]
    invalidation: tuple[Invalidation, ...]
    catalysts: tuple[Catalyst, ...]

    @staticmethod
    def from_dict(d: dict) -> "Candidate":
        rules = tuple(
            DirectionRule(
                directions=tuple(Direction(x) for x in r["directions"]),
                from_ms=parse_iso(r["from"]) if r.get("from") else None,
                until_ms=parse_iso(r["until"]) if r.get("until") else None,
                requires_flags=tuple(r.get("requires_flags", ())),
            )
            for r in d["direction_rules"]
        )
        inv = tuple(Invalidation(direction=Direction(i.pop("direction")), **i) for i in (dict(x) for x in d["invalidation"]))
        cats = tuple(Catalyst(c["name"], parse_iso(c["at"]), c["status"]) for c in d.get("catalysts", ()))
        if not 0 <= float(d["size_multiplier"]) <= 1:
            raise ValueError(f"{d['id']}: size_multiplier must be in [0, 1]")
        return Candidate(
            id=d["id"], symbol=d["symbol"], state_key=d["state_key"], bias=d["bias"],
            size_multiplier=float(d["size_multiplier"]), thesis=d["thesis"], entry=d["entry"],
            direction_rules=rules, invalidation=inv, catalysts=cats,
        )

    def allowed_directions(self, now_ms: int, flags: dict[str, bool]) -> set[Direction]:
        out: set[Direction] = set()
        for r in self.direction_rules:
            out.update(r.allows(now_ms, flags))
        return out

    def invalidated(self, daily_closes: dict[str, float], flags: dict[str, bool]) -> dict[Direction, bool]:
        res = {Direction.LONG: False, Direction.SHORT: False}
        for inv in self.invalidation:
            if inv.triggered(daily_closes, flags, self.symbol):
                res[inv.direction] = True
        return res

    def next_event(self, now_ms: int) -> Catalyst | None:
        upcoming = [c for c in self.catalysts if c.at_ms > now_ms]
        return min(upcoming, key=lambda c: c.at_ms) if upcoming else None

    def context(self, now_ms: int, daily_closes: dict[str, float], flags: dict[str, bool]) -> dict:
        inv = self.invalidated(daily_closes, flags)
        allowed = self.allowed_directions(now_ms, flags)
        ev = self.next_event(now_ms)
        return {
            "bias": self.bias,
            "allowed": sorted(d.value for d in allowed if not inv.get(d, False)),
            "event": f"{ev.name} in {event_bucket(ev.at_ms - now_ms)}" if ev else "none",
            "event_soon": bool(ev and ev.at_ms - now_ms < 24 * HOUR_MS),
        }


def load_candidates(schema: dict) -> list[Candidate]:
    cands = [Candidate.from_dict(c) for c in schema["candidates"]]
    keys = [c.state_key for c in cands]
    if len(set(keys)) != len(keys):
        raise ValueError("state_key must be unique per candidate")
    return cands
