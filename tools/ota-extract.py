#!/usr/bin/env python3
"""List or extract partitions of a full Android A/B OTA zip (payload.bin), read only.

Usage: python -I ota-extract.py ota.zip                      list the partitions
       python -I ota-extract.py ota.zip OUT_DIR NAME ...      write OUT_DIR/NAME.img and check its SHA-256

Only full packages work: an incremental one needs the old partitions.
"""
import bz2
import hashlib
import lzma
from pathlib import Path
import struct
import sys
import zipfile


def fields(data):
    """The fields of a protobuf message: (number, value), where value is an int or bytes."""
    at = 0

    def varint():
        nonlocal at
        shift = value = 0
        while True:
            byte = data[at]
            at += 1
            value |= (byte & 0x7F) << shift
            if byte < 0x80:
                return value
            shift += 7

    while at < len(data):
        key = varint()
        kind = key & 7
        if kind == 0:
            yield key >> 3, varint()
        elif kind == 2:
            size = varint()
            yield key >> 3, data[at:at + size]
            at += size
        elif kind in (1, 5):
            size = 8 if kind == 1 else 4
            yield key >> 3, data[at:at + size]
            at += size
        else:
            raise SystemExit(f"unexpected protobuf wire type {kind}")


def one(message, number, default=None):
    return next((v for n, v in fields(message) if n == number), default)


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    source = Path(sys.argv[1])
    with zipfile.ZipFile(source) as z:
        info = z.getinfo("payload.bin")
        if info.compress_type != zipfile.ZIP_STORED:
            raise SystemExit("payload.bin is compressed in the zip")
    with source.open("rb") as f:
        f.seek(info.header_offset)
        local = f.read(30)
        base = info.header_offset + 30 + sum(struct.unpack("<HH", local[26:30]))
        f.seek(base)
        magic, version, manifest_size, signature_size = struct.unpack(">4sQQI", f.read(24))
        if magic != b"CrAU" or version != 2:
            raise SystemExit("not a version 2 payload")
        manifest = f.read(manifest_size)
        blobs = base + 24 + manifest_size + signature_size
        block = one(manifest, 3, 4096)
        parts = {}
        for number, value in fields(manifest):
            if number == 13:
                parts[one(value, 1).decode()] = value
        wanted = sys.argv[3:]
        if not wanted:
            for name, part in parts.items():
                print(f"{one(one(part, 7), 1):>12} {name}")
            return
        out = Path(sys.argv[2])
        out.mkdir(parents=True, exist_ok=True)
        for name in wanted:
            if name not in parts:
                raise SystemExit(f"no partition {name}")
            part = parts[name]
            size, digest = one(one(part, 7), 1), one(one(part, 7), 2)
            target = out / f"{name}.img"
            with target.open("w+b") as image:
                image.truncate(size)
                for number, operation in fields(part):
                    if number != 8:
                        continue
                    kind = one(operation, 1, 0)
                    extents = [(one(v, 1, 0), one(v, 2, 0)) for n, v in fields(operation) if n == 6]
                    if kind in (6, 7):  # ZERO, DISCARD: the file already reads as zeros
                        continue
                    f.seek(blobs + one(operation, 2, 0))
                    data = f.read(one(operation, 3, 0))
                    check = one(operation, 8)
                    if check and hashlib.sha256(data).digest() != check:
                        raise SystemExit(f"{name}: damaged data in the package")
                    if kind == 1:
                        data = bz2.decompress(data)
                    elif kind == 8:
                        data = lzma.decompress(data)
                    elif kind != 0:
                        raise SystemExit(f"{name}: operation {kind} needs the old partition or is not supported")
                    at = 0
                    for start, count in extents:
                        image.seek(start * block)
                        image.write(data[at:at + count * block])
                        at += count * block
                image.seek(0)
                h = hashlib.sha256()
                while chunk := image.read(1 << 22):
                    h.update(chunk)
            if h.digest() != digest:
                raise SystemExit(f"{name}: SHA-256 differs from the package")
            print(f"{name}: {size} bytes, SHA-256 ok")


if __name__ == "__main__":
    main()
