# Makefile — Observatorio del Palmeral
# Common developer tasks.
#
# Docker targets (require Docker + Compose v2):
#   make up            — build images and start containers in the background
#   make down          — stop and remove containers (data volumes preserved)
#   make logs          — follow logs for all services
#   make build         — force-rebuild images without cache
#   make restart       — restart all services
#
# Dev targets (require: pip install -e ".[dev]"):
#   make test          — run the full pytest suite
#   make test-fast     — run only unit tests (no API / integration)
#   make lint          — ruff lint check
#   make format        — ruff auto-format
#   make validate-cfg  — check indicator weight sums in indicators.yaml
#   make clean         — remove __pycache__ and .pytest_cache

.PHONY: up down logs build restart test test-fast test-cov lint format validate-cfg clean

# ── Docker ─────────────────────────────────────────────────────────────────────

up:
	@test -f .env || (echo "ERROR: .env not found — run: cp .env.example .env" && exit 1)
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f

build:
	docker compose build --no-cache

restart:
	docker compose restart

# ── Testing ────────────────────────────────────────────────────────────────────

test:
	python -m pytest

test-fast:
	python -m pytest tests/unit/ -x

test-cov:
	python -m pytest --cov=palmeral --cov-report=term-missing --cov-report=html

# ── Code quality ───────────────────────────────────────────────────────────────

lint:
	python -m ruff check palmeral/ tests/

format:
	python -m ruff format palmeral/ tests/

# ── Config validation ──────────────────────────────────────────────────────────

validate-cfg:
	python -m palmeral.indicators._formula --validate

# ── Cleanup ────────────────────────────────────────────────────────────────────

clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .pytest_cache -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name htmlcov -exec rm -rf {} + 2>/dev/null || true
	find . -name "*.pyc" -delete 2>/dev/null || true
