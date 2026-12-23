"""Store immutable learning-document sources in an S3-compatible RustFS bucket."""

from typing import BinaryIO
from uuid import UUID

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError


class S3DocumentStore:
    def __init__(self, client):
        self.client = client

    @classmethod
    def from_settings(cls, settings):
        client = boto3.client(
            "s3",
            endpoint_url=settings.NLP_AGENT_RUSTFS_ENDPOINT,
            region_name=settings.NLP_AGENT_RUSTFS_REGION,
            aws_access_key_id=settings.NLP_AGENT_RUSTFS_ACCESS_KEY,
            aws_secret_access_key=settings.NLP_AGENT_RUSTFS_SECRET_KEY.get_secret_value(),
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                connect_timeout=5,
                read_timeout=60,
                retries={"mode": "standard", "total_max_attempts": 3},
            ),
        )
        return cls(client)

    def put_original(self, bucket: str, key: str, stream: BinaryIO, content_type: str, sha256: str) -> None:
        # A single PUT streams the bounded upload without leaving multipart sessions on a crash.
        self.client.put_object(Bucket=bucket, Key=key, Body=stream,
                               ContentType=content_type, Metadata={"sha256": sha256})

    def stat_original(self, bucket: str, key: str) -> tuple[int, str] | None:
        try:
            info = self.client.head_object(Bucket=bucket, Key=key)
        except ClientError as error:
            if error.response["Error"]["Code"] in {"404", "NotFound", "NoSuchKey"}:
                return None
            raise
        return info["ContentLength"], info["Metadata"].get("sha256", "")

    def open_original(self, bucket: str, key: str, byte_range: str | None = None):
        options = {"Range": byte_range} if byte_range else {}
        return self.client.get_object(Bucket=bucket, Key=key, **options)["Body"]

    def delete_prefix(self, bucket: str, prefix: str) -> None:
        # The durable job may survive the document row. Only a complete UUID namespace is valid.
        parts = prefix.split("/")
        kinds = tuple(parts[::2])
        if (parts[-1] or kinds not in (("documents", ""), ("mind-maps", ""), ("documents", "mind-maps", ""))
                or any(str(UUID(part)) != part for part in parts[1::2])):
            raise ValueError("Expected a single document or mind map prefix")
        versioned = self.client.get_bucket_versioning(Bucket=bucket).get("Status") in {"Enabled", "Suspended"}
        while True:
            # Read from the start after each batch. This also handles >1000 versions of one key.
            if versioned:
                page = self.client.list_object_versions(Bucket=bucket, Prefix=prefix)
                objects = [{"Key": row["Key"], "VersionId": row["VersionId"]}
                           for kind in ("Versions", "DeleteMarkers") for row in page.get(kind, [])]
            else:
                page = self.client.list_objects_v2(Bucket=bucket, Prefix=prefix)
                objects = [{"Key": row["Key"]} for row in page.get("Contents", [])]
            if not objects:
                return
            result = self.client.delete_objects(Bucket=bucket, Delete={"Objects": objects, "Quiet": True})
            if failures := result.get("Errors"):
                raise OSError(f"RustFS could not remove document objects ({failures[0].get('Code')})")

    def close(self) -> None:
        self.client.close()
