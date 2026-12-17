"""Multi-channel push notifier (Discord, Telegram, LINE Messaging API, Email SMTP)."""
from __future__ import annotations

import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any

from app.fetchers.http_client import post_json
from app.services.formatter import format_html_report, format_push_message


def send_discord(webhook_url: str, message: str) -> dict[str, Any]:
    status, body = post_json(webhook_url, {"content": message[:1990]})
    ok = 200 <= status < 300
    return {"channel": "discord", "ok": ok, "status": status, "detail": "已發送" if ok else body[:200]}


def send_telegram(bot_token: str, chat_id: str, message: str) -> dict[str, Any]:
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    status, body = post_json(
        url,
        {
            "chat_id": chat_id,
            "text": message[:4000],
            "disable_web_page_preview": True,
        },
    )
    ok = 200 <= status < 300
    return {"channel": "telegram", "ok": ok, "status": status, "detail": "已發送" if ok else body[:200]}


def send_line(channel_access_token: str, user_id: str, message: str) -> dict[str, Any]:
    url = "https://api.line.me/v2/bot/message/push"
    status, body = post_json(
        url,
        {
            "to": user_id,
            "messages": [{"type": "text", "text": message[:4900]}],
        },
        headers={"Authorization": f"Bearer {channel_access_token}"},
    )
    ok = 200 <= status < 300
    return {"channel": "line", "ok": ok, "status": status, "detail": "已發送" if ok else body[:200]}


def send_email(
    smtp_host: str,
    smtp_port: int,
    smtp_user: str,
    smtp_password: str,
    smtp_to: str,
    subject: str,
    plain_text: str,
    html_body: str,
) -> dict[str, Any]:
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = smtp_user
    msg["To"] = smtp_to
    msg.attach(MIMEText(plain_text, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    with smtplib.SMTP(smtp_host, int(smtp_port), timeout=15) as server:
        server.starttls()
        server.login(smtp_user, smtp_password)
        server.sendmail(smtp_user, [addr.strip() for addr in smtp_to.split(",") if addr.strip()], msg.as_string())
    return {"channel": "email", "ok": True, "status": 200, "detail": f"已寄出至 {smtp_to}"}


def dispatch_notifications(
    briefing: dict[str, Any],
    notif_config: dict[str, Any],
    channels: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Send briefing to all configured (or selected) notification channels."""
    selected = set(channels) if channels else {"discord", "telegram", "line", "email"}
    message = format_push_message(briefing)
    results: list[dict[str, Any]] = []

    if "discord" in selected and notif_config.get("discord_webhook_url"):
        try:
            results.append(send_discord(notif_config["discord_webhook_url"], message))
        except Exception as exc:
            results.append({"channel": "discord", "ok": False, "detail": str(exc)})

    if "telegram" in selected and notif_config.get("telegram_bot_token") and notif_config.get("telegram_chat_id"):
        try:
            results.append(
                send_telegram(
                    notif_config["telegram_bot_token"],
                    notif_config["telegram_chat_id"],
                    message,
                )
            )
        except Exception as exc:
            results.append({"channel": "telegram", "ok": False, "detail": str(exc)})

    if (
        "line" in selected
        and notif_config.get("line_channel_access_token")
        and notif_config.get("line_user_id")
    ):
        try:
            results.append(
                send_line(
                    notif_config["line_channel_access_token"],
                    notif_config["line_user_id"],
                    message,
                )
            )
        except Exception as exc:
            results.append({"channel": "line", "ok": False, "detail": str(exc)})

    if (
        "email" in selected
        and notif_config.get("smtp_user")
        and notif_config.get("smtp_password")
        and notif_config.get("smtp_to")
    ):
        try:
            meta = briefing["meta"]
            subject = f"台股{meta['mode_label']}｜{meta['trading_date']}（{briefing['summary']['sentiment']}）"
            html_body = format_html_report(briefing)
            results.append(
                send_email(
                    notif_config.get("smtp_host", "smtp.gmail.com"),
                    int(notif_config.get("smtp_port", 587)),
                    notif_config["smtp_user"],
                    notif_config["smtp_password"],
                    notif_config["smtp_to"],
                    subject,
                    message,
                    html_body,
                )
            )
        except Exception as exc:
            results.append({"channel": "email", "ok": False, "detail": str(exc)})

    return results
