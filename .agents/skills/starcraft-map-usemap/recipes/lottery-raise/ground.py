"""설계의 땅 그림을 지형으로 바꾸고, 그 땅에서 놀 수 있는지 잰다. 좌표는 모두 타일이다.

땅은 겹쳐 그리는 목록이다. 맨 밑은 걸을 수 없는 지형이고, 뒤에 적은 것이 위에 얹힌다.
    {"on": "Dirt", "blobs": [[x, y, 반지름x, 반지름y], ...]}      둥근 땅
    {"on": "Dirt", "path": [[x, y], [x, y], ...], "width": 7}     꺾이는 길
"""
from __future__ import annotations

import collections
import json
import math
import os
import random

import scmap

HERE = os.path.dirname(os.path.realpath(__file__))
TILESETS = ("Badlands", "Space", "Installation", "Ashworld", "Jungle", "Desert", "Ice", "Twilight")
SIZES = (64, 96, 128, 192, 256)
CLEAR = 2                                       # 큰 유닛(울트라리스크, 탱크)이 지나갈 여유. 8픽셀 칸 단위


class GroundError(ValueError):
    pass


def cells(design_ground: list[dict], size, seed: int) -> list[tuple[str, set]]:
    """그림 하나하나가 덮는 칸. 가장자리를 물결처럼 흔들어 자로 그은 선이 나오지 않게 한다."""
    rng, (w, h) = random.Random(seed), size
    waves = [(rng.uniform(.12, .55), rng.uniform(.12, .55), rng.uniform(0, 6.3)) for _ in range(6)]
    wobble = lambda x, y: sum(math.sin(a * x + b * y + c) for a, b, c in waves) / 6
    out = []
    for n, part in enumerate(design_ground):
        extra = set(part) - {"on", "blobs", "path", "width"} - {k for k in part if k.startswith("_")}
        if "on" not in part or extra or not ("blobs" in part) ^ ("path" in part):
            raise GroundError(f"땅 {n}번째 줄: on 과, blobs 나 path 중 하나를 적습니다{' (모르는 항목 ' + ', '.join(extra) + ')' if extra else ''}")
        got = set()
        for cx, cy, rx, ry in part.get("blobs", ()):
            for y in range(max(0, int(cy - ry * 1.3)), min(h, int(cy + ry * 1.3) + 1)):
                for x in range(max(0, int(cx - rx * 1.3)), min(w, int(cx + rx * 1.3) + 1)):
                    if ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 < 1 + .28 * wobble(x, y):
                        got.add((x, y))
        points = part.get("path", ())
        for (ax, ay), (bx, by) in zip(points, points[1:]):
            r, long = part.get("width", 7) / 2, max(1e-6, (bx - ax) ** 2 + (by - ay) ** 2)
            for y in range(max(0, int(min(ay, by) - r - 2)), min(h, int(max(ay, by) + r + 3))):
                for x in range(max(0, int(min(ax, bx) - r - 2)), min(w, int(max(ax, bx) + r + 3))):
                    t = min(1, max(0, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / long))
                    if math.dist((x, y), (ax + t * (bx - ax), ay + t * (by - ay))) < r * (1 + .22 * wobble(x, y)):
                        got.add((x, y))
        out.append((part["on"], got))
    return out


def paint(cli, plan: dict) -> None:
    """설계의 map 과 ground 를 맵에 칠한다."""
    size, tileset = plan["map"]["size"], TILESETS.index(plan["map"]["tileset"])
    types = {k.lower(): v for k, v in cli.terrain_types().items()}
    strokes = []
    for name, got in cells(plan["ground"], size, plan["map"].get("seed", 1)):
        if name.lower() not in types:
            raise GroundError(f"{plan['map']['tileset']} 에 {name} 지형이 없습니다. 쓸 수 있는 것: {', '.join(cli.terrain_types())}")
        strokes += [(x, y, types[name.lower()], 1) for x, y in sorted(got, key=lambda p: (p[1], p[0])) if x % 2 == 0]
    cli.isom_batch(strokes)
    cli._tile_grid = None
    decorate(cli, plan, tileset)


def kind_grid(cli, size, tileset) -> list[list[str | None]]:
    names = scmap.group_terrain_name(tileset)
    return [[names.get(t >> 4) for t in row] for row in cli.tiles(0, 0, *size)]


