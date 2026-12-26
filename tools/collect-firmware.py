#!/usr/bin/env python3
"""Collect the tablet's firmware files from Lenovo's own system package, without the tablet.

Usage: python -I collect-firmware.py PARTS_DIR MANIFEST OUT_DIR [7z.exe]

PARTS_DIR holds vendor.img, modem.img and bluetooth.img (tools/ota-extract.py). MANIFEST is proprietary-files.txt of
Nothing1024/y700-gen3-macos. Every file is checked against the size and SHA-256 of the manifest. Reads the images only.
"""
import hashlib
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

SENSORS = ["lahai_stk3a5x_0.json", "lanai_lsm6dso_kirby.json", "lanai_icm4x6xx_0_kirby.json", "lahai_mmc56x3x_0.json",
           "lahai_qmc630x_0.json", "lanai_bu52053nvx_0_kirby.json", "lanai_default_sensors.json", "lanai_irq.json",
           "lanai_power_0.json", "sns_cm.json", "sns_dae.json",
           "sns_device_orient.json", "sns_pedometer.json", "sns_smd.json"]


def lz4_block(src, want):
    """Decode an LZ4 block until `want` bytes are out."""
    out, at = bytearray(), 0
    while at < len(src):
        token = src[at]
        at += 1
        run = token >> 4
        if run == 15:
            while True:
                run += src[at]
                at += 1
                if src[at - 1] != 255:
                    break
        out += src[at:at + run]
        at += run
        if len(out) >= want or at >= len(src):
            break
        distance = src[at] | src[at + 1] << 8
        at += 2
        length = (token & 15) + 4
        if token & 15 == 15:
            while True:
                length += src[at]
                at += 1
                if src[at - 1] != 255:
                    break
        if not 0 < distance <= len(out):
            raise ValueError("bad LZ4 distance")
        while length:
            piece = out[-distance:][:length]
            out += piece
            length -= len(piece)
    if len(out) < want:
        raise ValueError(f"LZ4 block ended at {len(out)} of {want} bytes")
    return bytes(out[:want])


class Erofs:
    """A read only EROFS reader: plain, inline and LZ4 files. Anything else is refused."""

    def __init__(self, path):
        self.f = open(path, "rb")
        sb = self.read(1024, 128)
        if sb[:4] != b"\xe2\xe1\xf5\xe0":
            raise SystemExit(f"{path} is not EROFS")
        self.bits = sb[12]
        self.bs = 1 << self.bits
        self.root = struct.unpack_from("<H", sb, 14)[0]
        self.meta = struct.unpack_from("<I", sb, 40)[0] * self.bs
        self.incompat = struct.unpack_from("<I", sb, 80)[0]

    def read(self, at, size):
        self.f.seek(at)
        return self.f.read(size)

    def inode(self, nid):
        at = self.meta + nid * 32
        raw = self.read(at, 64)
        fmt, xattrs, mode = struct.unpack_from("<HHH", raw)
        if fmt & 1:
            size, addr = struct.unpack_from("<QI", raw, 8)
            end = at + 64
        else:
            size, _, addr = struct.unpack_from("<III", raw, 8)
            end = at + 32
        if xattrs:
            end += 12 + 4 * (xattrs - 1)
        return mode, size, addr, fmt >> 1 & 7, end

    def data(self, nid):
        _, size, addr, layout, end = self.inode(nid)
        if layout == 0:
            return self.read(addr * self.bs, size)
        if layout == 2:
            whole = size // self.bs * self.bs
            return self.read(addr * self.bs, whole) + self.read(end, size - whole)
        if layout in (1, 3):
            return self.packed(size, layout, end)
        raise ValueError(f"file layout {layout} is not supported")

    def packed(self, size, layout, end):
        start = (end + 7) & ~7
        low, advise, algorithm, cluster = struct.unpack("<IHBB", self.read(start, 8))
        if cluster & 0x80 or advise & 0x28:
            raise ValueError(f"inline or fragment data is not supported (advise {advise:#x})")
        bits = self.bits + (cluster & 7)
        count = (size + (1 << bits) - 1) >> bits
        big = bool(advise & 6)
        rows = self.full(start, count) if layout == 1 else self.compact(start + 8, count, advise, bits, big)
        heads = [i for i, row in enumerate(rows) if row[0] != 2]
        out = bytearray()
        for n, i in enumerate(heads):
            kind, offset, block = rows[i]
            begin = (i << bits) + offset
            if n + 1 < len(heads):
                j = heads[n + 1]
                stop = min((j << bits) + rows[j][1], size)
            else:
                stop = size
            if begin >= size:
                break
            if begin != len(out):
                raise ValueError("the cluster map has a gap")
            blocks = 1
            if big and i + 1 < count and rows[i + 1][0] == 2 and rows[i + 1][1] & 0x800:
                blocks = rows[i + 1][1] & 0x7FF
            raw = self.read(block * self.bs, blocks * self.bs)
            want = stop - begin
            if kind == 0:
                if advise & 0x10:
                    turn = offset % len(raw)
                    raw = raw[turn:] + raw[:turn]
                out += raw[:want]
            else:
                if (algorithm >> 4 if kind == 3 else algorithm & 15) != 0:
                    raise ValueError("only LZ4 is supported")
                out += lz4_block(raw.lstrip(b"\0") if self.incompat & 1 else raw, want)
        if len(out) != size:
            raise ValueError(f"{len(out)} of {size} bytes")
        return bytes(out)

    def full(self, start, count):
        raw = self.read(start + 16, count * 8)
        rows = []
        for i in range(count):
            advise, offset, value = struct.unpack_from("<HHI", raw, i * 8)
            kind = advise & 3
            rows.append((kind, value & 0xFFFF if kind == 2 else offset, value))
        return rows

    def compact(self, base, count, advise, bits, big):
        first = (32 - base % 32) // 4 % 8
        two = (count - first) // 16 * 16 if advise & 1 and first < count else 0
        first = min(first, count)
        lobits = max(bits, 12)
        rows, at, left = [], base, count
        for number, entries, length in ((first, 2, 8), (two, 16, 32), (count - first - two, 2, 8)):
            width = (length - 4) * 8 // entries
            while number > 0:
                pack = self.read(at, length)
                at += length
                value = int.from_bytes(pack[:length - 4], "little")
                block = struct.unpack("<I", pack[-4:])[0]
                decoded = []
                for i in range(entries):
                    v = value >> width * i
                    decoded.append((v >> lobits & 3, v & (1 << lobits) - 1))
                # The pack holds the block before its first head; each head follows the blocks of the ones before it.
                blocks = 0
                for i, (kind, lo) in enumerate(decoded):
                    if kind == 2:
                        if big and lo & 0x800:
                            blocks += (lo & 0x7FF) - (1 if i and decoded[i - 1][0] != 2 else 0)
                        rows.append((2, lo, 0))
                    else:
                        rows.append((kind, lo, block + blocks + (0 if big else 1)))
                        blocks += 1
                number -= entries
                left -= entries
        return rows[:count]

    def names(self, nid):
        found, data = {}, self.data(nid)
        for at in range(0, len(data), self.bs):
            block = data[at:at + self.bs]
            entries = struct.unpack_from("<H", block, 8)[0] // 12
            for i in range(entries):
                child, offset = struct.unpack_from("<QH", block, i * 12)
                stop = struct.unpack_from("<H", block, i * 12 + 20)[0] if i + 1 < entries else len(block)
                found[block[offset:stop].split(b"\0")[0].decode()] = child
        return found

    def file(self, path):
        nid = self.root
        for part in path.strip("/").split("/"):
            nid = self.names(nid)[part]
        return self.data(nid)


