"""Verify frozen request profiles and compatible observed source identities."""

from __future__ import annotations

from visualtest.previews.bundle import entry, read_json, verify_reference


def _match_request(request, plan, tile):
    entry(request, "preview-request")
    expected = {
        "scenarioSha256": plan["scenario"]["sha256"],
        "blockBounds": tile["bounds"],
        "globalGrid": plan["globalGrid"],
        "sampleWindow": tile["sampleWindow"],
        "blocksPerPixel": plan["blocksPerPixel"],
        "layers": plan["layers"],
        "codeIdentity": plan["codeIdentity"],
        "sourceProvenance": False,
    }
    if any(request.get(key) != value for key, value in expected.items()):
        raise ValueError(
            "Attempt settings differ from the frozen regional profile/grid"
        )


def _source_identity(tiles):
    versions, unavailable = {}, 0
    for tile in tiles:
        if not tile.quality:
            raise ValueError(
                "Regional preview requires consumed source input inventories"
            )
        inventory = tile.quality["generationInventory"]["inventory"]
        unavailable += not inventory["stableBatchIdentity"]
        for record in inventory["records"]:
            key = (
                record["dataset"],
                record["provider"],
                record.get("zoom"),
                record["resource"],
            )
            hashes = {value["sha256"] for value in record["versions"]}
            merged = versions.setdefault(key, set()) | hashes
            if len(merged) > 1:
                raise ValueError(
                    "Mixed source input versions detected; preserve attempts and start a new plan"
                )
            versions[key] = merged
    return {
        "status": "observed-compatible" if versions else "unavailable",
        "observedKeys": len(versions),
        "batchesWithIncompleteIdentity": unavailable,
        "scope": "conservative-batch",
        "perTileEqualitySupported": False,
        "limitation": "Only overlapping observed source keys can be compared. Unseen or unavailable inputs have no equality proof.",
    }


def _check_profiles(output, records):
    baseline = None
    for record in records:
        request_path = verify_reference(output, record["request"])
        result = read_json(verify_reference(output, record["workerResult"]))
        root = request_path.parent
        inventory = read_json(verify_reference(root, result["inputs"]["inventory"]))
        settings = read_json(
            verify_reference(root, result["inputs"]["effectiveSettings"])
        )["settings"]
        profile = {
            "settings": settings,
            "preset": result["inputs"]["preset"]["sha256"],
            "runtime": {
                key: inventory.get(key)
                for key in (
                    "javaVersion",
                    "javaVendor",
                    "minecraftVersion",
                    "surfaceBiomes",
                    "packOrder",
                )
            },
            "resources": sorted(
                (value.get("resource", value["path"]), value["sha256"])
                for value in inventory["resources"]
            ),
        }
        if baseline is not None and profile != baseline:
            raise ValueError(
                "Regional receipts mix effective profiles, runtime or resources"
            )
        baseline = profile
