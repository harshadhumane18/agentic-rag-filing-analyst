"""Natural-language inference for textual claim verification (spec 9). OnnxNli: Task 2."""

from typing import Protocol


class NliModel(Protocol):
    def entailment(self, premise: str, hypothesis: str) -> float:
        """Probability that `premise` entails `hypothesis`."""
        ...
