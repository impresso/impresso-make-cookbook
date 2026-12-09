$(call log.debug, COOKBOOK BEGIN INCLUDE: cookbook/setup_python.mk)

###############################################################################
# PYTHON SETUP TARGETS
# Targets for setting up the Python environment with pip and pipenv, or
# optionally uv (see UV SUPPORT), and for regenerating requirements.txt
###############################################################################

# DOUBLE COLON TARGET specifications

setup:: setup-python-env

setup-python-env: setup-python setup-pip setup-pipenv check-venv-filesystem

help-setup::
	@echo "  make setup-python-env             # Set up the Python environment including pip and pipenv"

# USER-VARIABLE: SYSTEM_PYTHON
# System interpreter used to bootstrap the environment. Only a plain python3 is
# assumed; no specific minor version is required.
SYSTEM_PYTHON ?= python3
  $(call log.debug, SYSTEM_PYTHON)

# USER-VARIABLE: PYTHON_MINOR_VERSION
# Python 3 minor version for the uv venv targets below.
PYTHON_MINOR_VERSION ?= 11
  $(call log.debug, PYTHON_MINOR_VERSION)

# PYTHON and VENV_PATH are defined in make_settings.mk.


# TARGET: setup-python
#: Check that the system python3 is available
setup-python:
	@if ! command -v $(SYSTEM_PYTHON) > /dev/null; then \
		echo "ERROR: $(SYSTEM_PYTHON) not found; install Python 3 or set SYSTEM_PYTHON." >&2 ; \
		exit 1 ; \
	fi
	@$(SYSTEM_PYTHON) --version

.PHONY: setup-python


# TARGET: setup-pip
#: Check that pip works for $(PYTHON) (the project .venv if present)
# Nothing is installed into the system Python (externally managed on recent
# Debian/Ubuntu); create a venv with plain python3 instead.
setup-pip:
	@py=$$(command -v $(PYTHON) 2>/dev/null || echo $(PYTHON)) ; \
	cfg="$$(dirname "$$py")/../pyvenv.cfg" ; \
	if $(PYTHON) -m pip --version > /dev/null 2>&1; then \
		$(PYTHON) -m pip --version ; \
	elif [ -f "$$cfg" ] && grep -q '^uv' "$$cfg"; then \
		echo "$(PYTHON) is a uv-managed venv without pip (use uv pip install)." ; \
	else \
		echo "ERROR: pip is not available for $(PYTHON). Create the project venv:" >&2 ; \
		echo "  $(SYSTEM_PYTHON) -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2 ; \
		exit 1 ; \
	fi

.PHONY: setup-pip

help-setup::
	@echo "  make setup-python                 # Check that $(SYSTEM_PYTHON) is available"
	@echo "  make setup-pip                    # Check that pip works for $(PYTHON)"


# TARGET: setup-pipenv
#: Report whether pipenv is available (only needed for update-pip-requirements-file)
setup-pipenv:
	@if $(PYTHON) -m pipenv --version > /dev/null 2>&1; then \
		$(PYTHON) -m pipenv --version ; \
	else \
		echo "NOTE: pipenv is not available for $(PYTHON); it is only needed to regenerate requirements.txt" \
		     "($(PYTHON) -m pip install pipenv)." ; \
	fi

.PHONY: setup-pipenv

help-setup::
	@echo "  make setup-pipenv                 # Report pipenv availability (needed only to regenerate requirements.txt)"


# TARGET: check-venv-filesystem
#: Checks if virtual environment is on a network filesystem and warns about PyTorch issues
check-venv-filesystem:
ifeq ($(OS),Linux)
	@VENV_DIR="$(VENV_PATH)"; \
	if [ ! -d "$$VENV_DIR" ]; then \
		VENV_DIR="$$(dirname "$$VENV_DIR")"; \
	fi; \
	FS_TYPE=$$(df -T "$$VENV_DIR" 2>/dev/null | tail -1 | awk '{print $$2}'); \
	case "$$FS_TYPE" in \
		nfs|nfs4|cifs|smb|smbfs|fuse.sshfs) \
			echo ""; \
			echo "WARNING: Virtual environment path is on a network filesystem ($$FS_TYPE)"; \
			echo "         Path: $$VENV_DIR"; \
			echo ""; \
			echo "         PyTorch and other libraries with shared objects may fail with:"; \
			echo "         'OSError: failed to map segment from shared object'"; \
			echo ""; \
			echo "         RECOMMENDED SOLUTIONS:"; \
			echo "         1. Create venv on local disk:"; \
			echo "            $(SYSTEM_PYTHON) -m venv /tmp/.venv-impresso"; \
			echo "            /tmp/.venv-impresso/bin/pip install -r requirements.txt"; \
			echo "            gmake VENV_PATH=/tmp/.venv-impresso ..."; \
			echo ""; \
			echo "         2. Or add to .env or config.local.mk:"; \
			echo "            VENV_PATH = /tmp/.venv-impresso"; \
			echo ""; \
			echo "         3. Or use symlink:"; \
			echo "            mv $(VENV_PATH) /tmp/.venv-impresso"; \
			echo "            ln -s /tmp/.venv-impresso $(VENV_PATH)"; \
			echo ""; \
			;; \
	esac
endif

.PHONY: check-venv-filesystem

