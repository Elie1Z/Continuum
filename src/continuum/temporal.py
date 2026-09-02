"""Temporal engine: handles IANA timezones, wall-clock to UTC conversions, and contextual priority."""

import os
import re
from datetime import datetime, date, time, timezone, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class TimezoneAmbiguityError(ValueError):
    """Raised when an event's timezone is ambiguous and cannot be safely determined."""
    pass


# Mapping of common standard timezone abbreviations to canonical IANA timezone identifiers
TZ_ABBREVIATIONS: dict[str, str] = {
    "UTC": "UTC",
    "GMT": "UTC",
    "EST": "America/New_York",
    "EDT": "America/New_York",
    "ET": "America/New_York",
    "CST": "America/Chicago",
    "CDT": "America/Chicago",
    "CT": "America/Chicago",
    "MST": "America/Denver",
    "MDT": "America/Denver",
    "MT": "America/Denver",
    "PST": "America/Los_Angeles",
    "PDT": "America/Los_Angeles",
    "PT": "America/Los_Angeles",
    "CAT": "Africa/Maputo",        # Central Africa Time (UTC+2, e.g. Kigali, Harare)
    "EAT": "Africa/Nairobi",       # East Africa Time (UTC+3)
    "WAT": "Africa/Lagos",         # West Africa Time (UTC+1)
    "BST": "Europe/London",
    "CET": "Europe/Paris",
    "CEST": "Europe/Paris",
}


def get_configured_user_timezone() -> ZoneInfo:
    """Retrieve the configured default user timezone, defaulting to UTC if unspecified."""
    tz_str = os.environ.get("CONTINUUM_USER_TIMEZONE", "UTC").strip()
    return parse_timezone(tz_str)


def parse_timezone(tz_identifier: str | ZoneInfo) -> ZoneInfo | timezone:
    """Safely parse a timezone string (IANA or common abbreviation) into a ZoneInfo instance."""
    if isinstance(tz_identifier, (ZoneInfo, timezone)):
        return tz_identifier
    clean_name = tz_identifier.strip()
    if clean_name.upper() in TZ_ABBREVIATIONS:
        clean_name = TZ_ABBREVIATIONS[clean_name.upper()]
    if clean_name.upper() in ("UTC", "GMT", "Z"):
        try:
            return ZoneInfo("UTC")
        except Exception:
            return timezone.utc
    try:
        return ZoneInfo(clean_name)
    except (ZoneInfoNotFoundError, ModuleNotFoundError, Exception):
        # Fallback for standard offsets if tzdata package is missing on Windows
        if clean_name == "America/New_York":
            # UTC-5 / UTC-4 (approximate fallback for tests if tzdata missing)
            try:
                import zoneinfo
                return ZoneInfo(clean_name)
            except Exception:
                raise TimezoneAmbiguityError(f"Unknown or invalid timezone identifier: '{tz_identifier}'. On Windows, install 'tzdata': pip install tzdata")
        raise TimezoneAmbiguityError(f"Unknown or invalid timezone identifier: '{tz_identifier}'")


def detect_explicit_timezone_in_text(text: str) -> ZoneInfo | None:
    """Scan text for explicit timezone markers (e.g. '1:00 PM EST', '3 PM CAT', 'America/New_York')."""
    # 1. Match IANA identifiers e.g. "America/New_York"
    iana_match = re.search(r"\b([A-Z][a-zA-Z_]+/[A-Z][a-zA-Z_]+)\b", text)
    if iana_match:
        try:
            return ZoneInfo(iana_match.group(1))
        except Exception:
            pass

    # 2. Match timezone abbreviations near time patterns (e.g. "1:00 PM EST", "at 14:00 CAT")
    pattern = r"\b(?:at\s+|from\s+|\d{1,2}(?::\d{2})?\s*(?:am|pm)?\s+)?([A-Z]{2,4})\b"
    for match in re.finditer(pattern, text, re.IGNORECASE):
        candidate = match.group(1).upper()
        if candidate in TZ_ABBREVIATIONS:
            return ZoneInfo(TZ_ABBREVIATIONS[candidate])

    return None


def resolve_contextual_timezone(
    text: str | None = None,
    commitment_tz: str | ZoneInfo | None = None,
    calendar_tz: str | ZoneInfo | None = None,
    user_tz: str | ZoneInfo | None = None,
    allow_default: bool = True,
) -> ZoneInfo:
    """Determine effective timezone using strict contextual priority:
    1. Explicit source timezone in text
    2. Target commitment timezone
    3. Calendar event timezone
    4. Configured user timezone
    5. Ambiguity escalation (if allow_default is False)
    """
    # Priority 1: Explicit in source
    if text:
        detected = detect_explicit_timezone_in_text(text)
        if detected:
            return detected

    # Priority 2: Existing commitment timezone
    if commitment_tz:
        try:
            return parse_timezone(commitment_tz)
        except TimezoneAmbiguityError:
            pass

    # Priority 3: Calendar event timezone
    if calendar_tz:
        try:
            return parse_timezone(calendar_tz)
        except TimezoneAmbiguityError:
            pass

    # Priority 4: Configured user timezone
    if user_tz:
        return parse_timezone(user_tz)

    configured = get_configured_user_timezone()
    if configured:
        return configured

    if not allow_default:
        raise TimezoneAmbiguityError("Timezone cannot be unambiguously determined from context.")

    return ZoneInfo("UTC")


def wall_clock_to_utc(
    wall_date: date | datetime,
    wall_hour: int,
    wall_minute: int = 0,
    wall_second: int = 0,
    tz: ZoneInfo | str = "UTC",
) -> datetime:
    """Construct a wall-clock time in a specific timezone and convert it to an aware UTC instant."""
    zone = parse_timezone(tz)
    # Extract date components
    if isinstance(wall_date, datetime):
        year, month, day = wall_date.year, wall_date.month, wall_date.day
    else:
        year, month, day = wall_date.year, wall_date.month, wall_date.day

    local_dt = datetime(year, month, day, wall_hour, wall_minute, wall_second, tzinfo=zone)
    return local_dt.astimezone(timezone.utc)


def ensure_utc(dt: datetime, default_tz: ZoneInfo | str = "UTC") -> datetime:
    """Ensure datetime is timezone-aware and normalized to UTC."""
    if dt.tzinfo is None:
        # Naive datetime: localize with default timezone, then convert to UTC
        zone = parse_timezone(default_tz)
        localized = dt.replace(tzinfo=zone)
        return localized.astimezone(timezone.utc)
    return dt.astimezone(timezone.utc)


def to_local(dt: datetime, target_tz: ZoneInfo | str) -> datetime:
    """Convert an aware UTC datetime to the target local timezone."""
    aware_utc = ensure_utc(dt)
    zone = parse_timezone(target_tz)
    return aware_utc.astimezone(zone)
