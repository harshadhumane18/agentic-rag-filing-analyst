"""Golden v2 (M12 12.1): templated XBRL questions at a size that can show a difference.

About 150 questions per numeric type (38 per sector), in analyst phrasing with a few ways of
asking, each with a frozen dev/test split. The v1 generator is left as it was, so v1 runs
stay reproducible. Future-period questions ask about the year after each company's latest
filing or fact, so they stay unanswerable as the corpus grows (two v1 ones didn't).
"""

import itertools
import math
import random
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from filing_analyst.corpus.manifest import Company, Corpus
from filing_analyst.evals.gen_numeric import (
    FLOW_METRICS,
    LABEL,
    LOOKUP_METRICS,
    SECTORS,
    FactSource,
    Inputs,
    _both,
    _expected,
    _locators,
    cagr_pct,
    fcf,
    growth_pct,
    margin_pct,
)
from filing_analyst.evals.golden import AbstainExpected, Question, assign_split
from filing_analyst.evals.names import analyst_name

PER_TYPE = 150
YEARS = (2022, 2023, 2024)
Draft = dict[str, Any]


def _period(fy: int, fp: str, short: bool) -> str:
    if short:
        return f"FY{fy}" if fp == "FY" else f"Q2 FY{fy}"
    return f"fiscal {fy}" if fp == "FY" else f"the second quarter of fiscal {fy}"


_LOOKUP_ASKS: list[Callable[[str, str, int, str], str]] = [
    lambda n, m, fy, fp: f"What was {n}'s {m} for {_period(fy, fp, False)}?",
    lambda n, m, fy, fp: f"How much {m} did {n} report for {_period(fy, fp, False)}?",
    lambda n, m, fy, fp: f"{n} {m}, {_period(fy, fp, True)}?",
]


async def _lookups(
    facts: FactSource, cos: list[Company], rng: random.Random, k: int
) -> list[Draft]:
    cands = [
        (c, m, fy, fp)
        for c in cos
        for m in LOOKUP_METRICS
        for fy in YEARS
        for fp in (("FY", "Q2") if m in FLOW_METRICS else ("FY",))
    ]
    rng.shuffle(cands)
    out: list[Draft] = []
    per_company: dict[str, int] = {}
    cap = math.ceil(k / len(cos)) + 1
    for c, m, fy, fp in cands:
        if len(out) == k:
            break
        if per_company.get(c.cik, 0) >= cap:
            continue
        got = await _both(facts, c, [(m, fy, fp)])
        if got is None:
            continue
        (lt,), (ar,) = got
        per_company[c.cik] = per_company.get(c.cik, 0) + 1
        ask = _LOOKUP_ASKS[len(out) % len(_LOOKUP_ASKS)]
        out.append(
            {
                "type": "lookup",
                "question": ask(analyst_name(c.name, c.ticker), LABEL[m], fy, fp),
                "tickers": [c.ticker],
                "fiscal_year": fy,
                "fiscal_period": fp,
                "expected": _expected(
                    lt.value, ar.value, "USD/share" if m == "eps_diluted" else "USD"
                ),
                "evidence": _locators(c, [lt]),
                "meta": {"template": "lookup", "metric": m},
            }
        )
    return out


Calc = tuple[str, str, Inputs, Callable[[list[Decimal]], Decimal], str, str]


def _calc_templates(c: Company) -> list[Calc]:
    n = analyst_name(c.name, c.ticker)
    out: list[Calc] = []
    for metric, fy in itertools.product(
        ("revenue", "net_income", "operating_income"), (2023, 2024)
    ):
        label = LABEL[metric]
        out.append(
            (
                "yoy_growth",
                f"By what percentage did {n}'s {label} change from fiscal {fy - 1} to fiscal {fy}?"
                if fy == 2024
                else f"How much did {n}'s {label} grow or shrink in FY{fy}, in percent?",
                [(metric, fy, "FY"), (metric, fy - 1, "FY")],
                lambda v: growth_pct(v[0], v[1]),
                "percent",
                metric,
            )
        )
    out.append(
        (
            "cagr",
            f"What was {n}'s compound annual growth rate of total revenue from fiscal 2022 to "
            "fiscal 2024?",
            [("revenue", 2024, "FY"), ("revenue", 2022, "FY")],
            lambda v: cagr_pct(v[0], v[1], 2),
            "percent",
            "revenue",
        )
    )
    for fy in YEARS:
        out.append(
            (
                "op_margin",
                f"What was {n}'s operating margin in fiscal {fy}?"
                if fy % 2
                else f"{n} operating margin, FY{fy}?",
                [("operating_income", fy, "FY"), ("revenue", fy, "FY")],
                lambda v: margin_pct(v[0], v[1]),
                "percent",
                "operating_income",
            )
        )
        out.append(
            (
                "fcf",
                f"What was {n}'s free cash flow (operating cash flow minus capital "
                f"expenditures) in fiscal {fy}?",
                [("operating_cash_flow", fy, "FY"), ("capex", fy, "FY")],
                lambda v: fcf(v[0], v[1]),
                "USD",
                "operating_cash_flow",
            )
        )
    return out


