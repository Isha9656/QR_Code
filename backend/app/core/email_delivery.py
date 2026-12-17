"""Gmail SMTP email delivery for VAJRA QR Management System."""

import os
import smtplib
import ssl
from email.message import EmailMessage
from app.config import get_settings


def _setting(*names: str, default: str = "") -> str:
    for name in names:
        val = (os.getenv(name) or "").strip()
        if val:
            return val
    return default


def send_email(*, recipient: str, subject: str, body: str) -> None:
    """
    Send transactional email via Gmail SMTP with mandatory STARTTLS.
    Never propagates raw transport exceptions that might contain credentials or OTPs.
    """
    settings = get_settings()
    user = _setting("QR_SMTP_USERNAME", "SMTP_USERNAME", "SMTP_USER", "GMAIL_USER") or (settings.QR_SMTP_USERNAME or "").strip()
    password = _setting("QR_SMTP_PASSWORD", "SMTP_PASSWORD", "SMTP_PASS", "GMAIL_APP_PASSWORD") or (settings.QR_SMTP_PASSWORD or "").strip()
    host = _setting("QR_SMTP_HOST", "SMTP_HOST") or settings.QR_SMTP_HOST or "smtp.gmail.com"
    port_raw = _setting("QR_SMTP_PORT", "SMTP_PORT")
    port = int(port_raw) if port_raw else int(settings.QR_SMTP_PORT or 587)
    sender = (
        _setting("QR_SMTP_FROM_EMAIL", "SMTP_FROM_EMAIL", "EMAIL_FROM", "SMTP_FROM")
        or (settings.QR_SMTP_FROM_EMAIL or "").strip()
        or user
    )

    if not user or not password:
        raise RuntimeError("Email delivery unavailable")

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content(body)

    context = ssl.create_default_context()
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=10, context=context) as smtp:
                smtp.login(user, password)
                refused = smtp.send_message(msg, from_addr=sender, to_addrs=[recipient])
                if refused:
                    raise RuntimeError("SMTP recipient refused")
        else:
            with smtplib.SMTP(host, port, timeout=10) as smtp:
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
                smtp.login(user, password)
                refused = smtp.send_message(msg, from_addr=sender, to_addrs=[recipient])
                if refused:
                    raise RuntimeError("SMTP recipient refused")
        return
    except Exception:
        # Never leak SMTP credentials, addresses, or OTP body in exceptions.
        raise RuntimeError("Email delivery unavailable") from None
