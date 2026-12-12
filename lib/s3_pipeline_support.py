#!/usr/bin/env python3

"""Shared S3 readiness and WIP helpers for distributed pipeline stages."""

from __future__ import annotations

import getpass
import json
import logging
import math
import os
import socket
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlparse
from uuid import uuid4

from botocore.exceptions import ClientError
from dotenv import load_dotenv
from impresso_cookbook import get_s3_client, parse_s3_path, s3_file_exists

log = logging.getLogger(__name__)

EXIT_OK = 0
EXIT_NOT_READY = 1
EXIT_OUTPUT_EXISTS = 2
EXIT_LOCKED = 3

load_dotenv()


def build_s3_client() -> Any:
    """Return the configured S3 client."""
    # A replayed DELETE could remove a newer owner's lock after a lost response.
    return get_s3_client(single_attempt=True)


def match_etag(client, etag):
    """SWITCH returns quoted ETags but only accepts bare tags for PUT If-Match."""
    endpoint = getattr(getattr(client, "meta", None), "endpoint_url", "")
    if (urlparse(endpoint).hostname or "").endswith(".cloud.switch.ch"):
        return etag.strip('"')
    return etag


def warn_skipped_build_attempt(
    reason: str,
    s3_target: str,
    local_target: Optional[str] = None,
) -> None:
    """Warn that the current invocation did not build the requested target."""
    if local_target:
        log.warning(
            "Skipping build attempt for %s (%s); local target %s was not built in"
            " this invocation",
            s3_target,
            reason,
            local_target,
        )
    else:
        log.warning(
            "Skipping build attempt for %s (%s); no local artifact was built in"
            " this invocation",
            s3_target,
            reason,
        )


class OwnershipLost(RuntimeError):
    """The caller no longer controls this target."""


def _code(error):
    return str(error.response["Error"]["Code"])


CONFLICT = {"409", "412", "PreconditionFailed", "ConditionalRequestConflict"}


def _read(client, target):
    """Read body, ETag and modification time from the same object version."""
    bucket, key = parse_s3_path(target + ".wip")
    try:
        response = client.get_object(Bucket=bucket, Key=key)
    except ClientError as exc:
        if _code(exc) in {"404", "NoSuchKey", "NotFound"}:
            return None
        raise
    raw = response["Body"].read()
    try:
        info = json.loads(raw)
    except ValueError:
        info = {}
    if not isinstance(info, dict):
        info = {}
    age = (datetime.now(timezone.utc) - response["LastModified"]).total_seconds()
    return info, response["ETag"], age


def _expired(snapshot, hours):
    info, _, seconds = snapshot
    # Only this protocol's processing leases are eligible for automatic takeover.
    # Never steal an in-flight upload or an unknown/legacy marker.
    return (
        info.get("phase") == "processing"
        and bool(info.get("lock_id"))
        and seconds > 3600 * max(hours, float(info["max_age_hours"]))
    )


def _put(client, target, info, etag=None):
    bucket, key = parse_s3_path(target + ".wip")
    # Change the ETag even for two renewals in the same second.
    body = dict(info, revision=uuid4().hex)
    try:
        client.put_object(
            Bucket=bucket,
            Key=key,
            Body=json.dumps(body).encode(),
            ContentType="application/json",
            **({"IfMatch": match_etag(client, etag)} if etag else {"IfNoneMatch": "*"}),
        )
    except ClientError as exc:
        if _code(exc) in CONFLICT:
            raise OwnershipLost(f"WIP changed for {target}") from exc
        raise


def has_active_wip(s3_client: Any, s3_path: str, wip_max_age: float) -> bool:
    """Read-only readiness check. Only an acquiring worker may take over."""
    snapshot = _read(s3_client, s3_path)
    return snapshot is not None and not _expired(snapshot, wip_max_age)


def is_target_ready(s3_client: Any, s3_path: str, wip_max_age: float) -> bool:
    return s3_file_exists(s3_client, s3_path) and not has_active_wip(
        s3_client, s3_path, wip_max_age
    )


