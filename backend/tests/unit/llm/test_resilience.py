from filing_analyst.llm.resilience import CircuitBreaker, backoff_delay, throttle_delay


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def test_backoff_bounded_and_growing() -> None:
    assert backoff_delay(0, rand=lambda: 1.0) == 0.5
    assert backoff_delay(1, rand=lambda: 1.0) == 1.0
    assert backoff_delay(10, rand=lambda: 1.0) == 4.0
    assert backoff_delay(3, rand=lambda: 0.0) == 0.0


def test_breaker_opens_after_threshold_and_half_opens_after_cooldown() -> None:
    clock = Clock()
    b = CircuitBreaker(failure_threshold=2, cooldown_s=10, clock=clock)
    b.record_failure()
    assert b.allow() and b.state == "closed"
    b.record_failure()
    assert b.state == "open" and not b.allow()
    clock.t = 9.9
    assert not b.allow()
    clock.t = 10.0
    assert b.allow() and b.state == "half_open"
    assert not b.allow()  # only one trial while half-open
    b.record_success()
    assert b.state == "closed" and b.allow()


def test_half_open_failure_reopens() -> None:
    clock = Clock()
    b = CircuitBreaker(failure_threshold=1, cooldown_s=5, clock=clock)
    b.record_failure()
    clock.t = 5.0
    assert b.allow()
    b.record_failure()
    assert b.state == "open" and not b.allow()
    clock.t = 10.0
    assert b.allow()


def test_success_resets_consecutive_count() -> None:
    b = CircuitBreaker(failure_threshold=2, cooldown_s=10, clock=Clock())
    b.record_failure()
    b.record_success()
    b.record_failure()
    assert b.state == "closed"


def test_throttled_releases_half_open_trial_without_counting() -> None:
    from filing_analyst.llm.resilience import CircuitBreaker

    now = [0.0]
    b = CircuitBreaker(failure_threshold=2, cooldown_s=10, clock=lambda: now[0])
    b.record_failure()
    b.record_failure()
    now[0] = 11
    assert b.allow() and not b.allow()  # one half-open trial at a time
    b.record_throttled()
    assert b.state == "half_open" and b.allow()  # trial released, breaker not re-opened


def test_throttle_waits_grow_with_jitter_and_are_capped() -> None:
    # after a 429 or a timeout with no Retry-After (NVIDIA sends none): 1-2 s, 2-4 s, 4-8 s, ...
    assert (throttle_delay(0, rand=lambda: 0.0), throttle_delay(0, rand=lambda: 1.0)) == (1.0, 2.0)
    assert (throttle_delay(1, rand=lambda: 0.0), throttle_delay(1, rand=lambda: 1.0)) == (2.0, 4.0)
    assert throttle_delay(3, rand=lambda: 1.0) == 16.0
    assert (throttle_delay(10, rand=lambda: 0.0), throttle_delay(10, rand=lambda: 1.0)) == (
        15.0,
        30.0,
    )
    # below the cap, every wait is at least as long as the longest one before it could have been
    lows = [throttle_delay(a, rand=lambda: 0.0) for a in range(6)]
    highs = [throttle_delay(a, rand=lambda: 1.0) for a in range(6)]
    assert all(lows[a + 1] >= highs[a] for a in range(3))  # 1-2, 2-4, 4-8, 8-16 s
