"""Resumable metadata collection from Java's durable completion receipts."""

from visualtest.previews.bundle import read_json
from visualtest.previews.controller import _reference
from visualtest.previews.produced import load_produced_tile, local_path
from visualtest.runtime.timing import Timings

from .publication import _publish
from .receipts import ReceiptState
from .rendering import _render


def selected_ids(planned, tile_ids):
    if tile_ids is not None and (
        not tile_ids
        or len(set(tile_ids)) != len(tile_ids)
        or any(value not in planned for value in tile_ids)
    ):
        raise ValueError("Select distinct planned tile IDs")
    return tuple(planned if tile_ids is None else tile_ids)


class RegionalSession:
    def __init__(self, output, plan, timing=None, index=None):
        self.output, self.plan = output, plan
        self.timing = timing or Timings()
        self.planned = {tile["id"]: tile for tile in plan["tiles"]}
        self.index = (
            index
            if index is not None
            else read_json(output / "preview.json", max_bytes=16 * 1024**2)
        )
        if self.index.get("id") != plan["id"]:
            raise ValueError("Regional index belongs to another frozen plan")
        self.records, self.verified, self.state = [], {}, ReceiptState()
        self.outcomes = dict(self.index["tileOutcomes"])
        for record in self.index["tiles"]:
            root = local_path(output, record["request"]["path"]).parent
            _, tile = load_produced_tile(root, timing=self.timing)
            self.state.observe(tile)
            self.records.append(record)
            self.verified[record["id"]] = tile

    def accept(self, tile_id, path, result=None):
        """Load each completion once; Java owns model and evidence correctness."""
        if tile_id in self.verified:
            return
        with self.timing.phase("metadataIngestion", overlaps="launcher"):
            _, tile = load_produced_tile(path.parent, result, timing=self.timing)
            record = dict(
                id=tile_id,
                request=_reference(self.output, path),
                workerResult=_reference(
                    self.output, path.parent / "worker-result.json"
                ),
            )
            self.state.observe(tile)
            self.records.append(record)
            self.verified[tile_id] = tile

    def select(self, max_tiles, tile_ids, retry_failed, retry_interrupted):
        selected = []
        for tile_id in selected_ids(self.planned, tile_ids):
            if tile_id in self.verified:
                continue
            prior = None
            for path in sorted(
                (self.output / "tiles" / tile_id).glob("attempt-*/request.json")
            ):
                if path.is_symlink() or path.parent.is_symlink():
                    raise ValueError("Redirected regional attempt")
                receipt = path.parent / "worker-result.json"
                result = read_json(receipt) if receipt.exists() else None
                if result is not None and result.get("status") == "complete":
                    if tile_id in self.verified:
                        raise ValueError(
                            "Multiple completed attempts for one regional tile"
                        )
                    self.accept(tile_id, path, result)
                else:
                    status_path = path.parent / "status.json"
                    status = (
                        read_json(status_path).get("status")
                        if status_path.exists()
                        else None
                    )
                    prior = (
                        "failed"
                        if result is not None or status == "failed"
                        else None
                        if status == "pending"
                        else "interrupted"
                    )
            if tile_id in self.verified:
                continue
            if prior:
                self.outcomes[tile_id] = prior
                allowed = retry_failed if prior == "failed" else retry_interrupted
                if not allowed:
                    raise ValueError(
                        f"{tile_id} has a retained {prior} attempt; use --retry-{prior} explicitly"
                    )
            if len(selected) < max_tiles:
                selected.append(self.planned[tile_id])
        return selected

    def publish(self, metrics=None, *, render=False):
        previous_layers = self.index.get("layers", {})
        if render:
            try:
                self.index = _render(
                    self.output,
                    self.plan,
                    self.records,
                    self.verified,
                    self.outcomes,
                    metrics,
                    previous_layers,
                    state=self.state,
                    timing=self.timing,
                )
                return
            except BaseException:
                self.publish(metrics, render=False)
                raise
        with self.timing.phase("publication"):
            self.index = _publish(
                self.output,
                self.plan,
                self.records,
                self.verified,
                self.outcomes,
                metrics=metrics,
                state=self.state,
                timings=self.timing.snapshot(),
            )
