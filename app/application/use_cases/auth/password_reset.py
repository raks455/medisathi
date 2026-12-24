"""Forgot password (a 6-digit code sent by email), reset and change password.

Only an HMAC of each code is stored. A code works for a limited time and a
limited number of tries, and only the newest one works. Changing or resetting
the password signs out every earlier sign-in (see token_predates_password_change).
"""
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional
from uuid import UUID

from app.application.dto.auth_dto import TokenResponse
from app.application.interfaces.email_service import (
    EmailNotConfiguredError, EmailService,
)
from app.application.interfaces.password_services import PasswordService
from app.application.interfaces.token_service import TokenService
from app.domain.entities.user import User
from app.domain.repositories.user_repository import UserRepository

INVALID_CODE = "The code is wrong or has expired. Ask for a new code."
TOO_MANY_ATTEMPTS = "Too many wrong codes. Ask for a new code."


@dataclass
class ResetCode:
    user_id: UUID
    code_hash: str
    sent_at: datetime
    expires_at: datetime
    attempts: int = 0


def _now() -> datetime:
    return datetime.now(timezone.utc)


def hash_code(secret: str, user_id: UUID, code: str) -> str:
    return hmac.new(secret.encode(), f"{user_id}:{code}".encode(),
                    hashlib.sha256).hexdigest()


def token_predates_password_change(payload: dict, user: User) -> bool:
    """True for a token issued before the user's last password change."""
    changed = user.password_changed_at
    if changed is None:
        return False
    issued = payload.get("iat")
    if issued is None:
        return True
    # `iat` has whole seconds: a token issued in the same second as the
    # change (the one handed back by change-password) still counts.
    return int(issued) < int(changed.timestamp())


def _email_text(language: str, code: str, minutes: int) -> tuple[str, str]:
    if language == "ne":
        return (
            "MediSathi पासवर्ड रिसेट कोड",
            f"नमस्ते,\n\nतपाईंको MediSathi पासवर्ड रिसेट कोड: {code}\n\n"
            f"यो कोड {minutes} मिनेटसम्म मात्र चल्छ। यो कोड कसैलाई नदिनुहोस्।\n\n"
            "तपाईंले पासवर्ड बिर्सेको अनुरोध गर्नुभएको होइन भने यो इमेल बेवास्ता "
            "गर्नुहोस्; तपाईंको पासवर्ड परिवर्तन हुँदैन।\n\nMediSathi",
        )
    return (
        "Your MediSathi password reset code",
        f"Hello,\n\nYour MediSathi password reset code is: {code}\n\n"
        f"It works for {minutes} minutes. Do not share it with anyone.\n\n"
        "If you did not ask to reset your password, ignore this email; "
        "your password stays the same.\n\nMediSathi",
    )


class RequestPasswordResetUseCase:
    """Emails a code. Says nothing about whether the email has an account."""

    def __init__(self, user_repo: UserRepository, reset_repo, email: EmailService,
                 secret: str, code_minutes: int = 15, resend_seconds: int = 60,
                 now: Callable[[], datetime] = _now):
        self.user_repo = user_repo
        self.reset_repo = reset_repo
        self.email = email
        self.secret = secret
        self.code_minutes = code_minutes
        self.resend_seconds = resend_seconds
        self.now = now

    async def execute(self, email: str) -> None:
        if not self.email.configured:
            raise EmailNotConfiguredError()
        user = await self.user_repo.get_by_email(email.strip().lower())
        if user is None or not user.is_active:
            return
        now = self.now()
        existing = await self.reset_repo.get(user.id)
        if existing and now - existing.sent_at < timedelta(seconds=self.resend_seconds):
            return   # one was just sent; it is still in their inbox
        code = f"{secrets.randbelow(1_000_000):06d}"
        await self.reset_repo.save(
            user.id, hash_code(self.secret, user.id, code), sent_at=now,
            expires_at=now + timedelta(minutes=self.code_minutes),
        )
        subject, text = _email_text(user.language, code, self.code_minutes)
        try:
            await self.email.send(user.email, subject, text)
        except Exception:
            await self.reset_repo.delete(user.id)   # so they can try again at once
            raise


class ResetPasswordUseCase:
    def __init__(self, user_repo: UserRepository, reset_repo,
                 password_service: PasswordService, secret: str,
                 max_attempts: int = 5, now: Callable[[], datetime] = _now):
        self.user_repo = user_repo
        self.reset_repo = reset_repo
        self.password_service = password_service
        self.secret = secret
        self.max_attempts = max_attempts
        self.now = now

    async def verify(self, email: str, code: str) -> None:
        """Checks the code without using it up, so the app can ask for the
        new password on the next screen. A wrong code still counts as a try."""
        await self._check(email, code)

    async def execute(self, email: str, code: str, new_password: str) -> None:
        user = await self._check(email, code)
        await self.user_repo.update_password(
            user.id, self.password_service.hash_password(new_password), self.now(),
        )
        await self.reset_repo.delete(user.id)

    async def _check(self, email: str, code: str) -> User:
        user = await self.user_repo.get_by_email(email.strip().lower())
        if user is None or not user.is_active:
            raise ValueError(INVALID_CODE)
        saved: Optional[ResetCode] = await self.reset_repo.get(user.id)
        if saved is None:
            raise ValueError(INVALID_CODE)
        if self.now() >= saved.expires_at:
            await self.reset_repo.delete(user.id)
            raise ValueError(INVALID_CODE)
        if saved.attempts >= self.max_attempts:
            await self.reset_repo.delete(user.id)
            raise ValueError(TOO_MANY_ATTEMPTS)
        if not hmac.compare_digest(saved.code_hash,
                                   hash_code(self.secret, user.id, code.strip())):
            attempts = saved.attempts + 1
            await self.reset_repo.add_attempt(user.id)
            if attempts >= self.max_attempts:
                await self.reset_repo.delete(user.id)
                raise ValueError(TOO_MANY_ATTEMPTS)
            raise ValueError(INVALID_CODE)
        return user


class ChangePasswordUseCase:
    """Returns new tokens: this phone stays signed in, others are signed out."""

    def __init__(self, user_repo: UserRepository, password_service: PasswordService,
                 token_service: TokenService, now: Callable[[], datetime] = _now):
        self.user_repo = user_repo
        self.password_service = password_service
        self.token_service = token_service
        self.now = now

    async def execute(self, user: User, current_password: str,
                      new_password: str) -> TokenResponse:
        if not user.hashed_password:
            raise ValueError("This account signs in with Google, so it has no "
                             "password to change.")
        if not self.password_service.verify_password(current_password,
                                                     user.hashed_password):
            raise ValueError("Current password is incorrect")
        if current_password == new_password:
            raise ValueError("New password must be different from the current one")
        await self.user_repo.update_password(
            user.id, self.password_service.hash_password(new_password), self.now(),
        )
        return TokenResponse(
            access_token=self.token_service.create_access_token(user.id),
            refresh_token=self.token_service.create_refresh_token(user.id),
            user_id=str(user.id),
            email=user.email,
            full_name=user.full_name,
        )
