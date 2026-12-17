"""US Stock Daily Briefing Engine (Pre-Market & Post-Market) + Formatters."""
from __future__ import annotations

import html
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.config import load_settings
from app.fetchers.us_market import (
    MEGA_TECH_SYMBOLS,
    US_INDICES,
    US_MACRO,
    US_SECTOR_ETFS,
    US_UNIVERSE,
    fetch_us_news,
    fetch_yahoo_quotes_batch,
    fetch_yahoo_sparklines,
)
from app.storage import read_cache, read_stale_cache, write_cache

NY_TZ = ZoneInfo("America/New_York")
TAIPEI_TZ = ZoneInfo("Asia/Taipei")
US_RAW_CACHE_KEY = "us_market_raw_bundle"


def detect_us_default_mode(now_ny: datetime | None = None) -> str:
    """Return 'premarket' before 16:00 ET on weekdays, 'postmarket' after close."""
    dt = now_ny or datetime.now(NY_TZ)
    if dt.weekday() < 5 and dt.hour < 16:
        return "premarket"
    return "postmarket"


def _s(val: float, unit: str = "") -> str:
    sign = "+" if val > 0 else ""
    return f"{sign}{val:,.2f}{unit}"


def fetch_us_raw_bundle(
    watchlist_symbols: list[str],
    force_refresh: bool = False,
    cache_ttl: int = 300,
) -> dict[str, Any]:
    if not force_refresh:
        cached = read_cache(US_RAW_CACHE_KEY, ttl_seconds=cache_ttl)
        if cached:
            # Make sure all current watchlist symbols exist in cached quotes
            qmap = cached.get("quotes") or {}
            missing = [s for s in watchlist_symbols if s not in qmap]
            if not missing:
                cached["from_cache"] = True
                return cached
            try:
                extra = fetch_yahoo_quotes_batch(missing)
                qmap.update(extra)
                cached["quotes"] = qmap
                write_cache(US_RAW_CACHE_KEY, cached)
            except Exception:
                pass
            cached["from_cache"] = True
            return cached

    stale = read_stale_cache(US_RAW_CACHE_KEY) or {}
    all_symbols = (
        [x["symbol"] for x in US_INDICES]
        + [x["symbol"] for x in US_MACRO]
        + [x["symbol"] for x in US_SECTOR_ETFS]
        + [x["symbol"] for x in US_UNIVERSE]
        + watchlist_symbols
    )
    index_symbols = [x["symbol"] for x in US_INDICES]

    errors: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        f_quotes = pool.submit(fetch_yahoo_quotes_batch, all_symbols)
        f_sparks = pool.submit(fetch_yahoo_sparklines, index_symbols)
        f_news = pool.submit(fetch_us_news)

        try:
            quotes = f_quotes.result()
        except Exception as exc:
            errors["quotes"] = str(exc)
            quotes = stale.get("quotes") or {}

        try:
            sparklines = f_sparks.result()
        except Exception as exc:
            errors["sparklines"] = str(exc)
            sparklines = stale.get("sparklines") or {}

        try:
            news = f_news.result()
        except Exception as exc:
            errors["news"] = str(exc)
            news = stale.get("news") or []

    now_ny = datetime.now(NY_TZ)
    now_tw = datetime.now(TAIPEI_TZ)
    bundle = {
        "quotes": quotes,
        "sparklines": sparklines,
        "news": news,
        "fetched_at_ny": now_ny.strftime("%Y-%m-%d %H:%M ET"),
        "fetched_at_tw": now_tw.strftime("%Y-%m-%d %H:%M"),
        "source_errors": errors,
        "from_cache": False,
    }
    write_cache(US_RAW_CACHE_KEY, bundle)
    return bundle


