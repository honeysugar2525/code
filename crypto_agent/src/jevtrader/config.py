from __future__ import annotations

import hashlib
import json
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Code ceilings. Config files may tighten these, never loosen them.
CEILING_MAX_DRAWDOWN_PCT = 15.0
CEILING_KELLY_FRACTION = 0.25
CEILING_MAX_DAILY_LOSS_PCT = 5.0
CEILING_MAX_GROSS_NOTIONAL_PCT = 300.0
CEILING_MAX_POSITION_NOTIONAL_PCT = 100.0
FLOOR_MIN_DIRECTION_CONFIDENCE = 0.80
FLOOR_MIN_SETUP_QUALITY = 2.0


class ConfigError(ValueError):
    pass


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class SymbolLimits:
    max_position_notional_pct: float


@dataclass(frozen=True)
class RiskLimits:
    max_drawdown_pct: float
    max_daily_loss_pct: float
    max_position_notional_pct: float
    max_gross_notional_pct: float
    max_order_notional_pct: float
    max_orders_per_minute: int
    max_price_deviation_bps: float
    max_snapshot_age_ms: int
    near_limit_fraction: float
    reduce_fraction: float
    max_consecutive_broker_errors: int
    allowed_symbols: tuple[str, ...]
    symbol: dict[str, SymbolLimits] = field(default_factory=dict)
    source_sha256: str = ""

    def position_cap_pct(self, symbol: str) -> float:
        s = self.symbol.get(symbol)
        cap = self.max_position_notional_pct if s is None else s.max_position_notional_pct
        return min(cap, self.max_position_notional_pct)

    def __post_init__(self) -> None:
        checks = [
            (0 < self.max_drawdown_pct <= CEILING_MAX_DRAWDOWN_PCT, "max_drawdown_pct"),
            (0 < self.max_daily_loss_pct <= CEILING_MAX_DAILY_LOSS_PCT, "max_daily_loss_pct"),
            (0 <= self.max_position_notional_pct <= CEILING_MAX_POSITION_NOTIONAL_PCT, "max_position_notional_pct"),
            (0 <= self.max_gross_notional_pct <= CEILING_MAX_GROSS_NOTIONAL_PCT, "max_gross_notional_pct"),
            (0 < self.max_order_notional_pct <= self.max_position_notional_pct or self.max_position_notional_pct == 0,
             "max_order_notional_pct"),
            (self.max_orders_per_minute >= 1, "max_orders_per_minute"),
            (self.max_price_deviation_bps > 0, "max_price_deviation_bps"),
            (self.max_snapshot_age_ms > 0, "max_snapshot_age_ms"),
            (0 < self.near_limit_fraction < self.reduce_fraction < 1, "near_limit_fraction/reduce_fraction"),
            (self.max_consecutive_broker_errors >= 1, "max_consecutive_broker_errors"),
        ]
        for ok, name in checks:
            if not ok:
                raise ConfigError(f"risk limit out of bounds: {name}")
        for sym, lim in self.symbol.items():
            if not 0 <= lim.max_position_notional_pct <= self.max_position_notional_pct:
                raise ConfigError(f"symbol cap for {sym} is looser than the global cap")


def load_risk_limits(path: Path | None = None) -> RiskLimits:
    path = path or ROOT / "config" / "risk.toml"
    raw = tomllib.loads(path.read_text())
    sym = {k: SymbolLimits(**v) for k, v in raw.pop("symbol", {}).items()}
    known = {f.name for f in fields(RiskLimits)} - {"symbol", "source_sha256"}
    unknown = set(raw) - known
    if unknown:
        raise ConfigError(f"unknown risk keys: {sorted(unknown)}")
    raw["allowed_symbols"] = tuple(raw["allowed_symbols"])
    return RiskLimits(**raw, symbol=sym, source_sha256=sha256_file(path))


@dataclass(frozen=True)
class PolicyConfig:
    min_setup_quality: float = 2.0
    min_direction_confidence: float = 0.80
    escalate_below_confidence: float = 0.60
    toxic_block_p: float = 0.5
    kelly_fraction: float = 0.25

    def __post_init__(self) -> None:
        if not 0 < self.kelly_fraction <= CEILING_KELLY_FRACTION:
            raise ConfigError("kelly_fraction must be in (0, 0.25]")
        if self.min_direction_confidence < FLOOR_MIN_DIRECTION_CONFIDENCE:
            raise ConfigError("min_direction_confidence may not be below 0.80")
        if self.min_setup_quality < FLOOR_MIN_SETUP_QUALITY:
            raise ConfigError("min_setup_quality may not be below 2")
        if not 0 < self.escalate_below_confidence < self.min_direction_confidence:
            raise ConfigError("escalate_below_confidence must be below min_direction_confidence")
        if not 0 < self.toxic_block_p <= 1:
            raise ConfigError("toxic_block_p must be in (0, 1]")


@dataclass(frozen=True)
class CostConfig:
    taker_fee_bps: float = 4.5
    slippage_bps: float = 2.0
    assumed_half_spread_bps: float = 0.5


@dataclass(frozen=True)
class JevConfig:
    endpoint: str = "https://api.typesafe.ai/v1/systemone"
    model: str = "jev-1.14.0"
    timeout_s: float = 2.0
    max_retries: int = 2


@dataclass(frozen=True)
class BrainConfig:
    model: str = "claude-opus-5-5"
    escalation_effort: str = "high"
    review_effort: str = "high"
    escalation_cooldown_s: int = 1800
    max_escalations_per_day: int = 24
    escalation_timeout_s: int = 300


@dataclass(frozen=True)
class ReviewConfig:
    min_samples_for_promotion: int = 200
    min_brier_improvement: float = 0.005
    calibration_prior_strength: float = 50.0


@dataclass(frozen=True)
class AgentConfig:
    mode: str
    schema_file: Path
    state_dir: Path
    jev: JevConfig
    brain: BrainConfig
    policy: PolicyConfig
    costs: CostConfig
    review: ReviewConfig

    def __post_init__(self) -> None:
        if self.mode not in ("paper", "live"):
            raise ConfigError("mode must be paper or live")


def load_agent_config(path: Path | None = None) -> AgentConfig:
    path = path or ROOT / "config" / "agent.toml"
    raw = tomllib.loads(path.read_text())
    return AgentConfig(
        mode=raw["mode"],
        schema_file=ROOT / raw["schema_file"],
        state_dir=ROOT / raw["state_dir"],
        jev=JevConfig(**raw.get("jev", {})),
        brain=BrainConfig(**raw.get("brain", {})),
        policy=PolicyConfig(**raw.get("policy", {})),
        costs=CostConfig(**raw.get("costs", {})),
        review=ReviewConfig(**raw.get("review", {})),
    )


def load_schema(path: Path) -> dict:
    return json.loads(path.read_text())
