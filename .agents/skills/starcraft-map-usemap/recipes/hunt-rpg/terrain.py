"""지형: 높은 바위산을 깎아 낸 골짜기. 구역·길·빈터 목록에서 모양이 나온다.

구역이나 길을 game.json 에 한 줄 더하면 그 자리가 파인다. 좌표는 타일이다.
"""
from __future__ import annotations

import math
import os
import random
from collections import deque

BASE, OPEN = "High Dirt", "Dirt"      # 못 오르는 산, 걷는 골짜기
ON_HILL = ("High Sand Dunes", "High Crags")
ROAD = 4.8                            # 길 한쪽 폭
NARROW = 2.7                          # 벽이 서는 목의 한쪽 폭


def _near(x, y, line):
    best = 1e9
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def _wobble(seed):
    rng = random.Random(seed)
    waves = [(rng.uniform(.12, .42), rng.uniform(.12, .42), rng.uniform(0, 6.3)) for _ in range(6)]
    return lambda x, y: sum(math.sin(a * x + b * y + c) for a, b, c in waves) / 6


def layers(game):
    """칠할 차례대로 (지형 이름, 칸 집합)."""
    size = game["size"]
    edge, patch, hill = _wobble(3), _wobble(11), _wobble(23)
    walls = [z["wall"]["at"] for z in game["zones"] if "wall" in z]
    blobs = [(z["at"], z["radius"], z.get("floor")) for z in game["zones"]]
    blobs += [(c["at"], c["radius"], c.get("floor")) for c in game["clearings"]]
    low, paint, tops, rocks = set(), {}, {n: set() for n in ON_HILL}, set()
    keep = [c for z in game["zones"] for c in z["camps"] + [z["lair"]]]
    for y in range(size):
        for x in range(size):
            w = 2.2 * edge(x, y)
            room = max(r + w - math.dist((x, y), at) for at, r, _ in blobs)
            # 벽 둘레에서는 물결을 끄고 길을 좁힌다
            pinch = min((math.dist((x, y), at) for at in walls), default=99)
            wide = NARROW if pinch < 5 else ROAD + min(1, (pinch - 5) / 4) * w * .5
            road = max(wide - _near(x, y, line) for line in game["roads"])
            if max(room, road) > 0 and 5 <= x < size - 5 and 4 <= y < size - 4:
                low.add((x, y))
                for at, r, floor in blobs:
                    d = math.dist((x, y), at)
                    if floor and floor != OPEN and d < r - 2.5 + w and patch(x, y) > -.28:
                        paint.setdefault(floor, set()).add((x, y))
                # 빈터 한가운데의 바위섬. 싸울 때 등질 곳이 된다
                far = min(math.dist((x, y), k) for k in keep)
                if any(z["radius"] - 4 > math.dist((x, y), z["at"]) for z in game["zones"]) \
                        and far > 5.2 and _near_roads(x, y, game) > 4.4 and patch(x + 40, y) > .12:
                    rocks.add((x, y))
            elif max(room, road) < -3.5:
                h = hill(x, y)
                if h > .22:
                    tops[ON_HILL[0]].add((x, y))
                elif h < -.26:
                    tops[ON_HILL[1]].add((x, y))
    out = [(OPEN, low)] + [(name, cells) for name, cells in paint.items()]
    return out + [(name, cells) for name, cells in tops.items()] + [("Tar", rocks)]


def _near_roads(x, y, game):
    return min(_near(x, y, line) for line in game["roads"])


