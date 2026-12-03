.PHONY: setup test lint run bench report data-import data-generate data-normalize data-validate evaluate evaluate-unified benchmark docker-build docker-run clean

setup:
	uv sync --frozen

test:
	uv run pytest -q

lint:
	uv run ruff check src tests
	uv run mypy src

run:
	uv run python -m callaudit smoke --input data/sample/calls.jsonl --gold data/sample/gold.jsonl --out reports

bench:
	uv run python -m callaudit bench --n 100000 --workers 1,2,4

benchmark: bench

data-import:
	uv run python -m callaudit data-import

data-generate:
	uv run python -m callaudit data-generate

data-normalize:
	uv run python -m callaudit data-build

data-validate: data-normalize

evaluate:
	uv run python -m callaudit eval --results reports/results.jsonl --gold data/sample/gold.jsonl

evaluate-unified:
	uv run python -m callaudit eval-unified

report:
	uv run python -m callaudit report --in reports --out reports/report.html --gold data/sample/gold.jsonl

docker-build:
	docker build -t callaudit:latest .

docker-run:
	docker run --rm callaudit:latest

clean:
	rm -rf reports/*.jsonl reports/*.json reports/*.html .pytest_cache .mypy_cache .ruff_cache
