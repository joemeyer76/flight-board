"""Stock and crypto quotes for the Markets screen (display only).

Uses Yahoo Finance's public chart feed: no key, near real time for stocks, around the
clock for crypto. It isn't an official API, so every failure is soft: the screen keeps
the last good quotes (marked stale) or is skipped.
Crypto tickers like BTC or ETH are looked up as BTC-USD; anything else as typed.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone

log = logging.getLogger(__name__)

URL = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=1d&interval={iv}"
HEADERS = {"User-Agent": "Mozilla/5.0 (flight board)"}
CRYPTO = {"BTC", "ETH", "SOL", "DOGE", "XRP", "ADA", "LTC", "AVAX", "DOT", "LINK", "BCH",
          "SHIB", "XLM", "MATIC", "POL", "TRX", "USDC", "USDT", "ATOM", "UNI", "ETC", "SUI",
          "HBAR", "TON", "PEPE", "NEAR", "APT", "ARB", "OP"}
REFRESH_S = 180
STALE_S = 6 * 3600
MAX_SYMBOLS = 8


@dataclass
class Quote:
    symbol: str                 # as the user typed it (AAPL, BTC)
    name: str
    price: float
    prev_close: float
    currency: str = "USD"
    crypto: bool = False
    open_now: bool = True       # regular trading session right now (always for crypto)
    points: list[float] = field(default_factory=list)   # today's prices, for the sparkline
    at: datetime | None = None

    @property
    def change(self) -> float:
        return self.price - self.prev_close

    @property
    def change_pct(self) -> float:
        return 100 * self.change / self.prev_close if self.prev_close else 0.0


def clean(symbols) -> list[str]:
    """Normalize a user list: 'aapl, $btc  voo' -> ['AAPL', 'BTC', 'VOO']."""
    if isinstance(symbols, str):
        symbols = symbols.replace(",", " ").split()
    out = []
    for s in symbols:
        s = s.strip().upper().lstrip("$")
        if s and s not in out and all(c.isalnum() or c in ".-^=" for c in s) and len(s) <= 12:
            out.append(s)
    return out[:MAX_SYMBOLS]


def yahoo_symbol(sym: str) -> str:
    return f"{sym}-USD" if sym in CRYPTO else sym


def parse(sym: str, data: dict) -> Quote:
    res = data["chart"]["result"][0]
    meta = res["meta"]
    closes = (res.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
    points = [float(v) for v in closes if v is not None]
    crypto = meta.get("instrumentType") == "CRYPTOCURRENCY"
    price = float(meta["regularMarketPrice"])
    prev = float(meta.get("chartPreviousClose") or meta.get("previousClose") or price)
    open_now = True
    period = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
    if not crypto and period:
        now = time.time()
        open_now = period.get("start", 0) <= now <= period.get("end", 0)
    # Yahoo cuts shortName at 31 characters ("Vanguard Morningstar Total Stoc"), so use the
    # full name unless it's very long.
    full, short = meta.get("longName"), meta.get("shortName")
    name = (full if full and len(full) <= 44 else short or full) or sym
    if crypto:
        name = name.replace(" USD", "")
    at = meta.get("regularMarketTime")
    return Quote(sym, name, price, prev, meta.get("currency") or "USD", crypto, open_now, points,
                 datetime.fromtimestamp(at, timezone.utc) if at else None)


def fetch(sym: str, timeout: float = 10) -> Quote:
    ysym = urllib.parse.quote(yahoo_symbol(sym))
    iv = "15m" if sym in CRYPTO else "5m"
    req = urllib.request.Request(URL.format(sym=ysym, iv=iv), headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return parse(sym, json.load(r))


class Markets:
    """Keeps quotes fresh in a background thread so drawing never waits on the network."""

    def __init__(self, symbols, fetcher=fetch):
        self.symbols = clean(symbols)
        self.fetcher = fetcher
        self.quotes: dict[str, Quote] = {}
        self.updated = 0.0
        self._lock = threading.Lock()
        self._busy = False

    def refresh(self) -> None:
        got = {}
        for s in self.symbols:
            try:
                got[s] = self.fetcher(s)
            except Exception as e:   # one bad symbol shouldn't sink the rest
                log.warning("quote %s failed: %s", s, e)
        with self._lock:
            self.quotes.update(got)
            if got:
                self.updated = time.time()

    def get(self) -> tuple[list[Quote], bool] | None:
        """(quotes in the user's order, stale?) or None if there's nothing to show."""
        age = time.time() - self.updated
        if age > REFRESH_S and not self._busy:
            self._busy = True

            def run():
                try:
                    self.refresh()
                finally:
                    self._busy = False
            threading.Thread(target=run, daemon=True).start()
        with self._lock:
            qs = [self.quotes[s] for s in self.symbols if s in self.quotes]
        if not qs or age > STALE_S:
            return None
        return qs, age > 3 * REFRESH_S


SAMPLE = [
    Quote("AAPL", "Apple Inc.", 352.27, 354.05, points=[354, 353.1, 351.2, 350.4, 351.8, 352.27]),
    Quote("VOO", "Vanguard S&P 500 ETF", 612.4, 608.9, points=[609, 610.5, 611.2, 610.8, 612.4]),
    Quote("TSLA", "Tesla, Inc.", 401.12, 409.88, points=[409, 405, 403, 404.5, 401.12]),
    Quote("BTC", "Bitcoin", 104250.0, 102980.0, crypto=True,
          points=[102980, 103400, 103100, 103900, 104250]),
    Quote("ETH", "Ethereum", 3921.5, 3990.2, crypto=True, points=[3990, 3960, 3935, 3940, 3921.5]),
]
