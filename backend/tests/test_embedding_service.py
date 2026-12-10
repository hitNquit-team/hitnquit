from __future__ import annotations

import math
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import pytest

from app.services import embedding_service
from app.services.embedding_service import (
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_EMBEDDING_MODEL_REVISION,
    EMBEDDING_DIMENSION,
    EmbeddingError,
    EmbeddingModelUnavailableError,
    EmbeddingService,
    HashingEmbeddingService,
    SentenceTransformerEmbeddingService,
    embedding_model_id,
    get_embedding_service,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]

SALES_EXECUTIVE = "Position: Sales Executive\nDepartment: Sales\nExperience: 8 years"
SALES_REPRESENTATIVE = "Position: Sales Representative\nDepartment: Sales\nExperience: 2 years"
LAB_TECHNICIAN = "Position: Laboratory Technician\nDepartment: Research & Development\nEducation: bachelor, Medical"


def _norm(vector: list[float]) -> float:
    return math.sqrt(sum(value * value for value in vector))


def _cosine(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True)) / (_norm(left) * _norm(right))


class _FakeArray(list):
    """Stands in for the numpy array that ``SentenceTransformer.encode`` returns."""

    def tolist(self) -> list[list[float]]:
        return [list(row) for row in self]


class _FakeSentenceTransformer:
    """Records how the service uses sentence-transformers, without torch."""

    instances: list["_FakeSentenceTransformer"] = []
    dimension = EMBEDDING_DIMENSION
    fail_encode = False
    load_seconds = 0.0

    def __init__(self, name: str, **kwargs) -> None:
        time.sleep(type(self).load_seconds)
        self.name = name
        self.kwargs = kwargs
        self.encode_calls: list[tuple[list[str], dict]] = []
        type(self).instances.append(self)

    def get_sentence_embedding_dimension(self) -> int:
        return type(self).dimension

    def encode(self, texts: list[str], **kwargs) -> _FakeArray:
        if type(self).fail_encode:
            raise RuntimeError("out of memory")
        self.encode_calls.append((list(texts), kwargs))
        return _FakeArray([float(len(text))] + [0.0] * (type(self).dimension - 1) for text in texts)


@pytest.fixture
def fake_sentence_transformers(monkeypatch):
    module = types.ModuleType("sentence_transformers")
    module.SentenceTransformer = _FakeSentenceTransformer
    monkeypatch.setitem(sys.modules, "sentence_transformers", module)
    monkeypatch.setattr(_FakeSentenceTransformer, "instances", [])
    monkeypatch.setattr(_FakeSentenceTransformer, "dimension", EMBEDDING_DIMENSION)
    monkeypatch.setattr(_FakeSentenceTransformer, "fail_encode", False)
    monkeypatch.setattr(_FakeSentenceTransformer, "load_seconds", 0.0)
    return _FakeSentenceTransformer


@pytest.mark.parametrize("service", [HashingEmbeddingService(), SentenceTransformerEmbeddingService()])
def test_implementations_satisfy_the_protocol(service) -> None:
    assert isinstance(service, EmbeddingService)
    assert service.dimension == EMBEDDING_DIMENSION
    assert "@" in service.model_id


def test_model_identifier_is_name_at_revision() -> None:
    assert embedding_model_id("org/model", "abc123") == "org/model@abc123"
    assert SentenceTransformerEmbeddingService().model_id == (
        "sentence-transformers/all-MiniLM-L6-v2@1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
    )


def test_configuration_comes_from_the_seed_environment_variables() -> None:
    configured = SentenceTransformerEmbeddingService.from_env(
        {"EMBEDDING_MODEL_PATH": "org/other-model", "EMBEDDING_MODEL_REVISION": "feedbeef"}
    )
    # docker compose passes unset variables as empty strings.
    defaulted = SentenceTransformerEmbeddingService.from_env(
        {"EMBEDDING_MODEL_PATH": "", "EMBEDDING_MODEL_REVISION": ""}
    )

    assert configured.model_id == "org/other-model@feedbeef"
    assert defaulted.model_id == f"{DEFAULT_EMBEDDING_MODEL}@{DEFAULT_EMBEDDING_MODEL_REVISION}"


def test_hashing_service_returns_normalized_vectors_in_input_order() -> None:
    service = HashingEmbeddingService()

    vectors = service.embed([SALES_EXECUTIVE, LAB_TECHNICIAN, SALES_EXECUTIVE])

    assert [len(vector) for vector in vectors] == [EMBEDDING_DIMENSION] * 3
    assert all(_norm(vector) == pytest.approx(1.0, abs=1e-12) for vector in vectors)
    assert all(-1.0 <= value <= 1.0 for vector in vectors for value in vector)
    assert vectors[0] == vectors[2]
    assert vectors[0] != vectors[1]
    assert service.embed([]) == []


def test_hashing_service_is_deterministic_and_similar_texts_are_closer() -> None:
    executive, representative, technician = HashingEmbeddingService().embed(
        [SALES_EXECUTIVE, SALES_REPRESENTATIVE, LAB_TECHNICIAN]
    )

    assert HashingEmbeddingService().embed([SALES_EXECUTIVE]) == [executive]
    assert _cosine(executive, representative) > _cosine(executive, technician) > 0
    # Pins the hashing itself: Python's own hash() differs between processes.
    assert [index for index, value in enumerate(HashingEmbeddingService().embed(["sales"])[0]) if value] == [97]


def test_hashing_service_ignores_case_and_punctuation() -> None:
    service = HashingEmbeddingService()

    assert service.embed(["Position: Sales Executive"]) == service.embed(["position sales, EXECUTIVE!"])


