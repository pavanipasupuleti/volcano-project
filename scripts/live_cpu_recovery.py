#!/usr/bin/env python3
"""Reviewable CPU-only demo. Default: show scope; --execute: mutate test cluster.

Reuses the user's baseline/namespace. Cleans up ONLY the job and recovery node
created by this script. Retains baseline/namespace and all output evidence.
This is a controlled experiment, not the general recovery executor.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from collect_recovery_evidence import collect
from plan_node_additions import plan_node_additions
from recovery_policy import load_policy
from resource_accounting import pod_requests, node_capacity
from resource_quantities import cpu_millicores, memory_bytes
from simulate_recovery import simulate_additions

CONTEXT = "kind-volcano-project"
RUN_LABEL = "recovery.volcano-project/demo-run"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def command(*args, body=None):
    from experiment_session import current
    from recovery_session import RECOVERY_SCOPE
    require(current().scope == RECOVERY_SCOPE, "An active recovery session is required")
    result = subprocess.run(
        ["kubectl", "--context", CONTEXT, "--request-timeout=20s", *args],
        input=json.dumps(body) if body is not None else None,
        capture_output=True, text=True, timeout=30,
    )
    require(result.returncode == 0, result.stderr or result.stdout)
    return result.stdout


def get(resource, name, namespace=None):
    args = ["get", resource, name, "--ignore-not-found", "-o", "json"]
    if namespace:
        args += ["-n", namespace]
    output = command(*args)
    return json.loads(output) if output.strip() else None


def save(folder, name, value):
    (folder / name).write_text(json.dumps(value, indent=2) + "\n")


def owned_pods(evidence):
    job = evidence["job"]
    return [p for p in evidence["pods"]["items"]
            if p["metadata"]["namespace"] == job["metadata"]["namespace"]
            and any(o.get("uid") == job["metadata"]["uid"]
                    for o in p["metadata"].get("ownerReferences", []))]


def wait_for(callback, seconds, message):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = callback()
        if value:
            return value
        time.sleep(2)
    raise RuntimeError(message)


def ready(node):
    return node and any(c["type"] == "Ready" and c["status"] == "True"
                        for c in node.get("status", {}).get("conditions", []))


def main():
    if (Path(__file__).resolve().parents[1] / "LIVE_EXPERIMENTS_PAUSED").exists():
        raise RuntimeError("Live experiments are paused pending safety review")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment-dir", type=Path, required=True)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    folder = args.experiment_dir.resolve()
    values = dict(line.split("=", 1) for line in
                  (folder / "experiment.txt").read_text().splitlines() if line)
    experiment = values["experiment"]
    namespace = values["namespace"]
    baseline = values["baseline_node"]
    require(bool(re.fullmatch(r"cpu-[0-9]{10}", experiment)), "Unexpected experiment ID")
    require(namespace == "recovery-" + experiment, "Unexpected namespace")
    require(baseline == "baseline-" + experiment, "Unexpected baseline name")
    print(f"Context: {CONTEXT}\nNamespace: {namespace}\nBaseline: {baseline}")
    print("Creates: one 16-CPU / 32Mi job and at most one recovery node.")
    print("Patches: only its newly created recovery node.")
    print("Deletes: only its own job and recovery node, with UID preconditions.")
    print("Retains: baseline node, namespace, and evidence files.")
    if not args.execute:
        print("REVIEW MODE: no cluster calls made. --execute enables the demo.")
        return 0

    policy = load_policy()
    pool_key = policy["experiment_label_key"]
    ns = get("namespaces", namespace)
    base = get("nodes", baseline)
    require(ns is not None and not ns["metadata"].get("deletionTimestamp"), "Namespace unavailable")
    require(ready(base), "Baseline is not Ready")
    require(base["metadata"].get("labels", {}).get(pool_key) == experiment,
            "Baseline ownership label mismatch")
    require(base["metadata"].get("annotations", {}).get("kwok.x-k8s.io/node") == "fake",
            "Baseline is not a simulated node")
    require(not base.get("spec", {}).get("unschedulable"), "Baseline is cordoned")
    alloc = base["status"]["allocatable"]
    require(cpu_millicores(alloc["cpu"]) == 4000 and memory_bytes(alloc["memory"]) == 8 * 1024**3,
            "Baseline capacity differs from expected 4 CPU / 8Gi")
    require(base.get("spec", {}).get("taints", []) == [policy["required_simulation_taint"]],
            "Baseline has unexpected taints")
    snapshot = collect(namespace)
    require(not [p for p in snapshot["pods"]["items"] if p["metadata"]["namespace"] == namespace],
            "Experiment namespace already has pods")
    require(not json.loads(command("get", "jobs.batch.volcano.sh", "-n", namespace, "-o", "json"))["items"],
            "Experiment namespace already has Volcano jobs")
    pool = [n["metadata"]["name"] for n in snapshot["nodes"]["items"]
            if n["metadata"].get("labels", {}).get(pool_key) == experiment]
    require(pool == [baseline], "Unexpected existing nodes in experiment pool")

    run = uuid.uuid4().hex[:12]
    output = folder / ("run-" + run)
    output.mkdir()
    save(output, "baseline-before.json", base)
    save(output, "namespace-before.json", ns)
    job_name = "cpu-check-" + run
    created = []
    summary = {"scheduled": False, "error": "", "cleanup_errors": [],
               "retained_setup": {"namespace": namespace, "baseline_node": baseline},
               "scope": "KWOK simulated scheduling only"}

    def same_namespace():
        current = get("namespaces", namespace)
        require(current and current["metadata"]["uid"] == ns["metadata"]["uid"],
                "Experiment namespace was replaced")

    def create(resource, manifest, resource_namespace=None):
        name = manifest["metadata"]["name"]
        require(get(resource, name, resource_namespace) is None, "Name already exists: " + name)
        manifest["metadata"].setdefault("labels", {})[RUN_LABEL] = run
        record = {"resource": resource, "name": name, "namespace": resource_namespace}
        created.append(record)  # also records an ambiguous create timeout
        save(output, "created.json", created)
        obj = json.loads(command("create", "-f", "-", "-o", "json", body=manifest))
        record["uid"] = obj["metadata"]["uid"]
        save(output, "created.json", created)
        return obj

    try:
        same_namespace()
        job = {"apiVersion": "batch.volcano.sh/v1alpha1", "kind": "Job",
               "metadata": {"name": job_name, "namespace": namespace,
                            "labels": {pool_key: experiment}},
               "spec": {"schedulerName": "volcano", "minAvailable": 1, "tasks": [{
                   "name": "worker", "replicas": 1, "template": {"spec": {
                       "restartPolicy": "Never",
                       "nodeSelector": {"type": "kwok", pool_key: experiment},
                       "tolerations": [policy["required_simulation_taint"]],
                       "containers": [{"name": "pause", "image": "registry.k8s.io/pause:3.10",
                                       "resources": {"requests": {"cpu": "16", "memory": "32Mi"}}}],
                   }}}]}}
        created_job = create("jobs.batch.volcano.sh", job, namespace)
        # Observe a full blocked interval, including controller admission time.
        before = None
        for _ in range(5):
            time.sleep(2)
            before = collect(namespace, job_name)
            require(before["job"]["metadata"]["uid"] == created_job["metadata"]["uid"], "Job replaced")
            require(not any(p["spec"].get("nodeName") for p in owned_pods(before)),
                    "Job scheduled before repair; this is not a valid shortage experiment")
        save(output, "before.json", before)
        save(output, "events-before.json", json.loads(command("get", "events", "-n", namespace, "-o", "json")))

        system_pods = [p for p in before["pods"]["items"]
                       if p["spec"].get("nodeName") == baseline
                       and p.get("status", {}).get("phase") not in ("Succeeded", "Failed")]
        require(len(system_pods) >= 2, "Baseline system pods have not settled")
        require(all(any(o.get("kind") == "DaemonSet" for o in p["metadata"].get("ownerReferences", []))
                    for p in system_pods), "Unexpected workload on baseline")
        overhead = {"cpu_m": 0, "memory_bytes": 0, "pods": 0}
        for pod in system_pods:
            for key, value in pod_requests(pod).items():
                overhead[key] += value
        save(output, "overhead.json", overhead)
        plan = plan_node_additions(before, policy, experiment, overhead, [])
        save(output, "plan.json", plan)
        require(plan["status"] == "proposed" and len(plan["actions"]) == 1,
                "Demo requires exactly one feasible node addition")
        fresh = collect(namespace, job_name)
        require(fresh["job"]["metadata"]["uid"] == created_job["metadata"]["uid"]
                and fresh["job"]["spec"] == before["job"]["spec"], "Job changed before execution")
        check = simulate_additions(fresh, plan["actions"], policy, experiment, [])
        require(check["analysis"]["all_remaining"]["status"] == "feasible", "Fresh validation failed")
        same_namespace()
        candidate = plan["actions"][0]["hypothetical_node"]
        manifest = deepcopy(candidate)
        manifest.pop("status")
        manifest["spec"]["unschedulable"] = True
        recovery_started = time.monotonic()
        actual = create("nodes", manifest)
        node_name = actual["metadata"]["name"]
        node_uid = actual["metadata"]["uid"]

        def current_node():
            node = get("nodes", node_name)
            require(node and node["metadata"]["uid"] == node_uid
                    and node["metadata"].get("labels", {}).get(RUN_LABEL) == run,
                    "Recovery node identity changed")
            return node

        wait_for(lambda: ready(current_node()), 60, "Recovery node initialization timed out")
        patch = [{"op": "test", "path": "/metadata/uid", "value": node_uid}]
        for key in ("capacity", "allocatable", "addresses"):
            patch.append({"op": "add", "path": "/status/" + key, "value": candidate["status"][key]})
        command("patch", "node", node_name, "--subresource=status", "--type=json", "-p", json.dumps(patch))
        time.sleep(4)
        node = current_node()
        require(node["status"]["allocatable"] == candidate["status"]["allocatable"], "Configured capacity mismatch")
        snapshot = collect(namespace, job_name)
        actual_system = [p for p in snapshot["pods"]["items"]
                         if p["spec"].get("nodeName") == node_name
                         and p.get("status", {}).get("phase") not in ("Succeeded", "Failed")]
        expected_daemons = {o["uid"] for p in system_pods
                            for o in p["metadata"].get("ownerReferences", []) if o.get("kind") == "DaemonSet"}
        actual_daemons = {o["uid"] for p in actual_system
                          for o in p["metadata"].get("ownerReferences", []) if o.get("kind") == "DaemonSet"}
        require(expected_daemons == actual_daemons,
                "Recovery-node system pods differ from the measured overhead profile")
        free = node_capacity(snapshot)[node_name]["available"]
        require(free["cpu_m"] >= 16000 and free["memory_bytes"] >= 32 * 1024**2 and free["pods"] >= 1,
                "Actual system overhead leaves insufficient capacity")
        save(output, "node-before-uncordon.json", node)
        command("patch", "node", node_name, "--type=json", "-p", json.dumps([
            {"op": "test", "path": "/metadata/uid", "value": node_uid},
            {"op": "replace", "path": "/spec/unschedulable", "value": False},
        ]))

        def scheduled():
            evidence = collect(namespace, job_name)
            save(output, "after.json", evidence)
            require(evidence["job"]["metadata"]["uid"] == created_job["metadata"]["uid"]
                    and evidence["job"]["spec"] == before["job"]["spec"], "Job changed during verification")
            pods = owned_pods(evidence)
            if len(pods) != 1 or pods[0]["spec"].get("nodeName") != node_name:
                return False
            request = pod_requests(pods[0])
            require(request["cpu_m"] == 16000 and request["memory_bytes"] == 32 * 1024**2,
                    "Observed workload requests changed")
            require(pods[0]["spec"].get("nodeSelector", {}).get(pool_key) == experiment,
                    "Observed workload isolation changed")
            require(ready(current_node()), "Recovery node lost readiness")
            return evidence

        wait_for(scheduled, 30, "Job did not receive the expected assignment within 30 seconds")
        summary["scheduled"] = True
        summary["recovery_wall_seconds"] = round(time.monotonic() - recovery_started, 3)
        save(output, "events-after.json", json.loads(command("get", "events", "-n", namespace, "-o", "json")))
    except (Exception, KeyboardInterrupt) as error:
        summary["error"] = f"{type(error).__name__}: {error}"
    finally:
        # Job first, then recovery node. UID preconditions prevent deleting replacements.
        for record in created:
            try:
                obj = get(record["resource"], record["name"], record["namespace"])
                if obj is None:
                    continue
                meta = obj["metadata"]
                require(meta.get("labels", {}).get(RUN_LABEL) == run
                        and meta.get("labels", {}).get(pool_key) == experiment,
                        "Cleanup ownership mismatch")
                require(record.get("uid", meta["uid"]) == meta["uid"], "Cleanup UID mismatch")
                record["uid"] = meta["uid"]
                save(output, "created.json", created)
                if record["resource"] == "nodes":
                    uri = "/api/v1/nodes/" + record["name"]
                else:
                    uri = f"/apis/batch.volcano.sh/v1alpha1/namespaces/{namespace}/jobs/{record['name']}"
                command("delete", "--raw", uri, "-f", "-", body={
                    "apiVersion": "v1", "kind": "DeleteOptions",
                    "preconditions": {"uid": record["uid"]},
                    "propagationPolicy": "Foreground",
                })
                wait_for(lambda: get(record["resource"], record["name"], record["namespace"]) is None,
                         60, "Cleanup deletion timed out")
            except (Exception, KeyboardInterrupt) as error:
                summary["cleanup_errors"].append(f"{record['name']}: {error}")
                # Keep the node available if job cleanup failed; do not strand pods.
                break
        summary["resource_records"] = created
        save(output, "result.json", summary)
        print(json.dumps(summary, indent=2))
        print("Evidence:", output)
    return 0 if summary["scheduled"] and not summary["error"] and not summary["cleanup_errors"] else 1


if __name__ == "__main__":
    from recovery_session import recovery_launch
    raise SystemExit(recovery_launch(main))
