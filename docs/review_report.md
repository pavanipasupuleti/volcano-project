# Project Review Report

Review date: 13 October 2026

## Overall result

The active project uses consistent conventional names, but the review found
correctness issues in experiment execution and historical evidence. Targeted
fixes have been made. The repository cannot yet be certified as fully correct:
a fresh cluster run is required to validate the changes and regenerate clean evidence.

The review used the README and scenario catalog as project references. No separate
system design specification was supplied. Names were assessed against conventional
Python naming and the repository's existing Kubernetes naming pattern, as requested.
Existing staged and unstaged reorganization changes were preserved.

## Findings and actions

| Priority | Finding | Action or result |
|---|---|---|
| High | Events were matched by pod name, allowing events from previous runs to enter new evidence. | Match events by pod UID. Historical evidence was preserved and flagged below. |
| High | Running a taint scenario directly skipped fault setup and teardown. | Single and batch commands now share the setup/run/teardown lifecycle. |
| High | Interruptions and unexpected exceptions could skip workload cleanup or fault teardown. | Cleanup and teardown now run in `finally` blocks. A failed teardown stops execution. |
| High | The teardown shell script hid every kubectl failure with `|| true`. | Select tainted nodes, remove their injected taint, and propagate failures. Repeated teardown is harmless when no injected taints remain. |
| Medium | Timestamp-based IDs could collide and overwrite raw evidence; CSV headers were not checked. | Include the year and microseconds in UTC IDs; reject duplicate IDs, unsafe filename characters, and incompatible CSV headers before workload execution. |
| Medium | Zero or negative wait/failure settings were accepted. | Reject nonpositive values. |
| Medium | Baseline scoring accepted failed runs and unknown truth labels. | Reject invalid rows before generating metrics. |
| Low | The baseline scoring function accepted an unused argument. | Remove the unused argument. |
| Low | A superseded runner duplicated the maintained implementation. | Remove `archive/superseded_code/run_scenario_v1.py`; historical data and logs remain. |
| Low | README wording misdescribed gang predictions and omitted the KWOK controller prerequisite. | Correct the descriptions and document naming conventions, scope, and execution constraints. |

## Naming assessment

- Python filenames, functions, variables, CSV columns, and cause labels consistently use `snake_case`.
- Classes use `PascalCase`; constants use `UPPER_SNAKE_CASE`.
- All seven active scenario IDs match their YAML filenames and Job names exactly.
- Kubernetes resources and scenario files use lowercase hyphenated names.
- Setup and teardown names clearly identify their associated scenario.
- Numbered experiment folders describe the historical sequence; historical IDs are preserved to maintain links between data and logs.
- No broad rename is necessary. Formal compliance with an unavailable design document cannot be established.

## Dataset and baseline validation

- The processed dataset contains 210 rows with 210 unique run IDs: 30 runs for each of seven causes.
- Every row has a matching raw JSON file, and every CSV field matches its corresponding raw `run` field.
- All 242 JSON files parse successfully, including archived evidence and the capacity snapshot.
- No processed row records a run or cleanup error.
- **150 raw records contain scheduling events whose involved-object UID does not match any captured pod.** The current collector fixes this for future runs; historical files have not been rewritten. The last event selected for each historical summary matches a current pod UID, so the stale extra events do not by themselves invalidate the reproduced baseline score.
- The baseline reproduces **150/210 correct predictions (71.4%)** and its output matches the existing confusion matrix exactly.
- Both `exceeds_cluster_capacity` and `gang_min_available` are predicted as `unknown` for all 30 runs in each class. These are limitations of the existing baseline, not fixed by this cleanup.

## Dashboard and cleanup scope

No dashboard application, UI framework, or dashboard dependency exists in the repository.
There is no dashboard implementation to remove. The CLI runner, catalog, baseline,
raw evidence, processed dataset, and confusion matrix remain useful for the current
experiments and a future dashboard. Archived data and logs were retained as experiment
history. Only the unused superseded Python runner was removed.

## Checks performed

- Python syntax checks for source files.
- Parsing of all 14 YAML files and all 242 JSON files.
- Catalog-to-manifest name and scheduler consistency for all seven scenarios.
- Shell syntax validation for setup and teardown scripts.
- Eleven regression tests covering stale events, interruption cleanup, fault teardown,
  single-run setup, duplicate evidence, CSV schema checks, invalid CLI settings,
  refusal to score failed runs, validation before fault setup, and stopping on workload cleanup failure.
- Baseline reproduction and comparison with the saved confusion matrix.

Run the regression suite with:

```bash
python3 -m unittest discover -s tests -v
```

## Remaining limitations and next steps

1. Run a fresh isolated test batch with Volcano and the KWOK controller installed,
   using separate output paths; inspect UID-scoped evidence before replacing the dataset.
2. Read-only cluster checks confirmed five nodes and ready Volcano and KWOK controller deployments.
   End-to-end scenario execution, API schema validation, and image availability were not tested. YAML parsing alone does not establish runtime validity.
3. Cluster installation is not fully automated in this repository. The README identifies
   the missing Volcano and KWOK installation steps.
4. Use a dedicated test cluster and run serially. Scenarios reuse Job names and the taint
   fault modifies nodes; concurrent runs or pre-existing `injected/fault` taints are unsupported.
5. Forced process termination, machine failure, or API unavailability can still prevent
   cleanup. Verify that no experiment resources or injected taints remain after such failures.
6. The cluster-capacity scenario's behavior depends on the actual cluster capacity and
   scheduler configuration; its name describes the intended experiment, not a portable guarantee.

## Follow-up verification

The applied files were rechecked. All 11 regression tests pass. Run settings are
now validated before setup scripts can modify the cluster. Workload cleanup failures
stop the batch immediately so leftover workloads cannot affect later scenarios.

No files were deleted during the follow-up. The following optional material is not
required by the active framework and is proposed for removal only after user approval:

| Path | Contents |
|---|---|
| `experiments/` | Five historical exploration manifests |
| `data/archive/` | 36 prototype evidence and CSV files |
| `logs/development/` and existing files in `logs/batch_runs/` | 334 historical logs in total; new batch logs are generated when needed |
| `archive/` | Empty superseded-code directories |
| `paper/` | Empty placeholder directory |

Keep the framework, scenarios, cluster definitions, current raw/processed data,
results, tests, README, and review documentation. Tests and documentation support
maintenance even though they are not imported at runtime. If cleanup is approved,
update README references to removed historical folders at the same time.

## Update: cleanup carried out (13 October 2026)

The owner approved removing redundant material. Done: 298 per-run batch logs,
the 18-run smoke test and 9 one-off test files from `data/archive/prototype/`.
Kept as evidence: `experiments/`, `logs/development/`, the 12Gi memory checks,
timer tests, excluded rows, and the replaced first CPU run. The superseded runner
was restored to `archive/superseded_code/run_scenario_v1.py`.
A fresh end-to-end test (2 rounds x 7 scenarios, 14 runs, 0 failures) confirmed the
UID-scoped event collection: 0 stale events. It also exposed that the KWOK controller
could lose its pod watch after a cluster restart; restarting the controller fixed it
(see README troubleshooting). `framework/preprocess_dataset.py` now builds
`data/processed/run_events.csv` from the unchanged raw files.