def _build_us_summary(briefing: dict[str, Any], mode: str) -> dict[str, Any]:
    indices = {x["short"]: x for x in briefing["market"]["indices"]}
    macro = {x["short"]: x for x in briefing["macro"]}
    sectors = briefing["market"]["sectors"]
    top_sec = sectors.get("top", [])[:3]
    bot_sec = sectors.get("bottom", [])[:3]
    wl = briefing.get("watchlist", [])
    mega = briefing["movers"].get("mega_tech", [])

    sp = indices.get("S&P 500", {})
    ndx = indices.get("NASDAQ", {})
    sox = indices.get("SOX", {})
    rut = indices.get("Russell 2000", {})
    tnx = macro.get("US10Y", {})
    vix = macro.get("VIX", {})
    dxy = macro.get("DXY", {})

    score = 0
    if sp.get("change_pct", 0) >= 0.4:
        score += 1
    elif sp.get("change_pct", 0) <= -0.4:
        score -= 1
    if ndx.get("change_pct", 0) >= 0.6 or sox.get("change_pct", 0) >= 1.2:
        score += 1
    elif ndx.get("change_pct", 0) <= -0.6 or sox.get("change_pct", 0) <= -1.2:
        score -= 1
    if vix.get("price", 15) >= 22:
        score -= 1

    sentiment = "偏多" if score >= 2 else "偏空" if score <= -2 else "震盪中性"

    bullets = [
        {
            "topic": "美股指數定調",
            "text": (
                f"標普 500 {sp.get('price', 0):,.2f}（{_s(sp.get('change_pct', 0), '%')}）、"
                f"那斯達克 {ndx.get('price', 0):,.2f}（{_s(ndx.get('change_pct', 0), '%')}）、"
                f"費城半導體 {sox.get('price', 0):,.2f}（{_s(sox.get('change_pct', 0), '%')}）、"
                f"羅素 2000 {_s(rut.get('change_pct', 0), '%')}。"
            ),
        },
        {
            "topic": "債息與宏觀風向",
            "text": (
                f"美國 10 年期公債殖利率 {tnx.get('price', 0):.2f}%（{_s(tnx.get('change', 0))}）、"
                f"美元指數 {dxy.get('price', 0):.2f}（{_s(dxy.get('change_pct', 0), '%')}）、"
                f"VIX 恐慌指數 {vix.get('price', 0):.2f}（{_s(vix.get('change_pct', 0), '%')}）。"
            ),
        },
        {
            "topic": "11 大類股輪動",
            "text": (
                "領漲類股："
                + "、".join(f"{s['name']}({_s(s['change_pct'], '%')})" for s in top_sec)
                + "；弱勢類股："
                + "、".join(f"{s['name']}({_s(s['change_pct'], '%')})" for s in bot_sec)
                + "。"
            )
            if top_sec and bot_sec
            else "類股 ETF 更新中。",
        },
    ]

    if mega:
        mega_sorted = sorted(mega, key=lambda x: abs(x["change_pct"]), reverse=True)[:4]
        bullets.append(
            {
                "topic": "科技巨頭焦點",
                "text": "波動前段："
                + "、".join(f"{m['symbol']} {m['price']:,.1f}({_s(m['change_pct'], '%')})" for m in mega_sorted)
                + "。",
            }
        )

    if wl:
        wl_sorted = sorted(wl, key=lambda x: abs(x.get("change_pct", 0)), reverse=True)[:3]
        bullets.append(
            {
                "topic": "美股自選雷達",
                "text": "異動焦點："
                + "、".join(f"{w['code']} {w['price']:,.2f}({_s(w['change_pct'], '%')})" for w in wl_sorted if w.get("found"))
                + "。",
            }
        )

    if mode == "premarket":
        headline = (
            f"美股盤前定調【{sentiment}】：S&P 500 {_s(sp.get('change_pct', 0), '%')}、"
            f"費半 {_s(sox.get('change_pct', 0), '%')}、10Y 美債 {tnx.get('price', 0):.2f}%"
        )
        checklist = [
            "開盤前先看 10 年期美債殖利率與美元指數方向，判讀成長股估值壓力。",
            "留意 11 大類股 ETF 開盤資金流向：科技/半導體（XLK）與防禦（XLV/XLP）強弱對比。",
            "掃描下方美股價值選股雷達，觀察優質藍籌是否出現拉回安全邊際。",
        ]
    else:
        headline = (
            f"美股盤後定調【{sentiment}】：S&P 500 收 {sp.get('price', 0):,.1f}（{_s(sp.get('change_pct', 0), '%')}）、"
            f"NASDAQ {_s(ndx.get('change_pct', 0), '%')}、SOX {_s(sox.get('change_pct', 0), '%')}"
        )
        checklist = [
            "確認大盤漲跌是否由少數權值撐盤，比對羅素 2000 與 S&P 500 強弱差。",
            "檢查異常放量股（成交量 > 3 個月均量 1.3 倍），提早發現機構換手訊號。",
            "比對 TSM ADR 與半導體族群收盤表現，預判明日台股開盤風向。",
        ]

    return {
        "source": "rule_engine",
        "source_label": "美股結構化智慧分析引擎（免費內建）",
        "mode": mode,
        "sentiment": sentiment,
        "headline": headline,
        "bullets": bullets,
        "checklist": checklist,
    }


