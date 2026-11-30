from __future__ import annotations

import json
import time
import urllib.request
from pathlib import Path

PUMP_FEES_30D_BASELINE = 100.96e6  # DefiLlama, 30 days to 2026-11-29 (see docs/research)
OPERATOR_ONLY_FLAGS = {"sky_new_buyback_approved"}


def _get(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.loads(r.read())


def fetch_metrics() -> dict:
    stables: dict[str, dict] = {}
    for a in _get("https://stablecoins.llama.fi/stablecoins?includePrices=false")["peggedAssets"]:
        size = float(a.get("circulating", {}).get("peggedUSD") or 0.0)
        cur = stables.get(a["symbol"])
        if cur is None or size > float(cur.get("circulating", {}).get("peggedUSD") or 0.0):
            stables[a["symbol"]] = a  # several assets share a symbol (e.g. USDS); keep the largest

    def circ(sym: str, key: str = "circulating") -> float:
        return float(stables[sym].get(key, {}).get("peggedUSD") or 0.0)

    fees = _get("https://api.llama.fi/summary/fees/pump?dataType=dailyFees")
    daily = [v for _, v in sorted(fees.get("totalDataChart", []))]
    weeks = [sum(daily[i - 7:i]) for i in range(len(daily), max(7, len(daily) - 21), -7)]
    return {
        "usde": circ("USDe"),
        "usds_dai": circ("USDS") + circ("DAI"),
        "usds_dai_prev_week": circ("USDS", "circulatingPrevWeek") + circ("DAI", "circulatingPrevWeek"),
        "pump_fees_30d": sum(daily[-30:]),
        "pump_fees_weeks": weeks,
    }


def compute_flags(m: dict) -> dict[str, bool]:
    w = m.get("pump_fees_weeks") or []
    week_changes = [w[i] / w[i + 1] - 1 for i in range(len(w) - 1) if w[i + 1] > 0]
    return {
        "usde_above_6b": m["usde"] >= 6e9,
        "usde_below_4_5b": m["usde"] < 4.5e9,
        "usds_dai_supply_stabilized": m["usds_dai"] >= m["usds_dai_prev_week"] > 0,
        "pump_fees_stabilized": len(week_changes) >= 2 and all(c > -0.10 for c in week_changes[:2]),
        "pump_fees_fell_30pct": m["pump_fees_30d"] <= 0.7 * PUMP_FEES_30D_BASELINE,
    }


def load_flags(state_dir: Path) -> dict[str, bool]:
    flags: dict[str, bool] = {}
    auto = state_dir / "fundamentals.json"
    if auto.exists():
        flags.update({k: v for k, v in json.loads(auto.read_text())["flags"].items() if k not in OPERATOR_ONLY_FLAGS})
    op = state_dir / "operator_flags.json"
    if op.exists():
        flags.update({k: bool(v) for k, v in json.loads(op.read_text()).items()})
    return flags


def refresh(state_dir: Path) -> dict:
    m = fetch_metrics()
    out = {"ts_ms": int(time.time() * 1000), "metrics": m, "flags": compute_flags(m),
           "sources": ["stablecoins.llama.fi/stablecoins", "api.llama.fi/summary/fees/pump"]}
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "fundamentals.json").write_text(json.dumps(out, indent=1))
    return out
