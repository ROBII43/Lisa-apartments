from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from booking_dates import nairobi_today


CENT = Decimal("0.01")
ROOM_STATUSES = (
    "Available",
    "Occupied",
    "Reserved",
    "Under maintenance",
    "Inactive",
)


def _as_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value:
        return date.fromisoformat(value)
    return None


def _decimal(value):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Enter a valid monetary amount.") from None
    if not amount.is_finite():
        raise ValueError("Enter a valid monetary amount.")
    return amount


def validate_discount(price, enabled, discount_type, value, start_date, end_date):
    base_price = _decimal(price)
    if base_price < 0:
        raise ValueError("Nightly price cannot be negative.")
    if not enabled:
        try:
            retained_value = max(Decimal("0"), _decimal(value)).quantize(
                CENT,
                rounding=ROUND_HALF_UP,
            )
        except ValueError:
            retained_value = Decimal("0.00")
        try:
            retained_start = _as_date(start_date)
            retained_end = _as_date(end_date)
        except ValueError:
            retained_start = retained_end = None
        if (
            retained_start is not None
            and retained_end is not None
            and retained_end < retained_start
        ):
            retained_start = retained_end = None
        return {
            "discount_enabled": False,
            "discount_type": (
                discount_type
                if discount_type in {"percentage", "fixed"}
                else None
            ),
            "discount_value": retained_value,
            "discount_start_date": retained_start,
            "discount_end_date": retained_end,
        }

    if discount_type not in {"percentage", "fixed"}:
        raise ValueError("Choose a percentage or fixed-amount discount.")
    discount_value = _decimal(value)
    if discount_value <= 0:
        raise ValueError("Discount value must be greater than zero.")
    if discount_type == "percentage" and discount_value > 100:
        raise ValueError("Percentage discounts cannot exceed 100%.")
    if discount_type == "fixed" and discount_value > base_price:
        raise ValueError("Discount cannot reduce the nightly price below zero.")

    try:
        start = _as_date(start_date)
        end = _as_date(end_date)
    except ValueError:
        raise ValueError("Enter valid discount start and end dates.") from None
    if start is None or end is None or end < start:
        raise ValueError("Choose a valid discount start and expiry date.")

    return {
        "discount_enabled": True,
        "discount_type": discount_type,
        "discount_value": discount_value.quantize(CENT, rounding=ROUND_HALF_UP),
        "discount_start_date": start,
        "discount_end_date": end,
    }


def category_pricing(category, today=None):
    base = _decimal(category.get("price_per_night") or 0).quantize(
        CENT,
        rounding=ROUND_HALF_UP,
    )
    effective_today = today if today is not None else nairobi_today()
    start = _as_date(category.get("discount_start_date"))
    end = _as_date(category.get("discount_end_date"))
    value = _decimal(category.get("discount_value") or 0)
    discount_enabled = bool(category.get("discount_enabled"))
    active = bool(
        discount_enabled
        and start
        and end
        and start <= effective_today <= end
        and value > 0
    )

    discount_amount = Decimal("0.00")
    if active:
        if category.get("discount_type") == "percentage":
            discount_amount = (base * value / Decimal("100")).quantize(
                CENT,
                rounding=ROUND_HALF_UP,
            )
        elif category.get("discount_type") == "fixed":
            discount_amount = value.quantize(CENT, rounding=ROUND_HALF_UP)
        discount_amount = min(base, discount_amount)

    return {
        "original_price": base,
        "price_per_night": (base - discount_amount).quantize(
            CENT,
            rounding=ROUND_HALF_UP,
        ),
        "discount_amount": discount_amount,
        "discount_active": active,
        "discount_type": category.get("discount_type") if active else None,
        "discount_value": value if active else Decimal("0.00"),
    }


def _booking_room_ids(booking):
    value = booking.get("room_ids")
    if isinstance(value, str):
        values = value.split(",")
    elif isinstance(value, (list, tuple, set)):
        values = value
    else:
        values = ()
    room_ids = []
    for item in values:
        try:
            room_id = int(item)
        except (TypeError, ValueError):
            continue
        if room_id not in room_ids:
            room_ids.append(room_id)
    if not room_ids and booking.get("room_id") is not None:
        room_ids.append(booking["room_id"])
    return room_ids


