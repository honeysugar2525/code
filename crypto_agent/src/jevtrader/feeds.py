from __future__ import annotations

import csv
import io
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Iterator

from .state_engine import StateEngine
from .types import BookUpdate, Funding, Trade

MINUTE_MS = 60_000


@dataclass(frozen=True)
class MidEvent:
    symbol: str
    recv_ms: int
    mid: float


@dataclass(frozen=True)
class FlowEvent:
    symbol: str
    recv_ms: int
    buy_quote: float
    sell_quote: float


Event = BookUpdate | Trade | Funding | MidEvent | FlowEvent


def ingest(engines: dict[str, StateEngine], ev: Event) -> None:
    eng = engines.get(ev.symbol)
    if eng is None:
        return
    if isinstance(ev, BookUpdate):
        eng.on_book(ev)
    elif isinstance(ev, Trade):
        eng.on_trade(ev)
    elif isinstance(ev, Funding):
        eng.on_funding(ev)
    elif isinstance(ev, MidEvent):
        eng.on_mid(ev.symbol, ev.recv_ms, ev.mid)
    elif isinstance(ev, FlowEvent):
        eng.on_flow(ev.symbol, ev.recv_ms, ev.buy_quote, ev.sell_quote)


def read_binance_klines(path: Path) -> list[list[str]]:
    """Rows of a data.binance.vision kline file (.zip or .csv), header lines dropped."""
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as z:
            text = z.read(z.namelist()[0]).decode()
    else:
        text = path.read_text()
    return [r for r in csv.reader(io.StringIO(text)) if r and r[0].isdigit()]


def kline_events(symbol: str, rows: Iterable[list[str]]) -> Iterator[Event]:
    """1m klines -> close mid at the candle boundary plus taker buy/sell quote volume (no order book)."""
    for r in sorted(rows, key=lambda r: int(r[0])):
        open_ms = int(r[0])
        if open_ms > 10**14:
            open_ms //= 1000
        t = open_ms + MINUTE_MS
        quote = float(r[7])
        buy = float(r[10])
        yield FlowEvent(symbol, t, buy, max(0.0, quote - buy))
        yield MidEvent(symbol, t, float(r[4]))


def merge_events(*streams: Iterable[Event]) -> Iterator[Event]:
    import heapq

    yield from heapq.merge(*streams, key=lambda e: e.recv_ms)


def run_replay(events: Iterable[Event], engines: dict[str, StateEngine], step: Callable[[int], None],
               candle_ms: int, start_ms: int | None = None) -> int:
    """Feed events in time order and call step(T) at each candle boundary T after every event with recv_ms <= T."""
    next_t = None
    steps = 0
    for ev in events:
        if next_t is None:
            first = start_ms if start_ms is not None else ev.recv_ms
            next_t = first - first % candle_ms + candle_ms
        while ev.recv_ms > next_t:
            step(next_t)
            steps += 1
            next_t += candle_ms
        ingest(engines, ev)
    if next_t is not None:
        step(next_t)
        steps += 1
    return steps


class CcxtPollingFeed:
    """Polls order books and trades over REST. recv_ms is the local clock at receipt."""

    def __init__(self, exchange, symbols: list[str], clock: Callable[[], float] = time.time, book_depth: int = 20):
        from .broker import ccxt_symbol

        self._ex = exchange
        self._syms = {s: ccxt_symbol(s) for s in symbols}
        self._clock = clock
        self._depth = book_depth
        self._since: dict[str, int] = {}
        self._seen: dict[str, set] = {s: set() for s in symbols}

    def poll(self) -> list[Event]:
        out: list[Event] = []
        for sym, csym in self._syms.items():
            ob = self._ex.fetch_order_book(csym, self._depth)
            now = int(self._clock() * 1000)
            out.append(BookUpdate(sym, int(ob.get("timestamp") or now), now,
                                  tuple((float(p), float(q)) for p, q, *_ in ob["bids"]),
                                  tuple((float(p), float(q)) for p, q, *_ in ob["asks"])))
            trades = self._ex.fetch_trades(csym, self._since.get(sym))
            now = int(self._clock() * 1000)
            for t in trades:
                tid = t.get("id") or (t["timestamp"], t["price"], t["amount"])
                if tid in self._seen[sym]:
                    continue
                self._seen[sym].add(tid)
                out.append(Trade(sym, int(t["timestamp"]), now, float(t["price"]), float(t["amount"]),
                                 t.get("side") == "buy"))
                self._since[sym] = max(self._since.get(sym, 0), int(t["timestamp"]))
            if len(self._seen[sym]) > 50_000:
                self._seen[sym] = set(list(self._seen[sym])[-10_000:])
        return out


def run_live(feed: CcxtPollingFeed, engines: dict[str, StateEngine], step: Callable[[int], None], candle_ms: int,
             poll_s: float = 2.0, clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep,
             should_stop: Callable[[], bool] = lambda: False) -> None:
    now = int(clock() * 1000)
    next_t = now - now % candle_ms + candle_ms
    while not should_stop():
        if int(clock() * 1000) >= next_t:
            step(max([next_t] + [e.frontier_ms for e in engines.values()]))
            next_t += candle_ms
            continue
        for ev in feed.poll():
            ingest(engines, ev)
        sleep(poll_s)
