#!/usr/bin/env python3
"""Build a 9008 rescue set for TB321FU from Lenovo's own system images.

Usage: python -I build-rescue.py RESCUE.zip OTA_PARTS_DIR OUT_DIR

RESCUE.zip is TB321FU_ZUX.1.5.10.298_QPST.zip. Its programmer, partition tables and factory data come from Lenovo's
1.5.10.184 tool package (dated 2026-02-08); its system images were rebuilt and signed by someone else (2026-12-21).
Every one of those is replaced here by the image of the official 1.5.10.184 package, and the metadata of the super
partition is written for them. Nothing here talks to a tablet.

NOT TESTED ON A DEVICE. The plan rewrites the partition tables and clears the user data. It leaves alone persist, fsg,
modemst1, modemst2, devinfo, frp, keystore and proinfo.
"""
import hashlib
from pathlib import Path
import shutil
import struct
import sys
import xml.etree.ElementTree as ET
import zipfile

PLAN0 = "rawprogram_save_persist_unsparse0.xml"
PLANS = [PLAN0] + [f"rawprogram{i}.xml" for i in range(1, 6)]
IDENTITY = {"persist", "fsg", "fsc", "modemst1", "modemst2", "devinfo", "frp", "keystore", "proinfo", "lenovolock"}
FACTORY = (2026, 2, 8)
BLOCK = 4096


def sha(data):
    return hashlib.sha256(data).digest()


def file_sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while data := f.read(1 << 24):
            h.update(data)
    return h.hexdigest()


