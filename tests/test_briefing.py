"""Unit and API tests for TWStock Brief."""
from __future__ import annotations

import asyncio
import unittest
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from app.config import get_public_settings, mask_secret
from app.fetchers.http_client import parse_breadth_cell, parse_float, roc_to_iso
from app.services.ai_summary import build_rule_based_summary, generate_executive_summary
from app.services.briefing import _build_chip_rankings, _build_movers, detect_default_mode
from app.services.formatter import format_html_report, format_markdown_report, format_push_message

TAIPEI_TZ = ZoneInfo("Asia/Taipei")


def _sample_briefing() -> dict:
    return {
        "meta": {
            "mode": "postmarket",
            "mode_label": "盤後總整理",
            "trading_date": "2026-12-14",
            "generated_at": "2026-12-14 15:30",
            "fetched_at": "2026-12-14 15:30:00",
            "from_cache": False,
            "source_errors": {},
            "stock_universe_count": 1000,
        },
        "market": {
            "taiex": {"name": "加權指數", "close": 37028.17, "change": 213.78, "change_pct": 0.58, "date": "2026-12-14"},
            "taiex_history": [{"date": "2026-12-14", "close": 37028.17, "trade_value_yi": 6365.0}],
            "tpex": {"name": "櫃買指數", "close": 317.46, "change": 2.15, "change_pct": 0.68, "date": "2026-12-14"},
            "tpex_history": [],
            "breadth": {
                "stocks_up": 520,
                "stocks_limit_up": 14,
                "stocks_down": 380,
                "stocks_limit_down": 2,
                "stocks_flat": 80,
                "total_turnover_yi": 6365.0,
                "stock_turnover_yi": 5636.8,
                "etf_turnover_yi": 728.2,
            },
            "avg_5d_turnover_yi": 5800.0,
            "sectors": {
                "top": [{"name": "半導體", "full_name": "半導體類指數", "change_pct": 1.85}],
                "bottom": [{"name": "塑膠化工", "full_name": "塑膠化工類指數", "change_pct": -2.1}],
                "all": [],
            },
        },
        "chips": {
            "institutional": {
                "date": "2026-12-14",
                "foreign_yi": 249.07,
                "trust_yi": -20.83,
                "dealer_self_yi": -3.56,
                "dealer_hedge_yi": 5.10,
                "dealer_total_yi": 1.54,
                "total_yi": 229.79,
            },
            "margin": {
                "date": "2026-12-14",
                "margin_balance_yi": 4196.54,
                "margin_change_yi": -41.7,
                "short_lots": 215368,
                "short_lots_change": 12233,
            },
            "foreign_buy_top": [
                {"code": "2330", "name": "台積電", "close": 1100.0, "change_pct": 1.85, "foreign_lots": 12000, "trust_lots": 800, "dealer_lots": 200, "total_lots": 13000}
            ],
            "foreign_sell_top": [],
            "trust_buy_top": [],
            "both_buy_top": [
                {"code": "2330", "name": "台積電", "close": 1100.0, "change_pct": 1.85, "foreign_lots": 12000, "trust_lots": 800, "dealer_lots": 200, "total_lots": 13000}
            ],
        },
        "movers": {
            "strong": [
                {"code": "2330", "name": "台積電", "close": 1100.0, "change_pct": 1.85, "volume_lots": 35000, "trade_value_yi": 385.0, "inst_total_lots": 13000, "is_limit_up": False, "is_limit_down": False}
            ],
            "weak": [],
            "hot_turnover": [],
            "volume_leaders": [],
        },
        "watchlist": [
            {
                "code": "2330",
                "name": "台積電",
                "note": "權值龍頭",
                "market": "TWSE",
                "close": 1100.0,
                "change": 20.0,
                "change_pct": 1.85,
                "volume_lots": 35000,
                "foreign_lots": 12000,
                "trust_lots": 800,
                "inst_total_lots": 13000,
                "news": [],
                "announcements": [],
                "found": True,
            }
        ],
        "global_market": {
            "indicators": [
                {"symbol": "^SOX", "label": "費城半導體", "short": "SOX", "category": "index", "price": 5200.5, "change": 85.2, "change_pct": 1.67},
                {"symbol": "TSM", "label": "台積電 ADR", "short": "TSM ADR", "category": "adr", "price": 195.0, "change": 3.5, "change_pct": 1.83},
                {"symbol": "TWD=X", "label": "美元 / 台幣", "short": "USD/TWD", "category": "fx", "price": 32.45, "change": 0.05, "change_pct": 0.15},
            ],
            "tsm_adr_analysis": {
                "tsm_adr_usd": 195.0,
                "usd_twd": 32.45,
                "implied_2330_twd": 1265.6,
                "spot_2330_twd": 1100.0,
                "premium_pct": 15.05,
            },
        },
        "news": {
            "all_news": [
                {"id": "1", "title": "台積電先進製程需求強勁", "summary": "法人看好營運", "url": "https://example.com/1", "source": "鉅亨網", "bucket": "tw", "published_at": "12/14 14:30", "tags": ["AI/半導體"], "is_watchlist": True}
            ],
            "tw_count": 1,
            "us_count": 0,
            "watchlist_count": 1,
        },
        "mops": [
            {"code": "2330", "company": "台積電", "title": "公告召開法人說明會", "date": "2026-12-14", "time": "14:00", "clause": "第12款", "detail": "", "tags": ["法說會"], "url": "https://mops.twse.com.tw", "is_watchlist": True}
        ],
    }


