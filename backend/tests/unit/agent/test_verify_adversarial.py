"""Claims whose digits match the evidence but whose meaning doesn't (roadmap M9 9.1).

Each case states a number that appears in the cited evidence; the verifier must still remove it
when the metric, period, unit, scale or direction disagrees, and keep it when they agree.
"""

from datetime import date
from decimal import Decimal
from uuid import uuid4

from filing_analyst.agent.nli import NliScores
from filing_analyst.agent.state import Evidence
from filing_analyst.agent.verify import verify_answer
from filing_analyst.answers.schema import Answer, CalcRef, ChunkRef, Claim, FactRefModel

APPLE = "0000320193"


class NoNli:
    def scores(self, pairs: list[tuple[str, str]]) -> list[NliScores]:
        return [NliScores(0.1, 0.1) for _ in pairs]


def fact(
    value: str,
    metric: str | None = "revenue",
    year: int | None = 2024,
    unit: str = "USD",
    cik: str = APPLE,
) -> Evidence:
    ref = FactRefModel(
        fact_id=uuid4(),
        concept="Revenues",
        company_cik=cik,
        period_end=date(year or 2024, 9, 28),
        value=Decimal(value),
        unit=unit,
        filing_accession="a",
        metric=metric,
        fiscal_year=year,
        fiscal_period="FY" if year else None,
    )
    return Evidence(f"F{uuid4().hex[:6]}", ref, f"{metric} {value} {unit}", "fact")


def calc(result: str) -> Evidence:
    ref = CalcRef(expr="(E2 - E1) / E1 * 100", inputs={}, result=Decimal(result))
    return Evidence(f"C{uuid4().hex[:6]}", ref, f"= {result}", "calc")


def chunk(text: str) -> Evidence:
    ref = ChunkRef(
        chunk_id=uuid4(),
        document_id=uuid4(),
        char_start=0,
        char_end=len(text),
        source_kind="filing",
    )
    return Evidence(f"K{uuid4().hex[:6]}", ref, text, "filing")


def kept(text: str, *evidence: Evidence) -> bool:
    claim = Claim(text=text, kind="numeric", citations=[e.ref for e in evidence])
    draft = Answer(answer_markdown="", claims=[claim], confidence=0.5, abstained=False)
    res = verify_answer(draft, {e.id: e for e in evidence}, NoNli())
    return bool(res.answer.claims) and res.answer.claims[0].verified


REV_2024 = "391035000000"


def test_wrong_metric_removed() -> None:
    assert not kept("Net income was $391.0 billion.", fact(REV_2024))


def test_right_metric_verified() -> None:
    assert kept("Net sales were $391.0 billion.", fact(REV_2024))


def test_wrong_year_removed() -> None:
    assert not kept("FY2023 revenue was $391.0 billion.", fact(REV_2024))


def test_unsupported_direction_removed() -> None:
    assert not kept("Revenue fell to $391.0 billion.", fact(REV_2024))


def test_supported_direction_by_calc_verified() -> None:
    assert kept("Revenue rose 2.0% to $391.0 billion.", calc("2.02"), fact(REV_2024))


def test_direction_contradicted_by_calc_removed() -> None:
    assert not kept("Revenue fell 2.0% to $391.0 billion.", calc("2.02"), fact(REV_2024))


def test_supported_direction_by_two_facts_verified() -> None:
    older = fact("383285000000", year=2023)
    assert kept("Revenue rose from $383.3 billion to $391.0 billion.", older, fact(REV_2024))


def test_direction_across_companies_is_not_evidence() -> None:
    other = fact("383285000000", year=2023, cik="0000789019")
    assert not kept("Revenue rose from $383.3 billion to $391.0 billion.", other, fact(REV_2024))


def test_wrong_unit_removed() -> None:
    eps = fact("6.08", metric="eps_diluted", unit="USD/shares")
    assert not kept("Diluted EPS was 6.08%.", eps)
    assert kept("Diluted EPS was $6.08 per share.", eps)


def test_scale_from_table_header() -> None:
    table = "(in millions, except per share) Net sales 391,035 383,285"
    assert kept("Net sales were $391.0 billion.", chunk(table))
    assert not kept("Net sales were $391.0 million.", chunk(table))


def test_no_header_no_rescale() -> None:
    assert not kept("Net sales were $391.0 billion.", chunk("Net sales 391,035 383,285"))


def test_old_fact_without_metric_still_verifies() -> None:
    assert kept("Revenue was $391.0 billion.", fact(REV_2024, metric=None, year=None))


def test_one_unsupported_number_removes_claim() -> None:
    assert not kept("Revenue was $391.0B and net income $93.7B.", fact(REV_2024))


# --- "answers the question" (roadmap M9 9.5) ---------------------------------------------------

MARGIN_Q = "What was Apple's operating margin in fiscal 2024?"


