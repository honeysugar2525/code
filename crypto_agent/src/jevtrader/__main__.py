from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import gates
from .brain import ClaudeBrain, Escalator
from .calibration import CalibrationMap
from .candidates import load_candidates
from .config import load_agent_config, load_risk_limits, load_schema
from .fundamentals import load_flags, refresh
from .jev_client import TypeSafeJev
from .jev_schema import build_request, compile_questions
from .journal import Journal
from .loop import AccountTracker, BracketStore, TradingLoop
from .policy import Policy
from .risk import KillSwitch, RiskLayer
from .state_engine import StateEngine


def _schema(cfg):
    return load_schema(gates.active_schema_path(cfg.schema_file))


def cmd_compile(args, cfg):
    schema = _schema(cfg)
    cands = load_candidates(schema)
    state = {"t": "2026-11-30T00:20:00Z", **{c.state_key: {"...": "snapshot from state_engine"} for c in cands}}
    req = build_request(cfg.jev.model, state, compile_questions(schema, cands))
    text = json.dumps(req, indent=1)
    if args.out:
        Path(args.out).write_text(text)
    print(text if not args.out else f"wrote {args.out} ({len(req['questions'])} questions)")


def cmd_arm(args, cfg):
    KillSwitch(cfg.state_dir).arm(args.operator, args.reason)
    print(json.dumps(KillSwitch(cfg.state_dir).status))


def cmd_reset_hwm(args, cfg):
    if not args.operator.strip() or not args.reason.strip():
        sys.exit("operator and reason required")
    AccountTracker(cfg.state_dir / "account.json").reset_high_water_mark()
    Journal(cfg.state_dir / "journal").write("hwm_reset", int(datetime.now(timezone.utc).timestamp() * 1000),
                                             operator=args.operator, reason=args.reason)
    print("high-water mark will be set to current equity on the next step")


def cmd_kill(args, cfg):
    (cfg.state_dir / "KILL").write_text(args.reason + "\n")
    ks = KillSwitch(cfg.state_dir)
    print(json.dumps(ks.status))


def cmd_status(args, cfg):
    ks = KillSwitch(cfg.state_dir)
    print(json.dumps({"kill_switch": ks.status, "mode": cfg.mode,
                      "schema": str(gates.active_schema_path(cfg.schema_file)),
                      "gates": {g: gates.check(g)[1] for g in gates.PHASES},
                      "flags": load_flags(cfg.state_dir)}, indent=1))


def cmd_flags(args, cfg):
    if args.action == "refresh":
        print(json.dumps(refresh(cfg.state_dir)["flags"], indent=1))
        return
    path = cfg.state_dir / "operator_flags.json"
    cur = json.loads(path.read_text()) if path.exists() else {}
    for kv in args.values:
        k, v = kv.split("=", 1)
        cur[k] = v.lower() in ("1", "true", "yes")
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cur, indent=1))
    print(json.dumps(cur))


def cmd_gate(args, cfg):
    if args.action == "approve":
        print(gates.approve(args.name, args.operator, args.note or ""))
    else:
        for g in gates.PHASES:
            print(gates.check(g)[1])


def _brain(cfg):
    try:
        return ClaudeBrain(cfg.brain.model, cfg.brain.escalation_effort, cfg.brain.review_effort)
    except Exception as e:
        print(f"brain unavailable ({type(e).__name__}: {e}); escalations will be logged only", file=sys.stderr)
        return None


