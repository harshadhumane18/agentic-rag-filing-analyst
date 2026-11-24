from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

from filing_analyst.agent.nli import NliScores
from filing_analyst.agent.state import Evidence
from filing_analyst.agent.verify import NOTE_FLAG, verify_answer
from filing_analyst.answers.schema import Answer, CalcRef, ChunkRef, Claim, FactRefModel


class FakeNli:
    def __init__(self, supported: set[str]) -> None:
        self.supported = supported

    def scores(self, pairs: list[tuple[str, str]]) -> list[NliScores]:
        return [NliScores(0.9 if h in self.supported else 0.1, 0.05) for _, h in pairs]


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
        def scores(self, pairs: list[tuple[str, str]]) -> list[NliScores]:
            return [
                NliScores(0.95 if "App Store" in p and len(p) < 300 else 0.01, 0.0)
                for p, _ in pairs
            ]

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


class ScriptedNli:
    """Scores by (premise substring, hypothesis substring) rules; first match wins."""

    def __init__(self, rules: list[tuple[str, str, NliScores]]) -> None:
        self.rules = rules

    def scores(self, pairs: list[tuple[str, str]]) -> list[NliScores]:
        def one(p: str, h: str) -> NliScores:
            return next((s for ps, hs, s in self.rules if ps in p and hs in h), NliScores(0.1, 0.1))

        return [one(p, h) for p, h in pairs]


def test_contradiction_beats_entailment_removed() -> None:
    src = chunk("Services net sales increased due to App Store revenue.")
    claim = Claim(text="Services grew on App Store revenue.", kind="textual", citations=[src.ref])
    nli = ScriptedNli([("Services", "Services", NliScores(0.6, 0.8))])
    res = verify_answer(answer(claim), {src.id: src}, nli)
    assert res.answer.abstained and res.removed == [claim.text]


def test_masked_direction_contradiction_removes_numeric_chunk_claim() -> None:
    # "increased" elsewhere satisfies the lexical direction rule; only NLI sees the conflict
    src = chunk("(in millions) Net sales declined to 391,035 in 2024 while services increased.")
    claim = Claim(text="Net sales rose to $391.0 billion.", kind="numeric", citations=[src.ref])
    # only the masked pair is scripted: the number itself must not be what the model sees
    nli = ScriptedNli([("declined to X", "rose to X", NliScores(0.05, 0.9))])
    res = verify_answer(answer(claim), {src.id: src}, nli)
    assert res.removed == [claim.text]


def test_verified_chunk_citation_narrowed_to_window() -> None:
    text = (
        "The Company designs smartphones. Revenue is recognized at delivery. "
        "Services net sales grew on App Store revenue. Other matters were immaterial."
    )
    src = chunk(text)
    claim = Claim(text="Services grew on App Store revenue.", kind="textual", citations=[src.ref])
    nli = ScriptedNli([("App Store", "Services grew", NliScores(0.9, 0.0))])
    res = verify_answer(answer(claim), {src.id: src}, nli)
    (ref,) = res.answer.claims[0].citations
    assert isinstance(ref, ChunkRef)
    marked = text[ref.char_start : ref.char_end]
    assert "App Store" in marked and len(marked) < len(text)
    assert (
        marked == text[text.index("Revenue is") : text.index(" Other")]
        or marked == text[text.index("Services net") : len(text)]
    )


def test_render_answer_sources_survive_narrowed_span() -> None:
    from filing_analyst.agent.nodes import render_answer

    text = "Intro sentence here. Services net sales grew on App Store revenue. Closing words."
    src = chunk(text)
    claim = Claim(text="Services grew on App Store revenue.", kind="textual", citations=[src.ref])
    nli = ScriptedNli([("App Store", "Services grew", NliScores(0.9, 0.0))])
    res = verify_answer(answer(claim), {src.id: src}, nli)
    assert res.answer.claims[0].citations[0] != src.ref  # narrowed
    md = render_answer(res.answer, [src]).answer_markdown
    assert "[1] SEC filing passage" in md


def decline_calc() -> tuple[CalcRef, Evidence]:
    # Cisco revenue FY2023 -> FY2024 (calculation-010): the sandbox returns a negative change
    calc = CalcRef(
        expr="(E2 - E1) / E1 * 100",
        inputs={"E1": "E1", "E2": "E2"},
        result=Decimal("-5.605459840696164777711498649"),
    )
    return calc, Evidence(
        id="E3", ref=calc, text="(E2 - E1) / E1 * 100 = -5.6054", source_kind="calc"
    )


def test_a_decline_written_as_a_magnitude_matches_a_negative_calculation() -> None:
    calc, ev = decline_calc()
    for text in (
        "Cisco's total revenue decreased by approximately 5.61% from fiscal 2023 to fiscal 2024.",
        "Walmart's net income shrank by approximately 5.61% in FY2023 compared to FY2022.",
    ):
        claim = Claim(text=text, kind="numeric", citations=[calc])
        assert run(answer(claim), [ev]).answer.claims[0].verified, text


def test_a_decline_written_with_a_minus_sign_matches_a_negative_calculation() -> None:
    calc, ev = decline_calc()
    for text in (
        "Cisco's total revenue changed by -5.61% (a decrease) from fiscal 2023 to fiscal 2024.",
        "Cisco's total revenue changed by -5.605459840696164777711498649% from fiscal 2023 to "
        "fiscal 2024.",
    ):
        claim = Claim(text=text, kind="numeric", citations=[calc])
        assert run(answer(claim), [ev]).answer.claims[0].verified, text


def test_the_wrong_direction_or_sign_is_still_removed() -> None:
    calc, ev = decline_calc()
    grew = Claim(
        text="Cisco's total revenue grew 5.61% in fiscal 2024.", kind="numeric", citations=[calc]
    )
    assert run(answer(grew), [ev]).answer.abstained
    up = CalcRef(
        expr="(E2 - E1) / E1 * 100", inputs={"E1": "E1", "E2": "E2"}, result=Decimal("5.61")
    )
    up_ev = Evidence(id="E3", ref=up, text="(E2 - E1) / E1 * 100 = 5.61", source_kind="calc")
    fell = Claim(text="Cisco's total revenue decreased by 5.61%.", kind="numeric", citations=[up])
    assert run(answer(fell), [up_ev]).answer.abstained
