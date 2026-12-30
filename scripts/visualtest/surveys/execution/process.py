"""Run bounded CLI subprocesses and inspect backend compatibility."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import deque
from pathlib import Path

from visualtest.runtime import paths
from visualtest.runtime.console import ConsoleFilter, output_level

from . import environment


def _command(arguments, log, on_line=None, on_start=None):
    """Keep full logs on disk and only a bounded tail in controller memory."""
    tail = deque(maxlen=128)
    visible_tail = deque(maxlen=128)
    debug = output_level() == "debug"
    selector = ConsoleFilter()
    with log.open("x", encoding="utf-8", newline="\n") as stream:
        process = subprocess.Popen(
            arguments,
            cwd=paths.PROJECT_ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        if on_start:
            on_start(process.pid)
        assert process.stdout is not None
        try:
            for line in process.stdout:
                stream.write(line)
                stream.flush()
                tail.append(line[-8192:])
                if on_line:
                    on_line(line)
                visible = debug or selector.visible(line)
                visible_tail.append(visible)
                if visible:
                    print(line, end="", flush=True)
            code = process.wait()
        finally:
            process.stdout.close()
    if code:
        if not debug and not selector.failure:
            for line, visible in list(zip(tail, visible_tail))[-12:]:
                if not visible:
                    print(line, end="", file=sys.stderr)
        print(f"Survey command failed ({code}). Full log: {log}", file=sys.stderr)
    return {"exitCode": code, "tail": "".join(tail), "processId": process.pid}


def _options(values):
    values = dict(values or {})
    allowed = {"java_home", "gradle_user_home", "eula", "offline", "visual_tests"}
    if set(values) - allowed:
        raise ValueError("Unknown survey runner option")
    build, run = [], []
    for key in ("java_home", "gradle_user_home"):
        if values.get(key) is not None:
            build += [
                "--" + key.replace("_", "-"),
                str(Path(values[key]).expanduser().resolve()),
            ]
    if values.get("offline"):
        build.append("--offline")
    if values.get("visual_tests") is not None:
        if values["visual_tests"] not in ("auto", "true", "false"):
            raise ValueError("visual_tests must be auto, true or false")
        build += ["--visual-tests", values["visual_tests"]]
    if values.get("eula") is not None:
        run += ["--eula", str(Path(values["eula"]).expanduser().resolve())]
    return build, run


def _compatibility(log, build_options):
    outcome = _command(
        [sys.executable, str(environment.CLI), "status", *build_options], log
    )
    if outcome["exitCode"]:
        raise ValueError(f"Backend compatibility inspection failed; inspect {log}")
    text = log.read_text(encoding="utf-8")
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", text):
        try:
            value, _ = decoder.raw_decode(text[match.start() :])
        except ValueError:
            continue
        if isinstance(value, dict) and "supported" in value and "enabled" in value:
            if value["supported"] is True and value["enabled"] is True:
                return value
            raise ValueError(
                value.get("reason", "Visual backend is unsupported or disabled")
            )
    raise ValueError(
        "Backend status did not provide a supported/enabled result; no worlds were launched"
    )


def _identify(line):
    match = environment.RUN_LINE.search(line)
    if not match:
        return None
    identifier, value = match.groups()
    path = Path(value).resolve()
    expected = (paths.PROJECT_ROOT / "build/visual-tests" / identifier).resolve()
    if (
        path != expected
        or path.parent != (paths.PROJECT_ROOT / "build/visual-tests").resolve()
    ):
        raise ValueError("Launcher output named an unexpected run directory")
    return identifier, path