def decorate(cli, plan: dict, tileset: int) -> int:
    """바위와 잔해를 흩는다. 길을 막는 것은 설계가 쓰는 자리에서 떨어진 곳에만 놓는다.

    두대드를 명령으로 하나씩 놓으면 하나에 1초가 걸린다. 여기서는 data/doodads.json 의 타일 번호를
    읽어 한꺼번에 붙이므로 몇백 개를 놓아도 금방 끝난다.
    """
    w, h = plan["map"]["size"]
    deco = {"density": 1.0, "void": .25} | plan["map"].get("decor", {})
    rng = random.Random(plan["map"].get("seed", 1) + 7)
    with open(os.path.join(HERE, "data", "doodads.json"), encoding="utf-8") as f:
        table = json.load(f)[str(tileset)]
    by_kind = collections.defaultdict(list)
    for row in table:
        by_kind[row[0]].append(row)
    kinds, tiles = kind_grid(cli, (w, h), tileset), cli.tiles(0, 0, w, h)
    walk = scmap.walk_grid(cli, tileset, 0, 0, w, h)
    keep = [box for _, box in keep_clear(plan)]
    used, count = set(), 0
    for _ in range(int(w * h * .9 * deco["density"])):
        x, y = rng.randrange(0, w - 4) // 2 * 2, rng.randrange(1, h - 4)
        kind = kinds[y][x]
        if kind not in by_kind:
            continue
        solid = not walk[y * 4 + 1][x * 4 + 1]
        if solid and rng.random() > deco["void"]:
            continue
        _, dw, dh, can_walk, first, *hole = rng.choice(by_kind[kind])
        spot = [(i, j) for j in range(y, y + dh) for i in range(x, x + dw)]
        if any(i >= w or j >= h or kinds[j][i] != kind or (i, j) in used for i, j in spot):
            continue
        gap = 0 if can_walk or solid else 2
        if any(x < bx + bw + gap and bx - gap < x + dw and y < by + bh + gap and by - gap < y + dh for bx, by, bw, bh in keep):
            continue
        for n, (i, j) in enumerate(spot):
            if not (hole and n in hole[0]):
                tiles[j][i] = first + n // dw * 16 + n % dw
        m = 1 if solid or can_walk else 3       # 막는 것끼리 붙으면 길이 끊긴다
        used |= {(i + a, j + b) for i, j in spot for a in range(-m, m + 1) for b in range(-m, m + 1)}
        count += 1
    cli.paste_tiles(0, 0, tiles)
    cli._tile_grid = None
    return count


def keep_clear(plan: dict):
    """장식이 막으면 안 되는 네모. (이름, 자리)"""
    for name, box in plan["base"]["places"].items():
        if name != "camp":
            yield name, box
    for spot in plan["base"]["shops"]:
        yield "shops", (*spot, *plan["base"]["shop_size"])
    for g in plan["base"].get("guards", ()):
        yield f"기지 {g['unit']}", (int(g["at"][0]) - 2, int(g["at"][1]) - 2, 4, 4)
    for region in plan["regions"]:
        for name, box in region_places(region):
            yield name, box


def region_places(region: dict):
    """구역 안에서 유닛이 서거나 나오는 자리."""
    rid = region["id"]
    x, y = region["target"]["at"]
    yield f"{rid} 목표", (x - 3, y - 3, 6, 6)
    for n, g in enumerate(region.get("groups", ())):
        r = max(2, math.ceil(math.sqrt(sum(g["mobs"].values()))))
        yield f"{rid} 무리 {n + 1}", (g["at"][0] - r, g["at"][1] - r, 2 * r, 2 * r)
    for n, nest in enumerate(region.get("nests", ())):
        yield f"{rid} 소굴 {n + 1}", (nest["at"][0] - 3, nest["at"][1] - 3, 6, 6)
        yield f"{rid} 소굴 {n + 1} 출구", (nest["out"][0] - 2, nest["out"][1] - 2, 4, 4)
    for key in ("ambush",):
        if region.get(key):
            x, y = region[key]["from"]
            yield f"{rid} 매복", (x - 2, y - 2, 4, 4)
    for key in ("home", "jump"):
        if region.get(key):
            x, y = region[key]
            yield f"{rid} {key}", (x - 2, y - 2, 4, 4)


