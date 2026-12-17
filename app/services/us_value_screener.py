"""US Stock Value Investing Screener & 4-Model Owner-Earnings Valuation Engine.

Models:
1. Conservative Normalized P/E (min of TTM & Forward EPS × dynamic quality-adjusted PE cap).
2. Free Cash Flow Yield / Owner-Earnings Valuation (FCF per share / target FCF yield).
3. Benjamin Graham / Asset Floor (when book value is meaningful; gracefully skipped for
   asset-light buyback giants with artificially tiny book value).
4. Wall Street Consensus & Dividend Yield Cross-Check (conservatively capped).
"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.fetchers.us_market import (
    US_UNIVERSE,
    fetch_yahoo_fundamentals_batch,
    fetch_yahoo_quotes_batch,
)
from app.storage import read_cache, read_stale_cache, write_cache

NY_TZ = ZoneInfo("America/New_York")
US_VALUE_CACHE_KEY = "us_value_fundamentals_bundle"


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def fetch_us_fundamentals_bundle(force_refresh: bool = False, cache_ttl: int = 1800) -> dict[str, Any]:
    if not force_refresh:
        cached = read_cache(US_VALUE_CACHE_KEY, ttl_seconds=cache_ttl)
        if cached:
            cached["from_cache"] = True
            return cached

    stale = read_stale_cache(US_VALUE_CACHE_KEY) or {}
    symbols = [x["symbol"] for x in US_UNIVERSE]
    try:
        quotes = fetch_yahoo_quotes_batch(symbols)
        fundamentals = fetch_yahoo_fundamentals_batch(symbols)
    except Exception:
        if stale:
            stale["from_cache"] = True
            return stale
        raise

    now_ny = datetime.now(NY_TZ)
    bundle = {
        "quotes": quotes,
        "fundamentals": fundamentals,
        "fetched_at": now_ny.strftime("%Y-%m-%d %H:%M ET"),
        "from_cache": False,
    }
    write_cache(US_VALUE_CACHE_KEY, bundle)
    return bundle


def evaluate_us_stock_value(
    symbol: str,
    quote: dict[str, Any],
    fund: dict[str, Any],
) -> dict[str, Any] | None:
    """Evaluate a US stock using anti-trap filters and 4-model intrinsic valuation."""
    price = float(quote.get("price") or 0.0)
    pe = float(quote.get("pe") or 0.0)
    fwd_pe = float(quote.get("forward_pe") or 0.0)
    pb = float(quote.get("pb") or 0.0)
    eps_ttm = float(quote.get("eps_ttm") or 0.0)
    eps_fwd = float(quote.get("eps_forward") or 0.0)
    bvps = float(quote.get("bvps") or 0.0)
    div_yield = float(quote.get("dividend_yield") or 0.0)
    div_rate = float(quote.get("dividend_rate") or 0.0)
    mcap_b = float(quote.get("market_cap_b") or 0.0)

    if price <= 0 or mcap_b < 5.0:
        return None
    if eps_ttm <= 0 and eps_fwd <= 0:
        return None

    sector = quote.get("sector") or fund.get("sector_en") or "US"
    is_financial = sector in ("金融", "Financial Services")
    is_utility_or_energy = sector in ("能源", "公用事業", "Energy", "Utilities")

    # Conservative EPS (use lower of TTM and Forward when both positive)
    if eps_ttm > 0 and eps_fwd > 0:
        conservative_eps = min(eps_ttm, eps_fwd)
    else:
        conservative_eps = max(eps_ttm, eps_fwd)
    if conservative_eps <= 0:
        return None

    effective_pe = price / conservative_eps
    if effective_pe <= 0 or effective_pe > 55.0:
        return None

    roe_pct = fund.get("roe_pct")
    if roe_pct is None and bvps > 0:
        roe_pct = round(conservative_eps / bvps * 100.0, 2)
    if roe_pct is None or roe_pct < 10.0:
        return None

    gross_margin = fund.get("gross_margin_pct")
    op_margin = fund.get("op_margin_pct")
    rev_growth = fund.get("revenue_growth_pct")
    debt_to_eq = fund.get("debt_to_equity")
    curr_ratio = fund.get("current_ratio")
    fcf_per_share = fund.get("fcf_per_share")
    fcf_b = fund.get("fcf_b")
    target_mean = fund.get("target_mean_price")

    # Anti-value-trap filters
    if rev_growth is not None and rev_growth < -8.0:
        return None
    if not is_financial and op_margin is not None and op_margin < 7.0:
        return None
    if not is_financial and fcf_per_share is not None and fcf_per_share <= 0:
        # Buffett Owner Earnings check: non-financial value picks should generate positive FCF
        return None

    # Model 1: Conservative Normalized P/E (US market normal range 12x - 22x, capped conservatively)
    fair_pe = 15.0
    if rev_growth is not None:
        if rev_growth >= 18.0:
            fair_pe += 4.5
        elif rev_growth >= 10.0:
            fair_pe += 2.8
        elif rev_growth >= 4.0:
            fair_pe += 1.0
        elif rev_growth < 0:
            fair_pe -= 2.0

    if roe_pct >= 25.0:
        fair_pe += 2.5
    elif roe_pct >= 16.0:
        fair_pe += 1.5
    if gross_margin is not None and gross_margin >= 45.0:
        fair_pe += 1.0

    if is_financial:
        fair_pe = _clamp(fair_pe, 10.5, 15.0)
    elif is_utility_or_energy:
        fair_pe = _clamp(fair_pe, 11.0, 16.0)
    else:
        fair_pe = _clamp(fair_pe, 12.0, 22.0)

    v_pe = conservative_eps * fair_pe

    # Model 2: Free Cash Flow Yield / Owner-Earnings Valuation
    # Target FCF yield: 4.5% for strong growers (>=12%), 5.5% for steady blue chips, 6.5% for slow growers
    v_fcf: float | None = None
    if not is_financial and fcf_per_share is not None and fcf_per_share > 0:
        target_fcf_yield = 0.048 if (rev_growth or 0) >= 12.0 else (0.055 if (rev_growth or 0) >= 4.0 else 0.065)
        raw_vfcf = fcf_per_share / target_fcf_yield
        v_fcf = min(raw_vfcf, v_pe * 1.30)

    # Model 3: Justified P/B or Graham Number (only meaningful when PB is not distorted by massive buybacks)
    v_asset: float | None = None
    if bvps > 0 and 0 < pb <= 6.5:
        if is_financial:
            # Justified P/B = (ROE - g) / (r - g), r=10%, g=2.5%, ROE capped at 20%
            roe_eff = _clamp(roe_pct / 100.0, 0.10, 0.20)
            fair_pb = _clamp((roe_eff - 0.025) / (0.10 - 0.025), 1.0, 2.3)
            v_asset = bvps * fair_pb
        else:
            v_asset = math.sqrt(22.5 * conservative_eps * bvps)

    # Model 4: Wall Street Consensus / Dividend Floor Cross-Check
    v_anchor: float | None = None
    if target_mean and target_mean > 0:
        # Cap analyst target conservatively at 1.25x of our P/E model so hype doesn't inflate valuation
        v_anchor = min(target_mean, v_pe * 1.20)
    elif div_rate > 0:
        v_anchor = min(div_rate / 0.035, v_pe * 1.15)

    # Weighted Blended Intrinsic Value
    weighted_sum = 0.0
    weight_total = 0.0
    components = [
        (v_pe, 0.45),
        (v_fcf, 0.30),
        (v_asset, 0.15 if not is_financial else 0.35),
        (v_anchor, 0.10),
    ]
    for val, w in components:
        if val is not None and val > 0:
            weighted_sum += val * w
            weight_total += w

    intrinsic_value = weighted_sum / weight_total if weight_total > 0 else v_pe
    mos_pct = (intrinsic_value - price) / intrinsic_value * 100.0 if intrinsic_value > 0 else 0.0
    upside_pct = (intrinsic_value - price) / price * 100.0 if price > 0 else 0.0

    # Composite 100-Point Score (Quality 55 pts + Valuation 45 pts)
    q_roe = _clamp((min(roe_pct, 35.0) - 10.0) / 20.0, 0.0, 1.0) * 18.0
    q_margin = (
        (
            _clamp((gross_margin or 30.0) / 60.0, 0.0, 1.0) * 7.0
            + _clamp((op_margin or 15.0) / 30.0, 0.0, 1.0) * 8.0
        )
        if not is_financial
        else 11.0
    )
    q_fcf = (
        _clamp((fcf_per_share / conservative_eps), 0.0, 1.2) / 1.2 * 12.0
        if (not is_financial and fcf_per_share is not None and conservative_eps > 0)
        else 8.5
    )
    q_growth = _clamp(((rev_growth or 0.0) + 5.0) / 25.0, 0.0, 1.0) * 10.0
    quality_score = round(q_roe + q_margin + q_fcf + q_growth, 1)

    v_mos = _clamp(mos_pct / 30.0, 0.0, 1.0) * 22.0
    v_pe_s = _clamp((25.0 - effective_pe) / 14.0, 0.0, 1.0) * 12.0
    fcf_yield_pct = (fcf_per_share / price * 100.0) if (fcf_per_share and price > 0) else 0.0
    v_fcf_y = _clamp(fcf_yield_pct / 7.0, 0.0, 1.0) * 6.0 if not is_financial else _clamp((2.0 - pb) / 1.0, 0.0, 1.0) * 6.0
    v_div_s = _clamp(div_yield / 4.5, 0.0, 1.0) * 5.0
    valuation_score = round(v_mos + v_pe_s + v_fcf_y + v_div_s, 1)
    total_score = round(quality_score + valuation_score, 1)

    highlights: list[str] = []
    if mos_pct >= 20:
        highlights.append(f"安全邊際 {mos_pct:.1f}%")
    elif mos_pct >= 10:
        highlights.append(f"折價 {mos_pct:.1f}%")
    if roe_pct >= 22:
        highlights.append(f"高ROE {roe_pct:.0f}%")
    if fcf_yield_pct >= 5.0:
        highlights.append(f"FCF殖利率 {fcf_yield_pct:.1f}%")
    if div_yield >= 3.0:
        highlights.append(f"股息 {div_yield:.1f}%")
    if rev_growth is not None and rev_growth >= 10.0:
        highlights.append(f"營收 +{rev_growth:.1f}%")

    return {
        "symbol": symbol,
        "name": quote.get("name") or symbol,
        "sector": sector,
        "is_financial": is_financial,
        "price": round(price, 2),
        "change_pct": round(float(quote.get("change_pct") or 0.0), 2),
        "market_cap_b": mcap_b,
        "pe": round(pe, 1),
        "forward_pe": round(fwd_pe, 1),
        "pb": round(pb, 2),
        "dividend_yield": round(div_yield, 2),
        "conservative_eps": round(conservative_eps, 2),
        "bvps": round(bvps, 2),
        "roe_pct": round(roe_pct, 1),
        "gross_margin_pct": gross_margin,
        "op_margin_pct": op_margin,
        "revenue_growth_pct": rev_growth,
        "fcf_per_share": fcf_per_share,
        "fcf_yield_pct": round(fcf_yield_pct, 2) if fcf_yield_pct > 0 else None,
        "fcf_b": fcf_b,
        "debt_to_equity": debt_to_eq,
        "current_ratio": curr_ratio,
        "target_mean_price": target_mean,
        "valuations": {
            "fair_pe_used": round(fair_pe, 1),
            "v_pe": round(v_pe, 2),
            "v_fcf": round(v_fcf, 2) if v_fcf else None,
            "v_asset": round(v_asset, 2) if v_asset else None,
            "v_anchor": round(v_anchor, 2) if v_anchor else None,
            "intrinsic_value": round(intrinsic_value, 2),
            "margin_of_safety_pct": round(mos_pct, 1),
            "upside_pct": round(upside_pct, 1),
        },
        "scores": {
            "quality": quality_score,
            "valuation": valuation_score,
            "total": total_score,
        },
        "highlights": highlights[:4],
    }


def run_us_value_screen(
    force_refresh: bool = False,
    min_mos_pct: float = 10.0,
) -> dict[str, Any]:
    """Run S&P 500 blue-chip US value investing screen."""
    bundle = fetch_us_fundamentals_bundle(force_refresh=force_refresh)
    quotes = bundle.get("quotes") or {}
    fundamentals = bundle.get("fundamentals") or {}

    evaluated: list[dict[str, Any]] = []
    for item in US_UNIVERSE:
        sym = item["symbol"]
        if sym not in quotes:
            continue
        res = evaluate_us_stock_value(sym, quotes[sym], fundamentals.get(sym, {}))
        if res:
            evaluated.append(res)

    undervalued = [x for x in evaluated if x["valuations"]["margin_of_safety_pct"] >= min_mos_pct]

    buffett_picks = sorted(
        [x for x in undervalued if x["scores"]["quality"] >= 32.0],
        key=lambda x: x["scores"]["total"],
        reverse=True,
    )[:12]

    defensive_picks = sorted(
        [
            x
            for x in undervalued
            if x["pe"] <= 18.0 and (x["dividend_yield"] >= 2.2 or (x.get("fcf_yield_pct") or 0) >= 5.0)
        ],
        key=lambda x: (x["valuations"]["margin_of_safety_pct"] + x["dividend_yield"] * 3.0),
        reverse=True,
    )[:10]

    garp_picks = sorted(
        [
            x
            for x in evaluated
            if (x.get("revenue_growth_pct") or 0) >= 8.0
            and x["roe_pct"] >= 16.0
            and x["valuations"]["margin_of_safety_pct"] >= 5.0
        ],
        key=lambda x: (x["scores"]["quality"] + x["valuations"]["margin_of_safety_pct"] * 0.7),
        reverse=True,
    )[:10]

    moat_watchlist = sorted(
        [
            x
            for x in evaluated
            if x["scores"]["quality"] >= 40.0
            and -5.0 <= x["valuations"]["margin_of_safety_pct"] < min_mos_pct
        ],
        key=lambda x: x["scores"]["quality"],
        reverse=True,
    )[:8]

    return {
        "meta": {
            "fetched_at": bundle.get("fetched_at", ""),
            "from_cache": bundle.get("from_cache", False),
            "universe_scanned": len(US_UNIVERSE),
            "passed_quality_filter": len(evaluated),
            "undervalued_count": len(undervalued),
            "min_mos_pct": min_mos_pct,
        },
        "buffett_picks": buffett_picks,
        "defensive_picks": defensive_picks,
        "garp_picks": garp_picks,
        "moat_watchlist": moat_watchlist,
    }


def format_us_value_markdown(result: dict[str, Any]) -> str:
    meta = result["meta"]
    lines = [
        f"# 美股價值投資選股與估值報告｜{meta['fetched_at']}",
        f"> 掃描 {meta['universe_scanned']} 檔標普藍籌與科技龍頭 → 通過品質排雷 {meta['passed_quality_filter']} 檔 → 具安全邊際（≥ {meta['min_mos_pct']}%）共 {meta['undervalued_count']} 檔",
        "",
    ]

    def _tbl(title: str, rows: list[dict[str, Any]]) -> None:
        lines.append(f"## {title}")
        if not rows:
            lines.append("_目前無符合條件標的_\n")
            return
        lines.append("| 代號 | 公司 | 產業 | 現價(USD) | 綜合內在價 | 安全邊際 | PE / FwdPE | 殖利率 | ROE | 營收成長 | FCF殖利率 | 總分(Q/V) |")
        lines.append("| --- | --- | --- | ---: | ---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: |")
        for x in rows:
            v = x["valuations"]
            s = x["scores"]
            rg = f"{x['revenue_growth_pct']:+.1f}%" if x.get("revenue_growth_pct") is not None else "--"
            fy = f"{x['fcf_yield_pct']:.1f}%" if x.get("fcf_yield_pct") else "--"
            lines.append(
                f"| {x['symbol']} | {x['name']} | {x['sector']} | {x['price']:,.2f} | "
                f"{v['intrinsic_value']:,.2f} | {v['margin_of_safety_pct']:.1f}% | "
                f"{x['pe']:.1f} / {x['forward_pe']:.1f} | {x['dividend_yield']:.1f}% | "
                f"{x['roe_pct']:.1f}% | {rg} | {fy} | {s['total']} ({s['quality']}/{s['valuation']}) |"
            )
        lines.append("")

    _tbl("一、巴菲特品質價值核心（高 ROE / 強自由現金流 × 折價）", result.get("buffett_picks", []))
    _tbl("二、葛拉漢低估值＋現金流／高息防禦", result.get("defensive_picks", []))
    _tbl("三、GARP 成長價值精選（營收成長 ≥ 8% × 合理低估）", result.get("garp_picks", []))
    _tbl("四、寬護城河等回檔觀察名單", result.get("moat_watchlist", []))
    return "\n".join(lines)
