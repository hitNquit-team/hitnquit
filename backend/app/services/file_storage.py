"""Storage of uploaded originals, separate from the structured data.

The database keeps only a storage key. The original document is personal data
in its rawest form, so it is written once, read by the worker and never
returned by the API. ``FileStorage`` is the interface; the local implementation
keeps files in a directory (a Docker volume) and an object store can replace
it without touching the callers.
"""
from __future__ import annotations

import asyncio
import os
import re
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings

# A key is made by this application from UUIDs: "<tenant id>/<resume id>".
# Anything else, in particular a name chosen by a user, is refused.
_KEY_PATTERN = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}(/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12})+")


class FileNotFoundInStorageError(LookupError):
    """No object is stored under the key."""


class FileStorage(Protocol):
    async def save(self, key: str, data: bytes) -> None:
        """Store ``data`` under ``key``, replacing what was there."""

    async def read(self, key: str) -> bytes:
        """Return the object, or raise ``FileNotFoundInStorageError``."""

    async def delete(self, key: str) -> None:
        """Remove the object; a missing object is not an error."""


def resume_storage_key(tenant_id: object, resume_id: object) -> str:
    """Key of a resume original. It carries no name, type or other user input."""
    return f"{tenant_id}/{resume_id}"


class LocalFileStorage:
    """Files in a directory of the local filesystem."""

    def __init__(self, root: Path) -> None:
        self._root = Path(root)

    def _path(self, key: str) -> Path:
        if not _KEY_PATTERN.fullmatch(key):
            raise ValueError("invalid storage key")
        return self._root.joinpath(*key.split("/"))

    def _save(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write next to the target and rename, so a reader never sees a
        # partial file. mkstemp creates the file readable by its owner only.
        descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".upload-")
        try:
            with os.fdopen(descriptor, "wb") as file:
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise

    def _read(self, key: str) -> bytes:
        try:
            return self._path(key).read_bytes()
        except FileNotFoundError as exc:
            raise FileNotFoundInStorageError(key) from exc

    def _delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    async def save(self, key: str, data: bytes) -> None:
        await asyncio.to_thread(self._save, key, data)

    async def read(self, key: str) -> bytes:
        return await asyncio.to_thread(self._read, key)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._delete, key)


@lru_cache
def get_file_storage() -> FileStorage:
    """The process-wide storage (also a FastAPI dependency)."""
    return LocalFileStorage(get_settings().file_storage_dir)
