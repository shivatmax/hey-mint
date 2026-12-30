PY ?= .venv/bin/python
# Test workers: as many as cores, but at most one per 2 GB of RAM (an 8 GB Mac gets 4), never fewer than 2.
# Override with `make test WORKERS=6`; CI passes `-n auto` itself.
WORKERS ?= $(shell cores=$$(sysctl -n hw.ncpu 2>/dev/null || nproc); \
  gb=$$(( $$(sysctl -n hw.memsize 2>/dev/null || echo 17179869184) / 1073741824 )); \
  w=$$(( gb / 2 )); [ $$w -gt $$cores ] && w=$$cores; [ $$w -lt 2 ] && w=2; echo $$w)

.PHONY: help setup locks engine app install dev-install try-app run demo test test-serial test-all ci lint guide clean

help:            ## Show the commands
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-10s %s\n", $$1, $$2}'

setup:           ## Create .venv: dependencies, pytest, ruff and the wake word feature models
	python3 -m venv .venv && $(PY) -m pip install -q -r requirements.txt pytest pytest-xdist ruff
	$(PY) scripts/fetch_wake_models.py

locks:           ## Write the exact library versions and checksums a release is built from (needs uv)
	scripts/lock_deps.sh

engine:          ## Build the screen-control engine (the desktop tool) for make run: build/MintEngine
	cd launcher/engine && xcrun swift build -c release
	mkdir -p build && cp "$$(cd launcher/engine && xcrun swift build -c release --show-bin-path)/JevDesktop" build/MintEngine

app:             ## Build dist/Hey Mint.app and a shareable DMG (Python and models bundled)
	packaging/build_app.sh

install:         ## Build and install ~/Applications/Mint.app
	./install.sh

dev-install:     ## Copy this checkout into the installed Hey Mint.app and restart it (--undo: scripts/dev_install.sh --undo)
	scripts/dev_install.sh

try-app:         ## Build one of mint-apps/ and switch it on in the installed Hey Mint: make try-app APP=peek
	$(PY) scripts/mint_apps.py try $(APP)

run:             ## Run from the checkout in the terminal (hands-free)
	$(PY) -m mint --hands-free

demo:            ## Play the animation tour (no API key needed)
	$(PY) -m mint --demo

test:            ## Offline checks: in parallel, then the timing/footprint tests (marker "serial") alone
	$(PY) -m pytest -q -n $(WORKERS) --dist loadfile -m "not serial"
	$(PY) -m pytest -q -m serial

test-serial:     ## Offline checks one at a time (slower; for debugging a parallel-only failure)
	$(PY) -m pytest

test-all:        ## Also the checks that use the network, AppleScript and ~/Documents/Mint
	MINT_INTEGRATION=1 $(PY) -m pytest

ci:              ## Everything GitHub's CI checks, here, before you push (PYTHONS="3.11 3.12 3.13" for every Python)
	PYTHONS="$(or $(PYTHONS),3.12)" scripts/ci_local.sh

lint:            ## Syntax errors, undefined names and licence headers
	$(PY) -m ruff check mint tests scripts guide
	python3 scripts/spdx_headers.py --check

guide:           ## Rebuild the guide site from guide/src
	$(PY) guide/build.py

clean:           ## Remove caches and build output
	find . -name __pycache__ -type d -prune -exec rm -rf {} + ; rm -rf build dist .pytest_cache .ruff_cache
