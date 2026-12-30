"""Native process arguments, JDK selection and Gradle failure propagation."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
from pathlib import Path

from . import paths
from .errors import CommandError


def execute(command: list[str], env: dict[str, str] | None = None) -> int:
    if "org.gradle.wrapper.GradleWrapperMain" in command:
        from visualtest.runtime.console import run_gradle

        return run_gradle(command, cwd=paths.PROJECT_ROOT, env=env)
    return subprocess.run(
        command, cwd=paths.PROJECT_ROOT, env=env, check=False
    ).returncode


def powershell(script: str, arguments: list[str]) -> int:
    executable = shutil.which("pwsh")
    if not executable:
        raise CommandError("PowerShell 7 (pwsh) is required for this command.")
    return execute(
        [executable, "-NoProfile", "-File", str(paths.SCRIPT_ROOT / script), *arguments]
    )


def java_major(home: Path) -> int | None:
    release = home / "release"
    if not release.is_file():
        return None
    for line in release.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("JAVA_VERSION="):
            major = line.partition("=")[2].strip('"').partition(".")[0]
            return int(major) if major.isdecimal() else None
    return None


def java_launcher(args: argparse.Namespace) -> tuple[str, dict[str, str]]:
    """Respect an explicit JDK; fall back from an old inherited JDK to PATH."""
    env = os.environ.copy()
    home = args.java_home or (Path(env["JAVA_HOME"]) if env.get("JAVA_HOME") else None)
    if home:
        executable = home / "bin" / ("java.exe" if os.name == "nt" else "java")
        major = java_major(home)
        if executable.is_file() and (major is None or major >= 21):
            env["JAVA_HOME"] = str(home)
            return str(executable), env
        if args.java_home:
            raise CommandError(
                f"--java-home must select an existing Java 21+ JDK: {home}"
            )
    executable = shutil.which("java")
    if not executable:
        raise CommandError(
            "Java 21+ was not found. Supply --java-home or set JAVA_HOME."
        )
    major = java_major(Path(executable).resolve().parent.parent)
    if major is not None and major < 21:
        raise CommandError("Java on PATH is older than 21. Supply --java-home.")
    env.pop("JAVA_HOME", None)
    return executable, env


def gradle(
    args: argparse.Namespace, tasks: list[str], properties: dict[str, str] | None = None
) -> int:
    executable, env = java_launcher(args)
    env["VISUALTEST_OUTPUT_LEVEL"] = args.output_level
    # Invoke the wrapper main so Windows shell metacharacters remain literal.
    command = [
        executable,
        "-classpath",
        str(paths.PROJECT_ROOT / "gradle/wrapper/gradle-wrapper.jar"),
        "org.gradle.wrapper.GradleWrapperMain",
        "--console=plain",
        "--no-problems-report",
    ]
    if args.gradle_user_home:
        command.extend(["-g", str(args.gradle_user_home)])
    if args.offline:
        command.append("--offline")
    if args.output_level == "debug":
        command.extend(["--info", "--stacktrace"])
    command.extend(tasks)
    settings = dict(properties or {})
    if getattr(args, "visual_tests", None) is not None:
        settings["visualTests"] = args.visual_tests
    command.extend(f"-P{key}={value}" for key, value in settings.items())
    return execute(command, env)