class Field:
    """걸을 수 있는 땅을 8픽셀 칸으로 편 것. 가장 큰 유닛도 지나갈 수 있는 칸만 길로 친다."""

    def __init__(self, cli, plan: dict):
        self.size, tileset = plan["map"]["size"], TILESETS.index(plan["map"]["tileset"])
        w, h = self.size
        self.walk = scmap.walk_grid(cli, tileset, 0, 0, w, h)
        self.kinds = kind_grid(cli, self.size, tileset)
        props = scmap.tileset_tiles(cli, tileset)
        self.firm = [[bool((props.get(t) or (0, 0, 0))[2]) for t in row] for row in cli.tiles(0, 0, w, h)]
        # 타일 무늬는 만들 때마다 무작위로 골라진다. 모양을 잴 때는 무늬 대신 묶음을 봐야 판정이 늘 같다
        group = collections.defaultdict(list)
        for t, p in props.items():
            group[t >> 4].append(bin(p[4]).count("1"))
        self.solid = [[sum(group[t >> 4]) < 8 * len(group[t >> 4]) for t in row] for row in cli.tiles(0, 0, w, h)]
        self.W, self.H = w * 4, h * 4
        # 벽에서 CLEAR 칸 넘게 떨어진 칸
        gap = [[0 if not self.walk[y][x] else 99 for x in range(self.W)] for y in range(self.H)]
        for y in range(self.H):
            for x in range(self.W):
                if gap[y][x]:
                    near = min(gap[y - 1][x] if y else 0, gap[y][x - 1] if x else 0, gap[y - 1][x - 1] if x and y else 0,
                               gap[y - 1][x + 1] if y and x + 1 < self.W else 0)
                    gap[y][x] = near + 1
        for y in range(self.H - 1, -1, -1):
            for x in range(self.W - 1, -1, -1):
                if gap[y][x]:
                    near = min(gap[y + 1][x] if y + 1 < self.H else 0, gap[y][x + 1] if x + 1 < self.W else 0,
                               gap[y + 1][x + 1] if y + 1 < self.H and x + 1 < self.W else 0,
                               gap[y + 1][x - 1] if y + 1 < self.H and x else 0)
                    gap[y][x] = min(gap[y][x], near + 1)
        self.gap = gap

    def open(self, x, y) -> bool:
        return 0 <= x < self.W and 0 <= y < self.H and self.gap[y][x] > CLEAR

    def buildable(self, x, y, w, h) -> bool:
        """왼쪽 위가 (x, y) 인 건물이 설 수 있는 땅인가."""
        return all(0 <= i < self.size[0] and 0 <= j < self.size[1] and self.firm[j][i] for j in range(y, y + h) for i in range(x, x + w))

    def middle(self, box, reach=8):
        """네모 가운데에서 가장 가까운, 큰 유닛도 설 수 있는 칸."""
        cx, cy = round((box[0] + box[2] / 2) * 4), round((box[1] + box[3] / 2) * 4)
        near = [(abs(i) + abs(j), cx + i, cy + j) for i in range(-reach, reach + 1) for j in range(-reach, reach + 1)
                if self.open(cx + i, cy + j)]
        return min(near)[1:] if near else None

    def flood(self, start) -> dict:
        """start 에서 걸어서 닿는 칸마다 거리(타일)."""
        dist, queue = {start: 0}, collections.deque([start])
        while queue:
            x, y = queue.popleft()
            for i, j in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                p = (x + i, y + j)
                if p not in dist and self.open(*p):
                    dist[p] = dist[x, y] + .25 * .85     # 네 방향으로만 가므로 비스듬한 길이 길게 잡힌다
                    queue.append(p)
        return dist

    def share(self, box) -> float:
        x, y, w, h = box
        spots = [self.walk[j][i] if 0 <= i < self.W and 0 <= j < self.H else 0
                 for j in range(y * 4, (y + h) * 4) for i in range(x * 4, (x + w) * 4)]
        return sum(map(bool, spots)) / max(1, len(spots))


