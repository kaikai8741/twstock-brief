"""Core Taiwan stock briefing aggregation engine."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.config import load_settings
from app.fetchers.global_market import fetch_global_indicators
from app.fetchers.news import fetch_all_news
from app.fetchers.tpex import fetch_tpex_index, fetch_tpex_stocks
from app.fetchers.twse import (
    fetch_institutional_stocks,
    fetch_institutional_summary,
    fetch_margin_trading,
    fetch_mops_announcements,
    fetch_twse_all_stocks,
    fetch_twse_breadth_and_turnover,
    fetch_twse_history,
    fetch_twse_indices_and_sectors,
)
from app.services.ai_summary import generate_executive_summary
from app.storage import read_cache, read_stale_cache, write_cache

TAIPEI_TZ = ZoneInfo("Asia/Taipei")
RAW_CACHE_KEY = "market_raw_bundle"


def detect_default_mode(now: datetime | None = None) -> str:
    """Return 'premarket' before 13:30 Taipei time, 'postmarket' afterward."""
    dt = now or datetime.now(TAIPEI_TZ)
    if dt.weekday() < 5 and (dt.hour < 13 or (dt.hour == 13 and dt.minute < 30)):
        return "premarket"
    return "postmarket"


def _is_regular_stock(code: str) -> bool:
    """Filter standard 4-digit Taiwan equities (exclude 00xxx ETFs / warrants)."""
    return len(code) == 4 and code.isdigit() and not code.startswith("00")


def fetch_raw_market_bundle(force_refresh: bool = False, cache_ttl: int = 300) -> dict[str, Any]:
    """Fetch all upstream Taiwan & US market sources concurrently with graceful degradation."""
    if not force_refresh:
        cached = read_cache(RAW_CACHE_KEY, ttl_seconds=cache_ttl)
        if cached:
            cached["from_cache"] = True
            return cached

    stale = read_stale_cache(RAW_CACHE_KEY) or {}
    tasks = {
        "twse_indices": fetch_twse_indices_and_sectors,
        "twse_history": fetch_twse_history,
        "twse_breadth": fetch_twse_breadth_and_turnover,
        "twse_stocks": fetch_twse_all_stocks,
        "institutional_summary": fetch_institutional_summary,
        "institutional_stocks": fetch_institutional_stocks,
        "margin": fetch_margin_trading,
        "mops": fetch_mops_announcements,
        "tpex_index": fetch_tpex_index,
        "tpex_stocks": fetch_tpex_stocks,
        "news": fetch_all_news,
    }

    results: dict[str, Any] = {}
    errors: dict[str, str] = {}

    with ThreadPoolExecutor(max_workers=8) as pool:
        future_map = {pool.submit(fn): name for name, fn in tasks.items()}
        for fut in as_completed(future_map):
            name = future_map[fut]
            try:
                results[name] = fut.result()
            except Exception as exc:
                errors[name] = str(exc)
                # Fall back to stale data for that individual feed if available
                if name in stale:
                    results[name] = stale[name]
                else:
                    results[name] = {} if name not in ("twse_history", "mops") else []

    # Fetch global indicators after we know 2330 spot price so we can compute TSM ADR premium
    tsmc_spot = None
    twse_stocks = results.get("twse_stocks") or {}
    if "2330" in twse_stocks and twse_stocks["2330"].get("close", 0) > 0:
        tsmc_spot = twse_stocks["2330"]["close"]

    try:
        results["global_market"] = fetch_global_indicators(tsmc_tw_price=tsmc_spot)
    except Exception as exc:
        errors["global_market"] = str(exc)
        results["global_market"] = stale.get("global_market", {"indicators": [], "errors": [str(exc)]})

    now_dt = datetime.now(TAIPEI_TZ)
    bundle = {
        **results,
        "fetched_at": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "fetched_ts": int(now_dt.timestamp()),
        "source_errors": errors,
        "from_cache": False,
    }
    write_cache(RAW_CACHE_KEY, bundle)
    return bundle


def _build_movers(
    all_stocks: dict[str, dict[str, Any]],
    inst_by_code: dict[str, dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Compute limit-up/strongest, limit-down/weakest, and high-turnover/volume movers."""
    equities = [
        s
        for s in all_stocks.values()
        if _is_regular_stock(s["code"]) and s.get("close", 0) > 0 and s.get("volume_lots", 0) >= 300
    ]

    def enrich(s: dict[str, Any]) -> dict[str, Any]:
        inst = inst_by_code.get(s["code"], {})
        return {
            **s,
            "foreign_lots": inst.get("foreign_lots", 0),
            "trust_lots": inst.get("trust_lots", 0),
            "inst_total_lots": inst.get("total_lots", 0),
            "is_limit_up": s["change_pct"] >= 9.5,
            "is_limit_down": s["change_pct"] <= -9.5,
        }

    strong = sorted(equities, key=lambda x: (x["change_pct"], x["trade_value_yi"]), reverse=True)[:12]
    weak = sorted(equities, key=lambda x: (x["change_pct"], -x["trade_value_yi"]))[:12]

    # Hot / high-turnover & volume active stocks (trade value + volume activity)
    active = sorted(
        equities,
        key=lambda x: (x["trade_value_yi"], x["volume_lots"]),
        reverse=True,
    )[:12]

    volume_leaders = sorted(
        [s for s in all_stocks.values() if s.get("close", 0) > 0 and s.get("volume_lots", 0) > 0],
        key=lambda x: x["volume_lots"],
        reverse=True,
    )[:12]

    return {
        "strong": [enrich(s) for s in strong],
        "weak": [enrich(s) for s in weak],
        "hot_turnover": [enrich(s) for s in active],
        "volume_leaders": [enrich(s) for s in volume_leaders],
    }


