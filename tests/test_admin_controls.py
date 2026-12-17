import io
import json
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from cryptography.fernet import Fernet
import mysql.connector
from openpyxl import load_workbook

import app as website
import database
import email_service


class AdminControlTests(unittest.TestCase):
    @patch.dict("os.environ", {"GEMINI_API_KEY": "test-gemini-secret"})
    def test_ai_error_redaction_removes_configured_secret(self):
        message = website._redact_ai_error(
            "Provider error included key test-gemini-secret in its response."
        )

        self.assertNotIn("test-gemini-secret", message)
        self.assertIn("[REDACTED]", message)

    def test_column_migration_tolerates_another_worker_adding_it_first(self):
        class ConcurrentMigrationCursor:
            def __init__(self):
                self.column_exists = False
                self.checked = False

            def execute(self, query, _params=()):
                if query.startswith("SHOW COLUMNS"):
                    self.checked = True
                elif query.startswith("ALTER TABLE"):
                    self.column_exists = True
                    raise mysql.connector.Error(
                        msg="Duplicate column name 'booking_value'",
                        errno=1060,
                    )

            def fetchone(self):
                if self.checked:
                    self.checked = False
                    return ("booking_value",) if self.column_exists else None
                return None

        cursor = ConcurrentMigrationCursor()
        database._add_column_if_missing(
            cursor,
            "bookings",
            "booking_value",
            "DECIMAL(10,2) NULL",
        )
        self.assertTrue(cursor.column_exists)

    def test_role_permissions_are_restricted_by_role(self):
        self.assertTrue(website.role_can_access("super_admin", "admin_ai_settings"))
        self.assertTrue(website.role_can_access("booking_manager", "booking_status"))
        self.assertTrue(
            website.role_can_access("booking_manager", "export_accommodation_report")
        )
        self.assertFalse(website.role_can_access("booking_manager", "delete_apartment"))
        self.assertTrue(website.role_can_access("content_manager", "update_settings"))
        self.assertTrue(
            website.role_can_access("content_manager", "update_apartment_category")
        )
        self.assertTrue(
            website.role_can_access("content_manager", "update_apartment_room_status")
        )
        self.assertFalse(website.role_can_access("content_manager", "booking_status"))
        self.assertTrue(website.role_can_access("auditor", "admin_audit_logs"))
        self.assertFalse(website.role_can_access("auditor", "update_log_retention"))
        self.assertFalse(website.role_can_access("unknown", "admin_system_health"))

    def test_admin_dashboard_requires_verification_once_per_session(self):
        cursor = Mock()
        cursor.fetchone.return_value = {
            "id": 1,
            "username": "owner",
            "role": "super_admin",
        }
        connection = Mock()
        connection.cursor.return_value = cursor
        client = website.app.test_client()
        with client.session_transaction() as session:
            session["admin_id"] = 1

        with patch.object(website, "db", return_value=connection):
            response = client.get("/admin")

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/admin/verification"))

    def test_superadmin_initializes_a_hashed_verification_password(self):
        admin_cursor = Mock()
        admin_cursor.fetchone.return_value = {
            "id": 1,
            "username": "owner",
            "role": "super_admin",
        }
        admin_connection = Mock()
        admin_connection.cursor.return_value = admin_cursor

        settings_cursor = Mock()
        settings_cursor.fetchone.return_value = None
        settings_connection = Mock()
        settings_connection.cursor.return_value = settings_cursor

        save_cursor = Mock()
        save_cursor.rowcount = 1
        save_connection = Mock()
        save_connection.cursor.return_value = save_cursor

        client = website.app.test_client()
        with client.session_transaction() as session:
            session["admin_id"] = 1
            session["_csrf_token"] = "csrf-test"

        with patch.object(
            website,
            "db",
            side_effect=[admin_connection, settings_connection, save_connection],
        ), patch.object(website, "record_audit"):
            response = client.post(
                "/admin/verification",
                data={
                    "csrf_token": "csrf-test",
                    "verification_password": "a-strong-verification-password",
                    "verification_password_confirmation": (
                        "a-strong-verification-password"
                    ),
                },
            )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/admin"))
        stored_key, stored_hash = save_cursor.execute.call_args.args[1]
        self.assertEqual(
            stored_key,
            website.ADMIN_VERIFICATION_PASSWORD_SETTING,
        )
        self.assertNotEqual(stored_hash, "a-strong-verification-password")
        self.assertTrue(
            website.check_password_hash(
                stored_hash,
                "a-strong-verification-password",
            )
        )
        with client.session_transaction() as session:
            self.assertTrue(session["admin_verified"])

    def test_verification_password_cannot_be_initialized_by_non_superadmin(self):
        admin_cursor = Mock()
        admin_cursor.fetchone.return_value = {
            "id": 2,
            "username": "manager",
            "role": "booking_manager",
        }
        admin_connection = Mock()
        admin_connection.cursor.return_value = admin_cursor
        settings_cursor = Mock()
        settings_cursor.fetchone.return_value = None
        settings_connection = Mock()
        settings_connection.cursor.return_value = settings_cursor

        client = website.app.test_client()
        with client.session_transaction() as session:
            session["admin_id"] = 2
            session["_csrf_token"] = "csrf-test"

        with patch.object(
            website,
            "db",
            side_effect=[admin_connection, settings_connection],
        ):
            response = client.post(
                "/admin/verification",
                data={
                    "csrf_token": "csrf-test",
                    "verification_password": "a-strong-verification-password",
                    "verification_password_confirmation": (
                        "a-strong-verification-password"
                    ),
                },
            )

        self.assertEqual(response.status_code, 403)

    def test_correct_verification_password_marks_signin_session_verified(self):
        admin_cursor = Mock()
        admin_cursor.fetchone.return_value = {
            "id": 1,
            "username": "owner",
            "role": "super_admin",
        }
        admin_connection = Mock()
        admin_connection.cursor.return_value = admin_cursor
        settings_cursor = Mock()
        settings_cursor.fetchone.return_value = (
            website.generate_password_hash("a-strong-verification-password"),
        )
        settings_connection = Mock()
        settings_connection.cursor.return_value = settings_cursor

        client = website.app.test_client()
        with client.session_transaction() as session:
            session["admin_id"] = 1
            session["_csrf_token"] = "csrf-test"
            session["_admin_pending_booking_action_token"] = "C" * 40

        with patch.object(
            website,
            "db",
            side_effect=[admin_connection, settings_connection],
        ), patch.object(website, "record_audit"):
            response = client.post(
                "/admin/verification",
                data={
                    "csrf_token": "csrf-test",
                    "verification_password": "a-strong-verification-password",
                },
            )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            response.location.endswith("/booking-action/" + "C" * 40)
        )
        with client.session_transaction() as session:
            self.assertTrue(session["admin_verified"])
            self.assertNotIn("_admin_pending_booking_action_token", session)

    def test_booking_email_action_requires_a_verified_admin_session(self):
        token = "A" * 40
        client = website.app.test_client()
        with client.session_transaction() as session:
            session["_csrf_token"] = "csrf-test"

        response = client.post(
            f"/booking-action/{token}",
            data={"csrf_token": "csrf-test"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/admin/login"))
        with client.session_transaction() as session:
            self.assertEqual(
                session["_admin_pending_booking_action_token"],
                token,
            )

    def test_booking_email_action_redirects_unverified_admin_to_verification(self):
        token = "D" * 40
        client = website.app.test_client()
        with client.session_transaction() as session:
            session["admin_id"] = 1
            session["_csrf_token"] = "csrf-test"

        response = client.post(
            f"/booking-action/{token}",
            data={"csrf_token": "csrf-test"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/admin/verification"))
        with client.session_transaction() as session:
            self.assertEqual(
                session["_admin_pending_booking_action_token"],
                token,
            )

    def test_login_preserves_booking_action_until_session_verification(self):
        token = "B" * 40
        cursor = Mock()
        cursor.fetchone.return_value = {
            "id": 1,
            "username": "owner",
            "password_hash": website.generate_password_hash("admin-login-password"),
            "role": "super_admin",
        }
        connection = Mock()
        connection.cursor.return_value = cursor
        client = website.app.test_client()
        with client.session_transaction() as session:
            session["_csrf_token"] = "csrf-test"
            session["_admin_pending_booking_action_token"] = token

        with patch.object(website, "db", return_value=connection), patch.object(
            website,
            "record_audit",
        ), patch.object(website, "record_system_log"):
            response = client.post(
                "/admin/login",
                data={
                    "csrf_token": "csrf-test",
                    "username": "owner",
                    "password": "admin-login-password",
                },
            )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/admin/verification"))
        with client.session_transaction() as session:
            self.assertEqual(session["admin_id"], 1)
            self.assertEqual(
                session["_admin_pending_booking_action_token"],
                token,
            )
            self.assertNotIn("admin_verified", session)

    def test_background_log_context_does_not_require_http_request(self):
        self.assertIsNone(website.safe_client_ip())

    def test_admin_flash_messages_are_scoped_to_admin_pages(self):
        with website.app.test_request_context("/admin/email-settings"):
            website.session["admin_id"] = 1
            website.flash("Test email failed.", "error")
            self.assertNotIn("_flashes", website.session)
            self.assertEqual(
                website.session["_admin_flash_messages"],
                [("error", "Test email failed.")],
            )

        with website.app.test_request_context("/"):
            website.session["admin_id"] = 1
            website.session["_flashes"] = [("error", "Legacy admin error.")]
            website.session["_admin_flash_messages"] = [
                ("error", "Test email failed.")
            ]

            self.assertEqual(website.consume_flash_messages(), [])
            self.assertNotIn("_flashes", website.session)
            self.assertIn("_admin_flash_messages", website.session)

        with website.app.test_request_context("/admin"):
            website.session["_admin_flash_messages"] = [
                ("error", "Test email failed.")
            ]

            self.assertEqual(
                website.consume_flash_messages(),
                [("error", "Test email failed.")],
            )
            self.assertNotIn("_admin_flash_messages", website.session)

    def test_public_flash_messages_remain_visible_to_customers(self):
        with website.app.test_request_context("/"):
            website.flash("Your booking request was received.", "success")

            self.assertEqual(
                website.consume_flash_messages(),
                [("success", "Your booking request was received.")],
            )

    def test_booking_manager_cannot_open_ai_settings(self):
        cursor = Mock()
        cursor.fetchone.return_value = {
            "id": 12,
            "username": "booking",
            "role": "booking_manager",
        }
        connection = Mock()
        connection.cursor.return_value = cursor
        client = website.app.test_client()
        with client.session_transaction() as session:
            session["admin_id"] = 12

        with patch.object(website, "db", return_value=connection):
            response = client.get("/admin/ai-settings")

        self.assertEqual(response.status_code, 403)
        connection.close.assert_called_once()

    def test_category_update_serializes_discount_dates_in_audit_payload(self):
        admin_cursor = Mock()
        admin_cursor.fetchone.return_value = {
            "id": 1,
            "username": "owner",
            "role": "super_admin",
        }
        admin_connection = Mock()
        admin_connection.cursor.return_value = admin_cursor

        category_cursor = Mock()
        category_cursor.fetchone.return_value = {
            "id": 30001,
            "name": "Standard Rooms",
            "category_key": "standard",
            "room_start": 1,
            "room_end": 20,
        }
        category_cursor.fetchall.return_value = []
        category_connection = Mock()
        category_connection.cursor.return_value = category_cursor

        client = website.app.test_client()
        with client.session_transaction() as session:
            session["admin_id"] = 1
            session["admin_verified"] = True
            session["_csrf_token"] = "csrf-test"

        with patch.object(
            website,
            "db",
            side_effect=[admin_connection, category_connection],
        ), patch.object(
            website,
            "sync_category_rooms",
        ), patch.object(website, "record_audit") as record_audit:
            response = client.post(
                "/admin/category/30001/update",
                data={
                    "csrf_token": "csrf-test",
                    "name": "Standard Rooms",
                    "description": "Comfortable rooms",
                    "amenities": "Wi-Fi",
                    "price_per_night": "4000",
                    "room_start": "1",
                    "room_end": "20",
                    "capacity": "2",
                    "discount_enabled": "1",
                    "discount_type": "percentage",
                    "discount_value": "10",
                    "discount_start_date": "2026-12-08",
                    "discount_end_date": "2026-12-31",
                    "is_active": "1",
                },
            )

        self.assertEqual(response.status_code, 302)
        audit_payload = json.loads(record_audit.call_args.kwargs["new_value"])
        self.assertEqual(
            audit_payload["discount"]["discount_start_date"],
            "2026-12-08",
        )
        self.assertEqual(
            audit_payload["discount"]["discount_end_date"],
            "2026-12-31",
        )

    def test_email_settings_encrypts_provider_credentials_before_storage(self):
        admin_cursor = Mock()
        admin_cursor.fetchone.return_value = {
            "id": 1,
            "username": "owner",
            "role": "super_admin",
        }
        admin_connection = Mock()
        admin_connection.cursor.return_value = admin_cursor
        settings_cursor = Mock()
        settings_connection = Mock()
        settings_connection.cursor.return_value = settings_cursor
        encryption_key = Fernet.generate_key().decode("ascii")
        client = website.app.test_client()
        with client.session_transaction() as session:
            session["admin_id"] = 1
            session["admin_verified"] = True
            session["_csrf_token"] = "csrf-test"

        with patch.object(
            website,
            "db",
            side_effect=[admin_connection, settings_connection],
        ), patch.dict(
            "os.environ",
            {"EMAIL_CREDENTIAL_ENCRYPTION_KEY": encryption_key},
        ):
            response = client.post(
                "/admin/email-settings",
                data={
                    "csrf_token": "csrf-test",
                    "primary_recipient": "admin@example.com",
                    "sender_email": "onboarding@resend.dev",
                    "sender_name": "Lisa Apartments",
                    "smtp_port": "587",
                    "provider": "resend",
                    "resend_api_key": "test-dashboard-key",
                    "smtp_password": "test-dashboard-smtp",
                    "notify_bookings": "on",
                },
            )

        self.assertEqual(response.status_code, 302)
        stored_resend_key = settings_cursor.execute.call_args_list[0].args[1][1]
        stored_smtp_password = settings_cursor.execute.call_args_list[1].args[1][1]
        self.assertNotEqual(stored_resend_key, "test-dashboard-key")
        self.assertNotEqual(stored_smtp_password, "test-dashboard-smtp")
        with patch.dict(
            "os.environ",
            {"EMAIL_CREDENTIAL_ENCRYPTION_KEY": encryption_key},
        ):
            self.assertEqual(
                email_service.decrypt_resend_api_key(stored_resend_key),
                "test-dashboard-key",
            )
            self.assertEqual(
                email_service.decrypt_email_credential(stored_smtp_password),
                "test-dashboard-smtp",
            )
        self.assertNotIn(
            "test-dashboard-key",
            repr(settings_cursor.executemany.call_args.args[1]),
        )
        self.assertNotIn(
            "test-dashboard-smtp",
            repr(settings_cursor.executemany.call_args.args[1]),
        )
        self.assertNotIn("test-dashboard-key", stored_resend_key)
        self.assertNotIn("test-dashboard-smtp", stored_smtp_password)

    def test_email_settings_encrypts_brevo_api_key_before_storage(self):
        admin_cursor = Mock()
        admin_cursor.fetchone.return_value = {
            "id": 1,
            "username": "owner",
            "role": "super_admin",
        }
        admin_connection = Mock()
        admin_connection.cursor.return_value = admin_cursor
        settings_cursor = Mock()
        settings_connection = Mock()
        settings_connection.cursor.return_value = settings_cursor
        encryption_key = Fernet.generate_key().decode("ascii")
        client = website.app.test_client()
        with client.session_transaction() as session:
            session["admin_id"] = 1
            session["admin_verified"] = True
            session["_csrf_token"] = "csrf-test"

        with patch.object(
            website,
            "db",
            side_effect=[admin_connection, settings_connection],
        ), patch.dict(
            "os.environ",
            {"EMAIL_ENCRYPTION_KEY": encryption_key},
        ):
            response = client.post(
                "/admin/email-settings",
                data={
                    "csrf_token": "csrf-test",
                    "provider": "brevo",
                    "sender_email": "sender@example.com",
                    "reply_to_email": "replies@example.com",
                    "sender_name": "Lisa Apartments",
                    "smtp_port": "587",
                    "brevo_api_key": "test-brevo-secret",
                },
            )

        self.assertEqual(response.status_code, 302)
        saved_brevo_key = next(
            call.args[1][1]
            for call in settings_cursor.execute.call_args_list
            if call.args[1][0] == website.BREVO_API_KEY_SETTING
        )
        self.assertNotEqual(saved_brevo_key, "test-brevo-secret")
        self.assertNotIn("test-brevo-secret", saved_brevo_key)
        self.assertNotIn(
            "test-brevo-secret",
            repr(settings_cursor.executemany.call_args.args[1]),
        )
        with patch.dict(
            "os.environ",
            {"EMAIL_ENCRYPTION_KEY": encryption_key},
        ):
            self.assertEqual(
                email_service.decrypt_email_credential(saved_brevo_key),
                "test-brevo-secret",
            )

    def test_email_settings_encrypts_gmail_oauth_credentials(self):
        admin_cursor = Mock()
        admin_cursor.fetchone.return_value = {
            "id": 1,
            "username": "owner",
            "role": "super_admin",
        }
        admin_connection = Mock()
        admin_connection.cursor.return_value = admin_cursor
        settings_cursor = Mock()
        settings_connection = Mock()
        settings_connection.cursor.return_value = settings_cursor
        encryption_key = Fernet.generate_key().decode("ascii")
        client = website.app.test_client()
        with client.session_transaction() as session:
            session["admin_id"] = 1
            session["admin_verified"] = True
            session["_csrf_token"] = "csrf-test"

        with patch.object(
            website,
            "db",
            side_effect=[admin_connection, settings_connection],
        ), patch.dict(
            "os.environ",
            {"EMAIL_ENCRYPTION_KEY": encryption_key},
        ):
            response = client.post(
                "/admin/email-settings",
                data={
                    "csrf_token": "csrf-test",
                    "provider": "gmail",
                    "sender_email": "owner@gmail.com",
                    "sender_name": "Lisa Apartments",
                    "smtp_port": "587",
                    "gmail_client_id": "test-client-id",
                    "gmail_client_secret": "test-client-secret",
                    "gmail_refresh_token": "test-refresh-token",
                },
            )

        self.assertEqual(response.status_code, 302)
        saved_credentials = {
            call.args[1][0]: call.args[1][1]
            for call in settings_cursor.execute.call_args_list
            if call.args[1][0].startswith("email_gmail_")
        }
        self.assertEqual(
            set(saved_credentials),
            {
                website.GMAIL_CLIENT_ID_SETTING,
                website.GMAIL_CLIENT_SECRET_SETTING,
                website.GMAIL_REFRESH_TOKEN_SETTING,
            },
        )
        with patch.dict(
            "os.environ",
            {"EMAIL_ENCRYPTION_KEY": encryption_key},
        ):
            self.assertEqual(
                email_service.decrypt_email_credential(
                    saved_credentials[website.GMAIL_CLIENT_ID_SETTING]
                ),
                "test-client-id",
            )
            self.assertEqual(
                email_service.decrypt_email_credential(
                    saved_credentials[website.GMAIL_CLIENT_SECRET_SETTING]
                ),
                "test-client-secret",
            )
            self.assertEqual(
                email_service.decrypt_email_credential(
                    saved_credentials[website.GMAIL_REFRESH_TOKEN_SETTING]
                ),
                "test-refresh-token",
            )
        for secret in (
            "test-client-id",
            "test-client-secret",
            "test-refresh-token",
        ):
            self.assertNotIn(
                secret,
                repr(settings_cursor.executemany.call_args.args[1]),
            )
            self.assertNotIn(secret, repr(saved_credentials))

    def test_test_email_route_uses_logged_delivery_for_recipient(self):
        admin_cursor = Mock()
        admin_cursor.fetchone.side_effect = [
            {
                "id": 1,
                "username": "owner",
                "role": "super_admin",
            },
            (1,),
        ]
        admin_connection = Mock()
        admin_connection.cursor.return_value = admin_cursor
        client = website.app.test_client()
        with client.session_transaction() as session:
            session["admin_id"] = 1
            session["admin_verified"] = True
            session["_csrf_token"] = "csrf-test"

        with patch.object(
            website,
            "db",
            return_value=admin_connection,
        ), patch.object(
            website,
            "load_email_settings",
            return_value={"provider": "resend"},
        ), patch.object(
            website,
            "deliver_email_with_admin_copies",
            return_value=True,
        ) as deliver:
            response = client.post(
                "/admin/email-settings/test",
                data={
                    "csrf_token": "csrf-test",
                    "test_recipient": "test@example.com",
                },
            )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(deliver.call_args.args[1], "test@example.com")
        self.assertEqual(deliver.call_args.args[5], "test_email")

    def test_admin_can_reply_to_an_inquiry_by_email(self):
        admin_cursor = Mock()
        admin_cursor.fetchone.return_value = {
            "id": 1,
            "username": "owner",
            "role": "booking_manager",
        }
        admin_connection = Mock()
        admin_connection.cursor.return_value = admin_cursor

        enquiry_cursor = Mock()
        enquiry_cursor.fetchone.return_value = {
            "id": 12,
            "name": "Guest",
            "email": "guest@example.net",
            "subject": "Availability",
        }
        enquiry_connection = Mock()
        enquiry_connection.cursor.return_value = enquiry_cursor

        update_cursor = Mock()
        update_cursor.rowcount = 1
        update_connection = Mock()
        update_connection.cursor.return_value = update_cursor

        client = website.app.test_client()
        with client.session_transaction() as session:
            session["admin_id"] = 1
            session["admin_verified"] = True
            session["_csrf_token"] = "csrf-test"

        with patch.object(
            website,
            "db",
            side_effect=[admin_connection, enquiry_connection, update_connection],
        ), patch.object(
            website,
            "load_email_settings",
            return_value={"provider": "smtp"},
        ), patch.object(
            website,
            "email_logo_url",
            return_value="",
        ), patch.object(
            website,
            "deliver_email_with_admin_copies",
            return_value=True,
        ) as deliver:
            response = client.post(
                "/admin/enquiry/12/reply",
                data={
                    "csrf_token": "csrf-test",
                    "response": "Yes, we have availability.",
                },
            )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(deliver.call_args.args[1], "guest@example.net")
        self.assertEqual(deliver.call_args.args[5], "inquiry_reply")
        self.assertIn("Yes, we have availability.", deliver.call_args.args[4])
        self.assertIn(
            "UPDATE enquiries SET status='Responded'",
            update_cursor.execute.call_args.args[0],
        )

    def test_test_email_route_blocks_requests_over_rate_limit(self):
        admin_cursor = Mock()
        admin_cursor.fetchone.side_effect = [
            {
                "id": 1,
                "username": "owner",
                "role": "super_admin",
            },
            (4,),
        ]
        admin_connection = Mock()
        admin_connection.cursor.return_value = admin_cursor
        client = website.app.test_client()
        with client.session_transaction() as session:
            session["admin_id"] = 1
            session["admin_verified"] = True
            session["_csrf_token"] = "csrf-test"

        with patch.object(
            website,
            "db",
            return_value=admin_connection,
        ), patch.object(
            website,
            "deliver_logged_email",
        ) as deliver:
            response = client.post(
                "/admin/email-settings/test",
                data={
                    "csrf_token": "csrf-test",
                    "test_recipient": "admin@example.com",
                },
            )

        self.assertEqual(response.status_code, 302)
        deliver.assert_not_called()

    def test_brevo_webhook_requires_token_and_updates_delivery_state(self):
        client = website.app.test_client()
        connection = Mock()
        cursor = Mock()
        cursor.fetchone.return_value = (1,)
        connection.cursor.return_value = cursor
        payload = {
            "event": "delivered",
            "message-id": "<brevo-message@example.com>",
            "X-Mailin-custom": "email-event-reference",
            "ts_epoch": 1796562000000,
        }

        with patch.dict(
            "os.environ",
            {"BREVO_WEBHOOK_TOKEN": "webhook-secret"},
        ), patch.object(
            website,
            "db",
            return_value=connection,
        ):
            unauthorized = client.post("/webhooks/brevo", json=payload)
            self.assertEqual(unauthorized.status_code, 401)

            response = client.post(
                "/webhooks/brevo",
                json=payload,
                headers={"X-Brevo-Webhook-Token": "webhook-secret"},
            )

        self.assertEqual(response.status_code, 200)
        update_call = cursor.execute.call_args_list[-1]
        self.assertIn("delivery_status=IF", update_call.args[0])
        self.assertEqual(
            update_call.args[1],
            (
                "brevo-message@example.com",
                "delivered",
                "delivered",
                datetime.fromtimestamp(
                    1796562000,
                    timezone.utc,
                ).replace(tzinfo=None),
                "brevo-message@example.com",
                "email-event-reference",
            ),
        )
        self.assertEqual(connection.commit.call_count, 1)

    def test_log_xlsx_export_neutralizes_formulas(self):
        response = website.export_logs_xlsx(
            [{"event": "=1+1", "description": "safe"}],
            ["event", "description"],
            "logs.xlsx",
            "System Logs",
        )

        workbook = load_workbook(io.BytesIO(response.get_data()), data_only=False)
        sheet = workbook["System Logs"]
        self.assertEqual(sheet["A2"].value, "'=1+1")
        self.assertTrue(sheet["A1"].font.bold)
        self.assertEqual(
            response.mimetype,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    @patch.dict("os.environ", {"AI_API_KEY": "test-key"}, clear=False)
    @patch("app.urllib.request.urlopen")
    def test_openai_provider_uses_configured_model_and_server_key(self, urlopen):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.read.return_value = json.dumps({
            "choices": [{"message": {"content": "Hello."}}],
        }).encode("utf-8")
        urlopen.return_value = response

        reply = website.call_configured_ai(
            {
                "ai_provider": "OpenAI",
                "ai_model": "test-model",
                "ai_business_description": "",
                "ai_policies": "",
            },
            "Hello?",
            [],
            [],
        )

        self.assertEqual(reply, "Hello.")
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.openai.com/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-key")
        self.assertEqual(json.loads(request.data)["model"], "test-model")

    @patch.dict(
        "os.environ",
        {
            "AI_API_KEY": "openai-key",
            "AI_MODEL": "",
            "GEMINI_API_KEY": "gemini-key",
        },
        clear=False,
    )
    @patch("google.genai.Client")
    def test_gemini_provider_uses_developer_api_key_and_records_usage(self, client_class):
        client = client_class.return_value
        client.interactions.create.return_value = SimpleNamespace(
            steps=[],
            output_text="Hello there.",
            usage=SimpleNamespace(
                total_input_tokens=12,
                total_output_tokens=4,
                total_tokens=16,
            ),
        )

        result = website.call_configured_ai(
            {
                "ai_provider": "Gemini",
                "ai_model": "gemini-test-model",
                "ai_business_description": "",
                "ai_policies": "",
            },
            "Tomorrow.",
            [],
            [],
            history=[
                {"role": "user", "content": "I need accommodation."},
                {"role": "assistant", "content": "When are you planning to stay?"},
                {"role": "user", "content": "Tomorrow."},
            ],
            tools=[],
        )

        self.assertEqual(result["content"], "Hello there.")
        self.assertEqual(
            result["_usage"],
            {"input_tokens": 12, "output_tokens": 4, "total_tokens": 16},
        )
        client_class.assert_called_once_with(api_key="gemini-key")
        request = client.interactions.create.call_args.kwargs
        self.assertEqual(request["model"], "gemini-test-model")
        self.assertFalse(request["store"])
        self.assertEqual(request["timeout"], 12)
        self.assertEqual(
            request["input"],
            [
                {
                    "type": "user_input",
                    "content": [{"type": "text", "text": "I need accommodation."}],
                },
                {
                    "type": "model_output",
                    "content": [{"type": "text", "text": "When are you planning to stay?"}],
                },
                {
                    "type": "user_input",
                    "content": [{"type": "text", "text": "Tomorrow."}],
                },
            ],
        )

    @patch.dict("os.environ", {"GEMINI_API_KEY": "gemini-key"}, clear=False)
    @patch("google.genai.Client")
    def test_gemini_function_call_is_converted_to_existing_tool_contract(self, client_class):
        step = SimpleNamespace(
            type="function_call",
            id="gemini-call-1",
            name="check_availability",
            arguments={"check_in": "2030-01-01"},
            model_dump=lambda **_kwargs: {
                "type": "function_call",
                "id": "gemini-call-1",
                "name": "check_availability",
                "arguments": {"check_in": "2030-01-01"},
            },
        )
        client = client_class.return_value
        client.interactions.create.return_value = SimpleNamespace(
            steps=[step],
            output_text="",
            usage=None,
        )

        result = website.call_configured_ai(
            {
                "ai_provider": "Gemini",
                "ai_model": "gemini-test-model",
                "ai_business_description": "",
                "ai_policies": "",
            },
            "Are those dates available?",
            [],
            [],
            history=[{"role": "user", "content": "Are those dates available?"}],
            tools=website.AI_CHAT_TOOLS,
        )

        self.assertEqual(result["tool_calls"][0]["id"], "gemini-call-1")
        self.assertEqual(
            result["tool_calls"][0]["function"]["name"],
            "check_availability",
        )
        self.assertEqual(
            json.loads(result["tool_calls"][0]["function"]["arguments"]),
            {"check_in": "2030-01-01"},
        )
        tool_declarations = client.interactions.create.call_args.kwargs["tools"]
        self.assertEqual(
            {tool["name"] for tool in tool_declarations},
            {
                "check_availability",
                "prepare_booking_request",
                "escalate_to_management",
            },
        )

    def test_gemini_history_includes_function_result_for_followup_turn(self):
        history = [
            {"role": "user", "content": "Check these dates."},
            {
                "role": "assistant",
                "content": "",
                "_provider_steps": [{
                    "type": "function_call",
                    "id": "gemini-call-1",
                    "name": "check_availability",
                    "arguments": {"check_in": "2030-01-01"},
                }],
                "_provider_tool_names": {
                    "gemini-call-1": "check_availability",
                },
            },
            {
                "role": "tool",
                "tool_call_id": "gemini-call-1",
                "content": json.dumps({"available": [{"id": 7, "name": "Room 7"}]}),
            },
        ]

        interaction_input = website._gemini_interaction_input(history)

        self.assertEqual(interaction_input[1], {
            "type": "function_call",
            "id": "gemini-call-1",
            "name": "check_availability",
            "arguments": {"check_in": "2030-01-01"},
        })
        self.assertEqual(interaction_input[2], {
            "type": "function_result",
            "call_id": "gemini-call-1",
            "name": "check_availability",
            "result": {"available": [{"id": 7, "name": "Room 7"}]},
        })

    @patch("app.time.sleep")
    @patch.dict("os.environ", {"GEMINI_API_KEY": "gemini-key"}, clear=False)
    @patch("google.genai.Client")
    def test_gemini_retries_temporary_rate_limit(self, client_class, _sleep):
        from google.genai.errors import APIError

        client = client_class.return_value
        client.interactions.create.side_effect = [
            APIError(429, {"message": "rate limited"}),
            SimpleNamespace(steps=[], output_text="Hello.", usage=None),
        ]

        reply = website.call_configured_ai(
            {"ai_provider": "Gemini", "ai_model": "gemini-test-model"},
            "Hello",
            [],
            [],
        )

        self.assertEqual(reply, "Hello.")
        self.assertEqual(client.interactions.create.call_count, 2)
        _sleep.assert_called_once_with(0.5)

    @patch("app.time.sleep")
    @patch.dict("os.environ", {"GEMINI_API_KEY": "gemini-key"}, clear=False)
    @patch("google.genai.Client")
    def test_gemini_timeout_retries_then_returns_safe_error(self, client_class, sleep):
        client = client_class.return_value
        client.interactions.create.side_effect = TimeoutError("request timed out")

        with self.assertRaisesRegex(RuntimeError, "request timed out"):
            website.call_configured_ai(
                {"ai_provider": "Gemini", "ai_model": "gemini-test-model"},
                "Hello",
                [],
                [],
            )

        self.assertEqual(client.interactions.create.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [0.5, 1.0])

    @patch.dict("os.environ", {"AI_API_KEY": "test-key"}, clear=False)
    @patch("app.urllib.request.urlopen")
    def test_ai_provider_http_error_logs_status_without_response_body(self, urlopen):
        urlopen.side_effect = website.urllib.error.HTTPError(
            "https://api.openai.com/v1/chat/completions",
            401,
            "Unauthorized",
            {},
            io.BytesIO(b'{"error":"invalid API key"}'),
        )

        with self.assertRaisesRegex(RuntimeError, "HTTP 401") as error:
            website.call_configured_ai(
                {
                    "ai_provider": "OpenAI",
                    "ai_model": "gpt-4o-mini",
                    "ai_business_description": "",
                    "ai_policies": "",
                },
                "Hello?",
                [],
                [],
            )

        self.assertNotIn("invalid API key", str(error.exception))

    @patch.object(
        website,
        "load_log_retention_settings",
        return_value={
            "system_log_retention_days": 90,
            "audit_log_retention_days": 90,
        },
    )
    @patch.object(website, "db")
    def test_expired_logs_are_archived_before_active_rows_are_deleted(
        self,
        db_factory,
        _retention_settings,
    ):
        events = []
        selected_tables = set()

        class FakeCursor:
            def __init__(self, table):
                self.table = table
                self.rowcount = 0

            def execute(self, query, _params=()):
                if query.startswith("SELECT id FROM"):
                    if self.table in selected_tables:
                        self.rows = []
                    else:
                        selected_tables.add(self.table)
                        self.rows = [(7,)]
                elif query.startswith("INSERT INTO"):
                    events.append(("archive", self.table))
                    self.rowcount = 1
                elif query.startswith("DELETE FROM"):
                    events.append(("delete", self.table))
                    self.rowcount = 1

            def fetchall(self):
                return self.rows

            def close(self):
                pass

        class FakeConnection:
            def __init__(self, table):
                self.table = table

            def cursor(self):
                return FakeCursor(self.table)

            def commit(self):
                events.append(("commit", self.table))

            def rollback(self):
                events.append(("rollback", self.table))

            def close(self):
                pass

        connection_count = [0]

        def make_connection():
            table = "system_logs" if connection_count[0] < 2 else "audit_logs"
            connection_count[0] += 1
            return FakeConnection(table)

        db_factory.side_effect = make_connection

        result = website.archive_expired_logs(batch_size=10)

        self.assertEqual(result, {"system_logs": 1, "audit_logs": 1})
        self.assertLess(events.index(("archive", "system_logs")),
                        events.index(("delete", "system_logs")))
        self.assertLess(events.index(("archive", "audit_logs")),
                        events.index(("delete", "audit_logs")))
