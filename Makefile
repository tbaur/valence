# Valence developer tasks. Run `make` with no target to list them.
# Written for GNU Make 3.81 (the macOS default), so no .ONESHELL or .SHELLFLAGS.

SHELL := bash
.DEFAULT_GOAL := help

PYTHON ?= python3.13
VENV := backend/.venv
# Quoted, because the path of the checkout may have a space.
BIN := "$(CURDIR)/$(VENV)/bin"
PY := $(BIN)/python
DIST := frontend/dist
VENV_STAMP := $(VENV)/.installed
# Written once the pinned development tools are installed.
DEV_STAMP := $(VENV)/.dev-tools
NODE_STAMP := frontend/node_modules/.installed
# `make serve API_PORT=9000` wins over VALENCE_PORT in .env. Without it, the settings decide.
API_PORT ?=
PORT_SETTING = $(if $(API_PORT),VALENCE_PORT=$(API_PORT))
# Everything that pip installs is pinned to one version, and must match its hash.
PIP_INSTALL = $(PY) -m pip install --disable-pip-version-check --quiet --require-hashes

.PHONY: help install dev lock audit-backend build run-api run-ui serve lint lint-backend lint-frontend \
	format test test-backend test-frontend check clean distclean

help: ## List targets
	@awk 'BEGIN { FS = ":.*## " } /^[a-z-]+:.*## / { printf "  make %-14s %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

install: $(VENV_STAMP) $(NODE_STAMP) ## Install what Valence needs to run (skips what is current)

dev: $(DEV_STAMP) $(NODE_STAMP) ## Also install the pinned development tools

# The runtime packages only: this is the venv the service runs. Valence itself is not
# installed. valence.sh runs it from backend/app, so there is one copy of the code. A
# venv made by uv has no pip, so ensurepip adds it.
$(VENV_STAMP): backend/requirements.txt backend/valence.sh
	test -x $(PY) || $(PYTHON) -m venv $(VENV)
	$(PY) -m pip --version >/dev/null 2>&1 || $(PY) -m ensurepip >/dev/null
	$(PIP_INSTALL) -r backend/requirements.txt
	install -m 755 backend/valence.sh $(VENV)/bin/valence
	touch $@

# --only-binary refuses to build a development tool from source.
$(DEV_STAMP): $(VENV_STAMP) backend/requirements-dev.txt
	$(PIP_INSTALL) --only-binary=:all: -r backend/requirements-dev.txt
	touch $@

# Each package moves to its newest release that is at least 3 days old, the
# same wait Dependabot uses, so a bad release has time to be pulled first.
lock: $(DEV_STAMP) ## Re-pin both backend/requirements*.txt to releases at least 3 days old
	cd backend && for name in requirements requirements-dev; do \
		$(BIN)/pip-compile --quiet --upgrade --generate-hashes --allow-unsafe \
			--strip-extras --no-emit-index-url --pip-args '--uploaded-prior-to=P3D' \
			--output-file $$name.txt $$name.in || exit 1; \
	done
	$(MAKE) --no-print-directory $(DEV_STAMP)

audit-backend: $(DEV_STAMP) ## pip-audit the backend venv: the tools and the runtime packages
	$(VENV)/bin/pip-audit --progress-spinner off

$(NODE_STAMP): frontend/package.json frontend/package-lock.json
	cd frontend && npm ci
	touch $@

build: $(NODE_STAMP) ## Build the web UI into frontend/dist
	cd frontend && npm run build

run-api: $(VENV_STAMP) ## Develop: the API, restarted on each change
	$(PORT_SETTING) exec $(VENV)/bin/valence serve --reload

run-ui: $(NODE_STAMP) $(VENV_STAMP) ## Develop: the web UI on port 8786, which sends /v1 to the API
	port=$$(cd backend && $(PORT_SETTING) $(PY) -c \
		'from app.settings import get_settings; print(get_settings().port)') \
		&& cd frontend && VALENCE_PORT=$$port exec npm run dev

serve: build $(VENV_STAMP) ## Build the web UI and run Valence
	$(PORT_SETTING) exec $(VENV)/bin/valence serve

lint: lint-backend lint-frontend ## Lint and type-check both sides

lint-backend: $(DEV_STAMP) ## Ruff and mypy
	cd backend && $(PY) -m ruff format --check app tests && $(PY) -m ruff check app tests \
		&& $(PY) -m mypy app tests

lint-frontend: $(NODE_STAMP) ## ESLint, the Prettier check, and tsc
	cd frontend && npm run lint && npm run format:check && npm run typecheck

format: $(DEV_STAMP) $(NODE_STAMP) ## Rewrite both sides in the project's format
	cd backend && $(PY) -m ruff format app tests && $(PY) -m ruff check --fix app tests
	cd frontend && npm run format

test: test-backend test-frontend ## Test both sides with the coverage gates

test-backend: $(DEV_STAMP) ## pytest, then the fail_under gate in pyproject.toml
	cd backend && $(PY) -m pytest --cov=app --cov-report= && $(PY) -m coverage report

test-frontend: $(NODE_STAMP) ## Vitest with the thresholds in vite.config.ts
	cd frontend && npm run test:coverage

check: lint test build ## Everything CI runs except the dependency audits

clean: ## Remove build output, coverage, and caches (keeps dependencies)
	rm -rf $(DIST) frontend/coverage frontend/*.tsbuildinfo
	rm -rf backend/.pytest_cache backend/.mypy_cache backend/.ruff_cache backend/.coverage
	find backend/app backend/tests -name __pycache__ -type d -prune -exec rm -rf {} +

distclean: clean ## Also remove backend/.venv and frontend/node_modules
	rm -rf $(VENV) frontend/node_modules
