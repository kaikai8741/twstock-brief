"""TWSE official fundamental & valuation OpenAPI fetchers."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.fetchers.http_client import fetch_json, parse_float, roc_to_iso
from app.fetchers.twse import fetch_institutional_stocks, fetch_twse_all_stocks
from app.storage import read_cache, read_stale_cache, write_cache

TAIPEI_TZ = ZoneInfo("Asia/Taipei")

TWSE_BWIBBU_URL = "https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL"
TWSE_REVENUE_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap05_L"
TWSE_INCOME_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap14_L"
TWSE_MARGINS_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap17_L"
TWSE_BALANCE_CI_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap07_L_ci"
TWSE_BALANCE_FH_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap07_L_fh"

FUNDAMENTAL_CACHE_KEY = "twse_fundamentals_bundle"


def fetch_bwibbu() -> dict[str, dict[str, Any]]:
    """Fetch daily P/E, P/B, and Dividend Yield for all TWSE stocks."""
    rows = fetch_json(TWSE_BWIBBU_URL, timeout=15.0)
    out: dict[str, dict[str, Any]] = {}
    for row in rows or []:
        code = str(row.get("Code", "")).strip()
        if not code:
            continue
        out[code] = {
            "code": code,
            "name": str(row.get("Name", "")).strip(),
            "date": roc_to_iso(row.get("Date", "")),
            "pe": parse_float(row.get("PEratio"), 0.0),
            "pb": parse_float(row.get("PBratio"), 0.0),
            "dividend_yield": parse_float(row.get("DividendYield"), 0.0),
        }
    return out


def fetch_monthly_revenue() -> dict[str, dict[str, Any]]:
    """Fetch latest monthly revenue & YTD YoY% for all TWSE companies."""
    rows = fetch_json(TWSE_REVENUE_URL, timeout=15.0)
    out: dict[str, dict[str, Any]] = {}
    for row in rows or []:
        code = str(row.get("公司代號", "")).strip()
        if not code:
            continue
        ym = str(row.get("資料年月", "")).strip()
        out[code] = {
            "ym": ym,
            "industry": str(row.get("產業別", "")).strip(),
            "rev_month_k": parse_float(row.get("營業收入-當月營收")),
            "rev_mom_pct": parse_float(row.get("營業收入-上月比較增減(%)")),
            "rev_yoy_pct": parse_float(row.get("營業收入-去年同月增減(%)")),
            "rev_ytd_k": parse_float(row.get("累計營業收入-當月累計營收")),
            "rev_ytd_yoy_pct": parse_float(row.get("累計營業收入-前期比較增減(%)")),
        }
    return out


def fetch_income_statement() -> dict[str, dict[str, Any]]:
    """Fetch latest cumulative quarterly income statement (EPS, Operating Income, Net Income)."""
    rows = fetch_json(TWSE_INCOME_URL, timeout=15.0)
    out: dict[str, dict[str, Any]] = {}
    for row in rows or []:
        code = str(row.get("公司代號", "")).strip()
        if not code:
            continue
        year_roc = int(parse_float(row.get("年度"), 0))
        quarter = int(parse_float(row.get("季別"), 0))
        out[code] = {
            "year": year_roc + 1911 if year_roc else 0,
            "quarter": quarter,
            "industry": str(row.get("產業別", "")).strip(),
            "eps_cum": parse_float(row.get("基本每股盈餘(元)")),
            "revenue_k": parse_float(row.get("營業收入")),
            "op_income_k": parse_float(row.get("營業利益")),
            "non_op_k": parse_float(row.get("營業外收入及支出")),
            "net_income_k": parse_float(row.get("稅後淨利")),
        }
    return out


def fetch_profit_margins() -> dict[str, dict[str, Any]]:
    """Fetch gross margin, operating margin, pretax margin, net margin (%)."""
    rows = fetch_json(TWSE_MARGINS_URL, timeout=15.0)
    out: dict[str, dict[str, Any]] = {}
    for row in rows or []:
        code = str(row.get("公司代號", "")).strip()
        if not code:
            continue
        out[code] = {
            "gross_margin_pct": parse_float(row.get("毛利率(%)(營業毛利)/(營業收入)")),
            "op_margin_pct": parse_float(row.get("營業利益率(%)(營業利益)/(營業收入)")),
            "pretax_margin_pct": parse_float(row.get("稅前純益率(%)(稅前純益)/(營業收入)")),
            "net_margin_pct": parse_float(row.get("稅後純益率(%)(稅後純益)/(營業收入)")),
        }
    return out


def fetch_balance_sheets() -> dict[str, dict[str, Any]]:
    """Fetch general industry (ci) + financial holding (fh) balance sheets."""
    out: dict[str, dict[str, Any]] = {}

    ci_rows = fetch_json(TWSE_BALANCE_CI_URL, timeout=15.0)
    for row in ci_rows or []:
        code = str(row.get("公司代號", "")).strip()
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

    try:
        fh_rows = fetch_json(TWSE_BALANCE_FH_URL, timeout=12.0)
        for row in fh_rows or []:
            code = str(row.get("公司代號", "")).strip()
            if not code or code in out:
                continue
            assets = parse_float(row.get("資產總額"))
            liab = parse_float(row.get("負債總額"))
            equity = parse_float(row.get("歸屬於母公司業主之權益")) or parse_float(row.get("權益總額"))
            out[code] = {
                "is_financial": True,
                "assets_k": assets,
                "liab_k": liab,
                "equity_k": equity,
                "debt_ratio_pct": round(liab / assets * 100.0, 2) if assets > 0 else 0.0,
                "current_ratio_pct": None,
                "bvps": parse_float(row.get("每股參考淨值")),
            }
    except Exception:
        pass

    return out


def fetch_fundamentals_bundle(force_refresh: bool = False, cache_ttl: int = 1800) -> dict[str, Any]:
    """Fetch all TWSE valuation, price, institutional, and financial statement datasets concurrently."""
    if not force_refresh:
        cached = read_cache(FUNDAMENTAL_CACHE_KEY, ttl_seconds=cache_ttl)
        if cached:
            cached["from_cache"] = True
            return cached

    stale = read_stale_cache(FUNDAMENTAL_CACHE_KEY) or {}
    tasks = {
        "stocks": fetch_twse_all_stocks,
        "bwibbu": fetch_bwibbu,
        "revenue": fetch_monthly_revenue,
        "income": fetch_income_statement,
        "margins": fetch_profit_margins,
        "balance": fetch_balance_sheets,
        "institutional": fetch_institutional_stocks,
    }

    results: dict[str, Any] = {}
    errors: dict[str, str] = {}

    with ThreadPoolExecutor(max_workers=7) as pool:
        future_map = {pool.submit(fn): name for name, fn in tasks.items()}
        for fut in as_completed(future_map):
            name = future_map[fut]
            try:
                results[name] = fut.result()
            except Exception as exc:
                errors[name] = str(exc)
                results[name] = stale.get(name, {})

    now_dt = datetime.now(TAIPEI_TZ)
    bundle = {
        **results,
        "fetched_at": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "source_errors": errors,
        "from_cache": False,
    }
    write_cache(FUNDAMENTAL_CACHE_KEY, bundle)
    return bundle
