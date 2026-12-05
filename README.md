# Volcano scheduling diagnosis and guarded recovery

A local research prototype that observes Kubernetes scheduling problems, diagnoses supported blockers, proposes a permitted repair, validates fresh evidence, executes a guarded action, and checks assignment again.

The environment uses **kind + Kubernetes + Volcano + simulated KWOK nodes**. Scheduling on a simulated node does not establish real application readiness or completion.

## Start Volcano

```sh
make dashboard
# Open http://127.0.0.1:8599
# Optional: make dashboard PORT=8600
```

There is one maintained Streamlit application: `dashboard/app.py`. The previous prototype and static website were removed after being preserved in `outputs/dashboard-consolidation-backup.zip` and, where tracked, Git history.

The sidebar provides Dashboard, Jobs, Recovery, Cluster, Experiments, Performance and Datasets. Dashboard and Cluster refresh live Kubernetes API objects every ten seconds. CPU charts compare pod resource requests with node allocatable capacity; this cluster has no Prometheus CPU utilization feed. Pod phases separate infrastructure pods from workload and experiment pods. Jobs can diagnose a selected existing Volcano Job without changing it. Recovery starts a bounded isolated scenario and follows its process, diagnosis, repair evidence and cleanup. It does not repair arbitrary application jobs. Performance shows recorded recovery timings, variation across runs, cleanup outcomes and the captured tool versions; it distinguishes Kubernetes assignment from application readiness, which is not measured on KWOK.

Saved experiment results are labelled separately from live readings. Historical v1/v2/default datasets and v3 snapshots remain accessible from Datasets. Existing research data is never reset or deleted by the application.

## Commands

| Command | Purpose | Cluster changes? |
| --- | --- | --- |
| `make` / `make help` | Show commands | No |
| `make dashboard` | Start the unified Streamlit application | Reads; recovery requires the Start recovery button |
| `make test` | Run offline tests | No |
| `make review-evaluate` | Reproduce frozen v3 metrics into a new directory | No |
| `make timing-summary` | Recreate saved timing tables | No |
| `make v5-artifacts` | Build an Excel workbook with charts from saved v5 prediction tables | No |
| `make cluster-review` | Preview the pinned clean-cluster setup | No |
| `make cluster-bootstrap` | Create a new pinned kind/Volcano/KWOK cluster; refuses if one exists | Yes |
| `make priority4-archive` | Hash and archive the ignored Priority 4 recovery evidence | No |
| `make recovery-review CASE=mixed` | Preview the isolated experiment | No |
| `make recovery-smoke CASE=mixed` | Execute one owned experiment and verify cleanup | Yes |
| `make evaluate` | Recompute historical v1/v2 results | No |

The interpreter defaults to `.venv/bin/python`; override with `PYTHON=/path/to/python`. Direct dashboard dependencies are pinned in `requirements-dashboard.txt`; the captured full Python 3.12 macOS arm64 environment is locked in `requirements-lock-macos-arm64-py312.txt`. A fresh local cluster can be created with `make cluster-review` followed by `make cluster-bootstrap`; the bootstrap refuses to modify an existing kind cluster. It pins the kind node image, Volcano release manifest, KWOK release manifests, and scheduler configuration. It does not install Docker Desktop or host command-line tools.

`dashboard/settings.json` selects result sources, dataset paths, the policy and output locations. Live reads use `VOLCANO_CONTEXT` if set, otherwise the policy context. Dashboard recovery refuses a context that differs from its policy. `PORT` selects the UI port. No username-specific filesystem path is needed.

Keep `LIVE_EXPERIMENTS_PAUSED` in place. Legacy live runners remain paused; supervised recovery uses the existing isolated entry point and shared session lock. It creates a uniquely owned namespace, simulated nodes and a workload, then verifies cleanup. A process continues if the browser closes; reopening Recovery shows its persisted state. An unresolved journal or interrupted dashboard process blocks a new launch and requires investigation.

## Evidence available for review

| Study | Meaning | Source |
| --- | --- | --- |
| Historical v1/v2 and default-scheduler records | Earlier experimental datasets, retained separately | `data/processed/`, `data/v2/`, `dataset/` |
| v3 preliminary snapshot evaluation | 36 synthetic snapshots; 28 cause-scored; 24 modeled recovery comparisons | `data/v3_preliminary/`, `results/v3_preliminary/` |
| Live mixed-fault timing campaign | Twenty isolated KWOK scheduling experiments; 20 repairs, assignments and cleanups verified | `results/priority4_mixed_timing/summary-20run-20261206/` |

The preliminary structural diagnosis achieved exact cause sets on 28/28 scored snapshots; the message baseline achieved 12/28. Modeled evidence-driven repair made placement feasible on 19/24 cases with five retained refusals. These are not live repair rates or production accuracy.

All 20 recorded mixed-fault runs reported successful repair, observed assignment and verified cleanup. Median workflow time was 2.78 seconds (range 1.52–3.02 seconds); median cleanup time was 113.11 seconds. This is a repeated single-environment KWOK campaign, not a general latency guarantee or evidence of real application readiness.

Environment versions and dashboard/timing reproduction steps are documented in [Priority 4 reproducibility](docs/PRIORITY4_REPRODUCIBILITY.md). `make v5-artifacts` turns the saved held-out diagnosis and modeled recovery prediction tables into an Excel workbook with charts. `make timing-summary` writes timing CSV/JSON tables and SVG figures from the recorded campaign.

## Architecture and file organization

- `src/`: evidence collection, accounting, eligibility, placement, diagnosis, planning, guarded execution, scoring, and shared sessions.
- `scripts/`: experiment and evaluation entry points and reporting.
- `dashboard/`: the single Streamlit application, data adapters, process wrapper and configuration.
- `deploy/`: cluster manifests and recovery policy. `scenarios/`: historical versioned fixtures.
- `data/`: evidence and truth. `results/`: predictions and summaries. `dataset/`: historical packaged data.
- `tests/`: offline checks. `docs/`: architecture, audits, evidence scope, and limitations.
- `outputs/`: ignored generated evidence, session journals, backups and website exports. Back up important evidence independently.

See [project layout and configuration findings](docs/design/project-layout.md) and [connected recovery architecture](docs/design/connected-recovery.md). Frozen source hashes and dataset paths are preserved; cosmetic renaming must not invalidate published evaluations.

## Review reports and remaining work

- [Priority 2: connected recovery](docs/audits/PRIORITY2_ACCEPTANCE.md)
- [Priority 3: preliminary evaluation](docs/audits/PRIORITY3_PRELIMINARY.md)
- [Priority 4: live timing definitions and results](docs/audits/PRIORITY4_PRELIMINARY.md)

Remaining work includes larger and harder evaluations, live no-action/fixed-policy comparisons, independent backups, clean-environment installation verification, and real application completion measurements. The prototype is suitable for a preliminary demonstration within these stated limits.
