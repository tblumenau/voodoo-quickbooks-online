.PHONY: install test coverage lint format check openapi run build

install:
	python -m pip install -r requirements-dev.txt

test:
	pytest -q

coverage:
	pytest --cov=voodoo_quickbooks_online --cov-report=term-missing --cov-fail-under=80

lint:
	ruff check .

format:
	ruff format .

check: lint
	ruff format --check .
	python -m compileall -q voodoo_quickbooks_online tests scripts server.py
	python scripts/validate_examples.py
	python scripts/check_markdown_links.py
	python scripts/generate_openapi.py --check
	pytest -q

openapi:
	python scripts/generate_openapi.py

run:
	python server.py

build:
	python -m build
