import base64
import json
import os
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import parse_qs
from urllib.error import HTTPError
from unittest.mock import MagicMock, Mock, patch
from zoneinfo import ZoneInfo

import app as website
import database
import email_service
from reporting import (
    build_report,
    create_pdf,
    create_xlsx,
    report_period,
)


class EmailServiceTests(unittest.TestCase):
    def test_parse_recipients_deduplicates_and_rejects_invalid_addresses(self):
        self.assertEqual(
            email_service.parse_recipients(
                "owner@example.com",
                "OWNER@example.com; team@example.org",
            ),
            ["owner@example.com", "team@example.org"],
        )
        with self.assertRaises(ValueError):
            email_service.parse_recipients("not-an-email", "")

    def test_recipient_dedupe_keys_are_bounded_and_case_insensitive(self):
        prefix = "booking:123:received"
        first = website.recipient_dedupe_key(prefix, "Guest@Example.com")
        second = website.recipient_dedupe_key(prefix, "guest@example.com")

        self.assertEqual(first, second)
        self.assertLessEqual(len(first), 255)
        self.assertNotIn("@", first)

    def test_outgoing_email_is_copied_to_each_configured_admin(self):
        with patch.object(
            website,
            "admin_notification_recipients",
            return_value=[
                "admin@example.com",
                "second-admin@example.com",
                "GUEST@example.net",
            ],
        ), patch.object(
            website,
            "deliver_logged_email",
            return_value=True,
        ) as deliver:
            sent = website.deliver_email_with_admin_copies(
                {},
                "guest@example.net",
                "Booking update",
                "<p>Booking update</p>",
                "Booking update",
                "booking_status",
                "LISA-0001",
                "booking:1:confirmed",
            )

        self.assertTrue(sent)
        self.assertEqual(
            [call.args[1] for call in deliver.call_args_list],
            [
                "guest@example.net",
                "admin@example.com",
                "second-admin@example.com",
            ],
        )
        self.assertEqual(
            len({call.args[7] for call in deliver.call_args_list}),
            3,
        )

    def test_inquiry_notification_reply_address_is_the_guest(self):
        enquiry = {
            "id": 18,
            "name": "Guest",
            "email": "guest@example.net",
            "phone": "0700000000",
            "subject": "Availability",
            "category": "inquiry",
            "created_at": "Today",
            "message": "Are you available?",
        }
        with website.app.test_request_context("/"), patch.object(
            website,
            "email_logo_url",
            return_value="",
        ), patch.object(
            website,
            "deliver_email_with_admin_copies",
            return_value=True,
        ), patch.object(
            website,
            "send_to_admins",
            return_value=True,
        ) as send_to_admins:
            website.notify_new_enquiry(
                {"notify_inquiries": "1"},
                enquiry,
            )

        self.assertEqual(
            send_to_admins.call_args.kwargs["reply_to_email"],
            "guest@example.net",
        )
        self.assertIn(
            "Reply directly to this email",
            send_to_admins.call_args.args[3],
        )

    @patch("email_service.urlopen")
    def test_gmail_api_delivery_sets_reply_to_header(self, urlopen):
        token_response = MagicMock()
        token_response.read.return_value = b'{"access_token":"access-token"}'
        token_response.__enter__.return_value = token_response
        delivery_response = MagicMock()
        delivery_response.read.return_value = b'{"id":"gmail-message-id"}'
        delivery_response.__enter__.return_value = delivery_response
        urlopen.side_effect = [token_response, delivery_response]

        email_service.send_gmail_api_email(
            "client-id",
            "client-secret",
            "refresh-token",
            "sender@example.com",
            "Lisa Apartments",
            "admin@example.net",
            "New inquiry",
            "<p>Message</p>",
            "Message",
            (),
            20,
            reply_to_email="guest@example.net",
        )

        gmail_request = urlopen.call_args_list[1].args[0]
        payload = json.loads(gmail_request.data)
        raw_message = base64.urlsafe_b64decode(payload["raw"] + "===")
        self.assertIn(b"Reply-To: guest@example.net", raw_message)

    @patch("email_service.requests.post")
    def test_brevo_api_delivery_uses_encrypted_key_and_message_reference(
        self, post
    ):
        encryption_key = email_service.Fernet.generate_key().decode("ascii")
        response = Mock()
        response.status_code = 201
        response.json.return_value = {
            "messageId": "<brevo-message-id@example.com>",
        }
        post.return_value = response
        attachment = b"monthly report"
        with patch.dict(
            os.environ,
            {"EMAIL_ENCRYPTION_KEY": encryption_key, "EMAIL_TIMEOUT": "18"},
        ):
            encrypted_key = email_service.encrypt_email_credential(
                "test-brevo-secret"
            )
            result = email_service.send_email(
                {
                    "provider": "brevo",
                    "_brevo_api_key_encrypted": encrypted_key,
                    "sender_email": "sender@example.com",
                    "sender_name": "Lisa Apartments",
                    "reply_to_email": "replies@example.com",
                },
                "guest@example.net",
                "Booking acknowledgement",
                "<p>Booking received</p>",
                "Booking received",
                (("report.pdf", "application/pdf", attachment),),
                idempotency_key="booking:123:received:recipient",
            )

        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://api.brevo.com/v3/smtp/email")
        self.assertEqual(kwargs["headers"]["api-key"], "test-brevo-secret")
        self.assertEqual(kwargs["headers"]["Accept"], "application/json")
        self.assertEqual(kwargs["timeout"], (5, 18))
        self.assertEqual(
            kwargs["json"]["sender"],
            {"name": "Lisa Apartments", "email": "sender@example.com"},
        )
        self.assertEqual(
            kwargs["json"]["to"],
            [{"email": "guest@example.net"}],
        )
        self.assertEqual(
            kwargs["json"]["replyTo"],
            {"email": "replies@example.com"},
        )
        self.assertEqual(
            kwargs["json"]["attachment"],
            [
                {
                    "name": "report.pdf",
                    "content": base64.b64encode(attachment).decode("ascii"),
                }
            ],
        )
        self.assertEqual(
            kwargs["json"]["headers"]["X-Mailin-custom"],
            "booking:123:received:recipient",
        )
        self.assertEqual(result.provider, "brevo")
        self.assertEqual(result.provider_message_id, "brevo-message-id@example.com")
        self.assertEqual(result.http_status_code, 201)
        self.assertEqual(result.delivery_status, "accepted")
        response.close.assert_called_once()

    @patch("email_service.requests.post")
    @patch("email_service.requests.get")
    def test_brevo_test_validates_active_sender_before_sending(
        self, get, post
    ):
        encryption_key = email_service.Fernet.generate_key().decode("ascii")
        sender_response = Mock()
        sender_response.status_code = 200
        sender_response.json.return_value = {
            "senders": [{"email": "sender@example.com", "active": True}],
        }
        get.return_value = sender_response
        send_response = Mock()
        send_response.status_code = 201
        send_response.json.return_value = {"messageId": "brevo-id"}
        post.return_value = send_response

        with patch.dict(os.environ, {"EMAIL_ENCRYPTION_KEY": encryption_key}):
            encrypted_key = email_service.encrypt_email_credential("test-key")
            result = email_service.send_email(
                {
                    "provider": "brevo",
                    "_brevo_api_key_encrypted": encrypted_key,
                    "sender_email": "sender@example.com",
                },
                "admin@example.net",
                "Test",
                "<p>Test</p>",
                "Test",
                validate_sender=True,
            )

        self.assertEqual(
            get.call_args.args[0],
            "https://api.brevo.com/v3/senders",
        )
        self.assertEqual(get.call_args.kwargs["headers"]["api-key"], "test-key")
        sender_response.close.assert_called_once()
        post.assert_called_once()
        self.assertEqual(result.provider_message_id, "brevo-id")

    @patch("email_service.requests.post")
    def test_brevo_errors_capture_http_status_without_logging_api_key(self, post):
        response = Mock()
        response.status_code = 401
        post.return_value = response
        api_key = "private-brevo-key"
        response.json.return_value = {"message": f"Rejected {api_key}"}
        encryption_key = email_service.Fernet.generate_key().decode("ascii")

        with patch.dict(os.environ, {"EMAIL_ENCRYPTION_KEY": encryption_key}):
            encrypted_key = email_service.encrypt_email_credential(api_key)
            with self.assertRaises(email_service.EmailDeliveryError) as raised:
                email_service.send_email(
                    {
                        "provider": "brevo",
                        "_brevo_api_key_encrypted": encrypted_key,
                        "sender_email": "sender@example.com",
                    },
                    "guest@example.net",
                    "Test",
                    "<p>Test</p>",
                    "Test",
                )

        self.assertEqual(raised.exception.http_status_code, 401)
        self.assertNotIn(api_key, str(raised.exception))
        self.assertIn("HTTP 401", str(raised.exception))
        self.assertEqual(raised.exception.delivery_status, "rejected")
        response.close.assert_called_once()

    @patch("email_service.requests.post")
    def test_brevo_rate_limit_and_server_errors_are_retryable(self, post):
        encryption_key = email_service.Fernet.generate_key().decode("ascii")
        with patch.dict(os.environ, {"EMAIL_ENCRYPTION_KEY": encryption_key}):
            settings = {
                "provider": "brevo",
                "_brevo_api_key_encrypted": email_service.encrypt_email_credential(
                    "test-key"
                ),
                "sender_email": "sender@example.com",
            }
            for status_code in (429, 503):
                with self.subTest(status_code=status_code):
                    response = Mock()
                    response.status_code = status_code
                    response.json.return_value = {"message": "Try again later"}
                    post.return_value = response
                    with self.assertRaises(
                        email_service.EmailDeliveryError
                    ) as raised:
                        email_service.send_email(
                            settings,
                            "guest@example.net",
                            "Test",
                            "<p>Test</p>",
                            "Test",
                        )
                    self.assertEqual(
                        raised.exception.http_status_code,
                        status_code,
                    )
                    self.assertEqual(
                        raised.exception.delivery_status,
                        "retryable",
                    )

    @patch("email_service.requests.post")
    @patch("email_service.requests.get")
    def test_brevo_test_refuses_unverified_sender_without_sending(self, get, post):
        encryption_key = email_service.Fernet.generate_key().decode("ascii")
        sender_response = Mock()
        sender_response.status_code = 200
        sender_response.json.return_value = {
            "senders": [{"email": "other@example.com", "active": True}],
        }
        get.return_value = sender_response

        with patch.dict(os.environ, {"EMAIL_ENCRYPTION_KEY": encryption_key}):
            encrypted_key = email_service.encrypt_email_credential("test-key")
            with self.assertRaisesRegex(
                email_service.EmailDeliveryError,
                "not active in Brevo",
            ) as raised:
                email_service.send_email(
                    {
                        "provider": "brevo",
                        "_brevo_api_key_encrypted": encrypted_key,
                        "sender_email": "sender@example.com",
                    },
                    "admin@example.net",
                    "Test",
                    "<p>Test</p>",
                    "Test",
                    validate_sender=True,
                )
        post.assert_not_called()
        self.assertEqual(raised.exception.delivery_status, "sender_unverified")
        sender_response.close.assert_called_once()

    @patch.dict(
        os.environ,
        {
            "RESEND_API_KEY": "test-resend-key",
            "RESEND_FROM_EMAIL": "onboarding@resend.dev",
            "SMTP_PASSWORD": "",
            "EMAIL_TIMEOUT": "20",
        },
    )
    @patch("email_service.urlopen")
    def test_resend_api_delivery_includes_content_and_attachments(self, urlopen):
        response = MagicMock()
        response.status = 200
        response.read.return_value = b'{"id":"test-resend-id"}'
        response.__enter__.return_value = response
        urlopen.return_value = response
        attachment = b"report contents"

        result = email_service.send_email(
            {
                "provider": "resend",
                "sender_name": "Lisa Apartments",
                "reply_to_email": "replies@example.com",
            },
            "guest@example.net",
            "Test subject",
            "<p>Message</p>",
            "Message",
            (("report.txt", "text/plain", attachment),),
        )

        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.resend.com/emails")
        self.assertEqual(
            request.get_header("Authorization"),
            "Bearer test-resend-key",
        )
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 20)
        payload = json.loads(request.data)
        self.assertEqual(payload["from"], "Lisa Apartments <onboarding@resend.dev>")
        self.assertEqual(payload["to"], ["guest@example.net"])
        self.assertEqual(payload["subject"], "Test subject")
        self.assertEqual(payload["html"], "<p>Message</p>")
        self.assertEqual(payload["text"], "Message")
        self.assertEqual(payload["reply_to"], "replies@example.com")
        self.assertEqual(
            payload["attachments"],
            [
                {
                    "filename": "report.txt",
                    "content": base64.b64encode(attachment).decode("ascii"),
                    "content_type": "text/plain",
                }
            ],
        )
        self.assertEqual(result.provider, "resend")
        self.assertEqual(result.provider_message_id, "test-resend-id")

    @patch.dict(
        os.environ,
        {
            "RESEND_API_KEY": "test-resend-key",
            "RESEND_FROM_EMAIL": "onboarding@resend.dev",
        },
    )
    @patch("email_service.urlopen")
    def test_resend_invalid_response_is_a_delivery_error(self, urlopen):
        response = MagicMock()
        response.status = 200
        response.read.return_value = b"[]"
        response.__enter__.return_value = response
        urlopen.return_value = response

        with self.assertRaisesRegex(
            email_service.EmailDeliveryError,
            "Resend returned an invalid response",
        ):
            email_service.send_email(
                {"provider": "resend"},
                "guest@example.net",
                "Test subject",
                "<p>Message</p>",
                "Message",
            )

    @patch.dict(
        os.environ,
        {
            "RESEND_API_KEY": "test-resend-key",
            "RESEND_FROM_EMAIL": "onboarding@resend.dev",
        },
    )
    @patch("email_service.urlopen")
    def test_resend_authentication_and_sender_errors_are_distinguished(
        self, urlopen
    ):
        for status_code, expected_message in (
            (401, "API key \\(HTTP 401\\)"),
            (403, "API key permissions.*sender authorization"),
        ):
            with self.subTest(status_code=status_code):
                urlopen.side_effect = HTTPError(
                    "https://api.resend.com/emails",
                    status_code,
                    "Rejected",
                    {},
                    None,
                )
                with self.assertRaisesRegex(
                    email_service.EmailDeliveryError,
                    expected_message,
                ):
                    email_service.send_email(
                        {"provider": "resend"},
                        "guest@example.net",
                        "Test subject",
                        "<p>Message</p>",
                        "Message",
                    )

    @patch.dict(os.environ, {"EMAIL_TIMEOUT": "17"})
    @patch("email_service.urlopen")
    def test_gmail_api_sends_using_encrypted_oauth_credentials(self, urlopen):
        encryption_key = email_service.Fernet.generate_key().decode("ascii")
        token_response = MagicMock()
        token_response.read.return_value = b'{"access_token":"gmail-access-token"}'
        token_response.__enter__.return_value = token_response
        send_response = MagicMock()
        send_response.read.return_value = b'{"id":"gmail-message-id"}'
        send_response.__enter__.return_value = send_response
        urlopen.side_effect = [token_response, send_response]

        with patch.dict(
            os.environ,
            {"EMAIL_ENCRYPTION_KEY": encryption_key},
        ):
            settings = {
                "provider": "gmail",
                "sender_email": "owner@gmail.com",
                "sender_name": "Lisa Apartments",
                "_gmail_client_id_encrypted": email_service.encrypt_email_credential(
                    "client-id"
                ),
                "_gmail_client_secret_encrypted": (
                    email_service.encrypt_email_credential("client-secret")
                ),
                "_gmail_refresh_token_encrypted": (
                    email_service.encrypt_email_credential("refresh-token")
                ),
            }
            result = email_service.send_email(
                settings,
                "guest@example.net",
                "Test subject",
                "<p>Message</p>",
                "Message",
                (("report.txt", "text/plain", b"report contents"),),
            )

        token_request, gmail_request = (
            call.args[0] for call in urlopen.call_args_list
        )
        self.assertEqual(
            token_request.full_url,
            "https://oauth2.googleapis.com/token",
        )
        self.assertEqual(urlopen.call_args_list[0].kwargs["timeout"], 17)
        self.assertEqual(
            parse_qs(token_request.data.decode("ascii")),
            {
                "client_id": ["client-id"],
                "client_secret": ["client-secret"],
                "refresh_token": ["refresh-token"],
                "grant_type": ["refresh_token"],
            },
        )
        self.assertEqual(
            gmail_request.full_url,
            "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
        )
        self.assertEqual(
            gmail_request.get_header("Authorization"),
            "Bearer gmail-access-token",
        )
        gmail_payload = json.loads(gmail_request.data)
        raw_message = base64.urlsafe_b64decode(
            gmail_payload["raw"]
            + "=" * (-len(gmail_payload["raw"]) % 4)
        ).decode("utf-8")
        self.assertIn("From: Lisa Apartments <owner@gmail.com>", raw_message)
        self.assertIn("To: guest@example.net", raw_message)
        self.assertIn("Subject: Test subject", raw_message)
        self.assertIn("report.txt", raw_message)
        self.assertEqual(result.provider, "gmail")
        self.assertEqual(result.provider_message_id, "gmail-message-id")

    @patch("email_service.urlopen")
    def test_gmail_api_rejects_missing_oauth_credentials_without_request(
        self, urlopen
    ):
        with self.assertRaisesRegex(RuntimeError, "credentials are incomplete"):
            email_service.send_email(
                {
                    "provider": "gmail",
                    "sender_email": "owner@gmail.com",
                },
                "guest@example.net",
                "Test subject",
                "<p>Message</p>",
                "Message",
            )
        urlopen.assert_not_called()

    @patch("email_service.urlopen")
    def test_encrypted_dashboard_resend_key_overrides_environment_key(self, urlopen):
        encryption_key = email_service.Fernet.generate_key().decode("ascii")
        response = MagicMock()
        response.status = 200
        response.read.return_value = b'{"id":"dashboard-email-id"}'
        response.__enter__.return_value = response
        urlopen.return_value = response

        with patch.dict(
            os.environ,
            {
                "EMAIL_CREDENTIAL_ENCRYPTION_KEY": encryption_key,
                "RESEND_API_KEY": "environment-key",
                "RESEND_FROM_EMAIL": "environment@example.com",
                "SMTP_PASSWORD": "",
                "EMAIL_TIMEOUT": "20",
            },
        ):
            encrypted_key = email_service.encrypt_resend_api_key(
                "dashboard-resend-key"
            )
            self.assertNotEqual(encrypted_key, "dashboard-resend-key")
            self.assertEqual(
                email_service.decrypt_resend_api_key(encrypted_key),
                "dashboard-resend-key",
            )
            email_service.send_email(
                {
                    "provider": "resend",
                    "_resend_api_key_encrypted": encrypted_key,
                    "sender_email": "onboarding@resend.dev",
                    "sender_name": "Lisa Apartments",
                },
                "guest@example.net",
                "Test subject",
                "<p>Message</p>",
                "Message",
            )

        request = urlopen.call_args.args[0]
        self.assertEqual(
            request.get_header("Authorization"),
            "Bearer dashboard-resend-key",
        )
        self.assertEqual(
            json.loads(request.data)["from"],
            "Lisa Apartments <onboarding@resend.dev>",
        )

    @patch.dict(
        os.environ,
        {"RESEND_API_KEY": "", "SMTP_PASSWORD": "test-password"},
    )
    @patch("email_service.ssl.create_default_context")
    @patch("email_service.smtplib.SMTP")
    def test_starttls_delivery_uses_configured_authentication(
        self, smtp_factory, ssl_context
    ):
        smtp = Mock()
        smtp.__enter__ = Mock(return_value=smtp)
        smtp.__exit__ = Mock(return_value=False)
        smtp.send_message.return_value = {}
        smtp_factory.return_value = smtp

        result = email_service.send_email(
            {
                "provider": "smtp",
                "smtp_host": "smtp.example.com",
                "smtp_port": "587",
                "smtp_encryption": "starttls",
                "smtp_username": "sender@example.com",
                "sender_email": "sender@example.com",
                "sender_name": "Lisa Apartments",
                "reply_to_email": "replies@example.com",
            },
            "guest@example.net",
            "Test subject",
            "<p>Message</p>",
            "Message",
        )

        smtp_factory.assert_called_once_with(
            "smtp.example.com",
            587,
            timeout=20,
        )
        smtp.starttls.assert_called_once_with(context=ssl_context.return_value)
        smtp.login.assert_called_once_with("sender@example.com", "test-password")
        smtp.send_message.assert_called_once()
        self.assertEqual(
            smtp.send_message.call_args.args[0]["Reply-To"],
            "replies@example.com",
        )
        self.assertEqual(result.provider, "smtp")

    @patch.dict(os.environ, {"RESEND_API_KEY": "", "SMTP_PASSWORD": ""})
    @patch("email_service.ssl.create_default_context")
    @patch("email_service.smtplib.SMTP_SSL")
    def test_ssl_delivery_decrypts_dashboard_smtp_password(
        self, smtp_factory, ssl_context
    ):
        encryption_key = email_service.Fernet.generate_key().decode("ascii")
        smtp = Mock()
        smtp.__enter__ = Mock(return_value=smtp)
        smtp.__exit__ = Mock(return_value=False)
        smtp.send_message.return_value = {}
        smtp_factory.return_value = smtp

        with patch.dict(
            os.environ,
            {"EMAIL_ENCRYPTION_KEY": encryption_key},
        ):
            encrypted_password = email_service.encrypt_email_credential(
                "dashboard-smtp-password"
            )
            result = email_service.send_email(
                {
                    "provider": "smtp",
                    "smtp_host": "smtp.example.com",
                    "smtp_port": "465",
                    "smtp_encryption": "ssl",
                    "smtp_username": "sender@example.com",
                    "_smtp_password_encrypted": encrypted_password,
                    "sender_email": "sender@example.com",
                },
                "guest@example.net",
                "Test subject",
                "<p>Message</p>",
                "Message",
            )

        smtp_factory.assert_called_once_with(
            "smtp.example.com",
            465,
            context=ssl_context.return_value,
            timeout=20,
        )
        smtp.login.assert_called_once_with(
            "sender@example.com",
            "dashboard-smtp-password",
        )
        self.assertEqual(result.provider, "smtp")

    def test_selected_provider_does_not_fall_back_to_other_provider(self):
        with patch.dict(
            os.environ,
            {"RESEND_API_KEY": "configured-api-key", "SMTP_PASSWORD": ""},
        ), patch("email_service.urlopen") as urlopen:
            with self.assertRaisesRegex(RuntimeError, "SMTP host"):
                email_service.send_email(
                    {
                        "provider": "smtp",
                        "smtp_encryption": "starttls",
                    },
                    "guest@example.net",
                    "Test subject",
                    "<p>Message</p>",
                    "Message",
                )
        urlopen.assert_not_called()

    @patch.dict(os.environ, {"RESEND_API_KEY": "", "SMTP_PASSWORD": ""})
    def test_smtp_authentication_requires_environment_password(self):
        with self.assertRaisesRegex(RuntimeError, "SMTP password is missing"):
            email_service.send_email(
                {
                    "provider": "smtp",
                    "smtp_host": "smtp.example.com",
                    "smtp_port": "587",
                    "smtp_encryption": "starttls",
                    "smtp_username": "sender@example.com",
                    "sender_email": "sender@example.com",
                },
                "guest@example.net",
                "Test subject",
                "<p>Message</p>",
                "Message",
            )


