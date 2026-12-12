$(call log.debug, COOKBOOK BEGIN INCLUDE: cookbook/aggregators_lingproc.mk)
###############################################################################
# LINGUISTIC PROCESSING WORD FREQUENCY AGGREGATORS
# Targets for computing and aggregating word frequency distributions from linguistic processing data
#
# This module provides parallel word frequency computation from S3-stored linguistic
# processing data, organized by newspaper and language. Supports resumable
# processing with S3 existence checks and local-first workflow with stampification.
# 
# The extraction process reads linguistic processing JSON files from S3, applies
# jq filters to compute word frequency distributions for specific languages, and stores 
# results in a component bucket with proper versioning and organization.
###############################################################################


# USER-VARIABLE: S3_BUCKET_LINGPROC_COMPONENT
# Component bucket for storing aggregated linguistic processing results
#
# Specifies the S3 bucket where token aggregation results are stored,
# separate from the main linguistic processing data bucket. This separation
# allows for better organization and access control of derived data products.
S3_BUCKET_LINGPROC_COMPONENT ?= 130-component-sandbox
  $(call log.debug, S3_BUCKET_LINGPROC_COMPONENT)


# VARIABLE: ALL_NEWSPAPERS
# List all available newspapers for parallel processing using newspaper list definitions
#
# Reads the canonical list of newspaper identifiers using make's file function
# and newspaper_list.mk definitions to determine which newspapers should be processed.
ALL_NEWSPAPERS := $(file < build.d/newspapers.txt)


# VARIABLE: S3_FREQS_BASE_PATH
# Base S3 path for storing word frequency files in component bucket
#
# Constructs the S3 path using the component bucket and run ID to ensure
# proper versioning and organization of word frequency distribution files. The path structure
# follows the pattern: s3://bucket/token-freq/run-id/language/newspaper_freqs.jsonl.bz2
S3_FREQS_BASE_PATH := s3://$(S3_BUCKET_LINGPROC_COMPONENT)/token-freq/$(RUN_ID_LINGPROC)
  $(call log.debug, S3_FREQS_BASE_PATH)


# VARIABLE: LOCAL_FREQS_BASE_PATH
# Local path for storing word frequency files (mirrors S3 structure)
#
# Defines the local build directory path that mirrors the S3 structure
# for temporary storage before upload and stampification. Files are processed
# locally first for reliability and then uploaded with verification.
LOCAL_FREQS_BASE_PATH := $(BUILD_DIR)/$(S3_BUCKET_LINGPROC_COMPONENT)/token-freq/$(RUN_ID_LINGPROC)
  $(call log.debug, LOCAL_FREQS_BASE_PATH)


# One lease covers the frequency output and its log, including publication.
# $(1) is the newspaper (possibly PROVIDER/NEWSPAPER), $(2) is the language.
define compute_frequency
@base="$(2)/$(1)_$(2)_freqs" ; \
local="$(LOCAL_FREQS_BASE_PATH)/$$base" ; remote="$(S3_FREQS_BASE_PATH)/$$base" ; \
mkdir -p "$$(dirname "$$local")" || exit 1 ; \
export IMPRESSO_WIP_ID ; \
IMPRESSO_WIP_ID=$$($(PYTHON) -m impresso_cookbook.manage_s3_wip acquire \
    --watch-pid $$$$ --s3-target "$$remote.jsonl.bz2" --wip-max-age 2 \
    --files "$$local.jsonl.bz2" "$$local.log.gz") \
    || { status=$$?; case $$status in 2|3) exit 0 ;; *) exit $$status ;; esac; } ; \
status=0 ; \
LANGUAGE=$(2) $(PYTHON) cookbook/lib/s3_aggregator.py --jq-filter lib/compute_word_frequencies.jq \
    --s3-prefix s3://$(PATH_LINGPROC_BASE)/$(1) \
    -o "$$local.jsonl.bz2" --log-file "$$local.log.gz" \
&& $(PYTHON) -m impresso_cookbook.local_to_s3 \
    --keep-timestamp-only --set-timestamp --ts-key __file__ \
    "$$local.jsonl.bz2" "$$remote.jsonl.bz2" "$$local.log.gz" "$$remote.log.gz" \
|| status=$$? ; \
release=0 ; \
$(PYTHON) -m impresso_cookbook.manage_s3_wip release --s3-target "$$remote.jsonl.bz2" || release=$$? ; \
if [ "$$status" -ne 0 ]; then exit "$$status"; fi ; exit "$$release"
endef

compute-frequencies-%-de:
	$(call compute_frequency,$*,de)
compute-frequencies-%-fr:
	$(call compute_frequency,$*,fr)
compute-frequencies-%-en:
	$(call compute_frequency,$*,en)

# Explicit rules also match newspaper IDs that contain a provider slash.
define compute_frequency_rule
compute-frequencies-$(1)-$(2):
	$$(call compute_frequency,$(1),$(2))
endef

$(foreach newspaper,$(ALL_NEWSPAPERS),$(foreach language,de fr en,$(eval $(call compute_frequency_rule,$(newspaper),$(language)))))


