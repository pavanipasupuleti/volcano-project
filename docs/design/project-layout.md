# Volcano application layout

The single maintained UI is `dashboard/app.py`, launched with `make dashboard`. It uses Streamlit. The obsolete Streamlit prototype, legacy multipage launcher, static review website, export server and export-only test were removed after a local ZIP backup. Tracked predecessors remain in Git history.

| Path | Responsibility |
| --- | --- |
| `dashboard/app.py` | Streamlit views: Dashboard, Jobs, Recovery, Cluster, Experiments, Datasets |
| `dashboard/services.py` | Explicit-context reads, recorded evidence, dataset loading, guarded process launch |
| `dashboard/run_job.py` | Persistent child process invoking the shared isolated recovery runner |
| `dashboard/settings.json` | Policy, result sources, dataset and output paths |
| `src/` | Frozen diagnosis, accounting, placement, recovery, scoring and session implementations |
| `scripts/` | Experiment, evaluation and timing entry points |
| `deploy/` | Cluster manifests and recovery policies |
| `data/`, `results/`, `dataset/` | Source datasets, predictions, summaries and historical packages |
| `tests/` | Offline behavior and integration checks |
| `outputs/` | Generated run evidence, dashboard processes, journals and local backups |
| `docs/`, `review/`, `archive/`, `examples/`, `logs/` | Current documentation and dated research/development history |

## Live operations

Opening the app reads nodes, pods and Volcano Jobs using an explicit context. A read failure is displayed as unavailable, not an empty/healthy cluster. Refresh invalidates the short read cache. Job diagnosis recollects observations and checks job identity/specification. It does not mutate existing jobs.

The Recovery Start button launches exactly one allowlisted fixture through `scripts/run_recovery_smoke.py --timing --execute`; no shell command is accepted from the browser. A dashboard launch lock prevents duplicate dashboard processes. The child runner retains the shared experiment lock, ownership checks, action budgets and durable failure journal. A second run is blocked while another is active or unresolved. Evidence stays in a unique `outputs/dashboard-runs/<id>/` directory. Fragment refreshes read status and never start a process.

The orchestration is evidence-driven for supported isolated cases. It is not a general reconciler for arbitrary workloads. A policy-mode enforcement/refactor and further portability work are tracked separately; the current supervised entry point retains the existing explicit execution contract and pause requirement. Do not remove the pause marker to enable it.

## Configuration cleanup boundaries

The UI context comes from the existing policy or `VOLCANO_CONTEXT`; paths derive from the repository root; result-source selections live in one settings file; port and Python executable remain Make variables. Metric values come from actual files and APIs.

Fixed context values, compatibility rules and unused constants in frozen `src/` are not silently rewritten: `data/v3_preliminary/freeze.json` hashes those files. Altering them would invalidate the published evaluation. Future core cleanup requires a new source/evaluation version with the old source preserved. Old fault-injection scenarios, raw evidence and dated audits are research provenance, not disposable UI clutter.

## Recovery evidence

Run history renders observations chronologically. It displays the actual planner/action order, including failures and refusals. Action intent is distinguished from returned-and-verified execution. KWOK node assignment does not establish real application completion. These measurement boundaries are retained in documentation; the UI uses compact data-origin labels rather than a long limitations section.