def run_q(question: str, final: int | None, *claims: tuple[str, list[Evidence]]) -> Answer:
    draft = Answer(
        answer_markdown="",
        claims=[Claim(text=t, kind="numeric", citations=[e.ref for e in ev]) for t, ev in claims],
        confidence=0.5,
        abstained=False,
        final_claim=final,
    )
    evidence = {e.id: e for _, ev in claims for e in ev}
    return verify_answer(draft, evidence, NoNli(), question=question).answer


def test_margin_question_with_only_inputs_is_partial() -> None:
    op = fact("123216000000", metric="operating_income")
    a = run_q(MARGIN_Q, 0, ("Operating income was $123.2 billion.", [op]))
    assert a.partial and a.confidence <= 0.5 and not a.abstained


def test_margin_question_with_verified_calc_not_partial() -> None:
    margin = Evidence(
        "C1", CalcRef(expr="E1 / E2 * 100", inputs={}, result=Decimal("31.5")), "= 31.5", "calc"
    )
    a = run_q(MARGIN_Q, 0, ("Apple's operating margin was 31.5%.", [margin]))
    assert not a.partial and a.final_claim == 0


def test_final_claim_index_remapped_after_removal() -> None:
    rev = fact(REV_2024)
    a = run_q(
        "What was Apple's revenue in fiscal 2024?",
        1,
        ("Net income was $391.0 billion.", [rev]),  # removed: wrong metric
        ("Revenue was $391.0 billion.", [rev]),
    )
    assert len(a.claims) == 1 and a.final_claim == 0


def test_final_claim_removed_means_none() -> None:
    rev = fact(REV_2024)
    a = run_q(
        "What was Apple's revenue in fiscal 2024?",
        0,
        ("Net income was $391.0 billion.", [rev]),
        ("Revenue was $391.0 billion.", [rev]),
    )
    assert a.final_claim is None


def test_lookup_question_never_partial() -> None:
    rev = fact(REV_2024)
    a = run_q(
        "What was Apple's revenue in fiscal 2024?", None, ("Revenue was $391.0 billion.", [rev])
    )
    assert not a.partial


def test_asks_for_computation() -> None:
    from filing_analyst.answers.semantics import asks_for_computation

    for q in (
        MARGIN_Q,
        "By what percentage did NVIDIA's revenue grow from fiscal 2023 to 2024?",
        "Which had higher revenue in 2024, Apple or NVIDIA, and by how much?",
        "What was Microsoft's free cash flow in fiscal 2023?",
        "What is Amazon's revenue CAGR over 2022-2024?",
    ):
        assert asks_for_computation(q), q
    for q in ("What was Apple's revenue in fiscal 2024?", "What risks does Apple describe?"):
        assert not asks_for_computation(q), q


# --- final review fixes ------------------------------------------------------------------------


def rendered_table() -> str:
    from filing_analyst.ingest.tables import Cell, ParsedTable, TableRow, render_table

    row = TableRow("Total net sales", [Cell("391,035", Decimal(391035)), Cell("383,285", None)])
    t = ParsedTable(
        caption="CONSOLIDATED STATEMENTS OF OPERATIONS",
        header=[["2024", "2023"]],
        rows=[row],
        scale=10**6,
        unit="USD",
        plain_text="",
    )
    return render_table(t)


def test_scale_from_rendered_table_header() -> None:
    # real table chunks carry "(scale: millions; USD)", the ingest renderer's header
    table = chunk(rendered_table())
    assert kept("Apple's total net sales were $391.0 billion in fiscal 2024.", table)
    assert not kept("Apple's total net sales were $391.0 million in fiscal 2024.", table)


def test_eps_phrasings_name_eps_not_net_income() -> None:
    eps = fact("6.08", metric="eps_diluted", unit="USD/shares")
    ni = fact("93736000000", metric="net_income")
    assert kept(
        "Net income was $93.7 billion, or $6.08 per diluted share, in fiscal 2024.", ni, eps
    )
    assert kept("Net income per diluted share was $6.08 in fiscal 2024.", eps)


def test_non_change_words_are_not_directions() -> None:
    from filing_analyst.answers.semantics import direction

    assert direction("Revenue from customer contracts was $391.0 billion.") is None
    assert direction("The amount falls within the range.") is None
    assert direction("Margins contracted in 2024.") == "down"


def test_dates_are_not_claim_numbers() -> None:
    from filing_analyst.agent.verify import claim_numbers

    nums = claim_numbers(
        "For the fiscal year ended September 28, 2024, revenue was $391.0 billion."
    )
    assert [n.value for n in nums] == [Decimal("391.0e9")]
    assert claim_numbers("As of Dec. 31, 2024, assets were $5 billion.")[0].value == Decimal("5e9")
    assert kept(
        "For the fiscal year ended September 28, 2024, revenue was $391.0 billion.", fact(REV_2024)
    )
