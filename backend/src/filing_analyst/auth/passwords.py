"""Password hashing with argon2id."""

import asyncio

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_hasher = PasswordHasher()

# Verified against when the email is unknown, so both failure paths cost the same.
DUMMY_HASH = _hasher.hash("dummy-password-for-constant-time-login")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


async def verify_password_async(
    password_hash: str, password: str, slots: asyncio.Semaphore
) -> bool:
    """argon2 is deliberately slow and CPU-bound: run it in a thread, a few at a time, so a burst
    of sign-ins can't stall the event loop (and every streaming answer with it)."""
    async with slots:
        return await asyncio.to_thread(verify_password, password_hash, password)