class ReportingTests(unittest.TestCase):
    @patch("database.mysql.connector.connect")
    def test_database_connections_use_utc_session_time(self, connect):
        connection = Mock()
        cursor = Mock()
        connection.cursor.return_value = cursor
        connect.return_value = connection

        self.assertIs(database._connect({"host": "db.example"}), connection)

        cursor.execute.assert_called_once_with("SET time_zone = '+00:00'")
        cursor.close.assert_called_once()

    def test_custom_report_period_validates_order_and_maximum_range(self):
        self.assertEqual(
            report_period("custom", "2026-02-01", "2026-02-28"),
            (date(2026, 2, 1), date(2026, 2, 28)),
        )
        with self.assertRaises(ValueError):
            report_period("custom", "2026-02-02", "2026-02-01")
        with self.assertRaises(ValueError):
            report_period("custom", "2025-01-01", "2026-01-03")

    def test_stay_metrics_include_confirmed_bookings_created_before_period(self):
        bookings = [
            {
                "booking_reference": "LISA-FEB",
                "guest_name": "Guest",
                "guest_email": None,
                "guest_phone": "0700000000",
                "apartment_name": "Garden Suite",
                "check_in": date(2026, 2, 8),
                "check_out": date(2026, 2, 10),
                "guests": 2,
                "status": "Pending",
                "booking_value": Decimal("300.00"),
                "created_at": datetime(2026, 2, 2),
            }
        ]
        enquiries = [
            {"status": "New", "name": "Guest", "email": None, "phone": "0700000000"}
        ]
        stay_bookings = [
            {
                "status": "Confirmed",
                "check_in": date(2026, 2, 1),
                "check_out": date(2026, 2, 3),
            },
            {
                "status": "Completed",
                "check_in": date(2026, 1, 30),
                "check_out": date(2026, 2, 1),
            },
        ]

        report = build_report(
            bookings,
            enquiries,
            date(2026, 2, 1),
            date(2026, 2, 28),
            stay_bookings,
        )

        self.assertEqual(report["total_bookings"], 1)
        self.assertEqual(report["status_counts"]["Pending"], 1)
        self.assertEqual(report["check_ins"], 1)
        self.assertEqual(report["check_outs"], 2)
        self.assertEqual(report["occupied_room_nights"], 2)
        self.assertEqual(report["booking_value"], Decimal("300.00"))
        self.assertEqual(report["approved_booking_value"], Decimal("0"))
        self.assertIsNone(report["actual_payments_received"])
        self.assertIsNone(report["occupancy_rate"])

    def test_exports_are_valid_and_spreadsheet_formulas_are_neutralized(self):
        report = build_report(
            [
                {
                    "booking_reference": "LISA-001",
                    "guest_name": " =HYPERLINK(\"https://example.com\")",
                    "guest_email": None,
                    "guest_phone": "0700000000",
                    "apartment_name": "Garden Suite",
                    "check_in": date(2026, 2, 8),
                    "check_out": date(2026, 2, 10),
                    "guests": 2,
                    "status": "Pending",
                    "booking_value": Decimal("300.00"),
                    "created_at": datetime(2026, 2, 2),
                }
            ],
            [],
            date(2026, 2, 1),
            date(2026, 2, 28),
        )

        workbook_bytes = create_xlsx(report)
        pdf_bytes = create_pdf(report)

        from openpyxl import load_workbook
        from io import BytesIO

        workbook = load_workbook(BytesIO(workbook_bytes), data_only=True)
        self.assertEqual(
            workbook["Bookings"]["B2"].value,
            "' =HYPERLINK(\"https://example.com\")",
        )
        self.assertEqual(
            workbook.sheetnames,
            ["Summary", "Bookings", "Apartments", "Inquiries", "Trends"],
        )
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))