# PATTERN-RULE: aggregate-frequencies-%
#: Combine all newspaper frequency distributions for a specific language into corpus distribution
#
# Aggregates individual newspaper frequency distributions for a language into a single
# consolidated frequency distribution for corpus-wide analysis. Reads from S3,
# filters by language-specific filename patterns, and merges frequency counts
# with comprehensive logging for data provenance tracking.
aggregate-frequencies-%:
	@mkdir -p $(LOCAL_FREQS_BASE_PATH)
	$(PYTHON) cookbook/lib/s3_aggregator.py --s3-prefix $(S3_FREQS_BASE_PATH) \
	--filter filename=*_$*_freqs.jsonl.bz2 \
	--jq-filter lib/merge_word_frequencies.jq \
	--keys content \
	-o $(LOCAL_FREQS_BASE_PATH)/ALL_$*_freqs.jsonl.bz2 \
	--log-file $(LOCAL_FREQS_BASE_PATH)/ALL_$*_freqs.log.gz
	$(PYTHON) -m impresso_cookbook.local_to_s3 \
	--keep-timestamp-only \
	--set-timestamp \
	--ts-key __file__ \
	$(LOCAL_FREQS_BASE_PATH)/ALL_$*_freqs.jsonl.bz2 $(S3_FREQS_BASE_PATH)/ALL_$*_freqs.jsonl.bz2 \
	$(LOCAL_FREQS_BASE_PATH)/ALL_$*_freqs.log.gz $(S3_FREQS_BASE_PATH)/ALL_$*_freqs.log.gz


# TARGET: compute-frequencies-de
#: Compute German word frequencies for all newspapers in parallel
#
# Processes all newspapers concurrently using make's parallel job execution.
# Each newspaper frequency computation runs independently, allowing for efficient resource
# utilization. Use with -j flag to control parallelism: make compute-frequencies-de -j4
compute-frequencies-de: $(foreach newspaper,$(ALL_NEWSPAPERS),compute-frequencies-$(newspaper)-de)


# TARGET: compute-frequencies-fr
#: Compute French word frequencies for all newspapers in parallel
#
# Processes all newspapers concurrently using make's parallel job execution.
# Each newspaper frequency computation runs independently, allowing for efficient resource
# utilization. Use with -j flag to control parallelism: make compute-frequencies-fr -j4
compute-frequencies-fr: $(foreach newspaper,$(ALL_NEWSPAPERS),compute-frequencies-$(newspaper)-fr)


# TARGET: compute-frequencies-en
#: Compute English word frequencies for all newspapers in parallel
#
# Processes all newspapers concurrently using make's parallel job execution.
# Each newspaper frequency computation runs independently, allowing for efficient resource
# utilization. Use with -j flag to control parallelism: make compute-frequencies-en -j4
compute-frequencies-en: $(foreach newspaper,$(ALL_NEWSPAPERS),compute-frequencies-$(newspaper)-en)


# TARGET: compute-all-frequencies
#: Compute word frequencies for all newspapers and all supported languages
#
# Comprehensive frequency computation across all supported languages and newspapers.
# Runs sequentially by language but newspapers within each language run in parallel.
# This is the main entry point for complete corpus frequency distribution workflows.
compute-all-frequencies: compute-frequencies-de compute-frequencies-fr compute-frequencies-en


# TARGET: list-newspapers
#: Display all available newspapers for frequency computation processing
#
# Shows the complete list of newspaper identifiers that will be processed for
# word frequency computation. Useful for verification and debugging of newspaper coverage
# before starting large-scale frequency computation operations.
list-newspapers: newspaper-list-target
	@echo "Available newspapers: $(ALL_NEWSPAPERS)"


# TARGET: compute-frequencies
#: Compute German word frequencies for all newspapers (backward compatibility)
#
# Default target that computes German word frequencies for all newspapers.
# Maintains compatibility with existing workflows that expect German
# as the default language for frequency computation operations.
compute-frequencies: compute-frequencies-de


.PHONY: compute-frequencies-de compute-frequencies-fr compute-frequencies-en compute-all-frequencies
.PHONY: aggregate-frequencies-de aggregate-frequencies-fr aggregate-frequencies-en
.PHONY: list-newspapers compute-frequencies

help-aggregation::
	@echo "LINGPROC FREQUENCY AGGREGATION:"
	@echo "  make compute-frequencies       # Compute German word frequencies for all newspapers"
	@echo "  make compute-frequencies-de    # Compute German word frequencies for all newspapers"
	@echo "  make compute-frequencies-fr    # Compute French word frequencies for all newspapers"
	@echo "  make compute-frequencies-en    # Compute English word frequencies for all newspapers"
	@echo "  make compute-all-frequencies   # Compute all supported language frequencies"
	@echo "  make aggregate-frequencies-de  # Aggregate German newspaper frequencies"
	@echo "  make aggregate-frequencies-fr  # Aggregate French newspaper frequencies"
	@echo "  make aggregate-frequencies-en  # Aggregate English newspaper frequencies"
	@echo "  make list-newspapers           # Show newspapers selected for frequency computation"



$(call log.debug, COOKBOOK END INCLUDE: cookbook/aggregators_lingproc.mk)
