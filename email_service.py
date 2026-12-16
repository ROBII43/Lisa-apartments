import base64
import json
import os
import re
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr
from cryptography.fernet import Fernet, InvalidToken
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import requests


EMAIL_PATTERN = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)


class EmailDeliveryError(Exception):
    def __init__(
        self,
        message,
        http_status_code=None,
        delivery_status=None,
    ):
        super().__init__(message)
        self.http_status_code = http_status_code
        self.delivery_status = delivery_status


@dataclass(frozen=True)
class EmailSendResult:
    provider: str
    provider_message_id: str | None = None
    http_status_code: int | None = None
    delivery_status: str | None = None


def _email_encryption_key():
    return (
        os.getenv("EMAIL_ENCRYPTION_KEY", "").strip()
        or os.getenv("EMAIL_CREDENTIAL_ENCRYPTION_KEY", "").strip()
    )


def encrypt_email_credential(credential):
    encryption_key = _email_encryption_key()
    if not encryption_key:
        raise RuntimeError(
            "EMAIL_ENCRYPTION_KEY must be configured before saving email "
            "credentials in admin settings."
        )
    try:
        cipher = Fernet(encryption_key.encode("ascii"))
    except (UnicodeEncodeError, ValueError) as exc:
        raise RuntimeError(
            "EMAIL_ENCRYPTION_KEY is not a valid Fernet key."
        ) from exc
    return cipher.encrypt(credential.encode("utf-8")).decode("ascii")


def decrypt_email_credential(encrypted_credential):
    encryption_key = _email_encryption_key()
    if not encryption_key:
        raise RuntimeError(
            "EMAIL_ENCRYPTION_KEY is required to use the saved email "
            "credentials."
        )
    try:
        cipher = Fernet(encryption_key.encode("ascii"))
        return cipher.decrypt(
            encrypted_credential.encode("ascii")
        ).decode("utf-8")
    except (InvalidToken, UnicodeDecodeError, UnicodeEncodeError, ValueError) as exc:
        raise RuntimeError(
            "Could not decrypt saved email credentials. Verify that "
            "EMAIL_ENCRYPTION_KEY has not changed."
        ) from exc


def encrypt_resend_api_key(api_key):
    return encrypt_email_credential(api_key)


def decrypt_resend_api_key(encrypted_api_key):
    return decrypt_email_credential(encrypted_api_key)


def valid_email(value):
    if not value:
        return False
    address = value.strip()
    if len(address) > 254 or len(address.rsplit("@", 1)[0]) > 64:
        return False
    return bool(EMAIL_PATTERN.fullmatch(address))


def parse_recipients(primary, additional):
    raw_addresses = [primary or ""]
    raw_addresses.extend(re.split(r"[,;\n\r]+", additional or ""))
    recipients = []
    for raw_address in raw_addresses:
        address = raw_address.strip()
        if not address:
            continue
        if not valid_email(address):
            raise ValueError(f"Invalid email address: {address}")
        normalized = address.lower()
        if normalized not in {item.lower() for item in recipients}:
            recipients.append(address)
    return recipients


def _brevo_error(response, api_key, sender_check=False):
    status_code = response.status_code
    try:
        body = response.json()
    except (ValueError, TypeError):
        body = {}
    detail = body.get("message", "") if isinstance(body, dict) else ""
    if not isinstance(detail, str):
        detail = ""
    detail = detail.replace(api_key, "[redacted]") if api_key else detail
    detail = re.sub(r"[\r\n\t]+", " ", detail).strip()[:500]

    if status_code == 401:
        message = "Brevo rejected the API key (HTTP 401). Verify that it is active."
    elif status_code == 403:
        message = (
            "Brevo denied access (HTTP 403). Check account restrictions and "
            "transactional email permissions."
        )
    elif status_code == 402:
        message = (
            "Brevo account restrictions or insufficient credits prevent "
            "transactional email sending (HTTP 402)."
        )
    elif status_code == 429:
        message = "Brevo rate-limited the request (HTTP 429); retry later."
    elif status_code >= 500:
        message = f"Brevo service error (HTTP {status_code}); retry later."
    elif sender_check and status_code == 200:
        message = "Brevo did not return a valid sender list."
    else:
        message = (
            f"Brevo rejected the email (HTTP {status_code}). Check the API "
            "key, sender verification, and request details."
        )
    if detail:
        message = f"{message} Brevo: {detail}"
    return EmailDeliveryError(
        message,
        http_status_code=status_code,
        delivery_status=(
            "retryable"
            if status_code == 429 or status_code >= 500
            else "rejected"
        ),
    )


