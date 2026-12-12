
###############################################################################
# Build System Configuration
# Global settings for shell execution, error handling, and cleanup
#
# This section sets up the shell, enforces strict error handling,
# manages intermediate files, and suppresses default Make rules.
###############################################################################




# SYSTEM CONFIGURATION
# Configure shell and error handling


# USER-VARIABLE: SHELL
# Defines the shell to use for executing commands.
#
# This setting ensures that all commands run within the specified shell.
SHELL ?= /bin/dash
  $(call log.info, SHELL)

# VARIABLE: SHELLOPTS
# Enables strict error handling for the shell.
#
# - errexit: Exit immediately if a command exits with a non-zero status.
# - pipefail: Return the exit status of the last command in a pipeline that failed.
export SHELLOPTS := errexit:pipefail


# SPECIAL VARIABLE: MAKEFLAGS
# SETTINGS FOR THE MAKE PROGRAM
# Enable warning for undefined variables
export MAKEFLAGS += --warn-undefined-variables --no-builtin-rules --no-builtin-variables 
  $(call log.debug, MAKEFLAGS)

# USER-VARIABLE: AWS_REQUEST_CHECKSUM_CALCULATION, AWS_RESPONSE_CHECKSUM_VALIDATION
# boto3/botocore >= 1.36 send default request checksums that the SWITCH S3
# endpoint rejects (MissingContentLength on uploads). Only compute and validate
# checksums when an operation requires them.
export AWS_REQUEST_CHECKSUM_CALCULATION ?= when_required
  $(call log.debug, AWS_REQUEST_CHECKSUM_CALCULATION)
export AWS_RESPONSE_CHECKSUM_VALIDATION ?= when_required
  $(call log.debug, AWS_RESPONSE_CHECKSUM_VALIDATION)

# USER-VARIABLE: VENV_PATH
# Project-local virtual environment, as created by pipenv with
# PIPENV_VENV_IN_PROJECT=enabled (see dotenv.sample).
VENV_PATH ?= .venv
  $(call log.debug, VENV_PATH)

# USER-VARIABLE: PYTHON
# Python interpreter used by all cookbook recipes. Recipes must call $(PYTHON),
# never a bare python3. Resolution order:
#   1. PYTHON set on the command line, in the environment, or in a config file
#   2. $(VIRTUAL_ENV)/bin/python of an activated venv (pipenv shell, pipenv run)
#   3. $(VENV_PATH)/bin/python of the project-local venv
#   4. python3
# The value is resolved once and exported, so recursive make calls and
# collection workers use the same interpreter.
ifeq ($(origin PYTHON),undefined)
  PYTHON := $(firstword \
    $(if $(filter-out undefined,$(origin VIRTUAL_ENV)),$(wildcard $(VIRTUAL_ENV)/bin/python)) \
    $(wildcard $(abspath $(VENV_PATH))/bin/python) \
    python3)
endif
  $(call log.info, PYTHON)
export PYTHON

# USER-VARIABLE: UPLOAD_RECOVERY_DIR
# Preserve failed transfers outside the mirrored S3 tree before Make removes $@.
# Set empty to disable recovery copies.
UPLOAD_RECOVERY_DIR ?= $(if $(strip $(BUILD_DIR)),$(BUILD_DIR),build.d)/recovery
  $(call log.info, UPLOAD_RECOVERY_DIR)
export UPLOAD_RECOVERY_DIR


# SPECIAL TARGET: .SECONDARY
# Preserve intermediate files generated during the build process.
#
# Without this, intermediate files may be automatically deleted.
.SECONDARY:


# SPECIAL TARGET: .DELETE_ON_ERROR
# Delete intermediate files if the target fails.
#
# Ensures that partially generated files do not remain in case of an error.
.DELETE_ON_ERROR:


# SPECIAL TARGET: .SUFFIXES
# Suppress all default suffix-based implicit rules.
#
# This prevents Make from using built-in suffix-based rules, ensuring only explicitly defined rules apply.
.SUFFIXES:


# VARIABLE: EMPTY
# Defines an empty string variable.
#
# This is useful for various Makefile constructs where an empty value is needed.
EMPTY :=
  $(call log.debug, EMPTY)


# Keep make output concise for longish recipes
ifneq ($(findstring DEBUG,$(LOGGING_LEVEL)),)
  MAKE_SILENCE_RECIPE ?= 
else
  MAKE_SILENCE_RECIPE ?= @
endif
  $(call log.info, MAKE_SILENCE_RECIPE)
