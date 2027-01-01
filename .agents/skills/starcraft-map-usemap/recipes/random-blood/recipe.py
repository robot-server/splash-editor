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
import unit_facts  # noqa: E402
import grades  # noqa: E402
import simulate  # noqa: E402
import teams  # noqa: E402
from design import (BUILDS, COLONY, MORPHS, SALES, SLOTS, Problems, Refused, alike, apply_units, board,  # noqa: E402, F401
                    bodies, booth_boxes, check, drawable, dress, fail, forms, guns_of, load_json, minds, named, notes,
                    open_techs, pads, priced, show_names, sight, depot_of, dodge, fighters, table as unit_table, top_kills, upgrade_rows, uses, values, with_options, yard_items)
from scmap import CliError  # noqa: E402

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))
import fix_names     # noqa: E402
import spawn_spots   # noqa: E402

ME = "Current Player"
CYCLE = 2 / 23.81            # 하이퍼 트리거가 있을 때 트리거 한 바퀴의 초
FIRST = 6.05                 # 첫 유닛을 정하는 때 (초). 안내를 읽을 틈이다
TIPS = 45                    # 도움말 간격 (초)
ENDING = 4.0                 # 승패 글을 읽을 시간 (초)
LEAVING = 25.0               # 벙커가 부서진 뒤 나갈 때까지 (초)
FOLLOW = 51 / 23.81          # 앞장 유닛을 따라가라는 명령의 간격 (초). 배운 맵은 하이퍼 트리거 없이 Wait(800) 을 써서 51프레임마다 내려진다
ROLL_BITS = (1, 2, 3, 4)     # 기본 유닛 종류 (16종까지)
TIER_BITS = (5, 6, 7, 8)     # 영웅 등급 (16분의 몇)
PICK_BITS = (9, 10, 11)      # 등급 안에서 고르기 (등급마다 8명까지)
AIM_BITS = (12, 13, 14, 15)  # 컴퓨터가 어디로 갈지
WANT_BITS = (20, 21, 22, 23) # 컴퓨터가 어느 영웅을 살지 (16~19 는 팀전이 쓴다)
AMMO_LOAD = 4                # 한 번에 채우는 탄의 수. 게임이 가득 차면 더 안 넣는다
ENDED, BY_KILLS, BY_TIME, MET = 24, 25, 26, 27       # 컴퓨터가 없는 판: 판이 끝났다, 킬로, 시간이 돼서, 상대가 있다
BARS = 40                    # 시간이 다 됐는데 1등이 떨어져 있을 때 문턱을 내리는 칸 수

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
    out = {"field": (fx + fw / 2, fy + fh / 2, fw, fh), "center": (cx, cy, size, size)}
    for i, (x, y) in enumerate(plan["rooms"], 1):
        out[f"room {i}"] = (x, y, 16, 16)
        out[f"base {i}"] = (x, y, 7, 7)
    on = uses(design)
    for i, (x, y) in enumerate(aim_pads(design) if on["aims"] else ()):
        out[f"aim {i}"] = (x, y, 2, 2)
        if i:
            out[f"pen {i}"] = (x, y + 2, 2, 1.5)
    if on["aims"]:
        out["attack home"] = (plan["booths"]["attack"][0] + 2.5, plan["booths"]["attack"][1] + 2, 2, 2)
    for i, (x, y) in enumerate(plan["rooms"][:design["players"]["humans"]] if on["leader"] else (), 1):
        # 앞장 유닛이 처음 서는 곳이자 늘 그 유닛을 따라다니는 자리. 집 앞이다. 더 나가면 길이 굽은 맵에서 땅 밖에 선다
        far = math.hypot(cx - x, cy - y)
        out[f"drive {i}"] = (x + (cx - x) / far * 6, y + (cy - y) / far * 6, 2, 2)
    here = pads(design)
    for pad in here:                        # 시민을 여럿 올리는 비콘은 넓게 잡는다
        x, y = plan["booths"][pad["booth"]]
        wide = 3 if "hero" in pad else 2
        out[pad["name"]] = (x + pad["at"][0], y + pad["at"][1], wide, wide)
    boxes = booth_boxes(design)
    if "hero" in boxes:
        hero, lone = plan["booths"]["hero"], sum(p["booth"] == "hero" for p in here) == 1
        out["tickets"] = (hero[0] - 4 * lone, hero[1], 4, 4)
        out["hero booth"] = (*hero, *boxes["hero"][2:])
    if "shop" in boxes:
        out["shop home"] = (*plan["booths"]["shop"], 2, 2)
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
    for x, y, w, h in [*booth_boxes(design).values(), *([plan["yard"]] if "yard" in plan and uses(design)["yard"] else [])]:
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
    thick = plan.get("decor", .25)
    return scmap.decorate_rim(cli, plan["tileset"], areas, random.Random(7), keep_clear=clear,
                              band=60, density=thick, want_tiles=round(3600 * thick), inset=0) if thick else 0


class Paths:
    """땅에서 길을 잰다. walk 는 걸을 수 있는 타일의 표다."""

    def __init__(self, design: dict, walk: list[list[bool]], air: bool = False):
        self.design, self.walk, self.air = design, walk, air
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
                out[i, j] = out[j, i] = math.hypot(a[0] - b[0], a[1] - b[1]) if self.air else self.steps(a, b)
        return out


def all_fly(design: dict, stats: dict) -> bool:
    """기본 유닛도 영웅도 모두 날아다니는지. 그러면 땅이 이어지지 않아도 된다."""
    by_name = {row["name"]: row for row in stats.values()}
    return all(by_name[s["unit"]]["flyer"] for part in ("squads", "heroes") for s in design["units"][part].values() if s["unit"] in by_name)


def sketch(design: dict, stats: dict | None = None) -> Paths:
    """지형을 깔지 않고 설계의 그림만으로 어림한 길. 모의만 돌릴 때 쓴다."""
    at = painter(design)
    w, h = design["map"]["size"]
    return Paths(design, [[at(x, y) is not None for x in range(w)] for y in range(h)], bool(stats) and all_fly(design, stats))


