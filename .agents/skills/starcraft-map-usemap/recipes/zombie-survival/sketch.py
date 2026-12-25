#!/usr/bin/env python3
"""지형 밑그림을 그리는 손. 타일을 하나하나 적지 않고 길·물가·언덕을 도형으로 그린다.

    python3 sketch.py types 7                 타일셋 7 의 지형 번호, 걸을 수 있는지, 높이
    python3 sketch.py edge 7 2 5              바닥 2 와 벽(물) 5 를 맞댔을 때 밑그림 몇 칸을 그려야 몇 타일을 걷는지
    python3 sketch.py look 설계.json [첫줄 끝줄]  걸을 수 있는 자리를 글자로 본다 (좌표 찾기)

밑그림 스크립트는 이렇게 쓴다. 예는 examples/old-town-sketch.py 와 snow-mine-sketch.py 다.

    from sketch import Sketch, wave
    g = Sketch(64, 64)                              # 글자 하나 = 2x2 타일. 128x128 맵이면 64x64
    g.blob(24, 32, 15, 14, "w", wave(3, .12))       # 울퉁불퉁한 호수
    g.path([(0, 10), (20, 12), (40, 30)], 1.2, "d") # 꺾이는 길 (너비 약 2.4칸 = 5타일)
    g.block(10, 5, 16, 8, "#")                      # 건물터. 둘을 겹치면 ㄱ자가 된다
    g.save("town.txt", ["설명 한 줄"])
"""
import math
import os
import sys
import tempfile


def wave(bumps, depth=0.12, turn=0.0):
    """둘레를 bumps 번 출렁이게 한다. depth 는 반지름의 몇 할만큼인지."""
    return lambda a: depth * math.sin(bumps * a + turn)


class Sketch:
    def __init__(self, w, h, ground="."):
        self.w, self.h = w, h
        self.rows = [[ground] * w for _ in range(h)]

    def dot(self, x, y, ch):
        if 0 <= x < self.w and 0 <= y < self.h:
            self.rows[y][x] = ch

    def block(self, x0, y0, x1, y1, ch):
        """네모. 양 끝 칸을 모두 칠한다."""
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                self.dot(x, y, ch)

    def path(self, points, half, ch):
        """점을 이은 띠. half 는 너비의 절반이다. 길·강·능선에 쓴다."""
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            n = int(max(abs(x1 - x0), abs(y1 - y0)) * 2) + 1
            for i in range(n + 1):
                x, y = x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n
                for yy in range(int(y - half - 1), int(y + half + 2)):
                    for xx in range(int(x - half - 1), int(x + half + 2)):
                        if max(abs(xx - x), abs(yy - y)) <= half:
                            self.dot(xx, yy, ch)

    def blob(self, cx, cy, rx, ry, ch, edge=None):
        """둥근 덩어리. edge 에 wave(...) 를 주면 가장자리가 출렁인다. 숲·호수·공터에 쓴다."""
        for y in range(self.h):
            for x in range(self.w):
                k = 1 + (edge(math.atan2(y - cy, x - cx)) if edge else 0)
                if ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= k * k:
                    self.dot(x, y, ch)

    def save(self, path, notes=()):
        with open(path, "w", encoding="utf-8") as f:
            f.write("".join(f"; {n}\n" for n in notes) + "\n".join("".join(r) for r in self.rows) + "\n")


def types(tileset):
    from engine import scmap
    table = scmap.terrain_types_table(tileset)
    print("번호  걷기  높이  이름")
    for name, v in sorted(table.items(), key=lambda t: t[1]["index"]):
        with tempfile.TemporaryDirectory() as tmp:
            c = scmap.Cli(os.path.join(tmp, "t.scx"))
            c.run("new", c.path, "64", "64", str(tileset), "--install", c.install, "--terrain", str(v["index"]))
            grid = scmap.walk_grid(c, tileset, 0, 0, 64, 64)
            prop = c._prop_at(32, 32)
        print(f"{v['index']:>4}  {'o' if grid[130][130] else 'x':>4}  {prop[0] if prop else '?':>4}  {name}"
              + ("" if not prop or prop[2] else "   (건물을 못 짓고 물자도 안 놓인다)"))


def edge(tileset, floor, wall):
    """벽 속에 너비 1~7칸짜리 길을 내고 실제로 걸을 수 있는 타일 수를 잰다.

    order 에서 벽을 나중에 칠할 때와 땅을 나중에 칠할 때가 크게 다르다.
    """
    import quality
    import recipe
    print("밑그림에 그린 너비(칸)     " + "".join(f"{n:>4}" for n in range(1, 8)) + "     (한 칸은 2타일)")
    for order, label in (("#", "벽이 나중"), ("#.", "땅이 나중")):
        for way in ("세로", "가로", "비스듬"):
            got = []
            for n in range(1, 8):
                g = Sketch(48, 64, "#")
                for i in range(-64, 128):
                    for k in range(n):
                        g.dot(*{"세로": (20 + k, i), "가로": (i, 30 + k), "비스듬": (i, i + k)}[way], ".")
                d = {"units": {"upgrader": "Terran Engineering Bay"}, "boxes": [], "props": [], "shop": {"desks": []},
                     "map": {"tileset": tileset, "size": [96, 128], "ground": floor, "legend": {"#": wall, ".": floor}, "order": order,
                             "rows": ["".join(r) for r in g.rows]}}
                with tempfile.TemporaryDirectory() as tmp:
                    b = recipe.Builder(os.path.join(tmp, "t.scx"), d)
                    b.terrain()
                    land = quality.Ground(d, b)
                ends = {"세로": ((40 + n, 40), (40 + n, 90)), "가로": ((20, 60 + n), (76, 60 + n)), "비스듬": ((30, 30 + n), (64, 64 + n))}[way]
                got.append(quality.road_widths(land, ends[0], [("길", ends[1])], top=16).get("길", (0,))[0])
            print(f"{label}, {way:<4}  걷는 너비" + "".join(f"{v:>4}" for v in got) + "     타일")
    print("16 은 16타일이 넘거나, 길이 아예 덮여 벽 위가 이어진 것이다. 후자라면 더 넓게 그린다. 모두 16 이면 이 지형은 벽이 못 된다.")


def look(path, first=0, last=None):
    import quality
    import recipe
    d = recipe.load(path)
    with tempfile.TemporaryDirectory() as tmp:
        b = recipe.Builder(os.path.join(tmp, "t.scx"), d)
        b.terrain()
        g = quality.Ground(d, b)
    reach = g.far(d["starts"][0])
    print(".  갈 수 있다   ,  갈 수 있지만 물자는 못 놓는다   o  첫 시작 자리에서 못 간다   #  막힌 땅")
    print("     " + "".join(str(x // 10 % 10) if x % 10 == 0 else " " for x in range(g.w)))
    for y in range(int(first), min(int(last or g.h), g.h)):
        print(f"{y:>4} " + "".join(("." if g.roomy(x, y) else ",") if (x, y) in reach else "o" if g.open[y][x] else "#" for x in range(g.w)))


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "types":
        types(int(sys.argv[2]))
    elif len(sys.argv) == 5 and sys.argv[1] == "edge":
        edge(*map(int, sys.argv[2:]))
    elif len(sys.argv) >= 3 and sys.argv[1] == "look":
        look(*sys.argv[2:5])
    else:
        sys.exit(__doc__)
