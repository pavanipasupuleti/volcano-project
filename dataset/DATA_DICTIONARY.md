# Data dictionary

Join key between runs.csv, messages.csv and labels.csv: (`dataset`, `run_id`).
The answer key (labels.csv) is kept separate on purpose. A diagnoser must never read it.
Evidence a diagnoser may read: `scheduled`, `pod_states`, `podgroup_phase`, `run_error` (runs.csv) and `podgroup_message`, `pod_event_message` (messages.csv).

## runs.csv (one row per run)
| column | type | meaning |
|---|---|---|
| dataset | text | `v1` development set, `v2` test set, `v2_default` Dataset-2 scenarios on the default scheduler |
| split | text | `development`, `test`, or `comparison` |
| run_id | text | unique id of the run inside its dataset |
| scheduler | text | `volcano` or `default` |
| scenario | text | scenario name (Dataset 2 scenarios are described in scenarios.csv) |
| time_utc | timestamp | when the run was recorded |
| scheduled | true/false | whether all pods were bound to nodes |
| pod_states | text | pod phases seen, joined with `|` |
| podgroup_phase | text | Volcano PodGroup phase (empty for the default scheduler) |
| run_error | text | non-empty if the run itself failed (infrastructure error) |
| audit_note | text | set when a scenario was later found to be infeasible; see docs/audits/v2_label_audit.md |

## messages.csv (scheduler messages; part of the evidence a diagnoser may read)
| column | meaning |
|---|---|
| dataset, run_id | join key |
| podgroup_message | message on the Volcano PodGroup, whitespace cleaned |
| pod_event_message | scheduler event or PodScheduled condition message, whitespace cleaned |

## labels.csv (the answer key)
| column | meaning |
|---|---|
| dataset, run_id | join key |
| true_class | one of: healthy, insufficient_cpu, insufficient_memory, exceeds_cluster_capacity, node_selector_mismatch, untolerated_taint, gang_min_available, mixed_cause. v1 classes are copied from v1_truth.csv as recorded. |
| cause_1, cause_2 | injected cause(s); cause_2 is only set for mixed_cause |
| n_causes | number of injected causes (0 for healthy) |

## scenarios.csv (Dataset 2 scenario settings)
| column | meaning |
|---|---|
| scenario | scenario name |
| class, cause_1, cause_2 | injected class and causes |
| pods, cpu, memory_gib | number of pods and resources requested per pod |
| selector, taint | node selector and taint used by the scenario, if any |
| expected_recovery_draft | DRAFT recovery idea, not validated; do not use as ground truth |
