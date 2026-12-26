"""Institutional Chip & Money-Flow Stock Screener + Value × Smart-Money Confluence Engine."""
from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.fetchers.chips_history import fetch_stock_margin_all, fetch_t86_multi_day
from app.fetchers.fundamentals import fetch_fundamentals_bundle
from app.services.value_screener import evaluate_stock_value


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


MAINSTREAM_TOP_N = 150
MAINSTREAM_MIN_TURNOVER_YI = 3.0


def _count_streak(daily_values: list[int]) -> int:
    """Count consecutive positive buying days starting from the newest day (index 0)."""
    streak = 0
    for val in daily_values:
        if val > 0:
            streak += 1
        else:
            break
    return streak


def _count_sell_streak(daily_values: list[int]) -> int:
    """Count consecutive negative selling days starting from the newest day (index 0)."""
    streak = 0
    for val in daily_values:
        if val < 0:
            streak += 1
        else:
            break
    return streak


def score_stock_chips(
    code: str,
    quote: dict[str, Any],
    daily_flows: list[dict[str, int]],
    margin_row: dict[str, Any] | None,
    industry: str = "其他",
    value_eval: dict[str, Any] | None = None,
    turnover_rank: int | None = None,
) -> dict[str, Any] | None:
    """Compute 5-day institutional money flow, streaks, turnover rank, margin cleanliness, and chip score."""
    if not (len(code) == 4 and code.isdigit() and not code.startswith("00")):
        return None

    price = float(quote.get("close") or 0.0)
    volume_lots = int(quote.get("volume_lots") or 0)
    trade_value_yi = float(quote.get("trade_value_yi") or 0.0)
    if price <= 0 or (volume_lots < 250 and trade_value_yi < 0.2):
        return None
    if not daily_flows:
        return None

    f_series = [d["f"] for d in daily_flows]
    t_series = [d["t"] for d in daily_flows]
    d_series = [d["d"] for d in daily_flows]
    tot_series = [d["tot"] for d in daily_flows]

    f_1d, t_1d, d_1d, tot_1d = f_series[0], t_series[0], d_series[0], tot_series[0]
    f_5d = sum(f_series)
    t_5d = sum(t_series)
    d_5d = sum(d_series)
    tot_5d = sum(tot_series)

    # Estimated money flow in 億元 (1 lot = 1,000 shares; 1億 = 100,000,000 => lots * price / 100,000)
    f_5d_yi = round(f_5d * price / 1e5, 2)
    t_5d_yi = round(t_5d * price / 1e5, 2)
    tot_5d_yi = round(tot_5d * price / 1e5, 2)
    tot_1d_yi = round(tot_1d * price / 1e5, 2)

    f_streak = _count_streak(f_series)
    t_streak = _count_streak(t_series)
    tot_streak = _count_streak(tot_series)
    f_sell_streak = _count_sell_streak(f_series)
    t_sell_streak = _count_sell_streak(t_series)
    tot_sell_streak = _count_sell_streak(tot_series)

    # Institutional dominance: % of today's volume absorbed by net institutional buying
    inst_dom_1d_pct = round(tot_1d / volume_lots * 100.0, 1) if volume_lots > 0 else 0.0

    # Margin / Short structure
    m = margin_row or {}
    margin_diff = int(m.get("margin_diff") or 0)
    margin_balance = int(m.get("margin_balance") or 0)
    margin_usage = float(m.get("margin_usage_pct") or 0.0)
    short_diff = int(m.get("short_diff") or 0)
    short_balance = int(m.get("short_balance") or 0)
    sm_ratio = float(m.get("short_margin_ratio_pct") or 0.0)

    # --- 100-Point Chip & Money-Flow Score (Mainstream Liquidity Weighted) ---
    # 1. 5-Day Institutional Net Inflow Value & Lots (30 pts)
    s_inflow_val = _clamp(tot_5d_yi / 10.0, 0.0, 1.0) * 22.0
    s_inflow_lots = _clamp(tot_5d / 4000.0, 0.0, 1.0) * 8.0
    score_inflow = s_inflow_val + s_inflow_lots

    # 2. Streak Continuity (22 pts)
    score_streak = (
        _clamp(tot_streak / 5.0, 0.0, 1.0) * 10.0
        + _clamp(t_streak / 4.0, 0.0, 1.0) * 7.0
        + _clamp(f_streak / 4.0, 0.0, 1.0) * 5.0
    )

    # 3. Foreign + Trust Consensus (15 pts)
    both_buy_5d = f_5d > 0 and t_5d > 0
    both_buy_1d = f_1d > 0 and t_1d > 0
    score_consensus = 0.0
    if both_buy_5d:
        score_consensus += 9.0
        if f_5d_yi >= 0.5 and t_5d_yi >= 0.3:
            score_consensus += 3.0
    if both_buy_1d:
        score_consensus += 3.0
    elif f_1d < -500 or t_1d < -300:
        score_consensus = max(0.0, score_consensus - 4.0)

    # 4. Mainstream Liquidity & Turnover Standing (10 pts)
    if turnover_rank is not None and turnover_rank > 0:
        s_rank = _clamp((160.0 - turnover_rank) / 140.0, 0.0, 1.0) * 6.0
    else:
        s_rank = _clamp(trade_value_yi / 15.0, 0.0, 1.0) * 6.0
    s_tv = _clamp(trade_value_yi / 20.0, 0.0, 1.0) * 4.0
    score_liquidity = s_rank + s_tv

    # 5. Today's Absorption Dominance (10 pts; dampened so thin small-caps don't dominate)
    score_dom = _clamp(inst_dom_1d_pct / 25.0, 0.0, 1.0) * 10.0 if tot_1d > 0 else 0.0

    # 6. Margin Cleanliness: Smart Money Buying + Retail Selling (13 pts)
    score_margin = 5.0
    if tot_5d > 0 and margin_diff < 0:
        score_margin += 4.5
    elif margin_diff > 0 and tot_1d > 0 and margin_diff > tot_1d:
        score_margin -= 3.0
    if margin_usage <= 15.0:
        score_margin += 1.5
    elif margin_usage >= 45.0:
        score_margin -= 2.0
    if sm_ratio >= 15.0 and tot_5d > 0:
        score_margin += 2.0
    score_margin = _clamp(score_margin, 0.0, 13.0)

    chip_score = round(
        score_inflow + score_streak + score_consensus + score_liquidity + score_dom + score_margin,
        1,
    )

    # Signals & tags
    signals: list[str] = []
    if tot_5d < 0 and tot_1d < 0:
        if f_5d < 0 and t_5d < 0:
            signals.append("土洋同賣")
        if tot_sell_streak >= 3:
            signals.append(f"連賣{tot_sell_streak}日")
        if tot_5d_yi <= -5.0:
            signals.append("主力撤退")
        if margin_diff > 100:
            signals.append("法人賣＋融資增")
    else:
        if both_buy_5d and f_1d >= 0 and t_1d >= 0:
            signals.append("土洋合擊")
        if t_streak >= 3:
            signals.append(f"投信連買{t_streak}日")
        if f_streak >= 3:
            signals.append(f"外資連買{f_streak}日")
        if tot_5d > 0 and margin_diff < -30:
            signals.append("法人買＋融資減")
        if inst_dom_1d_pct >= 15.0:
            signals.append(f"主力吸籌{inst_dom_1d_pct:.0f}%")
        if sm_ratio >= 15.0 and tot_5d > 0:
            signals.append(f"券資比{sm_ratio:.0f}%")

    # Value × Chip Double Confluence Integration
    val_summary = None
    confluence_score = None
    if value_eval:
        v_score = value_eval["scores"]["total"]
        mos = value_eval["valuations"]["margin_of_safety_pct"]
        # Confluence combines 55% fundamental value + 45% smart-money chip flow
        confluence_score = round(0.55 * v_score + 0.45 * chip_score, 1)
        val_summary = {
            "intrinsic_value": value_eval["valuations"]["intrinsic_value"],
            "margin_of_safety_pct": mos,
            "pe": value_eval["pe"],
            "pb": value_eval["pb"],
            "roe_pct": value_eval["roe_pct"],
            "dividend_yield": value_eval["dividend_yield"],
            "rev_ytd_yoy_pct": value_eval["rev_ytd_yoy_pct"],
            "value_score": v_score,
            "quality_score": value_eval["scores"]["quality"],
            "is_peak_cycle": value_eval["is_peak_cycle"],
            "is_vc_holding": value_eval["is_vc_holding"],
            "is_ky": value_eval["is_ky"],
            "is_falling_knife": bool(value_eval.get("is_falling_knife", False)),
            "trend_label": value_eval.get("trend_label", "中性"),
        }

    is_mainstream = (
        trade_value_yi >= MAINSTREAM_MIN_TURNOVER_YI
        and (turnover_rank is None or turnover_rank <= MAINSTREAM_TOP_N)
    )

    return {
        "code": code,
        "name": quote.get("name") or code,
        "market": str(quote.get("market") or "TWSE"),
        "industry": industry,
        "price": round(price, 2),
        "change_pct": round(float(quote.get("change_pct") or 0.0), 2),
        "volume_lots": volume_lots,
        "trade_value_yi": round(trade_value_yi, 2),
        "turnover_rank": turnover_rank,
        "is_mainstream": is_mainstream,
        "foreign_1d_lots": f_1d,
        "trust_1d_lots": t_1d,
        "dealer_1d_lots": d_1d,
        "total_1d_lots": tot_1d,
        "total_1d_yi": tot_1d_yi,
        "foreign_5d_lots": f_5d,
        "foreign_5d_yi": f_5d_yi,
        "trust_5d_lots": t_5d,
        "trust_5d_yi": t_5d_yi,
        "total_5d_lots": tot_5d,
        "total_5d_yi": tot_5d_yi,
        "foreign_streak": f_streak,
        "trust_streak": t_streak,
        "total_streak": tot_streak,
        "foreign_sell_streak": f_sell_streak,
        "trust_sell_streak": t_sell_streak,
        "total_sell_streak": tot_sell_streak,
        "inst_dom_1d_pct": inst_dom_1d_pct,
        "margin_balance": margin_balance,
        "margin_diff": margin_diff,
        "margin_usage_pct": margin_usage,
        "short_balance": short_balance,
        "short_diff": short_diff,
        "short_margin_ratio_pct": sm_ratio,
        "chip_score": chip_score,
        "confluence_score": confluence_score,
        "value": val_summary,
        "signals": signals[:4],
    }


