import json
from collections import Counter
from typing import Any

from filing_analyst.evals.gen_narrative import SectionSample, build_narrative, passes_leakage
from filing_analyst.llm.types import ChatResponse

EXCERPT = (
    "Services net sales increased primarily due to higher advertising, cloud and App Store revenue. "
    "Gross margin percentage for Services was 73.9% in 2024. The Company faces intense competition."
)


def sample(i: int, sector: str, kind: str = "single") -> SectionSample:
    return SectionSample(
        ticker=f"T{i}",
        name=f"Co{i}",
        sector=sector,
        accession=f"acc-{i}",
        section_key="7",
        fiscal_year=2024,
        excerpt=EXCERPT,
        kind=kind,
        prior=None if kind == "single" else ("acc-p", 2023, "Old text about competition."),
    )


GOOD = {
    "question": "What drove the increase in services net sales?",
    "reference_answer": "Higher advertising, cloud and App Store revenue.",
    "key_points": ["advertising", "cloud", "App Store"],
    "quote": "Services net sales increased primarily due to higher advertising, cloud and App Store revenue.",
}


class ScriptedLlm:
    def __init__(self, drafts: list[dict[str, Any]], answerable: list[bool] | None = None) -> None:
        self.drafts, self.answerable, self.calls = list(drafts), list(answerable or []), []

    async def chat(self, req: Any, **kw: Any) -> ChatResponse:
        self.calls.append(kw["role"])
        if kw["role"] == "judge":
            ok = self.answerable.pop(0) if self.answerable else True
            body = {"answerable": ok}
        else:
            body = self.drafts.pop(0) if self.drafts else GOOD
        assert kw["data_class"].value == "public"
        return ChatResponse(
            content=json.dumps(body),
            tool_calls=[],
            finish_reason="stop",
            usage=None,
            provider="f",
            model="m",
            latency_ms=1,
        )


def test_leakage_filter() -> None:
    assert passes_leakage(GOOD["question"], GOOD["reference_answer"], GOOD["key_points"])
    assert not passes_leakage(
        "Why did services sales rise due to advertising, cloud and App Store revenue?",
        GOOD["reference_answer"],
        GOOD["key_points"],
    )
    assert not passes_leakage("Was the services margin 73.9% in 2024?", "It was 73.9%.", ["73.9%"])


async def test_filters_reject_leaky_and_unanswerable_drafts() -> None:
    leaky = GOOD | {
        "question": "Did advertising, cloud and App Store revenue drive services growth?"
    }
    ungrounded = GOOD | {"quote": "This sentence is not in the excerpt."}
    llm = ScriptedLlm([leaky, ungrounded, GOOD, GOOD], answerable=[False, True])
    qs = await build_narrative(
        llm, [sample(i, "big_tech") for i in range(4)], target=1, per_sector=1
    )  # type: ignore[arg-type]
    assert len(qs) == 1 and qs[0].question == GOOD["question"]
    assert qs[0].evidence[0].quote == GOOD["quote"]  # type: ignore[union-attr]
    assert llm.calls == ["reasoning", "reasoning", "reasoning", "judge", "reasoning", "judge"]


async def test_sector_balance_and_draft_cap() -> None:
    samples = [sample(i, s) for s in ("big_tech", "banks", "retail", "energy") for i in range(5)]
    qs = await build_narrative(ScriptedLlm([]), samples, target=8, per_sector=2)  # type: ignore[arg-type]
    assert len(qs) == 8 and Counter(q.meta["sector"] for q in qs) == {
        s: 2 for s in ("big_tech", "banks", "retail", "energy")
    }
    assert [q.id for q in qs] == [f"narrative-{i:03d}" for i in range(1, 9)]
    capped = await build_narrative(
        ScriptedLlm([GOOD | {"quote": "nope"}] * 100),
        samples,
        target=8,  # type: ignore[arg-type]
        per_sector=2,
        max_drafts=5,
    )
    assert capped == []


async def test_change_questions_carry_both_sections() -> None:
    qs = await build_narrative(
        ScriptedLlm([]), [sample(1, "banks", kind="change")], target=1, per_sector=1
    )  # type: ignore[arg-type]
    assert [e.accession for e in qs[0].evidence] == ["acc-1", "acc-p"]  # type: ignore[union-attr]
    assert qs[0].meta["kind"] == "change"


async def test_invalid_json_from_provider_rejects_only_that_draft() -> None:
    from filing_analyst.llm.errors import ErrorKind, ProviderError

    class FlakyLlm(ScriptedLlm):
        async def chat(self, req: Any, **kw: Any) -> ChatResponse:
            if not self.calls:
                self.calls.append(kw["role"])
                raise ProviderError(
                    "groq", ErrorKind.BAD_REQUEST, 400, detail="json_validate_failed"
                )
            return await super().chat(req, **kw)

    samples = [sample(i, s) for s in ("big_tech", "banks", "retail", "energy") for i in range(2)]
    qs = await build_narrative(FlakyLlm([]), samples, target=4, per_sector=1)  # type: ignore[arg-type]
    assert len(qs) == 4


async def test_smoke_narrative_one_per_sector_with_reserved_ids() -> None:
    from filing_analyst.evals.gen_narrative import build_smoke_narrative

    samples = [sample(i, s) for s in ("big_tech", "banks", "retail") for i in range(2)]
    qs = await build_smoke_narrative(ScriptedLlm([]), samples)  # type: ignore[arg-type]
    assert [q.id for q in qs] == ["narrative-901", "narrative-902", "narrative-903"]
    assert sorted(q.meta["sector"] for q in qs) == ["banks", "big_tech", "retail"]


async def test_long_verbatim_quotes_and_unicode_dashes_are_accepted() -> None:
    long_sentence = (
        "Services net sales increased " + "due to higher demand across regions " * 7 + "."
    )
    excerpt = f"Intro. {long_sentence} Non‑breaking hyphen text here."
    draft = GOOD | {"quote": long_sentence.strip()}
    smp = sample(0, "big_tech").__class__(**{**sample(0, "big_tech").__dict__, "excerpt": excerpt})
    assert 200 < len(long_sentence) <= 400
    assert await build_narrative(ScriptedLlm([draft]), [smp], target=1, per_sector=1)  # type: ignore[arg-type]
    hyphen = GOOD | {"quote": "Non-breaking hyphen text here."}
    assert await build_narrative(ScriptedLlm([hyphen]), [smp], target=1, per_sector=1)  # type: ignore[arg-type]


async def test_glued_key_points_are_split() -> None:
    glued = GOOD | {"key_points": ['advertising","cloud","App Store']}
    (q,) = await build_narrative(
        ScriptedLlm([glued]), [sample(0, "big_tech")], target=1, per_sector=1
    )  # type: ignore[arg-type]
    assert q.expected.key_points == ["advertising", "cloud", "App Store"]  # type: ignore[union-attr]