class TestParsersAndHelpers(unittest.TestCase):
    def test_roc_to_iso(self):
        self.assertEqual(roc_to_iso("1151214"), "2026-12-14")
        self.assertEqual(roc_to_iso("115/01/05"), "2026-01-05")
        self.assertEqual(roc_to_iso("20261214"), "2026-12-14")

    def test_parse_float_and_breadth(self):
        self.assertAlmostEqual(parse_float("1,234.56"), 1234.56)
        self.assertAlmostEqual(parse_float("+3.25%"), 3.25)
        self.assertEqual(parse_float("--"), 0.0)
        self.assertEqual(parse_breadth_cell("354(11)"), (354, 11))
        self.assertEqual(parse_breadth_cell("4,246(24)"), (4246, 24))
        self.assertEqual(parse_breadth_cell("70"), (70, 0))

    def test_detect_default_mode(self):
        morning = datetime(2026, 12, 14, 8, 30, tzinfo=TAIPEI_TZ)  # Monday 08:30
        afternoon = datetime(2026, 12, 14, 15, 0, tzinfo=TAIPEI_TZ)  # Monday 15:00
        self.assertEqual(detect_default_mode(morning), "premarket")
        self.assertEqual(detect_default_mode(afternoon), "postmarket")

    def test_mask_secret(self):
        self.assertEqual(mask_secret(""), "")
        self.assertEqual(mask_secret("short"), "••••")
        self.assertEqual(mask_secret("AIzaSy1234567890abcd"), "AIza••••abcd")


class TestBriefingAndFormatters(unittest.TestCase):
    def test_movers_and_chip_rankings(self):
        stocks = {
            "2330": {"code": "2330", "name": "台積電", "close": 1100.0, "change_pct": 2.5, "volume_lots": 20000, "trade_value_yi": 220.0},
            "2603": {"code": "2603", "name": "長榮", "close": 210.0, "change_pct": 9.9, "volume_lots": 50000, "trade_value_yi": 105.0},
            "0050": {"code": "0050", "name": "元大台灣50", "close": 200.0, "change_pct": 1.2, "volume_lots": 80000, "trade_value_yi": 160.0},
        }
        inst = {
            "2330": {"code": "2330", "name": "台積電", "foreign_lots": 5000, "trust_lots": 600, "dealer_lots": 100, "total_lots": 5700},
            "2603": {"code": "2603", "name": "長榮", "foreign_lots": -2000, "trust_lots": 300, "dealer_lots": 0, "total_lots": -1700},
        }
        movers = _build_movers(stocks, inst)
        self.assertEqual(movers["strong"][0]["code"], "2603")
        self.assertTrue(movers["strong"][0]["is_limit_up"])
        # 0050 excluded from regular-stock strong list but included in volume_leaders
        self.assertEqual(movers["volume_leaders"][0]["code"], "0050")

        chips = _build_chip_rankings(inst, stocks)
        self.assertEqual(chips["both_buy_top"][0]["code"], "2330")
        self.assertEqual(chips["foreign_sell_top"][0]["code"], "2603")

    def test_rule_summary_and_formatters(self):
        b = _sample_briefing()
        b["summary"] = build_rule_based_summary(b, mode="postmarket")
        self.assertEqual(b["summary"]["sentiment"], "偏多")
        self.assertEqual(len(b["summary"]["bullets"]), 5)

        pre_sum = generate_executive_summary(b, ai_config={"provider": "none"}, mode="premarket")
        self.assertEqual(pre_sum["mode"], "premarket")
        self.assertEqual(pre_sum["source"], "rule_engine")

        md = format_markdown_report(b)
        self.assertIn("# 台股盤後總整理｜2026-12-14", md)
        self.assertIn("2330", md)
        self.assertIn("15.05%", md)

        push = format_push_message(b)
        self.assertIn("台股盤後總整理", push)
        self.assertLessEqual(len(push), 1800)

        html_doc = format_html_report(b)
        self.assertIn("<!DOCTYPE html>", html_doc)
        self.assertIn("台積電", html_doc)


class TestFastApiRoutes(unittest.TestCase):
    def test_health_and_mocked_briefing_endpoints(self):
        from app.main import export_html, export_markdown, get_briefing, health, serve_index

        sample = _sample_briefing()
        sample["summary"] = build_rule_based_summary(sample, mode="postmarket")

        r_health = asyncio.run(health())
        self.assertTrue(r_health["ok"])

        with patch("app.main.build_daily_briefing", return_value=sample):
            r_brief = asyncio.run(get_briefing(mode="postmarket", refresh=False, ai=True))
            self.assertEqual(r_brief["meta"]["trading_date"], "2026-12-14")

            r_md = asyncio.run(export_markdown(mode="postmarket", save=False))
            self.assertEqual(r_md.status_code, 200)
            self.assertIn("台股盤後總整理", r_md.body.decode("utf-8"))

            r_html = asyncio.run(export_html(mode="postmarket", save=False))
            self.assertEqual(r_html.status_code, 200)
            self.assertIn("台積電", r_html.body.decode("utf-8"))

        r_home = asyncio.run(serve_index())
        self.assertTrue(r_home.path.endswith("index.html"))


