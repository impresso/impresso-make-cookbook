"""Offline upload tests using the real CLI argument parser and Make recipe."""

import os
import time
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from impresso_cookbook import local_to_s3 as upload, s3_to_local_stamps as sync

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def transport(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("UPLOAD_RECOVERY_DIR", raising=False)
    for name in (
        "setup_logging",
        "get_s3_client",
        "upload_with_retries",
        "s3_file_exists",
        "keep_timestamp_only",
        "S3TimestampProcessor",
    ):
        monkeypatch.setattr(upload, name, Mock())
    upload.s3_file_exists.return_value = False
    return upload.upload_with_retries


def run(*args):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "argv", ["upload", *args])
        try:
            upload.main()
        except SystemExit as error:
            return error.code
        return 0


def pairs(*names):
    for name in names:
        Path(name).write_bytes(b"payload")
    return [arg for name in names for arg in (name, "s3://bucket/" + name)]


@pytest.mark.parametrize("log", ["a.jsonl.bz2.log.gz", "a.log.gz"])
def test_failed_content_skips_log_and_continues(transport, log, caplog):
    args = pairs("a.jsonl.bz2", log, "b.jsonl.bz2")
    transport.side_effect = [False, True]
    assert run("--set-timestamp", "--keep-timestamp-only", *args) == 1
    assert [c.args[1] for c in transport.call_args_list] == args[::4]
    upload.keep_timestamp_only.assert_called_once_with(
        "b.jsonl.bz2", mtime_ns=Path("b.jsonl.bz2").stat().st_mtime_ns
    )
    assert upload.S3TimestampProcessor.call_args.kwargs["s3_file"] == args[-1]
    assert "Failed uploads" in caplog.text
    assert Path(args[0]).read_bytes() == b"payload"


@pytest.mark.parametrize("zone", ["UTC", "Europe/Zurich"])
@pytest.mark.parametrize("month", [1, 7])
@pytest.mark.parametrize("truncate", [False, True])
def test_original_file_time_in_utc(transport, monkeypatch, zone, month, truncate):
    from impresso_cookbook.common import keep_timestamp_only

    monkeypatch.setattr(upload, "keep_timestamp_only", keep_timestamp_only)
    args = pairs("a.jsonl.bz2", "a.log.gz")
    client = upload.get_s3_client()
    client.head_object.return_value = {"Metadata": {"other": "retained"}}
    expected = []
    for index, name in enumerate(args[::2]):
        instant = datetime(2025, month, 1, 23, 59, index, tzinfo=timezone.utc)
        ns = int(instant.timestamp()) * 10**9 + 123456789
        os.utime(name, ns=(ns, ns))
        expected.append(
            (Path(name).stat().st_mtime_ns, instant.strftime("%Y-%m-%dT%H:%M:%SZ"))
        )
    options = ["--keep-timestamp-only"] if truncate else []
    try:
        with monkeypatch.context() as patch:
            patch.setenv("TZ", zone)
            time.tzset()
            assert run("--set-timestamp", "--ts-key", "__file__", *options, *args) == 0
    finally:
        time.tzset()

    assert client.copy_object.call_count == 2
    for name, (ns, timestamp), call in zip(
        args[::2], expected, client.copy_object.call_args_list
    ):
        assert Path(name).stat().st_mtime_ns == ns
        assert Path(name).read_bytes() == (b"" if truncate else b"payload")
        assert call.kwargs["Metadata"] == {
            "other": "retained",
            "impresso-last-ts": timestamp,
        }
    upload.S3TimestampProcessor.assert_not_called()


def test_missing_log_prevents_publication(transport):
    args = pairs("a.jsonl.bz2", "a.log.gz")
    Path(args[2]).unlink()
    assert run(*args) == 1
    transport.assert_not_called()


def test_log_only_recovery(transport, caplog):
    args = pairs("a.jsonl.bz2", "a.log.gz")
    transport.side_effect = [True, False, True]
    assert run("--force-overwrite", *args) == 1
    assert all(key in caplog.text for key in args[1::2])
    assert run("--force-overwrite", *args[2:]) == 0
    assert transport.call_args.args[1] == args[2]


