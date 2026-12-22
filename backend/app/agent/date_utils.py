# backend/app/agent/date_utils.py
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
VALID_SLOTS = ("morning", "afternoon", "evening")


def ist_today() -> date:
    return datetime.now(IST).date()


def valid_reattempt_dates(base_date: date | None = None) -> list[date]:
    """Returns all allowed re-attempt dates: today to +3 days (IST), excluding Sundays."""
    today = base_date or ist_today()
    out: list[date] = []
    for offset in range(0, 4):
        d = today + timedelta(days=offset)
        if d.weekday() != 6:  # 6 == Sunday
            out.append(d)
    return out


@dataclass
class DateResolution:
    valid: bool
    iso_date: str | None
    reason: str | None  # "sunday" | "out_of_window" | "invalid_format" | None
    suggested_dates: list[str]


def resolve_reattempt_date(
    *,
    day_offset: int | None = None,
    explicit_date: str | None = None,
    base_date: date | None = None,
) -> DateResolution:
    today = base_date or ist_today()
    allowed = valid_reattempt_dates(today)
    suggestions = [f"{d.isoformat()} ({d.strftime('%A')})" for d in allowed]

    target: date | None = None
    if explicit_date:
        try:
            target = date.fromisoformat(explicit_date.strip())
        except ValueError:
            return DateResolution(False, None, "invalid_format", suggestions)
    elif day_offset is not None:
        target = today + timedelta(days=int(day_offset))
    else:
        return DateResolution(False, None, "missing", suggestions)

    if target < today or target > today + timedelta(days=3):
        return DateResolution(False, None, "out_of_window", suggestions)

    if target.weekday() == 6:
        return DateResolution(False, None, "sunday", suggestions)

    return DateResolution(True, target.isoformat(), None, suggestions)


def format_window_for_prompt(base_date: date | None = None) -> str:
    today = base_date or ist_today()
    lines = []
    for offset in range(0, 4):
        d = today + timedelta(days=offset)
        tag = "SUNDAY - NOT ALLOWED" if d.weekday() == 6 else "ALLOWED"
        lines.append(f"  offset={offset}: {d.isoformat()} ({d.strftime('%A')}) [{tag}]")
    return "\n".join(lines)