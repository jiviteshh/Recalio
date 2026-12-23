from datetime import date, datetime, timezone

import pytest

from app.services.memory_dates import extract_memory_date, validate_timezone


def test_iso_date_and_time_are_extracted_without_changing_the_original_text():
    saved_at = datetime(2026, 12, 23, 9, 0, tzinfo=timezone.utc)
    extracted = extract_memory_date(
        "My appointment is on 2027-01-10 at 2:30 pm.",
        saved_at,
        "Asia/Kolkata",
    )

    assert extracted.event_date == date(2027, 1, 10)
    assert extracted.event_time.isoformat() == "14:30:00"
    assert extracted.timezone_name == "Asia/Kolkata"
    assert extracted.confirmed is True
    assert extracted.description == "My appointment is on 2027-01-10 at 2:30 pm."


def test_relative_dates_use_the_memory_timezone_and_remain_unconfirmed():
    saved_at = datetime(2026, 12, 22, 20, 0, tzinfo=timezone.utc)
    extracted = extract_memory_date("The call is tomorrow.", saved_at, "Asia/Kolkata")

    assert extracted.event_date == date(2026, 12, 24)
    assert extracted.precision == "relative_date"
    assert extracted.confirmed is False


def test_date_without_year_is_not_guessed():
    saved_at = datetime(2026, 12, 23, tzinfo=timezone.utc)
    extracted = extract_memory_date("The appointment is January 10.", saved_at, "UTC")

    assert extracted.event_date is None
    assert extracted.precision is None
    assert extracted.confirmed is False


def test_invalid_calendar_dates_and_timezones_are_rejected_or_left_unset():
    saved_at = datetime(2026, 12, 23, tzinfo=timezone.utc)
    extracted = extract_memory_date("The event is on 2027-02-30.", saved_at, "UTC")

    assert extracted.event_date is None
    with pytest.raises(ValueError, match="valid IANA timezone"):
        validate_timezone("Not/A_Timezone")
