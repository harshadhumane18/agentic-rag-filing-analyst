from filing_analyst.auth.passwords import DUMMY_HASH, hash_password, verify_password
from filing_analyst.auth.tokens import new_token, token_hash


def test_hash_and_verify_roundtrip() -> None:
    h = hash_password("correct horse")
    assert h.startswith("$argon2id$") and verify_password(h, "correct horse")
    assert not verify_password(h, "wrong")


def test_verify_never_raises_on_garbage_hash() -> None:
    assert verify_password("not-a-hash", "x") is False
    assert verify_password(DUMMY_HASH, "anything") is False


def test_tokens_are_random_and_hash_is_sha256() -> None:
    a, b = new_token(), new_token()
    assert a != b and len(a) >= 40
    assert len(token_hash(a)) == 32 and token_hash(a) == token_hash(a)