help-setup::
	@echo "  make check-venv-filesystem        # Check if venv is on network filesystem (Linux only)"


# TARGET: setup-pip-requirements
#: Updates pip package requirements.txt from uv.lock (pyproject.toml) or pipenv
#
# Projects with a pyproject.toml are managed by uv: uv.lock holds the exact
# versions and requirements.txt is exported from it. Projects with a Pipfile
# keep using pipenv; Pipfile.lock then holds the exact versions.
setup-pip-requirements:
	if [ -f pyproject.toml ]; then \
		$(UV) lock && \
		$(UV) export --no-hashes --no-dev --no-emit-project -o requirements.txt ; \
	else \
		pipenv lock && \
		pipenv requirements > requirements.txt ; \
	fi

.PHONY: setup-pip-requirements

help-setup::
	@echo "  make setup-pip-requirements       # Update requirements.txt from uv.lock or pipenv lock data"

# TARGET: update-pip-requirements-file
#: Lock dependencies and regenerate requirements.txt in the project root
#
# Uses uv when the project root has a pyproject.toml, otherwise the project root
# Pipfile, so the target works correctly regardless of the directory make is
# invoked from.
update-pip-requirements-file:
	if [ -f "$(CURDIR)/pyproject.toml" ]; then \
		$(UV) lock --project "$(CURDIR)" && \
		$(UV) export --project "$(CURDIR)" --no-hashes --no-dev --no-emit-project -o "$(CURDIR)/requirements.txt" ; \
	else \
		PIPENV_PIPFILE="$(CURDIR)/Pipfile" pipenv lock && \
		PIPENV_PIPFILE="$(CURDIR)/Pipfile" pipenv requirements > "$(CURDIR)/requirements.txt" ; \
	fi

.PHONY: update-pip-requirements-file

help-setup::
	@echo "  make update-pip-requirements-file # Lock deps and regenerate requirements.txt"


###
# UV SUPPORT
# Optional fast alternative to pip for creating and filling the venv.
# uv installs from requirements.txt, which is exported from uv.lock in projects
# with a pyproject.toml, or from Pipfile.lock in pipenv projects.
#------------------------------------------------------------------------------

# USER-VARIABLE: UV
# uv executable used by the uv targets
UV ?= uv
  $(call log.debug, UV)

# USER-VARIABLE: UV_REQUIREMENTS_FILE
# Requirements file that the uv targets install into VENV_PATH
UV_REQUIREMENTS_FILE ?= requirements.txt
  $(call log.debug, UV_REQUIREMENTS_FILE)


# TARGET: setup-uv
#: Checks that uv is available and prints install hints otherwise
#
# uv is not installed automatically: pip --user installs are refused by
# externally managed Pythons (PEP 668, e.g. Homebrew or Debian 12+).
setup-uv:
	@if ! command -v $(UV) > /dev/null; then \
		echo "ERROR: uv not found (UV=$(UV)). Install it with one of:" >&2; \
		echo "  brew install uv" >&2; \
		echo "  pipx install uv" >&2; \
		echo "  curl -LsSf https://astral.sh/uv/install.sh | sh" >&2; \
		exit 1; \
	fi
	@echo "uv found: $$(command -v $(UV)) ($$($(UV) --version))"

.PHONY: setup-uv


# TARGET: create-venv-uv
#: Creates VENV_PATH with uv for Python 3.$(PYTHON_MINOR_VERSION) if it does not exist
create-venv-uv: setup-uv
	if [ ! -x "$(VENV_PATH)/bin/python" ]; then \
		$(UV) venv --python 3.$(PYTHON_MINOR_VERSION) "$(VENV_PATH)" ; \
	fi

.PHONY: create-venv-uv


# TARGET: setup-venv-uv
#: Creates VENV_PATH with uv (if missing) and installs UV_REQUIREMENTS_FILE into it
setup-venv-uv: create-venv-uv
	$(UV) pip install --python "$(VENV_PATH)/bin/python" -r "$(UV_REQUIREMENTS_FILE)"

.PHONY: setup-venv-uv


# TARGET: sync-venv-uv
#: Makes VENV_PATH match UV_REQUIREMENTS_FILE exactly (removes extra packages)
sync-venv-uv: create-venv-uv
	$(UV) pip sync --python "$(VENV_PATH)/bin/python" "$(UV_REQUIREMENTS_FILE)"

.PHONY: sync-venv-uv

help-setup::
	@echo "  make setup-uv                     # Check that uv is available (prints install hints otherwise)"
	@echo "  make create-venv-uv               # Create $(VENV_PATH) with uv for Python 3.$(PYTHON_MINOR_VERSION) if missing"
	@echo "  make setup-venv-uv                # Create $(VENV_PATH) with uv and install $(UV_REQUIREMENTS_FILE)"
	@echo "  make sync-venv-uv                 # Make $(VENV_PATH) match $(UV_REQUIREMENTS_FILE) exactly"


# TARGET: clean-setup
#: Remove local Python setup/cache artifacts
clean-setup::
	# Removing Python bytecode caches...
	rm -rvf lib/__pycache__ || true

.PHONY: clean-setup

help-setup::
	@echo "  make clean-setup                  # Remove local Python setup/cache artifacts"

$(call log.debug, COOKBOOK END INCLUDE: cookbook/setup_python.mk)
