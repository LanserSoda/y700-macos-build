#!/usr/bin/env python3
"""Run one build step in the cloud, keep its log, and show why it failed on the public run page.

Usage: python3 step.py NAME COMMAND [ARGS ...]

The output goes to the console and to $GITHUB_WORKSPACE/logs/NAME.log. When the command fails, the lines around its
errors and the end of the log become annotations, and so does the end of each log UniXNU wrote during the step.
"""
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ERROR = re.compile(r"\berror\b|\bfatal\b|Traceback|Error:|No space left|not found|No such file|undefined symbol", re.I)
CHUNK = 3500  # the runner cuts an annotation at 4096 characters


def annotate(title, text, limit):
    chunks, current = [], ""
    for line in text.splitlines():
        line = line[:600]
        if len(current) + len(line) > CHUNK:
            chunks.append(current)
            current = ""
        current += line + "\n"
    chunks.append(current)
    for index, chunk in enumerate(chunks[-limit:]):
        body = chunk.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::error title={title} {index + 1}::{body}", flush=True)


def errors(lines):
    keep = set()
    for index, line in enumerate(lines):
        if ERROR.search(line):
            keep.update(range(max(0, index - 2), min(len(lines), index + 5)))
        if len(keep) > 70:
            break
    return "\n".join(lines[i] for i in sorted(keep))


def main():
    name, command = sys.argv[1], sys.argv[2:]
    root = Path(os.environ["GITHUB_WORKSPACE"])
    log = root / "logs" / f"{name}.log"
    log.parent.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
    started = time.time()
    with log.open("ab") as out:
        process = subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        while data := process.stdout.read1(65536):
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
            out.write(data)
        code = process.wait()
    if code == 0:
        return 0
    lines = log.read_text("utf-8", "replace").splitlines()
    annotate(f"{name} errors", errors(lines), 2)
    annotate(f"{name} end (exit {code})", "\n".join(lines[-40:]), 2)
    inner = [p for p in (root / "ws/refs/UniXNU/out").rglob("*.log") if p.stat().st_mtime >= started]
    for path in sorted(inner, key=lambda p: p.stat().st_mtime)[-2:]:
        lines = path.read_text("utf-8", "replace").splitlines()
        (log.parent / f"{name}-{path.name}").write_text("\n".join(lines), "utf-8")
        annotate(f"{name} {path.name}", errors(lines) + "\n--- end ---\n" + "\n".join(lines[-25:]), 2)
    return 1


if __name__ == "__main__":
    sys.exit(main())
