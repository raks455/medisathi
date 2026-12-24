"""Sending email through Brevo's HTTP API (https://developers.brevo.com)."""
import html
import logging

import httpx

from app.application.interfaces.email_service import EmailSendError, EmailService

logger = logging.getLogger(__name__)

_API_URL = "https://api.brevo.com/v3/smtp/email"


class BrevoEmailService(EmailService):
    def __init__(self, api_key: str | None, sender_address: str | None,
                 sender_name: str, timeout: float = 15.0):
        self._api_key = api_key
        self._sender = {"email": sender_address, "name": sender_name}
        self._timeout = timeout

    @property
    def configured(self) -> bool:
        return bool(self._api_key and self._sender["email"])

    async def send(self, to: str, subject: str, text: str) -> None:
        body = {
            "sender": self._sender,
            "to": [{"email": to}],
            "subject": subject,
            "textContent": text,
            # Same text, kept readable in mail apps that prefer HTML.
            "htmlContent": "<div style=\"font-family:sans-serif;font-size:15px\">"
                           + html.escape(text).replace("\n", "<br>") + "</div>",
        }
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(
                    _API_URL, json=body,
                    headers={"api-key": self._api_key, "accept": "application/json"},
                )
        except httpx.HTTPError as e:
            logger.warning("Brevo could not be reached: %s", e)
            raise EmailSendError("Email service unreachable") from e
        if response.status_code >= 300:
            # Brevo's reason (bad key, unverified sender...) without the address.
            logger.warning("Brevo refused the email: %s %s",
                           response.status_code, response.text[:300])
            raise EmailSendError(f"Email service answered {response.status_code}")
