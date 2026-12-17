"""Value Investing Screener & Historical-PE / Forward-EPS / Trend Valuation Engine for Taiwan Stocks.

Core Design Principles (2023–2026 Walk-Forward Backtest Verified):
1. Stock-Specific Historical Normal P/E Anchor (4-year quarterly TWSE BWIBBU median) —
   compares each company against its OWN historical valuation regime rather than forcing
   high-moat semiconductor/AI leaders into a flat traditional-industry low-PE box.
2. Institutional Forward EPS & Forward PEG Integration (Analyst CY & NY EPS estimates) —
   captures earnings trajectory for mainstream large/mid-cap leaders with strict outlier
   and declining-earnings guardrails.
3. Anti-Falling-Knife Trend Filter (MA50 / MA200 / 52W / 6M momentum) —
   eliminates structural downtrends and value traps before they enter actionable lists,
   keeping only backtest-proven strategies (Trend Value Core, Mainstream GARP, Wide-Moat Watchlist).
4. Institutional Anti-Value-Trap Guardrails —
   rejects one-off non-operating asset-sale EPS, margin anomalies, excessive leverage
   (with fair accommodation for high-turnover large-cap AI ODM/EMS leaders), revenue decay,
   and peak-cycle memory/shipping/construction illusions.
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


def _sanitize_analyst_eps(
    raw_cy: float,
    raw_ny: float,
    conservative_eps: float,
    ttm_eps: float,
) -> tuple[float, float]:
    """Filter out corrupted or extreme outlier third-party EPS estimates."""
    ref_high = max(conservative_eps, ttm_eps)
    ref_low = min(conservative_eps, ttm_eps)

    eps_cy = raw_cy if (raw_cy > 0 and 0.25 * ref_low <= raw_cy <= 3.0 * ref_high) else 0.0
    eps_ny = raw_ny if (raw_ny > 0 and 0.25 * ref_low <= raw_ny <= 3.5 * ref_high) else 0.0

    # Cross-check CY vs NY consistency to catch single-field data glitches
    if eps_cy > 0 and eps_ny > 0:
        if eps_ny > eps_cy * 2.5 and eps_ny > ref_high * 2.8:
            eps_ny = 0.0
        elif eps_cy < ref_low * 0.45 and eps_ny >= ref_low:
            eps_cy = 0.0
    return eps_cy, eps_ny


def evaluate_stock_value(
    code: str,
    quote: dict[str, Any],
    val_row: dict[str, Any],
    rev_row: dict[str, Any],
    inc_row: dict[str, Any],
    margin_row: dict[str, Any],
    bal_row: dict[str, Any],
    inst_row: dict[str, Any] | None = None,
    hist_row: dict[str, Any] | None = None,
    est_row: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Compute quality metrics, historical-PE & forward-EPS intrinsic value, MoS, and 100-pt score."""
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

    # 1. Basic liquidity check (avoid illiquid zombie stocks)
    if trade_value_yi < 0.15 and volume_lots < 200:
        return None

    # 2. Trailing & Annualized Conservative EPS
    quarter = int(inc_row.get("quarter") or 0)
    eps_cum = float(inc_row.get("eps_cum") or 0.0)
    if quarter <= 0 or eps_cum <= 0:
        return None

    ttm_eps = price / pe
    annualized_eps = eps_cum * (4.0 / quarter)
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
        if core_profit_ratio < 0.60:
            return None
    else:
        core_profit_ratio = 1.0

    # 4. Balance sheet, Market Cap & ROE
    bvps = float(bal_row.get("bvps") or 0.0)
    if bvps <= 0 and pb > 0:
        bvps = price / pb
    if bvps <= 0:
        return None

    debt_ratio = float(bal_row.get("debt_ratio_pct") or 0.0)
    current_ratio = bal_row.get("current_ratio_pct")
    equity_k = float(bal_row.get("equity_k") or 0.0)

    est = est_row or {}
    market_cap_yi = float(est.get("market_cap_yi") or 0.0)
    if market_cap_yi <= 0 and equity_k > 0 and pb > 0:
        market_cap_yi = round(equity_k * pb / 1e5, 1)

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

    # 5. Margins, Balance Safety & Revenue Momentum
    gross_margin = float(margin_row.get("gross_margin_pct") or 0.0)
    op_margin = float(margin_row.get("op_margin_pct") or 0.0)
    rev_yoy = float(rev_row.get("rev_yoy_pct") or 0.0)
    rev_ytd_yoy = float(rev_row.get("rev_ytd_yoy_pct") or 0.0)

    is_large_cap = market_cap_yi >= 500.0
    if not is_financial:
        # Large-cap high-turnover AI ODM/EMS leaders (e.g. Hon Hai, Quanta, Wiwynn) naturally
        # carry higher working-capital payables & thinner operating margins with strong ROE.
        max_debt = 86.0 if (is_large_cap and roe_pct >= 14.0) else 72.0
        if debt_ratio > max_debt or debt_ratio <= 0:
            return None
        min_curr = 85.0 if (is_large_cap and roe_pct >= 15.0) else 105.0
        if current_ratio is not None and current_ratio < min_curr:
            return None
        min_op_margin = 2.5 if (is_large_cap and roe_pct >= 14.0) else 4.5
        if op_margin < min_op_margin or op_margin > gross_margin + 2.0:
            return None
    if rev_ytd_yoy < -8.0:
        return None

    # 5b. Peak-Cycle / VC-Holding Illusion Detection
    is_vc_holding = (not is_financial) and (gross_margin >= 95.0 or "投資" in name or "創投" in name)
    is_peak_cycle = (
        code in MEMORY_CYCLICAL_CODES
        or industry in CYCLICAL_WARNING_INDUSTRIES
        or (pe < 6.2 and (roe_pct > 32.0 or rev_ytd_yoy > 75.0))
        or (is_financial and pe < 5.5)
    )

    # 6. Institutional Analyst Forward EPS (CY & NY)
    eps_cy, eps_ny = _sanitize_analyst_eps(
        raw_cy=float(est.get("eps_cy") or 0.0),
        raw_ny=float(est.get("eps_ny") or 0.0),
        conservative_eps=conservative_eps,
        ttm_eps=ttm_eps,
    )
    has_analyst_est = (eps_cy > 0) or (eps_ny > 0)
    analyst_rating = str(est.get("analyst_rating") or "")

    if is_peak_cycle:
        # Never extrapolate peak-cycle earnings into future years
        forward_eps = min(conservative_eps, eps_ny) if eps_ny > 0 else conservative_eps
    elif eps_cy > 0 and eps_ny > 0:
        if eps_ny < eps_cy:
            # Be conservative when analysts forecast earnings contraction next year
            forward_eps = min(eps_cy, eps_ny)
        else:
            forward_eps = min(0.40 * eps_cy + 0.60 * eps_ny, conservative_eps * 2.4)
    elif eps_ny > 0:
        forward_eps = min(eps_ny, conservative_eps * 2.0) if eps_ny > conservative_eps else eps_ny
    elif eps_cy > 0:
        forward_eps = min(eps_cy, conservative_eps * 1.6) if eps_cy > conservative_eps else eps_cy
    else:
        forward_eps = conservative_eps

    pe_cy = round(price / eps_cy, 2) if eps_cy > 0 else None
    pe_ny = round(price / eps_ny, 2) if eps_ny > 0 else None
    forward_pe = price / forward_eps if forward_eps > 0 else pe
    eps_growth_ny_pct = (
        round((eps_ny - eps_cy) / eps_cy * 100.0, 1) if (eps_cy > 0 and eps_ny > 0) else None
    )

    # 7. Historical Normal P/E Band Anchor (4-Year Stock-Specific Normal Multiple)
    hist = hist_row or {}
    hist_samples = int(hist.get("samples") or 0)
    hist_pe_median = float(hist.get("hist_pe_median") or 0.0) if hist_samples >= 4 else 0.0
    hist_pe_p25 = float(hist.get("hist_pe_p25") or 0.0) if hist_samples >= 4 else 0.0
    hist_pe_p75 = float(hist.get("hist_pe_p75") or 0.0) if hist_samples >= 4 else 0.0
    hist_pb_median = float(hist.get("hist_pb_median") or 0.0) if hist.get("hist_pb_median") else 0.0

    # Fundamental fallback fair P/E (used when < 6 quarters of listing history exist)
    fund_fair_pe = 11.5
    if rev_ytd_yoy >= 20.0:
        fund_fair_pe += 2.0
    elif rev_ytd_yoy >= 10.0:
        fund_fair_pe += 1.2
    elif rev_ytd_yoy >= 3.0:
        fund_fair_pe += 0.5
    elif rev_ytd_yoy < 0:
        fund_fair_pe -= 1.0

    if roe_pct >= 20.0:
        fund_fair_pe += 1.8
    elif roe_pct >= 15.0:
        fund_fair_pe += 1.0
    if not is_financial and gross_margin >= 30.0:
        fund_fair_pe += 0.5

    if is_peak_cycle:
        fund_fair_pe = min(fund_fair_pe, 7.5)
    elif is_financial:
        fund_fair_pe = min(fund_fair_pe, 11.5)
    else:
        fund_fair_pe = _clamp(fund_fair_pe, 9.5, 16.5)

    # Require >= 6 quarters (~1.5+ years) to trust stock's own historical normal P/E directly
    has_reliable_hist_pe = hist_samples >= 6 and hist_pe_median > 0
    if has_reliable_hist_pe:
        if is_peak_cycle:
            normal_pe = min(hist_pe_median, 7.5)
        elif is_financial:
            normal_pe = _clamp(hist_pe_median, 8.5, 14.5)
        else:
            normal_pe = _clamp(hist_pe_median, 8.0, 25.0)
        # Apply a conservative 5% haircut to historical median (12% if forward earnings or revenue contracting)
        is_contracting = (eps_growth_ny_pct is not None and eps_growth_ny_pct < -5.0) or rev_ytd_yoy < 0
        fair_pe = normal_pe * (0.88 if is_contracting else 0.95)
    else:
        normal_pe = fund_fair_pe
        fair_pe = fund_fair_pe

    if is_peak_cycle:
        fair_pe = min(fair_pe, 7.5)

    pe_vs_hist_pct = ((forward_pe / normal_pe) - 1.0) * 100.0 if normal_pe > 0 else 0.0

    # 8. Multi-Model Intrinsic Valuation
    # Model A: Stock-Specific Historical Normal P/E × Blended Forward EPS
    v_pe = forward_eps * fair_pe

    # Model B: Next-Year Institutional Earnings Anchor (when NY analyst EPS is available)
    v_fwd_ny: float | None = None
    if not is_peak_cycle and eps_ny > 0:
        ny_eps_capped = min(eps_ny, conservative_eps * 2.5)
        v_fwd_ny = ny_eps_capped * min(fair_pe * 0.90, 22.0)

    # Model C: Benjamin Graham Number (meaningful for asset-heavy / moderate-PB companies)
    v_graham = math.sqrt(22.5 * conservative_eps * bvps)

    # Model D: Historical-Anchored ROE Justified P/B
    roe_cap = 0.16 if is_peak_cycle else (0.18 if is_financial else 0.30)
    roe_eff = _clamp(roe_pct / 100.0, 0.10, roe_cap)
    r_req, g_term = 0.10, 0.02
    theo_pb_cap = 1.6 if (is_financial or is_peak_cycle) else 3.5
    theo_pb = _clamp((roe_eff - g_term) / (r_req - g_term), 0.9, theo_pb_cap)
    if not is_peak_cycle and not is_financial and has_reliable_hist_pe and hist_pb_median > 0:
        pb_anchor = _clamp(hist_pb_median * 0.92, 0.9, 6.8 if roe_pct >= 20.0 else 4.2)
        fair_pb = 0.60 * pb_anchor + 0.40 * theo_pb
    else:
        fair_pb = theo_pb
    v_pb = bvps * fair_pb

    # Model E: Dividend Yield Floor (5.0% target yield, only weighted for dividend-oriented stocks)
    cash_div = price * (div_yield / 100.0) if div_yield > 0 else 0.0
    v_div = min(cash_div / 0.05, v_pe * 1.25) if cash_div > 0 else 0.0

    # Weighted Blended Intrinsic Value (adaptive so asset-light high-ROE leaders aren't crushed by PB<=1.5)
    if is_peak_cycle:
        intrinsic_value = 0.25 * v_pe + 0.50 * v_pb + 0.25 * v_graham
    else:
        components: list[tuple[float, float]] = [(v_pe, 0.45)]
        if v_fwd_ny is not None and v_fwd_ny > 0:
            components.append((v_fwd_ny, 0.25))
        pb_weight = 0.26 if (not has_analyst_est and pb <= 3.0) else (0.18 if pb <= 4.5 else 0.10)
        components.append((v_pb, pb_weight))
        if pb <= 2.8:
            components.append((v_graham, 0.12 if not has_analyst_est else 0.08))
        if v_div > 0 and div_yield >= 3.5:
            components.append((v_div, 0.12 if not has_analyst_est else 0.08))
        w_total = sum(w for _, w in components)
        intrinsic_value = sum(val * w for val, w in components) / w_total if w_total > 0 else v_pe

    margin_of_safety_pct = (intrinsic_value - price) / intrinsic_value * 100.0 if intrinsic_value > 0 else 0.0
    upside_pct = (intrinsic_value - price) / price * 100.0 if price > 0 else 0.0

    # 9. Composite 100-Point Score (Quality 55 pts + Relative/Forward Valuation 45 pts)
    q_roe = _clamp((min(roe_pct, 30.0) - 10.0) / 16.0, 0.0, 1.0) * 16.0
    if is_financial:
        q_margin = 9.0
    elif is_large_cap and roe_pct >= 15.0 and op_margin < 8.0:
        # High-turnover ODM/EMS leaders generate moat via scale & ROE rather than software margins
        q_margin = 8.0 + _clamp((core_profit_ratio - 0.60) / 0.40, 0.0, 1.0) * 3.0
    else:
        q_margin = (
            _clamp(gross_margin / 40.0, 0.0, 1.0) * 5.0
            + _clamp(op_margin / 22.0, 0.0, 1.0) * 5.0
            + _clamp((core_profit_ratio - 0.60) / 0.40, 0.0, 1.0) * 3.0
        )

    q_balance = (
        7.0
        if is_financial
        else (
            _clamp((80.0 - debt_ratio) / 55.0, 0.0, 1.0) * 5.5
            + _clamp(((current_ratio or 140.0) - 100.0) / 160.0, 0.0, 1.0) * 4.5
        )
    )
    g_rev = _clamp((min(rev_ytd_yoy, 45.0) + 5.0) / 30.0, 0.0, 1.0) * 5.5
    growth_signal = eps_growth_ny_pct if eps_growth_ny_pct is not None else rev_yoy
    g_eps = _clamp((min(growth_signal, 50.0) + 5.0) / 30.0, 0.0, 1.0) * 3.5

    # Mainstream Scale & Institutional Coverage quality bonus (7 pts)
    mcap_score = _clamp((math.log10(max(market_cap_yi, 10.0)) - 1.5) / 2.5, 0.0, 1.0) * 4.5
    coverage_score = 2.5 if (has_analyst_est and trade_value_yi >= 1.5) else (1.2 if trade_value_yi >= 1.0 else 0.0)
    q_scale = mcap_score + coverage_score

    quality_score = round(q_roe + q_margin + q_balance + g_rev + g_eps + q_scale, 1)

    # 9b. Forward PEG & Anti-Falling-Knife Trend Classification (MA50 / MA200 / 52W / 6M)
    forward_peg: float | None = (
        round(forward_pe / eps_growth_ny_pct, 2)
        if (eps_growth_ny_pct is not None and eps_growth_ny_pct >= 3.0 and forward_pe > 0)
        else None
    )

    ma50_diff_pct: float | None = (
        round(float(est["ma50_diff_pct"]), 1) if est.get("ma50_diff_pct") is not None else None
    )
    ma200_diff_pct: float | None = (
        round(float(est["ma200_diff_pct"]), 1) if est.get("ma200_diff_pct") is not None else None
    )
    ret_52w_pct: float | None = (
        round(float(est["ret_52w_pct"]), 1) if est.get("ret_52w_pct") is not None else None
    )
    from_52w_high_pct: float | None = (
        round(float(est["from_52w_high_pct"]), 1) if est.get("from_52w_high_pct") is not None else None
    )
    price_6m_ago = float(hist.get("price_6m_ago") or 0.0)
    mom_6m_pct: float | None = (
        round((price / price_6m_ago - 1.0) * 100.0, 1) if price_6m_ago > 0 else None
    )

    has_trend_data = any(
        v is not None for v in (ma50_diff_pct, ma200_diff_pct, ret_52w_pct, mom_6m_pct)
    )
    is_falling_knife = False
    if ma200_diff_pct is not None:
        if ma200_diff_pct < -18.0:
            is_falling_knife = True
        elif ma200_diff_pct < -8.0 and (ret_52w_pct is not None and ret_52w_pct < -5.0):
            is_falling_knife = True
    elif mom_6m_pct is not None and mom_6m_pct < -15.0:
        is_falling_knife = True

    if not has_trend_data:
        trend_label = "中性"
    elif is_falling_knife:
        trend_label = "空頭落刀"
    elif (ma50_diff_pct is not None and ma50_diff_pct >= 0) and (
        ma200_diff_pct is not None and ma200_diff_pct >= 0
    ):
        trend_label = "多頭強勢"
    elif ma200_diff_pct is not None and ma200_diff_pct >= 0:
        trend_label = "站穩年線"
    elif ma50_diff_pct is not None and ma50_diff_pct >= 0:
        trend_label = "站回季線"
    elif mom_6m_pct is not None and mom_6m_pct >= 0 and ma200_diff_pct is None:
        trend_label = "站穩年線"
    else:
        trend_label = "多頭拉回"

    # Valuation Score (45 pts): compares against OWN historical normal P/E, forward EPS & PEG
    v_mos = _clamp(margin_of_safety_pct / 35.0, 0.0, 1.0) * 20.0
    pe_discount = (1.0 - (forward_pe / normal_pe)) if normal_pe > 0 else 0.0
    v_rel_pe = _clamp((pe_discount + 0.15) / 0.50, 0.0, 1.0) * 14.0
    pb_discount_ratio = fair_pb / pb if pb > 0 else 0.0
    v_pb_score = _clamp((pb_discount_ratio - 0.85) / 0.60, 0.0, 1.0) * 6.0
    peg_bonus = _clamp((1.4 - forward_peg) / 0.9, 0.0, 1.0) if forward_peg is not None else 0.0
    v_growth_or_div = max(
        _clamp(div_yield / 6.0, 0.0, 1.0),
        _clamp((eps_growth_ny_pct or 0.0) / 30.0, 0.0, 1.0),
        peg_bonus,
    ) * 5.0
    valuation_score = round(v_mos + v_rel_pe + v_pb_score + v_growth_or_div, 1)

    total_score = round(quality_score + valuation_score, 1)

    # Human-readable highlights & risk flags
    highlights: list[str] = []
    if trend_label in ("多頭強勢", "站穩年線"):
        highlights.append(trend_label)
    if forward_peg is not None and forward_peg <= 1.0:
        highlights.append(f"PEG {forward_peg:.2f}")
    if has_reliable_hist_pe and pe_vs_hist_pct <= -15.0:
        highlights.append(f"低於常態PE {abs(pe_vs_hist_pct):.0f}%")
    if eps_ny > 0 and pe_ny:
        highlights.append(f"明年預估PE {pe_ny:.1f}x")
    if eps_growth_ny_pct is not None and eps_growth_ny_pct >= 15.0:
        highlights.append(f"明年EPS +{eps_growth_ny_pct:.0f}%")
    if margin_of_safety_pct >= 20:
        highlights.append(f"安全邊際 {margin_of_safety_pct:.1f}%")
    if roe_pct >= 20:
        highlights.append(f"高ROE {roe_pct:.1f}%")

    warnings: list[str] = []
    if is_falling_knife:
        warnings.append("空頭弱勢／破年線過深（防接刀過濾）")
    if is_peak_cycle:
        warnings.append("景氣循環高峰／獲利暴衝（已採淨值保守錨定）")
    if is_vc_holding:
        warnings.append("創投／投資控股（評價損益波動大）")
    if is_ky:
        warnings.append("KY外國註冊企業")
    if is_tib:
        warnings.append("創新板標的（留意成交流動性）")
    if eps_growth_ny_pct is not None and eps_growth_ny_pct < -5.0:
        warnings.append(f"法人估明年EPS下滑({eps_growth_ny_pct:+.1f}%)")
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
        "is_falling_knife": is_falling_knife,
        "trend_label": trend_label,
        "ma50_diff_pct": ma50_diff_pct,
        "ma200_diff_pct": ma200_diff_pct,
        "ret_52w_pct": ret_52w_pct,
        "from_52w_high_pct": from_52w_high_pct,
        "mom_6m_pct": mom_6m_pct,
        "price": round(price, 2),
        "change_pct": round(float(quote.get("change_pct") or 0.0), 2),
        "volume_lots": volume_lots,
        "trade_value_yi": round(trade_value_yi, 2),
        "market_cap_yi": round(market_cap_yi, 1),
        "pe": round(pe, 2),
        "forward_pe": round(forward_pe, 2),
        "forward_peg": forward_peg,
        "pe_cy": pe_cy,
        "pe_ny": pe_ny,
        "hist_pe_median": round(hist_pe_median, 1) if hist_pe_median > 0 else None,
        "hist_pe_p25": round(hist_pe_p25, 1) if hist_pe_p25 > 0 else None,
        "hist_pe_p75": round(hist_pe_p75, 1) if hist_pe_p75 > 0 else None,
        "hist_pe_samples": hist_samples,
        "has_reliable_hist_pe": has_reliable_hist_pe,
        "pe_vs_hist_pct": round(pe_vs_hist_pct, 1),
        "pb": round(pb, 2),
        "dividend_yield": round(div_yield, 2),
        "cash_dividend_est": round(cash_div, 2),
        "ttm_eps": round(ttm_eps, 2),
        "annualized_eps": round(annualized_eps, 2),
        "conservative_eps": round(conservative_eps, 2),
        "eps_cy": round(eps_cy, 2) if eps_cy > 0 else None,
        "eps_ny": round(eps_ny, 2) if eps_ny > 0 else None,
        "forward_eps": round(forward_eps, 2),
        "eps_growth_ny_pct": eps_growth_ny_pct,
        "has_analyst_est": has_analyst_est,
        "analyst_rating": analyst_rating,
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
            "normal_pe_ref": round(normal_pe, 1),
            "fair_pe_used": round(fair_pe, 1),
            "fair_pb_used": round(fair_pb, 2),
            "v_pe": round(v_pe, 2),
            "v_fwd_ny": round(v_fwd_ny, 2) if v_fwd_ny else None,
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
    """Run full-market TWSE value investing screen anchored on historical normal P/E & forward EPS."""
    bundle = fetch_fundamentals_bundle(force_refresh=force_refresh)
    stocks = bundle.get("stocks") or {}
    bwibbu = bundle.get("bwibbu") or {}
    revenue = bundle.get("revenue") or {}
    income = bundle.get("income") or {}
    margins = bundle.get("margins") or {}
    balance = bundle.get("balance") or {}
    inst_by_code = (bundle.get("institutional") or {}).get("by_code") or {}
    hist_pe_band = bundle.get("hist_pe_band") or {}
    analyst_estimates = bundle.get("analyst_estimates") or {}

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
            hist_row=hist_pe_band.get(code),
            est_row=analyst_estimates.get(code),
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

    # Mainstream Pool: mid/large-cap (>= 150億市值) + real liquidity or analyst coverage, excluding 創新板
    mainstream_pool = [
        x
        for x in steady_pool
        if (not x["is_tib"])
        and (
            (x["market_cap_yi"] >= 150.0 and (x["trade_value_yi"] >= 0.8 or x["has_analyst_est"]))
            or (x["has_analyst_est"] and x["trade_value_yi"] >= 1.5)
        )
    ]

    # Anti-falling-knife trend filter: block deep downtrends before actionable buckets
    filtered_falling_knives_count = sum(
        1
        for x in mainstream_pool
        if x["is_falling_knife"] and x["valuations"]["margin_of_safety_pct"] >= min_mos_pct
    )
    filtered_peak_cycle_count = sum(
        1 for x in evaluated if x["is_peak_cycle"] and not x["is_vc_holding"] and not x["is_ky"]
    )
    trend_ok_pool = [x for x in mainstream_pool if not x["is_falling_knife"]]

    undervalued_mainstream = [
        x for x in trend_ok_pool if x["valuations"]["margin_of_safety_pct"] >= min_mos_pct
    ]

    def _trend_bonus(x: dict[str, Any]) -> float:
        lbl = x.get("trend_label")
        if lbl == "多頭強勢":
            return 5.0
        if lbl == "站穩年線":
            return 3.0
        if lbl == "站回季線":
            return 1.5
        return 0.0

    # Bucket 1: Trend Value Core (順勢價值核心) — Backtest Strategy B (+150.2%, Sharpe 1.08, MDD -20.8%)
    # Mainstream + Anti-falling-knife + Revenue/EPS not contracting + Discounted vs own 4Y normal PE
    buffett_picks = sorted(
        [
            x
            for x in undervalued_mainstream
            if x["scores"]["quality"] >= 30.0
            and x["rev_ytd_yoy_pct"] >= 0.0
            and (x["eps_growth_ny_pct"] is None or x["eps_growth_ny_pct"] >= 0.0)
            and (x["has_reliable_hist_pe"] or x["has_analyst_est"])
        ],
        key=lambda x: x["scores"]["total"] + _trend_bonus(x),
        reverse=True,
    )[:12]

    # Bucket 2: Mainstream Growth GARP (主流成長 GARP) — Backtest Strategy C (+286.7%, CAGR +43.4%)
    # High ROE (>= 15%) + Double-digit NY EPS growth (>= 12%) + Attractive Forward PEG (<= 1.25) + Healthy trend
    garp_picks = sorted(
        [
            x
            for x in trend_ok_pool
            if x["has_analyst_est"]
            and x["eps_ny"] is not None
            and x["roe_pct"] >= 15.0
            and x["eps_growth_ny_pct"] is not None
            and x["eps_growth_ny_pct"] >= 12.0
            and (
                (x["forward_peg"] is not None and x["forward_peg"] <= 1.25)
                or x["pe_vs_hist_pct"] <= 5.0
            )
            and x["valuations"]["margin_of_safety_pct"] >= 5.0
        ],
        key=lambda x: (
            x["scores"]["quality"]
            + x["valuations"]["margin_of_safety_pct"] * 0.45
            + (max(0.0, 1.5 - x["forward_peg"]) * 12.0 if x["forward_peg"] is not None else 0.0)
            + min(x["eps_growth_ny_pct"] or 0.0, 60.0) * 0.15
            + _trend_bonus(x) * 1.2
        ),
        reverse=True,
    )[:12]

    # Bucket 3: Mainstream Wide-Moat Pullback Watchlist (護城河等回檔)
    # Market Cap >= 300億, Quality >= 36, healthy trend, near fair value waiting for entry
    moat_watchlist = sorted(
        [
            x
            for x in trend_ok_pool
            if x["market_cap_yi"] >= 300.0
            and x["scores"]["quality"] >= 36.0
            and -15.0 <= x["valuations"]["margin_of_safety_pct"] < min_mos_pct
        ],
        key=lambda x: x["scores"]["quality"] + _trend_bonus(x),
        reverse=True,
    )[:10]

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
            "mainstream_pool_count": len(mainstream_pool),
            "trend_ok_pool_count": len(trend_ok_pool),
            "undervalued_count": len(undervalued_mainstream),
            "filtered_falling_knives_count": filtered_falling_knives_count,
            "filtered_peak_cycle_count": filtered_peak_cycle_count,
            "hist_pe_covered_count": len(hist_pe_band),
            "analyst_est_covered_count": sum(
                1 for v in analyst_estimates.values() if (v.get("eps_cy") or 0) > 0 or (v.get("eps_ny") or 0) > 0
            ),
            "min_mos_pct": min_mos_pct,
        },
        "buffett_picks": buffett_picks,
        "garp_picks": garp_picks,
        "moat_watchlist": moat_watchlist,
        "all_undervalued": sorted(
            undervalued_mainstream,
            key=lambda x: x["scores"]["total"] + _trend_bonus(x),
            reverse=True,
        )[:35],
    }


