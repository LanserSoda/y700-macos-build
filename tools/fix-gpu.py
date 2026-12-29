#!/usr/bin/env python3
"""Let macOS accept every harmless variant of the GPU's memory unit at start (Nothing1024/y700-gen3-macos, commit f78e8eb).

The first word the bootloader leaves there differs in bits 16-19 between tablets and starts. The port knows three
variants and silently leaves the GPU off for others; WindowServer then aborts and the tablet restarts after three
minutes. Issue 15 of the port describes this for 0x2d0406 and the same change. All other checks stay as they are.

Also make tb321fu-bootguard note the kernel's own status when it gives up, so that a failed start can be explained.

Usage: python3 fix-gpu.py PATH/TO/y700-gen3-macos
"""
from pathlib import Path
import sys

CHANGES = (
    ("patches/xnu/tb321fu-gpu-handoff.patch",
     "+    const bool accepted=w[2]==0x2e0406 || w[2]==0x2a0406 || w[2]==0x2f0406;\n",
     "+    const bool accepted=(w[2]&0xfff0ffffu)==0x200406u;\n"),
    ("package/Tb321fuDiagSysctl.cpp",
     "extern volatile uint32_t tb321fu_gpu_prereq_mask __attribute__((weak_import));\n",
     "extern volatile uint32_t tb321fu_gpu_prereq_mask __attribute__((weak_import));\n"
     "unsigned nt01_get_gfx_cb_evidence(uint32_t *out, unsigned capacity) __attribute__((weak_import));\n"),
    ("package/Tb321fuDiagSysctl.cpp",
     "	if (used + 256 < sizeof(buf)) {\n		uint32_t ds[8] = {};\n",
     "	if (&nt01_get_gfx_cb_evidence && used + 256 < sizeof(buf)) {\n"
     "		static uint32_t g[40];\n"
     "		const unsigned words = nt01_get_gfx_cb_evidence(g, 40);\n"
     "		const int n = snprintf(buf + used, sizeof(buf) - used,\n"
     '		    "TB321FU gpu-start: words=%u step=%u cr0=%#x id=%#x/%#x/%#x gfsr=%#x routes=%#x/%#x free=%#x sid=%#x/%#x/%#x irq=%#x\\n",\n'
     "		    words, g[1], g[2], g[3], g[4], g[5], g[6], g[7], g[8], g[10], g[11], g[12], g[13], g[9]);\n"
     "		if (n > 0) used += (static_cast<size_t>(n) < sizeof(buf) - used) ? static_cast<size_t>(n) : (sizeof(buf) - used - 1u);\n"
     "	}\n"
     "	if (used + 256 < sizeof(buf)) {\n		uint32_t ds[8] = {};\n"),
    ("tools/tb321fu-bootguard/tb321fu-bootguard.m",
     """            @"elapsed_sec": @(MAX_POLL_SECONDS),\n""",
     """            @"elapsed_sec": @(MAX_POLL_SECONDS),\n"""
     """            @"perf": read_sysctl_string("kern.tb321fu.perf"),\n"""
     """            @"telemetry": read_sysctl_string("kern.tb321fu.telemetry_json"),\n"""),
)

root = Path(sys.argv[1])
texts = {name: (root / name).read_bytes().decode("utf-8") for name, _, _ in CHANGES}
if any(new in texts[name] for name, _, new in CHANGES):
    raise SystemExit("already fixed, nothing changed")
for name, old, new in CHANGES:
    if texts[name].count(old) != 1:
        raise SystemExit(f"{name} is not the version this fix was written for, nothing changed")
    texts[name] = texts[name].replace(old, new)
for name, text in texts.items():
    (root / name).write_bytes(text.encode("utf-8"))
    print(f"fixed {name}")
