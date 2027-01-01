#!/usr/bin/env python3
"""표식으로 지도를 다니고 영웅 둘로 싸워 마을을 하나씩 되찾는 협동 RPG 맵의 골격.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design 설계.json out.scx [--players N] [--unit slime=히드라]
                      [--extra-triggers 더할트리거.txt] [--extra-objects 더할것.json]
    python3 recipe.py --design 설계.json --check       # 재기만 하고 맵은 안 만든다

정해진 맵은 없다. 구도·지형·배치·글·수치는 설계 파일에서 오고, 여기에는 규칙과 검사만 있다.
설계하는 순서와 기준은 NOTES.md 에 있다. 기준에 못 미치는 설계는 까닭을 알리고 만들지 않는다.
"""
from __future__ import annotations

import argparse
import copy
import math
import os
import random
import re
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import balance   # noqa: E402
import design as D   # noqa: E402  (scripts 를 찾아 둔다)
import rules     # noqa: E402
import scmap     # noqa: E402
import spawn_spots   # noqa: E402
import terrain   # noqa: E402
from design import FOE, KEEP, Rejected  # noqa: E402
from rules import fill  # noqa: E402
from scmap import CliError  # noqa: E402

BODY = 4                      # 길을 잴 때의 몸집(미니타일)
# 값 표시: 비콘 옆에 놓는 미네랄. 남은 양이 값이고 이름에도 값이 나온다. 이름은 종류마다 하나라 승급과 부적을 나눈다
TAGS = [f"Mineral Field (Type {n})" for n in (1, 2, 3)]
TAG_FAR = 4                   # 비콘 한가운데에서 값 표시까지 이 칸 안
HURT = 40                     # 되찾기 전 마을 건물의 체력 %. 불은 붙어 보이고, 3분의 1 아래로 타서 무너지지는 않는다


POWERED = {"Protoss Forge", "Protoss Templar Archives", "Protoss Cybernetics Core", "Protoss Fleet Beacon", "Protoss Robotics Support Bay"}      # 대기실에 놓는 것 가운데 파일런 힘이 있어야 켜지는 건물


def lit(pylon, spot) -> bool:
    """파일런 힘이 닿는 자리인가(픽셀). OpenBW 의 is_in_psionic_matrix_range: 가로 8칸, 세로 5칸, 모서리는 깎인다."""
    dx, dy = abs(spot[0] - pylon[0]), abs(spot[1] - pylon[1])
    return dx < 256 and dy < 160 and dx // 32 < (8, 8, 7, 6, 3)[dy // 32]


def unlit(units, rooms) -> list[str]:
    """대기실마다 같은 방, 같은 주인의 파일런 힘이 안 닿는 프로토스 건물. 꺼져 있으면 버튼이 안 눌린다. rooms 는 {이름: 네모}."""
    bad = []
    for name, (l, t, r, b) in rooms.items():
        here = [(u, x, y, p) for u, x, y, p in units if l <= x <= r and t <= y <= b]
        bad += [f"{name} 의 {u} ({x // 32}, {y // 32}) 이 꺼져 있습니다. 같은 주인의 파일런이 멀어 버튼이 안 눌립니다"
                for u, x, y, p in here if u in POWERED and not any(v == "Protoss Pylon" and q == p and lit((a, c), (x, y)) for v, a, c, q in here)]
    return bad


# --- 배치 ---

def tags(design: dict) -> dict[str, str]:
    """돈을 쓰는 비콘 -> 옆에 놓을 미네랄 종류. 이름이 같은 것끼리 한 종류를 쓴다."""
    rows = rules.shops(design)
    kinds = list(dict.fromkeys(key.rsplit(" ", 1)[0] if key.startswith("promote") else key for key, *_ in rows))
    return {key: TAGS[kinds.index(key.rsplit(" ", 1)[0] if key.startswith("promote") else key)] for key, *_ in rows}


def shop_spots(design: dict) -> dict[str, list]:
    out = {f"promote {n} {order}": at for n, up in enumerate(design["promote"], 1) for order, at in zip(D.orders(design), up["at"])}
    return {**out, **{k: design["options"][k]["at"] for k in rules.stores(design)}}


def gate_line(grid, line, body) -> tuple[list[tuple[int, int]], tuple[int, int]]:
    """휜 길의 한가운데를 가로막는 건물 자리(픽셀)들과 문 한가운데. 땅이 끝나는 데까지 양쪽으로 뻗는다."""
    walk = lambda x, y: 0 <= int(y) // 8 < len(grid) and 0 <= int(x) // 8 < len(grid[0]) and grid[int(y) // 8][int(x) // 8]
    whole = sum(math.dist(a, b) for a, b in zip(line, line[1:]))
    best = None
    for part in [k / 40 for k in range(10, 31)]:
        go = whole * part
        for a, b in zip(line, line[1:]):
            step = math.dist(a, b)
            if go <= step or b is line[-1]:
                x, y = a[0] + (b[0] - a[0]) * go / step, a[1] + (b[1] - a[1]) * go / step
                dx, dy = -(b[1] - a[1]) / step, (b[0] - a[0]) / step
                break
            go -= step
        x, y, ends = x * 32 + 16, y * 32 + 16, []
        if not walk(x, y):
            continue
        for sign in (1, -1):
            far, dry = 0, 0
            while far < 14 * 32 and dry < 5:           # 물이나 절벽이 40픽셀 이어지면 땅이 끝난 것이다
                far += 8
                dry = 0 if walk(x + dx * sign * far, y + dy * sign * far) else dry + 1
            ends.append(far - dry * 8)
        if best is None or sum(ends) < best[0]:
            best = (sum(ends), x, y, dx, dy, ends)
    if best is None or best[0] > 16 * 32:
        raise ValueError("길을 막을 좁은 목이 없습니다. 그 길(roads 의 반폭)을 좁히거나 두 자리를 더 띄우세요")
    _, x, y, dx, dy, (plus, minus) = best
    # 이웃한 몸끼리 겹치게 놓아야 표식이 사이로 못 빠져나간다
    count = max(1, math.ceil((plus + minus + 16) / (.85 * min(body[0] + body[2], body[1] + body[3]))))
    spots = []
    for k in range(count + 1):
        far = -minus - 8 + (plus + minus + 16) * k / count
        spots.append((int(x + dx * far), int(y + dy * far)))
    return spots, (int(x), int(y))