def run_chip_moneyflow_screen(force_refresh: bool = False) -> dict[str, Any]:
    """Run full-market 5-day chip money-flow screen filtered to Top-150 mainstream liquidity stocks."""
    with ThreadPoolExecutor(max_workers=3) as pool:
        f_fund = pool.submit(fetch_fundamentals_bundle, force_refresh)
        f_t86 = pool.submit(fetch_t86_multi_day, 5, force_refresh)
        f_margn = pool.submit(fetch_stock_margin_all, force_refresh)

        fund_bundle = f_fund.result()
        t86_sessions = f_t86.result()
        margin_bundle = f_margn.result()

    stocks = fund_bundle.get("stocks") or {}
    bwibbu = fund_bundle.get("bwibbu") or {}
    revenue = fund_bundle.get("revenue") or {}
    income = fund_bundle.get("income") or {}
    margins = fund_bundle.get("margins") or {}
    balance = fund_bundle.get("balance") or {}
    hist_pe_band = fund_bundle.get("hist_pe_band") or {}
    analyst_estimates = fund_bundle.get("analyst_estimates") or {}
    margin_by_code = margin_bundle.get("by_code") or {}
    latest_inst = t86_sessions[0]["by_code"] if t86_sessions else {}

    # Compute full-market regular-stock turnover rank (1 = highest daily trade value in 億元)
    regular_by_tv = sorted(
        [
            (code, float(q.get("trade_value_yi") or 0.0))
            for code, q in stocks.items()
            if len(code) == 4 and code.isdigit() and not code.startswith("00")
        ],
        key=lambda x: x[1],
        reverse=True,
    )
    turnover_rank_map = {code: idx + 1 for idx, (code, _) in enumerate(regular_by_tv)}
    rank_cutoff_yi = (
        round(regular_by_tv[MAINSTREAM_TOP_N - 1][1], 2)
        if len(regular_by_tv) >= MAINSTREAM_TOP_N
        else MAINSTREAM_MIN_TURNOVER_YI
    )

    # Track 5-day institutional money flow by TWSE industry (in 億元) across all regular stocks
    sector_flow: dict[str, dict[str, float]] = defaultdict(
        lambda: {"foreign_5d_yi": 0.0, "trust_5d_yi": 0.0, "total_5d_yi": 0.0, "total_1d_yi": 0.0}
    )

    evaluated: list[dict[str, Any]] = []
    for code, quote in stocks.items():
        if not (len(code) == 4 and code.isdigit() and not code.startswith("00")):
            continue
        industry = (
            (revenue.get(code) or {}).get("industry")
            or (income.get(code) or {}).get("industry")
            or "其他"
        )
        daily_flows = [
            s["by_code"].get(code, {"f": 0, "t": 0, "d": 0, "tot": 0})
            for s in t86_sessions
        ]
        price = float(quote.get("close") or 0.0)
        if price > 0 and daily_flows:
            f5_yi = sum(d["f"] for d in daily_flows) * price / 1e5
            t5_yi = sum(d["t"] for d in daily_flows) * price / 1e5
            tot5_yi = sum(d["tot"] for d in daily_flows) * price / 1e5
            tot1_yi = daily_flows[0]["tot"] * price / 1e5
            sector_flow[industry]["foreign_5d_yi"] += f5_yi
            sector_flow[industry]["trust_5d_yi"] += t5_yi
            sector_flow[industry]["total_5d_yi"] += tot5_yi
            sector_flow[industry]["total_1d_yi"] += tot1_yi

        # Cross-link with our Value Investing Engine
        val_eval = None
        if code in bwibbu and code in income:
            inst_row_latest = latest_inst.get(code, {})
            val_eval = evaluate_stock_value(
                code=code,
                quote=quote,
                val_row=bwibbu.get(code, {}),
                rev_row=revenue.get(code, {}),
                inc_row=income.get(code, {}),
                margin_row=margins.get(code, {}),
                bal_row=balance.get(code, {}),
                inst_row={
                    "foreign_lots": inst_row_latest.get("f", 0),
                    "trust_lots": inst_row_latest.get("t", 0),
                    "total_lots": inst_row_latest.get("tot", 0),
                },
                hist_row=hist_pe_band.get(code),
                est_row=analyst_estimates.get(code),
            )

        item = score_stock_chips(
            code=code,
            quote=quote,
            daily_flows=daily_flows,
            margin_row=margin_by_code.get(code),
            industry=industry,
            value_eval=val_eval,
            turnover_rank=turnover_rank_map.get(code),
        )
        if item:
            evaluated.append(item)

    mainstream = [x for x in evaluated if x["is_mainstream"]]

    # Sector 5-day money flow summary (Top 8 inflows & Top 6 outflows)
    sector_list = [
        {
            "industry": ind,
            "foreign_5d_yi": round(v["foreign_5d_yi"], 2),
            "trust_5d_yi": round(v["trust_5d_yi"], 2),
            "total_5d_yi": round(v["total_5d_yi"], 2),
            "total_1d_yi": round(v["total_1d_yi"], 2),
        }
        for ind, v in sector_flow.items()
        if ind and ind != "其他"
    ]
    sector_list.sort(key=lambda x: x["total_5d_yi"], reverse=True)

    # Bucket 1: Value × Smart Money Double Confluence (Mainstream Top-150 + Undervalued + 5D Inst Inflow)
    value_chip_confluence = sorted(
        [
            x
            for x in mainstream
            if x["value"] is not None
            and not x["value"]["is_peak_cycle"]
            and not x["value"]["is_vc_holding"]
            and not x["value"]["is_ky"]
            and not x["value"].get("is_falling_knife", False)
            and x["value"]["margin_of_safety_pct"] >= 0.0
            and x["total_5d_lots"] > 0
            and x["total_5d_yi"] >= 0.5
        ],
        key=lambda x: x["confluence_score"] or 0.0,
        reverse=True,
    )[:15]

    # Bucket 2: Foreign + Trust 5-Day Co-Buy (主流土洋合擊)
    both_buy_5d = sorted(
        [
            x
            for x in mainstream
            if x["foreign_5d_lots"] >= 200
            and x["trust_5d_lots"] >= 100
            and x["total_1d_lots"] >= 0
            and x["total_5d_yi"] >= 1.0
        ],
        key=lambda x: (x["chip_score"], x["total_5d_yi"]),
        reverse=True,
    )[:12]

    # Bucket 3: Investment Trust Consecutive Buying (主流投信連買認養)
    trust_streak_picks = sorted(
        [
            x
            for x in mainstream
            if x["trust_streak"] >= 3
            and x["trust_5d_lots"] >= 200
            and x["trust_5d_yi"] >= 0.5
            and x["total_5d_yi"] > 0
        ],
        key=lambda x: (x["trust_streak"], x["trust_5d_yi"]),
        reverse=True,
    )[:12]

    # Bucket 4: Foreign 5-Day Heavy Money Inflow (主流外資大額流入)
    foreign_inflow_5d = sorted(
        [
            x
            for x in mainstream
            if x["foreign_5d_yi"] >= 3.0 and x["foreign_1d_lots"] >= 0 and x["total_5d_yi"] > 0
        ],
        key=lambda x: x["foreign_5d_yi"],
        reverse=True,
    )[:12]

    # Bucket 5: Institutional Heavy Outflow / Retreat Warning (主流主力撤退避雷)
    inst_outflow_5d = sorted(
        [
            x
            for x in mainstream
            if x["total_5d_yi"] <= -3.0
            and x["total_1d_lots"] < 0
            and (
                (x["foreign_5d_lots"] < 0 and x["trust_5d_lots"] < 0)
                or x["total_sell_streak"] >= 3
            )
        ],
        key=lambda x: x["total_5d_yi"],
    )[:12]

    dates_used = [s["date"] for s in t86_sessions]
    return {
        "meta": {
            "latest_date": dates_used[0] if dates_used else "",
            "window_days": len(dates_used),
            "dates": dates_used,
            "margin_date": margin_bundle.get("date", ""),
            "scanned_stocks": len(evaluated),
            "mainstream_scanned": len(mainstream),
            "mainstream_top_n": MAINSTREAM_TOP_N,
            "mainstream_cutoff_yi": max(MAINSTREAM_MIN_TURNOVER_YI, rank_cutoff_yi),
            "confluence_count": len(value_chip_confluence),
            "outflow_count": len(inst_outflow_5d),
        },
        "sector_money_flow": {
            "inflow_top": sector_list[:8],
            "outflow_top": list(reversed(sector_list[-6:])) if len(sector_list) >= 6 else [],
        },
        "value_chip_confluence": value_chip_confluence,
        "both_buy_5d": both_buy_5d,
        "trust_streak_picks": trust_streak_picks,
        "foreign_inflow_5d": foreign_inflow_5d,
        "inst_outflow_5d": inst_outflow_5d,
    }


