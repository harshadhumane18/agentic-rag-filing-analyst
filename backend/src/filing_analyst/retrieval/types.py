"""Retrieval contracts (roadmap §2): query + filters in, scored chunks out; stage toggles."""

from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, field_validator

from filing_analyst.answers.schema import ChunkRef


@dataclass(frozen=True)
class Filters:
    tickers: frozenset[str] = frozenset()
    fiscal_years: frozenset[int] = frozenset()
    fiscal_periods: frozenset[str] = frozenset()
    forms: frozenset[str] = frozenset()
    section_keys: frozenset[str] = frozenset()
    include_notes: bool = True

    def merged_over(self, other: "Filters") -> "Filters":
        """Self's non-empty fields win (explicit filters override extracted ones)."""
        merged = {
            f.name: getattr(self, f.name) or getattr(other, f.name)
            for f in fields(self)
            if f.name != "include_notes"
        }
        return Filters(**merged, include_notes=self.include_notes)


@dataclass(frozen=True)
class RetrievalQuery:
    text: str
    filters: Filters = field(default_factory=Filters)
    k: int = 8


@dataclass(frozen=True)
class RetrievedChunk:
    ref: ChunkRef
    text: str
    score: float
    stage_scores: dict[str, float] = field(default_factory=dict)


class RetrievalConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    strategy: Literal["fixed", "section", "section_tables"] = "section_tables"
    keyword: bool = True
    vector: bool = True
    fusion_k: int = 60
    candidates: int = 30
    rerank: bool = True
    rerank_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    rerank_max_chars: int = 1000  # cross-encoder cost grows with passage length
    rewrite: Literal["off", "rules", "llm"] = "rules"
    auto_filters: bool = True

    @field_validator("rewrite", mode="before")
    @classmethod
    def _yaml_off(cls, v: Any) -> Any:
        return "off" if v is False else v  # YAML parses a bare `off` as false

    def config_dict(self) -> dict[str, Any]:
        return self.model_dump()


def load_retrieval_config(path: Path) -> RetrievalConfig:
    return RetrievalConfig.model_validate(yaml.safe_load(path.read_text()) or {})
