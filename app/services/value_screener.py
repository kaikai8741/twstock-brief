"""Value Investing Screener & 4-Model Intrinsic Valuation Engine for Taiwan Stocks.

Includes institutional anti-value-trap guardrails:
1. Core Operating Income Quality (rejects one-off non-operating asset-sale EPS).
2. Balance Sheet Safety (debt ratio & current ratio for non-financial firms).
3. Revenue Non-Decay Filter (avoids declining cigar-butt traps).
4. Peak-Cycle / VC-Holding Illusion Detection (separates super-cycle memory/commodity
   earnings spikes & investment-holding mark-to-market noise from steady compounders).
"""
from __future__ import annotations

import math
from typing import Any

from app.fetchers.fundamentals import fetch_fundamentals_bundle

# Industries where extreme cyclicality or project recognition distorts single-year PE
CYCLICAL_WARNING_INDUSTRIES = {"航運業", "建材營造", "營建業"}

# Known pure memory/DRAM/flash commodity-cycle tickers where peak PE=2~6x is cyclical illusion
MEMORY_CYCLICAL_CODES = {
    "2337", "2344", "2408", "2451", "3006", "3260", "4967", "5289", "8271", "8299",
}


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def evaluate_stock_value(
    code: str,
    quote: dict[str, Any],
    val_row: dict[str, Any],
    rev_row: dict[str, Any],
    inc_row: dict[str, Any],
    margin_row: dict[str, Any],
    bal_row: dict[str, Any],
    inst_row: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Compute quality metrics, 4-model intrinsic value, Margin of Safety, and composite score."""
    if not (len(code) == 4 and code.isdigit() and not code.startswith("00")):
        return None

    price = float(quote.get("close") or 0.0)
    pe = float(val_row.get("pe") or 0.0)
    pb = float(val_row.get("pb") or 0.0)
    div_yield = float(val_row.get("dividend_yield") or 0.0)
    volume_lots = int(quote.get("volume_lots") or 0)
    trade_value_yi = float(quote.get("trade_value_yi") or 0.0)

    if price <= 0 or pe <= 0 or pb <= 0:
        return None

    name = quote.get("name") or val_row.get("name") or code
    is_ky = name.endswith("-KY")
    is_tib = name.endswith("-創")  # 臺灣創新板
    industry = rev_row.get("industry") or inc_row.get("industry") or "其他"
    is_financial = bool(bal_row.get("is_financial")) or ("金融" in industry)

    # 1. Liquidity check (avoid illiquid zombie stocks)
    if trade_value_yi < 0.15 and volume_lots < 200:
        return None

    # 2. Earnings & Conservative EPS
    quarter = int(inc_row.get("quarter") or 0)
    eps_cum = float(inc_row.get("eps_cum") or 0.0)
    if quarter <= 0 or eps_cum <= 0:
        return None

    ttm_eps = price / pe
    annualized_eps = eps_cum * (4.0 / quarter)
    # Conservative EPS takes the lower of TTM and annualized current-year run-rate
    conservative_eps = min(ttm_eps, annualized_eps)
    if conservative_eps <= 0:
        return None

    # 3. Earnings Quality (Core Operating Income vs Non-Operating windfalls)
    op_income_k = float(inc_row.get("op_income_k") or 0.0)
    non_op_k = float(inc_row.get("non_op_k") or 0.0)
    net_income_k = float(inc_row.get("net_income_k") or 0.0)
    pretax_k = op_income_k + non_op_k

    if not is_financial:
        if op_income_k <= 0 or pretax_k <= 0:
            return None
        core_profit_ratio = op_income_k / pretax_k
        # Reject one-off non-operating earnings traps (e.g. selling land/factory inflating EPS)
        if core_profit_ratio < 0.65:
            return None
    else:
        core_profit_ratio = 1.0

    # 4. Balance sheet & ROE
    bvps = float(bal_row.get("bvps") or 0.0)
    if bvps <= 0 and pb > 0:
        bvps = price / pb
    if bvps <= 0:
        return None

    debt_ratio = float(bal_row.get("debt_ratio_pct") or 0.0)
    current_ratio = bal_row.get("current_ratio_pct")
    equity_k = float(bal_row.get("equity_k") or 0.0)

    if not is_financial:
        if debt_ratio > 60.0 or debt_ratio <= 0:
            return None
        if current_ratio is not None and current_ratio < 120.0:
            return None

    # Annualized ROE (using conservative EPS / BVPS, capped against accounting anomalies)
    roe_eps_based = (conservative_eps / bvps) * 100.0
    roe_eq_based = (
        (net_income_k * (4.0 / quarter) / equity_k * 100.0)
        if equity_k > 0 and net_income_k > 0
        else roe_eps_based
    )
    roe_pct = min(roe_eps_based, roe_eq_based) if roe_eq_based > 0 else roe_eps_based
    if roe_pct < 10.0:
        return None

    # 5. Margins & Revenue Momentum (anti value-trap filter)
    gross_margin = float(margin_row.get("gross_margin_pct") or 0.0)
    op_margin = float(margin_row.get("op_margin_pct") or 0.0)
    rev_yoy = float(rev_row.get("rev_yoy_pct") or 0.0)
    rev_ytd_yoy = float(rev_row.get("rev_ytd_yoy_pct") or 0.0)

    if not is_financial and (op_margin < 5.0 or op_margin > gross_margin + 2.0):
        return None
    if rev_ytd_yoy < -5.0:
        return None

    # 5b. Peak-Cycle / VC-Holding Illusion Detection
    is_vc_holding = (not is_financial) and (gross_margin >= 95.0 or "投資" in name or "創投" in name)
    is_peak_cycle = (
        code in MEMORY_CYCLICAL_CODES
        or industry in CYCLICAL_WARNING_INDUSTRIES
        or (pe < 6.2 and (roe_pct > 32.0 or rev_ytd_yoy > 75.0))
        or (is_financial and pe < 5.5)
    )

    # 6. Four-Model Intrinsic Valuation
    # Model A: Conservative Normalized P/E Valuation
    fair_pe = 11.5
    if rev_ytd_yoy >= 20.0:
        fair_pe += 2.0
    elif rev_ytd_yoy >= 10.0:
        fair_pe += 1.2
    elif rev_ytd_yoy >= 3.0:
        fair_pe += 0.5
    elif rev_ytd_yoy < 0:
        fair_pe -= 1.0

    if roe_pct >= 20.0:
        fair_pe += 1.8
    elif roe_pct >= 15.0:
        fair_pe += 1.0
    if not is_financial and gross_margin >= 30.0:
        fair_pe += 0.5

    if is_peak_cycle:
        # Never extrapolate peak-cycle earnings with a steady-state compounder multiple
        fair_pe = min(fair_pe, 7.5)
    elif is_financial:
        fair_pe = min(fair_pe, 11.5)
    else:
        fair_pe = _clamp(fair_pe, 9.5, 15.5)

    v_pe = conservative_eps * fair_pe

    # Model B: Benjamin Graham Number = sqrt(22.5 * EPS * BVPS)
    v_graham = math.sqrt(22.5 * conservative_eps * bvps)

    # Model C: Residual Income / Justified P/B = BVPS * ((ROE_eff - g) / (r - g))
    # r = 10%, g = 2% (conservative perpetual growth), effective ROE capped at 22%
    roe_cap = 0.16 if is_peak_cycle else 0.22
    roe_eff = _clamp(roe_pct / 100.0, 0.10, roe_cap)
    r_req, g_term = 0.10, 0.02
    pb_cap = 1.6 if (is_financial or is_peak_cycle) else 2.6
    fair_pb = _clamp((roe_eff - g_term) / (r_req - g_term), 0.9, pb_cap)
    v_pb = bvps * fair_pb

    # Model D: Dividend Yield Floor (5.0% target yield for Taiwan value floor)
    cash_div = price * (div_yield / 100.0) if div_yield > 0 else 0.0
    v_div = min(cash_div / 0.05, v_pe * 1.25) if cash_div > 0 else 0.0

    # Weighted Blended Intrinsic Value
    if is_peak_cycle:
        # For cyclical boom names, anchor heavily to Justified P/B & Graham Number
        intrinsic_value = 0.25 * v_pe + 0.50 * v_pb + 0.25 * v_graham
    elif v_div > 0:
        intrinsic_value = 0.40 * v_pe + 0.30 * v_pb + 0.15 * v_graham + 0.15 * v_div
    else:
        intrinsic_value = 0.48 * v_pe + 0.34 * v_pb + 0.18 * v_graham

    margin_of_safety_pct = (intrinsic_value - price) / intrinsic_value * 100.0 if intrinsic_value > 0 else 0.0
    upside_pct = (intrinsic_value - price) / price * 100.0 if price > 0 else 0.0

    # 7. Composite 100-Point Score (Quality 55 pts + Valuation 45 pts)
    q_roe = _clamp((min(roe_pct, 28.0) - 10.0) / 14.0, 0.0, 1.0) * 18.0
    q_margin = (
        (_clamp(gross_margin / 40.0, 0.0, 1.0) * 6.0 + _clamp(op_margin / 22.0, 0.0, 1.0) * 6.0 + _clamp((core_profit_ratio - 0.65) / 0.35, 0.0, 1.0) * 3.0)
        if not is_financial
        else 10.5
    )
    q_balance = (
        (_clamp((60.0 - debt_ratio) / 40.0, 0.0, 1.0) * 7.0 + _clamp(((current_ratio or 150.0) - 120.0) / 160.0, 0.0, 1.0) * 5.0)
        if not is_financial
        else 8.5
    )
    q_growth = _clamp((min(rev_ytd_yoy, 40.0) + 5.0) / 30.0, 0.0, 1.0) * 7.0 + _clamp((min(rev_yoy, 40.0) + 5.0) / 30.0, 0.0, 1.0) * 3.0
    quality_score = round(q_roe + q_margin + q_balance + q_growth, 1)

    v_mos = _clamp(margin_of_safety_pct / 35.0, 0.0, 1.0) * 20.0
    v_pe_score = _clamp((17.0 - pe) / 9.0, 0.0, 1.0) * 10.0
    pb_discount_ratio = fair_pb / pb if pb > 0 else 0.0
    v_pb_score = _clamp((pb_discount_ratio - 0.9) / 0.65, 0.0, 1.0) * 8.0
    v_div_score = _clamp(div_yield / 6.5, 0.0, 1.0) * 7.0
    valuation_score = round(v_mos + v_pe_score + v_pb_score + v_div_score, 1)

    total_score = round(quality_score + valuation_score, 1)

    # Human-readable highlights & risk flags
    highlights: list[str] = []
    if margin_of_safety_pct >= 25:
        highlights.append(f"安全邊際 {margin_of_safety_pct:.1f}%")
    elif margin_of_safety_pct >= 15:
        highlights.append(f"折價 {margin_of_safety_pct:.1f}%")
    if roe_pct >= 18:
        highlights.append(f"高ROE {roe_pct:.1f}%")
    elif roe_pct >= 14:
        highlights.append(f"穩健ROE {roe_pct:.1f}%")
    if not is_financial and gross_margin >= 35.0:
        highlights.append(f"高毛利 {gross_margin:.1f}%")
    if div_yield >= 5.0:
        highlights.append(f"高息 {div_yield:.1f}%")
    if 10.0 <= rev_ytd_yoy <= 60.0:
        highlights.append(f"營收成長 +{rev_ytd_yoy:.1f}%")
    if not is_financial and debt_ratio <= 30.0:
        highlights.append(f"低負債 {debt_ratio:.0f}%")
    if pb <= 1.25:
        highlights.append(f"低PB {pb:.2f}x")

    warnings: list[str] = []
    if is_peak_cycle:
        warnings.append("景氣循環高峰／獲利暴衝（已採淨值保守錨定）")
    if is_vc_holding:
        warnings.append("創投／投資控股（評價損益波動大）")
    if is_ky:
        warnings.append("KY外國註冊企業")
    if is_tib:
        warnings.append("創新板標的（留意成交流動性）")
    if rev_yoy < -10.0:
        warnings.append(f"單月營收轉弱({rev_yoy:+.1f}%)")

    inst = inst_row or {}
    return {
        "code": code,
        "name": name,
        "industry": industry,
        "is_financial": is_financial,
        "is_peak_cycle": is_peak_cycle,
        "is_vc_holding": is_vc_holding,
        "is_ky": is_ky,
        "is_tib": is_tib,
        "price": round(price, 2),
        "change_pct": round(float(quote.get("change_pct") or 0.0), 2),
        "volume_lots": volume_lots,
        "trade_value_yi": round(trade_value_yi, 2),
        "pe": round(pe, 2),
        "pb": round(pb, 2),
        "dividend_yield": round(div_yield, 2),
        "cash_dividend_est": round(cash_div, 2),
        "ttm_eps": round(ttm_eps, 2),
        "annualized_eps": round(annualized_eps, 2),
        "conservative_eps": round(conservative_eps, 2),
        "bvps": round(bvps, 2),
        "roe_pct": round(roe_pct, 2),
        "gross_margin_pct": None if is_financial else round(gross_margin, 2),
        "op_margin_pct": None if is_financial else round(op_margin, 2),
        "core_profit_ratio_pct": round(core_profit_ratio * 100.0, 1),
        "debt_ratio_pct": None if (is_financial and debt_ratio == 0) else round(debt_ratio, 1),
        "current_ratio_pct": round(current_ratio, 1) if current_ratio is not None else None,
        "rev_yoy_pct": round(rev_yoy, 1),
        "rev_ytd_yoy_pct": round(rev_ytd_yoy, 1),
        "valuations": {
            "fair_pe_used": round(fair_pe, 1),
            "fair_pb_used": round(fair_pb, 2),
            "v_pe": round(v_pe, 2),
            "v_graham": round(v_graham, 2),
            "v_pb": round(v_pb, 2),
            "v_div": round(v_div, 2) if v_div > 0 else None,
            "intrinsic_value": round(intrinsic_value, 2),
            "margin_of_safety_pct": round(margin_of_safety_pct, 1),
            "upside_pct": round(upside_pct, 1),
        },
        "scores": {
            "quality": quality_score,
            "valuation": valuation_score,
            "total": total_score,
        },
        "inst_total_lots": int(inst.get("total_lots") or 0),
        "foreign_lots": int(inst.get("foreign_lots") or 0),
        "trust_lots": int(inst.get("trust_lots") or 0),
        "highlights": highlights[:4],
        "warnings": warnings,
    }


def run_value_screen(
    force_refresh: bool = False,
    min_mos_pct: float = 12.0,
    exclude_peak_cycle: bool = True,
    exclude_ky: bool = True,
) -> dict[str, Any]:
    """Run full-market TWSE value investing screen and return categorized value buckets."""
    bundle = fetch_fundamentals_bundle(force_refresh=force_refresh)
    stocks = bundle.get("stocks") or {}
    bwibbu = bundle.get("bwibbu") or {}
    revenue = bundle.get("revenue") or {}
    income = bundle.get("income") or {}
    margins = bundle.get("margins") or {}
    balance = bundle.get("balance") or {}
    inst_by_code = (bundle.get("institutional") or {}).get("by_code") or {}

    evaluated: list[dict[str, Any]] = []
    for code, quote in stocks.items():
        if code not in bwibbu or code not in income:
            continue
        item = evaluate_stock_value(
            code=code,
            quote=quote,
            val_row=bwibbu.get(code, {}),
            rev_row=revenue.get(code, {}),
            inc_row=income.get(code, {}),
            margin_row=margins.get(code, {}),
            bal_row=balance.get(code, {}),
            inst_row=inst_by_code.get(code),
        )
        if item:
            evaluated.append(item)

    # Separate steady compounders from peak-cycle / VC-holding anomalies
    steady_pool = [
        x
        for x in evaluated
        if (not x["is_vc_holding"])
        and (not exclude_peak_cycle or not x["is_peak_cycle"])
        and (not exclude_ky or not x["is_ky"])
    ]

    cyclical_boom_watch = sorted(
        [x for x in evaluated if x["is_peak_cycle"] and not x["is_vc_holding"] and not x["is_ky"]],
        key=lambda x: x["valuations"]["margin_of_safety_pct"],
        reverse=True,
    )[:8]

    undervalued_steady = [
        x for x in steady_pool if x["valuations"]["margin_of_safety_pct"] >= min_mos_pct
    ]

    # Bucket 1: Buffett Quality + Value Composite Top 12 (Moat + Clear Margin of Safety)
    buffett_picks = sorted(
        [x for x in undervalued_steady if x["scores"]["quality"] >= 28.0],
        key=lambda x: x["scores"]["total"],
        reverse=True,
    )[:12]

    # Bucket 2: Graham Deep Value & High Dividend Defensive Top 10
    defensive_picks = sorted(
        [
            x
            for x in undervalued_steady
            if x["pe"] <= 12.5 and x["dividend_yield"] >= 4.5 and x["pb"] <= 2.1
        ],
        key=lambda x: (x["valuations"]["margin_of_safety_pct"] + x["dividend_yield"] * 3.0),
        reverse=True,
    )[:10]

    # Bucket 3: GARP (Growth At a Reasonable Price) Top 10 (Revenue +10%+, ROE 14%+, MoS >= 5%)
    garp_picks = sorted(
        [
            x
            for x in steady_pool
            if x["rev_ytd_yoy_pct"] >= 10.0
            and x["roe_pct"] >= 14.0
            and x["valuations"]["margin_of_safety_pct"] >= 5.0
        ],
        key=lambda x: (x["scores"]["quality"] + x["valuations"]["margin_of_safety_pct"] * 0.6),
        reverse=True,
    )[:10]

    # Bucket 4: Fairly-Priced Wide-Moat Watchlist (Quality >= 38, MoS between 0% and 12% — wait for pullback!)
    moat_watchlist = sorted(
        [
            x
            for x in steady_pool
            if x["scores"]["quality"] >= 36.0
            and 0.0 <= x["valuations"]["margin_of_safety_pct"] < min_mos_pct
        ],
        key=lambda x: x["scores"]["quality"],
        reverse=True,
    )[:8]

    sample_val = next(iter(bwibbu.values()), {})
    sample_inc = next(iter(income.values()), {})
    sample_rev = next(iter(revenue.values()), {})

    return {
        "meta": {
            "market_date": sample_val.get("date", ""),
            "financial_period": f"{sample_inc.get('year', '')} Q{sample_inc.get('quarter', '')} 累計",
            "revenue_ym": sample_rev.get("ym", ""),
            "fetched_at": bundle.get("fetched_at", ""),
            "total_listed_scanned": len(bwibbu),
            "passed_quality_filter": len(evaluated),
            "steady_pool_count": len(steady_pool),
            "undervalued_count": len(undervalued_steady),
            "min_mos_pct": min_mos_pct,
        },
        "buffett_picks": buffett_picks,
        "defensive_picks": defensive_picks,
        "garp_picks": garp_picks,
        "moat_watchlist": moat_watchlist,
        "cyclical_boom_watch": cyclical_boom_watch,
        "all_undervalued": sorted(undervalued_steady, key=lambda x: x["scores"]["total"], reverse=True)[:35],
    }


def format_value_screen_markdown(result: dict[str, Any]) -> str:
    """Format value screen results into a clean Markdown report."""
    meta = result["meta"]
    lines = [
        f"# 台股價值投資選股與估值報告｜{meta['market_date']}",
        f"> 財報基準：{meta['financial_period']}｜月營收：{meta['revenue_ym']}｜掃描 {meta['total_listed_scanned']} 檔 → 通過排雷 {meta['passed_quality_filter']} 檔 → 穩健核心 {meta['steady_pool_count']} 檔 → 低估精選 {meta['undervalued_count']} 檔",
        "",
    ]

    def _append_table(title: str, rows: list[dict[str, Any]]) -> None:
        lines.append(f"## {title}")
        if not rows:
            lines.append("_今日無符合條件標的_\n")
            return
        lines.append("| 代號 | 名稱 | 產業 | 現價 | 綜合內在價 | 安全邊際 | PE | PB | 殖利率 | ROE | 累計營收YoY | 總分(Q/V) |")
        lines.append("| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
        for x in rows:
            v = x["valuations"]
            s = x["scores"]
            lines.append(
                f"| {x['code']} | {x['name']} | {x['industry']} | {x['price']:,.1f} | "
                f"{v['intrinsic_value']:,.1f} | {v['margin_of_safety_pct']:.1f}% | "
                f"{x['pe']:.1f} | {x['pb']:.2f} | {x['dividend_yield']:.1f}% | "
                f"{x['roe_pct']:.1f}% | {x['rev_ytd_yoy_pct']:+.1f}% | "
                f"{s['total']} ({s['quality']}/{s['valuation']}) |"
            )
        lines.append("")

    _append_table("一、巴菲特型：好公司 × 明顯低估（核心精選）", result.get("buffett_picks", []))
    _append_table("二、葛拉漢型：深度低估＋高息防禦", result.get("defensive_picks", []))
    _append_table("三、GARP 型：合理低估成長價值", result.get("garp_picks", []))
    _append_table("四、寬護城河觀察名單（等回檔買點）", result.get("moat_watchlist", []))
    _append_table("五、景氣循環高峰警示區（已採淨值保守錨定）", result.get("cyclical_boom_watch", []))
    return "\n".join(lines)

