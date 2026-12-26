#!/usr/bin/env python3
"""Fix scripts/build-tb321fu-mesa-compiler.py of Nothing1024/y700-gen3-macos (commit f78e8eb).

It skips its Mesa patch when the patch's text is anywhere in meson.build, and Mesa has the same text in another place.
NIR is then built as an empty stub and the check at the end fails. Look for the text where the patch puts it.

Usage: python3 fix-build.py PATH/TO/y700-gen3-macos
"""
from pathlib import Path
import sys

OLD = r"""    if "with_tools.contains('freedreno')," not in mb_txt:
        anchor = "with_gfx_compute = [\n"
"""
NEW = r"""    anchor = "with_gfx_compute = [\n"
    if anchor + "  with_tools.contains('freedreno'),\n" not in mb_txt:
"""

path = Path(sys.argv[1]) / "scripts/build-tb321fu-mesa-compiler.py"
text = path.read_text("utf-8")
if NEW in text:
    print("already fixed")
elif text.count(OLD) != 1:
    raise SystemExit("the script is not the version this fix was written for, nothing changed")
else:
    path.write_text(text.replace(OLD, NEW), "utf-8")
    print(f"fixed {path}")
