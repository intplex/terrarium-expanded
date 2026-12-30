"""Source-byte fingerprints for producer attribution and resumable previews."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

from visualtest.runtime.files import (
    digest,
)


def code_identity(
    project: Path, excluded: Path | None = None, *, production_only=False
) -> dict:
    """Identify actual source bytes, including local changes and untracked code."""
    prefix = ["git", "-c", f"safe.directory={project.as_posix()}", "-C", str(project)]
    try:

        def included(name):
            if not production_only:
                return True
            if name.startswith("scripts/visualtest/"):
                relative = name.removeprefix("scripts/visualtest/")
                return not relative.startswith("tests/") and Path(name).suffix in {
                    ".py",
                    ".json",
                    ".ps1",
                    ".js",
                    ".css",
                    ".java",
                    ".groovy",
                    ".gradle",
                }
            return (
                name.startswith(
                    (
                        "common/src/main/",
                        "common/src/preview/",
                        "common/gradle/",
                        "buildSrc/",
                        "datapacks/",
                        "gradle/",
                    )
                )
                or name
                in (
                    "pyproject.toml",
                    "fabric/src/gametest/resources/scenario.schema.json",
                    "gradlew",
                    "gradlew.bat",
                )
                or name.endswith(
                    (
                        "build.gradle",
                        "settings.gradle",
                        "gradle.properties",
                        "gradle.lockfile",
                        "gradle-wrapper.jar",
                    )
                )
            )

        def git(arguments):
            return subprocess.run(
                prefix + arguments,
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            ).stdout

        commit = git(["rev-parse", "HEAD"]).decode("ascii").strip()
        paths = sorted(
            set(
                git(
                    ["ls-files", "-z", "--cached", "--others", "--exclude-standard"]
                ).split(b"\0")
            )
            - {b""}
        )
        content = hashlib.sha256()
        files = 0
        for raw in paths:
            name = raw.decode("utf-8", errors="strict")
            if not included(name):
                continue
            path = project / name
            if excluded is not None and path.resolve().is_relative_to(excluded):
                continue
            content.update(raw + b"\0")
            if path.is_file() and not path.is_symlink():
                content.update(bytes.fromhex(digest(path)))
                files += 1
            else:
                content.update(b"unavailable\0")
        untracked = git(["ls-files", "-z", "--others", "--exclude-standard"]).split(
            b"\0"
        )
        dirty = any(
            raw and included(raw.decode("utf-8"))
            for raw in git(["diff", "--name-only", "HEAD", "-z"]).split(b"\0")
        ) or any(
            raw
            and included(raw.decode("utf-8"))
            and (
                excluded is None
                or not (project / raw.decode("utf-8"))
                .resolve()
                .is_relative_to(excluded)
            )
            for raw in untracked
        )
        return {
            "status": "complete",
            "commit": commit,
            "dirty": dirty,
            "sourceTreeSha256": content.hexdigest(),
            "filesHashed": files,
            "policy": "git tracked and nonignored untracked paths, sorted UTF-8 path plus SHA-256 of actual file bytes",
            **(
                {
                    "scope": "preview-production-v2",
                    "scopePolicy": "Production/common preview sources, datapacks, visualtest executables, Gradle configuration and wrapper; excludes docs and test fixtures",
                }
                if production_only
                else {}
            ),
        }
    except (OSError, subprocess.CalledProcessError, UnicodeError) as error:
        return {"status": "unavailable", "reason": str(error)}
