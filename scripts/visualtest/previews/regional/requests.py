"""Stage immutable worker requests in exclusively owned fresh batch attempts."""

import uuid

from visualtest.previews.bundle import filesystem_path
from visualtest.runtime.publication import atomic_json


def stage_batch(output, project, plan, owner, lock, selected, workers):
    """Create fresh attempt paths without overwriting any prior worker evidence."""
    batch_id = "batch-" + uuid.uuid4().hex
    batch_root = output / "batches" / batch_id
    filesystem_path(batch_root).mkdir(parents=True, exist_ok=False)
    task_paths = []
    for tile in selected:
        root = output / "tiles" / tile["id"] / ("attempt-" + uuid.uuid4().hex)
        filesystem_path(root / "inputs").mkdir(parents=True, exist_ok=False)
        request = {
            "schemaVersion": 1,
            "kind": "preview-request",
            "id": "attempt-" + uuid.uuid4().hex,
            "projectRoot": str(project),
            "scenario": str(output / plan["scenario"]["path"]),
            "scenarioSha256": plan["scenario"]["sha256"],
            "output": str(root),
            "dataDirectory": str(output / "runtime-data"),
            "codeIdentity": plan["codeIdentity"],
            "blocksPerPixel": plan["blocksPerPixel"],
            "layers": plan["layers"],
            "sourceProvenance": False,
            "blockBounds": tile["bounds"],
            "globalGrid": plan["globalGrid"],
            "sampleWindow": tile["sampleWindow"],
        }
        filesystem_path(root / "inputs/scenario.json").write_bytes(
            filesystem_path(output / plan["scenario"]["path"]).read_bytes()
        )
        atomic_json(root / "request.json", request)
        atomic_json(root / "status.json", {"status": "running", "batch": batch_id})
        task_paths.append((tile["id"], root / "request.json"))
    batch = {
        "schemaVersion": 1,
        "kind": "preview-batch-request",
        "id": batch_id,
        "output": str(batch_root),
        "projectRoot": str(project),
        "scenario": str(output / plan["scenario"]["path"]),
        "scenarioSha256": plan["scenario"]["sha256"],
        "dataDirectory": str(output / "runtime-data"),
        "workers": workers,
        "layers": plan["layers"],
        "codeIdentity": plan["codeIdentity"],
        "ownership": {"path": str(lock), "token": owner["token"]},
        "tasks": [{"request": str(path)} for _, path in task_paths],
    }
    atomic_json(batch_root / "request.json", batch)
    return batch_id, batch_root, task_paths