def acquire_wip_lock(
    s3_client: Any,
    s3_path: str,
    wip_max_age: float,
    files: Optional[list[str]] = None,
    local_target: Optional[str] = None,
    force: bool = False,
    *,
    lock_id: str,
) -> int:
    """Atomically create a lease or replace exactly the observed expired lease."""
    if not lock_id or not math.isfinite(wip_max_age) or wip_max_age <= 0:
        raise ValueError("A lock ID and a finite positive WIP age are required")
    if not force and s3_file_exists(s3_client, s3_path):
        warn_skipped_build_attempt("output already exists on S3", s3_path, local_target)
        return EXIT_OUTPUT_EXISTS

    snapshot = _read(s3_client, s3_path)
    if snapshot and not _expired(snapshot, wip_max_age):
        owner = snapshot[0]
        warn_skipped_build_attempt(
            f"WIP held by {owner.get('username')} on {owner.get('hostname')} "
            f"({owner.get('phase', 'legacy')}, id={owner.get('lock_id')})",
            s3_path,
            local_target,
        )
        return EXIT_LOCKED

    hostname = socket.gethostname()
    try:
        address = socket.gethostbyname(hostname)
    except OSError:
        address = "127.0.0.1"
    info = {
        "hostname": hostname,
        "ip_address": address,
        "username": getpass.getuser(),
        "start_time": datetime.now(timezone.utc).isoformat(),
        "pid": os.getpid(),
        "target": s3_path,
        "files": files or [],
        "lock_id": lock_id,
        "phase": "processing",
        "max_age_hours": wip_max_age,
    }
    try:
        _put(s3_client, s3_path, info, snapshot[1] if snapshot else None)
    except OwnershipLost:
        log.info("Another worker won the WIP race for %s", s3_path)
        return EXIT_LOCKED
    log.info("Acquired %s.wip id=%s", s3_path, lock_id)
    # A previous worker may have finished and released after the first HEAD.
    try:
        if force or not s3_file_exists(s3_client, s3_path):
            return EXIT_OK
    except Exception:
        release_wip_lock(s3_client, s3_path, lock_id=lock_id)
        raise
    release_wip_lock(s3_client, s3_path, lock_id=lock_id)
    return EXIT_OUTPUT_EXISTS


def _owned(snapshot, target, lock_id):
    if not lock_id or not snapshot or snapshot[0].get("lock_id") != lock_id:
        raise OwnershipLost(f"Lost WIP ownership for {target}")
    return snapshot


def renew_wip(client, target, lock_id):
    info, etag, _ = _owned(_read(client, target), target, lock_id)
    if info["phase"] != "processing":
        return False
    _put(client, target, info, etag)
    return True


def begin_publication(client, target, lock_id):
    """Exclude takeover across data, diagnostics, logs and metadata writes."""
    for _ in range(3):
        info, etag, _ = _owned(_read(client, target), target, lock_id)
        if info["phase"] != "processing":
            raise OwnershipLost(f"Already publishing {target}")
        try:
            _put(client, target, dict(info, phase="publishing"), etag)
            return
        except OwnershipLost:
            # A final heartbeat may have raced us. Revalidate before retrying.
            continue
    raise OwnershipLost(f"Could not reserve publication for {target}")


def release_wip_lock(s3_client: Any, s3_path: str, *, lock_id: str) -> int:
    """Never delete a replacement, even if ownership changes during release."""
    bucket, key = parse_s3_path(s3_path + ".wip")
    for _ in range(3):
        snapshot = _read(s3_client, s3_path)
        if not snapshot:
            return EXIT_OK
        info, etag, _ = _owned(snapshot, s3_path, lock_id)
        if info.get("phase") not in {"processing", "publishing"}:
            raise OwnershipLost(
                f"Release already in progress or unknown phase for {s3_path}"
            )
        retries = getattr(
            getattr(getattr(s3_client, "meta", None), "config", None), "retries", {}
        )
        if retries.get("total_max_attempts", 1) != 1:
            raise ValueError(
                "WIP release requires a single-attempt client from build_s3_client()"
            )
        # SWITCH ignores DELETE If-Match. Only the winner of this conditional
        # transition may delete, and nobody may replace a releasing marker.
        try:
            _put(s3_client, s3_path, dict(info, phase="releasing"), etag)
        except OwnershipLost:
            continue
        s3_client.delete_object(Bucket=bucket, Key=key)
        log.info("Released %s.wip id=%s", s3_path, lock_id)
        return EXIT_OK
    raise OwnershipLost(f"Could not reserve release for {s3_path}")
