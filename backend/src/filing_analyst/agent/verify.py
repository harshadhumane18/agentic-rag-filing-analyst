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

NOTE_FLAG = "per team note, not verified"
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
WINDOW = 2  # sentences per premise: NLI models are trained on sentence pairs
_TABLE_SCALES = (Decimal(1), Decimal(10**3), Decimal(10**6), Decimal(10**9))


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


def _candidates(ev: Evidence) -> list[Decimal]:
    if isinstance(ev.ref, FactRefModel):
        return [ev.ref.value]
    if isinstance(ev.ref, CalcRef):
        return [ev.ref.result]
    return [n.value * s for n in extract_numbers(ev.text) for s in _TABLE_SCALES]


def _matches(n: ParsedNumber, candidates: list[Decimal]) -> bool:
    unit = n.unit or "USD"
    return any(_close(c, n.value, unit) for c in candidates)


def _numeric_status(claim: Claim, cited: list[Evidence]) -> str:
    numbers = claim_numbers(claim.text)
    if not numbers:
        return "removed"
    sec = [c for e in cited if e.source_kind != "team_note" for c in _candidates(e)]
    note = [c for e in cited if e.source_kind == "team_note" for c in _candidates(e)]
    if all(_matches(n, sec) for n in numbers):
        return "verified"
    if all(_matches(n, sec) or _matches(n, note) for n in numbers):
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
