"""Stamp safety and scope checks with a local filesystem and fake inventories."""

import bz2
import os
import subprocess
import sys
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import smart_open
from impresso_cookbook import s3_to_local_stamps as sync

ROOT = Path(__file__).resolve().parents[1]
DATE = datetime(2020, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
def inventory(tmp_path, monkeypatch):
    def make(keys=(), mode="per-file", scope="tree", no_bucket=False, **options):
        resource = Mock()
        client = resource.meta.client
        resource.Bucket().objects.filter.return_value = [
            SimpleNamespace(key=k) for k in keys
        ]
        client.get_paginator().paginate.return_value = [
            {"Contents": [{"Key": k} for k in keys]}
        ]
        for c in (client, resource.Object().meta.client):
            c.head_object.return_value = {"LastModified": DATE}
        monkeypatch.setattr(sync, "get_s3_resource", lambda: resource)
        monkeypatch.setattr(sync, "get_s3_client", lambda: client)
        prefix = "news/A-1900" if scope == "year" else "news"
        args = SimpleNamespace(
            local_dir=str(tmp_path),
            s3_path="s3://bucket/" + prefix,
            stamp_mode=mode,
            sync_scope=scope,
            file_extensions=["jsonl.bz2", "json", "log.gz", "done"],
            no_bucket=no_bucket,
            remove_dangling_stamps=True,
            directory_level=1,
            upload_file=None,
            list_files=False,
            write_content=False,
        )
        vars(args).update(options)
        base = tmp_path / ("" if no_bucket else "bucket") / "news"
        base.mkdir(parents=True, exist_ok=True)
        return sync.LocalStampCreator(args), base

    return make


@pytest.mark.parametrize("listed", [True, False])
@pytest.mark.parametrize("data", [bz2.compress(b"dry run"), b"x" * 14])
def test_payload_collision(inventory, listed, data):
    job, base = inventory(["news/A.jsonl.bz2"] if listed else [])
    path = base / "A.jsonl.bz2"
    path.write_bytes(data)
    job.s3_resource.Object().get.return_value = {"Body": BytesIO(b"different")}
    with pytest.raises(FileExistsError, match="A.jsonl"):
        job.run()
    assert path.read_bytes() == data


def test_retained_output_verified(inventory):
    job, base = inventory(["news/A.jsonl.bz2"])
    path = base / "A.jsonl.bz2"
    data = bz2.compress(b"retained")
    path.write_bytes(data)
    job.s3_resource.Object().get.return_value = {"Body": BytesIO(data)}
    job.run()
    assert path.read_bytes() == data and path.stat().st_mtime == DATE.timestamp()


def test_reocr_refresh(inventory):
    job, base = inventory(["news/A.done"], write_content=True)
    path = base / "A.done"
    path.write_text("old")
    job.s3_resource.Object().get.return_value = {"Body": BytesIO(b"updated")}
    job.run()
    assert path.read_text() == "updated"


@pytest.mark.parametrize("no_bucket", [True, False])
@pytest.mark.parametrize("mode", ["per-file", "per-directory"])
@pytest.mark.parametrize("scope", ["tree", "year"])
def test_scope_and_idempotence(inventory, no_bucket, mode, scope):
    directory = mode == "per-directory"
    suffix = ".stamp" if directory else ".jsonl.bz2"
    key = "news/A-1900" + ("/issue" if directory else "") + ".jsonl.bz2"
    job, base = inventory(
        [key, key.replace("1900", "19000"), key.replace("news/", "news2/")],
        mode,
        scope,
        no_bucket,
    )
    path = base / ("A-1900" + suffix)
    sibling = base / ("A-1901" + suffix)
    sibling.touch()
    stats = base / "stats.json"
    stats.touch()
    job.run()
    assert path.stat().st_mtime == DATE.timestamp()
    assert sibling.exists() == (scope == "year")
    assert stats.exists() == (directory or scope == "year")
    assert not (base.parent / "news2").exists()
    assert (base / ("A-19000" + suffix)).exists() == (scope == "tree")
    job.run()
    assert job.stats["files_unchanged"] >= 1
    empty, _ = inventory([], mode, scope, no_bucket)
    empty.run()
    assert not path.exists()
    assert sibling.exists() == (scope == "year")


def test_legacy_and_new_markers(inventory):
    job, base = inventory(["news/A-1900.log.gz"], scope="year")
    old = base / "A-1900-issues.jsonl.bz2"
    with smart_open.open(str(old), "w") as f:
        f.write("")
    assert old.read_bytes() == bz2.compress(b"")
    job.run()
    assert not old.exists()
    assert (base / "A-1900.log.gz").stat().st_size == 0


def test_ambiguous_empty_output(inventory):
    job, base = inventory([], protect_empty_bz2=True)
    path = base / "A.jsonl.bz2"
    path.write_bytes(bz2.compress(b""))
    with pytest.raises(FileExistsError):
        job.run()
    assert path.exists()


@pytest.mark.parametrize("mode", ["per-file", "per-directory"])
def test_partial_listing_never_prunes(inventory, mode):
    job, base = inventory([], mode)
    path = base / ("A.stamp" if mode == "per-directory" else "A.json")
    path.touch()

    def interrupted():
        yield {} if mode == "per-directory" else SimpleNamespace(key="news/ignored.txt")
        raise OSError("page two")

    job.s3_resource.Bucket().objects.filter.return_value = interrupted()
    job.s3_resource.meta.client.get_paginator().paginate.return_value = interrupted()
    with pytest.raises(OSError, match="page two"):
        job.run()
    assert path.exists()


def test_symlink_and_cleanup_error(inventory, monkeypatch):
    job, base = inventory()
    target = base.parent / "other"
    target.touch()
    link = base / "A.json"
    link.symlink_to(target)
    job.run()
    assert link.is_symlink() and target.exists()
    (base / "B.json").touch()

    def fail(*a, **kw):
        raise PermissionError("denied")

    monkeypatch.setattr(os, "remove", fail)
    with pytest.raises(PermissionError):
        job.run()


def test_symlink_parent(inventory):
    job, base = inventory(["news/sub/A.json"])
    (base / "sub").symlink_to(base.parent)
    with pytest.raises(OSError):
        job.run()
    assert not (base.parent / "A.json").exists()


@pytest.mark.parametrize("mode", ["file", "directory"])
def test_make_marker_only_after_success(tmp_path, mode):
    (tmp_path / "impresso_cookbook").symlink_to(ROOT / "lib")
    (tmp_path / "shim.py").write_text(
        """
import runpy, sys
from unittest.mock import Mock
import impresso_cookbook as c
c.get_s3_resource = Mock()
c.get_s3_resource().Bucket().objects.filter.return_value = []
c.get_s3_client = Mock()
c.get_s3_client().get_paginator().paginate.return_value = [{}]
del sys.argv[:2]
runpy.run_module("impresso_cookbook.s3_to_local_stamps", run_name="__main__")
"""
    )
    (tmp_path / "Makefile").write_text(
        f"""
PYTHON := {sys.executable} -B shim.py
NEWSPAPER := BL/A
NEWSPAPER_YEAR := 1900
BUILD_DIR := build.d
include {ROOT}/newspaper_list.mk
.PHONY: force
checked: force
\t$(call sync_year_aware_per_{mode}_stamps,s3://bucket/news,$@,{"A," if mode=="directory" else ""}--remove-dangling-stamps)
"""
    )
    base = tmp_path / "build.d/bucket/news"
    base.mkdir(parents=True)
    path = base / ("A-1900.stamp" if mode == "directory" else "A-1900.jsonl.bz2")
    path.write_bytes(b"pending")
    marker = tmp_path / "checked"
    marker.touch()
    os.utime(marker, (1, 1))

    def make():
        return subprocess.run(
            ["remake", "checked"], cwd=tmp_path, capture_output=True, text=True
        )

    failed = make()
    assert (
        failed.returncode
        and marker.stat().st_mtime == 1
        and path.read_bytes() == b"pending"
    )
    path.write_bytes(b"")
    result = make()
    assert result.returncode == 0, result.stderr
    assert marker.stat().st_mtime > 1 and not path.exists()


def test_copy_time_does_not_replace_creation_time(inventory):
    job, base = inventory(["news/A.json"])
    client = job.s3_resource.Object().meta.client
    for year in (2024, 2026):
        client.head_object.return_value = {
            "LastModified": DATE.replace(year=year),
            "Metadata": {"impresso-last-ts": "2020-01-01T00:00:00Z"},
        }
        job.run()
        assert (base / "A.json").stat().st_mtime == DATE.timestamp()
    assert job.stats["files_unchanged"] == 1


def test_cleanup_opt_in_and_exact_extension(inventory):
    job, base = inventory(remove_dangling_stamps=False)
    path = base / "A.json"
    other = base / "unrelatedjson"
    path.touch()
    other.touch()
    job.run()
    assert path.exists()
    job.args.remove_dangling_stamps = True
    job.run()
    assert other.exists() and not path.exists()


def test_named_legacy_gzip_marker_is_preserved(inventory):
    job, base = inventory(["news/A.log.gz"])
    path = base / "A.log.gz"
    with smart_open.open(str(path), "w") as stream:
        stream.write("")
    data = path.read_bytes()
    job.run()
    assert path.read_bytes() == data and path.stat().st_mtime == DATE.timestamp()
    job.s3_resource.Object().get.assert_not_called()
    empty, _ = inventory()
    with pytest.raises(FileExistsError):
        empty.run()
    assert path.read_bytes() == data
