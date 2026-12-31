#!/usr/bin/env python3
"""랜덤 유닛으로 싸우고 킬을 모아 영웅을 뽑는 난투(블러드) 맵의 골격.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design my-design.json out.scx
    python3 recipe.py --design my-design.json --unit 근접="Zerg Ultralisk" out.scx
    python3 recipe.py --design my-design.json --extra more.json --extra-triggers more.txt out.scx
    python3 recipe.py --design my-design.json --options teams.json out.scx     # options 만 담은 파일을 얹는다
    python3 recipe.py --design my-design.json --keep out.scx      # 거절돼도 지형을 볼 맵을 남긴다

여기에는 트리거를 만드는 기술과 놀이가 되는지 재는 검사만 있다. 구도, 지형, 유닛, 수치,
글은 모두 설계 파일에서 온다. 설계를 쓰는 순서는 NOTES.md 에 있다. 검사에 하나라도 걸리면
맵을 내보내지 않고 까닭을 알려 준다.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import struct
import subprocess
import sys
from collections import deque
from types import SimpleNamespace

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
import scmap  # noqa: E402
import grades  # noqa: E402
import simulate  # noqa: E402
import teams  # noqa: E402
from design import (BUILDS, DEPOT, FIRST_LEVEL, LABS, SLOTS, Problems, Refused, apply_units, board, bodies,  # noqa: E402, F401
                    booth_boxes, check, drawable, dress, fail, guns_of, load_json, named, open_techs, show_names,
                    upgrades, values, with_options, yard_items)
from scmap import CliError  # noqa: E402

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))
import fix_names     # noqa: E402

ME = "Current Player"
CYCLE = 2 / 23.81            # 하이퍼 트리거가 있을 때 트리거 한 바퀴의 초
START = 9                    # 첫 유닛을 정하는 때 (Elapsed Time, 약 6초). 안내를 읽을 틈이다
ENDING = 4.0                 # 승패 글을 읽을 시간 (초)
LEAVING = 25.0               # 벙커가 부서진 뒤 나갈 때까지 (초)
ROLL_BITS = (1, 2, 3, 4)     # 기본 유닛 종류 (16종까지)
TIER_BITS = (5, 6, 7, 8)     # 영웅 등급 (16분의 몇)
PICK_BITS = (9, 10, 11)      # 등급 안에서 고르기 (등급마다 8명까지)
AIM_BITS = (12, 13, 14, 15)  # 컴퓨터가 어디로 갈지

DRAW, PICK = 1, 2            # act 의 값: 등급 뽑기, 등급 안에서 고르기


def unit_stats() -> dict:
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                          capture_output=True)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    return json.loads(proc.stdout)


# --- 자리: 방과 가운데는 설계가 정하고, 거기에 딸린 자리는 여기서 셈한다 ---

def aim_pads(design: dict) -> list[tuple[float, float]]:
    """공격할 곳을 고르는 비콘. 0 은 가운데, 나머지는 방의 방향대로 둘러놓아 맵을 줄인 꼴이다."""
    cx, cy, _ = design["map"]["center"]
    ax, ay = design["map"]["booths"]["attack"]
    far = max(max(abs(x - cx), abs(y - cy)) for x, y in design["map"]["rooms"])
    return [(ax, ay)] + [(ax + (x - cx) / far * 6, ay + (y - cy) / far * 6) for x, y in design["map"]["rooms"]]


def spots(design: dict) -> dict[str, tuple[float, float, float, float]]:
    """로케이션 이름과 가운데 좌표, 크기 (타일). 화면에 안 보이는 이름이라 영문으로 못 박는다."""
    plan = design["map"]
    cx, cy, size = plan["center"]
    fx, fy, fw, fh = plan["field"]
    hero, shop = plan["booths"]["hero"], plan["booths"]["shop"]
    out = {"field": (fx + fw / 2, fy + fh / 2, fw, fh), "center": (cx, cy, size, size)}
    for i, (x, y) in enumerate(plan["rooms"], 1):
        out[f"room {i}"] = (x, y, 16, 16)
        out[f"base {i}"] = (x, y, 7, 7)
    for i, (x, y) in enumerate(aim_pads(design)):
        out[f"aim {i}"] = (x, y, 2, 2)
        if i:
            out[f"pen {i}"] = (x, y + 2, 2, 1.5)
    out.update({"attack home": (plan["booths"]["attack"][0] + 2.5, plan["booths"]["attack"][1] + 2, 2, 2),
                "tickets": (hero[0] - 4, hero[1], 4, 4), "hero booth": (*hero, 15, 8),
                "pad draw": (hero[0] + 4, hero[1], 2, 2), "shop home": (*shop, 2, 2),
                "pad reset": (shop[0] - 5, shop[1], 2, 2), "pad buy": (shop[0] + 5, shop[1], 2, 2)})
    return out


# --- 지형 ---

def painter(design: dict):
    """설계의 ground 목록을 읽어 (x, y) -> 지형 이름(빈 곳은 None)을 돌려준다.

    위에서부터 차례로 덧칠한다. terrain 이 null 이면 도려낸다. each 가 "room" 이면 방마다
    한 번씩 그리고, 이때 자리는 [방에서 가운데로 간 비율, 옆으로 벗어난 칸] 으로 적는다.
    """
    plan = design["map"]
    cx, cy, _ = plan["center"]

    def wave(x, y, amount):
        return amount * (math.sin(x * .55 + y * .21) + .8 * math.sin(y * .47 - x * .3))

    def turn(spot, room):
        t, side = spot
        dx, dy = cx - room[0], cy - room[1]
        far = math.hypot(dx, dy)
        return room[0] + dx * t - dy / far * side, room[1] + dy * t + dx / far * side

    marks = []
    for op in plan["ground"]:
        for room in plan["rooms"] if op.get("each") == "room" else [None]:
            place = (lambda s, r=room: turn(s, r)) if room else tuple
            points = [place(p) for p in (op["points"] if op["shape"] == "path" else [op["at"]])]
            marks.append((op["terrain"], op["shape"], points, op.get("size"), op.get("width", 0), op.get("rough", 0)))
    floor = plan["floor"]
    for x, y, w, h in [*booth_boxes(design).values(), plan["yard"]]:
        marks.append((floor, "box", [(x + w / 2, y + h / 2)], [w, h], 0, 0))

    def inside(x, y, shape, points, size, width, rough):
        extra = wave(x, y, rough) if rough else 0
        if shape == "path":
            best = 1e9
            for (ax, ay), (bx, by) in zip(points, points[1:]):
                vx, vy = bx - ax, by - ay
                t = max(0, min(1, ((x - ax) * vx + (y - ay) * vy) / (vx * vx + vy * vy or 1)))
                best = min(best, math.hypot(x - ax - t * vx, y - ay - t * vy))
            return best <= width / 2 + extra
        dx, dy = x - points[0][0], y - points[0][1]
        if shape == "box":
            return abs(dx) <= size[0] / 2 + extra and abs(dy) <= size[1] / 2 + extra
        r = math.hypot(dx / size[0], dy / size[1])
        mean = (size[0] + size[1]) / 2
        if shape == "ring":
            return abs(r - 1) * mean <= width / 2 + extra
        return (r - 1) * mean <= extra

    def at(x, y):
        found = None
        for terrain, *rest in marks:
            if inside(x, y, *rest):
                found = terrain
        return found
    return at


def lay_terrain(cli, design: dict) -> None:
    """바탕 위에 layers 의 첫 지형을 먼저 깔고 나머지를 얹는다. 경계는 ISOM 이 이어 준다."""
    plan = design["map"]
    types = cli.terrain_types()
    p = Problems("지형")
    p.need(plan["base"] in types, "map.base", f"이 타일셋에 {plan['base']} 가 없습니다. 있는 것: {', '.join(types)}")
    for i, name in enumerate(plan["layers"], 1):
        p.need(name in types, f"map.layers[{i}]", f"이 타일셋에 {name} 이 없습니다. 있는 것: {', '.join(types)}")
    if p:
        raise Refused(p)
    at = painter(design)
    w, h = plan["size"]
    here = {(x, y): at(x, y) for y in range(h) for x in range(y % 2 * 2, w, 4)}
    strokes = []
    for n, layer in enumerate(plan["layers"]):
        strokes += [(x, y, types[layer], 1) for (x, y), t in here.items() if t == layer or (n == 0 and t)]
    cli.isom_batch(strokes)


def decorate(cli, design: dict, land: Ground) -> int:
    """풀과 돌을 흩는다. 방과 가운데, 방에서 가운데로 가는 가장 짧은 길은 비워 둔다.

    장식은 바탕까지 함께 그려져 있어 두 지형에 걸치면 네모난 조각이 보인다. scmap 은 왼쪽 위 한 칸만
    보고 고르므로, 한 지형으로만 된 네모를 찾아 그 안에만 놓게 한다.
    """
    plan = design["map"]
    names = scmap.group_terrain_name(plan["tileset"])
    kind = [[names.get(v >> 4) if land.walk[y][x] else None for x, v in enumerate(row)] for y, row in enumerate(land.tiles)]
    fx, fy, fw, fh = plan["field"]
    taken, areas = set(), []
    for w, h in ((9, 8), (6, 5), (4, 3)):
        for y in range(fy, fy + fh - h + 1):
            for x in range(fx, fx + fw - w + 1):
                cells = [(x + i, y + j) for j in range(h) for i in range(w)]
                if kind[y][x] and all(kind[b][a] == kind[y][x] and (a, b) not in taken for a, b in cells):
                    taken.update(cells)
                    areas.append((x, y, w, h))
    clear = [(int(x) - 8, int(y) - 8, 16, 16) for x, y in plan["rooms"]]
    cx, cy, size = plan["center"]
    clear.append((int(cx - size / 2), int(cy - size / 2), int(size), int(size)))
    clear += [(x - 3, y - 3, 7, 7) for x, y in land.routes()[::3]]
    return scmap.decorate_rim(cli, plan["tileset"], areas, random.Random(7), keep_clear=clear,
                              band=60, density=.25, want_tiles=900, inset=0)


class Paths:
    """땅에서 길을 잰다. walk 는 걸을 수 있는 타일의 표다."""

    def __init__(self, design: dict, walk: list[list[bool]]):
        self.design, self.walk = design, walk
        self.w, self.h = design["map"]["size"]
        # 양옆이 막힌 좁은 틈을 뺀 땅. 큰 유닛이 끼지 않고 지나갈 수 있는 곳이다
        self.wide = [[all(0 <= y + j < self.h and 0 <= x + i < self.w and walk[y + j][x + i]
                          for i in (-1, 0, 1) for j in (-1, 0, 1)) for x in range(self.w)] for y in range(self.h)]

    def flood(self, grid, spot) -> dict:
        start = (int(spot[0]), int(spot[1]))
        seen, queue = {start: 0.0}, deque([start])
        while queue:
            x, y = queue.popleft()
            for a, b in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if 0 <= b < self.h and 0 <= a < self.w and grid[b][a] and (a, b) not in seen:
                    seen[a, b] = seen[x, y] + 1
                    queue.append((a, b))
        return seen

    def steps(self, a, b, trail: list | None = None) -> float:
        """걸어서 몇 칸인지. 여덟 방향으로 잰다. trail 을 주면 지나간 칸을 담는다."""
        import heapq
        start, goal = (int(a[0]), int(a[1])), (int(b[0]), int(b[1]))
        best, heap, came = {start: 0.0}, [(0.0, start)], {}
        while heap:
            d, (x, y) = heapq.heappop(heap)
            if (x, y) == goal:
                spot = goal
                while trail is not None and spot in came:
                    trail.append(spot)
                    spot = came[spot]
                return d
            if d > best[x, y]:
                continue
            for i in (-1, 0, 1):
                for j in (-1, 0, 1):
                    p = x + i, y + j
                    if p != (x, y) and 0 <= p[0] < self.w and 0 <= p[1] < self.h and self.wide[p[1]][p[0]]:
                        nd = d + math.hypot(i, j)
                        if nd < best.get(p, 1e9):
                            best[p] = nd
                            came[p] = x, y
                            heapq.heappush(heap, (nd, p))
        return math.inf

    def routes(self) -> list[tuple[int, int]]:
        out: list[tuple[int, int]] = []
        for room in self.design["map"]["rooms"]:
            self.steps(room, self.design["map"]["center"], out)
        return out

    def walks(self) -> dict[tuple[int, int], float]:
        """(0, 방) 은 가운데까지, (방, 방) 은 방끼리 걷는 칸. 0 은 가운데다."""
        nodes = [self.design["map"]["center"], *self.design["map"]["rooms"]]
        out = {}
        for i, a in enumerate(nodes):
            for j, b in enumerate(nodes[:i]):
                out[i, j] = out[j, i] = self.steps(a, b)
        return out


def sketch(design: dict) -> Paths:
    """지형을 깔지 않고 설계의 그림만으로 어림한 길. 모의만 돌릴 때 쓴다."""
    at = painter(design)
    w, h = design["map"]["size"]
    return Paths(design, [[at(x, y) is not None for x in range(w)] for y in range(h)])


class Ground(Paths):
    """다 깔린 지형을 읽어 길과 터를 잰다."""

    def __init__(self, cli, design: dict):
        w, h = design["map"]["size"]
        self.tileset = design["map"]["tileset"]
        self.tiles = cli.tiles(0, 0, w, h)
        props = scmap.tileset_tiles(cli, self.tileset)
        self.build = [[bool(props.get(v, (0,) * 5)[2]) for v in row] for row in self.tiles]
        mini = scmap.walk_grid(cli, self.tileset, 0, 0, w, h)
        super().__init__(design, [[all(mini[y * 4 + j][x * 4 + i] for i in range(4) for j in range(4))
                                   for x in range(w)] for y in range(h)])

    def check(self) -> tuple[dict, Problems]:
        """길, 막힌 곳, 자리마다의 거리, 지형의 변화를 재고 걷는 거리와 문제를 돌려준다."""
        plan, p = self.design["map"], Problems("지형")
        center, walks = plan["center"][:2], self.walks()
        out = [walks[0, i] for i in range(1, len(plan["rooms"]) + 1)]
        table = "NOTES.md 지형 표의 '건물도 되는 것' 에서 고르세요"
        for i, (room, d) in enumerate(zip(plan["rooms"], out), 1):
            at = f"map.rooms[{i}]"
            p.need(d < math.inf, at, "가운데로 가는 길이 끊겼거나 세 칸보다 좁습니다. map.ground 의 path 를 9 이상으로 "
                   "넓히고, 도려낸 곳(terrain null)이나 가장자리가 절벽인 지형이 길을 막는지 보세요")
            p.need(self.rect(int(room[0]) - 2, int(room[1]) - 1, 5, 3), at,
                   f"벙커 자리가 건물을 지을 수 없는 지형입니다. 방 바닥의 map.ground 를 바꾸세요. {table}")
            near = sum(self.wide[y][x] for y in range(self.h) for x in range(self.w)
                       if math.hypot(x - room[0], y - room[1]) <= 6)
            p.need(near >= 80, at, f"방이 좁아 유닛이 끼입니다 (벙커 둘레 6칸 안에 넓은 땅 {near}칸, 80칸 이상). "
                   "방 바닥의 size 를 8 이상으로 키우세요")
        team = teams.of(self.design)
        for i in team.stand if team else ():        # 트리거로 세우는 건물은 놓은 건물보다 한 칸 왼쪽 위로 갈 수 있다
            x, y = (int(v) for v in plan["rooms"][i - 1])
            p.need(self.rect(x - 3, y - 2, 6, 4), f"map.rooms[{i}]", "팀전이면 빈자리의 벙커를 컴퓨터가 세우는데 그 터가 좁습니다. "
                   "방 한가운데 6x4칸을 건물이 되는 지형으로 까세요")
        whole = max(out) < math.inf
        p.need(not whole or max(out) <= min(out) * 1.12, "map.rooms", "방마다 가운데까지 거리가 달라 자리 운이 생깁니다: "
               + ", ".join(f"{i}번 {d:.0f}" for i, d in enumerate(out, 1)) + "칸. 가장 먼 방을 당겨 12% 안으로 맞추세요")
        for (a, b), d in walks.items():
            p.need(not whole or not 0 < a < b or d >= .6 * min(out), f"map.rooms[{b}]",
                   f"{a}번 방과 걸어서 {d:.0f}칸이라 너무 붙어 있습니다. 사이를 막거나 띄우세요")
        x, y, bw, bh = (int(v) for v in plan["yard"])
        p.need(self.rect(x + 1, y + 1, bw - 2, bh - 2), "map.floor", f"yard 바닥에 건물을 지을 수 없습니다. {table}")
        land = self.flood(self.walk, center)
        islands = {f"map.booths.{n}" if n != "yard" else "map.yard": (int(x + w / 2), int(y + h / 2)) for n, (x, y, w, h)
                   in {**booth_boxes(self.design), "yard": plan["yard"]}.items()}
        for at, spot in islands.items():
            here = self.flood(self.walk, spot)
            p.need(spot not in land and spot in here, at, "싸움터와 걸어서 이어져 있습니다. 옆으로 14칸, 위아래로 8칸 이상 띄우세요")
            for other, there in islands.items():
                p.need(at <= other or there not in here, at, f"{other} 와 걸어서 이어져 있습니다. 더 띄우세요")
        # 비콘을 오가는 유닛이 정말 갈 수 있는지
        where = spots(self.design)
        for a, at, group in (("attack home", "attack", [n for n in where if n.startswith("aim ")]),
                             ("tickets", "hero", ["pad draw"]), ("shop home", "shop", ["pad reset", "pad buy"])):
            here = self.flood(self.walk, where[a])
            p.need(all((int(where[b][0]), int(where[b][1])) in here for b in group), f"map.booths.{at}",
                   "시민이 비콘까지 걸어갈 수 없습니다")
        kinds: dict[str, int] = {}
        names = scmap.group_terrain_name(self.tileset)
        for x, y in land:
            name = names.get(self.tiles[y][x] >> 4, "?")
            kinds[name] = kinds.get(name, 0) + 1
        top = max(kinds.values()) / len(land)
        p.need(top <= .72, "map.ground", f"싸움터의 {top:.0%} 가 한 가지 지형({max(kinds, key=kinds.get)})이라 빈 벌판으로 "
               "보입니다 (72% 이하). 다른 지형을 더 얹으세요")
        fw, fh = plan["field"][2:]
        share = len(land) / (fw * fh)
        p.need(.25 <= share <= .8, "map.ground", f"걸을 수 있는 땅이 싸움터(map.field)의 {share:.0%} 입니다 (25~80%). "
               + ("방과 길 사이를 비우세요" if share > .8 else "길과 광장을 넓히거나 field 를 줄이세요"))
        return walks, p

    def rect(self, x, y, w, h, pad=0) -> bool:
        return all(0 <= b < self.h and 0 <= a < self.w and self.build[b][a] and self.walk[b][a]
                   for b in range(y - pad, y + h + pad) for a in range(x - pad, x + w + pad))

    def mine(self, room, patches: int):
        """방 안에서 미네랄을 받는 건물과 미네랄 자리를 찾는다. 되도록 가운데에서 먼 쪽이다. 없으면 None."""
        cx, cy, _ = self.design["map"]["center"]
        x0, y0 = int(room[0]), int(room[1])
        apart = lambda a, b, w, h: max(a - x0, x0 - a - w + 1, b - y0, y0 - b - h + 1)
        homes = sorted(((x, y) for x in range(x0 - 12, x0 + 9) for y in range(y0 - 11, y0 + 9)
                        if apart(x, y, 4, 3) >= 4 and self.rect(x, y, 4, 3)),
                       key=lambda p: -math.hypot(p[0] + 2 - cx, p[1] + 1.5 - cy))
        for hx, hy in homes:
            taken, found = [], []
            cells = [(x, y) for x in range(hx - 9, hx + 12) for y in range(hy - 6, hy + 9)
                     if self.rect(x, y, 2, 1) and apart(x, y, 2, 1) >= 4
                     and (x - (hx + 4) >= 3 or hx - (x + 2) >= 3 or y - (hy + 3) >= 3 or hy - (y + 1) >= 3)]
            cells.sort(key=lambda p: (max(hx - p[0] - 2, p[0] - hx - 4, 0) + max(hy - p[1] - 1, p[1] - hy - 3, 0),
                                      -math.hypot(p[0] - cx, p[1] - cy)))
            for x, y in cells:
                if len(found) < patches and all(x + 2 <= a or a + 2 <= x or y != b for a, b in taken):
                    if max(abs(x + 1 - hx - 2), abs(y - hy - 1)) <= 7:
                        found.append((x, y))
                        taken.append((x, y))
            if len(found) == patches:
                return (hx, hy), found
        return None


# --- 트리거 ---

def esc(text: str) -> str:
    """설계의 글을 트리거 글 안에 넣을 꼴로 바꾼다."""
    out = []
    for ch in text:
        if ch == "\n":
            out.append("\\r\\n")
        elif ch in '"\\':
            out.append("\\" + ch)
        elif ord(ch) < 32:
            out.append(f"\\x{ord(ch):02X}")
        else:
            out.append(ch)
    return "".join(out)


def trig(owners, conditions: list[str], actions: list[str], keep: bool = True) -> str:
    who = ",".join(f'"{o}"' for o in owners)
    body = actions + (["Preserve Trigger()"] if keep else [])
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in body) + "}")


def var(name: str, how: str, n: int, who: str = ME) -> str:
    return f'Deaths("{who}", "{SLOTS[name]}", {how}, {n})'


def put(name: str, how: str, n: int, who: str = ME) -> str:
    return f'Set Deaths("{who}", "{SLOTS[name]}", {how}, {n})'


def ore(how: str, n: int) -> str:
    return f'Set Resources("{ME}", {how}, {n}, ore)'


def bits(switches, value: int) -> list[str]:
    """스위치 묶음이 이 값일 때."""
    return [f'Switch("Switch {s}", {"set" if value >> i & 1 else "not set"})'
            for i, s in enumerate(switches)]


def shuffle(switches) -> list[str]:
    return [f'Set Switch("Switch {s}", randomize)' for s in switches]


def cycles(seconds: float) -> int:
    return max(1, round(seconds / CYCLE))


def triggers(design: dict) -> str:
    team = teams.of(design)                 # 팀전이 꺼져 있으면 None 이고, 아래의 뼈대 트리거만 나온다
    rules, units, text = design["rules"], design["units"], design["text"]
    humans = design["players"]["humans"]
    seats = humans + design["players"]["computers"]
    everyone = [f"Player {i}" for i in range(1, seats + 1)]
    people, computers = everyone[:humans], everyone[humans:]
    whole = board(design)                   # 판 전체의 값을 적는 자리
    names, fixed = show_names(design), values(design)
    heroes, squads = units["heroes"], units["squads"]
    unit = {r: s["unit"] for r, s in named(units).items()}
    chooser, core = unit["chooser"], unit["core"]
    goal, tickets, price = rules["goal"], rules["tickets"], rules["buy"]["price"]
    playing = var("on", "Exactly", 1)
    pulse = var("clock", "At least", cycles(rules["spawn"]["seconds"]))
    out: list[str] = []
    add = lambda *a, **k: out.append(trig(*a, **k))

    def say(line, **kw):                    # 그 트리거를 도는 플레이어에게만 보인다
        return f'Display Text Message(Always Display, "{esc(line.format(**{**fixed, **kw}))}")'

    def tell(p, line, **kw):                # 컴퓨터에게는 글을 띄우지 않는다
        return [say(line, **kw)] if p in people else []

    def bring(what, where, how, n, who=ME):
        return f'Bring("{who}", "{what}", "{where}", {how}, {n})'

    def create(what, n, where):
        return f'Create Unit("{ME}", "{what}", {n}, "{where}")'

    def order(what, a, b):
        return f'Order("{ME}", "{what}", "{a}", "{b}", attack)'

    if team:
        kit = SimpleNamespace(
            add=add, say=say, bring=bring, create=create, order=order, bits=bits, shuffle=shuffle, cycles=cycles, esc=esc,
            text=text, fixed=fixed, playing=playing, pulse=pulse, core=core, chooser=chooser,
            squads=[unit[r] for r in squads], heroes=[unit[r] for r in heroes], alarm=simulate.ALARM, every=cycles(rules["computer"]["think"]), aim_bits=AIM_BITS, leaving=LEAVING, ending=ENDING)

    # 자리 잡기
    if team:
        teams.start(team, kit)
    for p in everyone if not team else ():
        add([p], ["Always()"], [f'Set Alliance Status("{q}", Enemy)' for q in everyone if q != p]
            + [put("on", "Set To", 1)], keep=False)
    for i, p in enumerate(people, 1):
        add([p], ["Always()"], [
            f'Center View("base {i}")', f'Set Mission Objectives("{esc(text["objectives"].format(**fixed))}")',
            say(text["intro"], **(team.who(i) if team else {})), 'Minimap Ping("attack home")'], keep=False)
    for i, p in enumerate(computers):       # 컴퓨터끼리 한꺼번에 마음을 바꾸지 않게 어긋나게 시작한다
        add([p], ["Always()"], [put("think", "Set To", i * cycles(rules["computer"]["think"]) // len(computers))],
            keep=False)
    for n, line in enumerate(text["tips"], 1):
        add(people, [playing, f"Elapsed Time(At least, {round(n * 45 / .672)})"], [say(line)], keep=False)

    # 기본 유닛. 한 번 정해지면 리셋할 때까지 같은 유닛이 계속 나온다.
    add(everyone, [playing, f"Elapsed Time(At least, {START})"], [put("roll", "Set To", 1)], keep=False)
    add(everyone, [playing, var("roll", "Exactly", 1)], shuffle(ROLL_BITS))
    for i, p in enumerate(everyone, 1):
        for k, role in enumerate(squads):
            # 비콘 옆에 견본을 세워 누가 무슨 유닛인지 모두가 보게 한다
            add([p], [playing, var("roll", "Exactly", 1)] + bits(ROLL_BITS, k),
                [put("type", "Set To", k + 1), put("roll", "Set To", 0), create(unit[role], 1, f"pen {i}"),
                 f'Set Invincibility("{ME}", "{unit[role]}", "pen {i}", enable)']
                + tell(p, text["new_squad"], name=names[role]))
    add(everyone, [playing], [put("clock", "Add", 1)])
    if team:
        teams.spawn(team, kit)
    for i, p in enumerate(everyone if not team else (), 1):
        for k, role in enumerate(squads, 1):
            add([p], [playing, pulse, var("type", "Exactly", k)],
                [create(unit[role], 1, f"base {i}")])

    # 킬을 모으면 시민을 받는다. 컴퓨터는 시민 없이 바로 뽑는다.
    fresh = [teams.put("fresh", "Add", 1)] if team and team.sum else []      # 팀 합계에 넣을 킬 묶음
    for n in range(1, team.top() // tickets["every"] + 1 if team else goal // tickets["every"]):
        kills = n * tickets["every"]
        count = 1 + (tickets["bonus"] if kills % tickets["bonus_every"] == 0 else 0)
        add(everyone, [playing, var("steps", "Exactly", n - 1), f'Kill("{ME}", "Any unit", At least, {kills})'],
            [put("steps", "Set To", n), put("owed", "Add", count), say(text["ticket"], kills=kills, count=count)] + fresh)
    if fresh:
        teams.count(team, kit)
    for s in units["specials"]:
        add(everyone, [playing, f'Kill("{ME}", "Any unit", At least, {s["kills"]})'],
            [create(unit[s["hero"]], 1, "center"), 'Minimap Ping("center")',
             say(text["special"], name=names[s["hero"]], kills=s["kills"])], keep=False)
    add(people, [playing, var("owed", "At least", 1)],
        [create(chooser, 1, "tickets"), put("owed", "Subtract", 1), 'Minimap Ping("hero booth")',
         f'Set Invincibility("{ME}", "{chooser}", "hero booth", enable)'])
    add(computers, [playing, var("owed", "At least", 1), var("act", "Exactly", 0)],
        [put("owed", "Subtract", 1), put("act", "Set To", DRAW)])

    # 비콘
    add(people, [playing, bring(chooser, "pad draw", "At least", 1), var("act", "Exactly", 0)],
        [f'Remove Unit At Location("{ME}", "{chooser}", 1, "pad draw")', put("act", "Set To", DRAW)])
    back = f'Move Unit("{ME}", "{chooser}", All, "%s", "shop home")'
    add(people, [playing, bring(chooser, "pad reset", "At least", 1), var("type", "At least", 1)],
        [back % "pad reset"] + [f'Kill Unit("{ME}", "{unit[r]}")' for r in squads]
        + [put("type", "Set To", 0), put("roll", "Set To", 1)])
    add(people, [playing, bring(chooser, "pad buy", "At least", 1), f'Accumulate("{ME}", At least, {price}, ore)'],
        [back % "pad buy", ore("Subtract", price), put("owed", "Add", 1), say(text["bought"])])
    add(people, [playing, bring(chooser, "pad buy", "At least", 1)], [back % "pad buy", say(text["no_money"])])
    for k in range(seats + 1):              # 시민이 서 있는 동안 기본 유닛이 모두 그리로 간다
        add(people, [playing, pulse, bring(chooser, f"aim {k}", "At least", 1)],
            [order(unit[r], "field", f"room {k}" if k else "center") for r in squads])

    # 영웅 뽑기. 등급을 먼저 정하고 그 안에서 고른다. 고르기만 다시 굴리므로 등급 확률은 그대로다.
    drawing = [playing, var("act", "Exactly", DRAW)]
    add(everyone, drawing, shuffle(TIER_BITS))
    table = [t for t, w in enumerate(rules["draw"]["weights"], 1) for _ in range(w)]
    for value, tier in enumerate(table):
        add(everyone, drawing + bits(TIER_BITS, value), [put("tier", "Set To", tier), put("act", "Set To", PICK)])
    picking = [playing, var("act", "Exactly", PICK)]
    add(everyone, picking, shuffle(PICK_BITS))
    for i, p in enumerate(everyone, 1):
        for t in range(1, len(rules["draw"]["weights"]) + 1):
            pool = drawable(units, t)
            size = (len(pool) - 1).bit_length()
            for k, role in enumerate(pool):
                add([p], picking + [var("tier", "Exactly", t)] + bits(PICK_BITS[:size], k),
                    [create(unit[role], 1, f"base {i}"), put("act", "Set To", 0)]
                    + tell(p, text["drawn"], rank=text["ranks"][t - 1], name=names[role], note=heroes[role]["note"]))
        # 재료가 모두 살아 있으면 저절로 합쳐진다
        for m in units["merges"]:
            add([p], [playing] + [f'Command("{ME}", "{unit[r]}", At least, {n})' for r, n in m["from"].items()],
                [f'Remove Unit At Location("{ME}", "{unit[r]}", {n}, "Anywhere")' for r, n in m["from"].items()]
                + [create(unit[m["to"]], 1, f"base {i}")] + tell(p, text["merged"], name=names[m["to"]]))
    full = [unit[r] for r, h in heroes.items() if h.get("energy")]
    if full:
        add(everyone, [playing, pulse], [f'Modify Unit Energy("{ME}", "{u}", 100, 0, "Anywhere")' for u in full])

    hyper = [t for p in computers for t in scmap.hyper_triggers(p, 3 if p == computers[-1] else 1)]
    if team:                                # 컴퓨터의 판단, 탈락, 승패가 팀마다로 바뀐다
        teams.think(team, kit)
        add(everyone, [pulse], [put("clock", "Set To", 0)])
        teams.finish(team, kit)
        return scmap.TRIGGER_SEP.join(out + hyper)

    # 컴퓨터는 이따금 갈 곳을 다시 고른다. 살아 있는 방이 아니면 가운데로 간다.
    # 둘만 남으면 남은 집으로 쳐들어간다. 가운데에 서 있기만 하면 양쪽이 끝없이 쌓는다.
    add(computers, [playing], [put("think", "Add", 1)])
    thinking = [playing, var("think", "At least", cycles(rules["computer"]["think"]))]
    add(computers, thinking, shuffle(AIM_BITS) + [put("aim", "Set To", 0)])
    for k, p in enumerate(everyone, 1):
        for value in (k - 1, 16 - k):       # 방마다 16분의 2, 나머지는 가운데
            add(computers, thinking + bits(AIM_BITS, value) + [var("on", "Exactly", 1, p)], [put("aim", "Set To", k)])
    for i, p in enumerate(computers, humans + 1):
        for k, q in enumerate(everyone, 1):
            if q != p:
                add([p], thinking + [var("aim", "Exactly", 0), var("on", "Exactly", 1, q)]
                    + [var("on", "Exactly", 0, r) for r in everyone if r not in (p, q)], [put("aim", "Set To", k)])
    for k in range(seats + 1):
        to = f"room {k}" if k else "center"
        add(computers, thinking + [var("aim", "Exactly", k)], [order("Men", "field", to)])
        for i, p in enumerate(computers, humans + 1):
            if i != k:
                add([p], [playing, pulse, var("aim", "Exactly", k)], [order("Men", f"base {i}", to)])
    for i, p in enumerate(computers, humans + 1):       # 제 방에 적이 들어오면 돌아와 막는다
        add([p], [playing, pulse, bring("Men", f"room {i}", "At least", simulate.ALARM, "Foes")],
            [put("aim", "Set To", i), order("Men", "field", f"room {i}")])
    add(computers, thinking, [put("think", "Set To", 0)])
    add(everyone, [pulse], [put("clock", "Set To", 0)])

    # 벙커가 부서지면 탈락한다. 나간 사람은 거느린 유닛이 0 이 되므로 같은 조건에 걸린다.
    # 한 자리에 맡기면 그 자리가 떨어진 뒤 판이 안 끝날 수 있어, 탈락과 승패는 모두가 저마다 본다.
    for i, p in enumerate(everyone, 1):
        add(everyone, ["Elapsed Time(At least, 5)", var("on", "Exactly", 1, p),
                      f'Command("{p}", "{core}", At most, 0)'],
            [put("on", "Set To", 0, p), put("bye", "Set To", 1, p),
             f'Kill Unit("{p}", "Men")', f'Kill Unit("{p}", "Buildings")'], keep=False)
        others = [q for q in people if q != p]
        if others:
            add(others, [var("bye", "At least", 1, p)], [say(text["out_other"], player=i), f'Minimap Ping("room {i}")'],
                keep=False)
    add(people, [var("bye", "At least", 1)], [say(text["out_me"])], keep=False)
    add(everyone, ["Always()"], [f'Leader Board Kills("{esc(text["board"].format(**fixed))}", "Any unit")',
                                "Leaderboard Computer Players(enable)"], keep=False)
    add(people, [var("bye", "At least", 1)], [put("bye", "Add", 1)])
    add(people, [var("bye", "At least", cycles(LEAVING)), var("over", "Exactly", 0, whole)], ["Defeat()"], keep=False)

    # 먼저 목표 킬을 채우거나 혼자 남으면 이긴다
    going = [playing, var("over", "Exactly", 0, whole)]
    add(everyone, going + [f'Kill("{ME}", "Any unit", At least, {goal})'],
        [put("over", "Set To", 1, whole), put("won", "Set To", 1)], keep=False)
    for p in people:
        add([p], going + ["Elapsed Time(At least, 10)"] + [f'Command("{q}", "{core}", At most, 0)' for q in everyone if q != p],
            [put("over", "Set To", 1, whole), put("won", "Set To", 2)], keep=False)
    add(people, [var("over", "At least", 1, whole)], [put("end", "Add", 1)])
    told = var("end", "At least", 2)
    for won, line in ((1, "won"), (2, "won_last"), (0, "lost")):
        add(people, [var("won", "Exactly", won), told], [say(text[line])], keep=False)
        add(people, [var("won", "Exactly", won), var("end", "At least", cycles(ENDING))],
            ["Victory()" if won else "Defeat()"], keep=False)
    # 하이퍼 트리거는 컴퓨터마다 하나씩 돈다. Wait 는 여기서만 쓴다
    return scmap.TRIGGER_SEP.join(out + hyper)


def briefing(design: dict) -> str:
    text, fill = design["text"], values(design)
    who = 'Briefing("All players"){\n'
    goal = esc(text["objectives"].format(**fill))
    body = [f'\tShow Portrait("{design["units"]["heroes"][design["units"]["portrait"]]["unit"]}", 0);\n']
    for line in text["briefing"]:
        line = line.format(**fill)
        ms = 3000 + 90 * len(line)          # 글자 수만큼 읽을 시간을 준다
        body.append(f'\tText Message("{esc(line)}", {ms});\n\tWait({ms + 500});\n')
    return scmap.TRIGGER_SEP.join([f'{who}\tMission Objectives("{goal}");\n}}', who + "".join(body) + "}"])


# --- 조립 ---

def read_chk(cli) -> tuple[bytearray, dict[str, int]]:
    """맵 안의 CHK 와 구역마다 시작하는 자리."""
    path = cli.path + ".chk"
    try:
        cli.run("chk", cli.path, path)
        with open(path, "rb") as f:
            raw = bytearray(f.read())
    finally:
        if os.path.exists(path):
            os.unlink(path)
    body, at = {}, 0
    while at + 8 <= len(raw):
        body[raw[at:at + 4].decode("latin1")] = at + 8
        at += 8 + struct.unpack_from("<I", raw, at + 4)[0]
    return raw, body


def write_chk(cli, raw: bytes) -> None:
    chk, packed = cli.path + ".chk", cli.path + ".new.scx"
    try:
        with open(chk, "wb") as f:
            f.write(raw)
        cli.run("roundtrip", chk, packed)
        os.replace(packed, cli.path)
    finally:
        for path in (chk, packed):
            if os.path.exists(path):
                os.unlink(path)


def shapes(design: dict, stats: dict, ids: dict, looks: list[dict]) -> dict[int, dict]:
    """유닛 번호마다 맵에 적을 능력치. 넣을 때와 저장한 맵을 되읽어 견줄 때 함께 쓴다."""
    by_name = {row["name"]: int(n) for n, row in stats.items()}
    units, names = design["units"], show_names(design)
    out = {}

    def put_in(uid, spec, **more):
        row = stats[str(uid)]
        out[uid] = {"hp": max(1, row["hp"]), "armor": row["armor"], "ore": 0, "time": 1, "name": None, **more,
                    **{k: spec[k] for k in ("hp", "armor", "ore", "name") if k in spec},
                    "guns": {g: (spec["damage"], spec.get("bonus", 1)) for g in guns_of(stats, uid)
                             if g is not None and "damage" in spec}}

    for role, uid, spec in bodies(units, ids):
        put_in(uid, spec, name=names[role])
        out[uid]["name"] = names[role]
    for role in ("core", "chooser"):
        put_in(ids[role], units[role], name=names[role])
    for spec in units["build"]:
        put_in(by_name[spec["unit"]], spec, time=150)
    text, fill = design["text"], values(design)
    for unit in (DEPOT, *yard_items(design, stats, ids)):
        if by_name[unit] not in out:
            put_in(by_name[unit], {"name": text["building_names"][unit]})
    for slot, beacon in BEACONS.items():
        put_in(by_name[beacon], {"name": text[slot].format(**fill)})
    for look in looks:
        put_in(by_name[look["unit"]], look)
    return out


# UNIx 의 자리: 기본값 u8, 체력 u32, 실드 u16, 방어 u8, 시간·미네랄·가스·이름 u16 이 228종씩, 다음이 무기 피해와
# 업그레이드분 u16 이 130개씩
HP, ARMOR, ORE, GUN, GUN_BONUS = 228, 228 * 7, 228 * 10, 228 * 16, 228 * 16 + 130 * 2


def patch_chk(cli, design: dict, stats: dict, ids: dict, looks: list[dict]) -> None:
    """무기 피해, 업그레이드, 기술, 생산을 CHK 에서 한 번에 고친다.

    모두 막은 뒤 이 명단이 쓰는 것만 연다. 속도·사거리 업그레이드는 끝난 것으로 두어
    버튼 없이 효과만 받는다(레이너 벌처와 토라스크도 받는다).
    """
    units, up = design["units"], design["rules"]["upgrade"]
    by_name = {row["name"]: int(n) for n, row in stats.items()}
    raw, body = read_chk(cli)

    def fill(name, offset, size, value):
        start = body[name] + offset
        raw[start:start + size] = bytes([value]) * size

    def word(name, offset, value):
        struct.pack_into("<H", raw, body[name] + offset, value)

    for shape in shapes(design, stats, ids, looks).values():
        for gun, (damage, bonus) in shape["guns"].items():
            word("UNIx", GUN + 2 * gun, damage)
            word("UNIx", GUN_BONUS + 2 * gun, bonus)
    # PUNI: 플레이어별 가능 12x228, 기본 가능 228, 기본 따름 12x228
    fill("PUNI", 0, 13 * 228, 0)
    fill("PUNI", 13 * 228, 12 * 228, 1)
    for b in units["build"]:
        fill("PUNI", 12 * 228 + by_name[b["unit"]], 1, 1)
    # PUPx: 플레이어별 최대·시작 24x61, 기본 최대·시작 2x61, 기본 따름 12x61
    fill("PUPx", 0, 24 * 61, 0)
    fill("PUPx", 24 * 61, 16, 0)
    fill("PUPx", 24 * 61 + 16, 45, 1)
    fill("PUPx", 25 * 61, 16, 0)
    fill("PUPx", 25 * 61 + 16, 45, 1)
    fill("PUPx", 26 * 61, 12 * 61, 1)
    for n in upgrades(units, stats, ids):
        fill("PUPx", 24 * 61 + n, 1, FIRST_LEVEL + up["levels"])
        fill("PUPx", 25 * 61 + n, 1, FIRST_LEVEL)
        # UPGx: 기본값 따름 61(+1), 미네랄, 단계마다 더하는 미네랄, 가스, 더하는 가스, 시간, 더하는 시간
        fill("UPGx", n, 1, 0)
        # 게임은 3단계에서 4단계로 갈 때 이미 세 번 오른 값을 받는다. 첫 값이 ore 가 되게 뺀다
        for k, value in enumerate((up["ore"] - FIRST_LEVEL * up["step"], up["step"], 0, 0, 30, 0)):
            word("UPGx", 62 + k * 122 + 2 * n, value)
    # PTEx: 플레이어별 가능·연구됨 24x44, 기본 가능·연구됨 2x44, 기본 따름 12x44
    fill("PTEx", 0, 26 * 44, 0)
    fill("PTEx", 26 * 44, 12 * 44, 1)
    for t in open_techs(units, ids):
        fill("PTEx", 24 * 44 + t, 1, 1)
        fill("PTEx", 25 * 44 + t, 1, 1)
    write_chk(cli, raw)


def check_saved(cli, design: dict, stats: dict, ids: dict, looks: list[dict]) -> Problems:
    """저장한 맵을 다시 읽어 설계에 적은 값과 견준다."""
    p = Problems("저장한 맵")
    raw, body = read_chk(cli)
    unix = body["UNIx"]

    def word(at):
        return struct.unpack_from("<H", raw, at)[0]
    for uid, want in shapes(design, stats, ids, looks).items():
        name = stats[str(uid)]["name"]
        got = {"hp": struct.unpack_from("<I", raw, unix + HP + 4 * uid)[0] / 256, "armor": raw[unix + ARMOR + uid],
               "ore": word(unix + ORE + 2 * uid),
               "guns": {g: (word(unix + GUN + 2 * g), word(unix + GUN_BONUS + 2 * g)) for g in want["guns"]}}
        for key, value in got.items():
            p.need(value == want[key], name, f"설계의 {key} 는 {want[key]} 인데 맵에는 {value} 입니다")
        p.need(raw[unix + uid] == 0, name, "맵이 게임 기본값을 쓰게 되어 있어 고친 값이 안 먹습니다")
        shown = cli.run("unitdef", "get", cli.path, str(uid))
        p.need(want["name"] is None or f": {want['name']} [" in shown, name, f"이름이 '{want['name']}' 이 아닙니다")
    rows = cli.units()
    seats, humans = len(design["map"]["rooms"]), design["players"]["humans"]
    count = lambda name: sum(row["type_name"] == name for row in rows)
    more = {"Start Location": seats, design["units"]["core"]["unit"]: seats, DEPOT: humans}
    for name, n in more.items():
        p.need(count(name) >= n, name, f"{n}개여야 하는데 맵에는 {count(name)}개입니다")
    if teams.spec(design):
        p += teams.check_forces(raw, body["FORC"], teams.of(design))
    return p


BEACONS = {"pad_attack": "Terran Beacon", "pad_center": "Terran Flag Beacon", "pad_draw": "Protoss Beacon",
           "pad_reset": "Zerg Beacon", "pad_buy": "Protoss Flag Beacon"}


def set_units(cli, design: dict, stats: dict, ids: dict, looks: list[dict]) -> None:
    """능력치와 이름을 적는다. 기본값을 끄지 않으면 게임은 이름도 읽지 않는다(에디터에는 보여서 속는다)."""
    for uid, s in shapes(design, stats, ids, looks).items():
        cli.edit("unitdef", "set", cli.path, str(uid), "--default", "off", "--hp", str(s["hp"]), "--shields", "0",
                 "--armor", str(s["armor"]), "--minerals", str(s["ore"]), "--gas", "0",
                 "--build-time", str(s["time"]), *(["--name", s["name"]] if s["name"] else []))
    cli.edit("unitdef", "sync-weapons", cli.path, cli.install)
    patch_chk(cli, design, stats, ids, looks)


EXTRA = {"locations": ({"name", "at", "size"}, set()), "units": ({"unit", "at"}, {"owner", "invincible"}),
         "looks": ({"unit"}, {"name", "hp", "armor", "damage", "bonus"})}


def check_extra(extra: dict, design: dict, stats: dict, ids: dict) -> Problems:
    """더 얹는 것의 형식과, 설계가 이미 쓰는 것을 덮지 않는지 본다."""
    p, by_name = Problems("더 얹기"), {row["name"]: int(n) for n, row in stats.items()}
    used = {uid: "설계" for uid in shapes(design, stats, ids, [])}
    guns = {g for uid in used for g in guns_of(stats, uid)} - {None}
    names = {*spots(design), "Anywhere"}
    for part, rows in extra.items():
        if not p.need(part in EXTRA, part, f"모르는 칸입니다. 쓸 수 있는 칸: {', '.join(EXTRA)}"):
            continue
        must, may = EXTRA[part]
        for i, row in enumerate(rows, 1):
            at = f"{part}[{i}]"
            p.need(must <= set(row), at, f"꼭 있어야 하는 칸: {', '.join(sorted(must - set(row)))}")
            p.need(set(row) <= must | may, at, f"모르는 칸입니다: {', '.join(sorted(set(row) - must - may))}")
            if "name" in row and part == "locations":
                p.need(row["name"] not in names, at + ".name", f"이미 쓰는 로케이션 이름입니다: {row['name']}")
                names.add(row["name"])
            p.need(row.get("unit") not in (teams.SLOT if teams.spec(design) else SLOTS).values(), at + ".unit",
                   f"{row.get('unit')} 은 레시피가 숫자를 세는 데 씁니다. 하나라도 부서지면 값이 틀어집니다")
            if "unit" in row and p.need(row["unit"] in by_name, at + ".unit", f"모르는 유닛입니다: {row['unit']}") \
                    and part == "looks":
                uid = by_name[row["unit"]]
                p.need(uid not in used, at + ".unit", f"{row['unit']} 의 능력치는 {used.get(uid)}에서 이미 정했습니다. "
                       "종류마다 하나뿐이라 마지막 값만 남습니다")
                used[uid] = at
                clash = set(guns_of(stats, uid)) & guns - {None}
                p.need("damage" not in row or not clash, at + ".damage", "설계의 유닛과 같은 무기를 써서 그쪽 피해까지 바뀝니다")
                guns |= set(guns_of(stats, uid)) - {None}
    return p + grades.clash(design, stats, ids, [(f"{part}[{i}].unit", row.get("unit")) for part in ("looks", "units")
                                                 for i, row in enumerate(extra.get(part, []), 1)])


def check_cells(more: str) -> Problems:
    """더 얹는 트리거가 게임이 무시하는 칸에 적지 않는지. 적어도 맵은 만들어지고 게임에서만 안 돈다."""
    p = Problems("더 얹기")
    for who in sorted(set(re.findall(r'Set Deaths\(\s*"?(Player (?:9|1[0-2]))\b', more))):
        p.need(False, "--extra-triggers", f"게임은 {who} 의 Set Deaths 를 무시합니다. 값은 Player 1~8 의 안 쓰는 칸에 적으세요")
    return p


def add_locations(cli, design: dict, more: list[dict]) -> None:
    where = spots(design)
    w, h = design["map"]["size"]
    for loc in more:
        where[loc["name"]] = (*loc["at"], *loc["size"])
    for name, (x, y, bw, bh) in where.items():
        edges = [max(0, x - bw / 2), max(0, y - bh / 2), min(w, x + bw / 2), min(h, y + bh / 2)]
        cli.edit("location", "add", cli.path, *(str(round(v * 32)) for v in edges), "--name", name)


def place_units(cli, design: dict, stats: dict, ids: dict, mines: dict, more: list[dict]) -> None:
    plan, units, where = design["map"], design["units"], spots(design)
    humans = design["players"]["humans"]
    team = teams.of(design)
    safe: list[str] = []                    # 다치지 않게 할 유닛

    def put_at(what, x, y, owner, invincible=False):
        tx, ty = math.floor(x), math.floor(y)
        cli.place(what, tx, ty, owner=owner, check=False, sub_x=round((x - tx) * 32), sub_y=round((y - ty) * 32))
        if invincible:
            safe.append(what)

    sizes = {row["name"]: (row["place_w"], row["place_h"]) for row in stats.values()}

    def building(what, x, y, owner, invincible=False):
        """건물을 타일 격자에 맞춰 놓는다."""
        bw, bh = sizes[what]
        put_at(what, *(math.floor(v) + n % 2 / 2 for v, n in ((x, bw), (y, bh))), owner, invincible)

    chooser, core = units["chooser"]["unit"], units["core"]["unit"]
    for p, (x, y) in enumerate(plan["rooms"], 1):
        put_at("Start Location", x, y, p)
        building(core, x, y, p)
        put_at(BEACONS["pad_attack"], *where[f"aim {p}"][:2], team.flag(p) if team else p)
        if p > humans:
            continue
        for name in ("attack home", "shop home"):
            put_at(chooser, where[name][0] + (p % 3 - 1) * .4, where[name][1] + (p // 3 - 1) * .4, p, True)
        (hx, hy), patches = mines[p]
        building(DEPOT, hx + 2, hy + 1.5, p, True)
        for a, b in patches:
            put_at("Mineral Field (Type 1)", a + 1, b + .5, 12)
    put_at(BEACONS["pad_center"], *where["aim 0"][:2], 12)
    for slot, name in (("pad_draw", "pad draw"), ("pad_reset", "pad reset"), ("pad_buy", "pad buy")):
        put_at(BEACONS[slot], *where[name][:2], 12)
    yx, yy, yw, _ = plan["yard"]            # 사람마다 줄을 바꿔 새로 시작한다
    items, cols = yard_items(design, stats, ids), int(yw // 5)
    lines = math.ceil(len(items) / cols)
    for p in range(1, humans + 1):
        for n, what in enumerate(items):
            building(what, yx + n % cols * 5 + 2.5, yy + ((p - 1) * lines + n // cols) * 4 + 2, p, True)
    for one in more:
        cli.place(one["unit"], *one["at"], owner=one.get("owner", 12))
        if one.get("invincible"):
            safe.append(one["unit"])
    for row in cli.units():
        if row["type_name"] in safe:
            cli.edit("unit", "set", cli.path, str(row["index"]), "--invincible", "on")
        elif row["type_name"] == "Mineral Field (Type 1)":
            cli.set_resource(row["index"], units["depot"]["ore"])


def build(out: str, design: dict, stats: dict, extra: dict | None = None, extra_triggers: str = "",
          games: int = simulate.GAMES, keep: bool = False) -> dict:
    """맵을 만든다. games 가 0 이면 모의를 건너뛴다(테스트용). 검사에 걸리면 Refused 를 낸다.

    문제는 종류별로 모두 모아 한 번에 알린다. keep 이면 거절할 때 지형만 있는 맵을 다른 이름으로 남긴다.
    """
    extra = extra or {}
    if not out.lower().endswith(".scx"):
        fail(out, "브루드워 맵이라 출력은 .scx 여야 합니다")
    ids, wrong = check(design, stats)
    design = dress(design)                  # 켠 선택 항목의 글과 수치를 넣는다
    known = len(ids) == len(named(design["units"]))
    if known:
        wrong += check_extra(extra, design, stats, ids)
    wrong += check_cells(extra_triggers)
    plan, text, humans = design["map"], design["text"], design["players"]["humans"]
    computers = design["players"]["computers"]
    looks = extra.get("looks", [])
    tmp = out + ".part.scx"
    try:
        cli = scmap.new_map(tmp, *(plan["size"] if not any(at == "map.size" for _, at, _ in wrong) else (128, 128)),
                            plan["tileset"], terrain=plan["base"], melee=False)
        report, walks = {}, {}
        layout = [at for kind, at, _ in wrong if kind == "구도"]
        if not any(at.startswith(("map.size", "map.tileset", "map.floor", "map.ground")) for at in layout):
            lay_terrain(cli, design)
        if not layout:                      # 종이 위에서 이미 틀렸으면 길을 재 볼 것이 없다
            walks, bad = Ground(cli, design).check()        # 장식을 얹기 전에 구도부터 본다
            wrong += bad
            if games and known and math.inf not in walks.values() and all(k != "규칙과 조합" for k, *_ in wrong):
                report = simulate.judge(design, stats, walks, games)
                wrong += report["why"]
        if not wrong:
            decorate(cli, design, Ground(cli, design))
            land = Ground(cli, design)
            walks, wrong = land.check()
            mines = {i: land.mine(room, design["units"]["depot"]["patches"])
                     for i, room in enumerate(plan["rooms"][:humans], 1)}
            for i, found in mines.items():
                wrong.need(found, f"map.rooms[{i}]", "미네랄과 넥서스를 놓을 터가 없습니다. 방을 넓히거나 건물이 되는 "
                           "지형으로 까세요. units.depot.patches 를 줄여도 됩니다")
        if wrong:
            if keep:
                os.replace(tmp, out[:-4] + "-거절됨-쓰지마세요.scx")
            raise Refused(wrong)
        fill = values(design)
        cli.set_map_name(text["title"].format(**fill), text["description"].format(**fill))
        scmap.setup_usemap_players(cli, humans, list(range(humans + 1, humans + computers + 1)), "terran", "zerg")
        if teams.spec(design):
            teams.set_forces(cli, teams.of(design))
        for force, key in ((1, "people"), (2, "computers")) if not teams.spec(design) else ():
            cli.edit("force", "set", tmp, str(force), "--name", text[key], "--random-allies", "off",
                     "--allied-victory", "off", "--shared-vision", "off")
        add_locations(cli, design, extra.get("locations", []))
        set_units(cli, design, stats, ids, looks)
        place_units(cli, design, stats, ids, mines, extra.get("units", []))
        scmap.reveal_for_all(cli, humans, spacing=18)
        body = scmap.TRIGGER_SEP.join([triggers(grades.tell_heroes(design, stats, ids)), *grades.triggers(design, stats, ids)])
        if extra_triggers.strip():
            body += scmap.TRIGGER_SEP + extra_triggers.strip()
        cli.apply_triggers(body)
        cli.apply_briefing(briefing(design))
        fix_names.apply(tmp)     # 지은 이름이 게임에 나오게 한다. 능력치와 무기 피해는 그대로다
        wrong = check_saved(cli, design, stats, ids, looks)
        if grades.spec(design):
            wrong += grades.check_saved(cli, design, stats, ids)
        if wrong:
            raise Refused(wrong)
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return {"ids": ids, "walks": [walks[0, i] for i in range(1, len(plan["rooms"]) + 1)],
            "eud": grades.report(design, stats, ids), **report}


GUIDE = """설계 파일이 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다.
NOTES.md 의 "새 맵을 설계하는 순서" 를 따라 설계를 쓰고 --design 으로 주세요. 정할 것:
  concept, dilemmas  플레이어가 처한 상황 한 문장과 계속 하게 되는 고민 두세 가지
  players            사람 자리와 컴퓨터 수 (합이 방의 수)
  map                크기, 타일셋, 방 자리, 가운데, 길과 지형, 상점 자리
  rules              목표 킬, 유닛이 나오는 간격, 뽑기 확률, 업그레이드 값
  units              기본 유닛, 영웅, 조합식, 벙커, 일꾼과 미네랄
  text               화면에 보이는 모든 글