class BookingActionEmailTests(unittest.TestCase):
    class ActionCursor:
        def __init__(self, token_record, booking):
            self.token_record = token_record
            self.booking = booking
            self.result = None
            self.rowcount = 0
            self.executed = []

        def execute(self, query, params=None):
            self.executed.append((query, params))
            if (
                "SELECT id, booking_id FROM booking_action_tokens" in query
            ):
                self.result = {
                    "id": self.token_record["id"],
                    "booking_id": self.token_record["booking_id"],
                }
            if "SELECT id, booking_id, action, expires_at" in query:
                self.result = self.token_record
            elif "SELECT b.*," in query and "FROM bookings b" in query:
                self.result = self.booking
            elif "UPDATE bookings SET status=" in query:
                self.rowcount = 1

        def fetchone(self):
            return self.result

        def fetchall(self):
            return []

        def close(self):
            pass

    class ActionConnection:
        def __init__(self, token_record, booking):
            self.cursor_instance = BookingActionEmailTests.ActionCursor(
                token_record,
                booking,
            )
            self.committed = False
            self.rolled_back = False

        def cursor(self, **_kwargs):
            return self.cursor_instance

        def start_transaction(self):
            pass

        def commit(self):
            self.committed = True

        def rollback(self):
            self.rolled_back = True

        def close(self):
            pass

    def setUp(self):
        self.token = "A" * 43
        self.booking = {
            "id": 8,
            "booking_reference": "LISA-0008",
            "guest_name": "Guest",
            "guest_phone": "0700000000",
            "guest_email": "guest@example.net",
            "check_in": date(2026, 2, 1),
            "check_out": date(2026, 2, 3),
            "guests": 2,
            "status": "Pending",
            "booking_value": Decimal("300.00"),
            "notes": None,
            "created_at": datetime(2026, 1, 1),
            "apartment_name": "Garden Suite",
        }

    def action_connection(self, consumed_at=None, expires_at=None):
        record = {
            "id": 1,
            "booking_id": 8,
            "action": "approve",
            "expires_at": expires_at or (
                datetime.now(timezone.utc).replace(tzinfo=None)
                + timedelta(hours=1)
            ),
            "consumed_at": consumed_at,
        }
        return self.ActionConnection(record, self.booking.copy())

    def test_booking_acknowledgement_uses_admin_copy_delivery(self):
        with patch.object(website, "email_logo_url", return_value=""), patch.object(
            website,
            "deliver_email_with_admin_copies",
        ) as deliver:
            website.send_booking_received_email({}, self.booking)

        self.assertEqual(deliver.call_args.args[1], "guest@example.net")
        self.assertEqual(deliver.call_args.args[5], "booking_received")
        self.assertEqual(deliver.call_args.args[7], "booking:8:received")

    def test_booking_email_logo_reuses_active_database_connection(self):
        cursor = Mock()
        cursor.fetchone.return_value = ("https://res.cloudinary.com/logo.png",)
        connection = Mock()
        connection.cursor.return_value = cursor

        with patch.object(website, "db", side_effect=AssertionError("new connection")):
            logo_url = website.email_logo_url(connection)

        self.assertEqual(logo_url, "https://res.cloudinary.com/logo.png")
        connection.close.assert_not_called()
        cursor.close.assert_called_once()

    def test_action_tokens_are_not_persisted_in_email_log_content(self):
        booking = {
            "id": 8,
            "booking_reference": "LISA-0008",
            "guest_name": "Guest",
            "guest_phone": "0700000000",
            "guest_email": "guest@example.net",
            "apartment_name": "Garden Suite",
            "check_in": date(2026, 2, 1),
            "check_out": date(2026, 2, 3),
            "guests": 2,
            "booking_value": Decimal("300.00"),
            "status": "Pending",
            "notes": None,
            "created_at": datetime(2026, 1, 1),
        }
        tokens = {"approve": "approve-secret-token", "reject": "reject-secret-token"}
        with website.app.test_request_context("/"), patch.object(
            website,
            "email_logo_url",
            return_value="",
        ):
            with patch.dict(os.environ, {"PUBLIC_SITE_URL": "https://example.com"}):
                message = website.booking_admin_message(booking, tokens)

        self.assertIn("approve-secret-token", message["html"])
        self.assertIn("reject-secret-token", message["text"])
        self.assertNotIn("approve-secret-token", message["stored_html"])
        self.assertNotIn("reject-secret-token", message["stored_text"])

    def test_booking_notifications_pass_only_safe_bodies_to_delivery_logs(self):
        tokens = {"approve": "approve-secret-token", "reject": "reject-secret-token"}
        with website.app.test_request_context("/"), patch.dict(
            os.environ,
            {"PUBLIC_SITE_URL": "https://example.com"},
        ), patch.object(website, "email_logo_url", return_value=""), patch.object(
            website,
            "admin_notification_recipients",
            return_value=["admin@example.com"],
        ), patch.object(website, "deliver_logged_email") as deliver:
            website.send_booking_admin_notification({}, self.booking, tokens)

        self.assertIn("approve-secret-token", deliver.call_args.args[3])
        self.assertNotIn(
            "approve-secret-token",
            deliver.call_args.kwargs["stored_html_body"],
        )
        self.assertNotIn(
            "reject-secret-token",
            deliver.call_args.kwargs["stored_text_body"],
        )

    def test_booking_approval_is_post_only_single_use_and_csrf_protected(self):
        connection = self.action_connection()
        client = website.app.test_client()
        with client.session_transaction() as session:
            session["admin_id"] = 1
            session["admin_verified"] = True
            session["_csrf_token"] = "csrf-test"

        with patch.object(website, "db", return_value=connection), patch.object(
            website,
            "load_email_settings",
            return_value={},
        ), patch.object(website, "notify_booking_status_change"):
            response = client.post(
                f"/booking-action/{self.token}",
                data={"csrf_token": "csrf-test"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(connection.committed)
        self.assertTrue(
            any(
                "UPDATE booking_action_tokens SET consumed_at" in query
                for query, _params in connection.cursor_instance.executed
            )
        )

        rejected_connection = self.action_connection(
            consumed_at=datetime.now(timezone.utc).replace(tzinfo=None)
        )
        with patch.object(website, "db", return_value=rejected_connection):
            replay = client.post(
                f"/booking-action/{self.token}",
                data={"csrf_token": "csrf-test"},
            )
        self.assertEqual(replay.status_code, 410)
        self.assertFalse(rejected_connection.committed)

        csrf_failure = client.post(f"/booking-action/{self.token}")
        self.assertEqual(csrf_failure.status_code, 400)

    def test_booking_status_transitions_keep_legacy_confirmed_and_are_terminal(self):
        self.assertIn("Approved", website.allowed_booking_transitions("Pending"))
        self.assertNotIn("Pending", website.allowed_booking_transitions("Approved"))
        self.assertIn("Completed", website.allowed_booking_transitions("Confirmed"))
        self.assertEqual(website.allowed_booking_transitions("Rejected"), ())

    def test_booking_action_pages_do_not_allow_referrer_leakage(self):
        response = website.app.test_client().get("/booking-action/short")
        admin_response = website.app.test_client().get("/admin")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertIn("noindex", admin_response.headers["X-Robots-Tag"])
        self.assertEqual(admin_response.headers["Cache-Control"], "no-store")


class ScheduledReportTests(unittest.TestCase):
    def test_monthly_period_uses_previous_calendar_month(self):
        now = datetime(2026, 3, 1, 8, 0, tzinfo=ZoneInfo("Africa/Nairobi"))

        self.assertEqual(
            website.previous_month_period(now),
            (date(2026, 2, 1), date(2026, 2, 28)),
        )

    @patch.object(website, "record_system_log")
    @patch.object(website, "retry_pending_email_deliveries", return_value=2)
    @patch.object(
        website,
        "archive_expired_logs",
        return_value={"system_logs": 3, "audit_logs": 1},
    )
    @patch.object(website, "send_monthly_report", return_value=True)
    def test_scheduler_triggers_once_per_run_during_local_morning_window(
        self,
        send_monthly_report,
        archive_expired_logs,
        retry_deliveries,
        record_system_log,
    ):
        now = datetime(2026, 3, 1, 8, 5, tzinfo=ZoneInfo("Africa/Nairobi"))

        result = website.run_scheduled_tasks(now)

        self.assertEqual(
            result,
            {
                "retried": 2,
                "monthly_sent": True,
                "archived": {"system_logs": 3, "audit_logs": 1},
            },
        )
        send_monthly_report.assert_called_once_with(date(2026, 2, 1), date(2026, 2, 28))
        retry_deliveries.assert_called_once_with()
        archive_expired_logs.assert_called_once_with(now)

    @patch.object(website, "record_system_log")
    @patch.object(website, "retry_pending_email_deliveries", return_value=0)
    @patch.object(
        website,
        "archive_expired_logs",
        return_value={"system_logs": 0, "audit_logs": 0},
    )
    @patch.object(website, "send_monthly_report", return_value=True)
    def test_monthly_report_catches_up_after_service_wakes(
        self,
        send_monthly_report,
        _archive_expired_logs,
        _retry_deliveries,
        _record_system_log,
    ):
        now = datetime(2026, 3, 3, 9, 0, tzinfo=ZoneInfo("Africa/Nairobi"))

        website.run_scheduled_tasks(now)

        send_monthly_report.assert_called_once_with(
            date(2026, 2, 1),
            date(2026, 2, 28),
        )

    @patch.object(website, "release_background_task_lock")
    @patch.object(website, "acquire_background_task_lock", return_value="lock-token")
    @patch.object(website, "run_scheduled_tasks", return_value={"retried": 1})
    def test_scheduler_runs_and_releases_distributed_lock(
        self,
        run_tasks,
        acquire_lock,
        release_lock,
    ):
        result = website.run_scheduled_tasks_with_lock()

        self.assertEqual(result, {"retried": 1})
        acquire_lock.assert_called_once_with()
        run_tasks.assert_called_once_with(None)
        release_lock.assert_called_once_with("lock-token")

    @patch.object(website, "acquire_background_task_lock", return_value=None)
    @patch.object(website, "run_scheduled_tasks")
    def test_scheduler_skips_when_another_worker_holds_lock(
        self,
        run_tasks,
        acquire_lock,
    ):
        self.assertIsNone(website.run_scheduled_tasks_with_lock())
        acquire_lock.assert_called_once_with()
        run_tasks.assert_not_called()

    def test_background_task_lock_is_claimed_atomically(self):
        cursor = Mock()
        cursor.fetchone.return_value = ("worker-token",)
        connection = Mock()
        connection.cursor.return_value = cursor
        token = Mock()
        token.hex = "worker-token"

        with patch.object(
            website,
            "db",
            return_value=connection,
        ), patch.object(
            website.uuid,
            "uuid4",
            return_value=token,
        ):
            acquired = website.acquire_background_task_lock()

        self.assertEqual(acquired, "worker-token")
        self.assertIn(
            "ON DUPLICATE KEY UPDATE",
            cursor.execute.call_args_list[0].args[0],
        )
        self.assertEqual(
            cursor.execute.call_args_list[0].args[1][:2],
            ("scheduled_tasks", "worker-token"),
        )
        connection.commit.assert_called_once_with()
        connection.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
