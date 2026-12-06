import calendar
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo


NAIROBI_TIMEZONE = ZoneInfo("Africa/Nairobi")
_NUMBER_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
}
_MONTHS = {
    name.casefold(): month
    for month, name in enumerate(calendar.month_name)
    if name
}
_MONTHS.update({
    name.casefold(): month
    for month, name in enumerate(calendar.month_abbr)
    if name
})
_MONTH_PATTERN = "|".join(
    re.escape(name)
    for name in sorted(_MONTHS, key=len, reverse=True)
)
_DATE_SEPARATOR = r"(?:to|until|through|[-–—])"


def nairobi_today(now=None):
    if now is None:
        return datetime.now(NAIROBI_TIMEZONE).date()
    if now.tzinfo is None:
        raise ValueError("The supplied datetime must be timezone-aware.")
    return now.astimezone(NAIROBI_TIMEZONE).date()


def validate_booking_date_range(check_in, check_out, today=None):
    def parse_iso_date(value):
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("Dates must use YYYY-MM-DD format.")
        try:
            return date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("Dates must use valid YYYY-MM-DD calendar dates.") from exc

    start = parse_iso_date(check_in)
    end = parse_iso_date(check_out)
    local_today = today if today is not None else nairobi_today()
    if start < local_today:
        raise ValueError("Check-in cannot be before today's date in Africa/Nairobi.")
    if end <= start:
        raise ValueError("Check-out must be later than check-in.")
    return start, end


def _month_year(month, day, today, year=None, forced_month=None):
    if year is not None:
        return year
    if forced_month == "this month":
        return today.year
    if forced_month == "next month":
        return today.year + (1 if today.month == 12 else 0)
    if (month, day) >= (today.month, today.day):
        return today.year
    return today.year + 1 if month <= today.month else today.year


def _make_range(start_year, start_month, start_day, end_year, end_month, end_day):
    try:
        start = date(start_year, start_month, start_day)
        end = date(end_year, end_month, end_day)
    except ValueError:
        return None
    if end <= start:
        return None
    return start, end


def _relative_day(phrase, today):
    if phrase == "today":
        return today
    if phrase == "tomorrow":
        return today + timedelta(days=1)
    if phrase == "day after tomorrow":
        return today + timedelta(days=2)
    return None


