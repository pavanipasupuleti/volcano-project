# Held-out synthetic dataset v5

This version contains 68 controlled Kubernetes scheduling snapshots: 64 core cases (eight each for CPU, memory, selector, taint, gang, mixed CPU/taint, healthy, and unsupported constraints) plus four state-only probes (stale evidence, API failure, delayed assignment, and an unready node).

The eight core profiles vary between two, three, and four simulated nodes, use different capacities, and include concurrent tenant reservations in half of the profiles. Scenario checks subtract the requests of all occupied background pods before deciding whether a CPU or memory case is valid. Gang sizes exceed aggregate available CPU/memory slots while each replica can fit individually.

Answers are kept in `truth.json`; predictors consume only the snapshots. `freeze.json` records SHA-256 hashes for the diagnosis, recovery, generator, and evaluator sources before generation. `manifest.json` records hashes for the generated data.

Reproduce in a fresh checkout (the commands refuse to overwrite existing directories):

```bash
make v5-freeze V5_DATASET=data/v5_heldout
make v5-generate V5_DATASET=data/v5_heldout
make v5-evaluate V5_DATASET=data/v5_heldout V5_RESULTS=results/v5_heldout
```

The evaluation is synthetic and offline. Modeled repair feasibility is not live repair success or application readiness. The separate local recovery smoke evidence is under `outputs/connected-smoke-*/`.
