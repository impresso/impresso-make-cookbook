# Changelog

All notable changes to the Impresso Make Cookbook project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- Output bucket defaults now point to sandbox: `S3_BUCKET_LINGPROC`, `S3_BUCKET_NEL`, `S3_BUCKET_TOPICS`, `S3_BUCKET_MEDIAAGENCIES` and `S3_BUCKET_OCRQA` default to `140-processed-data-sandbox` (were `142-processed-data-final`, `42-processed-data-final`, `41-processed-data-staging`, `141-processed-data-staging` and the non-existent `40-processed-data-sandbox`). Configs that write to staging or final must set the bucket explicitly. Configs that read lingproc as input (e.g. topics) must set `S3_BUCKET_LINGPROC=142-processed-data-final`.
- Examples and docs no longer use the obsolete two-digit buckets.

## [3.0.0] - 2026-12-12

### Breaking changes

- The `mediasources` pipeline is now `mediaagencies`. Update Make includes for paths, setup, sync, processing and aggregators. Change `mediasources-target` to `mediaagencies-target`. Review `MEDIAAGENCIES` variables, model defaults and S3 paths before processing.
- Custom WIP recipes must capture the ID printed by `manage_s3_wip acquire` and export `IMPRESSO_WIP_ID` through upload and release. Acquisition requires `--watch-pid` or explicit `--no-heartbeat`. Release requires the ID via the environment or `--lock-id`. See [migration and recovery](README.md#rolling-out-ownership-checks).
- Upgrade all workers and their Python packages together. Recipes now renew processing locks, reserve publication and conditionally release by owner. Use the endpoint probe documented in README before deployment. Publishing, releasing and legacy locks do not expire automatically.
- The uploader no longer accepts `--create-wip` or `--remove-wip`. Use `manage_s3_wip` with an exported owner ID. Concurrent uploads now have separate temporary keys.

### Added

- The media agencies pipeline supports the impresso-inference runner, separate prepare, forward and decode stages, early-year empty results and mentions aggregation.
- Consolidated canonical issues can use optional TextQA-LM enrichment. ReOCR adds `gt-sample-lines`, `gt-fetch-crops`, `gt-annotate` and `eval-reocr`.
- The S3 aggregator supports Zstandard JSONL and excludes its own output. Projects with a root `pyproject.toml` can export requirements from `uv.lock`.

### Changed

- Pin boto3 and botocore to 1.43.117 and use SWITCH-compatible checksum defaults. Newspaper listing loads the local environment. GNU parallel collection jobs use `$(BUILD_DIR)/tmp` by default.

### Fixed

- SWITCH requires bare ETags for conditional PUT and ignores DELETE conditions. The owner reserves release with a conditional PUT and sends a single DELETE without SDK retries.
- Uploads preserve the original file mtime on local stamps and use UTC for file-derived `impresso-last-ts` metadata at the existing whole-second resolution.
- Stamp-only sync preserves payloads and reconciles missing file and directory markers within the selected scope. Update the installed Python package together with the Make fragments for `--sync-scope` and `--protect-empty-bz2`.
- Failed transfers now exit 1 in both upload CLIs. Make requests recovery copies under `$(BUILD_DIR)/recovery`. Topics preflight stops on lookup errors when WIP is off.

## [2.0.0] - 2026-11-13

### Breaking changes
- `NEWSPAPER_LIST_YEAR_ANCHOR` was removed; year-aware collection items (`PROVIDER/NEWSPAPER/YEAR`) replace it
- `STAMP_SYNC_PYTHON` was removed in favor of `PYTHON`; setting it only prints a warning
- The fallback interpreter is `python3` instead of `python3.$(PYTHON_MINOR_VERSION)` (see "Single Python interpreter" below)
- `make collection` runs `COLLECTION_TARGET` (default `newspaper`) per item instead of `all`
- Explicit sync targets (`sync-canonical`, `sync-langident`, consolidatedcanonical sync) always query S3 and force a stamp refresh; `.last_synced` files remain as dependency markers only
- Default buckets changed: `S3_BUCKET_REBUILT` is `122-rebuilt-final` (was `22-rebuilt-final`) and `S3_BUCKET_LINGPROC` is `142-processed-data-final` (was `40-processed-data-sandbox`)
- `AGENT.md` was renamed to `AGENTS.md`

### Removed
- Leftover release summaries and task reports (`RELEASE_SUMMARY_v1.3.0.md`, `RELEASE_SUMMARY_v1.4.0.md`, `RELEASE_DOCUMENTATION_SUMMARY.md`, `TASK_COMPLETION_REPORT.md`, `UPDATE_RELEASE_INSTRUCTIONS.md`) and the completed `COLLECTION_COMPLETENESS_PLAN.md`; `.github/copilot-instructions.md` now only points to `AGENTS.md`

### Changed

#### Slimmer release process
- `RELEASE_PROCESS.md` is now a short checklist for releasing from `main`: it runs `pytest` and a fresh-install check, explains the `requirements.txt` cookbook pin, adds a step for bumping the submodule in parent repositories, and fixes the hotfix flow so release notes are committed before tagging

#### Lingproc length limits
- The maximum document length for linguistic processing was hardcoded to 100000 characters; it now defaults to 500000 via `LINGPROC_MAX_DOC_LENGTH`. Texts longer than `LINGPROC_CHUNK_SIZE` are processed in chunks, so long items that were previously skipped are now annotated

#### Single Python interpreter for all recipes
- `PYTHON` is now resolved once in `make_settings.mk` and exported: explicit `PYTHON=...`, then an activated venv (`$(VIRTUAL_ENV)/bin/python`), then the project-local `$(VENV_PATH)/bin/python` (default `.venv`), then `python3`
- All recipes call `$(PYTHON)` instead of bare `python3` or `python`; recipes that relied on an activated shell keep working through the `VIRTUAL_ENV` step
- The fallback interpreter changed from `python3.$(PYTHON_MINOR_VERSION)` to `python3`; `PYTHON_MINOR_VERSION` now only affects the installer targets
- `STAMP_SYNC_PYTHON` was removed in favor of `PYTHON`; setting it prints a warning

### Added

#### New pipelines and aggregators
- Media sources pipeline (`paths_`/`sync_`/`setup_`/`processing_mediasources.mk`, `aggregators_mediasources.mk`) with `MIN_YEAR`, `SAMPLE`/`SAMPLE_SEED`, `DTYPE_MEDIASOURCES`, `FILTER_ANACHRONISTIC_MEDIASOURCES` and `OUTER_BATCH_MAX_CHARS` options
- S3 on-demand aggregation (`paths_`/`sync_`/`setup_`/`processing_s3aggregation.mk`, `aggregators_s3aggregation.mk`) with configurable inputs and an `aggregate-all` target
- `aggregators_topics.mk` (run-level topic assignment aggregates) and `aggregators_reocr.mk`
- `langident_main.mk`; `LANGIDENT_IMAGE_CAPTIONS_OPTION` for image-caption language identification

#### Re-OCR
- PERO engine, segmentation (parsenet), Tesseract and HF font-model setup; IIIF tunnel targets; `setup-reocr-lexicon`
- Re-OCR sampling, year-package sync, `collect-reocr-stats`, `aggregate-reocr-stats`, and `visualize-layout` / `compare-lines` benchmark targets

#### Orchestration and S3 helpers
- S3 preflight checks and WIP-lock lifecycle in the nel, newsagencies and consolidatedcanonical recipes
- Year-scoped stamp sync, `make -n` propagation through collection runs, and year-aware collection items
- `show-delete-newspaper-s3` (dry-run delete command, auto-wired per pipeline, multiple prefixes) and an S3 cross-bucket folder move in `aws.mk`
- Canonical and consolidated-canonical audio input support
- Preflight `--exit-2-if-exists` mode and stdout output in `local_to_s3`
- `lib/cli_TEMPLATE.py` template for new S3-aware CLI scripts

#### Help, setup and safety
- Central `help.mk` with per-topic `help-*` pages and `debug-vars`
- `.githooks/pre-commit` that refuses commits from a detached `HEAD` in cookbook checkouts
- `setup-aws` target, warnings when AWS setup is missing, and network-filesystem warning for the venv (`check-venv-filesystem`)
- `update-pip-requirements-file` and `clean-setup` targets
- HuggingFace model revision support (`:revision`) for content item classification and newsagencies

#### Python environment
- Optional uv support in `setup_python.mk`: `setup-uv` checks for uv and prints install hints, `create-venv-uv` creates `VENV_PATH` for Python 3.`PYTHON_MINOR_VERSION`, `setup-venv-uv` installs `UV_REQUIREMENTS_FILE` (default `requirements.txt`) into it, and `sync-venv-uv` makes the venv match that file exactly. The `Pipfile` remains the dependency source of truth; `UV` selects the uv executable
- The example root `Makefile` now includes `make_settings.mk` and `setup_python.mk`, so `PYTHON`/`VENV_PATH` are defined and `make update-pip-requirements-file` works in a standalone checkout
- `LINGPROC_MIN_DOC_LENGTH` (default 50), `LINGPROC_MAX_DOC_LENGTH` (default 500000), and `LINGPROC_CHUNK_SIZE` (default 50000) user variables in `processing_lingproc.mk`, passed to the lingproc script as `--min-doc-length`, `--max-doc-length`, and `--chunk-size` and listed in `make help-processing`
- `completeness.mk` provides read-only collection/newspaper audit targets and help, with processing configuration propagation and optional single-newspaper year selection.
- Read-only consolidated-canonical completeness CLI with paginated S3 inventories, exact page/audio key coverage, issue prerequisite checks, lock observations, and JSON/TSV reports. Automatic repair remains a separate follow-up phase.
- `make check-python-env` verifies that `PYTHON` can import `impresso_cookbook`; `make setup` runs it
- `VENV_PATH` user variable (default `.venv`), also used by `check-venv-filesystem`
- `make collection` copies all its output (stdout and stderr) to a timestamped `COLLECTION_LOG` under `$(BUILD_DIR)/logs/`, with `collection-latest.log` pointing to the newest run; the exit status is preserved and `COLLECTION_LOG=` disables logging

### Fixed
- `refresh-newspaper-list` and year-scoped stamp sync no longer pass the unexpanded `PYTHON` definition to the shell

## [1.4.0] - 2026-04-22

### Added

#### Opportunistic S3 Orchestration
- `lib/s3_pipeline_support.py` with shared readiness and WIP-lock helpers for distributed pipeline stages
- `lib/manage_s3_wip.py` as a packaged CLI for acquiring and releasing S3 `.wip` locks

#### Sampling and Collection Processing
- Generic sampling orchestration in `sampling.mk`
- Rebuilt-content sampling workflow in `sampling_rebuilt.mk`
- Language-specific sampling workflow in `sampling_langident.mk`
- Collection-level jq aggregation utility in `lib/s3_collection_aggregator.py`
- Optional `SAMPLING_PARAMS_INFIX` support for encoding sampling hyperparameters in sampling run IDs

#### REOCR Pipeline Support
- `paths_reocr.mk` for REOCR path and run-ID conventions
- `processing_reocr.mk` for REOCR execution and upload orchestration
- `setup_reocr.mk` for REOCR setup wiring
- `sync_reocr.mk` for REOCR input/output synchronization

### Changed

#### Topic and Langident Processing
- `processing_topics.mk` now uses opportunistic S3 WIP lock management and exposes configurable topic-processing parameters
- `processing_langident.mk` now calls packaged module entrypoints for S3 WIP management
- `setup_topics.mk` now has clearer setup structure, Java package configuration, and local-path preparation
- `sync_topics.mk` now syncs topic stamps with improved logging, file filtering, and cleanup wiring

#### Aggregation and Sampling Behavior
- `lib/s3_aggregator.py` can now attach source locator metadata to JSON outputs
- `aggregators_langident.mk` now requests source metadata in aggregated outputs
- `lib/s3_compiler.py` now normalizes S3 prefixes to ensure a trailing slash
- `sampling_langident.mk` adds output-bucket accessibility checks and optional upload disabling

#### AWS and Documentation
- `aws.mk` now prints the `.env` variables needed to reuse repo-local AWS CLI config files
- `README.md` documents project-local AWS CLI config usage more explicitly
- `RELEASE_PROCESS.md` now requires release notes to be committed before tagging and publishing
- `newspaper_list.mk` uses improved fallback logic for `S3_PREFIX_NEWSPAPERS_TO_PROCESS_BUCKET`
- `.gitignore` now ignores local `.env` and `venv/` files
- `AGENT.md` documents repository structure and the expected submodule/helper usage model

### Fixed

- Updated bucket references to the processed-data sandbox naming used by the current sampling flows
- Removed an unnecessary `newspaper-list-target` dependency from setup wiring

### Technical Details

- 29 commits since `v1.3.1`
- 24 files changed
- 11 new files created
- 13 files modified
- 1,904 lines added, 100 lines removed

## [1.1.0] - 2025-11-04

### Added

#### Processing Pipelines
- Complete language identification pipeline with multi-system support
- OCR quality assessment pipeline with Bloom filters
- Mallet-based topic modeling pipeline with reproducibility controls
- News agencies data processing pipeline
- Bounding box quality assessment pipeline

#### Python Library
- Comprehensive Python library package (installable via pip)
- `common.py`: Core utilities for newspaper processing (674 lines)
- `list_newspapers.py`: Newspaper discovery and listing (680 lines)
- `local_to_s3.py`: Path conversion utilities (605 lines)
- `s3_aggregator.py`: S3 data aggregation (400 lines)
- `s3_comparer.py`: S3 file comparison tools (527 lines)
- `s3_compiler.py`: S3 data compilation (693 lines)
- `s3_sampler.py`: S3 data sampling utilities (1,175 lines)
- `s3_set_timestamp.py`: Timestamp management (608 lines)
- `s3_to_local_stamps.py`: Stamp file synchronization (729 lines)

#### Build System Features
- `make_settings.mk`: Core Make settings and shell configuration
- `log.mk`: Comprehensive logging with DEBUG/INFO/WARNING/ERROR levels (115 lines)
- `comment_template.mk`: Standardized documentation templates (97 lines)
- Template files for paths, processing, setup, and sync configurations
- Setup automation for Python, AWS, linguistic processing, OCR QA, and topics

#### Data Aggregation
- Language identification statistics aggregator
- Bounding box QA statistics aggregator
- Linguistic processing aggregator with jq utilities (227 lines)
- Page-level and language statistics extraction with jq

#### Documentation
- Expanded README.md with 557 new lines
- Build system structure documentation
- Processing workflow overview
- Setup guide with dependencies
- Makefile targets reference
- Usage examples and configuration guide
- GNU Make terminology explanation
- FAQ section
- `dotenv.sample`: Environment variable configuration template

### Changed
- Unified provider organization flags to integer-based values for consistency
- Updated S3 bucket variable assignments for improved flexibility
- Enhanced `install_apt.sh` for Ubuntu/Debian package installation
- Enhanced `install_brew.sh` for macOS Homebrew installation
- Improved Makefile structure with better documentation

### Fixed
- Removed redundant default assignment in language identification options to ensure user-supplied settings are respected

### Technical Details
- 70 files changed
- 11,243 lines added
- 50 new files created
- 18 files modified

## [1.0.0] - 2025-02-03

### Added
- Initial release of Impresso Make Cookbook
- Basic linguistic preprocessing pipeline
- Makefile-based build system
- S3 integration for data storage
- Local stamp files for progress tracking
- Basic setup and synchronization targets

---

## Version Numbering

This project follows [Semantic Versioning](https://semver.org/):
- **MAJOR** version for incompatible API changes
- **MINOR** version for backwards-compatible functionality additions
- **PATCH** version for backwards-compatible bug fixes

## Release Types

- **Stable releases**: Fully tested and ready for production use
- **Pre-releases**: Feature-complete but may require additional testing

[1.1.0]: https://github.com/impresso/impresso-make-cookbook/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/impresso/impresso-make-cookbook/releases/tag/v1.0.0
[1.4.0]: https://github.com/impresso/impresso-make-cookbook/compare/v1.3.1...v1.4.0
[3.0.0]: https://github.com/impresso/impresso-make-cookbook/compare/v2.0.0...v3.0.0
