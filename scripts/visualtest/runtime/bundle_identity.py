"""Portable identities for recorded runtime bytes and enabled player packs."""

from __future__ import annotations

import re


def runtime_identity(entries):
    """Compare bytes, preserving only verified generated-container normalization."""
    if not isinstance(entries, list) or not entries:
        return None
    normalized, identifiers = [], set()
    for entry in entries:
        if (
            not isinstance(entry, dict)
            or entry.get("runtime_bytes_available") is not True
        ):
            return None
        identifier, version = entry.get("canonical_id"), entry.get("version")
        if (
            not isinstance(identifier, str)
            or not identifier
            or identifier in identifiers
            or not isinstance(version, str)
            or not version
        ):
            return None
        identifiers.add(identifier)
        result = {
            "canonical_id": identifier,
            "version": version,
            "origin_kind": entry.get("origin_kind"),
            "runtime_bytes_available": True,
        }
        if identifier == "terrarium-common-development":
            digest, algorithm = (
                entry.get("code_resources_sha256"),
                entry.get("code_resources_hash_algorithm"),
            )
            if (
                not isinstance(digest, str)
                or not re.fullmatch(r"[0-9a-f]{64}", digest)
                or not isinstance(algorithm, str)
                or not algorithm.startswith("terrarium-code-resources-sha256-v1:")
                or not entry.get("normalization_reason")
            ):
                return None
            result.update(
                code_resources_sha256=digest, code_resources_hash_algorithm=algorithm
            )
        else:
            for key in ("original_artifacts", "runtime_roots"):
                artifacts = entry.get(key)
                if (
                    not isinstance(artifacts, list)
                    or key == "runtime_roots"
                    and not artifacts
                ):
                    return None
                result[key] = []
                for artifact in artifacts:
                    if (
                        not isinstance(artifact, dict)
                        or not isinstance(artifact.get("sha256"), str)
                        or not re.fullmatch(r"[0-9a-f]{64}", artifact["sha256"])
                    ):
                        return None
                    # Installation/temp paths describe provenance, not content.
                    # Retain artifact/root order, kinds, algorithms and sizes.
                    result[key].append(
                        {k: value for k, value in artifact.items() if k != "path"}
                    )
        normalized.append(result)
    # Loader-generated raw IDs may sort differently between launches.
    return sorted(normalized, key=lambda entry: entry["canonical_id"])


def player_pack_identity(configuration, *, source_bytes=False):
    """Keep priority and bytes, using source hashes for relocated survey presets."""
    if not isinstance(configuration, dict):
        return None
    packs = configuration.get("packs")
    if not isinstance(packs, list):
        return None
    normalized, identifiers = [], set()
    digest_key = "source_sha256" if source_bytes else "sha256"
    for pack in packs:
        if not isinstance(pack, dict):
            return None
        identifier, digest = pack.get("enabled_id"), pack.get(digest_key)
        if (
            not isinstance(identifier, str)
            or not identifier
            or identifier in identifiers
            or not isinstance(digest, str)
            or not re.fullmatch(r"[0-9a-f]{64}", digest)
        ):
            return None
        identifiers.add(identifier)
        normalized.append({"enabled_id": identifier, digest_key: digest})
    return normalized
