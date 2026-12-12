# Cookbook reliability implementation plan

## Current status

Phases 1–4 are implemented. The [S3 conditional request probe](README.md#rolling-out-ownership-checks)
and a synthetic year-scoped upload and sync passed on SWITCH. Run a small
real newspaper-year trial before expanding a production rollout. Keep the
worker versions synchronized during rollout. Phase 5 remains proposed.

| Phase | Commit | Regression coverage |
|---|---|---|
| Transfer failures | `3a28f38` | [Upload status](tests/test_upload_status.py) |
| Stamp protection | `87f52b2` | [Stamp sync](tests/test_stamp_sync.py) |
| File-derived timestamps | `849eeb9` | [Upload status](tests/test_upload_status.py) |
| Lock ownership | `ae6a042` | [Concurrent workers](tests/test_wip_ownership.py) and [Make recipes](tests/test_processing_wip.py) |

The findings below describe the original checkout at `e69fdb1`.
The delivery steps for phases 1–4 serve as acceptance criteria for future changes.

## Reassessment

| Original finding | Revised judgment and evidence |
|---|---|
| Upload failures | **Highest priority.** In [local_to_s3.py](lib/local_to_s3.py) a mocked retry result of `False` produced a failed summary and exit 0. Missing files and some exceptions already fail correctly. [Existing recipe tests](tests/test_processing_wip.py) fake the entire CLI, so they cannot catch this. A failed upload can leave a local output looking current. |
| Local data loss | **High impact, exposure depends on local state.** S3 is authoritative and many outputs are disposable. Still, [cleanup](lib/s3_to_local_stamps.py) deleted a valid unlisted compressed file, despite help promising empty files only. With a listed key and changed mtime, [stamp creation](lib/s3_to_local_stamps.py) replaced a 48-byte payload with a 14-byte empty bzip2 stream. Disabling cleanup alone leaves this second path open. |
| Stale markers | **Confirmed where cleanup is requested.** A narrowed file prefix left an orphan behind because [the walk](lib/s3_to_local_stamps.py) starts at a nonexistent directory. A successful empty [directory listing](lib/s3_to_local_stamps.py) returned before cleanup. These can leave missing S3 inputs or outputs appearing present. |
| Timestamps | **Confirmed for file-derived metadata.** With TZ=Europe/Zurich, 2024-01-01 00:00 UTC was serialized as 01:00Z. With truncation, the mtime also changed to the upload time. [Lingproc](aggregators_lingproc.mk) combines both options. Record-derived timestamps take a different path. |
| WIP ownership | **High under overlap, conditional on timing.** [Acquisition](lib/s3_pipeline_support.py) already uses conditional creation. Release and stale cleanup delete by key alone. A late worker can remove its successor's lock. This is a code-level race, not an observed production incident. The [legacy aggregator](aggregators_lingproc.mk) also uses a separate, unconditional writer. |
| CLI mismatch | **Real, lower priority.** The [installed script](lib/pyproject.toml) invokes an existence checker. Cookbook recipes use the working module parser. Changing the console interface without compatibility tests risks breaking users. |
| Shell settings | **Portability issue.** GNU Make 4.4.1 selected /bin/sh here. A failed pipeline stopped the recipe under local sh and Bash, but explicit dash continued. A global shell change could break parent recipes that capture nonzero statuses. |
| Performance and duplication | **Deferred.** Both stamp modes read custom timestamps using HEAD. Removing those calls can change dependency ordering. No benchmark yet establishes a bottleneck. Recipe differences include logging, dry runs, multiple outputs and retained data. |

## Delivery sequence

### 1. Propagate transfer failures through Make

Files — [local_to_s3.py](lib/local_to_s3.py), [common.py](lib/common.py), [s3_to_local_stamps.py](lib/s3_to_local_stamps.py), [processing_topics.mk](processing_topics.mk). See [upload tests](tests/test_upload_status.py).

1. Run the real CLI against a fake client and inject retry exhaustion. Check the process status, summary, local bytes and calls to the metadata and truncation helpers. Cover content failure, log failure after content success, mixed batches, existing objects, up-to-date objects and forced replacement.
2. Preserve the summary and current successful skips. Exit 1 if any requested transfer fails. Skip the corresponding log after content failure. Never truncate a failed file. Prevalidate required pairs before publishing content. Test both `file.jsonl.bz2.log.gz` and lingproc's `file.log.gz` naming.
3. Fix the secondary `--upload-file` path, which exits 0 regardless of the helper result. Distinguish skipped, uploaded and failed internally. Preserve the public boolean helper for existing callers.
4. Use `--exit-2-if-exists` in the topics preflight with WIP disabled. Its current convention conflates absence and lookup errors. Test 0 proceeds, 2 skips and 1 fails. Keep the separate WIP exit 3 convention.
5. Exercise a real Make recipe with the real uploader and stubbed transport. Verify failure reaches Make, the lock release is attempted once, and the failed target cannot suppress a retry. Account for explicit recipe removal and `.DELETE_ON_ERROR`. Retain diagnostic logs. For expensive outputs that must survive retries, move the completed local payload to a recovery directory outside the target tree before returning failure. Test that sync cannot mistake this copy for a stamp.

**Partial success** — A content object may exist when its log fails. Return failure and name both keys. Document a targeted log-only retry using the retained log after confirming it belongs to that output. Test it without replacing content. An ordinary rerun can skip existing content and never repair the log. Avoid automatic remote deletion.

### 2. Protect payloads, then correct cleanup scope

Files — [s3_to_local_stamps.py](lib/s3_to_local_stamps.py), [newspaper_list.mk](newspaper_list.mk), [sync_topics.mk](sync_topics.mk), [sync_consolidatedcanonical.mk](sync_consolidatedcanonical.mk), [sync_reocr.mk](sync_reocr.mk). See [stamp tests](tests/test_stamp_sync.py).

1. Centralize marker recognition for stamp-only writes and removals. Restrict candidates to configured names inside the selected tree. Accept zero-byte regular files and the exact legacy empty bzip2 encoding where appropriate. Size alone is insufficient. Skip symlinks. Treat compressed empty data as ambiguous where valid empty outputs are expected. Test actual smart_open output for gzip and bzip2.
2. Preserve unexpected payloads. Report the path and fail sync on an unresolved collision so Make cannot trust it as a marker. Keep explicit `--write-content` refreshes for reOCR. Test retained mediaagencies output, dry-run files and unpublished results before enabling this default. For retained outputs, allow verified matching data to remain in place. Document how to move conflicting files aside and retry.
3. Pass explicit scope from the year-aware helpers. For a full newspaper, walk only its directory. For a selected year, inspect only matching filenames in the parent, with a year boundary and configured suffixes. In directory mode include the sibling `.stamp`. Preserve other years, providers, newspaper-level statistics, logs outside scope and `.last_synced` files.
4. Reconcile an empty successful inventory. On a failed or interrupted listing, abort without pruning or advancing the sync marker. Propagate cleanup errors. Keep cleanup opt-in and preserve unchanged mtimes.

**Acceptance** — Test full and narrowed sync, both bucket layouts, both marker modes, adjacent years, similar names, empty results and errors on page two. Run twice and verify the second pass changes no current data stamps. Confirm failed sync does not advance the marker via the actual Make helper.

### 3. File-derived timestamps

The intentionally coarse `impresso-last-ts` metadata represents the creation time recorded in the data. A copy can give the S3 object a new `LastModified` without changing that logical timestamp. Preserve the existing metadata precision and the precedence of record-derived timestamps. Keep `LastModified` as the fallback when metadata is absent.

The uploader now captures the original mtime before transfer, preserves it on local stamps and formats file-derived metadata in UTC at whole-second precision. Offline tests cover UTC and Europe/Zurich in January and July, with and without truncation. The sync test covers copies with changed LastModified.

Historical metadata, the fallback for missing record timestamps, comparison policies and metadata write error handling remain unchanged.

### 4. Make WIP ownership safe across workers

Files — [s3_pipeline_support.py](lib/s3_pipeline_support.py), [manage_s3_wip.py](lib/manage_s3_wip.py), [local_to_s3.py](lib/local_to_s3.py), [aggregators_lingproc.mk](aggregators_lingproc.mk), all acquiring processing recipes.

1. Model two workers with a deterministic fake S3 client. Interleave stale observation, replacement, delayed release, simultaneous acquire and completion between output check and acquisition. Include permission errors and forced rebuilds.
2. Give each acquisition a unique ID in the body. Pass the acquired ID to publication and release through the recipe shell’s exported `IMPRESSO_WIP_ID`. Recheck output after acquisition unless forced. Preserve acquire statuses 0, 2 and 3. Use unique temporary upload keys per attempt in [common.py](lib/common.py).
3. Require an ETag-matched PUT for takeover and for entering the exclusive release phase. SWITCH ignores conditional deletion. Permit only the winner to delete once, without SDK retries. Verify endpoint behavior on disposable keys in a dedicated test prefix before rollout. If the probe fails, stop the distributed rollout. The cookbook does not provide an unconditional fallback.
4. Assess jobs longer than the configured maximum age. Renew leases or disable automatic expiry for those stages. Check ownership before publication. Conditional lock deletion alone cannot prevent a stale writer publishing after takeover. Require a storage-enforced publication guard or exclude overlapping takeover during publication.
5. Migrate legacy aggregator calls and all release branches, including failure paths. Drain old workers before enabling takeover. Avoid mixed clients capable of unconditional deletion. Test that worker A cannot release B's lock or overwrite B's output after replacement.

### 5. Compatibility, CI and optional simplification

- Route console and module entrypoints through one tested dispatcher. Preserve existing checker flags and statuses. Check both installed commands in a clean environment.
- Exercise the actual settings fragment under default sh, Bash and dash. Use explicit error handling where a pipeline failure matters. Respect parent overrides. Test Make dry runs, expected skip codes and collection logging before changing global defaults.
- Run offline tests from the checkout in CI. Existing Make tests invoke `remake` directly. Make the binary selectable and exercise GNU Make 4+. Replace the optional parent dependency with a minimal fixture while retaining a separate integration check.
- After the tests pass, extract common recipe steps in two closely matching pipelines first. Compare emitted arguments, status, logs and target retention. Keep specialized stages separate where that is clearer.
- Measure LIST, HEAD, elapsed time and resulting mtimes on representative file and directory workloads. Only offer listing-only sync for pipelines explicitly using S3 LastModified. Keep metadata-aware sync as the default.

## Validation and release

Run from the cookbook root with the project dependencies, pytest and `remake` installed.
The test fixture imports the checkout directly.

```sh
.venv/bin/python -B -m pytest -q -rs -p no:cacheprovider tests
git diff --check
```

The initial ownership implementation passed 102 tests and 129 subtests in a temporary
topics parent layout with the pinned S3 libraries. A standalone checkout skips
the optional parent test. These tests do not establish endpoint compatibility.

Follow [the release process](RELEASE_PROCESS.md) before tagging. Test a matching
package and submodule on one newspaper year. Check output, log, metadata,
local markers and WIP removal. Stop on unexpected changes or ownership errors.
Pause workers before rollback and preserve local evidence for reconciliation.
