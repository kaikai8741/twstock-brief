"""Global & US market indicators + TAIFEX TX Night Session (台指期夜盤)."""
from __future__ import annotations

import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

from app.fetchers.http_client import USER_AGENT, _build_ssl_context, fetch_json, parse_float

TAIPEI_TZ = ZoneInfo("Asia/Taipei")
TAIFEX_DAILY_REPORT_URL = "https://www.taifex.com.tw/cht/3/futDailyMarketReport"
TAIFEX_OPENAPI_FUT_URL = "https://openapi.taifex.com.tw/v1/DailyMarketReportFut"

GLOBAL_TICKERS = [
    {"symbol": "^SOX", "label": "費城半導體", "short": "SOX", "category": "index", "unit": ""},
    {"symbol": "^IXIC", "label": "那斯達克", "short": "NASDAQ", "category": "index", "unit": ""},
    {"symbol": "^GSPC", "label": "標普 500", "short": "S&P 500", "category": "index", "unit": ""},
    {"symbol": "^DJI", "label": "道瓊工業", "short": "DOW", "category": "index", "unit": ""},
    {"symbol": "TSM", "label": "台積電 ADR", "short": "TSM ADR", "category": "adr", "unit": "USD"},
    {"symbol": "NVDA", "label": "輝達 NVIDIA", "short": "NVDA", "category": "tech", "unit": "USD"},
    {"symbol": "AAPL", "label": "蘋果 Apple", "short": "AAPL", "category": "tech", "unit": "USD"},
    {"symbol": "TWD=X", "label": "美元 / 台幣", "short": "USD/TWD", "category": "fx", "unit": "TWD"},
    {"symbol": "^VIX", "label": "VIX 恐慌指數", "short": "VIX", "category": "sentiment", "unit": ""},
]


def _parse_taifex_signed(raw: str) -> float:
    s = str(raw or "").strip()
    sign = -1.0 if ("▼" in s or "-" in s) else 1.0
    cleaned = re.sub(r"[^0-9.]", "", s)
    return sign * float(cleaned) if cleaned else 0.0


def parse_taifex_tx_night_html(html: str, session_date: str) -> dict[str, Any] | None:
    """Parse front-month TX after-hours (盤後夜盤) row from TAIFEX futDailyMarketReport HTML."""
    for m in re.finditer(r"<tr[^>]*>(.*?)</tr>", html, re.S):
        cells = [
            re.sub(r"<[^>]+>|\s+", " ", c).strip()
            for c in re.findall(r"<td[^>]*>(.*?)</td>", m.group(1), re.S)
        ]
        if len(cells) < 8:
            continue
        contract = cells[0].strip()
        month = cells[1].strip()
        # Front-month TX single contract has 6-digit YYYYMM (excludes spreads like 202701/202702)
        if contract != "TX" or not (len(month) == 6 and month.isdigit()):
            continue
        last_px = parse_float(cells[5], 0.0)
        if last_px <= 0:
            continue
        open_px = parse_float(cells[2], last_px)
        high_px = parse_float(cells[3], last_px)
        low_px = parse_float(cells[4], last_px)
        chg = _parse_taifex_signed(cells[6])
        chg_pct = _parse_taifex_signed(cells[7])
        return {
            "symbol": "TX-NIGHT",
            "label": "台指期夜盤",
            "short": f"TX {month}",
            "category": "futures",
            "unit": "點",
            "price": round(last_px, 0),
            "open": round(open_px, 0),
            "high": round(high_px, 0),
            "low": round(low_px, 0),
            "change": round(chg, 0),
            "change_pct": round(chg_pct, 2),
            "session_date": session_date,
            "updated_at": f"{session_date[5:]} 夜盤",
            "sparkline": [],
        }
    return None


