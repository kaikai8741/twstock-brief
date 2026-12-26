"""Optional AI Executive Summary (Gemini / OpenAI) + deterministic Taiwan stock fallback."""
from __future__ import annotations

import json
import re
from typing import Any

from app.fetchers.http_client import post_json


def _fmt_signed(val: float, unit: str = "", decimals: int = 2) -> str:
    sign = "+" if val > 0 else ""
    return f"{sign}{val:,.{decimals}f}{unit}"


def build_rule_based_summary(briefing: dict[str, Any], mode: str = "postmarket") -> dict[str, Any]:
    """Produce a sharp, 3-minute structured summary without requiring any API key."""
    market = briefing.get("market", {})
    taiex = market.get("taiex", {})
    tpex = market.get("tpex", {})
    breadth = market.get("breadth", {})
    chips = briefing.get("chips", {})
    inst = chips.get("institutional", {})
    margin = chips.get("margin", {})
    sectors = market.get("sectors", {})
    top_sectors = sectors.get("top", [])
    bottom_sectors = sectors.get("bottom", [])
    global_m = briefing.get("global_market", {})
    indicators = {x["short"]: x for x in global_m.get("indicators", [])}
    tx_night = global_m.get("tx_night") or next(
        (x for x in global_m.get("indicators", []) if x.get("symbol") == "TX-NIGHT"),
        None,
    )
    adr = global_m.get("tsm_adr_analysis") or {}
    watchlist = briefing.get("watchlist", [])
    news_all = briefing.get("news", {}).get("all_news", [])
    mops = briefing.get("mops", [])

    # Determine sentiment tone
    score = 0
    if mode == "premarket":
        sox_pct = indicators.get("SOX", {}).get("change_pct", 0.0)
        tsm_pct = indicators.get("TSM ADR", {}).get("change_pct", 0.0)
        ixic_pct = indicators.get("NASDAQ", {}).get("change_pct", 0.0)
        tx_pct = tx_night.get("change_pct", 0.0) if tx_night else 0.0
        if sox_pct >= 0.8 or tsm_pct >= 1.0 or tx_pct >= 0.6:
            score += 2
        elif sox_pct <= -0.8 or tsm_pct <= -1.0 or tx_pct <= -0.6:
            score -= 2
        if ixic_pct > 0.3:
            score += 1
        elif ixic_pct < -0.3:
            score -= 1
    else:
        t_pct = taiex.get("change_pct", 0.0)
        f_yi = inst.get("foreign_yi", 0.0)
        if t_pct >= 0.5:
            score += 1
        elif t_pct <= -0.5:
            score -= 1
        if f_yi >= 50:
            score += 1
        elif f_yi <= -50:
            score -= 1
        if breadth.get("stocks_up", 0) > breadth.get("stocks_down", 0) * 1.15:
            score += 1
        elif breadth.get("stocks_down", 0) > breadth.get("stocks_up", 0) * 1.15:
            score -= 1

    if score >= 2:
        sentiment = "偏多"
    elif score <= -2:
        sentiment = "偏空"
    else:
        sentiment = "震盪中性"

    bullets: list[dict[str, str]] = []
    checklist: list[str] = []

    # 1. Global / Pre-market lead
    sox = indicators.get("SOX")
    ixic = indicators.get("NASDAQ")
    tsm = indicators.get("TSM ADR")
    fx = indicators.get("USD/TWD")

    global_parts = []
    if tx_night and tx_night.get("price", 0) > 0:
        global_parts.append(
            f"台指期夜盤收 {tx_night['price']:,.0f} 點（{_fmt_signed(tx_night['change'], ' 點', 0)} / {_fmt_signed(tx_night['change_pct'], '%')}）"
        )
    if sox:
        global_parts.append(f"費半 {_fmt_signed(sox['change_pct'], '%')}")
    if ixic:
        global_parts.append(f"那斯達克 {_fmt_signed(ixic['change_pct'], '%')}")
    if tsm:
        adr_txt = f"台積電 ADR {_fmt_signed(tsm['change_pct'], '%')}"
        if adr.get("premium_pct") is not None:
            adr_txt += f"（折溢價 {_fmt_signed(adr['premium_pct'], '%')}）"
        global_parts.append(adr_txt)
    if fx:
        global_parts.append(f"美元/台幣 {fx['price']:.3f}")

    # 2. Taiwan market line
    taiex_close = taiex.get("close", 0.0)
    taiex_chg = taiex.get("change", 0.0)
    taiex_pct = taiex.get("change_pct", 0.0)
    turnover = breadth.get("total_turnover_yi", 0.0)
    avg_5d = market.get("avg_5d_turnover_yi", 0.0)
    vol_note = ""
    if turnover > 0 and avg_5d > 0:
        ratio = turnover / avg_5d
        vol_note = (
            f"，量能較近 5 日均量（{avg_5d:,.0f} 億）"
            + ("放大" if ratio >= 1.08 else "萎縮" if ratio <= 0.92 else "持平")
        )

    market_bullet = {
        "topic": "大盤定調",
        "text": (
            f"加權指數收 {taiex_close:,.2f} 點（{_fmt_signed(taiex_chg)} 點 / {_fmt_signed(taiex_pct, '%')}），"
            f"成交值 {turnover:,.1f} 億元{vol_note}；"
            f"櫃買指數 {tpex.get('close', 0):,.2f}（{_fmt_signed(tpex.get('change_pct', 0), '%')}），"
            f"上市個股上漲 {breadth.get('stocks_up', 0)} 家（漲停 {breadth.get('stocks_limit_up', 0)}）、"
            f"下跌 {breadth.get('stocks_down', 0)} 家（跌停 {breadth.get('stocks_limit_down', 0)}）。"
        ),
    }

    global_bullet = {
        "topic": "夜盤與美股風向" if tx_night else "美股與匯率風向",
        "text": "；".join(global_parts) + "。" if global_parts else "國際盤報價更新中。",
    }

    # 3. Chips bullet
    f_yi = inst.get("foreign_yi", 0.0)
    t_yi = inst.get("trust_yi", 0.0)
    d_yi = inst.get("dealer_total_yi", 0.0)
    tot_yi = inst.get("total_yi", 0.0)
    m_chg = margin.get("margin_change_yi", 0.0)
    m_bal = margin.get("margin_balance_yi", 0.0)
    chips_bullet = {
        "topic": "籌碼動向",
        "text": (
            f"三大法人合計 {_fmt_signed(tot_yi, ' 億')}（外資 {_fmt_signed(f_yi, ' 億')}、"
            f"投信 {_fmt_signed(t_yi, ' 億')}、自營商 {_fmt_signed(d_yi, ' 億')}）；"
            f"上市融資餘額 {m_bal:,.1f} 億（{_fmt_signed(m_chg, ' 億')}），"
            f"融券 {margin.get('short_lots', 0):,} 張（{'+' if margin.get('short_lots_change', 0) > 0 else ''}{margin.get('short_lots_change', 0):,} 張）。"
        ),
    }

    # 4. Sector rotation bullet
    if top_sectors and bottom_sectors:
        strong_str = "、".join(f"{s['name']}({_fmt_signed(s['change_pct'], '%')})" for s in top_sectors[:3])
        weak_str = "、".join(f"{s['name']}({_fmt_signed(s['change_pct'], '%')})" for s in bottom_sectors[:3])
        both_buy = chips.get("both_buy_top", [])[:3]
        both_str = (
            "；土洋同買焦點：" + "、".join(f"{x['code']} {x['name']}" for x in both_buy)
            if both_buy
            else ""
        )
        sector_bullet = {
            "topic": "類股與資金焦點",
            "text": f"強勢類股為 {strong_str}；弱勢類股為 {weak_str}{both_str}。",
        }
    else:
        sector_bullet = {"topic": "類股與資金焦點", "text": "類股指數尚待盤後資料更新。"}

    # 5. Watchlist highlight bullet
    if watchlist:
        movers = sorted(watchlist, key=lambda x: abs(x.get("change_pct", 0.0)), reverse=True)
        top_w = movers[:3]
        w_parts = [
            f"{w['code']} {w['name']} {w['close']:,.1f}（{_fmt_signed(w['change_pct'], '%')}，法人 {'+' if w.get('inst_total_lots', 0) > 0 else ''}{w.get('inst_total_lots', 0):,} 張）"
            for w in top_w
            if w.get("close", 0) > 0
        ]
        alert_count = sum(len(w.get("announcements", [])) for w in watchlist)
        alert_note = f"；共有 {alert_count} 則自選股重訊待留意" if alert_count else ""
        focus_prefix = "前盤波動焦點：" if mode == "premarket" else "今日波動焦點："
        watchlist_bullet = {
            "topic": "自選股雷達",
            "text": (focus_prefix + "、".join(w_parts) + alert_note + "。")
            if w_parts
            else "自選股報價載入中。",
        }
    else:
        watchlist_bullet = {"topic": "自選股雷達", "text": "尚未設定自選股，可於下方快速新增追蹤清單。"}

    if mode == "premarket":
        if tx_night and sox and tsm:
            headline = (
                f"盤前定調【{sentiment}】：台指期夜盤 {_fmt_signed(tx_night['change'], ' 點', 0)}（{_fmt_signed(tx_night['change_pct'], '%')}）、"
                f"費半 {_fmt_signed(sox['change_pct'], '%')}、台積電 ADR {_fmt_signed(tsm['change_pct'], '%')}"
            )
        elif sox and tsm:
            headline = (
                f"盤前定調【{sentiment}】：費半 {_fmt_signed(sox['change_pct'], '%')}、"
                f"台積電 ADR {_fmt_signed(tsm['change_pct'], '%')}，觀察開盤量能與權值表態"
            )
        else:
            headline = f"盤前早報【{sentiment}】：聚焦台指期夜盤、美股科技股動向與最新重訊"
        bullets = [global_bullet, market_bullet, chips_bullet, watchlist_bullet, sector_bullet]
        checklist = [
            "確認台指期夜盤跳空幅度、台積電 ADR 溢價與開盤前 5 分鐘權值股買盤力道。",
            "追蹤前日「土洋同買」與投信買超標的的早盤延續性。",
            f"瀏覽下方 {len(mops)} 則最新重訊與自選股相關新聞，避開突發利空跳空風險。",
        ]
    else:
        headline = (
            f"盤後定調【{sentiment}】：加權 {_fmt_signed(taiex_chg)} 點收 {taiex_close:,.0f}、"
            f"外資 {_fmt_signed(f_yi, ' 億')}、成交值 {turnover:,.0f} 億"
        )
        bullets = [market_bullet, chips_bullet, sector_bullet, watchlist_bullet, global_bullet]
        checklist = [
            "檢視大盤漲跌家數結構：判斷是拉積盤（權值撐盤）還是中小型百花齊放。",
            "比對自選股的三大法人進出與融資變化，篩出籌碼轉強標的。",
            f"快速掃描今日 {len(news_all)} 則重點新聞與 MOPS 重訊，提前掌握明日題材。",
        ]

    return {
        "source": "rule_engine",
        "source_label": "結構化智慧分析引擎（免費內建）",
        "mode": mode,
        "sentiment": sentiment,
        "headline": headline,
        "bullets": bullets,
        "checklist": checklist,
    }


