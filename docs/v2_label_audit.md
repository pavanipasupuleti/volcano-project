# v2 label audit (written after scoring; v2_truth.csv and scores were NOT changed)
- Scenario v2-healthy-4pod-2cpu (5 runs) never scheduled. Cause: each KWOK node has about 3.9 CPU free
  (kindnet + kube-proxy request 100m per node), so 2-CPU pods fit once per node = 3 slots for 4 pods.
- The design gate used 4 CPU per node and missed this. All other scenarios were re-checked against 3.9 CPU: unaffected.
- Pre-registered score: 96% any-correct (115/120), 83% all-named (100/120).
- Audited secondary score excluding these 5 runs: 115/115 any-correct, 100/115 all-named.
- Fix for the next version: use 4 pods x 1 CPU and subtract 100m per node in the gate.
