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
	  'make v5-artifacts     Build an Excel workbook and charts from saved v5 predictions.' \
	  'make cluster-review   Preview the pinned clean-cluster bootstrap (no changes).' \
	  'make cluster-bootstrap Create the pinned local cluster; refuses an existing kind cluster.' \
	  'make priority4-archive Hash and archive ignored timing/recovery evidence.' \
	  'make recovery-review CASE=mixed   Preview the connected recovery smoke scope.' \
	  'make recovery-smoke CASE=mixed    Run one isolated connected recovery test with cleanup.' \
	  'make v5-freeze V5_DATASET=data/v5_heldout      Freeze evaluation code before generating data.' \
	  'make v5-generate V5_DATASET=data/v5_heldout    Generate the frozen held-out v5 cases.' \
	  'make v5-evaluate V5_DATASET=data/v5_heldout V5_RESULTS=results/v5_heldout  Score matched methods.' \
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

.PHONY: dashboard review-evaluate timing-summary v5-artifacts cluster-review cluster-bootstrap priority4-archive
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

V5_ARTIFACTS ?= results/v5_heldout/artifacts
v5-artifacts:
	@$(PYTHON) scripts/build_evaluation_workbook.py --evaluation "$(V5_RESULTS)" --output "$(V5_ARTIFACTS)/v5_evaluation.xlsx"

cluster-review:
	@bash scripts/bootstrap_local_cluster.sh --review

cluster-bootstrap:
	@bash scripts/bootstrap_local_cluster.sh --execute

priority4-archive:
	@$(PYTHON) scripts/archive_priority4_evidence.py

# This bounded smoke command retains the global pause for all ordinary runners.
CASE ?= mixed
.PHONY: recovery-review recovery-smoke
recovery-review:
	@$(PYTHON) scripts/run_recovery_smoke.py --case "$(CASE)"

recovery-smoke:
	@$(PYTHON) scripts/run_recovery_smoke.py --case "$(CASE)" --execute

V5_DATASET ?= data/v5_heldout
V5_RESULTS ?= results/v5_heldout
.PHONY: v5-freeze v5-generate v5-evaluate
v5-freeze:
	@$(PYTHON) scripts/freeze_v5_heldout.py --output "$(V5_DATASET)"

v5-generate:
	@$(PYTHON) scripts/generate_v5_heldout.py --output "$(V5_DATASET)"

v5-evaluate:
	@$(PYTHON) scripts/evaluate_v5_heldout.py --dataset "$(V5_DATASET)" --output "$(V5_RESULTS)"
