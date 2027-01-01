#!/usr/bin/env python3
"""사냥하며 진화하고, 지키는 것을 뚫어 모으는 협동 RPG 맵의 골격.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design 설계.json out.scx [--players N] [--unit gun.1=고스트]
                      [--extra-triggers 더할트리거.txt] [--extra-objects 더할것.json] [--options 선택항목.json] [--against 앞서만든설계폴더]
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
import design as D   # noqa: E402  (tools/mapgen 을 찾아 둔다)
import options as O   # noqa: E402
import pieces as P    # noqa: E402
import scmap     # noqa: E402
import rules     # noqa: E402
import spells as M   # noqa: E402
import town as T     # noqa: E402
import terrain   # noqa: E402
from design import FOE, KEEP, SHIP, Rejected  # noqa: E402
from rules import fill  # noqa: E402
from scmap import CliError  # noqa: E402

ROW = 6                       # 강화 구역 한 줄의 높이(타일)
BODY = 5                      # 길을 잴 때의 몸집(미니타일). 울트라가 지나갈 만큼


# --- 배치 ---

def dark(design: dict, stats: dict) -> list:
    """시작하자마자 봐야 하는데 안 보이는 자리. 맵은 안 가 본 곳이 검은 채 시작한다. 사람은 배와 시야를 나눈다."""
    ship, out = design["ship"], []
    eyes = [(ship["start"], stats[ship["chooser"]]["sight"])] + [(at, stats[g["unit"]]["sight"]) for g in ship["guards"] for at in g["at"]]
    for at in [c["pad"] for c in design["classes"]] + list(O.spots(design).values()) + list(P.home(design).values()) + [ship["at"]]:
        if all(math.dist(at, eye) > sight - 2 for eye, sight in eyes):       # 비콘은 세 칸이라 가장자리까지 들어와야 한다
            out.append(at)
            eyes.append((at, stats["Map Revealer"]["sight"]))
    return out


def layout(design: dict, stats: dict, cli) -> dict:
    """설계의 자리를 실제 땅에 맞춘다. 못 놓거나 못 가는 자리는 모두 모아 알린다."""
    (wide, high), ship, bad = design["size"], design["ship"], []
    tileset = design["terrain"]["tileset"]
    grid = scmap.walk_grid(cli, tileset, 0, 0, wide, high)
    build_on = terrain.build_grid(cli, tileset, (wide, high))
    yard = terrain.Yard(build_on, stats)
    units, boxes, high_flags = [], {}, {}        # units: (유닛, x, y, 주인, 무적)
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

    # 본거지
    keep = {"start": (5, 4), "evolve": (4, 4), "upgrade": (4, 3)}
    for key, (w, h) in keep.items():
        yard.reserve(ship[key][0] - w // 2, ship[key][1] - h // 2, w, h)
        boxes[key] = box(ship[key], w, h)
    boxes["home"] = box(ship["at"], ship["radius"] * 1.3)
    boxes["store"] = box(ship["store"], 3)
    yard.reserve(ship["store"][0] - 1, ship["store"][1] - 1, 3, 3)
    if "from" in ship:
        boxes["arrive"] = box(ship["from"], 4)
    beacons = {"fork": design["growth"].get("fork", {}).get("beacon"), "rescue": P.lives(design).get("rescue", {}).get("beacon")}
    for key, at in P.home(design).items():
        boxes[key] = box(at, *((5, 5) if key == "heal" else (3, 2)))
        if beacons.get(key.split()[0]):
            yard.reserve(at[0] - 1, at[1] - 1, 3, 3)
            units.append((beacons[key.split()[0]], *centre(at), KEEP, False))
    for c in design["classes"]:
        yard.reserve(c["pad"][0] - 1, c["pad"][1] - 1, 3, 3)
    put, more = O.lay(design, yard, box, centre, KEEP)
    units += put
    boxes.update(more)
    units += [("Map Revealer", *centre(at), SHIP, False) for at in dark(design, stats)]
    spot = attempt("ship.at", lambda: yard.near(ship["unit"], terrain.spiral(ship["at"], 3)))
    if spot:
        boxes["wreck"] = (spot[0] - 48, spot[1] - 48, spot[0] + 48, spot[1] + 48)
        if "flying" not in ship:
            units.append((ship["unit"], *spot, SHIP, True))
    labs = attempt(f"labs {design.get('labs')}", lambda: workshop(design, stats, yard)) or {}
    for c in design["classes"]:
        for s in range(1, D.seats(c) + 1):
            def place(c=c, key=f"{c['id']} {s}"):       # 일부러 본거지에 섞은 것(bend.labs)
                names = D.tools(design, stats, c)
                put = [(names[0], *yard.near(names[0], terrain.spiral(c["lab"], 4 + 3 * (D.seats(c) > 1))))]
                labs[key] = put + [(n, *yard.near(n, terrain.spiral([put[0][1] // 32, put[0][2] // 32], 5))) for n in names[1:]]
            if "lab" in c:
                attempt(f"classes {c['id']}.lab {c['lab']}", place)
        x, y = c["pad"]
        away = math.atan2(y - ship["at"][1], x - ship["at"][0])
        look = (x + round(2.2 * math.cos(away)), y + round(2.2 * math.sin(away)))
        px, py = centre((x, y))
        units.append((rules.beacon(c), px, py, KEEP, False))
        boxes[f"pad {c['id']}"], boxes[f"show {c['id']}"] = box((x, y), 3, 2), box(look, 2)
        units += [(c["stages"][0]["unit"], *centre(look), KEEP, False)] * D.seats(c)
    for cid, put in ((k, v) for k, v in labs.items() if v):
        units += [(n, x, y, KEEP, True) for n, x, y in put]
        boxes[f"lab {cid}"] = (min(p[1] for p in put) - 24, min(p[2] for p in put) - 24,
                               max(p[1] for p in put) + 24, max(p[2] for p in put) + 24)
        for other, rest in labs.items():
            b = boxes[f"lab {cid}"]
            if other != cid and any(b[0] - 64 < x < b[2] + 64 and b[1] - 48 < y < b[3] + 48 for _, x, y in rest):
                bad.append(f"직업 {cid} 와 {other} 의 강화 건물(lab)이 겹칩니다. 6칸 넘게 띄우세요")
    for g in ship["guards"]:
        for at in g["at"]:
            if D.fixed(stats, g["unit"]):
                spot = attempt(f"ship.guards {at}", lambda: yard.near(g["unit"], terrain.spiral(at, 3)))
                if spot:
                    units.append((g["unit"], *spot, SHIP, not g.get("breaks")))      # 원본처럼 수비 건물은 안 부서진다
            else:
                units.append((g["unit"], *centre(at), SHIP, False))
    ours = list(yard.blocks)

    # 적 기지: 파일런과 적이 나오는 건물을 먼저 놓고 나머지를 둘레에 흩는다
    guns = []
    for b in design["bases"]:
        rng = random.Random(f"{D.seed(design)} {b['id']}")
        disks = [d["at"] for d in design["disks"] if d["base"] == b["id"]]
        for d in disks:
            yard.reserve(d[0] - 1, d[1] - 1, 3, 3)
        boxes[f"base {b['id']}"] = box(b["at"], 2 * b["radius"] + 2)
        out = b.get("spawn_at", [b["at"][0] + 1, b["at"][1] + 5])
        yard.reserve(out[0] - 2, out[1] - 2, 4, 4)      # 적이 나올 자리
        def settle_base(b=b, rng=rng):
            put = [(b["nest"], *yard.near(b["nest"], terrain.spiral(b.get("nest_at", b["at"]), b["radius"])))]
            if T.on(design):
                boxes[f"nest {b['id']}"] = tuple(v + d for v, d in zip(put[0][1:] * 2, (-16, -16, 16, 16)))
            pylons = []
            for k, line in sorted(enumerate(b["buildings"], 1), key=lambda r: r[1][0] != "Protoss Pylon"):
                name, count, at, least = (list(line) + [None, 1])[:4] if len(line) < 4 else line
                exact = at if at and isinstance(at[0], list) else None      # 자리를 하나씩 적었으면 그대로 줄 세운다
                spots = terrain.spiral(at, b["radius"], rng, 3) if at and not exact else terrain.spiral(b["at"], b["radius"] - 1, rng)
                for k_th in range(count):
                    if exact:
                        spots = terrain.spiral(exact[k_th], 2)
                    if name in D.POWERED:
                        spots = [s for s in spots if any(abs(s[0] - p[0]) <= 6 and abs(s[1] - p[1]) <= 4 for p in pylons)]
                    x, y = yard.near(name, spots)
                    put.append((name, x, y))
                    if name == "Protoss Pylon":
                        pylons.append((x // 32, y // 32))
                    if (least or 1) > 1:
                        boxes[f"more {b['id']} {k}"] = (x - 12, y - 12, x + 12, y + 12)
                    if design["buildings"][name].get("damage") or name in D.DETECT:
                        guns.append((b["id"], name, x, y, least or 1))
            return put
        put = attempt(f"bases {b['id']}.buildings", settle_base) or []
        units += [(n, x, y, FOE, False) for n, x, y in put]
    before = len(yard.blocks)
    walks = lambda t: all(0 <= j < len(grid) and 0 <= i < len(grid[0]) and grid[j][i] for j in range(t[1] * 4, t[1] * 4 + 4) for i in range(t[0] * 4, t[0] * 4 + 4))
    put, more, wrong = T.lay(design, stats, yard, random.Random(D.seed(design)), walks)
    units += put
    boxes.update(more)
    bad += wrong
    ours += yard.blocks[before:]                # 자원과 본진은 부수고 지나갈 수 없다고 본다
    if bad:
        raise Rejected(bad)

    # 걸어서 갈 수 있는 곳: 적 건물이 서 있을 때와 없을 때
    start = tuple(ship["start"])
    full = terrain.reach_map(grid, start, yard.blocks, BODY)
    area = terrain.reach_map(grid, start, ours, BODY)
    for n, d in enumerate(design["disks"], 1):
        spot = attempt(f"disks[{n - 1}].at", lambda: terrain.settle(area, d["at"], 2, 4))
        if spot:
            boxes[f"disk {n}"] = boxes[f"air {n}"] = box(spot, 2)
            high_flags[f"disk {n}"] = rules.AIRLESS
            units.append((design["disk"]["unit"], *centre(spot), KEEP, True))
    for b in design["bases"]:
        spot = attempt(f"bases {b['id']}.at: 적이 나올 자리(배까지 걸어 나올 길이 있는 곳). terrain 의 막는 층이 길을 끊었는지 보세요",
                       lambda: terrain.settle(full, b.get("spawn_at", (b["at"][0], b["at"][1] + 4)), 3, b["radius"]))
        if spot:
            boxes[f"spawn {b['id']}"] = box(spot, 4)
    for key, (at, wide_box) in P.field(design).items():
        spot = attempt(f"{key} {at}", lambda: terrain.settle(area, at, 2, 4))
        if spot:
            boxes[key] = box(spot, wide_box)
    if "labs" in design:
        x, y, w, h = design["labs"]
        foot = next(((i // 4, j // 4) for i, j in area if x <= i / 4 < x + w and y <= j / 4 < y + h), None)
        if foot:
            bad.append(f"labs {design['labs']}: {foot} 까지 걸어갈 수 있습니다. 강화 건물은 노는 땅과 떨어뜨립니다. "
                       "높은 지형이나 물로 두르세요(layers 에 {\"paint\": \"High Dirt\", \"shapes\": [{\"labs\": 3}]}, rects 면 길을 잇지 않은 발판)")
    for key in [k for k in keep] + [f"pad {c['id']}" for c in design["classes"]] + list(O.spots(design)) + list(P.home(design)):
        b = boxes[key]
        if ((b[0] + b[2]) // 16, (b[1] + b[3]) // 16) not in full:
            bad.append(f"{key} 자리에 걸어갈 수 없습니다. 둘레를 비우거나 옮기세요")
    if bad:
        raise Rejected(bad)
    plan = {"grid": grid, "area": area, "full": full, "boxes": boxes, "units": units, "guns": guns,
            "flags": high_flags, "busy": yard.used, "start": start}
    bad = dash(design, stats, plan) + watched(design, stats, plan)
    if bad:
        raise Rejected(bad)
    return plan


def workshop(design: dict, stats: dict, yard) -> dict:
    """강화 구역. 직업 자리마다 쓰는 건물을 한 묶음으로 쌓고, 묶음을 왼쪽 위부터 줄지어 놓는다. {"gun 1": [(유닛, x, y)]}."""
    if "labs" not in design:
        return {}
    (left, top, wide, high), out = design["labs"], {}
    x, y = left, top
    for c in design["classes"]:
        for s in range(1, D.seats(c) + 1) if "lab" not in c else []:
            # 세로 여섯 칸까지 쌓고 넘으면 옆 줄로
            cols = [[]]
            for n in sorted(D.tools(design, stats, c), key=lambda n: -stats[n]["place_h"]):
                if sum(stats[m]["place_h"] for m in cols[-1]) + stats[n]["place_h"] > ROW:
                    cols.append([])
                cols[-1].append(n)
            span = [max(stats[n]["place_w"] for n in col) for col in cols]
            if x > left and x + sum(span) > left + wide:
                x, y = left, y + ROW + 1
            if x + sum(span) > left + wide or y + ROW > top + high:
                raise ValueError(f"건물 묶음이 다 안 들어갑니다({c['id']} 부터). 한 묶음은 {sum(span)}x{ROW}칸이고 사이를 한 칸 띄웁니다. 너비나 높이를 늘리세요")
            put = out[f"{c['id']} {s}"] = []
            for col, w in zip(cols, span):
                at = y
                for n in col:
                    spot = (x + stats[n]["place_w"] // 2, at + stats[n]["place_h"] // 2)
                    if not yard.fits(n, *spot, 0):
                        raise ValueError(f"{list(spot)} 에 {n} 을 놓을 평평한 땅이 없습니다. 둘레까지 넉넉히 칠하세요")
                    put.append((n, *yard.put(n, *spot)))
                    at += stats[n]["place_h"]
                x += w
            x += 1
    return out


def trail(area: dict, goal: tuple[int, int]) -> list[tuple[int, int]]:
    """배에서 goal(미니타일)까지 가는 짧은 길."""
    at = min((c for c in area if math.dist(c, goal) < 8), key=lambda c: math.dist(c, goal), default=None)
    if not at:
        return []
    out = [at]
    while area[at]:
        x, y = at
        at = next(c for c in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)) if area.get(c, 1e9) == area[at] - 1)
        out.append(at)
    return out


def dash(design: dict, stats: dict, plan: dict) -> list[str]:
    """처음 몸으로 싸우지 않고 달려가 디스크만 집을 수 있으면 놀이가 사라진다."""
    bad, bought, known, stock = [], [], D.known_units(), O.early(design)
    for n in range(1, len(design["disks"]) + 1):
        b = plan["boxes"][f"disk {n}"]
        goal = ((b[0] + b[2]) // 16, (b[1] + b[3]) // 16)
        walk = trail(plan["full"], goal)
        if not walk:
            continue                                # 건물에 둘러싸여 부수기 전에는 못 간다
        fly = [(plan["start"][0] * 4 + (goal[0] - plan["start"][0] * 4) * i / 200,
                plan["start"][1] * 4 + (goal[1] - plan["start"][1] * 4) * i / 200) for i in range(201)]
        for c in design["classes"]:
            s = D.bodies(c)[0]
            _, speed, _, _, plate = known[s["unit"]]
            h = balance.Fighter(stats, s, 0, 0, D.start_level(design) + plate)
            path, step = (fly, math.dist(fly[0], fly[1]) * 8) if h.air else (walk, 8 * .8)
            whole = h.hp + h.sh
            shots_at = []
            for _, name, x, y, least in plan["guns"]:
                g = balance.Fighter(stats, {"unit": name, **design["buildings"][name]}, 0)
                if least > 1 or not g.dmg or not (g.hits_air if h.air else g.hits_ground):
                    continue
                near = sum(math.hypot(px * 8 - x, py * 8 - y) <= g.rng + 32 for px, py in path)
                shots_at.append((g.dmg, g.hits * (int(near * step / speed / g.cd) + (near > 0)), g.type))
            # 첫 진화 전에 살 수 있는 소모품과 동료도 쓴다고 본다. 회복은 온몸을 한 번 더 채우고 동료는 대신 맞는다
            again = 1 + int(len(path) * step / speed / balance.FPS / design["options"]["supplies"]["rest"]) if O.items(design) else 0
            bigger = max(1 + min(heals, again) + decoy / whole for heals, decoy in stock)
            for scale in sorted({1, bigger}):
                h.hp, h.sh = h.top * scale, h.stop * scale
                for shot in shots_at:
                    h.hit(*shot)
                left = max(0, h.hp + h.sh)
                if left > 0 and scale == 1:
                    bad.append(f"디스크 {n}: {c['id']} 직업이 처음 몸으로 달려가도 체력이 {left * 100 / whole:.0f}% 남습니다. "
                               "bases[].buildings 의 포탑을 길이 닿는 쪽(셋째 칸 좌표)으로 옮기거나 더 놓거나, buildings 의 damage 를 올리세요")
                    break
                if left > 0:
                    bought.append(f"디스크 {n} {c['id']}")
    if bought:
        bad.append(f"options: 첫 진화 전에 버는 강화 점수 {O.pocket(design)}점으로 소모품이나 동료를 사면 처음 몸으로 달려가 디스크를 집습니다"
                   f"({', '.join(bought)}). price 를 {O.pocket(design) + 1} 이상으로 올리세요")
    return bad


def watched(design: dict, stats: dict, plan: dict) -> list[str]:
    """숨는 유닛이 있으면 디스크마다 탐지하는 건물이 있어야 한다."""
    if not techs(design) & {9, 10} and not M.HIDDEN & {s["unit"] for c in design["classes"] for s in D.bodies(c)}:
        return []
    bad = []
    for n in range(1, len(design["disks"]) + 1):
        b = plan["boxes"][f"disk {n}"]
        at = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        if not any(name in D.DETECT and least < 2 and math.dist(at, (x, y)) <= 7 * 32 for _, name, x, y, least in plan["guns"]):
            bad.append(f"디스크 {n}: 클로킹하는 직업이 있는데 둘레 7칸 안에 탐지하는 건물(스포어·캐논·터렛)이 없습니다. "
                       "숨어서 집어 갈 수 있으니 하나 놓으세요")
    return bad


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
    bad, pos = [], sections(raw)[b"UNIx"]
    short = lambda at: struct.unpack_from("<H", raw, pos + at)[0]
    for where, spec in D.fighters(design):
        name, n, up = spec["unit"], stats[spec["unit"]]["id"], spec.get("bonus", 0)
        shield = spec.get("shields", 0)
        have = {"기본값 사용": raw[pos + n], "hp + shields": struct.unpack_from("<I", raw, pos + 228 + 4 * n)[0] / 256 + short(228 * 5 + 2 * n),
                "armor": raw[pos + 228 * 7 + n]}
        want = {"기본값 사용": 0, "hp + shields": spec["hp"] + shield, "armor": spec["armor"]}
        for w in D.weapons(stats, name):
            have["damage"], want["damage"] = short(228 * 16 + 2 * w) + D.start_level(design) * up, spec["damage"]
            have["bonus"], want["bonus"] = short(228 * 16 + 260 + 2 * w), up
            bad += [f"{where} {name}: {k} 가 설계 {want[k]}, 맵 {have[k]}" for k in ("damage", "bonus") if have[k] != want[k]]
        bad += [f"{where} {name}: {k} 가 설계 {want[k]}, 맵 {have[k]}" for k in ("기본값 사용", "hp + shields", "armor") if have[k] != want[k]]
    return bad + hidden_prices(path, design, stats)


NEAR = 6 * 32                 # 견본이 비콘에서 이 안(픽셀)에 있어야 그 비콘의 값으로 읽힌다


def hidden_prices(path: str, design: dict, stats: dict) -> list[str]:
    """값이 안 보이는 상점. 비콘 옆에 견본이 있고 그 이름에 값이 있어야 한다."""
    cli, bad = scmap.Cli(path), []
    units = cli.units() if O.goods(design) else []
    for g in O.goods(design):
        name = re.search(r"표시 이름: *(.*)", cli.run("unitdef", "get", path, str(stats[g["unit"]]["id"])))[1]
        x, y = (v * 32 + 16 for v in g["pad"])
        beside = any(u["type_name"] == g["unit"] and math.hypot(u["x"] - x, u["y"] - y) <= NEAR for u in units)
        if not beside or str(g["price"]) not in re.findall(r"\d+", name):
            bad.append(f"options 의 {g['id']}: 비콘 {g['pad']} 옆에 값 {g['price']} 이 안 보입니다(견본 {'있음' if beside else '없음'}, 이름 {name})")
    return bad


def no_room(stats: dict, grid, units: list) -> list[tuple[str, int, int]]:
    """미리 놓은 땅 유닛 가운데 몸이 벽에 닿는 것. 게임은 "유닛을 놓을 수 없다" 는 글을 띄우고 그 유닛을 뺀다.

    OpenBW 의 place_completed_unit, find_unit_placement 를 따른다. 건물과 비콘은 자리를 안 보고, 앞서 놓인 것과
    겹친 유닛은 둘레의 빈 자리로 옮겨진다. units 는 (유닛, x, y, ...) 를 맵에 적는 차례대로 적은 것이다.
    """
    high, wide = len(grid), len(grid[0])
    placed, bad = [], []
    for name, x, y, *_ in units:
        row = stats[name]
        if name == "Start Location" or row["flyer"]:
            continue
        building, powerup = row["flags"] & 1, row["flags"] & 1 << 11
        left, top, right, bottom = row["body"]
        l, t, r, b = x - left, y - top, x + right, y + bottom
        if not building and not any(l <= R and r >= L and t <= B and b >= T and (not powerup or solid) for L, T, R, B, solid in placed):
            # 맵 아래쪽 한 칸은 게임이 못 쓰는 곳이다
            inside = l >= 0 and t >= 0 and r < wide * 8 and b < high * 8 - 32
            if not inside or not all(grid[j][i] for j in range(t // 8, b // 8 + 1) for i in range(l // 8, r // 8 + 1)):
                bad.append((name, x // 32, y // 32))
        placed.append((l, t, r, b, building or powerup))
    return bad


def techs(design: dict) -> set[int]:
    """여는 기술: 나오는 유닛이 연구 없이 쓰는 것과 직업이 쓰는 마법."""
    magic = {t for c in design["classes"] for s in D.bodies(c) for t in M.casts(s)}
    names = [s["unit"] for c in design["classes"] for s in D.bodies(c)] + [s["unit"] for _, s, _ in O.followers(design)]
    siege = {5} if any(s["unit"] in D.FORMS for c in design["classes"] for s in D.bodies(c)) else set()
    return magic | siege | {t for name in names for t in D.FREE_TECH.get(name, [])}


def ammo(design: dict) -> list[str]:
    """사람 쪽이 채워 쏘는 탄: 스캐럽과 인터셉터."""
    mine = [s["unit"] for c in design["classes"] for s in D.bodies(c)] + [s["unit"] for _, s, _ in O.followers(design)]
    return sorted({M.AMMO[n][0] for n in mine if n in M.AMMO})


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
        people, foe = range(design["players"]), (FOE - 1) * 228
        for shot in ammo(design):
            for p in people:
                raw[pos + p * 228 + stats[shot]["id"]], raw[pos + 2964 + p * 228 + stats[shot]["id"]] = 1, 0
        if T.on(design):                            # AI 는 만들 수 없는 것이 하나라도 있으면 거기서 멈춘다
            raw[pos + foe:pos + foe + 228], raw[pos + 2964 + foe:pos + 2964 + foe + 228] = b"\1" * 228, bytes(228)
        pos = where[b"PTEx"]
        raw[pos:pos + 1144] = bytes(1144)
        raw[pos + 1144:pos + 1144 + 528] = b"\1" * 528
        for tech in techs(design):
            for p in range(design["players"]):
                for shift in (0, 528):              # 쓸 수 있음, 연구됨
                    raw[pos + shift + p * 44 + tech] = 1
                raw[pos + 1144 + p * 44 + tech] = 0
        if T.on(design):                            # 마나값은 모두에게 같으니 싸게 만든 마법은 적에게 막는다
            shut = M.mana(design, techs(design))
            for tech in range(44):
                raw[pos + (FOE - 1) * 44 + tech], raw[pos + 1144 + (FOE - 1) * 44 + tech] = tech not in shut, 0
        pos = where[b"PUPx"]
        raw[pos:pos + 1586] = bytes(1586)
        raw[pos + 1586:pos + 1586 + 732] = b"\1" * 732
        opened = {}
        for c in design["classes"]:
            level = D.start_level(design)
            for ups, most in zip(D.upgrades_of(stats, c), (grow["attack"], grow["armor"])):
                opened.update({up: (level + most, level) for up in ups})
            for s in D.bodies(c):
                opened.update({up: (1, 1) for up in known[s["unit"]][2] + M.gifts(s)})      # 속업·사업·마나 통은 처음부터 붙인다
        for _, s, _ in O.followers(design):
            opened.update({up: (1, 1) for up in known[s["unit"]][2]})
        for up, (top, now) in opened.items():
            for p in range(design["players"]):
                raw[pos + p * 61 + up], raw[pos + 732 + p * 61 + up], raw[pos + 1586 + p * 61 + up] = top, now, 0
        if T.on(design):
            for up in range(61):                    # 공격과 방어는 3단계, 나머지는 한 번
                raw[pos + (FOE - 1) * 61 + up], raw[pos + 1586 + (FOE - 1) * 61 + up] = 3 if up < 16 else 1, 0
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
    label, damage, done = design["text"]["names"], {}, set()

    def unit(name, shown=None, paid=False, **spec):
        row = stats[name]
        done.add(name)
        value = {k: spec.get(k, row[k]) for k in ("hp", "shields", "armor")}
        args = [x for k, v in value.items() for x in (f"--{k}", str(v))]
        cli.edit("unitdef", "set", cli.path, str(row["id"]), "--default", "off", *args,
                 "--minerals", str(row["minerals"] if paid else 0), "--gas", str(row["gas"] if paid else 0), "--build-time", str(row["build_time"] if paid else 1), *(["--name", shown] if shown else []))

    for where, spec in D.fighters(design):
        # 시작 단계만큼을 빼 두면 시작 피해가 적은 값이 된다
        bonus = spec.get("bonus", 0)
        for w in D.weapons(stats, spec["unit"]):
            damage[w] = (spec["damage"] - D.start_level(design) * bonus, bonus)
        # 파는 것은 이름에 값을 붙인다. 이름은 종류마다 하나라 산 뒤에도 그대로 보인다
        shown = O.tag(spec) if "price" in spec else rules.shown(spec) if re.split(r"[ .]", where)[0] in ("classes", "foes", "options", "finale", "forms") else label.get(spec["unit"])
        # 실드가 없는 유닛으로 바꾸면 그만큼을 체력에 얹는다
        shields = spec.get("shields", 0)
        bare = shields if not stats[spec["unit"]]["shields"] else 0
        # AI 는 적 유닛과 건물을 제값과 제시간에 만든다. 공짜로 두면 한꺼번에 쏟아진다
        unit(spec["unit"], shown, T.on(design) and where.startswith(("foes", "buildings")), hp=spec["hp"] + bare, shields=shields - bare, armor=spec["armor"])
    unit(design["ship"]["unit"], label["ship"])
    if "flying" in design["ship"]:
        unit(design["ship"]["flying"], label["ship"])
    unit(design["ship"]["chooser"], label["chooser"])
    unit(design["disk"]["unit"], label["disk"])
    for name in sorted({n for c in design["classes"] for n in D.labs_of(stats, c) + D.techs_of(design, stats, c)}):
        unit(name, label["lab"])
    unit(D.MARK, label["upgrade"])
    for good in O.items(design):
        unit(good["unit"], O.tag(good))
    for name, sign in {**O.signs(design), **{row["beacon"]: row["sign"] for _, row in P.signs(design)}}.items():
        unit(name, sign)
    for shot in ammo(design):
        unit(shot)
    for tech, cost in M.mana(design, techs(design)).items():
        cli.edit("tech", "set", cli.path, str(tech), "--default-costs", "off", "--energy", str(cost))
    cli.edit("unitdef", "sync-weapons", cli.path, cli.install)
    for up in sorted({u for c in design["classes"] for ups in D.upgrades_of(stats, c) for u in ups}):
        cli.edit("upgrade", "set", cli.path, str(up), "--default-costs", "off", "--minerals", "1", "--mineral-factor", "0",
                 "--gas", "0", "--gas-factor", "0", "--time", "1", "--time-factor", "0")
    patch(cli, design, stats, damage)


# --- 조립 ---

def build(out: str, design: dict, stats: dict, extra_triggers: str = "", extra_objects: dict | None = None,
          measured: bool = False, say=lambda line: None, draft: str | None = None) -> dict:
    """설계를 재고 맵을 만든다. measured 는 난이도를 이미 잰 설계일 때만 켠다.

    draft 를 주면 자리나 지형이나 난이도로 거절될 때 지형만 그 경로에 남긴다. 놀 수 있는 맵이 아니다.
    """
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    extra = extra_objects or {}
    D.check(design, stats)
    for line in D.hints(design, stats):
        say("알림: " + line)
    found = {}
    if not measured:
        found["난이도"], lines = balance.judge(design, stats)
        for line in lines:
            say(line)
    tmp, n, ship = out + ".part.scx", design["players"], design["ship"]
    try:
        (wide, high), ground = design["size"], design["terrain"]
        cli = scmap.new_map(tmp, wide, high, ground["tileset"], terrain=ground["base"], melee=False)
        terrain.draw(cli, design, D.seed(design))
        # 한 가지에서 걸려도 나머지를 마저 재어 한 번에 알린다
        try:
            plan = layout(design, stats, cli)
        except Rejected as e:
            plan, found["자리"] = None, e.reasons
        area = plan["area"] if plan else terrain.reach_map(scmap.walk_grid(cli, ground["tileset"], 0, 0, wide, high), tuple(ship["start"]), (), BODY)
        busy = plan["busy"] if plan else {(x, y) for b in design["bases"] for x in range(b["at"][0] - 3, b["at"][0] + 4)
                                          for y in range(b["at"][1] - 3, b["at"][1] + 4)}
        found["지형"] = terrain.looks(design, cli, area, busy, say) if area else ["terrain: 시작 자리(ship.start)에 설 수 없습니다"]
        if any(found.values()):
            if draft:
                cli.set_map_name("쓰면 안 되는 맵 (지형만)", "설계가 거절됐습니다. 지형을 보는 용도입니다")
                sx, sy = ship["start"]
                put = plan["units"] if plan else [(b["nest"], b["at"][0] * 32, b["at"][1] * 32, FOE, False) for b in design["bases"]]
                terrain.paste(cli, [f"unit {x} {y} {stats[u]['id']} {p - 1} 100 100 100 0 0 0 -1 nydus" for u, x, y, p, _ in put])
                os.replace(tmp, draft)
            raise Rejected(found)
        more = [(u["unit"], int(u["at"][0] * 32 + 16), int(u["at"][1] * 32 + 16), u.get("owner", 12), u.get("invincible", False))
                for u in extra.get("units", [])]
        # 장식에도 못 걷는 조각이 있다. 걸어 다니는 유닛이 설 자리와 그 둘레 한 칸에는 놓지 않는다
        stand = {(x // 32 + i, y // 32 + j) for name, x, y, *_ in plan["units"] + more if not D.fixed(stats, name)
                 for j in (-1, 0, 1) for i in (-1, 0, 1)}
        # 싸우는 도중에 적이 나오는 자리도 비운다
        stand |= {(x, y) for key in P.field(design) for l, t, r, b in [plan["boxes"][key]] for x in range(l // 32, r // 32 + 1) for y in range(t // 32, b // 32 + 1)}
        terrain.decorate(cli, design, plan["busy"] | stand, want=ground.get("doodads", 500), seed=D.seed(design))
        base, text = rules.common(design), design["text"]
        cli.set_map_name(fill(text["title"], **base), fill(text["description"], **base).replace("\n", "\r\n"))
        scmap.setup_usemap_players(cli, n, [SHIP, FOE], "terran", T.race(design) if T.on(design) else "zerg")
        cli.edit("player", "set", tmp, str(SHIP), "--race", "terran", "--slot", "computer", "--force", "1")
        for force, key in ((1, "people"), (2, "foes")):
            cli.edit("force", "set", tmp, str(force), "--name", text["forces"][key], "--random-allies", "off")
        set_units(cli, design, stats)
        sx, sy = ship["start"]
        begin = [("Start Location", sx * 32 + 16, sy * 32 + 16, p, False) for p in [*range(1, n + 1), SHIP]]
        sx, sy = T.start_at(design)
        begin.append(("Start Location", sx * 32 + 16, sy * 32 + 16, FOE, False))
        rooms = list(plan["boxes"].items())
        rooms += [(row["name"], [int(v * 32) for v in row["box"]]) for row in extra.get("locations", [])]
        put = begin + plan["units"] + more
        # 장식까지 놓인 땅에서 잰다
        tight = no_room(stats, scmap.walk_grid(cli, ground["tileset"], 0, 0, wide, high), put)
        if tight:
            raise Rejected({"자리": [f"{'ship.guards' if name in {g['unit'] for g in ship['guards']} else '미리 놓은'} {name} 자리 [{x}, {y}] 는 "
                                   "몸이 벽에 닿아 게임에서 안 나옵니다. 벽에서 한 칸 넘게 떼어 놓으세요" for name, x, y in tight]})
        # 숫자 여섯 칸은 체력·실드·마나 %, 자원, 격납고, 상태다. 상태 16 은 무적이다
        terrain.paste(cli, [f"unit {x} {y} {stats[name]['id']} {owner - 1} 100 100 100 {5000 if owner == T.NEUTRAL and name in (T.MINERAL, T.GEYSER) else 0} 0 {16 if safe else 0} -1 nydus"
                            for name, x, y, owner, safe in put]
                      + [f"location {b[0]} {b[1]} {b[2]} {b[3]} {plan['flags'].get(key, 0)} {key}" for key, b in rooms])
        taken = [u["unit"] for u in extra.get("units", [])]
        slot = rules.slots(design, taken)
        text = rules.triggers(design, stats, slot, extra_triggers, taken)
        if D.unborn(text):
            raise Rejected({"트리거": [f"{n} 은 트리거로 만들어도 게임에 안 나옵니다. 맵에 미리 놓고 옮기거나 다른 유닛을 쓰세요" for n in D.unborn(text)]})
        cli.apply_triggers(text)
        cli.apply_briefing(rules.briefing(design))
        # 게임은 주인이 안 가 본 검은 땅에는 트리거로도 건물을 안 세운다. 추락한 배와 강화 비콘이 그렇다.
        # 그래서 컴퓨터 것만 가리개를 걷는다. 시야는 지금 보는 것만 나누니 사람 화면은 그대로 검다
        cli.edit("fog", "all", cli.path, f"{SHIP},{FOE}", "off")
        bad = read_back(tmp, design, stats)
        if bad:
            raise Rejected({"저장한 맵이 설계와 다름": bad})
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return {"slots": slot, "plan": plan}


def alike(path: str, design: dict, folders=()) -> list[str]:
    """예시와, folders 에 모아 둔 앞서 만든 설계를 베꼈는지. 그 파일 자신을 만들 때는 견주지 않는다."""
    bad = []
    for folder in [os.path.join(HERE, "examples"), *folders]:
        for name in sorted(os.listdir(folder)):
            other = os.path.join(folder, name)
            if name.endswith(".json") and not (os.path.exists(path) and os.path.samefile(path, other)):
                row = D.load(other)
                if D.TOP <= set(row):
                    bad += D.likeness(design, row, name)
    return bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일. 없으면 무엇을 정해야 하는지 알려 준다")
    ap.add_argument("--unit", action="append", default=[], metavar="자리=유닛", help="예: gun.1=고스트, small=저글링")
    ap.add_argument("--players", type=int, help="사람 자리 수 (1~6). 안 적으면 가득")
    ap.add_argument("--extra-triggers", help="골격 트리거 뒤에 붙일 트리거 글 파일")
    ap.add_argument("--extra-objects", help="더할 로케이션과 유닛 (NOTES.md 의 '더 얹을 때')")
    ap.add_argument("--options", help="설계에 얹을 선택 항목 파일. {\"options\": {...}} 만 담는다")
    ap.add_argument("--against", action="append", default=[], metavar="폴더", help="앞서 만든 설계가 있는 폴더. 예시와 함께 닮았는지 견준다")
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
            design["players"] = args.players
            design.setdefault("bend", {}).setdefault("players", "--players 로 정했다")
        D.swap(design, args.unit)
        if args.options:
            design = O.merge(design, D.load(args.options))
        extra = ""
        if args.extra_triggers:
            with open(args.extra_triggers, encoding="utf-8") as f:
                extra = f.read()
        things = D.load(args.extra_objects) if args.extra_objects else {}
        if not D.shape(design):
            twin = alike(args.design, design, args.against)
            if twin:
                raise Rejected({"닮음": twin + ["사용자가 일부러 비슷하게 해 달라고 했으면 bend.copy 에 그 말을 적으세요"]})
        if args.show_names:
            D.check(design, stats)
            taken = [u["unit"] for u in things.get("units", [])]
            table = rules.slots(design, taken)
            for key, unit in table.items():
                print(f"{key:<20} {unit}")
            print("빈 칸:", ", ".join(rules.spare(design, table, taken)))
            return 0
        if args.check:
            with tempfile.TemporaryDirectory() as d:
                build(os.path.join(d, "check.scx"), design, stats, extra, things, say=print)
            print("기준에 모두 맞습니다")
            return 0
        if not args.out:
            ap.error("만들 맵 경로가 필요합니다")
        draft = re.sub(r"\.scx$", "-쓰지말것.scx", args.out) if args.draft else None
        if draft and os.path.exists(draft):
            os.unlink(draft)
        try:
            build(args.out, design, stats, extra, things, say=print, draft=draft)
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