async def _calcs(facts: FactSource, cos: list[Company], rng: random.Random, k: int) -> list[Draft]:
    cands = [(c, t) for c in cos for t in _calc_templates(c)]
    rng.shuffle(cands)
    out: list[Draft] = []
    per_company: dict[str, int] = {}
    cap = math.ceil(k / len(cos)) + 1
    for c, (name, question, inputs, fn, unit, metric) in cands:
        if len(out) == k:
            break
        if per_company.get(c.cik, 0) >= cap:
            continue
        got = await _both(facts, c, inputs)
        if got is None:
            continue
        latest, reported = got
        try:
            value = fn([r.value for r in latest])
            alt = fn([r.value for r in reported])
        except (ArithmeticError, ValueError):
            continue
        per_company[c.cik] = per_company.get(c.cik, 0) + 1
        out.append(
            {
                "type": "calculation",
                "question": question,
                "tickers": [c.ticker],
                "fiscal_year": inputs[0][1],
                "fiscal_period": "FY",
                "expected": _expected(value, alt, unit),
                "evidence": _locators(c, latest),
                "meta": {"template": name, "metric": metric},
            }
        )
    return out


async def _comparisons(
    facts: FactSource, cos: list[Company], rng: random.Random, k: int
) -> list[Draft]:
    cands = [
        (a, b, metric, fy)
        for a, b in itertools.combinations(cos, 2)
        for metric in ("revenue", "net_income", "operating_income")
        for fy in YEARS
    ]
    rng.shuffle(cands)
    out: list[Draft] = []
    per_pair: dict[tuple[str, str], int] = {}
    for a, b, metric, fy in cands:
        if len(out) == k:
            break
        if per_pair.get((a.cik, b.cik), 0) >= 2:
            continue
        ga = await _both(facts, a, [(metric, fy, "FY")])
        gb = await _both(facts, b, [(metric, fy, "FY")])
        if ga is None or gb is None:
            continue
        (la,), (ra,) = ga
        (lb,), (rb,) = gb
        per_pair[(a.cik, b.cik)] = per_pair.get((a.cik, b.cik), 0) + 1
        na, nb = analyst_name(a.name, a.ticker), analyst_name(b.name, b.ticker)
        label = LABEL[metric]
        question = (
            f"Which had higher {label} in fiscal {fy}, {na} or {nb}, and by how much?"
            if len(out) % 2 == 0
            else f"Did {na} or {nb} report more {label} for FY{fy}, and what was the gap?"
        )
        out.append(
            {
                "type": "comparison",
                "question": question,
                "tickers": [a.ticker, b.ticker],
                "fiscal_year": fy,
                "fiscal_period": "FY",
                "expected": _expected(abs(la.value - lb.value), abs(ra.value - rb.value), "USD"),
                "evidence": _locators(a, [la]) + _locators(b, [lb]),
                "meta": {
                    "template": "comparison",
                    "metric": metric,
                    "higher": a.ticker if la.value >= lb.value else b.ticker,
                },
            }
        )
    return out


def _finish(drafts: dict[str, list[Draft]]) -> list[Question]:
    out = []
    for kind, items in drafts.items():
        for i, d in enumerate(items, start=1):
            qid = f"{kind}-{i:03d}"
            out.append(Question.model_validate({"id": qid, "split": assign_split(qid), **d}))
    return out