def build_us_daily_briefing(mode: str = "auto", force_refresh: bool = False) -> dict[str, Any]:
    settings = load_settings()
    resolved_mode = detect_us_default_mode() if mode == "auto" else mode
    if resolved_mode not in ("premarket", "postmarket"):
        resolved_mode = "postmarket"

    wl_cfg = settings.get("us_watchlist") or []
    wl_symbols = [str(w.get("code", "")).strip().upper() for w in wl_cfg if w.get("code")]

    raw = fetch_us_raw_bundle(
        watchlist_symbols=wl_symbols,
        force_refresh=force_refresh,
        cache_ttl=int(settings.get("cache_ttl_seconds", 300)),
    )
    quotes = raw.get("quotes") or {}
    sparklines = raw.get("sparklines") or {}
    news_list = raw.get("news") or []

    # 1. Indices
    indices = []
    trading_date = datetime.now(NY_TZ).strftime("%Y-%m-%d")
    for spec in US_INDICES:
        q = quotes.get(spec["symbol"], {})
        if q.get("market_time"):
            trading_date = datetime.fromtimestamp(q["market_time"], tz=NY_TZ).strftime("%Y-%m-%d")
        indices.append(
            {
                "symbol": spec["symbol"],
                "short": spec["short"],
                "label": spec["label"],
                "price": q.get("price", 0.0),
                "change": q.get("change", 0.0),
                "change_pct": q.get("change_pct", 0.0),
                "sparkline": sparklines.get(spec["symbol"], []),
            }
        )

    # 2. Macro indicators
    macro = []
    for spec in US_MACRO:
        q = quotes.get(spec["symbol"], {})
        macro.append(
            {
                "symbol": spec["symbol"],
                "short": spec["short"],
                "label": spec["label"],
                "unit": spec["unit"],
                "category": spec["category"],
                "price": q.get("price", 0.0),
                "change": q.get("change", 0.0),
                "change_pct": q.get("change_pct", 0.0),
            }
        )

    # 3. 11 SPDR Sector ETFs
    sectors_all = []
    for spec in US_SECTOR_ETFS:
        q = quotes.get(spec["symbol"], {})
        sectors_all.append(
            {
                "symbol": spec["symbol"],
                "name": spec["name"],
                "en": spec["en"],
                "price": q.get("price", 0.0),
                "change_pct": q.get("change_pct", 0.0),
            }
        )
    sectors_all.sort(key=lambda x: x["change_pct"], reverse=True)

    # 4. Movers from US_UNIVERSE
    uni_quotes = [quotes[x["symbol"]] for x in US_UNIVERSE if x["symbol"] in quotes and quotes[x["symbol"]].get("price", 0) > 0]
    strong = sorted(uni_quotes, key=lambda x: x["change_pct"], reverse=True)[:10]
    weak = sorted(uni_quotes, key=lambda x: x["change_pct"])[:10]
    unusual_vol = sorted(
        [x for x in uni_quotes if x.get("volume_ratio", 0) >= 1.15],
        key=lambda x: x["volume_ratio"],
        reverse=True,
    )[:10]
    if not unusual_vol:
        unusual_vol = sorted(uni_quotes, key=lambda x: x.get("volume_ratio", 0), reverse=True)[:10]
    mega_tech = [quotes[s] for s in MEGA_TECH_SYMBOLS if s in quotes]

    # 5. News matching US watchlist
    wl_set = set(wl_symbols)
    wl_name_keywords = {
        "NVDA": ("輝達", "NVIDIA", "NVDA"),
        "AAPL": ("蘋果", "Apple", "AAPL"),
        "MSFT": ("微軟", "Microsoft", "MSFT"),
        "GOOGL": ("Alphabet", "Google", "谷歌", "GOOGL"),
        "AMZN": ("亞馬遜", "Amazon", "AMZN"),
        "META": ("Meta", "META"),
        "TSLA": ("特斯拉", "Tesla", "TSLA"),
        "TSM": ("台積電", "TSMC", "TSM"),
        "AVGO": ("博通", "Broadcom", "AVGO"),
        "AMD": ("超微", "AMD"),
        "BRK-B": ("波克夏", "巴菲特", "Berkshire"),
    }
    enriched_news = []
    for n in news_list:
        title = n.get("title", "")
        summary = n.get("summary", "")
        blob = f"{title} {summary}".lower()
        matched = False
        for sym in wl_set:
            kws = wl_name_keywords.get(sym, (sym,))
            if any(k.lower() in blob for k in kws):
                matched = True
                break
        enriched_news.append({**n, "is_watchlist": matched})

    # 6. Watchlist enriched
    watchlist_out = []
    for entry in wl_cfg:
        sym = str(entry.get("code", "")).strip().upper()
        if not sym:
            continue
        q = quotes.get(sym, {})
        kws = wl_name_keywords.get(sym, (sym,))
        rel_news = [
            n
            for n in enriched_news
            if any(k.lower() in f"{n.get('title', '')} {n.get('summary', '')}".lower() for k in kws)
        ][:2]
        high_52 = q.get("high_52w", 0.0)
        low_52 = q.get("low_52w", 0.0)
        price = q.get("price", 0.0)
        pos_52w = (
            round((price - low_52) / (high_52 - low_52) * 100.0, 0)
            if (high_52 > low_52 and price > 0)
            else None
        )
        watchlist_out.append(
            {
                "code": sym,
                "name": q.get("name") or entry.get("name") or sym,
                "note": entry.get("note", ""),
                "sector": q.get("sector", "美股"),
                "price": price,
                "change": q.get("change", 0.0),
                "change_pct": q.get("change_pct", 0.0),
                "pe": q.get("pe", 0.0),
                "forward_pe": q.get("forward_pe", 0.0),
                "dividend_yield": q.get("dividend_yield", 0.0),
                "market_cap_b": q.get("market_cap_b", 0.0),
                "volume_ratio": q.get("volume_ratio", 0.0),
                "pos_52w": pos_52w,
                "news": rel_news,
                "found": bool(q and price > 0),
            }
        )

    briefing: dict[str, Any] = {
        "meta": {
            "market": "US",
            "mode": resolved_mode,
            "mode_label": "美股盤前早報" if resolved_mode == "premarket" else "美股盤後總整理",
            "trading_date": trading_date,
            "fetched_at_ny": raw.get("fetched_at_ny", ""),
            "fetched_at_tw": raw.get("fetched_at_tw", ""),
            "from_cache": raw.get("from_cache", False),
            "source_errors": raw.get("source_errors", {}),
            "universe_count": len(uni_quotes),
        },
        "market": {
            "indices": indices,
            "sectors": {
                "all": sectors_all,
                "top": sectors_all[:6],
                "bottom": list(reversed(sectors_all[-5:])),
            },
        },
        "macro": macro,
        "movers": {
            "mega_tech": mega_tech,
            "strong": strong,
            "weak": weak,
            "unusual_vol": unusual_vol,
        },
        "watchlist": watchlist_out,
        "news": {
            "all_news": enriched_news,
            "watchlist_count": sum(1 for n in enriched_news if n.get("is_watchlist")),
        },
    }
    briefing["summary"] = _build_us_summary(briefing, resolved_mode)
    return briefing


