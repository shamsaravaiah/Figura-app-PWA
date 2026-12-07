from __future__ import annotations

import hashlib
import logging
import secrets

from app.core.config import get_settings

logger = logging.getLogger(__name__)


def generate_otp_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_otp(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


async def send_email_otp(email: str, code: str) -> None:
    settings = get_settings()
    if settings.otp_stub or not settings.acs_connection_string:
        logger.info("OTP stub email to %s code=%s", email, code)
        return
    from azure.communication.email import EmailClient

    client = EmailClient.from_connection_string(settings.acs_connection_string)
    message = {
        "senderAddress": settings.acs_email_sender,
        "recipients": {"to": [{"address": email}]},
        "content": {
            "subject": "Your Figura code",
            "plainText": f"Your Figura verification code is {code}. It expires in 10 minutes.",
        },
    }
    client.begin_send(message)


async def send_sms_otp(phone: str, code: str) -> None:
    settings = get_settings()
    if settings.otp_stub or not settings.acs_connection_string:
        logger.info("OTP stub SMS to %s code=%s", phone, code)
        return
    from azure.communication.sms import SmsClient

    client = SmsClient.from_connection_string(settings.acs_connection_string)
    client.send(
        from_=settings.acs_sms_from,
        to=[phone],
        message=f"Figura code: {code}",
    )
