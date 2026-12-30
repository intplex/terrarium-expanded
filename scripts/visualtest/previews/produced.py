"""Read completed Java metadata for presentation; explicit readers audit evidence."""

from pathlib import PurePosixPath

from visualtest.previews.bundle import read_json

from .numeric import cached_tile


def local_path(root, relative):
    """Keep producer references beneath their bundle without opening payloads."""
    if (
        not isinstance(relative, str)
        or not relative
        or "\\" in relative
        or ":" in relative
    ):
        raise ValueError("Producer paths must be relative POSIX paths")
    path = PurePosixPath(relative)
    if path.is_absolute() or any(
        part in ("", ".", "..") for part in relative.split("/")
    ):
        raise ValueError("Producer path escapes its bundle")
    return root.joinpath(*path.parts)


def load_produced_tile(root, result=None, *, timing=None):
    """Trust the Java completion boundary, reading no numeric plane bytes.

    The worker atomically publishes worker-result.json after its inputs and tile.
    Parsing metadata here prepares rendering; it does not certify its contents.
    """
    result = read_json(root / "worker-result.json") if result is None else result
    if result.get("status") != "complete":
        raise ValueError(
            f"Preview worker did not complete: {result.get('error', result.get('status'))}"
        )
    receipt = read_json(local_path(root, result["tile"]["path"]))
    for metadata in receipt["fields"].values():
        local_path(root, metadata["path"])
    settings = read_json(
        local_path(root, result["inputs"]["effectiveSettings"]["path"])
    )["settings"]
    quality = None
    if receipt.get("sourceQuality"):
        quality = read_json(local_path(root, receipt["sourceQuality"]["path"]))
        quality["generationInventory"] = read_json(
            local_path(root, quality["inventory"]["generation"]["path"]),
            max_bytes=16 * 1024**2,
        )
        if quality.get("provenance"):
            quality["provenanceReference"] = quality["provenance"]
            quality["provenance"] = read_json(
                local_path(root, quality["provenance"]["path"]), max_bytes=32 * 1024**2
            )
    return result, cached_tile(root, receipt, settings, quality, timing)
