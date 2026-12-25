#!/usr/bin/env python3
"""만든 맵을 눈으로 보기: python3 picture.py 맵.scx 그림.png

CLI 의 render 는 한 변 128타일까지만 그린다. 긴 맵은 지형과 유닛을 128타일씩 옮겨 그린 뒤 붙인다. 네 배로 줄인다(타일 하나가 8픽셀).
"""
import os
import struct
import sys
import tempfile
import zlib

from recipe import CliError, scmap

STEP, SMALL = 128, 4


def ppm(path):
    with open(path, "rb") as f:
        data = f.read()
    _kind, w, h, _top = data.split(maxsplit=4)[:4]
    return int(w), int(h), data[-int(w) * int(h) * 3:]


def shrink(w, h, rgb):
    """SMALL 칸마다 하나씩 뽑는다. 줄마다 RGB 바이트를 돌려준다."""
    rows = []
    for y in range(0, h, SMALL):
        line = rgb[y * w * 3:(y + 1) * w * 3]
        out = bytearray(w // SMALL * 3)
        for c in range(3):
            out[c::3] = line[c::3 * SMALL]
        rows.append(bytes(out))
    return rows


def part(cli, tmp, x, y, w, h, tileset):
    """(x, y) 부터 w x h 타일을 새 맵에 옮겨 그린다."""
    run = cli.run
    tiles, things, small, full, image = (os.path.join(tmp, f"{x}-{y}.{e}") for e in ("tiles", "objects", "scx", "full.scx", "ppm"))
    run("terrain", "copy", cli.path, str(x), str(y), str(w), str(h), tiles)
    scmap.new_map(small, w, h, tileset, melee=False)
    run("terrain", "paste", small, "0", "0", tiles, "-o", small + ".t.scx")
    run("object", "copy", cli.path, str(x), str(y), str(w), str(h), things, "--units", "--sprites")
    try:
        run("object", "paste", small + ".t.scx", "0", "0", things, "-o", full)
    except CliError:        # 옮길 유닛이 없는 조각
        full = small + ".t.scx"
    run("render", full, cli.install, image, "--units")
    return shrink(*ppm(image))


def main(path, out):
    cli = scmap.Cli(path)
    info = cli.info()
    w, h, tileset = info["width"], info["height"], info["tileset_id"]
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for y in range(0, h, STEP):
            parts = [part(cli, tmp, x, y, min(STEP, w - x), min(STEP, h - y), tileset) for x in range(0, w, STEP)]
            rows += [b"".join(line) for line in zip(*parts)]

    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))
    with open(out, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", len(rows[0]) // 3, len(rows), 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(b"".join(b"\0" + r for r in rows))) + chunk(b"IEND", b""))
    print(f"그렸습니다: {out} ({w}x{h} 타일)")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(*sys.argv[1:])
