"""TWSE official fundamental & valuation OpenAPI fetchers + historical PE band & analyst estimates."""
from __future__ import annotations

import statistics
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.fetchers.http_client import fetch_json, parse_float, roc_to_iso
from app.fetchers.tpex import (
    fetch_tpex_balance_sheets,
    fetch_tpex_income_and_margins,
    fetch_tpex_monthly_revenue,
    fetch_tpex_pe_hist_quarter,
    fetch_tpex_peratio,
    fetch_tpex_stocks,
)
from app.fetchers.twse import (
    _fetch_twse_rwd_with_date_fallback,
    fetch_institutional_stocks,
    fetch_twse_all_stocks,
)
from app.storage import read_cache, read_stale_cache, write_cache

TAIPEI_TZ = ZoneInfo("Asia/Taipei")

TWSE_BWIBBU_URL = "https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL"
TWSE_BWIBBU_HIST_URL = "https://www.twse.com.tw/rwd/zh/afterTrading/BWIBBU_d"
TWSE_BWIBBU_RWD_URL = "https://www.twse.com.tw/rwd/zh/afterTrading/BWIBBU_d?selectType=ALL&response=json"
TWSE_REVENUE_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap05_L"
TWSE_INCOME_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap14_L"
TWSE_MARGINS_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap17_L"
TWSE_BALANCE_CI_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap07_L_ci"
TWSE_BALANCE_FH_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap07_L_fh"

FUNDAMENTAL_CACHE_KEY = "tw_all_fundamentals_bundle_v3"
HIST_PE_CACHE_KEY = "tw_all_historical_pe_band_v3"
ANALYST_EST_CACHE_KEY = "tw_all_yahoo_analyst_estimates_v3"


def fetch_bwibbu() -> dict[str, dict[str, Any]]:
    """Fetch daily P/E, P/B, and Dividend Yield (preferring same-day RWD BWIBBU_d)."""
    out: dict[str, dict[str, Any]] = {}
    try:
        rwd = _fetch_twse_rwd_with_date_fallback(TWSE_BWIBBU_RWD_URL)
        if isinstance(rwd, dict) and rwd.get("stat") == "OK" and rwd.get("data"):
            date_iso = roc_to_iso(rwd.get("date", ""))
            for row in rwd["data"]:
                if len(row) < 7:
                    continue
                code = str(row[0]).strip()
                if not code:
                    continue
                out[code] = {
                    "code": code,
                    "name": str(row[1]).strip(),
                    "date": date_iso,
                    "pe": parse_float(row[5], 0.0),
                    "pb": parse_float(row[6], 0.0),
                    "dividend_yield": parse_float(row[3], 0.0),
                }
            if out:
                return out
    except Exception:
        pass

    rows = fetch_json(TWSE_BWIBBU_URL, timeout=15.0)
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


def _fetch_bwibbu_hist_quarter(anchor_dt: datetime) -> tuple[str, dict[str, tuple[float, float, float]]]:
    """Fetch a single historical TWSE BWIBBU_d trading day near `anchor_dt` (cached 30 days)."""
    for back in range(7):
        d = anchor_dt - timedelta(days=back)
        if d.weekday() >= 5:
            continue
        ds = d.strftime("%Y%m%d")
        day_cache_key = f"bwibbu_hist2_{ds}"
        cached = read_cache(day_cache_key, ttl_seconds=86400 * 30)
        if cached and isinstance(cached, dict):
            return ds, {
                k: (float(v[0]), float(v[1]), float(v[2]))
                for k, v in cached.items()
                if isinstance(v, list) and len(v) == 3
            }

        url = f"{TWSE_BWIBBU_HIST_URL}?date={ds}&selectType=ALL&response=json"
        try:
            res = fetch_json(url, timeout=10.0)
            if isinstance(res, dict) and res.get("stat") == "OK" and res.get("data"):
                parsed: dict[str, list[float]] = {}
                for row in res["data"]:
                    if len(row) < 7:
                        continue
                    code = str(row[0]).strip()
                    if not (len(code) == 4 and code.isdigit() and not code.startswith("00")):
                        continue
                    price = parse_float(row[2], 0.0)
                    pe = parse_float(row[5], 0.0)
                    pb = parse_float(row[6], 0.0)
                    if pe > 0 or pb > 0 or price > 0:
                        parsed[code] = [pe, pb, price]
                if parsed:
                    write_cache(day_cache_key, parsed)
                    return ds, {k: (v[0], v[1], v[2]) for k, v in parsed.items()}
        except Exception:
            continue
    return "", {}