examples/ 는 보고 배우는 것입니다. 베껴서 조금 고치지 말고 새로 설계하세요."""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일 (.json)")
    ap.add_argument("--options", metavar="JSON", help="선택 항목만 담은 파일 ({\"options\": {...}}). 설계의 options 대신 쓴다")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛")
    ap.add_argument("--extra", action="append", default=[], metavar="JSON",
                    help="더 얹을 로케이션·유닛·이름과 능력치 (여러 번 가능)")
    ap.add_argument("--extra-triggers", action="append", default=[], metavar="TXT",
                    help="레시피 트리거 뒤에 붙일 트리거 글 (여러 번 가능)")
    ap.add_argument("--keep", action="store_true",
                    help="거절돼도 지형을 볼 수 있게 이름에 '거절됨' 을 붙인 맵을 남긴다")
    args = ap.parse_args(argv)
    if not args.design or not args.out:
        print(GUIDE, file=sys.stderr)
        return 2
    try:
        extra: dict = {}
        for path in args.extra:
            for key, rows in load_json(path).items():
                if not isinstance(rows, list):
                    fail(f"{path} {key}", "목록이어야 합니다")
                extra.setdefault(key, []).extend(rows)
        more = []
        for path in args.extra_triggers:
            with open(path, encoding="utf-8") as f:
                more.append(f.read().strip())
        got = build(args.out, apply_units(with_options(load_json(args.design), args.options), args.unit), unit_stats(), extra,
                    scmap.TRIGGER_SEP.join(more), keep=args.keep)
    except (OSError, ValueError, CliError) as e:
        print(f"맵을 내보내지 않았습니다. {e}", file=sys.stderr)
        kept = args.out[:-4] + "-거절됨-쓰지마세요.scx"
        if isinstance(e, Refused) and args.keep and os.path.exists(kept):
            print(f"지형만 있는 맵을 남겼습니다: {kept}", file=sys.stderr)
        return 1
    print(f"만들었습니다: {args.out}")
    print("  방에서 가운데까지: " + ", ".join(f"{d:.0f}" for d in got["walks"]) + "칸")
    for line in [*got.get("lines", []), *got["eud"]]:
        print("  " + line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