class Super:
    """The start of a super partition: geometry and the logical partition metadata of every slot."""

    def __init__(self, data):
        self.data = data
        magic, size = struct.unpack_from("<II", data, BLOCK)
        if magic != 0x616C4467:
            raise SystemExit("no super geometry")
        self.max_size, self.slots, _ = struct.unpack_from("<III", data, BLOCK + 40)
        geometry = bytearray(data[BLOCK:BLOCK + size])
        geometry[8:40] = bytes(32)
        if sha(geometry) != data[BLOCK + 8:BLOCK + 40]:
            raise SystemExit("bad geometry checksum")

    def slot(self, index):
        at = 3 * BLOCK + index * self.max_size
        raw = self.data[at:at + self.max_size]
        magic, _, _, header = struct.unpack_from("<IHHI", raw)
        if magic != 0x414C5030:
            return None
        tables = struct.unpack_from("<I", raw, 44)[0]
        head = bytearray(raw[:header])
        head[12:44] = bytes(32)
        body = raw[header:header + tables]
        if sha(head) != raw[12:44] or sha(body) != raw[48:80]:
            raise SystemExit("bad metadata checksum")
        parts, extents, groups, devices = (struct.unpack_from("<III", raw, 80 + 12 * i) for i in range(4))

        def rows(table):
            return [body[table[0] + i * table[2]:table[0] + (i + 1) * table[2]] for i in range(table[1])]

        return raw[:header], rows(parts), rows(extents), rows(groups), rows(devices)

    def layout(self):
        """Name -> (first block, blocks) of the partitions that hold data in slot 0."""
        _, parts, extents, _, _ = self.slot(0)
        found = {}
        for row in parts:
            _, first, count, _ = struct.unpack_from("<IIII", row, 36)
            if count:
                if count != 1:
                    raise SystemExit("a logical partition has several extents")
                sectors, kind, start, _ = struct.unpack("<QIQI", extents[first])
                if kind:
                    raise SystemExit("unexpected extent type")
                found[row[:36].rstrip(b"\0").decode()] = (start // 8, sectors // 8)
        return found

    def rebuild(self, sizes):
        """The same metadata with new sizes (name without slot -> bytes), each partition starting on a whole MiB."""
        old = self.layout()
        at = min(start for start, _ in old.values())
        place = {}
        for name in sorted(old, key=lambda n: old[n][0]):
            blocks = sizes[name.removesuffix("_a")] // BLOCK
            place[name] = (at, blocks)
            at = (at + blocks + 255) // 256 * 256
        out = bytearray(self.data)
        for index in range(self.slots):
            slot = self.slot(index)
            if slot is None:
                continue
            header, parts, extents, groups, devices = slot
            extents = list(extents)
            for row in parts:
                name = row[:36].rstrip(b"\0").decode()
                _, first, count, _ = struct.unpack_from("<IIII", row, 36)
                if count:
                    start, blocks = place[name]
                    extents[first] = struct.pack("<QIQI", blocks * 8, 0, start * 8, 0)
            for row in groups:
                limit = struct.unpack_from("<Q", row, 40)[0]
                if limit and row[:36].rstrip(b"\0").endswith(b"_a") and limit < sum(b for _, b in place.values()) * BLOCK:
                    raise SystemExit("the images do not fit the partition group")
            body = b"".join(parts + extents + groups + devices)
            head = bytearray(header)
            head[48:80] = sha(body)
            head[12:44] = bytes(32)
            head[12:44] = sha(head)
            new = bytes(head) + body
            for base in (3 * BLOCK, 3 * BLOCK + self.slots * self.max_size):
                offset = base + index * self.max_size
                out[offset:offset + len(new)] = new
        return bytes(out), place


def main():
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    z, parts, out = zipfile.ZipFile(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    image = out / "image"
    image.mkdir(parents=True, exist_ok=False)
    info = {i.filename.split("/")[-1]: i for i in z.infolist() if i.filename.startswith("image/")}
    plans = {name: ET.fromstring(z.read(info[name])) for name in PLANS}

    supers = [e for e in plans[PLAN0].iter("program") if e.get("label") == "super"]
    base = int(supers[0].get("start_sector"))
    metadata = Super(z.read(info[supers[0].get("filename")]))
    old = metadata.layout()
    if metadata.rebuild({n.removesuffix("_a"): b * BLOCK for n, (_, b) in old.items()})[0] != metadata.data:
        raise SystemExit("rebuilding the package's own super metadata did not give the same bytes")
    print("super metadata: the package's own is reproduced byte for byte")
    for element, (start, blocks) in zip(supers[1:], sorted(old.values())):
        if (int(element.get("start_sector")) - base, int(element.get("num_partition_sectors"))) != (start, blocks):
            raise SystemExit("the flashing plan and the super metadata disagree")

    sizes = {n.removesuffix("_a"): (parts / f"{n.removesuffix('_a')}.img").stat().st_size for n in old}
    data, place = metadata.rebuild(sizes)
    (image / "super_1.img").write_bytes(data)
    if Super(data).layout() != place:
        raise SystemExit("the new super metadata does not read back")
    limit = struct.unpack_from("<Q", metadata.slot(0)[4][0], 16)[0] // BLOCK
    print(f"super: {max(s + b for s, b in place.values())} of {limit} blocks used")
    if max(s + b for s, b in place.values()) > limit:
        raise SystemExit("the images do not fit super")
    source = {}
    order = sorted(place, key=lambda n: place[n][0])
    if len(order) != len(supers) - 1:
        raise SystemExit("unexpected number of super pieces")
    for element, name in zip(supers[1:], order):
        start, blocks = place[name]
        element.set("start_sector", str(base + start))
        element.set("num_partition_sectors", str(blocks))
        element.set("start_byte_hex", hex((base + start) * BLOCK))
        element.set("size_in_KB", f"{blocks * 4:.1f}")
        source[element.get("filename")] = name.removesuffix("_a")

    kept, official, dropped = [], ["super_1.img (metadata)"], []
    for plan, root in plans.items():
        for element in root.iter("program"):
            name, label = element.get("filename"), element.get("label")
            if not name:
                continue
            if label in IDENTITY:
                raise SystemExit(f"{plan} would write {label}")
            if name == "super_1.img" or (image / name).exists():
                continue
            if name not in info:
                element.set("filename", "")
                dropped.append(label)
            elif info[name].date_time[:3] == FACTORY and label != "super":
                (image / name).write_bytes(z.read(info[name]))
                kept.append(name)
            else:
                partition = source.get(name) or label.removesuffix("_a")
                path = parts / f"{partition}.img"
                room = int(element.get("num_partition_sectors")) * BLOCK
                if path.stat().st_size > room:
                    raise SystemExit(f"{partition} is larger than its partition")
                shutil.copyfile(path, image / name)
                official.append(f"{name} <- {partition}")
        (image / plan).write_bytes(b'<?xml version="1.0" ?>\n' + ET.tostring(root))
    for name in [f"patch{i}.xml" for i in range(6)] + ["xbl_s_devprg_ns.melf"]:
        if info[name].date_time[:3] != FACTORY:
            raise SystemExit(f"{name} is not from the factory package")
        (image / name).write_bytes(z.read(info[name]))
        kept.append(name)

    lines = [f"{file_sha(p)}  image/{p.name}" for p in sorted(image.iterdir())]
    (out / "SHA256SUMS").write_bytes(("\n".join(lines) + "\n").encode())
    print(f"from Lenovo's official 1.5.10.184 package ({len(official)}):", *official, sep="\n  ")
    print(f"factory files dated 2026-02-08 ({len(kept)}):", *kept, sep="\n  ")
    print("no image exists for:", dropped)


if __name__ == "__main__":
    main()
