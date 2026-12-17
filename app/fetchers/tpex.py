"""TPEx (Taipei Exchange / 櫃買中心) live index & OTC quotes fetcher."""
from __future__ import annotations

from typing import Any

from app.fetchers.http_client import fetch_json, parse_float, parse_int, roc_to_iso

TPEX_INDEX_URL = "https://www.tpex.org.tw/openapi/v1/tpex_index"
TPEX_QUOTES_URL = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes"


def fetch_tpex_index() -> dict[str, Any]:
    """Fetch TPEx (櫃買指數) latest close & recent history."""
    rows = fetch_json(TPEX_INDEX_URL, timeout=12.0)
    history: list[dict[str, Any]] = []
    for row in rows or []:
        close_v = parse_float(row.get("Close"))
        if close_v <= 0:
            continue
        change_v = parse_float(row.get("Change"))
        prev = close_v - change_v
        pct = (change_v / prev * 100.0) if prev > 0 else 0.0
        history.append(
            {
                "date": roc_to_iso(row.get("Date", "")),
                "open": round(parse_float(row.get("Open")), 2),
                "high": round(parse_float(row.get("High")), 2),
                "low": round(parse_float(row.get("Low")), 2),
                "close": round(close_v, 2),
                "change": round(change_v, 2),
                "change_pct": round(pct, 2),
            }
        )
    latest = history[-1] if history else {}
    return {
        "latest": {
            "name": "櫃買指數",
            "code": "TPEX",
            "date": latest.get("date", ""),
            "close": latest.get("close", 0.0),
            "change": latest.get("change", 0.0),
            "change_pct": latest.get("change_pct", 0.0),
        },
        "history": history[-15:],
    }


def fetch_tpex_stocks() -> dict[str, dict[str, Any]]:
    """Fetch OTC stock daily quotes with graceful fallback on slow TPEx responses."""
    rows = fetch_json(TPEX_QUOTES_URL, timeout=18.0, retries=0)
    stocks: dict[str, dict[str, Any]] = {}
    for row in rows or []:
        code = str(row.get("SecuritiesCompanyCode", "")).strip()
        if not code:
            continue
        close_p = parse_float(row.get("Close"))
        if close_p <= 0:
            continue
        change = parse_float(row.get("Change"))
        prev_close = close_p - change
        change_pct = (change / prev_close * 100.0) if prev_close > 0 else 0.0
        shares = parse_int(row.get("TradingShares"))
        amount = parse_float(row.get("TransactionAmount"))
        stocks[code] = {
            "code": code,
            "name": str(row.get("CompanyName", "")).strip(),
            "market": "TPEX",
            "date": roc_to_iso(row.get("Date", "")),
            "open": round(parse_float(row.get("Open")), 2),
            "high": round(parse_float(row.get("High")), 2),
            "low": round(parse_float(row.get("Low")), 2),
            "close": round(close_p, 2),
            "change": round(change, 2),
            "change_pct": round(change_pct, 2),
            "volume_lots": int(round(shares / 1000.0)),
            "trade_value_yi": round(amount / 1e8, 2),
            "transactions": parse_int(row.get("TransactionNumber")),
        }
    return stocks