def format_us_markdown_report(briefing: dict[str, Any]) -> str:
    meta = briefing["meta"]
    summary = briefing["summary"]
    lines = [
        f"# {meta['mode_label']}｜{meta['trading_date']}",
        f"> 更新時間：{meta['fetched_at_ny']}（台北 {meta['fetched_at_tw']}）｜市場定調：**{summary['sentiment']}**",
        "",
        "## 一、3 分鐘重點解讀",
        f"**{summary['headline']}**",
        "",
    ]
    for b in summary.get("bullets", []):
        lines.append(f"- **{b['topic']}**：{b['text']}")
    lines += [
        "",
        "## 二、美股五大指數與宏觀風向",
        "| 指標 | 最新價 | 漲跌幅 |",
        "| --- | ---: | ---: |",
    ]
    for x in briefing["market"]["indices"]:
        lines.append(f"| {x['label']} ({x['short']}) | {x['price']:,.2f} | {_s(x['change_pct'], '%')} |")
    for m in briefing["macro"]:
        lines.append(f"| {m['label']} ({m['short']}) | {m['price']:,.2f}{m['unit']} | {_s(m['change_pct'], '%')} |")

    lines += [
        "",
        "## 三、美股自選股雷達",
        "| 代號 | 名稱 | 股價(USD) | 漲跌幅 | PE / FwdPE | 市值($B) | 備註 |",
        "| --- | --- | ---: | ---: | :---: | ---: | --- |",
    ]
    for w in briefing.get("watchlist", []):
        lines.append(
            f"| {w['code']} | {w['name']} | {w['price']:,.2f} | {_s(w['change_pct'], '%')} | {w['pe']:.1f} / {w['forward_pe']:.1f} | {w['market_cap_b']:,.0f} | {w.get('note', '')} |"
        )

    lines += ["", "## 四、重點美股財經新聞"]
    for n in briefing["news"]["all_news"][:10]:
        star = "⭐ " if n.get("is_watchlist") else ""
        lines.append(f"- {star}[{n['title']}]({n['url']})（{n['source']} {n['published_at']}）")
    return "\n".join(lines) + "\n"


