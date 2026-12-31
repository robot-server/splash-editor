"""설계의 지형 파일이 쓰는 붓(Kit)과, 다 그린 맵을 재는 자(measure).

설계의 지형 파일은 `paint(kit)` 하나만 가진다. 좌표와 모양은 그 파일과 design.json 에 있다.
붓은 두 가지다. map, zone, lane, outside 는 ISOM 붓이라 가장자리가 비스듬한 절벽이 된다. flat 과 walls 는 타일을 네모로 바로
깔아 곧은 벽과 방이 된다. 하나만 써도 되고, ISOM 을 flush 한 뒤에 flat 을 얹어 섞어도 된다.
"""
from __future__ import annotations

import collections
import importlib.util
import json
import math
import os
import random

import _design  # noqa: F401  스킬의 scripts 폴더를 먼저 연다
import check_map
import compare_maps
import scmap
from _design import CliError, path_length

TILESETS = {"Badlands": 0, "Space": 1, "Ashworld": 3, "Jungle": 4, "Desert": 5, "Ice": 6, "Twilight": 7}
MINI = 4                                # 타일 하나는 걷기 칸 4x4
VOID = None                             # flat 에 이름 대신 주면 아무것도 없는 검은 칸을 깐다. 못 걷는다
# 타일셋마다 벽으로 쓰는 건물 앞면의 타일 그룹 (왼쪽, 오른쪽). zombie-survival/rooms.py 에서 가져왔다.
# 그 아래 받침 그림(왼쪽 379·435, 오른쪽 372·428)은 조금 걸을 수 있어 옆으로 샌다. 그래서 쓰지 않는다.
WALLS = {0: (377, 370), **{n: (433, 426) for n in (4, 5, 6, 7)}}
SIGN_NEAR = 5                           # 값을 보여 줄 미네랄은 비콘에서 이 안에 둔다 (타일)


def to_path(path, x, y):
    """점에서 닫힌 길까지의 거리 (타일)."""
    best = 1e9
    for (ax, ay), (bx, by) in zip(path, path[1:] + path[:1]):
        dx, dy = bx - ax, by - ay
        t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def inside(poly, x, y):
    """점이 다각형 안에 있는가."""
    hit = False
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            hit = not hit
    return hit


def in_box(b, x, y, pad=0):
    return b[0] - pad <= x < b[2] + pad and b[1] - pad <= y < b[3] + pad


