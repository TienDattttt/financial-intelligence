PYTHON ?= python

.PHONY: test lint run-mvp

test:
	$(PYTHON) -m pytest

lint:
	$(PYTHON) -m ruff format --check src scripts tests
	$(PYTHON) -m ruff check src scripts tests
	$(PYTHON) -m mypy --strict src/finintel scripts/backup_to_r2.py scripts/verify_backup_restore.py tests/unit

run-mvp:
	$(PYTHON) -m finintel.pipeline.cli run --source file