def format_chip_screen_markdown(result: dict[str, Any]) -> str:
    meta = result["meta"]
    lines = [
        f"# 台股主流籌碼資金流向與價值共振選股報告｜{meta['latest_date']}",
        (
            f"> 統計區間：近 {meta['window_days']} 個交易日（{' ~ '.join(reversed(meta['dates'])) if meta['dates'] else ''}）"
            f"｜限成交值前 {meta.get('mainstream_top_n', MAINSTREAM_TOP_N)} 大主流股（門檻 ≥ {meta.get('mainstream_cutoff_yi', MAINSTREAM_MIN_TURNOVER_YI):.1f} 億，共 {meta.get('mainstream_scanned', 0)} 檔）"
        ),
        "",
        "## 一、近 5 日產業籌碼資金流向（億元）",
        "| 淨流入前段產業 | 外資5日(億) | 投信5日(億) | 三大合計(億) |",
        "| --- | ---: | ---: | ---: |",
    ]
    for s in result["sector_money_flow"]["inflow_top"]:
        lines.append(
            f"| {s['industry']} | {s['foreign_5d_yi']:+,.1f} | {s['trust_5d_yi']:+,.1f} | **{s['total_5d_yi']:+,.1f}** |"
        )

    def _tbl(title: str, rows: list[dict[str, Any]], include_val: bool = False) -> None:
        lines.append("")
        lines.append(f"## {title}")
        if not rows:
            lines.append("_本期無符合條件標的_")
            return
        if include_val:
            lines.append("| 代號 | 名稱 | 產業 | 現價 | 成交值(排行) | 內在價(MoS) | 5日法人(億) | 融資變化 | 共振分 | 訊號 |")
            lines.append("| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |")
            for x in rows:
                v = x["value"] or {}
                rk = f"#{x['turnover_rank']}" if x.get("turnover_rank") else "-"
                lines.append(
                    f"| {x['code']} | {x['name']} | {x['industry']} | {x['price']:,.1f} | "
                    f"{x['trade_value_yi']:.1f}億 ({rk}) | "
                    f"{v.get('intrinsic_value', 0):,.1f} ({v.get('margin_of_safety_pct', 0):.1f}%) | "
                    f"{x['total_5d_yi']:+,.2f} | {x['margin_diff']:+,}張 | **{x['confluence_score']}** | {'、'.join(x['signals'])} |"
                )
        else:
            lines.append("| 代號 | 名稱 | 產業 | 現價 | 成交值(排行) | 漲跌幅 | 外資5日(億) | 投信5日(億) | 5日合計(億) | 融資變化 | 訊號 |")
            lines.append("| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |")
            for x in rows:
                rk = f"#{x['turnover_rank']}" if x.get("turnover_rank") else "-"
                lines.append(
                    f"| {x['code']} | {x['name']} | {x['industry']} | {x['price']:,.1f} | "
                    f"{x['trade_value_yi']:.1f}億 ({rk}) | {x['change_pct']:+.2f}% | "
                    f"{x['foreign_5d_yi']:+,.2f} | {x['trust_5d_yi']:+,.2f} | **{x['total_5d_yi']:+,.2f}** | "
                    f"{x['margin_diff']:+,}張 | {'、'.join(x['signals'])} |"
                )

    _tbl("二、價值 × 籌碼共振精選（主流前 150 大＋低估＋法人買超）", result["value_chip_confluence"], include_val=True)
    _tbl("三、土洋合擊（近 5 日外資與投信同步大買）", result["both_buy_5d"])
    _tbl("四、投信連買認養（連續買超 ≥ 3 日）", result["trust_streak_picks"])
    _tbl("五、外資 5 日大額資金淨流入前段", result["foreign_inflow_5d"])
    _tbl("六、主力撤退避雷（近 5 日法人大額賣超警戒）", result.get("inst_outflow_5d") or [])
    return "\n".join(lines) + "\n"
