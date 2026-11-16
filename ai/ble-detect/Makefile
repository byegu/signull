# ai/ble-detect 얇은 래퍼. 모든 명령은 python -m bledetect 와 같다.
PY ?= .venv/bin/python
UV ?= ~/.local/bin/uv
SPLIT ?= default
MODEL ?= _dummy
MODELS ?= rule,lgbm,gru,tcn
SESSION ?=
SPEED ?= 0

.PHONY: venv ingest validate split featurize train evaluate compare replay synth test pipeline

venv:
	$(UV) venv .venv --python 3.10
	$(UV) pip install --python $(PY) -r requirements.txt
	$(UV) pip install --python $(PY) -e . --no-deps

ingest:
	$(PY) -m bledetect ingest
validate:
	$(PY) -m bledetect validate
split:
	$(PY) -m bledetect split
featurize:
	$(PY) -m bledetect featurize --split $(SPLIT)
train:
	$(PY) -m bledetect train --model $(MODEL) --split $(SPLIT)
evaluate:
	$(PY) -m bledetect evaluate --model $(MODEL) --split $(SPLIT)
compare:
	$(PY) -m bledetect compare --models $(MODELS) --split $(SPLIT)
replay:
	$(PY) -m bledetect replay --models $(MODELS) --session $(SESSION) --speed $(SPEED) --split $(SPLIT)
synth:
	$(PY) -m bledetect synth --out data_synth/raw
test:
	$(PY) -m pytest tests
pipeline: ingest validate split featurize
