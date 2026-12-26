"""TPEx (Taipei Exchange / 櫃買中心) live index, OTC quotes, fundamentals, historical PE & chips fetchers."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.fetchers.http_client import fetch_json, parse_float, parse_int, roc_to_iso
from app.storage import read_cache, read_stale_cache, write_cache

TAIPEI_TZ = ZoneInfo("Asia/Taipei")

TPEX_INDEX_URL = "https://www.tpex.org.tw/openapi/v1/tpex_index"
TPEX_QUOTES_URL = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes"
TPEX_PERATIO_URL = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_peratio_analysis"
TPEX_PE_HIST_URL = "https://www.tpex.org.tw/www/zh-tw/afterTrading/peQryDate"
TPEX_REVENUE_URL = "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O"
TPEX_INCOME14_URL = "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap14_O"
TPEX_INCOME06_CI_URL = "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap06_O_ci"
TPEX_BALANCE07_CI_URL = "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap07_O_ci"
TPEX_INSTI_DAILY_URL = "https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade"
TPEX_MARGIN_BAL_URL = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_margin_balance"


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
    """Fetch OTC stock daily quotes with stale-cache fallback on slow TPEx responses."""
    cache_key = "tpex_mainboard_quotes_v1"
    stocks: dict[str, dict[str, Any]] = {}
    try:
        rows = fetch_json(TPEX_QUOTES_URL, timeout=18.0, retries=1)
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
        if stocks:
            write_cache(cache_key, stocks)
            return stocks
    except Exception:
        pass
    stale = read_stale_cache(cache_key)
    return stale if isinstance(stale, dict) else {}


def fetch_tpex_peratio() -> dict[str, dict[str, Any]]:
    """Fetch daily TPEx P/E, P/B, and Dividend Yield (OpenAPI with peQryDate fallback)."""
    out: dict[str, dict[str, Any]] = {}
    try:
        rows = fetch_json(TPEX_PERATIO_URL, timeout=16.0, retries=1)
        for row in rows or []:
            code = str(row.get("SecuritiesCompanyCode", "")).strip()
            if not code:
                continue
            out[code] = {
                "code": code,
                "name": str(row.get("CompanyName", "")).strip(),
                "date": roc_to_iso(row.get("Date", "")),
                "pe": parse_float(row.get("PriceEarningRatio"), 0.0),
                "pb": parse_float(row.get("PriceBookRatio"), 0.0),
                "dividend_yield": parse_float(row.get("YieldRatio"), 0.0),
            }
        if out:
            return out
    except Exception:
        pass

    # Fallback via web peQryDate endpoint
    now = datetime.now(TAIPEI_TZ)
    for back in range(6):
        d = now - timedelta(days=back)
        if d.weekday() >= 5:
            continue
        url = f"{TPEX_PE_HIST_URL}?date={d.strftime('%Y/%m/%d')}&response=json"
        try:
            res = fetch_json(url, timeout=12.0, retries=0)
            tables = (res.get("tables") or []) if isinstance(res, dict) else []
            rows = tables[0].get("data", []) if tables else []
            if rows:
                date_iso = roc_to_iso(res.get("date", "")) or d.strftime("%Y-%m-%d")
                for row in rows:
                    if len(row) < 7:
                        continue
                    code = str(row[0]).strip()
                    if not code:
                        continue
                    out[code] = {
                        "code": code,
                        "name": str(row[1]).strip(),
                        "date": date_iso,
                        "pe": parse_float(row[2], 0.0),
                        "pb": parse_float(row[6], 0.0),
                        "dividend_yield": parse_float(row[5], 0.0),
                    }
                if out:
                    return out
        except Exception:
            continue
    return out


def fetch_tpex_pe_hist_quarter(anchor_dt: datetime) -> tuple[str, dict[str, tuple[float, float, float]]]:
    """Fetch a single historical TPEx peQryDate trading day near `anchor_dt` (cached 30 days)."""
    for back in range(7):
        d = anchor_dt - timedelta(days=back)
        if d.weekday() >= 5:
            continue
        ds = d.strftime("%Y%m%d")
        day_cache_key = f"tpex_pe_hist_{ds}"
        cached = read_cache(day_cache_key, ttl_seconds=86400 * 30)
        if cached and isinstance(cached, dict):
            return ds, {
                k: (float(v[0]), float(v[1]), float(v[2]))
                for k, v in cached.items()
                if isinstance(v, list) and len(v) == 3
            }

        url = f"{TPEX_PE_HIST_URL}?date={d.strftime('%Y/%m/%d')}&response=json"
        try:
            res = fetch_json(url, timeout=12.0, retries=0)
            tables = (res.get("tables") or []) if isinstance(res, dict) else []
            rows = tables[0].get("data", []) if tables else []
            if rows:
                parsed: dict[str, list[float]] = {}
                for row in rows:
                    if len(row) < 7:
                        continue
                    code = str(row[0]).strip()
                    if not (len(code) == 4 and code.isdigit() and not code.startswith("00")):
                        continue
                    pe = parse_float(row[2], 0.0)
                    pb = parse_float(row[6], 0.0)
                    if pe > 0 or pb > 0:
                        parsed[code] = [pe, pb, 0.0]
                if parsed:
                    write_cache(day_cache_key, parsed)
                    return ds, {k: (v[0], v[1], v[2]) for k, v in parsed.items()}
        except Exception:
            continue
    return "", {}


def fetch_tpex_income_and_margins() -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Fetch TPEx cumulative quarterly income statements (t187ap14_O + t187ap06_O_ci) and derive margins."""
    cache_key = "tpex_income_margins_v1"
    cached = read_cache(cache_key, ttl_seconds=86400)
    if cached and isinstance(cached, dict) and cached.get("income"):
        return cached["income"], cached.get("margins") or {}

    income: dict[str, dict[str, Any]] = {}
    margins: dict[str, dict[str, Any]] = {}

    try:
        rows14 = fetch_json(TPEX_INCOME14_URL, timeout=18.0, retries=1)
        for row in rows14 or []:
            code = str(row.get("SecuritiesCompanyCode") or row.get("公司代號") or "").strip()
            if not code:
                continue
            year_roc = int(parse_float(row.get("Year") or row.get("年度"), 0))
            quarter = int(parse_float(row.get("季別") or row.get("Season"), 0))
            rev_k = parse_float(row.get("營業收入"))
            op_k = parse_float(row.get("營業利益"))
            non_op_k = parse_float(row.get("營業外收入及支出"))
            ni_k = parse_float(row.get("稅後淨利"))
            income[code] = {
                "year": year_roc + 1911 if year_roc else 0,
                "quarter": quarter,
                "industry": str(row.get("產業別", "")).strip(),
                "eps_cum": parse_float(row.get("基本每股盈餘") or row.get("基本每股盈餘(元)")),
                "revenue_k": rev_k,
                "op_income_k": op_k,
                "non_op_k": non_op_k,
                "net_income_k": ni_k,
            }
            if rev_k > 0:
                margins[code] = {
                    "gross_margin_pct": 0.0,
                    "op_margin_pct": round(op_k / rev_k * 100.0, 2),
                    "pretax_margin_pct": round((op_k + non_op_k) / rev_k * 100.0, 2),
                    "net_margin_pct": round(ni_k / rev_k * 100.0, 2),
                }
    except Exception:
        pass

    # Optional: enrich exact gross margin from detailed CI income statement (t187ap06_O_ci)
    try:
        rows06 = fetch_json(TPEX_INCOME06_CI_URL, timeout=10.0, retries=0)
        for row in rows06 or []:
            code = str(row.get("SecuritiesCompanyCode") or row.get("公司代號") or "").strip()
            if not code:
                continue
            rev_k = parse_float(row.get("營業收入"))
            gp_k = parse_float(row.get("營業毛利（毛損）淨額")) or parse_float(row.get("營業毛利（毛損）"))
            op_k = parse_float(row.get("營業利益（損失）"))
            pretax_k = parse_float(row.get("稅前淨利（淨損）"))
            ni_k = parse_float(row.get("本期淨利（淨損）"))
            if rev_k > 0:
                margins[code] = {
                    "gross_margin_pct": round(gp_k / rev_k * 100.0, 2) if gp_k else margins.get(code, {}).get("gross_margin_pct", 0.0),
                    "op_margin_pct": round(op_k / rev_k * 100.0, 2),
                    "pretax_margin_pct": round(pretax_k / rev_k * 100.0, 2),
                    "net_margin_pct": round(ni_k / rev_k * 100.0, 2),
                }
            if code not in income:
                year_roc = int(parse_float(row.get("Year") or row.get("年度"), 0))
                quarter = int(parse_float(row.get("Season") or row.get("季別"), 0))
                income[code] = {
                    "year": year_roc + 1911 if year_roc else 0,
                    "quarter": quarter,
                    "industry": "",
                    "eps_cum": parse_float(row.get("基本每股盈餘（元）")),
                    "revenue_k": rev_k,
                    "op_income_k": op_k,
                    "non_op_k": parse_float(row.get("營業外收入及支出")),
                    "net_income_k": ni_k,
                }
    except Exception:
        pass

    if income:
        write_cache(cache_key, {"income": income, "margins": margins})
        return income, margins
    stale = read_stale_cache(cache_key)
    if isinstance(stale, dict) and stale.get("income"):
        return stale["income"], stale.get("margins") or {}
    return income, margins


