"""Built-in Taipei-timezone weekday background scheduler for pre/post-market briefings."""
from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.config import load_settings
from app.services.briefing import build_daily_briefing
from app.services.formatter import format_html_report, format_markdown_report
from app.services.notifier import dispatch_notifications
from app.storage import save_report_file

TAIPEI_TZ = ZoneInfo("Asia/Taipei")


class DailyBriefingScheduler:
    """Checks every 30s in Asia/Taipei time and runs premarket/postmarket jobs on weekdays."""

    def __init__(self) -> None:
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._last_run_keys: set[str] = set()
        self.last_execution: dict[str, Any] | None = None

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _run_job(self, mode: str) -> None:
        settings = load_settings()
        briefing = await asyncio.to_thread(
            build_daily_briefing, mode=mode, force_refresh=True, use_ai=True
        )
        trading_date = briefing["meta"]["trading_date"]
        save_report_file(f"{trading_date}_{mode}.md", format_markdown_report(briefing))
        save_report_file(f"{trading_date}_{mode}.html", format_html_report(briefing))

        push_results: list[dict[str, Any]] = []
        if settings.get("schedule", {}).get("push_on_schedule", True):
            push_results = await asyncio.to_thread(
                dispatch_notifications, briefing, settings.get("notifications") or {}
            )

        self.last_execution = {
            "mode": mode,
            "trading_date": trading_date,
            "ran_at": datetime.now(TAIPEI_TZ).strftime("%Y-%m-%d %H:%M:%S"),
            "push_results": push_results,
        }

    async def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                settings = load_settings()
                sched = settings.get("schedule") or {}
                if sched.get("enabled"):
                    now = datetime.now(TAIPEI_TZ)
                    if now.weekday() < 5:  # Mon-Fri
                        hhmm = now.strftime("%H:%M")
                        today = now.strftime("%Y-%m-%d")
                        for mode, target_time in (
                            ("premarket", sched.get("premarket_time", "08:15")),
                            ("postmarket", sched.get("postmarket_time", "15:30")),
                        ):
                            run_key = f"{today}:{mode}:{target_time}"
                            if hhmm == target_time and run_key not in self._last_run_keys:
                                self._last_run_keys.add(run_key)
                                await self._run_job(mode)
            except Exception:
                pass
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=30.0)
            except asyncio.TimeoutError:
                continue


scheduler = DailyBriefingScheduler()
