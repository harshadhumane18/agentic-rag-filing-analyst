from filing_analyst.memory.context import estimate_tokens, pack


def turns(*sizes: int) -> list[dict[str, str]]:
    return [
        {"role": "user" if i % 2 == 0 else "assistant", "content": "x" * n}
        for i, n in enumerate(sizes)
    ]


def test_everything_fits_under_the_budget() -> None:
    t = turns(40, 40, 40)
    assert pack(t, budget_tokens=100) == ([], t)


def test_recent_turns_are_kept_verbatim_and_older_ones_split_off() -> None:
    t = turns(400, 400, 40, 40)
    older, recent = pack(t, budget_tokens=50)
    assert older == t[:2] and recent == t[2:]


def test_at_least_keep_min_turns_even_over_budget() -> None:
    t = turns(4000, 4000, 4000)
    older, recent = pack(t, budget_tokens=10, keep_min=2)
    assert recent == t[1:] and older == t[:1]


def test_token_estimate_is_about_four_chars_per_token() -> None:
    assert estimate_tokens("x" * 400) == 101
