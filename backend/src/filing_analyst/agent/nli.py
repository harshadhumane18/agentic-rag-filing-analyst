"""Natural-language inference for textual claim verification (spec 9, ADR-0010).

A small DeBERTa-v3 NLI cross-encoder run locally with ONNX: free, fast, private (no text
leaves the machine). Label order is read from the model's own config, never assumed.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np
import onnxruntime as ort  # type: ignore[import-untyped]
from huggingface_hub import hf_hub_download
from tokenizers import Tokenizer

DEFAULT_REPO = "Xenova/nli-deberta-v3-xsmall"
MAX_TOKENS = 512
BATCH = 16  # pairs per ONNX run


@dataclass(frozen=True)
class NliScores:
    entailment: float
    contradiction: float


class NliModel(Protocol):
    def scores(self, pairs: list[tuple[str, str]]) -> list[NliScores]:
        """Entailment and contradiction probabilities for each (premise, hypothesis) pair."""
        ...


class OnnxNli:
    def __init__(self, repo: str = DEFAULT_REPO, cache_dir: Path | None = None) -> None:
        self.repo = repo

        def fetch(name: str) -> str:
            return hf_hub_download(repo, name, cache_dir=str(cache_dir) if cache_dir else None)

        labels = json.loads(Path(fetch("config.json")).read_text())["id2label"]
        index = {name.lower(): int(i) for i, name in labels.items()}
        self._entail, self._contra = index["entailment"], index["contradiction"]
        self._tok = Tokenizer.from_file(fetch("tokenizer.json"))
        self._tok.enable_truncation(MAX_TOKENS)
        pad = self._tok.token_to_id("[PAD]")
        self._tok.enable_padding(pad_id=pad if pad is not None else 0, pad_token="[PAD]")  # noqa: S106 - a token name
        self._session = ort.InferenceSession(
            fetch("onnx/model_quantized.onnx"), providers=["CPUExecutionProvider"]
        )
        self._inputs = {i.name for i in self._session.get_inputs()}

    def scores(self, pairs: list[tuple[str, str]]) -> list[NliScores]:
        out: list[NliScores] = []
        for i in range(0, len(pairs), BATCH):
            encs = self._tok.encode_batch(pairs[i : i + BATCH])
            feed = {
                "input_ids": np.array([e.ids for e in encs], dtype=np.int64),
                "attention_mask": np.array([e.attention_mask for e in encs], dtype=np.int64),
                "token_type_ids": np.array([e.type_ids for e in encs], dtype=np.int64),
            }
            (logits,) = self._session.run(
                None, {k: v for k, v in feed.items() if k in self._inputs}
            )
            rows = logits.astype(np.float64)
            probs = np.exp(rows - rows.max(axis=1, keepdims=True))
            probs /= probs.sum(axis=1, keepdims=True)
            out += [NliScores(float(r[self._entail]), float(r[self._contra])) for r in probs]
        return out
