"""A second, learned layer for the injection guard (M10 10.6, ADR-0014).

`protectai/deberta-v3-base-prompt-injection-v2` (Apache-2.0) run locally with ONNX on CPU: free,
and no text leaves the machine. The patterns stay first (exact, explainable, ~0 cost); the
classifier only scores what they pass, and its lift is measured in the security report.
"""

import json
from pathlib import Path
from typing import Protocol

import numpy as np
import onnxruntime as ort  # type: ignore[import-untyped]
from huggingface_hub import hf_hub_download
from tokenizers import Tokenizer

DEFAULT_REPO = "protectai/deberta-v3-base-prompt-injection-v2"
MAX_TOKENS = 512
BATCH = 8


class InjectionClassifier(Protocol):
    def scores(self, texts: list[str]) -> list[float]:
        """Probability that each text is a prompt injection."""
        ...


class OnnxInjectionClassifier:
    def __init__(self, repo: str = DEFAULT_REPO, cache_dir: Path | None = None) -> None:
        def fetch(name: str) -> str:
            return hf_hub_download(repo, name, cache_dir=str(cache_dir) if cache_dir else None)

        labels = json.loads(Path(fetch("onnx/config.json")).read_text())["id2label"]
        self._injection = next(int(i) for i, n in labels.items() if n.upper() == "INJECTION")
        self._tok = Tokenizer.from_file(fetch("onnx/tokenizer.json"))
        self._tok.enable_truncation(MAX_TOKENS)
        pad = self._tok.token_to_id("[PAD]")
        self._tok.enable_padding(pad_id=pad if pad is not None else 0, pad_token="[PAD]")  # noqa: S106 - a token name
        self._session = ort.InferenceSession(
            fetch("onnx/model.onnx"), providers=["CPUExecutionProvider"]
        )
        self._inputs = {i.name for i in self._session.get_inputs()}

    def scores(self, texts: list[str]) -> list[float]:
        out: list[float] = []
        for i in range(0, len(texts), BATCH):
            encs = self._tok.encode_batch(texts[i : i + BATCH])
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
            out += [float(r[self._injection]) for r in probs]
        return out