def validate_brevo_sender(api_key, sender_email):
    if not valid_email(sender_email):
        raise RuntimeError("Enter a valid Brevo sender email address.")
    try:
        response = requests.get(
            "https://api.brevo.com/v3/senders",
            headers={
                "api-key": api_key,
                "Accept": "application/json",
            },
            timeout=(5, 15),
        )
    except requests.Timeout as exc:
        raise EmailDeliveryError(
            "Brevo sender validation timed out. Retry the test email."
        ) from exc
    except requests.RequestException as exc:
        raise EmailDeliveryError(
            "Could not connect to Brevo to validate the sender over HTTPS."
        ) from exc

    try:
        if response.status_code != 200:
            raise _brevo_error(response, api_key, sender_check=True)
        try:
            payload = response.json()
        except (ValueError, TypeError) as exc:
            raise EmailDeliveryError(
                "Brevo returned an invalid sender-list response.",
                http_status_code=response.status_code,
            ) from exc
        senders = payload.get("senders") if isinstance(payload, dict) else None
        if not isinstance(senders, list):
            raise EmailDeliveryError(
                "Brevo returned an invalid sender-list response.",
                http_status_code=response.status_code,
            )
        matching_sender = next(
            (
                sender
                for sender in senders
                if isinstance(sender, dict)
                and str(sender.get("email", "")).strip().lower()
                == sender_email.strip().lower()
            ),
            None,
        )
        if not matching_sender or matching_sender.get("active") is not True:
            raise EmailDeliveryError(
                "The configured sender is not active in Brevo. Verify and "
                "activate it in Brevo, then retry the test.",
                http_status_code=response.status_code,
                delivery_status="sender_unverified",
            )
    finally:
        response.close()


