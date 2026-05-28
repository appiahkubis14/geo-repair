.PHONY: install install-dev test test-cov lint format type-check clean build docker-build help

PYTHON   := python3
PKG      := geo_repair
TESTS    := tests/

help:
	@echo "geo-repair — available targets:"
	@echo "  install      Install package (core deps)"
	@echo "  install-dev  Install with dev/test deps"
	@echo "  test         Run test suite"
	@echo "  test-cov     Run tests with coverage report"
	@echo "  lint         Ruff lint check"
	@echo "  format       Ruff auto-format"
	@echo "  type-check   mypy type analysis"
	@echo "  clean        Remove build artefacts"
	@echo "  build        Build sdist + wheel"
	@echo "  docker-build Build Docker image"

install:
	pip install -e .

install-dev:
	pip install -e ".[all]"
	pre-commit install

test:
	pytest $(TESTS) -v

test-cov:
	pytest $(TESTS) --cov=$(PKG) --cov-report=term-missing --cov-report=html

lint:
	ruff check $(PKG) $(TESTS)

format:
	ruff format $(PKG) $(TESTS)

type-check:
	mypy $(PKG)

clean:
	rm -rf dist/ build/ *.egg-info .pytest_cache htmlcov .coverage
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true

build: clean
	$(PYTHON) -m build

docker-build:
	docker build -t geo-repair:latest .
