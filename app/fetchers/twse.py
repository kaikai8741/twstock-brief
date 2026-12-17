"""TWSE (Taiwan Stock Exchange) & MOPS live data fetchers."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.fetchers.http_client import (
    fetch_json,
    parse_breadth_cell,
    parse_float,
    parse_int,
    roc_to_iso,
)

TAIPEI_TZ = ZoneInfo("Asia/Taipei")

TWSE_MI_INDEX_OPEN_URL = "https://openapi.twse.com.tw/v1/exchangeReport/MI_INDEX"
TWSE_FMTQIK_URL = "https://openapi.twse.com.tw/v1/exchangeReport/FMTQIK"
TWSE_FMTQIK_RWD_URL = "https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK?response=json"
TWSE_STOCK_DAY_ALL_URL = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
TWSE_MOPS_MATERIAL_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap04_L"
TWSE_BFI82U_URL = "https://www.twse.com.tw/rwd/zh/fund/BFI82U?response=json"
TWSE_T86_URL = "https://www.twse.com.tw/rwd/zh/fund/T86?selectType=ALLBUT0999&response=json"
TWSE_MI_MARGN_URL = "https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?selectType=MS&response=json"
TWSE_MI_INDEX_RWD_URL = "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?type=MS&response=json"
TWSE_MI_INDEX_IND_RWD_URL = "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?type=IND&response=json"
TWSE_MI_INDEX_ALL_RWD_URL = "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?type=ALLBUT0999&response=json"


def _is_negative_sign(sign_cell: Any) -> bool:
    s = str(sign_cell or "")
    return "-" in s or "－" in s


def _fetch_twse_rwd_with_date_fallback(base_url: str, max_lookback_days: int = 5) -> dict[str, Any]:
    """Fetch TWSE RWD endpoint; if today has no data yet (e.g. morning/weekend), step back."""
    data = fetch_json(base_url, timeout=12.0)
    if isinstance(data, dict) and data.get("stat") == "OK":
        return data

    now = datetime.now(TAIPEI_TZ)
    for offset in range(1, max_lookback_days + 1):
        d = now - timedelta(days=offset)
        if d.weekday() >= 5:
            continue
        date_str = d.strftime("%Y%m%d")
        sep = "&" if "?" in base_url else "?"
        url = f"{base_url}{sep}date={date_str}"
        try:
            candidate = fetch_json(url, timeout=10.0)
            if isinstance(candidate, dict) and candidate.get("stat") == "OK":
                return candidate
        except Exception:
            continue
    return data if isinstance(data, dict) else {}


def fetch_twse_indices_and_sectors() -> dict[str, Any]:
    """Fetch TAIEX summary + all 37 TWSE sector indices (preferring same-day RWD over OpenAPI)."""
    taiex: dict[str, Any] = {}
    sectors: list[dict[str, Any]] = []
    date_iso = ""

    # 1. Primary: same-day real-time TWSE RWD MI_INDEX (type=IND)
    try:
        rwd = _fetch_twse_rwd_with_date_fallback(TWSE_MI_INDEX_IND_RWD_URL)
        if isinstance(rwd, dict) and rwd.get("stat") == "OK":
            date_iso = roc_to_iso(rwd.get("date", ""))
            for table in rwd.get("tables", []) or []:
                title = str(table.get("title", ""))
                if "價格指數(臺灣證券交易所)" not in title:
                    continue
                for row in table.get("data", []) or []:
                    if len(row) < 5:
                        continue
                    name = str(row[0]).strip()
                    close_val = parse_float(row[1])
                    neg = _is_negative_sign(row[2])
                    diff = parse_float(row[3])
                    if neg and diff > 0:
                        diff = -diff
                    pct = parse_float(row[4])
                    if neg and pct > 0:
                        pct = -pct
                    if name == "發行量加權股價指數":
                        taiex = {
                            "name": "加權指數",
                            "code": "TAIEX",
                            "date": date_iso,
                            "close": round(close_val, 2),
                            "change": round(diff, 2),
                            "change_pct": round(pct, 2),
                        }
                    if "類指數" in name and not name.startswith("未含") and "報酬" not in name:
                        sectors.append(
                            {
                                "name": name.replace("類指數", ""),
                                "full_name": name,
                                "close": round(close_val, 2),
                                "change": round(diff, 2),
                                "change_pct": round(pct, 2),
                            }
                        )
    except Exception:
        pass

    # 2. Fallback: TWSE OpenAPI MI_INDEX
    if not taiex:
        rows = fetch_json(TWSE_MI_INDEX_OPEN_URL, timeout=12.0)
        for row in rows or []:
            name = str(row.get("指數", "")).strip()
            if not date_iso and row.get("日期"):
                date_iso = roc_to_iso(row.get("日期", ""))
            close_val = parse_float(row.get("收盤指數"))
            neg = _is_negative_sign(row.get("漲跌"))
            diff = parse_float(row.get("漲跌點數"))
            if neg and diff > 0:
                diff = -diff
            pct = parse_float(row.get("漲跌百分比"))
            if neg and pct > 0:
                pct = -pct

            if name == "發行量加權股價指數":
                taiex = {
                    "name": "加權指數",
                    "code": "TAIEX",
                    "date": date_iso,
                    "close": round(close_val, 2),
                    "change": round(diff, 2),
                    "change_pct": round(pct, 2),
                }
            if "類指數" in name and not name.startswith("未含") and "報酬" not in name:
                sectors.append(
                    {
                        "name": name.replace("類指數", ""),
                        "full_name": name,
                        "close": round(close_val, 2),
                        "change": round(diff, 2),
                        "change_pct": round(pct, 2),
                    }
                )

    # Deduplicate sectors by name
    seen: set[str] = set()
    unique_sectors = []
    for s in sectors:
        if s["name"] not in seen and s["close"] > 0:
            seen.add(s["name"])
            unique_sectors.append(s)

    unique_sectors.sort(key=lambda x: x["change_pct"], reverse=True)
    return {
        "date": date_iso,
        "taiex": taiex,
        "sectors": unique_sectors,
    }


def _parse_fmtqik_rwd_rows(rows: list[list[Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows or []:
        if len(row) < 6:
            continue
        date_iso = roc_to_iso(row[0])
        close_val = parse_float(row[4])
        if not date_iso or close_val <= 0:
            continue
        out.append(
            {
                "date": date_iso,
                "close": round(close_val, 2),
                "change": round(parse_float(row[5]), 2),
                "trade_value_yi": round(parse_float(row[2]) / 1e8, 2),
                "volume_lots": int(round(parse_float(row[1]) / 1000.0)),
            }
        )
    return out


def fetch_twse_history() -> list[dict[str, Any]]:
    """Fetch recent daily TAIEX close & turnover (FMTQIK) preferring same-day RWD."""
    history: list[dict[str, Any]] = []
    try:
        rwd = fetch_json(TWSE_FMTQIK_RWD_URL, timeout=12.0)
        if isinstance(rwd, dict) and rwd.get("stat") == "OK":
            history.extend(_parse_fmtqik_rwd_rows(rwd.get("data", [])))
        if len(history) < 12:
            now = datetime.now(TAIPEI_TZ)
            first_of_month = now.replace(day=1)
            prev_month = (first_of_month - timedelta(days=1)).strftime("%Y%m01")
            prev_rwd = fetch_json(f"{TWSE_FMTQIK_RWD_URL}&date={prev_month}", timeout=10.0)
            if isinstance(prev_rwd, dict) and prev_rwd.get("stat") == "OK":
                prev_rows = _parse_fmtqik_rwd_rows(prev_rwd.get("data", []))
                seen_dates = {h["date"] for h in history}
                history = [r for r in prev_rows if r["date"] not in seen_dates] + history
        history.sort(key=lambda x: x["date"])
        if history:
            return history[-15:]
    except Exception:
        pass

    rows = fetch_json(TWSE_FMTQIK_URL, timeout=12.0)
    for row in rows or []:
        date_iso = roc_to_iso(row.get("Date", ""))
        close_val = parse_float(row.get("TAIEX"))
        if close_val <= 0:
            continue
        trade_value_ntd = parse_float(row.get("TradeValue"))
        history.append(
            {
                "date": date_iso,
                "close": round(close_val, 2),
                "change": round(parse_float(row.get("Change")), 2),
                "trade_value_yi": round(trade_value_ntd / 1e8, 2),  # 億元
                "volume_lots": int(round(parse_float(row.get("TradeVolume")) / 1000.0)),
            }
        )
    return history[-15:]


def fetch_twse_breadth_and_turnover() -> dict[str, Any]:
    """Fetch market breadth (advancers/decliners/limit-up/limit-down) & turnover."""
    data = _fetch_twse_rwd_with_date_fallback(TWSE_MI_INDEX_RWD_URL)
    date_iso = roc_to_iso(data.get("date", ""))
    breadth = {
        "date": date_iso,
        "stocks_up": 0,
        "stocks_limit_up": 0,
        "stocks_down": 0,
        "stocks_limit_down": 0,
        "stocks_flat": 0,
        "total_turnover_yi": 0.0,
        "stock_turnover_yi": 0.0,
        "etf_turnover_yi": 0.0,
    }

    for table in data.get("tables", []) or []:
        title = str(table.get("title", ""))
        rows = table.get("data", []) or []
        if "大盤統計資訊" in title:
            for r in rows:
                if len(r) < 2:
                    continue
                label = str(r[0])
                val_yi = round(parse_float(r[1]) / 1e8, 2)
                if "總計" in label:
                    breadth["total_turnover_yi"] = val_yi
                elif "一般股票" in label:
                    breadth["stock_turnover_yi"] = val_yi
                elif "ETF" in label:
                    breadth["etf_turnover_yi"] = val_yi
        elif "漲跌證券數合計" in title:
            for r in rows:
                if len(r) < 3:
                    continue
                label = str(r[0])
                stock_cell = str(r[2])
                count, limit_cnt = parse_breadth_cell(stock_cell)
                if "上漲" in label:
                    breadth["stocks_up"] = count
                    breadth["stocks_limit_up"] = limit_cnt
                elif "下跌" in label:
                    breadth["stocks_down"] = count
                    breadth["stocks_limit_down"] = limit_cnt
                elif "持平" in label:
                    breadth["stocks_flat"] = count

    if breadth["total_turnover_yi"] <= 0 and breadth["stock_turnover_yi"] > 0:
        breadth["total_turnover_yi"] = round(
            breadth["stock_turnover_yi"] + breadth["etf_turnover_yi"], 2
        )
    return breadth


def fetch_twse_all_stocks() -> dict[str, dict[str, Any]]:
    """Fetch daily OHLCV for all TWSE listed stocks (preferring same-day RWD MI_INDEX)."""
    stocks: dict[str, dict[str, Any]] = {}

    # 1. Primary: same-day real-time TWSE RWD MI_INDEX (type=ALLBUT0999)
    try:
        rwd = _fetch_twse_rwd_with_date_fallback(TWSE_MI_INDEX_ALL_RWD_URL)
        if isinstance(rwd, dict) and rwd.get("stat") == "OK":
            date_iso = roc_to_iso(rwd.get("date", ""))
            for table in rwd.get("tables", []) or []:
                title = str(table.get("title", ""))
                if "每日收盤行情" not in title:
                    continue
                for row in table.get("data", []) or []:
                    if len(row) < 11:
                        continue
                    code = str(row[0]).strip()
                    if not code:
                        continue
                    close_p = parse_float(row[8])
                    change = parse_float(row[10])
                    if _is_negative_sign(row[9]) and change > 0:
                        change = -change
                    prev_close = close_p - change if close_p > 0 else 0.0
                    change_pct = (change / prev_close * 100.0) if prev_close > 0 else 0.0
                    volume_shares = parse_int(row[2])
                    trade_value = parse_float(row[4])
                    stocks[code] = {
                        "code": code,
                        "name": str(row[1]).strip(),
                        "market": "TWSE",
                        "date": date_iso,
                        "open": round(parse_float(row[5]), 2),
                        "high": round(parse_float(row[6]), 2),
                        "low": round(parse_float(row[7]), 2),
                        "close": round(close_p, 2),
                        "change": round(change, 2),
                        "change_pct": round(change_pct, 2),
                        "volume_lots": int(round(volume_shares / 1000.0)),
                        "trade_value_yi": round(trade_value / 1e8, 2),
                        "transactions": parse_int(row[3]),
                    }
            if stocks:
                return stocks
    except Exception:
        pass

    # 2. Fallback: TWSE OpenAPI STOCK_DAY_ALL
    rows = fetch_json(TWSE_STOCK_DAY_ALL_URL, timeout=15.0)
    for row in rows or []:
        code = str(row.get("Code", "")).strip()
        if not code:
            continue
        close_p = parse_float(row.get("ClosingPrice"))
        change = parse_float(row.get("Change"))
        prev_close = close_p - change if close_p > 0 else 0.0
        change_pct = (change / prev_close * 100.0) if prev_close > 0 else 0.0
        volume_shares = parse_int(row.get("TradeVolume"))
        trade_value = parse_float(row.get("TradeValue"))
        stocks[code] = {
            "code": code,
            "name": str(row.get("Name", "")).strip(),
            "market": "TWSE",
            "date": roc_to_iso(row.get("Date", "")),
            "open": round(parse_float(row.get("OpeningPrice")), 2),
            "high": round(parse_float(row.get("HighestPrice")), 2),
            "low": round(parse_float(row.get("LowestPrice")), 2),
            "close": round(close_p, 2),
            "change": round(change, 2),
            "change_pct": round(change_pct, 2),
            "volume_lots": int(round(volume_shares / 1000.0)),
            "trade_value_yi": round(trade_value / 1e8, 2),
            "transactions": parse_int(row.get("Transaction")),
        }
    return stocks


def fetch_institutional_summary() -> dict[str, Any]:
    """Fetch BFI82U Three Institutional Investors daily net buy/sell (in 億元)."""
    data = _fetch_twse_rwd_with_date_fallback(TWSE_BFI82U_URL)
    date_iso = roc_to_iso(data.get("date", ""))
    result: dict[str, Any] = {
        "date": date_iso,
        "foreign_yi": 0.0,
        "trust_yi": 0.0,
        "dealer_self_yi": 0.0,
        "dealer_hedge_yi": 0.0,
        "dealer_total_yi": 0.0,
        "total_yi": 0.0,
        "breakdown": [],
    }
    for row in data.get("data", []) or []:
        if len(row) < 4:
            continue
        name = str(row[0]).strip()
        buy_yi = round(parse_float(row[1]) / 1e8, 2)
        sell_yi = round(parse_float(row[2]) / 1e8, 2)
        net_yi = round(parse_float(row[3]) / 1e8, 2)
        result["breakdown"].append(
            {"name": name, "buy_yi": buy_yi, "sell_yi": sell_yi, "net_yi": net_yi}
        )
        if "外資及陸資" in name:
            result["foreign_yi"] = round(result["foreign_yi"] + net_yi, 2)
        elif "外資自營商" in name:
            result["foreign_yi"] = round(result["foreign_yi"] + net_yi, 2)
        elif "投信" in name:
            result["trust_yi"] = net_yi
        elif "自營商(自行買賣)" in name:
            result["dealer_self_yi"] = net_yi
        elif "自營商(避險)" in name:
            result["dealer_hedge_yi"] = net_yi
        elif name == "合計":
            result["total_yi"] = net_yi

    result["dealer_total_yi"] = round(result["dealer_self_yi"] + result["dealer_hedge_yi"], 2)
    return result


def fetch_institutional_stocks() -> dict[str, Any]:
    """Fetch T86 per-stock institutional net buy/sell in lots (張)."""
    data = _fetch_twse_rwd_with_date_fallback(TWSE_T86_URL)
    date_iso = roc_to_iso(data.get("date", ""))
    by_code: dict[str, dict[str, Any]] = {}

    for row in data.get("data", []) or []:
        if len(row) < 19:
            continue
        code = str(row[0]).strip()
        name = str(row[1]).strip()
        foreign_net_shares = parse_int(row[4]) + parse_int(row[7])
        trust_net_shares = parse_int(row[10])
        dealer_net_shares = parse_int(row[11])
        total_net_shares = parse_int(row[18])

        by_code[code] = {
            "code": code,
            "name": name,
            "foreign_lots": int(round(foreign_net_shares / 1000.0)),
            "trust_lots": int(round(trust_net_shares / 1000.0)),
            "dealer_lots": int(round(dealer_net_shares / 1000.0)),
            "total_lots": int(round(total_net_shares / 1000.0)),
        }
    return {"date": date_iso, "by_code": by_code}


def fetch_margin_trading() -> dict[str, Any]:
    """Fetch MI_MARGN margin balance & short-selling daily changes."""
    data = _fetch_twse_rwd_with_date_fallback(TWSE_MI_MARGN_URL)
    date_iso = roc_to_iso(data.get("date", ""))
    result = {
        "date": date_iso,
        "margin_balance_yi": 0.0,
        "margin_change_yi": 0.0,
        "margin_lots": 0,
        "margin_lots_change": 0,
        "short_lots": 0,
        "short_lots_change": 0,
    }
    tables = data.get("tables", []) or []
    rows = tables[0].get("data", []) if tables else data.get("data", [])
    for row in rows or []:
        if len(row) < 6:
            continue
        label = str(row[0]).strip()
        prev_val = parse_float(row[4])
        curr_val = parse_float(row[5])
        diff = curr_val - prev_val
        if "融資金額" in label:
            # 單位：仟元 -> 億元 (divide by 100,000)
            result["margin_balance_yi"] = round(curr_val / 1e5, 2)
            result["margin_change_yi"] = round(diff / 1e5, 2)
        elif "融資(交易單位)" in label:
            result["margin_lots"] = int(round(curr_val))
            result["margin_lots_change"] = int(round(diff))
        elif "融券(交易單位)" in label:
            result["short_lots"] = int(round(curr_val))
            result["short_lots_change"] = int(round(diff))
    return result


def fetch_mops_announcements(limit: int = 80) -> list[dict[str, Any]]:
    """Fetch MOPS daily material announcements (公開資訊觀測站重大訊息)."""
    import html as _html

    rows = fetch_json(TWSE_MOPS_MATERIAL_URL, timeout=12.0)
    announcements: list[dict[str, Any]] = []

    tag_rules = [
        ("法說會", ("法說", "法人說明會", "業績發表")),
        ("營收財報", ("營收", "財報", "財務報告", "自結", "獲利", "EPS")),
        ("股利/除權息", ("股利", "配息", "配股", "除息", "除權")),
        ("庫藏股/增減資", ("庫藏股", "增資", "減資", "買回", "可轉債")),
        ("併購/投資", ("併購", "收購", "取得", "處分", "投資", "設廠")),
        ("董監/人事", ("董事", "股東會", "總經理", "董事長")),
    ]

    for raw in rows or []:
        row = {str(k).strip(): _html.unescape(str(v).strip()) for k, v in raw.items()}
        code = row.get("公司代號", "")
        company = row.get("公司名稱", "")
        subject = row.get("主旨", "")
        if not subject:
            continue
        speech_date = roc_to_iso(row.get("發言日期", ""))
        raw_time = row.get("發言時間", "").zfill(6)
        speech_time = (
            f"{raw_time[:2]}:{raw_time[2:4]}" if len(raw_time) >= 4 else raw_time
        )
        tags = []
        for label, keywords in tag_rules:
            if any(kw in subject for kw in keywords):
                tags.append(label)
        if not tags:
            tags.append("重訊公告")

        announcements.append(
            {
                "code": code,
                "company": company,
                "title": subject,
                "date": speech_date,
                "time": speech_time,
                "clause": row.get("符合條款", ""),
                "detail": row.get("說明", "")[:260],
                "tags": tags,
                "source": "MOPS 公開資訊觀測站",
                "url": f"https://mops.twse.com.tw/mops/web/t05sr01_1",
            }
        )

    # Sort newest time first
    announcements.sort(key=lambda x: (x["date"], x["time"]), reverse=True)
    return announcements[:limit]
