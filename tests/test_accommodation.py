import unittest
from datetime import date
from decimal import Decimal
from io import BytesIO

from openpyxl import load_workbook

import app as website
from database import _is_cloudinary_https_url, _legacy_room_number
from accommodation import (
    build_accommodation_report,
    category_pricing,
    validate_discount,
)


class AccommodationPricingTests(unittest.TestCase):
    TODAY = date(2026, 12, 7)

    def test_percentage_discount_activates_only_inside_configured_dates(self):
        category = {
            "price_per_night": Decimal("4000.00"),
            "discount_enabled": True,
            "discount_type": "percentage",
            "discount_value": Decimal("10.00"),
            "discount_start_date": date(2026, 12, 7),
            "discount_end_date": date(2026, 12, 10),
        }

        active = category_pricing(category, self.TODAY)
        self.assertEqual(active["original_price"], Decimal("4000.00"))
        self.assertEqual(active["price_per_night"], Decimal("3600.00"))
        self.assertEqual(active["discount_amount"], Decimal("400.00"))
        self.assertTrue(active["discount_active"])
        self.assertFalse(category_pricing(category, date(2026, 12, 11))["discount_active"])

    def test_fixed_discount_is_applied_once_and_never_below_zero(self):
        result = category_pricing(
            {
                "price_per_night": Decimal("2000.00"),
                "discount_enabled": True,
                "discount_type": "fixed",
                "discount_value": Decimal("200.00"),
                "discount_start_date": date(2026, 12, 1),
                "discount_end_date": date(2026, 12, 31),
            },
            self.TODAY,
        )

        self.assertEqual(result["price_per_night"], Decimal("1800.00"))
        self.assertEqual(result["discount_amount"], Decimal("200.00"))

    def test_discount_settings_reject_invalid_values_and_dates(self):
        with self.assertRaisesRegex(ValueError, "cannot exceed"):
            validate_discount(
                4000,
                True,
                "percentage",
                101,
                "2026-12-01",
                "2026-12-31",
            )
        with self.assertRaisesRegex(ValueError, "below zero"):
            validate_discount(
                200,
                True,
                "fixed",
                201,
                "2026-12-01",
                "2026-12-31",
            )
        with self.assertRaisesRegex(ValueError, "start and expiry"):
            validate_discount(
                4000,
                True,
                "fixed",
                100,
                "2026-12-31",
                "2026-12-01",
            )

    def test_disabled_discount_keeps_original_rate(self):
        self.assertEqual(
            category_pricing(
                {
                    "price_per_night": Decimal("4000.00"),
                    "discount_enabled": False,
                    "discount_type": "percentage",
                    "discount_value": Decimal("10.00"),
                    "discount_start_date": date(2026, 12, 1),
                    "discount_end_date": date(2026, 12, 31),
                },
                self.TODAY,
            )["price_per_night"],
            Decimal("4000.00"),
        )

    def test_accommodation_report_counts_rooms_bookings_revenue_and_occupancy(self):
        report = build_accommodation_report(
            [
                {
                    "id": 1,
                    "name": "Standard Rooms",
                    "room_start": 1,
                    "room_end": 3,
                },
                {
                    "id": 2,
                    "name": "Economy Rooms",
                    "room_start": 21,
                    "room_end": 22,
                },
            ],
            [
                {"id": 11, "category_id": 1, "room_number": 1, "status": "Available"},
                {"id": 12, "category_id": 1, "room_number": 2, "status": "Occupied"},
                {"id": 13, "category_id": 1, "room_number": 3, "status": "Available"},
                {"id": 21, "category_id": 2, "room_number": 21, "status": "Under maintenance"},
                {"id": 22, "category_id": 2, "room_number": 22, "status": "Inactive"},
            ],
            [
                {
                    "category_id": 1,
                    "room_id": 11,
                    "status": "Confirmed",
                    "check_in": date(2026, 12, 7),
                    "check_out": date(2026, 12, 9),
                    "booking_value": Decimal("7200.00"),
                    "discounted_booking": True,
                    "created_at": date(2026, 12, 7),
                },
                {
                    "category_id": 1,
                    "room_id": 13,
                    "status": "Pending",
                    "check_in": date(2026, 12, 7),
                    "check_out": date(2026, 12, 8),
                    "booking_value": Decimal("3600.00"),
                    "discounted_booking": True,
                    "created_at": date(2026, 12, 7),
                },
            ],
            date(2026, 12, 7),
            date(2026, 12, 8),
            date(2026, 12, 7),
        )

        standard = report["categories"][0]
        self.assertEqual(standard["total_rooms"], 3)
        self.assertEqual(standard["rooms_available"], 0)
        self.assertEqual(standard["rooms_occupied"], 2)
        self.assertEqual(standard["rooms_reserved"], 1)
        self.assertEqual(standard["bookings"], 2)
        self.assertEqual(standard["revenue"], Decimal("7200.00"))
        self.assertEqual(standard["discounted_bookings"], 2)
        self.assertEqual(standard["occupancy_rate"], 33.3)
        self.assertEqual(report["rooms_under_maintenance"], 1)
        self.assertEqual(report["monthly_revenue"][0]["month"], "2026-12")

        workbook = load_workbook(
            BytesIO(website.create_accommodation_xlsx(report)),
            read_only=True,
        )
        self.assertEqual(workbook.sheetnames, ["Accommodation", "Monthly revenue"])
        self.assertEqual(workbook["Accommodation"]["A4"].value, "Category")
        workbook.close()

    def test_legacy_cloudinary_assets_are_recognized_safely(self):
        self.assertEqual(_legacy_room_number("Room 7"), 7)
        self.assertEqual(_legacy_room_number("Standard Room #12"), 12)
        self.assertIsNone(_legacy_room_number("Garden Suite"))
        self.assertTrue(
            _is_cloudinary_https_url(
                "https://res.cloudinary.com/example/image/upload/room.jpg"
            )
        )
        self.assertFalse(
            _is_cloudinary_https_url(
                "http://res.cloudinary.com/example/image/upload/room.jpg"
            )
        )
        self.assertFalse(_is_cloudinary_https_url("uploads/room.jpg"))


if __name__ == "__main__":
    unittest.main()
