"""Taiwan & US financial news aggregator (cnyes API + Google News RSS fallback)."""
from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

from app.fetchers.http_client import fetch_json, fetch_text

TAIPEI_TZ = ZoneInfo("Asia/Taipei")

CNYES_TW_URL = "https://api.cnyes.com/media/api/v1/newslist/category/tw_stock?limit=25"
CNYES_US_URL = "https://api.cnyes.com/media/api/v1/newslist/category/us_stock?limit=15"
GNEWS_TW_RSS = "https://news.google.com/rss/search?q={query}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"

TOPIC_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("AI/半導體", ("台積電", "輝達", "NVIDIA", "AI", "半導體", "CoWoS", "晶片", "伺服器", "費半", "記憶體", "HBM")),
    ("總經/央行", ("聯準會", "Fed", "降息", "升息", "通膨", "CPI", "央行", "匯率", "台幣", "美債", "關稅")),
    ("籌碼/盤勢", ("外資", "投信", "三大法人", "融資", "大盤", "加權", "爆量", "漲停", "台指期")),
    ("財報/營收", ("營收", "財報", "EPS", "獲利", "法說", "毛利率", "配息", "股利", "除息")),
    ("ETF/高股息", ("ETF", "0050", "0056", "00878", "00919", "高股息", "成分股")),
    ("航運/傳產", ("航運", "長榮", "陽明", "萬海", "鋼鐵", "重電", "金融", "金控")),
]


def _clean_html(text: str) -> str:
    if not text:
        return ""
    unescaped = html.unescape(text)
    stripped = re.sub(r"<[^>]+>", "", unescaped)
    return re.sub(r"\s+", " ", stripped).strip()


def _detect_tags(title: str, summary: str, keywords: list[str] | None = None) -> list[str]:
    blob = f"{title} {summary} {' '.join(keywords or [])}"
    tags = [label for label, terms in TOPIC_RULES if any(t.lower() in blob.lower() for t in terms)]
    return tags[:2] or ["市場焦點"]


def _parse_cnyes_category(url: str, bucket: str) -> list[dict[str, Any]]:
    data = fetch_json(url, timeout=10.0)
    rows = data.get("items", {}).get("data", []) or []
    items: list[dict[str, Any]] = []
    for row in rows:
        news_id = row.get("newsId")
        title = _clean_html(row.get("title", ""))
        if not title:
            continue
        summary = _clean_html(row.get("summary") or "")
        if not summary:
            summary = _clean_html(row.get("content") or "")[:130]
        pub_ts = int(row.get("publishAt") or 0)
        pub_str = (
            datetime.fromtimestamp(pub_ts, tz=TAIPEI_TZ).strftime("%m/%d %H:%M")
            if pub_ts
            else ""
        )
        keywords = row.get("keyword") or []
        stock_codes = []
        for s in row.get("stock") or []:
            # cnyes formats stock like 'TWS:2330:STOCK'
            parts = str(s).split(":")
            if len(parts) >= 2 and parts[1].isdigit():
                stock_codes.append(parts[1])

        items.append(
            {
                "id": f"cnyes-{news_id}",
                "title": title,
                "summary": summary[:140],
                "url": f"https://news.cnyes.com/news/id/{news_id}",
                "source": "鉅亨網",
                "bucket": bucket,  # tw | us
                "published_ts": pub_ts,
                "published_at": pub_str,
                "tags": _detect_tags(title, summary, keywords),
                "related_codes": list(dict.fromkeys(stock_codes)),
            }
        )
    return items


def fetch_google_news_rss(query: str = "台股", limit: int = 10, bucket: str = "tw") -> list[dict[str, Any]]:
    url = GNEWS_TW_RSS.format(query=quote(query))
    xml_text = fetch_text(url, timeout=9.0)
    root = ET.fromstring(xml_text)
    items: list[dict[str, Any]] = []
    for idx, node in enumerate(root.findall(".//item")[:limit]):
        title = _clean_html(node.findtext("title") or "")
        link = (node.findtext("link") or "").strip()
        source = (node.findtext("source") or "Google 新聞").strip()
        pub_date = (node.findtext("pubDate") or "").strip()
        if not title:
            continue
        items.append(
            {
                "id": f"gnews-{bucket}-{idx}",
                "title": title,
                "summary": "",
                "url": link,
                "source": source,
                "bucket": bucket,
                "published_ts": 0,
                "published_at": pub_date[:16],
                "tags": _detect_tags(title, ""),
                "related_codes": [],
            }
        )
    return items


def fetch_all_news() -> dict[str, Any]:
    """Fetch TW + US financial news with deduplication and RSS fallback."""
    tw_news: list[dict[str, Any]] = []
    us_news: list[dict[str, Any]] = []
    errors: list[str] = []

    try:
        tw_news = _parse_cnyes_category(CNYES_TW_URL, "tw")
    except Exception as exc:
        errors.append(f"鉅亨台股: {exc}")
        try:
            tw_news = fetch_google_news_rss("台股 盤後 OR 外資 OR 台積電", limit=15, bucket="tw")
        except Exception as exc2:
            errors.append(f"Google台股新聞: {exc2}")

    try:
        us_news = _parse_cnyes_category(CNYES_US_URL, "us")
    except Exception as exc:
        errors.append(f"鉅亨美股: {exc}")
        try:
            us_news = fetch_google_news_rss("美股 費半 OR 台積電ADR OR 輝達", limit=10, bucket="us")
        except Exception as exc2:
            errors.append(f"Google美股新聞: {exc2}")

    # Filter out repetitive pure automated intraday tick alerts if we have plenty of real articles
    filtered_tw = [n for n in tw_news if not n["title"].startswith("盤中速報 -")]
    if len(filtered_tw) >= 8:
        tw_news = filtered_tw

    combined = tw_news + us_news
    seen_titles: set[str] = set()
    deduped = []
    for n in combined:
        key = re.sub(r"\W+", "", n["title"])[:24]
        if key not in seen_titles:
            seen_titles.add(key)
            deduped.append(n)

    deduped.sort(key=lambda x: x["published_ts"], reverse=True)
    return {
        "tw_news": tw_news[:20],
        "us_news": us_news[:12],
        "all_news": deduped[:30],
        "errors": errors,
    }
