"""US stock market data fetchers (Yahoo Finance crumb session, indices, SPDR sectors, macro, fundamentals, news)."""
from __future__ import annotations

import http.cookiejar
import json
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.fetchers.http_client import USER_AGENT, fetch_json
from app.fetchers.news import _parse_cnyes_category, fetch_google_news_rss

NY_TZ = ZoneInfo("America/New_York")
TAIPEI_TZ = ZoneInfo("Asia/Taipei")

US_INDICES = [
    {"symbol": "^GSPC", "short": "S&P 500", "label": "標普 500"},
    {"symbol": "^IXIC", "short": "NASDAQ", "label": "那斯達克"},
    {"symbol": "^DJI", "short": "DOW", "label": "道瓊工業"},
    {"symbol": "^SOX", "short": "SOX", "label": "費城半導體"},
    {"symbol": "^RUT", "short": "Russell 2000", "label": "羅素 2000"},
]

US_MACRO = [
    {"symbol": "^TNX", "short": "US10Y", "label": "10年美債殖利率", "unit": "%", "category": "rate"},
    {"symbol": "DX-Y.NYB", "short": "DXY", "label": "美元指數", "unit": "", "category": "fx"},
    {"symbol": "^VIX", "short": "VIX", "label": "恐慌指數", "unit": "", "category": "sentiment"},
    {"symbol": "CL=F", "short": "WTI", "label": "WTI 原油", "unit": "USD", "category": "commodity"},
    {"symbol": "GC=F", "short": "GOLD", "label": "黃金期貨", "unit": "USD", "category": "commodity"},
    {"symbol": "BTC-USD", "short": "BTC", "label": "比特幣", "unit": "USD", "category": "crypto"},
    {"symbol": "TWD=X", "short": "USD/TWD", "label": "美元 / 台幣", "unit": "TWD", "category": "fx"},
]

US_SECTOR_ETFS = [
    {"symbol": "XLK", "name": "科技", "en": "Technology"},
    {"symbol": "XLF", "name": "金融", "en": "Financials"},
    {"symbol": "XLV", "name": "醫療保健", "en": "Health Care"},
    {"symbol": "XLC", "name": "通訊服務", "en": "Communication"},
    {"symbol": "XLY", "name": "非必需消費", "en": "Cons. Discretionary"},
    {"symbol": "XLP", "name": "必需消費", "en": "Cons. Staples"},
    {"symbol": "XLI", "name": "工業", "en": "Industrials"},
    {"symbol": "XLE", "name": "能源", "en": "Energy"},
    {"symbol": "XLB", "name": "原物料", "en": "Materials"},
    {"symbol": "XLU", "name": "公用事業", "en": "Utilities"},
    {"symbol": "XLRE", "name": "房地產", "en": "Real Estate"},
]

MEGA_TECH_SYMBOLS = ["NVDA", "AAPL", "MSFT", "GOOGL", "AMZN", "META", "TSLA", "AVGO", "TSM", "AMD"]

