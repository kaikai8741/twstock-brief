#!/usr/bin/env python3
"""CLI entrypoint for TWStock Brief (Web Server + One-shot Briefing / Export / Push)."""
from __future__ import annotations

import argparse
import os
import sys

import uvicorn

from app.config import load_settings
from app.services.briefing import build_daily_briefing
from app.services.chip_screener import format_chip_screen_markdown, run_chip_moneyflow_screen
from app.services.formatter import format_html_report, format_markdown_report, format_push_message
from app.services.notifier import dispatch_notifications
from app.services.us_briefing import build_us_daily_briefing, format_us_html_report, format_us_markdown_report
from app.services.us_value_screener import format_us_value_markdown, run_us_value_screen
from app.services.value_screener import format_value_screen_markdown, run_value_screen
from app.storage import save_report_file


def cmd_serve(args: argparse.Namespace) -> int:
    host = args.host or os.environ.get("TWSTOCK_HOST", "0.0.0.0")
    port = args.port or int(os.environ.get("TWSTOCK_PORT", "8000"))
    uvicorn.run("app.main:app", host=host, port=port, reload=args.reload)
    return 0


def cmd_value(args: argparse.Namespace) -> int:
    res = run_value_screen(force_refresh=not args.use_cache, min_mos_pct=args.min_mos)
    md = format_value_screen_markdown(res)
    if args.save:
        date_str = res["meta"]["market_date"] or "today"
        path = save_report_file(f"twstock_value_{date_str}.md", md)
        print(f"[Saved Value Report] {path}", file=sys.stderr)
    print(md)
    return 0


def cmd_chips(args: argparse.Namespace) -> int:
    res = run_chip_moneyflow_screen(force_refresh=not args.use_cache)
    md = format_chip_screen_markdown(res)
    if args.save:
        date_str = res["meta"]["latest_date"] or "today"
        path = save_report_file(f"twstock_chips_{date_str}.md", md)
        print(f"[Saved Chip Report] {path}", file=sys.stderr)
    print(md)
    return 0


def cmd_us_brief(args: argparse.Namespace) -> int:
    briefing = build_us_daily_briefing(mode=args.mode, force_refresh=not args.use_cache)
    md = format_us_markdown_report(briefing)
    meta = briefing["meta"]
    if args.save or args.export_html:
        path = save_report_file(f"usstock_{meta['trading_date']}_{meta['mode']}.md", md)
        print(f"[Saved US Markdown] {path}", file=sys.stderr)
    if args.export_html:
        hpath = save_report_file(f"usstock_{meta['trading_date']}_{meta['mode']}.html", format_us_html_report(briefing))
        print(f"[Saved US HTML] {hpath}", file=sys.stderr)
    print(md)
    return 0


def cmd_us_value(args: argparse.Namespace) -> int:
    res = run_us_value_screen(force_refresh=not args.use_cache, min_mos_pct=args.min_mos)
    md = format_us_value_markdown(res)
    if args.save:
        date_str = (res["meta"].get("fetched_at") or "today")[:10]
        path = save_report_file(f"usstock_value_{date_str}.md", md)
        print(f"[Saved US Value Report] {path}", file=sys.stderr)
    print(md)
    return 0


