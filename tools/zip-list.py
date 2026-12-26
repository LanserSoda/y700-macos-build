#!/usr/bin/env python3
"""List a remote zip without downloading it, and print its small text members (read only, HTTP ranges).

Usage: python -I zip-list.py URL [MEMBER_TO_PRINT ...]
"""
import io
import sys
import time
import urllib.request
import zipfile


class Remote(io.RawIOBase):
    def __init__(self, url):
        self.url, self.at = url, 0
        with self.open("bytes=0-0") as r:
            if r.status != 206:
                raise SystemExit(f"the server does not serve ranges: HTTP {r.status}")
            self.size = int(r.headers["Content-Range"].rsplit("/", 1)[1])

    def open(self, value):
        for attempt in range(6):
            try:
                return urllib.request.urlopen(urllib.request.Request(self.url, headers={"Range": value}), timeout=30)
            except OSError:
                if attempt == 5:
                    raise
                time.sleep(3)

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.at

    def seek(self, offset, whence=0):
        self.at = offset + (0, self.at, self.size)[whence]
        return self.at

    def readinto(self, buffer):
        want = min(len(buffer), self.size - self.at)
        if want <= 0:
            return 0
        with self.open(f"bytes={self.at}-{self.at + want - 1}") as r:
            data = r.read(want)
        buffer[:len(data)] = data
        self.at += len(data)
        return len(data)


sys.stdout.reconfigure(encoding="utf-8", errors="replace")
remote = Remote(sys.argv[1])
print(f"size {remote.size}")
with zipfile.ZipFile(io.BufferedReader(remote, 1 << 18)) as z:
    for e in z.infolist():
        print(f"{e.file_size:>12} {'stored' if not e.compress_type else 'packed'} {e.filename}")
    for name in sys.argv[2:]:
        print(f"== {name}")
        print(z.read(name).decode("utf-8", "replace")[:4000])
