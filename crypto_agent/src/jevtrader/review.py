from __future__ import annotations

import bisect
import copy
import json
import math
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from .brain import Brain
from .calibration import N_BINS, CalibrationMap
from .candidates import load_candidates
from .config import ReviewConfig
from .jev_client import JevClient
from .jev_schema import JevAnswerError, compile_questions, parse_answers, validate_schema
from .journal import Journal
from .state_engine import iso

MINUTES_PER_YEAR = 525_600
DIRECTIONS = ("long", "short", "neutral")


def barrier_label(times: list[int], mids: list[float], t0: int, mid0: float, barrier: float,
                  horizon_ms: int) -> str | None:
    """Which barrier the mid touched first after t0, or None if the horizon has not fully elapsed."""
    if not times or times[-1] < t0 + horizon_ms:
        return None
    up, dn = mid0 * (1 + barrier), mid0 * (1 - barrier)
    i = bisect.bisect_right(times, t0)
    while i < len(times) and times[i] <= t0 + horizon_ms:
        if mids[i] >= up:
            return "long"
        if mids[i] <= dn:
            return "short"
        i += 1
    return "neutral"


def brier(samples: list[tuple[dict[str, float], str]]) -> float:
    return sum(sum((p.get(k, 0.0) - (1.0 if y == k else 0.0)) ** 2 for k in DIRECTIONS) for p, y in samples) / len(samples)


def climatology_brier(samples: list[tuple[dict[str, float], str]]) -> float:
    freq = Counter(y for _, y in samples)
    base = {k: freq[k] / len(samples) for k in DIRECTIONS}
    return brier([(base, y) for _, y in samples])


def reliability(samples: list[tuple[dict[str, float], str]]) -> list[dict]:
    bins = [[0, 0.0, 0] for _ in range(N_BINS)]
    for p, y in samples:
        top = max(p, key=p.get)
        i = min(N_BINS - 1, int(p[top] * N_BINS))
        bins[i][0] += 1
        bins[i][1] += p[top]
        bins[i][2] += 1 if y == top else 0
    return [{"bin": f"{i / N_BINS:.1f}-{(i + 1) / N_BINS:.1f}", "n": n, "mean_p": s / n, "hit_rate": h / n}
            for i, (n, s, h) in enumerate(bins) if n]


def round_trips(fills: list[dict]) -> list[dict]:
    by_sym: dict[str, list[dict]] = defaultdict(list)
    for f in fills:
        by_sym[f["symbol"]].append(f)
    trades = []
    for sym, fs in by_sym.items():
        pos, cash, fees, legs = 0.0, 0.0, 0.0, []
        for f in fs:
            pos += f["qty"]
            cash -= f["qty"] * f["price"]
            fees += f["fee"]
            legs.append(f)
            if abs(pos) < 1e-12:
                entry = legs[0]
                slip = [(lg["price"] / lg["ref_mid"] - 1) * 1e4 * (1 if lg["qty"] > 0 else -1)
                        for lg in legs if lg.get("ref_mid")]
                trades.append({
                    "symbol": sym, "candidate_id": entry.get("candidate_id"), "open_ms": entry["ts_ms"],
                    "close_ms": f["ts_ms"], "side": "long" if entry["qty"] > 0 else "short",
                    "notional": abs(entry["qty"] * entry["price"]), "gross_pnl": cash, "fees": fees,
                    "net_pnl": cash - fees, "exit_reason": f["reason"],
                    "avg_slippage_bps": statistics.mean(slip) if slip else None,
                })
                pos, cash, fees, legs = 0.0, 0.0, 0.0, []
    return trades


@dataclass
class ReviewInputs:
    decisions: list[dict]
    snapshots: list[dict]
    fills: list[dict]
    rejections: list[dict]
    escalations: list[dict]
    verdicts: list[dict]
    jev_calls: list[dict]
    risk_events: list[dict]