def fetch_tpex_balance_sheets() -> dict[str, dict[str, Any]]:
    """Fetch TPEx general industry (ci) balance sheets (cached 24h)."""
    cache_key = "tpex_balance_ci_v1"
    cached = read_cache(cache_key, ttl_seconds=86400)
    if cached and isinstance(cached, dict):
        return cached

    out: dict[str, dict[str, Any]] = {}
    try:
        rows = fetch_json(TPEX_BALANCE07_CI_URL, timeout=18.0, retries=1)
        for row in rows or []:
            code = str(row.get("SecuritiesCompanyCode") or row.get("公司代號") or "").strip()
            if not code:
                continue
            assets = parse_float(row.get("資產總計"))
            liab = parse_float(row.get("負債總計"))
            curr_assets = parse_float(row.get("流動資產"))
            curr_liab = parse_float(row.get("流動負債"))
            equity = parse_float(row.get("歸屬於母公司業主之權益合計")) or parse_float(row.get("權益總計"))
            out[code] = {
                "is_financial": False,
                "assets_k": assets,
                "liab_k": liab,
                "equity_k": equity,
                "debt_ratio_pct": round(liab / assets * 100.0, 2) if assets > 0 else 0.0,
                "current_ratio_pct": round(curr_assets / curr_liab * 100.0, 2) if curr_liab > 0 else 0.0,
                "bvps": parse_float(row.get("每股參考淨值")),
            }
        if out:
            write_cache(cache_key, out)
            return out
    except Exception:
        pass
    stale = read_stale_cache(cache_key)
    return stale if isinstance(stale, dict) else out


