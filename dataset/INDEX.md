# Dataset index (start here)

Open **`volcano_datasets.xlsx`**: all datasets in one workbook, one sheet each, with filters and frozen headers.
Green columns are the answer key (true cause).

| Sheet | What it holds | Rows |
|---|---|---|
| Overview | The datasets, their roles and sizes | 5 |
| scenarios_v1 | The 7 first-round scenarios | 7 |
| scenarios_v2 | The 27 test-round scenarios (pods, CPU, memory, selector, taint) | 27 |
| runs_v1 | Development set, Volcano: evidence + true cause | 210 |
| runs_v2 | Test set, Volcano: evidence + true cause | 120 |
| runs_v2_default | Same scenarios on the default Kubernetes scheduler | 69 |
| runs_live | Dashboard demo runs (not scored) | 17 |
| class_counts | Runs per class per dataset | 8 |
| results | Every score in one table | 8 |
| external_defects | 12 pod-scheduling defects from a public dataset | 12 |
| data_dictionary | Column meanings | 15 |

## Same data as plain CSV (for code)
`runs.csv` (metadata), `messages.csv` (evidence a diagnoser may read), `labels.csv` (answer key, kept apart on purpose),
`scenarios.csv`. Join on (`dataset`, `run_id`). Details: `DATA_DICTIONARY.md`; file hashes: `SOURCES.txt`.

## Where the originals are (unchanged)
| Data | Location |
|---|---|
| v1 runs / key / raw evidence | `data/processed/`, `data/raw/` |
| v2 runs / key / raw evidence | `data/v2/` (`v2_runs.csv`, `v2_truth.csv`, `raw/`) |
| Default-scheduler runs | `data/v2/default_runs.csv`, `data/v2/default_raw/` |
| Live demo runs | `data/live/` |
| External defect data | `data/external/` |
| Diagnoser outputs and scores | `results/` |

Rebuild the workbook (refuses to overwrite): `.venv/bin/python framework/build_workbook.py`
