from pathlib import Path
from typing import Any

import pytest
from google.api_core.exceptions import NotFound, PreconditionFailed

from baw.store import (
    GcsStore,
    LocalStore,
    ObjectExistsError,
    ObjectMissingError,
    ObjectStore,
)


class FakeBucket:
    """Behaves like a GCS bucket for create-only uploads."""

    name = "example-bucket"

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def blob(self, path: str) -> "FakeBlob":
        return FakeBlob(self, path)


class FakeBlob:
    def __init__(self, bucket: FakeBucket, path: str) -> None:
        self._bucket = bucket
        self._path = path

    def upload_from_string(self, data: bytes, **options: Any) -> None:
        if options.get("if_generation_match") == 0 and self._path in self._bucket.objects:
            raise PreconditionFailed("object exists")
        self._bucket.objects[self._path] = data

    def download_as_bytes(self) -> bytes:
        if self._path not in self._bucket.objects:
            raise NotFound("no such object")
        return self._bucket.objects[self._path]


@pytest.fixture(params=["local", "gcs"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> ObjectStore:
    return LocalStore(tmp_path) if request.param == "local" else GcsStore(FakeBucket())


def test_written_data_can_be_read_back(store: ObjectStore) -> None:
    store.write("runs/one/data.parquet", b"first")

    assert store.read("runs/one/data.parquet") == b"first"


def test_missing_object_is_reported_by_name(store: ObjectStore) -> None:
    with pytest.raises(ObjectMissingError, match="runs/one/data.parquet"):
        store.read("runs/one/data.parquet")


def test_objects_cannot_be_overwritten(store: ObjectStore) -> None:
    store.write("runs/one/data.parquet", b"first")

    with pytest.raises(ObjectExistsError, match="runs/one/data.parquet"):
        store.write("runs/one/data.parquet", b"second")

    assert store.read("runs/one/data.parquet") == b"first"


def test_interrupted_local_write_leaves_nothing(tmp_path: Path) -> None:
    with pytest.raises(TypeError):
        LocalStore(tmp_path).write("runs/one/manifest.json", "not bytes")  # type: ignore[arg-type]

    assert [path for path in tmp_path.rglob("*") if path.is_file()] == []


def test_failed_open_keeps_the_existing_object(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = LocalStore(tmp_path)
    store.write("stored", b"first")

    def fail(*args: object, **options: object) -> None:
        raise OSError("too many open files")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", fail)
        with pytest.raises(OSError, match="too many open files"):
            store.write("stored", b"second")

    assert store.read("stored") == b"first"


def test_local_files_get_normal_permissions(tmp_path: Path) -> None:
    ordinary = tmp_path / "ordinary"
    ordinary.touch()

    LocalStore(tmp_path).write("stored", b"data")

    assert (tmp_path / "stored").stat().st_mode == ordinary.stat().st_mode


def test_uris_name_where_the_object_lives(tmp_path: Path) -> None:
    assert LocalStore(tmp_path).uri("a/b") == str(tmp_path / "a/b")
    assert GcsStore(FakeBucket()).uri("a/b") == "gs://example-bucket/a/b"