def _natural_date_values(message, today, previous_nights=None):
    text = str(message or "").casefold().replace("’", "'")
    values = {}
    duration_may_override_range = False

    iso_range = re.search(
        r"\b(\d{4}-\d{2}-\d{2})\s*" + _DATE_SEPARATOR
        + r"\s*(\d{4}-\d{2}-\d{2})\b",
        text,
    )
    if iso_range:
        try:
            start = date.fromisoformat(iso_range.group(1))
            end = date.fromisoformat(iso_range.group(2))
            if end > start:
                values.update(check_in=start, check_out=end)
        except ValueError:
            pass

    if not values:
        numeric_range = re.search(
            r"\b(\d{1,2})/(\d{1,2})/(\d{4})\s*" + _DATE_SEPARATOR
            + r"\s*(\d{1,2})/(\d{1,2})/(\d{4})\b",
            text,
        )
        if numeric_range:
            day1, month1, year1, day2, month2, year2 = map(
                int,
                numeric_range.groups(),
            )
            result = _make_range(year1, month1, day1, year2, month2, day2)
            if result:
                values.update(check_in=result[0], check_out=result[1])

    if not values:
        month_range = re.search(
            r"\b(?:from\s+)?(\d{1,2})(?:st|nd|rd|th)?\s+"
            rf"({_MONTH_PATTERN})\s*{_DATE_SEPARATOR}\s*"
            r"(?:the\s+)?(\d{1,2})(?:st|nd|rd|th)?"
            rf"(?:\s+({_MONTH_PATTERN}))?(?:,?\s+(20\d{{2}}))?\b",
            text,
        )
        if month_range:
            day1 = int(month_range.group(1))
            month1 = _MONTHS[month_range.group(2)]
            day2 = int(month_range.group(3))
            month2 = _MONTHS[month_range.group(4)] if month_range.group(4) else month1
            year = int(month_range.group(5)) if month_range.group(5) else None
            year1 = _month_year(month1, day1, today, year)
            year2 = year if year is not None else year1 + (1 if month2 < month1 else 0)
            result = _make_range(year1, month1, day1, year2, month2, day2)
            if result:
                values.update(check_in=result[0], check_out=result[1])

    if not values:
        day_range = re.search(
            r"\b(?:from\s+)?(\d{1,2})(?:st|nd|rd|th)?\s*"
            + _DATE_SEPARATOR
            + r"\s*(?:the\s+)?(\d{1,2})(?:st|nd|rd|th)?"
            + r"(?:\s+(?:of\s+)?(this month|next month))?\b",
            text,
        )
        if day_range:
            day1 = int(day_range.group(1))
            day2 = int(day_range.group(2))
            context = day_range.group(3)
            if context == "this month":
                month = today.month
                year = today.year
            elif context == "next month":
                month = today.month % 12 + 1
                year = today.year + (1 if today.month == 12 else 0)
            else:
                month = today.month
                year = today.year
                if day1 < today.day:
                    month = today.month % 12 + 1
                    year += 1 if today.month == 12 else 0
            result = _make_range(year, month, day1, year, month, day2)
            if result:
                values.update(check_in=result[0], check_out=result[1])

    duration_match = re.search(
        r"\b(?:for\s+)?(a|an|one|two|three|four|five|six|seven|eight|nine|ten|"
        r"\d{1,2})\s*(nights?|days?)\b",
        text,
    )
    duration = None
    if duration_match:
        duration_value = duration_match.group(1)
        duration = (
            1
            if duration_value in {"a", "an"}
            else _NUMBER_WORDS.get(duration_value, None)
            if not duration_value.isdigit()
            else int(duration_value)
        )
        if duration is not None and not 1 <= duration <= 90:
            duration = None

    if not values:
        relative_range = re.search(
            r"\b(day after tomorrow|tomorrow|today)\s*"
            + _DATE_SEPARATOR
            + r"\s*(day after tomorrow|tomorrow|today)\b",
            text,
        )
        if relative_range:
            start = _relative_day(relative_range.group(1), today)
            end = _relative_day(relative_range.group(2), today)
            if end > start:
                values.update(check_in=start, check_out=end)

    if not values and re.search(r"\bthis weekend\b", text):
        days_to_saturday = (5 - today.weekday()) % 7
        if today.weekday() == 6:
            days_to_saturday = 6
        start = today + timedelta(days=days_to_saturday)
        values.update(check_in=start, check_out=start + timedelta(days=2))
        duration_may_override_range = True

    if not values and re.search(r"\bnext week\b", text):
        days_to_monday = (7 - today.weekday()) % 7 or 7
        start = today + timedelta(days=days_to_monday)
        values.update(check_in=start, check_out=start + timedelta(days=7))
        duration_may_override_range = True

    if not values:
        month_date = re.search(
            rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH_PATTERN})"
            rf"(?:,?\s+(20\d{{2}}))?\b",
            text,
        )
        numeric_date = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", text)
        iso_date = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text)
        if month_date:
            day = int(month_date.group(1))
            month = _MONTHS[month_date.group(2)]
            year = _month_year(
                month,
                day,
                today,
                int(month_date.group(3)) if month_date.group(3) else None,
            )
            try:
                values["check_in"] = date(year, month, day)
            except ValueError:
                pass
        elif numeric_date:
            day, month, year = map(int, numeric_date.groups())
            try:
                values["check_in"] = date(year, month, day)
            except ValueError:
                pass
        elif iso_date:
            try:
                values["check_in"] = date.fromisoformat(iso_date.group(1))
            except ValueError:
                pass
        else:
            phrase = next(
                (
                    candidate
                    for candidate in ("day after tomorrow", "tomorrow", "today")
                    if re.search(rf"\b{re.escape(candidate)}\b", text)
                ),
                None,
            )
            if phrase:
                values["check_in"] = _relative_day(phrase, today)

    if (
        duration is not None
        and "check_in" in values
        and ("check_out" not in values or duration_may_override_range)
    ):
        values["check_out"] = values["check_in"] + timedelta(days=duration)
    elif (
        "check_in" in values
        and "check_out" not in values
        and previous_nights
        and 1 <= int(previous_nights) <= 90
    ):
        values["check_out"] = values["check_in"] + timedelta(days=int(previous_nights))

    if "check_in" in values and "check_out" in values:
        values["nights"] = (values["check_out"] - values["check_in"]).days
    elif duration is not None:
        values["nights"] = duration
    return values


