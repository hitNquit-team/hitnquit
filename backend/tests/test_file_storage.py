"""The local file storage keeps originals under keys the application makes."""
from __future__ import annotations

import os
import stat
import uuid
from pathlib import Path

import pytest

from app.services.file_storage import (
    FileNotFoundInStorageError,
    LocalFileStorage,
    resume_storage_key,
)


@pytest.fixture
def storage(tmp_path: Path) -> LocalFileStorage:
    return LocalFileStorage(tmp_path / "files")


def _key() -> str:
    return resume_storage_key(uuid.uuid4(), uuid.uuid4())


@pytest.mark.asyncio
async def test_saved_file_is_read_back_and_can_be_deleted(storage: LocalFileStorage, tmp_path: Path) -> None:
    key = _key()

    await storage.save(key, b"original bytes")

    assert await storage.read(key) == b"original bytes"
    stored = [path for path in (tmp_path / "files").rglob("*") if path.is_file()]
    assert [path.relative_to(tmp_path / "files").as_posix() for path in stored] == [key]

    await storage.delete(key)
    with pytest.raises(FileNotFoundInStorageError):
        await storage.read(key)
    # Deleting what is not there is not an error.
    await storage.delete(key)


@pytest.mark.asyncio
async def test_saving_again_replaces_the_file_and_leaves_no_temporary_files(
    storage: LocalFileStorage,
    tmp_path: Path,
) -> None:
    key = _key()

    await storage.save(key, b"first")
    await storage.save(key, b"second")

    assert await storage.read(key) == b"second"
    assert len([path for path in (tmp_path / "files").rglob("*") if path.is_file()]) == 1


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
async def test_stored_file_is_readable_by_its_owner_only(storage: LocalFileStorage, tmp_path: Path) -> None:
    key = _key()

    await storage.save(key, b"personal data")

    mode = stat.S_IMODE((tmp_path / "files" / key).stat().st_mode)
    assert mode == 0o600


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "key",
    [
        "",
        "resume.pdf",
        "../outside",
        "../../etc/passwd",
        "/etc/passwd",
        "C:/Windows/system.ini",
        f"{uuid.uuid4()}/../{uuid.uuid4()}",
        f"{uuid.uuid4()}/{uuid.uuid4()}/../../escape",
        f"{uuid.uuid4()}\\\\{uuid.uuid4()}",
        f"{uuid.uuid4()}/Jane Doe CV.pdf",
        f"{uuid.uuid4()}/{uuid.uuid4()}\\n",
        str(uuid.uuid4()),
    ],
)
async def test_key_that_the_application_did_not_make_is_refused(
    storage: LocalFileStorage,
    tmp_path: Path,
    key: str,
) -> None:
    for operation in (storage.save(key, b"x"), storage.read(key), storage.delete(key)):
        with pytest.raises(ValueError, match="invalid storage key"):
            await operation

    assert not (tmp_path / "files").exists() or not any((tmp_path / "files").rglob("*"))
    assert not (tmp_path / "outside").exists()