def fetch_tpex_monthly_revenue() -> dict[str, dict[str, Any]]:
    """Fetch TPEx monthly revenue & YTD YoY% with stale-cache resilience."""
    cache_key = "tpex_monthly_revenue_v1"
    cached = read_cache(cache_key, ttl_seconds=3600 * 6)
    if cached and isinstance(cached, dict):
        return cached
    out: dict[str, dict[str, Any]] = {}
    try:
        rows = fetch_json(TPEX_REVENUE_URL, timeout=22.0, retries=0)
        for row in rows or []:
            code = str(row.get("公司代號") or row.get("SecuritiesCompanyCode") or "").strip()
            if not code:
                continue
            out[code] = {
                "ym": str(row.get("資料年月", "")).strip(),
                "industry": str(row.get("產業別", "")).strip(),
                "rev_month_k": parse_float(row.get("營業收入-當月營收")),
                "rev_mom_pct": parse_float(row.get("營業收入-上月比較增減(%)")),
                "rev_yoy_pct": parse_float(row.get("營業收入-去年同月增減(%)")),
                "rev_ytd_k": parse_float(row.get("累計營業收入-當月累計營收")),
                "rev_ytd_yoy_pct": parse_float(row.get("累計營業收入-前期比較增減(%)")),
            }
        if out:
            write_cache(cache_key, out)
            return out
    except Exception:
        pass
    stale = read_stale_cache(cache_key)
    return stale if isinstance(stale, dict) else {}