def _build_ai_prompt(briefing: dict[str, Any], mode: str) -> str:
    market = briefing.get("market", {})
    chips = briefing.get("chips", {})
    global_m = briefing.get("global_market", {})
    watchlist = briefing.get("watchlist", [])[:8]
    news = briefing.get("news", {}).get("all_news", [])[:12]
    mops = briefing.get("mops", [])[:10]

    compact_payload = {
        "mode": "盤前早報" if mode == "premarket" else "盤後總整理",
        "taiex": market.get("taiex"),
        "tpex": market.get("tpex"),
        "breadth": market.get("breadth"),
        "top_sectors": market.get("sectors", {}).get("top", [])[:5],
        "bottom_sectors": market.get("sectors", {}).get("bottom", [])[:5],
        "institutional": {
            k: chips.get("institutional", {}).get(k)
            for k in ("date", "foreign_yi", "trust_yi", "dealer_total_yi", "total_yi")
        },
        "margin": chips.get("margin"),
        "foreign_buy_top5": chips.get("foreign_buy_top", [])[:5],
        "both_buy_top5": chips.get("both_buy_top", [])[:5],
        "global_indicators": [
            {"short": x["short"], "price": x["price"], "change_pct": x["change_pct"]}
            for x in global_m.get("indicators", [])
        ],
        "tsm_adr_analysis": global_m.get("tsm_adr_analysis"),
        "watchlist": [
            {
                "code": w["code"],
                "name": w["name"],
                "close": w["close"],
                "change_pct": w["change_pct"],
                "foreign_lots": w.get("foreign_lots", 0),
                "trust_lots": w.get("trust_lots", 0),
            }
            for w in watchlist
        ],
        "news_headlines": [f"[{n['source']}] {n['title']}" for n in news],
        "mops_headlines": [f"{m['code']} {m['company']}: {m['title']}" for m in mops],
    }

    return (
        "你是一位資深台股買方研究員，請根據以下今日真實市場數據，用繁體中文產出一份能讓投資人在 2 分鐘內看完的極精簡重點解讀。\n"
        "請嚴格輸出 JSON 格式（不要加 markdown 程式碼區塊外的多餘文字），欄位如下：\n"
        "{\n"
        '  "sentiment": "偏多" 或 "震盪中性" 或 "偏空",\n'
        '  "headline": "一句話總結今日核心主軸（35字內）",\n'
        '  "bullets": [\n'
        '    {"topic": "主題標籤(4-6字)", "text": "精簡具體解讀，帶入關鍵數字(60字內)"}\n'
        "  ], // 共 5 條：涵蓋大盤/美股風向、法人籌碼、強弱類股、自選股異常、新聞重訊重點\n"
        '  "checklist": ["今日/明日操作觀察重點1", "重點2", "重點3"]\n'
        "}\n\n"
        f"市場資料：\n{json.dumps(compact_payload, ensure_ascii=False)}"
    )


