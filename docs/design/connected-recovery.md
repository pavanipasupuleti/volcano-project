# Connected recovery prototype

The supported scope is isolated Volcano Jobs on simulated KWOK nodes in the
`kind-volcano-project` test cluster. This is scheduling recovery, not proof of
application execution, production autoscaling, or support for every Kubernetes
constraint.

## One connected path

`collect_recovery_evidence.collect` → `diagnosis_workflow.diagnose` →
`recovery_orchestrator.propose` → fresh collection and renewed proposal →
`RecoveryExecutor.apply` → collect and diagnose again.

The planner receives observations, policy and recorded ownership. It does not
receive an injected-cause label or a scenario name. The smoke harness uses its
case name only to construct the workload and check the expected final outcome.

Supported actions are removal of a recorded, allowlisted test taint and creation
of a simulated node. CPU, memory, pod-slot, selector, and bounded gang placement
checks reuse the existing structural analyzer. Mixed repair is planned in a
hypothetical snapshot, but only one action is executed before observing again.
Unowned taints cannot be bypassed by adding an untainted node.

The capacity estimate includes observed DaemonSet reservations. A new node stays
cordoned until its actual system-pod profile and free resources are verified.
The strategy is bounded and heuristic, not minimum-cost or exhaustive search.

## Shared execution and outcomes

`recovery_executor.py` provides creation, write-ahead resource records, ownership
checks, UID/resourceVersion-guarded patches and deletion, and cleanup for the new
connected path. Historical demo scripts remain for old evidence; their scripted
sequences are not the new recovery workflow.

The workflow reports `no_action`, `successful_repair`, `refused`, or
`execution_failure`. The harness separately verifies cleanup; failure becomes
`cleanup_failure` while retaining `recovery_status`. Planning without execution
returns `planned` or `waiting`. Refusal is not automatically a correct diagnosis:
it counts as an expected refusal only when checked against the test case.

All API calls and recovery loops are bounded. Actions are not retried after an
ambiguous API failure. Action count, added nodes, total CPU and total memory have
cumulative limits. A failed experiment retains its blocking session journal.
Cleanup waits for node-bound pods to disappear as well as the node itself;
otherwise subsequent all-cluster resource accounting can see orphan pods.

## Supervised live checks

The general pause marker remains present. This entry creates a unique namespace,
KWOK baseline and job, then repairs and removes only its owned resources:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/run_recovery_smoke.py --case cpu --execute
```

The equivalent short command is `make recovery-smoke CASE=cpu`.
Use `make recovery-review CASE=cpu` for a preview without cluster calls.
Other cases: `taint`, `mixed`, `memory`, `gang`, `healthy`, `unsupported`.
Without `--execute`, it prints its scope and makes no cluster calls. Never run
cases concurrently. A failed command must be investigated before retrying.
This bounded smoke entry is intentionally separate from enabling unattended
execution on pre-existing workloads.

Evidence is under `outputs/connected-smoke-*/`: input observations, diagnosis,
proposal, fresh validation, action intents, workflow outcome, ownership and
final cleanup result. Existing v1/v2 datasets and results are unchanged.

## Review limits and next evaluation

Successful smoke runs establish integration, not statistical performance.
Priority 3 must freeze this implementation, create held-out scenarios, compare
baselines on identical inputs, and report repair success/refusal/failure with
separate cleanup outcomes. Do not use these smoke cases as held-out test data.
The global cluster snapshots are sequential, not atomic; resource changes after
validation remain possible and require re-observation or refusal. Locks protect
this local project process, not independent users or machines.
