"""Formatters for Markdown reports, standalone printable HTML reports, and push alerts."""
from __future__ import annotations

import html
from typing import Any


def _s(val: float, unit: str = "") -> str:
    sign = "+" if val > 0 else ""
    return f"{sign}{val:,.2f}{unit}"


def _si(val: int, unit: str = "") -> str:
    sign = "+" if val > 0 else ""
    return f"{sign}{val:,}{unit}"


def format_markdown_report(briefing: dict[str, Any]) -> str:
    """Render a clean, ready-to-paste Markdown daily report."""
    meta = briefing["meta"]
    summary = briefing["summary"]
    market = briefing["market"]
    taiex = market.get("taiex", {})
    tpex = market.get("tpex", {})
    breadth = market.get("breadth", {})
    chips = briefing["chips"]
    inst = chips.get("institutional", {})
    margin = chips.get("margin", {})
    global_m = briefing["global_market"]
    watchlist = briefing.get("watchlist", [])
    news = briefing.get("news", {}).get("all_news", [])
    mops = briefing.get("mops", [])

    lines: list[str] = [
        f"# 台股{meta['mode_label']}｜{meta['trading_date']}",
        f"> 產出時間：{meta['generated_at']}（台北時間）｜市場定調：**{summary['sentiment']}**｜引擎：{summary['source_label']}",
        "",
        f"## 一、3 分鐘重點解讀",
        f"**{summary['headline']}**",
        "",
    ]
    for b in summary.get("bullets", []):
        lines.append(f"- **{b['topic']}**：{b['text']}")
    if summary.get("checklist"):
        lines.append("")
        lines.append("**今日觀察清單**")
        for item in summary["checklist"]:
            lines.append(f"- [ ] {item}")

    lines += [
        "",
        "## 二、大盤與籌碼總覽",
        f"- **加權指數**：{taiex.get('close', 0):,.2f}（{_s(taiex.get('change', 0))} / {_s(taiex.get('change_pct', 0), '%')}）",
        f"- **櫃買指數**：{tpex.get('close', 0):,.2f}（{_s(tpex.get('change', 0))} / {_s(tpex.get('change_pct', 0), '%')}）",
        f"- **成交值**：{breadth.get('total_turnover_yi', 0):,.1f} 億元（近 5 日均量 {market.get('avg_5d_turnover_yi', 0):,.1f} 億）",
        f"- **上市漲跌家數**：上漲 {breadth.get('stocks_up', 0)}（漲停 {breadth.get('stocks_limit_up', 0)}）｜下跌 {breadth.get('stocks_down', 0)}（跌停 {breadth.get('stocks_limit_down', 0)}）｜平盤 {breadth.get('stocks_flat', 0)}",
        f"- **三大法人**：合計 {_s(inst.get('total_yi', 0), ' 億')}（外資 {_s(inst.get('foreign_yi', 0), ' 億')}、投信 {_s(inst.get('trust_yi', 0), ' 億')}、自營商 {_s(inst.get('dealer_total_yi', 0), ' 億')}）",
        f"- **融資融券**：融資餘額 {margin.get('margin_balance_yi', 0):,.1f} 億（{_s(margin.get('margin_change_yi', 0), ' 億')}）｜融券 {margin.get('short_lots', 0):,} 張（{_si(margin.get('short_lots_change', 0), ' 張')}）",
        "",
        "## 三、美股與國際盤風向",
        "| 指標 | 最新價 | 漲跌幅 |",
        "| --- | ---: | ---: |",
    ]
    for g in global_m.get("indicators", []):
        lines.append(f"| {g['label']} ({g['short']}) | {g['price']:,.2f} | {_s(g['change_pct'], '%')} |")
    adr = global_m.get("tsm_adr_analysis")
    if adr and adr.get("premium_pct") is not None:
        lines.append(
            f"\n> 台積電 ADR 折合台股約 **{adr['implied_2330_twd']:,.1f} 元**（對照現貨 {adr['spot_2330_twd']:,.1f} 元，溢價 **{_s(adr['premium_pct'], '%')}**）"
        )

    lines += [
        "",
        "## 四、自選股雷達",
        "| 代號 | 名稱 | 收盤 | 漲跌幅 | 成交張數 | 外資(張) | 投信(張) | 備註 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for w in watchlist:
        lines.append(
            f"| {w['code']} | {w['name']} | {w['close']:,.2f} | {_s(w['change_pct'], '%')} | {w['volume_lots']:,} | {_si(w['foreign_lots'])} | {_si(w['trust_lots'])} | {w.get('note', '')} |"
        )

    lines += ["", "## 五、籌碼與強弱勢焦點"]
    both_buy = chips.get("both_buy_top", [])[:6]
    if both_buy:
        lines.append(
            "- **土洋同買**："
            + "、".join(
                f"{x['code']} {x['name']}(外{_si(x['foreign_lots'])}/投{_si(x['trust_lots'])})"
                for x in both_buy
            )
        )
    f_buy = chips.get("foreign_buy_top", [])[:6]
    if f_buy:
        lines.append(
            "- **外資買超前段**："
            + "、".join(f"{x['code']} {x['name']}({_si(x['foreign_lots'])}張)" for x in f_buy)
        )
    strong = briefing.get("movers", {}).get("strong", [])[:6]
    if strong:
        lines.append(
            "- **強勢/漲停焦點**："
            + "、".join(f"{x['code']} {x['name']}({_s(x['change_pct'], '%')})" for x in strong)
        )

    lines += ["", "## 六、重點新聞與重大訊息"]
    for n in news[:10]:
        star = "⭐ " if n.get("is_watchlist") else ""
        lines.append(f"- {star}[{n['title']}]({n['url']})（{n['source']} {n['published_at']}）")
    if mops:
        lines.append("")
        lines.append("### MOPS 重大訊息精選")
        for m in mops[:8]:
            star = "⭐ " if m.get("is_watchlist") else ""
            lines.append(f"- {star}**{m['code']} {m['company']}**：{m['title']}（{m['date']} {m['time']}）")

    return "\n".join(lines) + "\n"


def format_push_message(briefing: dict[str, Any], max_chars: int = 1800) -> str:
    """Compact push notification text suited for Discord / Telegram / LINE."""
    meta = briefing["meta"]
    summary = briefing["summary"]
    market = briefing["market"]
    taiex = market.get("taiex", {})
    tpex = market.get("tpex", {})
    breadth = market.get("breadth", {})
    inst = briefing["chips"].get("institutional", {})
    global_map = {g["short"]: g for g in briefing["global_market"].get("indicators", [])}
    watchlist = briefing.get("watchlist", [])[:6]

    parts = [
        f"【台股{meta['mode_label']}｜{meta['trading_date']}】定調：{summary['sentiment']}",
        f"📌 {summary['headline']}",
        "",
        f"📊 大盤：加權 {taiex.get('close', 0):,.1f} ({_s(taiex.get('change_pct', 0), '%')})｜櫃買 {tpex.get('close', 0):,.1f} ({_s(tpex.get('change_pct', 0), '%')})｜量 {breadth.get('total_turnover_yi', 0):,.0f}億",
        f"🏦 法人：合計 {_s(inst.get('total_yi', 0), '億')}（外資 {_s(inst.get('foreign_yi', 0), '億')}｜投信 {_s(inst.get('trust_yi', 0), '億')}）",
    ]
    g_bits = []
    for k in ("SOX", "NASDAQ", "TSM ADR", "USD/TWD"):
        if k in global_map:
            g = global_map[k]
            g_bits.append(f"{k} {_s(g['change_pct'], '%')}" if k != "USD/TWD" else f"台幣 {g['price']:.2f}")
    if g_bits:
        parts.append("🌎 國際：" + "｜".join(g_bits))

    if watchlist:
        parts.append("")
        parts.append("⭐ 自選股焦點：")
        for w in watchlist:
            parts.append(
                f"• {w['code']} {w['name']} {w['close']:,.1f} ({_s(w['change_pct'], '%')}) 法人{_si(w['inst_total_lots'])}張"
            )

    parts.append("")
    parts.append("📰 重點解讀：")
    for b in summary.get("bullets", [])[:4]:
        parts.append(f"• [{b['topic']}] {b['text']}")

    text = "\n".join(parts)
    return text[: max_chars - 12] + "\n…(略)" if len(text) > max_chars else text


def format_html_report(briefing: dict[str, Any]) -> str:
    """Render a standalone, print-friendly HTML newspaper briefing."""
    meta = briefing["meta"]
    summary = briefing["summary"]
    market = briefing["market"]
    taiex = market.get("taiex", {})
    tpex = market.get("tpex", {})
    breadth = market.get("breadth", {})
    inst = briefing["chips"].get("institutional", {})
    margin = briefing["chips"].get("margin", {})
    watchlist = briefing.get("watchlist", [])
    news = briefing.get("news", {}).get("all_news", [])[:12]

    def cls_num(v: float) -> str:
        return "up" if v > 0 else "down" if v < 0 else "flat"

    bullets_html = "".join(
        f"<li><strong>{html.escape(b['topic'])}：</strong>{html.escape(b['text'])}</li>"
        for b in summary.get("bullets", [])
    )
    watch_rows = "".join(
        f"<tr><td>{html.escape(w['code'])}</td><td>{html.escape(w['name'])}</td>"
        f"<td class='num'>{w['close']:,.2f}</td>"
        f"<td class='num {cls_num(w['change_pct'])}'>{_s(w['change_pct'], '%')}</td>"
        f"<td class='num'>{w['volume_lots']:,}</td>"
        f"<td class='num {cls_num(w['foreign_lots'])}'>{_si(w['foreign_lots'])}</td>"
        f"<td class='num {cls_num(w['trust_lots'])}'>{_si(w['trust_lots'])}</td></tr>"
        for w in watchlist
    )
    news_html = "".join(
        f"<li><a href='{html.escape(n['url'])}' target='_blank'>{html.escape(n['title'])}</a> "
        f"<span class='muted'>({html.escape(n['source'])} {html.escape(n['published_at'])})</span></li>"
        for n in news
    )

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>台股{html.escape(meta['mode_label'])}｜{html.escape(meta['trading_date'])}</title>
<style>
  body {{ font-family: "Noto Sans TC", -apple-system, BlinkMacSystemFont, sans-serif; background:#F7F5F0; color:#161920; margin:0; padding:32px 18px; line-height:1.65; }}
  .paper {{ max-width:900px; margin:0 auto; background:#fff; border:1px solid #E5E1D8; border-radius:12px; padding:36px; }}
  h1 {{ margin:0 0 6px; font-size:26px; letter-spacing:-0.02em; }}
  .meta {{ color:#687082; font-size:13px; margin-bottom:24px; border-bottom:2px solid #161920; padding-bottom:14px; }}
  .summary {{ background:#FAF8F3; border-left:4px solid #1D3557; padding:18px 20px; border-radius:0 8px 8px 0; margin-bottom:24px; }}
  .summary h2 {{ margin:0 0 10px; font-size:17px; }}
  .kpis {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(180px,1fr)); gap:12px; margin-bottom:24px; }}
  .kpi {{ border:1px solid #ECE8DF; border-radius:8px; padding:12px 14px; }}
  .kpi-label {{ font-size:12px; color:#687082; }}
  .kpi-val {{ font-size:20px; font-weight:700; font-variant-numeric:tabular-nums; margin-top:4px; }}
  .up {{ color:#C93232; }} .down {{ color:#137A4B; }} .flat {{ color:#555D6E; }}
  .muted {{ color:#7B8494; font-size:12px; }}
  h3 {{ margin:24px 0 10px; font-size:16px; border-bottom:1px solid #ECE8DF; padding-bottom:6px; }}
  table {{ width:100%; border-collapse:collapse; font-size:14px; }}
  th, td {{ padding:8px 10px; border-bottom:1px solid #F0EDE6; text-align:left; }}
  th {{ color:#687082; font-weight:600; font-size:12px; }}
  .num {{ text-align:right; font-variant-numeric:tabular-nums; }}
  ul {{ padding-left:20px; margin:8px 0; }}
  li {{ margin-bottom:6px; }}
  a {{ color:#1D3557; text-decoration:none; }}
  a:hover {{ text-decoration:underline; }}
</style>
</head>
<body>
<div class="paper">
  <h1>台股{html.escape(meta['mode_label'])} — {html.escape(meta['trading_date'])}</h1>
  <div class="meta">產出時間：{html.escape(meta['generated_at'])}（台北時間）｜市場定調：{html.escape(summary['sentiment'])}｜{html.escape(summary['source_label'])}</div>
  <div class="summary">
    <h2>{html.escape(summary['headline'])}</h2>
    <ul>{bullets_html}</ul>
  </div>
  <div class="kpis">
    <div class="kpi"><div class="kpi-label">加權指數</div><div class="kpi-val {cls_num(taiex.get('change',0))}">{taiex.get('close',0):,.2f} <small>({_s(taiex.get('change_pct',0),'%')})</small></div></div>
    <div class="kpi"><div class="kpi-label">櫃買指數</div><div class="kpi-val {cls_num(tpex.get('change',0))}">{tpex.get('close',0):,.2f} <small>({_s(tpex.get('change_pct',0),'%')})</small></div></div>
    <div class="kpi"><div class="kpi-label">大盤成交值</div><div class="kpi-val">{breadth.get('total_turnover_yi',0):,.1f} 億</div></div>
    <div class="kpi"><div class="kpi-label">三大法人合計</div><div class="kpi-val {cls_num(inst.get('total_yi',0))}">{_s(inst.get('total_yi',0),' 億')}</div></div>
    <div class="kpi"><div class="kpi-label">外資買賣超</div><div class="kpi-val {cls_num(inst.get('foreign_yi',0))}">{_s(inst.get('foreign_yi',0),' 億')}</div></div>
    <div class="kpi"><div class="kpi-label">融資增減</div><div class="kpi-val {cls_num(margin.get('margin_change_yi',0))}">{_s(margin.get('margin_change_yi',0),' 億')}</div></div>
  </div>
  <h3>自選股追蹤</h3>
  <table>
    <thead><tr><th>代號</th><th>名稱</th><th class="num">收盤</th><th class="num">漲跌幅</th><th class="num">成交張數</th><th class="num">外資(張)</th><th class="num">投信(張)</th></tr></thead>
    <tbody>{watch_rows}</tbody>
  </table>
  <h3>今日重點新聞</h3>
  <ul>{news_html}</ul>
</div>
</body>
</html>"""
