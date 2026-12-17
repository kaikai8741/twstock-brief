"""Shared HTTP utilities and Taiwan financial parsing helpers."""
from __future__ import annotations

import json
import re
import ssl
import urllib.error
import urllib.request
from typing import Any

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/128.0.0.0 Safari/537.36"
)


def _build_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    return ctx


def fetch_text(
    url: str,
    timeout: float = 10.0,
    headers: dict[str, str] | None = None,
    retries: int = 1,
) -> str:
    req_headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if headers:
        req_headers.update(headers)

    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=req_headers)
            with urllib.request.urlopen(req, timeout=timeout, context=_build_ssl_context()) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except Exception as exc:
            last_err = exc
            if attempt >= retries:
                raise
    assert last_err is not None
    raise last_err


def fetch_json(
    url: str,
    timeout: float = 10.0,
    headers: dict[str, str] | None = None,
    retries: int = 1,
) -> Any:
    text = fetch_text(url, timeout=timeout, headers=headers, retries=retries)
    return json.loads(text)


def post_json(
    url: str,
    payload: dict[str, Any],
    timeout: float = 12.0,
    headers: dict[str, str] | None = None,
) -> tuple[int, str]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req_headers = {
        "User-Agent": USER_AGENT,
        "Content-Type": "application/json; charset=utf-8",
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=body, headers=req_headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_build_ssl_context()) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as err:
        err_body = err.read().decode("utf-8", errors="replace")
        return err.code, err_body


def parse_float(value: Any, default: float = 0.0) -> float:
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().replace(",", "").replace("+", "").replace("%", "")
    if not s or s in ("--", "---", "X", "N/A", "null", "None"):
        return default
    # Strip HTML tags or stray symbols if any (e.g. TWSE 'X' or '+' signs)
    s = re.sub(r"<[^>]+>", "", s).strip()
    try:
        return float(s)
    except ValueError:
        return default


def parse_int(value: Any, default: int = 0) -> int:
    return int(round(parse_float(value, float(default))))


def roc_to_iso(roc_str: str) -> str:
    """Convert ROC date like '1151214' or '115/12/14' to '2026-12-14'."""
    digits = re.sub(r"\D", "", str(roc_str or ""))
    if len(digits) == 8 and digits.startswith(("19", "20")):
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    if len(digits) == 7:
        year = int(digits[:3]) + 1911
        return f"{year:04d}-{digits[3:5]}-{digits[5:7]}"
    return str(roc_str or "")


def parse_breadth_cell(cell: str) -> tuple[int, int]:
    """Parse TWSE breadth strings like '354(11)' -> (354, 11) or '70' -> (70, 0)."""
    s = str(cell or "").replace(",", "").strip()
    m = re.match(r"^(\d+)(?:\((\d+)\))?$", s)
    if not m:
        return parse_int(s), 0
    return int(m.group(1)), int(m.group(2) or 0)
