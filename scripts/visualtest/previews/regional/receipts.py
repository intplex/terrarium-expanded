"""Coverage and observed source summaries from trusted producer metadata."""


class ReceiptState:
    """Accumulate metadata for reports without revalidating Java output."""

    def __init__(self):
        self.versions = {}
        self.mixed_keys = 0
        self.incomplete_sources = 0
        self.completed_samples = 0
        self.valid_samples = 0

    def observe(self, tile):
        inventory = (
            (tile.quality or {}).get("generationInventory", {}).get("inventory", {})
        )
        self.incomplete_sources += not inventory.get("stableBatchIdentity", False)
        for record in inventory.get("records", []):
            key = tuple(
                record.get(name) for name in ("dataset", "provider", "zoom", "resource")
            )
            versions = {
                (value["sha256"], value["bytes"]) for value in record["versions"]
            }
            previous = self.versions.get(key, set())
            merged = previous | versions
            self.mixed_keys += len(previous) <= 1 < len(merged)
            self.versions[key] = merged
        self.completed_samples += tile.receipt["statistics"]["plannedSamples"]
        self.valid_samples += tile.receipt["statistics"]["validSamples"]

    def source_identity(self):
        return {
            "status": "observed-mixed"
            if self.mixed_keys
            else "observed-compatible"
            if self.versions
            else "unavailable",
            "observedKeys": len(self.versions),
            "mixedKeys": self.mixed_keys,
            "batchesWithIncompleteIdentity": self.incomplete_sources,
            "scope": "conservative-batch",
            "perTileEqualitySupported": False,
            "limitation": "Observed source metadata is reported without a production audit; explicit offline readers verify retained evidence.",
        }


def _source_identity(tiles):
    state = ReceiptState()
    for tile in tiles:
        state.observe(tile)
    return state.source_identity()
