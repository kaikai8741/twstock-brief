"""Official TWSE (TWTB4U) & TPEx (intraday/stat) Day-Trading (現股當沖) Fetchers."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.fetchers.http_client import fetch_json, parse_float, parse_int, roc_to_iso
from app.storage import read_cache, read_stale_cache, write_cache

TAIPEI_TZ = ZoneInfo("Asia/Taipei")

TWSE_TWTB4U_URL = "https://www.twse.com.tw/rwd/zh/dayTrading/TWTB4U?response=json"
TPEX_INTRADAY_STAT_URL = "https://www.tpex.org.tw/www/zh-tw/intraday/stat"


def _parse_pct_cell(val: Any) -> float:
    return parse_float(str(val or "").replace("%", "").strip())


def fetch_twse_daytrade_stats() -> dict[str, Any]:
    """Fetch TWSE daily day-trading market summary + per-stock eligibility & volume/turnover."""
    cache_key = "twse_daytrade_twtb4u_v1"
    cached = read_cache(cache_key, ttl_seconds=1800)
    if isinstance(cached, dict) and cached.get("stocks"):
        return cached

    now = datetime.now(TAIPEI_TZ)
    chosen: dict[str, Any] | None = None

    # Step back through recent trading dates until we get a completed trading day (with table 0 summary + 6-col table 1)
    for offset in range(0, 8):
        d = now - timedelta(days=offset)
        if offset > 0 and d.weekday() >= 5:
            continue
        url = TWSE_TWTB4U_URL if offset == 0 else f"{TWSE_TWTB4U_URL}&date={d.strftime('%Y%m%d')}"
        try:
            payload = fetch_json(url, timeout=14.0, retries=1)
        except Exception:
            continue
        if not isinstance(payload, dict) or payload.get("stat") != "OK":
            continue
        tables = payload.get("tables") or []
        if len(tables) >= 2 and (tables[0].get("data") or []) and (tables[1].get("data") or []):
            # Ensure table 1 has volume/amount columns (6 cols) rather than just next-day eligible list (3 cols)
            sample = tables[1]["data"][0]
            if len(sample) >= 6:
                chosen = payload
                break

    if not chosen:
        stale = read_stale_cache(cache_key)
        return stale if isinstance(stale, dict) else {"date": "", "market_summary": {}, "stocks": {}}

    tables = chosen.get("tables") or []
    date_iso = roc_to_iso(chosen.get("date", ""))
    sum_row = (tables[0].get("data") or [[]])[0]
    market_summary = {
        "date": date_iso,
        "dt_shares": parse_int(sum_row[0]) if len(sum_row) > 0 else 0,
        "dt_volume_ratio_pct": round(_parse_pct_cell(sum_row[1]), 2) if len(sum_row) > 1 else 0.0,
        "dt_buy_yi": round(parse_float(sum_row[2]) / 1e8, 2) if len(sum_row) > 2 else 0.0,
        "dt_buy_ratio_pct": round(_parse_pct_cell(sum_row[3]), 2) if len(sum_row) > 3 else 0.0,
        "dt_sell_yi": round(parse_float(sum_row[4]) / 1e8, 2) if len(sum_row) > 4 else 0.0,
        "dt_sell_ratio_pct": round(_parse_pct_cell(sum_row[5]), 2) if len(sum_row) > 5 else 0.0,
    }

    stocks: dict[str, dict[str, Any]] = {}
    for row in tables[1].get("data") or []:
        if len(row) < 6:
            continue
        code = str(row[0]).strip()
        if not code:
            continue
        suspend_flag = str(row[2] or "").strip().upper()
        dt_shares = parse_int(row[3])
        dt_buy = parse_float(row[4])
        dt_sell = parse_float(row[5])
        stocks[code] = {
            "code": code,
            "name": str(row[1]).strip(),
            "market": "TWSE",
            "can_short_dt": suspend_flag != "Y",
            "suspend_short_flag": suspend_flag,
            "dt_lots": int(round(dt_shares / 1000.0)),
            "dt_shares": dt_shares,
            "dt_turnover_yi": round((dt_buy + dt_sell) / 2.0 / 1e8, 2),
        }

    result = {"date": date_iso, "market_summary": market_summary, "stocks": stocks}
    if stocks:
        write_cache(cache_key, result)
    return result


def fetch_tpex_daytrade_stats() -> dict[str, Any]:
    """Fetch TPEx daily day-trading market summary + per-stock eligibility & volume/turnover."""
    cache_key = "tpex_daytrade_stat_v1"
    cached = read_cache(cache_key, ttl_seconds=1800)
    if isinstance(cached, dict) and cached.get("stocks"):
        return cached

    now = datetime.now(TAIPEI_TZ)
    chosen: dict[str, Any] | None = None

    for offset in range(0, 8):
        d = now - timedelta(days=offset)
        if offset > 0 and d.weekday() >= 5:
            continue
        date_q = d.strftime("%Y/%m/%d")
        url = f"{TPEX_INTRADAY_STAT_URL}?type=Daily&date={date_q}&response=json"
        try:
            payload = fetch_json(url, timeout=16.0, retries=1)
        except Exception:
            continue
        if not isinstance(payload, dict):
            continue
        tables = payload.get("tables") or []
        if len(tables) >= 2 and (tables[0].get("data") or []) and (tables[1].get("data") or []):
            sample = tables[1]["data"][0]
            if len(sample) >= 6:
                chosen = payload
                break

    if not chosen:
        stale = read_stale_cache(cache_key)
        return stale if isinstance(stale, dict) else {"date": "", "market_summary": {}, "stocks": {}}

    tables = chosen.get("tables") or []
    date_iso = roc_to_iso(chosen.get("date", ""))
    sum_row = (tables[0].get("data") or [[]])[0]
    market_summary = {
        "date": date_iso,
        "dt_shares": parse_int(sum_row[0]) if len(sum_row) > 0 else 0,
        "dt_volume_ratio_pct": round(_parse_pct_cell(sum_row[1]), 2) if len(sum_row) > 1 else 0.0,
        "dt_buy_yi": round(parse_float(sum_row[2]) / 1e8, 2) if len(sum_row) > 2 else 0.0,
        "dt_buy_ratio_pct": round(_parse_pct_cell(sum_row[3]), 2) if len(sum_row) > 3 else 0.0,
        "dt_sell_yi": round(parse_float(sum_row[4]) / 1e8, 2) if len(sum_row) > 4 else 0.0,
        "dt_sell_ratio_pct": round(_parse_pct_cell(sum_row[5]), 2) if len(sum_row) > 5 else 0.0,
    }

    stocks: dict[str, dict[str, Any]] = {}
    for row in tables[1].get("data") or []:
        if len(row) < 6:
            continue
        code = str(row[0]).strip()
        if not code:
            continue
        suspend_flag = str(row[2] or "").strip().upper()
        dt_shares = parse_int(row[3])
        dt_buy = parse_float(row[4])
        dt_sell = parse_float(row[5])
        stocks[code] = {
            "code": code,
            "name": str(row[1]).strip(),
            "market": "TPEX",
            "can_short_dt": suspend_flag != "Y",
            "suspend_short_flag": suspend_flag,
            "dt_lots": int(round(dt_shares / 1000.0)),
            "dt_shares": dt_shares,
            "dt_turnover_yi": round((dt_buy + dt_sell) / 2.0 / 1e8, 2),
        }

    result = {"date": date_iso, "market_summary": market_summary, "stocks": stocks}
    if stocks:
        write_cache(cache_key, result)
    return result


def fetch_all_daytrade_stats() -> dict[str, Any]:
    """Fetch unified TWSE + TPEx official day-trading stats & eligible stock map."""
    twse = fetch_twse_daytrade_stats()
    tpex = fetch_tpex_daytrade_stats()
    merged_stocks: dict[str, dict[str, Any]] = {}
    merged_stocks.update(tpex.get("stocks") or {})
    merged_stocks.update(twse.get("stocks") or {})
    return {
        "twse_date": twse.get("date", ""),
        "tpex_date": tpex.get("date", ""),
        "twse_summary": twse.get("market_summary") or {},
        "tpex_summary": tpex.get("market_summary") or {},
        "stocks": merged_stocks,
    }
