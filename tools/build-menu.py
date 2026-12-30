#!/usr/bin/env python3
"""Compile the dual-boot menu with the port's own compile and audit function, and print it as notices of the run.

Usage: python3 build-menu.py PATH/TO/y700-gen3-macos
"""
import base64
import gzip
import hashlib
import importlib.util
from pathlib import Path
import sys
import tempfile

port = Path(sys.argv[1]).resolve()
spec = importlib.util.spec_from_file_location("pack", port / "scripts/pack-tb321fu-dualboot.py")
pack = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pack)

with tempfile.TemporaryDirectory() as td:
    stub = pack.compile_stub(Path(td))
text = base64.b64encode(gzip.compress(stub, 9, mtime=0)).decode()
size = 3500  # the runner cuts a notice at 4096 characters
parts = [text[i:i + size] for i in range(0, len(text), size)]
if len(parts) > 9:  # ten notices per step are shown
    raise SystemExit(f"{len(parts)} parts are too many to show")
print(f"::notice title=menu::bytes={len(stub)} parts={len(parts)} sha256={hashlib.sha256(stub).hexdigest()}")
for i, part in enumerate(parts):
    print(f"::notice title=menu-part-{i}::{part}")
