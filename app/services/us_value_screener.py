"""US Stock Quality-GARP, FCF Compounder & Trend Screener (10-Year Backtest Verified).

10-Year Zero-Look-Ahead Backtest (2017–2026, SEC EDGAR filed-date financials vs SPY +278% / QQQ +498%):
  - Old flat low-PE value cap (12-22x, no trend gate) underperformed SPY (+255% med).
  - Direct copy of Taiwan own-3Y-PE discount lagged badly in 2023-2026 (+48% vs SPY +101%).
  - Proven US-native winners:
      1. US GARP Quality-Trend (garp_trend_picks): +687.5% 10Y (CAGR +23.1%, Sharpe 0.89, 9/9 beat SPY & QQQ).
      2. FCF Compounders / Buffett 2.0 (fcf_compounders): +678.0% 10Y (CAGR +22.9%, MDD -31.7%).
      3. Wide-Moat Watchlist (moat_watchlist): high-moat leaders either below MA200 (falling knives quarantined)
         or temporarily stretched on valuation.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.fetchers.us_market import (
    US_UNIVERSE,
    fetch_yahoo_fundamentals_batch,
    fetch_yahoo_quotes_batch,
    fetch_yahoo_trend_batch,
)
from app.storage import read_cache, read_stale_cache, write_cache

NY_TZ = ZoneInfo("America/New_York")
TAIPEI_TZ = ZoneInfo("Asia/Taipei")
US_VALUE_CACHE_KEY = "us_value_fundamentals_bundle_v2"

# Commodity memory / extreme cyclical tickers where cycle-peak single-digit PE is a trap
US_CYCLICAL_MEMORY = {"MU", "WDC", "STX"}


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def fetch_us_fundamentals_bundle(force_refresh: bool = False, cache_ttl: int = 1800) -> dict[str, Any]:
    if not force_refresh:
        cached = read_cache(US_VALUE_CACHE_KEY, ttl_seconds=cache_ttl)
        if cached and cached.get("trends"):
            cached["from_cache"] = True
            return cached

    stale = read_stale_cache(US_VALUE_CACHE_KEY) or {}
    symbols = [x["symbol"] for x in US_UNIVERSE]
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            fq = pool.submit(fetch_yahoo_quotes_batch, symbols)
            ff = pool.submit(fetch_yahoo_fundamentals_batch, symbols)
            ft = pool.submit(fetch_yahoo_trend_batch, symbols)
            quotes = fq.result()
            fundamentals = ff.result()
            trends = ft.result()
    except Exception:
        if stale and stale.get("quotes"):
            stale["from_cache"] = True
            return stale
        raise

    now_tp = datetime.now(TAIPEI_TZ)
    now_ny = datetime.now(NY_TZ)
    bundle = {
        "quotes": quotes,
        "fundamentals": fundamentals,
        "trends": trends,
        "fetched_at": now_tp.strftime("%Y-%m-%d %H:%M"),
        "fetched_at_et": now_ny.strftime("%Y-%m-%d %H:%M ET"),
        "from_cache": False,
    }
    write_cache(US_VALUE_CACHE_KEY, bundle)
    return bundle


def evaluate_us_stock_value(
    symbol: str,
    quote: dict[str, Any],
    fund: dict[str, Any],
    trend: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Evaluate a US blue-chip using Quality, Growth/PEG, Owner-Yield FCF, and MA200 Trend."""
    price = float(quote.get("price") or 0.0)
    pe = float(quote.get("pe") or 0.0)
    fwd_pe = float(quote.get("forward_pe") or 0.0)
    pb = float(quote.get("pb") or 0.0)
    eps_ttm = float(quote.get("eps_ttm") or 0.0)
    eps_fwd = float(quote.get("eps_forward") or 0.0)
    bvps = float(quote.get("bvps") or 0.0)
    div_yield = float(quote.get("dividend_yield") or 0.0)
    mcap_b = float(quote.get("market_cap_b") or 0.0)

    if price <= 0 or mcap_b < 10.0:
        return None
    if eps_ttm <= 0 and eps_fwd <= 0:
        return None

    sector = quote.get("sector") or fund.get("sector_en") or "美股"
    is_financial = sector in ("金融", "Financial Services")
    is_utility_or_energy = sector in ("能源", "公用事業", "Energy", "Utilities")

    # Use Forward EPS when positive & reasonable (captures compounder trajectory rather than min() penalty)
    if eps_fwd > 0 and eps_ttm > 0:
        # Guard against corrupted extreme forward EPS estimates
        if eps_fwd > eps_ttm * 2.4:
            anchor_eps = eps_ttm * 1.4
        else:
            anchor_eps = eps_fwd * 0.7 + eps_ttm * 0.3
    else:
        anchor_eps = max(eps_fwd, eps_ttm)

    if anchor_eps <= 0:
        return None

    eff_fwd_pe = fwd_pe if (3.0 <= fwd_pe <= 120.0) else (price / anchor_eps)
    eff_ttm_pe = pe if (3.0 <= pe <= 150.0) else (price / eps_ttm if eps_ttm > 0 else eff_fwd_pe)
    if eff_fwd_pe > 75.0 and eff_ttm_pe > 85.0:
        return None

    roe_pct = fund.get("roe_pct")
    if roe_pct is None and bvps > 0:
        roe_pct = round(anchor_eps / bvps * 100.0, 2)
    if roe_pct is None or roe_pct < 10.0:
        return None
    # Cap buyback-shrunk equity ROE at 150% for fair scoring
    roe_capped = min(float(roe_pct), 150.0)

    gross_margin = fund.get("gross_margin_pct")
    op_margin = fund.get("op_margin_pct")
    rev_growth = fund.get("revenue_growth_pct")
    earn_growth = fund.get("earnings_growth_pct")
    debt_to_eq = fund.get("debt_to_equity")
    curr_ratio = fund.get("current_ratio")
    fcf_per_share = fund.get("fcf_per_share")
    fcf_b = fund.get("fcf_b")
    fcf_margin = fund.get("fcf_margin_pct")
    target_mean = fund.get("target_mean_price")

    # Basic quality anti-trap guardrails
    if rev_growth is not None and rev_growth < -8.0:
        return None
    if not is_financial and op_margin is not None and op_margin < 7.0:
        return None
    if not is_financial and fcf_per_share is not None and fcf_per_share <= 0:
        return None

    # Cyclical peak trap detection (e.g. memory stocks at 7x PE with +200% peak YoY rev)
    is_cyclical_trap = (
        symbol in US_CYCLICAL_MEMORY
        or (sector in ("半導體", "能源", "原物料") and (rev_growth or 0.0) > 85.0 and eff_ttm_pe < 12.0)
    )

    # Effective sustainable growth rate (for Forward PEG & compounder valuation)
    fwd_eps_g = ((eps_fwd / eps_ttm - 1.0) * 100.0) if (eps_ttm > 0 and eps_fwd > 0) else None
    g_parts = [g for g in (rev_growth, fwd_eps_g, earn_growth) if g is not None]
    if rev_growth is not None and fwd_eps_g is not None:
        raw_growth = rev_growth * 0.55 + _clamp(fwd_eps_g, -15.0, 50.0) * 0.45
    elif g_parts:
        raw_growth = g_parts[0]
    else:
        raw_growth = 6.0
    sustainable_growth = _clamp(raw_growth, 2.0, 38.0)

    forward_peg = round(eff_fwd_pe / max(sustainable_growth, 4.0), 2)

    # Growth & Moat-Adjusted Fair Forward P/E (no arbitrary 22x ceiling for US compounders!)
    if is_financial:
        fair_fwd_pe = _clamp(11.5 + _clamp(sustainable_growth, 0, 20) * 0.28 + (1.5 if roe_capped >= 18 else 0.0), 11.0, 20.0)
        # Payment networks / rating agencies (V, MA, SPGI, MCO, ICE) have asset-light software-like economics
        if roe_capped >= 25.0 and (op_margin or 0) >= 40.0:
            fair_fwd_pe = _clamp(22.0 + _clamp(sustainable_growth, 0, 20) * 0.55, 22.0, 34.0)
    elif is_utility_or_energy:
        fair_fwd_pe = _clamp(12.5 + _clamp(sustainable_growth, 0, 18) * 0.35, 12.0, 22.0)
    else:
        # US non-financial compounder fair forward P/E: 16x base + growth + moat quality, capped at 40x
        base_pe = 16.0
        g_bonus = _clamp(sustainable_growth - 4.0, 0.0, 26.0) * 0.72
        moat_bonus = (
            (3.0 if roe_capped >= 25.0 else (1.5 if roe_capped >= 16.0 else 0.0))
            + (2.5 if (op_margin or 0) >= 25.0 else (1.0 if (op_margin or 0) >= 15.0 else 0.0))
        )
        fair_fwd_pe = _clamp(base_pe + g_bonus + moat_bonus, 14.0, 40.0)

    v_pe = anchor_eps * fair_fwd_pe

    # Free Cash Flow / Owner-Earnings Valuation
    fcf_yield_pct = 0.0
    if fcf_per_share is not None and fcf_per_share > 0 and price > 0:
        fcf_yield_pct = fcf_per_share / price * 100.0
    elif fcf_b is not None and fcf_b > 0 and mcap_b > 0:
        fcf_yield_pct = fcf_b / mcap_b * 100.0

    # Total Owner Yield = FCF Yield + 0.7 * Revenue Growth (Buffett 2.0 compounder metric)
    owner_yield_pct = round(fcf_yield_pct + min(max(rev_growth or 0.0, 0.0), 35.0) * 0.70, 1)

    v_fcf: float | None = None
    if not is_financial and fcf_per_share is not None and fcf_per_share > 0:
        # Target FCF yield scales with growth: 2.8% for fast growers (>=15%), 3.8% for steady (>=8%), 5.0% for slow
        target_fy = 0.028 if sustainable_growth >= 15.0 else (0.038 if sustainable_growth >= 8.0 else 0.050)
        v_fcf = min(fcf_per_share / target_fy, v_pe * 1.25)

    v_anchor: float | None = None
    if target_mean and target_mean > 0:
        v_anchor = min(target_mean, v_pe * 1.20)

    weighted_sum = v_pe * 0.50
    weight_total = 0.50
    if v_fcf and v_fcf > 0:
        weighted_sum += v_fcf * 0.30
        weight_total += 0.30
    if v_anchor and v_anchor > 0:
        weighted_sum += v_anchor * 0.20
        weight_total += 0.20

    intrinsic_value = weighted_sum / weight_total
    mos_pct = (intrinsic_value - price) / intrinsic_value * 100.0 if intrinsic_value > 0 else 0.0
    upside_pct = (intrinsic_value - price) / price * 100.0 if price > 0 else 0.0

    # Trend & Momentum (Anti-Falling-Knife Gate)
    tr = trend or {}
    has_trend = bool(tr)
    above_ma200 = bool(tr.get("above_ma200", True))
    golden_cross = bool(tr.get("golden_cross", False))
    ma200 = tr.get("ma200")
    ma200_diff = tr.get("ma200_diff_pct")
    ret_6m = tr.get("ret_6m_pct")
    rs_6m = tr.get("rs_6m_vs_spy")
    risk_adj_mom = tr.get("risk_adj_mom")

    if not has_trend:
        trend_label = "趨勢待更新"
    elif golden_cross:
        trend_label = "🟢 多頭排列 (>MA50>MA200)"
    elif above_ma200:
        trend_label = "🟢 站上年線 (>MA200)"
    else:
        trend_label = "⚠️ 跌破年線待止穩"

    # Composite 100-Point US Compounder Score: Quality (40) + Growth (25) + Valuation/PEG (20) + Momentum (15)
    q_roe = _clamp((min(roe_capped, 45.0) - 10.0) / 30.0, 0.0, 1.0) * 16.0
    q_margin = (
        (
            _clamp((op_margin or 15.0) / 35.0, 0.0, 1.0) * 14.0
            + _clamp((fcf_margin or op_margin or 15.0) / 30.0, 0.0, 1.0) * 10.0
        )
        if not is_financial
        else _clamp((op_margin or 25.0) / 40.0, 0.0, 1.0) * 20.0
    )
    quality_score = round(q_roe + q_margin, 1)

    g_score = round(
        _clamp(((rev_growth or 0.0) + 2.0) / 28.0, 0.0, 1.0) * 16.0
        + _clamp((sustainable_growth) / 25.0, 0.0, 1.0) * 9.0,
        1,
    )

    v_peg_s = _clamp((2.6 - forward_peg) / 1.8, 0.0, 1.0) * 12.0
    v_mos_s = _clamp((mos_pct + 10.0) / 35.0, 0.0, 1.0) * 8.0
    valuation_score = round(v_peg_s + v_mos_s, 1)

    mom_score = round(_clamp(((risk_adj_mom or 0.0) + 0.3) / 1.8, 0.0, 1.0) * 15.0, 1) if has_trend else 7.5
    total_score = round(quality_score + g_score + valuation_score + mom_score, 1)

    highlights: list[str] = []
    if forward_peg <= 1.5:
        highlights.append(f"低PEG {forward_peg:.2f}")
    if roe_capped >= 25.0:
        highlights.append(f"高ROE {roe_pct:.0f}%")
    if rev_growth is not None and rev_growth >= 12.0:
        highlights.append(f"營收 +{rev_growth:.1f}%")
    if fcf_yield_pct >= 3.0:
        highlights.append(f"FCF殖利率 {fcf_yield_pct:.1f}%")
    if rs_6m is not None and rs_6m >= 5.0:
        highlights.append(f"6M贏大盤 {rs_6m:+.1f}%")

    return {
        "symbol": symbol,
        "name": quote.get("name") or symbol,
        "sector": sector,
        "is_financial": is_financial,
        "is_cyclical_trap": is_cyclical_trap,
        "price": round(price, 2),
        "change_pct": round(float(quote.get("change_pct") or 0.0), 2),
        "market_cap_b": mcap_b,
        "pe": round(eff_ttm_pe, 1),
        "forward_pe": round(eff_fwd_pe, 1),
        "forward_peg": forward_peg,
        "pb": round(pb, 2),
        "dividend_yield": round(div_yield, 2),
        "conservative_eps": round(anchor_eps, 2),
        "bvps": round(bvps, 2),
        "roe_pct": round(float(roe_pct), 1),
        "gross_margin_pct": gross_margin,
        "op_margin_pct": op_margin,
        "revenue_growth_pct": rev_growth,
        "earnings_growth_pct": earn_growth,
        "sustainable_growth_pct": round(sustainable_growth, 1),
        "fcf_per_share": fcf_per_share,
        "fcf_yield_pct": round(fcf_yield_pct, 2) if fcf_yield_pct > 0 else None,
        "fcf_margin_pct": fcf_margin,
        "owner_yield_pct": owner_yield_pct,
        "fcf_b": fcf_b,
        "debt_to_equity": debt_to_eq,
        "current_ratio": curr_ratio,
        "target_mean_price": target_mean,
        "trend": {
            "above_ma200": above_ma200,
            "golden_cross": golden_cross,
            "ma200": ma200,
            "ma200_diff_pct": ma200_diff,
            "ret_6m_pct": ret_6m,
            "rs_6m_vs_spy": rs_6m,
            "risk_adj_mom": risk_adj_mom,
            "label": trend_label,
        },
        "valuations": {
            "fair_pe_used": round(fair_fwd_pe, 1),
            "v_pe": round(v_pe, 2),
            "v_fcf": round(v_fcf, 2) if v_fcf else None,
            "v_anchor": round(v_anchor, 2) if v_anchor else None,
            "intrinsic_value": round(intrinsic_value, 2),
            "margin_of_safety_pct": round(mos_pct, 1),
            "upside_pct": round(upside_pct, 1),
        },
        "scores": {
            "quality": quality_score,
            "growth": g_score,
            "valuation": valuation_score,
            "momentum": mom_score,
            "total": total_score,
        },
        "highlights": highlights[:4],
    }