class TestValueScreener(unittest.TestCase):
    def test_quality_undervalued_compounder_passes_and_calculates_mos(self):
        from app.services.value_screener import evaluate_stock_value

        res = evaluate_stock_value(
            code="3617",
            quote={"name": "碩天", "close": 201.0, "change_pct": 0.5, "volume_lots": 500, "trade_value_yi": 1.0},
            val_row={"pe": 9.17, "pb": 1.79, "dividend_yield": 4.95},
            rev_row={"industry": "其他電子業", "rev_yoy_pct": 18.8, "rev_ytd_yoy_pct": 14.6},
            inc_row={"quarter": 3, "eps_cum": 19.18, "op_income_k": 2366990.0, "non_op_k": 51927.0, "net_income_k": 1844497.0},
            margin_row={"gross_margin_pct": 58.84, "op_margin_pct": 23.5},
            bal_row={"is_financial": False, "debt_ratio_pct": 32.0, "current_ratio_pct": 337.0, "bvps": 112.6, "equity_k": 11000000.0},
        )
        self.assertIsNotNone(res)
        self.assertFalse(res["is_peak_cycle"])
        self.assertGreater(res["valuations"]["margin_of_safety_pct"], 20.0)
        self.assertGreater(res["scores"]["quality"], 40.0)

    def test_rejects_non_operating_earnings_trap_and_margin_anomaly(self):
        from app.services.value_screener import evaluate_stock_value

        # Trap 1: Huge non-operating land sale inflates net income while core operating profit is tiny
        trap_non_op = evaluate_stock_value(
            code="9991",
            quote={"name": "賣地測試", "close": 50.0, "change_pct": 0.0, "volume_lots": 1000, "trade_value_yi": 0.5},
            val_row={"pe": 5.0, "pb": 1.0, "dividend_yield": 6.0},
            rev_row={"industry": "其他", "rev_yoy_pct": 5.0, "rev_ytd_yoy_pct": 5.0},
            inc_row={"quarter": 3, "eps_cum": 7.5, "op_income_k": 100000.0, "non_op_k": 900000.0, "net_income_k": 800000.0},
            margin_row={"gross_margin_pct": 20.0, "op_margin_pct": 8.0},
            bal_row={"is_financial": False, "debt_ratio_pct": 30.0, "current_ratio_pct": 200.0, "bvps": 50.0, "equity_k": 5000000.0},
        )
        self.assertIsNone(trap_non_op)

        # Trap 2: Operating margin exceeds gross margin (accounting anomaly)
        trap_margin = evaluate_stock_value(
            code="9992",
            quote={"name": "三率異常", "close": 46.0, "change_pct": 0.0, "volume_lots": 5000, "trade_value_yi": 2.3},
            val_row={"pe": 9.3, "pb": 1.6, "dividend_yield": 0.0},
            rev_row={"industry": "半導體業", "rev_yoy_pct": 50.0, "rev_ytd_yoy_pct": 40.0},
            inc_row={"quarter": 3, "eps_cum": 3.7, "op_income_k": 500000.0, "non_op_k": 10000.0, "net_income_k": 450000.0},
            margin_row={"gross_margin_pct": 31.5, "op_margin_pct": 49.3},
            bal_row={"is_financial": False, "debt_ratio_pct": 35.0, "current_ratio_pct": 250.0, "bvps": 28.5, "equity_k": 3000000.0},
        )
        self.assertIsNone(trap_margin)

    def test_flags_peak_cycle_memory_illusion_with_conservative_pe_cap(self):
        from app.services.value_screener import evaluate_stock_value

        cyc = evaluate_stock_value(
            code="4967",
            quote={"name": "十銓", "close": 197.0, "change_pct": 1.0, "volume_lots": 2000, "trade_value_yi": 3.9},
            val_row={"pe": 2.12, "pb": 1.21, "dividend_yield": 4.4},
            rev_row={"industry": "半導體業", "rev_yoy_pct": 26.7, "rev_ytd_yoy_pct": 88.6},
            inc_row={"quarter": 3, "eps_cum": 70.0, "op_income_k": 5000000.0, "non_op_k": 100000.0, "net_income_k": 4200000.0},
            margin_row={"gross_margin_pct": 43.6, "op_margin_pct": 39.2},
            bal_row={"is_financial": False, "debt_ratio_pct": 43.6, "current_ratio_pct": 210.0, "bvps": 162.8, "equity_k": 10000000.0},
        )
        self.assertIsNotNone(cyc)
        self.assertTrue(cyc["is_peak_cycle"])
        self.assertLessEqual(cyc["valuations"]["fair_pe_used"], 7.5)

    def test_historical_normal_pe_and_analyst_forward_eps_values_mainstream_leader(self):
        from app.services.value_screener import evaluate_stock_value

        # Mainstream semiconductor leader: TTM PE=20.6 looks "high" vs traditional stocks,
        # but is deeply discounted vs its OWN 4-year normal PE (22.8x) and NY EPS (150).
        tsmc = evaluate_stock_value(
            code="2330",
            quote={"name": "台積電", "close": 2020.0, "change_pct": 1.5, "volume_lots": 40000, "trade_value_yi": 808.0},
            val_row={"pe": 20.6, "pb": 7.5, "dividend_yield": 1.3},
            rev_row={"industry": "半導體業", "rev_yoy_pct": 35.0, "rev_ytd_yoy_pct": 45.0},
            inc_row={"quarter": 3, "eps_cum": 76.0, "op_income_k": 1200000000.0, "non_op_k": 50000000.0, "net_income_k": 1000000000.0},
            margin_row={"gross_margin_pct": 66.0, "op_margin_pct": 58.0},
            bal_row={"is_financial": False, "debt_ratio_pct": 30.0, "current_ratio_pct": 250.0, "bvps": 270.0, "equity_k": 5000000000.0},
            hist_row={"hist_pe_median": 22.8, "hist_pe_p25": 17.5, "hist_pe_p75": 26.5, "hist_pb_median": 6.2, "samples": 16},
            est_row={"eps_cy": 110.7, "eps_ny": 150.0, "market_cap_yi": 541986.0, "analyst_rating": "1.3 - Strong Buy"},
        )
        self.assertIsNotNone(tsmc)
        self.assertTrue(tsmc["has_reliable_hist_pe"])
        self.assertTrue(tsmc["has_analyst_est"])
        self.assertLess(tsmc["pe_vs_hist_pct"], -25.0)
        self.assertGreater(tsmc["valuations"]["margin_of_safety_pct"], 20.0)
        self.assertGreater(tsmc["scores"]["total"], 80.0)

        # Low-PE traditional stock trading right at its own historical normal PE (9x vs 9x)
        # should NOT score higher than a mainstream leader trading 34% below its own normal PE.
        trad = evaluate_stock_value(
            code="1999",
            quote={"name": "傳產測試", "close": 45.0, "change_pct": 0.0, "volume_lots": 500, "trade_value_yi": 0.25},
            val_row={"pe": 9.0, "pb": 1.1, "dividend_yield": 5.0},
            rev_row={"industry": "鋼鐵工業", "rev_yoy_pct": 2.0, "rev_ytd_yoy_pct": 1.0},
            inc_row={"quarter": 3, "eps_cum": 3.75, "op_income_k": 500000.0, "non_op_k": 20000.0, "net_income_k": 420000.0},
            margin_row={"gross_margin_pct": 14.0, "op_margin_pct": 7.0},
            bal_row={"is_financial": False, "debt_ratio_pct": 40.0, "current_ratio_pct": 180.0, "bvps": 40.9, "equity_k": 5000000.0},
            hist_row={"hist_pe_median": 9.0, "hist_pe_p25": 7.8, "hist_pe_p75": 10.5, "hist_pb_median": 1.0, "samples": 16},
        )
        self.assertIsNotNone(trad)
        self.assertGreater(tsmc["scores"]["total"], trad["scores"]["total"])

    def test_sanitizes_corrupted_analyst_eps_outliers(self):
        from app.services.value_screener import _sanitize_analyst_eps

        # Bogus CY=1.9 when TTM/conservative is 55, valid NY=107.8
        cy, ny = _sanitize_analyst_eps(1.9, 107.8, 55.0, 58.0)
        self.assertEqual(cy, 0.0)
        self.assertEqual(ny, 107.8)

        # Bogus NY=381 when CY=12 and TTM=10
        cy2, ny2 = _sanitize_analyst_eps(12.0, 381.0, 10.0, 10.5)
        self.assertEqual(cy2, 12.0)
        self.assertEqual(ny2, 0.0)

    def test_forward_peg_and_anti_falling_knife_trend_filter(self):
        from app.services.value_screener import evaluate_stock_value

        base_args = dict(
            quote={"name": "趨勢測試", "close": 500.0, "change_pct": 1.0, "volume_lots": 5000, "trade_value_yi": 25.0},
            val_row={"pe": 18.0, "pb": 3.2, "dividend_yield": 2.0},
            rev_row={"industry": "電腦及週邊設備業", "rev_yoy_pct": 25.0, "rev_ytd_yoy_pct": 30.0},
            inc_row={"quarter": 3, "eps_cum": 21.0, "op_income_k": 8000000.0, "non_op_k": 200000.0, "net_income_k": 6500000.0},
            margin_row={"gross_margin_pct": 28.0, "op_margin_pct": 15.0},
            bal_row={"is_financial": False, "debt_ratio_pct": 42.0, "current_ratio_pct": 190.0, "bvps": 156.0, "equity_k": 80000000.0},
            hist_row={"hist_pe_median": 20.0, "hist_pe_p25": 15.0, "hist_pe_p75": 24.0, "hist_pb_median": 3.5, "samples": 16},
        )

        # Case 1: Strong uptrend with attractive Forward PEG
        strong = evaluate_stock_value(
            code="3017",
            **base_args,
            est_row={
                "eps_cy": 30.0,
                "eps_ny": 42.0,
                "market_cap_yi": 2500.0,
                "ma50_diff_pct": 6.5,
                "ma200_diff_pct": 18.2,
                "ret_52w_pct": 45.0,
            },
        )
        self.assertIsNotNone(strong)
        self.assertFalse(strong["is_falling_knife"])
        self.assertEqual(strong["trend_label"], "多頭強勢")
        self.assertIsNotNone(strong["forward_peg"])
        self.assertLess(strong["forward_peg"], 0.6)

        # Case 2: Deep below MA200 -> flagged as falling knife
        knife = evaluate_stock_value(
            code="8210",
            **base_args,
            est_row={
                "eps_cy": 30.0,
                "eps_ny": 42.0,
                "market_cap_yi": 800.0,
                "ma50_diff_pct": -12.0,
                "ma200_diff_pct": -32.5,
                "ret_52w_pct": -28.0,
            },
        )
        self.assertIsNotNone(knife)
        self.assertTrue(knife["is_falling_knife"])
        self.assertEqual(knife["trend_label"], "空頭落刀")

        # Case 3: Healthy pullback above -18% MA200 with positive 52W return -> NOT falling knife
        pullback = evaluate_stock_value(
            code="2345",
            **base_args,
            est_row={
                "eps_cy": 30.0,
                "eps_ny": 42.0,
                "market_cap_yi": 5000.0,
                "ma50_diff_pct": -4.0,
                "ma200_diff_pct": -9.5,
                "ret_52w_pct": 25.0,
            },
        )
        self.assertIsNotNone(pullback)
        self.assertFalse(pullback["is_falling_knife"])
        self.assertEqual(pullback["trend_label"], "多頭拉回")

        # Case 4: Newly listed stock (< 10 quarterly samples out of 3Y) must NOT have reliable hist PE
        newly_listed_args = {**base_args, "hist_row": {"hist_pe_median": 24.0, "hist_pe_p25": 20.0, "hist_pe_p75": 28.0, "hist_pb_median": 4.0, "samples": 6}}
        newly_listed = evaluate_stock_value(code="6944", **newly_listed_args)
        self.assertIsNotNone(newly_listed)
        self.assertFalse(newly_listed["has_reliable_hist_pe"])


