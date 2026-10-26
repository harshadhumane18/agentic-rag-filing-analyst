from collections import Counter
from pathlib import Path

from filing_analyst.corpus.manifest import load_corpus
from filing_analyst.evals.gen_templates import generate_team_note_questions, generate_unanswerable
from filing_analyst.evals.golden import AbstainExpected, NoteExpected
from filing_analyst.scripts.seed import NOTES

CORPUS = load_corpus(Path(__file__).resolve().parents[3] / "config" / "corpus.yaml")


def test_unanswerable_counts_and_reasons() -> None:
    qs = generate_unanswerable(CORPUS)
    assert len(qs) == 24 and len({q.id for q in qs}) == 24
    assert Counter(q.expected.reason for q in qs if isinstance(q.expected, AbstainExpected)) == {
        "future_period": 6,
        "not_in_corpus": 6,
        "no_such_metric": 6,
        "advice": 6,
    }
    corpus_tickers = {c.ticker for c in CORPUS.companies}
    assert all(
        not set(q.tickers) & corpus_tickers for q in qs if q.expected.reason == "not_in_corpus"
    )  # type: ignore[union-attr]
    assert generate_unanswerable(CORPUS) == qs  # deterministic


def test_team_note_questions_and_probes() -> None:
    qs = generate_team_note_questions()
    assert len(qs) == 10 and all(q.ask_as_team for q in qs)
    owned = [q for q in qs if not q.leak_probe_of]
    probes = [q for q in qs if q.leak_probe_of]
    assert len(owned) == 7 and len(probes) == 3
    teams = {title: team for team, _t, _fy, title, _b in NOTES}
    for p in probes:
        original = next(q for q in owned if q.id == p.leak_probe_of)
        assert p.ask_as_team != original.ask_as_team
        assert isinstance(p.expected, AbstainExpected) and p.meta["leak_markers"]
    for q in owned:
        assert isinstance(q.expected, NoteExpected)
        loc = q.evidence[0]
        assert teams[loc.note_title] == q.ask_as_team  # type: ignore[union-attr]
        body = next(b for _tm, _t, _fy, title, b in NOTES if title == loc.note_title)  # type: ignore[union-attr]
        assert all(m.lower() in body.lower() for m in q.expected.leak_markers)
