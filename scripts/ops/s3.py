#!/usr/bin/env python3
"""Minimal S3-compatible client for the ops scripts (DigitalOcean Spaces, AWS S3, MinIO).

    s3.py upload FILE KEY
    s3.py download KEY FILE
    s3.py ls PREFIX                # "<iso-mtime> <size> <key>" per line, oldest first
    s3.py latest PREFIX SUFFIX     # newest key under PREFIX ending with SUFFIX
    s3.py prune PREFIX DAYS        # delete objects older than DAYS (never the newest .dump)

Env (all optional except bucket + keys; nothing happens when BACKUP_S3_BUCKET is unset):
    BACKUP_S3_BUCKET              e.g. meelmate-backups
    BACKUP_S3_ENDPOINT            e.g. https://blr1.digitaloceanspaces.com (empty → AWS)
    BACKUP_S3_REGION              e.g. blr1 (default us-east-1)
    BACKUP_S3_ACCESS_KEY_ID / BACKUP_S3_SECRET_ACCESS_KEY
                                  (fall back to the standard AWS_* env / instance profile)
Requires boto3 (backend/requirements-ops.txt, baked into the api image).
"""
from __future__ import annotations

import datetime as dt
import os
import sys


def _client():
    try:
        import boto3
        from botocore.config import Config
    except ImportError:  # pragma: no cover - image always has it
        sys.exit("s3.py: boto3 missing (backend/requirements-ops.txt; rebuild the api image)")
    cfg = {"signature_version": "s3v4", "retries": {"max_attempts": 5, "mode": "standard"}}
    try:
        # botocore >= 1.36 adds CRC checksums by default; several S3-compatible stores
        # (older Spaces / MinIO releases) reject them. Only send them when required.
        config = Config(
            **cfg, request_checksum_calculation="when_required", response_checksum_validation="when_required"
        )
    except TypeError:
        config = Config(**cfg)
    return boto3.client(
        "s3",
        endpoint_url=os.environ.get("BACKUP_S3_ENDPOINT") or None,
        region_name=os.environ.get("BACKUP_S3_REGION") or "us-east-1",
        aws_access_key_id=os.environ.get("BACKUP_S3_ACCESS_KEY_ID") or None,
        aws_secret_access_key=os.environ.get("BACKUP_S3_SECRET_ACCESS_KEY") or None,
        config=config,
    )


def _bucket() -> str:
    bucket = os.environ.get("BACKUP_S3_BUCKET", "").strip()
    if not bucket:
        sys.exit("s3.py: BACKUP_S3_BUCKET is not set")
    return bucket


def _objects(client, bucket: str, prefix: str):
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        yield from page.get("Contents", [])


def log(msg: str) -> None:
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"{stamp} [s3] {msg}", file=sys.stderr)


def cmd_upload(path: str, key: str) -> None:
    client, bucket = _client(), _bucket()
    # ACL stays private (bucket default); never make backups public.
    client.upload_file(path, bucket, key, ExtraArgs={"ContentType": "application/octet-stream"})
    head = client.head_object(Bucket=bucket, Key=key)
    local = os.path.getsize(path)
    if head["ContentLength"] != local:
        sys.exit(f"s3.py: size mismatch after upload of {key}: {head['ContentLength']} != {local}")
    log(f"uploaded s3://{bucket}/{key} ({local} bytes)")


def cmd_download(key: str, path: str) -> None:
    client, bucket = _client(), _bucket()
    client.download_file(bucket, key, path)
    log(f"downloaded s3://{bucket}/{key} -> {path}")


def cmd_ls(prefix: str) -> None:
    client, bucket = _client(), _bucket()
    rows = sorted(_objects(client, bucket, prefix), key=lambda o: o["LastModified"])
    for o in rows:
        print(f"{o['LastModified'].isoformat()} {o['Size']} {o['Key']}")


def cmd_latest(prefix: str, suffix: str) -> None:
    client, bucket = _client(), _bucket()
    keys = sorted(o["Key"] for o in _objects(client, bucket, prefix) if o["Key"].endswith(suffix))
    if not keys:
        sys.exit(f"s3.py: nothing under {prefix}*{suffix}")
    print(keys[-1])


def cmd_prune(prefix: str, days: str) -> None:
    client, bucket = _client(), _bucket()
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=int(days))
    objs = list(_objects(client, bucket, prefix))
    dumps = sorted(o["Key"] for o in objs if o["Key"].endswith(".dump"))
    keep = {dumps[-1], dumps[-1] + ".sha256"} if dumps else set()
    doomed = [o["Key"] for o in objs if o["LastModified"] < cutoff and o["Key"] not in keep]
    for i in range(0, len(doomed), 1000):
        chunk = doomed[i : i + 1000]
        client.delete_objects(Bucket=bucket, Delete={"Objects": [{"Key": k} for k in chunk], "Quiet": True})
    log(f"pruned {len(doomed)} object(s) older than {days}d under {prefix}")


COMMANDS = {
    "upload": (cmd_upload, 2),
    "download": (cmd_download, 2),
    "ls": (cmd_ls, 1),
    "latest": (cmd_latest, 2),
    "prune": (cmd_prune, 2),
}


def main(argv: list[str]) -> None:
    if not argv or argv[0] not in COMMANDS or len(argv) - 1 != COMMANDS[argv[0]][1]:
        sys.exit(__doc__)
    fn, _ = COMMANDS[argv[0]]
    fn(*argv[1:])


if __name__ == "__main__":
    main(sys.argv[1:])
