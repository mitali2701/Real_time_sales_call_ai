"""Private tenant-scoped file storage adapter avoiding path traversal or public leaks."""

from __future__ import annotations

import hashlib
import tempfile
import uuid
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol
from urllib.parse import unquote, urlparse

from fastapi import Depends

from app.config import Settings
from app.deps import get_app_settings


class FileStorageError(Exception):
    """Raised when storage paths or reads violate containment rules."""


@dataclass(frozen=True, slots=True)
class StoredBlob:
    """Server-assigned storage location and digest."""

    storage_key: str
    size_bytes: int
    sha256: str


class FileStorageBackend(Protocol):
    """Storage abstraction with org-prefixed opaque object keys."""

    def put_bytes(self, *, org_id: uuid.UUID, extension: str, data: bytes) -> StoredBlob:
        """Persist bytes under an opaque server-assigned `org/<org_id>/knowledge/<uuid>.<ext>`."""

    def read_bytes(self, *, org_id: uuid.UUID, storage_key: str) -> bytes:
        """Read bytes only when storage_key belongs strictly to `org/<org_id>/`."""

    def delete_object(self, *, org_id: uuid.UUID, storage_key: str) -> None:
        """Delete stored object scoped to org_id if present."""


def resolve_local_storage_root(storage_url: str) -> Path:
    """Resolve `file://` URL or filesystem directory safely to an absolute local root."""
    cleaned = storage_url.strip()
    if not cleaned:
        return Path(tempfile.gettempdir()) / "convora-storage"
    if cleaned.lower().startswith("file://"):
        parsed = urlparse(cleaned)
        path_str = unquote(parsed.path)
        if len(path_str) >= 3 and path_str[0] == "/" and path_str[2] == ":":
            path_str = path_str[1:]
        return Path(path_str).resolve()
    return Path(cleaned).resolve()


def _validate_org_key(*, org_id: uuid.UUID, storage_key: str) -> None:
    prefix = f"org/{org_id}/"
    if not storage_key.startswith(prefix) or ".." in storage_key or "\\" in storage_key:
        raise FileStorageError("Invalid tenant storage key.")


class LocalFileStorageBackend:
    """Private filesystem object store rooted cleanly under configured directory."""

    def __init__(self, root_dir: Path) -> None:
        self._root = root_dir.resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, storage_key: str) -> Path:
        candidate = (self._root / storage_key).resolve()
        if not candidate.is_relative_to(self._root):
            raise FileStorageError("Storage path escapes configured root.")
        return candidate

    def put_bytes(self, *, org_id: uuid.UUID, extension: str, data: bytes) -> StoredBlob:
        ext = extension.lstrip(".").lower()
        key = f"org/{org_id}/knowledge/{uuid.uuid4().hex}.{ext}"
        _validate_org_key(org_id=org_id, storage_key=key)
        dest = self._safe_path(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        return StoredBlob(storage_key=key, size_bytes=len(data), sha256=digest)

    def read_bytes(self, *, org_id: uuid.UUID, storage_key: str) -> bytes:
        _validate_org_key(org_id=org_id, storage_key=storage_key)
        target = self._safe_path(storage_key)
        if not target.is_file():
            raise FileStorageError("Stored object not found.")
        return target.read_bytes()

    def delete_object(self, *, org_id: uuid.UUID, storage_key: str) -> None:
        _validate_org_key(org_id=org_id, storage_key=storage_key)
        target = self._safe_path(storage_key)
        if target.is_file():
            target.unlink(missing_ok=True)


class InMemoryFileStorageBackend:
    """In-memory tenant-scoped FileStorageBackend double for fast offline API tests."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put_bytes(self, *, org_id: uuid.UUID, extension: str, data: bytes) -> StoredBlob:
        ext = extension.lstrip(".").lower()
        key = f"org/{org_id}/knowledge/{uuid.uuid4().hex}.{ext}"
        _validate_org_key(org_id=org_id, storage_key=key)
        self.objects[key] = bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        return StoredBlob(storage_key=key, size_bytes=len(data), sha256=digest)

    def read_bytes(self, *, org_id: uuid.UUID, storage_key: str) -> bytes:
        _validate_org_key(org_id=org_id, storage_key=storage_key)
        if storage_key not in self.objects:
            raise FileStorageError("Stored object not found.")
        return self.objects[storage_key]

    def delete_object(self, *, org_id: uuid.UUID, storage_key: str) -> None:
        _validate_org_key(org_id=org_id, storage_key=storage_key)
        self.objects.pop(storage_key, None)


@lru_cache(maxsize=4)
def _cached_local_storage(storage_url: str) -> LocalFileStorageBackend:
    return LocalFileStorageBackend(resolve_local_storage_root(storage_url))


def get_file_storage_backend(
    settings: Settings = Depends(get_app_settings),
) -> FileStorageBackend:
    """Provide private FileStorageBackend rooted at configured STORAGE_URL."""
    return _cached_local_storage(settings.storage_url)