def fetch_historical_pe_band(years: int = 3, force_refresh: bool = False) -> dict[str, dict[str, Any]]:
    """Compute per-stock 3-year historical normal P/E, P/B bands, and 6-month price anchor."""
    cache_key = f"{HIST_PE_CACHE_KEY}_{years}y"
    if not force_refresh:
        cached = read_cache(cache_key, ttl_seconds=86400 * 7)
        if cached and isinstance(cached, dict):
            return cached

    stale = read_stale_cache(cache_key) or {}
    now = datetime.now(TAIPEI_TZ).replace(tzinfo=None)
    anchor_dates: list[datetime] = []
    for yr in range(now.year - years, now.year + 1):
        for mo in (3, 6, 9, 12):
            dt = datetime(yr, mo, 15)
            if dt < now - timedelta(days=5):
                anchor_dates.append(dt)
    anchor_dates = anchor_dates[-(years * 4) :]

    pe_series: dict[str, list[float]] = {}
    pb_series: dict[str, list[float]] = {}
    snapshots_by_date: dict[str, dict[str, tuple[float, float, float]]] = {}

    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            futs = [pool.submit(_fetch_bwibbu_hist_quarter, dt) for dt in anchor_dates]
            for fut in as_completed(futs):
                ds, day_map = fut.result()
                if ds and day_map:
                    snapshots_by_date[ds] = day_map
                for code, (pe, pb, _p) in day_map.items():
                    if 0 < pe <= 120.0:
                        pe_series.setdefault(code, []).append(pe)
                    if 0 < pb <= 30.0:
                        pb_series.setdefault(code, []).append(pb)
        # Polite 2-worker fetch for TPEx historical quarterly P/E & P/B (each quarter cached 30 days)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futs_o = [pool.submit(fetch_tpex_pe_hist_quarter, dt) for dt in anchor_dates]
            for fut in as_completed(futs_o):
                _ds_o, day_map_o = fut.result()
                for code, (pe, pb, _p) in day_map_o.items():
                    if 0 < pe <= 120.0:
                        pe_series.setdefault(code, []).append(pe)
                    if 0 < pb <= 30.0:
                        pb_series.setdefault(code, []).append(pb)
    except Exception:
        if stale:
            return stale
        return {}

    # Pick snapshot closest to ~6 months ago (150~220 days ago) for fallback 6M momentum
    price_6m_map: dict[str, float] = {}
    sorted_snap_dates = sorted(snapshots_by_date.keys())
    target_6m = now - timedelta(days=180)
    best_ds = ""
    best_diff = 9999
    for ds in sorted_snap_dates:
        try:
            diff_days = abs((datetime.strptime(ds, "%Y%m%d") - target_6m).days)
            if diff_days < best_diff:
                best_diff = diff_days
                best_ds = ds
        except ValueError:
            continue
    if best_ds and best_diff <= 75:
        for code, (_pe, _pb, p6m) in snapshots_by_date[best_ds].items():
            if p6m > 0:
                price_6m_map[code] = p6m

    band: dict[str, dict[str, Any]] = {}
    for code in set(pe_series) | set(pb_series):
        pes = sorted(pe_series.get(code, []))
        pbs = sorted(pb_series.get(code, []))
        if len(pes) < 4:
            continue
        n = len(pes)
        band[code] = {
            "hist_pe_median": round(statistics.median(pes), 2),
            "hist_pe_p25": round(pes[max(0, n // 4)], 2),
            "hist_pe_p75": round(pes[min(n - 1, (3 * n) // 4)], 2),
            "hist_pb_median": round(statistics.median(pbs), 2) if len(pbs) >= 4 else None,
            "price_6m_ago": round(price_6m_map[code], 2) if code in price_6m_map else None,
            "samples": n,
        }

    if band:
        write_cache(cache_key, band)
        return band
    return stale if isinstance(stale, dict) else {}


def fetch_tw_analyst_estimates(
    codes: list[str],
    force_refresh: bool = False,
    cache_ttl: int = 21600,
    market_map: dict[str, str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Fetch institutional CY/NY EPS estimates, market cap, and MA50/MA200/52W trend via Yahoo v7 batch (TWSE .TW + TPEx .TWO)."""
    if not force_refresh:
        cached = read_cache(ANALYST_EST_CACHE_KEY, ttl_seconds=cache_ttl)
        if cached and isinstance(cached, dict):
            return cached

    stale = read_stale_cache(ANALYST_EST_CACHE_KEY) or {}
    unique_codes = list(dict.fromkeys(c.strip() for c in codes if c.strip()))
    if not unique_codes:
        return stale if isinstance(stale, dict) else {}

    from app.fetchers.us_market import _yf_session

    mkt = market_map or {}
    out: dict[str, dict[str, Any]] = {}
    batch_size = 45
    chunks = [unique_codes[i : i + batch_size] for i in range(0, len(unique_codes), batch_size)]

    def _opt_pct_frac(row: dict[str, Any], key: str) -> float | None:
        v = row.get(key)
        return round(float(v) * 100.0, 1) if isinstance(v, (int, float)) else None

    def _opt_pct_raw(row: dict[str, Any], key: str) -> float | None:
        v = row.get(key)
        return round(float(v), 1) if isinstance(v, (int, float)) else None

    def _fetch_chunk(chunk: list[str]) -> dict[str, dict[str, Any]]:
        yf_syms = [f"{c}.TWO" if mkt.get(c) == "TPEX" else f"{c}.TW" for c in chunk]
        sym_str = urllib.parse.quote(",".join(yf_syms), safe=",.")
        url_tpl = f"https://query1.finance.yahoo.com/v7/finance/quote?symbols={sym_str}&crumb={{crumb}}"
        data = _yf_session.get_json(url_tpl, timeout=12.0)
        chunk_out: dict[str, dict[str, Any]] = {}
        for row in data.get("quoteResponse", {}).get("result", []) or []:
            sym = str(row.get("symbol", "")).upper()
            if sym.endswith(".TWO"):
                code = sym[:-4]
            elif sym.endswith(".TW"):
                code = sym[:-3]
            else:
                continue
            mcap = float(row.get("marketCap") or 0.0)
            chunk_out[code] = {
                "eps_cy": round(float(row.get("epsCurrentYear") or 0.0), 2),
                "eps_ny": round(float(row.get("epsForward") or 0.0), 2),
                "pe_cy": round(float(row.get("priceEpsCurrentYear") or 0.0), 2),
                "pe_ny": round(float(row.get("forwardPE") or 0.0), 2),
                "market_cap_yi": round(mcap / 1e8, 1) if mcap > 0 else 0.0,
                "analyst_rating": str(row.get("averageAnalystRating") or ""),
                "ma50_diff_pct": _opt_pct_frac(row, "fiftyDayAverageChangePercent"),
                "ma200_diff_pct": _opt_pct_frac(row, "twoHundredDayAverageChangePercent"),
                "ret_52w_pct": _opt_pct_raw(row, "fiftyTwoWeekChangePercent"),
                "from_52w_high_pct": _opt_pct_frac(row, "fiftyTwoWeekHighChangePercent"),
            }
        return chunk_out

    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for fut in as_completed([pool.submit(_fetch_chunk, ch) for ch in chunks]):
                try:
                    out.update(fut.result())
                except Exception:
                    continue
    except Exception:
        pass

    if out:
        write_cache(ANALYST_EST_CACHE_KEY, out)
        return out
    return stale if isinstance(stale, dict) else {}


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


def _select_mainstream_estimate_codes(
    stocks: dict[str, dict[str, Any]],
    bwibbu: dict[str, dict[str, Any]],
    income: dict[str, dict[str, Any]],
    balance: dict[str, dict[str, Any]],
    limit: int = 360,
) -> list[str]:
    """Select top liquid & large/mid-cap TWSE + TPEx stocks for Yahoo Finance analyst EPS enrichment."""
    scored: list[tuple[float, str]] = []
    for code, quote in stocks.items():
        if not (len(code) == 4 and code.isdigit() and not code.startswith("00")):
            continue
        if code not in bwibbu or code not in income:
            continue
        pb = float(bwibbu[code].get("pb") or 0.0)
        eq_k = float((balance.get(code) or {}).get("equity_k") or 0.0)
        mcap_est_yi = (eq_k * pb / 1e5) if (eq_k > 0 and pb > 0) else 0.0
        tv_yi = float(quote.get("trade_value_yi") or 0.0)
        if tv_yi >= 1.0 or mcap_est_yi >= 150.0:
            scored.append((max(mcap_est_yi, tv_yi * 100.0), code))
    scored.sort(reverse=True)
    return [code for _, code in scored[:limit]]


def _fetch_tpex_fundamentals_seq() -> dict[str, Any]:
    """Fetch TPEx OTC fundamentals sequentially to respect TPEx connection rate limits."""
    tpex_stocks: dict[str, Any] = {}
    tpex_pe: dict[str, Any] = {}
    tpex_inc: dict[str, Any] = {}
    tpex_mrg: dict[str, Any] = {}
    tpex_bal: dict[str, Any] = {}
    tpex_rev: dict[str, Any] = {}
    try:
        tpex_stocks = fetch_tpex_stocks()
    except Exception:
        pass
    try:
        tpex_pe = fetch_tpex_peratio()
    except Exception:
        pass
    try:
        tpex_inc, tpex_mrg = fetch_tpex_income_and_margins()
    except Exception:
        pass
    try:
        tpex_bal = fetch_tpex_balance_sheets()
    except Exception:
        pass
    try:
        tpex_rev = fetch_tpex_monthly_revenue()
    except Exception:
        pass
    return {
        "stocks": tpex_stocks,
        "bwibbu": tpex_pe,
        "income": tpex_inc,
        "margins": tpex_mrg,
        "balance": tpex_bal,
        "revenue": tpex_rev,
    }


def fetch_fundamentals_bundle(force_refresh: bool = False, cache_ttl: int = 1800) -> dict[str, Any]:
    """Fetch unified TWSE + TPEx valuation, historical PE band, analyst EPS, institutional, and financial datasets."""
    if not force_refresh:
        cached = read_cache(FUNDAMENTAL_CACHE_KEY, ttl_seconds=cache_ttl)
        if cached and "hist_pe_band" in cached and "analyst_estimates" in cached:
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
        "hist_pe_band": lambda: fetch_historical_pe_band(years=3, force_refresh=False),
        "tpex_bundle": _fetch_tpex_fundamentals_seq,
    }

    results: dict[str, Any] = {}
    errors: dict[str, str] = {}

    with ThreadPoolExecutor(max_workers=9) as pool:
        future_map = {pool.submit(fn): name for name, fn in tasks.items()}
        for fut in as_completed(future_map):
            name = future_map[fut]
            try:
                results[name] = fut.result()
            except Exception as exc:
                errors[name] = str(exc)
                results[name] = stale.get(name, {})

    # Merge TPEx OTC datasets into unified dicts (TWSE takes precedence on any code overlap)
    tpex_bundle = results.pop("tpex_bundle", {}) or {}
    for ds_key in ("stocks", "bwibbu", "revenue", "income", "margins", "balance"):
        merged: dict[str, Any] = {}
        merged.update(tpex_bundle.get(ds_key) or {})
        merged.update(results.get(ds_key) or {})
        results[ds_key] = merged

    # Enrich mainstream / active TWSE + TPEx stocks with institutional CY & NY EPS estimates
    try:
        stocks_all = results.get("stocks") or {}
        target_codes = _select_mainstream_estimate_codes(
            stocks_all,
            results.get("bwibbu") or {},
            results.get("income") or {},
            results.get("balance") or {},
        )
        market_map = {c: str(q.get("market") or "TWSE") for c, q in stocks_all.items()}
        results["analyst_estimates"] = fetch_tw_analyst_estimates(
            target_codes,
            force_refresh=force_refresh,
            market_map=market_map,
        )
    except Exception as exc:
        errors["analyst_estimates"] = str(exc)
        results["analyst_estimates"] = stale.get("analyst_estimates", {})

    now_dt = datetime.now(TAIPEI_TZ)
    bundle = {
        **results,
        "fetched_at": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "source_errors": errors,
        "from_cache": False,
    }
    write_cache(FUNDAMENTAL_CACHE_KEY, bundle)
    return bundle
