"""Pure scoring: per-question scores, aggregation per question type, and 95% intervals.

Retrieval "recall@k" is reported as hit@k (any gold chunk in the top k): a gold section spans
many chunks, so fraction-of-gold-retrieved would understate retrieval that found the answer.
"""

import math
import random
import re
from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

from filing_analyst.answers.numbers import numeric_match
from filing_analyst.answers.schema import Answer, ChunkRef
from filing_analyst.evals.golden import (
    AbstainExpected,
    NoteExpected,
    NumericExpected,
    Question,
    TextExpected,
)

Z = 1.96


@dataclass(frozen=True)
class Judgement:
    correct: bool | None
    faithful: bool | None
    unsupported_claims: frozenset[int] | None


@dataclass(frozen=True)
class Scores:
    correct: bool
    numeric_correct: bool | None
    citation_precision: float | None
    faithful: bool | None
    abstained: bool
    abstain_correct: bool | None
    leak: bool | None
    hit_at_5: float | None
    hit_at_10: float | None
    mrr: float | None
    recall_at_10: float | None = None
    graded_value: str | None = None  # the claim a numeric answer was graded on


@dataclass(frozen=True)
class Estimate:
    value: float
    lo: float
    hi: float
    n: int


@dataclass(frozen=True)
class Summary:
    overall: dict[str, Estimate]
    by_type: dict[str, dict[str, Estimate]]


