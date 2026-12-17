"""Configuration loader and persistent user settings."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
CACHE_DIR = DATA_DIR / "cache"
REPORTS_DIR = DATA_DIR / "reports"
SETTINGS_FILE = DATA_DIR / "settings.json"

DEFAULT_WATCHLIST = [
    {"code": "2330", "name": "台積電", "note": "權值龍頭 / 先進製程"},
    {"code": "2317", "name": "鴻海", "note": "AI 伺服器組裝"},
    {"code": "2454", "name": "聯發科", "note": "IC 設計龍頭"},
    {"code": "2308", "name": "台達電", "note": "電源與散熱"},
    {"code": "2382", "name": "廣達", "note": "AI 伺服器"},
    {"code": "0050", "name": "元大台灣50", "note": "大盤市值型 ETF"},
]

DEFAULT_US_WATCHLIST = [
    {"code": "NVDA", "name": "NVIDIA", "note": "AI GPU 龍頭"},
    {"code": "AAPL", "name": "Apple", "note": "消費電子生態系"},
    {"code": "MSFT", "name": "Microsoft", "note": "雲端 Azure 與企業 AI"},
    {"code": "GOOGL", "name": "Alphabet", "note": "搜尋 / YouTube / 雲端"},
    {"code": "AMZN", "name": "Amazon", "note": "電商與 AWS 雲端"},
    {"code": "TSM", "name": "TSMC ADR", "note": "台積電美股 ADR"},
    {"code": "BRK-B", "name": "Berkshire Hathaway", "note": "巴菲特波克夏"},
]

DEFAULT_SETTINGS: dict[str, Any] = {
    "watchlist": DEFAULT_WATCHLIST,
    "us_watchlist": DEFAULT_US_WATCHLIST,
    "ai": {
        "provider": "none",  # none | gemini | openai
        "gemini_api_key": "",
        "gemini_model": "gemini-2.5-flash",
        "openai_api_key": "",
        "openai_model": "gpt-4o-mini",
        "openai_base_url": "https://api.openai.com/v1",
    },
    "notifications": {
        "discord_webhook_url": "",
        "telegram_bot_token": "",
        "telegram_chat_id": "",
        "line_channel_access_token": "",
        "line_user_id": "",
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 587,
        "smtp_user": "",
        "smtp_password": "",
        "smtp_to": "",
    },
    "schedule": {
        "enabled": False,
        "premarket_time": "08:15",
        "postmarket_time": "15:30",
        "push_on_schedule": True,
    },
    "cache_ttl_seconds": 300,
}


def load_dotenv(env_path: Path | None = None) -> None:
    """Lightweight .env loader without requiring python-dotenv."""
    path = env_path or (BASE_DIR / ".env")
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = v
    return result


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)


def load_settings() -> dict[str, Any]:
    """Load settings from defaults -> .env -> data/settings.json."""
    load_dotenv()
    ensure_dirs()

    env_overrides: dict[str, Any] = {
        "ai": {},
        "notifications": {},
        "schedule": {},
    }
    env_map = [
        (("ai", "provider"), "AI_PROVIDER"),
        (("ai", "gemini_api_key"), "GEMINI_API_KEY"),
        (("ai", "gemini_model"), "GEMINI_MODEL"),
        (("ai", "openai_api_key"), "OPENAI_API_KEY"),
        (("ai", "openai_model"), "OPENAI_MODEL"),
        (("ai", "openai_base_url"), "OPENAI_BASE_URL"),
        (("notifications", "discord_webhook_url"), "DISCORD_WEBHOOK_URL"),
        (("notifications", "telegram_bot_token"), "TELEGRAM_BOT_TOKEN"),
        (("notifications", "telegram_chat_id"), "TELEGRAM_CHAT_ID"),
        (("notifications", "line_channel_access_token"), "LINE_CHANNEL_ACCESS_TOKEN"),
        (("notifications", "line_user_id"), "LINE_USER_ID"),
        (("notifications", "smtp_host"), "SMTP_HOST"),
        (("notifications", "smtp_user"), "SMTP_USER"),
        (("notifications", "smtp_password"), "SMTP_PASSWORD"),
        (("notifications", "smtp_to"), "SMTP_TO"),
        (("schedule", "premarket_time"), "PREMARKET_TIME"),
        (("schedule", "postmarket_time"), "POSTMARKET_TIME"),
    ]
    for (section, key), env_name in env_map:
        val = os.environ.get(env_name, "").strip()
        if val:
            env_overrides[section][key] = val

    if os.environ.get("SMTP_PORT", "").isdigit():
        env_overrides["notifications"]["smtp_port"] = int(os.environ["SMTP_PORT"])
    if os.environ.get("SCHEDULER_ENABLED", "").lower() in ("1", "true", "yes"):
        env_overrides["schedule"]["enabled"] = True

    merged = _deep_merge(DEFAULT_SETTINGS, env_overrides)

    if SETTINGS_FILE.exists():
        try:
            saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                merged = _deep_merge(merged, saved)
        except (json.JSONDecodeError, OSError):
            pass

    return merged


def save_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """Persist user settings to data/settings.json."""
    ensure_dirs()
    current = load_settings()
    merged = _deep_merge(current, settings)
    # Preserve watchlist replacement explicitly when provided
    if "watchlist" in settings:
        merged["watchlist"] = settings["watchlist"]
    if "us_watchlist" in settings:
        merged["us_watchlist"] = settings["us_watchlist"]
    SETTINGS_FILE.write_text(
        json.dumps(merged, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return merged


def mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "••••"
    return f"{value[:4]}••••{value[-4:]}"


def get_public_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """Return settings safe for frontend display (masking secrets)."""
    safe = json.loads(json.dumps(settings))
    ai = safe.get("ai", {})
    ai["has_gemini_key"] = bool(ai.get("gemini_api_key"))
    ai["has_openai_key"] = bool(ai.get("openai_api_key"))
    ai["gemini_api_key"] = mask_secret(ai.get("gemini_api_key", ""))
    ai["openai_api_key"] = mask_secret(ai.get("openai_api_key", ""))

    notif = safe.get("notifications", {})
    notif["has_discord"] = bool(notif.get("discord_webhook_url"))
    notif["has_telegram"] = bool(notif.get("telegram_bot_token") and notif.get("telegram_chat_id"))
    notif["has_line"] = bool(notif.get("line_channel_access_token") and notif.get("line_user_id"))
    notif["has_email"] = bool(notif.get("smtp_user") and notif.get("smtp_password") and notif.get("smtp_to"))
    notif["discord_webhook_url"] = mask_secret(notif.get("discord_webhook_url", ""))
    notif["telegram_bot_token"] = mask_secret(notif.get("telegram_bot_token", ""))
    notif["line_channel_access_token"] = mask_secret(notif.get("line_channel_access_token", ""))
    notif["smtp_password"] = mask_secret(notif.get("smtp_password", ""))
    return safe
