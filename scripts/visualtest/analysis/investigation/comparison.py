"""Compare retained world inputs and aligned column observations."""

from visualtest.runtime.bundle_identity import player_pack_identity, runtime_identity


def compare_bundles(a, b):
    """Check matched-input comparability; a comparable pair is not a regression pass."""
    ma, mb = a["manifest"], b["manifest"]
    reasons = []
    for key in ("requestedSeed", "resolvedPresetSha256", "mappingRecoveryAssets"):
        if key not in ma or key not in mb or ma[key] != mb[key]:
            reasons.append(f"Different or missing {key}")
    runtimes = [manifest.get("runtime", {}) for manifest in (ma, mb)]
    identities = [
        runtime_identity(runtime.get("contentFingerprints")) for runtime in runtimes
    ]
    if identities[0] is None or identities[1] is None or identities[0] != identities[1]:
        reasons.append("Different or unverified runtime content fingerprints")
    for key in ("java_version", "java_vendor"):
        if not runtimes[0].get(key) or runtimes[0].get(key) != runtimes[1].get(key):
            reasons.append(f"Different or missing runtime {key}")
    properties = [manifest.get("serverProperties") for manifest in (ma, mb)]
    if (
        any(
            not isinstance(value, dict)
            or type(value.get("generate-structures")) is not bool
            for value in properties
        )
        or properties[0] != properties[1]
    ):
        reasons.append("Different or missing server properties (including structures)")
    packs = [
        player_pack_identity(manifest.get("configurationSource"))
        for manifest in (ma, mb)
    ]
    if packs[0] is None or packs[1] is None or packs[0] != packs[1]:
        reasons.append("Different or missing enabled player-pack order/content hashes")
    for key in ("dimension_min_y", "dimension_height"):
        values = [manifest.get("world", {}).get(key) for manifest in (ma, mb)]
        if any(type(value) is not int for value in values) or values[0] != values[1]:
            reasons.append(f"Different or missing {key}")
    halos = [manifest.get("region", {}).get("halo") for manifest in (ma, mb)]
    if not halos[0] or not halos[1] or halos[0] != halos[1]:
        reasons.append("Different or missing generated halo bounds")
    for key in ("extractionPolicyVersion", "paletteVersion", "policies"):
        values = [manifest.get("diagnostics", {}).get(key) for manifest in (ma, mb)]
        if values[0] is None or values[1] is None or values[0] != values[1]:
            reasons.append(f"Different or missing diagnostic {key}")
    if a["bounds"] != b["bounds"]:
        reasons.append("Different scored bounds")
    fa = {f["path"]: f["sha256"] for f in ma.get("data", {}).get("after", [])}
    fb = {f["path"]: f["sha256"] for f in mb.get("data", {}).get("after", [])}
    if not fa or fa != fb:
        reasons.append(
            "Conservative source-cache inventories differ or are missing; exact "
            "consumed input identity is unproven"
        )
    if a["sources"] is None or b["sources"] is None or a["sources"] != b["sources"]:
        reasons.append("Production source-sampling references differ or are missing")
    fields = (
        "groundY",
        "waterTopY",
        "waterFloorY",
        "surfaceWater",
        "biomeId",
        "fluidIntervals",
    )
    differences = (
        {
            field: sum(
                c.get(field) != d.get(field) for c, d in zip(a["columns"], b["columns"])
            )
            for field in fields
        }
        if a["bounds"] == b["bounds"]
        else None
    )
    return {
        "otherRunId": mb["runId"],
        "status": "not-comparable" if reasons else "passed",
        "reasons": reasons,
        "differentColumns": differences,
        "requestOrders": [
            ma["region"].get("requestOrder"),
            mb["region"].get("requestOrder"),
        ],
        "snapshotTicks": [a["snapshotTick"], b["snapshotTick"]],
        "interpretation": (
            "Comparability only. Different observation ages and live fluid ticks "
            "can alter "
            "state; matching bytes do not approve an issue regression."
        ),
    }
