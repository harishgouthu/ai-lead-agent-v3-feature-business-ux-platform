PYTHON ?= python
APP_HOST ?= http://127.0.0.1:8000


.PHONY: test test-unit test-functional test-e2e test-performance test-coverage load-test lint typecheck deps-check security qa

.PHONY: test test-unit test-functional test-e2e test-performance test-coverage load-test lint typecheck deps-check qa


test:
	pytest

test-unit:
	pytest -m unit

test-functional:
	pytest -m functional

test-e2e:
	pytest -m e2e

test-performance:
	pytest -m performance

test-coverage:
	pytest --cov=app --cov-report=term-missing --cov-report=xml

load-test:

	$(PYTHON) scripts/testing/load_test.py --base-url $(APP_HOST) --endpoint /health --endpoint /ready

	$(PYTHON) scripts/testing/load_test.py --base-url $(APP_HOST)


lint:
	ruff check app tests

typecheck:
	mypy app

qa: lint typecheck test-coverage


deps-check:
	diff -u requirements.txt requirements.lock


security:
	bandit -q -r app
	pip-audit -r requirements.lock

