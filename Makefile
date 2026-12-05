.DEFAULT_GOAL := help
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
  'make          Show commands; does not start cluster experiments.' \
  'make demo     Legacy v1 demonstration (blocked while LIVE_EXPERIMENTS_PAUSED exists).' \
  'make dashboard Launch Volcano (Streamlit) at http://127.0.0.1:8599.' \
  'make review-evaluate  Reproduce frozen v3 metrics in a fresh outputs folder.' \
  'make timing-summary   Recreate tables from the recorded timing campaign.' \
	  'make recovery-review CASE=mixed   Preview the connected recovery smoke scope.' \
	  'make recovery-smoke CASE=mixed    Run one isolated connected recovery test with cleanup.' \
	  'make test     Run unit tests; no cluster required.' \
	  'make evaluate Recompute results from saved datasets; no cluster required.' \
	  'make help     Show this help.' \
	  '' \
  'Legacy v1 steps (live stages remain paused; use recovery-smoke for the panel):' \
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

.PHONY: dashboard review-evaluate timing-summary
PORT ?= 8599
dashboard:
	@$(PYTHON) -m streamlit run dashboard/app.py --server.address 127.0.0.1 --server.port "$(PORT)" --browser.gatherUsageStats false

review-evaluate:
	@mkdir -p outputs
	@out=$$(mktemp -d "outputs/review-evaluation.XXXXXX"); $(PYTHON) scripts/evaluate_v3_preliminary.py --output "$$out/results"

CAMPAIGN ?= outputs/priority4-mixed-timing
timing-summary:
	@mkdir -p outputs
	@out=$$(mktemp -d "outputs/timing-summary.XXXXXX"); $(PYTHON) scripts/summarize_recovery_timings.py --campaign "$(CAMPAIGN)" --output "$$out/results"

# This bounded smoke command retains the global pause for all ordinary runners.
CASE ?= mixed
.PHONY: recovery-review recovery-smoke
recovery-review:
	@$(PYTHON) scripts/run_recovery_smoke.py --case "$(CASE)"

recovery-smoke:
	@$(PYTHON) scripts/run_recovery_smoke.py --case "$(CASE)" --execute
