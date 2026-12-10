"""Embedding service: turns profile text into the vectors Model 2 compares.

Every vector in ``resumes.embedding`` - a candidate's or a historical
employee's - has to come from the same model, or cosine similarity between
them means nothing. This module is the single way to produce one, and the
identifier of the model that produced it is stored next to the vector in
``resumes.embedding_model``.

Identifier format: ``<model name>@<revision>``, for example
``sentence-transformers/all-MiniLM-L6-v2@1110a243fdf4706b3f48f1d95db1a4f5529b4d41``.
It is the value of ``EMBEDDING_MODEL_PATH``, an ``@`` and the value of
``EMBEDDING_MODEL_REVISION`` - what ``scripts/seed_db.py`` has always
stored. The search compares only vectors with equal identifiers, so every
process (seed, worker) must be configured with the same two values. Prefer the
Hugging Face name over a local directory: a path is a different identifier
on every machine.

The heavy dependency (sentence-transformers, which brings torch) is imported
only when the first text is embedded. Importing this module is cheap, and an
image without torch can import it as long as it does not embed.
"""
from __future__ import annotations

import hashlib
import math
import os
import re
import threading
from typing import Any, Mapping, Protocol, Sequence, runtime_checkable

EMBEDDING_DIMENSION = 384
EMBEDDING_MODEL_ENV = "EMBEDDING_MODEL_PATH"
EMBEDDING_MODEL_REVISION_ENV = "EMBEDDING_MODEL_REVISION"
DEFAULT_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
DEFAULT_EMBEDDING_MODEL_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"


class EmbeddingError(RuntimeError):
    """The embedding model failed to produce valid vectors."""


class EmbeddingModelUnavailableError(EmbeddingError):
    """The embedding model, or the library that runs it, could not be loaded."""


