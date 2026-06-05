from __future__ import annotations

from typing import Any

DEFAULT_NOTIFICATION_SETTINGS: dict[str, Any] = {
    "new_help_requests": True,
    "new_shifts": True,
    "shift_reminders": True,
    "quiet_hours": {"enabled": False, "start": "22:00", "end": "09:00"},
}


def merged_notification_settings(raw: dict[str, Any] | None) -> dict[str, Any]:
    base = {**DEFAULT_NOTIFICATION_SETTINGS}
    if not raw:
        return base
    base.update(raw)
    qh = {**DEFAULT_NOTIFICATION_SETTINGS.get("quiet_hours", {}), **(raw.get("quiet_hours") or {})}
    base["quiet_hours"] = qh
    return base
