"""Verified intervals operations for aquifer behavior."""

from __future__ import annotations

from .identity import compare_identities, effective_mode
from .policy import METRICS, POLICY_VERSION, RELATIONS
from .reader import _state, decode_observation


def _metrics(state):
    fluid = state["fluidId"]
    water = fluid in ("minecraft:water", "minecraft:flowing_water")
    lava = fluid in ("minecraft:lava", "minecraft:flowing_lava")
    wet, source = fluid is not None, state["source"]
    return dict(
        dry=not wet,
        wet=wet,
        water=water,
        lava=lava,
        otherFluid=wet and not water and not lava,
        waterlogged=state["waterlogged"],
        flowing=wet and not source,
        source=source,
        waterSource=water and source,
        waterFlowing=water and not source,
        lavaSource=lava and source,
        lavaFlowing=lava and not source,
    )


def _empty_counts():
    return {metric: 0 for metric in METRICS}


def validate_pair(primary, control, primary_identity, control_identity):
    """Check matching observation geometry and audit configured effective modes."""
    decode_observation(primary)
    decode_observation(control)
    if any(
        primary[k] != control[k]
        for k in ("blockBounds", "minY", "maxYExclusive", "haloChunks")
    ):
        raise ValueError("Paired aquifer observation bounds, height or halo differ")
    if (primary["effectiveMode"] == "off") == (control["effectiveMode"] == "off"):
        raise ValueError(
            "Aquifer observations require one enabled and one disabled mode"
        )
    enabled, disabled = (
        (control, primary) if primary["effectiveMode"] == "off" else (primary, control)
    )
    identity = compare_identities(primary_identity or {}, control_identity or {})
    for label, doc, supplied in (
        ("primary", primary, primary_identity),
        ("control", control, control_identity),
    ):
        try:
            matches = supplied is not None and doc["effectiveMode"] == effective_mode(
                supplied["preset"]
            )
        except (ValueError, KeyError, TypeError):
            matches = False
        if not matches:
            identity["comparisons"].append(
                dict(
                    field=label + ".effectiveMode",
                    status="mismatched",
                    reason="Capture mode differs from decoded preset or preset unavailable",
                )
            )
            identity.update(controlled=False, status="mismatched")
    return enabled, disabled, identity


