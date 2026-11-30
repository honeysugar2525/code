from __future__ import annotations

import enum
from dataclasses import dataclass, field


class Regime(str, enum.Enum):
    TRENDING = "trending"
    MEAN_REVERTING = "mean_reverting"
    HIGH_VOL = "high_vol"
    CRISIS = "crisis"


class Direction(str, enum.Enum):
    LONG = "long"
    SHORT = "short"
    NEUTRAL = "neutral"

    @property
    def sign(self) -> int:
        return {Direction.LONG: 1, Direction.SHORT: -1, Direction.NEUTRAL: 0}[self]

    def opposite(self) -> "Direction":
        return {Direction.LONG: Direction.SHORT, Direction.SHORT: Direction.LONG}.get(self, Direction.NEUTRAL)


class RiskState(str, enum.Enum):
    SAFE = "safe"
    NEAR_LIMIT = "near_limit"
    REDUCE = "reduce"

    @property
    def severity(self) -> int:
        return {RiskState.SAFE: 0, RiskState.NEAR_LIMIT: 1, RiskState.REDUCE: 2}[self]

    @staticmethod
    def worst(*states: "RiskState") -> "RiskState":
        return max(states, key=lambda s: s.severity)


@dataclass(frozen=True)
class BookUpdate:
    symbol: str
    exch_ms: int
    recv_ms: int
    bids: tuple[tuple[float, float], ...]
    asks: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class Trade:
    symbol: str
    exch_ms: int
    recv_ms: int
    price: float
    qty: float
    taker_buy: bool


@dataclass(frozen=True)
class Funding:
    symbol: str
    recv_ms: int
    rate_8h: float


@dataclass
class Position:
    symbol: str
    qty: float = 0.0
    avg_price: float = 0.0
    opened_ms: int = 0
    take_profit: float | None = None
    stop_loss: float | None = None
    expires_ms: int | None = None
    candidate_id: str | None = None

    @property
    def side(self) -> Direction:
        if self.qty > 0:
            return Direction.LONG
        if self.qty < 0:
            return Direction.SHORT
        return Direction.NEUTRAL


@dataclass
class Account:
    equity: float
    high_water_mark: float
    day_start_equity: float
    day: str
    positions: dict[str, Position] = field(default_factory=dict)

    def position(self, symbol: str) -> Position:
        return self.positions.get(symbol) or Position(symbol)

    def gross_notional(self, mids: dict[str, float]) -> float:
        return sum(abs(p.qty) * mids.get(s, p.avg_price) for s, p in self.positions.items())

    @property
    def drawdown_pct(self) -> float:
        if self.high_water_mark <= 0:
            return 0.0
        return max(0.0, (self.high_water_mark - self.equity) / self.high_water_mark * 100.0)

    @property
    def day_pnl_pct(self) -> float:
        if self.day_start_equity <= 0:
            return 0.0
        return (self.equity - self.day_start_equity) / self.day_start_equity * 100.0


@dataclass(frozen=True)
class OrderRequest:
    symbol: str
    qty: float
    reduce_only: bool
    ref_price: float
    reason: str
    candidate_id: str | None = None
    take_profit: float | None = None
    stop_loss: float | None = None
    expires_ms: int | None = None


@dataclass(frozen=True)
class Fill:
    symbol: str
    qty: float
    price: float
    fee: float
    ts_ms: int
    order_reason: str