def cmd_brief(args: argparse.Namespace) -> int:
    settings = load_settings()
    briefing = build_daily_briefing(
        mode=args.mode,
        force_refresh=not args.use_cache,
        use_ai=not args.no_ai,
    )
    meta = briefing["meta"]
    date_str = meta["trading_date"]
    mode_str = meta["mode"]

    md_text = format_markdown_report(briefing)
    if args.save or args.export_html:
        md_path = save_report_file(f"twstock_{date_str}_{mode_str}.md", md_text)
        print(f"[Saved Markdown] {md_path}", file=sys.stderr)
    if args.export_html:
        html_path = save_report_file(f"twstock_{date_str}_{mode_str}.html", format_html_report(briefing))
        print(f"[Saved HTML] {html_path}", file=sys.stderr)

    if args.format == "push":
        print(format_push_message(briefing))
    else:
        print(md_text)

    if args.push:
        channels = [c.strip() for c in args.channels.split(",") if c.strip()] if args.channels else None
        results = dispatch_notifications(briefing, settings.get("notifications") or {}, channels=channels)
        if not results:
            print("[Push] 尚未設定任何推播管道（請檢查 .env 或 data/settings.json）", file=sys.stderr)
            return 1
        for r in results:
            status = "OK" if r.get("ok") else "FAIL"
            print(f"[Push:{r['channel']}] {status} - {r.get('detail', '')}", file=sys.stderr)
        if not all(r.get("ok") for r in results):
            return 2

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="twstock-brief",
        description="台股每日重點戰情室 — 網頁儀表板、日報匯出與自動推播工具",
    )
    sub = parser.add_subparsers(dest="command")

    p_serve = sub.add_parser("serve", help="啟動網頁儀表板服務（預設）")
    p_serve.add_argument("--host", default=None, help="監聽位址（預設 0.0.0.0）")
    p_serve.add_argument("--port", type=int, default=None, help="連接埠（預設 8000）")
    p_serve.add_argument("--reload", action="store_true", help="開發模式自動重載")

    p_brief = sub.add_parser("brief", help="單次產出台股盤前或盤後日報（適合排程 / Cron / GitHub Actions）")
    p_brief.add_argument("--mode", choices=["auto", "premarket", "postmarket"], default="auto")
    p_brief.add_argument("--format", choices=["markdown", "push"], default="markdown")
    p_brief.add_argument("--save", action="store_true", help="將 Markdown 日報存檔至 data/reports/")
    p_brief.add_argument("--export-html", action="store_true", help="同時輸出列印版 HTML 至 data/reports/")
    p_brief.add_argument("--push", action="store_true", help="發送至已設定的 Discord/Telegram/LINE/Email")
    p_brief.add_argument("--channels", default="", help="指定推播管道（以逗號分隔，如 discord,telegram）")
    p_brief.add_argument("--use-cache", action="store_true", help="優先使用快取而不強制重抓")
    p_brief.add_argument("--no-ai", action="store_true", help="停用外部 AI，僅用內建規則引擎")

    p_value = sub.add_parser("value", help="執行全市場台股價值投資選股與四重估值分析")
    p_value.add_argument("--min-mos", type=float, default=12.0, help="最低安全邊際門檻 %%（預設 12.0）")
    p_value.add_argument("--save", action="store_true", help="將估值選股報告存檔至 data/reports/")
    p_value.add_argument("--use-cache", action="store_true", help="優先使用快取而不強制重抓")

    p_chips = sub.add_parser("chips", help="執行近 5 日籌碼資金流向與價值雙重共振選股")
    p_chips.add_argument("--save", action="store_true", help="將籌碼選股報告存檔至 data/reports/")
    p_chips.add_argument("--use-cache", action="store_true", help="優先使用快取而不強制重抓")

    p_us_brief = sub.add_parser("us-brief", help="單次產出美股盤前或盤後日報")
    p_us_brief.add_argument("--mode", choices=["auto", "premarket", "postmarket"], default="auto")
    p_us_brief.add_argument("--save", action="store_true", help="將美股 Markdown 日報存檔至 data/reports/")
    p_us_brief.add_argument("--export-html", action="store_true", help="同時輸出美股列印版 HTML")
    p_us_brief.add_argument("--use-cache", action="store_true", help="優先使用快取")

    p_us_val = sub.add_parser("us-value", help="執行美股標普藍籌價值投資選股與 FCF 四重估值")
    p_us_val.add_argument("--min-mos", type=float, default=10.0, help="最低安全邊際門檻 %%（預設 10.0）")
    p_us_val.add_argument("--save", action="store_true", help="將美股估值報告存檔至 data/reports/")
    p_us_val.add_argument("--use-cache", action="store_true", help="優先使用快取")

    args = parser.parse_args()
    if args.command == "brief":
        return cmd_brief(args)
    if args.command == "value":
        return cmd_value(args)
    if args.command == "chips":
        return cmd_chips(args)
    if args.command == "us-brief":
        return cmd_us_brief(args)
    if args.command == "us-value":
        return cmd_us_value(args)
    if args.command is None:
        args.host = None
        args.port = None
        args.reload = False
    return cmd_serve(args)


if __name__ == "__main__":
    raise SystemExit(main())
