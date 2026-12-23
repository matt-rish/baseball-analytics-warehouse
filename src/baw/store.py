"""Create-only storage for extracted files."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from google.api_core.exceptions import PreconditionFailed
from google.cloud import storage


class ObjectExistsError(RuntimeError):
    """Raised when a path has already been written."""


class ObjectStore(Protocol):
    def write(self, path: str, data: bytes) -> None: ...

    def read(self, path: str) -> bytes: ...

    def uri(self, path: str) -> str: ...


class LocalStore:
    def __init__(self, root: Path) -> None:
        self._root = root

    def write(self, path: str, data: bytes) -> None:
        target = self._root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            file = target.open("xb")
        except FileExistsError as error:
            raise ObjectExistsError(self.uri(path)) from error
        try:
            with file:
                file.write(data)
        except BaseException:
            # This call created the file, so a partial copy is safe to remove.
            target.unlink(missing_ok=True)
            raise

    def read(self, path: str) -> bytes:
        return (self._root / path).read_bytes()

    def uri(self, path: str) -> str:
        return str(self._root / path)


class GcsStore:
    def __init__(self, bucket: storage.Bucket) -> None:
        self._bucket = bucket

    def write(self, path: str, data: bytes) -> None:
        try:
            # Generation 0 means the object must not exist yet.
            self._bucket.blob(path).upload_from_string(
                data, content_type="application/octet-stream", if_generation_match=0
            )
        except PreconditionFailed as error:
            raise ObjectExistsError(self.uri(path)) from error

    def read(self, path: str) -> bytes:
        data: bytes = self._bucket.blob(path).download_as_bytes()
        return data

    def uri(self, path: str) -> str:
        return f"gs://{self._bucket.name}/{path}"
