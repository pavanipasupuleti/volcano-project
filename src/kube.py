"""Thin wrapper around the kubectl command line."""

import json
import subprocess
from typing import Any, List

from config import KUBECTL_TIMEOUT_SECONDS


class KubectlError(RuntimeError):
    """Raised when a kubectl command fails or times out."""


def kubectl(*args: Any, timeout: int = KUBECTL_TIMEOUT_SECONDS) -> str:
    """Run kubectl and return stdout. Raise KubectlError on any failure."""
    command = ["kubectl", *map(str, args)]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired as exc:
        raise KubectlError(
            f"Command timed out after {timeout}s: {' '.join(command)}"
        ) from exc

    if result.returncode != 0:
        details = (result.stderr or result.stdout).strip()
        raise KubectlError(
            f"Command failed (exit {result.returncode}): "
            f"{' '.join(command)}\n{details}"
        )
    return result.stdout


def kubectl_json(*args: Any, timeout: int = KUBECTL_TIMEOUT_SECONDS) -> Any:
    """Run `kubectl get ... -o json` style commands and parse the output."""
    return json.loads(kubectl(*args, "-o", "json", timeout=timeout))


def list_pods_of_job(job_name: str) -> List[dict]:
    """Return all pods that belong to the given Volcano Job."""
    return kubectl_json("get", "pods", "-l", f"volcano.sh/job-name={job_name}")["items"]