# Curated 116-stock premier S&P 500 / NASDAQ-100 blue-chip universe across all 11 GICS sectors
US_UNIVERSE: list[dict[str, str]] = [
    # Tech & Semis
    {"symbol": "AAPL", "sector": "科技"}, {"symbol": "MSFT", "sector": "科技"},
    {"symbol": "NVDA", "sector": "半導體"}, {"symbol": "AVGO", "sector": "半導體"},
    {"symbol": "TSM", "sector": "半導體"}, {"symbol": "AMD", "sector": "半導體"},
    {"symbol": "QCOM", "sector": "半導體"}, {"symbol": "TXN", "sector": "半導體"},
    {"symbol": "AMAT", "sector": "半導體"}, {"symbol": "LRCX", "sector": "半導體"},
    {"symbol": "KLAC", "sector": "半導體"}, {"symbol": "MU", "sector": "半導體"},
    {"symbol": "ORCL", "sector": "科技"}, {"symbol": "CRM", "sector": "科技"},
    {"symbol": "ADBE", "sector": "科技"}, {"symbol": "CSCO", "sector": "科技"},
    {"symbol": "ACN", "sector": "科技"}, {"symbol": "IBM", "sector": "科技"},
    {"symbol": "INTU", "sector": "科技"}, {"symbol": "ANET", "sector": "科技"},
    {"symbol": "NOW", "sector": "科技"}, {"symbol": "SNPS", "sector": "科技"},
    {"symbol": "CDNS", "sector": "科技"}, {"symbol": "PANW", "sector": "科技"},
    {"symbol": "CRWD", "sector": "科技"}, {"symbol": "FTNT", "sector": "科技"},
    {"symbol": "APH", "sector": "科技"}, {"symbol": "UBER", "sector": "科技"},
    {"symbol": "PLTR", "sector": "科技"}, {"symbol": "INTC", "sector": "半導體"},
    # Communications
    {"symbol": "GOOGL", "sector": "通訊服務"}, {"symbol": "META", "sector": "通訊服務"},
    {"symbol": "NFLX", "sector": "通訊服務"}, {"symbol": "DIS", "sector": "通訊服務"},
    {"symbol": "CMCSA", "sector": "通訊服務"}, {"symbol": "VZ", "sector": "通訊服務"},
    {"symbol": "T", "sector": "通訊服務"}, {"symbol": "TMUS", "sector": "通訊服務"},
    # Consumer Discretionary
    {"symbol": "AMZN", "sector": "非必需消費"}, {"symbol": "TSLA", "sector": "非必需消費"},
    {"symbol": "HD", "sector": "非必需消費"}, {"symbol": "LOW", "sector": "非必需消費"},
    {"symbol": "MCD", "sector": "非必需消費"}, {"symbol": "SBUX", "sector": "非必需消費"},
    {"symbol": "NKE", "sector": "非必需消費"}, {"symbol": "BKNG", "sector": "非必需消費"},
    {"symbol": "TJX", "sector": "非必需消費"}, {"symbol": "GM", "sector": "非必需消費"},
    {"symbol": "MELI", "sector": "非必需消費"}, {"symbol": "CMG", "sector": "非必需消費"},
    # Consumer Staples
    {"symbol": "WMT", "sector": "必需消費"}, {"symbol": "COST", "sector": "必需消費"},
    {"symbol": "PG", "sector": "必需消費"}, {"symbol": "KO", "sector": "必需消費"},
    {"symbol": "PEP", "sector": "必需消費"}, {"symbol": "PM", "sector": "必需消費"},
    {"symbol": "CL", "sector": "必需消費"}, {"symbol": "MDLZ", "sector": "必需消費"},
    # Healthcare
    {"symbol": "LLY", "sector": "醫療保健"}, {"symbol": "UNH", "sector": "醫療保健"},
    {"symbol": "JNJ", "sector": "醫療保健"}, {"symbol": "ABBV", "sector": "醫療保健"},
    {"symbol": "MRK", "sector": "醫療保健"}, {"symbol": "PFE", "sector": "醫療保健"},
    {"symbol": "TMO", "sector": "醫療保健"}, {"symbol": "ABT", "sector": "醫療保健"},
    {"symbol": "DHR", "sector": "醫療保健"}, {"symbol": "AMGN", "sector": "醫療保健"},
    {"symbol": "GILD", "sector": "醫療保健"}, {"symbol": "BMY", "sector": "醫療保健"},
    {"symbol": "CVS", "sector": "醫療保健"}, {"symbol": "CI", "sector": "醫療保健"},
    {"symbol": "ISRG", "sector": "醫療保健"}, {"symbol": "VRTX", "sector": "醫療保健"},
    {"symbol": "REGN", "sector": "醫療保健"}, {"symbol": "SYK", "sector": "醫療保健"},
    {"symbol": "BSX", "sector": "醫療保健"},
    # Financials
    {"symbol": "BRK-B", "sector": "金融"}, {"symbol": "JPM", "sector": "金融"},
    {"symbol": "BAC", "sector": "金融"}, {"symbol": "WFC", "sector": "金融"},
    {"symbol": "GS", "sector": "金融"}, {"symbol": "MS", "sector": "金融"},
    {"symbol": "V", "sector": "金融"}, {"symbol": "MA", "sector": "金融"},
    {"symbol": "AXP", "sector": "金融"}, {"symbol": "CB", "sector": "金融"},
    {"symbol": "PGR", "sector": "金融"}, {"symbol": "BLK", "sector": "金融"},
    {"symbol": "SPGI", "sector": "金融"}, {"symbol": "MCO", "sector": "金融"},
    {"symbol": "ICE", "sector": "金融"}, {"symbol": "KKR", "sector": "金融"},
    # Industrials
    {"symbol": "CAT", "sector": "工業"}, {"symbol": "DE", "sector": "工業"},
    {"symbol": "UNP", "sector": "工業"}, {"symbol": "HON", "sector": "工業"},
    {"symbol": "GE", "sector": "工業"}, {"symbol": "LMT", "sector": "工業"},
    {"symbol": "RTX", "sector": "工業"}, {"symbol": "UPS", "sector": "工業"},
    {"symbol": "ETN", "sector": "工業"}, {"symbol": "PH", "sector": "工業"},
    {"symbol": "TT", "sector": "工業"}, {"symbol": "PWR", "sector": "工業"},
    {"symbol": "GEV", "sector": "工業"},
    # Energy & Materials & Utilities
    {"symbol": "XOM", "sector": "能源"}, {"symbol": "CVX", "sector": "能源"},
    {"symbol": "COP", "sector": "能源"}, {"symbol": "SLB", "sector": "能源"},
    {"symbol": "EOG", "sector": "能源"}, {"symbol": "LIN", "sector": "原物料"},
    {"symbol": "NEE", "sector": "公用事業"}, {"symbol": "DUK", "sector": "公用事業"},
    {"symbol": "CEG", "sector": "公用事業"}, {"symbol": "VST", "sector": "公用事業"},
]

