"""`scripts.evals run --types / --exclude-types` (freeze plan, Task 1): team-note questions are
private data, so runs on a provider that may not see them exclude them, and a separate labelled
run answers them. The filter is part of the run's identity, like the split."""

import pytest

from filing_analyst.scripts.evals import parse_types, select_questions, selection_suffix


def test_exclude_types_drops_only_that_type() -> None:
    every = select_questions("full", "v2", "dev")
    kept = select_questions("full", "v2", "dev", exclude_types=frozenset({"team_note"}))
    assert kept and all(q.type != "team_note" for q in kept)
    assert len(kept) == len(every) - sum(q.type == "team_note" for q in every)


def test_types_keeps_only_those_types() -> None:
    picked = select_questions("full", "v2", "dev", types=frozenset({"team_note"}))
    assert picked and all(q.type == "team_note" for q in picked)


def test_types_and_exclude_types_together_are_refused() -> None:
    with pytest.raises(ValueError, match="not both"):
        select_questions(
            "full", "v2", "dev", types=frozenset({"lookup"}), exclude_types=frozenset({"lookup"})
        )


def test_parse_types() -> None:
    assert parse_types(None) is None
    assert parse_types("team_note") == frozenset({"team_note"})
    assert parse_types(" lookup, calculation ") == frozenset({"lookup", "calculation"})


@pytest.mark.parametrize("raw", ["", "team-note", "lookup,bogus"])
def test_parse_types_refuses_unknown_or_empty(raw: str) -> None:
    with pytest.raises(SystemExit):
        parse_types(raw)


def test_selection_suffix_is_stable_and_distinct() -> None:
    assert selection_suffix(None, None) == ""
    assert selection_suffix(frozenset({"team_note"}), None) == ":types=team_note"
    assert selection_suffix(None, frozenset({"team_note"})) == ":exclude=team_note"
    # order-independent, so the same filter always resumes the same run
    assert selection_suffix(frozenset({"lookup", "calculation"}), None) == (
        ":types=calculation,lookup"
    )
