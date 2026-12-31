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
from design import FOE, KEEP, START_LEVEL, Rejected  # noqa: E402
from rules import fill  # noqa: E402
from scmap import CliError  # noqa: E402

BODY = 4                      # 길을 잴 때의 몸집(미니타일)
PAD = "Terran Beacon"         # 영웅을 고르는 비콘
# 값 표시: 비콘 옆에 놓는 미네랄. 남은 양이 값이고 이름에도 값이 나온다. 이름은 종류마다 하나라 승급과 부적을 나눈다
TAGS = {"promote": "Mineral Field (Type 1)", "charm": "Mineral Field (Type 2)"}
TAG_FAR = 4                   # 비콘 한가운데에서 값 표시까지 이 칸 안
INN = "Protoss Flag Beacon"   # 마을의 쉬는 곳. 고르는 비콘과 이름이 달라야 해서 종류를 나눈다
HURT = 40                     # 되찾기 전 마을 건물의 체력 %. 불은 붙어 보이고, 3분의 1 아래로 타서 무너지지는 않는다


# --- 배치 ---

def lab_units(design: dict, stats: dict) -> list[str]:
    names = sorted({D.lab_of(stats, c) for c in design["classes"]})
    return ["Protoss Pylon"] * ("Protoss Forge" in names) + names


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

    home, towns, zones, final = design["home"], design["villages"], design["zones"], design["final"]
    start = tuple(home["heal"])

    # 따로 떨어진 방들
    for name in ("arena", "final"):
        at, (w, h) = design[name]["at"], design[name]["size"]
        boxes[name] = box(at, w + 2, h + 2)
        boxes[f"{name} ours"], boxes[f"{name} foes"] = box((at[0] - w * .33, at[1]), 4), box((at[0] + w * .33, at[1]), 4)
    boxes["prey"] = box(design["arena"]["at"], 3)
    hx, hy = design["hall"]["at"]
    boxes["hall"] = box((hx, hy), 4, 3)
    for c in design["classes"]:
        x, y = c["pad"]
        up = -1 if y < hy else 1
        look = (x, y + up * 2)
        units += [(PAD, *centre((x, y)), KEEP, False, 100), (c["stages"][0]["unit"], *centre(look), KEEP, True, 100)]
        boxes[f"pad {c['id']}"], boxes[f"show {c['id']}"] = box((x, y), 3, 2), box(look, 3, 2)
    for i, at in enumerate(design["rooms"]["at"], 1):
        w, h = design["rooms"]["size"]
        boxes[f"room {i}"] = box(at, w + 2, h + 2)
        spot = (at[0], at[1] + h // 2 - 2)
        boxes[f"party {i}"], boxes[f"near {i}"] = box(spot, 4, 3), box(start, 3)
        yard.reserve(spot[0] - 3, spot[1] - 1, 7, 3)
        def furnish(at=at):
            spots = sorted(((at[0] + a, at[1] + b) for a in range(-(w // 2) + 1, w // 2) for b in range(-(h // 2) + 1, h // 2)),
                           key=lambda s: (s[1], s[0]))
            big_first = sorted(lab_units(design, stats), key=lambda n: -stats[n]["place_w"] * stats[n]["place_h"])
            return [(n, *yard.near(n, spots, 0), KEEP, True, 100) for n in big_first]
        units += attempt(f"rooms.at {at} 에 강화 건물({', '.join(lab_units(design, stats))})", furnish) or []

    # 마을: 회복하는 곳, 건물, 마을 사람, 앞을 막은 보스
    spots = {"inn home": home["heal"], **{f"inn {v['id']}": v["heal"] for v in towns}, "portal": final["portal"],
             "promote first": design["promote"]["at"][0], "promote second": design["promote"]["at"][1]}
    charm = design.get("options", {}).get("charm")
    if charm:
        spots["charm"] = charm["at"]
    for key, at in spots.items():
        boxes[key] = box(at, 3, 2) if not key.startswith("inn") else box(at, 3)
        yard.reserve(at[0] - 1, at[1] - 1, 4, 4)
        units.append((charm["sign"] if key == "charm" else "Zerg Beacon" if key == "portal" else "Protoss Beacon" if key.startswith("promote")
                      else INN, *centre(at), KEEP, False, 100))
    for v in towns:
        yard.reserve(v["lair"][0] - 2, v["lair"][1] - 2, 5, 5)
        boxes[f"lair {v['id']}"], boxes[f"touch {v['id']}"], boxes[f"warn {v['id']}"] = box(v["lair"], 4), box(v["lair"], 6), box(v["lair"], 17)
        units.append((v["boss"]["unit"], *centre(v["lair"]), FOE, False, 100))
    lines = [line for line in terrain.curves(design).values()]
    for key, h in [("home", home), *((v["id"], v) for v in towns)]:
        boxes[f"town {key}"] = box(h["at"], h["radius"] * 2 + 2)
        rng = random.Random(f"{design['terrain'].get('seed', 1)} {key}")
        fx, fy = h["heal"][0], h["heal"][1] + 3
        boxes[f"folk {key}"] = box((fx, fy), 3)
        yard.reserve(fx - 1, fy - 1, 3, 3)
        def build_town(h=h, rng=rng, key=key):
            put = []
            for name, count in h["houses"]:
                near = [s for s in terrain.spiral(h["at"], h["radius"] + 1, rng) if all(terrain.line_gap(*s, line) > 2.4 for line in lines)]
                put += [(name, *yard.near(name, near), KEEP, True, 100 if key == "home" else HURT) for _ in range(count)]
            return put
        units += attempt(f"{key}.houses", build_town) or []
    for key, price, _ in rules.shops(design):
        x, y = spots[key]
        # 표식이 오가는 남쪽보다 뒤쪽과 옆을 먼저 본다. 그림이 위로 솟아 비콘을 가리지 않는다
        beside = [(x, y - 2), (x + 1, y - 2), (x + 4, y), (x - 2, y), (x + 4, y + 1), (x - 2, y + 1), (x, y - 3), (x + 4, y - 1), (x - 2, y - 1), (x, y + 3), (x + 1, y + 3)]
        beside = [s for s in beside if all(terrain.line_gap(*s, line) > 2 for line in lines)] + beside
        tag = attempt(f"{key} 비콘 옆의 값 표시", lambda: yard.near(TAGS[key.split()[0]], beside, 0))
        if tag:
            units.append((TAGS[key.split()[0]], *tag, 12, False, 100, price))
    if bad:
        raise Rejected(bad)

    # 문을 모두 닫았을 때와 모두 열었을 때 걸어서 닿는 곳
    blocks, gates, post = list(yard.blocks), {}, stats[design["gate_unit"]]["body"]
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
    bad, pos = [], sections(raw)[b"UNIx"]
    short = lambda at: struct.unpack_from("<H", raw, pos + at)[0]
    for where, s in D.fighters(design):
        name, n, up = s["unit"], stats[s["unit"]]["id"], s.get("bonus", 0)
        have = {"기본값 사용": raw[pos + n], "hp": struct.unpack_from("<I", raw, pos + 228 + 4 * n)[0] / 256,
                "shields": short(228 * 5 + 2 * n), "armor": raw[pos + 228 * 7 + n]}
        want = {"기본값 사용": 0, "hp": s["hp"], "shields": s.get("shields", 0), "armor": s["armor"]}
        for w in D.weapons(stats, name):
            have[f"damage {w}"], want[f"damage {w}"] = short(228 * 16 + 2 * w) + START_LEVEL * up, s["damage"]
            have[f"bonus {w}"], want[f"bonus {w}"] = short(228 * 16 + 260 + 2 * w), up
        bad += [f"{where} {name}: {k} 가 설계 {want[k]}, 맵 {have[k]}" for k in want if have[k] != want[k]]
    return bad + hidden_prices(path, design, raw)


def hidden_prices(path: str, design: dict, raw: bytes) -> list[str]:
    """저장한 맵에서 사기 전에 값이 안 보이는 비콘. 옆 미네랄의 남은 양을 다시 읽어 견준다."""
    fields, bad, pos = [u for u in scmap.Cli(path).units() if u["type_name"] in TAGS.values()], [], sections(raw)[b"UNIx"]
    spots = dict(zip(("promote first", "promote second"), design["promote"]["at"]))
    spots.update({"charm": c["at"] for k, c in design.get("options", {}).items() if k == "charm"})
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
    names = {s["unit"] for c in design["classes"] for s in c["stages"]}
    try:
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            raw = bytearray(f.read())
        where = sections(raw)
        pos = where[b"PUNI"]
        raw[pos:pos + 2964] = bytes(2964)
        raw[pos + 2964:pos + 2964 + 2736] = b"\1" * 2736
        pos = where[b"PTEx"]
        raw[pos:pos + 1144] = bytes(1144)
        raw[pos + 1144:pos + 1144 + 528] = b"\1" * 528
        if names & D.STIM:                          # 스팀팩만 연다. 클로킹은 적이 못 보게 되니 막는다
            for p in range(design["players"]):
                raw[pos + p * 44] = raw[pos + 528 + p * 44] = 1
                raw[pos + 1144 + p * 44] = 0
        pos = where[b"PUPx"]
        raw[pos:pos + 1586] = bytes(1586)
        raw[pos + 1586:pos + 1586 + 732] = b"\1" * 732
        opened = {}
        for c in design["classes"]:
            attack, armor = D.upgrades_of(stats, c)
            opened[attack] = (START_LEVEL + grow["attack"], START_LEVEL)
            opened[armor] = (START_LEVEL + grow["armor"], START_LEVEL)
        for _, s in D.fighters(design):
            opened.update({up: (1, 1) for up in known[s["unit"]][2]})      # 속업·사업은 처음부터 붙인다
        for up, (top, now) in opened.items():
            for p in range(design["players"]):
                raw[pos + p * 61 + up], raw[pos + 732 + p * 61 + up], raw[pos + 1586 + p * 61 + up] = top, now, 0
            if now == 1:                            # 적으로 나올 때도 같은 몸이게 한다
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

    called = {f"classes {c['id']} {k}단계": text["classes"][c["id"]]["up" if k == 2 else "name"] for c in design["classes"] for k in (1, 2)}
    called.update({f"foes {k}": text["foes"][k] for k in design["foes"]})
    called.update({f"villages {v['id']}.boss": text["places"][v["id"]]["boss"] for v in design["villages"]})
    called.update({f"final.bosses {n}": name for n, name in enumerate(text["foes"]["last"], 1)})
    for where, s in D.fighters(design):
        # 3단계에서 시작하므로 그만큼을 빼 두면 시작 피해가 적은 값이 된다
        bonus = s.get("bonus", 0)
        for w in D.weapons(stats, s["unit"]):
            damage[w] = (s["damage"] - START_LEVEL * bonus, bonus)
        unit(s["unit"], called[where], hp=s["hp"], shields=s.get("shields", 0), armor=s["armor"])
    unit(design["token"], label["token"])
    unit(rules.folk(design), label["folk"])
    for name in set(lab_units(design, stats)):
        unit(name, label["lab"])
    unit(design["gate_unit"], label["gate"])
    houses = label.get("houses", {})
    for name in sorted({row[0] for h in [design["home"], *design["villages"]] for row in h["houses"]}):
        if name in houses:
            unit(name, houses[name])
    signs = {PAD: label["pad"], INN: label["beacon"], "Protoss Beacon": label["promote"], "Zerg Beacon": label["portal"]}
    charm = design.get("options", {}).get("charm")
    if charm:
        signs[charm["sign"]] = charm["name"]
    signs.update({TAGS[key.split()[0]]: shown for key, _, shown in rules.shops(design)})
    for name, shown in signs.items():
        unit(name, shown)
    cli.edit("unitdef", "sync-weapons", cli.path, cli.install)
    for up in sorted({u for c in design["classes"] for u in D.upgrades_of(stats, c)}):
        cli.edit("upgrade", "set", cli.path, str(up), "--default-costs", "off", "--minerals", "0", "--mineral-factor", "0",
                 "--gas", "1", "--gas-factor", "0", "--time", "1", "--time-factor", "0")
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
    found = {"비슷함": likeness(design)}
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
        found["지형"] = terrain.looks(design, cli, area, busy) if area else ["terrain: 시작 마을(home.heal)에 설 수 없습니다"]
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


def signature(design: dict) -> tuple[set, dict]:
    """겹침을 볼 때 쓰는 것: 싸움 무리와 보스, 자리의 모양(뒤집고 돌린 것 여덟 가지)."""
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
    return fights, {"dots": dots, "views": views}


def likeness(design: dict, folder: str | None = None) -> list[str]:
    """예시와 싸움이나 구도가 많이 겹치면 까닭을 돌려준다. 예시 자신은 건너뛴다."""
    bad, folder = [], folder or os.path.join(HERE, "examples")
    fights, mine = signature(design)
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if not name.endswith(".json"):
            continue
        other = D.load(os.path.join(folder, name))
        if other.get("concept") == design["concept"]:
            continue
        same, theirs = signature(other)
        both = len(fights & same) / max(1, len(fights))
        if both > .4:
            bad.append(f"examples/{name} 과 싸움의 {both:.0%} 가 같습니다. zones.packs 와 보스를 이 맵의 것으로 새로 짜세요")
        if len(mine["dots"]) == len(theirs["dots"]):
            for view in theirs["views"]:
                close = sum(min(math.dist(a, b) for b in view) < .06 for a in mine["dots"]) / len(mine["dots"])
                if close > .6:
                    bad.append(f"examples/{name} 과 마을·지역 자리의 {close:.0%} 가 겹칩니다(뒤집거나 돌린 것도 셉니다). 구도를 새로 짜세요")
                    break
        for key in ("title", "description", "intro", "first", "goal"):
            if design["text"][key] == other["text"][key]:
                bad.append(f"text.{key} 가 examples/{name} 과 똑같습니다. 이 맵에 맞게 새로 쓰세요")
    return bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일. 없으면 무엇을 정해야 하는지 알려 준다")
    ap.add_argument("--unit", action="append", default=[], metavar="자리=유닛", help="예: 적이름=히드라, 영웅.1=고스트, 마을.boss=울트라")
    ap.add_argument("--players", type=int, help="사람 자리 수 (1~4). 대기실과 crowd 는 앞에서부터 쓴다")
    ap.add_argument("--extra-triggers", help="골격 트리거 뒤에 붙일 트리거 글 파일")
    ap.add_argument("--extra-objects", help="더할 로케이션과 유닛 (NOTES.md 의 '더 얹을 때')")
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
            design["swarm"] = design["swarm"][:args.players]
            top = design["crowd"][args.players - 1]
            design["crowd"] = design["crowd"][:args.players - 1] + [100]
            for b in [v["boss"] for v in design["villages"]] + design["final"]["bosses"]:      # 1인의 보스 체력이 그대로이게 맞춘다
                b["hp"] = round(b["hp"] * top / 100)
            design["crowd"] = [round(c * 100 / top) for c in design["crowd"][:-1]] + [100]
        D.swap(design, args.unit, stats)
        extra = ""
        if args.extra_triggers:
            with open(args.extra_triggers, encoding="utf-8") as f:
                extra = f.read()
        things = D.load(args.extra_objects) if args.extra_objects else {}
        if args.show_names:
            D.check(design, stats)
            taken = [u["unit"] for u in things.get("units", [])]
            table = rules.slots(design, stats, taken)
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