class TestUsMarketAndValue(unittest.TestCase):
    def test_us_value_screener_fcf_and_pe_models(self):
        from app.services.us_value_screener import evaluate_us_stock_value

        res = evaluate_us_stock_value(
            symbol="INTU",
            quote={
                "name": "Intuit Inc.",
                "sector": "科技",
                "price": 276.1,
                "change_pct": -1.2,
                "pe": 15.7,
                "forward_pe": 14.2,
                "pb": 5.0,
                "eps_ttm": 17.58,
                "eps_forward": 19.4,
                "bvps": 55.2,
                "dividend_yield": 1.4,
                "dividend_rate": 3.8,
                "market_cap_b": 78.0,
            },
            fund={
                "roe_pct": 25.6,
                "gross_margin_pct": 79.0,
                "op_margin_pct": 27.0,
                "revenue_growth_pct": 12.5,
                "fcf_per_share": 26.2,
                "fcf_b": 7.3,
                "target_mean_price": 410.0,
            },
        )
        self.assertIsNotNone(res)
        self.assertGreater(res["valuations"]["margin_of_safety_pct"], 15.0)
        self.assertIsNotNone(res["valuations"]["v_fcf"])

    def test_separate_us_page_route(self):
        from app.main import serve_us_page

        r_us = asyncio.run(serve_us_page())
        self.assertTrue(r_us.path.endswith("us.html"))