def layout(design: dict, stats: dict, cli) -> dict:
    """설계의 자리를 실제 땅에 맞춘다. 못 놓거나 못 가는 자리는 모두 모아 알린다."""
    (wide, high), bad = design["size"], []
    tileset = design["terrain"]["tileset"]
    grid = scmap.walk_grid(cli, tileset, 0, 0, wide, high)
    yard = terrain.Yard(terrain.build_grid(cli, tileset, (wide, high)), stats)
    units, boxes = [], {}                       # units: (유닛, x, y, 주인, 무적, 체력 %)
    centre = lambda t: (int(t[0] * 32 + 16), int(t[1] * 32 + 16))

    def box(at, w, h=None):
        x, y = centre(at)
        w, h = w * 16, (h or w) * 16
        return tuple(int(v) for v in (max(0, x - w), max(0, y - h), min(wide * 32, x + w), min(high * 32, y + h)))

    def attempt(what, make):
        try:
            return make()
        except ValueError as e:
            bad.append(f"{what}: {e}")

    home, towns, zones, final = design["home"], design["villages"], design["zones"], design.get("final")
    signs, near_wall = D.signs(design), {"left": (-1, 0), "right": (1, 0), "top": (0, -1), "bottom": (0, 1), "center": (0, 0)}
    start = tuple(home["heal"])

    # 따로 떨어진 방들
    for name, a in D.fields(design).items():
        at, (w, h) = a["at"], a["size"]
        boxes[name] = box(at, w + 2, h + 2)
        side = lambda k: box((at[0] + near_wall[k][0] * w * .33, at[1] + near_wall[k][1] * h * .3), 4)
        boxes[f"{name} ours"] = side(a["ours"])
        boxes.update({f"{name} foes {n}": side(k) for n, k in enumerate(a["foes"], 1)})
    # 나는 적은 벽 너머로 조금 나간다. 다른 방이나 지역에 닿지 않는 만큼만 넓혀서 센다
    others = [(name, at, size) for name, at, size in D.halls(design)] + [(p["at"], p["at"], [2 * p["radius"]] * 2) for p in [home, *towns, *zones]]
    for name in sorted(D.skies(design, stats)):
        at, (w, h) = D.fields(design)[name]["at"], D.fields(design)[name]["size"]
        gap = min(max(abs(at[0] - to[0]) - (w + a) / 2, abs(at[1] - to[1]) - (h + b) / 2) for key, to, (a, b) in others if key != name)
        room = max(1, min(6, int(gap) - 2))
        boxes[f"sky {name}"] = box(at, w + 2 * room, h + 2 * room)
    for name in D.dim(design):                          # 숨는 적이 나오는 방에는 마을 쪽 감시 유닛을 띄운다. 시야를 나눠 받은 사람도 숨은 적을 본다
        at, (w, h) = D.fields(design)[name]["at"], D.fields(design)[name]["size"]
        nx, ny = math.ceil(w / 14), math.ceil(h / 14)
        units += [(D.EYE, *centre((at[0] + ((a + .5) / nx - .5) * w, at[1] + ((b + .5) / ny - .5) * h)), KEEP, True, 100) for a in range(nx) for b in range(ny)]
    boxes["prey"] = box(next(iter(design["arenas"].values()))["at"], 3)
    hx, hy = design["hall"]["at"]
    boxes["hall"] = box((hx, hy), 4, 3)
    for c in design["classes"]:
        x, y = c["pad"]
        up = -1 if y < hy else 1
        look = (x, y + up * 2)
        units.append((signs["pad"], *centre((x, y)), KEEP, False, 100))
        body, many, (sx, sy) = stats[c["stages"][0]["unit"]]["body"], D.copies(design), centre(look)
        step = body[0] + body[2] + 2                    # 고를 수 있는 사람 수만큼 나란히 세운다
        units += [(c["stages"][0]["unit"], int(sx + (k - (many - 1) / 2) * step), sy, KEEP, True, 100) for k in range(many)]
        boxes[f"pad {c['id']}"], boxes[f"show {c['id']}"] = box((x, y), 3, 2), box(look, 3, 2)
    for i, at in enumerate(design["rooms"]["at"], 1):
        w, h = design["rooms"]["size"]
        boxes[f"room {i}"] = box(at, w + 2, h + 2)
        spot = (at[0], at[1] + h // 2 - 2)
        boxes[f"party {i}"], boxes[f"near {i}"] = box(spot, 4, 3), box(start, 3)
        yard.reserve(spot[0] - 3, spot[1] - 1, 7, 3)
        used = D.yard_of(design, stats)
        def furnish(at=at):
            spots = sorted(((at[0] + a, at[1] + b) for a in range(-(w // 2) + 1, w // 2) for b in range(-(h // 2) + 1, h // 2)),
                           key=lambda s: (s[1], s[0]))
            # 요구 건물은 누를 일이 없어 한자리에 겹쳐 놓는다. 고른 영웅의 것만 남는다
            idle = [u for u in ("Zerg Hive", "Terran Science Facility", "Protoss Templar Archives", "Protoss Fleet Beacon") if u in used]
            pile = yard.near(idle[0], spots, 0) if idle else None
            labs = sorted((u for u in used if u not in idle), key=lambda n: -stats[n]["place_w"] * stats[n]["place_h"])
            put = {u: pile for u in idle}
            if "Protoss Pylon" in labs:             # 포지와 파일런을 먼저 놓는다. 파일런은 둘 다에 힘이 닿는 자리에만 선다
                put.update({n: yard.near(n, spots, 0) for n in labs if n in POWERED})
                near = [s for s in spots if all(lit((s[0] * 32, s[1] * 32), put[u]) for u in POWERED & set(put))]
                put["Protoss Pylon"] = yard.near("Protoss Pylon", near, 0)
            put.update({n: yard.near(n, spots, 0) for n in labs if n not in put})
            return [(u, *at, KEEP, True, 100) for u, at in put.items()]
        units += attempt(f"rooms.at {at} 에 강화 건물({', '.join(used)})", furnish) or []

    # 마을: 회복하는 곳, 건물, 마을 사람, 앞을 막은 보스
    spots = {"inn home": home["heal"], **{f"inn {v['id']}": v["heal"] for v in towns}, **({"portal": final["portal"]} if final else {}), **shop_spots(design)}
    for key, at in spots.items():
        boxes[key] = box(at, 3) if key.startswith("inn") else box(at, 3, 2)
        yard.reserve(at[0] - 1, at[1] - 1, 4, 4)
        shop = design.get("options", {}).get(key)
        units.append((shop["sign"] if shop else signs[key.split()[0]], *centre(at), KEEP, False, 100))
    for v in towns:
        yard.reserve(v["lair"][0] - 2, v["lair"][1] - 2, 5, 5)
        boxes[f"lair {v['id']}"], boxes[f"touch {v['id']}"], boxes[f"warn {v['id']}"] = box(v["lair"], 4), box(v["lair"], 6), box(v["lair"], 17)
        units.append((v["boss"]["unit"], *centre(v["lair"]), FOE, False, 100))
        if D.hides(v["boss"]["unit"]):
            units.append((D.EYE, *centre(v["lair"]), KEEP, True, 100))
    lines, text_folk = [line for line in terrain.curves(design).values()], design["text"].get("folk", {})
    for key, h in [("home", home), *((v["id"], v) for v in towns)]:
        boxes[f"town {key}"] = box(h["at"], h["radius"] * 2 + 2)
        rng = random.Random(f"{design['terrain'].get('seed', 1)} {key}")
        fx, fy = h["heal"][0], h["heal"][1] + 3
        boxes[f"folk {key}"] = box((fx, fy), 3)
        yard.reserve(fx - 1, fy - 1, 3, 3)
        def build_town(h=h, rng=rng, key=key):
            put = []
            for name, count, *at in h["houses"]:         # 자리를 적은 건물은 그 둘레의 가까운 빈터에 선다
                around = terrain.spiral(at[0], 5) if at else terrain.spiral(h["at"], h["radius"] + 1, rng)
                near = [s for s in around if all(terrain.line_gap(*s, line) > 2.4 for line in lines)]
                gap = int(any(yard.fits(name, *s) for s in near))      # 자리가 빠듯하면 건물끼리 붙인다. 표식은 작아서 돌아간다
                put += [(name, *yard.near(name, near, gap), KEEP, True, 100 if key == "home" else HURT) for _ in range(count)]
            return put
        units += attempt(f"{key}.houses", build_town) or []
        # 말을 거는 주민. 마을 안에 흩어져 서고, 표식이 다가가면 한마디 한다
        words = text_folk.get(key, [])
        if words:
            stand, told = terrain.reach_map(grid, tuple(h["heal"]), yard.blocks, BODY), [(s[0] + 1, s[1]) for k, s in spots.items() if math.dist(s, h["at"]) < h["radius"] + 4]
            for n in range(1, len(words) + 1):
                def settle(h=h, told=tuple(told)):
                    for x, y in terrain.spiral(h["at"], h["radius"]):
                        if all(math.dist((x, y), t) >= 4 for t in told) and math.dist((x, y), h["at"]) <= h["radius"] and (x * 4 + 2, y * 4 + 2) in stand \
                                and (key == "home" or math.dist((x, y), h["lair"]) > 5) and not any((x + a, y + b) in yard.used for a in (0, 1) for b in (0, 1)) and all(terrain.line_gap(x, y, line) > 1.5 for line in lines):
                            yard.reserve(x, y, 1, 1)
                            return x, y
                    raise ValueError(f"주민 {len(words)}명이 설 자리가 없습니다. 말을 줄이거나 radius 를 키우세요")
                at = attempt(f"text.folk.{key}", settle)
                if at:
                    told.append(at)
                    boxes[f"talk {key} {n}"] = box(at, 4)
                    units.append((rules.folk(design), *centre(at), KEEP, True, 100))
    marks = tags(design)
    for key, price, _ in rules.shops(design):
        x, y = spots[key]
        # 표식이 오가는 남쪽보다 뒤쪽과 옆을 먼저 본다. 그림이 위로 솟아 비콘을 가리지 않는다
        beside = [(x, y - 2), (x + 1, y - 2), (x + 4, y), (x - 2, y), (x + 4, y + 1), (x - 2, y + 1), (x, y - 3), (x + 4, y - 1), (x - 2, y - 1), (x, y + 3), (x + 1, y + 3)]
        beside = [s for s in beside if all(terrain.line_gap(*s, line) > 2 for line in lines)] + beside
        tag = attempt(f"{key} 비콘 옆의 값 표시", lambda: yard.near(marks[key], beside, 0))
        if tag:
            units.append((marks[key], *tag, 12, False, 100, price))
        # 사고 나면 내려놓을 자리. 어느 비콘에도 안 닿게 떨어뜨린다
        ground = terrain.reach_map(grid, (x, y), yard.blocks, BODY)
        def aside():
            for s in terrain.spiral((x, y), 8):
                if all(abs(s[0] - b[0]) > 3 or abs(s[1] - b[1]) > 3 for b in spots.values()) and all((s[0] * 4 + 2 + a, s[1] * 4 + 2 + b) in ground for a in (-2, 2) for b in (-2, 2)) \
                        and not any((s[0] + a, s[1] + b) in yard.used for a in (-1, 0, 1) for b in (-1, 0, 1)):
                    return s
            raise ValueError("사고 나서 내려놓을 빈터가 둘레 8칸 안에 없습니다. 비콘을 옮기거나 건물을 줄이세요")
        spot = attempt(f"{key} 비콘", aside)
        if spot:
            boxes[f"off {key}"] = box(spot, 2)
    if bad:
        raise Rejected(bad)

    # 문을 모두 닫았을 때와 모두 열었을 때 걸어서 닿는 곳
    blocks, gates, post = list(yard.blocks), {}, stats[design.get("gate_unit") or "Terran Supply Depot"]["body"]
    curve = terrain.curves(design)
    for v in towns:
        if "gate" in v:
            pair = tuple(v["gate"].get("road", ()))
            line = curve.get(pair) or curve.get(pair[::-1])
            if not line:
                bad.append(f"villages {v['id']}.gate.road {list(pair)} 가 roads 에 없습니다")
                continue
            made = attempt(f"villages {v['id']}.gate", lambda: gate_line(grid, line, post))
            if made:
                gates[v["id"]] = made[0]
                xs, ys = [p[0] for p in made[0]], [p[1] for p in made[0]]
                boxes[f"gate {v['id']}"] = (max(0, min(xs) - 24), max(0, min(ys) - 24), max(xs) + 24, max(ys) + 24)
                units += [(design["gate_unit"], x, y, KEEP, True, 100) for x, y in made[0]]
    wall = lambda spots: [(x - post[0], y - post[1], x + post[2], y + post[3]) for x, y in spots]
    area = terrain.reach_map(grid, start, blocks, BODY)
    if not area:
        bad.append(f"home.heal {list(start)} 에 설 수 없습니다")
    # 표식(시민)은 작아서 좁은 틈도 지난다. 막혔는지는 작은 몸으로 잰다
    slim = terrain.reach_map(grid, start, blocks, 2)
    for name, at, (w, h) in D.halls(design):
        if any((x, y) in slim for x in range(int((at[0] - w / 2) * 4), int((at[0] + w / 2) * 4), 3) for y in range(int((at[1] - h / 2) * 4), int((at[1] + h / 2) * 4), 3)):
            bad.append(f"{name} 방에 마을에서 걸어갈 수 있습니다. 둘레를 못 걷는 땅으로 띄우세요")
        inner = terrain.reach_map(grid, (int(at[0]), int(at[1])), (), 2)
        for other, to, _ in D.halls(design):
            if other != name and (int(to[0]) * 4 + 2, int(to[1]) * 4 + 2) in inner:
                bad.append(f"{name} 과 {other} 방이 이어졌습니다. 방 사이를 8칸 넘게 띄우세요(절벽과 물가가 2~3칸씩 차지합니다)")
        if name == "hall":
            for c in design["classes"]:
                for key in ("pad", "show"):
                    b = boxes[f"{key} {c['id']}"]
                    if not all(((b[0] + b[2]) // 16 + a, (b[1] + b[3]) // 16 + e) in inner for a in (-2, 0, 2) for e in (-2, 0, 2)):
                        bad.append(f"classes {c['id']}.pad {c['pad']}: {'비콘' if key == 'pad' else '뒤에 서는 영웅의 자리'}에 설 수 없습니다. 고르는 방(hall) 안쪽으로 옮기세요")
        full = sum((x, y) in inner for x in range(int((at[0] - w / 2) * 4) + 6, int((at[0] + w / 2) * 4) - 6)
                   for y in range(int((at[1] - h / 2) * 4) + 6, int((at[1] + h / 2) * 4) - 6))
        room = max(1, (w * 4 - 12) * (h * 4 - 12))
        if full / room < .9:
            bad.append(f"{name} 방의 바닥이 {full * 100 // room}% 만 걸을 수 있습니다. 막는 층의 clear 를 넓히거나 halls 로 칠하는 크기를 키우세요")
    order, opened = D.order(design), []
    for v in towns:
        if v["id"] not in gates:
            continue
        shut = terrain.reach_map(grid, start, blocks + wall(gates[v["id"]]), 2)
        if (int(v["lair"][0] * 4 + 2), int(v["lair"][1] * 4 + 2)) in shut:
            bad.append(f"villages {v['id']}: 문을 닫아도 돌아서 갈 수 있습니다. gate.road 를 하나뿐인 길로 하거나 다른 길을 지우세요")
    # 차례대로 구할 때마다 다음 마을과 적어도 한 지역에 갈 수 있나
    for n in range(len(towns) + 1):
        closed = [w for v in towns if v["id"] in gates and not set(v["gate"]["after"]) <= set(opened) for w in wall(gates[v["id"]])]
        now = terrain.reach_map(grid, start, blocks + closed, 3)
        can = lambda at: any((int(at[0] * 4 + 2) + a, int(at[1] * 4 + 2) + b) in now for a in range(-5, 6) for b in range(-5, 6))
        goals = [v for v in towns if v["id"] not in opened and set(v.get("gate", {}).get("after", [])) <= set(opened)]
        for v in goals:
            for key in ("heal", "lair"):
                if not can(v[key]):
                    bad.append(f"villages {v['id']}.{key} {v[key]} 에 갈 차례인데 걸어갈 수 없습니다. roads 와 막는 층을 보세요")
        if n == 0 and not any(can(z["at"]) and z["level"] <= 1 for z in zones):
            bad.append("처음에 걸어갈 수 있는 level 1 지역이 없습니다")
        if n == len(towns):
            bad += [f"{key} {list(at)} 에 걸어갈 수 없습니다" for key, at in spots.items() if not can(at)]
            break
        opened.append(order[n])
    # 지역: 가운데 칸 하나와 도는 자리 셋. 자리끼리 걸어서 이어져야 한다
    for z in zones:
        boxes[f"zone {z['id']}"] = box(z["at"], z["radius"] * 2)
        spot = attempt(f"zones {z['id']}.at", lambda: terrain.settle(area, z["at"], 2, 4))
        if spot:
            boxes[f"den {z['id']}"] = box(spot, 3)
        rng, turn = random.Random(f"{design['terrain'].get('seed', 1)} {z['id']}"), random.Random(z["id"]).uniform(0, 6.28)
        walks = []
        for k in range(3):
            a = turn + k * 2.094
            want = [int(z["at"][0] + math.cos(a) * z["radius"] * .72), int(z["at"][1] + math.sin(a) * z["radius"] * .72)]
            got = attempt(f"zones {z['id']} 의 도는 자리 {k + 1}", lambda: terrain.settle(area, want, 2, 4, [(w, 5) for w in walks]))
            if got:
                walks.append(got)
                boxes[f"walk {z['id']} {k + 1}"] = box(got, 4)
        for p in z["packs"]:
            for k in range(p["roam"]):
                if walks:
                    x, y = centre(walks[(k + z["packs"].index(p)) % len(walks)])
                    units.append((design["foes"][p["mark"]]["unit"], x + rng.randint(-20, 20), y + rng.randint(-20, 20), FOE, False, 100))
    if bad:
        raise Rejected(bad)
    busy = set(yard.used)
    for u, x, y, *_ in units:
        busy |= {(x // 32 + a, y // 32 + b) for a in range(-1, 2) for b in range(-1, 2)}
    # 검게 가려진 채 시작하니 고르는 방만 밝힌다
    units += [("Map Revealer", *centre(design["hall"]["at"]), p, False, 100) for p in range(1, design["players"] + 1)]
    return {"grid": grid, "area": area, "boxes": boxes, "units": units, "busy": busy, "gates": gates}


# --- CHK ---

def sections(raw: bytes) -> dict[bytes, int]:
    """CHK 구역 이름 -> 내용이 시작하는 자리."""
    at, where = 0, {}
    while at + 8 <= len(raw):
        where[bytes(raw[at:at + 4])] = at + 8
        at += 8 + struct.unpack_from("<I", raw, at + 4)[0]
    return where


def read_back(path: str, design: dict, stats: dict) -> list[str]:
    """만든 맵을 다시 읽어 설계와 다른 능력치를 적는다. 모의는 설계 값으로 재므로 다르면 모의가 헛것이다."""
    with tempfile.TemporaryDirectory() as folder:
        chk = os.path.join(folder, "a.chk")
        scmap.Cli(path).run("chk", path, chk)
        with open(chk, "rb") as f:
            raw = f.read()
    bad, pos, first = [], sections(raw)[b"UNIx"], design["growth"]["start"]
    short = lambda at: struct.unpack_from("<H", raw, pos + at)[0]
    for where, s in D.bodies(design):
        name, n, up = s["unit"], stats[s["unit"]]["id"], s.get("bonus", 0)
        have = {"기본값 사용": raw[pos + n], "hp": struct.unpack_from("<I", raw, pos + 228 + 4 * n)[0] / 256,
                "shields": short(228 * 5 + 2 * n), "armor": raw[pos + 228 * 7 + n]}
        want = {"기본값 사용": 0, "hp": s["hp"], "shields": s.get("shields", 0), "armor": s["armor"]}
        for w in D.weapons(stats, name):
            have[f"damage {w}"], want[f"damage {w}"] = short(228 * 16 + 2 * w) + first * up, s["damage"]
            have[f"bonus {w}"], want[f"bonus {w}"] = short(228 * 16 + 260 + 2 * w), up
        bad += [f"{where} {name}: {k} 가 설계 {want[k]}, 맵 {have[k]}" for k in want if have[k] != want[k]]
    rooms = {name: [v * 32 for v in (at[0] - w / 2, at[1] - h / 2, at[0] + w / 2 + 1, at[1] + h / 2 + 1)] for name, at, (w, h) in D.halls(design) if name.startswith("room ")}
    return bad + hidden_prices(path, design, raw) + unlit([(u["type_name"], u["x"], u["y"], u["owner"]) for u in scmap.Cli(path).units()], rooms)


def hidden_prices(path: str, design: dict, raw: bytes) -> list[str]:
    """저장한 맵에서 사기 전에 값이 안 보이는 비콘. 옆 미네랄의 남은 양을 다시 읽어 견준다."""
    fields, bad, pos = [u for u in scmap.Cli(path).units() if u["type_name"] in TAGS], [], sections(raw)[b"UNIx"]
    spots = shop_spots(design)
    for key, price, _ in rules.shops(design):
        x, y = (v * 32 + 16 for v in spots[key])
        if not any(u["resource"] == price and not raw[pos + u["type"]] and math.dist((x, y), (u["x"], u["y"])) <= TAG_FAR * 32 + 16 for u in fields):
            bad.append(f"{key} 비콘 옆에 값 {price} 이 안 보입니다. 남은 양이 값과 같은 미네랄을 놓아야 합니다")
    return bad


def patch(cli, design: dict, stats: dict, damage: dict) -> None:
    """생산·기술·업그레이드를 모두 막고 쓰는 것만 연다. 무기 피해도 적는다.

    CLI 에 기본값 표와 무기 피해를 정하는 명령이 없어 CHK 를 한 번에 고친다.
    """
    chk, packed = cli.path + ".chk", cli.path + ".fix.scx"
    known, grow = D.known_units(), design["growth"]
    try:
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            raw = bytearray(f.read())
        where = sections(raw)
        pos = where[b"PUNI"]
        raw[pos:pos + 2964] = bytes(2964)
        raw[pos + 2964:pos + 2964 + 2736] = b"\1" * 2736
        theirs, ours = ({s["unit"] for where, s in D.fighters(design) if where.startswith(("classes", "mates")) == side} for side in (False, True))
        for units, owners in ((theirs, [FOE - 1]), (ours, range(design["players"]))):
            for shot in {D.AMMO[u] for u in units if u in D.AMMO}:      # 스캐럽이 막힌 주인의 리버는 게임에서 트리거로도 안 채워졌다
                for p in owners:
                    raw[pos + p * 228 + stats[shot]["id"]], raw[pos + 2964 + p * 228 + stats[shot]["id"]] = 1, 0
        pos = where[b"PTEx"]
        raw[pos:pos + 1144] = bytes(1144)
        raw[pos + 1144:pos + 1144 + 528] = b"\1" * 528
        for tech in D.techs(design):
            for p in range(design["players"]):
                raw[pos + p * 44 + tech] = raw[pos + 528 + p * 44 + tech] = 1
                raw[pos + 1144 + p * 44 + tech] = 0
        if "Terran Medic" in theirs:                # 적의 메딕은 스스로 고친다
            raw[pos + (FOE - 1) * 44 + 34] = raw[pos + 528 + (FOE - 1) * 44 + 34] = 1
            raw[pos + 1144 + (FOE - 1) * 44 + 34] = 0
        if D.LURKER in theirs:                      # 러커는 땅에 숨어야 쏜다. 연구됨은 꺼 둔다. 켜면 다른 저그도 숨는다
            raw[pos + (FOE - 1) * 44 + 11], raw[pos + 1144 + (FOE - 1) * 44 + 11] = 1, 0
        pos = where[b"PUPx"]
        raw[pos:pos + 1586] = bytes(1586)
        raw[pos + 1586:pos + 1586 + 732] = b"\1" * 732
        opened = {}
        for c in design["classes"]:
            attack, armor = D.upgrades_of(stats, c)
            opened.update({attack: (grow["attack"], grow["start"])} if attack in D.LABS else {})
            opened.update({armor: (grow["armor"], grow["start"])} if armor in D.LABS else {})
        for _, s in D.fighters(design):
            opened.update({up: (1, 1) for up in known.get(s["unit"], ["", 0, []])[2]})      # 속업·사업은 처음부터 붙인다
        for up, (top, now) in opened.items():
            for p in range(design["players"]):
                raw[pos + p * 61 + up], raw[pos + 732 + p * 61 + up], raw[pos + 1586 + p * 61 + up] = top, now, 0
            if (top, now) == (1, 1):                # 적으로 나올 때도 같은 몸이게 한다
                p = FOE - 1
                raw[pos + p * 61 + up], raw[pos + 732 + p * 61 + up], raw[pos + 1586 + p * 61 + up] = 1, 1, 0
        pos = where[b"UNIx"] + 228 * 16
        for weapon, (amount, bonus) in damage.items():
            struct.pack_into("<H", raw, pos + 2 * weapon, amount)
            struct.pack_into("<H", raw, pos + 260 + 2 * weapon, bonus)
        with open(chk, "wb") as f:
            f.write(raw)
        cli.run("roundtrip", chk, packed)
        os.replace(packed, cli.path)
    finally:
        for path in (chk, packed):
            if os.path.exists(path):
                os.unlink(path)


def set_units(cli, design: dict, stats: dict) -> None:
    text, damage = design["text"], {}
    label = text["names"]

    def unit(name, shown, **spec):
        row = stats[name]
        value = {k: spec.get(k, row[k]) for k in ("hp", "shields", "armor")}
        args = [x for k, v in value.items() for x in (f"--{k}", str(v))]
        cli.edit("unitdef", "set", cli.path, str(row["id"]), "--default", "off", *args,
                 "--minerals", "0", "--gas", "0", "--build-time", "1", "--name", shown)

    called = {f"classes {c['id']} {k}단계": name for c in design["classes"] for k, name in enumerate(text["classes"][c["id"]]["names"], 1)}
    called.update({f"mates {k}": text["mates"][k] for k in design.get("mates", {})})
    called.update({f"foes {k}": text["foes"][k] for k in design["foes"]})
    called.update({f"villages {v['id']}.boss": text["places"][v["id"]]["boss"] for v in design["villages"]})
    called.update({f"final.bosses {n}": name for n, name in enumerate(text["foes"].get("last", []), 1)})
    for where, s in D.bodies(design):
        # 시작 단계의 몫을 빼 두면 시작 피해가 적은 값이 된다
        bonus = s.get("bonus", 0)
        for w in D.weapons(stats, s["unit"]):
            damage[w] = (s["damage"] - design["growth"]["start"] * bonus, bonus)
        unit(s["unit"], called[where], hp=s["hp"], shields=s.get("shields", 0), armor=s["armor"])
    for shot in sorted({D.AMMO[s["unit"]] for _, s in D.fighters(design) if s["unit"] in D.AMMO}):      # 기본값을 꺼야 적은 피해가 들어간다
        unit(shot, label.get("scarab", "스캐럽") if shot == "Protoss Scarab" else label.get("interceptor", "인터셉터"))
    if D.dim(design) or any(D.hides(v["boss"]["unit"]) for v in design["villages"]):
        unit(D.EYE, label.get("eye", "감시병"))
    unit(design["token"], label["token"])
    unit(rules.folk(design), label["folk"])
    for name in D.yard_of(design, stats):
        unit(name, label["lab"])
    if design.get("gate_unit"):
        unit(design["gate_unit"], label["gate"])
    houses = label.get("houses", {})
    for name in sorted({row[0] for h in [design["home"], *design["villages"]] for row in h["houses"]}):
        if name in houses:
            unit(name, houses[name])
    signs = {D.signs(design)[k]: label[n] for k, n in (("pad", "pad"), ("inn", "beacon"), ("promote", "promote"), ("portal", "portal"))
             if k in ("pad", "inn") or k == "promote" and design["promote"] or k == "portal" and design.get("final")}
    signs.update({design["options"][k]["sign"]: design["options"][k]["name"] for k in rules.stores(design)})
    signs.update({tags(design)[key]: shown for key, _, shown in rules.shops(design)})
    for name, shown in signs.items():
        unit(name, shown)
    cli.edit("unitdef", "sync-weapons", cli.path, cli.install)
    for up in sorted({u for c in design["classes"] for u in D.upgrades_of(stats, c) if u in D.LABS}):
        cli.edit("upgrade", "set", cli.path, str(up), "--default-costs", "off", "--minerals", "0", "--mineral-factor", "0",
                 "--gas", "1", "--gas-factor", "0", "--time", "1", "--time-factor", "0")
    patch(cli, design, stats, damage)


# --- 조립 ---

def build(out: str, design: dict, stats: dict, extra_triggers: str = "", extra_objects: dict | None = None,
          measured: bool = False, say=lambda line: None, draft: str | None = None, origin: str | None = None, against=()) -> dict:
    """설계를 재고 맵을 만든다. measured 는 난이도를 이미 잰 설계일 때만 켠다.

    draft 를 주면 자리나 지형이나 난이도로 거절될 때 지형만 그 경로에 남긴다. 놀 수 있는 맵이 아니다.
    """
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    extra = extra_objects or {}
    D.check(design, stats)
    for line in D.remarks(design, stats):
        say("알림: " + line)
    rules.triggers(design, stats, rules.slots(design, stats)), rules.briefing(design)      # 글의 모르는 값은 땅을 그리기 전에 알린다
    found = {"비슷함": likeness(design, origin, against)}
    if not measured:
        found["난이도"], lines = balance.judge(design, stats)
        for line in lines:
            say(line)
    tmp, n = out + ".part.scx", design["players"]
    try:
        (wide, high), ground = design["size"], design["terrain"]
        cli = scmap.new_map(tmp, wide, high, ground["tileset"], terrain=ground["base"], melee=False)
        terrain.draw(cli, design)
        # 한 가지에서 걸려도 나머지를 마저 재어 한 번에 알린다
        start = tuple(design["home"]["heal"])
        try:
            plan = layout(design, stats, cli)
        except Rejected as e:
            plan, found["자리"] = None, e.reasons
        area = plan["area"] if plan else terrain.reach_map(scmap.walk_grid(cli, ground["tileset"], 0, 0, wide, high), start, (), BODY)
        busy = plan["busy"] if plan else {(x, y) for p in [design["home"], *design["villages"], *design["zones"]]
                                          for x in range(p["at"][0] - 3, p["at"][0] + 4) for y in range(p["at"][1] - 3, p["at"][1] + 4)}
        found["지형"], notes = terrain.looks(design, cli, area, busy) if area else (["terrain: 시작 마을(home.heal)에 설 수 없습니다"], [])
        for line in notes:
            say("알림: " + line)
        put = lambda rows: [f"unit {x} {y} {stats[u]['id']} {p - 1} {hp} 100 100 {left[0] if left else 0} 0 {16 if safe else 0} -1 nydus"
                            for u, x, y, p, safe, hp, *left in rows]
        if any(found.values()):
            if draft:
                cli.set_map_name("쓰면 안 되는 맵 (지형만)", "설계가 거절됐습니다. 지형을 보는 용도입니다")
                terrain.paste(cli, put(plan["units"] if plan else [("Terran Beacon", p["at"][0] * 32, p["at"][1] * 32, KEEP, False, 100)
                                                                   for p in [design["home"], *design["villages"], *design["zones"]]]))
                os.replace(tmp, draft)
            raise Rejected(found)
        terrain.decorate(cli, design, plan["busy"], want=ground.get("doodads", 400))
        base, text = rules.common(design), design["text"]
        cli.set_map_name(fill(text["title"], **base), fill(text["description"], **base).replace("\n", "\r\n"))
        scmap.setup_usemap_players(cli, n, [KEEP, FOE], "terran", "zerg")
        cli.edit("player", "set", tmp, str(KEEP), "--race", "terran", "--slot", "computer", "--force", "1")
        for force, key in ((1, "people"), (2, "foes")):
            cli.edit("force", "set", tmp, str(force), "--name", text["forces"][key], "--random-allies", "off")
        set_units(cli, design, stats)
        more = [(u["unit"], int(u["at"][0] * 32 + 16), int(u["at"][1] * 32 + 16), u.get("owner", 12), u.get("invincible", False), 100, u.get("resource", 0))
                for u in extra.get("units", [])]
        hall = [int(v * 32 + 16) for v in design["hall"]["at"]]
        begin = [("Start Location", *hall, p, False, 100) for p in [*range(1, n + 1), KEEP, FOE]]
        rooms = list(plan["boxes"].items()) + [(row["name"], [int(v * 32) for v in row["box"]]) for row in extra.get("locations", [])]
        terrain.paste(cli, put(begin + plan["units"] + more) + [f"location {b[0]} {b[1]} {b[2]} {b[3]} 0 {key}" for key, b in rooms])
        taken = [u["unit"] for u in extra.get("units", [])]
        slot = rules.slots(design, stats, taken)
        cli.apply_triggers(rules.triggers(design, stats, slot, extra_triggers, taken))
        cli.apply_briefing(rules.briefing(design))
        for line in spawn_spots.nudge(tmp):
            say(line)
        bad = read_back(tmp, design, stats)
        if bad:
            raise Rejected({"저장한 맵이 설계와 다름": bad})
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return {"slots": slot, "plan": plan}


def signature(design: dict) -> dict:
    """겹침을 볼 때 쓰는 것: 싸움 무리와 보스, 자리의 모양(뒤집고 돌린 것 여덟 가지), 영웅과 적의 유닛."""
    fights = {(design["foes"][p["mark"]]["unit"], tuple(sorted((design["foes"][k]["unit"], n) for k, n in p["group"])))
              for z in design["zones"] for p in z["packs"]} | {("boss", v["boss"]["unit"], v["boss"]["hp"]) for v in design["villages"]}
    wide, high = design["size"]
    dots = [(p[0] / wide - .5, p[1] / high - .5) for p in D.places(design).values()]
    views = []
    for turn in range(4):
        for flip in (1, -1):
            row = [(x * flip, y) for x, y in dots]
            for _ in range(turn):
                row = [(-y, x) for x, y in row]
            views.append(row)
    levels = [v["level"] for v in design["villages"]] + ([design["final"]["level"]] if design.get("final") else [])
    return {"fights": fights, "dots": dots, "views": views, "cast": {(where.split()[0].split(".")[0], s["unit"]) for where, s in D.fighters(design)}, "levels": levels}


def likeness(design: dict, origin: str | None = None, against=(), folder: str | None = None) -> list[str]:
    """예시나 먼저 만든 설계(against)와 많이 겹치면 까닭을 돌려준다. origin 은 이 설계의 파일이라 저 자신과는 견주지 않는다."""
    if "similar" in design.get("bend", {}):
        return []
    bad, folder, mine = [], folder or os.path.join(HERE, "examples"), signature(design)
    files = [os.path.join(folder, n) for n in sorted(os.listdir(folder)) if n.endswith(".json")] if os.path.isdir(folder) else []
    for path in [*files, *against]:
        if origin and os.path.realpath(origin) == os.path.realpath(path):
            continue
        other, name = D.load(path), os.path.basename(path)
        theirs = signature(other)
        both = len(mine["fights"] & theirs["fights"]) / max(1, len(mine["fights"]))
        if both > .4:
            bad.append(f"{name} 과 싸움의 {both:.0%} 가 같습니다. zones.packs 와 보스를 이 맵의 것으로 새로 짜세요")
        if len(mine["dots"]) == len(theirs["dots"]):
            for view in theirs["views"]:
                close = sum(min(math.dist(a, b) for b in view) < .06 for a in mine["dots"]) / len(mine["dots"])
                if close > .6:
                    bad.append(f"{name} 과 마을·지역 자리의 {close:.0%} 가 겹칩니다(뒤집거나 돌린 것도 셉니다). 구도를 새로 짜세요")
                    break
        cast = len(mine["cast"] & theirs["cast"]) / len(mine["cast"])
        if cast > .85:
            bad.append(f"{name} 과 영웅·적·보스에 쓴 유닛이 {cast:.0%} 같습니다. 유닛을 바꾸거나 맡는 자리를 바꾸세요")
        if len(mine["levels"]) > 3 and mine["levels"] == theirs["levels"]:
            bad.append(f"{name} 과 마을의 level 차례({mine['levels']})가 똑같습니다. 바라는 길이와 마을 수에서 새로 정하세요")
        for key in ("title", "description", "intro", "first", "goal"):
            if design["text"][key] == other["text"][key]:
                bad.append(f"text.{key} 가 {name} 과 똑같습니다. 이 맵에 맞게 새로 쓰세요")
    return [b + ". 사용자가 비슷하게 해 달라고 했으면 그 말을 bend.similar 에 적습니다" if n == 0 else b for n, b in enumerate(bad)]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일. 없으면 무엇을 정해야 하는지 알려 준다")
    ap.add_argument("--unit", action="append", default=[], metavar="자리=유닛", help="예: 적이름=히드라, 영웅.1=고스트, 마을.boss=울트라")
    ap.add_argument("--players", type=int, help="사람 자리 수. 대기실은 앞에서부터 쓴다")
    ap.add_argument("--extra-triggers", help="골격 트리거 뒤에 붙일 트리거 글 파일")
    ap.add_argument("--extra-objects", help="더할 로케이션과 유닛 (NOTES.md 의 '더 얹을 때')")
    ap.add_argument("--against", action="append", default=[], metavar="설계.json", help="먼저 만든 설계. 이것과도 비슷하면 거절한다")
    ap.add_argument("--check", action="store_true", help="기준에 맞는지 재기만 하고 맵은 만들지 않는다")
    ap.add_argument("--draft", action="store_true", help="거절돼도 지형을 볼 수 있게 '<이름>-쓰지말것.scx' 를 남긴다")
    ap.add_argument("--show-names", action="store_true", help="추가 트리거에서 쓸 값 이름과 빈 칸을 보인다")
    args = ap.parse_args(argv)
    if not args.design:
        print(D.GUIDE, file=sys.stderr)
        return 2
    try:
        design, stats = copy.deepcopy(D.load(args.design)), D.unit_stats()
        if args.players:
            if not 1 <= args.players <= len(design["rooms"]["at"]):
                raise ValueError(f"--players 는 1~{len(design['rooms']['at'])} 입니다(rooms.at 의 수)")
            design["players"] = args.players
            design["rooms"]["at"] = design["rooms"]["at"][:args.players]
            design.setdefault("bend", {}).setdefault("players", f"--players {args.players}")
        D.swap(design, args.unit, stats)
        extra = ""
        if args.extra_triggers:
            with open(args.extra_triggers, encoding="utf-8") as f:
                extra = f.read()
        things = D.load(args.extra_objects) if args.extra_objects else {}
        if "seed" not in design["terrain"]:
            design["terrain"]["seed"] = random.randrange(1, 10000)
            print(f"알림: terrain.seed 가 없어 {design['terrain']['seed']} 로 뽑았습니다. 같은 지형을 다시 만들려면 설계에 적으세요")
        if args.show_names:
            D.check(design, stats)
            taken = [u["unit"] for u in things.get("units", [])]
            table = rules.slots(design, stats, taken)
            for key, unit in table.items():
                print(f"{key:<20} {unit}")
            print("빈 칸:", ", ".join(rules.spare(design, stats, table, taken)))
            return 0
        if args.check:
            with tempfile.TemporaryDirectory() as d:
                build(os.path.join(d, "check.scx"), design, stats, extra, things, say=print, origin=args.design, against=args.against)
            print("기준에 모두 맞습니다")
            return 0
        if not args.out:
            ap.error("만들 맵 경로가 필요합니다")
        draft = re.sub(r"\.scx$", "-쓰지말것.scx", args.out) if args.draft else None
        if draft and os.path.exists(draft):
            os.unlink(draft)
        try:
            build(args.out, design, stats, extra, things, say=print, draft=draft, origin=args.design, against=args.against)
        except Rejected:
            if draft and os.path.exists(draft):
                print(f"지형만 남겼습니다(쓰면 안 되는 맵): {draft}", file=sys.stderr)
            raise
    except (ValueError, KeyError, CliError) as e:
        print(f"실패: {e if not isinstance(e, KeyError) else f'설계에 {e} 가 없습니다'}", file=sys.stderr)
        return 1
    print(f"만들었습니다: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
