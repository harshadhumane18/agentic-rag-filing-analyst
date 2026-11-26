"""Claim verification before anything reaches the user (spec 9).

Numeric claims: every figure must match a cited XBRL fact, a sandboxed calculation, or a number
in a cited filing chunk (tables are in thousands/millions, so chunk numbers are tried at those
scales), within the eval tolerances. A figure supported only by a team note is kept but flagged,
never verified. Textual claims: the cited passages must entail the claim (local NLI). Claims
that fail are removed; if nothing remains the answer abstains.
"""

import re
from dataclasses import dataclass
from decimal import Decimal

from filing_analyst.agent.nli import NliModel, NliScores
from filing_analyst.agent.state import Evidence
from filing_analyst.answers.numbers import ParsedNumber, _close, extract_numbers, mask_numbers
from filing_analyst.answers.schema import (
    Answer,
    CalcRef,
    ChunkRef,
    Claim,
    EvidenceRef,
    FactRefModel,
)
from filing_analyst.answers.semantics import (
    Direction,
    asks_for_computation,
    direction,
    directions,
    metrics_named,
    table_scales,
    years_named,
)

NOTE_FLAG = "per team note, not verified"
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
WINDOW = 2  # sentences per premise: NLI models are trained on sentence pairs
CONTRADICTION_MIN = 0.5  # masked-number check: only a clear contradiction removes a figure


PARTIAL_CONFIDENCE = 0.5


@dataclass(frozen=True)
class VerifyResult:
    answer: Answer
    removed: list[str]
    unverified_notes: list[str]


def _key(ref: EvidenceRef) -> tuple[str, str]:
    if isinstance(ref, ChunkRef):
        return ("chunk", str(ref.chunk_id))
    if isinstance(ref, FactRefModel):
        return ("fact", str(ref.fact_id))
    return ("calc", f"{ref.expr}={ref.result}")


# Identifiers that contain digits but assert nothing: forms, quarters, fiscal years, items.
_FORM_PERIOD = re.compile(
    r"\b(?:10-[KQ](?:/A)?|8-K|20-F|S-1|DEF\s?14A|Q[1-4]|H[12]|FY\s?'?\d{2,4}"
    r"|(?:Item|Note|Part)\s+\d+[A-Z]?)\b"
    # the length of a reporting period ("13 weeks ended", "9 months ended")
    r"|\b\d{1,2}[\s-]+(?:weeks?|months?)\s+ended\b"
    # the day in a date ("September 28, 2024", "Dec. 31, 2024"); the year is ignored below
    r"|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}(?=,?\s+\d{4})",
    re.I,
)


