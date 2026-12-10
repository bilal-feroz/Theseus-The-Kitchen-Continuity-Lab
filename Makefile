# On Windows without make, use make.cmd: the targets are the same.
PYTHON ?= python3
BIN := .venv/bin
SCENARIO ?= all
PROVIDER ?= scripted

.PHONY: setup model dev test experiment

setup: ## the lab, its tests and one isolated environment per OpenMinion version
	$(PYTHON) -m venv .venv
	$(BIN)/python -m pip install -q -e ".[dev]"
	$(BIN)/theseus setup

model: ## the local model for live runs, needs Ollama
	$(BIN)/theseus setup --model

dev: ## the lab at http://127.0.0.1:8321
	$(BIN)/theseus serve

test:
	$(BIN)/ruff check .
	$(BIN)/python -m pytest -q

experiment: ## make experiment SCENARIO=side-effects PROVIDER=ollama
	$(BIN)/theseus run $(SCENARIO) --provider $(PROVIDER)
