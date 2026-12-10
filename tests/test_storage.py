import io

import pytest

from app.config import Settings
from app.storage import LocalStorage, S3Storage, safe_filename


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("report.pdf", "report.pdf"),
        ("../../etc/passwd.txt", "passwd.txt"),
        ("C:\\Users\\me\\notes.md", "notes.md"),
        ("weird<name>?.txt", "weird_name__.txt"),
        ("Q3 summary (final).docx", "Q3 summary (final).docx"),
    ],
)
def test_safe_filename(raw, expected):
    assert safe_filename(raw) == expected


@pytest.mark.parametrize("raw", ["", "...", "../", "   "])
def test_safe_filename_rejects_empty_names(raw):
    with pytest.raises(ValueError):
        safe_filename(raw)


def test_long_names_keep_their_extension():
    name = safe_filename("a" * 300 + ".pdf")
    assert len(name) == 150 and name.endswith(".pdf")


def test_local_storage_round_trip(tmp_path):
    storage = LocalStorage(tmp_path / "uploads")
    storage.save("b.txt", b"two")
    storage.save("a.txt", b"one")

    assert storage.list_names() == ["a.txt", "b.txt"]
    assert storage.read("a.txt") == b"one"
    assert storage.delete("a.txt") is True
    assert storage.delete("a.txt") is False
    assert storage.list_names() == ["b.txt"]


class FakeS3:
    """A tiny in-memory stand-in for boto3's S3 client."""

    def __init__(self):
        self.objects = {}

    def put_object(self, Bucket, Key, Body):
        self.objects[(Bucket, Key)] = Body

    def get_object(self, Bucket, Key):
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}

    def delete_object(self, Bucket, Key):
        self.objects.pop((Bucket, Key), None)

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        fake = self

        class Paginator:
            def paginate(self, Bucket, Prefix):
                keys = sorted(k for b, k in fake.objects if b == Bucket and k.startswith(Prefix))
                yield {"Contents": [{"Key": k} for k in keys]}

        return Paginator()


def test_s3_storage_round_trip():
    s3 = FakeS3()
    storage = S3Storage("my-bucket", prefix="documents", client=s3)
    storage.save("../handbook.pdf", b"pdf-bytes")
    s3.put_object(Bucket="my-bucket", Key="documents/", Body=b"")  # "folder" placeholder
    s3.put_object(Bucket="my-bucket", Key="documents/nested/x.txt", Body=b"")

    assert ("my-bucket", "documents/handbook.pdf") in s3.objects
    assert storage.list_names() == ["handbook.pdf"]
    assert storage.read("handbook.pdf") == b"pdf-bytes"
    assert storage.delete("handbook.pdf") is True
    assert storage.delete("handbook.pdf") is False


def test_s3_needs_a_bucket_name():
    with pytest.raises(ValueError, match="S3_BUCKET"):
        Settings(storage_backend="s3")


def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "GROQ")
    monkeypatch.setenv("TOP_K", "6")
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    settings = Settings.from_env()
    assert settings.llm_provider == "groq"
    assert settings.top_k == 6


def test_api_key_is_hidden_from_repr():
    assert "super-secret" not in repr(Settings(llm_api_key="super-secret"))
