"""LLM provider error taxonomy and the retry / fallback classes derived from it."""

from enum import StrEnum

from filing_analyst.llm.types import DataClass


class ErrorKind(StrEnum):
    RATE_LIMITED = "rate_limited"
    SERVER = "server"
    TIMEOUT = "timeout"
    CONNECTION = "connection"
    AUTH = "auth"
    BAD_REQUEST = "bad_request"
    UNSUPPORTED = "unsupported"  # this provider/model cannot serve the request; try the next
    MALFORMED = "malformed"


RETRYABLE = frozenset(
    {
        ErrorKind.RATE_LIMITED,
        ErrorKind.SERVER,
        ErrorKind.TIMEOUT,
        ErrorKind.CONNECTION,
        ErrorKind.MALFORMED,
    }
)
FALLBACK_ELIGIBLE = RETRYABLE | {ErrorKind.AUTH, ErrorKind.UNSUPPORTED}
OUTAGE = frozenset(
    {
        ErrorKind.RATE_LIMITED,
        ErrorKind.SERVER,
        ErrorKind.TIMEOUT,
        ErrorKind.CONNECTION,
        ErrorKind.AUTH,
    }
)


class ProviderError(Exception):
    def __init__(
        self,
        provider: str,
        kind: ErrorKind,
        status: int | None = None,
        retry_after_s: float | None = None,
        detail: str = "",
    ) -> None:
        super().__init__(
            f"{provider}: {kind}"
            + (f" ({status})" if status else "")
            + (f": {detail}" if detail else "")
        )
        self.provider, self.kind, self.status = provider, kind, status
        self.retry_after_s, self.detail = retry_after_s, detail


class NoAllowedProviderError(Exception):
    def __init__(self, role: str, data_class: DataClass) -> None:
        super().__init__(f"no available provider may serve role {role!r} for {data_class} data")
        self.role, self.data_class = role, data_class


class AllProvidersFailedError(Exception):
    def __init__(self, attempts: list[tuple[str, str, ErrorKind | None]]) -> None:
        summary = ", ".join(f"{p}/{m}:{k}" for p, m, k in attempts)
        super().__init__(f"all providers failed: {summary}")
        self.attempts = attempts


class PinnedRouteUnavailableError(AllProvidersFailedError):
    """The run's pinned (provider, model) could not serve the call. Never falls back, so a run
    never mixes models; the eval runner stops and resumes later with the same pin."""

    @property
    def outage(self) -> bool:
        """An outage (rate limit, server, timeout, connection, auth) is worth waiting out; a model
        that answered unusably (malformed, bad request, unsupported) will do so again."""
        return not self.attempts or any(k in OUTAGE for _, _, k in self.attempts)
