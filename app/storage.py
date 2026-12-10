"""Where uploaded files are kept: a local folder, or an AWS S3 bucket.

Both classes have the same four methods, so the rest of the app doesn't care which one
it's using. That's what lets one Docker image run on a laptop (local) and on EC2 (S3).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Protocol

from app.config import Settings

_UNSAFE_CHARS = re.compile(r"[^A-Za-z0-9._ ()-]")


def safe_filename(name: str) -> str:
    """Strip folders and odd characters, so '../../etc/passwd' can't escape the data folder."""
    base = Path(name.replace("\\", "/")).name
    base = _UNSAFE_CHARS.sub("_", base).strip(" .")
    if not base:
        raise ValueError("Invalid file name")
    path = Path(base)
    if len(base) > 150:
        base = path.stem[: 150 - len(path.suffix)] + path.suffix
    return base


class Storage(Protocol):
    description: str

    def save(self, name: str, data: bytes) -> None: ...
    def read(self, name: str) -> bytes: ...
    def list_names(self) -> list[str]: ...
    def delete(self, name: str) -> bool: ...


class LocalStorage:
    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.description = f"local folder {self.folder}"

    def _path(self, name: str) -> Path:
        return self.folder / safe_filename(name)

    def save(self, name: str, data: bytes) -> None:
        self._path(name).write_bytes(data)

    def read(self, name: str) -> bytes:
        return self._path(name).read_bytes()

    def list_names(self) -> list[str]:
        return sorted(p.name for p in self.folder.iterdir() if p.is_file())

    def delete(self, name: str) -> bool:
        path = self._path(name)
        if not path.exists():
            return False
        path.unlink()
        return True


class S3Storage:
    """Keeps files in s3://<bucket>/<prefix><file name>.

    On EC2 boto3 picks up credentials from the instance's IAM role automatically,
    so no access keys are stored in the app, the image or Git.
    """

    def __init__(self, bucket: str, prefix: str = "documents/", region: str = "", client=None):
        if client is None:
            import boto3  # imported here so local-only runs and tests don't need AWS set up

            client = boto3.client("s3", region_name=region or None)
        self._s3 = client
        self.bucket = bucket
        self.prefix = prefix if prefix.endswith("/") or not prefix else prefix + "/"
        self.description = f"s3://{bucket}/{self.prefix}"

    def _key(self, name: str) -> str:
        return self.prefix + safe_filename(name)

    def save(self, name: str, data: bytes) -> None:
        self._s3.put_object(Bucket=self.bucket, Key=self._key(name), Body=data)

    def read(self, name: str) -> bytes:
        return self._s3.get_object(Bucket=self.bucket, Key=self._key(name))["Body"].read()

    def list_names(self) -> list[str]:
        names = []
        paginator = self._s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=self.prefix):
            for item in page.get("Contents", []):
                name = item["Key"][len(self.prefix) :]
                if name and "/" not in name:  # skip "folder" placeholder keys
                    names.append(name)
        return sorted(names)

    def delete(self, name: str) -> bool:
        if safe_filename(name) not in self.list_names():
            return False
        self._s3.delete_object(Bucket=self.bucket, Key=self._key(name))
        return True


def make_storage(settings: Settings) -> Storage:
    if settings.storage_backend == "s3":
        return S3Storage(settings.s3_bucket, settings.s3_prefix, settings.aws_region)
    return LocalStorage(settings.data_dir / "uploads")
