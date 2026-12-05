# Performance and repeatability

## Captured environment

The versioned campaign snapshot is `results/priority4_mixed_timing/environment.json`.
It records the host platform, Python packages, command versions, Kubernetes API
version, and the Volcano and KWOK container images used for the timing campaign.

| Component | Captured version |
| --- | --- |
| Python | 3.12.10 |
| Kubernetes API | v1.34.11 |
| kubectl client | v1.34.1 |
| kind | v0.33.0 |
| Docker Engine | 28.5.1 |
| Volcano Scheduler | v1.15.3 |
| Helm client (read-only cluster capture, 2026-12-05) | v4.3.0 |
| Volcano Helm chart (read-only cluster capture, 2026-12-05) | volcano-1.15.3 |
| KWOK controller | v0.7.0 |
| Streamlit | 1.65.0 |
| pandas | 3.0.6 |
| PyYAML | 6.0.3 |

These are the versions captured for the campaign, not a promise about the current
machine. The manifest keeps full command output and image names. The full captured
Python 3.12 macOS arm64 package set is pinned in
`requirements-lock-macos-arm64-py312.txt`.

## Recreate the Python environment

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install pip==25.0.1
.venv/bin/python -m pip install --no-deps -r requirements-lock-macos-arm64-py312.txt
make dashboard
```

This full lock is for the captured macOS arm64/Python 3.12 environment. Direct
dashboard dependencies are also listed in `requirements-dashboard.txt`.

## Open the dashboard

Open `http://127.0.0.1:8599` and select **Performance**. It reads the saved timing
report, appends timed standalone recoveries by unique run ID, and rebuilds charts and
tables when refreshed. Missing timing values stay missing. The animated bars are a
visual effect over saved measurements, not a live metrics stream.

## Build tables and figures from saved results

```sh
make timing-summary CAMPAIGN=outputs/priority4-mixed-timing
make v5-artifacts
```

The timing command writes run and summary CSV/JSON tables plus SVG plots to a new
directory under `outputs/`. It does not rerun experiments. `make v5-artifacts` reads
the existing held-out prediction tables and writes an Excel workbook with diagnosis
accuracy and modeled recovery charts, plus a hash manifest under
`results/v5_heldout/artifacts/`. It does not rescore or overwrite the frozen evaluation.

## Timing interpretation

Assignment time means a later Kubernetes observation first showed a node assigned to
every owned pod. It is a polling observation, not the exact scheduler-binding
timestamp. The KWOK workload model does not execute the application container, so
application readiness and completion are not measured.

The latest saved mixed-fault campaign contains 20 sequential runs on one local
KWOK cluster. All 20 reported successful repair, observed assignment and verified
cleanup. Median workflow time was 2.779 seconds (range 1.525–3.022; sample standard
deviation 0.465); median cleanup time was 113.110 seconds (range 107.668–114.858;
sample standard deviation 1.450). The Performance dashboard reads this report and
the matching captured environment. A separate CPU smoke run is also shown.

The campaign runner permits up to 20 sequential repetitions and stops on the first
failed run or cleanup. Summaries include observed counts, median, range, sample
standard deviation, and descriptive quartiles/p90. These remain results from one
local KWOK cluster; they are not a general latency guarantee or a precise
population-level uncertainty estimate. Refusals, cleanup outcomes, action count,
and added simulated capacity are reported separately.

To repeat a campaign and summarize its results:

```sh
CAMPAIGN="outputs/priority4-mixed-20-$(date +%Y%m%d_%H%M%S)"
.venv/bin/python scripts/run_timing_campaign.py \
  --case mixed --repeats 20 --output "$CAMPAIGN" --execute
SUMMARY="results/priority4_mixed_timing/summary-$(date +%Y%m%d_%H%M%S)"
.venv/bin/python scripts/summarize_recovery_timings.py \
  --campaign "$CAMPAIGN" --output "$SUMMARY"
```

## Cluster bootstrap

Preview the setup with `make cluster-review`. On a clean machine, install the pinned
host prerequisites shown in the environment table, then use `make cluster-bootstrap`.
The bootstrap creates `volcano-project` only when that kind cluster is absent; it
stops rather than modifying or deleting an existing cluster. It applies the checked-in
kind image digest, the [versioned Volcano v1.15.3 release manifest](https://raw.githubusercontent.com/volcano-sh/volcano/v1.15.3/installer/volcano-development.yaml),
the checked-in scheduler configuration, the version-pinned KWOK controller and fast
stages, and the repository's KWOK initialization and node manifests. The official
[KWOK in-cluster instructions](https://kwok.sigs.k8s.io/docs/user/kwok-in-cluster/)
also call for applying the default stages that simulate node and pod behavior.

The bootstrap checks Docker, kind, kubectl and host architecture versions, but does
not install Docker Desktop or host command-line binaries. Those remain a machine
prerequisite.

## Archive ignored recovery evidence

The timing campaign and standalone CPU recovery files are generated under ignored
`outputs/`. Run `make priority4-archive` to copy the three-run campaign and its
standalone timed CPU evidence into
`results/priority4_mixed_timing/recovery_evidence.zip`, alongside a SHA-256 manifest.
The script verifies every archived file before finishing. This is a repository-local
backup; copy it to a separate device or storage account for an independent backup.
