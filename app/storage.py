"""Disk cache and historical briefing snapshot storage."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from app.config import CACHE_DIR, REPORTS_DIR, ensure_dirs


def read_cache(key: str, ttl_seconds: int = 300) -> dict[str, Any] | None:
    """Read a cached JSON payload if it is still fresh."""
    ensure_dirs()
    path = CACHE_DIR / f"{key}.json"
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        cached_at = payload.get("_cached_at", 0)
        if time.time() - cached_at <= ttl_seconds:
            return payload.get("data")
    except (json.JSONDecodeError, OSError):
        return None
    return None


def read_stale_cache(key: str) -> dict[str, Any] | None:
    """Fallback to stale cache when upstream APIs are temporarily unreachable."""
    ensure_dirs()
    path = CACHE_DIR / f"{key}.json"
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload.get("data")
    except (json.JSONDecodeError, OSError):
        return None


def write_cache(key: str, data: Any) -> None:
    ensure_dirs()
    path = CACHE_DIR / f"{key}.json"
    tmp_path = CACHE_DIR / f"{key}.json.tmp"
    payload = {"_cached_at": time.time(), "data": data}
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp_path.replace(path)


def save_report_file(filename: str, content: str) -> Path:
    ensure_dirs()
    path = REPORTS_DIR / filename
    path.write_text(content, encoding="utf-8")
    return path


def list_saved_reports() -> list[dict[str, Any]]:
    ensure_dirs()
    items = []
    for p in sorted(REPORTS_DIR.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.is_file() and p.suffix in (".md", ".html"):
            stat = p.stat()
            items.append(
                {
                    "filename": p.name,
                    "size": stat.st_size,
                    "updated_at": int(stat.st_mtime),
                }
            )
    return items[:30]
