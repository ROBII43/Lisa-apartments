import io
import json
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from cryptography.fernet import Fernet
import mysql.connector
from openpyxl import load_workbook

import app as website
import database
import email_service


class AdminControlTests(unittest.TestCase):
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
        self.assertFalse(website.role_can_access("booking_manager", "delete_apartment"))
        self.assertTrue(website.role_can_access("content_manager", "update_settings"))
        self.assertFalse(website.role_can_access("content_manager", "booking_status"))
        self.assertTrue(website.role_can_access("auditor", "admin_audit_logs"))
        self.assertFalse(website.role_can_access("auditor", "update_log_retention"))
        self.assertFalse(website.role_can_access("unknown", "admin_system_health"))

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
            "deliver_logged_email",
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
