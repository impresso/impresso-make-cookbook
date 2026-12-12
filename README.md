# Impresso Make-Based Offline (NLP) Processing Cookbook

Welcome to the Impresso Make-Based Offline (NLP) Processing Cookbook! This repository provides a comprehensive guide and set of tools for processing newspaper content. The build system leverages Makefiles to orchestrate complex workflows, ensuring efficient and scalable data processing. By utilizing S3 for data storage and local stamp files for tracking progress, this system supports distributed processing across multiple machines without conflicts.

## Table of Contents

- [Collection Completeness Audit](#collection-completeness-audit)
- [Build System Structure](#build-system-structure)
- [Uploading to impresso S3 bucket](#uploading-to-impresso-s3-bucket)
- [Deleting Newspaper Output From S3](#deleting-newspaper-output-from-s3)
- [Processing Workflow Overview](#processing-workflow-overview)
  - [Key Features](#key-features)
    - [Data Storage on S3](#data-storage-on-s3)
    - [Local Stamp Files](#local-stamp-files)
    - [Makefile and Build Dependencies](#makefile-and-build-dependencies)
    - [Running Local Commands](#running-local-commands)
    - [Uploading Results to S3](#uploading-results-to-s3)
    - [Handling Large Datasets on Small Machines](#handling-large-datasets-on-small-machines)
    - [Parallelization](#parallelization)
    - [Multi-Machine Build Isolation](#multi-machine-build-isolation)
- [Setup Guide](#setup-guide)
  - [Dependencies](#dependencies)
  - [Installation](#installation)
- [Makefile Targets](#makefile-targets)
- [Usage Examples](#usage-examples)
- [Contributing](#contributing)
- [License](#license)

## Cookbook Python Package

A miminal package with the minimal Python code that is common to most functionality
shared by processing pipelines in the cookbook can be installed with:

```bash
# install via pip
python3 -m pip install git+https://github.com/impresso/impresso-make-cookbook.git@main#subdirectory=lib

# or add the following to your Pipfile
impresso-cookbook = {git = "https://github.com/impresso/impresso-make-cookbook.git", ref = "main", subdirectory = "lib"}

```

## Collection Completeness Audit

The read-only `check_collection_completeness` CLI supports the
`consolidatedcanonical` and `topics` profiles. The consolidatedcanonical profile
compares canonical yearly issues and exact
relative page/audio JSONL keys with consolidated output, checking nonzero sizes.
It also reports missing issue prerequisites and active/stale WIP locks. It does
not read JSONL contents or certify record completeness, schema validity, or
freshness. Objects can change during a scan; audit again after workers finish.

In the consolidated-canonical processing repository, the Make targets use the
resolved processing configuration:

```bash
make check-collection-completeness CFG=configs/config_consolidatedcanonical_v2025-11-23_initial.mk
make check-newspaper-completeness CFG=configs/config_consolidatedcanonical_v2025-11-23_initial.mk PROVIDER=BL NEWSPAPER=WTCH
make help-completeness
```

The collection target reads the existing `NEWSPAPERS_TO_PROCESS_FILE` without
regenerating it. Lists may contain whitespace-separated entries. For a single
newspaper, `NEWSPAPER_YEARS="1900 1901"` restricts the audit in provider mode.
Both targets accept `COMPLETENESS_STREAMS`, `COMPLETENESS_CONCURRENCY`, and
`COMPLETENESS_REPORT_DIR` overrides. They do not run sync or processing targets.
GNU Make reports a failure for either audit exit code 1 or 2; inspect the JSON
`exit_code` to distinguish incomplete coverage from an audit error.

With the cookbook Python package installed, the equivalent direct CLI is:

```bash
python3 -m impresso_cookbook.check_collection_completeness \
  --task consolidatedcanonical \
  --canonical-bucket "$S3_BUCKET_CANONICAL" \
  --consolidated-bucket "$S3_BUCKET_CONSOLIDATEDCANONICAL" \
  --run-version "$RUN_VERSION_CONSOLIDATEDCANONICAL" \
  --langident-root "s3://$S3_BUCKET_LANGIDENT/$PROCESS_LABEL_LANGIDENT/$RUN_ID_LANGIDENT" \
  --has-provider 1 \
  --newspaper-list "$NEWSPAPERS_TO_PROCESS_FILE" \
  --canonical-input-kind auto \
  --wip-max-age "$CONSOLIDATEDCANONICAL_WIP_MAX_AGE" \
  --output-dir build.d/reports/completeness/consolidatedcanonical
```

Set these shell variables to the resolved values from your processing
configuration; the CLI does not load Make configuration files. S3 connection
settings use the existing cookbook client and `.env` loading. Parents can include `completeness.mk` after task settings and set
`COMPLETENESS_TASK := consolidatedcanonical`. The consolidated-canonical parent
repository already includes it.

Use `--newspaper BL/WTCH` instead of `--newspaper-list` for one item. Provider
mode accepts `PROVIDER/NEWSPAPER` and `PROVIDER/NEWSPAPER/YEAR`; providerless mode
(`--has-provider 0`) accepts newspaper names only. Blank lines and full-line
comments are ignored, and overlapping scopes are merged before scanning.

The default checks issues plus available pages/audios in `auto` mode. Pass the
pipeline's `pages` or `audios` input kind when explicitly configured. Override
with `--check-streams pages`, for example, to check only page copies; an explicitly
selected empty stream is a blocker. `--langident-root` is required whenever
issues are checked and points to the collection root **before** the provider or
newspaper segment. `--concurrency` defaults to 16; reduce it to limit simultaneous
inventories and memory use.

Reports include JSON with per-stream/per-year missing and invalid keys,
prerequisites, lock observations, resolved configuration, audit ID, and primary
status counts; a TSV coverage summary; and missing/incomplete scope lists.
Unexpected outputs cannot compensate for missing expected objects. Exit codes
are `0` for complete coverage without blockers or active locks, `1` for remaining
work or unverified completeness, and `2` for configuration, inventory, or report
errors.

Automatic repair is disabled. JSON identifies `repair_candidate` scopes, but
`rerun_eligible` is false and `newspapers_rerun.txt` is empty until a tested repair
adapter can refresh inputs, invalidate precise local stamps, and overwrite
invalid outputs. Passing a missing/incomplete list to collection alone does not
guarantee rebuilding remote gaps.

Use a distinct report directory for concurrent audits. Consumers must require
`report_complete.json` and match its audit ID to `completeness_report.json`;
publication removes the previous marker before replacing files and writes the
new marker last. A marker means report publication succeeded, not that coverage
is complete: also inspect `exit_code`.

## Build System Structure

The build system is organized into several make include files:

- `config.local.mk`: Local configuration overrides (not in the repository)
- `config.mk`: Main configuration file with default settings
- `cookbook/make_settings.mk`: Core make settings and shell configuration
- `cookbook/log.mk`: Logging utilities with configurable log levels
- `cookbook/setup.mk`: General setup targets and directory management
- `cookbook/sync.mk`: Data synchronization between S3 and local storage
- `cookbook/clean.mk`: Cleanup targets for build artifacts
- `cookbook/processing.mk`: Processing configuration and behavior settings
- `cookbook/main_targets.mk`: Core processing targets and parallelization
- `cookbook/newspaper_list.mk`: Newspaper list management and S3 discovery
- `cookbook/local_to_s3.mk`: Path conversion utilities between local and S3
- `cookbook/aws.mk`: AWS CLI configuration and testing

### Processing Pipeline Makefiles

- `cookbook/paths_*.mk`: Path definitions for different processing stages
  - `paths_canonical.mk`: Canonical newspaper content paths
  - `paths_rebuilt.mk`: Rebuilt newspaper content paths
  - `paths_lingproc.mk`: Linguistic processing paths
  - `paths_ocrqa.mk`: OCR quality assessment paths
  - `paths_langident.mk`: Language identification paths
  - `paths_topics.mk`: Topic modeling paths
  - `paths_bboxqa.mk`: Bounding box quality assessment paths

- `cookbook/processing_*.mk`: Processing targets for different NLP tasks
  - `processing_lingproc.mk`: Linguistic processing (POS tagging, NER)
  - `processing_ocrqa.mk`: OCR quality assessment
  - `processing_langident.mk`: Language identification
  - `processing_topics.mk`: Topic modeling with Mallet
  - `processing_bboxqa.mk`: Bounding box quality assessment

- `cookbook/sync_*.mk`: Data synchronization for different processing stages
  - `sync_canonical.mk`: Canonical content synchronization
  - `sync_rebuilt.mk`: Rebuilt content synchronization
  - `sync_lingproc.mk`: Linguistic processing data sync
  - `sync_ocrqa.mk`: OCR QA data synchronization
  - `sync_langident.mk`: Language identification data sync
  - `sync_topics.mk`: Topic modeling data synchronization
  - `sync_bboxqa.mk`: Bounding box QA data synchronization

- `cookbook/setup_*.mk`: Setup targets for different processing environments
  - `setup_python.mk`: Python environment setup
  - `setup_lingproc.mk`: Linguistic processing environment
  - `setup_ocrqa.mk`: OCR quality assessment setup
  - `setup_topics.mk`: Topic modeling environment setup
  - `setup_aws.mk`: AWS CLI setup and configuration

- `cookbook/aggregators_*.mk`: Data aggregation targets
  - `aggregators_langident.mk`: Language identification statistics
  - `aggregators_bboxqa.mk`: Bounding box QA statistics

### Integrating the Cookbook into Your Project

When using this cookbook in your repository (typically as a git submodule at `cookbook/`), follow these critical patterns in your root `Makefile`:

**Essential Include Order:**

1. **Load `cookbook/log.mk` FIRST** - provides logging functions used everywhere
2. Load `cookbook/help.mk` - help system
3. Define config and user variables with `$(call log.info, VARIABLE_NAME)`
4. Load `cookbook/make_settings.mk` - shell options and make settings
5. Load `cookbook/setup.mk` - general setup (optionally `cookbook/setup_python.mk` for pip/pipenv/uv environment and `requirements.txt` targets)
6. Load domain-specific includes (`newspaper_list.mk`, `paths_*.mk`, `sync_*.mk`, `processing_*.mk`)
7. Load utilities (`local_to_s3.mk`)
8. Load repo-specific addons LAST

**Example minimal integration:**

```makefile
SHELL := /bin/bash

# Load logging FIRST
include cookbook/log.mk
include cookbook/help.mk

# Config with proper logging
CONFIG_LOCAL_MAKE ?= config.local.mk
  $(call log.info, CONFIG_LOCAL_MAKE)
-include $(CONFIG_LOCAL_MAKE)

# Core includes
include cookbook/make_settings.mk
include cookbook/setup.mk
include cookbook/newspaper_list.mk
include cookbook/local_to_s3.mk

# Repo-specific
include cookbook-repo-addons/my_processing.mk

.DEFAULT_GOAL := help

.PHONY: help
help::
	@echo "Usage: make <target>"
```

**Key patterns:**

- Use `$(call log.info, VAR_NAME)` instead of `$(info ...)` for variable logging
- Use `help::` (double colon) so addons can extend help
- Never define manual `log.info` or `log.debug` - use the functions from `log.mk`

See [AGENTS.md](AGENTS.md) for detailed integration patterns and common mistakes.

## Uploading to impresso S3 bucket

Ensure that the environment variables `SE_ACCESS_KEY` and `SE_SECRET_KEY` for access to the S3 impresso infrastructure are set, e.g., by setting them in a local `.env` file.

The build process uploads the processed data to the impresso S3 bucket.

## AWS CLI With Project-Local Config

Use AWS CLI with project-local config files so commands do not depend on global `~/.aws` settings.

Important distinction in this cookbook:

- Most data uploads in processing/sampling recipes are done with `$(PYTHON) -m impresso_cookbook.local_to_s3`.
- AWS CLI is used mainly for setup, connectivity checks, bucket/prefix inspection, and occasional manual operations.
- Do not replace `local_to_s3` upload steps in recipes unless you explicitly want to change reliability/verification behavior.

### 1. Generate local AWS config files

From the repository root:

```bash
make create-aws-config
```

This uses `.env` values and writes:

- `.aws/config`
- `.aws/credentials`

### 2. Call AWS CLI with local config explicitly

```bash
AWS_CONFIG_FILE=.aws/config \
AWS_SHARED_CREDENTIALS_FILE=.aws/credentials \
aws s3 ls s3://140-processed-data-sandbox/
```

You can also point AWS CLI to any project-local config directory (not only `.aws`):

```bash
AWS_DIR=configs/aws
AWS_CONFIG_FILE="$AWS_DIR/config" \
AWS_SHARED_CREDENTIALS_FILE="$AWS_DIR/credentials" \
aws s3api head-bucket --bucket 140-processed-data-sandbox --endpoint-url "$SE_HOST_URL"
```

This is useful when running multiple environments side by side (dev/staging/prod) with separate credential files.

For S3-compatible endpoints, the endpoint is already written to `.aws/config` by `create-aws-config`.

Typical AWS CLI use in this repository:

- quick bucket/prefix listing (`aws s3 ls ...`)
- bucket existence/access checks (`aws s3api head-bucket ...`)
- manual diagnostics

Typical upload path in this repository:

- Make recipes call `$(PYTHON) -m impresso_cookbook.local_to_s3 ...` for file uploads

### 3. Quick connectivity test via Make

```bash
make test-aws
```

### 4. Use with run-specific Make configs

When running with a project config file (for example `CFG=configs/config_sampling_RUN_ID.mk`), AWS CLI checks in Make recipes still use project-local credentials from `.env` and/or `.aws/*` (not global user config).

This is independent from recipe uploads, which continue to run through `local_to_s3.py`.

Example:

```bash
make sampling-langident-fr CFG=configs/config_sampling_RUN_ID.mk
```

### Notes

- If `aws` is missing, install it with:

```bash
make install-aws
```

- Keep `.aws/credentials` local to this repository and do not commit secrets.

## Deleting Newspaper Output From S3

`make show-delete-newspaper-s3` prints a dry-run `aws s3 rm` command for the
newspaper-level output prefix (or prefixes) of the active `processing_*.mk`
pipeline. It never calls AWS itself; a human reviews and runs the command.

```bash
make -s show-delete-newspaper-s3 PROVIDER=BL NEWSPAPER=WTCH
```

To delete several newspapers, loop over them and collect the commands in a
script:

```bash
for np in oeuvre jdpl legaulois lematin lepji lepetitparisien oecaen oerennes; do
  make -s show-delete-newspaper-s3 PROVIDER=BNF NEWSPAPER=$np | grep '^AWS_'
done > delete_cmds.sh
```

Then:

1. Review the S3 prefixes in `delete_cmds.sh` (bucket and run version come from
   your `.env`, `config.local.mk`, or `CFG=...`).
2. Run `sh delete_cmds.sh` to list what would be deleted (still `--dryrun`).
3. Delete for real: `sed 's/ --dryrun$//' delete_cmds.sh | sh`
4. Remove the corresponding local stamp files under `build.d/` (or run
   `make resync-output`) so later runs do not treat the deleted output as present.

## Processing Workflow Overview

This overview explains the impresso linguistic preprocessing pipeline, focusing on efficient data processing, distributed scalability, and minimizing interference between machines.

### Key Features

#### Data Storage on S3

All input and output data reside on S3, allowing multiple machines to access shared data without conflicts. Processing directly from S3 reduces the need for local storage.

#### Local Stamp Files

Local **stamp files** mirror S3 metadata, enabling machines to independently track and manage processing tasks without downloading full datasets. There are two distinct kinds of local markers:

- `*.last_synced` files record synchronization state: this S3 scope was successfully checked.
- Data stamps, such as `GDL-1875.jsonl.bz2` or `GDL-1875.stamp`, record data-existence state: the corresponding object or directory was found on S3.

Those facts are independent. For example, `GDL.1875.last_synced` may exist while `GDL-1875.jsonl.bz2` does not. That means the year-scoped S3 check completed successfully, no matching output object was found, and Make should still consider the missing output eligible for processing.

**Stamp synchronization and cleanup**

Keep the installed cookbook Python package and Make fragments at the same revision.
The year-aware helpers pass `--sync-scope tree` for a newspaper and
`--sync-scope year` for one newspaper-year. The latter covers sibling files
such as `A-1900-issues.jsonl.bz2` or the directory marker `A-1900.stamp`.
For directory stamps use `--stamp-mode per-directory`. The latest matching
logical timestamp determines the directory mtime. Sync prefers
`impresso-last-ts` at its recorded precision, falling back to S3
`LastModified` when metadata is absent.

New markers are zero bytes, including names ending in `.bz2` and `.gz`.
With `--remove-dangling-stamps`, a completed listing, even an empty one,
can prune matching zero-byte markers and exact legacy empty bzip2 streams.
Use `--protect-empty-bz2` where empty compressed results are valid data,
as in mediaagencies. Legacy empty gzip log markers can be refreshed when
listed. Unlisted nonempty gzip files require review.

Stamp-only sync leaves payload bytes intact. A retained file can require a
streamed S3 read to verify identical bytes before updating its mtime.
A conflicting file or a cleanup error stops sync without advancing the
check marker. Inspect the reported path and move unpublished files outside
the mirrored tree before retrying ordinary sync. Explicit `--write-content`
still refreshes reOCR records. Separate clean and resync targets can remove
entire local trees, so avoid using them to resolve a collision.

**Stamp File Naming Convention:**

- **Files on S3**: Stamp files have the **same name** as the S3 object they represent
  - Example: `build.d/115-canonical-processed-final/langident/RUN_ID/BL/WTCH/WTCH-1828.jsonl.bz2` (stamp for S3 file)
- **Directories on S3**: Stamp files must have a `.stamp` extension to avoid conflicts with actual directories
  - Example: `build.d/112-canonical-final/BL/WTCH/pages.stamp` (stamp representing the `pages/` directory on S3)
  - Without `.stamp` extension, `mkdir` would fail when trying to create the directory

This convention prevents file/directory conflicts: when Make needs to create a directory (e.g., `issues/`), there's no conflict because the stamp file is named `issues.stamp`, not `issues`.

#### Makefile and Build Dependencies

The Makefile orchestrates the pipeline by defining independent targets and dependencies based on stamp files. Each machine maintains its local state, ensuring stateless and conflict-free builds.

#### Running Local Commands

Processing scripts operate independently, handling data in a randomized order. Machines do not synchronize directly with each other. S3 is the shared authoritative state: local sync reconstructs S3-derived dependency markers for Make, online S3 existence checks prevent overwriting completed output, and WIP objects prevent overlapping machines from starting the same expensive work. This is why `sync-output` can be useful on a fresh host or before a distributed run, but synchronization itself is not the multi-machine locking mechanism.

#### Uploading Results to S3

Processed files are validated locally and uploaded to S3 with integrity checks (e.g., JSON schema validation and md5sum). Results are never overwritten, ensuring consistency even with concurrent processing.

#### Handling Large Datasets on Small Machines

By leveraging S3 and stamp files, machines with limited storage (e.g., 100GB) can process large datasets efficiently without downloading entire files.

#### Local vs. S3 File Separation

The build system maintains a critical separation between **local stamp files** (used by Make for dependency tracking) and **actual data files** (stored on S3):

- **Local Stamp Files**: Zero-byte timestamp files created on the local filesystem that mirror the S3 object structure. These files serve ONLY as Make dependency markers and never contain actual data.
- **S3 Data Files**: All actual input and output data is ultimately stored on S3. Python processing scripts read input from S3 and write output to local files, which are then uploaded to S3.
- **Path Conversion**: When a Make recipe needs to pass an input file path to a Python script, it uses `$(call LocalToS3,...)` to convert the local prerequisite path (which may be a stamp file) to an S3 URL for reading.
- **Processing Flow**:
  1. Input is read from S3 (using `LocalToS3` conversion)
  2. Output is written to local filesystem (processing can take hours; writing directly to S3 during long-running processes is unreliable)
  3. Local output is uploaded to S3 after processing completes
  4. Local output file is truncated to zero bytes with `--keep-timestamp-only`, preserving only its timestamp for Make's dependency tracking

**Why This Matters:**

This design ensures that:

1. Make can track dependencies efficiently using local filesystem timestamps
2. Machines don't need to store full copies of large datasets locally (only timestamp-only files)
3. Input is always read from authoritative S3 data, preventing stale reads from local stamp files
4. Output is validated locally before upload, then replaced with timestamp markers
5. Distributed processing works correctly even when local files are just timestamp markers

**Example Pattern:**

```make
# Correct: Convert local input prerequisite to S3 URL, write output locally
$(OUTPUT_FILE): $(INPUT_FILE)
    $(PYTHON) -m some_processor --infile $(call LocalToS3,$<,'') --outfile $@
    $(PYTHON) -m impresso_cookbook.local_to_s3 --upload $(call LocalToS3,$@,'') --keep-timestamp-only
```

**Never** pass input prerequisite `$<` or `$^` directly to Python scripts for reading data - these may be zero-byte stamp files. Always use `$(call LocalToS3,...)` to read from S3. Output files `$@` can be written directly to local paths, then uploaded.

#### Recovering from upload failures

A failed transfer exits 1, even if other files succeeded. Existing and up-to-date
objects still count as successful skips. Make exports `UPLOAD_RECOVERY_DIR`
(default `$(BUILD_DIR)/recovery`). Before recipe cleanup, the uploader attempts to
copy failed payloads there and logs each saved path and destination. Set the
variable empty to disable copies. Keep this directory outside mirrored prefixes.
Copies consume local space until you remove them. Check for copy errors before
assuming recovery is possible. Direct CLI calls leave files in place.

If content succeeded but its log failed, verify the retained log belongs to
that output. Retry only the log from the consuming repository root, using its
configured environment and the two paths reported for the failed log.

```sh
.venv/bin/python -m impresso_cookbook.local_to_s3 --force-overwrite "$LOCAL_LOG" "$S3_LOG"
```

This replaces the specified log. An ordinary rerun may skip both files when
content already exists. For failed content, confirm the remote state before
retrying with the original recipe options and the saved data and log.

#### Parallelization

- **Local Parallelization**: Each machine uses Make's parallel build feature to maximize CPU utilization.
- **Distributed Parallelization**: Machines process separate subsets of data independently (e.g., by newspaper or date range) and use S3 as the shared coordination point through output-existence checks and, where enabled, WIP markers.
- **Collection Runs**: `make collection` runs `COLLECTION_TARGET` (defaults to `newspaper`) for each selected newspaper. This avoids forced resync churn for every collection item while still letting each newspaper sync its local S3-derived stamps before processing. Overriding `COLLECTION_TARGET=all` runs a fresh input/output resync (`resync-input resync-output`) for every collection item before processing.

#### Multi-Machine Build Isolation

- **Stateless Processing**: Scripts rely only on S3 and local configurations, avoiding shared state.
- **Custom Configurations**: Each machine uses local configuration files or environment variables to tailor processing behavior.
- **Online Output Guards**: Long-running recipes should check the target S3 object immediately before expensive processing. Local sync stamps are useful for Make dependency planning, but an online check catches work completed by another machine after the last local sync.
- **WIP Locks for Overlap**: When machines may process overlapping newspapers or years, use WIP-enabled recipes so only one worker starts a missing target. An existence-only check skips already completed output, but a WIP lock also covers the race where two workers start at nearly the same time.
- **Multi-Machine S3 Sync & Re-scanning (`COLLECTION_TARGET`)**: The `sync-*` operations refresh their selected S3 inventories on every invocation, even when `.last_synced` markers exist. These markers record successful completion; unchanged per-file and per-directory stamp timestamps are preserved. Each refresh performs S3 listing and metadata requests. Existing module-specific file filters, year selection, and dangling-stamp removal policies still apply. Ordinary `make newspaper` and default collection workers synchronize before starting processing in a separate Make invocation. For an explicit cleanup of local sync state before rediscovery:
  - For a single newspaper: use `make all NEWSPAPER=...` (runs `resync-input resync-output`, then `processing-target`).
  - For collection runs: use `make collection COLLECTION_TARGET=all` to enforce an input and output resync before processing each collection item.
  - To only resync inputs without processing across the whole collection: use `make collection COLLECTION_TARGET=resync-input`.

#### Work-In-Progress (WIP) File Management

The cookbook supports optional **WIP file management** to prevent concurrent processing of the same files across multiple machines:

- **WIP Files**: Temporary marker files (`.wip`) created on S3 when processing begins
- **Concurrent Processing Prevention**: Before starting work, the system checks for existing WIP files to avoid duplicate processing
- **Stale Lock Cleanup**: WIP files older than a recipe-specific configurable age are automatically removed, preventing orphaned locks from crashed processes
- **Process Visibility**: WIP files contain metadata about the processing machine (hostname, IP address, username, PID, start time)
- **Automatic Cleanup**: WIP files are automatically removed after successful completion

**When to Use WIP Management:**

- Enable WIP for language identification when multiple machines might process overlapping datasets
- Enable WIP for expensive per-target processing where output may already exist on S3
- Particularly useful in distributed environments where coordination is difficult
- Can be disabled for faster processing when coordination is managed externally; check the processing fragment for each recipe's default
- Prefer `make newspaper` or `make collection` for long processing runs. Use `make all` or `make collection COLLECTION_TARGET=all` when you explicitly want to force-refresh local sync state before processing.

The `mediaagencies`, `content_item_classification`, `nel`, `newsagencies`, and
`bboxqa` recipes, plus `processing_TEMPLATE.mk`, enable WIP locking by default.
Their configuration prefixes are `MEDIAAGENCIES`, `CONTENT_ITEM_CLASSIFICATION`,
`NEL`, `NEWSAGENCIES`, `BBOXQA`, and `TEMPLATE`, respectively. For example:

```makefile
MEDIAAGENCIES_WIP_ENABLED := 1
MEDIAAGENCIES_WIP_MAX_AGE := 24
MEDIAAGENCIES_FORCE_OVERWRITE_OPTION :=
MEDIAAGENCIES_UPLOAD_IF_NEWER_OPTION :=
```

Set `WIP_ENABLED` empty to disable locking; existing-output checks remain active.
Set `FORCE_OVERWRITE_OPTION` to `--force-overwrite`, or `UPLOAD_IF_NEWER_OPTION`
to `--upload-if-newer`, to allow processing of an existing S3 target. Both modes
still respect active locks. These settings affect recipes that Make decides to
execute; they do not force up-to-date local targets to rebuild.

The new recipes default to a 24-hour lock expiry. Choose an expiry longer than
one complete per-file processing and upload run. Interrupted jobs can leave
locks behind; stale locks are handled on a subsequent acquisition attempt.

#### Per-Output Recipe Lifecycle

Recipes coordinate preflight, processing, uploading, and lock cleanup directly within the target rule using Make for dependency tracking, shell for sequencing, and Python helpers for S3 interactions:

```text
Make: is the target out of date?
  └─ Shell recipe
       ├─ Preflight using Python
       │    ├─ Existing output + no overwrite mode → skip
       │    ├─ Active WIP → skip
       │    └─ Otherwise → acquire WIP, if enabled
       ├─ Run processor
       ├─ Upload output and log
       └─ Release acquired WIP
```

In this pattern:
- **Skip existing output by default**: Whether WIP locking is enabled or not, existing S3 output is skipped unless `--force-overwrite` or `--upload-if-newer` is active.
- **Overwrite modes**: Passing `--force-overwrite` or `--upload-if-newer` bypasses the output-existence skip, while still respecting active WIP locks held by other workers.
- **Clean output separation**: Skipping leaves local files untouched. If processing or uploading fails, partial primary targets are removed while diagnostic logs are preserved.
- **Lock release precedence**: Release is attempted after normal processing/upload completion or handled failure. Any processing or upload failure code is preserved over release status; a release failure after successful upload fails the recipe. Interruption can prevent release.

** More WIP Explanations **

```
# === Work-In-Progress (WIP) File Management ===
#
# This processing pipeline implements WIP file management to prevent concurrent
# processing of the same data across distributed machines. The system uses marker
# files (.wip) on S3 to coordinate work and ensure only one process works on a
# given dataset at a time.
#
# Exit Code Convention:
#   0 - Success or skip (file exists, or WIP created successfully)
#   1 - Error condition (processing failed)
#   2 - WIP exists, skip processing (used to signal concurrent work in progress)
#
# Makefile Pattern for WIP Handling:
#   $(PYTHON) -m impresso_cookbook.local_to_s3 \
#       --s3-file-exists $(call LocalToS3,$@) \
#       --create-wip --wip-max-age $(LANGIDENT_WIP_MAX_AGE) \
#       --log-level $(LANGIDENT_LOGGING_LEVEL) \
#       $@ $(call LocalToS3,$@) \
#   || { test $$? -eq 2 && exit 0; exit 1; } \
#   && ,
#
# The pattern above:
#   - Checks if output file already exists on S3 (skip if present)
#   - --create-wip automatically enables WIP checking (no need for separate --wip flag)
#   - Checks if a WIP file exists (exit 2 if fresh WIP found)
#   - Creates a new WIP file if none exists or if stale
#   - The || { test $$? -eq 2 && exit 0; exit 1; } converts exit code 2 to 0
#     for Make, allowing the target to be skipped without error
#   - The && , ensures the command sequence continues only on success
#
# WIP File Contents (JSON on S3):
#   - hostname: Machine running the process
#   - ip_address: IP address of the machine
#   - username: User running the process
#   - pid: Process ID
#   - start_time: ISO timestamp when processing started
#   - files: List of files being processed
#
# Configuration Variables:
#   LANGIDENT_WIP_ENABLED: Set to 1 to enable WIP management (default: 1)
#   LANGIDENT_WIP_MAX_AGE: Max age in hours for WIP files (default: 3)
#
# Stale WIP Handling:
#   If a WIP file is older than LANGIDENT_WIP_MAX_AGE, it's considered stale
#   and will be removed automatically, allowing processing to proceed. This
#   handles cases where processes crash or machines fail.
#
# WIP Removal:
#   The final ensemble stage uses --remove-wip to clean up the WIP file after
#   successful completion of all processing stages.
#
###############################################################################
```

**Configuration:**

```bash
# Enable WIP management for language identification
make langident-target LANGIDENT_WIP_ENABLED=1 LANGIDENT_WIP_MAX_AGE=2

# Enable WIP management for consolidated canonical issue generation
make consolidatedcanonical-target CONSOLIDATEDCANONICAL_WIP_ENABLED=1 CONSOLIDATEDCANONICAL_WIP_MAX_AGE=24

# Or set in your config file
LANGIDENT_WIP_ENABLED := 1
LANGIDENT_WIP_MAX_AGE := 2
CONSOLIDATEDCANONICAL_WIP_ENABLED := 1
CONSOLIDATEDCANONICAL_WIP_MAX_AGE := 24
```

## Setup Guide

### Dependencies

- Python 3.11
- AWS CLI
- Git
- Make, `remake`
- Additional tools: `git-lfs`, `coreutils`, `parallel`

### 📌 Terminology and Cookbook Documentation

| Case                                          | Recipe? | Our Comment Terminology      | **GNU Make Terminology**                                 |
| --------------------------------------------- | ------- | ---------------------------- | -------------------------------------------------------- |
| User-configurable variable (`?=`)             | ❌      | **USER-VARIABLE**            | **"Recursive Variable (User-Overridable)"**              |
| Internal computed variable (`:=`)             | ❌      | **VARIABLE**                 | **"Simply Expanded Variable"**                           |
| Transformation function (`define … endef`)    | ❌      | **FUNCTION**                 | **"Multiline Variable (Make Function)"**                 |
| Target without a recipe (`.PHONY`)            | ❌      | **TARGET**                   | **"Phony Target (Dependency-Only Target)"**              |
| Target with a recipe that creates a file      | ✅      | **FILE-RULE**                | **"File Target (Explicit Rule)"**                        |
| Target that creates a timestamp file          | ✅      | **STAMPED-FILE-RULE**        | **"File Target (Explicit Rule with Timestamp Purpose)"** |
| **Double-colon target with no recipe** (`::`) | ❌      | **DOUBLE-COLON-TARGET**      | **"Double-Colon Target (Dependency-Only Target)"**       |
| **Double-colon target with a recipe** (`::`)  | ✅      | **DOUBLE-COLON-TARGET-RULE** | **"Double-Colon Target (Explicit Rule)"**                |

---

### 🚀 Explanation of GNU Make Terms

- **Recursive Variable (User-Overridable)** → Defined using `?=`, allowing users to override it.
- **Simply Expanded Variable** → Defined using `:=`, evaluated only once.
- **Multiline Variable (Make Function)** → A `define … endef` construct that acts as a function or script snippet.
- **Phony Target (Dependency-Only Target)** → A `.PHONY` target that does not create an actual file.
- **File Target (Explicit Rule)** → A normal rule that produces a file.
- **File Target (Explicit Rule with Timestamp Purpose)** → A special case of an explicit rule where the file primarily serves as a timestamp.
- **Double-Colon Target (Dependency-Only Target)** → A dependency-only target using `::`, allowing multiple independent rules.
- **Double-Colon Target (Explicit Rule)** → A `::` target that executes independently from others of the same name.

### Installation

GNU Make 4+ is required. On macOS, the system `/usr/bin/make` is too old; use Homebrew GNU Make (`gmake`) unless your shell is already configured so `make` resolves to the Homebrew version.

1. **Clone the repository:**

   ```bash
   git clone https://github.com/impresso/impresso-make-cookbook.git
   cd impresso-make-cookbook
   ```

2. **Set up environment variables:**
   Create a `.env` file in the project root:

   ```bash
   SE_ACCESS_KEY=your_access_key
   SE_SECRET_KEY=your_secret_key
   SE_HOST_URL=https://os.zhdk.cloud.switch.ch/
   ```

3. **Install system dependencies:**

   ```bash
   # On Ubuntu/Debian
   sudo apt-get install -y make git-lfs parallel coreutils openjdk-17-jre-headless

   # On macOS
   brew install make git-lfs parallel coreutils openjdk@17
   ```

If `make --version` does not report GNU Make 4+, use `gmake` for the commands below.

4. **Set up Python environment:**

   ```bash
   make setup-python-env
   # This installs Python 3.11, pip, and pipenv
   ```

   With uv, skip this step: `make setup-uv` only checks that uv is installed,
   and `uv venv` fetches Python 3.11 itself if it is missing.

5. **Install Python dependencies:**

   ```bash
   PIPENV_VENV_IN_PROJECT=enabled pipenv install
   # or, inside an activated venv of your choice
   python3 -m pip install -r requirements.txt
   # or, with uv (faster; creates .venv if missing)
   make setup-venv-uv
   ```

   The `Pipfile` stays the source of truth for dependencies. uv only installs
   the pinned `requirements.txt`; after changing the `Pipfile`, run
   `make update-pip-requirements-file` first. `make sync-venv-uv` also removes
   packages that are not in `requirements.txt`. Because the `Pipfile` tracks
   `impresso-cookbook` at `ref = "main"`, regenerating `requirements.txt` also
   moves that git pin to the current `main` commit.

   Make uses the interpreter in `PYTHON`, resolved once in `make_settings.mk`:
   an explicit `PYTHON=...` wins, then an activated venv (`pipenv shell` or
   `pipenv run make`), then the project-local `.venv`, then `python3`. With
   `PIPENV_VENV_IN_PROJECT=enabled` (set in `dotenv.sample`), `pipenv install`
   creates `.venv`, so plain `make` works without activating anything. Check the
   choice with:
   
   ```bash
   make check-python-env
   ```

6. **Configure AWS CLI:**

   ```bash
   make create-aws-config
   make test-aws
   ```

7. **Run initial setup:**
   ```bash
   make setup
   ```

## Using the Cookbook as a Git Submodule

The Impresso Make-Based Offline Processing Cookbook can be integrated into an existing project as a Git submodule. This setup is recommended when the cookbook is used as shared Make-based infrastructure across multiple repositories.

### Add the Submodule

From the root of your parent repository, run:

```bash
git submodule add https://github.com/impresso/impresso-make-cookbook.git cookbook
git submodule update --init --recursive
```

This clones the cookbook into the `cookbook/` directory and pins it to a specific commit.

### Include Cookbook Makefiles

In your top-level `Makefile`, include the required cookbook makefiles explicitly:

```make
# Core configuration
include cookbook/config.mk
include cookbook/make_settings.mk

# Logging and setup
include cookbook/log.mk
include cookbook/setup.mk

# Processing and main targets
include cookbook/processing.mk
include cookbook/main_targets.mk
```

Additional `cookbook/*.mk` files can be included as needed, depending on which processing stages are required (e.g. language identification, linguistic processing, OCR QA).

### Local Configuration Overrides

Local configuration should be placed in a file that is not tracked by Git, for example:

```make
# config.local.mk (not committed)
BUILD_DIR := build.d
LOGGING_LEVEL := INFO
```

Ensure this file is included before or alongside the cookbook configuration if overrides are needed.

### Updating the Submodule

To update the cookbook to a newer version:

```bash
cd cookbook
git fetch
git checkout main
git pull
cd ..
git add cookbook
git commit -m "Update impresso-make-cookbook submodule"
```

This makes cookbook updates explicit and reproducible across machines.

### Notes

- The cookbook is path-stable when used as a submodule; internal includes assume the `cookbook/` prefix.
- Build directories, stamp files, and S3 synchronization behavior are unaffected by submodule usage.
- The Python helper package in `lib/` can still be installed independently via `pip` if required.

## Makefile Targets

The cookbook provides several categories of makefile targets:

### Core Processing Targets

- `make help`: Display all available targets with descriptions
- `make setup`: Initialize environment and create necessary directories
- `make newspaper`: Process a single newspaper (uses NEWSPAPER variable)
- `make collection`: Process multiple newspapers in parallel
- `make all`: Force resync input/output, then process one configured run

For long distributed runs, prefer `make newspaper` or `make collection`. The
normal sync step prepares local dependency stamps, and WIP-enabled recipes do an
online S3 check immediately before expensive processing so they can skip output
that another machine already completed. Use `make all` when you intentionally
want to discard and rebuild local sync state first.

### Parallel Processing Control

The build system automatically detects CPU cores and configures parallel processing:

- `NPROC`: Automatically detected number of CPU cores
- `COLLECTION_JOBS`: Number of parallel newspaper collections (defaults to NPROC/2)
- `COLLECTION_TARGET`: Target run for each collection worker (defaults to `newspaper`; set to `all` to force resync)
- `NEWSPAPER_JOBS`: Jobs per newspaper (defaults to NPROC/COLLECTION_JOBS, clamped to at least 1)
- `MAX_LOAD`: Maximum system load average for job scheduling
- `COLLECTION_LOAD`: GNU parallel load throttle for collection jobs; set empty to disable
- `COLLECTION_MEMFREE`: GNU parallel free-memory throttle for collection jobs; set empty to disable
- `NEWSPAPER_LOAD`: Child make load throttle; set empty to disable

For CPU-bound collection runs, treat `COLLECTION_JOBS` as an upper limit and
leave the load throttles enabled. By default, `COLLECTION_LOAD` and
`NEWSPAPER_LOAD` follow `MAX_LOAD`, and GNU parallel also keeps
`COLLECTION_MEMFREE=1G` free. This allows up to `COLLECTION_JOBS` concurrent
newspaper workers while holding back new work when the machine is already busy.

For GPU-bound collection runs, `COLLECTION_JOBS` controls the number of
concurrent `make newspaper` workers and `NEWSPAPER_JOBS` controls the inner
parallelism of each worker. Use `COLLECTION_JOBS=6 NEWSPAPER_JOBS=1` to target
six single-worker newspaper jobs. To keep GNU parallel or child make from
intentionally running fewer jobs because of host load or free memory, set
`COLLECTION_LOAD=`, `COLLECTION_MEMFREE=`, and `NEWSPAPER_LOAD=`. Startup,
shutdown, short jobs, failures, and the remaining number of runnable inputs can
still make the actual number of active workers lower than six.
There must be at least six runnable collection items left in
`NEWSPAPERS_TO_PROCESS_FILE`.

### Processing Pipeline Targets

#### Language Identification

- `make langident-target`: Run language identification pipeline
- `make impresso-lid-stage1a-target`: Initial language classification
- `make impresso-lid-stage1b-target`: Collect language statistics
- `make impresso-lid-stage2-target`: Final language decisions with ensemble

#### Linguistic Processing

- `make lingproc-target`: Run linguistic processing (POS tagging, NER)
- `make check-spacy-pipelines`: Validate spaCy model installations

#### OCR Quality Assessment

- `make ocrqa-target`: Run OCR quality assessment
- `make check-python-installation-hf`: Test HuggingFace Hub setup

#### Topic Modeling

- `make topics-target`: Run topic modeling with Mallet
- `make setup-topics`: Set up Java, Python checks, and local topic paths
- `make install-java`: Ensure a Java runtime is available for Mallet
- `make check-python-installation`: Test Java/JPype setup for Mallet

#### Bounding Box Quality Assessment

- `make bboxqa-target`: Run bounding box quality assessment

### Data Synchronization Targets

- `make sync`: Synchronize local input and output stamps from S3
- `make sync-input`: Synchronize input stamps from S3
- `make sync-output`: Synchronize output stamps from S3
- `make resync`: Force complete resynchronization
- `make resync-input`: Force input data resynchronization
- `make resync-output`: Force output data resynchronization

### Cleanup Targets

- `make clean-build`: Remove entire build directory
- `make clean-sync-input`: Remove synchronized input data
- `make clean-sync-output`: Remove synchronized output data
- `make clean-sync`: Remove all synchronized data

### Setup and Configuration Targets

- `make setup-python-env`: Install Python, pip, and pipenv
- `make create-aws-config`: Generate AWS configuration from .env
- `make test-aws`: Test AWS S3 connectivity
- `make newspaper-list-target`: Discover collection items into `NEWSPAPERS_TO_PROCESS_FILE`
- `make refresh-newspaper-list`: Explicitly replace `NEWSPAPERS_TO_PROCESS_FILE` using current S3 discovery and filters; run before collection in a separate invocation. Failed or empty discovery preserves the existing list. This command also replaces a custom selection file if specified, so ordinary collection runs never call it automatically.
- `make help-newspaper-list`: Show newspaper list generation modes and variables
- `make update-pip-requirements-file`: Update requirements.txt from Pipfile
- `make setup-uv`: Check that uv is installed (prints install hints otherwise)
- `make create-venv-uv`: Create `VENV_PATH` with uv for Python 3.`PYTHON_MINOR_VERSION` if missing
- `make setup-venv-uv`: Create `VENV_PATH` with uv if missing and install `requirements.txt` into it
- `make sync-venv-uv`: Make `VENV_PATH` match `requirements.txt` exactly with uv

### Aggregation Targets

- `make aggregate`: Generate aggregated statistics
- `make aggregate-pagestats`: Aggregate page-level statistics
- `make aggregate-iiif-errors`: Aggregate IIIF error statistics

### Testing and Validation Targets

- `make test-LocalToS3`: Test path conversion utilities
- `make check-parallel`: Verify GNU parallel installation
- `make test_debug_level`: Test logging configuration at different levels

## Usage Examples

### Basic Processing

```bash
# Process a single newspaper
make newspaper NEWSPAPER=actionfem

# Process one newspaper with two inner make jobs
make newspaper NEWSPAPER=EZR NEWSPAPER_JOBS=2

# Process a specific processing stage
make lingproc-target NEWSPAPER=actionfem
```

### Parallel and Distributed Processing

```bash
# Generate the collection processing plan
make newspaper-list-target

# Replace an existing plan with current S3 discovery (run separately, before collection)
make refresh-newspaper-list

# Process multiple newspapers using collection target
make collection

# CPU-bound: allow up to 8 newspapers and 2 jobs inside each newspaper,
# with both GNU parallel and child make load throttling set to 12.
make collection \
  COLLECTION_JOBS=8 \
  NEWSPAPER_JOBS=2 \
  MAX_LOAD=12

# CPU-bound with explicit collection/child load split
make collection \
  COLLECTION_JOBS=8 \
  NEWSPAPER_JOBS=2 \
  COLLECTION_LOAD=10 \
  NEWSPAPER_LOAD=12 \
  COLLECTION_MEMFREE=2G

# GPU-bound: target six newspaper workers, one inner make job each
make collection \
  COLLECTION_JOBS=6 \
  NEWSPAPER_JOBS=1 \
  COLLECTION_LOAD= \
  COLLECTION_MEMFREE= \
  NEWSPAPER_LOAD= \
  PARALLEL_DELAY=0

# Process with specific newspaper sorting
make collection NEWSPAPER_YEAR_SORTING=cat  # chronological order
make collection NEWSPAPER_YEAR_SORTING=shuf # random order

# Process using GNU parallel with custom settings
make collection COLLECTION_JOBS=6 NEWSPAPER_JOBS=2
```

### Data Management

```bash
# Sync specific dataset types
make sync-input-rebuilt NEWSPAPER=actionfem
make sync-output-lingproc NEWSPAPER=actionfem

# Force resync with fresh data
make resync NEWSPAPER=EZR

# Clean up specific processing outputs
make clean-sync-lingproc
make clean-sync-output
```

### Configuration and Environment

```bash
# Set up complete environment
make setup-python-env
make create-aws-config
make setup

# Test environment components
make test-aws
make check-spacy-pipelines
make check-python-installation

# Configure custom paths
make newspaper S3_BUCKET_CANONICAL=112-canonical-test BUILD_DIR=test.d
```

### Advanced Processing Options

```bash
# Language identification with custom models
make langident-target \
  LANGIDENT_IMPPRESSO_FASTTEXT_MODEL_OPTION=models/custom-lid.bin \
  LANGIDENT_STAGE1A_MINIMAL_TEXT_LENGTH_OPTION=150

# OCR quality assessment with specific languages
make ocrqa-target \
  OCRQA_LANGUAGES_OPTION="de fr en" \
  OCRQA_MIN_SUBTOKENS_OPTION="--min-subtokens 5"

# Topic modeling with custom Mallet seed
make topics-target \
  MALLET_RANDOM_SEED=123 \
  MODEL_VERSION_TOPICS=v3.0.0

# Linguistic processing with validation
make lingproc-target \
  LINGPROC_VALIDATE_OPTION=--validate \
  LOGGING_LEVEL=DEBUG

# Language identification with WIP file management
make langident-target \
  LANGIDENT_WIP_ENABLED=1 \
  LANGIDENT_WIP_MAX_AGE=2 \
  NEWSPAPER=actionfem
```

### Debugging and Monitoring

```bash
# Enable debug logging
make newspaper LOGGING_LEVEL=DEBUG

# Process with dry-run mode (no S3 uploads)
make lingproc-target PROCESSING_S3_OUTPUT_DRY_RUN=--s3-output-dry-run

# Monitor processing status
make status    # if implemented
make logs TARGET=lingproc-target   # if implemented

# Test specific components
make test-LocalToS3
make test_debug_level
```

### Production Deployment

```bash
# Full production run with optimal settings
make all \
  COLLECTION_JOBS=8 \
  MAX_LOAD=12 \
  NEWSPAPER_YEAR_SORTING=shuf \
  LOGGING_LEVEL=INFO

# Process specific newspaper subset
echo "actionfem EZR" > newspapers.txt
make collection NEWSPAPERS_TO_PROCESS_FILE=newspapers.txt

# Process specific newspaper years from a custom list
echo "BNL/luxwort/1850 BNL/actionfem/1925" > newspaper-years.txt
make collection NEWSPAPERS_TO_PROCESS_FILE=newspaper-years.txt

# Generate one sampled year per 25-year interval for each selected newspaper
make collection \
  NEWSPAPER_LIST_INCLUDE_YEARS=1 \
  NEWSPAPER_LIST_YEAR_STEP=25
```

### Year-Aware Collection Runs

`make collection` accepts both newspaper-only and year-aware entries in
`NEWSPAPERS_TO_PROCESS_FILE`.

- `PROVIDER/NEWSPAPER` processes the full newspaper.
- `PROVIDER/NEWSPAPER/YEAR` processes only that year.
- `NEWSPAPER` is supported for legacy or provider-less newspaper-only lists.

A trailing four-digit segment is treated as a year only when the entry has at
least three slash-separated components, such as `PROVIDER/NEWSPAPER/YEAR`.

For generated lists, set `NEWSPAPER_LIST_INCLUDE_YEARS=1`. To sample a sparse
collection run, combine it with `NEWSPAPER_LIST_YEAR_STEP`. For each newspaper,
the generated list keeps the first available year, then repeatedly keeps the
earliest available year at least `NEWSPAPER_LIST_YEAR_STEP` years after the
previous selected year. This automatic sampling mode includes at least one year
for every discovered newspaper with available years. `NEWSPAPER_LIST_YEARS`
strictly restricts generation to explicit years; newspapers without a matching
requested year do not contribute a year-aware processing item.

During collection execution, a year-aware entry sets the plural selector
`NEWSPAPER_YEARS` for the child `newspaper` run. Processing fragments that
derive work from canonical or rebuilt per-year file lists then select only
matching year files.

Sync expands `NEWSPAPER_YEARS` into independent singular `NEWSPAPER_YEAR` work
units. Each work unit queries one exact S3 year prefix and writes one exact
`*.last_synced` marker. That marker records successful completion of the S3
check; it does not assert that matching objects were found. Objects that were
actually found are represented independently by their file or directory stamps.

For example, `NEWSPAPER_YEARS="1850 1875"` requires
`BNL/luxwort.1850.last_synced` and `BNL/luxwort.1875.last_synced`; it does not
create a combined marker for the set of years. `BNL/luxwort.last_synced`
continues to represent the full-newspaper sync scope. Re-OCR maps
`NEWSPAPER_YEARS` to `REOCR_YEARS` by default, so its input and output-state
sync targets use the same year scope.

Clean targets follow the same scope. With `NEWSPAPER_YEARS` set, they remove
only the selected year sync markers. Without `NEWSPAPER_YEARS`, they remove the
full-newspaper marker and per-year markers for the current newspaper sync scope.

## Configuration and Customization

### Environment Variables

The cookbook uses several environment variables for configuration:

- `SE_ACCESS_KEY`: S3 access key for authentication
- `SE_SECRET_KEY`: S3 secret key for authentication
- `SE_HOST_URL`: S3 endpoint URL (defaults to `https://os.zhdk.cloud.switch.ch/`)

### Logging Configuration

The cookbook includes a sophisticated logging system with multiple levels:

- `LOGGING_LEVEL`: Set to `DEBUG`, `INFO`, `WARNING`, or `ERROR`
- Debug logging provides detailed information about variable values and processing steps
- All makefiles use consistent logging functions: `log.debug`, `log.info`, `log.warning`, `log.error`

```bash
# Enable debug logging for detailed output
make newspaper LOGGING_LEVEL=DEBUG

# Set to WARNING to reduce output
make collection LOGGING_LEVEL=WARNING
```

### Processing Configuration Variables

Key user-configurable variables (can be overridden):

#### Parallel Processing

- `COLLECTION_JOBS`: Number of parallel newspaper collections
- `NEWSPAPER_JOBS`: Jobs per newspaper processing
- `MAX_LOAD`: Maximum system load average for job scheduling
- `COLLECTION_LOAD`: GNU parallel load throttle for collection jobs
- `COLLECTION_MEMFREE`: GNU parallel free-memory throttle for collection jobs
- `NEWSPAPER_LOAD`: Child make load throttle for newspaper jobs

#### Data Processing Behavior

- `PROCESSING_S3_OUTPUT_DRY_RUN`: Set to `--s3-output-dry-run` to prevent S3 uploads
- `PROCESSING_KEEP_TIMESTAMP_ONLY_OPTION`: Keep only timestamp files after S3 upload
- `PROCESSING_QUIT_IF_S3_OUTPUT_EXISTS_OPTION`: Skip processing if output exists on S3

#### Newspaper Processing

- `NEWSPAPER`: Target newspaper to process
- `NEWSPAPER_YEAR_SORTING`: Sort order (`shuf` for random, `cat` for chronological)
- `BUILD_DIR`: Local build directory (defaults to `build.d`)

#### Language Identification

- `LANGIDENT_LID_SYSTEMS_OPTION`: LID systems to use (e.g., `langid impresso_ft wp_ft`)
- `LANGIDENT_STAGE1A_MINIMAL_TEXT_LENGTH_OPTION`: Minimum text length for stage 1a
- `LANGIDENT_BOOST_FACTOR_OPTION`: Boost factor for language scoring
- `LANGIDENT_WIP_ENABLED`: Enable work-in-progress file management (set to `1` to enable)
- `LANGIDENT_WIP_MAX_AGE`: Maximum age in hours for WIP files before considering them stale (default: `24`)

#### OCR Quality Assessment

- `OCRQA_LANGUAGES_OPTION`: Languages for OCR QA (e.g., `de fr`)
- `OCRQA_BLOOMFILTERS_OPTION`: Bloom filter files for OCR assessment
- `OCRQA_MIN_SUBTOKENS_OPTION`: Minimum subtokens for processing

#### Topic Modeling

- `JAVA_PACKAGE_APT`: Java package to install on Debian/Ubuntu for Mallet runtime setup
- `JAVA_PACKAGE_BREW`: Java package to install with Homebrew for Mallet runtime setup
- `TOPICS_LOGGING_LEVEL`: Logging level for topic inference orchestration
- `TOPICS_MIN_P`: Minimum topic probability threshold emitted by the inferencer
- `TOPICS_LANGUAGES`: Space-separated language list passed to the inferencer
- `TOPICS_DE_CONFIG`: German topic-model config path
- `TOPICS_FR_CONFIG`: French topic-model config path
- `TOPICS_LB_CONFIG`: Luxembourgish topic-model config path
- `MALLET_RANDOM_SEED`: Random seed for Mallet topic modeling
- `MODEL_VERSION_TOPICS`: Version identifier for topic models
- `LANG_TOPICS`: Language specification for topic models

### Path Configuration

The cookbook uses a sophisticated path management system:

- Input paths: `paths_canonical.mk`, `paths_rebuilt.mk`
- Output paths: `paths_lingproc.mk`, `paths_ocrqa.mk`, `paths_topics.mk`, etc.
- Automatic conversion between local and S3 paths via `LocalToS3` function

### S3 Bucket Configuration

Different processing stages use different S3 buckets:

- `S3_BUCKET_CANONICAL`: Canonical newspaper content (e.g., `112-canonical-final`)
- `S3_BUCKET_REBUILT`: Rebuilt newspaper data (e.g., `22-rebuilt-final`)
- `S3_BUCKET_LINGPROC`: Linguistic processing outputs (e.g., `40-processed-data-sandbox`)
- `S3_BUCKET_TOPICS`: Topic modeling results (e.g., `41-processed-data-staging`)

## FAQ

### How to debug build process if a target can not be built?

- enable DEBUG mode: `export LOGGING_LEVEL=DEBUG`
- use the remake debugger to show the instantiated build rules:
  ```
  remake -x --debugger
  remake<0> info rules
  ```

## About Impresso

### Impresso project

[Impresso - Media Monitoring of the Past](https://impresso-project.ch) is an interdisciplinary research project that aims to develop and consolidate tools for processing and exploring large collections of media archives across modalities, time, languages and national borders. The first project (2017-2021) was funded by the Swiss National Science Foundation under grant No. [CRSII5_173719](http://p3.snf.ch/project-173719) and the second project (2023-2027) by the SNSF under grant No. [CRSII5_213585](https://data.snf.ch/grants/grant/213585) and the Luxembourg National Research Fund under grant No. 17498891.

### Copyright

Copyright (C) 2024 The Impresso team.

### License

This program is provided as open source under the [GNU Affero General Public License](https://github.com/impresso/impresso-pyindexation/blob/master/LICENSE) v3 or later.

---

<p align="center">
  <img src="https://github.com/impresso/impresso.github.io/blob/master/assets/images/3x1--Yellow-Impresso-Black-on-White--transparent.png?raw=true" width="350" alt="Impresso Project Logo"/>
</p>

### Topic Completeness Profile

Topic processing parents set `COMPLETENESS_TASK := topics` and include
`completeness.mk` after their lingproc/topic paths and processing settings.
The same `check-collection-completeness` and `check-newspaper-completeness`
commands then compare lingproc year files with topic year files, using the
configured buckets, run identifiers, and `TOPICS_WIP_MAX_AGE`. The topics profile
also reports missing requested years, zero-byte sources, and active/stale locks.
`COMPLETENESS_STREAMS` applies only to consolidatedcanonical.

The standalone topics CLI takes `--task topics`, `--lingproc-root` and
`--topics-root` (collection roots without a newspaper), plus the common selection,
provider-mode, concurrency, lock-age, and report-directory options. Canonical
bucket and consolidated run arguments are not required for topics. Audits remain
read-only and do not certify record-level completeness.
