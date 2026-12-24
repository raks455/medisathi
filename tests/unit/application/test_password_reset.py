"""Forgot / reset / change password, with in-memory fakes (no database or email)."""
import asyncio
import re
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.application.interfaces.email_service import (
    EmailNotConfiguredError, EmailSendError,
)
from app.application.use_cases.auth.password_reset import (
    INVALID_CODE, TOO_MANY_ATTEMPTS, ChangePasswordUseCase,
    RequestPasswordResetUseCase, ResetCode, ResetPasswordUseCase,
    token_predates_password_change,
)
from app.domain.entities.user import User

SECRET = "test-secret"
T0 = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)


def run(coro):
    return asyncio.run(coro)


class Clock:
    def __init__(self, at=T0):
        self.at = at

    def __call__(self):
        return self.at


class FakeUsers:
    def __init__(self, *users):
        self.users = {u.email: u for u in users}

    async def get_by_email(self, email):
        return self.users.get(email)

    async def update_password(self, user_id, hashed_password, changed_at):
        for u in self.users.values():
            if u.id == user_id:
                u.hashed_password = hashed_password
                u.password_changed_at = changed_at


class FakeResets:
    def __init__(self):
        self.codes = {}

    async def get(self, user_id):
        return self.codes.get(user_id)

    async def save(self, user_id, code_hash, sent_at, expires_at):
        self.codes[user_id] = ResetCode(user_id, code_hash, sent_at, expires_at, 0)

    async def add_attempt(self, user_id):
        self.codes[user_id].attempts += 1

    async def delete(self, user_id):
        self.codes.pop(user_id, None)


class FakeEmail:
    def __init__(self, configured=True, fail=False):
        self.configured = configured
        self.fail = fail
        self.sent = []

    async def send(self, to, subject, text):
        if self.fail:
            raise EmailSendError("down")
        self.sent.append((to, subject, text))

    def last_code(self):
        return re.search(r"\b(\d{6})\b", self.sent[-1][2]).group(1)


class FakePasswords:
    def hash_password(self, p):
        return "hashed:" + p

    def verify_password(self, plain, hashed):
        return hashed == "hashed:" + plain


class FakeTokens:
    def create_access_token(self, user_id):
        return "access"

    def create_refresh_token(self, user_id):
        return "refresh"


def make_user(email="sita@example.com", password="old-password", language="en"):
    return User(id=uuid4(), email=email, full_name="Sita",
                hashed_password=FakePasswords().hash_password(password) if password else None,
                language=language)


def setup(user=None, email=None, clock=None):
    user = user or make_user()
    users, resets = FakeUsers(user), FakeResets()
    email = email or FakeEmail()
    clock = clock or Clock()
    request = RequestPasswordResetUseCase(users, resets, email, SECRET, now=clock)
    reset = ResetPasswordUseCase(users, resets, FakePasswords(), SECRET, now=clock)
    return user, resets, email, clock, request, reset


def test_code_is_emailed_and_resets_the_password():
    user, resets, email, clock, request, reset = setup()
    run(request.execute("  Sita@Example.com "))
    assert email.sent[0][0] == user.email
    code = email.last_code()
    assert code not in resets.codes[user.id].code_hash   # only a hash is kept

    run(reset.execute(user.email, code, "new-password"))
    assert user.hashed_password == "hashed:new-password"
    assert user.password_changed_at == T0
    assert user.id not in resets.codes                   # a code works once


def test_unknown_email_sends_nothing_and_raises_nothing():
    _, _, email, _, request, _ = setup()
    run(request.execute("nobody@example.com"))
    assert email.sent == []


def test_email_is_written_in_the_users_language():
    _, _, email, _, request, _ = setup(user=make_user(language="ne"))
    run(request.execute("sita@example.com"))
    assert "पासवर्ड" in email.sent[0][1]


def test_without_email_setup_the_request_is_refused():
    _, _, _, _, request, _ = setup(email=FakeEmail(configured=False))
    with pytest.raises(EmailNotConfiguredError):
        run(request.execute("sita@example.com"))


