#!/usr/bin/env python3
"""One isolated CPU-plus-taint experiment. Review by default; --execute to run.

Reuses CPU-demo helpers. Creates and cleans up its own namespace, node and job.
This is a controlled two-action demonstration, not a general mixed-fault planner.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from live_cpu_recovery import (
    ROOT, CONTEXT, RUN_LABEL, command, get, require, save, owned_pods,
    wait_for, ready, collect, load_policy, pod_requests,
)
from analyze_recovery_job import analyze_job
from recovery_candidates import build_node_candidate
from resource_accounting import node_capacity
from simulate_recovery import simulate_additions


def removal_patch(node, uid, experiment, run, pool_key, fault):
    """Compare identity and full taint list before removing one exact taint."""
    meta = node["metadata"]
    require(meta["uid"] == uid, "Node UID changed")
    require(meta.get("labels", {}).get(pool_key) == experiment
            and meta.get("labels", {}).get(RUN_LABEL) == run,
            "Node ownership changed")
    require(meta.get("annotations", {}).get("kwok.x-k8s.io/node") == "fake",
            "Node is not simulated")
    taints = node["spec"].get("taints", [])
    indices = [i for i, taint in enumerate(taints)
               if all(taint.get(k) == v for k, v in fault.items())]
    require(len(indices) == 1, "Expected one exact experiment taint")
    return [
        {"op": "test", "path": "/metadata/uid", "value": uid},
        {"op": "test", "path": "/metadata/resourceVersion", "value": meta["resourceVersion"]},
        {"op": "test", "path": "/spec/taints", "value": taints},
        {"op": "remove", "path": f"/spec/taints/{indices[0]}"},
    ]


def main():
    if (Path(__file__).resolve().parents[1] / "LIVE_EXPERIMENTS_PAUSED").exists():
        raise RuntimeError("Live experiments are paused pending safety review")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    print(f"Context: {CONTEXT}")
    print("Creates: one uniquely owned namespace, simulated 4-CPU baseline, 16-CPU job, and one recovery node.")
    print("Repair: add capacity with the fault taint; verify blockage; remove that owned taint.")
    print("Cleanup: only this run's job, two nodes and namespace, with UID preconditions.")
    if not args.execute:
        print("REVIEW MODE: no cluster calls or resource changes.")
        return 0

    policy = load_policy()
    run = uuid.uuid4().hex[:12]
    experiment = "mixed-" + run
    namespace = "recovery-" + experiment
    node_name = "baseline-" + experiment
    job_name = "mixed-check"
    pool_key = policy["experiment_label_key"]
    fault = {"key": "injected/fault", "value": "true", "effect": "NoSchedule"}
    require(fault in policy["removable_taints"], "Fault not allowed by policy")
    labels = {pool_key: experiment, RUN_LABEL: run}
    output = ROOT / "outputs" / ("live-mixed-recovery-" + run)
    output.mkdir()
    created = []
    summary = {"scheduled": False, "error": "", "cleanup_errors": [],
               "scope": "KWOK simulated scheduling; capacity addition then owned-taint removal"}

    def create(resource, manifest, ns=None):
        name = manifest["metadata"]["name"]
        require(get(resource, name, ns) is None, "Resource already exists")
        manifest["metadata"].setdefault("labels", {}).update(labels)
        record = {"resource": resource, "name": name, "namespace": ns}
        created.append(record)
        save(output, "created.json", created)
        obj = json.loads(command("create", "-f", "-", "-o", "json", body=manifest))
        record["uid"] = obj["metadata"]["uid"]
        save(output, "created.json", created)
        return obj

    try:
        create("namespaces", {"apiVersion": "v1", "kind": "Namespace",
                              "metadata": {"name": namespace}})
        node = create("nodes", {
            "apiVersion": "v1", "kind": "Node",
            "metadata": {"name": node_name,
                         "annotations": {"kwok.x-k8s.io/node": "fake"},
                         "labels": {"type": "kwok", "kubernetes.io/os": "linux",
                                    "kubernetes.io/hostname": node_name}},
            "spec": {"unschedulable": True,
                     "taints": [deepcopy(policy["required_simulation_taint"]), fault]},
        })
        node_uid = node["metadata"]["uid"]
        save(output, "taint-ownership.json", {"node": node_name, "uid": node_uid,
             "taint": fault, "added_by": run, "method": "included in successful node creation"})
        wait_for(lambda: ready(get("nodes", node_name)), 60, "Node initialization timeout")
        capacity = {"cpu": "4", "memory": "8Gi", "pods": "110"}
        command("patch", "node", node_name, "--subresource=status", "--type=json", "-p", json.dumps([
            {"op": "test", "path": "/metadata/uid", "value": node_uid},
            {"op": "add", "path": "/status/capacity", "value": capacity},
            {"op": "add", "path": "/status/allocatable", "value": capacity},
            {"op": "add", "path": "/status/addresses", "value": [{"type": "Hostname", "address": node_name}]},
        ]))
        command("patch", "node", node_name, "--type=json", "-p", json.dumps([
            {"op": "test", "path": "/metadata/uid", "value": node_uid},
            {"op": "replace", "path": "/spec/unschedulable", "value": False},
        ]))
        job = create("jobs.batch.volcano.sh", {
            "apiVersion": "batch.volcano.sh/v1alpha1", "kind": "Job",
            "metadata": {"name": job_name, "namespace": namespace},
            "spec": {"schedulerName": "volcano", "minAvailable": 1, "tasks": [{
                "name": "worker", "replicas": 1, "template": {"spec": {
                    "restartPolicy": "Never", "nodeSelector": {"type": "kwok", pool_key: experiment},
                    "tolerations": [policy["required_simulation_taint"]],
                    "containers": [{"name": "pause", "image": "registry.k8s.io/pause:3.10",
                                    "resources": {"requests": {"cpu": "16", "memory": "32Mi"}}}],
                }}}]},
        }, namespace)
        for _ in range(5):
            time.sleep(2)
            before = collect(namespace, job_name)
            require(before["job"]["metadata"]["uid"] == job["metadata"]["uid"], "Job replaced")
            require(not any(p["spec"].get("nodeName") for p in owned_pods(before)),
                    "Job scheduled before repair; invalid test")
        require(len(owned_pods(before)) == 1, "Expected one observed pending job pod")
        save(output, "before.json", before)
        save(output, "events-before.json", json.loads(command("get", "events", "-n", namespace, "-o", "json")))
        analysis = analyze_job(before)
        save(output, "analysis-before.json", analysis)
        require(analysis["all_remaining"]["status"] == "infeasible", "Blockage not established")

        baseline_name = node_name
        reports = analysis["all_remaining"]["node_reports"][0]["nodes"]
        baseline_report = next(n for n in reports if n["node"] == baseline_name)
        require({b["cause"] for b in baseline_report["blockers"]} ==
                {"insufficient_cpu", "untolerated_taint"}, "Expected exactly CPU and taint blockers")
        system_pods = [p for p in before["pods"]["items"]
                       if p["spec"].get("nodeName") == baseline_name
                       and p.get("status", {}).get("phase") not in ("Succeeded", "Failed")]
        require(len(system_pods) >= 2 and all(any(o.get("kind") == "DaemonSet"
                for o in p["metadata"].get("ownerReferences", [])) for p in system_pods),
                "Baseline daemon overhead not established")
        overhead = {key: sum(pod_requests(p)[key] for p in system_pods)
                    for key in ("cpu_m", "memory_bytes", "pods")}
        save(output, "overhead.json", overhead)
        node_name = "recovery-" + experiment + "-0"
        candidate = build_node_candidate(policy, experiment, node_name,
                    {"cpu_m": 16000, "memory_bytes": 32 * 1024**2, "pods": 1},
                    overhead, {"type": "kwok", pool_key: experiment}, [fault])
        predicted_addition = simulate_additions(before, [candidate], policy, experiment, [fault])
        require(predicted_addition["analysis"]["all_remaining"]["status"] == "infeasible",
                "Capacity addition unexpectedly bypasses the taint")
        save(output, "addition-plan.json", predicted_addition)
        manifest = deepcopy(candidate["hypothetical_node"])
        desired_status = manifest.pop("status")
        manifest["spec"]["unschedulable"] = True
        recovery_started = time.monotonic()
        recovery_node = create("nodes", manifest)
        node_uid = recovery_node["metadata"]["uid"]
        save(output, "recovery-taint-ownership.json", {"node": node_name, "uid": node_uid,
             "taint": fault, "added_by": run, "method": "inherited during successful node creation"})
        wait_for(lambda: ready(get("nodes", node_name)), 60, "Recovery node initialization timeout")
        patch = [{"op": "test", "path": "/metadata/uid", "value": node_uid}]
        patch += [{"op": "add", "path": "/status/" + key, "value": desired_status[key]}
                  for key in ("capacity", "allocatable", "addresses")]
        command("patch", "node", node_name, "--subresource=status", "--type=json", "-p", json.dumps(patch))
        command("patch", "node", node_name, "--type=json", "-p", json.dumps([
            {"op": "test", "path": "/metadata/uid", "value": node_uid},
            {"op": "replace", "path": "/spec/unschedulable", "value": False}]))
        for _ in range(5):
            time.sleep(2)
            intermediate = collect(namespace, job_name)
            require(intermediate["job"]["metadata"]["uid"] == job["metadata"]["uid"]
                    and intermediate["job"]["spec"] == before["job"]["spec"], "Job changed")
            require(len(owned_pods(intermediate)) == 1 and
                    not owned_pods(intermediate)[0]["spec"].get("nodeName"),
                    "Job did not remain blocked after capacity addition")
        save(output, "after-capacity.json", intermediate)
        current = next(n for n in intermediate["nodes"]["items"] if n["metadata"]["name"] == node_name)
        require(current["metadata"]["uid"] == node_uid and ready(current), "Recovery node changed")
        require(current["status"]["allocatable"] == desired_status["allocatable"], "Capacity changed")
        actual_system = [p for p in intermediate["pods"]["items"]
                        if p["spec"].get("nodeName") == node_name
                        and p.get("status", {}).get("phase") not in ("Succeeded", "Failed")]
        def daemon_uids(pods):
            return {o["uid"] for p in pods for o in p["metadata"].get("ownerReferences", [])
                    if o.get("kind") == "DaemonSet"}
        require(daemon_uids(actual_system) == daemon_uids(system_pods), "System overhead profile differs")
        free = node_capacity(intermediate)[node_name]["available"]
        require(free["cpu_m"] >= 16000 and free["memory_bytes"] >= 32 * 1024**2
                and free["pods"] >= 1, "Insufficient capacity after actual overhead")
        mid_analysis = analyze_job(intermediate)
        save(output, "analysis-after-capacity.json", mid_analysis)
        report = next(n for n in mid_analysis["all_remaining"]["node_reports"][0]["nodes"]
                      if n["node"] == node_name)
        require({b["cause"] for b in report["blockers"]} == {"untolerated_taint"},
                "Expected only the taint to block the recovery node")
        summary["blocked_after_capacity_addition"] = True
        model = deepcopy(intermediate)
        target = next(n for n in model["nodes"]["items"] if n["metadata"]["name"] == node_name)
        patch = removal_patch(target, node_uid, experiment, run, pool_key, fault)
        index = int(patch[-1]["path"].split("/")[-1])
        target["spec"]["taints"].pop(index)
        predicted = analyze_job(model)
        require(predicted["all_remaining"]["status"] == "feasible",
                "Removing the owned taint alone does not enable placement")
        save(output, "plan.json", {"action": "remove_owned_test_taint", "node_uid": node_uid,
             "taint": fault, "predicted_analysis": predicted})
        # Recheck current job spec and node before the UID/RV-guarded mutation.
        fresh_job = get("jobs.batch.volcano.sh", job_name, namespace)
        require(fresh_job["metadata"]["uid"] == job["metadata"]["uid"]
                and fresh_job["spec"] == before["job"]["spec"], "Job changed")
        current = get("nodes", node_name)
        patch = removal_patch(current, node_uid, experiment, run, pool_key, fault)
        started = time.monotonic()
        command("patch", "node", node_name, "--type=json", "-p", json.dumps(patch))

        def scheduled():
            after = collect(namespace, job_name)
            save(output, "after.json", after)
            require(after["job"]["metadata"]["uid"] == job["metadata"]["uid"]
                    and after["job"]["spec"] == before["job"]["spec"], "Job changed during verification")
            pods = owned_pods(after)
            if len(pods) != 1 or pods[0]["spec"].get("nodeName") != node_name:
                return False
            require(pod_requests(pods[0]) == {"cpu_m": 16000, "memory_bytes": 32 * 1024**2, "pods": 1},
                    "Workload requests changed")
            actual = next(n for n in after["nodes"]["items"] if n["metadata"]["name"] == node_name)
            require(actual["metadata"]["uid"] == node_uid and ready(actual), "Node identity/readiness changed")
            require(not any(all(t.get(k) == v for k, v in fault.items()) for t in actual["spec"].get("taints", [])),
                    "Fault taint remains")
            return True

        wait_for(scheduled, 30, "No assignment observed within 30 seconds")
        summary["scheduled"] = True
        summary["recovery_wall_seconds"] = round(time.monotonic() - recovery_started, 3)
        summary["timing_note"] = "Includes deliberate blocked observation after capacity addition"
        summary["taint_patch_to_assignment_seconds"] = round(time.monotonic() - started, 3)
        save(output, "events-after.json", json.loads(command("get", "events", "-n", namespace, "-o", "json")))
    except (Exception, KeyboardInterrupt) as error:
        summary["error"] = f"{type(error).__name__}: {error}"
    finally:
        # Delete job first, then nodes, then namespace. Stop on cleanup failure.
        cleanup_order = sorted(created, key=lambda r: {"jobs.batch.volcano.sh": 0, "nodes": 1, "namespaces": 2}[r["resource"]])
        for record in cleanup_order:
            try:
                obj = get(record["resource"], record["name"], record["namespace"])
                if obj is None:
                    continue
                meta = obj["metadata"]
                require(all(meta.get("labels", {}).get(k) == v for k, v in labels.items()), "Cleanup ownership mismatch")
                require(record.get("uid", meta["uid"]) == meta["uid"], "Cleanup UID mismatch")
                record["uid"] = meta["uid"]
                save(output, "created.json", created)
                if record["resource"] == "jobs.batch.volcano.sh":
                    uri = f"/apis/batch.volcano.sh/v1alpha1/namespaces/{namespace}/jobs/{record['name']}"
                else:
                    uri = f"/api/v1/{record['resource']}/{record['name']}"
                command("delete", "--raw", uri, "-f", "-", body={
                    "apiVersion": "v1", "kind": "DeleteOptions",
                    "preconditions": {"uid": record["uid"]}, "propagationPolicy": "Foreground",
                })
                wait_for(lambda: get(record["resource"], record["name"], record["namespace"]) is None,
                         60, "Cleanup timed out")
            except (Exception, KeyboardInterrupt) as error:
                summary["cleanup_errors"].append(f"{record['name']}: {error}")
                break
        summary["resource_records"] = created
        save(output, "result.json", summary)
        print(json.dumps(summary, indent=2))
        print("Evidence:", output)
    return 0 if summary["scheduled"] and not summary["error"] and not summary["cleanup_errors"] else 1


if __name__ == "__main__":
    from recovery_session import recovery_launch
    raise SystemExit(recovery_launch(main))