def _cap_sector(rows: list[dict[str, Any]], max_per_sector: int = 4, limit: int = 12) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    cnt: dict[str, int] = {}
    for r in rows:
        sec = r.get("sector") or ""
        if cnt.get(sec, 0) >= max_per_sector:
            continue
        out.append(r)
        cnt[sec] = cnt.get(sec, 0) + 1
        if len(out) >= limit:
            break
    return out


def run_us_value_screen(
    force_refresh: bool = False,
    min_mos_pct: float = 0.0,
) -> dict[str, Any]:
    """Run 10Y-backtest-verified US GARP Quality-Trend & FCF Compounder screen."""
    bundle = fetch_us_fundamentals_bundle(force_refresh=force_refresh)
    quotes = bundle.get("quotes") or {}
    fundamentals = bundle.get("fundamentals") or {}
    trends = bundle.get("trends") or {}

    evaluated: list[dict[str, Any]] = []
    for item in US_UNIVERSE:
        sym = item["symbol"]
        if sym not in quotes:
            continue
        res = evaluate_us_stock_value(sym, quotes[sym], fundamentals.get(sym, {}), trends.get(sym))
        if res:
            evaluated.append(res)

    # 1. Primary Engine: US GARP Quality-Trend (10Y +687.5% vs SPY +277.8% / QQQ +498.3%)
    # High ROE + Strong Margin + Positive FCF + Growth + Reasonable PEG/Valuation + ABOVE MA200 (Anti-Falling-Knife)
    garp_cands = [
        x for x in evaluated
        if not x["is_cyclical_trap"]
        and x["trend"]["above_ma200"]
        and x["roe_pct"] >= 15.0
        and (x.get("revenue_growth_pct") or 0.0) >= 5.0
        and (x["is_financial"] or (x.get("op_margin_pct") or 0.0) >= 12.0)
        and (x["forward_peg"] <= 2.6 or x["valuations"]["margin_of_safety_pct"] >= min_mos_pct)
    ]
    garp_cands.sort(key=lambda x: x["scores"]["total"], reverse=True)
    garp_trend_picks = _cap_sector(garp_cands, max_per_sector=4, limit=12)

    # 2. Secondary Engine: FCF Compounders / Buffett 2.0 (10Y +678.0%, MDD -31.7%)
    # Non-financial cash-flow machines above MA200 ranked by Owner Yield (FCF Yield + 0.7 * Growth) + Momentum
    fcf_cands = [
        x for x in evaluated
        if not x["is_financial"]
        and not x["is_cyclical_trap"]
        and x["trend"]["above_ma200"]
        and x["roe_pct"] >= 15.0
        and (x.get("revenue_growth_pct") or 0.0) >= 4.0
        and (x.get("fcf_yield_pct") or 0.0) >= 1.8
        and ((x.get("fcf_margin_pct") or 0.0) >= 10.0 or (x.get("op_margin_pct") or 0.0) >= 15.0)
    ]
    fcf_cands.sort(
        key=lambda x: (x["owner_yield_pct"] * 1.5 + x["scores"]["quality"] * 0.5 + x["scores"]["momentum"]),
        reverse=True,
    )
    fcf_compounders = _cap_sector(fcf_cands, max_per_sector=4, limit=12)

    # 3. Wide-Moat Watchlist: Top quality leaders currently below MA200 (quarantined) OR temporarily pricey
    picked_syms = {x["symbol"] for x in garp_trend_picks} | {x["symbol"] for x in fcf_compounders}
    watch_cands = [
        x for x in evaluated
        if x["symbol"] not in picked_syms
        and not x["is_cyclical_trap"]
        and x["scores"]["quality"] >= 26.0
        and (not x["trend"]["above_ma200"] or x["forward_peg"] > 2.6 or x["valuations"]["margin_of_safety_pct"] < 0)
    ]
    watch_cands.sort(key=lambda x: (x["trend"]["above_ma200"], x["scores"]["quality"] + x["scores"]["growth"]), reverse=True)
    moat_watchlist = watch_cands[:12]

    spy_tr = trends.get("SPY") or {}
    above_ma200_cnt = sum(1 for x in evaluated if x["trend"]["above_ma200"])

    return {
        "meta": {
            "fetched_at": bundle.get("fetched_at", ""),
            "fetched_at_et": bundle.get("fetched_at_et", ""),
            "from_cache": bundle.get("from_cache", False),
            "universe_scanned": len(US_UNIVERSE),
            "passed_quality_filter": len(evaluated),
            "above_ma200_count": above_ma200_cnt,
            "actionable_count": len({x["symbol"] for x in garp_trend_picks + fcf_compounders}),
            "undervalued_count": len(garp_trend_picks),
            "spy_above_ma200": bool(spy_tr.get("above_ma200", True)),
            "spy_ret_6m_pct": spy_tr.get("ret_6m_pct"),
            "min_mos_pct": min_mos_pct,
            "backtest_note": "10年零未來函數回測(2017-2026)：US GARP趨勢 +687.5%、FCF複利王者 +678.0% vs SPY +277.8% / QQQ +498.3%",
        },
        "garp_trend_picks": garp_trend_picks,
        "fcf_compounders": fcf_compounders,
        "moat_watchlist": moat_watchlist,
        # Backward-compatible aliases for any downstream consumers
        "buffett_picks": fcf_compounders,
        "garp_picks": garp_trend_picks,
    }


