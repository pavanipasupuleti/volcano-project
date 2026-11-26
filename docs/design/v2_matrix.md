# Dataset v2 matrix (draft; frozen before the diagnoser is tagged)

- Classes (8): healthy, insufficient_cpu, insufficient_memory, exceeds_cluster_capacity,
  node_selector_mismatch, untolerated_taint, gang_min_available, mixed_cause
- Runs: 15 per class on Volcano, plus a smaller default-scheduler set (same causes except gang)
- Memory boundary: request above the cluster's total allocatable memory (from the node snapshot)
  = exceeds_cluster_capacity; above the largest single node but at or below the total
  = insufficient_memory. Observed: 39 GiB admitted, 40 GiB not admitted.
- CPU requests stay at 28 or below (whole-cluster CPU admission not tested)
- Gate: at least 3 distinct parameter settings per class; message patterns are reported
  per class with no pass/fail
- Future work: self-clearing, affinity, queue capacity, PVC, ResourceQuota
