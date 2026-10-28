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

from filing_analyst.agent.nli import NliModel
from filing_analyst.agent.state import Evidence
from filing_analyst.answers.numbers import ParsedNumber, _close, extract_numbers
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
    direction,
    directions,
    metrics_named,
    table_scales,
    years_named,
)

NOTE_FLAG = "per team note, not verified"
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
WINDOW = 2  # sentences per premise: NLI models are trained on sentence pairs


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
    r"|(?:Item|Note|Part)\s+\d+[A-Z]?)\b",
    re.I,
)


def claim_numbers(text: str) -> list[ParsedNumber]:
    """Figures the claim asserts; form/period tokens and bare years ("fiscal 2024") aren't."""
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
        return [_Candidate(ev.ref.result, None)]
    return [
        _Candidate(n.value * s, _chunk_units(n.unit))
        for n in extract_numbers(ev.text)
        for s in table_scales(ev.text)
    ]


def _supports(n: ParsedNumber, c: _Candidate, metrics: set[str], years: set[int]) -> bool:
    if c.units is not None and n.unit not in c.units:
        return False
    if not _close(c.value, n.value, n.unit or "USD"):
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


def _numeric_status(claim: Claim, cited: list[Evidence]) -> str:
    numbers = claim_numbers(claim.text)
    if not numbers:
        return "removed"
    metrics, years = metrics_named(claim.text), years_named(claim.text)
    sec = [c for e in cited if e.source_kind != "team_note" for c in _candidates(e)]
    note = [c for e in cited if e.source_kind == "team_note" for c in _candidates(e)]

    def ok(n: ParsedNumber, pool: list[_Candidate]) -> bool:
        return any(_supports(n, c, metrics, years) for c in pool)

    want = direction(claim.text)
    if want is not None and not _direction_supported(want, cited):
        return "removed"
    if all(ok(n, sec) for n in numbers):
        return "verified"
    if all(ok(n, sec) or ok(n, note) for n in numbers):
        return "note"
    return "removed"


def _windows(text: str) -> list[str]:
    """Overlapping 2-sentence windows: a whole passage dilutes a sentence-pair NLI model
    (measured: 0.003-0.14 on whole passages vs 0.95-0.98 on the supporting window)."""
    sents = [s.strip() for s in _SENTENCE.split(text) if len(s.strip()) > 2]
    if len(sents) <= WINDOW:
        return [text]
    return [" ".join(sents[i : i + WINDOW]) for i in range(len(sents) - WINDOW + 1)]


def _entailed(nli: NliModel, cited: list[Evidence], claim: str) -> float:
    return max(nli.entailment(w, claim) for e in cited for w in _windows(e.text))


def verify_answer(
    draft: Answer, evidence: dict[str, Evidence], nli: NliModel, threshold: float = 0.5
) -> VerifyResult:
    by_key = {_key(e.ref): e for e in evidence.values()}
    kept: list[Claim] = []
    removed: list[str] = []
    notes: list[str] = []
    for claim in draft.claims:
        cited = [by_key[_key(r)] for r in claim.citations if _key(r) in by_key]
        if not cited:
            removed.append(claim.text)
            continue
        if claim.kind == "numeric":
            status = _numeric_status(claim, cited)
        else:
            entailed = _entailed(nli, cited, claim.text) >= threshold
            status = "verified" if entailed else "removed"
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
    return VerifyResult(
        draft.model_copy(update={"claims": kept, "confidence": confidence}), removed, notes
    )