def _build_chip_rankings(
    inst_by_code: dict[str, dict[str, Any]],
    all_stocks: dict[str, dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Build Foreign Buy/Sell Top 10, Trust Buy Top 10, and Foreign+Trust Co-Buy Top 10."""
    rows = list(inst_by_code.values())

    def enrich(row: dict[str, Any]) -> dict[str, Any]:
        q = all_stocks.get(row["code"], {})
        close = float(q.get("close") or 0.0)
        return {
            **row,
            "close": close,
            "change_pct": q.get("change_pct", 0.0),
            "volume_lots": q.get("volume_lots", 0),
            "trade_value_yi": q.get("trade_value_yi", 0.0),
            "foreign_yi": round(row["foreign_lots"] * close / 1e5, 2) if close > 0 else 0.0,
            "trust_yi": round(row["trust_lots"] * close / 1e5, 2) if close > 0 else 0.0,
            "total_yi": round(row["total_lots"] * close / 1e5, 2) if close > 0 else 0.0,
        }

    regular_rows = [r for r in rows if _is_regular_stock(r["code"])]

    def _val_key(row: dict[str, Any], field: str) -> float:
        close = float((all_stocks.get(row["code"]) or {}).get("close") or 0.0)
        return row[field] * close if close > 0 else float(row[field])

    foreign_buy = sorted(
        [r for r in regular_rows if r["foreign_lots"] > 0],
        key=lambda x: _val_key(x, "foreign_lots"),
        reverse=True,
    )[:10]
    foreign_sell = sorted(
        [r for r in regular_rows if r["foreign_lots"] < 0],
        key=lambda x: _val_key(x, "foreign_lots"),
    )[:10]
    trust_buy = sorted(
        [r for r in regular_rows if r["trust_lots"] > 0],
        key=lambda x: _val_key(x, "trust_lots"),
        reverse=True,
    )[:10]
    both_buy = sorted(
        [
            r
            for r in regular_rows
            if r["foreign_lots"] >= 200 and r["trust_lots"] >= 100
        ],
        key=lambda x: _val_key(x, "foreign_lots") + _val_key(x, "trust_lots") * 1.5,
        reverse=True,
    )[:10]

    return {
        "foreign_buy_top": [enrich(r) for r in foreign_buy],
        "foreign_sell_top": [enrich(r) for r in foreign_sell],
        "trust_buy_top": [enrich(r) for r in trust_buy],
        "both_buy_top": [enrich(r) for r in both_buy],
    }


def _build_watchlist_section(
    watchlist_cfg: list[dict[str, Any]],
    all_stocks: dict[str, dict[str, Any]],
    inst_by_code: dict[str, dict[str, Any]],
    all_news: list[dict[str, Any]],
    mops_list: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Enrich user watchlist with live quotes, institutional flows, matching news & MOPS alerts."""
    items: list[dict[str, Any]] = []
    for entry in watchlist_cfg:
        code = str(entry.get("code", "")).strip()
        if not code:
            continue
        q = all_stocks.get(code, {})
        inst = inst_by_code.get(code, {})
        name = q.get("name") or entry.get("name") or code

        matched_news = [
            n
            for n in all_news
            if code in n.get("related_codes", [])
            or code in n.get("title", "")
            or (len(name) >= 2 and name in n.get("title", ""))
        ][:3]

        matched_mops = [m for m in mops_list if m.get("code") == code][:3]

        items.append(
            {
                "code": code,
                "name": name,
                "note": entry.get("note", ""),
                "market": q.get("market", "TWSE"),
                "date": q.get("date", ""),
                "close": q.get("close", 0.0),
                "open": q.get("open", 0.0),
                "high": q.get("high", 0.0),
                "low": q.get("low", 0.0),
                "change": q.get("change", 0.0),
                "change_pct": q.get("change_pct", 0.0),
                "volume_lots": q.get("volume_lots", 0),
                "trade_value_yi": q.get("trade_value_yi", 0.0),
                "foreign_lots": inst.get("foreign_lots", 0),
                "trust_lots": inst.get("trust_lots", 0),
                "dealer_lots": inst.get("dealer_lots", 0),
                "inst_total_lots": inst.get("total_lots", 0),
                "news": matched_news,
                "announcements": matched_mops,
                "found": bool(q),
            }
        )
    return items


def build_daily_briefing(
    mode: str = "auto",
    force_refresh: bool = False,
    use_ai: bool = True,
) -> dict[str, Any]:
    """Build the complete structured Taiwan stock briefing payload."""
    settings = load_settings()
    resolved_mode = detect_default_mode() if mode == "auto" else mode
    if resolved_mode not in ("premarket", "postmarket"):
        resolved_mode = "postmarket"

    raw = fetch_raw_market_bundle(
        force_refresh=force_refresh,
        cache_ttl=int(settings.get("cache_ttl_seconds", 300)),
    )

    twse_indices = raw.get("twse_indices") or {}
    twse_history = raw.get("twse_history") or []
    twse_breadth = raw.get("twse_breadth") or {}
    twse_stocks = raw.get("twse_stocks") or {}
    tpex_index = raw.get("tpex_index") or {}
    tpex_stocks = raw.get("tpex_stocks") or {}
    inst_summary = raw.get("institutional_summary") or {}
    inst_stocks_payload = raw.get("institutional_stocks") or {}
    inst_by_code = inst_stocks_payload.get("by_code") or {}
    margin = raw.get("margin") or {}
    mops_list = raw.get("mops") or []
    news_data = raw.get("news") or {"tw_news": [], "us_news": [], "all_news": []}
    global_market = raw.get("global_market") or {"indicators": [], "tsm_adr_analysis": None}

    # Merge TWSE + TPEx into unified stock lookup
    all_stocks: dict[str, dict[str, Any]] = {}
    all_stocks.update(tpex_stocks)
    all_stocks.update(twse_stocks)

    # Calculate 5-day average turnover from FMTQIK history
    recent_5 = [x["trade_value_yi"] for x in twse_history[-5:] if x.get("trade_value_yi", 0) > 0]
    avg_5d_turnover = round(sum(recent_5) / len(recent_5), 2) if recent_5 else 0.0

    # Sectors top/bottom
    sectors_all = twse_indices.get("sectors") or []
    sectors_top = sectors_all[:6]
    sectors_bottom = list(reversed(sectors_all[-6:])) if len(sectors_all) >= 6 else []

    # Watchlist enrichment
    watchlist_cfg = settings.get("watchlist") or []
    watchlist_codes = {str(w.get("code", "")).strip() for w in watchlist_cfg}
    watchlist_names = {
        all_stocks.get(c, {}).get("name") or next((w.get("name", "") for w in watchlist_cfg if w.get("code") == c), "")
        for c in watchlist_codes
    }
    watchlist_names.discard("")

    all_news = news_data.get("all_news") or []
    for n in all_news:
        matched = [
            c
            for c in watchlist_codes
            if c in n.get("related_codes", []) or c in n.get("title", "")
        ]
        if not matched:
            for nm in watchlist_names:
                if len(nm) >= 2 and nm in n.get("title", ""):
                    matched.append(nm)
        n["is_watchlist"] = bool(matched)

    for m in mops_list:
        m["is_watchlist"] = m.get("code") in watchlist_codes

    watchlist_enriched = _build_watchlist_section(
        watchlist_cfg, all_stocks, inst_by_code, all_news, mops_list
    )

    chip_rankings = _build_chip_rankings(inst_by_code, all_stocks)
    movers = _build_movers(all_stocks, inst_by_code)

    trading_date = (
        twse_indices.get("date")
        or inst_summary.get("date")
        or twse_breadth.get("date")
        or datetime.now(TAIPEI_TZ).strftime("%Y-%m-%d")
    )

    briefing: dict[str, Any] = {
        "meta": {
            "mode": resolved_mode,
            "mode_label": "盤前早報" if resolved_mode == "premarket" else "盤後總整理",
            "trading_date": trading_date,
            "generated_at": datetime.now(TAIPEI_TZ).strftime("%Y-%m-%d %H:%M"),
            "fetched_at": raw.get("fetched_at", ""),
            "from_cache": raw.get("from_cache", False),
            "source_errors": raw.get("source_errors", {}),
            "stock_universe_count": len(all_stocks),
        },
        "market": {
            "taiex": twse_indices.get("taiex") or {},
            "taiex_history": twse_history,
            "tpex": tpex_index.get("latest") or {},
            "tpex_history": tpex_index.get("history") or [],
            "breadth": twse_breadth,
            "avg_5d_turnover_yi": avg_5d_turnover,
            "sectors": {
                "top": sectors_top,
                "bottom": sectors_bottom,
                "all": sectors_all,
            },
        },
        "chips": {
            "institutional": inst_summary,
            "margin": margin,
            **chip_rankings,
        },
        "movers": movers,
        "watchlist": watchlist_enriched,
        "global_market": global_market,
        "news": {
            "all_news": all_news,
            "tw_count": len(news_data.get("tw_news") or []),
            "us_count": len(news_data.get("us_news") or []),
            "watchlist_count": sum(1 for n in all_news if n.get("is_watchlist")),
        },
        "mops": mops_list,
    }

    briefing["summary"] = generate_executive_summary(
        briefing,
        ai_config=settings.get("ai") or {},
        mode=resolved_mode,
        allow_ai=use_ai,
    )
    return briefing


def search_stock_universe(query: str, limit: int = 12) -> list[dict[str, Any]]:
    """Fast autocomplete search across TWSE + TPEx stock codes and names."""
    q = query.strip().upper()
    if not q:
        return []
    raw = fetch_raw_market_bundle(force_refresh=False)
    all_stocks: dict[str, dict[str, Any]] = {}
    all_stocks.update(raw.get("tpex_stocks") or {})
    all_stocks.update(raw.get("twse_stocks") or {})

    exact_prefix: list[dict[str, Any]] = []
    partial: list[dict[str, Any]] = []
    for code, s in all_stocks.items():
        name = s.get("name", "")
        if code.startswith(q) or name.upper().startswith(q):
            exact_prefix.append(
                {
                    "code": code,
                    "name": name,
                    "market": s.get("market", "TWSE"),
                    "close": s.get("close", 0.0),
                    "change_pct": s.get("change_pct", 0.0),
                }
            )
        elif q in code or q in name.upper():
            partial.append(
                {
                    "code": code,
                    "name": name,
                    "market": s.get("market", "TWSE"),
                    "close": s.get("close", 0.0),
                    "change_pct": s.get("change_pct", 0.0),
                }
            )

    exact_prefix.sort(key=lambda x: (len(x["code"]), x["code"]))
    return (exact_prefix + partial)[:limit]
