# Dataset: scheduling failures in Volcano and Kubernetes (generated 2026-11-17)

Built by framework/build_dataset.py from the raw result files. No run was repeated and no source file was changed.
SOURCES.txt lists each source file with its SHA-256.

| dataset | split | runs |
|---|---|---|
| v1 | development | 210 |
| v2 | test | 120 |
| v2_default | comparison | 69 |

Files: runs.csv, messages.csv, labels.csv, scenarios.csv, DATA_DICTIONARY.md.
Known limits: the 4-pod healthy scenario in v2 is flagged in audit_note (infeasible on this cluster).
Raw evidence (JSON from kubectl) stays in data/v2/raw and data/v2/default_raw.
Licence: add one before sharing outside the project.
