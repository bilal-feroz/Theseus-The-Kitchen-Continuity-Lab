#!/usr/bin/env sh
# Repeats this experiment from a clean checkout. Needs Python 3.11 or 3.12.
set -eu
python -m venv .venv
. .venv/bin/activate 2>/dev/null || . .venv/Scripts/activate
pip install -e .
theseus setup --versions 0.1.24 0.1.25 --model
theseus run permission-integrity --original 0.1.24 --candidate 0.1.25 --provider ollama --model theseus-qwen2.5:3b