def format_us_html_report(briefing: dict[str, Any]) -> str:
    meta = briefing["meta"]
    summary = briefing["summary"]
    bullets_html = "".join(
        f"<li><strong>{html.escape(b['topic'])}：</strong>{html.escape(b['text'])}</li>"
        for b in summary.get("bullets", [])
    )
    idx_cards = "".join(
        f"<div class='kpi'><div class='kpi-label'>{html.escape(x['label'])} ({html.escape(x['short'])})</div>"
        f"<div class='kpi-val {'up' if x['change_pct']>0 else 'down' if x['change_pct']<0 else ''}'>{x['price']:,.2f} <small>({_s(x['change_pct'],'%')})</small></div></div>"
        for x in briefing["market"]["indices"]
    )
    wl_rows = "".join(
        f"<tr><td>{html.escape(w['code'])}</td><td>{html.escape(w['name'])}</td>"
        f"<td class='num'>{w['price']:,.2f}</td>"
        f"<td class='num {'up' if w['change_pct']>0 else 'down' if w['change_pct']<0 else ''}'>{_s(w['change_pct'],'%')}</td>"
        f"<td class='num'>{w['pe']:.1f} / {w['forward_pe']:.1f}</td>"
        f"<td class='num'>${w['market_cap_b']:,.0f}B</td></tr>"
        for w in briefing.get("watchlist", [])
    )
    return f"""<!DOCTYPE html>
<html lang="zh-Hant"><head><meta charset="utf-8" /><title>{html.escape(meta['mode_label'])}｜{html.escape(meta['trading_date'])}</title>
<style>
  body {{ font-family:"Noto Sans TC",sans-serif; background:#F7F5F0; color:#161920; padding:32px 18px; line-height:1.65; }}
  .paper {{ max-width:900px; margin:0 auto; background:#fff; border:1px solid #E5E1D8; border-radius:12px; padding:34px; }}
  h1 {{ margin:0 0 6px; font-size:25px; }} .meta {{ color:#687082; font-size:13px; border-bottom:2px solid #161920; padding-bottom:12px; margin-bottom:20px; }}
  .summary {{ background:#FAF8F3; border-left:4px solid #1D3557; padding:16px 20px; margin-bottom:22px; }}
  .kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr)); gap:10px; margin-bottom:22px; }}
  .kpi {{ border:1px solid #ECE8DF; border-radius:8px; padding:12px; }}
  .kpi-label {{ font-size:12px; color:#687082; }} .kpi-val {{ font-size:18px; font-weight:700; margin-top:4px; }}
  .up {{ color:#137A4B; }} .down {{ color:#C93232; }}
  table {{ width:100%; border-collapse:collapse; font-size:14px; }} th,td {{ padding:8px; border-bottom:1px solid #EEE; text-align:left; }}
  .num {{ text-align:right; font-variant-numeric:tabular-nums; }}
</style></head><body><div class="paper">
  <h1>{html.escape(meta['mode_label'])} — {html.escape(meta['trading_date'])}</h1>
  <div class="meta">更新：{html.escape(meta['fetched_at_ny'])}（台北 {html.escape(meta['fetched_at_tw'])}）｜定調：{html.escape(summary['sentiment'])}</div>
  <div class="summary"><h2>{html.escape(summary['headline'])}</h2><ul>{bullets_html}</ul></div>
  <div class="kpis">{idx_cards}</div>
  <h3>美股自選股雷達</h3>
  <table><thead><tr><th>代號</th><th>公司</th><th class="num">現價</th><th class="num">漲跌幅</th><th class="num">PE / FwdPE</th><th class="num">市值</th></tr></thead><tbody>{wl_rows}</tbody></table>
</div></body></html>"""