class Kit:
    """지형 파일에 넘기는 붓. where(x, y) 가 참인 칸을 칠한다."""

    def __init__(self, d, cli, tileset):
        self.d, self.cli, self.tileset = d, cli, tileset
        self.w, self.h = d.map["size"]
        self.rng = random.Random(d.map.get("seed", 1))
        self.names = {k.lower(): v for k, v in cli.terrain_types().items()}
        self.path = [tuple(p) for p in d.zone["path"]]
        self.strokes = []

    def terrain(self, name):
        if name.lower() not in self.names:
            raise CliError(f"이 타일셋에 없는 지형 {name}. 있는 것: {', '.join(self.names)}")
        return self.names[name.lower()]

    def map(self, name, where):
        """맵 좌표로 칠한다."""
        n = self.terrain(name)
        self.strokes += [(x, y, n, 1) for y in range(self.h) for x in range(0, self.w, 2) if where(x + 1, y + .5)]

    def zone(self, name, where, down=0):
        """구역 좌표로 칠한다. 모든 구역에 뒤집어 가며 똑같이 칠한다. down 은 화면 아래로 밀 칸 수다."""
        n, (zw, zh) = self.terrain(name), self.d.zone["size"]
        for z in self.d.zones:
            f, (ox, oy) = z.get("flip", ""), z["at"]
            for y in range(oy, oy + zh):
                for x in range(ox + ox % 2, ox + zw, 2):
                    lx, ly = x + 1 - ox, y + .5 - oy - down      # 붓은 두 칸 폭이라 가운데가 x + 1 이다
                    if where(zw - lx if "h" in f else lx, zh - ly if "v" in f else ly):
                        self.strokes.append((x, y, n, 1))

    def lane(self, name, width, down=0):
        """적이 도는 길을 따라 칠한다.

        절벽은 화면 위쪽보다 아래쪽을 더 두껍게 먹는 타일셋이 있다. 길이 위로 쏠려 막히면 down 으로 내린다.
        """
        self.zone(name, lambda x, y: to_path(self.path, x, y) <= width / 2, down)

    def in_zone(self, x, y, pad=0):
        zw, zh = self.d.zone["size"]
        return any(in_box((z["at"][0], z["at"][1], z["at"][0] + zw, z["at"][1] + zh), x, y, pad) for z in self.d.zones)

    def outside(self, name, room_pad=1, zone_pad=0, wave=1.2):
        """방과 구역이 아닌 곳을 모두 칠한다. 방끼리 걸어서 못 오가게 물이나 우주를 두를 때 쓴다.

        방의 둘레는 wave 칸만큼 물결져서 네모로 보이지 않는다.
        """
        rooms = list(self.d.rooms().values())

        def where(x, y):
            if self.in_zone(x, y, zone_pad):
                return False
            sway = room_pad + wave * (math.sin(x / 2.3 + y / 3.7) + math.sin(y / 2.9 - x / 5.1)) / 2
            return not any(in_box(b, x, y, sway) for b in rooms)
        self.map(name, where)

    def flush(self):
        """모아 둔 붓질을 맵에 놓는다. 앞에 칠한 것 위에 뒤에 칠한 것이 얹힌다."""
        self.cli.isom_batch(self.strokes)
        self.strokes = []
        # CLI 는 같은 붓질에도 그림 변종을 매번 새로 뽑고, 절벽은 변종마다 걸을 수 있는 칸이 다르다.
        # 설계의 seed 로 다시 뽑아 같은 설계에서 늘 같은 맵이 나오게 한다.
        scmap.settle_tile_variants(self.cli, self.tileset, self.rng.random())

    def _cells(self, where, zone):
        """where 가 참인 칸. zone 이면 구역 좌표로 묻고 구역마다 뒤집어 가며 되풀이한다."""
        if not zone:
            return [(x, y) for y in range(self.h) for x in range(self.w) if where(x + .5, y + .5)]
        zw, zh = self.d.zone["size"]
        return [(ox + x, oy + y) for z in self.d.zones for f, (ox, oy) in [(z.get("flip", ""), z["at"])] for y in range(zh) for x in range(zw)
                if where(zw - x - .5 if "h" in f else x + .5, zh - y - .5 if "v" in f else y + .5)]

    def flat(self, name, where, zone=False):
        """바닥 타일을 칸 모양 그대로 깐다. 절벽도 물결도 안 생긴다. name 이 VOID 면 검은 빈칸이라 벽 노릇을 한다."""
        rows = self.cli.tiles(0, 0, self.w, self.h)
        if name is not VOID:
            tiles = scmap.tileset_tiles(self.cli, self.tileset)
            pair = [g for g, n in sorted(scmap.group_terrain_name(self.tileset).items()) if n.lower() == name.lower()][:2]
            pool = scmap._pair_variants(tiles, *pair) if len(pair) == 2 else []
            if not pool:
                raise CliError(f"{name} 에는 평평한 바닥 그림이 없습니다. 있는 것: {', '.join(sorted(set(scmap.group_terrain_name(self.tileset).values())))}")
            plain = [v for v in pool if v < 5] or pool       # 뒤 번호는 빗금이나 얼룩이 있는 무늬라 드물게만 쓴다
        seed = self.rng.random()
        for x, y in self._cells(where, zone):
            rng = random.Random(f"{seed}:{x // 2}:{y}")      # 바닥 그림은 가로 두 칸이 한 짝이라 같은 번호를 쓴다
            rows[y][x] = 0 if name is VOID else pair[x % 2] << 4 | rng.choice(plain if rng.random() < .9 else pool)
        self.cli.paste_tiles(0, 0, rows)

    def walls(self, boxes, zone=False):
        """건물 벽으로 상자를 채운다. 못 걷는다. 왼쪽 끝과 너비가 짝수여야 그림이 이어진다."""
        if self.tileset not in WALLS:
            raise CliError(f"{self.d.map['tileset']} 에는 벽으로 쓸 건물 그림이 없습니다. flat(VOID, ...) 으로 비우거나 ISOM 절벽을 쓰세요")
        left, right = WALLS[self.tileset]
        tiles, rows = scmap.tileset_tiles(self.cli, self.tileset), self.cli.tiles(0, 0, self.w, self.h)
        looks = [v for v in range(16) if all(tiles.get(g << 4 | v) and not tiles[g << 4 | v][4] for g in (left, right))][:4]
        for b in [self.d.box(p, b) for p in self.d.humans for b in boxes] if zone else boxes:
            x0, y0, x1, y1 = map(int, b)
            if x0 % 2 or x1 % 2:
                raise CliError(f"벽 {b}: 왼쪽 끝과 오른쪽 끝은 짝수여야 합니다")
            look = {x: self.rng.choice(looks) for x in range(x0 // 2, x1 // 2)}
            for y in range(y0, y1):
                for x in range(x0, x1):
                    rows[y][x] = (right if x % 2 else left) << 4 | look[x // 2]
        self.cli.paste_tiles(0, 0, rows)

    def floor(self, name, boxes):
        """평평한 바닥 그림을 상자 모양 그대로 깐다. 비콘과 조합 자리를 눈에 띄게 할 때 쓴다."""
        tiles, names = scmap.tileset_tiles(self.cli, self.tileset), scmap.group_terrain_name(self.tileset)
        # 바닥 그림은 짝수 칸과 홀수 칸이 한 짝이다. 같은 변종 번호로 깔아야 그림이 이어진다.
        good = {t for t, p in tiles.items() if names.get(t >> 4, "").lower() == name.lower()
                and p[4] == 0xffff and t % 16 < 14}
        pool = [t for t in sorted(good) if (t >> 4) % 2 == 0 and t + 16 in good]
        if not pool:
            raise CliError(f"{name} 에는 평평한 바닥 그림이 없습니다")
        for x0, y0, x1, y1 in boxes:
            x0, y0, x1, y1 = math.floor(x0), math.floor(y0), math.ceil(x1), math.ceil(y1)
            # 절벽을 덮으면 그 자리로 길이 뚫린다. 다 걸을 수 있는 칸에만 깐다.
            old = self.cli.tiles(x0, y0, x1 - x0, y1 - y0)
            for row in old:
                pick = {k: self.rng.choice(pool) for k in range(x0 // 2, x1 // 2 + 1)}
                for i, t in enumerate(row):
                    if tiles.get(t, (0,) * 5)[4] == 0xffff:
                        row[i] = pick[(x0 + i) // 2] + (x0 + i) % 2 * 16
            self.cli.paste_tiles(x0, y0, old)

    def pads(self, zone_floor, merge_floor, common_floor):
        """구역의 비콘 밑, 조합 방, 방마다 있는 비콘 밑에 다른 바닥을 깐다."""
        d, c = self.d, self.d.common_boxes()
        self.floor(zone_floor, [d.box(p, b) for p in d.humans for k, b in d.zone_boxes().items() if k == "hold" or k.startswith("do ")])
        self.floor(merge_floor, [c[k] for k in ("mix", "arrive") if k in c])
        self.floor(common_floor, [b for k, b in c.items() if k.startswith(("draw", "shop", "pick", "exit", "gift", "send", "mode"))])

    def decorate(self, share=.05):
        """길과 비콘을 피해 맵의 share 만큼 두대드를 흩고, 같은 그림이 되풀이되지 않게 섞는다.

        걷기를 안 막는 두대드만 쓰고, 밑에 깔린 지형과 같은 갈래만 놓는다. 걷기 경계에 가까운 자리를
        먼저 채운다. 실제 유즈맵의 두대드도 경계에 몰려 있다.
        """
        d, rng = self.d, self.rng
        stock, names = doodads(self.tileset), scmap.group_terrain_name(self.tileset)
        rows = self.cli.tiles(0, 0, self.w, self.h)
        table = scmap.tileset_tiles(self.cli, self.tileset)
        full = [[table.get(t, (0,) * 5)[4] == 0xffff for t in row] for row in rows]
        busy = [d.box(p, b) for p in d.humans for k, b in d.zone_boxes().items() if k != "arena"]
        busy += list(d.common_boxes().values())
        taken = {(x, y) for b in busy for y in range(math.floor(b[1]) - 1, math.ceil(b[3]) + 1)
                 for x in range(math.floor(b[0]) - 1, math.ceil(b[2]) + 1)}
        # 길 가운데는 비워 둔다. 걷기를 안 막아도 적이 그림에 가린다.
        for p in d.humans:
            taken |= {(int(x) + i, int(y) + j) for x, y in lane_points(d, p, 1) for i in (-1, 0, 1) for j in (-1, 0, 1)}
        near = lambda x, y: any(not full[j][i] for j in range(max(0, y - 2), min(self.h, y + 3))
                                for i in range(max(0, x - 2), min(self.w, x + 3)))
        spots = [(x, y) for y in range(self.h) for x in range(0, self.w, 2) if full[y][x]]
        rng.shuffle(spots)
        spots.sort(key=lambda s: not near(*s))
        spots = [s for i, s in enumerate(spots) if i % 2 == 0]
        want, used = share * self.w * self.h, 0
        for x, y in spots:
            kind = names.get(rows[y][x] >> 4)
            if used >= want or not stock.get(kind):
                continue
            cells = [(x + i, y + j, t) for i, j, t in rng.choice(stock[kind])]
            if all(0 <= i < self.w and 0 <= j < self.h and (i, j) not in taken and full[j][i]
                   and names.get(rows[j][i] >> 4) == kind for i, j, _ in cells):
                for i, j, t in cells:
                    rows[j][i] = t
                taken |= {(i, j) for i, j, _ in cells}
                used += len(cells)
        self.cli.paste_tiles(0, 0, rows)
        scmap.scatter_tile_variants(self.cli, self.tileset, rng)
        # 절벽 그림을 섞다 보면 걸어 오르는 비탈 그림이 끼어든다. 걷기가 달라진 칸은 되돌린다.
        now = self.cli.tiles(0, 0, self.w, self.h)
        same = lambda a, b: a == b or table.get(a) is not None and table.get(a) == table.get(b)
        self.cli.paste_tiles(0, 0, [[b if same(a, b) else a for a, b in zip(p, q)] for p, q in zip(rows, now)])


def doodads(tileset):
    """걷기를 안 막는 작은 두대드의 타일. CLI 로 하나씩 놓으면 0.5초씩 걸려 미리 재 두었다."""
    path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "data", "doodads.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f).get(scmap._TS_NAMES[tileset], {})


def paint(d, path):
    """설계의 지형 파일을 돌려 맵 파일을 만든다."""
    ts = TILESETS.get(d.map["tileset"])
    if ts is None:
        raise CliError(f"모르는 타일셋 {d.map['tileset']}. {', '.join(TILESETS)} 가운데 고르세요")
    cli = scmap.new_map(path, *d.map["size"], ts, terrain=d.map["base"], melee=False)
    file = os.path.join(d.folder, d.map["terrain"])
    if not os.path.exists(file):
        raise CliError(f"지형 파일 {file} 이 없습니다. paint(kit) 를 적은 파이썬 파일을 만드세요")
    spec = importlib.util.spec_from_file_location("design_terrain", file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    kit = Kit(d, cli, ts)
    mod.paint(kit)
    if kit.strokes:
        kit.flush()
    return cli


# --- 재기 ---

class Ground:
    """다 그린 맵의 걷기 격자와, 모의에 넘길 자리."""

    def __init__(self, d, cli):
        self.d, self.tileset = d, TILESETS[d.map["tileset"]]
        self.w, self.h = d.map["size"]
        self.rows = cli.tiles(0, 0, self.w, self.h)
        table = scmap.tileset_tiles(cli, self.tileset)
        self.elev = [[table.get(t, (0,))[0] for t in row] for row in self.rows]
        self.grid = scmap.walk_grid(cli, self.tileset, 0, 0, self.w, self.h)
        self.doodad_tiles = sum(t >> 4 >= 1024 for row in self.rows for t in row)

    def walk(self, x, y):
        mx, my = int(x * MINI), int(y * MINI)
        return 0 <= my < len(self.grid) and 0 <= mx < len(self.grid[0]) and self.grid[my][mx]

    def fits(self, x, y, r=1):
        """몸집이 있는 유닛이 (x, y) 에 설 수 있는가. r 은 걷기 칸(8픽셀) 단위 반지름."""
        return all(self.walk(x + i / MINI, y + j / MINI) for i in range(-r, r + 1) for j in range(-r, r + 1))

    def flood(self, x, y):
        """그 자리에서 걸어갈 수 있는 걷기 칸."""
        start = scmap.nearest_walkable(self.grid, int(x * MINI), int(y * MINI), 4)
        if start is None:
            return set()
        seen, todo = {start}, collections.deque([start])
        while todo:
            cx, cy = todo.popleft()
            for n in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                if n not in seen and 0 <= n[1] < len(self.grid) and 0 <= n[0] < len(self.grid[0]) and self.grid[n[1]][n[0]]:
                    seen.add(n); todo.append(n)
        return seen


def center(b):
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def cell(p):
    return int(p[0] * MINI), int(p[1] * MINI)


def lane_points(d, p, step=.5):
    """길 가운데 선 위의 점. 모의와 검사가 함께 쓴다."""
    pts, out = [d.place(p, *q) for q in d.zone["path"]], []
    for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
        n = max(1, round(math.hypot(bx - ax, by - ay) / step))
        out += [(ax + (bx - ax) * i / n, ay + (by - ay) * i / n) for i in range(n)]
    return out


def stands(d, g, p, home):
    """방어 유닛이 설 수 있는 칸을 길이 많이 닿는 차례로 (타일 좌표)."""
    boxes, lane = d.zone_boxes(), lane_points(d, p, 1)
    busy = [d.box(p, b) for k, b in boxes.items() if k in ("hold", "core", "house", "pylon") or k.startswith(("need", "up ", "do "))]
    x0, y0, x1, y1 = map(int, d.box(p, boxes["arena"]))
    out = []
    for y in range(y0, y1):
        for x in range(x0, x1):
            c = (x + .5, y + .5)
            if cell(c) in home and g.fits(*c) and not any(in_box(b, *c) for b in busy):
                out.append((sum(math.dist(c, q) <= 6 for q in lane), c))
    out.sort(key=lambda s: -s[0])
    return [c for _, c in out]


def reach(d, spots, p, tiles):
    """앞쪽 자리 16곳에서 사거리 tiles 로 길이 얼마나 덮이는가 (0~1)."""
    lane, front = lane_points(d, p, 1), spots[:16]
    return sum(math.dist(s, q) <= tiles + .4 for s in front for q in lane) / max(1, len(front)) / len(lane)


# 기준값. 근거는 NOTES.md 의 "검사 기준값" 에 있다.
MIN_STANDS, MIN_LANE, MAX_UNFAIR = 40, 70, {4: .25, 6: .12, 8: .12}
MIN_FRONT = 12                          # 사거리마다 길에 닿는 자리
MIN_GROUPS, MIN_DOODADS = 3, .003


def measure(d, cli):
    """맵을 재서 (자리마다의 방어 칸, 잘못 목록, 잰 값) 을 돌려준다."""
    g, bad, note = Ground(d, cli), [], {}
    boxes, spots, covers = d.zone_boxes(), [], []
    common = d.common_boxes()
    # 방 안은 이어지고, 방 밖으로는 못 나가야 한다. 나갈 수 있으면 유닛이 남의 길가까지 걸어간다.
    floors = {}
    for room, box in d.rooms().items():
        inside_ = [(k, b) for k, b in common.items() if k.rstrip("0123456789") in _design.ROOMS[room]]
        floors[room] = g.flood(*center(inside_[0][1]))
        for k, b in inside_[1:]:
            if cell(center(b)) not in floors[room]:
                bad.append(f"{room} 방의 {inside_[0][0]} 에서 {k} 로 걸어갈 수 없습니다. 지형 파일에서 길을 잇거나 자리를 옮기세요")
        tight = [k for k, b in inside_ if not g.fits(*center(b), r=2)]
        if tight:
            bad.append(f"{room} 방의 {', '.join(tight)} 에 유닛이 설 수 없습니다. 방 가장자리에서 안쪽으로 옮기거나 kit.outside 의 room_pad 를 키우세요")
        out = next((c for c in floors[room] if not in_box(box, c[0] / MINI, c[1] / MINI, 4)), None)
        if out:
            bad.append(f"{room} 방에서 ({out[0] // MINI}, {out[1] // MINI}) 까지 걸어 나갈 수 있습니다. 물·우주·절벽으로 둘러막으세요")
    plaza = set().union(*floors.values())
    if "boss" in common:
        x0, y0, x1, y1 = common["boss"]
        ring = [(x, y) for x in range(int(x0) - 3, int(x1) + 4) for y in range(int(y0) - 3, int(y1) + 4)]
        if sum(cell((x, y)) in plaza for x, y in ring) < len(ring) * .7:
            bad.append("보스 둘레가 좁아 유닛이 둘러서지 못합니다. 둘레 3칸을 걷는 바닥으로 비우세요")
        # 트리거로 만드는 건물은 못 짓는 바닥이면 안 나온다
        for b in d.buildings:
            for x, key in ((b, "boss"), (b.get("guard"), "guard")):
                at = tuple(map(int, center(common[key]))) if x else None
                if x and cli.nearest_legal(x["unit"], *at, g.w, g.h) != at:
                    bad.append(f"common.{key} 의 바닥에는 건물을 못 지어 {d.name(x['id'])} 이 안 나옵니다. 그 자리만 짓는 바닥으로 칠하세요 (NOTES.md 의 바닥 표)")
    length = path_length(d.zone["path"])
    if length < MIN_LANE:
        bad.append(f"길 한 바퀴가 {length:.0f}칸입니다. {MIN_LANE}칸 이상으로 늘려야 쌓인 적이 보이고 자리 고민이 생깁니다")

    for p in d.humans:
        who = f"{p}번 구역"
        pts = lane_points(d, p, .25)
        stuck = next((q for q in pts if not g.fits(*q, r=2)), None)
        if stuck:
            bad.append(f"{who}: 길이 ({stuck[0]:.0f}, {stuck[1]:.0f}) 에서 막혔거나 좁습니다. 적이 멈춰 섭니다. "
                       "path 를 옮기거나 지형 파일의 lane 폭을 넓히세요")
        home = g.flood(*center(d.box(p, boxes[d.anchor])))
        if any(cell(q) in home for q in pts):
            bad.append(f"{who}: 단에서 길로 걸어 내려갈 수 있습니다. 방어 유닛이 길을 막습니다. 절벽이나 물로 완전히 끊으세요")
        if home & plaza:
            bad.append(f"{who}: 단에서 함께 쓰는 방으로 걸어 나갈 수 있습니다. 사이를 막으세요")
        for k, b in boxes.items():
            if k == "arena" or k[0] == "c" and k[1:].isdigit():
                continue
            if k in ("core", "house", "pylon") or k.startswith(("need", "up ")):
                b0 = d.box(p, b)
                if not all(g.walk(x + .5, y + .5) for y in range(math.floor(b0[1]), math.ceil(b0[3]))
                           for x in range(math.floor(b0[0]), math.ceil(b0[2]))):
                    bad.append(f"{who}: 건물 자리 {k} 에 절벽이나 물이 걸칩니다. 단 안쪽으로 옮기세요")
                continue
            if cell(center(d.box(p, b))) not in home or not g.fits(*center(d.box(p, b)), r=2):
                bad.append(f"{who}: {k} 자리로 걸어갈 수 없습니다. 단 안의 빈 바닥으로 옮기세요")
        high = [g.elev[int(y)][int(x)] for x, y in map(lambda k: center(d.box(p, boxes[k])), (d.anchor, "out"))]
        low = [g.elev[int(y)][int(x)] for x, y in pts]
        if min(high) < max(low):
            bad.append(f"{who}: 단이 길보다 낮습니다. 낮은 곳에서는 위가 안 보이고 빗나갑니다. 단을 같은 높이나 더 높게 하세요")
        s = stands(d, g, p, home)
        spots.append(s)
        if len(s) < MIN_STANDS:
            bad.append(f"{who}: 유닛이 설 칸이 {len(s)}개입니다. {MIN_STANDS}개 이상 되게 단을 넓히세요")
        covers.append({t: reach(d, s, p, t) for t in (4, 6, 8)} if s else {4: 0, 6: 0, 8: 0})
        # 설계의 유닛이 실제로 길을 칠 수 있는 칸. 유닛이 늘면 앞자리가 모자란다. 절벽이 두꺼우면 짧은 사거리는 어디에도 안 닿는다
        lane = lane_points(d, p, 1)
        for t in sorted({w["range"] // 32 for r in d.defenders for w in d.guns(r)}):
            good = sum(sum(math.dist(c, q) <= t + .4 for q in lane) >= .02 * len(lane) for c in s)
            if good < MIN_FRONT:
                bad.append(f"{who}: 사거리 {t}칸 유닛이 길에 닿는 자리가 {good}칸뿐입니다 ({MIN_FRONT}칸 이상 필요). 길을 단 쪽으로 붙이거나 "
                           "사이의 절벽·물을 얇게 하거나(kit.flat 의 VOID 로 한두 칸), 사거리가 긴 유닛을 쓰세요")
    for t in (4, 6, 8):
        if not any(w["range"] <= t * 32 for r in d.defenders for w in d.guns(r)):
            continue
        got = [c[t] for c in covers]
        if max(got) and (max(got) - min(got)) / max(got) > MAX_UNFAIR[t]:
            bad.append(f"사거리 {t}칸으로 덮는 길이 구역마다 {min(got):.0%}~{max(got):.0%} 로 다릅니다. "
                       "뒤집은 구역의 path 나 단 모양을 맞추세요")
    note["cover"], note["stands"], note["lane"] = covers, [len(s) for s in spots], length
    bad += looks(g, note)
    return spots, bad, note


def samples(d, cli):
    """고르기 견본의 자리: [(유닛, (x, y))]. sample 을 안 적었으면 비콘 옆에 몸이 벽에 안 닿는 가까운 곳을 찾는다."""
    g, taken, out = Ground(d, cli), [x["box"] for x in d.picks] + ([d.common["spare"]] if d.picks else []), []
    for x in d.picks:
        unit, at = d.owned()[x["role"]], x.get("sample")
        left, top, right, bottom = (v / 32 for v in d.stats[unit]["body"])
        if not at:
            mx, my = center(x["box"])
            spots = sorted(((mx + i / 4, my + j / 4) for i in range(-16, 17) for j in range(-12, 13)), key=lambda q: math.dist(q, (mx, my)))
            at = next((q for q in spots for b in [[q[0] - left - .25, q[1] - top - .25, q[0] + right + .25, q[1] + bottom + .25]]
                       if all(b[2] <= o[0] or o[2] <= b[0] or b[3] <= o[1] or o[3] <= b[1] for o in taken)
                       and all(g.walk(i / MINI, j / MINI) for i in range(int(b[0] * MINI), int(b[2] * MINI) + 1) for j in range(int(b[1] * MINI), int(b[3] * MINI) + 1))), None)
            if not at:
                raise CliError(f"고르기 비콘 {x['box']} 옆에 견본 {d.name(x['role'])} 을 둘 자리가 없습니다. 비콘 사이를 넓히세요")
        taken.append([at[0] - left, at[1] - top, at[0] + right, at[1] + bottom])
        out.append((unit, at))
    return out


def signs(d, cli):
    """값을 보여 줄 미네랄의 자리. [(종류, 값, 가운데 x, 가운데 y)].

    조종 유닛이 일꾼이면 미네랄을 캐서 값이 줄어든다. 그래서 둘레 한 칸까지 모두 못 걷는 벽 위에만 놓는다. 길도 안 막는다.
    자기 비콘이 다른 상점보다 가까운 곳 가운데 가장 가까운 자리를 쓴다.
    """
    g, common, out, used = Ground(d, cli), d.common_boxes(), [], set()
    rows = [(f"shop{i}", "shop", s["cost"]) for i, s in enumerate(d.shops)]
    rows += [(f"send{p}", "send", d.rules["gift_ore"]) for p in d.humans if d.sends]
    at = {k: center(common[k]) for k, *_ in rows}

    def shut(x, y):
        return 0 <= x < g.w and 0 <= y < g.h - 1 and not any(map(any, (r[x * MINI:(x + 1) * MINI] for r in g.grid[y * MINI:(y + 1) * MINI])))
    for key, kind, cost in rows:
        x0, y0, x1, y1 = common[key]
        spots = []
        for tx in range(math.ceil(x0 - SIGN_NEAR), math.floor(x1 + SIGN_NEAR)):
            for ty in range(math.ceil(y0 - SIGN_NEAR), math.floor(y1 + SIGN_NEAR)):
                spot = tx + 1, ty + .5                      # 미네랄은 가로 두 칸, 세로 한 칸이다
                far = math.dist(at[key], spot)
                if (far <= min(math.dist(c, spot) for c in at.values())
                        and all(shut(x, y) and (x, y) not in used for x in range(tx - 1, tx + 3) for y in range(ty - 1, ty + 2))):
                    spots.append((far, *spot))
        if not spots:
            raise CliError(f"common 의 {key} 비콘 둘레 {SIGN_NEAR}칸 안에 값을 보여 줄 미네랄을 놓을 벽이 없습니다. "
                           "비콘을 방 가장자리로 옮기거나, 같은 일을 하는 비콘 사이를 넓히세요")
        _, x, y = min(spots)
        used |= {(int(x) - 1, int(y)), (int(x), int(y))}
        out.append((kind, cost, x, y))
    return out


def placed(cli):
    """다 놓은 맵에서 절벽이나 물에 걸친 유닛과 건물, 몸이 벽에 닿아 게임이 못 놓는 유닛, 값이 안 보이는 상점."""
    info, bad = cli.info(), []
    for u in cli.units():
        name, at = u["type_name"], (u["x"] // 32, u["y"] // 32)
        if name != "Start Location" and not name.startswith("Mineral Field") and cli.nearest_legal(name, *at, info["width"], info["height"]) != at:
            bad.append(f"{name} {at}: 절벽이나 물에 걸칩니다. 한 칸 더 안쪽으로 옮기세요")
    saved = compare_maps.load(cli.path)
    for where, costs in check_map.hidden_prices(saved)[0]:
        bad.append(f"로케이션 '{where}': 미네랄 {', '.join(map(str, costs))} 이 드는데 비콘 가까이에서 그 값이 안 보입니다. "
                   "남은 양이 값과 같은 미네랄을 옆에 두거나 이름에 값을 넣으세요")
    for name, *at in check_map.no_room(cli.path, saved):
        bad.append(f"{name} {tuple(at)}: 몸이 벽에 닿아 시작할 때 '유닛을 놓을 수 없다' 는 글이 뜨고 안 나옵니다. "
                   "고르기 견본이면 picks 의 sample 을 벽에서 떼세요")
    return bad


def looks(g, note):
    """텅 빈 벌판을 거른다. 곧은 벽이나 네모난 방, 검은 빈칸은 막지 않는다."""
    bad, total = [], g.w * g.h
    groups = collections.Counter(t >> 5 for row in g.rows for t in row if t >> 4 < 1024 and t >> 4)
    many = sum(n / total >= .01 for n in groups.values())
    note.update(groups=many, black=sum(t >> 4 == 0 for row in g.rows for t in row) / total, doodads=g.doodad_tiles / total)
    if many < MIN_GROUPS:
        bad.append(f"바닥 그림이 {many}가지뿐이라 텅 비어 보입니다. {MIN_GROUPS}가지 이상 되게 바닥을 더 섞으세요")
    if note["doodads"] < MIN_DOODADS and many < 2 * MIN_GROUPS:
        bad.append(f"두대드가 맵의 {note['doodads']:.1%} 뿐이고 바닥도 {many}가지라 휑합니다. kit.decorate 를 부르거나 바닥을 더 섞으세요")
    return bad