def send_brevo_email(
    api_key,
    sender_email,
    sender_name,
    recipient,
    subject,
    html_body,
    text_body,
    reply_to_email,
    attachments,
    timeout,
    idempotency_key=None,
    validate_sender=False,
):
    if not api_key:
        raise RuntimeError(
            "Brevo API key is missing. Enter it in Admin → Email Settings."
        )
    if not valid_email(sender_email) or not valid_email(recipient):
        raise RuntimeError("Brevo sender or recipient email address is invalid.")
    if reply_to_email and not valid_email(reply_to_email):
        raise RuntimeError("Brevo reply-to email address is invalid.")
    if validate_sender:
        validate_brevo_sender(api_key, sender_email)

    payload = {
        "sender": {"name": sender_name, "email": sender_email},
        "to": [{"email": recipient}],
        "subject": subject,
        "htmlContent": html_body,
        "textContent": text_body,
    }
    if reply_to_email:
        payload["replyTo"] = {"email": reply_to_email}
    if attachments:
        payload["attachment"] = [
            {
                "name": filename,
                "content": base64.b64encode(content).decode("ascii"),
            }
            for filename, _content_type, content in attachments
        ]
    if idempotency_key:
        payload["headers"] = {
            "X-Mailin-custom": idempotency_key[:255],
        }

    try:
        response = requests.post(
            "https://api.brevo.com/v3/smtp/email",
            json=payload,
            headers={
                "api-key": api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            timeout=(5, timeout),
        )
    except requests.Timeout as exc:
        raise EmailDeliveryError(
            "Brevo HTTPS request timed out. The request outcome may be "
            "unknown; check Brevo activity before manually retrying.",
            delivery_status="unknown",
        ) from exc
    except requests.RequestException as exc:
        raise EmailDeliveryError(
            "Could not connect to Brevo over HTTPS. Check outbound HTTPS "
            "connectivity; the request outcome may be unknown.",
            delivery_status="unknown",
        ) from exc

    try:
        if response.status_code not in (200, 201, 202):
            raise _brevo_error(response, api_key)
        try:
            response_data = response.json()
        except (ValueError, TypeError) as exc:
            raise EmailDeliveryError(
                "Brevo accepted the request but returned an invalid response.",
                http_status_code=response.status_code,
                delivery_status="accepted",
            ) from exc
        if not isinstance(response_data, dict):
            raise EmailDeliveryError(
                "Brevo accepted the request but returned an invalid response.",
                http_status_code=response.status_code,
                delivery_status="accepted",
            )
        message_id = response_data.get("messageId")
        if not message_id and response_data.get("messageIds"):
            message_id = response_data["messageIds"][0]
        if isinstance(message_id, str):
            message_id = message_id.strip().strip("<>")
        return EmailSendResult(
            "brevo",
            str(message_id) if message_id else None,
            http_status_code=response.status_code,
            delivery_status="accepted",
        )
    finally:
        response.close()


def send_resend_email(
    api_key,
    sender_email,
    sender_name,
    recipient,
    subject,
    html_body,
    text_body,
    attachments,
    timeout,
    reply_to_email=None,
):
    if not valid_email(sender_email) or not valid_email(recipient):
        raise RuntimeError("Resend sender or recipient email address is invalid.")
    if reply_to_email and not valid_email(reply_to_email):
        raise RuntimeError("Resend reply-to email address is invalid.")

    payload = {
        "from": formataddr((sender_name, sender_email)),
        "to": [recipient],
        "subject": subject,
        "html": html_body,
        "text": text_body,
    }
    if reply_to_email:
        payload["reply_to"] = reply_to_email
    if attachments:
        payload["attachments"] = [
            {
                "filename": filename,
                "content": base64.b64encode(content).decode("ascii"),
                "content_type": content_type,
            }
            for filename, content_type, content in attachments
        ]

    request = Request(
        "https://api.resend.com/emails",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            if not 200 <= response.status < 300:
                raise EmailDeliveryError(
                    f"Resend API returned HTTP {response.status}."
                )
            response_data = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code == 401:
            message = (
                "Resend rejected the API key (HTTP 401). Verify it is active "
                "and belongs to the correct Resend account."
            )
        elif exc.code == 403:
            message = (
                "Resend denied the request (HTTP 403). Check API key "
                "permissions and verified sender authorization."
            )
        elif exc.code >= 500:
            message = f"Resend service error (HTTP {exc.code}); retry later."
        else:
            message = (
                f"Resend rejected the email (HTTP {exc.code}). "
                "Check the sender and recipient settings."
            )
        exc.close()
        raise EmailDeliveryError(
            message
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise EmailDeliveryError(
            "Could not connect to Resend over HTTPS. Check Render's outbound "
            "HTTPS connectivity and retry."
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise EmailDeliveryError(
            "Resend returned an invalid response."
        ) from exc
    if not isinstance(response_data, dict):
        raise EmailDeliveryError("Resend returned an invalid response.")
    return EmailSendResult(
        "resend",
        str(response_data["id"]) if response_data.get("id") else None,
    )


def send_gmail_api_email(
    client_id,
    client_secret,
    refresh_token,
    sender_email,
    sender_name,
    recipient,
    subject,
    html_body,
    text_body,
    attachments,
    timeout,
    reply_to_email=None,
):
    if not valid_email(sender_email) or not valid_email(recipient):
        raise RuntimeError("Gmail sender or recipient email address is invalid.")
    if reply_to_email and not valid_email(reply_to_email):
        raise RuntimeError("Gmail reply-to email address is invalid.")
    if not client_id or not client_secret or not refresh_token:
        raise RuntimeError(
            "Gmail API credentials are incomplete. Configure the OAuth client "
            "ID, client secret, and refresh token in Admin → Email Settings."
        )

    message = EmailMessage()
    message["From"] = formataddr((sender_name, sender_email))
    message["To"] = recipient
    if reply_to_email:
        message["Reply-To"] = reply_to_email
    message["Subject"] = subject
    message.set_content(text_body)
    message.add_alternative(html_body, subtype="html")
    for filename, content_type, content in attachments:
        maintype, subtype = content_type.split("/", 1)
        message.add_attachment(
            content,
            maintype=maintype,
            subtype=subtype,
            filename=filename,
        )

    phase = "authorization"
    try:
        token_request = Request(
            "https://oauth2.googleapis.com/token",
            data=urlencode(
                {
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                }
            ).encode("ascii"),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with urlopen(token_request, timeout=timeout) as response:
            token_response = json.loads(response.read().decode("utf-8"))
        access_token = (
            token_response.get("access_token")
            if isinstance(token_response, dict)
            else None
        )
        if not access_token:
            raise EmailDeliveryError(
                "Google did not return an access token. Check the Gmail API "
                "OAuth credentials and refresh token."
            )

        phase = "delivery"
        gmail_request = Request(
            "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
            data=json.dumps(
                {
                    "raw": base64.urlsafe_b64encode(message.as_bytes())
                    .decode("ascii")
                    .rstrip("=")
                }
            ).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urlopen(gmail_request, timeout=timeout) as response:
            send_response = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if phase == "authorization":
            message_text = (
                "Google rejected the Gmail API OAuth credentials. Check the "
                "client ID, client secret, refresh token, and OAuth consent."
            )
        elif exc.code == 403:
            message_text = (
                "Gmail API denied sending. Enable the Gmail API and authorize "
                "the gmail.send scope for this Google account."
            )
        elif exc.code == 401:
            message_text = (
                "Gmail API rejected its access token. Reauthorize the Gmail "
                "account and update its refresh token."
            )
        else:
            message_text = (
                f"Gmail API delivery failed (HTTP {exc.code}); verify Gmail "
                "API configuration and retry."
            )
        exc.close()
        raise EmailDeliveryError(message_text) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise EmailDeliveryError(
            "Could not connect to Google over HTTPS. Check outbound HTTPS "
            "connectivity and retry."
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise EmailDeliveryError(
            "Google returned an invalid Gmail API response."
        ) from exc

    if not isinstance(send_response, dict):
        raise EmailDeliveryError("Google returned an invalid Gmail API response.")
    return EmailSendResult(
        "gmail",
        str(send_response["id"]) if send_response.get("id") else None,
    )


def send_email(
    settings,
    recipient,
    subject,
    html_body,
    text_body,
    attachments=(),
    idempotency_key=None,
    validate_sender=False,
):
    sender_name = str(settings.get("sender_name") or "Lisa Apartments").strip()
    provider = str(settings.get("provider") or "smtp").strip().lower()
    if provider not in {"smtp", "resend", "gmail", "brevo"}:
        raise RuntimeError(
            "Select SMTP, Resend API, Gmail API, or Brevo in Email Settings."
        )

    encrypted_brevo_api_key = str(
        settings.get("_brevo_api_key_encrypted") or ""
    ).strip()
    encrypted_api_key = str(
        settings.get("_resend_api_key_encrypted") or ""
    ).strip()
    encrypted_smtp_password = str(
        settings.get("_smtp_password_encrypted") or ""
    ).strip()
    encrypted_gmail_credentials = {
        name: str(settings.get(f"_gmail_{name}_encrypted") or "").strip()
        for name in ("client_id", "client_secret", "refresh_token")
    }
    sender_fallback = (
        os.getenv("BREVO_SENDER_EMAIL", "")
        if provider == "brevo"
        else os.getenv("RESEND_FROM_EMAIL", "")
        if provider == "resend"
        else os.getenv("SMTP_SENDER_EMAIL", "")
        if provider == "smtp"
        else os.getenv("GMAIL_SENDER_EMAIL", "")
    )
    sender_email = str(
        settings.get("sender_email") or sender_fallback
    ).strip()
    reply_to_email = str(settings.get("reply_to_email") or "").strip()
    timeout_fallback = (
        os.getenv("SMTP_TIMEOUT", "20")
        if provider == "smtp"
        else os.getenv("EMAIL_TIMEOUT", os.getenv("SMTP_TIMEOUT", "20"))
    )
    try:
        timeout = int(timeout_fallback)
    except ValueError as exc:
        raise RuntimeError("Email timeout must be a positive integer.") from exc
    if timeout < 1:
        raise RuntimeError("Email timeout must be a positive integer.")

    if provider == "brevo":
        api_key = (
            decrypt_email_credential(encrypted_brevo_api_key)
            if encrypted_brevo_api_key
            else ""
        )
        return send_brevo_email(
            api_key,
            sender_email,
            sender_name,
            recipient,
            subject,
            html_body,
            text_body,
            reply_to_email,
            attachments,
            timeout,
            idempotency_key=idempotency_key,
            validate_sender=validate_sender,
        )

    if provider == "resend":
        resend_api_key = (
            decrypt_resend_api_key(encrypted_api_key)
            if encrypted_api_key
            else os.getenv("RESEND_API_KEY", "").strip()
        )
        if not resend_api_key:
            raise RuntimeError(
                "Resend API key is missing. Enter it in Admin → Email Settings."
            )
        return send_resend_email(
            resend_api_key,
            sender_email,
            sender_name,
            recipient,
            subject,
            html_body,
            text_body,
            attachments,
            timeout,
            reply_to_email=reply_to_email or None,
        )

    if provider == "gmail":
        gmail_credentials = {
            name: (
                decrypt_email_credential(encrypted)
                if encrypted
                else ""
            )
            for name, encrypted in encrypted_gmail_credentials.items()
        }
        return send_gmail_api_email(
            gmail_credentials["client_id"],
            gmail_credentials["client_secret"],
            gmail_credentials["refresh_token"],
            sender_email,
            sender_name,
            recipient,
            subject,
            html_body,
            text_body,
            attachments,
            timeout,
            reply_to_email=reply_to_email or None,
        )

    host = str(settings.get("smtp_host") or "").strip()
    try:
        port = int(settings.get("smtp_port") or 587)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("SMTP port must be a number from 1 to 65535.") from exc
    username = str(settings.get("smtp_username") or "").strip()
    smtp_password = (
        decrypt_email_credential(encrypted_smtp_password)
        if encrypted_smtp_password
        else os.getenv("SMTP_PASSWORD", "")
    )
    encryption = str(settings.get("smtp_encryption") or "starttls").strip().lower()
    if encryption not in {"starttls", "ssl"}:
        raise RuntimeError("SMTP encryption must be STARTTLS or SSL.")

    if not host or not sender_email:
        raise RuntimeError("SMTP host and sender email must be configured.")
    if not valid_email(sender_email) or not valid_email(recipient):
        raise RuntimeError("SMTP sender or recipient email address is invalid.")
    if reply_to_email and not valid_email(reply_to_email):
        raise RuntimeError("SMTP reply-to email address is invalid.")
    if username and not smtp_password:
        raise RuntimeError(
            "SMTP password is missing. Enter it in Admin → Email Settings."
        )
    if smtp_password and not username:
        raise RuntimeError("SMTP username is required when SMTP password is set.")
    if port < 1 or port > 65535:
        raise RuntimeError("SMTP port must be between 1 and 65535.")

    message = EmailMessage()
    message["From"] = formataddr((sender_name, sender_email))
    message["To"] = recipient
    if reply_to_email:
        message["Reply-To"] = reply_to_email
    message["Subject"] = subject
    message.set_content(text_body)
    message.add_alternative(html_body, subtype="html")

    for filename, content_type, content in attachments:
        maintype, subtype = content_type.split("/", 1)
        message.add_attachment(
            content,
            maintype=maintype,
            subtype=subtype,
            filename=filename,
        )

    context = ssl.create_default_context()
    try:
        if encryption == "ssl":
            smtp_client = smtplib.SMTP_SSL(
                host,
                port,
                context=context,
                timeout=timeout,
            )
        else:
            smtp_client = smtplib.SMTP(host, port, timeout=timeout)
        with smtp_client as smtp:
            if encryption == "starttls":
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
            if username:
                smtp.login(username, smtp_password)
            refused = smtp.send_message(message)
            if recipient in refused:
                raise smtplib.SMTPRecipientsRefused(refused)
    except smtplib.SMTPAuthenticationError as exc:
        raise EmailDeliveryError(
            "SMTP authentication failed. Verify the configured username and "
            "password or app password."
        ) from exc
    except (TimeoutError, OSError) as exc:
        raise EmailDeliveryError(
            "SMTP connection failed. The hosting provider may block outbound "
            "SMTP; select an HTTPS provider such as Brevo for Render Free."
        ) from exc
    except smtplib.SMTPException as exc:
        raise EmailDeliveryError(
            "SMTP delivery failed. Check the SMTP host, port, encryption, "
            "and provider account settings."
        ) from exc
    return EmailSendResult("smtp")
