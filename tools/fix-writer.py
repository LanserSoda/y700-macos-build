#!/usr/bin/env python3
"""Fix scripts/stream-tb321fu-sda17-root.py of Nothing1024/y700-gen3-macos (commit f78e8eb).

Three problems were reported from a real installation in issue #1 of that repository:
  - closing stdin before communicate() raises "flush of closed file", so the read back check never runs
  - the active slot is fixed to _b, and a tablet on slot _a is refused
  - clearing the old Data headers can take longer than 60 seconds

Usage: python fix-writer.py PATH\\TO\\y700-gen3-macos
"""
from pathlib import Path
import sys

EDITS = [
    ("    proc.stdin.close()\n    _out_b, err_b = proc.communicate(timeout=120)\n",
     "    _out_b, err_b = proc.communicate(timeout=600)\n", 1),
    ('    mode = ap.add_mutually_exclusive_group()\n',
     '    ap.add_argument("--expected-slot", choices=("_a", "_b"), default="_b",\n'
     '                    help="Active slot the tablet must report (ro.boot.slot_suffix)")\n'
     '    mode = ap.add_mutually_exclusive_group()\n', 1),
    ("            expected_size_512=args.expected_size_512,\n        )\n",
     "            expected_size_512=args.expected_size_512,\n"
     "            expected_slot=args.expected_slot,\n        )\n", 1),
    ("            timeout=60,\n", "            timeout=600,\n", 2),
    ("| sha256sum\", timeout=300)", "| sha256sum\", timeout=1800)", 1),
]


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    path = Path(sys.argv[1]) / "scripts/stream-tb321fu-sda17-root.py"
    text = path.read_bytes().decode("utf-8").replace("\r\n", "\n")
    if "--expected-slot" in text:
        print("already fixed")
        return
    for old, new, count in EDITS:
        if text.count(old) != count:
            raise SystemExit(f"the script is not the version this fix was written for, nothing changed: {old!r}")
        text = text.replace(old, new)
    compile(text, str(path), "exec")
    path.write_bytes(text.encode("utf-8"))
    print(f"fixed {path}")


if __name__ == "__main__":
    main()