def compare_observations(
    primary, control, *, primary_identity=None, control_identity=None
):
    """Join exact span boundaries; gaps and missing beds are excluded explicitly."""
    enabled, disabled, identity = validate_pair(
        primary, control, primary_identity, control_identity
    )
    lo, hi = primary["minY"], primary["maxYExclusive"]
    b = primary["blockBounds"]
    ecolumns = {(c["x"], c["z"]): c for c in enabled["columns"]}
    dcolumns = {(c["x"], c["z"]): c for c in disabled["columns"]}
    totals = {mode: _empty_counts() for mode in ("enabled", "disabled", "delta")}
    relations = {
        relation: {mode: _empty_counts() for mode in totals} for relation in RELATIONS
    }
    palette, states = [], {}

    def code(state):
        key = tuple(state.items())
        if key not in states:
            states[key] = len(palette)
            palette.append(state)
        return states[key]

    changed, columns, excluded = [], [], []
    transitions, changed_cells, unchanged_wet, valid = {}, 0, 0, 0
    relation_transitions = {relation: {} for relation in RELATIONS}
    for z in range(b["minZ"], b["maxZExclusive"]):
        for x in range(b["minX"], b["maxXExclusive"]):
            ec, dc = ecolumns.get((x, z)), dcolumns.get((x, z))
            reason = "missing-column" if ec is None or dc is None else None
            bed = None if ec is None else ec.get("effectiveSolidTopY")
            if (
                ec is not None
                and dc is not None
                and (bed is None or dc.get("effectiveSolidTopY") is None)
            ):
                reason = "missing-modeled-bed"
            if not reason and dc is not None and bed != dc["effectiveSolidTopY"]:
                reason = "different-modeled-bed"
            if reason:
                excluded.append(
                    dict(
                        x=x,
                        z=z,
                        minY=lo,
                        maxYExclusive=hi,
                        cells=hi - lo,
                        reason=reason,
                    )
                )
                continue
            assert ec is not None and dc is not None and bed is not None
            cuts = {lo, hi}
            for column in (ec, dc):
                for span in column["intervals"]:
                    cuts.update((span["minY"], span["maxYExclusive"]))
            cuts.update(y for y in (bed, bed + 1) if lo < y < hi)
            eruns, druns, ei, di = ec["intervals"], dc["intervals"], 0, 0
            col_totals = {mode: _empty_counts() for mode in totals}
            col_changed, col_wet, col_valid, spans = 0, 0, 0, []
            boundaries = sorted(cuts)
            for start, end in zip(boundaries, boundaries[1:]):
                while ei < len(eruns) and eruns[ei]["maxYExclusive"] <= start:
                    ei += 1
                while di < len(druns) and druns[di]["maxYExclusive"] <= start:
                    di += 1
                es = (
                    _state(eruns[ei])
                    if ei < len(eruns) and eruns[ei]["minY"] <= start
                    else None
                )
                ds = (
                    _state(druns[di])
                    if di < len(druns) and druns[di]["minY"] <= start
                    else None
                )
                length = end - start
                if es is None or ds is None:
                    excluded.append(
                        dict(
                            x=x,
                            z=z,
                            minY=start,
                            maxYExclusive=end,
                            cells=length,
                            reason="missing-interval",
                        )
                    )
                    continue
                relation = "below" if end <= bed else "above" if start > bed else "at"
                valid += length
                col_valid += length
                em, dm = _metrics(es), _metrics(ds)
                for metric in METRICS:
                    amounts = dict(
                        enabled=int(em[metric]),
                        disabled=int(dm[metric]),
                        delta=int(em[metric]) - int(dm[metric]),
                    )
                    for mode, amount in amounts.items():
                        count = amount * length
                        totals[mode][metric] += count
                        col_totals[mode][metric] += count
                        relations[relation][mode][metric] += count
                dcode, ecode = code(ds), code(es)
                transition = f"{dcode}->{ecode}"
                transitions[transition] = transitions.get(transition, 0) + length
                relation_transitions[relation][transition] = (
                    relation_transitions[relation].get(transition, 0) + length
                )
                if es != ds:
                    changed_cells += length
                    col_changed += length
                    spans.append([start, end, dcode, ecode, relation])
                elif es["fluidId"] is not None:
                    unchanged_wet += length
                    col_wet += length
            if spans:
                changed.append(dict(x=x, z=z, intervals=spans))
            columns.append(
                dict(
                    x=x,
                    z=z,
                    effectiveSolidTopY=bed,
                    validCells=col_valid,
                    excludedCells=hi - lo - col_valid,
                    changedFluidCells=col_changed,
                    unchangedWetCells=col_wet,
                    delta=col_totals["delta"],
                    enabled=col_totals["enabled"],
                    disabled=col_totals["disabled"],
                )
            )
    expected_cells = primary["voxelCount"]
    excluded_cells = sum(c["cells"] for c in excluded)
    if valid + excluded_cells != expected_cells or sum(transitions.values()) != valid:
        raise ValueError("Aquifer interval accounting failed")
    return dict(
        policyVersion=POLICY_VERSION,
        status="complete" if identity["controlled"] and not excluded else "partial",
        outcome=(
            "uncontrolled-observation"
            if not identity["controlled"]
            else (
                "controlled-partial-observation"
                if excluded
                else (
                    "controlled-difference" if changed_cells else "controlled-no-change"
                )
            )
        ),
        direction="enabled-minus-disabled",
        controlled=identity["controlled"],
        comparisons=identity,
        modes=dict(
            primary=primary["effectiveMode"],
            control=control["effectiveMode"],
            enabled=enabled["effectiveMode"],
            disabled="off",
        ),
        counts=dict(
            valid=valid,
            excluded=excluded_cells,
            total=expected_cells,
            denominator="block cells in the requested full-height rectangle",
            changed=changed_cells,
            unchanged=valid - changed_cells,
            unchangedWet=unchanged_wet,
            changedColumns=len(changed),
            totals=totals,
            byModeledBed=relations,
        ),
        excluded=excluded,
        transitionCounts=transitions,
        transitionCountsByModeledBed=relation_transitions,
        palette=palette,
        changedIntervals=changed,
        columns=columns,
        blockBounds=b,
        minY=lo,
        maxYExclusive=hi,
        timing=dict(
            primary=dict(
                tick=primary["tick"],
                gameTime=primary["gameTime"],
                observation=primary.get("timing", {}),
            ),
            control=dict(
                tick=control["tick"],
                gameTime=control["gameTime"],
                observation=control.get("timing", {}),
            ),
            uncertainty="The common post-FULL phase precedes optional extra probe ticks. Server ticks, game time and inhabited time do not establish individual chunk fluid ticking ages or equal generation histories.",
        ),
        interpretation="Aquifers OFF can retain ocean repair, inland submersion and subsequent flow. An unchanged wet cell is observed persistence, not attribution to a generation stage.",
    )
