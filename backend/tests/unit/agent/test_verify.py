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


# --- Task 6: correct answers the verifier removed (dev failures of run f5badb84) ---


class ContradictingNli:
    """Every passage reads as a contradiction once its numbers are masked."""

    def scores(self, pairs: list[tuple[str, str]]) -> list[NliScores]:
        return [NliScores(0.05, 0.9) for _ in pairs]


def check(claim: Claim, evidence: list[Evidence], names: frozenset[str] = frozenset()) -> bool:
    res = verify_answer(
        answer(claim), {e.id: e for e in evidence}, ContradictingNli(), names=names
    ).answer
    return bool(res.claims) and res.claims[0].verified


def eps_fact() -> Evidence:
    ref = FactRefModel(
        fact_id=UUID(int=2),
        concept="EarningsPerShareDiluted",
        company_cik="0001163165",
        period_end=date(2023, 12, 31),
        value=Decimal("9.06"),
        unit="USD/shares",
        filing_accession="a",
        metric="eps_diluted",
        fiscal_year=2023,
    )
    return Evidence(id="E1", ref=ref, text="COP eps_diluted 9.06", source_kind="fact")


def test_a_passage_without_the_figure_cannot_contradict_a_fact() -> None:
    # 6 dev lookups: the XBRL fact matched, an extra cited passage "contradicted" it
    f, p = eps_fact(), chunk("Dividends declared per share fell in 2023.")
    text = "ConocoPhillips reported diluted earnings per share of $9.06 for fiscal year 2023."
    assert check(Claim(text=text, kind="numeric", citations=[f.ref, p.ref]), [f, p])


def test_a_passage_with_the_figure_is_still_checked_even_beside_a_fact() -> None:
    f, p = eps_fact(), chunk("Diluted earnings per share were $9.06 and $9.50.")
    for text in (
        "ConocoPhillips reported diluted earnings per share of $9.06 for fiscal year 2023.",
        "Diluted earnings per share rose to $9.06 in fiscal year 2023.",
    ):
        assert not check(Claim(text=text, kind="numeric", citations=[f.ref, p.ref]), [f, p]), text
    wrong = "ConocoPhillips reported diluted earnings per share of $9.06 for fiscal year 2022."
    assert not check(Claim(text=wrong, kind="numeric", citations=[f.ref]), [f])


def test_digits_in_a_known_company_name_are_not_figures() -> None:
    calc = CalcRef(
        expr="(E1 - E2) / E2 * 100", inputs={"E1": "E1", "E2": "E2"}, result=Decimal("-36.366")
    )
    ev = Evidence(id="E3", ref=calc, text="= -36.366", source_kind="calc")
    c = Claim(
        text="Phillips 66's net income decreased by 36.37% in FY2023 compared to FY2022.",
        kind="numeric",
        citations=[calc],
    )
    assert check(c, [ev], names=frozenset({"Phillips 66"}))
    assert not check(c, [ev])  # an unknown name isn't guessed
    other = Claim(
        text="Net income decreased by 36.37% on 66 stores in FY2023.",
        kind="numeric",
        citations=[calc],
    )
    assert not check(other, [ev], names=frozenset({"Phillips 66"}))


def test_a_ratio_calculation_supports_the_same_figure_in_percent() -> None:
    # calculation-130: sqrt(E2/E1) - 1 = -0.10032 is -10.03%
    def run_calc(expr: str, result: str, text: str) -> bool:
        ref = CalcRef(expr=expr, inputs={"E1": "E1", "E2": "E2"}, result=Decimal(result))
        ev = Evidence(id="E3", ref=ref, text=result, source_kind="calc")
        return check(Claim(text=text, kind="numeric", citations=[ref]), [ev])

    assert run_calc("sqrt(E2/E1) - 1", "-0.10032", "The CAGR from FY2022 to FY2024 was -10.03%.")
    assert run_calc("E1 / E2", "0.2482", "The operating margin was 24.82%.")
    # already in percent: 0.2482 is 0.25%, never 24.82%
    assert not run_calc("E1 / E2 * 100", "0.2482", "The operating margin was 24.82%.")
    assert not run_calc("E1 - E2", "0.2482", "The gap was 24.82%.")  # no division: not a ratio
    assert not run_calc("E1 / E2", "0.2482", "The figure was $24.82.")  # percent only


class SentenceNli:
    """Contradiction when the premise window holds the marker; neutral otherwise."""

    def __init__(self, marker: str) -> None:
        self.marker = marker

    def scores(self, pairs: list[tuple[str, str]]) -> list[NliScores]:
        return [NliScores(0.01, 0.95 if self.marker in p else 0.02) for p, _ in pairs]


PASSAGE = (
    "We developed principles on hiring. They guide every team. We have many offices. "
    "During 2022, we invested approximately $200 million in employee learning. "
    "It covered training. Our branches moved. Parking was reduced."
)


def test_only_the_sentences_with_the_figure_can_contradict_it() -> None:
    # narrative-016: a 0.987 contradiction from an unrelated sentence removed a verbatim figure
    p = chunk(PASSAGE)
    c = Claim(
        text="The bank invested approximately $200 million in employee learning during 2022.",
        kind="numeric",
        citations=[p.ref],
    )
    ev = {p.id: p}
    kept = verify_answer(answer(c), ev, SentenceNli("hiring")).answer
    assert kept.claims and kept.claims[0].verified
    assert verify_answer(answer(c), ev, SentenceNli("employee learning")).answer.abstained


def test_a_table_figure_is_found_at_the_tables_scale() -> None:
    t = chunk("(scale: millions; USD)\n| Net sales | 391,035 |\n| Other | 12 |\n| Parking | 7 |")
    c = Claim(text="Net sales were $391,035 million.", kind="numeric", citations=[t.ref])
    assert verify_answer(answer(c), {t.id: t}, SentenceNli("Net sales")).answer.abstained
    kept = verify_answer(answer(c), {t.id: t}, SentenceNli("Parking")).answer
    assert kept.claims and kept.claims[0].verified


def test_the_length_of_a_reporting_period_is_not_a_figure() -> None:
    # lookup-082: "(13 weeks ended …)" made every sentence with a 13 a possible contradiction
    from filing_analyst.agent.verify import claim_numbers

    text = "Net income for Q2 FY2024 (13 weeks ended August 2, 2024) was $374.2 million."
    assert [n.value for n in claim_numbers(text)] == [Decimal("374200000.0")]
    assert Decimal(13) in [n.value for n in claim_numbers("It opened 13 stores over 13 weeks.")]
