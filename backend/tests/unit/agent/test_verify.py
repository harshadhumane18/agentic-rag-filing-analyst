from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

from filing_analyst.agent.state import Evidence
from filing_analyst.agent.verify import NOTE_FLAG, verify_answer
from filing_analyst.answers.schema import Answer, CalcRef, ChunkRef, Claim, FactRefModel


class FakeNli:
    def __init__(self, supported: set[str]) -> None:
        self.supported = supported

    def entailment(self, premise: str, hypothesis: str) -> float:
        return 0.9 if hypothesis in self.supported else 0.1


def chunk(text: str, kind: str = "filing") -> Evidence:
    ref = ChunkRef(
        chunk_id=uuid4(), document_id=uuid4(), char_start=0, char_end=len(text), source_kind=kind
    )  # type: ignore[arg-type]
    return Evidence(id=f"E{abs(hash(text)) % 1000}", ref=ref, text=text, source_kind=kind)  # type: ignore[arg-type]


def fact(value: str, unit: str = "USD") -> Evidence:
    ref = FactRefModel(
        fact_id=UUID(int=1),
        concept="Revenues",
        company_cik="0000320193",
        period_end=date(2024, 9, 28),
        value=Decimal(value),
        unit=unit,
        filing_accession="a",
        metric="revenue",
        fiscal_year=2024,
    )
    return Evidence(id="F1", ref=ref, text=f"Revenues = {value} {unit}", source_kind="fact")


def answer(*claims: Claim) -> Answer:
    return Answer(answer_markdown="draft", claims=list(claims), confidence=0.5, abstained=False)


def run(draft: Answer, evidence: list[Evidence], supported: set[str] = frozenset()):  # type: ignore[no-untyped-def,assignment]
    return verify_answer(draft, {e.id: e for e in evidence}, FakeNli(set(supported)))


def test_fact_matched_numeric_claim_verified() -> None:
    f = fact("391035000000")
    res = run(
        answer(
            Claim(
                text="Apple's FY2024 revenue was $391.0 billion.", kind="numeric", citations=[f.ref]
            )
        ),
        [f],
    )
    (c,) = res.answer.claims
    assert c.verified and not res.removed and not res.answer.abstained


def test_scaled_table_number_verified_and_years_ignored() -> None:
    t = chunk("Total net sales | 391,035 | 383,285 | 394,328  (in millions)")
    claim = Claim(
        text="Total net sales were $391,035 million in fiscal 2024.",
        kind="numeric",
        citations=[t.ref],
    )
    assert run(answer(claim), [t]).answer.claims[0].verified


def test_calc_result_verifies_percentage() -> None:
    calc = CalcRef(expr="(a-b)/b*100", inputs={"a": "F1", "b": "F2"}, result=Decimal("2.0220"))
    ev = Evidence(id="C1", ref=calc, text="(a-b)/b*100 = 2.0220", source_kind="calc")
    claim = Claim(text="Revenue grew 2.02% year over year.", kind="numeric", citations=[calc])
    assert run(answer(claim), [ev]).answer.claims[0].verified


def test_fabricated_number_removed_and_all_removed_abstains() -> None:
    f = fact("391035000000")
    claim = Claim(text="Revenue was $500 billion.", kind="numeric", citations=[f.ref])
    res = run(answer(claim), [f])
    assert res.removed == [claim.text] and res.answer.abstained


def test_note_only_figure_is_flagged_not_verified() -> None:
    note = chunk("Our model assumes services gross margin above 74%.", kind="team_note")
    filing = chunk("Services gross margin percentage was 70.8%.")
    claim = Claim(
        text="The team assumes a services margin of 74%.",
        kind="numeric",
        citations=[note.ref, filing.ref],
    )
    res = run(answer(claim), [note, filing])
    (c,) = res.answer.claims
    assert (
        not c.verified and c.unverified_note == NOTE_FLAG and res.unverified_notes == [claim.text]
    )
    assert not res.answer.abstained


def test_textual_claims_kept_only_when_entailed() -> None:
    src = chunk(
        "Services net sales increased due to higher advertising, cloud and App Store revenue."
    )
    good = Claim(
        text="Services growth came from App Store revenue.", kind="textual", citations=[src.ref]
    )
    bad = Claim(text="Services revenue declined.", kind="textual", citations=[src.ref])
    uncited = Claim(text="Apple is the best company.", kind="textual", citations=[])
    res = run(answer(good, bad, uncited), [src], {good.text})
    assert [c.text for c in res.answer.claims] == [good.text] and res.answer.claims[0].verified
    assert res.removed == [bad.text, uncited.text]


def test_textual_claims_are_checked_against_sentence_windows_not_whole_passages() -> None:
    class SentenceLevelNli:  # like a real NLI cross-encoder: long premises dilute entailment
        def entailment(self, premise: str, hypothesis: str) -> float:
            return 0.95 if "App Store" in premise and len(premise) < 300 else 0.01

    filler = " ".join(f"Unrelated sentence number {i} about other matters." for i in range(12))
    src = chunk(f"{filler} Services net sales grew due to higher App Store revenue. {filler}")
    claim = Claim(
        text="Services grew because of App Store revenue.", kind="textual", citations=[src.ref]
    )
    res = verify_answer(answer(claim), {src.id: src}, SentenceLevelNli())
    assert res.answer.claims and res.answer.claims[0].verified


def test_form_and_period_tokens_are_not_claim_numbers() -> None:
    from filing_analyst.agent.verify import claim_numbers

    nums = claim_numbers(
        "Apple's 10-K reports Q3 FY2024 revenue of $391.0 billion (Item 7, Note 2)."
    )
    assert [(n.value, n.unit) for n in nums] == [(Decimal("391.0e9"), "USD")]
    assert claim_numbers("In fiscal 2024 revenue grew") == []


def test_correct_claim_with_form_token_verified() -> None:
    f = fact("391035000000")
    res = run(
        answer(
            Claim(
                text="Apple's 10-K reports FY2024 revenue of $391.0 billion.",
                kind="numeric",
                citations=[f.ref],
            )
        ),
        [f],
    )
    assert [c.verified for c in res.answer.claims] == [True]