def _extract_json_block(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if m:
        cleaned = m.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def _call_gemini(prompt: str, api_key: str, model: str) -> dict[str, Any]:
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        f"?key={api_key}"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.3,
            "responseMimeType": "application/json",
        },
    }
    status, body = post_json(url, payload, timeout=25.0)
    if status >= 400:
        raise RuntimeError(f"Gemini API HTTP {status}: {body[:200]}")
    resp = json.loads(body)
    text = resp["candidates"][0]["content"]["parts"][0]["text"]
    return _extract_json_block(text)


def _call_openai(prompt: str, api_key: str, model: str, base_url: str) -> dict[str, Any]:
    url = f"{base_url.rstrip('/')}/chat/completions"
    payload = {
        "model": model,
        "temperature": 0.3,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "你是專業台股研究員，只輸出合法 JSON。"},
            {"role": "user", "content": prompt},
        ],
    }
    status, body = post_json(
        url,
        payload,
        timeout=25.0,
        headers={"Authorization": f"Bearer {api_key}"},
    )
    if status >= 400:
        raise RuntimeError(f"OpenAI API HTTP {status}: {body[:200]}")
    resp = json.loads(body)
    text = resp["choices"][0]["message"]["content"]
    return _extract_json_block(text)


def generate_executive_summary(
    briefing: dict[str, Any],
    ai_config: dict[str, Any],
    mode: str = "postmarket",
    allow_ai: bool = True,
) -> dict[str, Any]:
    """Generate AI summary if configured, otherwise cleanly fall back to rule-based engine."""
    fallback = build_rule_based_summary(briefing, mode=mode)
    if not allow_ai:
        return fallback

    provider = str(ai_config.get("provider", "none")).lower().strip()
    if provider == "none":
        return fallback

    prompt = _build_ai_prompt(briefing, mode=mode)
    try:
        if provider == "gemini" and ai_config.get("gemini_api_key"):
            model = ai_config.get("gemini_model") or "gemini-2.5-flash"
            parsed = _call_gemini(prompt, ai_config["gemini_api_key"], model)
            source_label = f"Gemini AI ({model})"
        elif provider == "openai" and ai_config.get("openai_api_key"):
            model = ai_config.get("openai_model") or "gpt-4o-mini"
            base_url = ai_config.get("openai_base_url") or "https://api.openai.com/v1"
            parsed = _call_openai(prompt, ai_config["openai_api_key"], model, base_url)
            source_label = f"OpenAI ({model})"
        else:
            return fallback

        if not parsed.get("headline") or not isinstance(parsed.get("bullets"), list):
            return fallback

        return {
            "source": provider,
            "source_label": source_label,
            "mode": mode,
            "sentiment": parsed.get("sentiment", fallback["sentiment"]),
            "headline": parsed["headline"],
            "bullets": parsed["bullets"][:6],
            "checklist": parsed.get("checklist", fallback["checklist"])[:4],
        }
    except Exception as exc:
        fallback["ai_error"] = str(exc)
        return fallback