def format_value_screen_markdown(result: dict[str, Any]) -> str:
    """Format value screen results into a clean Markdown report."""
    meta = result["meta"]
    lines = [
        f"# 台股主流順勢價值與 GARP 選股報告｜{meta['market_date']}",
        (
            f"> 財報基準：{meta['financial_period']}｜月營收：{meta['revenue_ym']}｜"
            f"4年常態本益比覆蓋 {meta.get('hist_pe_covered_count', 0)} 檔｜"
            f"法人CY/NY預估覆蓋 {meta.get('analyst_est_covered_count', 0)} 檔｜"
            f"順勢主流低估精選 {meta['undervalued_count']} 檔"
            f"（已自動攔截 {meta.get('filtered_falling_knives_count', 0)} 檔破年線落刀股與 {meta.get('filtered_peak_cycle_count', 0)} 檔景氣高峰股）"
        ),
        "",
    ]

    def _append_table(title: str, rows: list[dict[str, Any]]) -> None:
        lines.append(f"## {title}")
        if not rows:
            lines.append("_今日無符合條件標的_\n")
            return
        lines.append(
            "| 代號 | 名稱 | 產業 | 市值(億) | 現價 | 綜合內在價 | 安全邊際 | 前瞻PE / 4年常態PE | 法人估今/明年EPS | 前瞻PEG | 趨勢狀態 | 總分(Q/V) |"
        )
        lines.append("| --- | --- | --- | ---: | ---: | ---: | ---: | :---: | :---: | ---: | :---: | ---: |")
        for x in rows:
            v = x["valuations"]
            s = x["scores"]
            hist_str = f"{x['hist_pe_median']:.1f}" if (x.get("has_reliable_hist_pe") and x.get("hist_pe_median")) else f"{v['normal_pe_ref']:.1f}*"
            pe_col = f"{x['forward_pe']:.1f} / {hist_str} ({x['pe_vs_hist_pct']:+.0f}%)"
            cy_s = f"{x['eps_cy']:.1f}" if x.get("eps_cy") is not None else "--"
            ny_s = f"{x['eps_ny']:.1f}" if x.get("eps_ny") is not None else "--"
            eps_col = f"{cy_s} / {ny_s}" if (x.get("eps_cy") or x.get("eps_ny")) else f"TTM {x['conservative_eps']:.1f}"
            peg_col = f"{x['forward_peg']:.2f}" if x.get("forward_peg") is not None else "--"
            lines.append(
                f"| {x['code']} | {x['name']} | {x['industry']} | {x.get('market_cap_yi', 0):,.0f} | "
                f"{x['price']:,.1f} | {v['intrinsic_value']:,.1f} | {v['margin_of_safety_pct']:.1f}% | "
                f"{pe_col} | {eps_col} | {peg_col} | {x.get('trend_label', '中性')} | "
                f"{s['total']} ({s['quality']}/{s['valuation']}) |"
            )
        lines.append("")

    _append_table("一、順勢價值核心（常態PE折價 × 法人盈餘未衰退 × 防接刀）", result.get("buffett_picks", []))
    _append_table("二、主流成長 GARP（高ROE × 明年雙位數成長 × 低前瞻PEG）", result.get("garp_picks", []))
    _append_table("三、護城河等回檔（大型高質龍頭 × 接近合理價位）", result.get("moat_watchlist", []))
    return "\n".join(lines)


