"""Natural-language inference for textual claim verification (spec 9, ADR-0010).

A small DeBERTa-v3 NLI cross-encoder run locally with ONNX: free, fast, private (no text
leaves the machine). Label order is read from the model's own config, never assumed.
"""

import json
from pathlib import Path
from typing import Protocol

import numpy as np
import onnxruntime as ort  # type: ignore[import-untyped]
from huggingface_hub import hf_hub_download
from tokenizers import Tokenizer

DEFAULT_REPO = "Xenova/nli-deberta-v3-xsmall"
MAX_TOKENS = 512


class NliModel(Protocol):
    def entailment(self, premise: str, hypothesis: str) -> float:
        """Probability that `premise` entails `hypothesis`."""
        ...


class OnnxNli:
    def __init__(self, repo: str = DEFAULT_REPO, cache_dir: Path | None = None) -> None:
        self.repo = repo

        def fetch(name: str) -> str:
            return hf_hub_download(repo, name, cache_dir=str(cache_dir) if cache_dir else None)

        labels = json.loads(Path(fetch("config.json")).read_text())["id2label"]
        self._entail = next(int(i) for i, name in labels.items() if name.lower() == "entailment")
        self._tok = Tokenizer.from_file(fetch("tokenizer.json"))
        self._tok.enable_truncation(MAX_TOKENS)
        self._session = ort.InferenceSession(
            fetch("onnx/model_quantized.onnx"), providers=["CPUExecutionProvider"]
        )
        self._inputs = {i.name for i in self._session.get_inputs()}

    def entailment(self, premise: str, hypothesis: str) -> float:
        enc = self._tok.encode(premise, hypothesis)
        feed = {
            "input_ids": np.array([enc.ids], dtype=np.int64),
            "attention_mask": np.array([enc.attention_mask], dtype=np.int64),
            "token_type_ids": np.array([enc.type_ids], dtype=np.int64),
        }
        (logits,) = self._session.run(None, {k: v for k, v in feed.items() if k in self._inputs})
        row = logits[0].astype(np.float64)
        probs = np.exp(row - row.max())
        return float(probs[self._entail] / probs.sum())
