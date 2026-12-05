# Priority 3 — v5 held-out evaluation and live repair confirmation

## Summary

On 2026-12-05, the guarded node activation fix passed one bounded live CPU-shortage recovery on the local `kind-volcano-project` cluster. The workflow diagnosed the blocked job, proposed and validated one simulated recovery node, activated it using the corrected ownership-label guard, observed Volcano assign the job, and verified cleanup. The global live-experiment pause marker remains in place.

A separate, offline v5 evaluation contains 68 synthetic cases. Diagnosis methods receive the same 68 snapshot IDs; cause metrics score the 56 supported labeled cases. Recovery methods receive the same 48 supported blocked cases. The v1, v2, and v3 frozen data and result directories were not changed.

## Live smoke evidence

- Evidence: `outputs/connected-smoke-55dbc3f34e09/`
- Result: `successful_repair`; one action; one simulated node added; assignment observed; cleanup `verified`.
- The complete job specification stayed unchanged. The workflow did not verify real application readiness or completion (`application_completion_verified: false`). KWOK confirms scheduling behavior only.
- Workflow wall time: 1.060 s. Assignment was first observed 2.545 s after Job submission. The assignment value is a polling bound, not an exact scheduler binding timestamp.
- Cleanup took 112.004 s, mostly waiting for owned resources and namespace deletion to finish. The run exited with no active safety journal. Follow-up API reads found neither the run namespace nor its recovery node.
- Stage timings and the guarded patch observations are stored with the run evidence.

## Held-out dataset design

`data/v5_heldout/freeze.json` froze hashes of 22 diagnosis, recovery, generator, evaluator, and policy files before case generation. `manifest.json` and its file hashes protect the generated cases. The version includes:

- 64 core snapshots: eight each for CPU, memory, selector mismatch, taint, gang, mixed CPU/taint, healthy/no-op, and unsupported constraints.
- Four state-only probes: stale evidence, simulated API failure, delayed assignment, and an unready node.
- Two-, three-, and four-node profiles with different CPU and memory capacities.
- Concurrent tenant reservations in 32 of the core snapshots. Scenario validity uses occupied capacity after accounting for background pod requests.
- Gang minima sized above aggregate available CPU/memory slots, while every individual replica can fit on at least one node.
- Provided scheduler-message templates in half the core profiles and withheld messages in the other half.

All four diagnosis methods predict all snapshot IDs. Cause scores exclude unsupported and state-only cases, but all 68 cases are included in state accuracy. Recovery comparisons use the same 48 CPU, memory, selector, taint, gang, and mixed cases.

## Diagnosis results

| Method | Exact set | Exact accuracy (95% Wilson interval) | Micro precision | Micro recall | Micro F1 | State accuracy |
|---|---:|---:|---:|---:|---:|---:|
| Message baseline | 24/56 | 42.9% (30.8–55.9%) | 100.0% | 43.8% | 60.9% | 41.2% (28/68) |
| Structural diagnosis | 51/56 | 91.1% (80.7–96.1%) | 100.0% | 92.2% | 95.9% | 92.6% (63/68) |
| Without reservations | 24/56 | 42.9% (30.8–55.9%) | 100.0% | 50.0% | 66.7% | 64.7% (44/68) |
| Without selector/taint checks | 27/56 | 48.2% (35.7–61.0%) | 100.0% | 54.7% | 70.7% | 69.1% (47/68) |

All five structural mismatches are high-replica gang cases. The bounded placement search reached its 10,000-state limit and returned `unknown`; it did not invent a diagnosis. This is a known diagnoser limit, retained in the scores. The intervals describe binomial sampling uncertainty only; they do not account for synthetic-data design or domain shift.

## Modeled repair comparison

| Method | Feasible after policy | Rate | Infeasible | Refused |
|---|---:|---:|---:|---:|
| No action | 0/48 | 0.0% | 48 | 0 |
| Fixed one-node policy | 12/48 | 25.0% | 36 | 0 |
| Evidence-driven planner | 25/48 | 52.1% | 0 | 23 |

The planner refused 18 cases because its current overhead estimator requires a node profile containing only DaemonSet reservations; those snapshots included tenant reservations. It refused five high-replica gang cases as unsupported or uncertain. The planner did not count these refusals as repairs. These are model feasibility results, not live recovery rates.

## v4 pilot correction

The first expanded pilot, `data/v4_heldout/`, is preserved but should not be cited as the final benchmark. Its gang generator used `node_count + 1` replicas, which did not always exceed the total placement capacity because several pods could share a node. The pilot evaluation exposed the defect. v5 corrects the construction by calculating occupied-capacity slots first, validates that condition independently, and uses a new seed and new IDs after freezing the v5 source hashes.

## Reproduction

On a fresh checkout with the project's Python environment:

```bash
make v5-freeze V5_DATASET=data/v5_heldout
make v5-generate V5_DATASET=data/v5_heldout
make v5-evaluate V5_DATASET=data/v5_heldout V5_RESULTS=results/v5_heldout
```

For another run, choose new paths, for example `V5_DATASET=data/v5_reproduction` and `V5_RESULTS=outputs/v5_reproduction`. The evaluator verifies source and dataset hashes, exact ID coverage, and refuses cluster API calls.

## Limits and remaining work

The Priority 3 local evaluation and the broader matched comparisons are now complete for this project stage. The results are project-authored synthetic evidence plus one bounded KWOK live scheduling repair. They do not establish production-cluster accuracy, real application health, external validity, or general-purpose recovery. Priority 4 still needs environment capture/pinning, automated paper figures/tables, and reproducible timing distributions. Any later diagnoser change requires another fresh held-out version before scoring.
