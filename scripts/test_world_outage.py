#!/usr/bin/env python3
"""Reproduce the pre-fix crash, then verify outage survival and same-save reload.

Requires Java 21+ and the project's Gradle dependencies already cached. All worlds,
tile data, and logs live under <loader>/build/world-outage-tests/<unique run>/.
"""

import argparse
import json
import os
import signal
import subprocess
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUARDS = {
    "ChunkAccessMixin",
    "ChunkMapMixin",
    "GenerationChunkHolderMixin",
    "ChunkGenerationTaskMixin",
    "ServerChunkCacheMixin",
    "MinecraftServerMixin",
}


def prepare(directory):
    directory.mkdir(parents=True)
    (directory / "config").mkdir()
    (directory / "config/terrarium-expanded.properties").write_text(
        "inland_water.enabled=false\n"
    )
    (directory / "eula.txt").write_text("eula=true\n")
    flat = {
        "biome": "minecraft:plains",
        "layers": [
            {"block": "minecraft:bedrock", "height": 1},
            {"block": "minecraft:dirt", "height": 2},
            {"block": "minecraft:grass_block", "height": 1},
        ],
        "features": False,
        "lakes": False,
        "structure_overrides": [],
    }
    (directory / "server.properties").write_text(
        "level-name=test-world\nlevel-type=minecraft:flat\nlevel-seed=7123456\n"
        "generator-settings=" + json.dumps(flat, separators=(",", ":")) + "\n"
        "online-mode=false\nserver-ip=127.0.0.1\nserver-port=0\n"
        "enable-query=false\nenable-rcon=false\nview-distance=2\nsimulation-distance=2\n"
        "generate-structures=false\nspawn-animals=false\nspawn-monsters=false\nspawn-npcs=false\n"
        "max-tick-time=30000\nallow-nether=false\nsync-chunk-writes=true\n"
    )


def gradle(command, arguments, logfile):
    print(f"Running {' '.join(arguments)}\n  log: {logfile}", flush=True)
    with logfile.open("w", encoding="utf-8") as output:
        with subprocess.Popen(
            command + arguments,
            cwd=ROOT,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=os.name != "nt",
        ) as process:
            try:
                code = process.wait(timeout=300)
            except subprocess.TimeoutExpired:
                # Each invocation owns a single-use Gradle daemon and its server
                # JVM, so terminate only that invocation's process tree.
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                        stdout=output,
                        stderr=subprocess.STDOUT,
                        check=False,
                    )
                else:
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait()
                raise
    return code, logfile.read_text(encoding="utf-8", errors="replace")


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def run_loader(loader, command):
    run = ROOT / loader / "build/world-outage-tests" / uuid.uuid4().hex[:12]
    control, fixed = run / "control", run / "fixed"
    prepare(control)
    prepare(fixed)
    control_dir = control.relative_to(ROOT / loader).as_posix()
    fixed_dir = fixed.relative_to(ROOT / loader).as_posix()
    task = f":{loader}:runOutageWorldTest"
    control_args = [
        "-I",
        "gradle/outage-control.init.gradle",
        task,
        "-PoutageWorldPhase=outage",
        f"-PoutageWorldDir={control_dir}",
    ]
    try:
        _, log = gradle(command, control_args, run / "control.log")
        require(
            "WORLD_OUTAGE_FETCH_EXHAUSTED requests=6" in log,
            "Control did not reproduce the exhausted tile download; inspect control.log",
        )
        reports = list((control / "crash-reports").glob("crash-*.txt"))
        # NeoForge can print its worker-thread crash report directly to stderr
        # before terminating, rather than creating a crash-reports file.
        crash_text = log + "\n".join(
            report.read_text(errors="replace") for report in reports
        )
        require(
            "---- Minecraft Crash Report ----" in crash_text
            and (
                "Description: Exception generating new chunk" in crash_text
                or "Description: Exception chunk generation/loading" in crash_text
            ),
            "Control did not produce the original generation crash report",
        )
        require(
            not (control / "outage-passed.properties").exists(),
            "Control unexpectedly passed without the fix",
        )
        print(
            f"{loader}: original crash reproduced with outage guards disabled",
            flush=True,
        )

        for phase in ("outage", "reload"):
            if phase == "reload":
                require(
                    (fixed / "test-world/level.dat").is_file(),
                    "Outage phase did not preserve the world",
                )
                require(
                    not list((fixed / "tile-fixture-cache").rglob("*.png")),
                    "Failed fetch unexpectedly cached a tile",
                )
            code, log = gradle(
                command,
                [task, f"-PoutageWorldPhase={phase}", f"-PoutageWorldDir={fixed_dir}"],
                run / f"{phase}.log",
            )
            require(
                code == 0
                and f"WORLD_OUTAGE_TEST_PASSED phase={phase}" in log
                and (fixed / f"{phase}-passed.properties").exists(),
                f"{loader} {phase} regression failed; inspect {run / (phase + '.log')}",
            )
            require(
                not list((fixed / "crash-reports").glob("*.txt")),
                "Fixed server wrote a crash report",
            )
            print(f"{loader}: {phase} passed", flush=True)
        print(
            f"{loader}: all world outage regressions passed; evidence: {run}",
            flush=True,
        )
    finally:
        # Never leave the negative-control mutation in generated build resources,
        # including when its expected crash fails to reproduce.
        generated = ROOT / "common/build/resources/main/terrarium_expanded.mixins.json"
        if generated.exists() and not GUARDS.issubset(
            json.loads(generated.read_text())["mixins"]
        ):
            code, _ = gradle(
                command,
                [":common:processResources", ":common:jar"],
                run / "restore.log",
            )
            require(
                code == 0
                and GUARDS.issubset(json.loads(generated.read_text())["mixins"]),
                "Could not restore generated mixin config after the negative control",
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--loader", choices=["fabric", "neoforge", "all"], default="neoforge"
    )
    parser.add_argument("--java-home", default=os.environ.get("JAVA_HOME"))
    parser.add_argument(
        "--gradle-user-home", default=os.environ.get("GRADLE_USER_HOME")
    )
    options = parser.parse_args()
    java = (
        str(
            Path(options.java_home)
            / "bin"
            / ("java.exe" if os.name == "nt" else "java")
        )
        if options.java_home
        else "java"
    )
    command = [
        java,
        "-classpath",
        "gradle/wrapper/gradle-wrapper.jar",
        "org.gradle.wrapper.GradleWrapperMain",
        "--offline",
        "--console=plain",
        "--no-problems-report",
        "--no-daemon",
        "--no-parallel",
        "--max-workers=2",
    ]
    if options.gradle_user_home:
        command += ["-g", options.gradle_user_home]
    for loader in (
        ["neoforge", "fabric"] if options.loader == "all" else [options.loader]
    ):
        run_loader(loader, command)


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, subprocess.TimeoutExpired) as failure:
        print(f"FAILED: {failure}", file=sys.stderr)
        sys.exit(1)