@runtime_checkable
class EmbeddingService(Protocol):
    """Produces L2-normalized vectors of a fixed dimension for profile texts."""

    @property
    def model_id(self) -> str:
        """Identifier stored in ``resumes.embedding_model`` with every vector."""
        ...

    @property
    def dimension(self) -> int:
        """Length of every vector."""
        ...

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one vector per text, in the order of ``texts``."""
        ...


def embedding_model_id(model_name: str, revision: str) -> str:
    """Build the identifier stored in ``resumes.embedding_model``."""
    return f"{model_name}@{revision}"


def _require_texts(texts: Sequence[str]) -> list[str]:
    """Reject input that would silently produce meaningless vectors."""
    if isinstance(texts, (str, bytes)):
        raise TypeError("texts must be a sequence of strings, not a single string")
    checked = list(texts)
    for index, text in enumerate(checked):
        if not isinstance(text, str):
            raise TypeError(f"texts[{index}] must be a string")
        if not text.strip():
            raise ValueError(f"texts[{index}] is empty")
    return checked


class SentenceTransformerEmbeddingService:
    """Embeds with a pinned sentence-transformers model.

    The model is loaded on the first ``embed`` call and kept for the lifetime
    of the object; ``get_embedding_service`` keeps one object per process.

    The vector of a text does not depend on what else is embedded in the same
    call: texts are encoded one by one (``batch_size=1``). In a batch the
    shorter texts are padded, which changes the low bits of their vectors
    (about 1e-7 per component for this model), and then two people with the
    same profile text would stop being an exact tie whenever they are
    embedded at different times - the seed in bulk, a resume on its own. HR
    records repeat a lot, so exact ties are common and are meant to be
    resolved by the documented ordering, not by rounding noise. Identical
    texts in one call are encoded once. Bit-exact results still assume the
    same machine and library versions.
    """

    def __init__(
        self,
        model_name: str = DEFAULT_EMBEDDING_MODEL,
        revision: str = DEFAULT_EMBEDDING_MODEL_REVISION,
        *,
        dimension: int = EMBEDDING_DIMENSION,
        local_files_only: bool = False,
    ) -> None:
        if not model_name or not revision:
            raise ValueError("embedding model name and revision are required")
        self._model_name = model_name
        self._revision = revision
        self._dimension = dimension
        self._local_files_only = local_files_only
        self._model: Any = None
        self._lock = threading.Lock()

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "SentenceTransformerEmbeddingService":
        """Configure from ``EMBEDDING_MODEL_PATH`` and ``EMBEDDING_MODEL_REVISION``."""
        source = os.environ if environ is None else environ
        return cls(
            model_name=source.get(EMBEDDING_MODEL_ENV) or DEFAULT_EMBEDDING_MODEL,
            revision=source.get(EMBEDDING_MODEL_REVISION_ENV) or DEFAULT_EMBEDDING_MODEL_REVISION,
        )

    @property
    def model_id(self) -> str:
        return embedding_model_id(self._model_name, self._revision)

    @property
    def dimension(self) -> int:
        return self._dimension

    def load(self) -> None:
        """Load the model now instead of on the first ``embed`` call (idempotent)."""
        self._loaded_model()

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        checked = _require_texts(texts)
        if not checked:
            return []

        unique = list(dict.fromkeys(checked))
        model = self._loaded_model()
        try:
            encoded = model.encode(
                unique,
                batch_size=1,
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            )
        except Exception as exc:
            raise EmbeddingError("embedding model failed to encode the texts") from exc

        rows = encoded.tolist() if hasattr(encoded, "tolist") else [list(row) for row in encoded]
        if len(rows) != len(unique):
            raise EmbeddingError("embedding model returned a wrong number of vectors")
        vectors: dict[str, list[float]] = {}
        for text, row in zip(unique, rows, strict=True):
            vector = [float(value) for value in row]
            if len(vector) != self._dimension or not all(math.isfinite(value) for value in vector):
                raise EmbeddingError(f"embedding model did not return finite {self._dimension}-dimensional vectors")
            vectors[text] = vector
        return [list(vectors[text]) for text in checked]

    def _loaded_model(self) -> Any:
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is None:
                self._model = self._load_model()
        return self._model

    def _load_model(self) -> Any:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise EmbeddingModelUnavailableError(
                "sentence-transformers is not installed; embeddings are produced only where it is"
            ) from exc
        try:
            model = SentenceTransformer(
                self._model_name,
                revision=self._revision,
                local_files_only=self._local_files_only,
            )
        except Exception as exc:
            raise EmbeddingModelUnavailableError(f"embedding model {self.model_id} could not be loaded") from exc

        # Newer sentence-transformers releases rename the accessor; requirements allow 3.x and later.
        get_dimension = getattr(model, "get_embedding_dimension", None) or model.get_sentence_embedding_dimension
        if get_dimension() != self._dimension:
            raise EmbeddingModelUnavailableError(
                f"embedding model {self.model_id} does not produce {self._dimension}-dimensional vectors"
            )
        return model


_process_service: SentenceTransformerEmbeddingService | None = None
_process_service_lock = threading.Lock()


def get_embedding_service() -> SentenceTransformerEmbeddingService:
    """The process-wide service configured from the environment.

    Every caller gets the same object, so the model is loaded once per
    process, on the first text that is embedded.
    """
    global _process_service
    if _process_service is None:
        with _process_service_lock:
            if _process_service is None:
                _process_service = SentenceTransformerEmbeddingService.from_env()
    return _process_service


_TOKEN = re.compile(r"\w+")


class HashingEmbeddingService:
    """Deterministic bag-of-words vectors for tests; no model, no download.

    Each word is hashed (SHA-256, so the result is the same in every process
    and on every platform) to one of ``dimension`` positions and counted, and
    the counts are L2-normalized. Cosine similarity between two texts is never
    negative and grows with the words they share, which is enough to exercise
    everything around the model. It says nothing about meaning and must not
    be used outside tests: its identifier differs from any real model's, so
    its vectors are never compared with real ones.
    """

    def __init__(self, dimension: int = EMBEDDING_DIMENSION, model_id: str = "test/hashing-bag-of-words@1") -> None:
        if dimension <= 0:
            raise ValueError("dimension must be greater than zero")
        self._dimension = dimension
        self._model_id = model_id

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def dimension(self) -> int:
        return self._dimension

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed_one(index, text) for index, text in enumerate(_require_texts(texts))]

    def _embed_one(self, index: int, text: str) -> list[float]:
        counts = [0.0] * self._dimension
        for token in _TOKEN.findall(text.casefold()):
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            counts[int.from_bytes(digest[:8], "big") % self._dimension] += 1.0
        norm = math.sqrt(sum(value * value for value in counts))
        if norm == 0.0:
            raise ValueError(f"texts[{index}] has no words")
        return [value / norm for value in counts]