def _captured_name(text):
    match = re.search(
        r"\b(?:my\s+(?:full\s+)?name\s+is|this\s+is|i['’]m|i\s+am)\s+"
        r"(.+?)(?=,|;|\.|!|\band\b|$)",
        text,
        re.IGNORECASE,
    )
    if not match:
        return None
    ignored = {
        "alone", "arriving", "coming", "flying", "going", "here", "staying",
        "traveling", "travelling", "visiting",
    }
    words = re.findall(r"[A-Za-z][A-Za-z'’-]*", match.group(1))
    if words and words[0].casefold() in ignored:
        return None
    if len(words) < 2:
        return None
    words = words[:4]
    name = " ".join(words)
    return name if any(word[0].isupper() for word in words) else name.title()


def _guest_count(text):
    normalized = text.casefold().replace("’", "'")
    if re.search(
        r"\b(?:coming|traveling|travelling|staying|visiting)?\s*alone\b"
        r"|\bon my own\b|\bby myself\b",
        normalized,
    ):
        return 1
    count_pattern = (
        r"(?:one|two|three|four|five|six|seven|eight|nine|ten|"
        r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|"
        r"eighteen|nineteen|twenty|\d{1,2})"
    )
    match = re.search(
        rf"\b(?:party of|group of|there are|we are|we're|for)\s+"
        rf"({count_pattern})\s*(?:guests?|people|persons?|adults?|of us)\b"
        rf"|\b({count_pattern})\s*(?:guests?|people|persons?)\b",
        normalized,
    )
    if not match:
        return None
    raw_count = match.group(1) or match.group(2)
    value = int(raw_count) if raw_count.isdigit() else _NUMBER_WORDS.get(raw_count)
    return value if value is not None and 1 <= value <= 20 else None


def extract_booking_state(message, state=None, apartments=(), today=None):
    text = str(message or "").strip()
    result = dict(state or {})
    local_today = today if today is not None else nairobi_today()
    previous_nights = result.get("nights")
    result.update(_natural_date_values(text, local_today, previous_nights))

    guest_name = _captured_name(text)
    if guest_name:
        result["guest_name"] = guest_name[:150]

    email = re.search(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", text, re.IGNORECASE)
    if email:
        result["guest_email"] = email.group(0)[:150]

    phone = re.search(r"(?<!\w)(?:\+?254|0)(?:[\s()-]?\d){9}(?!\d)", text)
    if phone:
        result["guest_phone"] = re.sub(r"[\s()-]", "", phone.group(0))[:40]

    guests = _guest_count(text)
    if guests is not None:
        result["guests"] = guests

    normalized = text.casefold()
    if re.search(
        r"\bany\s+(?:available\s+)?(?:apartment|room|place)\b"
        r"|\b(?:whatever|anything)\s+(?:is\s+)?available\b"
        r"|\bopen to (?:any|options)\b",
        normalized,
    ):
        result["apartment_id"] = None
        result["apartment_preference"] = "any"
    else:
        for apartment in apartments or ():
            name = str(apartment.get("name") or "").strip()
            if name and name.casefold() in normalized:
                result["apartment_id"] = int(apartment["id"])
                result["apartment_preference"] = name
                break

    notes = re.search(
        r"\b(?:special requests?|notes?)\s*(?:are|:|-)?\s*(.+)$",
        text,
        re.IGNORECASE,
    )
    if notes:
        result["notes"] = notes.group(1).strip()[:4000] or None

    for key in ("check_in", "check_out"):
        value = result.get(key)
        if isinstance(value, date):
            result[key] = value.isoformat()

    return result
