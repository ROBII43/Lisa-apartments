import base64
import json
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


EMAIL_PATTERN = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)


class EmailDeliveryError(Exception):
    pass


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
    except HTTPError as exc:
        raise EmailDeliveryError(
            f"Resend API rejected the email with HTTP {exc.code}."
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise EmailDeliveryError(
            f"Could not connect to the Resend API: {reason}"
        ) from exc


def send_email(settings, recipient, subject, html_body, text_body, attachments=()):
    sender_name = str(settings.get("sender_name") or "Lisa Apartments").strip()
    resend_api_key = os.getenv("RESEND_API_KEY", "").strip()
    if resend_api_key:
        sender_email = (
            os.getenv("RESEND_FROM_EMAIL", "").strip()
            or str(settings.get("sender_email") or "").strip()
        )
        try:
            timeout = int(os.getenv("EMAIL_TIMEOUT", os.getenv("SMTP_TIMEOUT", "20")))
        except ValueError as exc:
            raise RuntimeError("Email timeout must be a positive integer.") from exc
        if timeout < 1:
            raise RuntimeError("Email timeout must be a positive integer.")
        send_resend_email(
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
        return

    host = str(settings.get("smtp_host") or "").strip()
    port = int(settings.get("smtp_port") or 587)
    username = str(settings.get("smtp_username") or "").strip()
    sender_email = str(settings.get("sender_email") or "").strip()
    password = os.getenv("SMTP_PASSWORD", "")
    timeout = int(os.getenv("SMTP_TIMEOUT", "20"))

    if not host or not sender_email:
        raise RuntimeError("SMTP host and sender email must be configured.")
    if not valid_email(sender_email) or not valid_email(recipient):
        raise RuntimeError("SMTP sender or recipient email address is invalid.")
    if username and not password:
        raise RuntimeError("SMTP_PASSWORD is not configured in the environment.")
    if password and not username:
        raise RuntimeError("SMTP username is required when SMTP_PASSWORD is set.")
    if port < 1 or port > 65535 or timeout < 1:
        raise RuntimeError("SMTP port or timeout is invalid.")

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
        if port == 465:
            smtp_client = smtplib.SMTP_SSL(
                host,
                port,
                context=context,
                timeout=timeout,
            )
        else:
            smtp_client = smtplib.SMTP(host, port, timeout=timeout)
        with smtp_client as smtp:
            if port != 465:
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
            if username:
                smtp.login(username, password)
            smtp.send_message(message)
    except (smtplib.SMTPException, OSError) as exc:
        raise EmailDeliveryError(str(exc)) from exc
