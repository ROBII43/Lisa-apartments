import unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import patch

import app as website
from booking_dates import (
    extract_booking_state,
    nairobi_today,
    validate_booking_date_range,
)


class AvailabilityCursor:
    def __init__(self, apartments, busy_ids=()):
        self.apartments = apartments
        self.busy_ids = set(busy_ids)
        self.rows = []
        self.queries = []

    def execute(self, query, params=()):
        self.queries.append((query, params))
        if query.startswith("SELECT * FROM apartments"):
            self.rows = [
                {
                    **apartment,
                    "category_key": "standard",
                    "room_start": 1,
                    "room_end": 20,
                    "is_active": 1,
                    "discount_enabled": 0,
                    "discount_type": None,
                    "discount_value": Decimal("0"),
                    "discount_start_date": None,
                    "discount_end_date": None,
                }
                for apartment in self.apartments
            ]
        elif query.startswith("SELECT r.id, r.room_number FROM apartment_rooms"):
            category_id = params[0]
            self.rows = [
                {"id": apartment["id"], "room_number": apartment["id"]}
                for apartment in self.apartments
                if apartment["id"] == category_id
            ]
        elif query.startswith("SELECT id FROM bookings"):
            self.rows = [(1,)] if params[0] in self.busy_ids else []
        elif query.startswith("SELECT id, name, capacity, price_per_night"):
            self.rows = list(self.apartments)
        else:
            self.rows = []

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class BookingDateTests(unittest.TestCase):
    TODAY = date(2026, 12, 6)

    def test_nairobi_day_is_used_when_utc_is_still_the_previous_day(self):
        utc_now = datetime(2026, 12, 5, 21, 30, tzinfo=timezone.utc)

        self.assertEqual(nairobi_today(utc_now), self.TODAY)

    def test_shared_validation_accepts_today_and_one_night(self):
        start, end = validate_booking_date_range(
            "2026-12-06",
            "2026-12-07",
            today=self.TODAY,
        )

        self.assertEqual((end - start).days, 1)
        with self.assertRaisesRegex(ValueError, "Check-in cannot be before"):
            validate_booking_date_range(
                "2026-12-05",
                "2026-12-06",
                today=self.TODAY,
            )
        with self.assertRaisesRegex(ValueError, "later than check-in"):
            validate_booking_date_range(
                "2026-12-06",
                "2026-12-06",
                today=self.TODAY,
            )

    def test_ai_validation_uses_the_shared_nairobi_date_range(self):
        with patch("booking_dates.nairobi_today", return_value=self.TODAY):
            self.assertEqual(
                website._ai_date_range("2026-12-07", "2026-12-08"),
                (date(2026, 12, 7), date(2026, 12, 8)),
            )

    def test_natural_date_ranges_use_nairobi_today_and_kenyan_numeric_order(self):
        examples = {
            "tomorrow for one night": (date(2026, 12, 7), date(2026, 12, 8)),
            "I am coming tomorrow for one day": (
                date(2026, 12, 7),
                date(2026, 12, 8),
            ),
            "today until tomorrow": (date(2026, 12, 6), date(2026, 12, 7)),
            "from the 12th to the 13th of this month": (
                date(2026, 12, 12),
                date(2026, 12, 13),
            ),
            "from the 12th to the 13th of this month for two nights": (
                date(2026, 12, 12),
                date(2026, 12, 13),
            ),
            "this weekend for one night": (
                date(2026, 12, 12),
                date(2026, 12, 13),
            ),
            "7 December to 8 December 2026": (
                date(2026, 12, 7),
                date(2026, 12, 8),
            ),
            "06/12/2026 to 07/12/2026": (
                date(2026, 12, 6),
                date(2026, 12, 7),
            ),
            "this weekend": (date(2026, 12, 12), date(2026, 12, 14)),
            "next week": (date(2026, 12, 7), date(2026, 12, 14)),
        }

        for message, expected in examples.items():
            with self.subTest(message=message):
                state = extract_booking_state(message, today=self.TODAY)
                self.assertEqual(
                    (state["check_in"], state["check_out"]),
                    tuple(day.isoformat() for day in expected),
                )
                self.assertEqual(
                    state["nights"],
                    (expected[1] - expected[0]).days,
                )

    def test_complete_guest_message_is_extracted_and_date_changes_preserve_it(self):
        apartment_listings = [{"id": 7, "name": "Room 7"}]
        state = extract_booking_state(
            "My full name is John Doe, I'll be coming tomorrow to stay for a day. "
            "I'm coming alone. Any apartment can work.",
            apartments=apartment_listings,
            today=self.TODAY,
        )

        self.assertEqual(state["guest_name"], "John Doe")
        self.assertEqual(state["check_in"], "2026-12-07")
        self.assertEqual(state["check_out"], "2026-12-08")
        self.assertEqual(state["nights"], 1)
        self.assertEqual(state["guests"], 1)
        self.assertIsNone(state["apartment_id"])
        self.assertEqual(state["apartment_preference"], "any")

        updated = extract_booking_state(
            "Actually, I want to stay from the 12th to the 13th of this month.",
            state,
            apartments=apartment_listings,
            today=self.TODAY,
        )
        self.assertEqual(updated["guest_name"], "John Doe")
        self.assertEqual(updated["guests"], 1)
        self.assertEqual(updated["apartment_preference"], "any")
        self.assertEqual(updated["check_in"], "2026-12-12")
        self.assertEqual(updated["check_out"], "2026-12-13")

    def test_extracts_contact_details_and_specific_apartment(self):
        state = extract_booking_state(
            "My name is Jane Smith, email jane@example.com, phone +254 700 000 000. "
            "Room 7 is my preference. We are two guests.",
            apartments=[{"id": 7, "name": "Room 7"}],
            today=self.TODAY,
        )

        self.assertEqual(state["guest_name"], "Jane Smith")
        self.assertEqual(state["guest_email"], "jane@example.com")
        self.assertEqual(state["guest_phone"], "+254700000000")
        self.assertEqual(state["guests"], 2)
        self.assertEqual(state["apartment_id"], 7)
        self.assertEqual(state["apartment_preference"], "Room 7")

    def test_booking_state_overrides_stale_model_tool_arguments(self):
        result = website._ai_booking_arguments_with_state(
            {
                "guest_name": "Old Name",
                "check_in": "2026-12-07",
                "check_out": "2026-12-08",
                "guests": 3,
                "apartment_id": 7,
            },
            {
                "guest_name": "John Doe",
                "check_in": "2026-12-12",
                "check_out": "2026-12-13",
                "guests": 1,
                "apartment_id": None,
                "apartment_preference": "any",
            },
        )

        self.assertEqual(result["guest_name"], "John Doe")
        self.assertEqual(result["check_in"], "2026-12-12")
        self.assertEqual(result["check_out"], "2026-12-13")
        self.assertEqual(result["guests"], 1)
        self.assertIsNone(result["apartment_id"])

    def test_missing_category_preference_defaults_to_any_available_category(self):
        result = website._ai_booking_arguments_with_state(
            {
                "apartment_id": 7,
                "check_in": "2026-12-12",
                "check_out": "2026-12-13",
                "guests": 1,
            },
            {},
        )

        self.assertIsNone(result["apartment_id"])

    def test_live_availability_includes_prices_facilities_and_conflicts(self):
        apartment_listings = [
            {
                "id": 7,
                "name": "Room 7",
                "description": "Garden view",
                "amenities": "Wi-Fi, kitchen",
                "photos": ["https://example.com/room.jpg"],
            }
        ]
        cursor = AvailabilityCursor(
            [{
                "id": 7,
                "name": "Room 7",
                "capacity": 2,
                "price_per_night": Decimal("4000.00"),
            }],
        )

        with patch("booking_dates.nairobi_today", return_value=self.TODAY):
            result = website._ai_live_availability(
                cursor,
                {
                    "check_in": "2026-12-12",
                    "check_out": "2026-12-13",
                    "guests": 1,
                },
                apartment_listings,
            )

        self.assertEqual(result["available"][0]["price_per_night"], "4000.00")
        self.assertEqual(result["available"][0]["amenities"], "Wi-Fi, kitchen")
        booking_query = next(
            query for query, _ in cursor.queries
            if query.startswith("SELECT id FROM bookings")
        )
        self.assertIn("status IN ('Pending','Confirmed','Approved')", booking_query)

        updated_state = extract_booking_state(
            "What are the prices?",
            {
                "check_in": "2026-12-12",
                "check_out": "2026-12-13",
                "guests": 1,
            },
            today=self.TODAY,
        )
        self.assertEqual(updated_state["check_in"], "2026-12-12")
        self.assertEqual(updated_state["guests"], 1)

        busy_cursor = AvailabilityCursor(
            cursor.apartments,
            busy_ids={7},
        )
        busy_result = website._ai_live_availability(
            busy_cursor,
            updated_state,
            apartment_listings,
            today=self.TODAY,
        )
        self.assertEqual(busy_result["available"], [])


if __name__ == "__main__":
    unittest.main()
