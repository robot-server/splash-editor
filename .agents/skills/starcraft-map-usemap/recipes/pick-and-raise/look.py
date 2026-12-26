#!/usr/bin/env python3
"""맵을 그림으로 본다. CLI 가 못 그리는 128칸 넘는 맵은 잘라서 그린 뒤 한 장으로 잇는다.

    python3 look.py 맵.scx 그림.ppm
"""
from __future__ import annotations

import os
import struct
import sys
import tempfile

import recipe
import scmap

SIDE = 128


def crop(sections, x0, y0, w, h):
    """(x0, y0) 부터 w×h 만 남긴 CHK. 그림에 쓰는 칸만 맞추므로 보기용이다."""
    dim = next(b for n, b in sections if bytes(n) == b"DIM ")
    full = struct.unpack("<HH", dim[:4])[0]
    out = []
    for name, body in sections:
        n = bytes(name)
        if n == b"DIM ":
            body = struct.pack("<HH", w, h)
        elif n in (b"MTXM", b"TILE"):
            body = b"".join(body[((y0 + y) * full + x0) * 2:((y0 + y) * full + x0 + w) * 2] for y in range(h))
        elif n == b"ISOM":
            body = bytes((w // 2 + 1) * (h + 1) * 8)
        elif n == b"MASK":
            body = b"\xff" * (w * h)
        elif n == b"DD2 ":
            body = b""
        elif n in (b"UNIT", b"THG2"):
            size, at = (36, 4) if n == b"UNIT" else (10, 2)
            rows = []
            for i in range(0, len(body) // size * size, size):
                row = bytearray(body[i:i + size])
                x, y = struct.unpack_from("<HH", row, at)
                x, y = x - x0 * 32, y - y0 * 32
                if 0 <= x < w * 32 and 0 <= y < h * 32:
                    struct.pack_into("<HH", row, at, x, y)
                    rows.append(bytes(row))
            body = b"".join(rows)
        out.append([name, bytearray(body)])
    return out


def read_ppm(path):
    with open(path, "rb") as f:
        assert f.readline().strip() == b"P6"
        w, h = map(int, f.readline().split())
        f.readline()
        return w, h, f.read()


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    src, dst = sys.argv[1:]
    cli, home = scmap.find_cli(), scmap.find_install()
    import subprocess
    run = lambda *a: subprocess.run([cli, *a], check=True, stdout=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    with tempfile.TemporaryDirectory() as box:
        raw = os.path.join(box, "a.chk")
        run("chk", src, raw)
        with open(raw, "rb") as f:
            sections = recipe.chk_read(f.read())
        w, h = struct.unpack("<HH", next(b for n, b in sections if bytes(n) == b"DIM ")[:4])
        canvas = bytearray(w * 32 * h * 32 * 3)
        for y0 in range(0, h, SIDE):
            for x0 in range(0, w, SIDE):
                pw, ph = min(SIDE, w - x0), min(SIDE, h - y0)
                with open(raw, "wb") as f:
                    f.write(recipe.chk_write(crop(sections, x0, y0, pw, ph)))
                part, ppm = os.path.join(box, "p.scx"), os.path.join(box, "p.ppm")
                run("roundtrip", raw, part)
                run("render", part, home, ppm, "--units")
                iw, ih, data = read_ppm(ppm)
                for y in range(ih):
                    at = ((y0 * 32 + y) * w * 32 + x0 * 32) * 3
                    canvas[at:at + iw * 3] = data[y * iw * 3:(y + 1) * iw * 3]
        with open(dst, "wb") as f:
            f.write(b"P6\n%d %d\n255\n" % (w * 32, h * 32))
            f.write(canvas)
    print(f"{w}x{h} → {dst}")


if __name__ == "__main__":
    main()