def test_successful_skips(transport):
    args = pairs("a.jsonl.bz2", "a.log.gz")
    upload.s3_file_exists.return_value = True
    upload.get_s3_client().head_object.return_value = {
        "Metadata": {"impresso-last-ts": "2099-01-01T00:00:00Z"}
    }
    assert run(*args) == run("--upload-if-newer", *args) == 0
    transport.assert_not_called()
    assert run("--force-overwrite", *args) == 0
    assert transport.call_count == 2


@pytest.mark.parametrize(
    "exists,failed", [(True, False), (False, True), (False, False)]
)
def test_secondary_upload(monkeypatch, transport, exists, failed):
    from impresso_cookbook import common

    monkeypatch.setattr(sync, "get_s3_resource", Mock())
    client = Mock()
    monkeypatch.setattr(sync, "get_s3_client", lambda: client)
    monkeypatch.setattr(common, "s3_file_exists", lambda *a: exists)
    monkeypatch.setattr(common, "calculate_md5", lambda *a, **kw: "digest")
    if failed:
        client.upload_file.side_effect = OSError("offline")
    local, remote = pairs("file")
    args = SimpleNamespace(s3_path=remote, upload_file=local, force_overwrite=False)
    with pytest.raises(SystemExit) as error:
        sync.LocalStampCreator(args).run()
    assert error.value.code == int(failed)
    assert client.upload_file.called != exists


@pytest.mark.parametrize(
    "mode,events",
    [
        ("exists", ["lookup"]),
        ("error", ["lookup"]),
        ("absent", ["lookup", "process", "transfer"]),
        ("locked-run", ["acquire", "process", "publish", "transfer", "release"]),
    ],
)
def test_topics_recipe(tmp_path, mode, events):
    (tmp_path / "impresso_cookbook").symlink_to(ROOT / "lib")
    (tmp_path / "input").mkdir()
    (tmp_path / "input/a.jsonl.bz2").touch()
    (tmp_path / "shim.py").write_text(
        """
from pathlib import Path
import os, sys
from impresso_cookbook import local_to_s3 as cli
def event(name):
    with open("events", "a") as f:
        print(name, file=f)
def lookup(*args):
    event("lookup")
    if os.environ["MODE"] == "error":
        raise OSError("offline")
    return os.environ["MODE"] == "exists"
if sys.argv[2].endswith("local_to_s3"):
    def publish(client, target, lock_id):
        assert target == "s3://bucket/out/a.jsonl.bz2" and lock_id == "test-owner"
        event("publish")
    cli.begin_publication = publish
    cli.get_s3_client = object
    cli.s3_file_exists = lookup if "--s3-file-exists" in sys.argv else lambda *a: False
    cli.upload_with_retries = lambda *a: event("transfer") or False
    del sys.argv[1:3]
    cli.main()
elif sys.argv[2].endswith("manage_s3_wip"):
    if sys.argv[3] == "acquire":
        print("test-owner")
    else:
        assert os.environ["IMPRESSO_WIP_ID"] == "test-owner"
    event(sys.argv[3])
else:
    event("process")
    for flag in ["--output", "--log-file"]:
        Path(sys.argv[sys.argv.index(flag)+1]).write_bytes(b"expensive")
"""
    )
    (tmp_path / "Makefile").write_text(
        f"""
BUILD_DIR := build.d
PYTHON := {sys.executable} -B shim.py
LOGGING_LEVEL := INFO
include {ROOT}/log.mk
include {ROOT}/make_settings.mk
LOCAL_PATH_LINGPROC := input
LOCAL_PATH_TOPICS := out
TOPICS_SKIP_IF_OUTPUT_EXISTS_OPTION := 1
TOPICS_WIP_ENABLED := {'1' if mode == 'locked-run' else ''}
LocalToS3 = s3://bucket/$(1)
include {ROOT}/processing_topics.mk
"""
    )
    target = "out/a.jsonl.bz2"
    result = subprocess.run(
        ["remake", target],
        cwd=tmp_path,
        env=dict(os.environ, MODE=mode),
        capture_output=True,
        text=True,
    )
    assert (tmp_path / "events").read_text().splitlines() == events, result.stderr
    assert (result.returncode == 0) == (mode == "exists")
    assert not (tmp_path / target).exists()
    if "transfer" in events:
        assert (tmp_path / (target + ".log.gz")).exists()
        saved = list((tmp_path / "build.d/recovery").rglob("a.jsonl.bz2"))
        assert len(saved) == 1 and saved[0].read_bytes() == b"expensive"
