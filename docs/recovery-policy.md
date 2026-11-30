# Recovery policy - initial implementation scope

## Environment
Recovery runs only in the dedicated kind-volcano-project test cluster.
KWOK capacity represents scheduling simulation, not real compute capacity.
Historical diagnosis datasets remain unchanged.

## Permitted actions
- Add experiment-owned simulated nodes within configured resource and node-count limits.
- Assign only explicitly allowed synthetic test labels to newly created nodes.
- Remove only an explicitly allowed experiment-owned injected taint.
- Combine permitted actions for mixed faults, observing again after each action.

## Requirements to preserve
- Workload CPU and memory requests.
- Replica count and gang minAvailable.
- Required selectors and placement restrictions.
- Existing real nodes and unrelated workloads.
- System taints and restrictions not owned by the experiment.

## Decision rules
- Use observed job and cluster evidence, not injected-cause answer labels.
- Check resource availability after accounting for existing pod requests.
- Check eligible-node placement, not only aggregate cluster capacity.
- Validate all supported constraints together.
- Refresh evidence before applying an action.
- Reject unsupported constraints, stale plans and actions outside policy limits.
- Return no_action for healthy workloads.
- Stop with an explanation when no permitted repair is available.
- Set finite attempt, timeout and capacity limits before enabling execution.

## Verification
An action completing successfully is not proof of recovery.
Verify required pod assignments and preservation of workload requirements.
Record remaining blockers after unsuccessful attempts.
Separate successful recovery, correct refusal and execution failure.

## Experiment lifecycle
Record before-state, plans, actions, after-state and timing.
Track every resource created or changed by the experiment.
Clean up experiment-owned resources after recording the outcome.
Stop subsequent experiments if cleanup fails.

## Initial execution limits
These are proposed implementation limits, not measured recovery results.
- Maximum additional simulated nodes per experiment: 3.
- Maximum capacity per added node: 32 CPU, 128Gi memory, 110 pod slots.
- Maximum total added capacity: 96 CPU and 384Gi memory.
- Maximum repair actions per experiment: 6.
- Observation timeout after each action: 30 seconds.
- Overall recovery deadline: 300 seconds.
- Choose sufficient capacity within these limits, not the maximum by default.
- Include existing pod requests and expected system-pod overhead in planning.
- Recheck actual node readiness and available capacity after creation.
- Stop and explain if no feasible permitted plan exists within the limits.

## Label and taint allowlists
New simulated nodes may carry these synthetic scheduling labels:
- type=kwok
- disktype=ssd
- zone=far-away

Standard identity labels and experiment ownership metadata are also required.
Synthetic labels do not establish real hardware or geographic capabilities.

Removable injected taints:
- injected/fault=true:NoSchedule
- injected/maintenance=true:NoSchedule

A matching taint is removable only if the current experiment recorded adding it
to that node. Do not remove pre-existing taints merely because their keys match.
Preserve the kwok.x-k8s.io/node=fake:NoSchedule taint and other system restrictions.

## Isolation and mixed-fault experiments
Keep historical scenario scripts unchanged.
New recovery experiments must restrict fault injection to designated simulated nodes.
Recovery workload copies must include an experiment-pool selector to prevent
placement on real nodes or unrelated simulated capacity.
Keep original workload requirements alongside that isolation selector.

While a taint fault remains active, newly added recovery nodes must inherit it.
The planner receives observed state and permitted actions, not injected-cause labels.
The experiment harness controls fault propagation independently of the planner.
Count each node creation or node taint mutation as a separate repair action.
Recheck all supported constraints after every action.
Do not assume every mixed fault needs multiple actions: one suitable new node
may legitimately resolve both CPU and selector constraints.

## Implementation status
This document defines policy only. Automatic recovery is not implemented yet.
