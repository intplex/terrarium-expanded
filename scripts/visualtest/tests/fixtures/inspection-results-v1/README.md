# Inspection result fixture contract v1

These synthetic records exercise offline readers for the proposed parity and
verification producers. They do not certify producer interoperability or contain
observations from a generated Minecraft world. Plans 12 and 19 must retain their
own integration acceptance before claiming support.

`verification/verification.json` uses `kind: terrain-verification` (the reader
also accepts `verification`); `parity/parity.json` uses `kind: preview-parity`.
Both require `schemaVersion: 1`, a stable string `id`, explicit producer `status`,
a half-open `blockBounds` of at most 512 blocks per axis, and a `parent` object
with `id`, `kind` and `indexSha256`. Optional seed values remain decimal strings.
Parent hashes identify recorded inputs; this adapter does not reopen parent
bundles or manufacture a strict input-equality conclusion.

Verification inventories every world in `worlds` with a unique `id` and retains
its outcomes. `probes` maps a probe ID to `status` and an optional hash-pinned
`result` reference under the bundle root. An unrequested probe cannot contain a
result. The requested result has kind `terrain-probe-result`, its own ID, matching
`probe` and `status`, `fields` metadata and `observations`. Without `--probe`,
the reader summarizes the parent and does not silently choose a probe.

Parity stores `fields` and `observations` directly in its entry point. Its
classification and independent component outcomes remain visible. A parity
result does not accept a verification probe selector.

`fields` declares at most 32 names with explicit `units`. Each observation has
exact integer `x`/`z` inside the declared bounds, a `worldId`, an evidence `phase`,
its `clock`, `recordType`, scalar `values`, optional type-specific `details` and
1–16 `{path, sha256}` evidence references. Referenced bytes must exist beneath
the result root and match their hashes. Duplicate coordinates are rejected.
Missing coordinates return an unobserved cell with `sampled: null`.

| Probe | Required record type |
| --- | --- |
| `water-placement` | `water-placement` |
| `caves` | `cave-path` |
| `structures` | `structure-start` |
| `fluid-updates` | `fluid-interval` |
| `aquifers` | `aquifer-observation` |
| `vegetation` | `vegetation-observation` |
| Parity observations | `model-parity` or `placement-difference` |

Ordinary records require `{tick, gameTime}`. Fluid intervals require
`{startTick, endTick, startGameTime, endGameTime}`, increasing ticks and
nondecreasing game time. Every clock entry is a nonnegative signed 64-bit
integer. Details preserve the supporting record's type; the reader does not
turn a cave path into a fluid interval or validate a physical interpretation.

The verification fixture deliberately retains a failed shutdown alongside
successful measurements. The parity fixture deliberately retains a numeric
mismatch with descriptive source attribution. Neither parent outcome is erased
by a successful offline query.
