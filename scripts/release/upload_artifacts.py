from __future__ import annotations

import argparse
import mimetypes
import os
from pathlib import Path
from types import ModuleType
from typing import cast


def load_boto3() -> ModuleType:
    try:
        import boto3  # type: ignore
    except Exception as exc:
        raise RuntimeError("boto3 is required for upload_artifacts.py") from exc
    return cast(ModuleType, boto3)


def infer_content_type(path: Path) -> str:
    content_type, _ = mimetypes.guess_type(str(path))
    return content_type or "application/octet-stream"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Upload artifacts to S3-compatible storage.")
    parser.add_argument(
        "--file", action="append", required=True, help="File to upload (repeatable)"
    )
    parser.add_argument("--bucket", help="Bucket name")
    parser.add_argument("--endpoint", help="S3 endpoint URL")
    parser.add_argument("--region", default="auto", help="S3 region")
    parser.add_argument("--access-key", help="Access key")
    parser.add_argument("--secret-key", help="Secret key")
    parser.add_argument("--prefix", default="", help="Key prefix in bucket")
    parser.add_argument("--base-dir", help="Base directory to preserve relative paths")
    parser.add_argument(
        "--cache-control",
        help="Cache-Control header value (defaults to R2_CACHE_CONTROL or immutable)",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Set Cache-Control to no-cache (overrides --cache-control)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Only print upload actions")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    bucket = args.bucket or os.environ.get("R2_BUCKET")
    endpoint = args.endpoint or os.environ.get("R2_ENDPOINT")
    access_key = args.access_key or os.environ.get("R2_ACCESS_KEY_ID")
    secret_key = args.secret_key or os.environ.get("R2_SECRET_ACCESS_KEY")
    region = args.region or os.environ.get("R2_REGION", "auto")
    cache_control = (
        args.cache_control
        or os.environ.get("R2_CACHE_CONTROL")
        or "public, max-age=31536000, immutable"
    )
    if args.no_cache:
        cache_control = "no-cache"

    if not bucket or not endpoint or not access_key or not secret_key:
        raise RuntimeError("Missing S3 credentials (bucket/endpoint/access/secret)")

    boto3 = load_boto3()
    client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=region,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
    )

    base_dir = Path(args.base_dir).resolve() if args.base_dir else None
    prefix = args.prefix.strip("/")

    for item in args.file:
        path = Path(item).resolve()
        if not path.exists() or not path.is_file():
            raise RuntimeError(f"File not found: {path}")

        if base_dir and base_dir in path.parents:
            key = str(path.relative_to(base_dir)).replace("\\", "/")
        else:
            key = path.name

        if prefix:
            key = f"{prefix}/{key}"

        if args.dry_run:
            print(f"DRY RUN: {path} -> s3://{bucket}/{key}")
            continue

        content_type = infer_content_type(path)
        extra_args = {"ContentType": content_type}
        if cache_control:
            extra_args["CacheControl"] = cache_control
        client.upload_file(
            str(path),
            bucket,
            key,
            ExtraArgs=extra_args,
        )
        print(f"Uploaded {path} -> s3://{bucket}/{key}")


if __name__ == "__main__":
    main()
