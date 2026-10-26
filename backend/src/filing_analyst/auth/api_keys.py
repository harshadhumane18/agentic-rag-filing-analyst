"""Team API keys: `fa_<prefix>_<secret>`; only SHA-256 of the full key is stored."""

import secrets
import string

_PREFIX_ALPHABET = string.ascii_lowercase + string.digits


def generate_api_key() -> tuple[str, str]:
    prefix = "".join(secrets.choice(_PREFIX_ALPHABET) for _ in range(8))
    return f"fa_{prefix}_{secrets.token_urlsafe(32)}", prefix