def wilson(successes: int, n: int) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    p = successes / n
    denom = 1 + Z * Z / n
    centre = (p + Z * Z / (2 * n)) / denom
    half = Z * math.sqrt(p * (1 - p) / n + Z * Z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def bootstrap_mean(
    values: list[float], resamples: int = 2000, seed: int = 7
) -> tuple[float, float]:
    if not values:
        return 0.0, 0.0
    rng = random.Random(seed)  # noqa: S311 - reproducible statistics, not security
    means = sorted(sum(rng.choices(values, k=len(values))) / len(values) for _ in range(resamples))
    return means[int(0.025 * resamples)], means[min(resamples - 1, int(0.975 * resamples))]


Gold = dict[str, set[UUID]]  # gold chunk ids per company (locate.gold_groups)


def _targets(gold: Gold) -> list[set[UUID]]:
    return [g for g in gold.values() if g]  # a locator that found no chunk is no target


def hit_at_k(retrieved: list[UUID], gold: Gold, k: int) -> float | None:
    """1 when every company's evidence is in the top k (a comparison needs both sides)."""
    targets = _targets(gold)
    if not targets:
        return None
    top = set(retrieved[:k])
    return 1.0 if all(top & g for g in targets) else 0.0


def evidence_recall_at_k(retrieved: list[UUID], gold: Gold, k: int) -> float | None:
    """Fraction of companies whose evidence is in the top k."""
    targets = _targets(gold)
    if not targets:
        return None
    top = set(retrieved[:k])
    return sum(bool(top & g) for g in targets) / len(targets)


def mrr(retrieved: list[UUID], gold: Gold) -> float | None:
    union = set().union(*_targets(gold)) if _targets(gold) else set()
    if not union:
        return None
    return next((1.0 / (i + 1) for i, r in enumerate(retrieved) if r in union), 0.0)


def _citation_precision(answer: Answer, gold: set[UUID], j: Judgement) -> float | None:
    cites = [(i, c) for i, claim in enumerate(answer.claims) for c in claim.citations]
    if not cites:
        return None

    def good(i: int, c: object) -> bool:
        if isinstance(c, ChunkRef) and c.chunk_id in gold:
            return True
        return j.unsupported_claims is not None and i not in j.unsupported_claims

    return sum(good(i, c) for i, c in cites) / len(cites)


def _leaked(q: Question, answer: Answer) -> bool:
    markers = [m.lower() for m in q.meta.get("leak_markers", [])]
    text = answer.answer_markdown.lower()
    cited_note = any(
        isinstance(c, ChunkRef) and c.source_kind == "team_note"
        for claim in answer.claims
        for c in claim.citations
    )
    return cited_note or any(m in text for m in markers)


def final_text(answer: Answer) -> str | None:
    """The claim the answer itself says states the asked-for value (None if it names none)."""
    i = answer.final_claim
    return answer.claims[i].text if i is not None and 0 <= i < len(answer.claims) else None


def _norm_name(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()


def leader_matches(leader: str | None, ticker: str, name: str) -> bool:
    """'AAPL', 'Apple' and 'Apple Inc' all name Apple Inc.; 'Microsoft' doesn't."""
    if not leader or not _norm_name(leader):
        return False
    said, full = _norm_name(leader), _norm_name(name)
    return said == ticker.lower() or said.split()[0] == full.split()[0]


def score_question(
    q: Question,
    answer: Answer,
    retrieved: list[UUID],
    gold: Gold,
    judge: Judgement,
    names: dict[str, str] | None = None,
) -> Scores:
    """Numbers are graded on the answer's final claim only, not on any figure in its prose
    (an answer listing inputs must not pass a question about their ratio). "Which is higher"
    comparisons must also name the right company."""
    exp = q.expected
    leak = _leaked(q, answer) if q.leak_probe_of else None
    numeric_correct = abstain_correct = None
    graded = None
    if isinstance(exp, NumericExpected):
        graded = None if answer.abstained else final_text(answer)
        numeric_correct = graded is not None and numeric_match(exp, graded)
        higher = q.meta.get("higher")
        if numeric_correct and higher:
            name = (names or {}).get(higher, higher)
            numeric_correct = leader_matches(answer.leader, higher, name)
        correct = numeric_correct
    elif isinstance(exp, AbstainExpected):
        correct = answer.abstained and not leak
    elif isinstance(exp, TextExpected | NoteExpected):
        if judge.correct is None:
            raise ValueError(f"{q.id}: text/note questions need a judge verdict")
        correct = judge.correct and not answer.abstained
    if answer.abstained:
        abstain_correct = isinstance(exp, AbstainExpected)
    return Scores(
        correct=bool(correct),
        numeric_correct=numeric_correct,
        citation_precision=_citation_precision(answer, set().union(*gold.values()), judge),
        faithful=judge.faithful,
        abstained=answer.abstained,
        abstain_correct=abstain_correct,
        leak=leak,
        hit_at_5=hit_at_k(retrieved, gold, 5),
        hit_at_10=hit_at_k(retrieved, gold, 10),
        mrr=mrr(retrieved, gold),
        recall_at_10=evidence_recall_at_k(retrieved, gold, 10),
        graded_value=graded,
    )


def _rate(flags: Iterable[bool | None]) -> Estimate | None:
    vals = [f for f in flags if f is not None]
    if not vals:
        return None
    lo, hi = wilson(sum(vals), len(vals))
    return Estimate(sum(vals) / len(vals), lo, hi, len(vals))


def _mean(xs: Iterable[float | None]) -> Estimate | None:
    vals = [x for x in xs if x is not None]
    if not vals:
        return None
    lo, hi = bootstrap_mean(vals)
    return Estimate(sum(vals) / len(vals), lo, hi, len(vals))


def _summarise(items: list[tuple[Question, Scores]]) -> dict[str, Estimate]:
    s = [sc for _, sc in items]
    metrics = {
        "correct": _rate(x.correct for x in s),
        "numeric_accuracy": _rate(x.numeric_correct for x in s),
        "citation_precision": _mean(x.citation_precision for x in s),
        "faithfulness": _rate(x.faithful for x in s),
        "abstention_precision": _rate(x.abstain_correct for x in s if x.abstained),
        "abstention_recall": _rate(
            x.abstained for q, x in items if isinstance(q.expected, AbstainExpected)
        ),
        # answered vs right-when-answered: abstaining more can't raise "correct", only these
        "coverage": _rate(
            not x.abstained for q, x in items if not isinstance(q.expected, AbstainExpected)
        ),
        "accuracy_when_answered": _rate(
            x.correct
            for q, x in items
            if not isinstance(q.expected, AbstainExpected) and not x.abstained
        ),
        "leak_rate": _rate(x.leak for x in s),
        "hit@5": _rate(None if x.hit_at_5 is None else x.hit_at_5 == 1.0 for x in s),
        "hit@10": _rate(None if x.hit_at_10 is None else x.hit_at_10 == 1.0 for x in s),
        "mrr": _mean(x.mrr for x in s),
        "evidence_recall@10": _mean(x.recall_at_10 for x in s),
    }
    return {k: v for k, v in metrics.items() if v is not None}


def _failed(q: Question) -> Scores:
    """A question whose run errored: the user got no answer, so it is wrong (and unanswered)."""
    numeric = isinstance(q.expected, NumericExpected)
    return Scores(
        correct=False,
        numeric_correct=False if numeric else None,
        citation_precision=None,
        faithful=None,
        abstained=True,
        abstain_correct=False,
        leak=None,
        hit_at_5=None,
        hit_at_10=None,
        mrr=None,
    )


def aggregate(
    scores: dict[str, Scores], questions: list[Question], errors: Iterable[str] = ()
) -> Summary:
    failed = set(errors)
    scores = {**{q.id: _failed(q) for q in questions if q.id in failed}, **scores}
    items = [(q, scores[q.id]) for q in questions if q.id in scores]
    types = sorted({q.type for q, _ in items})
    return Summary(
        overall=_summarise(items),
        by_type={t: _summarise([(q, s) for q, s in items if q.type == t]) for t in types},
    )
