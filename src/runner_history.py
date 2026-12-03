"""Validate experiment history before resuming a runner."""
import csv
from pathlib import Path


def completed_run_ids(csv_path):
    path = Path(csv_path)
    marker = Path(str(path) + ".blocked.json")
    if marker.exists():
        raise ValueError(
            f"Refusing to resume: unresolved failure marker {marker}. "
            "Preserve the evidence and investigate cleanup first."
        )
    if not path.exists():
        return set()

    with path.open(newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        fields = reader.fieldnames
        required = {"run_id", "run_error", "cleanup_error"}
        if (
            not fields
            or len(fields) != len(set(fields))
            or not required.issubset(fields)
        ):
            raise ValueError(f"Invalid results header: {path}")

        completed = set()
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError(
                    f"Malformed results record near line {reader.line_num}: {path}"
                )
            run_id = row["run_id"]
            if not run_id or run_id != run_id.strip():
                raise ValueError(f"Blank or padded run ID in {path}")
            if run_id in completed:
                raise ValueError(f"Duplicate run ID {run_id!r} in {path}")
            if row["run_error"].strip() or row["cleanup_error"].strip():
                raise ValueError(
                    f"Refusing to resume {path}: run {run_id!r} contains "
                    "execution or cleanup errors. Preserve this evidence "
                    "and investigate the failure before further experiments."
                )
            completed.add(run_id)
        return completed