def claim_numbers(text: str, names: frozenset[str] = frozenset()) -> list[ParsedNumber]:
    """Figures the claim asserts; form/period tokens, bare years ("fiscal 2024") and digits inside
    a known company name ("Phillips 66") aren't."""
    for name in sorted(names, key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", " ", text, flags=re.I)
    return [
        n
        for n in extract_numbers(_FORM_PERIOD.sub(" ", text))
        if not (n.unit is None and n.value == n.value.to_integral() and 1900 <= n.value <= 2100)
    ]


@dataclass(frozen=True)
class _Candidate:
    value: Decimal
    units: frozenset[str | None] | None  # claim units it can support; None = any (calculations)
    fact: FactRefModel | None = None
    calc: bool = False


# XBRL unit -> claim units it supports ("$6.08" and "6.08 per share" are both per-share prose)
_FACT_UNITS: dict[str, frozenset[str | None]] = {
    "USD": frozenset({"USD", None}),
    "USD/shares": frozenset({"USD/share", "USD", None}),
    "shares": frozenset({"USD", None}),  # "15.2 billion shares" parses with a scale, no currency
    "pure": frozenset({"percent", "ratio", None}),
}


def _chunk_units(unit: str | None) -> frozenset[str | None]:
    if unit is None:
        return frozenset({"USD", "USD/share", "percent", "ratio", None})
    if unit in ("USD", "USD/share"):
        return frozenset({"USD", "USD/share", None})
    return frozenset({unit, None})


def _candidates(ev: Evidence) -> list[_Candidate]:
    if isinstance(ev.ref, FactRefModel):
        units = _FACT_UNITS.get(ev.ref.unit, frozenset({ev.ref.unit, None}))
        return [_Candidate(ev.ref.value, units, ev.ref)]
    if isinstance(ev.ref, CalcRef):
        out = [_Candidate(ev.ref.result, None, calc=True)]
        if "/" in ev.ref.expr and "100" not in ev.ref.expr:  # a ratio, stated as a percent
            out.append(_Candidate(ev.ref.result * 100, frozenset({"percent"}), calc=True))
        return out
    return [
        _Candidate(n.value * s, _chunk_units(n.unit))
        for n in extract_numbers(ev.text)
        for s in table_scales(ev.text)
    ]


def _supports(
    n: ParsedNumber, c: _Candidate, metrics: set[str], years: set[int], down: bool = False
) -> bool:
    if c.units is not None and n.unit not in c.units:
        return False
    # "decreased by 5.61%" states a negative calculated change by its size; the direction word
    # itself is checked against the evidence separately (_direction_supported)
    magnitude = down and c.calc and c.value < 0 < n.value
    if not _close(-c.value if magnitude else c.value, n.value, n.unit or "USD"):
        return False
    f = c.fact
    if f is not None and f.metric is not None and metrics and f.metric not in metrics:
        return False
    wrong_year = (
        f is not None and f.fiscal_year is not None and years and f.fiscal_year not in years
    )
    return not wrong_year


def _direction_supported(want: Direction, cited: list[Evidence]) -> bool:
    """A change word needs evidence of that change: a difference computed in the sandbox, the
    same company's metric in two periods, or a passage that says so."""
    sign = {"up": 1, "down": -1}[want]
    facts = [e.ref for e in cited if isinstance(e.ref, FactRefModel) and e.ref.metric]
    for e in cited:
        if isinstance(e.ref, CalcRef) and "-" in e.ref.expr and e.ref.result * sign > 0:
            return True
        if isinstance(e.ref, ChunkRef) and want in directions(e.text):
            return True
    for a in facts:
        for b in facts:
            same = a.metric == b.metric and a.company_cik == b.company_cik
            if same and a.period_end < b.period_end and (b.value - a.value) * sign > 0:
                return True
    return False


def _numeric_status(
    claim: Claim, cited: list[Evidence], names: frozenset[str] = frozenset()
) -> str:
    numbers = claim_numbers(claim.text, names)
    if not numbers:
        return "removed"
    metrics, years = metrics_named(claim.text), years_named(claim.text)
    sec = [c for e in cited if e.source_kind != "team_note" for c in _candidates(e)]
    note = [c for e in cited if e.source_kind == "team_note" for c in _candidates(e)]

    want = direction(claim.text)

    def ok(n: ParsedNumber, pool: list[_Candidate]) -> bool:
        return any(_supports(n, c, metrics, years, down=want == "down") for c in pool)

    if want is not None and not _direction_supported(want, cited):
        return "removed"
    if all(ok(n, sec) for n in numbers):
        return "verified"
    if all(ok(n, sec) or ok(n, note) for n in numbers):
        return "note"
    return "removed"


def _windows(text: str) -> list[tuple[int, int]]:
    """Overlapping 2-sentence windows as (start, end) offsets into `text`: a whole passage dilutes
    a sentence-pair NLI model (measured: 0.003-0.14 on whole passages vs 0.95-0.98 on the
    supporting window). Offsets let the citation point at the window that supported the claim."""
    spans, pos = [], 0
    for sep in [*_SENTENCE.finditer(text), None]:
        stop = sep.start() if sep else len(text)
        seg = text[pos:stop]
        if len(seg.strip()) > 2:
            lead = len(seg) - len(seg.lstrip())
            spans.append((pos + lead, pos + len(seg.rstrip())))
        pos = sep.end() if sep else pos
    if len(spans) <= WINDOW:
        return [(0, len(text))]
    return [(spans[i][0], spans[i + WINDOW - 1][1]) for i in range(len(spans) - WINDOW + 1)]


@dataclass(frozen=True)
class _Best:
    scores: NliScores
    evidence: Evidence
    span: tuple[int, int]


def _best_window(nli: NliModel, cited: list[Evidence], claim: str) -> _Best | None:
    """The passage window that most entails the claim (one batched model call)."""
    cands = [(e, w) for e in cited if not isinstance(e.ref, CalcRef) for w in _windows(e.text)]
    if not cands:
        return None
    scores = nli.scores([(e.text[a:b], claim) for e, (a, b) in cands])
    i = max(range(len(cands)), key=lambda k: scores[k].entailment)
    return _Best(scores[i], cands[i][0], cands[i][1])


def support_scores(nli: NliModel, passage: str, claim: str) -> NliScores:
    """How well one passage supports a claim, exactly as verification judges it (best window);
    used to calibrate the threshold."""
    windows = _windows(passage)
    scores = nli.scores([(passage[a:b], claim) for a, b in windows])
    return max(scores, key=lambda sc: sc.entailment)


def _contradicted_masked(
    nli: NliModel, cited: list[Evidence], claim: str, names: frozenset[str] = frozenset()
) -> bool:
    """Numbers masked on both sides, so the model judges only the words around them ("rose to X"
    against "declined to X"). A clear contradiction that nothing entails as strongly removes.
    Only windows that show one of the claim's figures are judged: the small NLI model reads
    unrelated sentences of the same passage as contradictions (0.97-0.996 measured)."""
    numbers = claim_numbers(claim, names)

    def shows(window: str, scales: tuple[Decimal, ...]) -> bool:
        return any(
            _close(x.value * s, n.value, n.unit or "USD")
            for x in extract_numbers(window)
            for s in scales
            for n in numbers
        )

    hypothesis = mask_numbers(claim)
    pairs = [
        (mask_numbers(e.text[a:b]), hypothesis)
        for e in cited
        if isinstance(e.ref, ChunkRef)
        for a, b in _windows(e.text)
        if shows(e.text[a:b], table_scales(e.text))
    ]
    if not pairs:
        return False
    scores = nli.scores(pairs)
    worst = max(s.contradiction for s in scores)
    return worst > CONTRADICTION_MIN and worst > max(s.entailment for s in scores)


def _narrowed(claim: Claim, best: _Best) -> Claim:
    """Point the supporting citation at its window (document offsets) when the chunk text is a
    verbatim slice of the document; table chunks are rendered, so they keep the whole span."""
    ref = best.evidence.ref
    if not isinstance(ref, ChunkRef) or len(best.evidence.text) != ref.char_end - ref.char_start:
        return claim
    a, b = best.span
    narrow = ref.model_copy(
        update={"char_start": ref.char_start + a, "char_end": ref.char_start + b}
    )
    cites = [narrow if _key(r) == _key(ref) else r for r in claim.citations]
    return claim.model_copy(update={"citations": cites})


def _partial(question: str | None, claims: list[Claim], final: int | None) -> bool:
    """A computation was asked for (margin, growth, difference) and the answer states figures,
    but no verified claim gives that computed value: the figures are only its inputs."""
    if question is None or not asks_for_computation(question):
        return False
    if not any(c.kind == "numeric" for c in claims):
        return False  # a narrative answer ("how did services grow?") isn't a computation
    if final is None:
        return True
    return not any(isinstance(r, CalcRef) for r in claims[final].citations)


def verify_answer(
    draft: Answer,
    evidence: dict[str, Evidence],
    nli: NliModel,
    threshold: float = 0.5,
    question: str | None = None,
    names: frozenset[str] = frozenset(),
) -> VerifyResult:
    by_key = {_key(e.ref): e for e in evidence.values()}
    kept: list[Claim] = []
    removed: list[str] = []
    notes: list[str] = []
    final: int | None = None
    for index, claim in enumerate(draft.claims):
        cited = [by_key[_key(r)] for r in claim.citations if _key(r) in by_key]
        if not cited:
            removed.append(claim.text)
            continue
        if claim.kind == "numeric":
            status = _numeric_status(claim, cited, names)
            if status != "removed" and _contradicted_masked(nli, cited, claim.text, names):
                status = "removed"
        else:
            best = _best_window(nli, cited, claim.text)
            sc = best.scores if best else NliScores(0.0, 0.0)
            supported = sc.entailment >= threshold and sc.entailment > sc.contradiction
            status = "verified" if supported else "removed"
            if status == "verified" and best is not None:
                claim = _narrowed(claim, best)
        if status != "removed" and index == draft.final_claim:
            final = len(kept)
        if status == "verified":
            kept.append(claim.model_copy(update={"verified": True, "unverified_note": None}))
        elif status == "note":
            kept.append(claim.model_copy(update={"verified": False, "unverified_note": NOTE_FLAG}))
            notes.append(claim.text)
        else:
            removed.append(claim.text)
    if not kept:
        return VerifyResult(Answer.abstain("insufficient verified evidence"), removed, notes)
    verified = sum(c.verified for c in kept)
    confidence = round(verified / max(len(draft.claims), 1), 2)
    partial = _partial(question, kept, final)
    if partial:
        confidence = min(confidence, PARTIAL_CONFIDENCE)
    update = {"claims": kept, "confidence": confidence, "final_claim": final, "partial": partial}
    return VerifyResult(draft.model_copy(update=update), removed, notes)
