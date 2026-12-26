#!/usr/bin/env python3
"""Compare a 9008 rescue package with Lenovo's own system package. Reads files only.

Usage: python -I check-rescue.py RESCUE.zip OTA_PARTS_DIR

OTA_PARTS_DIR holds images from tools/ota-extract.py: vbmeta vbmeta_system boot init_boot recovery xbl abl tz uefi hyp.
It checks the Android Verified Boot signatures and keys, the certificates of the Qualcomm images, the partition
tables, and that every file the flashing plan names is in the package.
"""
import hashlib
from pathlib import Path
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zipfile
import zlib

DIGEST_INFO = {1: ("sha256", "3031300d060960864801650304020105000420"), 2: ("sha256", "3031300d060960864801650304020105000420"),
               3: ("sha256", "3031300d060960864801650304020105000420"), 4: ("sha512", "3051300d060960864801650304020305000440"),
               5: ("sha512", "3051300d060960864801650304020305000440"), 6: ("sha512", "3051300d060960864801650304020305000440")}


def avb(data):
    """The vbmeta block of an image: (public key SHA-1, rollback index, flags, signature is valid)."""
    if data[:4] != b"AVB0":
        footer = data[-64:]
        if footer[:4] != b"AVBf":
            return None
        offset, size = struct.unpack(">QQ", footer[20:36])
        data = data[offset:offset + size]
    auth, aux, algorithm, _, _, sig, sig_size, key, key_size = struct.unpack(">QQIQQQQQQ", data[12:80])
    rollback, flags = struct.unpack(">QI", data[112:124])
    if algorithm not in DIGEST_INFO:
        return "unsigned", rollback, flags, False
    aux_block = data[256 + auth:256 + auth + aux]
    public = aux_block[key:key + key_size]
    bits = struct.unpack(">I", public[:4])[0]
    modulus = int.from_bytes(public[8:8 + bits // 8], "big")
    signature = data[256 + sig:256 + sig + sig_size]
    name, prefix = DIGEST_INFO[algorithm]
    tail = bytes.fromhex(prefix) + hashlib.new(name, data[:256] + aux_block).digest()
    expected = b"\0\1" + b"\xff" * (sig_size - 3 - len(tail)) + b"\0" + tail
    actual = pow(int.from_bytes(signature, "big"), 65537, modulus).to_bytes(sig_size, "big")
    return hashlib.sha1(public).hexdigest(), rollback, flags, actual == expected


def certificates(data):
    """SHA-256 of every X.509 certificate in the data, with its length."""
    found = {}
    for match in re.finditer(rb"\x30\x82(..)\x30\x82", data, re.S):
        size = int.from_bytes(match[1], "big") + 4
        blob = data[match.start():match.start() + size]
        if 300 < size < 4096 and len(blob) == size and (b"\x55\x04\x03" in blob or b"\x55\x04\x0b" in blob):
            texts = re.findall(rb"\x55\x04[\x03\x0b\x0a]([\x0c\x13])(.)([ -~]{3,64})", blob, re.S)
            found[hashlib.sha256(blob).hexdigest()] = "/".join(t[2][:t[1][0]].decode() for t in texts[:4])
    return found


def table(data):
    """The partitions of a primary GPT dump with 4096-byte sectors."""
    head = data[4096:8192]
    if head[:8] != b"EFI PART":
        return None
    size, crc = struct.unpack("<II", head[12:20])
    good = zlib.crc32(head[:16] + b"\0\0\0\0" + head[20:size]) == crc
    start, count, width = struct.unpack("<QII", head[72:88])
    rows = []
    for i in range(count):
        row = data[start * 4096 + i * width:][:width]
        if len(row) == width and any(row[:16]):
            first, last = struct.unpack("<QQ", row[32:48])
            rows.append((row[56:128].decode("utf-16le").rstrip("\0"), first, last))
    return good, rows


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    z, parts = zipfile.ZipFile(sys.argv[1]), Path(sys.argv[2])
    names = {n.split("/")[-1]: n for n in z.namelist() if n.startswith("image/")}

    print("== Android Verified Boot: key SHA-1, rollback index, flags, signature valid")
    for name in ("vbmeta", "vbmeta_system", "boot", "init_boot", "recovery"):
        print(f"{name:14} rescue {avb(z.read(names[name + '.img']))}")
        print(f"{'':14} Lenovo {avb((parts / (name + '.img')).read_bytes())}")

    print("== certificates of the Qualcomm images")
    official = {}
    for path in sorted(parts.glob("*.img")):
        if path.stat().st_size < 16 << 20:
            official.update(certificates(path.read_bytes()))
    for name in ("xbl_s_devprg_ns.melf", "prog_firehose_ddr.elf", "xbl_s.melf", "abl.elf", "tz.mbn", "uefi.elf"):
        own = certificates(z.read(names[name]))
        shared = [own[c] for c in own if c in official]
        print(f"{name:24} {len(own)} certificates, {len(shared)} also in Lenovo's package: {shared[:3]}")

    print("== partition tables")
    for lun in range(6):
        result = table(z.read(names[f"gpt_main{lun}.bin"]))
        print(f"LUN {lun}: checksum {'ok' if result and result[0] else 'BAD'}, {len(result[1]) if result else 0} partitions")
        if lun == 0 and result:
            for row in result[1]:
                print("       ", *row)

    print("== files named by the flashing plan")
    plans = ["rawprogram_save_persist_unsparse0.xml"] + [f"rawprogram{i}.xml" for i in range(1, 6)]
    for plan in plans:
        root = ET.fromstring(z.read(names[plan]))
        files = [(e.get("label"), e.get("filename")) for e in root.iter("program") if e.get("filename")]
        missing = sorted({f for _, f in files if f not in names})
        touched = sorted({label for label, _ in files
                          if label in ("persist", "fsg", "modemst1", "modemst2", "devinfo", "frp", "keystore", "proinfo")})
        print(f"{plan}: {len(files)} files, missing {missing or 'none'}, identity partitions written: {touched or 'none'}")


if __name__ == "__main__":
    main()
