"""Exercise two workers against a shared, conditional in-memory S3 store."""

import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError
from impresso_cookbook import _wip_heartbeat as heartbeat
from impresso_cookbook import common
from impresso_cookbook import local_to_s3 as upload
from impresso_cookbook import s3_pipeline_support as wip

TARGET = "s3://bucket/news/A-1900.jsonl.bz2"
OUTPUT = "news/A-1900.jsonl.bz2"
LOCK = OUTPUT + ".wip"
ROOT = Path(__file__).resolve().parents[1]


def error(code):
    return ClientError({"Error": {"Code": code}}, "test")


class Store:
    exceptions = SimpleNamespace(ClientError=ClientError)

    def __init__(self):
        self.objects = {}
        self.before_write = None

    def head_object(self, Bucket, Key):
        if Key not in self.objects:
            raise error("404")
        data, modified = self.objects[Key]
        return {
            "LastModified": modified,
            "ETag": '"' + hashlib.md5(data).hexdigest() + '"',
        }

    def get_object(self, Bucket, Key):
        return {**self.head_object(Bucket, Key), "Body": BytesIO(self.objects[Key][0])}

    def check(self, key, match):
        if self.before_write:
            other, self.before_write = self.before_write, None
            other()
        if match is not None:
            if (
                key not in self.objects
                or self.head_object("bucket", key)["ETag"] != match
            ):
                raise error("PreconditionFailed")

    def put_object(self, Bucket, Key, Body, IfMatch=None, IfNoneMatch=None, **kw):
        self.check(Key, IfMatch)
        if IfNoneMatch == "*" and Key in self.objects:
            raise error("412")
        self.objects[Key] = (Body, datetime.now(timezone.utc))
        return self.head_object(Bucket, Key)

    def delete_object(self, Bucket, Key, IfMatch=None):
        self.check(Key, IfMatch)
        self.objects.pop(Key, None)

    def expire(self):
        self.objects[LOCK] = (
            self.objects[LOCK][0],
            datetime.now(timezone.utc) - timedelta(hours=48),
        )

    @property
    def owner(self):
        return json.loads(self.objects[LOCK][0])["lock_id"]

    def acquire(self, owner, force=False):
        return wip.acquire_wip_lock(self, TARGET, 1, lock_id=owner, force=force)


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setattr(wip.socket, "gethostbyname", lambda host: "127.0.0.1")
    return Store()


def test_simultaneous_creation_and_completion(store):
    store.before_write = lambda: store.acquire("B")
    assert store.acquire("A") == 3 and store.owner == "B"
    wip.release_wip_lock(store, TARGET, lock_id="B")
    store.before_write = lambda: store.put_object("bucket", OUTPUT, b"complete")
    assert store.acquire("A") == 2
    assert LOCK not in store.objects


def test_renewal_prevents_stale_takeover(store):
    assert store.acquire("A") == 0
    store.expire()
    store.before_write = lambda: wip.renew_wip(store, TARGET, "A")
    assert store.acquire("B") == 3
    assert store.owner == "A" and store.acquire("B", force=True) == 3


@pytest.mark.parametrize(
    "action", [wip.begin_publication, wip.release_wip_lock, wip.renew_wip]
)
def test_replacement_during_owner_action(store, action):
    store.acquire("A")
    store.expire()
    store.before_write = lambda: store.acquire("B")
    with pytest.raises(wip.OwnershipLost):
        action(store, TARGET, lock_id="A")
    assert store.owner == "B"


def test_publishing_cannot_be_stolen(store):
    store.acquire("A")
    store.expire()
    store.before_write = lambda: wip.begin_publication(store, TARGET, "A")
    assert store.acquire("B") == 3
    store.expire()
    assert store.acquire("B", force=True) == 3
    assert wip.has_active_wip(store, TARGET, 1)
    assert not wip.renew_wip(store, TARGET, "A")
    assert wip.release_wip_lock(store, TARGET, lock_id="A") == 0
    assert LOCK not in store.objects


@pytest.mark.parametrize("released", [True, False])
def test_old_worker_cannot_force_upload(store, monkeypatch, tmp_path, released):
    store.acquire("A")
    store.expire()
    assert store.acquire("B") == 0
    wip.begin_publication(store, TARGET, "B")
    store.put_object("bucket", OUTPUT, b"new")
    if released:
        wip.release_wip_lock(store, TARGET, lock_id="B")
    path = tmp_path / "old"
    path.write_bytes(b"old")
    transfer = Mock()
    monkeypatch.setattr(upload, "upload_with_retries", transfer)
    monkeypatch.setattr(upload, "get_s3_client", lambda: store)
    monkeypatch.setattr(upload, "setup_logging", Mock())
    monkeypatch.setenv("IMPRESSO_WIP_ID", "A")
    monkeypatch.setenv("UPLOAD_RECOVERY_DIR", str(tmp_path / "recovery"))
    monkeypatch.setattr(sys, "argv", ["upload", "--force-overwrite", str(path), TARGET])
    with pytest.raises(SystemExit) as result:
        upload.main()
    assert result.value.code == 1
    transfer.assert_not_called()
    assert store.objects[OUTPUT][0] == b"new"
    assert next((tmp_path / "recovery").rglob("old")).read_bytes() == b"old"


def test_legacy_marker_and_permissions(store):
    store.put_object("bucket", LOCK, b'{"hostname":"legacy"}')
    store.expire()
    assert store.acquire("A") == 3
    assert wip.has_active_wip(store, TARGET, 1)
    store.get_object = Mock(side_effect=error("AccessDenied"))
    with pytest.raises(ClientError):
        store.acquire("A")


