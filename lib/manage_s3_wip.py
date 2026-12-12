#!/usr/bin/env python3

"""Acquire or release S3 WIP locks for distributed pipeline stages."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from botocore.exceptions import ClientError
from impresso_cookbook import parse_s3_path, setup_logging

from .s3_pipeline_support import (
    acquire_wip_lock,
    build_s3_client,
    is_target_ready,
    match_etag,
    release_wip_lock,
    warn_skipped_build_attempt,
)


def probe_conditions(client, prefix):
    """Check server enforcement on one disposable key, never a real lock."""
    bucket, key = parse_s3_path(
        prefix.rstrip("/") + "/wip-probe-" + uuid4().hex + ".tmp"
    )
    obj = {"Bucket": bucket, "Key": key}
    log_path = f"s3://{bucket}/{key}"
    print(f"Testing conditional requests on {log_path}", flush=True)
    first = client.put_object(**obj, Body=b"first", IfNoneMatch="*")["ETag"]
    try:
        second = client.put_object(
            **obj, Body=b"second", IfMatch=match_etag(client, first)
        )["ETag"]
        if first == second:
            raise RuntimeError("WIP updates require changing ETags")
        for operation, options in [
            (client.put_object, {"IfNoneMatch": "*", "Body": b"unexpected"}),
            (
                client.put_object,
                {"IfMatch": match_etag(client, first), "Body": b"unexpected"},
            ),
        ]:
            try:
                operation(**obj, **options)
            except ClientError as exc:
                if str(exc.response["Error"]["Code"]) not in {
                    "412",
                    "PreconditionFailed",
                }:
                    raise
            else:
                raise RuntimeError(f"Endpoint ignored a condition on {log_path}")
        if client.get_object(**obj)["Body"].read() != b"second":
            raise RuntimeError("Conditional requests changed protected content")
        client.delete_object(**obj)
        try:
            client.head_object(**obj)
        except ClientError as exc:
            if str(exc.response["Error"]["Code"]) not in {
                "404",
                "NotFound",
                "NoSuchKey",
            }:
                raise
        else:
            raise RuntimeError("Probe cleanup failed")
    except Exception:
        # Only the UUID-scoped probe key we just created is disposable.
        client.delete_object(**obj)
        raise
    print("Conditional create, replacement and single-delete cleanup checks passed.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Manage S3 work-in-progress locks for distributed processing."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    probe = subparsers.add_parser(
        "probe", help="Test conditions on a disposable object."
    )
    probe.add_argument("--s3-prefix", required=True)

    acquire_parser = subparsers.add_parser(
        "acquire",
        help=(
            "Acquire a WIP lock for an S3 target. Exits 0 when acquired, 2 when the"
            " output already exists, 3 when another worker owns the lock."
        ),
    )
    acquire_parser.add_argument(
        "--s3-target",
        required=True,
        help="S3 target path to protect with a .wip file.",
        metavar="S3_PATH",
    )
    acquire_parser.add_argument(
        "--wip-max-age",
        type=float,
        default=24,
        help="Maximum age in hours before a WIP file is considered stale.",
    )
    acquire_parser.add_argument(
        "--files",
        nargs="*",
        default=[],
        help="Optional local or S3 files associated with the lock.",
        metavar="PATH",
    )
    acquire_parser.add_argument(
        "--local-target",
        help="Optional local target path that this lock acquisition guards.",
        metavar="PATH",
    )
    acquire_parser.add_argument(
        "--force",
        action="store_true",
        help=(
            "Force lock acquisition even if S3 output already exists (for"
            " --force-overwrite scenarios)."
        ),
    )

    lifetime = acquire_parser.add_mutually_exclusive_group(required=True)
    lifetime.add_argument(
        "--no-heartbeat",
        action="store_true",
        help="Manual acquisition without a recipe watchdog.",
    )
    lifetime.add_argument(
        "--watch-pid", type=int, help="Renew while this recipe shell is running."
    )
    release_parser = subparsers.add_parser(
        "release",
        help="Release the .wip file for an S3 target if present.",
    )
    release_parser.add_argument(
        "--s3-target",
        required=True,
        help="S3 target path whose .wip file should be removed.",
        metavar="S3_PATH",
    )

    release_parser.add_argument(
        "--lock-id",
        default=os.getenv("IMPRESSO_WIP_ID"),
        help="ID printed by acquire (defaults to IMPRESSO_WIP_ID).",
    )

    ready = subparsers.add_parser(
        "ready", help="Check prerequisites without changing locks."
    )
    ready.add_argument("--s3-target", action="append", required=True)
    ready.add_argument("--wip-max-age", type=float, default=24)
    ready.add_argument("--local-target")

    for subparser in [acquire_parser, release_parser, ready]:
        subparser.add_argument(
            "--log-file",
            dest="log_file",
            help="Write log to FILE",
            metavar="FILE",
        )
        subparser.add_argument(
            "--log-level",
            default="INFO",
            choices=["DEBUG", "INFO", "WARNING", "ERROR"],
            help="Logging level (default: %(default)s)",
        )

    args = parser.parse_args()

    if args.command == "probe":
        probe_conditions(build_s3_client(), args.s3_prefix)
        return

    setup_logging(args.log_level, args.log_file)
    s3_client = build_s3_client()

    if args.command == "ready":
        for target in args.s3_target:
            if not is_target_ready(s3_client, target, args.wip_max_age):
                warn_skipped_build_attempt(
                    "prerequisite missing or locked", target, args.local_target
                )
                raise SystemExit(3)
        return

    if args.command == "release":
        if not args.lock_id:
            parser.error("release requires --lock-id or IMPRESSO_WIP_ID")
        raise SystemExit(
            release_wip_lock(s3_client, args.s3_target, lock_id=args.lock_id)
        )

    if args.watch_pid is not None and args.watch_pid <= 1:
        parser.error("--watch-pid must identify a running recipe shell")
    lock_id = uuid4().hex
    result = acquire_wip_lock(
        s3_client,
        args.s3_target,
        args.wip_max_age,
        files=args.files,
        local_target=args.local_target,
        force=args.force,
        lock_id=lock_id,
    )
    if result:
        raise SystemExit(result)
    try:
        if args.watch_pid is not None:
            # No inherited pipes: Make captures stdout for the owner ID.
            subprocess.Popen(
                [
                    sys.executable,
                    str(Path(__file__).with_name("_wip_heartbeat.py")),
                    str(args.watch_pid),
                    args.s3_target,
                    lock_id,
                    str(args.wip_max_age),
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        print(lock_id, flush=True)
    except Exception:
        release_wip_lock(s3_client, args.s3_target, lock_id=lock_id)
        raise


if __name__ == "__main__":
    main()
