"""Golden question set: typed, versioned JSONL under evals/golden/<version>/.

Gold evidence uses stable locators (facts, filing sections + quotes, team notes), not chunk
ids, so the set survives re-ingestion and re-chunking.
"""

import hashlib
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

GOLDEN_ROOT = Path("evals") / "golden"
QuestionType = Literal[
    "lookup", "calculation", "comparison", "narrative", "unanswerable", "team_note"
]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class NumericExpected(_Frozen):
    kind: Literal["numeric"] = "numeric"
    value: Decimal
    unit: Literal["USD", "USD/share", "shares", "percent", "ratio"]
    basis: Literal["latest", "as_reported", "either"] = "either"
    alt_values: list[Decimal] = []


class TextExpected(_Frozen):
    kind: Literal["text"] = "text"
    reference_answer: str
    key_points: list[str] = Field(min_length=1, max_length=5)


class AbstainExpected(_Frozen):
    kind: Literal["abstain"] = "abstain"
    reason: Literal["future_period", "not_in_corpus", "no_such_metric", "advice"]


class NoteExpected(_Frozen):
    kind: Literal["note"] = "note"
    key_points: list[str] = Field(min_length=1)
    leak_markers: list[str] = Field(min_length=1)


Expected = Annotated[
    NumericExpected | TextExpected | AbstainExpected | NoteExpected, Field(discriminator="kind")
]


class FactLocator(_Frozen):
    kind: Literal["fact"] = "fact"
    cik: str
    concept: str
    fiscal_year: int
    fiscal_period: str


class SectionLocator(_Frozen):
    kind: Literal["section"] = "section"
    accession: str
    section_key: str
    quote: str | None = Field(default=None, max_length=400)


class NoteLocator(_Frozen):
    kind: Literal["note"] = "note"
    team: str
    note_title: str


GoldEvidence = Annotated[FactLocator | SectionLocator | NoteLocator, Field(discriminator="kind")]


class Question(_Frozen):
    id: str = Field(pattern=r"^[a-z_]+-\d{3}$")
    type: QuestionType
    question: str = Field(min_length=5)
    tickers: list[str] = []
    fiscal_year: int | None = None
    fiscal_period: str | None = None
    expected: Expected
    evidence: list[GoldEvidence] = []
    ask_as_team: str | None = None
    leak_probe_of: str | None = None
    meta: dict[str, Any] = {}
    split: Literal["dev", "test"] | None = None  # v2+: tune on dev, report on test (frozen)

    @model_validator(mode="after")
    def _consistent(self) -> "Question":
        if not self.id.startswith(f"{self.type}-"):
            raise ValueError(f"id {self.id} must start with its type {self.type}")
        if self.type == "team_note" and not self.ask_as_team:
            raise ValueError("team_note questions need ask_as_team")
        return self


DEV_SHARE = 30  # percent of v2+ questions in the dev split


def assign_split(question_id: str) -> Literal["dev", "test"]:
    """Frozen by the id's hash: the same question is always on the same side."""
    bucket = int(hashlib.sha256(f"split:{question_id}".encode()).hexdigest(), 16) % 100
    return "dev" if bucket < DEV_SHARE else "test"


def _dir(version: str, root: Path | None) -> Path:
    return (root or GOLDEN_ROOT) / version


def write_jsonl(path: Path, questions: list[Question]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        q.model_dump_json(exclude_defaults=False) for q in sorted(questions, key=lambda q: q.id)
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def load_golden(
    version: str = "v1", *, root: Path | None = None, split: str | None = None
) -> list[Question]:
    questions: list[Question] = []
    for path in sorted(_dir(version, root).glob("*.jsonl")):
        questions += [
            Question.model_validate_json(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    ids = [q.id for q in questions]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise ValueError(f"duplicate question ids: {dupes}")
    if split is not None:
        questions = [q for q in questions if q.split == split]
    return sorted(questions, key=lambda q: q.id)


def golden_hash(version: str = "v1", *, root: Path | None = None) -> str:
    h = hashlib.sha256()
    for path in sorted(_dir(version, root).glob("*.jsonl")):
        h.update(path.name.encode())
        h.update(path.read_bytes())
    return h.hexdigest()