def test_failed_email_leaves_no_code_behind():
    user, resets, _, _, request, _ = setup(email=FakeEmail(fail=True))
    with pytest.raises(EmailSendError):
        run(request.execute(user.email))
    assert user.id not in resets.codes


def test_a_new_code_is_sent_at_most_once_a_minute_and_replaces_the_old_one():
    user, _, email, clock, request, reset = setup()
    run(request.execute(user.email))
    first = email.last_code()
    clock.at = T0 + timedelta(seconds=30)
    run(request.execute(user.email))
    assert len(email.sent) == 1

    clock.at = T0 + timedelta(seconds=61)
    run(request.execute(user.email))
    assert len(email.sent) == 2
    second = email.last_code()
    if first != second:
        with pytest.raises(ValueError):
            run(reset.execute(user.email, first, "new-password"))
    run(reset.execute(user.email, second, "new-password"))


def test_expired_code_does_not_work():
    user, _, email, clock, request, reset = setup()
    run(request.execute(user.email))
    clock.at = T0 + timedelta(minutes=16)
    with pytest.raises(ValueError, match=re.escape(INVALID_CODE)):
        run(reset.execute(user.email, email.last_code(), "new-password"))
    assert user.hashed_password == "hashed:old-password"


def test_five_wrong_codes_end_the_code():
    user, resets, email, _, request, reset = setup()
    run(request.execute(user.email))
    code = email.last_code()
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(4):
        with pytest.raises(ValueError, match=re.escape(INVALID_CODE)):
            run(reset.execute(user.email, wrong, "new-password"))
    with pytest.raises(ValueError, match=re.escape(TOO_MANY_ATTEMPTS)):
        run(reset.execute(user.email, wrong, "new-password"))
    # Even the right code no longer works.
    with pytest.raises(ValueError):
        run(reset.execute(user.email, code, "new-password"))
    assert user.hashed_password == "hashed:old-password"


def test_change_password_needs_the_current_one_and_returns_new_tokens():
    user = make_user()
    use_case = ChangePasswordUseCase(FakeUsers(user), FakePasswords(), FakeTokens(),
                                     now=Clock())
    with pytest.raises(ValueError, match="incorrect"):
        run(use_case.execute(user, "wrong", "new-password"))
    with pytest.raises(ValueError, match="different"):
        run(use_case.execute(user, "old-password", "old-password"))

    tokens = run(use_case.execute(user, "old-password", "new-password"))
    assert tokens.access_token == "access"
    assert user.hashed_password == "hashed:new-password"
    assert user.password_changed_at == T0


def test_google_only_account_has_no_password_to_change():
    user = make_user(password=None)
    use_case = ChangePasswordUseCase(FakeUsers(user), FakePasswords(), FakeTokens())
    with pytest.raises(ValueError, match="Google"):
        run(use_case.execute(user, "anything", "new-password"))


def test_tokens_from_before_a_password_change_stop_working():
    user = make_user()
    assert not token_predates_password_change({"iat": int(T0.timestamp())}, user)
    user.password_changed_at = T0 + timedelta(microseconds=400_000)
    before = int((T0 - timedelta(seconds=5)).timestamp())
    same_second = int(T0.timestamp())
    assert token_predates_password_change({"iat": before}, user)
    assert not token_predates_password_change({"iat": same_second}, user)


def test_verifying_the_code_does_not_use_it_up():
    user, resets, email, _, request, reset = setup()
    run(request.execute(user.email))
    code = email.last_code()
    run(reset.verify(user.email, code))
    assert user.hashed_password == "hashed:old-password"   # nothing changed yet
    assert user.id in resets.codes
    run(reset.execute(user.email, code, "new-password"))
    assert user.hashed_password == "hashed:new-password"


def test_wrong_codes_while_verifying_count_as_tries():
    user, resets, email, _, request, reset = setup()
    run(request.execute(user.email))
    wrong = "000000" if email.last_code() != "000000" else "111111"
    for _ in range(4):
        with pytest.raises(ValueError, match=re.escape(INVALID_CODE)):
            run(reset.verify(user.email, wrong))
    with pytest.raises(ValueError, match=re.escape(TOO_MANY_ATTEMPTS)):
        run(reset.verify(user.email, wrong))
    assert user.id not in resets.codes