def fetch_tx_night_session(now_dt: datetime | None = None) -> dict[str, Any] | None:
    """Fetch the latest official TAIFEX TX night-session (盤後) close.

    Note: TAIFEX assigns an after-hours session (15:00 ~ next day 05:00) to the NEXT trading date
    (e.g., Friday night belongs to Monday). Probing descending from today+4 to today-3 always
    captures the freshest completed night session on weekdays, Saturdays, and holidays.
    """
    base_dt = (now_dt or datetime.now(TAIPEI_TZ)).replace(tzinfo=None)
    for off in (4, 3, 2, 1, 0, -1, -2, -3):
        dt = base_dt + timedelta(days=off)
        # Skip weekend target dates since TAIFEX trading dates are weekdays
        if dt.weekday() >= 5:
            continue
        qdate = dt.strftime("%Y/%m/%d")
        iso_date = dt.strftime("%Y-%m-%d")
        try:
            body = urllib.parse.urlencode(
                {
                    "queryType": "2",
                    "marketCode": "1",
                    "commodity_id": "TX",
                    "queryDate": qdate,
                    "MarketCode": "1",
                    "commodity_idt": "TX",
                }
            ).encode("utf-8")
            req = urllib.request.Request(
                TAIFEX_DAILY_REPORT_URL,
                data=body,
                headers={
                    "User-Agent": USER_AGENT,
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10.0, context=_build_ssl_context()) as resp:
                html = resp.read().decode("utf-8", errors="replace")
            parsed = parse_taifex_tx_night_html(html, iso_date)
            if parsed:
                return parsed
        except Exception:
            continue

    # Secondary fallback: TAIFEX OpenAPI DailyMarketReportFut (may lag 1 session on weekday mornings)
    try:
        rows = fetch_json(TAIFEX_OPENAPI_FUT_URL, timeout=10.0)
        for row in rows:
            if row.get("Contract") != "TX" or row.get("TradingSession") != "盤後":
                continue
            month = str(row.get("ContractMonth(Week)") or "").strip()
            if not (len(month) == 6 and month.isdigit()):
                continue
            last_px = parse_float(row.get("Last"), 0.0)
            if last_px <= 0:
                continue
            raw_d = str(row.get("Date") or "").strip()
            iso_date = f"{raw_d[:4]}-{raw_d[4:6]}-{raw_d[6:8]}" if len(raw_d) == 8 else base_dt.strftime("%Y-%m-%d")
            return {
                "symbol": "TX-NIGHT",
                "label": "台指期夜盤",
                "short": f"TX {month}",
                "category": "futures",
                "unit": "點",
                "price": round(last_px, 0),
                "open": round(parse_float(row.get("Open"), last_px), 0),
                "high": round(parse_float(row.get("High"), last_px), 0),
                "low": round(parse_float(row.get("Low"), last_px), 0),
                "change": round(_parse_taifex_signed(str(row.get("Change") or "0")), 0),
                "change_pct": round(_parse_taifex_signed(str(row.get("%") or "0")), 2),
                "session_date": iso_date,
                "updated_at": f"{iso_date[5:]} 夜盤",
                "sparkline": [],
            }
    except Exception:
        pass
    return None


def _fetch_single_yahoo(spec: dict[str, str]) -> dict[str, Any]:
    sym = spec["symbol"]
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(sym)}?interval=1d&range=5d"
    data = fetch_json(url, timeout=9.0)
    result = (data.get("chart", {}).get("result") or [None])[0]
    if not result:
        raise ValueError(f"Empty Yahoo response for {sym}")

    meta = result.get("meta", {})
    quotes = (result.get("indicators", {}).get("quote") or [{}])[0]
    closes = [c for c in (quotes.get("close") or []) if c is not None]

    price = meta.get("regularMarketPrice")
    if price is None and closes:
        price = closes[-1]

    prev_close = meta.get("chartPreviousClose") or meta.get("previousClose")
    if len(closes) >= 2:
        # Use previous session close when available for accurate daily change
        prev_close = closes[-2]
    if prev_close is None:
        prev_close = price or 0.0

    price_f = float(price or 0.0)
    prev_f = float(prev_close or 0.0)
    change = price_f - prev_f if prev_f else 0.0
    change_pct = (change / prev_f * 100.0) if prev_f else 0.0

    ts = meta.get("regularMarketTime")
    updated = (
        datetime.fromtimestamp(ts, tz=TAIPEI_TZ).strftime("%m/%d %H:%M")
        if ts
        else ""
    )

    decimals = 3 if spec["category"] == "fx" else 2
    return {
        "symbol": sym,
        "label": spec["label"],
        "short": spec["short"],
        "category": spec["category"],
        "unit": spec["unit"],
        "price": round(price_f, decimals),
        "change": round(change, decimals),
        "change_pct": round(change_pct, 2),
        "updated_at": updated,
        "sparkline": [round(float(x), decimals) for x in closes[-5:]],
    }


def fetch_global_indicators(tsmc_tw_price: float | None = None) -> dict[str, Any]:
    """Fetch TX night session + all global indicators concurrently and compute TSM ADR premium."""
    items_map: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    tx_night: dict[str, Any] | None = None

    with ThreadPoolExecutor(max_workers=7) as pool:
        futures = {pool.submit(_fetch_single_yahoo, spec): spec for spec in GLOBAL_TICKERS}
        tx_fut = pool.submit(fetch_tx_night_session)
        for fut in as_completed(futures):
            spec = futures[fut]
            try:
                items_map[spec["symbol"]] = fut.result()
            except Exception as exc:
                errors.append(f"{spec['short']}: {exc}")
        try:
            tx_night = tx_fut.result()
        except Exception as exc:
            errors.append(f"TX-NIGHT: {exc}")

    ordered: list[dict[str, Any]] = []
    if tx_night:
        ordered.append(tx_night)
    ordered.extend(items_map[s["symbol"]] for s in GLOBAL_TICKERS if s["symbol"] in items_map)

    # Compute TSM ADR implied TWD price & premium (1 ADR = 5 ordinary 2330 shares)
    adr_premium: dict[str, Any] | None = None
    tsm = items_map.get("TSM")
    fx = items_map.get("TWD=X")
    if tsm and fx and tsm["price"] > 0 and fx["price"] > 0:
        implied_twd = (tsm["price"] * fx["price"]) / 5.0
        adr_premium = {
            "tsm_adr_usd": tsm["price"],
            "usd_twd": fx["price"],
            "implied_2330_twd": round(implied_twd, 1),
            "spot_2330_twd": round(tsmc_tw_price, 1) if tsmc_tw_price else None,
            "premium_pct": (
                round((implied_twd - tsmc_tw_price) / tsmc_tw_price * 100.0, 2)
                if tsmc_tw_price and tsmc_tw_price > 0
                else None
            ),
        }

    return {
        "indicators": ordered,
        "tx_night": tx_night,
        "tsm_adr_analysis": adr_premium,
        "errors": errors,
    }
