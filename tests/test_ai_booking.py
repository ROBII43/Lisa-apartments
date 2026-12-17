import json
import unittest
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import Mock, patch

import app as website


class AvailabilityCursor:
    def __init__(self, rooms=None, busy_ids=()):
        self.rooms = rooms or [{
            "id": 7,
            "name": "Room 7",
            "capacity": 2,
            "price_per_night": Decimal("4000.00"),
        }]
        self.busy_ids = set(busy_ids)
        self.rows = []

    def execute(self, query, params=()):
        if query.startswith("SELECT * FROM apartments"):
            apartment_id = params[0] if params else None
            self.rows = [
                {
                    **room,
                    "category_key": "standard",
                    "room_start": 1,
                    "room_end": 20,
                    "is_active": 1,
                    "discount_enabled": 0,
                    "discount_type": None,
                    "discount_value": Decimal("0"),
                    "discount_start_date": None,
                    "discount_end_date": None,
                    "amenities": "Wi-Fi",
                }
                for room in self.rooms
                if apartment_id is None or room["id"] == apartment_id
            ]
        elif query.startswith("SELECT r.id, r.room_number FROM apartment_rooms"):
            category_id = params[0]
            self.rows = [
                {"id": room["id"], "room_number": room["id"]}
                for room in self.rooms
                if room["id"] == category_id
            ]
        elif query.startswith("SELECT id FROM bookings"):
            self.rows = [(1,)] if params[0] in self.busy_ids else []
        elif query.startswith("SELECT id, name, capacity, price_per_night"):
            apartment_id = params[0] if params else None
            self.rows = [
                room for room in self.rooms
                if apartment_id is None or room["id"] == apartment_id
            ]
        else:
            self.rows = []

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class BookingInsertCursor:
    def __init__(self, room_count):
        self.rooms = [
            {"id": room_id, "room_number": room_id}
            for room_id in range(1, room_count + 1)
        ]
        self.rows = []
        self.lastrowid = 91
        self.inserted_booking = None
        self.assigned_rooms = []

    def execute(self, query, params=()):
        if "FROM apartment_rooms r" in query:
            self.rows = self.rooms
        elif query.startswith("SELECT id FROM bookings"):
            self.rows = []
        elif query.startswith("INSERT INTO bookings"):
            self.inserted_booking = params
        elif query.startswith("INSERT INTO booking_rooms"):
            self.assigned_rooms.append(params[1])
        else:
            self.rows = []

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class AiBookingTests(unittest.TestCase):
    def booking_arguments(self, **overrides):
        arguments = {
            "guest_name": "Amina Guest",
            "guest_phone": "+254700000000",
            "guest_email": "amina@example.com",
            "apartment_id": 7,
            "check_in": (date.today() + timedelta(days=14)).isoformat(),
            "check_out": (date.today() + timedelta(days=17)).isoformat(),
            "check_in_time": None,
            "check_out_time": None,
            "guests": 2,
            "notes": None,
        }
        arguments.update(overrides)
        return arguments

    def test_booking_validation_uses_live_availability_and_capacity(self):
        cursor = AvailabilityCursor()
        booking, selected = website._validate_ai_booking(
            self.booking_arguments(),
            cursor,
        )

        self.assertEqual(selected["name"], "Room 7")
        self.assertEqual(booking["guests"], 2)

        with self.assertRaisesRegex(ValueError, "No room categories"):
            website._validate_ai_booking(
                self.booking_arguments(guests=3, apartment_id=None),
                cursor,
            )

        busy_cursor = AvailabilityCursor(
            rooms=[
                {
                    "id": 7,
                    "name": "Room 7",
                    "capacity": 2,
                    "price_per_night": Decimal("4000.00"),
                },
                {
                    "id": 8,
                    "name": "Room 8",
                    "capacity": 2,
                    "price_per_night": Decimal("4500.00"),
                },
            ],
            busy_ids={7},
        )
        with self.assertRaisesRegex(ValueError, "no suitable available room"):
            website._validate_ai_booking(
                self.booking_arguments(),
                busy_cursor,
            )

    def test_pending_booking_assigns_a_room_and_snapshots_discounted_total(self):
        class BookingCursor(AvailabilityCursor):
            def __init__(self, busy_ids=()):
                super().__init__(busy_ids=busy_ids)
                self.inserted_booking = None
                self.lastrowid = 91

            def execute(self, query, params=()):
                if query.startswith("INSERT INTO bookings"):
                    self.inserted_booking = params
                    return
                if query.startswith("INSERT INTO booking_status_history"):
                    return
                super().execute(query, params)

        today = date(2026, 12, 7)
        booking = {
            "guest_name": "Amina Guest",
            "guest_phone": "+254700000000",
            "guest_email": "amina@example.com",
            "apartment_id": 7,
            "check_in": date(2026, 12, 8),
            "check_in_time": None,
            "check_out": date(2026, 12, 10),
            "check_out_time": None,
            "guests": 2,
            "notes": None,
        }
        selected = {
            "id": 7,
            "name": "Standard Rooms",
            "capacity": 2,
            "price_per_night": Decimal("4000.00"),
            "discount_enabled": True,
            "discount_type": "percentage",
            "discount_value": Decimal("10.00"),
            "discount_start_date": today,
            "discount_end_date": today,
        }

        cursor = BookingCursor()
        with patch.object(website, "nairobi_today", return_value=today), patch(
            "accommodation.nairobi_today",
            return_value=today,
        ), patch(
            "booking_dates.nairobi_today",
            return_value=today,
        ):
            booking_id, _reference, booking_value = website.insert_pending_booking(
                cursor,
                dict(booking),
                selected,
            )

        self.assertEqual(booking_id, 91)
        self.assertEqual(booking_value, Decimal("7200.00"))
        self.assertEqual(cursor.inserted_booking[5], 7)
        self.assertEqual(cursor.inserted_booking[16:20], (
            Decimal("7200.00"),
            Decimal("8000.00"),
            Decimal("800.00"),
            True,
        ))

        one_night_booking = dict(
            booking,
            check_out=date(2026, 12, 9),
        )
        no_discount_category = dict(
            selected,
            discount_enabled=False,
            discount_value=Decimal("0"),
        )
        one_night_cursor = BookingCursor()
        with patch.object(website, "nairobi_today", return_value=today), patch(
            "accommodation.nairobi_today",
            return_value=today,
        ), patch(
            "booking_dates.nairobi_today",
            return_value=today,
        ):
            _booking_id, _reference, one_night_total = (
                website.insert_pending_booking(
                    one_night_cursor,
                    one_night_booking,
                    no_discount_category,
                )
            )
        self.assertEqual(one_night_total, Decimal("4000.00"))
        self.assertEqual(one_night_cursor.inserted_booking[10], 2)

        overlapping_cursor = BookingCursor(busy_ids={7})
        with patch.object(website, "nairobi_today", return_value=today), patch(
            "accommodation.nairobi_today",
            return_value=today,
        ), patch(
            "booking_dates.nairobi_today",
            return_value=today,
        ):
            with self.assertRaisesRegex(ValueError, "Only 0 room\\(s\\) are available"):
                website.insert_pending_booking(
                    overlapping_cursor,
                    dict(booking),
                    selected,
                )
        self.assertIsNone(overlapping_cursor.inserted_booking)

    def test_booking_summary_states_room_rate_is_not_per_guest(self):
        summary = website._ai_booking_summary(
            {
                "check_in": date(2026, 12, 8),
                "check_out": date(2026, 12, 9),
                "guests": 2,
                "guest_name": "Amina Guest",
                "guest_phone": "+254700000000",
                "guest_email": "amina@example.com",
                "check_in_time": None,
                "check_out_time": None,
                "notes": None,
            },
            {
                "name": "Standard Rooms",
                "room_start": 1,
                "room_end": 20,
                "effective_price_per_night": Decimal("4000.00"),
                "original_price": Decimal("4000.00"),
                "discount_active": False,
                "available_room_count": 1,
            },
        )

        self.assertIn("Guests: 2", summary)
        self.assertIn("KSh 4,000.00 per room per night", summary)
        self.assertIn(
            "KSh 4,000.00 for one room for the full stay (1 night)",
            summary,
        )
        self.assertIn("guest count does not multiply the room rate", summary)

    def test_room_capacity_and_multinight_price_matrix(self):
        cases = (
            ("Economy Rooms", 2000, 1, 1, 1, 1, 2000),
            ("Economy Rooms", 2000, 1, 1, 2, 1, None),
            ("Standard Rooms", 4000, 2, 1, 2, 1, 4000),
            ("Standard Rooms", 4000, 2, 1, 3, 1, None),
            ("Economy Rooms", 2000, 1, 2, 2, 1, 4000),
            ("Standard Rooms", 4000, 2, 2, 4, 1, 8000),
            ("Standard Rooms", 4000, 2, 2, 5, 1, None),
            ("Economy Rooms", 2000, 1, 1, 1, 2, 4000),
            ("Standard Rooms", 4000, 2, 1, 2, 2, 8000),
        )
        check_in = date.today() + timedelta(days=3)

        for name, price, capacity, rooms, guests, nights, expected in cases:
            with self.subTest(
                name=name,
                rooms=rooms,
                guests=guests,
                nights=nights,
            ):
                cursor = BookingInsertCursor(rooms)
                booking = {
                    "guest_name": "Amina Guest",
                    "guest_phone": "+254700000000",
                    "guest_email": "amina@example.com",
                    "apartment_id": 7,
                    "check_in": check_in,
                    "check_in_time": None,
                    "check_out": check_in + timedelta(days=nights),
                    "check_out_time": None,
                    "guests": guests,
                    "rooms_booked": rooms,
                    "notes": None,
                }
                selected = {
                    "id": 7,
                    "name": name,
                    "capacity": capacity,
                    "price_per_night": Decimal(price),
                    "discount_enabled": False,
                }

                if expected is None:
                    with self.assertRaisesRegex(ValueError, "accommodate up to"):
                        website.insert_pending_booking(cursor, booking, selected)
                    self.assertIsNone(cursor.inserted_booking)
                    continue

                with patch("booking_dates.nairobi_today", return_value=check_in):
                    _booking_id, _reference, actual = (
                        website.insert_pending_booking(
                            cursor,
                            booking,
                            selected,
                        )
                    )
                self.assertEqual(actual, Decimal(expected))
                self.assertEqual(len(cursor.assigned_rooms), rooms)
                self.assertEqual(cursor.inserted_booking[10], guests)
                self.assertEqual(cursor.inserted_booking[11], rooms)

    def test_confirmation_requires_an_explicit_confirmation_message(self):
        self.assertEqual(website._ai_confirmation_intent("CONFIRM"), "confirm")
        self.assertEqual(website._ai_confirmation_intent("Yes, please"), "confirm")
        self.assertEqual(website._ai_confirmation_intent("Cancel request"), "cancel")
        self.assertIsNone(
            website._ai_confirmation_intent("Yes, but change the dates first")
        )

    def test_management_escalation_requires_consent_and_is_not_resent(self):
        self.assertFalse(website._ai_escalation_is_authorized("Hi", []))
        self.assertTrue(
            website._ai_escalation_is_authorized(
                "Could I speak to a manager?",
                [],
            )
        )
        confirmation_history = [
            {
                "role": "assistant",
                "content": "Would you like me to forward this to management?",
            },
            {"role": "user", "content": "Yes, please"},
        ]
        self.assertTrue(
            website._ai_escalation_is_authorized(
                "Yes, please",
                confirmation_history,
            )
        )

        with patch.object(website, "deliver_logged_email") as deliver:
            denied = website._send_ai_escalation(
                None,
                None,
                55,
                "conversation-uuid",
                {"ai_escalation_email": "manager@example.com"},
                "Question",
                "Hi",
                [],
            )
            duplicate = website._send_ai_escalation(
                None,
                None,
                55,
                "conversation-uuid",
                {"ai_escalation_email": "manager@example.com"},
                "Question",
                "Yes, please",
                confirmation_history,
                already_escalated=True,
            )

        self.assertFalse(denied["ok"])
        self.assertTrue(duplicate["ok"])
        deliver.assert_not_called()

    def test_confirmed_chat_request_is_saved_as_pending_once(self):
        class SubmitCursor(AvailabilityCursor):
            def __init__(self, claim_rowcount=1):
                super().__init__()
                self.rowcount = 0
                self.claim_rowcount = claim_rowcount
                self.lastrowid = None
                self.queries = []

            def execute(self, query, params=()):
                self.queries.append((query, params))
                if query.startswith("UPDATE ai_conversations SET booking_draft=NULL"):
                    self.rowcount = self.claim_rowcount
                    return
                if query.startswith("INSERT INTO bookings"):
                    self.lastrowid = 101
                    self.rowcount = 1
                    return
                if query.startswith("INSERT INTO booking_status_history"):
                    self.rowcount = 1
                    return
                super().execute(query, params)

        class Connection:
            def __init__(self):
                self.commits = 0
                self.rollbacks = 0

            def commit(self):
                self.commits += 1

            def rollback(self):
                self.rollbacks += 1

        validation_cursor = AvailabilityCursor()
        booking, selected = website._validate_ai_booking(
            self.booking_arguments(),
            validation_cursor,
        )
        draft = website._ai_booking_draft_json(booking, selected)
        cursor = SubmitCursor()
        connection = Connection()

        with (
            patch.object(
                website,
                "load_email_settings",
                return_value={"notify_bookings": "0"},
            ),
            patch.object(website, "email_logo_url", return_value=""),
            patch.object(website, "record_system_log"),
        ):
            result = website._submit_ai_booking_draft(
                connection,
                cursor,
                55,
                draft,
            )

        self.assertEqual(result["booking"]["status"], "Pending")
        self.assertIn("not a confirmed booking", result["reply"])
        self.assertTrue(any("VALUES" in query and "'Pending'" in query for query, _ in cursor.queries))
        self.assertEqual(connection.commits, 1)

        duplicate_cursor = SubmitCursor(claim_rowcount=0)
        duplicate_result = website._submit_ai_booking_draft(
            connection,
            duplicate_cursor,
            55,
            draft,
        )
        self.assertNotIn("booking", duplicate_result)
        self.assertFalse(any(query.startswith("INSERT INTO bookings") for query, _ in duplicate_cursor.queries))

    @patch.dict("os.environ", {"AI_API_KEY": "test-key"}, clear=False)
    @patch("app.urllib.request.urlopen")
    def test_configured_ai_receives_history_and_booking_tools(self, urlopen):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.read.return_value = json.dumps({
            "choices": [{
                "message": {
                    "content": None,
                    "tool_calls": [{
                        "id": "call-1",
                        "type": "function",
                        "function": {
                            "name": "check_availability",
                            "arguments": "{}",
                        },
                    }],
                },
            }],
        }).encode("utf-8")
        urlopen.return_value = response

        result = website.call_configured_ai(
            {
                "ai_provider": "OpenAI",
                "ai_model": "gpt-4o-mini",
                "ai_business_description": "",
                "ai_accommodation_info": "",
                "ai_policies": "",
            },
            "Can I book?",
            [],
            [],
            history=[{"role": "user", "content": "Can I book?"}],
            tools=website.AI_CHAT_TOOLS,
        )

        self.assertEqual(result["tool_calls"][0]["id"], "call-1")
        sent = json.loads(urlopen.call_args.args[0].data)
        self.assertEqual(sent["messages"][-1]["content"], "Can I book?")
        self.assertEqual(
            {tool["function"]["name"] for tool in sent["tools"]},
            {
                "check_availability",
                "prepare_booking_request",
                "escalate_to_management",
            },
        )
        self.assertEqual(sent["model"], "gpt-4o-mini")
        self.assertIn("email address is required", sent["messages"][0]["content"])
        prepare_tool = next(
            tool["function"]
            for tool in sent["tools"]
            if tool["function"]["name"] == "prepare_booking_request"
        )
        self.assertEqual(
            prepare_tool["parameters"]["properties"]["guest_email"]["type"],
            "string",
        )

    def test_ai_booking_requires_a_valid_email_address(self):
        cursor = AvailabilityCursor()

        with self.assertRaisesRegex(ValueError, "valid email address"):
            website._validate_ai_booking(
                self.booking_arguments(guest_email=None),
                cursor,
            )
        with self.assertRaisesRegex(ValueError, "valid email address"):
            website._validate_ai_booking(
                self.booking_arguments(guest_email="not-an-email"),
                cursor,
            )

        booking, _ = website._validate_ai_booking(
            self.booking_arguments(guest_email="guest@example.com"),
            cursor,
        )
        self.assertEqual(booking["guest_email"], "guest@example.com")

    def test_model_cannot_invent_missing_guest_email(self):
        arguments = website._ai_booking_arguments_with_state(
            self.booking_arguments(guest_email="invented@example.com"),
            {},
        )

        self.assertIsNone(arguments["guest_email"])
        with self.assertRaisesRegex(ValueError, "valid email address"):
            website._validate_ai_booking(arguments, AvailabilityCursor())

    def test_chat_stages_then_submits_only_after_explicit_confirmation(self):
        class Repository:
            def __init__(self):
                self.conversation_id = 55
                self.conversation_uuid = "conversation-uuid"
                self.booking_draft = None
                self.booking_state = None
                self.messages = []
                self.booking_status = None
                self.commits = 0
                self.apartment = {
                    "id": 7,
                    "name": "Room 7",
                    "description": "Comfortable room",
                    "capacity": 2,
                    "price_per_night": Decimal("4000.00"),
                    "amenities": "Wi-Fi",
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

            def connect(self):
                return Connection(self)

        class Cursor:
            def __init__(self, repository):
                self.repository = repository
                self.rows = []
                self.lastrowid = None
                self.rowcount = 0

            def execute(self, query, params=()):
                self.rows = []
                if query.startswith("SELECT id, conversation_uuid, booking_draft"):
                    self.rows = [{
                        "id": self.repository.conversation_id,
                        "conversation_uuid": self.repository.conversation_uuid,
                        "booking_draft": self.repository.booking_draft,
                        "booking_state": self.repository.booking_state,
                    }]
                elif query.startswith("INSERT INTO ai_conversations"):
                    self.lastrowid = self.repository.conversation_id
                    self.repository.conversation_uuid = params[0]
                elif query.startswith("INSERT INTO ai_messages"):
                    self.repository.messages.append({
                        "role": "customer" if "'customer'" in query else "assistant",
                        "message": params[1],
                    })
                elif query.startswith("SELECT id, name, description"):
                    self.rows = [self.repository.apartment]
                elif query.startswith("SELECT * FROM apartments"):
                    self.rows = [self.repository.apartment]
                elif query.startswith("SELECT r.id, r.room_number FROM apartment_rooms"):
                    self.rows = [{"id": 7, "room_number": 7}]
                elif query.startswith("SELECT question, answer FROM faqs"):
                    self.rows = []
                elif query.startswith("SELECT message FROM ai_messages"):
                    self.rows = [
                        {"message": item["message"]}
                        for item in self.repository.messages
                        if item["role"] == "customer"
                    ]
                elif query.startswith("SELECT role, message FROM ai_messages"):
                    self.rows = [
                        dict(message)
                        for message in self.repository.messages[-params[1]:]
                    ]
                elif query.startswith("SELECT id, name, capacity, price_per_night"):
                    apartment_id = params[0] if params else None
                    if apartment_id is None or apartment_id == self.repository.apartment["id"]:
                        self.rows = [{
                            key: self.repository.apartment[key]
                            for key in ("id", "name", "capacity", "price_per_night")
                        }]
                elif query.startswith("SELECT id FROM bookings"):
                    self.rows = []
                elif query.startswith("UPDATE ai_conversations SET booking_state=%s"):
                    self.repository.booking_state = params[0]
                elif query.startswith("UPDATE ai_conversations SET booking_draft=%s"):
                    self.repository.booking_draft = params[0]
                    self.rowcount = 1
                elif query.startswith("UPDATE ai_conversations SET booking_draft=NULL"):
                    self.rowcount = int(
                        self.repository.booking_draft == params[-1]
                    )
                    if self.rowcount:
                        self.repository.booking_draft = None
                elif query.startswith("INSERT INTO bookings"):
                    self.repository.booking_status = "Pending"
                    self.lastrowid = 101
                    self.rowcount = 1
                elif query.startswith("INSERT INTO booking_status_history"):
                    self.rowcount = 1

            def fetchone(self):
                return self.rows[0] if self.rows else None

            def fetchall(self):
                return self.rows

            def close(self):
                pass

        class Connection:
            def __init__(self, repository):
                self.repository = repository

            def cursor(self, **_kwargs):
                return Cursor(self.repository)

            def commit(self):
                self.repository.commits += 1

            def rollback(self):
                pass

            def close(self):
                pass

        repository = Repository()
        client = website.app.test_client()
        arguments = self.booking_arguments()
        tool_response = {
            "tool_calls": [{
                "id": "prepare-1",
                "type": "function",
                "function": {
                    "name": "prepare_booking_request",
                    "arguments": json.dumps(arguments),
                },
            }],
        }

        with (
            patch.object(website, "load_ai_settings", return_value={
                **website.AI_DEFAULT_SETTINGS,
                "ai_enabled": "1",
                "ai_model": "gpt-4o-mini",
            }),
            patch.object(website, "nairobi_today", return_value=date(2026, 12, 6)),
            patch("booking_dates.nairobi_today", return_value=date(2026, 12, 6)),
            patch.object(website, "db", side_effect=repository.connect),
            patch.object(website, "call_configured_ai", return_value=tool_response) as ai_call,
            patch.object(website, "load_email_settings", return_value={"notify_bookings": "0"}),
            patch.object(website, "email_logo_url", return_value=""),
            patch.object(website, "notify_new_booking") as notify,
            patch.object(website, "record_system_log"),
        ):
            staged = client.post(
                "/api/ai/chat",
                json={
                    "message": (
                        "My full name is John Doe, I'll be coming tomorrow to stay "
                        "for a day. I'm coming alone. Any apartment can work. "
                        "My email is john@example.com."
                    ),
                },
            )
            self.assertEqual(staged.status_code, 200)
            self.assertIsNotNone(repository.booking_draft)
            self.assertIsNone(repository.booking_status)
            self.assertEqual(repository.commits, 2)
            context = ai_call.call_args.kwargs["conversation_context"]
            self.assertEqual(context["local_today"], "2026-12-06")
            self.assertEqual(context["booking_state"]["guest_name"], "John Doe")
            self.assertEqual(context["booking_state"]["check_in"], "2026-12-07")
            self.assertEqual(context["booking_state"]["check_out"], "2026-12-08")
            self.assertEqual(context["booking_state"]["guests"], 1)
            self.assertEqual(
                context["booking_state"]["guest_email"],
                "john@example.com",
            )
            self.assertIsNone(context["booking_state"]["apartment_id"])
            self.assertEqual(
                context["live_availability"]["available"][0]["price_per_night"],
                "4000.00",
            )
            persisted_state = json.loads(repository.booking_state)
            self.assertEqual(persisted_state["guest_name"], "John Doe")
            self.assertEqual(persisted_state["check_out"], "2026-12-08")
            self.assertEqual(persisted_state["guest_email"], "john@example.com")
            self.assertEqual(
                json.loads(repository.booking_draft)["guest_email"],
                "john@example.com",
            )

            changed_dates = client.post(
                "/api/ai/chat",
                json={
                    "message": (
                        "Actually, I want to stay from the 12th to the 13th "
                        "of this month."
                    ),
                    "conversation_id": repository.conversation_uuid,
                },
            )
            self.assertEqual(changed_dates.status_code, 200)
            updated_context = ai_call.call_args.kwargs["conversation_context"]
            self.assertEqual(updated_context["booking_state"]["guest_name"], "John Doe")
            self.assertEqual(updated_context["booking_state"]["guests"], 1)
            self.assertEqual(
                updated_context["booking_state"]["guest_email"],
                "john@example.com",
            )
            self.assertEqual(
                updated_context["booking_state"]["check_in"],
                "2026-12-12",
            )
            self.assertEqual(
                updated_context["booking_state"]["check_out"],
                "2026-12-13",
            )
            self.assertEqual(
                json.loads(repository.booking_state)["check_out"],
                "2026-12-13",
            )

            submitted = client.post(
                "/api/ai/chat",
                json={
                    "message": "CONFIRM",
                    "conversation_id": repository.conversation_uuid,
                },
            )

        self.assertEqual(submitted.status_code, 200)
        self.assertEqual(repository.booking_status, "Pending")
        self.assertIn("pending review", submitted.get_json()["reply"])
        self.assertEqual(ai_call.call_count, 2)
        notify.assert_called_once()


if __name__ == "__main__":
    unittest.main()
