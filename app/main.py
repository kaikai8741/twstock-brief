"""FastAPI web server and REST API for TWStock Brief."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import BASE_DIR, get_public_settings, load_settings, save_settings
from app.fetchers.us_market import search_us_tickers
from app.services.briefing import build_daily_briefing, search_stock_universe
from app.services.chip_screener import format_chip_screen_markdown, run_chip_moneyflow_screen
from app.services.daytrade_screener import format_daytrade_screen_markdown, run_daytrade_screen
from app.services.formatter import format_html_report, format_markdown_report
from app.services.notifier import dispatch_notifications
from app.services.scheduler import scheduler
from app.services.theme_screener import format_theme_screen_markdown, run_theme_rotation_screen
from app.services.us_briefing import (
    build_us_daily_briefing,
    format_us_html_report,
    format_us_markdown_report,
)
from app.services.us_value_screener import format_us_value_markdown, run_us_value_screen
from app.services.value_screener import format_value_screen_markdown, run_value_screen
from app.storage import list_saved_reports, save_report_file

STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    scheduler.start()
    yield
    await scheduler.stop()


app = FastAPI(
    title="台股每日重點戰情室 TWStock Brief",
    description="每日自動化整理台股盤前早報與盤後總整理，節省資訊蒐集時間。",
    version="1.0.0",
    lifespan=lifespan,
)


class WatchlistAddRequest(BaseModel):
    code: str = Field(..., min_length=2, max_length=10)
    name: str = ""
    note: str = ""


class SettingsUpdateRequest(BaseModel):
    ai: dict[str, Any] | None = None
    notifications: dict[str, Any] | None = None
    schedule: dict[str, Any] | None = None
    cache_ttl_seconds: int | None = None


class PushRequest(BaseModel):
    mode: str = "auto"
    channels: list[str] | None = None


@app.get("/api/health")
async def health() -> dict[str, Any]:
    settings = load_settings()
    return {
        "ok": True,
        "scheduler_enabled": settings.get("schedule", {}).get("enabled", False),
        "last_execution": scheduler.last_execution,
    }


@app.get("/api/briefing")
async def get_briefing(
    mode: str = Query("auto", pattern="^(auto|premarket|postmarket)$"),
    refresh: bool = Query(False),
    ai: bool = Query(True),
) -> dict[str, Any]:
    return await asyncio.to_thread(
        build_daily_briefing,
        mode=mode,
        force_refresh=refresh,
        use_ai=ai,
    )


@app.get("/api/value-screen")
async def get_value_screen(
    refresh: bool = Query(False),
    min_mos: float = Query(12.0, ge=0.0, le=60.0),
) -> dict[str, Any]:
    return await asyncio.to_thread(
        run_value_screen,
        force_refresh=refresh,
        min_mos_pct=min_mos,
    )


@app.get("/api/export/value-markdown")
async def export_value_markdown(
    refresh: bool = Query(False),
    save: bool = Query(False),
) -> PlainTextResponse:
    res = await asyncio.to_thread(run_value_screen, force_refresh=refresh)
    md = format_value_screen_markdown(res)
    filename = f"twstock_value_{res['meta']['market_date']}.md"
    if save:
        save_report_file(filename, md)
    return PlainTextResponse(
        content=md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@app.get("/api/chip-screen")
async def get_chip_screen(refresh: bool = Query(False)) -> dict[str, Any]:
    return await asyncio.to_thread(run_chip_moneyflow_screen, force_refresh=refresh)


@app.get("/api/export/chip-markdown")
async def export_chip_markdown(
    refresh: bool = Query(False),
    save: bool = Query(False),
) -> PlainTextResponse:
    res = await asyncio.to_thread(run_chip_moneyflow_screen, force_refresh=refresh)
    md = format_chip_screen_markdown(res)
    filename = f"twstock_chips_{res['meta']['latest_date']}.md"
    if save:
        save_report_file(filename, md)
    return PlainTextResponse(
        content=md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@app.get("/api/theme-screen")
async def get_theme_screen(refresh: bool = Query(False)) -> dict[str, Any]:
    return await asyncio.to_thread(run_theme_rotation_screen, force_refresh=refresh)


@app.get("/api/export/theme-markdown")
async def export_theme_markdown(
    refresh: bool = Query(False),
    save: bool = Query(False),
) -> PlainTextResponse:
    res = await asyncio.to_thread(run_theme_rotation_screen, force_refresh=refresh)
    md = format_theme_screen_markdown(res)
    filename = f"twstock_themes_{res['meta'].get('chip_date', 'latest')}.md"
    if save:
        save_report_file(filename, md)
    return PlainTextResponse(
        content=md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@app.get("/api/daytrade-screen")
async def get_daytrade_screen(refresh: bool = Query(False)) -> dict[str, Any]:
    return await asyncio.to_thread(run_daytrade_screen, force_refresh=refresh)


@app.get("/api/export/daytrade-markdown")
async def export_daytrade_markdown(
    refresh: bool = Query(False),
    save: bool = Query(False),
) -> PlainTextResponse:
    res = await asyncio.to_thread(run_daytrade_screen, force_refresh=refresh)
    md = format_daytrade_screen_markdown(res)
    filename = f"twstock_daytrade_{res['meta'].get('twse_dt_date', 'latest')}.md"
    if save:
        save_report_file(filename, md)
    return PlainTextResponse(
        content=md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@app.get("/api/export/markdown")
async def export_markdown(
    mode: str = Query("auto", pattern="^(auto|premarket|postmarket)$"),
    save: bool = Query(False),
) -> PlainTextResponse:
    briefing = await asyncio.to_thread(build_daily_briefing, mode=mode, force_refresh=False, use_ai=True)
    md = format_markdown_report(briefing)
    filename = f"twstock_{briefing['meta']['trading_date']}_{briefing['meta']['mode']}.md"
    if save:
        save_report_file(filename, md)
    return PlainTextResponse(
        content=md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@app.get("/api/export/html")
async def export_html(
    mode: str = Query("auto", pattern="^(auto|premarket|postmarket)$"),
    save: bool = Query(False),
) -> HTMLResponse:
    briefing = await asyncio.to_thread(build_daily_briefing, mode=mode, force_refresh=False, use_ai=True)
    html_doc = format_html_report(briefing)
    filename = f"twstock_{briefing['meta']['trading_date']}_{briefing['meta']['mode']}.html"
    if save:
        save_report_file(filename, html_doc)
    return HTMLResponse(
        content=html_doc,
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@app.get("/api/stocks/search")
async def search_stocks(q: str = Query(..., min_length=1, max_length=20)) -> dict[str, Any]:
    results = await asyncio.to_thread(search_stock_universe, q, 12)
    return {"query": q, "results": results}


@app.get("/api/settings")
async def read_settings() -> dict[str, Any]:
    return get_public_settings(load_settings())


@app.put("/api/settings")
async def update_settings(payload: SettingsUpdateRequest) -> dict[str, Any]:
    updates: dict[str, Any] = {}
    for section in ("ai", "notifications", "schedule"):
        raw = getattr(payload, section)
        if isinstance(raw, dict):
            cleaned = {}
            for k, v in raw.items():
                # Skip masked placeholder values so existing secrets are preserved
                if isinstance(v, str) and "••••" in v:
                    continue
                if k.startswith("has_"):
                    continue
                cleaned[k] = v
            updates[section] = cleaned
    if payload.cache_ttl_seconds is not None:
        updates["cache_ttl_seconds"] = max(60, min(3600, int(payload.cache_ttl_seconds)))

    saved = save_settings(updates)
    return {"ok": True, "settings": get_public_settings(saved)}


@app.post("/api/watchlist")
async def add_watchlist_item(req: WatchlistAddRequest) -> dict[str, Any]:
    code = req.code.strip().upper()
    settings = load_settings()
    wl = list(settings.get("watchlist") or [])

    # Update if already exists, else append
    updated = False
    for item in wl:
        if str(item.get("code", "")).upper() == code:
            if req.name:
                item["name"] = req.name.strip()
            if req.note:
                item["note"] = req.note.strip()
            updated = True
            break

    if not updated:
        name = req.name.strip()
        if not name:
            matches = await asyncio.to_thread(search_stock_universe, code, 5)
            exact = next((m for m in matches if m["code"].upper() == code), None)
            if exact:
                name = exact["name"]
        wl.append({"code": code, "name": name or code, "note": req.note.strip()})

    save_settings({"watchlist": wl})
    return {"ok": True, "watchlist": wl}


@app.delete("/api/watchlist/{code}")
async def remove_watchlist_item(code: str) -> dict[str, Any]:
    target = code.strip().upper()
    settings = load_settings()
    wl = [w for w in (settings.get("watchlist") or []) if str(w.get("code", "")).upper() != target]
    save_settings({"watchlist": wl})
    return {"ok": True, "watchlist": wl}


@app.post("/api/notify/send")
async def send_push_notification(req: PushRequest) -> dict[str, Any]:
    settings = load_settings()
    briefing = await asyncio.to_thread(build_daily_briefing, mode=req.mode, force_refresh=False, use_ai=True)
    results = await asyncio.to_thread(
        dispatch_notifications,
        briefing,
        settings.get("notifications") or {},
        req.channels,
    )
    if not results:
        raise HTTPException(
            status_code=400,
            detail="尚未設定任何推播管道（請先在設定面板填入 Discord / Telegram / LINE / Email 資訊）。",
        )
    return {"ok": all(r.get("ok") for r in results), "results": results}


@app.get("/api/reports")
async def get_saved_reports() -> dict[str, Any]:
    return {"reports": list_saved_reports()}


# === US Stock Market Dedicated API Routes ===
@app.get("/api/us/briefing")
async def get_us_briefing(
    mode: str = Query("auto", pattern="^(auto|premarket|postmarket)$"),
    refresh: bool = Query(False),
) -> dict[str, Any]:
    return await asyncio.to_thread(build_us_daily_briefing, mode=mode, force_refresh=refresh)


@app.get("/api/us/value-screen")
async def get_us_value_screen(
    refresh: bool = Query(False),
    min_mos: float = Query(10.0, ge=0.0, le=60.0),
) -> dict[str, Any]:
    return await asyncio.to_thread(run_us_value_screen, force_refresh=refresh, min_mos_pct=min_mos)


@app.get("/api/us/export/markdown")
async def export_us_markdown(
    mode: str = Query("auto", pattern="^(auto|premarket|postmarket)$"),
    save: bool = Query(False),
) -> PlainTextResponse:
    briefing = await asyncio.to_thread(build_us_daily_briefing, mode=mode, force_refresh=False)
    md = format_us_markdown_report(briefing)
    filename = f"usstock_{briefing['meta']['trading_date']}_{briefing['meta']['mode']}.md"
    if save:
        save_report_file(filename, md)
    return PlainTextResponse(
        content=md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@app.get("/api/us/export/html")
async def export_us_html(
    mode: str = Query("auto", pattern="^(auto|premarket|postmarket)$"),
    save: bool = Query(False),
) -> HTMLResponse:
    briefing = await asyncio.to_thread(build_us_daily_briefing, mode=mode, force_refresh=False)
    doc = format_us_html_report(briefing)
    filename = f"usstock_{briefing['meta']['trading_date']}_{briefing['meta']['mode']}.html"
    if save:
        save_report_file(filename, doc)
    return HTMLResponse(
        content=doc,
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@app.get("/api/us/export/value-markdown")
async def export_us_value_markdown(
    refresh: bool = Query(False),
    save: bool = Query(False),
) -> PlainTextResponse:
    res = await asyncio.to_thread(run_us_value_screen, force_refresh=refresh)
    md = format_us_value_markdown(res)
    filename = f"usstock_value_{res['meta']['fetched_at'][:10]}.md"
    if save:
        save_report_file(filename, md)
    return PlainTextResponse(
        content=md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@app.get("/api/us/stocks/search")
async def search_us_stocks(q: str = Query(..., min_length=1, max_length=20)) -> dict[str, Any]:
    results = await asyncio.to_thread(search_us_tickers, q, 10)
    return {"query": q, "results": results}


@app.post("/api/us/watchlist")
async def add_us_watchlist_item(req: WatchlistAddRequest) -> dict[str, Any]:
    code = req.code.strip().upper()
    settings = load_settings()
    wl = list(settings.get("us_watchlist") or [])

    updated = False
    for item in wl:
        if str(item.get("code", "")).upper() == code:
            if req.name:
                item["name"] = req.name.strip()
            if req.note:
                item["note"] = req.note.strip()
            updated = True
            break

    if not updated:
        wl.append({"code": code, "name": req.name.strip() or code, "note": req.note.strip()})

    save_settings({"us_watchlist": wl})
    return {"ok": True, "us_watchlist": wl}


@app.delete("/api/us/watchlist/{code}")
async def remove_us_watchlist_item(code: str) -> dict[str, Any]:
    target = code.strip().upper()
    settings = load_settings()
    wl = [w for w in (settings.get("us_watchlist") or []) if str(w.get("code", "")).upper() != target]
    save_settings({"us_watchlist": wl})
    return {"ok": True, "us_watchlist": wl}


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
async def serve_index() -> FileResponse:
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="Frontend index.html not found")
    return FileResponse(str(index_file))


@app.get("/us", include_in_schema=False)
async def serve_us_page() -> FileResponse:
    us_file = STATIC_DIR / "us.html"
    if not us_file.exists():
        raise HTTPException(status_code=404, detail="Frontend us.html not found")
    return FileResponse(str(us_file))
