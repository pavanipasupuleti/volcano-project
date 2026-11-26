.DEFAULT_GOAL := all
SHELL := /bin/bash
.NOTPARALLEL:

PYTHON ?= .venv/bin/python
export PYTHON
export PYTHONDONTWRITEBYTECODE := 1

.PHONY: all demo test evaluate help check prepare run validate baseline diagnose score

all:
	@bash scripts/project.sh all

demo:
	@bash scripts/project.sh demo

test:
	@bash scripts/project.sh test

evaluate:
	@bash scripts/project.sh evaluate

check:
	@bash scripts/project.sh check

prepare run validate baseline diagnose score:
	@bash scripts/steps.sh $@

help:
	@printf '%s\n' \
	  'make          Check cluster, test, run all 7 scenarios once, validate, diagnose and score.' \
	  'make demo     Run 4 live demonstration scenarios, validate, diagnose and score.' \
	  'make dashboard Open the live-demo dashboard at http://localhost:8599.' \
	  'make test     Run unit tests; no cluster required.' \
	  'make evaluate Recompute results from saved datasets; no cluster required.' \
	  'make help     Show this help.' \
	  '' \
	  'Step by step (run in this order):' \
	  '1. make check     Check Docker, context, nodes and controllers.' \
	  '2. make test      Run unit tests.' \
	  '3. make prepare   Create and remember a new output folder.' \
	  '4. make run       Run the seven scenarios once in that folder.' \
	  '5. make validate  Validate raw evidence and clean events.' \
	  '6. make baseline  Run and score the message-only baseline.' \
	  '7. make diagnose  Run the improved diagnoser.' \
	  '8. make score     Score the improved diagnoses.' \
	  '' \
	  'Live commands require running Docker and the existing kind-volcano-project context.' \
	  'New outputs: outputs/<mode>.<unique-id>/ (original datasets are preserved).' \
	  'No environment activation needed. Override Python: make test PYTHON=/path/to/python'

.PHONY: dashboard
dashboard:
	@$(PYTHON) -m streamlit run dashboard_prototype/app.py --server.port 8599 --browser.gatherUsageStats false
