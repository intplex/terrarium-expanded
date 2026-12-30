"""Publish retained parity summaries and local evidence links."""

from __future__ import annotations

from visualtest.previews.bundle import (
    filesystem_path,
)
from visualtest.runtime.publication import atomic_json

from .schema import _encoded


def _report(output, summary):
    model = summary.get("model", {})
    reasons = summary.get("identity", {}).get("reasons", [])
    lines = [
        f"Preview parity: {summary['status']} (exit {summary['exitCode']})",
        "",
        f"Matched {model.get('matched', 0)} / {summary.get('support', {}).get('plannedSamples', 0)} retained points; "
        f"missing {model.get('missing', 0)}, degraded {model.get('degraded', 0)}, differing {model.get('mismatched', 0)}.",
        "",
        "Model equality and generated-block placement are independent outcomes. Differences are reference minus preview; placement differences are actual blocks minus reference.",
        "",
    ]
    if summary.get("error"):
        lines += [summary["error"], ""]
    if reasons:
        lines += [
            "Input identity:",
            *[
                "- " + (reason if isinstance(reason, str) else _encoded(reason))
                for reason in reasons
            ],
            "",
        ]
    lines += [
        "See parity.json for support and per-field counts, observations.jsonl.gz for every retained point, and mismatches.jsonl.gz for both differing values.",
        "Production references are a post-generation sampling replay. They do not reconstruct all original generation decisions.",
    ]
    filesystem_path(output / "report.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    atomic_json(output / "parity.json", summary)
