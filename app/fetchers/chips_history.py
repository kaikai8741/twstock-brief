"""Multi-day TWSE institutional flow (T86 5-day history) & per-stock margin/short (MI_MARGN) fetchers."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.fetchers.http_client import fetch_json, parse_int, roc_to_iso
from app.fetchers.tpex import fetch_tpex_3insti_for_date, fetch_tpex_margin_all
from app.storage import read_cache, read_stale_cache, write_cache

TAIPEI_TZ = ZoneInfo("Asia/Taipei")

TWSE_T86_BASE = "https://www.twse.com.tw/rwd/zh/fund/T86?selectType=ALLBUT0999&response=json"
TWSE_MARGN_ALL_BASE = "https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?selectType=ALL&response=json"


def _parse_t86_payload(data: dict[str, Any]) -> dict[str, Any]:
    date_iso = roc_to_iso(data.get("date", ""))
    by_code: dict[str, dict[str, int]] = {}
    for row in data.get("data", []) or []:
        if len(row) < 19:
            continue
        code = str(row[0]).strip()
        if not code:
            continue
        foreign_lots = int(round((parse_int(row[4]) + parse_int(row[7])) / 1000.0))
        trust_lots = int(round(parse_int(row[10]) / 1000.0))
        dealer_lots = int(round(parse_int(row[11]) / 1000.0))
        total_lots = int(round(parse_int(row[18]) / 1000.0))
        by_code[code] = {
            "f": foreign_lots,
            "t": trust_lots,
            "d": dealer_lots,
            "tot": total_lots,
        }
    return {"date": date_iso, "by_code": by_code}


def _merge_tpex_3insti(parsed: dict[str, Any], date_yyyymmdd: str) -> dict[str, Any]:
    """Enrich a single-day T86 dict with TPEx OTC 3-institutional flows for the same date."""
    if not date_yyyymmdd or len(date_yyyymmdd) != 8:
        return parsed
    try:
        tpex_map = fetch_tpex_3insti_for_date(date_yyyymmdd)
        if tpex_map:
            merged = dict(tpex_map)
            merged.update(parsed.get("by_code") or {})
            return {"date": parsed.get("date", ""), "by_code": merged}
    except Exception:
        pass
    return parsed


def _fetch_t86_for_date(date_yyyymmdd: str) -> dict[str, Any] | None:
    cache_key = f"t86_all_day_{date_yyyymmdd}"
    # Historical single-day T86 + TPEx 3-insti is immutable once published -> cache for 7 days
    cached = read_cache(cache_key, ttl_seconds=86400 * 7)
    if cached and cached.get("by_code"):
        return cached

    url = f"{TWSE_T86_BASE}&date={date_yyyymmdd}"
    try:
        data = fetch_json(url, timeout=12.0)
        if isinstance(data, dict) and data.get("stat") == "OK" and data.get("data"):
            parsed = _parse_t86_payload(data)
            if parsed["by_code"]:
                parsed = _merge_tpex_3insti(parsed, date_yyyymmdd)
                write_cache(cache_key, parsed)
                return parsed
    except Exception:
        pass
    return None


def fetch_t86_multi_day(days: int = 5, force_latest: bool = False) -> list[dict[str, Any]]:
    """Fetch the most recent `days` trading sessions of TWSE T86 + TPEx 3-insti, ordered newest -> oldest."""
    latest_cache_key = "t86_all_latest_meta"
    latest_parsed: dict[str, Any] | None = None
    if not force_latest:
        latest_parsed = read_cache(latest_cache_key, ttl_seconds=600)

    if not latest_parsed:
        try:
            raw = fetch_json(TWSE_T86_BASE, timeout=12.0)
            if isinstance(raw, dict) and raw.get("stat") == "OK" and raw.get("data"):
                latest_parsed = _parse_t86_payload(raw)
                if latest_parsed["date"]:
                    yyyymmdd = latest_parsed["date"].replace("-", "")
                    latest_parsed = _merge_tpex_3insti(latest_parsed, yyyymmdd)
                    write_cache(f"t86_all_day_{yyyymmdd}", latest_parsed)
                    write_cache(latest_cache_key, latest_parsed)
        except Exception:
            latest_parsed = read_stale_cache(latest_cache_key)

    anchor_dt = datetime.now(TAIPEI_TZ)
    if latest_parsed and latest_parsed.get("date"):
        try:
            anchor_dt = datetime.strptime(latest_parsed["date"], "%Y-%m-%d").replace(tzinfo=TAIPEI_TZ)
        except ValueError:
            pass

    candidates: list[str] = []
    seen_dates: set[str] = set()
    sessions: list[dict[str, Any]] = []

    if latest_parsed and latest_parsed.get("date"):
        sessions.append(latest_parsed)
        seen_dates.add(latest_parsed["date"])

    for offset in range(1, 16):
        d = anchor_dt - timedelta(days=offset)
        if d.weekday() >= 5:
            continue
        iso = d.strftime("%Y-%m-%d")
        if iso not in seen_dates:
            candidates.append(d.strftime("%Y%m%d"))
        if len(candidates) >= days + 3:
            break

    fetched_map: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        futs = {pool.submit(_fetch_t86_for_date, ds): ds for ds in candidates}
        for fut in as_completed(futs):
            res = fut.result()
            if res and res.get("date") and res["date"] not in seen_dates:
                fetched_map[res["date"]] = res

    for date_key in sorted(fetched_map.keys(), reverse=True):
        sessions.append(fetched_map[date_key])
        if len(sessions) >= days:
            break

    sessions.sort(key=lambda x: x["date"], reverse=True)
    return sessions[:days]


def fetch_stock_margin_all(force_refresh: bool = False) -> dict[str, Any]:
    """Fetch per-stock TWSE + TPEx margin & short selling balances and daily changes."""
    cache_key = "tw_all_margin_stocks"
    if not force_refresh:
        cached = read_cache(cache_key, ttl_seconds=600)
        if cached:
            return cached

    data: dict[str, Any] = {}
    try:
        raw = fetch_json(TWSE_MARGN_ALL_BASE, timeout=14.0)
        if isinstance(raw, dict) and raw.get("stat") == "OK":
            data = raw
        else:
            now = datetime.now(TAIPEI_TZ)
            for offset in range(1, 6):
                d = now - timedelta(days=offset)
                if d.weekday() >= 5:
                    continue
                cand = fetch_json(f"{TWSE_MARGN_ALL_BASE}&date={d.strftime('%Y%m%d')}", timeout=12.0)
                if isinstance(cand, dict) and cand.get("stat") == "OK":
                    data = cand
                    break
    except Exception:
        stale = read_stale_cache(cache_key)
        if stale:
            return stale
        return {"date": "", "by_code": {}}

    date_iso = roc_to_iso(data.get("date", ""))
    by_code: dict[str, dict[str, Any]] = {}
    # Load TPEx margin balances first so TWSE takes precedence on any overlap
    try:
        by_code.update(fetch_tpex_margin_all())
    except Exception:
        pass

    tables = data.get("tables") or []
    rows = tables[1].get("data", []) if len(tables) >= 2 else []
    for row in rows:
        if len(row) < 14:
            continue
        code = str(row[0]).strip()
        if not code:
            continue
        m_prev = parse_int(row[5])
        m_curr = parse_int(row[6])
        m_limit = parse_int(row[7])
        s_prev = parse_int(row[11])
        s_curr = parse_int(row[12])
        m_diff = m_curr - m_prev
        s_diff = s_curr - s_prev
        m_usage = round(m_curr / m_limit * 100.0, 1) if m_limit > 0 else 0.0
        sm_ratio = round(s_curr / m_curr * 100.0, 1) if m_curr > 0 else 0.0
        by_code[code] = {
            "margin_balance": m_curr,
            "margin_diff": m_diff,
            "margin_usage_pct": m_usage,
            "short_balance": s_curr,
            "short_diff": s_diff,
            "short_margin_ratio_pct": sm_ratio,
        }

    result = {"date": date_iso, "by_code": by_code}
    if by_code:
        write_cache(cache_key, result)
    return result
