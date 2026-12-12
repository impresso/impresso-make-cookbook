# Impresso Make Cookbook v3.0.0

Released 2026-12-12 · [Changes since v2.0.0](https://github.com/impresso/impresso-make-cookbook/compare/v2.0.0...v3.0.0)

Long-running newspaper years now renew their processing locks. A worker that
loses ownership cannot publish its results or release the replacement lock.
The release also changes the media agencies pipeline and the upload CLI.

## Breaking changes and migration

1. **Drain the old workers.** Upgrade the Make fragments and the installed
   Python package to v3.0.0 together on every host. Update the submodule
   and pin the package to the same tag in the parent dependency file.
   Avoid mixing old cleanup scripts or unlocked writers with the new workers.
2. **Update custom recipes.** Replace the uploader's removed `--create-wip`
   and `--remove-wip` flags with `manage_s3_wip acquire` and `release`.
   Pass the recipe shell PID with `--watch-pid` or choose `--no-heartbeat`
   for manual use. Export the returned ID as `IMPRESSO_WIP_ID` through upload
   and release. Pass the protected output first. Python callers should use
   `build_s3_client()` from `s3_pipeline_support` for lock operations.
   See the [topics recipe](https://github.com/impresso/impresso-make-cookbook/blob/v3.0.0/processing_topics.mk).
3. **Rename media sources includes and targets.** Replace `mediasources`
   with `mediaagencies` in the paths, setup, sync, processing and aggregator
   fragment names. Replace `mediasources-target` with `mediaagencies-target`.
   Review the `MEDIAAGENCIES` settings, default v2.1.0 model and S3 run paths.
4. **Verify storage and start small.** Run the [endpoint probe](https://github.com/impresso/impresso-make-cookbook/blob/v3.0.0/README.md#rolling-out-ownership-checks)
   on a writable test prefix. Check one newspaper year before expanding.
   A stranded publishing, releasing or legacy marker requires manual review.
   Age alone cannot establish that it is safe to remove.

## Reliability

- A watchdog renews processing locks at one third of the timeout, capped
  at ten minutes. Conditional writes protect takeover, publication and
  release. SWITCH ignores DELETE conditions, so release first reserves an
  exclusive state and then issues a single delete without automatic retries.
- Upload attempts have unique temporary keys. Failed transfers return exit
  code 1. Make requests recovery copies under `$(BUILD_DIR)/recovery`.
  If only the log failed, retry it separately.
- Stamp-only sync preserves local payloads, checks retained files against S3
  and stops on conflicts. Year-scoped cleanup reconciles missing markers,
  including after an empty listing.
- File-derived timestamps use UTC. Local stamps preserve original file times.
  Record-derived `impresso-last-ts` keeps its existing whole-second resolution.

## Pipeline and setup changes

- Media agencies supports the impresso-inference runner, staged preparation,
  inference and decoding, empty early-year results and mentions aggregation.
- Consolidated canonical issues support optional TextQA-LM enrichment.
  ReOCR adds sampling, crop retrieval, annotation and evaluation targets.
- Aggregation supports Zstandard JSONL and excludes its own output.
  GNU parallel uses `$(BUILD_DIR)/tmp` by default.
- boto3 and botocore are pinned to 1.43.117 with SWITCH-compatible checksum
  settings. Projects using a root `pyproject.toml` can export requirements from uv.

## Validation

The offline suite passed 104 tests and 129 subtests. Live SWITCH checks on
disposable sandbox objects covered lock renewal, takeover, stale-worker
rejection, publication, upload integrity, timestamps, stamp sync and cleanup.
The test prefix was empty afterward.
