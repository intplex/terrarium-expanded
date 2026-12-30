"""Aggregate small owner summaries without retaining any regional column array."""

import copy


def combine_counts(target, incoming):
    for key, value in incoming.items():
        if isinstance(value, dict):
            combine_counts(target.setdefault(key, {}), value)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            target[key] = target.get(key, 0) + value
        elif isinstance(value, str):
            target.setdefault(key, value)


def layer_coverage(owners, name, planned):
    result = {}
    for owner in owners:
        combine_counts(result, owner.get(name, {}))
    result["plannedSamples"] = planned
    result.setdefault("validSamples", 0)
    result["missingSamples"] = (
        planned - result["validSamples"] - result.get("inapplicableSamples", 0)
    )
    return result


def biome_legend(legend, owners, planned):
    result = copy.deepcopy(legend)
    counts = {}
    for owner in owners:
        for swatch in owner.get("biomeSwatches", []):
            target = counts.setdefault(swatch["id"], dict(swatch, samples=0))
            target["samples"] += swatch["samples"]
    result["swatches"] = [
        dict(value, fractionOfPlannedSamples=value["samples"] / planned)
        for _, value in sorted(counts.items())
    ]
    return result