def test_watchdog_stops_when_shell_exits(store, monkeypatch):
    store.acquire("A")
    old = store.objects[LOCK]
    wait = Mock(side_effect=[True, False])
    monkeypatch.setattr(heartbeat, "wait_for_renewal", wait)
    monkeypatch.setattr(wip, "build_s3_client", lambda: store)
    heartbeat.watch(123, TARGET, "A", 0.1)
    assert wait.call_args.args == (123, 120)
    assert store.owner == "A" and store.objects[LOCK] != old


def test_unique_temporary_uploads(monkeypatch):
    client = Mock()
    monkeypatch.setattr(common, "calculate_md5", lambda *a, **kw: "ok")
    for _ in range(2):
        assert common.upload_with_retries(client, "source", TARGET)
    keys = [call.args[2] for call in client.upload_file.call_args_list]
    assert keys[0] != keys[1] and all(k.endswith(".tmp") for k in keys)
    assert [call.kwargs["Key"] for call in client.delete_object.call_args_list] == keys
    assert [
        call.kwargs["CopySource"]["Key"] for call in client.copy_object.call_args_list
    ] == keys


@pytest.mark.parametrize("paper", ["ABC", "BL/A"])
@pytest.mark.parametrize("status", [0, 3, 42])
def test_frequency_recipe(paper, status, tmp_path):
    (tmp_path / "build.d").mkdir()
    (tmp_path / "build.d/newspapers.txt").write_text("BL/A\n")
    (tmp_path / "Makefile").write_text(
        f"""
BUILD_DIR := build.d
PYTHON := {sys.executable} -B shim.py
RUN_ID_LINGPROC := run
PATH_LINGPROC_BASE := bucket
include {ROOT}/aggregators_lingproc.mk
"""
    )
    (tmp_path / "shim.py").write_text(
        """
import os,sys
if sys.argv[1] != "-m":
    action = "process"
elif sys.argv[2].endswith("manage_s3_wip"):
    action = sys.argv[3]
else:
    action = "upload"
with open('events','a') as f: print(action,file=f)
if action=="acquire":
    print("owner")
    if os.environ["STATUS"]=="3": sys.exit(3)
else:
    assert os.environ["IMPRESSO_WIP_ID"]=="owner"
    if action=="process": sys.exit(int(os.environ["STATUS"]))
"""
    )
    result = subprocess.run(
        ["remake", f"compute-frequencies-{paper}-fr"],
        cwd=tmp_path,
        env=dict(os.environ, STATUS=str(status)),
        capture_output=True,
        text=True,
    )
    assert result.returncode == (2 if status == 42 else 0), result.stderr
    events = (tmp_path / "events").read_text().splitlines()
    assert (
        events
        == {
            0: ["acquire", "process", "upload", "release"],
            3: ["acquire"],
            42: ["acquire", "process", "release"],
        }[status]
    )


def test_endpoint_probe_rejects_ignored_conditions(store):
    from impresso_cookbook.manage_s3_wip import probe_conditions

    probe_conditions(store, "s3://bucket/probes")
    assert not store.objects
    store.check = lambda *a: None
    with pytest.raises(RuntimeError, match="ignored"):
        probe_conditions(store, "s3://bucket/probes")
    assert not store.objects


def test_ready_never_removes_publication(store, monkeypatch):
    from impresso_cookbook import manage_s3_wip as cli

    store.acquire("A")
    wip.begin_publication(store, TARGET, "A")
    store.put_object("bucket", OUTPUT, b"new")
    store.expire()
    monkeypatch.setattr(cli, "build_s3_client", lambda: store)
    monkeypatch.setattr(cli, "setup_logging", Mock())
    monkeypatch.setattr(sys, "argv", ["manage", "ready", "--s3-target", TARGET])
    with pytest.raises(SystemExit) as result:
        cli.main()
    assert result.value.code == 3 and store.owner == "A"
    wip.release_wip_lock(store, TARGET, lock_id="A")
    cli.main()


def test_switch_requires_bare_match_and_ignores_delete_condition(store):
    from impresso_cookbook.manage_s3_wip import probe_conditions

    store.meta = SimpleNamespace(endpoint_url="https://os.zhdk.cloud.switch.ch/")
    put = store.put_object
    delete = store.delete_object

    def switch_put(IfMatch=None, **kwargs):
        if IfMatch is not None:
            assert '"' not in IfMatch
            IfMatch = f'"{IfMatch}"'
        return put(IfMatch=IfMatch, **kwargs)

    store.put_object = switch_put
    probe_conditions(store, "s3://bucket/probes")
    store.acquire("A")

    def switch_delete(**kwargs):
        assert "IfMatch" not in kwargs
        store.expire()
        assert store.acquire("B", force=True) == 3
        with pytest.raises(wip.OwnershipLost):
            wip.release_wip_lock(store, TARGET, lock_id="A")
        delete(**kwargs)
        assert store.acquire("B") == 0
        raise TimeoutError("lost response")

    store.delete_object = switch_delete
    with pytest.raises(TimeoutError):
        wip.release_wip_lock(store, TARGET, lock_id="A")
    with pytest.raises(wip.OwnershipLost):
        wip.release_wip_lock(store, TARGET, lock_id="A")
    assert store.owner == "B"


def test_release_rejects_retrying_client(store):
    store.acquire("A")
    store.meta = SimpleNamespace(
        config=SimpleNamespace(retries={"total_max_attempts": 3})
    )
    with pytest.raises(ValueError, match="single-attempt"):
        wip.release_wip_lock(store, TARGET, lock_id="A")
    assert store.owner == "A"