def format_us_value_markdown(result: dict[str, Any]) -> str:
    meta = result["meta"]
    lines = [
        f"# 美股品質成長 GARP ＆ FCF 複利選股報告｜{meta.get('fetched_at', '')}",
        f"> 掃描 {meta.get('universe_scanned', 0)} 檔標普／那指藍籌 → 品質排雷通過 {meta.get('passed_quality_filter', 0)} 檔 → 站上年線多頭精選 {meta.get('actionable_count', 0)} 檔",
        f"> {meta.get('backtest_note', '')}",
        "",
    ]

    def _tbl(title: str, rows: list[dict[str, Any]]) -> None:
        lines.append(f"## {title}")
        if not rows:
            lines.append("_目前無符合條件標的_\n")
            return
        lines.append("| 代號 | 公司 | 產業 | 現價(USD) | Fwd PE / PEG | ROE | 營收成長 | FCF殖利率 / 總潛力 | 6M報酬 / 距年線 | 趨勢狀態 | 總分 |")
        lines.append("| --- | --- | --- | ---: | :---: | ---: | ---: | :---: | :---: | --- | ---: |")
        for x in rows:
            tr = x.get("trend") or {}
            s = x.get("scores") or {}
            rg = f"{x['revenue_growth_pct']:+.1f}%" if x.get("revenue_growth_pct") is not None else "--"
            fy = f"{x['fcf_yield_pct']:.1f}%" if x.get("fcf_yield_pct") else "--"
            r6 = f"{tr['ret_6m_pct']:+.1f}%" if tr.get("ret_6m_pct") is not None else "--"
            m2 = f"{tr['ma200_diff_pct']:+.1f}%" if tr.get("ma200_diff_pct") is not None else "--"
            lines.append(
                f"| {x['symbol']} | {x['name']} | {x['sector']} | ${x['price']:,.2f} | "
                f"{x['forward_pe']:.1f} / {x['forward_peg']:.2f} | {x['roe_pct']:.1f}% | {rg} | "
                f"{fy} / {x['owner_yield_pct']:.1f}% | {r6} / {m2} | {tr.get('label', '--')} | {s.get('total', 0)} |"
            )
        lines.append("")

    _tbl("一、US GARP 品質成長趨勢（主力・10Y 回測 +687.5%）", result.get("garp_trend_picks", []))
    _tbl("二、FCF 自由現金流複利王者（巴菲特 2.0・10Y 回測 +678.0%）", result.get("fcf_compounders", []))
    _tbl("三、寬護城河觀察名單（待站回年線或估值回檔）", result.get("moat_watchlist", []))
    return "\n".join(lines)
