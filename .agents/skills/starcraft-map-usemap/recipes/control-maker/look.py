#!/usr/bin/env python3
"""만든 맵을 PNG 로 본다. 렌더 명령은 128칸까지만 그리므로 나눠 그려 이어 붙인다.

    python3 look.py 맵.scx 그림.png                       # 전체 (긴 쪽 1536픽셀쯤)
    python3 look.py 맵.scx 그림.png --tiles 0 0 60 40     # 이 네모만 원래 크기로 (타일)
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import struct
import sys
import tempfile

from ground import scmap
from compare_maps import load as sections

SIDE = 128
spec = importlib.util.spec_from_file_location("preview", os.path.join(os.path.dirname(os.path.realpath(scmap.__file__)), "preview.py"))
preview = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preview)


def tile_map(cli, w: int, h: int, x0: int, y0: int, folder: str) -> str:
    """(x0, y0) 부터 128x128 칸만 담은 임시 맵."""
    chk, out = os.path.join(folder, "piece.chk"), os.path.join(folder, "piece.scx")
    cli.run("chk", cli.path, chk)
    with open(chk, "rb") as f:
        raw = f.read()
    at, new = 0, b""
    while at + 8 <= len(raw):
        name, size = raw[at:at + 4], int.from_bytes(raw[at + 4:at + 8], "little")
        body, at = raw[at + 8:at + 8 + size], at + 8 + size
        if name == b"DIM ":
            body = struct.pack("<HH", SIDE, SIDE)
        elif name in (b"MTXM", b"TILE"):
            rows = [body[((y0 + y) * w + x0) * 2:((y0 + y) * w + min(w, x0 + SIDE)) * 2] if y0 + y < h else b"" for y in range(SIDE)]
            body = b"".join(r.ljust(SIDE * 2, b"\0") for r in rows)
        elif name == b"UNIT":
            keep = b""
            for i in range(0, len(body) - 35, 36):
                x, y = struct.unpack_from("<HH", body, i + 4)
                if x0 * 32 <= x < (x0 + SIDE) * 32 and y0 * 32 <= y < (y0 + SIDE) * 32:
                    keep += body[i:i + 4] + struct.pack("<HH", x - x0 * 32, y - y0 * 32) + body[i + 8:i + 36]
            body = keep
        elif name in (b"THG2", b"DD2 ", b"ISOM", b"MASK", b"TRIG", b"MBRF"):
            continue
        new += name + len(body).to_bytes(4, "little") + body
    with open(chk, "wb") as f:
        f.write(new)
    cli.run("roundtrip", chk, out)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("map")
    ap.add_argument("png")
    ap.add_argument("--tiles", nargs=4, type=int, metavar=("X", "Y", "W", "H"))
    args = ap.parse_args()
    cli = scmap.Cli(args.map)
    w, h = struct.unpack("<HH", sections(args.map)["DIM "])
    box = args.tiles or (0, 0, w, h)
    scale = max(1, -(-max(box[2], box[3]) * 32 // 1600))
    while 32 % scale:
        scale += 1
    unit, sheet = 32 // scale, bytearray(box[2] * box[3] * (32 // scale) ** 2 * 3)
    wide = box[2] * unit
    with tempfile.TemporaryDirectory() as folder:
        for y0 in range(box[1], box[1] + box[3], SIDE):
            for x0 in range(box[0], box[0] + box[2], SIDE):
                ppm = os.path.join(folder, "piece.ppm")
                scmap.Cli(tile_map(cli, w, h, x0, y0, folder)).render(ppm)
                pw, ph, rgb = preview.downscale(*preview.read_ppm(ppm), scale)
                keep = min(pw, wide - (x0 - box[0]) * unit) * 3
                for row in range(min(ph, (box[1] + box[3] - y0) * unit)):
                    at = (((y0 - box[1]) * unit + row) * wide + (x0 - box[0]) * unit) * 3
                    sheet[at:at + keep] = rgb[row * pw * 3:row * pw * 3 + keep]
    preview.write_png(args.png, wide, box[3] * unit, bytes(sheet))
    print(f"{args.png}  {wide}x{box[3] * unit}")


if __name__ == "__main__":
    sys.exit(main())
