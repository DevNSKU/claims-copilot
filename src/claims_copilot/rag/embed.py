"""Turn text into numbers that stand for its meaning, with a small model on this computer."""

import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import onnxruntime  # type: ignore[import-untyped]
from tokenizers import Padding, Tokenizer, Truncation

logger = logging.getLogger(__name__)

MAX_TOKENS = 512
# The model was trained with these words in front of a question, but not in front of a passage.
QUESTION_START = "Represent this sentence for searching relevant passages: "


class Embedder(Protocol):
    def passages(self, texts: Sequence[str]) -> list[list[float]]: ...

    def question(self, text: str) -> list[float]: ...


class LocalEmbedder:
    """BAAI/bge-small-en-v1.5. Texts with a similar meaning get vectors that point the same way."""

    def __init__(self, folder: Path) -> None:
        self._tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json")).compile()
        self._model: Any = onnxruntime.InferenceSession(
            str(folder / "model.onnx"), providers=["CPUExecutionProvider"]
        )

    def passages(self, texts: Sequence[str]) -> list[list[float]]:
        encoded = self._tokenizer.encode_batch(
            list(texts), padding=Padding(), truncation=Truncation(MAX_TOKENS)
        )
        inputs = {
            "input_ids": [item.ids for item in encoded],
            "attention_mask": [item.attention_mask for item in encoded],
            "token_type_ids": [item.type_ids for item in encoded],
        }
        arrays = {name: np.array(rows, dtype=np.int64) for name, rows in inputs.items()}
        first_token = self._model.run(None, arrays)[0][:, 0]
        vectors: list[list[float]] = (
            first_token / np.linalg.norm(first_token, axis=1, keepdims=True)
        ).tolist()
        return vectors

    def question(self, text: str) -> list[float]:
        return self.passages([QUESTION_START + text])[0]


def load_embedder(folder: Path) -> Embedder | None:
    if not (folder / "model.onnx").exists():
        logger.warning("The search model is not there, so clauses are found by words only.")
        return None
    return LocalEmbedder(folder)