def draw(cli, game):
    types = cli.terrain_types()
    for name, cells in layers(game):
        if name not in types:
            raise ValueError(f"이 타일셋에는 없는 지형입니다: {name}")
        # ISOM 마름모의 중심은 x 가 짝수이고 (x/2 + y) 가 짝수인 곳이다
        cli.isom_batch([(x, y, types[name], 1) for x, y in sorted(cells, key=lambda c: (c[1], c[0]))
                        if x % 2 == 0 and (x // 2 + y) % 2 == 0])


def build_grid(cli, tileset, size):
    """타일마다 지을 수 있으면 높이, 아니면 None."""
    import scmap
    props = scmap.tileset_tiles(cli, tileset)
    rows = cli.tiles(0, 0, size, size)
    return [[(props[v][0] if v in props and props[v][1] and props[v][2] else None) for v in row] for row in rows]


def flat(build, x, y, wide, high):
    """왼쪽 위 타일이 (x, y) 인 네모가 한 높이의 지을 수 있는 땅인가."""
    if x < 0 or y < 0 or y + high > len(build) or x + wide > len(build[0]):
        return False
    seen = {build[y + j][x + i] for j in range(high) for i in range(wide)}
    return len(seen) == 1 and None not in seen


def wall_line(grid, build, at, reach=9):
    """길목을 막는 2x2 건물들의 왼쪽 위 타일. 지을 수 있는 땅만 쓰고, 정말 막히는 줄을 고른다."""
    x0, y0 = at
    x_lo, x_hi = max(0, x0 - reach), min(len(build[0]), x0 + reach)
    best = None
    for dy in sorted(range(-5, 6), key=abs):
        y = y0 + dy
        for first in (0, 1):
            line, x = [], x_lo + first
            while x < x_hi:
                if flat(build, x, y, 2, 2):
                    line.append((x, y))
                    x += 1
                x += 1
            # 끝이 덜 막히면 위아래로 한두 칸 어긋난 자리에 더 세운다
            for step in (1, -1, 2, -2):
                for x in range(x_lo, x_hi):
                    if line and flat(build, x, y + step, 2, 2) and not any(
                            abs(x - a) < 2 and abs(y + step - b) < 2 for a, b in line) \
                            and (x < min(a for a, _ in line) or x > max(a for a, _ in line)):
                        line.append((x, y + step))
            if line and (best is None or len(line) < len(best)) and _sealed(grid, line, x0, y0, reach):
                best = line
    if not best:
        raise ValueError(f"벽 자리 {at} 의 길을 막을 수 없습니다. 세로로 뻗은 좁은 목에 두세요")
    for spot in list(best):                   # 없어도 막히는 것은 뺀다
        rest = [s for s in best if s != spot]
        if rest and _sealed(grid, rest, x0, y0, reach):
            best = rest
    return sorted(best)


def _sealed(grid, line, x0, y0, reach):
    """목 둘레만 오려서, 위쪽 끝에서 아래쪽 끝으로 못 넘어가는지 본다."""
    top, bottom = max(0, y0 - reach), min(len(grid) // 4, y0 + reach)
    left, right = max(0, x0 - reach), min(len(grid[0]) // 4, x0 + reach)
    part = [row[left * 4:right * 4] for row in grid[top * 4:bottom * 4]]
    boxes = [((x - left) * 32 + 8, (y - top) * 32 + 8, (x - left) * 32 + 56, (y - top) * 32 + 56) for x, y in line]
    starts = [(i * 8, 8) for i in range(1, len(part[0]) - 1)]
    seen = set()
    for spot in starts:
        cell = (spot[0] // 8, 1)
        if cell not in seen and all(part[j][cell[0] + i] for j in range(3) for i in (-1, 0, 1)):
            seen |= reach_map(part, spot, boxes)
    return bool(seen) and max(y for _, y in seen) < len(part) - 3


def reach_map(grid, start, blocks=(), body=3):
    """body x body 미니타일(8픽셀) 몸집이 start(픽셀)에서 갈 수 있는 칸들."""
    high, wide = len(grid), len(grid[0])
    free = [bytearray(row) for row in grid]
    for left, top, right, bottom in blocks:
        for y in range(max(0, top // 8), min(high, (bottom + 7) // 8)):
            for x in range(max(0, left // 8), min(wide, (right + 7) // 8)):
                free[y][x] = 0
    half = body // 2

    def fits(x, y):
        return (half <= x < wide - half and half <= y < high - half
                and all(free[y + j][x + i] for j in range(-half, half + 1) for i in range(-half, half + 1)))
    first = (start[0] // 8, start[1] // 8)
    seen, line = {first}, deque([first])
    while line:
        x, y = line.popleft()
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if (nx, ny) not in seen and fits(nx, ny):
                seen.add((nx, ny))
                line.append((nx, ny))
    return seen


def settle(area, at, room, limit=9, away=()):
    """at 가까이에서 room x room 타일이 통째로 닿는 곳의 가운데 타일. area 는 reach_map 의 결과다."""
    best = None
    for dy in range(-limit, limit + 1):
        for dx in range(-limit, limit + 1):
            far = math.hypot(dx, dy)
            if best and far >= best[0]:
                continue
            x, y = at[0] + dx, at[1] + dy
            if any(math.dist((x, y), a) < gap for a, gap in away):
                continue
            left, top = int(4 * (x + .5 - room / 2)), int(4 * (y + .5 - room / 2))
            if all((left + i, top + j) in area for j in range(1, 4 * room - 1) for i in range(1, 4 * room - 1)):
                best = (far, [x, y])
    if not best:
        raise ValueError(f"{at} 둘레에 {room}x{room} 타일만큼 빈 땅이 없습니다")
    return best[1]


def paste(cli, lines):
    """유닛·두대드·로케이션을 한 번에 붙인다. 하나씩 부르면 맵을 백 번 넘게 여닫는다."""
    path = cli.path + ".objects"
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"splash-objects 1\n{cli.info()['width']} {cli.info()['height']}\n" + "\n".join(lines) + "\n")
        cli.edit("object", "paste", cli.path, "0", "0", path, "--install", cli.install)
    finally:
        if os.path.exists(path):
            os.unlink(path)


def decorate(cli, game, keep_clear, want):
    """골짜기 바닥에 바닥과 같은 갈래의 잔해를 흩는다. 걷기를 막지 않는 것만 쓴다."""
    import scmap
    size, tileset, rng = game["size"], game["tileset"], random.Random(game.get("seed", 5))
    names, safe = scmap.group_terrain_name(tileset), scmap.doodad_walk_table(tileset)
    rows = cli.tiles(0, 0, size, size)
    kinds = {}
    for d in cli.doodad_catalogue():
        if safe.get(d["id"], {}).get("walk") and safe[d["id"]].get("tiles", 0) > 0 and d["w"] * d["h"] <= 12:
            kinds.setdefault(d["kind"], []).append(d)
    taken = set()
    for left, top, right, bottom in keep_clear:
        taken |= {(x, y) for y in range(top, bottom) for x in range(left, right)}
    cells = [(x, y) for y in range(3, size - 3) for x in range(3, size - 3)]
    rng.shuffle(cells)
    out, area = [], 0
    for x, y in cells:
        kind = names.get(rows[y][x] >> 4)
        # 산 위에는 성기게 놓아 골짜기가 먼저 눈에 띄게 한다
        if not kinds.get(kind) or (kind.startswith("High") and rng.random() < .8):
            continue
        d = rng.choice(kinds[kind])
        under = [(x + i, y + j) for j in range(d["h"]) for i in range(d["w"])]
        if any(c in taken or c[0] >= size or c[1] >= size or names.get(rows[c[1]][c[0]] >> 4) != kind for c in under):
            continue
        taken |= set(under)
        out.append(f"doodad {(2 * x + d['w']) * 16} {(2 * y + d['h']) * 16} {d['id']} 11 1")
        area += len(under)
        if area >= want:
            break
    if out:
        paste(cli, out)
        cli.edit("doodad", "to-terrain", cli.path, "--install", cli.install)
    return len(out)
