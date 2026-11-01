from uuid import uuid4

from filing_analyst.agent.outputs import DraftClaimOut, DraftOut
from filing_analyst.answers.schema import ChunkRef
from filing_analyst.evals.naive import to_answer
from filing_analyst.evals.pipeline import RetrievedChunk


def chunk() -> RetrievedChunk:
    ref = ChunkRef(
        chunk_id=uuid4(), document_id=uuid4(), char_start=0, char_end=1, source_kind="filing"
    )
    return RetrievedChunk(ref, "x", 1.0)


def test_numbered_citations_and_final_claim_survive() -> None:
    chunks = [chunk(), chunk()]
    out = DraftOut(
        claims=[
            DraftClaimOut(text="", kind="textual", citations=["1"]),  # dropped: empty
            DraftClaimOut(text="Revenue was $1.", kind="numeric", citations=["2", 9, "x"]),
        ],
        final_claim=1,
        leader="Apple",
    )
    a = to_answer(out, chunks)
    assert [c.citations for c in a.claims] == [[chunks[1].ref]]
    assert a.final_claim == 0 and a.leader == "Apple" and not a.abstained


def test_abstain_kept() -> None:
    a = to_answer(DraftOut(abstain=True, abstain_reason="no data"), [])
    assert a.abstained and a.abstain_reason == "no data"


def test_empty_strings_mean_none() -> None:
    out = DraftOut.model_validate({"abstain": False, "abstain_reason": "", "leader": " "})
    assert out.leader is None and out.abstain_reason is None


def test_schema_asks_for_claims_before_the_abstain_decision() -> None:
    """Constrained decoders write keys in schema order: deciding to abstain before drafting any
    claim made the 7B model abstain on evidence it had (M9 re-baseline: 14 -> 47 abstentions)."""
    order = list(DraftOut.model_json_schema()["properties"])
    assert order.index("claims") < order.index("abstain")
    assert order.index("final_claim") < order.index("abstain")