@pytest.mark.parametrize("service", [HashingEmbeddingService(), SentenceTransformerEmbeddingService()])
def test_invalid_input_is_rejected_before_any_model_is_loaded(service) -> None:
    with pytest.raises(TypeError, match="sequence of strings"):
        service.embed("Position: Sales Executive")
    with pytest.raises(TypeError, match=r"texts\[1\]"):
        service.embed(["Position: Analyst", None])
    with pytest.raises(ValueError, match=r"texts\[1\] is empty"):
        service.embed(["Position: Analyst", "  \n "])


def test_hashing_service_rejects_text_without_words() -> None:
    with pytest.raises(ValueError, match=r"texts\[0\] has no words"):
        HashingEmbeddingService().embed(["?!"])


def test_importing_the_service_does_not_import_the_model_library() -> None:
    code = (
        "import sys\n"
        "from app.services.embedding_service import SentenceTransformerEmbeddingService, get_embedding_service\n"
        "service = get_embedding_service()\n"
        "assert service.embed([]) == []\n"
        "assert service.model_id\n"
        "heavy = sorted(name for name in ('sentence_transformers', 'torch', 'transformers') if name in sys.modules)\n"
        "assert not heavy, heavy\n"
    )

    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr


def test_missing_model_library_is_reported_as_unavailable(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)

    with pytest.raises(EmbeddingModelUnavailableError, match="not installed"):
        SentenceTransformerEmbeddingService().embed(["Position: Analyst"])


def test_model_is_loaded_once_with_the_configured_name_and_revision(fake_sentence_transformers, monkeypatch) -> None:
    # A slow load keeps every thread waiting for the first one instead of loading again.
    monkeypatch.setattr(fake_sentence_transformers, "load_seconds", 0.05)
    service = SentenceTransformerEmbeddingService("org/model", "abc123")
    assert fake_sentence_transformers.instances == []

    threads = [threading.Thread(target=service.embed, args=(["Position: Analyst"],)) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    service.load()
    service.embed(["Position: Manager"])

    assert len(fake_sentence_transformers.instances) == 1
    model = fake_sentence_transformers.instances[0]
    assert model.name == "org/model"
    assert model.kwargs == {"revision": "abc123", "local_files_only": False}


def test_texts_are_encoded_normalized_one_at_a_time_and_only_once(fake_sentence_transformers) -> None:
    service = SentenceTransformerEmbeddingService()

    vectors = service.embed(["bb", "a", "bb", "ccc"])

    texts, options = fake_sentence_transformers.instances[0].encode_calls[0]
    assert texts == ["bb", "a", "ccc"]
    assert options["normalize_embeddings"] is True
    assert options["batch_size"] == 1
    assert [vector[0] for vector in vectors] == [2.0, 1.0, 2.0, 3.0]
    assert vectors[0] == vectors[2] and vectors[0] is not vectors[2]
    assert all(len(vector) == EMBEDDING_DIMENSION for vector in vectors)


def test_model_with_another_dimension_is_refused(fake_sentence_transformers, monkeypatch) -> None:
    monkeypatch.setattr(fake_sentence_transformers, "dimension", 768)

    with pytest.raises(EmbeddingModelUnavailableError, match="384-dimensional"):
        SentenceTransformerEmbeddingService().embed(["Position: Analyst"])


def test_encoding_failure_is_an_embedding_error(fake_sentence_transformers, monkeypatch) -> None:
    monkeypatch.setattr(fake_sentence_transformers, "fail_encode", True)

    with pytest.raises(EmbeddingError, match="failed to encode") as raised:
        SentenceTransformerEmbeddingService().embed(["Position: Analyst"])

    assert not isinstance(raised.value, EmbeddingModelUnavailableError)


def test_process_wide_service_is_created_once(monkeypatch) -> None:
    monkeypatch.setattr(embedding_service, "_process_service", None)
    monkeypatch.setenv("EMBEDDING_MODEL_PATH", "org/process-model")
    monkeypatch.setenv("EMBEDDING_MODEL_REVISION", "0123abcd")

    first = get_embedding_service()
    monkeypatch.setenv("EMBEDDING_MODEL_PATH", "org/changed-later")

    assert get_embedding_service() is first
    assert first.model_id == "org/process-model@0123abcd"


def test_real_model_produces_the_pinned_normalized_vectors() -> None:
    """Runs only where sentence-transformers and the pinned model are already on disk."""
    pytest.importorskip("sentence_transformers")
    service = SentenceTransformerEmbeddingService(local_files_only=True)
    try:
        service.load()
    except EmbeddingModelUnavailableError as exc:
        pytest.skip(f"the pinned embedding model is not available locally: {exc}")

    executive, representative, technician = service.embed(
        [SALES_EXECUTIVE, SALES_REPRESENTATIVE, LAB_TECHNICIAN]
    )

    assert service.model_id == f"{DEFAULT_EMBEDDING_MODEL}@{DEFAULT_EMBEDDING_MODEL_REVISION}"
    for vector in (executive, representative, technician):
        assert len(vector) == EMBEDDING_DIMENSION
        assert _norm(vector) == pytest.approx(1.0, abs=1e-6)
    assert _cosine(executive, representative) > _cosine(executive, technician)
    # The vector of a text must not depend on what it is embedded together with.
    assert service.embed([LAB_TECHNICIAN, SALES_EXECUTIVE])[1] == executive
    # Pins the model revision: other weights give other numbers.
    assert executive[:4] == pytest.approx([-0.025538, -0.020549, 0.0595, 0.000524], abs=1e-4)
