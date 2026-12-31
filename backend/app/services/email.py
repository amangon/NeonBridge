import smtplib
from email.message import EmailMessage

from app.core.config import settings
from app.core.logging import logger


def send_email(to_email: str, subject: str, body_text: str) -> bool:
    """Sends email via SMTP when configured; otherwise logs a notice for local development."""
    if not settings.SMTP_HOST:
        logger.info("Email delivery simulated (SMTP_HOST not configured) for recipient=%s subject=%s", to_email, subject)
        return False

    msg = EmailMessage()
    msg["From"] = settings.SMTP_FROM
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body_text)

    try:
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as server:
            if settings.SMTP_USE_TLS:
                server.starttls()
            if settings.SMTP_USER and settings.SMTP_PASSWORD:
                server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            server.send_message(msg)
        return True
    except Exception as exc:
        logger.error("Failed to send email to %s: %s", to_email, exc)
        return False


def send_verification_email(to_email: str, token: str) -> bool:
    verify_url = f"{settings.FRONTEND_URL}/verify-email?token={token}"
    body = (
        f"Welcome to {settings.APP_NAME}!\n\n"
        f"Please verify your email address by visiting:\n{verify_url}\n\n"
        "This link expires in 24 hours."
    )
    return send_email(to_email, "Verify your NeonBridge account", body)


def send_password_reset_email(to_email: str, token: str) -> bool:
    reset_url = f"{settings.FRONTEND_URL}/reset-password?token={token}"
    body = (
        f"A password reset was requested for your {settings.APP_NAME} account.\n\n"
        f"Reset your password here:\n{reset_url}\n\n"
        "This link expires in 1 hour. If you did not request this, ignore this email."
    )
    return send_email(to_email, "Reset your NeonBridge password", body)
