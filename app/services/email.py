from __future__ import annotations

"""
services/email.py — Brevo transactional email service

Handles:
  - Owner invite   (admin creates tenant → owner gets invite)
  - Viewer invite  (owner invites team member)
  - Password reset (future)

Required .env vars:
    BREVO_API_KEY       — xkeysib-...
    BREVO_SENDER_EMAIL  — verified sender in Brevo
    BREVO_SENDER_NAME   — display name
    FRONTEND_URL        — https://app.yourdomain.com
"""

import logging
from dataclasses import dataclass

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)

BREVO_SEND_URL = "https://api.brevo.com/v3/smtp/email"


@dataclass
class EmailRecipient:
    email: str
    name: str = ""


class EmailServiceError(Exception):
    """Raised when Brevo API returns a non-2xx response."""
    pass


class BrevoEmailService:
    """
    Async wrapper around Brevo transactional email REST API.
    Uses httpx — no heavy SDK needed.
    """

    def __init__(self) -> None:
        self._settings = get_settings()

    async def _send(
        self,
        to: EmailRecipient,
        subject: str,
        html_content: str,
        text_content: str,
    ) -> None:
        """Core send method. Logs and skips gracefully if API key not configured."""
        settings = self._settings

        if not settings.brevo_api_key:
            logger.warning("BREVO_API_KEY not set — skipping email to %s", to.email)
            return

        payload = {
            "sender": {
                "email": settings.brevo_sender_email,
                "name": settings.brevo_sender_name,
            },
            "to": [{"email": to.email, "name": to.name or to.email}],
            "subject": subject,
            "htmlContent": html_content,
            "textContent": text_content,
        }

        headers = {
            "api-key": settings.brevo_api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(BREVO_SEND_URL, json=payload, headers=headers)

        if response.status_code not in (200, 201):
            logger.error(
                "Brevo send failed [status=%s] to=%s body=%s",
                response.status_code,
                to.email,
                response.text[:300],
            )
            raise EmailServiceError(
                f"Brevo API error {response.status_code}: {response.text[:200]}"
            )

        logger.info("Email sent via Brevo to=%s subject=%r", to.email, subject)

    def _build_invite_link(self, invite_token: str) -> str:
        """
        Builds: https://app.yourdomain.com/accept-invite?token=eyJ...
        Frontend reads ?token= and calls POST /auth/accept-invite.
        """
        base = self._settings.frontend_url.rstrip("/")
        return f"{base}/accept-invite?token={invite_token}"

    async def send_owner_invite(
        self,
        to_email: str,
        invite_token: str,
        tenant_name: str,
    ) -> None:
        """
        Sent when admin provisions a new tenant.
        Owner clicks link → sets password → account activated.
        """
        invite_link = self._build_invite_link(invite_token)
        app_name = self._settings.app_name
        subject = f"You've been invited to manage {tenant_name} on {app_name}"

        html = f"""<!DOCTYPE html>
<html>
<body style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto;padding:20px;">
  <h2 style="color:#1a1a1a;">Welcome to {app_name}</h2>
  <p>You have been set up as the <strong>owner</strong> of <strong>{tenant_name}</strong>.</p>
  <p>Click below to set your password and activate your account.
     This link expires in <strong>48 hours</strong>.</p>
  <p style="margin:30px 0;">
    <a href="{invite_link}"
       style="background:#4f46e5;color:#fff;padding:12px 24px;
              text-decoration:none;border-radius:6px;font-weight:bold;">
      Activate My Account
    </a>
  </p>
  <p style="color:#666;font-size:13px;">
    Or paste this link in your browser:<br>
    <a href="{invite_link}" style="color:#4f46e5;">{invite_link}</a>
  </p>
  <hr style="border:none;border-top:1px solid #eee;margin:30px 0;">
  <p style="color:#999;font-size:12px;">If you were not expecting this, you can safely ignore it.</p>
</body>
</html>"""

        text = (
            f"Welcome to {app_name}\n\n"
            f"You have been set up as the owner of {tenant_name}.\n\n"
            f"Activate your account (expires in 48 hours):\n{invite_link}\n\n"
            f"If you were not expecting this, ignore this email."
        )

        await self._send(to=EmailRecipient(email=to_email), subject=subject, html_content=html, text_content=text)

    async def send_viewer_invite(
        self,
        to_email: str,
        invite_token: str,
        tenant_name: str,
        invited_by: str,
    ) -> None:
        """
        Sent when owner invites a team member (viewer).
        Viewer clicks link → sets password → joins the team.
        """
        invite_link = self._build_invite_link(invite_token)
        app_name = self._settings.app_name
        subject = f"{invited_by} invited you to join {tenant_name} on {app_name}"

        html = f"""<!DOCTYPE html>
<html>
<body style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto;padding:20px;">
  <h2 style="color:#1a1a1a;">You're invited to {tenant_name}</h2>
  <p><strong>{invited_by}</strong> has invited you to join
     <strong>{tenant_name}</strong> on {app_name}.</p>
  <p>Click below to set your password and join the team.
     This link expires in <strong>48 hours</strong>.</p>
  <p style="margin:30px 0;">
    <a href="{invite_link}"
       style="background:#4f46e5;color:#fff;padding:12px 24px;
              text-decoration:none;border-radius:6px;font-weight:bold;">
      Accept Invitation
    </a>
  </p>
  <p style="color:#666;font-size:13px;">
    Or paste this link in your browser:<br>
    <a href="{invite_link}" style="color:#4f46e5;">{invite_link}</a>
  </p>
  <hr style="border:none;border-top:1px solid #eee;margin:30px 0;">
  <p style="color:#999;font-size:12px;">If you were not expecting this, you can safely ignore it.</p>
</body>
</html>"""

        text = (
            f"You're invited to {tenant_name}\n\n"
            f"{invited_by} has invited you to join {tenant_name} on {app_name}.\n\n"
            f"Accept your invitation (expires in 48 hours):\n{invite_link}\n\n"
            f"If you were not expecting this, ignore this email."
        )

        await self._send(to=EmailRecipient(email=to_email), subject=subject, html_content=html, text_content=text)

    async def send_password_reset(
        self,
        to_email: str,
        reset_token: str,
    ) -> None:
        """
        Password reset email — wire up once POST /auth/forgot-password is added.
        """
        base = self._settings.frontend_url.rstrip("/")
        reset_link = f"{base}/reset-password?token={reset_token}"
        app_name = self._settings.app_name
        subject = f"Reset your {app_name} password"

        html = f"""<!DOCTYPE html>
<html>
<body style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto;padding:20px;">
  <h2 style="color:#1a1a1a;">Reset your password</h2>
  <p>We received a request to reset your {app_name} password.</p>
  <p>This link expires in <strong>1 hour</strong>.</p>
  <p style="margin:30px 0;">
    <a href="{reset_link}"
       style="background:#dc2626;color:#fff;padding:12px 24px;
              text-decoration:none;border-radius:6px;font-weight:bold;">
      Reset Password
    </a>
  </p>
  <p style="color:#666;font-size:13px;">
    Or paste this link in your browser:<br>
    <a href="{reset_link}" style="color:#dc2626;">{reset_link}</a>
  </p>
  <hr style="border:none;border-top:1px solid #eee;margin:30px 0;">
  <p style="color:#999;font-size:12px;">
    If you did not request this, ignore this email. Your password will not change.
  </p>
</body>
</html>"""

        text = (
            f"Reset your {app_name} password\n\n"
            f"Reset link (expires in 1 hour):\n{reset_link}\n\n"
            f"If you did not request this, ignore this email."
        )

        await self._send(to=EmailRecipient(email=to_email), subject=subject, html_content=html, text_content=text)


# ── singleton ─────────────────────────────────────────────────────────────────

email_service = BrevoEmailService()