def build_accommodation_report(categories, rooms, bookings, start, end, today):
    accepted_statuses = {"Confirmed", "Approved", "Completed"}
    category_rows = {
        category["id"]: {
            "id": category["id"],
            "name": category["name"],
            "total_rooms": int(category["room_end"]) - int(category["room_start"]) + 1,
            "rooms_available": 0,
            "rooms_occupied": 0,
            "rooms_reserved": 0,
            "rooms_under_maintenance": 0,
            "rooms_inactive": 0,
            "bookings": 0,
            "revenue": Decimal("0.00"),
            "discounted_bookings": 0,
            "occupancy_rate": 0.0,
        }
        for category in categories
    }
    room_by_id = {}
    rooms_by_category = {}
    for room in rooms:
        category_id = room["category_id"]
        if category_id not in category_rows:
            continue
        room_by_id[room["id"]] = room
        rooms_by_category.setdefault(category_id, []).append(room)
        if room["status"] == "Occupied":
            category_rows[category_id]["rooms_occupied"] += 1
        elif room["status"] == "Reserved":
            category_rows[category_id]["rooms_reserved"] += 1
        elif room["status"] == "Under maintenance":
            category_rows[category_id]["rooms_under_maintenance"] += 1
        elif room["status"] == "Inactive":
            category_rows[category_id]["rooms_inactive"] += 1

    booked_intervals = {}
    room_bookings_today = {}
    monthly_revenue = {}
    for booking in bookings:
        category_id = booking.get("category_id")
        if category_id not in category_rows:
            continue
        check_in = _as_date(booking["check_in"])
        check_out = _as_date(booking["check_out"])
        created_at = booking.get("created_at")
        created_date = (
            _as_date(created_at)
            if isinstance(created_at, (date, datetime))
            else date.fromisoformat(str(created_at)[:10])
            if created_at
            else None
        )
        report_row = category_rows[category_id]
        if created_date is not None and start <= created_date <= end:
            report_row["bookings"] += 1
            if booking.get("discounted_booking"):
                report_row["discounted_bookings"] += 1
            if booking.get("status") in accepted_statuses:
                report_row["revenue"] += Decimal(
                    str(booking.get("booking_value") or 0)
                )

        if booking.get("status") not in accepted_statuses:
            if booking.get("status") == "Pending" and check_in <= today < check_out:
                for room_id in _booking_room_ids(booking):
                    room_bookings_today.setdefault(room_id, booking["status"])
            continue

        overlap_start = max(start, check_in)
        overlap_end = min(end + timedelta(days=1), check_out)
        for room_id in _booking_room_ids(booking):
            if overlap_end > overlap_start:
                booked_intervals.setdefault(room_id, []).append(
                    (overlap_start, overlap_end)
                )
            if check_in <= today < check_out:
                room_bookings_today[room_id] = booking["status"]

        if start <= check_in <= end:
            month_key = check_in.strftime("%Y-%m")
            key = (month_key, category_id)
            monthly_revenue[key] = monthly_revenue.get(
                key,
                Decimal("0.00"),
            ) + Decimal(str(booking.get("booking_value") or 0))

    for room_id, booking_status in room_bookings_today.items():
        room = room_by_id.get(room_id)
        if room is None:
            continue
        item = category_rows[room["category_id"]]
        if booking_status == "Pending":
            item["rooms_reserved"] += int(room["status"] != "Reserved")
        else:
            item["rooms_occupied"] += int(room["status"] != "Occupied")

    occupied_nights = {category_id: 0 for category_id in category_rows}
    for room_id, intervals in booked_intervals.items():
        room = room_by_id.get(room_id)
        if room is None:
            continue
        merged_end = None
        room_nights = 0
        for interval_start, interval_end in sorted(intervals):
            if merged_end is None or interval_start > merged_end:
                room_nights += (interval_end - interval_start).days
                merged_end = interval_end
            elif interval_end > merged_end:
                room_nights += (interval_end - merged_end).days
                merged_end = interval_end
        occupied_nights[room["category_id"]] += room_nights

    period_days = max(1, (end - start).days + 1)
    for category_id, item in category_rows.items():
        rooms_in_category = rooms_by_category.get(category_id, [])
        item["rooms_available"] = sum(
            1
            for room in rooms_in_category
            if room["status"] == "Available"
            and room.get("id") not in room_bookings_today
        )
        rentable_rooms = sum(
            1
            for room in rooms_in_category
            if room["status"] in {"Available", "Occupied", "Reserved"}
        )
        capacity = rentable_rooms * period_days
        item["occupancy_rate"] = (
            round(occupied_nights[category_id] * 100 / capacity, 1)
            if capacity
            else 0.0
        )

    monthly_rows = [
        {
            "month": month,
            "category_id": category_id,
            "category": category_rows[category_id]["name"],
            "revenue": revenue,
        }
        for (month, category_id), revenue in sorted(monthly_revenue.items())
    ]
    return {
        "period_start": start,
        "period_end": end,
        "categories": list(category_rows.values()),
        "monthly_revenue": monthly_rows,
        "total_rooms": sum(item["total_rooms"] for item in category_rows.values()),
        "rooms_available": sum(item["rooms_available"] for item in category_rows.values()),
        "rooms_occupied": sum(item["rooms_occupied"] for item in category_rows.values()),
        "rooms_under_maintenance": sum(
            item["rooms_under_maintenance"] for item in category_rows.values()
        ),
    }
