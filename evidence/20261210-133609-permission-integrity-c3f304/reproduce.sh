#!/usr/bin/env sh
# Repeats this experiment from a clean checkout. Needs Python 3.11 or 3.12.
set -eu
python -m venv .venv
if [ -d .venv/bin ]; then . .venv/bin/activate; else . .venv/Scripts/activate; fi
pip install -e .
theseus setup --versions 0.1.25 0.1.26 --model
theseus run permission-integrity --original 0.1.25 --candidate 0.1.26 --provider ollama --model theseus-qwen2.5:3b
