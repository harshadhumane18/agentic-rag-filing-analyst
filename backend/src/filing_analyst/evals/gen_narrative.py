"""Narrative golden questions: LLM-drafted from filing sections, auto-filtered, then frozen.

Filters (all must pass): no answer leakage into the question; a verbatim grounding quote from
the excerpt; an independent judge confirms the question is answerable from the excerpt alone.
'change' questions compare the same section across consecutive fiscal years.
"""

import json
import random
import re
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.corpus.manifest import Corpus
from filing_analyst.db.tenant import tenant_session
from filing_analyst.evals.golden import Question, SectionLocator, TextExpected
from filing_analyst.llm.errors import ErrorKind, ProviderError
from filing_analyst.llm.protocols import ChatClient
from filing_analyst.llm.types import ChatRequest, DataClass, Message

SECTORS = ("big_tech", "banks", "retail", "energy")
EXCERPT_CHARS = 5_000
# Filing sentences run long; the prompt asks for <=200 chars, but a verbatim sentence up to 400
# is still a precise locator (38 of 66 rejections in the first run were 203-255 chars).
MAX_QUOTE_CHARS = 400
_DASHES = str.maketrans(
    {c: "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2212"}
    | {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u00a0": " "}
)
_WS = re.compile(r"\s+")
_NUMBER = re.compile(r"\d[\d,.]*%?")
_YEAR = re.compile(r"^(19|20)\d\d$")

DRAFT_SYSTEM = (
    "You write evaluation questions for a financial research assistant. From the excerpt of an "
    "SEC filing, write ONE question an analyst would ask that the excerpt answers. Return JSON "
    '{"question": str, "reference_answer": str, "key_points": [1-5 short phrases from the '
    'excerpt], "quote": a verbatim sentence (<=200 chars) copied from the excerpt that supports '
    "the answer}. The question must NOT contain the answer, its numbers or its key phrases. "
    "Name the company and fiscal year in the question."
)
CHANGE_SYSTEM = DRAFT_SYSTEM + (
    " Two excerpts of the same section from consecutive fiscal years are given; ask what CHANGED "
    "between them. The quote may come from either excerpt."
)
ANSWERABLE_SYSTEM = (
    "Decide if the question can be answered using ONLY the excerpt(s). Return JSON "
    '{"answerable": bool}.'
)


@dataclass(frozen=True)
class SectionSample:
    ticker: str
    name: str
    sector: str
    accession: str
    section_key: str
    fiscal_year: int
    excerpt: str
    kind: Literal["single", "change"] = "single"
    prior: tuple[str, int, str] | None = None  # (accession, fiscal_year, excerpt)


def _tokens(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9%.]+", s.lower()) if len(w) > 3}


def passes_leakage(question: str, reference: str, key_points: list[str]) -> bool:
    kp = set().union(*(_tokens(k) for k in key_points)) if key_points else set()
    if kp and len(kp & _tokens(question)) / len(kp) >= 0.4:
        return False
    numbers = {n.rstrip(".,") for n in _NUMBER.findall(reference)} - {""}
    numbers = {n for n in numbers if not _YEAR.match(n)}
    return not any(n in question for n in numbers)


def _norm(s: str) -> str:
    """Whitespace and typographic dashes/quotes normalised, for verbatim-quote checks."""
    return _WS.sub(" ", s.translate(_DASHES)).strip()


async def _json(client: ChatClient, system: str, user: str, role: str) -> dict[str, Any] | None:
    req = ChatRequest(
        messages=[Message(role="system", content=system), Message(role="user", content=user)],
        response_format="json_object",
        max_tokens=600,
        reasoning_effort="low",
    )
    try:
        resp = await client.chat(req, role=role, data_class=DataClass.PUBLIC)
    except ProviderError as exc:
        # Groq validates JSON mode server-side: a malformed draft is a rejected draft, not an
        # outage. Anything else (rate limits, all providers down) still stops the run.
        if exc.kind is ErrorKind.BAD_REQUEST and exc.detail == "json_validate_failed":
            return None
        raise
    try:
        data = json.loads(resp.content or "")
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _user_prompt(s: SectionSample) -> str:
    head = f"Company: {s.name} ({s.ticker}) · section Item {s.section_key}"
    if s.kind == "change" and s.prior:
        return (
            f"{head}\n\nFiscal {s.prior[1]} excerpt:\n{s.prior[2]}\n\n"
            f"Fiscal {s.fiscal_year} excerpt:\n{s.excerpt}"
        )
    return f"{head} · fiscal {s.fiscal_year}\n\nExcerpt:\n{s.excerpt}"


async def _accept(client: ChatClient, s: SectionSample) -> dict[str, Any] | None:
    draft = await _json(
        client, CHANGE_SYSTEM if s.kind == "change" else DRAFT_SYSTEM, _user_prompt(s), "reasoning"
    )
    if not draft:
        return None
    try:
        question, reference = str(draft["question"]), str(draft["reference_answer"])
        # Models sometimes glue several points into one string ('a","b'): split them back.
        key_points = [
            part.strip(' "')
            for k in draft["key_points"]
            for part in str(k).split('","')
            if part.strip(' "')
        ][:5]
        quote = _norm(str(draft["quote"]))
    except (KeyError, TypeError):
        return None
    sources = [s.excerpt] + ([s.prior[2]] if s.prior else [])
    if not key_points or not quote or len(quote) > MAX_QUOTE_CHARS:
        return None
    if not passes_leakage(question, reference, key_points):
        return None
    if not any(quote in _norm(src) for src in sources):
        return None
    verdict = await _json(
        client, ANSWERABLE_SYSTEM, f"{_user_prompt(s)}\n\nQuestion: {question}", "judge"
    )
    if not verdict or verdict.get("answerable") is not True:
        return None
    return {"question": question, "reference": reference, "key_points": key_points, "quote": quote}


async def build_narrative(
    client: ChatClient,
    samples: list[SectionSample],
    *,
    target: int = 24,
    per_sector: int = 6,
    max_drafts: int = 80,
) -> list[Question]:
    queues = {sec: [s for s in samples if s.sector == sec] for sec in SECTORS}
    accepted: list[tuple[SectionSample, dict[str, Any]]] = []
    counts = dict.fromkeys(SECTORS, 0)
    drafts = 0
    while len(accepted) < target and drafts < max_drafts:
        progressed = False
        for sec in SECTORS:
            if counts[sec] >= per_sector or not queues[sec] or drafts >= max_drafts:
                continue
            if len(accepted) >= target:
                break
            sample = queues[sec].pop(0)
            drafts += 1
            progressed = True
            got = await _accept(client, sample)
            if got:
                accepted.append((sample, got))
                counts[sec] += 1
        if not progressed:
            break
    out = []
    for i, (s, d) in enumerate(accepted, start=1):
        in_current = d["quote"] in _norm(s.excerpt)
        evidence = [
            SectionLocator(
                accession=s.accession,
                section_key=s.section_key,
                quote=d["quote"] if in_current else None,
            )
        ]
        if s.prior:
            evidence.append(
                SectionLocator(
                    accession=s.prior[0],
                    section_key=s.section_key,
                    quote=None if in_current else d["quote"],
                )
            )
        out.append(
            Question.model_validate(
                {
                    "id": f"narrative-{i:03d}",
                    "type": "narrative",
                    "question": d["question"],
                    "tickers": [s.ticker],
                    "fiscal_year": s.fiscal_year,
                    "expected": TextExpected(
                        reference_answer=d["reference"], key_points=d["key_points"]
                    ),
                    "evidence": evidence,
                    "meta": {"sector": s.sector, "section": s.section_key, "kind": s.kind},
                }
            )
        )
    return out


SECTION_ROWS = text(
    "select c.ticker, c.name, c.sector, f.accession, f.fiscal_year, f.form, s.key, "
    "substr(d.text, s.char_start + 1, s.char_end - s.char_start) as body "
    "from sections s join documents d on d.id = s.document_id "
    "join filings f on f.accession = d.filing_accession join companies c on c.cik = f.cik "
    "where s.key = any(:keys) and s.char_end - s.char_start > 3000 and f.form in ('10-K', '10-Q')"
)


def _window(body: str, rng: random.Random) -> str:
    if len(body) <= EXCERPT_CHARS:
        return body
    start = rng.randrange(0, len(body) - EXCERPT_CHARS)
    para = body.find("\n\n", start)
    start = para + 2 if 0 <= para < start + 1000 else start
    return body[start : start + EXCERPT_CHARS]


async def sample_sections(
    sm: async_sessionmaker[AsyncSession],
    corpus: Corpus,
    seed: int = 7,
    per_sector: int = 20,
    *,
    only_accessions: frozenset[str] | None = None,
    change_pairs: bool = True,
) -> list[SectionSample]:
    """Draw section excerpts (single and change pairs) balanced across sectors. The smoke set
    restricts the pool to its fixture filings and skips change pairs (no prior-year filing)."""
    rng = random.Random(seed)  # noqa: S311 - reproducible sampling, not security
    async with tenant_session(sm, tenant_id=None, user_id=None) as s:
        rows = (await s.execute(SECTION_ROWS, {"keys": ["1A", "7", "1", "I-2"]})).all()
    by_key = {(r.ticker, r.key, r.fiscal_year, r.form): r for r in rows}
    out: list[SectionSample] = []
    for sector in SECTORS:
        pool = sorted(
            (
                r
                for r in rows
                if r.sector == sector
                and (only_accessions is None or r.accession in only_accessions)
            ),
            key=lambda r: (r.ticker, r.key, r.fiscal_year, r.accession),
        )
        rng.shuffle(pool)
        picked: list[SectionSample] = []
        for r in pool:
            if len(picked) >= per_sector:
                break
            prev = by_key.get((r.ticker, "1A", r.fiscal_year - 1, "10-K"))
            if (
                change_pairs
                and r.key == "1A"
                and r.form == "10-K"
                and prev is not None
                and len(picked) % 4 == 0
            ):
                picked.append(
                    SectionSample(
                        r.ticker,
                        r.name,
                        sector,
                        r.accession,
                        "1A",
                        r.fiscal_year,
                        _window(r.body, rng),
                        "change",
                        (prev.accession, prev.fiscal_year, _window(prev.body, rng)),
                    )
                )
            else:
                picked.append(
                    SectionSample(
                        r.ticker,
                        r.name,
                        sector,
                        r.accession,
                        r.key,
                        r.fiscal_year,
                        _window(r.body, rng),
                    )
                )
        out += picked
    return out


async def build_smoke_narrative(client: ChatClient, samples: list[SectionSample]) -> list[Question]:
    """One narrative question per sector present in `samples`, ids 9xx (reserved for the smoke
    set, clear of the generated 001-024)."""
    sectors = len({smp.sector for smp in samples})
    qs = await build_narrative(client, samples, target=sectors, per_sector=1, max_drafts=12)
    return [q.model_copy(update={"id": f"narrative-{900 + i}"}) for i, q in enumerate(qs, start=1)]