def cmd_review(args, cfg):
    from .review import run_review

    schema = _schema(cfg)
    day = args.day or (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    brain = None if args.no_brain else _brain(cfg)
    jev = None
    if not args.no_jev:
        try:
            jev = TypeSafeJev(cfg.jev.model, cfg.jev.endpoint, cfg.jev.timeout_s, cfg.jev.max_retries)
        except Exception as e:
            print(f"jev unavailable for challenger test: {e}", file=sys.stderr)
    out = cfg.state_dir / "reviews" / day
    res = run_review(Journal(cfg.state_dir / "journal"), [day], schema, cfg.review, out, cfg.state_dir, brain, jev)
    print((out / "report.md").read_text())
    if args.ship and res.get("promotion", {}).get("promote"):
        dest = gates.ship_schema(Path(res["proposal"]["path"]))
        print(f"shipped {dest}")


def cmd_backtest(args, cfg):
    from .backtest import breakeven_table, closes, download_klines, run_sweep

    limits = load_risk_limits()
    schema = _schema(cfg)
    rows = download_klines(args.symbol, date.fromisoformat(args.start), date.fromisoformat(args.end),
                           cfg.state_dir / "data")
    t, m = closes(rows)
    print(json.dumps(breakeven_table(t, m, cfg.costs), indent=1))
    accs = [float(x) for x in args.accuracies.split(",")]
    for r in run_sweep(args.symbol, rows, schema, limits, cfg.policy, cfg.costs, accs, args.reported_p):
        print(json.dumps(r.__dict__))


def _runtime(cfg, exchange, broker):
    from .feeds import CcxtPollingFeed

    limits = load_risk_limits()
    schema = _schema(cfg)
    cands = load_candidates(schema)
    engines = {c.symbol: StateEngine(c.symbol, c.state_key, limits.max_snapshot_age_ms, limits.max_drawdown_pct)
               for c in cands}
    for sym, eng in engines.items():
        from .broker import ccxt_symbol

        for o, _h, _l, c, *_ in exchange.fetch_ohlcv(ccxt_symbol(sym), "1d", limit=5)[:-1]:
            eng.seed_daily_close(datetime.fromtimestamp(o / 1000, tz=timezone.utc).strftime("%Y-%m-%d"), float(c))
    horizon_min = schema["horizon_candles"] * schema["candle_seconds"] / 60
    loop = TradingLoop(
        schema=schema, candidates=cands, engines=engines,
        jev=TypeSafeJev(cfg.jev.model, cfg.jev.endpoint, cfg.jev.timeout_s, cfg.jev.max_retries),
        policy=Policy(cfg.policy, cfg.costs, horizon_min, schema["barrier_sigma"]),
        risk=RiskLayer(limits, KillSwitch(cfg.state_dir)), broker=broker,
        journal=Journal(cfg.state_dir / "journal"),
        calibration=CalibrationMap.load(cfg.state_dir / "calibration.json"),
        escalator=Escalator(_brain(cfg), cfg.brain.escalation_cooldown_s * 1000, cfg.brain.max_escalations_per_day,
                            cfg.brain.escalation_timeout_s * 1000),
        tracker=AccountTracker(cfg.state_dir / "account.json"), brackets=BracketStore(cfg.state_dir / "brackets.json"),
        flags=lambda: load_flags(cfg.state_dir),
    )
    return loop, CcxtPollingFeed(exchange, list(engines)), schema["candle_seconds"] * 1000


def _exchange(name: str, auth: bool):
    import ccxt

    kw = {"enableRateLimit": True}
    if auth:
        kw.update(apiKey=os.environ["EXCHANGE_API_KEY"], secret=os.environ["EXCHANGE_API_SECRET"])
    return getattr(ccxt, name)(kw)


def cmd_paper(args, cfg):
    from .broker import PaperBroker
    from .feeds import run_live

    ex = _exchange(args.exchange, auth=False)
    loop, feed, candle_ms = _runtime(cfg, ex, PaperBroker(args.equity, cfg.costs.taker_fee_bps, cfg.costs.slippage_bps))
    run_live(feed, loop.engines, loop.step, candle_ms)


def cmd_live(args, cfg):
    from .broker import CcxtBroker
    from .feeds import run_live

    ok, why = gates.check("phase6-ship")
    if not ok:
        sys.exit(f"refusing to trade live: {why}")
    if cfg.mode != "live":
        sys.exit("refusing to trade live: config/agent.toml mode is not 'live'")
    if not KillSwitch(cfg.state_dir).can_add_risk:
        sys.exit("refusing to trade live: kill switch is not armed (run `arm`)")
    ex = _exchange(args.exchange, auth=True)
    loop, feed, candle_ms = _runtime(cfg, ex, CcxtBroker(ex, taker_fee_bps=cfg.costs.taker_fee_bps))
    run_live(feed, loop.engines, loop.step, candle_ms)


def main(argv=None):
    p = argparse.ArgumentParser(prog="jevtrader")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compile")
    c.add_argument("--out")
    a = sub.add_parser("arm")
    a.add_argument("--operator", required=True)
    a.add_argument("--reason", required=True)
    k = sub.add_parser("kill")
    k.add_argument("--reason", default="operator kill")
    h = sub.add_parser("reset-hwm")
    h.add_argument("--operator", required=True)
    h.add_argument("--reason", required=True)
    sub.add_parser("status")
    f = sub.add_parser("flags")
    f.add_argument("action", choices=["refresh", "set"])
    f.add_argument("values", nargs="*")
    g = sub.add_parser("gate")
    g.add_argument("action", choices=["approve", "check"])
    g.add_argument("name", nargs="?")
    g.add_argument("--operator", default="")
    g.add_argument("--note")
    r = sub.add_parser("review")
    r.add_argument("--day")
    r.add_argument("--no-brain", action="store_true")
    r.add_argument("--no-jev", action="store_true")
    r.add_argument("--ship", action="store_true")
    b = sub.add_parser("backtest")
    b.add_argument("--symbol", default="BTCUSDT")
    b.add_argument("--start", required=True)
    b.add_argument("--end", required=True)
    b.add_argument("--accuracies", default="0.5,0.55,0.6,0.65,0.7,0.8,0.9")
    b.add_argument("--reported-p", type=float, default=0.92)
    pp = sub.add_parser("paper")
    pp.add_argument("--exchange", default="binanceusdm")
    pp.add_argument("--equity", type=float, default=100_000.0)
    lv = sub.add_parser("live")
    lv.add_argument("--exchange", default="binanceusdm")
    args = p.parse_args(argv)
    cfg = load_agent_config()
    handlers = {"compile": cmd_compile, "arm": cmd_arm, "kill": cmd_kill, "reset-hwm": cmd_reset_hwm,
                "status": cmd_status, "flags": cmd_flags,
                "gate": cmd_gate, "review": cmd_review, "backtest": cmd_backtest, "paper": cmd_paper, "live": cmd_live}
    handlers[args.cmd](args, cfg)


if __name__ == "__main__":
    main()
