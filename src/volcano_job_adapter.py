"""Map Volcano task replicas to observed pods without mutations."""
from copy import deepcopy


def nonnegative_integer(value, field):
    if type(value) is not int or value < 0:
        raise ValueError(f"{field} must be a nonnegative integer")
    return value


def map_job_replicas(evidence):
    job = evidence.get("job")
    if not job:
        raise ValueError("Evidence must include a Volcano job")
    if job.get("apiVersion") != "batch.volcano.sh/v1alpha1":
        raise ValueError("Unsupported job API")
    if job.get("kind") != "Job":
        raise ValueError("Expected a Volcano Job")

    metadata = job["metadata"]
    if metadata.get("deletionTimestamp"):
        raise ValueError("Job is being deleted")
    uid = metadata["uid"]
    namespace = metadata["namespace"]
    spec = job["spec"]

    tasks = {}
    for task in spec.get("tasks", []):
        name = task["name"]
        if name in tasks:
            raise ValueError(f"Duplicate task: {name}")
        replicas = nonnegative_integer(task["replicas"], "replicas")
        minimum = nonnegative_integer(
            task.get("minAvailable", 0), "task minAvailable"
        )
        if minimum > replicas:
            raise ValueError("Task minimum exceeds replicas")
        tasks[name] = {
            "replicas": replicas,
            "min_available": minimum,
            "template": task["template"],
        }

    if not tasks:
        raise ValueError("Job has no tasks")
    total = sum(task["replicas"] for task in tasks.values())
    if total > 64:
        raise ValueError("Prototype supports at most 64 task replicas")
    minimum = nonnegative_integer(spec["minAvailable"], "job minAvailable")
    if minimum > total:
        raise ValueError("Job minimum exceeds total replicas")

    observed = {}
    for pod in evidence["pods"]["items"]:
        meta = pod["metadata"]
        if meta.get("namespace") != namespace:
            continue
        owners = meta.get("ownerReferences", [])
        if not any(owner.get("uid") == uid for owner in owners):
            continue

        labels = meta.get("labels", {})
        annotations = meta.get("annotations", {})
        fields = {}
        for key in ("volcano.sh/task-spec", "volcano.sh/task-index"):
            label = labels.get(key)
            annotation = annotations.get(key)
            if label is not None and annotation is not None and label != annotation:
                raise ValueError(f"Conflicting replica metadata: {meta['name']}")
            fields[key] = label if label is not None else annotation

        task_name = fields["volcano.sh/task-spec"]
        index_text = fields["volcano.sh/task-index"]
        if task_name not in tasks:
            raise ValueError(f"Unknown task on owned pod: {meta['name']}")
        if not isinstance(index_text, str) or not index_text.isdecimal():
            raise ValueError(f"Missing or invalid replica index: {meta['name']}")
        index = int(index_text)
        if index >= tasks[task_name]["replicas"]:
            raise ValueError(f"Replica index outside task range: {meta['name']}")

        identity = (task_name, index)
        if identity in observed:
            raise ValueError(f"Multiple pods for replica: {identity}")
        if meta.get("deletionTimestamp"):
            raise ValueError("Terminating job pod requires a fresh stable snapshot")
        phase = pod.get("status", {}).get("phase")
        if phase not in ("Pending", "Running", "Succeeded"):
            raise ValueError(f"Unsupported job pod phase: {phase}")
        if phase == "Running" and not pod["spec"].get("nodeName"):
            raise ValueError("Running pod has no assigned node")
        observed[identity] = pod

    records = []
    for task_name, task in tasks.items():
        for index in range(task["replicas"]):
            pod = observed.get((task_name, index))
            if pod is None:
                state = "missing"
                requirement = deepcopy(task["template"])
            elif pod.get("status", {}).get("phase") == "Succeeded":
                state = "completed"
                requirement = None
            elif pod["spec"].get("nodeName"):
                state = "assigned"
                requirement = None
            else:
                state = "waiting"
                requirement = deepcopy(pod)

            records.append({
                "task": task_name,
                "replica_index": index,
                "state": state,
                "pod_name": pod["metadata"]["name"] if pod else None,
                "node": pod["spec"].get("nodeName") if pod else None,
                "requirement": requirement,
            })

    return {
        "job_uid": uid,
        "namespace": namespace,
        "total_replicas": total,
        "job_min_available": minimum,
        "task_min_available": {
            name: task["min_available"] for name, task in tasks.items()
        },
        "counts": {
            state: sum(record["state"] == state for record in records)
            for state in ("assigned", "waiting", "missing", "completed")
        },
        "template_requirements_are_provisional": any(
            record["state"] == "missing" for record in records
        ),
        "replicas": records,
    }
