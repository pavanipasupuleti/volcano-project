"""CPU, memory and pod-slot accounting for recovery evidence."""
import argparse
import json
from pathlib import Path

from resource_quantities import parse_quantity, ceil_fraction

RESOURCES = ("cpu", "memory")


def container_requests(container):
    resources = container.get("resources", {})
    requests = resources.get("requests", {})
    limits = resources.get("limits", {})
    extra = (set(requests) | set(limits)) - set(RESOURCES)
    if extra:
        raise ValueError(f"Unsupported container resources: {sorted(extra)}")
    return {
        key: parse_quantity(requests.get(key, limits.get(key, "0")))
        for key in RESOURCES
    }


def pod_requests(pod):
    spec = pod["spec"]
    status = pod.get("status", {})

    if spec.get("resources"):
        raise ValueError("Pod-level resources are not supported yet")
    if status.get("resize") or any(
        condition.get("type", "").startswith("PodResize")
        and condition.get("status") == "True"
        for condition in status.get("conditions", [])
    ):
        raise ValueError("Pod resize requires additional accounting")
    for spec_field, status_field in (
        ("containers", "containerStatuses"),
        ("initContainers", "initContainerStatuses"),
    ):
        declared = {
            container["name"]: container
            for container in spec.get(spec_field, [])
        }
        for item in status.get(status_field, []):
            if not (item.get("allocatedResources") or item.get("resources")):
                continue
            name = item["name"]
            if name not in declared:
                raise ValueError(f"Runtime container missing from spec: {name}")
            expected = container_requests(declared[name])
            observations = []
            if "allocatedResources" in item:
                observations.append(item["allocatedResources"])
            runtime = item.get("resources") or {}
            if "requests" in runtime:
                observations.append(runtime["requests"])
            for observed in observations:
                if not isinstance(observed, dict):
                    raise ValueError("Invalid runtime resource requests")
                if set(observed) - set(RESOURCES):
                    raise ValueError("Unsupported runtime resource type")
                actual = {
                    key: parse_quantity(observed.get(key, "0"))
                    for key in RESOURCES
                }
                if actual != expected:
                    raise ValueError(
                        f"Runtime requests differ from spec for {name}; "
                        "resize-aware accounting is not implemented"
                    )

    containers = spec.get("containers", [])
    if not containers:
        raise ValueError("Pod has no application containers")

    app = {key: 0 for key in RESOURCES}
    for container in containers:
        request = container_requests(container)
        for key in RESOURCES:
            app[key] += request[key]

    init = {key: 0 for key in RESOURCES}
    for container in spec.get("initContainers", []):
        if container.get("restartPolicy"):
            raise ValueError("Restartable init containers are unsupported")
        request = container_requests(container)
        for key in RESOURCES:
            init[key] = max(init[key], request[key])

    overhead = spec.get("overhead", {})
    if set(overhead) - set(RESOURCES):
        raise ValueError("Unsupported pod overhead resource")
    effective = {
        key: max(app[key], init[key])
        + parse_quantity(overhead.get(key, "0"))
        for key in RESOURCES
    }
    return {
        "cpu_m": ceil_fraction(effective["cpu"] * 1000),
        "memory_bytes": ceil_fraction(effective["memory"]),
        "pods": 1,
    }


def node_capacity(evidence):
    result = {}
    for node in evidence["nodes"]["items"]:
        name = node["metadata"]["name"]
        if name in result:
            raise ValueError(f"Duplicate node: {name}")
        allocatable = node["status"]["allocatable"]
        slots = parse_quantity(allocatable["pods"])
        if slots.denominator != 1:
            raise ValueError("Pod-slot capacity must be an integer")
        total = {
            "cpu_m": ceil_fraction(parse_quantity(allocatable["cpu"]) * 1000),
            "memory_bytes": ceil_fraction(
                parse_quantity(allocatable["memory"])
            ),
            "pods": int(slots),
        }
        result[name] = {
            "allocatable": total,
            "requested": {key: 0 for key in total},
        }

    seen = set()
    for pod in evidence["pods"]["items"]:
        metadata = pod["metadata"]
        identity = (metadata.get("namespace", "default"), metadata["name"])
        if identity in seen:
            raise ValueError(f"Duplicate pod: {identity}")
        seen.add(identity)

        name = pod["spec"].get("nodeName")
        if not name:
            continue
        if pod.get("status", {}).get("phase") in ("Succeeded", "Failed"):
            continue
        if name not in result:
            raise ValueError(f"Assigned node missing from snapshot: {name}")

        # Terminating, unfinished pods still reserve capacity.
        request = pod_requests(pod)
        for key, value in request.items():
            result[name]["requested"][key] += value

    for row in result.values():
        row["available"] = {
            key: value - row["requested"][key]
            for key, value in row["allocatable"].items()
        }
        # Preserve negative values to expose over-allocation.
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    args = parser.parse_args()
    evidence = json.loads(args.input.read_text())
    print(json.dumps(node_capacity(evidence), indent=2))


if __name__ == "__main__":
    main()
