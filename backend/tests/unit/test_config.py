import pytest
from pydantic import ValidationError

from filing_analyst.config import Settings

REQUIRED = {
    "FA_DB_OWNER_URL": "postgresql+psycopg://o:p@h/db",
    "FA_DB_APP_URL": "postgresql+psycopg://fa_app:x@h/db",
    "FA_APP_DB_PASSWORD": "x",
}


@pytest.fixture
def required_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for k, v in REQUIRED.items():
        monkeypatch.setenv(k, v)


def test_settings_load_from_env(required_env: None) -> None:
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.session_ttl_hours == 12 and s.cookie_secure is True
    assert s.llm_max_retry_wait_s == 5.0 and s.env == "dev"
    assert s.db_app_url.get_secret_value() == REQUIRED["FA_DB_APP_URL"]
    assert "x@h" not in repr(s)


def test_settings_missing_db_url_fails(required_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FA_DB_APP_URL")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_api_settings_do_not_require_owner_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # review I5
    monkeypatch.delenv("FA_DB_OWNER_URL", raising=False)
    monkeypatch.delenv("FA_APP_DB_PASSWORD", raising=False)
    monkeypatch.setenv("FA_DB_APP_URL", REQUIRED["FA_DB_APP_URL"])
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.db_owner_url is None and s.app_db_password is None


def test_nli_threshold_is_the_calibrated_value_and_bounded() -> None:
    import pytest
    from pydantic import ValidationError

    from tests.helpers import test_settings

    assert test_settings().nli_threshold == 0.6  # ADR-0010 calibration
    with pytest.raises(ValidationError):
        test_settings(nli_threshold=1.0)
