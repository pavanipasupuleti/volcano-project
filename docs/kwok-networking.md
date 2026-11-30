# KWOK networking setup

Scope: dedicated Kind + KWOK scheduling simulation.

Problem:
The simulated nodes advertised 10.244.1.7 as their InternalIP.
Kindnet attempted unreachable routes through that address and crashed.

Correction:
Existing simulated nodes were patched to hostname-only status addresses.
The node-initialize Stage now assigns a hostname when addresses are absent.
Existing addresses are preserved.

For new installations:
Install KWOK and its default stages first, then run:
kubectl --context kind-volcano-project apply -f deploy/kwok-node-initialize.json

For existing nodes:
Back up their node definitions first.
Patch only the simulated nodes' status.addresses to contain their own
name with type Hostname. Applying the Stage alone does not replace
existing addresses. Never apply this policy to real nodes.

Validation on November 30, 2026:
- Real kindnet pods recovered and restart counts stabilized.
- Healthy job scheduled in 2.335 seconds.
- No run or cleanup errors.
- Temporary simulated node initialized with a hostname-only address.
- Temporary node was deleted successfully.

Limitations:
This was tested with KWOK v0.7.0.
Review the customization after upgrades or reinstalling default stages.
Normal kubelet log access through simulated hostnames is unavailable.
Simulated Running/Succeeded states do not prove real application execution.
Recheck networking and healthy scheduling after configuration changes.
