"""Phase 3.2 Tests: Timezone correctness, IANA conversion, boundary crossing, and contextual priority."""

import pytest
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

from continuum.temporal import (
    wall_clock_to_utc,
    to_local,
    ensure_utc,
    detect_explicit_timezone_in_text,
    resolve_contextual_timezone,
    TimezoneAmbiguityError,
    parse_timezone,
)
from continuum.semantic.extractor import SemanticExtractor


def test_wall_clock_to_utc_conversion():
    """Ensure wall-clock time in local timezone converts to exact UTC instant."""
    test_date = datetime(2026, 8, 26).date()

    # America/New_York in August is EDT (UTC-4)
    utc_dt = wall_clock_to_utc(test_date, wall_hour=13, wall_minute=0, tz="America/New_York")
    assert utc_dt.tzinfo == timezone.utc
    assert utc_dt.hour == 17  # 13:00 EDT == 17:00 UTC
    assert utc_dt.minute == 0

    # Africa/Kigali (CAT) is UTC+2
    kigali_utc = wall_clock_to_utc(test_date, wall_hour=14, wall_minute=0, tz="Africa/Maputo")
    assert kigali_utc.hour == 12  # 14:00 CAT == 12:00 UTC


def test_to_local_conversion():
    """Ensure aware UTC instant converts accurately to local wall-clock time."""
    utc_instant = datetime(2026, 8, 26, 17, 0, 0, tzinfo=timezone.utc)
    ny_local = to_local(utc_instant, "America/New_York")
    assert ny_local.hour == 13
    assert ny_local.minute == 0


def test_midnight_boundary_crossing():
    """Ensure events near midnight cross calendar dates cleanly in UTC."""
    test_date = datetime(2026, 8, 26).date()
    # 23:30 in America/New_York (EDT) is 03:30 the NEXT day in UTC
    utc_dt = wall_clock_to_utc(test_date, wall_hour=23, wall_minute=30, tz="America/New_York")
    assert utc_dt.day == 27
    assert utc_dt.hour == 3
    assert utc_dt.minute == 30


def test_dst_awareness():
    """Ensure winter (EST) vs summer (EDT) daylight saving offsets are respected."""
    # Summer date: August 1
    summer_utc = wall_clock_to_utc(datetime(2026, 8, 1).date(), 12, 0, tz="America/New_York")
    assert summer_utc.hour == 16  # UTC-4 (EDT)

    # Winter date: January 15
    winter_utc = wall_clock_to_utc(datetime(2026, 1, 15).date(), 12, 0, tz="America/New_York")
    assert winter_utc.hour == 17  # UTC-5 (EST)


def test_explicit_source_timezone_overrides_default(monkeypatch):
    """Ensure explicit timezone mentioned in email text overrides the user's default configured timezone."""
    monkeypatch.setenv("CONTINUUM_USER_TIMEZONE", "Europe/London")

    text_with_tz = "Dr. Smith moved your appointment to 1:00 PM EST today."
    resolved_tz = resolve_contextual_timezone(text=text_with_tz)
    assert str(resolved_tz) == "America/New_York"

    # When no explicit timezone in text, uses configured user timezone
    text_without_tz = "Dr. Smith moved your appointment to 1:00 PM today."
    resolved_default_tz = resolve_contextual_timezone(text=text_without_tz)
    assert str(resolved_default_tz) == "Europe/London"


def test_commitment_timezone_priority():
    """Ensure existing commitment timezone takes priority when text lacks explicit timezone."""
    resolved_tz = resolve_contextual_timezone(
        text="Appointment moved to 3:30 PM",
        commitment_tz="Africa/Maputo",
        user_tz="UTC",
    )
    assert str(resolved_tz) == "Africa/Maputo"


def test_invalid_timezone_raises_ambiguity_error():
    """Ensure invalid timezone raises TimezoneAmbiguityError when default fallback is disallowed."""
    with pytest.raises(TimezoneAmbiguityError):
        parse_timezone("Invalid/NonExistent_Zone")


def test_semantic_extractor_localizes_to_contextual_timezone():
    """Ensure SemanticExtractor parses wall-clock time into UTC aware datetime using target timezone."""
    extractor = SemanticExtractor()
    ref_dt = datetime(2026, 8, 26, 10, 0, 0, tzinfo=timezone.utc)

    # In America/New_York (EDT), 1:00 PM is 17:00 UTC
    fact = extractor.extract_fact(
        raw_message="Notice: Dr. Smith rescheduled your exam to 1:00 PM today.",
        reference_date=ref_dt,
        target_timezone="America/New_York",
    )

    assert fact.new_start_time.tzinfo == timezone.utc
    assert fact.new_start_time.hour == 17
    assert fact.new_start_time.minute == 0
    assert fact.timezone == "America/New_York"