def judge(field: Field, plan: dict) -> tuple[list[str], dict]:
    """땅에서 못 놀 까닭을 모은다. 돌려주는 둘째 것은 기지에서 구역마다의 거리(타일)."""
    bad, base = [], plan["base"]["places"]
    for name, box in keep_clear(plan):
        if name != "shops" and field.share(box) < .7:
            bad.append(f"{name} 자리의 {1 - field.share(box):.0%} 가 걸을 수 없는 땅입니다. 땅을 넓히거나 자리를 옮기세요")
    start = field.middle(base["heal"])
    if start is None:
        return bad + ["heal 자리에 설 땅이 없습니다"], {}
    dist = field.flood(start)
    walk_to = lambda box: (lambda p: dist.get(p) if p else None)(field.middle(box))
    for name, box in base.items():
        if name in ("tickets", "draw", "camp"):
            continue
        if walk_to(box) is None:
            bad.append(f"기지의 {name} 까지 걸어갈 수 없습니다. 길을 잇거나 넓히세요 (큰 유닛은 세 타일은 되어야 지나갑니다)")
    room = field.middle(base["tickets"])
    inside = field.flood(room) if room else {}
    if field.middle(base["draw"]) not in inside:
        bad.append("tickets 에서 draw 까지 걸어갈 수 없습니다. 뽑기 방을 한 덩어리로 만드세요")
    if room in dist:
        bad.append("뽑기 방(tickets)이 바깥과 이어져 있습니다. 뽑기권이 밖으로 나가지 않게 둘레를 막으세요")
    far = {}
    for region in plan["regions"]:
        for name, box in region_places(region):
            d = walk_to(box)
            if d is None:
                bad.append(f"{name} 까지 걸어갈 수 없습니다. 길을 잇거나 넓히세요")
            elif name.endswith("목표"):
                far[region["id"]] = d
        zone = region["zone"]
        x, y = region["target"]["at"]
        if not (zone[0] <= x < zone[0] + zone[2] and zone[1] <= y < zone[1] + zone[3]):
            bad.append(f"{region['id']}: 목표가 zone 밖에 있습니다")
    if far:
        near = min(far.values())
        if near < 15:
            bad.append(f"가장 가까운 목표가 기지에서 {near:.0f}타일입니다. 15타일은 떨어뜨리세요")
        if max(far.values()) < near * 1.8:
            bad.append("목표가 모두 비슷한 거리에 있습니다. 멀리 나갈수록 깊어지게, 가장 먼 것이 가장 가까운 것의 1.8배는 되게 하세요")
    return bad + dull(field, plan), far


def dull(field: Field, plan: dict) -> list[str]:
    """빈 벌판이거나 네모 칸뿐인 지형을 거른다."""
    bad, (w, h) = [], field.size
    land = [(x, y) for y in range(h) for x in range(w) if field.walk[y * 4 + 1][x * 4 + 1]]
    share = len(land) / (w * h)
    if not .25 <= share <= .85:
        bad.append(f"걸을 수 있는 땅이 맵의 {share:.0%} 입니다. 25~85% 로 맞추세요")
    kinds = collections.Counter(field.kinds[y][x] for x, y in land)
    plain = kinds.most_common(1)[0][1] / max(1, len(land)) if land else 1
    if len([k for k, n in kinds.items() if k and n > len(land) * .02]) < 3 or plain > .85:
        bad.append(f"바닥이 단조롭습니다(한 지형이 {plain:.0%}). 걸을 수 있는 지형을 세 가지 넘게 섞고 하나가 85% 를 넘지 않게 하세요")
    # 기지에서 가장 넓게 트인 곳: 벽에서 가장 먼 칸
    widest = max(max(row) for row in field.gap) / 4
    if widest > 15:
        bad.append(f"벽에서 {widest:.0f}타일 떨어진 벌판이 있습니다. 바위나 물, 높은 땅을 넣어 15타일 안쪽으로 줄이세요")
    straight, spot = longest_edge(field)
    if straight > 26:
        bad.append(f"{spot} 근처의 벽이 {straight}타일 동안 일직선입니다. 네모 칸처럼 보이니 굽히세요")
    return bad


def longest_edge(field: Field) -> tuple[int, tuple]:
    w, h = field.size
    at = lambda x, y: field.solid[y][x]
    best, spot = 0, (0, 0)
    for flip, (a, b, look) in enumerate(((h, w, lambda i, j: (at(j, i - 1), at(j, i))),
                                       (w, h, lambda i, j: (at(i - 1, j), at(i, j))))):
        for i in range(3, a - 2):
            run = 0
            for j in range(b):
                one, two = look(i, j)
                run = run + 1 if one != two else 0
                if run > best:
                    best, spot = run, (i, j) if flip else (j, i)
    return best, spot
