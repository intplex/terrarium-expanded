# Workflow for terrain investigations

Read the [usage guide](README.md), then select [previews](previews.md),
[Squaremap surveys](surveys.md) or [Minecraft verification](verification.md)
according to the evidence needed. The public entry point is
`python scripts/visualtest/cli.py`; use its help rather than private filenames.

1. **Establish inputs and support.** Preserve current work and inspect
   `gradle.properties` plus `cli.py status` before runtime work. Record seed,
   Earth zoom, complete preset, runtime/packs and exact bounds. Unknown historical
   inputs stay unknown; HUD coordinates need known zoom for geographic conversion.
   Disabled/unsupported backends have not passed. Never change versions to
   manufacture support.
2. **Start with a bounded preview.** Use production model maps to find coordinates
   without running Minecraft. For a large area, freeze a regional grid, inspect
   its cost, measure one tile and resume only an explicit tile budget. Coarse
   samples and pending holes remain gaps. Use actual Squaremap surveys when the
   question needs generated surface appearance. Inspect existing overview/native
   layer PNGs or bounded retained-data figures directly, recording bounds and
   scale. For an arbitrary rectangle, use [`image`](previews.md#region-images)
   with `--block-bounds` or `--bounds`, then open the paths in the JSON
   `images` object directly. Check `coverage`, `samplePercent` and the clipped
   `blockBounds` before interpreting colors. A numeric-only preview works too.
   Reserve browser automation for viewer loading, navigation or zoom issues.
   Initial in-game screenshots are opt-in.
3. **Measure before interpreting.** Query exact retained coordinates with `inspect`;
   rank leads with their eligible sample/pair denominators. Refine coarse locations
   before selecting probes. Separate source metres, refined terrain, mapped water,
   actual blocks, camera views and fluid epochs. Read source support, identity and
   parent outcomes alongside values. A mapped cliff or water band alone is no
   geographic or hydraulic proof.
4. **Verify only the remaining question.** Select explicit small bounds and probes
   from the retained preview. Caves establish bounded geometry; aquifers compare
   two worlds; water placement observes one snapshot; timed fluids compare endpoints.
   Structure density needs actual deduplicated starts and edge censoring. Preserve
   source/control uncertainty. A screenshot requires a stated need or user request;
   choose a measured target in an active live world and inspect its completed PNG
   and receipt. See [world/camera usage](worlds.md).
5. **Evaluate declared checks.** Use reviewed scene-specific metrics and minimum
   support. Missing/unsupported data cannot pass. `compare --require-controlled`
   and strict `parity` preserve incomplete attribution as nonzero outcomes.
   Distinguish observations, hypotheses, checks and historical reproduction.
6. **Finish and retain.** Close active owners normally and verify both producer
   and launcher success. Export closed diagnostic runtimes when saves/raw evidence
   are needed; compact bundles state their omissions. Keep investigations under
   `documentation/visualtest/evidence/<investigation>/`, including failed attempts,
   original IDs/hashes and external reference bytes. Report findings, coordinates,
   settings, denominators, controls, relevant maps and remaining limits. Never
   turn a partial/unsupported run into a pass.

Use the repository `.venv` and maintained [checks](architecture.md#compatibility-and-checks)
when changing the framework. Preserve player saves and prior evidence. Independent
outputs need fresh directories; explicit resume preserves immutable attempts.
Do not accept the EULA, approve baselines, publish evidence or message others
without authorization. Operation deadlines never answer a pending user question:
follow the user's non-expiring clarification/approval rules.