def load_inputs(journal: Journal, days: list[str]) -> ReviewInputs:
    buckets: dict[str, list[dict]] = defaultdict(list)
    for r in journal.read_days(days):
        buckets[r["type"]].append(r)
    return ReviewInputs(buckets["decision"], buckets["snapshot"], buckets["fill"], buckets["order_rejected"],
                        buckets["escalation"], buckets["brain_verdict"], buckets["jev_call"], buckets["risk_event"])


def label_decisions(inp: ReviewInputs, schema: dict) -> list[dict]:
    horizon_ms = int(schema["horizon_candles"] * schema["candle_seconds"] * 1000)
    k = schema["barrier_sigma"]
    series: dict[str, tuple[list[int], list[float]]] = {}
    for s in sorted(inp.snapshots, key=lambda r: r["ts_ms"]):
        if s.get("mid"):
            t, m = series.setdefault(s["symbol"], ([], []))
            if not t or s["ts_ms"] > t[-1]:
                t.append(s["ts_ms"])
                m.append(s["mid"])
    out = []
    for d in inp.decisions:
        if not d.get("mid") or not d.get("rv1h"):
            continue
        barrier = k * d["rv1h"] * math.sqrt(horizon_ms / 60_000 / MINUTES_PER_YEAR)
        times, mids = series.get(d["symbol"], ([], []))
        y = barrier_label(times, mids, d["ts_ms"], d["mid"], barrier, horizon_ms)
        if y is not None:
            out.append({**d, "label": y, "barrier": barrier})
    return out


