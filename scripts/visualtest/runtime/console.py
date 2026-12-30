"""Console verbosity without discarding the full launcher diagnostics."""

import os
import re
import subprocess
import sys
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path


def output_level():
    return os.environ.get("VISUALTEST_OUTPUT_LEVEL", "normal")


class ConsoleFilter:
    """Keep outcomes, warnings and multiline crash details in normal output."""

    def __init__(self):
        self.failure = False
        self.continuation = False

    def visible(self, line):
        text = line.strip()
        if text.startswith("FAILURE:"):
            self.failure = True
        if self.failure:
            return True
        if re.search(r"/(?:INFO|DEBUG|TRACE)\]", line):
            self.continuation = False
            return False
        if re.search(
            r"\b(?:WARN(?:ING)?|ERROR|FATAL)\b|\b\w*Warning:|^Deprecated\b|Exception in thread|^Caused by:",
            text,
            re.IGNORECASE,
        ):
            self.continuation = True
            return True
        if self.continuation and (
            not text
            or line[:1].isspace()
            or text.startswith(("Caused by:", "Suppressed:", "..."))
            or re.match(r"[\w.$]+(?:Exception|Error)(?::|$)", text)
        ):
            return True
        self.continuation = False
        return text.startswith(
            (
                "Visual GameTest run:",
                "Visual GameTest evidence:",
                "BUILD SUCCESSFUL",
                "BUILD FAILED",
                '{"schemaVersion":',
            )
        )


def run_gradle(command, *, cwd, env=None):
    """Stream selected console lines and retain every line in a unique log."""
    directory = Path(cwd) / "build/visual-test-config/command-logs"
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    log = directory / f"gradle-{stamp}-{uuid.uuid4().hex}.log"
    print(f"Visualtest launcher starting. Full log: {log}", flush=True)
    debug = (env or os.environ).get("VISUALTEST_OUTPUT_LEVEL", "normal") == "debug"
    selector = ConsoleFilter()
    tail = deque(maxlen=30)
    with log.open("x", encoding="utf-8", newline="\n") as stream:
        with subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        ) as process:
            assert process.stdout is not None
            for line in process.stdout:
                stream.write(line)
                stream.flush()
                visible = debug or selector.visible(line)
                tail.append((line, visible))
                if visible:
                    print(line, end="", flush=True)
            code = process.wait()
    if code:
        if not debug and not selector.failure:
            for line, visible in tail:
                if not visible:
                    print(line, end="", file=sys.stderr)
        print(f"Visualtest launcher failed ({code}). Full log: {log}", file=sys.stderr)
    elif debug:
        print(f"Full launcher log: {log}")
    return code
