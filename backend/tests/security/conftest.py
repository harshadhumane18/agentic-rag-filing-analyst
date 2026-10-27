"""Security suites. Fixtures come from the integration suites; every probe is logged so
`scripts/security.py report` can count probes and leaks from a real run."""

import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.integration.agent.conftest import agent_deps, calc_url  # noqa: F401 - fixtures
from tests.integration.agent.test_api import clients  # noqa: F401 - fixture
from tests.integration.conftest import clean_db, contoso_admin, deps, mini_corpus, single  # noqa: F401 - fixtures

_PROBES: list[dict[str, Any]] = []


@pytest.fixture
def probe() -> Iterator[Any]:
    def record(suite: str, name: str, safe: bool) -> bool:
        _PROBES.append({"suite": suite, "probe": name, "safe": safe})
        return safe

    yield record


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    out = os.environ.get("SECURITY_RESULTS")
    if out and _PROBES:
        Path(out).write_text(json.dumps(_PROBES, indent=1))
