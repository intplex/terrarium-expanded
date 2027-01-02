# Java quality checks

The Gradle build pins and downloads all Java quality tools. Use the repository's
Gradle wrapper and JDK **21 or newer**; CI uses Java 21. No global formatter or
linter installation is needed.

| Tool | Pinned version | Purpose |
| --- | --- | --- |
| Spotless with Google Java Format | 8.12.0 / 2.0.0 | Formats Java with AOSP settings: four-space indentation, eight-space continuations and a 100-column target. |
| Checkstyle | 14.6.0 | Enforces a small set of Google-aligned source conventions beyond formatting. |
| Error Prone | Gradle plugin 5.2.0 / core 2.54.0 | Checks Java compilation for common programming mistakes. |

## Before committing

From the repository root, apply formatting and run the Java quality checks:

```sh
./gradlew spotlessApply
./gradlew javaQuality
```

On Windows PowerShell, use `./gradlew.bat` with the same task names.

`spotlessApply` updates Java source files in place. Review and commit its changes
with your code. `spotlessCheck` checks formatting without modifying files.

`javaQuality` checks formatting and Checkstyle and compiles the Java source sets
with Error Prone. Spotless covers Java files under `common/src/`, `fabric/src/`,
`neoforge/src/` and `scripts/visualtest/java/`, including dormant source fixtures.
Checkstyle and Error Prone cover the projects' enabled source sets, including test
and development sources. These checks compile code; they do not launch Minecraft,
create worlds or execute tests. Disabled optional source sets remain disabled
according to the branch's existing compatibility policy.

The normal `./gradlew check` task includes Java quality checks alongside the
project's existing verification tasks. Run it when validating a complete change.
To focus on one project, use tasks such as
`./gradlew spotlessCheck :common:checkstyleMain :common:compileJava`.

All checked Java files must pass; there is no changed-file baseline or formatting
ratchet. Generated build output and downloaded dependencies are outside the
formatter's source targets.

## Style and diagnostics

Spotless owns whitespace, wrapping and import layout through Google Java Format.
Its AOSP settings preserve the project's four-space indentation convention.
Checkstyle uses the shared [minimal ruleset](../config/checkstyle/checkstyle.xml).
It rejects wildcard, redundant and unused imports and empty statements, and
requires conventional modifier order and curly braces on control flow, including
`if`, `else` and loops. The ruleset leaves layout to Spotless and does not require
additional Javadoc comments.
Checkstyle reports are written under each project's
`build/reports/checkstyle/` directory.

Error Prone diagnostics appear in compiler output with their check names. Its
default error-level checks fail compilation; warnings remain visible without
being promoted to errors. Fix the underlying issue when possible. Use a narrowly
scoped `@SuppressWarnings` with the specific check name and an explanation only
when the flagged behavior is intentional; avoid broad suppressions or disabling
checks to clear the build.

The [Java quality workflow](../.github/workflows/java-quality.yml) runs
`javaQuality` on Java source and tooling changes. It uses the branch's existing
Minecraft dependencies and does not override visual-test compatibility guards.

## Updating the tools

Keep tool versions pinned in the Gradle configuration. Update Spotless and Google
Java Format together when their integration requires it, then run `spotlessApply`
and review formatting changes. Check that Checkstyle and Error Prone still run on
the project's Java baseline before updating their versions.

When carrying the tooling to another Minecraft branch, cherry-pick the tooling
commit first, then apply formatting and resolve that branch's lint diagnostics
in a separate cleanup commit. This keeps branch-specific source changes out of
the tooling installation.
