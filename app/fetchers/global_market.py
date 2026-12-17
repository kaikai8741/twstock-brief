"""Global & US market indicators (SOX, Nasdaq, S&P500, Dow, TSM ADR, NVDA, USD/TWD, VIX)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

from app.fetchers.http_client import fetch_json

TAIPEI_TZ = ZoneInfo("Asia/Taipei")

GLOBAL_TICKERS = [
    {"symbol": "^SOX", "label": "費城半導體", "short": "SOX", "category": "index", "unit": ""},
    {"symbol": "^IXIC", "label": "那斯達克", "short": "NASDAQ", "category": "index", "unit": ""},
    {"symbol": "^GSPC", "label": "標普 500", "short": "S&P 500", "category": "index", "unit": ""},
    {"symbol": "^DJI", "label": "道瓊工業", "short": "DOW", "category": "index", "unit": ""},
    {"symbol": "TSM", "label": "台積電 ADR", "short": "TSM ADR", "category": "adr", "unit": "USD"},
    {"symbol": "NVDA", "label": "輝達 NVIDIA", "short": "NVDA", "category": "tech", "unit": "USD"},
    {"symbol": "AAPL", "label": "蘋果 Apple", "short": "AAPL", "category": "tech", "unit": "USD"},
    {"symbol": "TWD=X", "label": "美元 / 台幣", "short": "USD/TWD", "category": "fx", "unit": "TWD"},
    {"symbol": "^VIX", "label": "VIX 恐慌指數", "short": "VIX", "category": "sentiment", "unit": ""},
]


def _fetch_single_yahoo(spec: dict[str, str]) -> dict[str, Any]:
    sym = spec["symbol"]
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(sym)}?interval=1d&range=5d"
    data = fetch_json(url, timeout=9.0)
    result = (data.get("chart", {}).get("result") or [None])[0]
    if not result:
        raise ValueError(f"Empty Yahoo response for {sym}")

    meta = result.get("meta", {})
    quotes = (result.get("indicators", {}).get("quote") or [{}])[0]
    closes = [c for c in (quotes.get("close") or []) if c is not None]

    price = meta.get("regularMarketPrice")
    if price is None and closes:
        price = closes[-1]

    prev_close = meta.get("chartPreviousClose") or meta.get("previousClose")
    if len(closes) >= 2:
        # Use previous session close when available for accurate daily change
        prev_close = closes[-2]
    if prev_close is None:
        prev_close = price or 0.0

    price_f = float(price or 0.0)
    prev_f = float(prev_close or 0.0)
    change = price_f - prev_f if prev_f else 0.0
    change_pct = (change / prev_f * 100.0) if prev_f else 0.0

    ts = meta.get("regularMarketTime")
    updated = (
        datetime.fromtimestamp(ts, tz=TAIPEI_TZ).strftime("%m/%d %H:%M")
        if ts
        else ""
    )

    decimals = 3 if spec["category"] == "fx" else 2
    return {
        "symbol": sym,
        "label": spec["label"],
        "short": spec["short"],
        "category": spec["category"],
        "unit": spec["unit"],
        "price": round(price_f, decimals),
        "change": round(change, decimals),
        "change_pct": round(change_pct, 2),
        "updated_at": updated,
        "sparkline": [round(float(x), decimals) for x in closes[-5:]],
    }


def fetch_global_indicators(tsmc_tw_price: float | None = None) -> dict[str, Any]:
    """Fetch all global indicators concurrently and compute TSM ADR premium vs 2330."""
    items_map: dict[str, dict[str, Any]] = {}
    errors: list[str] = []

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(_fetch_single_yahoo, spec): spec for spec in GLOBAL_TICKERS}
        for fut in as_completed(futures):
            spec = futures[fut]
            try:
                items_map[spec["symbol"]] = fut.result()
            except Exception as exc:
                errors.append(f"{spec['short']}: {exc}")

    ordered = [items_map[s["symbol"]] for s in GLOBAL_TICKERS if s["symbol"] in items_map]

    # Compute TSM ADR implied TWD price & premium (1 ADR = 5 ordinary 2330 shares)
    adr_premium: dict[str, Any] | None = None
    tsm = items_map.get("TSM")
    fx = items_map.get("TWD=X")
    if tsm and fx and tsm["price"] > 0 and fx["price"] > 0:
        implied_twd = (tsm["price"] * fx["price"]) / 5.0
        adr_premium = {
            "tsm_adr_usd": tsm["price"],
            "usd_twd": fx["price"],
            "implied_2330_twd": round(implied_twd, 1),
            "spot_2330_twd": round(tsmc_tw_price, 1) if tsmc_tw_price else None,
            "premium_pct": (
                round((implied_twd - tsmc_tw_price) / tsmc_tw_price * 100.0, 2)
                if tsmc_tw_price and tsmc_tw_price > 0
                else None
            ),
        }

    return {
        "indicators": ordered,
        "tsm_adr_analysis": adr_premium,
        "errors": errors,
    }