US_SECTOR_MAP = {x["symbol"]: x["sector"] for x in US_UNIVERSE}


class _YahooSession:
    """Thread-safe Yahoo Finance cookie + crumb session for v7/quote and v10/quoteSummary."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._opener: urllib.request.OpenerDirector | None = None
        self._crumb: str = ""
        self._created_at: float = 0.0

    def _ensure_session(self, force: bool = False) -> tuple[urllib.request.OpenerDirector, str]:
        with self._lock:
            if (
                not force
                and self._opener is not None
                and self._crumb
                and (time.time() - self._created_at < 1500)
            ):
                return self._opener, self._crumb

            cj = http.cookiejar.CookieJar()
            opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
            opener.addheaders = [("User-Agent", USER_AGENT), ("Accept", "*/*")]
            try:
                opener.open("https://fc.yahoo.com", timeout=6)
            except Exception:
                pass
            crumb = (
                opener.open("https://query1.finance.yahoo.com/v1/test/getcrumb", timeout=8)
                .read()
                .decode("utf-8", errors="ignore")
                .strip()
            )
            if not crumb:
                raise RuntimeError("Failed to obtain Yahoo Finance crumb")
            self._opener = opener
            self._crumb = crumb
            self._created_at = time.time()
            return opener, crumb

    def get_json(self, url_template: str, timeout: float = 10.0) -> Any:
        opener, crumb = self._ensure_session()
        url = url_template.format(crumb=urllib.parse.quote(crumb))
        try:
            with opener.open(url, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as err:
            if err.code == 401:
                opener, crumb = self._ensure_session(force=True)
                url = url_template.format(crumb=urllib.parse.quote(crumb))
                with opener.open(url, timeout=timeout) as resp:
                    return json.loads(resp.read().decode("utf-8", errors="replace"))
            raise


_yf_session = _YahooSession()


def fetch_yahoo_quotes_batch(symbols: list[str]) -> dict[str, dict[str, Any]]:
    """Fetch Yahoo v7/finance/quote in batches of 45 symbols."""
    unique = list(dict.fromkeys(s.strip().upper() for s in symbols if s.strip()))
    if not unique:
        return {}

    quotes: dict[str, dict[str, Any]] = {}
    batch_size = 45
    for i in range(0, len(unique), batch_size):
        chunk = unique[i : i + batch_size]
        sym_str = urllib.parse.quote(",".join(chunk), safe=",^=-")
        url_tpl = f"https://query1.finance.yahoo.com/v7/finance/quote?symbols={sym_str}&crumb={{crumb}}"
        data = _yf_session.get_json(url_tpl, timeout=12.0)
        for row in data.get("quoteResponse", {}).get("result", []) or []:
            sym = str(row.get("symbol", "")).upper()
            if not sym:
                continue
            price = float(row.get("regularMarketPrice") or 0.0)
            change = float(row.get("regularMarketChange") or 0.0)
            change_pct = float(row.get("regularMarketChangePercent") or 0.0)
            vol = int(row.get("regularMarketVolume") or 0)
            avg_vol = int(row.get("averageDailyVolume3Month") or 0)
            vol_ratio = round(vol / avg_vol, 2) if avg_vol > 0 else 0.0
            mcap = float(row.get("marketCap") or 0.0)

            # Yahoo returns dividendYield either as percentage (e.g. 0.32 or 2.85) or decimal depending on field
            raw_dy = row.get("trailingAnnualDividendYield")
            if raw_dy is not None:
                div_yield_pct = float(raw_dy) * 100.0
            else:
                div_yield_pct = float(row.get("dividendYield") or 0.0)

            quotes[sym] = {
                "symbol": sym,
                "name": row.get("shortName") or row.get("longName") or sym,
                "sector": US_SECTOR_MAP.get(sym, "美股"),
                "price": round(price, 3 if sym == "TWD=X" else 2),
                "change": round(change, 3 if sym == "TWD=X" else 2),
                "change_pct": round(change_pct, 2),
                "volume": vol,
                "avg_volume": avg_vol,
                "volume_ratio": vol_ratio,
                "market_cap_b": round(mcap / 1e9, 1) if mcap > 0 else 0.0,
                "pe": round(float(row.get("trailingPE") or 0.0), 2),
                "forward_pe": round(float(row.get("forwardPE") or 0.0), 2),
                "pb": round(float(row.get("priceToBook") or 0.0), 2),
                "eps_ttm": round(float(row.get("epsTrailingTwelveMonths") or 0.0), 2),
                "eps_forward": round(float(row.get("epsForward") or 0.0), 2),
                "bvps": round(float(row.get("bookValue") or 0.0), 2),
                "dividend_yield": round(div_yield_pct, 2),
                "dividend_rate": round(float(row.get("trailingAnnualDividendRate") or 0.0), 2),
                "high_52w": round(float(row.get("fiftyTwoWeekHigh") or 0.0), 2),
                "low_52w": round(float(row.get("fiftyTwoWeekLow") or 0.0), 2),
                "market_time": int(row.get("regularMarketTime") or 0),
                "market_state": str(row.get("marketState") or ""),
            }

    # Fallback via v8/chart for FX/index symbols occasionally omitted by v7 batch (e.g. TWD=X)
    for sym in ("TWD=X", "DX-Y.NYB", "^TNX", "^VIX"):
        if sym in unique and (sym not in quotes or quotes[sym].get("price", 0) <= 0):
            try:
                url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?interval=1d&range=5d"
                cdata = fetch_json(url, timeout=7.0)
                res = (cdata.get("chart", {}).get("result") or [{}])[0]
                meta = res.get("meta") or {}
                closes = [c for c in ((res.get("indicators", {}).get("quote") or [{}])[0].get("close") or []) if c is not None]
                price = float(meta.get("regularMarketPrice") or (closes[-1] if closes else 0.0))
                prev = float(closes[-2] if len(closes) >= 2 else (meta.get("chartPreviousClose") or price))
                chg = price - prev if prev else 0.0
                pct = (chg / prev * 100.0) if prev else 0.0
                dec = 3 if sym == "TWD=X" else 2
                quotes[sym] = {
                    "symbol": sym,
                    "name": sym,
                    "sector": "宏觀",
                    "price": round(price, dec),
                    "change": round(chg, dec),
                    "change_pct": round(pct, 2),
                    "volume": 0,
                    "avg_volume": 0,
                    "volume_ratio": 0.0,
                    "market_cap_b": 0.0,
                    "pe": 0.0,
                    "forward_pe": 0.0,
                    "pb": 0.0,
                    "eps_ttm": 0.0,
                    "eps_forward": 0.0,
                    "bvps": 0.0,
                    "dividend_yield": 0.0,
                    "dividend_rate": 0.0,
                    "high_52w": 0.0,
                    "low_52w": 0.0,
                    "market_time": int(meta.get("regularMarketTime") or 0),
                    "market_state": "",
                }
            except Exception:
                pass
    return quotes


def fetch_yahoo_sparklines(symbols: list[str]) -> dict[str, list[float]]:
    """Fetch 5-day close arrays for index sparklines concurrently."""
    out: dict[str, list[float]] = {}

    def _get(sym: str) -> tuple[str, list[float]]:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?interval=1d&range=1mo"
        data = fetch_json(url, timeout=8.0)
        res = (data.get("chart", {}).get("result") or [{}])[0]
        closes = [
            round(float(x), 2)
            for x in ((res.get("indicators", {}).get("quote") or [{}])[0].get("close") or [])
            if x is not None
        ]
        return sym, closes[-12:]

    with ThreadPoolExecutor(max_workers=5) as pool:
        for fut in as_completed([pool.submit(_get, s) for s in symbols]):
            try:
                sym, arr = fut.result()
                out[sym] = arr
            except Exception:
                pass
    return out


def fetch_yahoo_fundamentals_batch(symbols: list[str]) -> dict[str, dict[str, Any]]:
    """Fetch Yahoo v10 quoteSummary financialData + defaultKeyStatistics concurrently."""
    out: dict[str, dict[str, Any]] = {}

    def _raw(obj: Any, key: str, default: float | None = None) -> float | None:
        val = (obj or {}).get(key)
        if isinstance(val, dict):
            v = val.get("raw")
            return float(v) if v is not None else default
        if isinstance(val, (int, float)):
            return float(val)
        return default

    def _fetch_one(sym: str) -> tuple[str, dict[str, Any]]:
        url_tpl = (
            f"https://query1.finance.yahoo.com/v10/finance/quoteSummary/{urllib.parse.quote(sym)}"
            f"?modules=financialData,defaultKeyStatistics,assetProfile&crumb={{crumb}}"
        )
        data = _yf_session.get_json(url_tpl, timeout=9.0)
        res = (data.get("quoteSummary", {}).get("result") or [{}])[0]
        fd = res.get("financialData") or {}
        ks = res.get("defaultKeyStatistics") or {}
        ap = res.get("assetProfile") or {}

        shares = _raw(ks, "sharesOutstanding", 0.0) or 0.0
        fin_currency = str(fd.get("financialCurrency") or "USD").upper()
        fcf = _raw(fd, "freeCashflow")
        ocf = _raw(fd, "operatingCashflow")
        total_rev = _raw(fd, "totalRevenue")
        fcf_per_share = (
            round(fcf / shares, 2)
            if (fin_currency == "USD" and fcf is not None and shares > 0)
            else None
        )
        fcf_margin_pct = (
            round(fcf / total_rev * 100.0, 1)
            if (fcf is not None and total_rev and total_rev > 0)
            else None
        )

        roe = _raw(fd, "returnOnEquity")
        gm = _raw(fd, "grossMargins")
        om = _raw(fd, "operatingMargins")
        pm = _raw(fd, "profitMargins")
        rev_g = _raw(fd, "revenueGrowth")
        earn_g = _raw(fd, "earningsGrowth")
        dte = _raw(fd, "debtToEquity")
        cr = _raw(fd, "currentRatio")
        target = _raw(fd, "targetMeanPrice")

        return sym, {
            "sector_en": ap.get("sector") or "",
            "industry_en": ap.get("industry") or "",
            "roe_pct": round(roe * 100.0, 2) if roe is not None else None,
            "gross_margin_pct": round(gm * 100.0, 2) if gm is not None else None,
            "op_margin_pct": round(om * 100.0, 2) if om is not None else None,
            "profit_margin_pct": round(pm * 100.0, 2) if pm is not None else None,
            "revenue_growth_pct": round(rev_g * 100.0, 1) if rev_g is not None else None,
            "earnings_growth_pct": round(earn_g * 100.0, 1) if earn_g is not None else None,
            "debt_to_equity": round(dte, 1) if dte is not None else None,
            "current_ratio": round(cr, 2) if cr is not None else None,
            "fcf_b": round(fcf / 1e9, 2) if (fin_currency == "USD" and fcf is not None) else None,
            "ocf_b": round(ocf / 1e9, 2) if (fin_currency == "USD" and ocf is not None) else None,
            "revenue_b": round(total_rev / 1e9, 2) if (fin_currency == "USD" and total_rev) else None,
            "fcf_margin_pct": fcf_margin_pct,
            "fcf_per_share": fcf_per_share,
            "target_mean_price": round(target, 2) if target is not None else None,
            "shares_m": round(shares / 1e6, 1) if shares > 0 else 0.0,
        }

    with ThreadPoolExecutor(max_workers=12) as pool:
        futs = [pool.submit(_fetch_one, s) for s in symbols]
        for fut in as_completed(futs):
            try:
                sym, info = fut.result()
                out[sym] = info
            except Exception:
                pass
    return out


def fetch_yahoo_trend_batch(symbols: list[str]) -> dict[str, dict[str, Any]]:
    """Fetch 1-year daily closes concurrently to compute MA50/MA200, 6M/12M-1M momentum, and RS vs SPY."""
    import math
    import statistics

    unique = list(dict.fromkeys(["SPY"] + [s.strip().upper() for s in symbols if s.strip()]))
    raw_closes: dict[str, list[float]] = {}

    def _get(sym: str) -> tuple[str, list[float]]:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?interval=1d&range=1y"
        data = fetch_json(url, timeout=8.0)
        res = (data.get("chart", {}).get("result") or [{}])[0]
        q = (res.get("indicators", {}).get("quote") or [{}])[0]
        adj = (res.get("indicators", {}).get("adjclose") or [{}])[0].get("adjclose")
        src = adj if (adj and sum(1 for x in adj if x is not None) > 120) else (q.get("close") or [])
        closes = [float(x) for x in src if x is not None and float(x) > 0]
        return sym, closes

    with ThreadPoolExecutor(max_workers=14) as pool:
        for fut in as_completed([pool.submit(_get, s) for s in unique]):
            try:
                sym, arr = fut.result()
                if len(arr) >= 65:
                    raw_closes[sym] = arr
            except Exception:
                pass

    spy_arr = raw_closes.get("SPY") or []
    spy_ret_6m = ((spy_arr[-1] / spy_arr[-127] - 1.0) * 100.0) if len(spy_arr) >= 127 else 0.0

    out: dict[str, dict[str, Any]] = {}
    for sym, arr in raw_closes.items():
        cl = arr[-1]
        n = len(arr)
        ma50 = sum(arr[-50:]) / 50.0 if n >= 50 else cl
        ma200 = sum(arr[-200:]) / 200.0 if n >= 200 else (sum(arr) / n)
        ma200_diff = (cl / ma200 - 1.0) * 100.0 if ma200 > 0 else 0.0
        ma50_diff = (cl / ma50 - 1.0) * 100.0 if ma50 > 0 else 0.0
        ret_1m = ((cl / arr[-22] - 1.0) * 100.0) if n >= 22 else 0.0
        ret_3m = ((cl / arr[-64] - 1.0) * 100.0) if n >= 64 else 0.0
        ret_6m = ((cl / arr[-127] - 1.0) * 100.0) if n >= 127 else ((cl / arr[0] - 1.0) * 100.0)
        ret_12m = ((cl / arr[0] - 1.0) * 100.0) if n >= 200 else ret_6m
        mom_12_1 = (((1.0 + ret_12m / 100.0) / (1.0 + ret_1m / 100.0) - 1.0) * 100.0) if ret_1m > -80.0 else ret_6m

        # 60-day annualized volatility for risk-adjusted momentum
        daily_rets = [arr[k] / arr[k - 1] - 1.0 for k in range(max(1, n - 60), n) if arr[k - 1] > 0]
        ann_vol = max(statistics.stdev(daily_rets) * math.sqrt(252.0), 0.12) if len(daily_rets) >= 20 else 0.28
        risk_adj_mom = round((mom_12_1 / 100.0) / ann_vol, 2)

        out[sym] = {
            "ma50": round(ma50, 2),
            "ma200": round(ma200, 2),
            "ma50_diff_pct": round(ma50_diff, 1),
            "ma200_diff_pct": round(ma200_diff, 1),
            "above_ma200": cl > ma200,
            "above_ma50": cl > ma50,
            "golden_cross": cl > ma50 > ma200,
            "ret_3m_pct": round(ret_3m, 1),
            "ret_6m_pct": round(ret_6m, 1),
            "ret_12m_pct": round(ret_12m, 1),
            "mom_12_1_pct": round(mom_12_1, 1),
            "rs_6m_vs_spy": round(ret_6m - spy_ret_6m, 1),
            "ann_vol_pct": round(ann_vol * 100.0, 1),
            "risk_adj_mom": risk_adj_mom,
        }
    return out


def fetch_us_news() -> list[dict[str, Any]]:
    """Fetch Traditional Chinese US stock news from cnyes + Google News RSS fallback."""
    items: list[dict[str, Any]] = []
    try:
        items = _parse_cnyes_category(
            "https://api.cnyes.com/media/api/v1/newslist/category/us_stock?limit=25",
            bucket="us",
        )
    except Exception:
        pass

    if len(items) < 8:
        try:
            rss = fetch_google_news_rss("美股 聯準會 OR 輝達 OR 蘋果 OR 標普500", limit=15, bucket="us")
            items.extend(rss)
        except Exception:
            pass

    return items[:25]


def search_us_tickers(query: str, limit: int = 10) -> list[dict[str, Any]]:
    """Search US equity/ETF symbols via Yahoo Finance autocomplete API."""
    q = query.strip()
    if not q:
        return []
    url = (
        f"https://query1.finance.yahoo.com/v1/finance/search?q={urllib.parse.quote(q)}"
        f"&quotesCount={limit}&newsCount=0&enableFuzzyQuery=false"
    )
    try:
        data = fetch_json(url, timeout=6.0)
        results = []
        for row in data.get("quotes", []) or []:
            qtype = row.get("quoteType", "")
            if qtype not in ("EQUITY", "ETF"):
                continue
            sym = str(row.get("symbol", "")).upper()
            if "." in sym and not sym.endswith("-B"):
                # Prioritize primary US listings
                continue
            results.append(
                {
                    "code": sym,
                    "name": row.get("shortname") or row.get("longname") or sym,
                    "exchange": row.get("exchDisp") or row.get("exchange") or "US",
                    "type": qtype,
                }
            )
        return results[:limit]
    except Exception:
        # Fallback to local US_UNIVERSE match
        uq = q.upper()
        return [
            {"code": x["symbol"], "name": x["symbol"], "exchange": x["sector"], "type": "EQUITY"}
            for x in US_UNIVERSE
            if uq in x["symbol"]
        ][:limit]
