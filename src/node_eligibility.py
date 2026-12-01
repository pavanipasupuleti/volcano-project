"""Supported per-node placement checks for recovery planning.

This is a bounded prototype, not a complete Kubernetes scheduler.
No cluster mutations are performed.
"""
from resource_accounting import pod_requests


def tolerates(taint, toleration):
    # Recovery requires stable placement, not temporary eviction tolerance.
    if toleration.get("tolerationSeconds") is not None:
        return False
    operator = toleration.get("operator", "Equal")
    if operator not in ("Equal", "Exists"):
        raise ValueError(f"Unsupported toleration operator: {operator}")
    effect = toleration.get("effect", "")
    if effect and effect != taint["effect"]:
        return False
    key = toleration.get("key", "")
    if operator == "Exists":
        return not key or key == taint["key"]
    return (
        key == taint["key"]
        and toleration.get("value", "") == taint.get("value", "")
    )


def validate_supported_spec(spec):
    unsupported = (
        "affinity", "topologySpreadConstraints", "schedulingGates",
        "resourceClaims", "hostNetwork",
    )
    for field in unsupported:
        if spec.get(field):
            raise ValueError(f"Unsupported placement setting: {field}")
    for volume in spec.get("volumes", []):
        if set(volume) - {"name", "projected"} or "projected" not in volume:
            raise ValueError("Only supported projected volumes are allowed")
        projected = volume["projected"]
        if set(projected) - {"sources", "defaultMode"}:
            raise ValueError("Unsupported projected volume setting")
        sources = projected.get("sources", [])
        if not sources:
            raise ValueError("Projected volume has no sources")
        allowed = {"serviceAccountToken", "configMap", "secret", "downwardAPI"}
        for source in sources:
            if len(source) != 1 or not set(source) <= allowed:
                raise ValueError("Unsupported projected volume source")

    if spec.get("nodeName"):
        raise ValueError("Checker requires an unassigned pod or job template")
    if spec.get("runtimeClassName"):
        raise ValueError("RuntimeClass placement is not supported yet")
    if spec.get("os", {}).get("name", "linux") != "linux":
        raise ValueError("Only Linux workloads are supported")

    for container in spec.get("containers", []) + spec.get("initContainers", []):
        if any(port.get("hostPort", 0) for port in container.get("ports", [])):
            raise ValueError("Host-port placement is not supported yet")

    for item in spec.get("tolerations", []):
        operator = item.get("operator", "Equal")
        if operator not in ("Equal", "Exists"):
            raise ValueError("Unsupported toleration operator")
        if operator == "Equal" and not item.get("key"):
            raise ValueError("Equal toleration requires a key")
        if operator == "Exists" and item.get("value"):
            raise ValueError("Exists toleration must not specify a value")
        if item.get("effect", "") not in (
            "", "NoSchedule", "NoExecute", "PreferNoSchedule"
        ):
            raise ValueError("Unsupported toleration effect")
        if item.get("tolerationSeconds") is not None:
            standard = (
                item.get("key") in (
                    "node.kubernetes.io/not-ready",
                    "node.kubernetes.io/unreachable",
                )
                and operator == "Exists"
                and item.get("effect") == "NoExecute"
                and type(item["tolerationSeconds"]) is int
                and item["tolerationSeconds"] == 300
            )
            if not standard:
                raise ValueError("Unsupported time-limited toleration")


def check_node(pod, node, available):
    """Check an unassigned pod against a node's remaining resources.

    Readiness and cordon checks enforce our recovery policy even when
    specialized Kubernetes workloads might tolerate those conditions.
    """
    spec = pod["spec"]
    validate_supported_spec(spec)
    request = pod_requests(pod)
    blockers = []
    preferences = []

    def block(cause, detail):
        blockers.append({"cause": cause, "detail": detail})

    node_spec = node.get("spec", {})
    metadata = node["metadata"]
    conditions = {
        item["type"]: item["status"]
        for item in node.get("status", {}).get("conditions", [])
    }
    if conditions.get("Ready") != "True":
        block("node_not_ready", "Node is not confirmed Ready")
    if metadata.get("deletionTimestamp"):
        block("node_deleting", "Node is being deleted")
    if node_spec.get("unschedulable"):
        block("node_unschedulable", "Recovery policy excludes cordoned nodes")

    labels = metadata.get("labels", {})
    for key, value in spec.get("nodeSelector", {}).items():
        if labels.get(key) != value:
            block("node_selector_mismatch", {
                "key": key, "required": value, "actual": labels.get(key),
            })

    for taint in node_spec.get("taints", []):
        effect = taint["effect"]
        if effect not in ("NoSchedule", "NoExecute", "PreferNoSchedule"):
            raise ValueError(f"Unsupported taint effect: {effect}")
        if any(tolerates(taint, item) for item in spec.get("tolerations", [])):
            continue
        if effect == "PreferNoSchedule":
            preferences.append({"cause": "soft_taint", "detail": dict(taint)})
        else:
            block("untolerated_taint", dict(taint))

    causes = {
        "cpu_m": "insufficient_cpu",
        "memory_bytes": "insufficient_memory",
        "pods": "insufficient_pod_slots",
    }
    for resource, cause in causes.items():
        if request[resource] > available[resource]:
            block(cause, {
                "resource": resource,
                "required": request[resource],
                "available": available[resource],
            })

    return {
        "node": metadata["name"],
        "fits_supported_checks": not blockers,
        "blockers": blockers,
        "preferences": preferences,
    }