def fetch_tpex_3insti_for_date(date_yyyymmdd: str) -> dict[str, dict[str, int]]:
    """Fetch single-day TPEx 3-institutional net buy/sell (in lots) for `date_yyyymmdd`."""
    cache_key = f"tpex_3i_day_{date_yyyymmdd}"
    cached = read_cache(cache_key, ttl_seconds=86400 * 7)
    if cached and isinstance(cached, dict):
        return cached

    slash_date = f"{date_yyyymmdd[:4]}/{date_yyyymmdd[4:6]}/{date_yyyymmdd[6:8]}"
    url = f"{TPEX_INSTI_DAILY_URL}?type=Daily&sect=AL&date={slash_date}&response=json"
    by_code: dict[str, dict[str, int]] = {}
    try:
        data = fetch_json(url, timeout=14.0, retries=0)
        tables = (data.get("tables") or []) if isinstance(data, dict) else []
        rows = tables[0].get("data", []) if tables else []
        for row in rows:
            if len(row) < 24:
                continue
            code = str(row[0]).strip()
            if not code:
                continue
            # Columns: [10]=Foreign total net, [13]=Trust net, [22]=Dealer total net, [23]=3-Insti total net (shares)
            f_lots = int(round(parse_int(row[10]) / 1000.0))
            t_lots = int(round(parse_int(row[13]) / 1000.0))
            d_lots = int(round(parse_int(row[22]) / 1000.0))
            tot_lots = int(round(parse_int(row[23]) / 1000.0))
            by_code[code] = {"f": f_lots, "t": t_lots, "d": d_lots, "tot": tot_lots}
        if by_code:
            write_cache(cache_key, by_code)
    except Exception:
        pass
    return by_code


def fetch_tpex_margin_all() -> dict[str, dict[str, Any]]:
    """Fetch TPEx per-stock margin & short selling balances and daily changes."""
    by_code: dict[str, dict[str, Any]] = {}
    try:
        rows = fetch_json(TPEX_MARGIN_BAL_URL, timeout=16.0, retries=1)
        for row in rows or []:
            code = str(row.get("SecuritiesCompanyCode", "")).strip()
            if not code:
                continue
            m_prev = parse_int(row.get("MarginPurchaseBalancePreviousDay"))
            m_curr = parse_int(row.get("MarginPurchaseBalance"))
            m_usage = parse_float(row.get("MarginPurchaseUtilizationRate"), 0.0)
            s_prev = parse_int(row.get("ShortSaleBalancePreviousDay"))
            s_curr = parse_int(row.get("ShortSaleBalance"))
            m_diff = m_curr - m_prev
            s_diff = s_curr - s_prev
            sm_ratio = round(s_curr / m_curr * 100.0, 1) if m_curr > 0 else 0.0
            by_code[code] = {
                "margin_balance": m_curr,
                "margin_diff": m_diff,
                "margin_usage_pct": round(m_usage, 1),
                "short_balance": s_curr,
                "short_diff": s_diff,
                "short_margin_ratio_pct": sm_ratio,
            }
    except Exception:
        pass
    return by_code
