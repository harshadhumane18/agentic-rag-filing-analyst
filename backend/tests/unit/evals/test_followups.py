from filing_analyst.evals.followups import load_cases, score


def test_cases_load_and_cover_shift_kinds() -> None:
    cases = load_cases()
    assert len(cases) >= 12 and len({c.id for c in cases}) == len(cases)
    assert all(len(c.history) == 2 and c.expect for c in cases)


def test_scoring_accepts_alternatives_and_rejects_forbidden_terms() -> None:
    case = next(c for c in load_cases() if c.id == "fu12")
    assert score(case, "What was Lowe's diluted earnings per share in fiscal 2023?").ok
    bad = score(case, "What was Home Depot's diluted EPS in fiscal 2023?")
    assert bad.missing == ["lowe"] and bad.forbidden == ["home depot's diluted"]
