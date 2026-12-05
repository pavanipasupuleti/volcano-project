# Priority 3 preliminary evaluation — review notes

## Scope and meaning

This is a small, reproducible synthetic snapshot evaluation. It does not run Kubernetes, measure repair time, or establish production accuracy. The existing Priority 2 report contains the separate live KWOK integration evidence.

The diagnosis code and evaluation adapter were hashed before generation (`data/v3_preliminary/freeze.json`). Predictions never receive the separate answer key. These are post-freeze parameterized cases, but the generator and methods were designed within the same project: this is not independent external validation.

## What varying cluster conditions means on this Mac

KWOK allows different simulated node counts and capacities without provisioning production machines. This dataset uses two or three nodes, different available CPU/memory after reservations, background tenant reservations, selectors, taints, gang requirements, and observation delays/errors. It describes those conditions offline; no local cluster resources were changed during this evaluation.

## Dataset and denominators

- 36 snapshots, separate ownership records, and a separate truth file.
- 32 core cases: four each of CPU, memory, selector, taint, gang, mixed CPU/taint, healthy, and unsupported affinity.
- Four state-only probes: stale evidence, simulated API failure, delayed assignment, and unready nodes.
- Cause-label metrics use 28 supported core cases, including four healthy cases. The four unsupported and four robustness probes do not have supported cause labels; they remain in the 36-case state evaluation.
- Recovery comparison uses the same 24 blocked, supported snapshots for every method. Healthy, unsupported, and state-only probes are excluded from this explicitly defined denominator.
- Generated scheduler-message templates are supplied for two variants and withheld for two variants. This balanced missing-message treatment is an experiment design choice, not a claim about real-cluster message frequency.
- The fourth variant includes an existing tenant workload. All capacity validity checks subtract occupied CPU and memory.

## Diagnosis results

Exact-set accuracy requires every predicted cause to match the full answer set. Unknown predictions count as missed truth labels; missing or duplicate IDs cause evaluation to stop.

| Method | Exact-set accuracy (28 cases) | Micro precision | Micro recall | Micro F1 |
|---|---:|---:|---:|---:|
| message_baseline | 12/28 (42.9%) | 100.0% | 43.8% | 60.9% |
| structural | 28/28 (100.0%) | 100.0% | 100.0% | 100.0% |
| without_reservations | 12/28 (42.9%) | 100.0% | 50.0% | 66.7% |
| without_selectors_taints | 16/28 (57.1%) | 100.0% | 62.5% | 76.9% |

The structural method also matched all 36 declared states. This perfect score on simple controlled constructions is not a generalization claim. The no-reservation ablation drops other workloads from accounting; the selector/taint ablation disables those eligibility checks. These results show their contribution on this selected set, not universal superiority.

### Message availability matters

| Method | Templates provided (14 cases) | Messages withheld (14 cases) |
|---|---:|---:|
| message_baseline | 10/14 (71.4%) | 2/14 (14.3%) |
| structural | 14/14 (100.0%) | 14/14 (100.0%) |
| without_reservations | 6/14 (42.9%) | 6/14 (42.9%) |
| without_selectors_taints | 8/14 (57.1%) | 8/14 (57.1%) |

The existing message baseline outputs one cause, so it cannot exactly match mixed causes. Its high precision alongside low recall reflects correct positive labels plus abstentions/missed causes; it does not mean it diagnosed every case.

## Counterfactual repair comparison — not live repair success

Each method receives the same starting snapshot. No action leaves it unchanged. The fixed policy adds one 4-CPU/8-GiB simulated node with ordinary labels and inherited active experiment taints. The evidence-driven method invokes the frozen planner, applies one hypothetical action, and checks the new model again within action/capacity limits.

| Method | Modeled feasible / blocked cases | Rate | Refusals |
|---|---:|---:|---:|
| no_action | 0/24 | 0.0% | 0 |
| fixed_one_node | 11/24 | 45.8% | 0 |
| evidence_driven | 19/24 | 79.2% | 5 |

A separate exhaustive placement checker, which imports none of the project diagnosis/accounting/planning implementation, agreed on all 72 method–case comparisons and checked all 28 initial supported snapshots. Its schema is deliberately restricted to this dataset. This validates modeled feasibility, not real scheduler behavior or real application completion.

### Limitation found: five refusals

CPU, memory, selector, gang, and mixed variants containing tenant reservations were refused because the current overhead-profile function requires a reference node containing only DaemonSet reservations. The taint-only case did not need capacity profiling. These five refusals stay in the denominator. The frozen implementation was not tuned after seeing the test results.

This is a concrete improvement for a later implementation version: estimate system overhead separately from tenant reservations, while still accounting for all occupied resources. Evaluate the changed version on a new test set; retain these original results.

## Reproduce and inspect

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/evaluate_v3_preliminary.py --output outputs/v3-review-recheck
```

Choose a new output directory each time; existing results are never overwritten. Source and dataset hashes are checked before prediction. Eight result artifacts reproduced byte-for-byte in a temporary rerun. The full offline suite passed 217 tests. Existing v1/v2 data, scenarios, and result tables were not modified.

Files: `data/v3_preliminary/manifest.json`, `truth.json`, `snapshots/`, `ownership/`; `results/v3_preliminary/metrics.json`, `diagnosis_summary.csv`, `recovery_summary.csv`, per-method predictions, and `independent_oracle_checks.json`.

## What to tell the review panel

> I implemented a connected diagnosis-and-recovery workflow and demonstrated it live on a KWOK testbed. In a separate preliminary synthetic evaluation, structural diagnosis exactly matched 28 supported cases. Its modeled repairs made 19 of 24 blocked cases feasible and refused five cases with tenant reservations. I retain these failures and will validate a larger dataset and live baseline comparison in the next phase.

## Remaining Priority 3 work and Priority 4

This completes the agreed small preliminary evaluation, not the full research evaluation. Remaining Priority 3 work includes larger and more heterogeneous cases, freshly collected live snapshots/events, repeated matched live recovery runs against both baselines, and broader transient/API-failure experiments. Do not label the 79.2% modeled feasibility rate as live recovery success.

Priority 4 will add stage timing, distributions and uncertainty, readiness/completion distinctions, automated presentation figures, pinned environment reproduction, and independent evidence backup. No offline replay runtime is reported here as recovery time.
