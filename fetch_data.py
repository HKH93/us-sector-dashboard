#!/usr/bin/env python3
"""Fetch daily bars for SPDR sector ETFs + SPY from Yahoo Finance and compute
returns / volume relative-strength metrics. Writes data.json next to this file.

Usage: python3 fetch_data.py
"""
import json
import os
import sys
import time
from datetime import datetime, timezone, timedelta

import requests

HERE = os.environ.get("OUT_DIR") or os.path.dirname(os.path.abspath(__file__))

BENCH = "SPY"
SECTORS = [
    ("XLK", "Technology", "기술"),
    ("XLC", "Communication Services", "커뮤니케이션"),
    ("XLY", "Consumer Discretionary", "경기소비재"),
    ("XLP", "Consumer Staples", "필수소비재"),
    ("XLE", "Energy", "에너지"),
    ("XLF", "Financials", "금융"),
    ("XLV", "Health Care", "헬스케어"),
    ("XLI", "Industrials", "산업재"),
    ("XLB", "Materials", "소재"),
    ("XLRE", "Real Estate", "부동산"),
    ("XLU", "Utilities", "유틸리티"),
]
PERIODS = [("1D", 1), ("1W", 5), ("1M", 21), ("3M", 63), ("6M", 126), ("YTD", None), ("1Y", 252)]
HOSTS = ["query1.finance.yahoo.com", "query2.finance.yahoo.com"]


def fetch(sym):
    last_err = None
    for attempt in range(3):
        host = HOSTS[attempt % 2]
        url = f"https://{host}/v8/finance/chart/{sym}"
        try:
            r = requests.get(url, params={"range": "2y", "interval": "1d", "includeAdjustedClose": "true"},
                             headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
            r.raise_for_status()
            res = r.json()["chart"]["result"][0]
            ts = res["timestamp"]
            q = res["indicators"]["quote"][0]
            adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose") or q["close"]
            rows = []
            for i, t in enumerate(ts):
                c, a, v = q["close"][i], adj[i], q["volume"][i]
                if c is None or a is None or v is None:
                    continue
                d = datetime.fromtimestamp(t, tz=timezone(timedelta(hours=-5))).date().isoformat()
                rows.append((d, float(c), float(a), int(v)))
            return rows, res["meta"]
        except Exception as e:  # noqa: BLE001
            last_err = e
            time.sleep(2)
    raise RuntimeError(f"{sym}: {last_err}")


def pct(a, b):
    return (a / b - 1.0) * 100.0 if b else None


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def metrics(rows):
    adj = [r[2] for r in rows]
    vol = [r[3] for r in rows]
    close = [r[1] for r in rows]
    last = adj[-1]
    out = {"returns": {}}
    last_year = rows[-1][0][:4]
    for name, n in PERIODS:
        if n is None:
            prev = [r[2] for r in rows if r[0][:4] < last_year]
            out["returns"][name] = pct(last, prev[-1]) if prev else None
        else:
            out["returns"][name] = pct(last, adj[-1 - n]) if len(adj) > n else None
    # Volume ratios: recent N-day avg vs the 60 trading days before that window
    def vratio(n):
        if len(vol) < n + 60:
            return None
        return mean(vol[-n:]) / mean(vol[-n - 60:-n])
    out["vol5"] = vratio(5)
    out["vol20"] = vratio(20)
    out["avgDollarVol20"] = mean([c * v for c, v in zip(close[-20:], vol[-20:])])
    hi = max(close[-252:])
    out["fromHigh"] = pct(close[-1], hi)
    out["close"] = close[-1]
    # 1Y indexed series (adj close, base 100) + daily volume ratio (vol / trailing 60d avg)
    tail = rows[-253:]
    base = tail[0][2]
    out["series"] = {
        "d": [r[0] for r in tail],
        "px": [round(r[2] / base * 100, 3) for r in tail],
    }
    return out


def main():
    data = {"generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "benchmark": BENCH, "periods": [p[0] for p in PERIODS], "items": []}
    raw = {}
    for sym in [BENCH] + [s[0] for s in SECTORS]:
        raw[sym], _ = fetch(sym)
        time.sleep(0.4)
    asof = raw[BENCH][-1][0]
    data["asOf"] = asof
    bench = metrics(raw[BENCH])
    for sym, en, ko in [(BENCH, "S&P 500", "S&P 500 (기준)")] + SECTORS:
        m = bench if sym == BENCH else metrics(raw[sym])
        if raw[sym][-1][0] != asof:
            print(f"warn: {sym} last bar {raw[sym][-1][0]} != {asof}", file=sys.stderr)
        rel = {k: (None if m["returns"][k] is None or bench["returns"][k] is None
                   else m["returns"][k] - bench["returns"][k]) for k in m["returns"]}
        item = {"sym": sym, "name": en, "ko": ko, "isBench": sym == BENCH,
                "close": m["close"], "returns": m["returns"], "rel": rel,
                "vol5": m["vol5"], "vol20": m["vol20"],
                "volRel20": (m["vol20"] / bench["vol20"]) if m["vol20"] and bench["vol20"] else None,
                "avgDollarVol20": m["avgDollarVol20"], "fromHigh": m["fromHigh"],
                "series": m["series"]}
        data["items"].append(item)
    with open(os.path.join(HERE, "data.json"), "w") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print(f"ok asOf={asof} items={len(data['items'])}")


if __name__ == "__main__":
    main()