def join(folder, stem):
    """Put a split Qualcomm firmware (stem.mdt, stem.b00, ...) back together at its ELF offsets."""
    files = {p.name.lower(): p for p in folder.iterdir()}
    header = files[f"{stem}.b00"].read_bytes()
    if header[4] == 1:
        table, (size, count) = struct.unpack_from("<I", header, 28)[0], struct.unpack_from("<HH", header, 42)
        rows = [struct.unpack_from("<8I", header, table + i * size) for i in range(count)]
        segments = [(r[1], r[4]) for r in rows]
    else:
        table, (size, count) = struct.unpack_from("<Q", header, 32)[0], struct.unpack_from("<HH", header, 54)
        rows = [struct.unpack_from("<IIQQQQQQ", header, table + i * size) for i in range(count)]
        segments = [(r[2], r[5]) for r in rows]
    out = bytearray(max(offset + length for offset, length in segments))
    for i, (offset, length) in enumerate(segments):
        if length:
            piece = files[f"{stem}.b{i:02d}"].read_bytes()
            out[offset:offset + length] = piece[:length]
    return bytes(out)


def main():
    if len(sys.argv) not in (4, 5):
        raise SystemExit(__doc__)
    parts, manifest, out = map(Path, sys.argv[1:4])
    seven = sys.argv[4] if len(sys.argv) == 5 else r"C:\Program Files\7-Zip\7z.exe"
    vendor = Erofs(parts / "vendor.img")
    good = total = 0
    with tempfile.TemporaryDirectory() as temp:
        trees = {}
        for name in ("modem", "bluetooth"):
            trees[name] = Path(temp) / name
            # The images end before their FAT volumes do, which 7-Zip reports as an error. The hashes below decide.
            subprocess.run([seven, "x", "-y", f"-o{trees[name]}", str(parts / f"{name}.img")],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for line in manifest.read_text("utf-8").splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            target, digest, size, source = line.split("|")
            total += 1
            path = next(w for w in source.split() if w.startswith("/vendor/"))
            try:
                if target.startswith("staged/lpass/"):
                    data = join(trees["modem"] / "image", Path(target).stem)
                elif path.startswith("/vendor/firmware_mnt/"):
                    data = (trees["modem"] / path[len("/vendor/firmware_mnt/"):]).read_bytes()
                elif path.startswith("/vendor/bt_firmware/"):
                    data = (trees["bluetooth"] / path[len("/vendor/bt_firmware/"):]).read_bytes()
                else:
                    data = vendor.file(path[len("/vendor/"):])
            except (KeyError, OSError, ValueError) as error:
                print(f"MISSING  {target}: {type(error).__name__} {error}")
                continue
            same = len(data) == int(size) and hashlib.sha256(data).hexdigest() == digest.lower()
            print(f"{'OK      ' if same else 'DIFFERS '} {target} ({len(data)} bytes, want {size})")
            if same:
                good += 1
                (out / target).parent.mkdir(parents=True, exist_ok=True)
                (out / target).write_bytes(data)
    folder = vendor.names(vendor.root)
    for part in ("etc", "sensors", "config"):
        folder = vendor.names(folder[part])
    print(f"sensor configurations on the tablet: {len(folder)}")
    target = out / "vendor_extracted/etc/sensors/config"
    target.mkdir(parents=True, exist_ok=True)
    wanted = [n for n in folder if n in SENSORS]
    for name in sorted(wanted):
        try:
            (target / name).write_bytes(vendor.data(folder[name]))
            print(f"         {name}")
        except ValueError as error:
            print(f"FAILED   {name}: {error}")
    print(f"missing from the list: {sorted(set(SENSORS) - set(folder))}")
    print(f"{good} of {total} firmware files match the manifest")
    return 0 if good == total else 1


if __name__ == "__main__":
    sys.exit(main())
