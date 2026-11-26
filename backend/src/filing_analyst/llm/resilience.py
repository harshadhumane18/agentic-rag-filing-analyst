"""Retry backoff, a circuit breaker per (provider, model), and a token bucket per model
(in-process; see ADR-0003)."""

import random
import time
from collections.abc import Callable
from typing import Literal


def backoff_delay(
    attempt: int, *, base: float = 0.5, cap: float = 4.0, rand: Callable[[], float] = random.random
) -> float:
    """Full-jitter exponential backoff: uniform in [0, min(cap, base * 2**attempt)]."""
    return rand() * min(cap, base * 2.0**attempt)


def throttle_delay(
    attempt: int, *, base: float = 2.0, cap: float = 30.0, rand: Callable[[], float] = random.random
) -> float:
    """The wait after a 429 or a timeout with no Retry-After: "equal jitter", uniform in
    [d/2, d] with d = min(cap, base * 2**attempt), so below the cap each wait is at least as long
    as the longest one before it could have been (1-2 s, 2-4 s, 4-8 s, 8-16 s, then 15-30 s).
    Free tiers that throttle in bursts and send no Retry-After (NVIDIA) need seconds, not the
    0-0.5 s of backoff_delay."""
    d = min(cap, base * 2.0**attempt)
    return d / 2 + rand() * d / 2


class CircuitBreaker:
    def __init__(
        self,
        failure_threshold: int = 5,
        cooldown_s: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._threshold, self._cooldown, self._clock = failure_threshold, cooldown_s, clock
        self._failures = 0
        self._opened_at: float | None = None
        self._trial_in_flight = False

    @property
    def state(self) -> Literal["closed", "open", "half_open"]:
        if self._opened_at is None:
            return "closed"
        if self._clock() - self._opened_at >= self._cooldown:
            return "half_open"
        return "open"

    def allow(self) -> bool:
        state = self.state
        if state == "closed":
            return True
        if state == "half_open" and not self._trial_in_flight:
            self._trial_in_flight = True
            return True
        return False

    def record_success(self) -> None:
        self._failures, self._opened_at, self._trial_in_flight = 0, None, False

    def record_throttled(self) -> None:
        """A rate limit proves the provider is up: release a half-open trial, count nothing."""
        self._trial_in_flight = False

    record_neutral = record_throttled  # malformed output, cancellation: not an outage (M11)

    def record_failure(self) -> None:
        self._failures += 1
        if self._trial_in_flight or self._failures >= self._threshold:
            self._opened_at, self._trial_in_flight = self._clock(), False


class TokenBucket:
    """Requests and tokens per minute for one model, refilled continuously and corrected by
    the provider's own rate-limit headers, so calls wait their turn instead of drawing 429s."""

    def __init__(
        self,
        requests_per_min: float | None = None,
        tokens_per_min: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._rpm, self._tpm, self._clock = requests_per_min, tokens_per_min, clock
        self._req_cap = max(1.0, float(requests_per_min or 0))  # a slow quota still fits one call
        self._req = self._req_cap
        self._tok = float(tokens_per_min or 0)
        self._at = clock()
        self._blocked_until = 0.0

    def _refill(self) -> None:
        now = self._clock()
        dt, self._at = now - self._at, now
        if self._rpm:
            self._req = min(self._req_cap, self._req + dt * self._rpm / 60)
        if self._tpm:
            self._tok = min(self._tpm, self._tok + dt * self._tpm / 60)

    def wait_for(self, tokens: int) -> float:
        """Seconds until a call of about `tokens` tokens fits (0: now)."""
        self._refill()
        waits = [max(0.0, self._blocked_until - self._clock())]
        if self._rpm and self._req < 1:
            waits.append((1 - self._req) * 60 / self._rpm)
        if self._tpm:
            need = min(float(tokens), self._tpm)
            if self._tok < need:
                waits.append((need - self._tok) * 60 / self._tpm)
        return max(waits)

    def reserve(self, tokens: int) -> float:
        """Take a call's share now and return how long to wait before making it. The balance
        may go negative: the next caller's wait then includes this one's."""
        wait = self.wait_for(tokens)
        self.take(tokens)
        return wait

    def take(self, tokens: int) -> None:
        self._refill()
        if self._rpm:
            self._req -= 1
        if self._tpm:
            self._tok -= min(float(tokens), self._tpm)

    def observe(
        self,
        remaining_requests: int | None,
        remaining_tokens: int | None,
        reset_tokens_s: float | None,
    ) -> None:
        """What the provider says is left trumps our estimate (other clients share the quota)."""
        self._refill()
        if remaining_requests is not None and self._rpm:
            self._req = min(self._req, float(remaining_requests))
        if remaining_tokens is not None and self._tpm:
            self._tok = min(self._tok, float(remaining_tokens))
        if remaining_tokens == 0 and reset_tokens_s:
            self._blocked_until = self._clock() + reset_tokens_s
