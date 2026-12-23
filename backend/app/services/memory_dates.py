import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_MONTHS = {
    name.casefold(): index
    for index, name in enumerate(calendar.month_name)
    if name
}
_MONTHS.update({name.casefold(): index for index, name in enumerate(calendar.month_abbr) if name})
_WEEKDAYS = {name.casefold(): index for index, name in enumerate(calendar.day_name)}
_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}


@dataclass(frozen=True)
class ExtractedMemoryDate:
    event_date: date | None
    event_time: time | None
    timezone_name: str
    description: str | None
    confidence: float | None
    precision: str | None
    confirmed: bool


def validate_timezone(timezone_name: str | None) -> str:
    value = timezone_name or "UTC"
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("Use a valid IANA timezone, such as America/Los_Angeles.") from exc
    return value


def _next_month(value: date) -> date:
    month = value.month + 1
    year = value.year
    if month == 13:
        year += 1
        month = 1
    return date(year, month, 1)


def _parse_number(value: str) -> int:
    return int(value) if value.isdigit() else _NUMBER_WORDS[value.casefold()]


def _find_date(content: str, saved_at: datetime, timezone_name: str) -> tuple[date | None, float | None, str | None, bool]:
    local_saved_at = saved_at.astimezone(ZoneInfo(timezone_name))
    text = content.casefold()

    iso = re.search(r"\b(?P<year>19\d{2}|20\d{2})-(?P<month>0?[1-9]|1[0-2])-(?P<day>0?[1-9]|[12]\d|3[01])\b", text)
    if iso:
        try:
            return date(int(iso["year"]), int(iso["month"]), int(iso["day"])), 1.0, "date", True
        except ValueError:
            return None, None, None, False

    month_names = "|".join(sorted(_MONTHS, key=len, reverse=True))
    month_first = re.search(rf"\b(?P<month>{month_names})\.?\s+(?P<day>\d{{1,2}})(?:st|nd|rd|th)?(?:,\s*(?P<year>19\d{{2}}|20\d{{2}}))?\b", text)
    day_first = re.search(rf"\b(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\s+(?P<month>{month_names})\.?(?:\s+(?P<year>19\d{{2}}|20\d{{2}}))?\b", text)
    match = month_first or day_first
    if match:
        year = int(match["year"]) if match["year"] else None
        month = _MONTHS[match["month"].rstrip(".")]
        day = int(match["day"])
        if year is None:
            return None, 0.0, None, False
        try:
            return date(year, month, day), 1.0, "date", True
        except ValueError:
            return None, None, None, False

    relative_day: date | None = None
    if re.search(r"\btomorrow\b", text):
        relative_day = local_saved_at.date() + timedelta(days=1)
    elif re.search(r"\byesterday\b", text):
        relative_day = local_saved_at.date() - timedelta(days=1)
    elif re.search(r"\btoday\b", text):
        relative_day = local_saved_at.date()
    else:
        offset = re.search(r"\bin\s+(?P<count>\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?P<unit>days?|weeks?)\b", text)
        if offset:
            count = _parse_number(offset["count"])
            days = count * (7 if offset["unit"].startswith("week") else 1)
            relative_day = local_saved_at.date() + timedelta(days=days)
        else:
            end_of_month = re.search(r"\bend\s+of\s+(?P<which>this|next)\s+month\b", text)
            if end_of_month:
                start = local_saved_at.date() if end_of_month["which"] == "this" else _next_month(local_saved_at.date())
                relative_day = date(start.year, start.month, calendar.monthrange(start.year, start.month)[1])
            else:
                weekday_match = re.search(r"\b(?P<which>next|this)\s+(?P<weekday>" + "|".join(_WEEKDAYS) + r")\b", text)
                if weekday_match:
                    target = _WEEKDAYS[weekday_match["weekday"]]
                    difference = (target - local_saved_at.weekday()) % 7
                    if weekday_match["which"] == "next":
                        difference = difference or 7
                    relative_day = local_saved_at.date() + timedelta(days=difference)

    if relative_day is not None:
        return relative_day, 0.9, "relative_date", False
    return None, None, None, False


def extract_memory_date(content: str, saved_at: datetime, timezone_name: str | None) -> ExtractedMemoryDate:
    tz_name = validate_timezone(timezone_name)
    if saved_at.tzinfo is None:
        saved_at = saved_at.replace(tzinfo=timezone.utc)
    event_date, confidence, precision, confirmed = _find_date(content, saved_at, tz_name)
    if event_date is None:
        return ExtractedMemoryDate(None, None, tz_name, None, confidence, precision, False)

    local_time_match = re.search(r"\bat\s+(?P<hour>1[0-2]|0?[1-9])(?::(?P<minute>[0-5]\d))?\s*(?P<period>a\.?m\.?|p\.?m\.?)\b", content, re.IGNORECASE)
    event_time = None
    if local_time_match:
        hour = int(local_time_match["hour"]) % 12
        if local_time_match["period"].casefold().startswith("p"):
            hour += 12
        event_time = time(hour, int(local_time_match["minute"] or 0))
        precision = "datetime"
    return ExtractedMemoryDate(event_date, event_time, tz_name, content, confidence, precision, confirmed)
