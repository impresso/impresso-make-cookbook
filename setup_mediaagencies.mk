$(call log.debug, COOKBOOK BEGIN INCLUDE: cookbook/setup_mediaagencies.mk)

###############################################################################
# SETUP TARGETS
###############################################################################


setup:: setup-mediaagencies


# USER-VARIABLE: MEDIAAGENCIES_WARM_CACHE
# If set to 1, run the impresso-inference runner on one test text during setup so
# Hugging Face model files are downloaded once before parallel processing starts.
MEDIAAGENCIES_WARM_CACHE ?= 1
  $(call log.debug, MEDIAAGENCIES_WARM_CACHE)


# USER-VARIABLE: MEDIAAGENCIES_SETUP_TEST_TEXT
# Short text used to validate the media-agency pipeline after model download.
MEDIAAGENCIES_SETUP_TEST_TEXT ?= Reuters reported the news from Luxembourg.
  $(call log.debug, MEDIAAGENCIES_SETUP_TEST_TEXT)

# USER-VARIABLE: MEDIAAGENCIES_SETUP_TEST_EXPECTED
# Substring expected in the smoke-test output JSONL (set empty to check only non-empty output).
MEDIAAGENCIES_SETUP_TEST_EXPECTED ?= org.ent.pressagency.reuters
  $(call log.debug, MEDIAAGENCIES_SETUP_TEST_EXPECTED)

DTYPE_MEDIAAGENCIES_HELP := $(if $(filter undefined,$(origin DTYPE_MEDIAAGENCIES)),not configured,$(DTYPE_MEDIAAGENCIES))

help-setup::
	@echo ""
	@echo "MEDIA-AGENCIES SETUP:"
	@echo "  setup-mediaagencies # Download/cache the media-agency model and run a smoke test"
	@echo "                     # Controlled by MEDIAAGENCIES_WARM_CACHE=$(MEDIAAGENCIES_WARM_CACHE)"
	@echo "                     # DTYPE_MEDIAAGENCIES=$(DTYPE_MEDIAAGENCIES_HELP)"


# TARGET: setup-mediaagencies
#: Download/cache the media-agency Hugging Face model and run a smoke test
setup-mediaagencies:
ifeq ($(MEDIAAGENCIES_WARM_CACHE),1)
	mkdir -p $(BUILD_DIR)/setup-smoke-mediaagencies
	MEDIAAGENCIES_SETUP_TEST_TEXT='$(subst ','"'"',$(MEDIAAGENCIES_SETUP_TEST_TEXT))' \
	  $(PYTHON) -c 'import json, os; print(json.dumps({"id": "setup-smoke", "ft": os.environ["MEDIAAGENCIES_SETUP_TEST_TEXT"], "d": "1950-01-01"}))' \
	  > $(BUILD_DIR)/setup-smoke-mediaagencies/in.jsonl
	# On a machine without a visible GPU (e.g. the CPU prepare/decode host) the
	# smoke test runs on CPU in fp32 instead of the configured GPU settings.
	if $(PYTHON) -c 'import sys, torch; sys.exit(0 if torch.cuda.is_available() else 1)'; then \
	  device='$(if $(filter auto,$(DEVICE_MEDIAAGENCIES)),cuda,$(DEVICE_MEDIAAGENCIES))' ; \
	  precision='$(if $(filter float32,$(DTYPE_MEDIAAGENCIES)),fp32,bf16)' ; \
	else \
	  echo "No CUDA device visible: running the smoke test on CPU in fp32." ; \
	  device=cpu ; precision=fp32 ; \
	fi ; \
	TMPDIR=/tmp TORCHINDUCTOR_CACHE_DIR=/tmp/inductor TRITON_CACHE_DIR=/tmp/triton \
	$(PYTHON) -m impresso_inference.tasks.mediaagencies.cli.run \
	  --input $(BUILD_DIR)/setup-smoke-mediaagencies/in.jsonl \
	  --output $(BUILD_DIR)/setup-smoke-mediaagencies/out.jsonl \
	  --model-name $(HF_MODEL_MEDIAAGENCIES) \
	  --revision $(HF_MODEL_REVISION_MEDIAAGENCIES) \
	  --batch-size 1 \
	  --precision "$$precision" \
	  --device "$$device" \
	  --no-filter-anachronistic
	$(if $(strip $(MEDIAAGENCIES_SETUP_TEST_EXPECTED)),grep -q '"$(MEDIAAGENCIES_SETUP_TEST_EXPECTED)"' $(BUILD_DIR)/setup-smoke-mediaagencies/out.jsonl,test -s $(BUILD_DIR)/setup-smoke-mediaagencies/out.jsonl)
	@echo "mediaagencies setup smoke test ok"
else
	@echo "Skipping media-agency Hugging Face cache warmup (set MEDIAAGENCIES_WARM_CACHE=1 to enable)."
endif

.PHONY: setup-mediaagencies

$(call log.debug, COOKBOOK END INCLUDE: cookbook/setup_mediaagencies.mk)
