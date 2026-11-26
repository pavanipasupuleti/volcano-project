"""Shared configuration: project paths, dataset schema and the scenario catalog.

Every other module imports its paths and settings from here so that nothing
is hard-coded elsewhere.
"""

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[1]

SCENARIOS_DIR = PROJECT_ROOT / "scenarios" / "v1"
SCENARIO_CATALOG = SCENARIOS_DIR / "scenario_catalog.csv"
RAW_DATA_DIR = PROJECT_ROOT / "data" / "raw"
RUNS_CSV = PROJECT_ROOT / "data" / "processed" / "runs.csv"
RUN_EVENTS_CSV = PROJECT_ROOT / "data" / "processed" / "run_events.csv"
RESULTS_DIR = PROJECT_ROOT / "results"
BASELINE_CONFUSION_CSV = RESULTS_DIR / "baseline_confusion.csv"
BATCH_LOG_DIR = PROJECT_ROOT / "logs" / "batch_runs"

SCHEDULER_NAME = "volcano"
DEFAULT_WAIT_SECONDS = 20
KUBECTL_TIMEOUT_SECONDS = 30
CLEANUP_TIMEOUT_SECONDS = 45
POLL_INTERVAL_SECONDS = 1

# Column order of data/processed/runs.csv (one row per experiment run).
RUN_FIELDS = [
    "run_id",
    "time_utc",
    "scheduler",
    "scenario",
    "injected_cause",
    "scheduled",
    "wall_clock_to_assignment_s",
    "api_timestamp_latency_s",
    "pod_states",
    "podgroup_phase",
    "podgroup_message",
    "pod_event_message",
    "run_error",
    "cleanup_error",
]


@dataclass(frozen=True)
class Scenario:
    """One fault-injection scenario described in scenario_catalog.csv."""

    name: str
    injected_cause: str
    description: str
    setup_script: Optional[Path]
    teardown_script: Optional[Path]

    @property
    def manifest(self) -> Path:
        return SCENARIOS_DIR / f"{self.name}.yaml"


def _optional_script(filename: str) -> Optional[Path]:
    return SCENARIOS_DIR / filename if filename else None


def load_catalog(path: Path = SCENARIO_CATALOG) -> List[Scenario]:
    """Read the scenario catalog, keeping the order of the file."""
    with open(path, newline="") as file:
        return [
            Scenario(
                name=row["scenario"],
                injected_cause=row["injected_cause"],
                description=row["description"],
                setup_script=_optional_script(row["setup_script"]),
                teardown_script=_optional_script(row["teardown_script"]),
            )
            for row in csv.DictReader(file)
        ]


def catalog_by_name(path: Path = SCENARIO_CATALOG) -> Dict[str, Scenario]:
    return {scenario.name: scenario for scenario in load_catalog(path)}
