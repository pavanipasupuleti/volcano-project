"""Offline proposal of a single owned-taint repair."""
import argparse
from copy import deepcopy
import json
from pathlib import Path

from analyze_recovery_job import analyze_job
from diagnosis_workflow import diagnose
from recovery_policy import load_policy, validate_policy
from volcano_job_adapter import map_job_replicas

RUN_LABEL = "recovery.volcano-project/demo-run"


def propose(evidence, ownership, policy):
    validate_policy(policy)
    diagnosis = diagnose(evidence)
    result = {
        "schema_version": 1,
        "status": "refused",
        "reason": "",
        "diagnosis": diagnosis,
        "actions": [],
        "execution_authorized": False,
        "fresh_validation_required": True,
    }

    if evidence.get("context") != policy["context"]:
        result["reason"] = "Evidence context differs from policy."
        return result

    decision = diagnosis["scheduling_action"]["decision"]
    if decision == "no_scheduling_repair":
        result.update(
            status="no_action",
            reason="No scheduling repair needed in this snapshot.",
        )
        return result
    if decision != "planning_required":
        result["reason"] = "Diagnosis is uncertain or does not establish blockage."
        return result

    try:
        fault = ownership["taint"]
        if fault not in policy["removable_taints"]:
            raise ValueError("Taint is not permitted by policy.")

        matches = [
            node for node in evidence["nodes"]["items"]
            if node["metadata"]["name"] == ownership["node"]
        ]
        if len(matches) != 1:
            raise ValueError("Expected exactly one recorded node.")
        node = matches[0]
        meta = node["metadata"]
        if meta["uid"] != ownership["uid"]:
            raise ValueError("Recorded node UID differs.")
        if not ownership.get("added_by"):
            raise ValueError("Missing ownership identity.")
        if meta.get("labels", {}).get(RUN_LABEL) != ownership["added_by"]:
            raise ValueError("Node ownership label differs.")
        if meta.get("annotations", {}).get("kwok.x-k8s.io/node") != "fake":
            raise ValueError("Node is not simulated.")

        pool_key = policy["experiment_label_key"]
        experiment = meta.get("labels", {}).get(pool_key)
        if not experiment:
            raise ValueError("Missing experiment isolation label.")

        mapping = map_job_replicas(evidence)
        for replica in mapping["replicas"]:
            if replica["state"] in ("waiting", "missing"):
                selector = replica["requirement"]["spec"].get("nodeSelector", {})
                if selector.get(pool_key) != experiment:
                    raise ValueError("Workload is not isolated to this experiment.")

        taints = node.get("spec", {}).get("taints", [])
        indices = [
            i for i, taint in enumerate(taints)
            if taint.get("key") == fault["key"]
        ]
        if len(indices) != 1 or taints[indices[0]] != fault:
            raise ValueError("Recorded injected taint is absent, changed or ambiguous.")

        model = deepcopy(evidence)
        target = next(
            n for n in model["nodes"]["items"]
            if n["metadata"]["uid"] == ownership["uid"]
        )
        target["spec"]["taints"].pop(indices[0])
        predicted = analyze_job(model)

        if any(
            predicted[key]["status"] != "feasible"
            for key in ("all_remaining", "minimum_group")
        ):
            raise ValueError(
                "Removing this taint alone does not establish feasible placement."
            )

        result.update(
            status="proposed",
            reason="Owned-taint removal makes supported placement checks feasible.",
            actions=[{
                "action": "remove_owned_test_taint",
                "node": meta["name"],
                "node_uid": meta["uid"],
                "observed_resource_version": meta["resourceVersion"],
                "taint": deepcopy(fault),
                "ownership_identity": ownership["added_by"],
                "experiment": experiment,
            }],
            predicted_analysis=predicted,
        )
    except (KeyError, ValueError, TypeError) as error:
        result["reason"] = f"{type(error).__name__}: {error}"

    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--ownership", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    if args.output.exists():
        parser.error("Output exists; choose a new path.")
    result = propose(
        json.loads(args.input.read_text()),
        json.loads(args.ownership.read_text()),
        load_policy(),
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2)
    print("Plan:", result["status"])
    print("Reason:", result["reason"])
    print("Saved:", args.output)


if __name__ == "__main__":
    main()
