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
from urllib.request import Request, urlopen


EMAIL_PATTERN = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)


class EmailDeliveryError(Exception):
    pass


@dataclass(frozen=True)
class EmailSendResult:
    provider: str
    provider_message_id: str | None = None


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
):
    if not valid_email(sender_email) or not valid_email(recipient):
        raise RuntimeError("Resend sender or recipient email address is invalid.")

    payload = {
        "from": formataddr((sender_name, sender_email)),
        "to": [recipient],
        "subject": subject,
        "html": html_body,
        "text": text_body,
    }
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


def send_email(settings, recipient, subject, html_body, text_body, attachments=()):
    sender_name = str(settings.get("sender_name") or "Lisa Apartments").strip()
    provider = str(settings.get("provider") or "smtp").strip().lower()
    if provider not in {"smtp", "resend"}:
        raise RuntimeError("Select SMTP or Resend API in Email Settings.")

    encrypted_api_key = str(
        settings.get("_resend_api_key_encrypted") or ""
    ).strip()
    encrypted_smtp_password = str(
        settings.get("_smtp_password_encrypted") or ""
    ).strip()
    sender_fallback = (
        os.getenv("RESEND_FROM_EMAIL", "")
        if provider == "resend"
        else os.getenv("SMTP_SENDER_EMAIL", "")
    )
    sender_email = str(
        settings.get("sender_email") or sender_fallback
    ).strip()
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
            "SMTP; select Resend API for Render Free."
        ) from exc
    except smtplib.SMTPException as exc:
        raise EmailDeliveryError(
            "SMTP delivery failed. Check the SMTP host, port, encryption, "
            "and provider account settings."
        ) from exc
    return EmailSendResult("smtp")