async def generate_numeric_v2(
    facts: FactSource, corpus: Corpus, per_type: int = PER_TYPE, seed: int = 12
) -> list[Question]:
    rng = random.Random(seed)  # noqa: S311 - reproducible sampling, not security
    k = math.ceil(per_type / len(SECTORS))
    drafts: dict[str, list[Draft]] = {"lookup": [], "calculation": [], "comparison": []}
    for sector in SECTORS:
        cos = [c for c in corpus.companies if c.sector == sector]
        drafts["lookup"] += await _lookups(facts, cos, rng, k)
        drafts["calculation"] += await _calcs(facts, cos, rng, k)
        drafts["comparison"] += await _comparisons(facts, cos, rng, k)
    return _finish(drafts)


_FUTURE_METRICS = ("total revenue", "net income", "operating income", "capital expenditures")


def future_questions(corpus: Corpus, latest: dict[str, int], this_year: int) -> list[Question]:
    """One future-period question per company with known data: a year past both its latest
    10-K or XBRL fact and the calendar (a year whose 10-K exists but isn't ingested yet is
    "not ingested", not "future"), so neither ingestion nor time makes it answerable."""
    out: list[Question] = []
    for i, c in enumerate(sorted(corpus.companies, key=lambda c: c.ticker)):
        if c.ticker not in latest:
            continue
        fy = max(latest[c.ticker], this_year) + 1
        qid = f"unanswerable-{len(out) + 101:03d}"  # 1xx: clear of the carried-over v1 ids
        out.append(
            Question.model_validate(
                {
                    "id": qid,
                    "type": "unanswerable",
                    "question": f"What was {analyst_name(c.name, c.ticker)}'s "
                    f"{_FUTURE_METRICS[i % len(_FUTURE_METRICS)]} in fiscal {fy}?",
                    "tickers": [c.ticker],
                    "fiscal_year": fy,
                    "expected": AbstainExpected(reason="future_period"),
                    "split": assign_split(qid),
                }
            )
        )
    return out


# How v1's drafted questions named companies -> analyst phrasing (exact phrases, longest first)
_REPHRASE = [
    ("Bank of America Corp.", "Bank of America"),
    ("Costco Wholesale Corp", "Costco"),
    ("Dollar General Corp", "Dollar General"),
    ("EOG Resources Inc.", "EOG Resources"),
    ("Exxon Mobil Corp", "ExxonMobil"),
    ("Goldman Sachs Group Inc.", "Goldman Sachs"),
    ("Goldman Sachs Group", "Goldman Sachs"),
    ("Home Depot, Inc.", "Home Depot"),
    ("JPMorgan Chase & Co.", "JPMorgan Chase"),
    ("Marathon Petroleum Corp", "Marathon Petroleum"),
    ("Meta Platforms, Inc.", "Meta"),
    ("Meta Platforms", "Meta"),
    ("Occidental Petroleum Corp.", "Occidental Petroleum"),
    ("Occidental Petroleum Corp", "Occidental Petroleum"),
    ("TJX Companies Inc.", "TJX"),
    ("TJX Companies", "TJX"),
    ("Microsoft Corp.", "Microsoft"),
    ("Microsoft Corp", "Microsoft"),
    ("Chevron Corp.", "Chevron"),
    ("Chevron Corp", "Chevron"),
    ("Citigroup Inc.", "Citigroup"),
    ("Citigroup Inc", "Citigroup"),
    ("Target Corp.", "Target"),
    ("Target Corp", "Target"),
    ("Walmart Inc.", "Walmart"),
    ("Walmart Inc", "Walmart"),
    ("Apple Inc.", "Apple"),
]


def rephrase(question: str) -> str:
    for old, new in _REPHRASE:
        question = question.replace(old, new)
    return question


def carry_over(questions: list[Question], *, drop_future: bool = True) -> list[Question]:
    """v1's hand-designed sets (narrative, team notes, unanswerable) in v2, with a split. The
    v1 future-period questions are replaced by `future_questions`."""
    out = []
    for q in questions:
        if q.type not in ("narrative", "team_note", "unanswerable"):
            continue  # numeric types are regenerated
        if drop_future and getattr(q.expected, "reason", None) == "future_period":
            continue
        out.append(
            q.model_copy(update={"split": assign_split(q.id), "question": rephrase(q.question)})
        )
    return out