class Ground(Paths):
    """다 깔린 지형을 읽어 길과 터를 잰다."""

    def __init__(self, cli, design: dict, air: bool = False):
        w, h = design["map"]["size"]
        self.tileset = design["map"]["tileset"]
        self.tiles = cli.tiles(0, 0, w, h)
        props = scmap.tileset_tiles(cli, self.tileset)
        self.build = [[bool(props.get(v, (0,) * 5)[2]) for v in row] for row in self.tiles]
        mini = scmap.walk_grid(cli, self.tileset, 0, 0, w, h)
        super().__init__(design, [[all(mini[y * 4 + j][x * 4 + i] for i in range(4) for j in range(4))
                                   for x in range(w)] for y in range(h)], air)

    def check(self) -> tuple[dict, Problems]:
        """길, 막힌 곳, 자리마다의 거리, 지형의 변화를 재고 걷는 거리와 문제를 돌려준다."""
        plan, p = self.design["map"], Problems("지형")
        center, walks = plan["center"][:2], self.walks()
        out = [walks[0, i] for i in range(1, len(plan["rooms"]) + 1)]
        core = self.design["units"].get("core", {}).get("unit")
        core_size = [unit_table()[core][k] for k in ("place_w", "place_h")] if core else (0, 0)
        table = "NOTES.md 지형 표의 '건물도 되는 것' 에서 고르세요"
        for i, (room, d) in enumerate(zip(plan["rooms"], out), 1):
            at = f"map.rooms[{i}]"
            p.need(d < math.inf, at, "가운데로 가는 길이 끊겼거나 세 칸보다 좁습니다. map.ground 의 path 를 9 이상으로 "
                   "넓히고, 도려낸 곳(terrain null)이나 가장자리가 절벽인 지형이 길을 막는지 보세요")
            p.need("core" not in self.design["units"] or self.rect(int(room[0]) - 2, int(room[1]) - 1, 5, 3), at,
                   f"지키는 건물의 자리가 건물을 지을 수 없는 지형입니다. 방 바닥의 map.ground 를 바꾸세요. {table}")
            if core_size[0] > 4 or core_size[1] > 3:
                p.need(self.rect(math.floor(room[0] - core_size[0] / 2), math.floor(room[1] - core_size[1] / 2), *core_size), at,
                       f"지키는 건물이 {core_size[0]}x{core_size[1]}칸인데 그 터가 없습니다. 방 바닥을 건물이 되는 지형으로 넓히세요")
            near = sum(self.wide[y][x] for y in range(self.h) for x in range(self.w)
                       if math.hypot(x - room[0], y - room[1]) <= 6)
            p.need(self.air or near >= 80, at, f"방이 좁아 유닛이 끼입니다 (벙커 둘레 6칸 안에 넓은 땅 {near}칸, 80칸 이상). "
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
        yard = {"yard": plan["yard"]} if "yard" in plan and uses(self.design)["yard"] else {}
        for x, y, bw, bh in ((int(v) for v in box) for box in yard.values()):
            p.need(self.rect(x + 1, y + 1, bw - 2, bh - 2), "map.floor", f"yard 바닥에 건물을 지을 수 없습니다. {table}")
        land = self.flood(self.walk, center)
        islands = {f"map.booths.{n}" if n != "yard" else "map.yard": (int(x + w / 2), int(y + h / 2)) for n, (x, y, w, h)
                   in {**booth_boxes(self.design), **yard}.items()}
        for at, spot in islands.items():
            here = self.flood(self.walk, spot)
            p.need(spot not in land and spot in here, at, "싸움터와 걸어서 이어져 있습니다. 옆으로 14칸, 위아래로 8칸 이상 띄우세요")
            for other, there in islands.items():
                p.need(at <= other or there not in here, at, f"{other} 와 걸어서 이어져 있습니다. 더 띄우세요")
        # 비콘을 오가는 유닛이 정말 갈 수 있는지
        where = spots(self.design)
        of = lambda booth: [pad["name"] for pad in pads(self.design) if pad["booth"] == booth]
        for a, at, group in (("attack home", "attack", [n for n in where if n.startswith("aim ")]),
                             ("tickets", "hero", of("hero")), ("shop home", "shop", of("shop"))):
            if not group:
                continue
            here = self.flood(self.walk, where[a])
            p.need(all((int(where[b][0]), int(where[b][1])) in here for b in group), f"map.booths.{at}",
                   "시민이 비콘까지 걸어갈 수 없습니다")
        if self.air:                        # 모두 날아다니면 땅은 배경이다. 벌판인지도 길인지도 안 본다
            return walks, p
        kinds: dict[str, int] = {}
        names = scmap.group_terrain_name(self.tileset)
        for x, y in land:
            name = names.get(self.tiles[y][x] >> 4, "?")
            kinds[name] = kinds.get(name, 0) + 1
        top = max(kinds.values()) / len(land)
        free = "open_why" in plan
        p.need(top <= .72 or free, "map.ground", f"싸움터의 {top:.0%} 가 한 가지 지형({max(kinds, key=kinds.get)})이라 빈 벌판으로 "
               "보입니다 (72% 이하). 다른 지형을 더 얹거나, 일부러 벌판이면 map.open_why 에 까닭을 적으세요")
        fw, fh = plan["field"][2:]
        share = len(land) / (fw * fh)
        p.need(.25 <= share and (share <= .8 or free), "map.ground", f"걸을 수 있는 땅이 싸움터(map.field)의 {share:.0%} 입니다 (25~80%). "
               + ("방과 길 사이를 비우세요" if share > .8 else "길과 광장을 넓히거나 field 를 줄이세요"))
        return walks, p

    def rect(self, x, y, w, h, pad=0) -> bool:
        return all(0 <= b < self.h and 0 <= a < self.w and self.build[b][a] and self.walk[b][a]
                   for b in range(y - pad, y + h + pad) for a in range(x - pad, x + w + pad))

    def shelf(self, room, sizes: list[tuple[int, int]], taken: list | None = None) -> list | None:
        """방 안에 건물들을 놓을 왼쪽 위 칸. 되도록 가운데에서 먼 쪽이고 유닛이 나오는 자리에서 다섯 칸은 뗀다. 자리가 없으면 None.

        첫 건물(전기가 필요한 것이 있으면 파일런) 가까이에 나머지를 붙인다."""
        cx, cy, _ = self.design["map"]["center"]
        x0, y0, taken, out = int(room[0]), int(room[1]), list(taken or ()), []
        for w, h in sizes:
            near = out[0] if out else None
            spots_ = [(x, y) for x in range(x0 - 14, x0 + 12) for y in range(y0 - 13, y0 + 11)
                      if max(x - x0, x0 - x - w + 1, y - y0, y0 - y - h + 1) >= 5 and self.rect(x, y, w, h)
                      and all(x + w < a or a + aw < x or y + h < b or b + ah < y for a, b, aw, ah in taken)]
            if not spots_:
                return None
            best = min(spots_, key=lambda s: math.hypot(s[0] - near[0], s[1] - near[1]) if near else -math.hypot(s[0] - cx, s[1] - cy))
            out.append(best)
            taken.append((*best, w, h))
        return out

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


def settle(text: str, swap: dict[str, str]) -> str:
    """숫자를 적는 칸이 설계의 유닛과 겹치면 다른 칸으로 옮긴다. 죽음 수를 읽고 쓰는 곳만 바꾼다."""
    return re.sub(r'(Deaths\("[^"]+", ")([^"]+)(")', lambda m: m[1] + swap.get(m[2], m[2]) + m[3], text) if swap else text


def triggers(design: dict, more=()) -> str:
    """more 는 설계 밖에서 맵에 더 놓는 유닛의 이름이다. 숫자를 적는 칸이 이것도 피한다."""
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
    chooser, core = unit["chooser"], unit.get("core")
    goal, tickets, sounds = rules.get("goal"), rules.get("tickets"), design.get("effects", {})
    lines, merges = units.get("lines", {}), units["merges"]
    troops = list(dict.fromkeys(unit[f["squad"]] for f in forms(design)))
    on, shapes_, times = uses(design), forms(design), rules.get("times", {})
    playing = var("on", "Exactly", 1)
    eyes = [unit["detector"]] if "detector" in units else []       # 부대와 함께 보내는 탐지 유닛
    spawn = rules["spawn"]
    steady = "phases" not in spawn and len({f["seconds"] for f in shapes_}) == 1
    pulse = var("clock", "At least", cycles(shapes_[0]["seconds"])) if steady else var("beat", "Exactly", 1)
    out: list[str] = []

    def add(owners, *a, **k):               # 컴퓨터가 없는 판에서는 컴퓨터의 트리거가 없다
        if owners:
            out.append(trig(owners, *a, **k))

    # 판 전체의 값 over 는 마지막 컴퓨터의 칸에 적는다. 사람의 칸은 비거나 나가면 안 적히고 0 으로 읽혀서, 컴퓨터가 없으면 스위치에 적는다
    flag = lambda n, how="set": f'Switch("Switch {n}", {how})'
    if on["bots"]:
        ended, by = var("over", "At least", 1, whole), lambda how: var("over", "Exactly", how, whole)
        end_by = lambda how: [put("over", "Set To", how, whole)]
    else:
        whole = ME                          # 문턱 bar 는 저마다 센다. 같은 바퀴에 함께 올라가므로 모두 같은 값이다
        ended, by = flag(ENDED), lambda how: flag({0: ENDED, 1: BY_KILLS, 3: BY_TIME}[how], "set" if how else "not set")
        end_by = lambda how: [f'Set Switch("Switch {n}", set)' for n in (ENDED, *{1: [BY_KILLS], 3: [BY_TIME]}.get(how, ()))]

    def say(line, **kw):                    # 그 트리거를 도는 플레이어에게만 보인다
        return f'Display Text Message(Always Display, "{esc(line.format(**{**fixed, **kw}))}")'

    def tell(p, line, **kw):                # 컴퓨터에게는 글을 띄우지 않는다
        return [say(line, **kw)] if p in people else []

    def ring(slot):                         # 이 순간에 낼 소리. effects 에 안 적었으면 없다
        return [f'Play WAV("{esc(sounds[slot])}", 0)'] if slot in sounds else []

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
            squads=[unit[r] for r in squads], counts=[f["count"] for f in shapes_], heroes=[unit[r] for r in heroes], alarm=max(1, rules["computer"]["guard"]),
            every=cycles(rules["computer"]["think"]), aim_bits=AIM_BITS, leaving=times.get("leave", LEAVING), ending=ENDING)

    # 자리 잡기
    if team:
        teams.start(team, kit)
    for p in everyone if not team else ():
        add([p], ["Always()"], [f'Set Alliance Status("{q}", Enemy)' for q in everyone if q != p]
            + [put("on", "Set To", 1)], keep=False)
    for i, p in enumerate(people, 1):
        add([p], ["Always()"], [
            f'Center View("base {i}")', f'Set Mission Objectives("{esc(text["objectives"].format(**fixed))}")',
            say(text["intro"], **(team.who(i) if team else {}))] + (['Minimap Ping("attack home")'] if on["aims"] else [f'Minimap Ping("drive {i}")'] if on["leader"] else [])
            + ring("intro"), keep=False)
    if on["minutes"]:
        add(everyone, ["Always()"], [f'Set Countdown Timer(Set To, {60 * rules["minutes"]})'], keep=False)
    mind = minds(design)
    if on["rivals"]:                        # 상대가 한 번이라도 있었는지. 혼자 들어온 판은 혼자 남았다고 이기지 않는다
        add(people, ["Elapsed Time(At least, 5)", f'Opponents("{ME}", At least, 1)'], [f'Set Switch("Switch {MET}", set)'], keep=False)
        add(people, ["Elapsed Time(At least, 10)", flag(MET, "not set")], [say(text["alone"])], keep=False)
    for i, p in enumerate(computers):       # 컴퓨터끼리 한꺼번에 마음을 바꾸지 않게 어긋나게 시작한다
        add([p], ["Always()"], [put("think", "Set To", i * cycles(mind[i]["think"]) // len(computers))],
            keep=False)
    for n, line in enumerate(text["tips"], 1):
        add(people, [playing, f"Elapsed Time(At least, {round(n * times.get('tips', TIPS) / .672)})"], [say(line)], keep=False)

    # 무엇이 나오나. type 에는 forms 의 차례 + 1 을 적는다. 랜덤이면 리셋할 때까지 그대로이고, 단계가 있으면 킬이 쌓일 때 다음으로 간다.
    start = [playing, f"Elapsed Time(At least, {round(times.get('first', FIRST) / .672)})"]
    lots = list(squads) if on["random"] else list(lines) if on["lines"] else []
    beside = lambda role, i: [create(unit[role], 1, f"pen {i}"), f'Set Invincibility("{ME}", "{unit[role]}", "pen {i}", enable)'] if on["aims"] else []

    def begin(p, i, line, when, more):
        """이 계열의 지금 킬에 맞는 단계에서 시작한다. 비콘 옆에 견본을 세워 누가 무슨 유닛인지 모두가 보게 한다."""
        mine = [(n, f) for n, f in enumerate(shapes_, 1) if f["line"] == line]
        for j, (n, f) in enumerate(mine):
            span = [f'Kill("{ME}", "Any unit", At least, {f["kills"]})'] if f["kills"] else []
            span += [f'Kill("{ME}", "Any unit", At most, {mine[j + 1][1]["kills"] - 1})'] if j + 1 < len(mine) else []
            clean = [f'Remove Unit At Location("{ME}", "{u}", All, "pen {i}")' for u in troops] if on["aims"] and on["reset"] and rules["reset"]["keep"] else []
            word = tell(p, text["new_squad"], name=lines[line]["name"] if lines else names[f["squad"]], count=f["count"]) if lots else []
            add([p], when + span, [put("type", "Set To", n)] + more + clean + (beside(f["squad"], i) if len(troops) > 1 else [])
                + word + (ring("new_squad") if p in people and lots else []), keep=bool(lots))
    if lots:
        add(everyone, start, [put("roll", "Set To", 1)], keep=False)
        add(everyone, [playing, var("roll", "Exactly", 1)], shuffle(ROLL_BITS))
    for i, p in enumerate(everyone, 1):
        if lots:
            for k, line in enumerate(lots):
                begin(p, i, line, [playing, var("roll", "Exactly", 1)] + bits(ROLL_BITS, k), [put("roll", "Set To", 0)])
        else:
            begin(p, i, list(lines)[(i - 1) % len(lines)] if lines else shapes_[0]["line"], start + [var("type", "Exactly", 0)], [])
    for n, (f, g) in enumerate(zip(shapes_, shapes_[1:]), 1):
        if f["line"] != g["line"]:
            continue
        for i, p in enumerate(everyone, 1):             # 진화. 있던 유닛은 남고 이제부터 나오는 것이 바뀐다
            swap = [f'Remove Unit At Location("{ME}", "{unit[f["squad"]]}", 1, "pen {i}")'] + beside(g["squad"], i) if on["aims"] and f["squad"] != g["squad"] else []
            add([p], [playing, var("type", "Exactly", n), f'Kill("{ME}", "Any unit", At least, {g["kills"]})'],
                [put("type", "Set To", n + 1)] + swap + tell(p, text["evolved"], name=names[g["squad"]], count=g["count"], kills=g["kills"])
                + (ring("evolved") if p in people else []))
    add(everyone, [playing], [put("clock", "Add", 1)])
    if not steady:                          # 간격이 때나 단계마다 다르다. 이번 바퀴에 나오면 beat 를 켠다
        parts = [{"after": 0, "times": 1}, *spawn.get("phases", ())]
        for k, part in enumerate(parts):
            when = [f"Elapsed Time(At least, {round(part['after'] * 60 / .672)})"] if k else []
            when += [f"Elapsed Time(At most, {round(parts[k + 1]['after'] * 60 / .672) - 1})"] if k + 1 < len(parts) else []
            for seconds in dict.fromkeys(f["seconds"] for f in shapes_):
                for n, f in enumerate(shapes_, 1):
                    if f["seconds"] == seconds:
                        add(everyone, [playing, var("type", "Exactly", n), var("clock", "At least", cycles(seconds * part["times"]))] + when,
                            [put("beat", "Set To", 1)])
    if team:
        teams.spawn(team, kit)
    for i, p in enumerate(everyone if not team else (), 1):
        for n, f in enumerate(shapes_, 1):
            add([p], [playing, pulse, var("type", "Exactly", n)],
                [create(unit[f["squad"]], f["count"], f"base {i}")])

    # 킬을 모으면 시민을 받는다. 컴퓨터는 시민 없이 바로 뽑거나 산다.
    fresh = [teams.put("fresh", "Add", 1)] if team and team.sum else []      # 팀 합계에 넣을 킬 묶음
    last = team.top() if team else top_kills(design)
    spare = any(m.get("tickets") for m in mind)
    for n in range(1, (last // tickets["every"] + 1 if team or not goal else goal // tickets["every"]) if tickets else 1):
        kills = n * tickets["every"]
        count = 1 + (tickets["bonus"] if "bonus_every" in tickets and kills % tickets["bonus_every"] == 0 else 0)
        add(everyone, [playing, var("steps", "Exactly", n - 1), f'Kill("{ME}", "Any unit", At least, {kills})'],
            [put("steps", "Set To", n), put("owed", "Add", count), say(text["ticket"], kills=kills, count=count)] + fresh
            + ([put("spare", "Add", 1)] if spare else []))
    for p, m in zip(computers, mind if spare else ()):          # 난이도로 고른 몫. 컴퓨터만 더 받는다
        add([p], [playing, var("spare", "At least", 1)], [put("spare", "Subtract", 1), put("owed", "Add", m.get("tickets", 0))])
    if fresh:
        teams.count(team, kit)
    for i, p in enumerate(everyone, 1):
        for s in units["specials"]:
            if s["at"] == "home":
                add([p], [playing, f'Kill("{ME}", "Any unit", At least, {s["kills"]})'], [create(unit[s["hero"]], 1, f"base {i}")]
                    + tell(p, text["special"], name=names[s["hero"]], kills=s["kills"]) + (ring("special") if p in people else []), keep=False)
    for s in units["specials"]:
        if s["at"] == "center":
            add(everyone, [playing, f'Kill("{ME}", "Any unit", At least, {s["kills"]})'],
                [create(unit[s["hero"]], 1, "center"), 'Minimap Ping("center")',
                 say(text["special"], name=names[s["hero"]], kills=s["kills"])] + ring("special"), keep=False)
    # 미네랄이 들어오는 길
    income = rules.get("income", {})
    if "kills" in income:
        gap = income["kills"]["every"]
        for n in range(1, last // gap + 1):
            add(everyone, [playing, var("cash", "Exactly", n - 1), f'Kill("{ME}", "Any unit", At least, {n * gap})'],
                [put("cash", "Set To", n), ore("Add", income["kills"]["ore"])])
    if "time" in income:
        add(everyone, [playing], [put("wage", "Add", 1)])
        add(everyone, [playing, var("wage", "At least", cycles(income["time"]["every"]))], [put("wage", "Set To", 0), ore("Add", income["time"]["ore"])])
    if tickets:
        add(people, [playing, var("owed", "At least", 1)],
            [create(chooser, 1, "tickets"), put("owed", "Subtract", 1), 'Minimap Ping("hero booth")',
             f'Set Invincibility("{ME}", "{chooser}", "hero booth", enable)'])
    menu = priced(design)
    if menu:                                # 컴퓨터는 무엇을 살지 먼저 정하고 그만큼 모은다. 뽑기가 있으면 뽑기도 한 가지다
        add(computers, [playing, var("want", "Exactly", 0)], shuffle(WANT_BITS))
        for value in range(16):
            k = value % (len(menu) + on["draw"])
            add(computers, [playing, var("want", "Exactly", 0)] + bits(WANT_BITS, value), [put("want", "Set To", k + 1)])
        for i, p in enumerate(computers, humans + 1):
            for k, role in enumerate(menu, 1):
                add([p], [playing, var("want", "Exactly", k), var("owed", "At least", heroes[role]["price"])],
                    [put("owed", "Subtract", heroes[role]["price"]), put("want", "Set To", 0), create(unit[role], 1, f"base {i}")])
    if on["draw"]:
        want = [var("want", "Exactly", len(menu) + 1)] if menu else []
        add(computers, [playing, var("owed", "At least", 1), var("act", "Exactly", 0)] + want,
            [put("owed", "Subtract", 1), put("act", "Set To", DRAW)] + ([put("want", "Set To", 0)] if menu else []))

    # 비콘
    if on["draw"]:
        add(people, [playing, bring(chooser, "pad draw", "At least", 1), var("act", "Exactly", 0)],
            [f'Remove Unit At Location("{ME}", "{chooser}", 1, "pad draw")', put("act", "Set To", DRAW)])
    for pad in pads(design):
        if "hero" in pad:                   # 값만큼 모아 올리면 그 영웅을 받는다
            role, spot = pad["hero"], pad["name"]
            cost = heroes[role]["price"]
            for i, p in enumerate(people, 1):
                add([p], [playing, bring(chooser, spot, "At least", cost)],
                    [f'Remove Unit At Location("{ME}", "{chooser}", {cost}, "{spot}")', create(unit[role], 1, f"base {i}"), put("hush", "Set To", cycles(2)),
                     say(text["hired"], name=names[role], note=heroes[role]["note"], price=cost)] + ring("hired"))
            if cost > 1:
                add(people, [playing, bring(chooser, spot, "At least", 1), bring(chooser, spot, "At most", cost - 1), var("hush", "Exactly", 0)],
                    [say(text["few"], price=cost, name=names[role]), put("hush", "Set To", cycles(5))])
    if menu:
        add(people, [var("hush", "At least", 1)], [put("hush", "Subtract", 1)])
    back = f'Move Unit("{ME}", "{chooser}", All, "%s", "shop home")'

    def sell(spot, price, actions, more=()):
        """미네랄이 되면 팔고 제자리로 돌려보낸다. 모자라면 아무 말 없이 그대로 세워 두고, 미네랄이 모이는 순간 판다."""
        paid = [f'Accumulate("{ME}", At least, {price}, ore)'] if price else []
        add(people, [playing, bring(chooser, spot, "At least", 1), *more, *paid], [back % spot] + ([ore("Subtract", price)] if price else []) + actions)
    if on["reset"]:
        wipe = [] if rules["reset"]["keep"] else [f'Kill Unit("{ME}", "{u}")' for u in troops]
        sell("pad reset", rules["reset"]["price"], wipe + [put("type", "Set To", 0), put("roll", "Set To", 1)], [var("type", "At least", 1)])
    for k, item in enumerate(rules.get("shop", ()), 1):
        step, spot, done = item.get("step", 0), f"shop {k}", item["done"]
        for sold in range(SALES + 1 if step else 1):
            price = item["price"] + step * sold
            count = [var(f"sold{k}", "At least" if sold == SALES else "Exactly", sold)] if step else []
            got = ([put(f"sold{k}", "Add", 1)] if step else []) + [say(done, price=price, next=price + (step if sold < SALES else 0), **({"count": item["count"]} if "count" in item else {}))]
            if item["sells"] == "chooser":
                sell(spot, price, [put("owed", "Add", item["count"])] + got, count)
            elif item["sells"] == "heal":
                sell(spot, price, [f'Modify Unit Hit Points("{ME}", "Men", 100, 0, "Anywhere")'] + got, count)
            else:                           # 먼저 유닛을 내보내고, 파는 것은 그다음이다
                for i, p in enumerate(people, 1):
                    for n, f in enumerate(shapes_, 1):
                        add([p], [playing, bring(chooser, spot, "At least", 1), *count, f'Accumulate("{ME}", At least, {price}, ore)', var("type", "Exactly", n)],
                            [create(unit[f["squad"]], item["count"], f"base {i}")])
                sell(spot, price, got, count)
    if on["leader"]:
        # 배운 맵 그대로다. 자리가 늘 앞장 유닛(베슬)을 따라다니고, 저절로 나온 유닛은 모두 그 자리로 되풀이해 어택땅 한다.
        # 탈락하면 on 이 0 이라 멈추고, 나간 사람의 트리거는 돌지 않는다. 그 유닛은 다치지 않으니 그 전에 없어질 일이 없다
        crowd = list(dict.fromkeys([*troops, *(unit[s["hero"]] for s in units["specials"]), *eyes]))
        add(people, [playing], [put("lead", "Add", 1)])
        for i, p in enumerate(people, 1):
            add([p], [playing], [f'Move Location("{ME}", "{unit["leader"]}", "Anywhere", "drive {i}")'])
            add([p], [playing, var("lead", "At least", cycles(FOLLOW))], [put("lead", "Set To", 0)] + [order(u, "Anywhere", f"drive {i}") for u in crowd])
    for k in range(seats + 1 if on["aims"] else 0):         # 시민이 서 있는 동안 기본 유닛이 모두 그리로 간다
        add(people, [playing, pulse, bring(chooser, f"aim {k}", "At least", 1)],
            [order(u, "field", f"room {k}" if k else "center") for u in [*troops, *eyes]])

    # 영웅 뽑기. 등급을 먼저 정하고 그 안에서 고른다. 고르기만 다시 굴리므로 등급 확률은 그대로다.
    weights = rules["draw"]["weights"] if on["draw"] else []
    if weights:
        drawing = [playing, var("act", "Exactly", DRAW)]
        add(everyone, drawing, shuffle(TIER_BITS))
        table = [t for t, w in enumerate(weights, 1) for _ in range(w)]
        for value, tier in enumerate(table):
            add(everyone, drawing + bits(TIER_BITS, value), [put("tier", "Set To", tier), put("act", "Set To", PICK)])
        picking = [playing, var("act", "Exactly", PICK)]
        add(everyone, picking, shuffle(PICK_BITS))
    for i, p in enumerate(everyone, 1):
        for t in range(1, len(weights) + 1):
            pool = drawable(units, t)
            size = (len(pool) - 1).bit_length()
            for k, role in enumerate(pool):
                add([p], picking + [var("tier", "Exactly", t)] + bits(PICK_BITS[:size], k),
                    [create(unit[role], 1, f"base {i}"), put("act", "Set To", 0)]
                    + tell(p, text["drawn"], rank=text["ranks"][t - 1], name=names[role], note=heroes[role]["note"])
                    + (ring("drawn") if p in people else []))
        # 재료가 모두 살아 있으면 합쳐진다. beacon 이면 사람은 시민을 조합 비콘에 올려야 한다
        gate = [bring(chooser, "pad merge", "At least", 1)] if on["beacon"] and p in people else []
        for m in merges:
            add([p], [playing] + gate + [f'Command("{ME}", "{unit[r]}", At least, {n})' for r, n in m["from"].items()],
                [f'Remove Unit At Location("{ME}", "{unit[r]}", {n}, "Anywhere")' for r, n in m["from"].items()]
                + [create(unit[m["to"]], 1, f"base {i}")] + tell(p, text["merged"], name=names[m["to"]]) + (ring("merged") if p in people else []))
    if on["beacon"]:
        add(people, [playing, bring(chooser, "pad merge", "At least", 1)], [f'Move Unit("{ME}", "{chooser}", All, "pad merge", "tickets")'])
    full = [unit[r] for r, h in heroes.items() if h.get("energy")]
    if full:
        add(everyone, [playing, pulse], [f'Modify Unit Energy("{ME}", "{u}", 100, 0, "Anywhere")' for u in full])

    loaded = [unit[r] for r, s in {**squads, **heroes}.items() if s["unit"] in unit_facts.AMMO]
    if loaded:                              # 인터셉터와 스캐럽은 채워 줘야 때린다
        add(everyone, [playing, pulse], [f'Modify Unit Hanger Count("{ME}", "{u}", {AMMO_LOAD}, 0, "Anywhere")' for u in loaded])

    hyper = [t for p in computers or people for t in scmap.hyper_triggers(p, 3 if p in (computers[-1:] or people) else 1)]
    if team:                                # 컴퓨터의 판단, 탈락, 승패가 팀마다로 바뀐다
        teams.think(team, kit)
        add(everyone, [pulse], [put("clock", "Set To", 0)] + ([] if steady else [put("beat", "Set To", 0)]))
        teams.finish(team, kit)
        return settle(scmap.TRIGGER_SEP.join(out + hyper), dodge(design, more))

    # 컴퓨터는 이따금 갈 곳을 다시 고른다. rush 만큼 남의 방으로 가고, 살아 있는 방이 아니면 가운데로 간다.
    # 둘만 남으면 남은 집으로 쳐들어간다. 가운데에 서 있기만 하면 양쪽이 끝없이 쌓는다.
    add(computers, [playing], [put("think", "Add", 1)])
    for i, (p, m) in enumerate(zip(computers, mind), humans + 1):
        thinking = [playing, var("think", "At least", cycles(m["think"]))]
        foes = [k for k in range(1, seats + 1) if k != i]
        add([p], thinking, shuffle(AIM_BITS) + [put("aim", "Set To", 0)])
        for value in range(m["rush"]):
            k = foes[value % len(foes)]
            add([p], thinking + bits(AIM_BITS, value) + [var("on", "Exactly", 1, f"Player {k}")], [put("aim", "Set To", k)])
        for k in foes if core else ():
            add([p], thinking + [var("aim", "Exactly", 0), var("on", "Exactly", 1, f"Player {k}")]
                + [var("on", "Exactly", 0, f"Player {r}") for r in foes if r != k], [put("aim", "Set To", k)])
        for k in range(seats + 1):
            to = f"room {k}" if k else "center"
            add([p], thinking + [var("aim", "Exactly", k)], [order("Men", "field", to)])
            if i != k:
                add([p], [playing, pulse, var("aim", "Exactly", k)], [order("Men", f"base {i}", to)])
        if m["guard"]:                      # 제 방에 적이 들어오면 돌아와 막는다
            add([p], [playing, pulse, bring("Men", f"room {i}", "At least", m["guard"], "Foes")],
                [put("aim", "Set To", i), order("Men", "field", f"room {i}")])
        add([p], thinking, [put("think", "Set To", 0)])
    add(everyone, [pulse], [put("clock", "Set To", 0)] + ([] if steady else [put("beat", "Set To", 0)]))

    # 벙커가 부서지면 탈락한다. 나간 사람은 거느린 유닛이 0 이 되므로 같은 조건에 걸린다.
    # 한 자리에 맡기면 그 자리가 떨어진 뒤 판이 안 끝날 수 있어, 탈락과 승패는 모두가 저마다 본다.
    for i, p in enumerate(everyone if core else (), 1):
        add(everyone, ["Elapsed Time(At least, 5)", var("on", "Exactly", 1, p),
                      f'Command("{p}", "{core}", At most, 0)'],
            [put("on", "Set To", 0, p), put("bye", "Set To", 1, p),
             f'Kill Unit("{p}", "Men")', f'Kill Unit("{p}", "Buildings")'], keep=False)
        others = [q for q in people if q != p]
        if others:
            add(others, [var("bye", "At least", 1, p)], [say(text["out_other"], player=i), f'Minimap Ping("room {i}")'] + ring("out_other"),
                keep=False)
    if core:
        add(people, [var("bye", "At least", 1)], [say(text["out_me"])] + ring("out_me"), keep=False)
        add(people, [var("bye", "At least", 1)], [put("bye", "Add", 1)])
        add(people, [var("bye", "At least", cycles(times.get("leave", LEAVING))), by(0)], ["Defeat()"], keep=False)
    add(everyone, ["Always()"], [f'Leader Board Kills("{esc(text["board"].format(**fixed))}", "Any unit")'] + (["Leaderboard Computer Players(enable)"] if computers else []), keep=False)

    # 먼저 목표 킬을 채우거나, 혼자 남거나, 시간이 됐을 때 1등이면 이긴다. won 은 어떻게 이겼는지, over 는 판이 어떻게 끝났는지다
    going = [playing, by(0)]
    if goal:
        add(everyone, going + [f'Kill("{ME}", "Any unit", At least, {goal})'],
            end_by(1) + [put("won", "Set To", 1)], keep=False)
    for p in people if core else ():
        add([p], going + ["Elapsed Time(At least, 10)"] + ([flag(MET)] if on["rivals"] else []) + [f'Command("{q}", "{core}", At most, 0)' for q in everyone if q != p],
            end_by(2) + [put("won", "Set To", 2)], keep=False)
    if on["rivals"] and not core:           # 지킬 건물이 없어도 남이 모두 나가면 끝난다
        add(people, going + [flag(MET), f'Opponents("{ME}", Exactly, 0)'], end_by(2) + [put("won", "Set To", 2)], keep=False)
    if on["minutes"]:
        late = going + ["Elapsed Time(At least, 10)", "Countdown Timer(At most, 0)"]
        win = end_by(3) + [put("won", "Set To", 3)]
        add(everyone, late + ['Most Kills("Any unit")'], win, keep=False)
        # 1등이 이미 떨어졌거나 나갔으면 남은 사람 가운데 가장 많은 사람을 찾을 때까지 문턱을 내린다
        add([whole] if computers else people, late[1:], [put("bar", "Add", 1)])
        for k in range(1, BARS + 1):
            add(everyone, late + [var("bar", "Exactly", k + 2, whole), f'Kill("{ME}", "Any unit", At least, {round(4 * last * (BARS - k) / BARS / BARS * (BARS - k))})'], win, keep=False)
    add(people, [ended], [put("end", "Add", 1)])
    told = var("end", "At least", 2)
    ends = [(1, "won", [], on["goal"]), (2, "won_last", [], on["core"] or on["rivals"]), (3, "won_time", [], on["minutes"]),
            (0, "lost", [by(1)], on["goal"] or on["core"]), (0, "lost_time", [by(3)], on["minutes"])]
    for won, line, how, here in ends:
        if here:
            add(people, [var("won", "Exactly", won), told, *how], [say(text[line])] + ring(line), keep=False)
            add(people, [var("won", "Exactly", won), var("end", "At least", cycles(ENDING)), *how],
                ["Victory()" if won else "Defeat()"], keep=False)
    if on["core"] or on["rivals"]:          # 누가 혼자 남아 이겼을 때 막 떨어진 사람. 왜 졌는지는 out_me 가 이미 알렸다
        add(people, [var("won", "Exactly", 0), var("end", "At least", cycles(ENDING))], ["Defeat()"], keep=False)
    # 하이퍼 트리거는 컴퓨터마다 하나씩, 컴퓨터가 없으면 사람마다 돈다. 누가 비어도 빠르기가 같다. Wait 는 여기서만 쓴다
    return settle(scmap.TRIGGER_SEP.join(out + hyper), dodge(design, more))


def briefing(design: dict) -> str:
    text, fill = design["text"], values(design)
    who = 'Briefing("All players"){\n'
    goal = esc(text["objectives"].format(**fill))
    face = named(design["units"])[design["units"]["portrait"]]["unit"]
    body = [f'\tShow Portrait("{face}", 0);\n']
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
    for role, more in (("core", {}), ("chooser", {}), ("leader", {"hp": 9999, "armor": 255}), ("detector", {"hp": 9999, "armor": 255})):
        if role in units:
            calm = {"damage": 0, "bonus": 0} if role == "leader" and guns_of(stats, ids[role]) != (None, None) else {}
            put_in(ids[role], {**units[role], **calm}, **more, name=names[role])
    for spec in units["build"]:
        put_in(by_name[spec["unit"]], spec, time=150)
    grown = [by_name[b["unit"]] for b in units["build"] if b["unit"] in MORPHS]
    if grown:                               # 성큰과 스포어는 크립 콜로니를 짓고 바꾼다. 둘을 더한 값이 설계의 값이 되게 나눈다
        first = by_name[COLONY]
        if first not in out:
            put_in(first, {"name": design["text"]["building_names"][COLONY]}, time=150)
            out[first]["ore"] = min(out[n]["ore"] for n in grown)
        for n in grown:
            out[n]["ore"] = max(0, out[n]["ore"] - out[first]["ore"])
    for spec in fighters(units).values():   # 탄은 공짜로 바로 만든다
        if spec["unit"] in unit_facts.AMMO:
            put_in(by_name[unit_facts.AMMO[spec["unit"]]], {})
    text, fill = design["text"], values(design)
    for unit in (*([depot_of(units)] if uses(design)["workers"] else []), *yard_items(design, stats, ids)):
        if by_name[unit] not in out:
            put_in(by_name[unit], {"name": text["building_names"][unit]})
    signs = {"Terran Beacon": text["pad_attack"], "Terran Flag Beacon": text["pad_center"]} if uses(design)["aims"] else {}
    for pad in pads(design):
        item = design["rules"]["shop"][pad["item"]] if "item" in pad else design["rules"].get("reset", {}) if pad.get("slot") == "pad_reset" else {}
        signs[pad["beacon"]] = pad["text"].format(**{**fill, **{k: item[k] for k in ("price", "count") if k in item}})
    for beacon, sign in signs.items():
        put_in(by_name[beacon], {"name": sign})
    for look in looks:
        put_in(by_name[look["unit"]], look)
    return out


# UNIx 의 자리: 기본값 u8, 체력 u32, 실드 u16, 방어 u8, 시간·미네랄·가스·이름 u16 이 228종씩, 다음이 무기 피해와
# 업그레이드분 u16 이 130개씩
HP, ARMOR, ORE, GUN, GUN_BONUS = 228, 228 * 7, 228 * 10, 228 * 16, 228 * 16 + 130 * 2


def patch_chk(cli, design: dict, stats: dict, ids: dict, looks: list[dict]) -> None:
    """무기 피해, 업그레이드, 기술, 생산을 CHK 에서 한 번에 고친다.

    모두 막은 뒤 설계가 고른 것만 연다. 속도·사거리 업그레이드는 rules.boosts 가 done 이면 끝난 것으로 두어
    버튼 없이 효과만 받는다(레이너 벌처와 토라스크도 받는다). off 면 아예 없다.
    """
    units, boosts = design["units"], int(design["rules"].get("boosts", "done") == "done")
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
        if b["unit"] in MORPHS:
            fill("PUNI", 12 * 228 + by_name[COLONY], 1, 1)
    for spec in fighters(units).values():   # 만들 수 없게 막아 두면 탄이 안 채워진다
        if spec["unit"] in unit_facts.AMMO:
            fill("PUNI", 12 * 228 + by_name[unit_facts.AMMO[spec["unit"]]], 1, 1)
    # PUPx: 플레이어별 최대·시작 24x61, 기본 최대·시작 2x61, 기본 따름 12x61
    fill("PUPx", 0, 24 * 61, 0)
    fill("PUPx", 24 * 61, 16, 0)
    fill("PUPx", 24 * 61 + 16, 45, boosts)
    fill("PUPx", 25 * 61, 16, 0)
    fill("PUPx", 25 * 61 + 16, 45, boosts)
    fill("PUPx", 26 * 61, 12 * 61, 1)
    for n, r in upgrade_rows(design, stats, ids).items():
        fill("PUPx", 24 * 61 + n, 1, r["max"])
        fill("PUPx", 25 * 61 + n, 1, r["start"])
        # UPGx: 기본값 따름 61(+1), 미네랄, 단계마다 더하는 미네랄, 가스, 더하는 가스, 시간, 더하는 시간
        fill("UPGx", n, 1, 0)
        # 게임은 시작 단계만큼 이미 오른 값을 받는다. 첫 값이 ore 가 되게 뺀다
        for k, value in enumerate((r["ore"] - r["start"] * r["step"], r["step"], 0, 0, max(1, round(r["seconds"] * 23.81)), 0)):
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
    more = {"Start Location": seats}
    if "core" in design["units"]:
        more[design["units"]["core"]["unit"]] = seats
    if uses(design)["workers"]:
        more[depot_of(design["units"])] = humans
    if uses(design)["leader"]:
        more[design["units"]["leader"]["unit"]] = humans
    if "detector" in design["units"]:
        more[design["units"]["detector"]["unit"]] = seats
    for name, n in more.items():
        p.need(count(name) >= n, name, f"{n}개여야 하는데 맵에는 {count(name)}개입니다")
    w, h = design["map"]["size"]
    dark = [n for n in bots(design) if any(v >> (n - 1) & 1 for v in raw[body["MASK"]:body["MASK"] + w * h])]
    p.need(not dark, "MASK", f"컴퓨터 {', '.join(map(str, dark))}번에게 검은 땅이 남아 트리거로 세우는 건물이 안 섭니다")
    if teams.spec(design):
        p += teams.check_forces(raw, body["FORC"], teams.of(design))
    return p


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


def place_units(cli, design: dict, stats: dict, ids: dict, mines: dict, sheds: dict, more: list[dict]) -> None:
    plan, units, where = design["map"], design["units"], spots(design)
    humans = design["players"]["humans"]
    team, on = teams.of(design), uses(design)
    safe: list[str] = []                    # 다치지 않게 할 유닛
    heroes_ = {h["unit"] for h in units["heroes"].values()}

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

    chooser, core = units["chooser"]["unit"], units.get("core", {}).get("unit")
    here = pads(design)
    for p, (x, y) in enumerate(plan["rooms"], 1):
        put_at("Start Location", x, y, p)
        if core:
            building(core, x, y, p)
        if "detector" in units:
            put_at(units["detector"]["unit"], x, y + 3, p, True)
        if on["aims"]:
            put_at("Terran Beacon", *where[f"aim {p}"][:2], team.flag(p) if team else p)
        if p > humans:
            continue
        if on["leader"]:
            put_at(units["leader"]["unit"], *where[f"drive {p}"][:2], p, True)
        for name in [n for n in ("attack home", "shop home") if n in where]:
            put_at(chooser, where[name][0] + (p % 3 - 1) * .4, where[name][1] + (p // 3 - 1) * .4, p, True)
        if p in mines:
            (hx, hy), patches = mines[p]
            building(depot_of(units), hx + 2, hy + 1.5, p, True)
            for a, b in patches:
                put_at("Mineral Field (Type 1)", a + 1, b + .5, 12)
    if on["aims"]:
        put_at("Terran Flag Beacon", *where["aim 0"][:2], 12)
    for pad in here:
        x, y = where[pad["name"]][:2]
        put_at(pad["beacon"], x, y, 12)
        if "hero" in pad:                   # 비콘 바깥쪽에 그 영웅을 세워 누르면 이름과 능력치가 보인다
            hx, hy = plan["booths"]["hero"]
            far = math.hypot(x - hx, y - hy)
            put_at(units["heroes"][pad["hero"]]["unit"], x + (x - hx) / far * 2.6, y + (y - hy) / far * 2.6, 12, True)
    items = yard_items(design, stats, ids)
    if items and "yard" in plan:            # 사람마다 줄을 바꿔 새로 시작한다
        yx, yy, yw, _ = plan["yard"]
        cols = int(yw // 5)
        lines = math.ceil(len(items) / cols)
        side = max(0, cols - len(items)) * 2.5      # 한 줄이 안 차면 가운데로 모은다
        for p in range(1, humans + 1):
            for n, what in enumerate(items):
                building(what, yx + side + n % cols * 5 + 2.5, yy + ((p - 1) * lines + n // cols) * 4 + 2, p, True)
    for p, found in sheds.items():
        for what, (x, y) in zip(items, found):
            building(what, x + sizes[what][0] / 2, y + sizes[what][1] / 2, p, True)
    for one in more:
        cli.place(one["unit"], *one["at"], owner=one.get("owner", 12))
        if one.get("invincible"):
            safe.append(one["unit"])
    for row in cli.units():
        if row["type_name"] in safe and (row["type_name"] not in heroes_ or row["owner"] == 12):
            cli.edit("unit", "set", cli.path, str(row["index"]), "--invincible", "on")
        elif row["type_name"] == "Mineral Field (Type 1)":
            cli.set_resource(row["index"], units["depot"]["ore"])


def check_cells_saved(cli, body: str, stats: dict) -> Problems:
    """숫자를 적는 칸의 유닛 번호가 글에 적은 유닛 그대로 저장됐는지. 다르면 두 값이 한 칸을 나눠 쓰게 된다."""
    p, by_name = Problems("저장한 맵"), {row["name"]: int(n) for n, row in stats.items()}
    want = {by_name[n]: n for n in re.findall(r'Deaths\("[^"]+", "([^"]+)"', body) if n in by_name}
    raw, at = read_chk(cli)
    end, got = at["TRIG"] + struct.unpack_from("<I", raw, at["TRIG"] - 4)[0], set()
    for o in range(at["TRIG"], end, 2400):  # 조건 15 는 Deaths, 동작 45 는 Set Deaths. 플레이어 번호가 27 이상이면 EUD 라 뺀다
        got |= {struct.unpack_from("<H", raw, c + 12)[0] for c in range(o, o + 320, 20) if raw[c + 15] == 15 and struct.unpack_from("<I", raw, c + 4)[0] < 27}
        got |= {struct.unpack_from("<H", raw, a + 24)[0] for a in range(o + 320, o + 2368, 32) if raw[a + 26] == 45 and struct.unpack_from("<I", raw, a + 16)[0] < 27}
    got = {n for n in got if n < 228}
    for n in sorted(set(want) - got):
        p.need(False, want[n], f"숫자를 적는 칸인데 {n}번으로 저장되지 않았습니다. 다른 유닛의 칸을 쓰세요")
    for n in sorted(got - set(want)):
        p.need(False, stats[str(n)]["name"], f"적지 않은 칸({n}번)이 저장되었습니다. 다른 칸의 번호가 바뀐 것입니다")
    return p


def check_bodies(cli, design: dict, stats: dict) -> Problems:
    """미리 놓은 땅 유닛의 몸이 벽에 닿지 않는지. 닿으면 시작할 때 "유닛을 놓을 수 없다" 는 글이 뜬다.

    OpenBW 의 place_completed_unit 을 따른다. 건물과 비콘은 자리를 보지 않고, 유닛끼리 겹친 것은 옆 빈자리로 옮겨져 괜찮다."""
    p, (w, h) = Problems("저장한 맵"), design["map"]["size"]
    grid = scmap.walk_grid(cli, design["map"]["tileset"], 0, 0, w, h)
    for row in cli.units():
        v = stats[str(row["type"])]
        if not v["flags"] & 1 and not v["flyer"]:
            x, y = row["x"], row["y"]
            p.need(spawn_spots.stands(grid, v["body"], x, y), f"{v['name']} ({x / 32:.0f}, {y / 32:.0f})",
                   "몸이 벽에 닿아 게임이 놓지 못합니다. 그 자리의 비콘 자리(map.booths)나 --extra 의 자리를 옮기거나 땅을 넓히세요")
    return p


def bots(design: dict) -> list[int]:
    """컴퓨터의 자리 번호."""
    humans = design["players"]["humans"]
    return list(range(humans + 1, humans + design["players"]["computers"] + 1))


def light(cli, design: dict) -> None:
    """처음부터 보이는 곳. 안 가 본 곳은 검은 것이 기본이고, 비콘 자리와 가운데는 늘 밝힌다. 제 방은 제 유닛이 밝힌다.

    컴퓨터의 가리개는 모두 걷는다. 게임은 건물의 주인이 안 가 본 땅에는 트리거로도 건물을 안 세운다(OpenBW 의 can_place_building).
    가리개는 플레이어마다 따로라 사람의 화면은 그대로 검다."""
    humans, plan = design["players"]["humans"], design["map"]
    if design["players"]["computers"]:
        cli.edit("fog", "all", cli.path, ",".join(str(p) for p in bots(design)), "off")
    if sight(design) == "all":
        scmap.reveal_for_all(cli, humans, spacing=18)
        return
    boxes = list(booth_boxes(design).values())
    if "yard" in plan and uses(design)["yard"]:
        boxes.append(plan["yard"])
    if sight(design) == "center":
        cx, cy, size = plan["center"]
        boxes.append([cx - size / 2, cy - size / 2, size, size])
    for x, y, w, h in boxes:
        scmap.reveal_rect(cli, humans, int(x), int(y), int(w), int(h), spacing=14)


def build(out: str, design: dict, stats: dict, extra: dict | None = None, extra_triggers: str = "",
          games: int = simulate.GAMES, keep: bool = False, others: dict | None = None) -> dict:
    """맵을 만든다. games 가 0 이면 모의를 건너뛴다(테스트용). 검사에 걸리면 Refused 를 낸다.

    others 는 닮았는지 견줄 {이름: 설계} 다. 문제는 종류별로 모두 모아 한 번에 알린다. keep 이면 거절할 때 지형만 있는 맵을 다른 이름으로 남긴다.
    """
    extra = extra or {}
    if not out.lower().endswith(".scx"):
        fail(out, "브루드워 맵이라 출력은 .scx 여야 합니다")
    ids, wrong = check(design, stats)
    wrong += alike(design, others or {})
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
            air = known and all_fly(design, stats)
            walks, bad = Ground(cli, design, air).check()   # 장식을 얹기 전에 구도부터 본다
            wrong += bad
            if games and known and math.inf not in walks.values() and all(k != "규칙과 조합" for k, *_ in wrong):
                report = simulate.judge(design, stats, walks, games)
                wrong += report["why"]
        if not wrong:
            decorate(cli, design, Ground(cli, design, air))
            land = Ground(cli, design, air)
            walks, wrong = land.check()
            on, items, sheds = uses(design), yard_items(design, stats, ids), {}
            mines = {i: land.mine(room, design["units"]["depot"]["patches"])
                     for i, room in enumerate(plan["rooms"][:humans], 1)} if on["workers"] else {}
            for i, found in mines.items():
                wrong.need(found, f"map.rooms[{i}]", "미네랄과 넥서스를 놓을 터가 없습니다. 방을 넓히거나 건물이 되는 "
                           "지형으로 까세요. units.depot.patches 를 줄여도 됩니다")
            if items and "yard" not in plan:
                body = {row["name"]: (row["place_w"], row["place_h"]) for row in stats.values()}
                for i, room in enumerate(plan["rooms"][:humans], 1):
                    got = mines.get(i)
                    held = [(*got[0], 4, 3), *((a, b, 2, 1) for a, b in got[1])] if got else []
                    sheds[i] = land.shelf(room, [body[n] for n in items], held)
                    wrong.need(sheds[i], f"map.rooms[{i}]", f"업그레이드 건물 {len(items)}개를 방에 놓을 터가 없습니다. 방을 넓히거나 map.yard_why 를 빼고 map.yard 로 마당을 따로 두세요")
        if wrong:
            if keep:
                os.replace(tmp, out[:-4] + "-거절됨-쓰지마세요.scx")
            raise Refused(wrong)
        fill = values(design)
        cli.set_map_name(text["title"].format(**fill), text["description"].format(**fill))
        scmap.setup_usemap_players(cli, humans, list(range(humans + 1, humans + computers + 1)), "terran", "zerg")
        if teams.spec(design):
            teams.set_forces(cli, teams.of(design))
        for force, key in ((1, "people"), (2, "computers"))[:1 + bool(computers)] if not teams.spec(design) else ():
            cli.edit("force", "set", tmp, str(force), "--name", text[key], "--random-allies", "off",
                     "--allied-victory", "off", "--shared-vision", "off")
        add_locations(cli, design, extra.get("locations", []))
        set_units(cli, design, stats, ids, looks)
        place_units(cli, design, stats, ids, mines, sheds, extra.get("units", []))
        light(cli, design)
        placed = [row.get("unit") for part in ("units", "looks") for row in extra.get(part, [])]
        body = scmap.TRIGGER_SEP.join([triggers(grades.tell_heroes(design, stats, ids), placed), *grades.triggers(design, stats, ids)])
        if extra_triggers.strip():
            body += scmap.TRIGGER_SEP + settle(extra_triggers.strip(), {k: v for k, v in dodge(design, placed).items() if k not in placed})       # 더 놓은 유닛의 이름은 그 유닛을 뜻한다
        cli.apply_triggers(body)
        cli.apply_briefing(briefing(design))
        fix_names.apply(tmp)     # 지은 이름이 게임에 나오게 한다. 능력치와 무기 피해는 그대로다
        moved = spawn_spots.nudge(tmp)      # 트리거로 만드는 유닛이 벽에 걸리는 자리를 조금 옮긴다. 못 옮기면 여기서 거절된다
        wrong = check_saved(cli, design, stats, ids, looks)
        wrong += check_bodies(cli, design, stats)
        wrong += check_cells_saved(cli, body, stats)
        if grades.spec(design):
            wrong += grades.check_saved(cli, design, stats, ids)
        if wrong:
            raise Refused(wrong)
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return {"ids": ids, "notes": notes(design) + moved, "walks": [walks[0, i] for i in range(1, len(plan["rooms"]) + 1)],
            "eud": grades.report(design, stats, ids), **report}


GUIDE = """설계 파일이 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다.
NOTES.md 의 "새 맵을 설계하는 순서" 를 따라 설계를 쓰고 --design 으로 주세요. 정할 것:
  concept, dilemmas  플레이어가 처한 상황 한 문장과 계속 하게 되는 고민 두세 가지
  players            사람 자리와 컴퓨터 수 (합이 방의 수. 컴퓨터가 0 이면 사람끼리만)
  map                크기, 타일셋, 방 자리, 가운데, 길과 지형, 상점 자리
  play               난이도와 한 판의 길이
  rules              이기는 길(킬, 시간, 혼자 남기), 나오는 것(랜덤, 한 종류, 킬로 진화), 간격, 상점, 미네랄
  units              기본 유닛, 진화 차례, 영웅과 얻는 길, 조합식, 지키는 건물
  text               화면에 보이는 모든 글
examples/ 는 보고 배우는 것입니다. 베껴서 조금 고치지 말고 새로 설계하세요."""


def examples() -> dict[str, dict]:
    """examples 의 설계 모두."""
    folder = os.path.join(HERE, "examples")
    return {f"예시 {n}": load_json(path) for n in sorted(os.listdir(folder)) if os.path.exists(path := os.path.join(folder, n, "design.json"))}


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
    ap.add_argument("--against", action="append", default=[], metavar="JSON", help="닮았는지 견줄, 먼저 만든 맵의 설계 (여러 번 가능). examples 와는 늘 견준다")
    ap.add_argument("--similar", metavar="까닭", help="닮아도 만든다. 사용자가 비슷하게 해 달라고 했을 때만")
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
                    scmap.TRIGGER_SEP.join(more), keep=args.keep, others=None if args.similar else {**examples(), **{p: load_json(p) for p in args.against}})
    except (OSError, ValueError, CliError) as e:
        print(f"맵을 내보내지 않았습니다. {e}", file=sys.stderr)
        kept = args.out[:-4] + "-거절됨-쓰지마세요.scx"
        if isinstance(e, Refused) and args.keep and os.path.exists(kept):
            print(f"지형만 있는 맵을 남겼습니다: {kept}", file=sys.stderr)
        return 1
    print(f"만들었습니다: {args.out}")
    print("  방에서 가운데까지: " + ", ".join(f"{d:.0f}" for d in got["walks"]) + "칸")
    for line in [*got["notes"], *got.get("lines", []), *got["eud"]]:
        print("  " + line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