class TestChipMoneyFlowScreener(unittest.TestCase):
    def test_5d_co_buy_and_margin_drop_scores_high_with_value_confluence(self):
        from app.services.chip_screener import score_stock_chips

        flows = [
            {"f": 800, "t": 400, "d": 100, "tot": 1300},
            {"f": 600, "t": 350, "d": 50, "tot": 1000},
            {"f": 500, "t": 300, "d": 0, "tot": 800},
            {"f": 400, "t": 250, "d": 0, "tot": 650},
            {"f": 300, "t": 200, "d": 0, "tot": 500},
        ]
        val_eval = {
            "pe": 9.5,
            "pb": 1.3,
            "roe_pct": 18.0,
            "dividend_yield": 5.2,
            "rev_ytd_yoy_pct": 15.0,
            "is_peak_cycle": False,
            "is_vc_holding": False,
            "is_ky": False,
            "valuations": {"intrinsic_value": 280.0, "margin_of_safety_pct": 21.4},
            "scores": {"quality": 42.0, "valuation": 31.0, "total": 73.0},
        }
        res = score_stock_chips(
            code="2382",
            quote={"name": "廣達", "close": 220.0, "change_pct": 1.8, "volume_lots": 5000, "trade_value_yi": 11.0},
            daily_flows=flows,
            margin_row={"margin_balance": 5000, "margin_diff": -120, "margin_usage_pct": 8.0, "short_balance": 900, "short_diff": 50, "short_margin_ratio_pct": 18.0},
            industry="電腦及週邊設備業",
            value_eval=val_eval,
            turnover_rank=25,
        )
        self.assertIsNotNone(res)
        self.assertEqual(res["total_streak"], 5)
        self.assertEqual(res["trust_streak"], 5)
        self.assertEqual(res["turnover_rank"], 25)
        self.assertTrue(res["is_mainstream"])
        self.assertGreaterEqual(res["chip_score"], 85.0)
        self.assertIn("土洋合擊", res["signals"])
        self.assertIn("法人買＋融資減", res["signals"])
        self.assertGreaterEqual(res["confluence_score"], 78.0)

    def test_non_mainstream_filtered_and_outflow_signals_detected(self):
        from app.services.briefing import _build_chip_rankings
        from app.services.chip_screener import score_stock_chips

        # Thin small-cap ranked #220 with 1.2億 turnover -> NOT mainstream
        thin = score_stock_chips(
            code="9917",
            quote={"name": "中保科", "close": 105.0, "change_pct": 0.5, "volume_lots": 1100, "trade_value_yi": 1.2},
            daily_flows=[{"f": 100, "t": 50, "d": 0, "tot": 150}] * 5,
            margin_row=None,
            turnover_rank=220,
        )
        self.assertIsNotNone(thin)
        self.assertFalse(thin["is_mainstream"])

        # Mainstream stock under heavy institutional selling -> outflow signals
        outflow = score_stock_chips(
            code="2317",
            quote={"name": "鴻海", "close": 200.0, "change_pct": -2.5, "volume_lots": 30000, "trade_value_yi": 60.0},
            daily_flows=[{"f": -1200, "t": -400, "d": -100, "tot": -1700}] * 4 + [{"f": 100, "t": 0, "d": 0, "tot": 100}],
            margin_row={"margin_diff": 500},
            turnover_rank=12,
        )
        self.assertIsNotNone(outflow)
        self.assertTrue(outflow["is_mainstream"])
        self.assertEqual(outflow["total_sell_streak"], 4)
        self.assertIn("土洋同賣", outflow["signals"])
        self.assertIn("主力撤退", outflow["signals"])

        # Single-day rankings must exclude ETFs (00xxx)
        ranked = _build_chip_rankings(
            {
                "00406A": {"code": "00406A", "name": "主動ETF", "foreign_lots": 50000, "trust_lots": 0, "dealer_lots": 0, "total_lots": 50000},
                "2330": {"code": "2330", "name": "台積電", "foreign_lots": 2000, "trust_lots": 500, "dealer_lots": 0, "total_lots": 2500},
            },
            {"2330": {"close": 1000.0, "change_pct": 1.5, "volume_lots": 25000, "trade_value_yi": 250.0}},
        )
        self.assertEqual([r["code"] for r in ranked["foreign_buy_top"]], ["2330"])

    def test_taifex_tx_night_html_parser_and_premarket_summary(self):
        from app.fetchers.global_market import parse_taifex_tx_night_html
        from app.services.ai_summary import build_rule_based_summary

        sample_html = """
        <table>
          <tr><td>TX</td><td>202701/202702</td><td>10</td><td>12</td><td>8</td><td>11</td><td>▲1</td><td>▲10%</td></tr>
          <tr><td>TX</td><td>202701</td><td>38670</td><td>39766</td><td>38651</td><td>39571</td><td>▲842</td><td>▲2.17%</td></tr>
        </table>
        """
        parsed = parse_taifex_tx_night_html(sample_html, "2026-12-21")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["short"], "TX 202701")
        self.assertEqual(parsed["price"], 39571.0)
        self.assertEqual(parsed["change"], 842.0)
        self.assertEqual(parsed["change_pct"], 2.17)

        down_html = "<table><tr><td>TX</td><td>202701</td><td>39000</td><td>39100</td><td>38500</td><td>38600</td><td>▼250</td><td>▼0.64%</td></tr></table>"
        parsed_dn = parse_taifex_tx_night_html(down_html, "2026-12-21")
        self.assertEqual(parsed_dn["change"], -250.0)
        self.assertEqual(parsed_dn["change_pct"], -0.64)

        b = _sample_briefing()
        b["global_market"]["tx_night"] = parsed
        b["global_market"]["indicators"] = [parsed] + b["global_market"]["indicators"]
        summary = build_rule_based_summary(b, mode="premarket")
        self.assertIn("台指期夜盤", summary["headline"])
        self.assertIn("+842", summary["headline"])

    def test_theme_stock_evaluation_and_overextension_guard(self):
        from app.services.theme_screener import evaluate_theme_stock

        # Build a clean 65-day uptrend ending with a 20D breakout on 1.5x volume
        closes = [100.0 + i * 0.45 for i in range(64)] + [133.5]
        vols = [2_000_000.0] * 64 + [3_400_000.0]
        res = evaluate_theme_stock(
            code="2049",
            theme="機器人自動化",
            series={"closes": closes, "vols": vols},
            idx_ret20=1.0,
            idx_ret60=-5.0,
            quote={"name": "上銀", "change_pct": 3.5},
            inst_5d_lots=2500,
            inst_1d_lots=800,
        )
        self.assertIsNotNone(res)
        self.assertTrue(res["aligned"])
        self.assertTrue(res["is_breakout"])
        self.assertEqual(res["action_tag"], "🔥 放量突破買點")
        self.assertAlmostEqual(res["risk_plan"]["stop_loss"], round(133.5 * 0.90, 2))
        self.assertAlmostEqual(res["risk_plan"]["trail_stop"], round(133.5 * 0.82, 2))

        # Overextended vertical spike (>18% above MA20) must be flagged not to chase
        spike_closes = [100.0] * 60 + [105.0, 112.0, 120.0, 130.0, 142.0]
        spike = evaluate_theme_stock(
            code="4576",
            theme="機器人自動化",
            series={"closes": spike_closes, "vols": vols},
            idx_ret20=1.0,
            idx_ret60=-5.0,
            quote={"name": "大銀微系統", "change_pct": 9.2},
            inst_5d_lots=500,
            inst_1d_lots=100,
        )
        self.assertIsNotNone(spike)
        self.assertGreater(spike["bias_ma20"], 18.0)
        self.assertEqual(spike["action_tag"], "⚠️ 乖離過大等回測")

    def test_us_garp_trend_anti_knife_and_cyclical_guard(self):
        from app.services.us_value_screener import evaluate_us_stock_value

        # High-quality US compounder trading at 30x Fwd PE above MA200 -> should score strongly (not killed by old 22x cap)
        comp = evaluate_us_stock_value(
            "AVGO",
            {
                "name": "Broadcom", "sector": "半導體", "price": 300.0, "change_pct": 1.2,
                "market_cap_b": 1400.0, "pe": 38.0, "forward_pe": 28.0, "pb": 12.0,
                "eps_ttm": 7.9, "eps_forward": 10.7, "bvps": 25.0, "dividend_yield": 1.1,
            },
            {
                "roe_pct": 42.0, "gross_margin_pct": 65.0, "op_margin_pct": 35.0,
                "revenue_growth_pct": 24.0, "earnings_growth_pct": 28.0,
                "fcf_per_share": 8.5, "fcf_b": 38.0, "fcf_margin_pct": 30.0, "target_mean_price": 340.0,
            },
            {
                "ma50": 285.0, "ma200": 250.0, "ma200_diff_pct": 20.0, "above_ma200": True,
                "golden_cross": True, "ret_6m_pct": 22.0, "rs_6m_vs_spy": 14.0, "risk_adj_mom": 1.1,
            },
        )
        self.assertIsNotNone(comp)
        self.assertFalse(comp["is_cyclical_trap"])
        self.assertTrue(comp["trend"]["above_ma200"])
        self.assertLess(comp["forward_peg"], 1.5)
        self.assertGreater(comp["scores"]["total"], 70.0)

        # Cyclical memory ticker MU must be flagged as cyclical trap
        mu = evaluate_us_stock_value(
            "MU",
            {
                "name": "Micron", "sector": "半導體", "price": 200.0, "change_pct": 0.5,
                "market_cap_b": 220.0, "pe": 8.0, "forward_pe": 5.0, "pb": 3.0,
                "eps_ttm": 25.0, "eps_forward": 40.0, "bvps": 66.0, "dividend_yield": 0.4,
            },
            {
                "roe_pct": 45.0, "op_margin_pct": 35.0, "revenue_growth_pct": 180.0,
                "fcf_per_share": 10.0, "fcf_b": 11.0,
            },
            {"above_ma200": True, "ma200_diff_pct": 10.0, "ret_6m_pct": 5.0, "risk_adj_mom": 0.2},
        )
        self.assertIsNotNone(mu)
        self.assertTrue(mu["is_cyclical_trap"])

        # Falling knife below MA200 must carry quarantine trend label
        knife = evaluate_us_stock_value(
            "ADBE",
            {
                "name": "Adobe", "sector": "科技", "price": 210.0, "change_pct": -1.5,
                "market_cap_b": 90.0, "pe": 12.0, "forward_pe": 9.0, "pb": 6.0,
                "eps_ttm": 17.5, "eps_forward": 23.0, "bvps": 35.0, "dividend_yield": 0.0,
            },
            {"roe_pct": 55.0, "op_margin_pct": 36.0, "revenue_growth_pct": 10.0, "fcf_per_share": 18.0},
            {"above_ma200": False, "ma200_diff_pct": -22.0, "ret_6m_pct": -18.0, "risk_adj_mom": -0.8},
        )
        self.assertIsNotNone(knife)
        self.assertFalse(knife["trend"]["above_ma200"])
        self.assertIn("跌破年線", knife["trend"]["label"])

    def test_theme_screen_route_registered(self):
        from app.main import app as fastapi_app

        paths = {route.path for route in fastapi_app.routes}
        self.assertIn("/api/theme-screen", paths)
        self.assertIn("/api/export/theme-markdown", paths)

    def test_tpex_market_tagging_across_screeners(self):
        from app.services.chip_screener import score_stock_chips
        from app.services.theme_screener import TPEX_THEME_CODES, _theme_yf_symbol, evaluate_theme_stock
        from app.services.value_screener import evaluate_stock_value

        self.assertIn("8299", TPEX_THEME_CODES)
        self.assertEqual(_theme_yf_symbol("8299"), "8299.TWO")
        self.assertEqual(_theme_yf_symbol("2330"), "2330.TW")

        # Value screener preserves TPEX market field
        val = evaluate_stock_value(
            code="5274",
            quote={"name": "信驊", "market": "TPEX", "close": 3500.0, "change_pct": 1.2, "volume_lots": 400, "trade_value_yi": 14.0},
            val_row={"pe": 32.0, "pb": 12.0, "dividend_yield": 1.5},
            rev_row={"industry": "半導體業", "rev_yoy_pct": 35.0, "rev_ytd_yoy_pct": 40.0},
            inc_row={"year": 2026, "quarter": 3, "industry": "半導體業", "eps_cum": 85.0, "revenue_k": 5000000, "op_income_k": 2500000, "non_op_k": 100000, "net_income_k": 2200000},
            margin_row={"gross_margin_pct": 64.0, "op_margin_pct": 48.0},
            bal_row={"is_financial": False, "assets_k": 12000000, "liab_k": 2000000, "equity_k": 10000000, "debt_ratio_pct": 16.7, "current_ratio_pct": 420.0, "bvps": 290.0},
            hist_row={"hist_pe_median": 42.0, "hist_pe_p25": 34.0, "hist_pe_p75": 50.0, "hist_pb_median": 14.0, "samples": 12},
            est_row={"eps_cy": 115.0, "eps_ny": 150.0, "market_cap_yi": 1320.0, "ma50_diff_pct": 6.0, "ma200_diff_pct": 14.0, "ret_52w_pct": 30.0},
        )
        self.assertIsNotNone(val)
        self.assertEqual(val["market"], "TPEX")

        # Chip screener preserves TPEX market field
        chip = score_stock_chips(
            code="8299",
            quote={"name": "群聯", "market": "TPEX", "close": 1600.0, "change_pct": 3.0, "volume_lots": 2000, "trade_value_yi": 32.0},
            daily_flows=[{"f": 250, "t": 50, "d": 0, "tot": 300}] * 5,
            margin_row={"margin_diff": -50},
            turnover_rank=25,
        )
        self.assertIsNotNone(chip)
        self.assertEqual(chip["market"], "TPEX")

        # Theme screener tags TPEX market
        closes = [100.0 + i * 0.4 for i in range(65)]
        vols = [2_000_000.0] * 65
        th = evaluate_theme_stock("3324", "AI散熱電源", {"closes": closes, "vols": vols}, 1.0, -2.0, {"name": "雙鴻", "market": "TPEX", "change_pct": 2.0}, 500, 100)
        self.assertIsNotNone(th)
        self.assertEqual(th["market"], "TPEX")

    def test_daytrade_screener_rules_and_route(self):
        from app.main import app as fastapi_app
        from app.services.daytrade_screener import evaluate_daytrade_candidate, tw_tick_size

        # Route registration
        paths = {route.path for route in fastapi_app.routes}
        self.assertIn("/api/daytrade-screen", paths)
        self.assertIn("/api/export/daytrade-markdown", paths)

        # Official Taiwan tick steps
        self.assertEqual(tw_tick_size(45.0), 0.05)
        self.assertEqual(tw_tick_size(80.0), 0.1)
        self.assertEqual(tw_tick_size(300.0), 0.5)
        self.assertEqual(tw_tick_size(800.0), 1.0)
        self.assertEqual(tw_tick_size(1500.0), 5.0)

        # 1. Overheated Gap-Fail Short candidate (TPEx)
        c1 = evaluate_daytrade_candidate(
            code="8234",
            quote={"name": "新漢", "market": "TPEX", "close": 83.0, "change_pct": 5.0, "volume_lots": 15000, "trade_value_yi": 12.5},
            dt_row={"market": "TPEX", "can_short_dt": True, "dt_shares": 10000000, "dt_turnover_yi": 8.2},
            hist={"close": 83.0, "ma5": 76.0, "ma20": 70.0, "avg_val_5d_yi": 12.0, "vol_ratio": 1.6, "avg_amp_5d": 6.5, "today_amp": 7.1, "ret_1d": 5.0, "ret_5d": 12.0, "bias_ma20": 18.5},
        )
        self.assertIsNotNone(c1)
        self.assertEqual(c1["market"], "TPEX")
        self.assertEqual(c1["direction"], "SHORT")
        self.assertEqual(c1["direction_label"], "做空")
        self.assertEqual(c1["primary_strategy"], "S_B")
        self.assertTrue(c1["has_verified_strategy"])
        self.assertTrue(c1["is_gap_fail_short"])
        self.assertTrue(c1["is_overheated_fade"])
        self.assertFalse(c1["is_oversold_panic_long"])

        # 2. Short-banned stock (can_short_dt=False) must NOT enter short buckets, gets LONG L_3 strategy
        c2 = evaluate_daytrade_candidate(
            code="2408",
            quote={"name": "測試股", "market": "TWSE", "close": 80.0, "change_pct": -2.0, "volume_lots": 20000, "trade_value_yi": 16.0},
            dt_row={"market": "TWSE", "can_short_dt": False, "dt_shares": 8000000, "dt_turnover_yi": 6.4},
            hist={"close": 80.0, "ma5": 84.0, "ma20": 88.0, "avg_val_5d_yi": 15.0, "vol_ratio": 1.4, "avg_amp_5d": 5.2, "today_amp": 4.8, "ret_1d": -2.0, "ret_5d": -7.5, "bias_ma20": -9.1},
        )
        self.assertIsNotNone(c2)
        self.assertEqual(c2["direction"], "LONG")
        self.assertEqual(c2["direction_label"], "做多")
        self.assertEqual(c2["primary_strategy"], "L_3")
        self.assertTrue(c2["strategy_backtest"])
        self.assertFalse(c2["is_gap_fail_short"])
        self.assertFalse(c2["is_weak_orb_short"])
        self.assertTrue(c2["is_oversold_panic_long"])
        self.assertIn("僅限先買後賣", c2["tags"])

        # 3. Single-day washout (L_B) uses date-neutral wording (no 昨日/隔日)
        c3 = evaluate_daytrade_candidate(
            code="3034",
            quote={"name": "洗盤測試", "market": "TWSE", "close": 500.0, "change_pct": -4.2, "volume_lots": 5000, "trade_value_yi": 25.0},
            dt_row={"market": "TWSE", "can_short_dt": True, "dt_shares": 2000000, "dt_turnover_yi": 10.0},
            hist={"close": 500.0, "ma5": 510.0, "ma20": 505.0, "avg_val_5d_yi": 18.0, "vol_ratio": 1.3, "avg_amp_5d": 4.5, "today_amp": 5.0, "ret_1d": -4.2, "ret_5d": -2.0, "bias_ma20": -1.0},
        )
        self.assertIsNotNone(c3)
        self.assertEqual(c3["primary_strategy"], "L_B")
        self.assertNotIn("昨日", c3["playbook"])
        self.assertNotIn("隔日", c3["playbook"])
        self.assertNotIn("昨日", c3["playbook_sub"])

    def test_daytrade_session_dates_and_premarket_wording(self):
        from app.services.daytrade_screener import compute_next_trading_date

        # Weekend after holiday: base Thu 12-24, now Sat 12-26 -> Mon 12-28
        self.assertEqual(
            compute_next_trading_date("2026-12-24", datetime(2026, 12, 26, 22, 20, tzinfo=TAIPEI_TZ)),
            "2026-12-28",
        )
        # Weekday premarket morning: base Thu 12-24, now Mon 12-28 08:15 -> today Mon 12-28
        self.assertEqual(
            compute_next_trading_date("2026-12-24", datetime(2026, 12, 28, 8, 15, tzinfo=TAIPEI_TZ)),
            "2026-12-28",
        )
        # Weekday postmarket: base Mon 12-28, now Mon 12-28 15:40 -> Tue 12-29
        self.assertEqual(
            compute_next_trading_date("2026-12-28", datetime(2026, 12, 28, 15, 40, tzinfo=TAIPEI_TZ)),
            "2026-12-29",
        )
        # Holiday afternoon: base Thu 12-24, now Fri 12-25 15:40 -> Mon 12-28
        self.assertEqual(
            compute_next_trading_date("2026-12-24", datetime(2026, 12, 25, 15, 40, tzinfo=TAIPEI_TZ)),
            "2026-12-28",
        )

        # Premarket executive summary watchlist bullet should label prior-close movers as 前盤, not 今日
        b = _sample_briefing()
        pre_sum = build_rule_based_summary(b, mode="premarket")
        wl_bullets = [x["text"] for x in pre_sum["bullets"] if x["topic"] == "自選股雷達"]
        self.assertTrue(wl_bullets)
        self.assertIn("前盤波動焦點", wl_bullets[0])
        self.assertNotIn("今日波動焦點", wl_bullets[0])


if __name__ == "__main__":
    unittest.main()