def compute_metrics(inp: ReviewInputs, labeled: list[dict]) -> tuple[dict, list[dict]]:
    samples = [(d["answers"]["direction_probs"], d["label"]) for d in labeled]
    m: dict = {"decisions": len(inp.decisions), "labeled": len(samples)}
    if samples:
        b, c = brier(samples), climatology_brier(samples)
        m.update(direction_brier=b, climatology_brier=c, brier_skill=1 - b / c if c else None,
                 reliability=reliability(samples),
                 label_counts=dict(Counter(y for _, y in samples)))
        by_score = defaultdict(list)
        for d in labeled:
            ch = d["answers"]["direction"]
            outcome = 0 if ch == "neutral" else (1 if d["label"] == ch else (-1 if d["label"] != "neutral" else 0))
            by_score[int(d["answers"]["setup_score"])].append(outcome)
        m["setup_quality_vs_outcome"] = {str(s): {"n": len(v), "mean_outcome": statistics.mean(v)}
                                         for s, v in sorted(by_score.items())}
    holds = Counter()
    for d in inp.decisions:
        if d["intent"]["kind"] == "hold":
            for r in d["intent"]["reasons"]:
                holds[r.split(" ")[0]] += 1
    m["hold_reasons"] = dict(holds.most_common(15))
    trades = round_trips(inp.fills)
    m["trades"] = {
        "count": len(trades), "wins": sum(t["net_pnl"] > 0 for t in trades),
        "net_pnl": sum(t["net_pnl"] for t in trades), "fees": sum(t["fees"] for t in trades),
        "avg_slippage_bps": statistics.mean([t["avg_slippage_bps"] for t in trades if t["avg_slippage_bps"] is not None])
        if any(t["avg_slippage_bps"] is not None for t in trades) else None,
        "exit_reasons": dict(Counter(t["exit_reason"] for t in trades)),
    }
    lat = sorted(c["latency_ms"] for c in inp.jev_calls)
    if lat:
        m["jev_latency_ms"] = {"p50": lat[len(lat) // 2], "p95": lat[min(len(lat) - 1, int(len(lat) * 0.95))],
                               "calls": len(lat)}
    m["rejections"] = dict(Counter(r["reason"].split(" (")[0] for r in inp.rejections).most_common(10))
    m["escalations"] = dict(Counter(e["status"] for e in inp.escalations))
    m["brain_actions"] = dict(Counter(v["action"] for v in inp.verdicts))
    m["risk_events"] = [e["event"] for e in inp.risk_events]

    mistakes = []
    for t in sorted(trades, key=lambda t: t["net_pnl"])[:5]:
        if t["net_pnl"] < 0:
            entry = next((d for d in inp.decisions if d["symbol"] == t["symbol"] and d["ts_ms"] == t["open_ms"]), None)
            mistakes.append({"kind": "losing_trade", **t, "answers": entry and entry["answers"]})
    confident_wrong = [d for d in labeled if d["answers"]["direction"] != "neutral"
                       and d["answers"]["direction"] != d["label"] and d["answers"]["direction_confidence"] > 0.6]
    for d in sorted(confident_wrong, key=lambda d: -d["answers"]["direction_confidence"])[:5]:
        mistakes.append({"kind": "confident_wrong", "ts_ms": d["ts_ms"], "symbol": d["symbol"], "label": d["label"],
                         "answers": d["answers"]})
    return m, mistakes


def build_proposal(schema: dict, rewrite: dict) -> dict:
    new = copy.deepcopy(schema)
    for kind, q in rewrite["questions"].items():
        new["questions"][kind]["instructions"] = q["instructions"]
        new["questions"][kind]["criteria"] = q["criteria"]
    by_id = {c["id"]: c for c in rewrite.get("candidates", [])}
    for c in new["candidates"]:
        if c["id"] in by_id:
            c["thesis"], c["entry"] = by_id[c["id"]]["thesis"], by_id[c["id"]]["entry"]
    new["version"] = schema["version"] + 1
    new["changelog"] = rewrite.get("changelog", [])
    validate_schema(new)
    return new


def evaluate_schema(jev: JevClient, schema: dict, labeled: list[dict], snapshots: list[dict],
                    exclude_ts: set[int], max_states: int = 200) -> float | None:
    """Re-ask Jev on past snapshots with `schema` and score direction answers against realized labels."""
    cands = load_candidates(schema)
    by_key = {c.id: c for c in cands}
    snaps = defaultdict(dict)
    for s in snapshots:
        snaps[s["ts_ms"]][s["candidate_id"]] = s["payload"]
    labels = defaultdict(dict)
    for d in labeled:
        if d["ts_ms"] not in exclude_ts:
            labels[d["ts_ms"]][d["candidate_id"]] = d["label"]
    times = sorted(t for t in labels if t in snaps)
    if len(times) > max_states:
        step = len(times) / max_states
        times = [times[int(i * step)] for i in range(max_states)]
    questions = compile_questions(schema, cands)
    samples = []
    for t in times:
        present = [by_key[cid] for cid in snaps[t] if cid in by_key]
        state = {"t": iso(t), **{c.state_key: snaps[t][c.id] for c in present}}
        keys = {c.state_key for c in present}
        res = jev.evaluate(state, {k: v for k, v in questions.items() if k.split("__")[0] in keys})
        for cid, dec in parse_answers(res.response, present).items():
            if not isinstance(dec, JevAnswerError) and cid in labels[t]:
                samples.append((dec.direction_probs, labels[t][cid]))
    return brier(samples) if samples else None


def run_review(journal: Journal, days: list[str], schema: dict, cfg: ReviewConfig, out_dir: Path,
               state_dir: Path, brain: Brain | None = None, jev: JevClient | None = None) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    inp = load_inputs(journal, days)
    labeled = label_decisions(inp, schema)
    metrics, mistakes = compute_metrics(inp, labeled)
    result: dict = {"days": days, "schema_version": schema["version"], "metrics": metrics, "mistakes": mistakes}

    samples = [(d["answers"]["direction_probs"], d["label"]) for d in labeled]
    if samples:
        cal = CalibrationMap.fit(samples, "direction", cfg.calibration_prior_strength)
        cal.save(state_dir / "calibration.json")
        result["calibration_updated"] = True

    if brain is not None and labeled:
        try:
            proposal = build_proposal(schema, brain.rewrite_schema(result, schema))
            ppath = out_dir / f"candidates.v{proposal['version']}.json"
            ppath.write_text(json.dumps(proposal, indent=2))
            result["proposal"] = {"path": str(ppath), "changelog": proposal.get("changelog", [])}
            if jev is not None and len(labeled) >= cfg.min_samples_for_promotion:
                exclude = {mk["ts_ms"] for mk in mistakes if "ts_ms" in mk}
                old_b = evaluate_schema(jev, schema, labeled, inp.snapshots, exclude)
                new_b = evaluate_schema(jev, proposal, labeled, inp.snapshots, exclude)
                promote = old_b is not None and new_b is not None and new_b <= old_b - cfg.min_brier_improvement
                result["promotion"] = {"promote": promote, "old_brier": old_b, "new_brier": new_b}
            else:
                result["promotion"] = {"promote": False,
                                       "reason": f"need {cfg.min_samples_for_promotion} labeled decisions and a Jev client"}
        except Exception as e:
            result["proposal_error"] = f"{type(e).__name__}: {e}"

    (out_dir / "review.json").write_text(json.dumps(result, indent=1, default=str))
    (out_dir / "report.md").write_text(render_report(result))
    return result


def render_report(r: dict) -> str:
    m = r["metrics"]
    lines = [f"# 夜間レビュー {', '.join(r['days'])}", "", f"スキーマ v{r['schema_version']}", "",
             "## 較正(direction)", ""]
    if m.get("labeled"):
        lines += [f"- 判定数 {m['decisions']}、結果が確定したもの {m['labeled']}",
                  f"- ブライアスコア {m['direction_brier']:.4f}(常に過去の頻度で答えた場合 {m['climatology_brier']:.4f}、"
                  f"スキル {m['brier_skill']:+.3f})", f"- 結果の内訳 {m['label_counts']}", "",
                  "| 確率の帯 | 件数 | 平均確率 | 的中率 |", "|---|---|---|---|"]
        lines += [f"| {b['bin']} | {b['n']} | {b['mean_p']:.2f} | {b['hit_rate']:.2f} |" for b in m["reliability"]]
        lines += ["", "setup_quality と結果(+1 当たり / −1 外れ / 0 どちらでもない):", ""]
        lines += [f"- スコア {s}: {v['n']}件、平均 {v['mean_outcome']:+.2f}" for s, v in m["setup_quality_vs_outcome"].items()]
    else:
        lines.append("結果が確定した判定はまだありません。")
    t = m["trades"]
    lines += ["", "## 取引", "", f"- 回数 {t['count']}、勝ち {t['wins']}、損益(手数料込み) {t['net_pnl']:.2f}、手数料 {t['fees']:.2f}",
              f"- 平均の滑り {t['avg_slippage_bps']} bps、決済理由 {t['exit_reasons']}", "",
              "## 見送りの理由(多い順)", ""]
    lines += [f"- {k}: {v}" for k, v in m["hold_reasons"].items()]
    lines += ["", "## その他", "", f"- Jev の応答時間 {m.get('jev_latency_ms')}", f"- リスク層の拒否 {m['rejections']}",
              f"- エスカレーション {m['escalations']}、BRAIN の判断 {m['brain_actions']}", f"- リスクイベント {m['risk_events']}",
              "", "## ミス", ""]
    lines += [f"- {mk['kind']} {mk.get('symbol')} {mk.get('ts_ms', mk.get('open_ms'))}" for mk in r["mistakes"]] or ["- なし"]
    if "proposal" in r:
        lines += ["", "## スキーマの書き直し案", "", f"- ファイル {r['proposal']['path']}"]
        lines += [f"- {c}" for c in r["proposal"]["changelog"]]
        lines += [f"- 出荷判定 {r.get('promotion')}"]
    if "proposal_error" in r:
        lines += ["", f"書き直し案の作成に失敗: {r['proposal_error']}"]
    return "\n".join(lines) + "\n"
