"""Owned experiment lifecycle. Local lock; durable crash/failure journal."""
import argparse
from contextvars import ContextVar
import json
import os
from pathlib import Path
import re
import sys
import time
import uuid

from execution_scope import ExecutionScope
from experiment_lock import experiment_lock
import kube

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "outputs" / "experiment-safety"
ACTIVE = ContextVar("experiment_session", default=None)
OWNER = "experiments.volcano-project/owner"


def current():
    session = ACTIVE.get()
    if session is None:
        raise RuntimeError("An active experiment session is required before live operations")
    return session


class ExperimentSession:
    def __init__(self, scope, state_dir=STATE):
        self.scope = scope
        self.state_dir = Path(state_dir)
        self.owner = uuid.uuid4().hex
        self.records = []
        self.taints = []
        self.error = ""

    def save(self):
        temporary = self.journal.with_suffix(".tmp")
        with temporary.open("w") as stream:
            json.dump({"owner": self.owner, "context": self.scope.context,
                       "namespace": self.scope.namespace,
                       "resources": self.records, "taints": self.taints,
                       "error": self.error}, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(self.journal)

    def __enter__(self):
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.lock = self.state_dir / "live.lock"
        if self.lock.is_dir():
            raise RuntimeError(
                "Legacy live lock directory exists; inspect it before migration"
            )
        self._lock_context = experiment_lock(self.lock)
        self._lock_context.__enter__()
        try:
            unresolved = list(self.state_dir.glob("*.active.json"))
            if unresolved:
                raise RuntimeError(f"Unresolved experiment journal: {unresolved[0]}")
            self.journal = self.state_dir / (self.owner + ".active.json")
            self.save()
            self.token = ACTIVE.set(self)
            return self
        except BaseException:
            self._lock_context.__exit__(*sys.exc_info())
            raise

    def __exit__(self, kind, value, traceback):
        try:
            ACTIVE.reset(self.token)
            if kind is not None:
                self.error = f"{kind.__name__}: {value}"
                self.save()
            # Keep unresolved journals even though the process lock is released.
            if kind is None and not self.records and not self.taints:
                self.journal.rename(
                    self.journal.with_name(self.owner + ".complete.json")
                )
        finally:
            self._lock_context.__exit__(None, None, None)

    def command(self, *args, **kwargs):
        return kube.kubectl(*args, scope=self.scope, **kwargs)

    def get(self, resource, name, cluster=False):
        output = self.command("get", resource, name, "--ignore-not-found", "-o", "json",
                              cluster_scoped=cluster)
        return json.loads(output) if output.strip() else None

    def create(self, manifest):
        from copy import deepcopy
        obj = deepcopy(manifest)
        kinds = {"Pod": "pods", "Job": "jobs.batch.volcano.sh"}
        resource = kinds.get(obj.get("kind"))
        if resource is None:
            raise ValueError("Only Pods and Volcano Jobs may be created by experiment runners")
        if obj["kind"] == "Job" and obj.get("apiVersion") != "batch.volcano.sh/v1alpha1":
            raise ValueError("Unsupported Job API")
        meta = obj.setdefault("metadata", {})
        name = meta["name"]
        if meta.get("namespace", self.scope.namespace) != self.scope.namespace:
            raise ValueError("Manifest namespace differs from explicit scope")
        if self.get(resource, name) is not None:
            raise RuntimeError(f"Refusing to replace pre-existing {resource}/{name}")
        meta["namespace"] = self.scope.namespace
        meta.setdefault("labels", {})[OWNER] = self.owner
        record = {"resource": resource, "name": name, "uid": None}
        self.records.append(record)
        self.save()  # journal intent before ambiguous create timeouts
        created = json.loads(self.command("create", "-f", "-", "-o", "json", stdin=json.dumps(obj)))
        record["uid"] = created["metadata"]["uid"]
        self.save()
        return created

    def delete(self, resource, name):
        record = next((r for r in self.records if r["resource"] == resource and r["name"] == name), None)
        if record is None:
            raise RuntimeError("Refusing cleanup without a recorded create intent")
        obj = self.get(resource, name)
        if obj is not None:
            meta = obj["metadata"]
            if meta.get("labels", {}).get(OWNER) != self.owner or (record["uid"] and record["uid"] != meta["uid"]):
                raise RuntimeError("Cleanup ownership/UID mismatch")
            record["uid"] = meta["uid"]
            self.save()
            prefix = "/api/v1" if resource == "pods" else "/apis/batch.volcano.sh/v1alpha1"
            plural = "pods" if resource == "pods" else "jobs"
            uri = f"{prefix}/namespaces/{self.scope.namespace}/{plural}/{name}"
            self.command("delete", "--raw", uri, "-f", "-", stdin=json.dumps({
                "apiVersion": "v1", "kind": "DeleteOptions",
                "preconditions": {"uid": meta["uid"]}, "propagationPolicy": "Foreground"}))
            deadline = time.monotonic() + 60
            while self.get(resource, name) is not None:
                if time.monotonic() >= deadline:
                    raise RuntimeError("Owned resource deletion timed out")
                time.sleep(0.2)
        self.records.remove(record)
        self.save()

    def cleanup_resources(self):
        for record in list(reversed(self.records)):
            self.delete(record["resource"], record["name"])

    def fault_script(self, path):
        # Frozen shell scripts are input specifications, never executed.
        path = Path(path)
        if path.name.endswith(".teardown.sh"):
            self.restore_taints()
            return
        text = path.read_text()
        match = re.fullmatch(r"#!/usr/bin/env bash\nset -euo pipefail\nkubectl taint nodes --all ([\w/.-]+)=([\w.-]+):NoSchedule --overwrite\n?", text)
        if match is None:
            raise ValueError(f"Unsupported fault script: {path}")
        fault = {"key": match[1], "value": match[2], "effect": "NoSchedule"}
        nodes = json.loads(self.command("get", "nodes", "-o", "json", cluster_scoped=True))["items"]
        # Explicit opt-in node ownership, never all cluster nodes.
        nodes = [n for n in nodes if n["metadata"].get("labels", {}).get("experiments.volcano-project/pool") == self.scope.namespace]
        if not nodes:
            raise RuntimeError("No nodes explicitly assigned to this experiment namespace")
        for node in nodes:
            meta = node["metadata"]
            if node.get("metadata", {}).get("annotations", {}).get("kwok.x-k8s.io/node") != "fake":
                raise RuntimeError("Fault injection is restricted to owned simulated nodes")
            before = node.get("spec", {}).get("taints", [])
            if any(t["key"] == fault["key"] for t in before):
                raise RuntimeError("Fault key already exists; refusing overwrite")
            # Validate the complete snapshot before the first mutation. UID and
            # resourceVersion preconditions still guard changes after this read.
            if not meta.get("uid") or not meta.get("resourceVersion"):
                raise RuntimeError("Node identity/version missing")
        for node in nodes:
            meta = node["metadata"]
            before = node.get("spec", {}).get("taints", [])
            record = {"name": meta["name"], "uid": meta["uid"], "before": before,
                      "after": before + [fault], "resourceVersion": meta["resourceVersion"]}
            self.taints.append(record)
            self.save()
            self.command("patch", "node", meta["name"], "--type=json", "-p", json.dumps([
                {"op": "test", "path": "/metadata/uid", "value": meta["uid"]},
                {"op": "test", "path": "/metadata/resourceVersion", "value": meta["resourceVersion"]},
                {"op": "add", "path": "/spec/taints", "value": record["after"]},
            ]), cluster_scoped=True)
            verified = self.get("nodes", meta["name"], cluster=True)
            if (verified is None or verified["metadata"]["uid"] != meta["uid"]
                    or verified["metadata"].get("labels", {}).get("experiments.volcano-project/pool") != self.scope.namespace
                    or verified.get("spec", {}).get("taints", []) != record["after"]):
                raise RuntimeError("Taint injection verification failed")

    def restore_taints(self):
        for record in list(reversed(self.taints)):
            before, after = record["before"], record["after"]
            if len(after) != len(before) + 1 or after[:-1] != before:
                raise RuntimeError("Ambiguous injected-taint record; refusing cleanup")
            fault = after[-1]
            if not fault.get("key") or any(t.get("key") == fault["key"] for t in before):
                raise RuntimeError("Injected taint was not uniquely owned")
            node = self.get("nodes", record["name"], cluster=True)
            if node is None or node["metadata"]["uid"] != record["uid"]:
                raise RuntimeError("Taint cleanup node identity changed")
            meta = node["metadata"]
            if meta.get("labels", {}).get("experiments.volcano-project/pool") != self.scope.namespace:
                raise RuntimeError("Taint cleanup ownership changed")
            actual = node.get("spec", {}).get("taints", [])
            matches = [i for i, taint in enumerate(actual) if taint.get("key") == fault["key"]]
            if matches:
                if len(matches) != 1 or actual[matches[0]] != fault:
                    raise RuntimeError("Injected taint changed or duplicated; refusing cleanup")
                self.command("patch", "node", record["name"], "--type=json", "-p", json.dumps([
                    {"op": "test", "path": "/metadata/uid", "value": record["uid"]},
                    {"op": "test", "path": "/metadata/resourceVersion", "value": meta["resourceVersion"]},
                    {"op": "test", "path": "/spec/taints", "value": actual},
                    {"op": "remove", "path": f"/spec/taints/{matches[0]}"},
                ]), cluster_scoped=True)
            verified = self.get("nodes", record["name"], cluster=True)
            if (verified is None or verified["metadata"]["uid"] != record["uid"]
                    or verified["metadata"].get("labels", {}).get("experiments.volcano-project/pool") != self.scope.namespace
                    or any(t.get("key") == fault["key"] for t in verified.get("spec", {}).get("taints", []))):
                raise RuntimeError("Taint cleanup verification failed")
            self.taints.remove(record)
            self.save()


def launch(main):
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--context", default=os.environ.get("VOLCANO_CONTEXT"))
    parser.add_argument("--namespace", default=os.environ.get("VOLCANO_NAMESPACE"))
    settings, remaining = parser.parse_known_args()
    if "--help" in remaining or "-h" in remaining:
        sys.argv = [sys.argv[0], *remaining]
        return main()
    scope = ExecutionScope(settings.context, settings.namespace)
    if (ROOT / "LIVE_EXPERIMENTS_PAUSED").exists():
        raise RuntimeError("Live experiments are paused; finish offline safety review before enabling them")
    sys.argv = [sys.argv[0], *remaining]
    with ExperimentSession(scope) as session:
        result = main()
        if isinstance(result, int) and result != 0:
            raise RuntimeError(f"Experiment returned failure status {result}")
        if session.records or session.taints:
            raise RuntimeError("Experiment ended with unresolved resources or taints")
        return result
