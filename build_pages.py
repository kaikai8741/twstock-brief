#!/usr/bin/env python3
"""Build a self-contained static GitHub Pages site (dist/) with live Taiwan & US data."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

from app.config import BASE_DIR
from app.services.briefing import build_daily_briefing
from app.services.chip_screener import format_chip_screen_markdown, run_chip_moneyflow_screen
from app.services.daytrade_screener import format_daytrade_screen_markdown, run_daytrade_screen
from app.services.formatter import format_html_report, format_markdown_report
from app.services.theme_screener import format_theme_screen_markdown, run_theme_rotation_screen
from app.services.us_briefing import (
    build_us_daily_briefing,
    format_us_html_report,
    format_us_markdown_report,
)
from app.services.us_value_screener import format_us_value_markdown, run_us_value_screen
from app.services.value_screener import format_value_screen_markdown, run_value_screen

STATIC_DIR = BASE_DIR / "static"
DIST_DIR = BASE_DIR / "dist"


def _asset_version(fname: str) -> str:
    data = (STATIC_DIR / fname).read_bytes()
    return hashlib.sha256(data).hexdigest()[:8]


def _patch_html_for_static_pages(html_text: str, asset_versions: dict[str, str] | None = None) -> str:
    """Rewrite absolute /static/, /, /us paths to relative paths, add cache-busters & inject STATIC_MODE flag."""
    patched = html_text.replace('href="/static/', 'href="./static/')
    patched = patched.replace('src="/static/', 'src="./static/')
    versions = asset_versions or {f: _asset_version(f) for f in ("styles.css", "app.js", "us.js")}
    for fname, ver in versions.items():
        patched = patched.replace(f'./static/{fname}"', f'./static/{fname}?v={ver}"')
    patched = patched.replace('href="/" class="market-nav-link', 'href="./index.html" class="market-nav-link')
    patched = patched.replace('href="/us" class="market-nav-link', 'href="./us.html" class="market-nav-link')
    flag_script = "<script>window.STATIC_MODE = true;</script>\n"
    patched = patched.replace("</head>", f"  {flag_script}</head>", 1)
    return patched


def build_static_site(use_cache: bool = False, use_ai: bool = True) -> Path:
    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR)
    (DIST_DIR / "static").mkdir(parents=True, exist_ok=True)
    (DIST_DIR / "data").mkdir(parents=True, exist_ok=True)
    (DIST_DIR / "reports").mkdir(parents=True, exist_ok=True)

    # Copy CSS/JS assets and compute cache-busting hashes
    asset_versions: dict[str, str] = {}
    for fname in ("styles.css", "app.js", "us.js"):
        shutil.copy2(STATIC_DIR / fname, DIST_DIR / "static" / fname)
        asset_versions[fname] = _asset_version(fname)

    # Write static-adapted Taiwan & US HTML entrypoints
    for html_name in ("index.html", "us.html"):
        raw_html = (STATIC_DIR / html_name).read_text(encoding="utf-8")
        (DIST_DIR / html_name).write_text(_patch_html_for_static_pages(raw_html, asset_versions), encoding="utf-8")

    # Disable Jekyll on GitHub Pages
    (DIST_DIR / ".nojekyll").write_text("", encoding="utf-8")

    def _dump(rel_path: str, payload: object) -> None:
        (DIST_DIR / rel_path).write_text(
            json.dumps(payload, ensure_ascii=False),
            encoding="utf-8",
        )

    # 1. Taiwan briefings (premarket & postmarket share raw bundle cache)
    tw_post = build_daily_briefing(mode="postmarket", force_refresh=not use_cache, use_ai=use_ai)
    tw_pre = build_daily_briefing(mode="premarket", force_refresh=False, use_ai=use_ai)
    _dump("data/tw_postmarket.json", tw_post)
    _dump("data/tw_premarket.json", tw_pre)
    (DIST_DIR / "reports" / "tw_postmarket.md").write_text(format_markdown_report(tw_post), encoding="utf-8")
    (DIST_DIR / "reports" / "tw_postmarket.html").write_text(format_html_report(tw_post), encoding="utf-8")

    # 2. Taiwan value, strong-theme rotation, & 5-day chip screeners
    # (tw_val refreshes TWSE+TPEx fundamentals; tw_themes refreshes 5-day T86+TPEx flows;
    #  tw_chips reuses those fresh caches so TPEx isn't hit twice in the same run)
    tw_val = run_value_screen(force_refresh=not use_cache)
    tw_themes = run_theme_rotation_screen(force_refresh=not use_cache)
    tw_chips = run_chip_moneyflow_screen(force_refresh=False)
    tw_daytrade = run_daytrade_screen(force_refresh=not use_cache)
    _dump("data/tw_value.json", tw_val)
    _dump("data/tw_themes.json", tw_themes)
    _dump("data/tw_chips.json", tw_chips)
    _dump("data/tw_daytrade.json", tw_daytrade)
    (DIST_DIR / "reports" / "tw_value.md").write_text(format_value_screen_markdown(tw_val), encoding="utf-8")
    (DIST_DIR / "reports" / "tw_themes.md").write_text(format_theme_screen_markdown(tw_themes), encoding="utf-8")
    (DIST_DIR / "reports" / "tw_chips.md").write_text(format_chip_screen_markdown(tw_chips), encoding="utf-8")
    (DIST_DIR / "reports" / "tw_daytrade.md").write_text(format_daytrade_screen_markdown(tw_daytrade), encoding="utf-8")

    # 3. US briefings & US value screener
    us_post = build_us_daily_briefing(mode="postmarket", force_refresh=not use_cache)
    us_pre = build_us_daily_briefing(mode="premarket", force_refresh=False)
    us_val = run_us_value_screen(force_refresh=not use_cache)
    _dump("data/us_postmarket.json", us_post)
    _dump("data/us_premarket.json", us_pre)
    _dump("data/us_value.json", us_val)
    (DIST_DIR / "reports" / "us_postmarket.md").write_text(format_us_markdown_report(us_post), encoding="utf-8")
    (DIST_DIR / "reports" / "us_postmarket.html").write_text(format_us_html_report(us_post), encoding="utf-8")
    (DIST_DIR / "reports" / "us_value.md").write_text(format_us_value_markdown(us_val), encoding="utf-8")

    return DIST_DIR


def main() -> int:
    parser = argparse.ArgumentParser(description="建置 GitHub Pages 靜態台股＋美股戰情室網站")
    parser.add_argument("--use-cache", action="store_true", help="優先使用本地快取加速測試建置")
    parser.add_argument("--no-ai", action="store_true", help="停用外部 AI 摘要，僅用免費內建引擎")
    args = parser.parse_args()
    out = build_static_site(use_cache=args.use_cache, use_ai=not args.no_ai)
    print(f"[OK] Built GitHub Pages static site at: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
