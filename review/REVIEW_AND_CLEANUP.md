# Project review and cleanup decision

Reviewed 24 November 2026 for the 25 November presentation. No original project files were edited or deleted. Four temporary live scenarios were rehearsed and cleaned up; their evidence is outside the repository. This review does not claim the whole research project or paper is complete.

## Main recommendation

Keep the research project intact for tomorrow. Present it through a terminal and the Excel export. Do not spend the night deleting evidence or rebuilding the cluster. There is no requirement to finish or use the optional dashboard for the prototype demonstration.

The detailed FILE_INVENTORY.md lists **655 files** individually outside managed `.git/` and `.venv/` internals. It identifies purpose, recommendation, simple format checks and tracked/untracked status. External PDFs/archives were catalogued as reference material; their full research contents were not reviewed. Implementation conclusions come from source code, manifests, data and tests, not the project guide.

## Empty folders

`paper/` is the only empty project directory found (excluding Git and virtual-environment internals). There is no manuscript there. Keep it if a report/paper is planned; removing an empty placeholder would not affect the software. It is not evidence of a partially written paper.

## Delete, archive, or keep?

| Item | Needed for the terminal demo? | Recommendation |
|---|---|---|
| Python `__pycache__` / `.pyc` | No | Safe cleanup candidate; automatically regenerated. |
| `.DS_Store`, `__MACOSX/`, `._*` metadata in downloaded references | No | Safe cleanup candidate; not research content. |
| `paper/` empty folder | No | Optional removal; keep if you intend to write a paper. |
| `archive/superseded_code/run_scenario_v1.py` | No | Exclude from demo; retain historical backup, not active code. |
| `archive/1_Live_demo_before_new_runner.py.txt` | No | Old UI backup; optional removal only after saving it elsewhere; currently untracked. |
| `archive/prototype_data/` | No | Historical trial/timing evidence; archive rather than delete blindly. |
| `archive/v2_runs_backup_before_rerun.csv` | No | Keep: documents the pre-rerun state. |
| `logs/development/`, `logs/batch_runs/`, `logs/external_data/` | No | Keep/archive outside presentation view; setup and failure history can be useful. |
| `examples/` | No | Optional teaching/history material. Active runner uses `scenarios/`; keep or archive. |
| `dashboard/` | No | Keep as optional prototype; no need to remove it. Not connected to improved diagnosis. |
| `data/live/` | No for terminal demo | Keep for now: workbook builder reads `live_runs.csv` unconditionally. |
| External ZIP, PDFs and third-party code | No | Keep one source/reference backup outside presentation view. Not your implementation. |
| External Categories/Consequences/Fixes workbooks | No for core demo | Required to rerun `extract_pod_scheduling.py`; keep if preserving reproducibility. |
| `data/external/pod_scheduling_defects.csv` | No for core demo | Keep extracted 12-record reference table; used optionally in workbook export. |
| `.venv/` | Yes for current environment | Keep locally; exclude from submission/copy. About 378 MB and machine-specific. |
| `.git/` | Not directly | Preserve version history and freeze tags locally; omit from a presentation-only copy. |
| Raw JSON / CSV experiment evidence | Yes for validation/reproduction | Keep. JSON and CSV serve different purposes; they are not disposable duplicates. |
| `data/v2/raw_infra_failures/` and `v2_infra_failures.csv` | Not demo-critical | Keep to explain failed attempts and successful reruns. |
| `src/`, `deploy/`, `scenarios/`, `tests/`, `results/`, `dataset/` | Yes | Keep. One-time generators are still useful reproducibility tools. |
| `docs/audits/`, `docs/design/`, `docs/integrity/` | Supporting | Keep. Review records and hashes explain limitations and provenance. |
| `README.md`, dashboard status prose | Supporting | Update later; do not delete just because their status descriptions are stale. |

There are **36 specific cache/macOS metadata files** listed in SAFE_CLEANUP_CANDIDATES.txt. Nothing on that list has been removed. “Not required for tomorrow” does not mean “unnecessary to the project.” No broad `rm -rf` commands are supplied.

## Work already complete

- 210 v1 development runs; 120/120 planned v2 runs; 69 default-scheduler comparison runs.
- Corresponding raw evidence is present; recorded main runs have no run/cleanup errors.
- Saved diagnoses match current code for all 399 main runs.
- 399-row packaged runs/messages/labels tables and Excel workbook exist.
- Five recorded source-file SHA-256 checksums match.
- The 11 framework tests pass; active Python source parses.
- External 12-record extraction exists; it is reference material, not model training/evaluation evidence.

## Work still in progress / limitations to state honestly

1. **Recovery:** draft labels exist, but no implemented fix-and-verify loop. Fault teardown is experiment cleanup, not diagnosis-driven recovery.
2. **Mixed causes:** only one of two causes is identified in the 15 held-out mixed cases. Further structural investigation is missing.
3. **Scenario feasibility correction:** generator still includes the infeasible four-Pod/two-CPU healthy case. The gate does not subtract occupied CPU and currently passes. Five failed healthy trials remain in original results with audit annotations.
4. **Cross-scheduler diagnosis:** comparison finished, but several default-scheduler cases are misdiagnosed. This is a measured limitation, not missing comparison data.
5. **Runner consistency:** v2/default runner error handling is weaker than v1 batch handling; failed cleanup must stop subsequent experiments consistently.
6. **Reproducible setup:** no dependency manifest/lockfile or complete pinned Volcano/KWOK installation procedure in the project. Current local environment works; a clean machine rebuild is not yet turnkey.
7. **Reporting automation:** workbook results are literal values in `build_workbook.py`, rather than dynamically recomputed from predictions. The present values agree with reproduced results; future results would need updating.
8. **Version control:** reorganization is staged and also has unstaged changes. Workbook builder/live evidence and some logs are untracked. Review and commit after deciding scope; do not automatically include all generated files.
9. **Paper/report:** empty `paper/`; no manuscript produced in this review. Paper scope, format and submission requirements still need definition.
10. **Optional UI:** existing prototype only shows baseline/v1 results, has stale completion labels and counts raw unfiltered events. It can remain outside the current terminal-demo scope.

Tests cover the experiment framework and baseline safety checks, not a comprehensive regression suite for the improved diagnoser, v2 gate or recovery. Exported result files are not a replacement for those missing tests.

## Rehearsal and current cluster

The local cluster was checked directly: Docker 28.5.1; Volcano 1.15.3 Helm release; KWOK image 0.7.0; five Ready nodes. Two kindnet Pods were CrashLoopBackOff. Do not describe the cluster as completely healthy; the scheduling-only demonstration was tested successfully despite that issue.

Four live cases (healthy, CPU shortage, cluster capacity, gang) returned correct diagnoses and empty run/cleanup error fields. Healthy scheduling took about 2.7 seconds; each failure observation used a 20-second wait. Final namespace inspection showed no Jobs, PodGroups or Pods left behind. Offline replay, validation, scoring and 11 tests also succeeded.

## Suggested completion order after the prototype presentation

1. Decide report/research scope and expected deliverables with your supervisor.
2. Implement and test recovery if it remains part of the project title/objective.
3. Improve mixed-cause diagnosis and design a genuinely new held-out evaluation; retain the old frozen evaluation intact.
4. Correct capacity accounting for new scenarios and align runner safety behavior.
5. Package dependencies, setup instructions and dynamically generated results.
6. Write the paper/report from verified results, including limitations and the label audit.
7. Commit the reviewed structure and make a presentation/submission copy without caches/environment internals.

Use DEMO_RUNBOOK.md for tomorrow. Nothing needs to be deleted to run that demonstration.
