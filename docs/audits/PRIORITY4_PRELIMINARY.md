# Preliminary live timing results — 4 December 2026

Three consecutive, predeclared mixed CPU-and-taint experiments completed on the local kind/Volcano/KWOK cluster. Each used the connected observe → diagnose → propose → validate → execute → observe workflow. All three reported successful repair, two actions, one added simulated node, and verified cleanup. These are live scheduling experiments with simulated resources, not measurements of real application execution.

| Measurement | Median seconds | Observed range, seconds |
| --- | ---: | ---: |
| Submission to first detected blocker | 1.731 | 1.703–1.782 |
| Diagnosis computation, summed | 0.008822 | 0.008446–0.008838 |
| Planning computation excluding diagnosis | 0.013199 | 0.012486–0.013204 |
| Action execution, summed | 0.562 | 0.556–0.644 |
| Detection to observed assignment | 2.602 | 2.574–2.888 |
| First action to observed assignment | 2.394 | 2.372–2.660 |
| Whole recovery workflow | 2.810 | 2.768–3.101 |
| Test setup | 4.176 | 4.090–4.292 |
| Verified cleanup | 112.941 | 110.086–113.142 |

The workflow timer starts when the orchestrator starts; setup precedes it. Observation includes API calls. Validation observation and computation are separate from initial planning. Other workflow time includes polling waits and evidence writes. The overlapping detection/assignment intervals must not be added to the stage totals. Assignment is the first polling observation of the expected assigned replicas, not an exact scheduler binding timestamp. Application readiness and completion are unverified, not zero seconds. Cleanup waits for owned test resources and their bound system pods to disappear; it is not included in the recovery workflow timer.

The outcome is 3/3 successful repairs for this one scenario and cluster, with 0/3 refusals and 3/3 verified cleanups. Three consecutive runs cannot establish population success rates, tail latency, or production generalization. Report all three observations and their range and sample standard deviation; do not claim a reliable p95 or confidence interval. There is no live baseline timing comparison in this campaign.

## Evidence and reproduction

- Raw campaign, source hashes, environment versions, scheduler configuration, logs, observations and action evidence: `outputs/priority4-mixed-timing/`.
- Machine-readable derived results: `results/priority4_mixed_timing/{timing_report.json,runs.csv,summary.csv}`.
- Workbook and reproducible builder: `outputs/priority4-review-workbook/{recovery_timings.xlsx,build.mjs}`. The workbook uses formulas for summaries and an editable chart.
- Runtime instrumentation: `src/recovery_timing.py`; controlled campaign entry point: `scripts/run_timing_campaign.py`.
- The frozen Priority 3 diagnosis implementation is unchanged. Instrumentation wraps it only for a single-threaded timing run and restores the original functions afterwards.

Recreate result tables from retained evidence into a new destination:

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/summarize_recovery_timings.py \
  --campaign outputs/priority4-mixed-timing \
  --output outputs/timing-summary-reproduction
```

Review a proposed new isolated campaign without making cluster calls:

```sh
.venv/bin/python scripts/run_timing_campaign.py \
  --case mixed --repeats 3 --output outputs/new-mixed-campaign
```

Adding `--execute` runs the declared campaign, creates owned temporary resources, and stops on a failure. Keep `LIVE_EXPERIMENTS_PAUSED` in place: this is the supervised isolated entry point, not permission for unrestricted legacy experiments. A failed run requires investigation of its retained journal before further experiments.

Validation: 220 offline tests passed. Formula checks and a change-and-restore input propagation check validated the workbook. Final cluster reads found the original five nodes, no experiment-labelled resources, no Volcano Jobs, and no unresolved session journals.

## What remains for full Priority 4

This completes the small preliminary timing report, not all reproducibility work. Still needed: a pinned clean-environment installation procedure tested from scratch; broader repeated live scenarios and live no-action/fixed-policy baselines; a larger sample for uncertainty estimates; and an independent off-device backup of the evidence archive. Existing environment capture records what ran but does not itself recreate the cluster. Preserve the frozen v3 preliminary results; changes informed by these results belong in a new evaluation version.

For the panel: “Our prototype diagnosed a mixed scheduling problem, selected and validated repairs, applied them, and checked assignment again. It succeeded in three local simulated-node runs, with a median workflow time of 2.81 seconds. We measure setup and cleanup separately. Larger evaluation and real application execution remain future work.”
