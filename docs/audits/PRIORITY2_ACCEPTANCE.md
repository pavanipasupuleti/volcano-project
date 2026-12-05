# Priority 2: connected recovery acceptance

Status: the bounded, isolated KWOK recovery prototype is implemented and has live integration evidence for all seven smoke cases. This is not production certification or held-out evaluation.

| Live case | Observed outcome | Repair actions | Cleanup | Evidence |
|---|---|---:|---|---|
| cpu | successful_repair | 1 | verified | [connected-smoke-7ef41a2cc88d](../../outputs/connected-smoke-7ef41a2cc88d/result.json) |
| memory | successful_repair | 1 | verified | [connected-smoke-1510ecdc4ea7](../../outputs/connected-smoke-1510ecdc4ea7/result.json) |
| taint | successful_repair | 1 | verified | [connected-smoke-fff89d19f058](../../outputs/connected-smoke-fff89d19f058/result.json) |
| mixed | successful_repair | 2 | verified | [connected-smoke-c5ba7fef7b3d](../../outputs/connected-smoke-c5ba7fef7b3d/result.json) |
| gang | successful_repair | 1 | verified | [connected-smoke-20a338dc1ffe](../../outputs/connected-smoke-20a338dc1ffe/result.json) |
| healthy | no_action | 0 | verified | [connected-smoke-906c5aed4dbd](../../outputs/connected-smoke-906c5aed4dbd/result.json) |
| unsupported | refused | 0 | verified | [connected-smoke-4f1d7956b21c](../../outputs/connected-smoke-4f1d7956b21c/result.json) |

## What is connected

Observed cluster evidence → structured diagnosis → permitted repair proposal → fresh validation → shared executor → re-observation. The recovery planner receives neither a case name nor an injected-cause answer. Mixed recovery removed a recorded taint and then, after re-observation, added capacity. Healthy and unsupported cases made zero repair actions.

The shared executor records creation intent, checks ownership and identity, guards mutations, verifies new-node overhead, and cleans up its resources. Cleanup includes waiting for system pods bound to deleted test nodes to disappear.

## Verification

- 214 offline tests passed. Failure-path tests cover ambiguous API failure, stale evidence, ownership changes, interrupted execution, budget refusal, and cleanup failure.
- Final live check found no temporary smoke nodes, namespaces, or node-bound pods; no unresolved session journals remain.
- The original five cluster nodes remain. The general live pause remains in place.
- The frozen v1/v2 inputs and results were not modified.

## Failed integration attempts retained

- `outputs/connected-smoke-ec4a48e5eda2/result.json`: mixed / refused; cleanup verified. Full error remains in the original JSON.
- `outputs/connected-smoke-4323d88a9373/result.json`: healthy / execution_failure; cleanup verified. Full error remains in the original JSON.
- `outputs/connected-smoke-8f07fd12b1f7/result.json`: memory / execution_failure; cleanup verified. Full error remains in the original JSON.

These failures exposed delayed orphan-pod garbage collection and setup patch rejection during node activation. Cleanup barriers and activation guards were corrected. Failure journals were archived only after read-only absence checks. Do not present these development runs as a 100% benchmark success rate.

## Limits and next step

KWOK simulates nodes and pod lifecycle. Assignment/completion reported by these simulated pods does not prove a real application executed. API and cleanup failures were exercised offline, not deliberately induced on the live cluster. Older scripted demos remain as historical paths; the connected path is `scripts/run_recovery_smoke.py` and the common orchestrator/executor.

Use `make recovery-review CASE=mixed` to preview, or `make recovery-smoke CASE=mixed` for one supervised live run. Supported cases: cpu, memory, taint, mixed, gang, healthy, unsupported.

Priority 3 remains: freeze the implementation, generate held-out scenarios, compare diagnosis and recovery baselines, and report distributions and failure/refusal outcomes. These smoke inputs are development fixtures, not held-out data.

Checkpoint archive: `outputs/priority2-checkpoint-20261204T033428Z/checkpoint.zip`. It contains source and evidence with hashes, including failed attempts. This is a local archive, not an independent backup. Runs were collected during development; the checkpoint captures the final source state, not a claim that every prior run used byte-identical source.
