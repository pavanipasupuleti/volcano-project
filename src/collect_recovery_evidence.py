"""Read-only cluster evidence for recovery planning."""
import argparse
import datetime as dt
import json
from pathlib import Path
from time import monotonic

from kube import kubectl_json
from execution_scope import ExecutionScope

PROJECT_CONTEXT = "kind-volcano-project"


def timestamp():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def collect(namespace="default", job_name=None, *, deadline=None):
    """Collect sequential observations, not an atomic cluster snapshot."""
    started = timestamp()

    scope = ExecutionScope(PROJECT_CONTEXT, namespace)

    def read(*args, cluster_scoped=False, all_namespaces=False):
        options = {}
        request_timeout = "20s"
        if deadline is not None:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError("Evidence collection budget exhausted")
            options["timeout"] = min(20, remaining)
            request_timeout = f"{options['timeout']:.3f}s"
        return kubectl_json(
            "get", *args, "--request-timeout=" + request_timeout,
            scope=scope,
            cluster_scoped=cluster_scoped,
            all_namespaces=all_namespaces,
            **options,
        )

    job_before = None
    if job_name:
        job_before = read(
            "jobs.batch.volcano.sh", job_name
        )

    nodes = read("nodes", cluster_scoped=True)
    pods = read("pods", all_namespaces=True)

    if not isinstance(nodes.get("items"), list):
        raise ValueError("Node response is missing its items list")
    if not isinstance(pods.get("items"), list):
        raise ValueError("Pod response is missing its items list")

    job = None
    if job_name:
        job = read("jobs.batch.volcano.sh", job_name)
        before = job_before["metadata"]
        after = job["metadata"]
        if (
            before["uid"] != after["uid"]
            or before.get("generation") != after.get("generation")
            or job_before.get("spec") != job.get("spec")
        ):
            raise ValueError("Job changed during collection; collect again")

    return {
        "schema_version": 1,
        "context": PROJECT_CONTEXT,
        "collection_started_at": started,
        "collection_finished_at": timestamp(),
        "atomic_snapshot": False,
        "namespace": namespace,
        "job": job,
        "nodes": nodes,
        "pods": pods,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--namespace", default="default")
    parser.add_argument("--job", help="Optional existing Volcano job name")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    if args.output.exists():
        parser.error("Output already exists; choose a new path")

    evidence = collect(args.namespace, args.job)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as file:
        json.dump(evidence, file, indent=2)
        file.write("\n")

    print("Saved:", args.output)
    print("Nodes:", len(evidence["nodes"]["items"]))
    print("Pods:", len(evidence["pods"]["items"]))
    print("Job:", args.job or "not requested")
    print("Read-only collection complete; no recovery actions performed.")


if __name__ == "__main__":
    main()
