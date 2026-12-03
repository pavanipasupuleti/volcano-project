"""Explicitly scoped kubectl wrapper."""
import json
import subprocess
from typing import Any, List

from config import KUBECTL_TIMEOUT_SECONDS
from execution_scope import ExecutionScope


class KubectlError(RuntimeError):
    """Raised when kubectl fails or times out."""


def kubectl(
    *args: Any,
    timeout: int = KUBECTL_TIMEOUT_SECONDS,
    scope=None,
    cluster_scoped=False,
    all_namespaces=False,
    stdin=None,
) -> str:
    if not isinstance(scope, ExecutionScope):
        raise ValueError("An explicit ExecutionScope is required.")
    if timeout <= 0:
        raise ValueError("kubectl timeout must be positive.")
    if cluster_scoped and all_namespaces:
        raise ValueError("Choose cluster scope or all-namespace reads, not both.")

    arguments = [str(argument) for argument in args]
    if not arguments:
        raise ValueError("A kubectl command is required.")

    if all_namespaces:
        if arguments[0] != "get":
            raise ValueError("All-namespace access is restricted to get.")
        if any(
            argument.split("=", 1)[0] == "--raw"
            for argument in arguments
        ):
            raise ValueError("Raw requests are not all-namespace resource reads.")

    command = scope.command(
        *arguments,
        cluster_scoped=cluster_scoped or all_namespaces,
    )
    if all_namespaces:
        # This is a get flag, not a kubectl root flag.
        command.insert(4, "--all-namespaces")

    try:
        result = subprocess.run(
            command,
            input=stdin,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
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


def kubectl_json(
    *args: Any,
    timeout: int = KUBECTL_TIMEOUT_SECONDS,
    scope=None,
    cluster_scoped=False,
    all_namespaces=False,
) -> Any:
    return json.loads(kubectl(
        *args, "-o", "json",
        timeout=timeout,
        scope=scope,
        cluster_scoped=cluster_scoped,
        all_namespaces=all_namespaces,
    ))


def list_pods_of_job(job_name: str, *, scope=None) -> List[dict]:
    return kubectl_json(
        "get", "pods", "-l", f"volcano.sh/job-name={job_name}",
        scope=scope,
    )["items"]
