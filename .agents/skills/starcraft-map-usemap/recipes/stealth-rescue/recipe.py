#!/usr/bin/env python3
"""설계 파일을 받아 잠입 구출 맵을 만든다. 정해진 맵은 없다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py                                 # 무엇을 정해야 하는지
    python3 recipe.py --units                         # 역할마다 쓸 수 있는 유닛
    python3 recipe.py --design my.json --look 구역     # 구역 하나만 재 본다(수치를 맞출 때)
    python3 recipe.py --design my.json --check        # 맵을 남기지 않고 모두 잰다
    python3 recipe.py --design my.json out.scx        # 모두 통과해야 맵이 나온다
    python3 recipe.py --design my.json out.scx --draft   # 떨어져도 눈으로 볼 맵을 out-draft.scx 로 남긴다
    python3 recipe.py --design my.json out.scx --unlike 앞맵.json

설계하는 순서는 NOTES.md 에 있다. examples/ 는 보고 배우는 것이지 기본값이 아니다.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import fix_names  # noqa: E402
import form  # noqa: E402
import ground  # noqa: E402
import rules  # noqa: E402
import scmap  # noqa: E402
import spawn_spots  # noqa: E402
import watch  # noqa: E402
from scmap import CliError  # noqa: E402

PLACES = 253                                  # 새 로케이션을 만들 수 있는 수


class Refused(ValueError):
    """설계가 최소 품질에 못 미친다. groups 는 종류 → 까닭과 고칠 칸."""

    def __init__(self, groups):
        self.groups = {k: v for k, v in groups.items() if v}
        self.faults = [f for v in self.groups.values() for f in v]
        super().__init__("이 설계로는 맵을 만들지 않습니다. 앞에 적힌 칸을 고치세요.\n" + "\n".join(
            f"[{k}] {len(v)}가지\n  - " + "\n  - ".join(v) for k, v in self.groups.items()))


def unit_stats() -> dict:
    """설치본의 유닛 능력치. 이름 → 줄."""
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"], capture_output=True, stdin=subprocess.DEVNULL)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    out = {}
    for i, row in json.loads(proc.stdout).items():
        row["id"] = int(i)
        out.setdefault(row["name"], row)
    return out


def damages(P: form.Plan) -> tuple[dict[int, int], list[str]]:
    """무기 번호 → 피해. 한 무기를 두 유닛이 다른 피해로 쓰면 알린다."""
    out, who, bad = {}, {}, []
    for role, spec in P.cast():
        u = form.Unit(spec, P.stats)
        for key in ("ground_weapon", "air_weapon"):
            n = u.gun[key]
            if n < 130:
                if out.setdefault(n, u.damage) != u.damage:
                    bad.append(f"{role}.damage: {u.type} 은 {who[n]} 과 같은 무기를 써서 피해를 따로 정할 수 없습니다. 같은 값을 적거나 유닛을 바꾸세요")
                who.setdefault(n, f"{role}({u.type})")
    return out, bad


# --- 땅 ---

def dig(path: str, d: dict):
    """지형만 만든 맵과 잰 땅."""
    t = d["map"]["tileset"]
    cli = scmap.new_map(path, *d["map"]["size"], t, terrain=ground.SETS[t][1], melee=False)
    ground.paint(cli, scmap, d)
    return cli


def gates(P: form.Plan, i: int) -> list[tuple]:
    """구역에 있는 문짝의 상자(맵 타일). 미사일로 여는 것과 사람이 여는 것."""
    a = P.areas[i]
    return ([(*P.at(i, a["gate"][:2]), *a["gate"][2:])] if "gate" in a else []) + [box for k, _j, _n, box in P.leaves if k == i]


def door(P: form.Plan, box) -> list[tuple[int, int]]:
    """문짝을 이루는 건물의 가운데 픽셀. 틈이 없게 겹쳐 놓는다."""
    ox, oy, w, h = box
    bw, bh = form.gate_size(P.d["props"]["gate"])
    xs = sorted({min(ox + k, ox + w - bw) for k in range(0, max(1, int(w - bw) + 1), max(1, bw - 1))} | {ox + w - bw})
    ys = sorted({min(oy + k, oy + h - bh) for k in range(0, max(1, int(h - bh) + 1))} | {oy + h - bh})
    return [(int((a + bw / 2) * 32), int((b + bh / 2) * 32)) for b in ys for a in xs]


def slips(P: form.Plan, land, leaf, here, there, room) -> bool:
    """문짝(leaf)이 닫혔을 때 가장 작은 요원이 here 에서 there 로 비집고 나갈 수 있는가. room 은 살펴볼 상자. 모두 맵 타일이다."""
    l, t, r, b = P.stats[P.d["props"]["gate"]]["body"]
    ox, oy, w, h = map(int, room)
    body = min((f.row["body"] for f in P.forms), key=lambda b: b[0] + b[2])
    shut = [[not land.fine[y][x] for x in range(int(ox) * 4, int(ox + w) * 4)] for y in range(int(oy) * 4, int(oy + h) * 4)]
    for cx, cy in door(P, leaf):
        for y in range((cy - t) // 8, (cy + b) // 8 + 1):
            for x in range((cx - l) // 8, (cx + r) // 8 + 1):
                if 0 <= y - oy * 4 < h * 4 and 0 <= x - ox * 4 < w * 4:
                    shut[int(y - oy * 4)][int(x - ox * 4)] = True

    def stands(x, y):                                   # (x, y) 는 미니타일. 몸이 닿는 미니타일이 모두 비어야 한다
        px, py = x * 8 + 4, y * 8 + 4
        x0, y0, x1, y1 = (px - body[0]) // 8, (py - body[1]) // 8, (px + body[2]) // 8, (py + body[3]) // 8
        return 0 <= x0 and 0 <= y0 and x1 < w * 4 and y1 < h * 4 and not any(shut[v][u] for v in range(y0, y1 + 1) for u in range(x0, x1 + 1))
    start, goal = ((int((q[0] - ox) * 4 + 2), int((q[1] - oy) * 4 + 2)) for q in (here, there))
    seen, todo = {start}, [start]
    while todo:
        x, y = todo.pop()
        if abs(x - goal[0]) <= 2 and abs(y - goal[1]) <= 2:
            return True
        for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if q not in seen and stands(*q):
                seen.add(q)
                todo.append(q)
    return False


def squeezed(P: form.Plan, land, i: int) -> list[str]:
    """몸이 한 타일보다 큰 유닛이 이 구역에서 못 가는 자리. 모의는 몸을 한 타일로 본다."""
    a, out = P.areas[i], []
    spots = {k: P.at(i, p) for k, p in form.spots_of(a)}
    mine = {k: p for k, p in spots.items() if not k.startswith(("guards", "launch", "target", "boss", "dogs.from"))}
    mine |= {f"{name} 의 문": (x + w / 2 - .5, y + h / 2 - .5) for k, _j, name, (x, y, w, h) in P.leaves if k == i}
    jobs = [(f"forms[{P.d['forms'][f]['id']}]", P.forms[f], mine) for f in P.bodies(i)]
    jobs += [(f"guards[{g['who']}]", P.guards[g["who"]], {k: p for k, p in spots.items() if k.startswith(f"guards[{n}]")}) for n, g in enumerate(a.get("guards", []))]
    jobs += [("boss", P.boss[i], {k: p for k, p in spots.items() if k.startswith("boss")})] if i in P.boss else []
    jobs += [("dog", P.dog, {k: p for k, p in spots.items() if k.startswith("dogs")})] if "dogs" in a else []
    jobs += [("alarm.backup", P.backup, {"나오는 자리": P.at(i, a["out"] if P.den(i).startswith("out") else a["in"]), "in": spots["in"]})] if i in P.loud else []
    for who, u, goals in jobs:
        l, t, r, b = u.row["body"]
        if u.flies or not u.speed or l + r < 32 and t + b < 32 or len(goals) < 2:
            continue
        x0, y0, w, h = (int(v) * 4 for v in (*a["at"], *a["size"]))
        fits = lambda x, y: all(0 <= q < land.h * 4 and 0 <= p < land.w * 4 and land.fine[q][p] for q in range((y * 8 + 4 - t) // 8, (y * 8 + 4 + b) // 8 + 1) for p in range((x * 8 + 4 - l) // 8, (x * 8 + 4 + r) // 8 + 1))
        near = lambda p: next((q for q in sorted(((int(p[0] * 4 + 2) + m, int(p[1] * 4 + 2) + n) for m in range(-6, 7) for n in range(-6, 7)), key=lambda q: abs(q[0] - p[0] * 4 - 2) + abs(q[1] - p[1] * 4 - 2)) if fits(*q)), None)
        at = {k: near(p) for k, p in goals.items()}
        start = at["in"] if "in" in at else next(iter(at.values()))
        seen, todo = {start}, [start] if start else []
        while todo:
            x, y = todo.pop()
            for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if q not in seen and x0 <= q[0] < x0 + w and y0 <= q[1] < y0 + h and fits(*q):
                    seen.add(q)
                    todo.append(q)
        lost = [k for k, q in at.items() if q is None or q not in seen]
        if lost:
            out.append(f"areas[{a['id']}]: {who} 의 {u.type} 은 몸이 {l + r + 1}x{t + b + 1}픽셀이라 {', '.join(lost[:4])} 에 못 갑니다. 통로를 두 타일 넘게 넓히거나 작은 유닛으로 바꾸세요")
    return out


def watched(P: form.Plan, F, land, i: int) -> set:
    """이 구역의 순찰이 한 번이라도 볼 수 있는 칸."""
    out = set()
    for at, u, nodes, count, *_r in P.patrols:
        if at != i or u.flies or not form.by(count, P.d["players"]):
            continue
        beat = set()
        for a in nodes:
            for b in nodes:
                q, goal = F.near(a), F.near(b)
                for _ in range(200):
                    beat.add(q)
                    if q == goal:
                        break
                    q = F.step(q, goal)
        for q in F.pools[0] - out:
            if any(watch.far(q, b) <= u.notice + watch.REACH and (P.bare or land.sees(b, q)) for b in beat):
                out.add(q)
    return out


def terrain_faults(P: form.Plan, land, W) -> tuple[list[str], list[str]]:
    """그린 땅을 다시 읽어 설계대로인지 본다. (못 노는 것, 알아 둘 것)."""
    bad, tips, owner = [], [], {}
    leaf = {(x, y) for *_r, (bx, by_, bw, bh) in P.leaves for x in range(int(bx), int(bx + bw)) for y in range(int(by_), int(by_ + bh))}
    for i, a in enumerate(P.areas):
        who, F = f"areas[{a['id']}]", W[i]
        pool, track = F.pools[0], F.pools[2]
        if not pool:
            bad.append(f"{who}.in: 벽 속입니다. floor 안쪽으로 옮기세요")
            continue
        lost, cut = [], set()
        for key, p in form.spots_of(a):
            t = watch.tile(P.at(i, p))
            home = track if key in ("launch", "target") else pool | track if key.startswith("guards") else pool
            if t not in home:
                lost.append(f"{key} {p}")
                far_side = land.pool(*t)                    # 끊긴 저쪽 땅과 이쪽 땅 사이에 낀 벽 조각이 범인이다
                for name, (x, y, w, h) in [(f"{key_}[{k}]", b) for key_ in ("cover", "pit") for k, b in enumerate(a.get(key_, []))]:
                    x, y = P.at(i, (x, y))
                    ring = {(u, v) for u in range(int(x) - 4, int(x + w) + 5) for v in range(int(y) - 3, int(y + h) + 4)}
                    if ring & far_side and ring & pool:
                        cut.add(name)
            elif key in {"panel", "target", *({"out"} if "door" not in a else ()), *(f"doors[{k}]" for k, x in enumerate(a.get("doors", [])) if "door" not in x)} or key.startswith(("pickup", "loot", "lures")):
                over = [c for c in scmap.footprint_cells(*t, 3, 2) if not (0 <= c[0] < land.w and 0 <= c[1] < land.h and land.free[c[1]][c[0]])]
                if over:
                    bad.append(f"{who}.{key}: {p} 의 비콘(3x2타일)이 벽에 걸립니다. 벽에서 1~2타일 더 떼세요")
        if lost:
            bad.append(f"{who}: 들어오는 자리 in {a['in']} 에서 걸어서 못 갑니다: {', '.join(lost)}. " + (f"길을 막은 것 같은 벽 조각은 {', '.join(sorted(cut))} 입니다. 벽이나 다른 조각에서 가로 5, 세로 3타일 넘게 떼세요" if cut else
                       "벽 속이거나 복도가 끊겼습니다. 복도 반폭은 3 이상으로 하고, 도형끼리 넉넉히 겹치세요"))
        bad += squeezed(P, land, i)
        for q in pool | track:
            if owner.setdefault(q, i) != i:
                bad.append(f"{who}.at: {P.areas[owner[q]]['id']} 과 땅이 이어졌습니다. 두 구역의 floor 를 가로 8, 세로 5타일 넘게 떼세요")
                break
        whole = land.pool(*watch.tile(P.at(i, a["in"])), leaf)
        out = next((k for k in range(len(P.areas)) if k != i and W[k].pools[0] & whole), None)
        if out is not None:
            bad.append(f"{who}: 문을 다 닫아도 {P.areas[out]['id']} 까지 걸어갑니다. 문짝(door)이 통로를 다 막게 늘리거나 두 구역의 바닥을 떼세요")
        for k, j, name, box in P.leaves:
            if k != i or not W[j].pools[0]:
                continue
            x = next(x for x in P.exits(i) if x["name"] == name)
            here, there = watch.tile(P.at(i, x["at"])), W[j].near((box[0] + box[2] / 2 - .5, box[1] + box[3] / 2 - .5))
            room = (max(0, box[0] - 8), max(0, box[1] - 8), box[2] + 16, box[3] + 16)
            if there not in land.pool(*here, (), room):
                bad.append(f"{who}.{name}: 문을 열어도 {P.areas[j]['id']} 로 못 갑니다. 두 구역의 상자를 붙이고 통로 바닥(floor)을 상자 끝까지 내세요")
            elif slips(P, land, box, here, there, (room[0], room[1], min(room[2], land.w - room[0]), min(room[3], land.h - room[1]))):
                bad.append(f"{who}.{name}: 문이 닫혀도 비집고 지나갑니다. 문짝(door)이 통로를 위아래 벽까지 다 막게 늘리세요")
        if "launch" in a:
            if pool & track:
                bad.append(f"{who}.launch: 요원이 걸어갈 수 있는 땅입니다. 미사일 길은 요원 방과 벽으로 4타일 넘게 갈라 놓으세요. 걸어가면 조종할 까닭이 없습니다")
            if watch.tile(P.at(i, a["out"])) in F.pools[1] or slips(P, land, gates(P, i)[0], P.at(i, a["in"]), P.at(i, a["out"]), (*a["at"], *a["size"])):
                bad.append(f"{who}.gate: 문을 닫아도 승강기까지 갑니다. 문 상자가 복도를 위아래 벽까지 다 막게 늘리세요")
        if "field" in a:
            f = a["field"]
            mined = [P.cell(i, r, c) for r in range(f["rows"]) for c in range(f["columns"])]
            for r in range(f["rows"]):
                y = P.cell(i, r, 0)[1]
                loose = [q for q in pool if y <= q[1] < y + form.CELL[2] and not any(x <= q[0] and q[0] + 1 <= x + w and cy <= q[1] < cy + h for x, cy, w, h in mined)]
                stuck = [c for c in range(f["columns"]) if watch.tile(P.step(i, r, c)) not in pool]
                if loose:
                    bad.append(f"{who}.field: {r + 1}째 줄 옆으로 돌아갈 틈이 있습니다. 지뢰밭 너비({f['columns'] * form.CELL[0]}타일)에 맞춰 floor 를 좁히세요")
                if stuck:
                    bad.append(f"{who}.field: {r + 1}째 줄 {stuck[0] + 1}째 칸이 벽에 걸립니다. floor 를 넓히거나 field.at 을 옮기세요")
        if a["kind"] in ("sneak", "hostage", "steal"):
            seen = watched(P, F, land, i)
            here, goals = watch.tile(P.at(i, a["in"])), [watch.tile(P.at(i, p)) for p in [*(x["at"] for x in P.exits(i)), *a.get("pickup", {}).get("spots", []), *a.get("loot", {}).get("spots", []), *a.get("cells", [])]]
            free, todo = {here}, [here]
            while todo:
                x, y = todo.pop()
                for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if q in pool and q not in seen and q not in free:
                        free.add(q)
                        todo.append(q)
            if here in seen:
                bad.append(f"{who}.in: 순찰의 눈에 드는 자리입니다. 들어온 사람이 숨 돌릴 데가 있어야 합니다. 순찰 자리를 떼거나 벽 조각을 세우세요")
            if all(g in free for g in goals) and not a.get("eyes"):
                tips.append(f"{who}.guards: 순찰이 한 번도 못 보는 길로 다 됩니다. 보고 피할 일이 없습니다. 순찰 자리(nodes)를 길목으로 옮겨 보세요")
        ways = {q for q in pool if sum((q[0] + x, q[1] + y) in pool for x in range(-4, 5) for y in range(-4, 5)) == 81}
        if len(ways) > 180:
            tips.append(f"{who}.floor: 벽에서 4타일 넘게 떨어진 칸이 {len(ways)}개입니다. 텅 빈 벌판이면 숨을 데가 없습니다. 벽 조각을 세우거나 방을 나누세요")
    for i, b in P.boss.items():
        if b.flies:
            for p in P.areas[i]["boss"]["spots"]:
                near = [P.areas[k]["id"] for q, k in owner.items() if k != i and watch.far(q, P.at(i, p)) < b.notice + 4]
                if near:
                    bad.append(f"areas[{P.areas[i]['id']}].boss.spots: {p} 가 {near[0]} 구역과 가깝습니다. 나는 보스는 벽 너머도 봅니다. {b.notice + 4}타일 넘게 떼세요")
    return bad, tips


# --- 닮음 ---

def likeness(d: dict, other: dict, name: str) -> list[str]:
    """예시나 앞서 만든 맵을 조금 고친 설계를 거른다. 뒤집은 것도 같은 것으로 센다."""
    def shape(a, turn):
        w, h = a["size"]
        out = []
        for s in a["floor"]:
            pts = [(s[1], s[2]), (s[1] + s[3], s[2] + s[4])] if s[0] == "b" else [(s[1] - s[3], s[2] - s[4]), (s[1] + s[3], s[2] + s[4])] if s[0] == "o" else list(zip(s[2::2], s[3::2]))
            pts = sorted((w - x if turn & 1 else x, h - y if turn & 2 else y) for x, y in pts)
            out.append((s[0], tuple((round((x - pts[0][0]) / 2), round((y - pts[0][1]) / 2)) for x, y in pts)))
        return tuple(sorted(out))
    bad, mine = [], [shape(a, 0) for a in d["areas"]]
    same = max(sum((collections.Counter(mine) & collections.Counter(shape(a, t) for a in other["areas"])).values()) for t in range(4))
    if same * 3 > len(mine) and same > 1:
        bad.append(f"areas: 구역 {len(mine)}개 가운데 {same}개의 floor 가 {name} 과 같은 모양입니다(뒤집은 것 포함). 3분의 1 이하가 되게 새로 그리세요")
    flow = lambda x: [(round((b["at"][0] - a["at"][0]) / 24), round((b["at"][1] - a["at"][1]) / 24)) for a, b in zip(x["areas"], x["areas"][1:])]
    if len(d["areas"]) > 4 and len(d["areas"]) == len(other["areas"]) and flow(d) == flow(other):
        bad.append(f"areas[].at: 구역이 이어지는 모양이 {name} 과 같습니다. 구도를 바꾸세요")
    order = lambda x: [a.get("boss", {}).get("style", a["kind"]) for a in x["areas"]]
    if order(d) == order(other):
        bad.append(f"areas: 구역의 차례가 {name} 과 똑같습니다. 보스와 구역의 차례를 바꾸세요")
    words = lambda x: [form.TAG.sub("", v).strip() for v in [x["title"], x["description"], *x["briefing"], *x["text"].values(), *(a["enter"] for a in x["areas"]), *(a[k]["say"] for a in x["areas"] for k in ("pickup", "loot", "boss") if k in a)]]
    a, b = words(d), set(words(other))
    hit = sum(v in b for v in a)
    if hit * 5 > len(a):
        bad.append(f"text, enter, say: 글 {len(a)}줄 가운데 {hit}줄이 {name} 과 같습니다. 5분의 1 이하가 되게 이 맵의 말로 쓰세요")
    cast = lambda x: {(v["unit"], v["hp"], v.get("damage")) for v in [*x["forms"], *x["guards"].values(), *(p["boss"] for p in x["areas"] if "boss" in p)]}
    if len(cast(d) & cast(other)) * 2 > len(cast(d)):
        bad.append(f"forms, guards, boss: 유닛과 수치의 절반 넘게 {name} 과 같습니다")
    return bad


# --- 조립 ---

def placed(P: form.Plan) -> list[tuple]:
    """미리 놓는 것: (유닛, 가운데 픽셀 x, y, 무적). 주인은 모두 P8 이다."""
    out, p = [], P.d["props"]
    for i, a in enumerate(P.areas):
        def put(unit, at, safe=True):
            x, y = P.at(i, at)
            out.append((unit, int(x * 32 + 16), int(y * 32 + 16), safe))
        if "out" in a and "door" not in a:
            put(p["out"], a["out"])
        if "meet" in a:
            put(a["meet"]["unit"], a["meet"]["at"])
        for q in (*a.get("pickup", {}).get("spots", []), *a.get("loot", {}).get("spots", [])):
            put(p["spot"], q)
        for key, rows in (("door", [x["at"] for x in a.get("doors", []) if "door" not in x]), ("food", a.get("food", [])), ("extra", a.get("extra", [])), ("lure", a.get("lures", []))):
            for q in rows:
                put(p[key], q)
        for key in ("panel", "target"):
            if key in a:
                put(p[key], a[key])
        out += [(p["gate"], x, y, True) for box in gates(P, i) for x, y in door(P, box)]
        if a.get("field", {}).get("draw"):
            for r in range(a["field"]["rows"]):
                for c in range(a["field"]["columns"]):
                    x, y = P.step(i, r, c)
                    out.append((p["plate"], int(x * 32 + 16), int(y * 32 + 16), True))
    return out


def briefing(d: dict, R: rules.Rules) -> str:
    who, body = 'Briefing("All players"){\n', [f'\tShow Portrait("{d["forms"][-1]["unit"]}", 0);\n']
    for line in d["briefing"]:
        ms = 3000 + 90 * len(line)                          # 글자 수만큼 읽을 시간을 준다
        body.append(f'\tText Message("{R.fill(line)}", {ms});\n\tWait({ms + 500});\n')
    return rules.SEP.join([f'{who}\tMission Objectives("{R.fill(d["objectives"])}");\n}}', who + "".join(body) + "}"])


def settings(cli, P: form.Plan, stats: dict, hits: dict[int, int]) -> None:
    d, path = P.d, cli.path
    for n in range(1, 9):                                    # 물건과 인질의 주인(P8)은 중립이고 사람과 같은 세력이라 처음부터 동맹이다
        cli.edit("player", "set", path, str(n), "--race", "테란", "--slot", "열림" if n <= d["players"] else "사용 안 함" if n < 7 else "컴퓨터" if n == 7 else "중립", "--force", "2" if n == 7 else "1")
    for n, name in enumerate(d["forces"], 1):
        on = "on" if n == 1 else "off"
        cli.edit("force", "set", path, str(n), "--name", name, "--allied-victory", on, "--shared-vision", on, "--random-allies", on, "--randomize-start", "off")
    base = ["--uses-default", "none", "--buildable", "none"]
    zero = ["--shields", "0", "--minerals", "0", "--gas", "0", "--build-time", "1"]
    for unit, v in P.units().items():
        cli.edit("unitdef", "set", path, unit, "--default", "off", "--name", v["name"], "--hp", str(v["hp"]), "--armor", str(v["armor"]), *zero, *base)
    made = {t for u in P.forms if u.type in form.AMMO for t in (form.facts.AMMO[u.type],)}                 # 요원이 뽑거나 지을 수 있는 것을 막는다. 일꾼은 건물, 리버는 탄
    made |= {n for u in P.forms if u.type in form.WORKERS for n in stats if n.startswith(u.type.split()[0] + " ") and form.facts.building(n) and n not in form.PADS and "Marker" not in n}
    for unit in sorted(made - set(d["props"].values())):
        cli.edit("unitdef", "set", path, unit, *base)
    for key in form.PROPS:
        if key not in d["props"]:
            continue
        row = stats[d["props"][key]]
        cli.edit("unitdef", "set", path, d["props"][key], "--default", "off", "--name", d["props"][key + "_name"], *(x for k in ("hp", "shields", "armor", "build_time", "minerals", "gas")
                 for x in ("--" + k.replace("_", "-"), str(row[k]))), *base)
    cli.edit("unitdef", "sync-weapons", path, cli.install)   # 피해를 모두 원래 값으로 덮는다. 바꾼 피해는 이 뒤에 적는다
    people, skills = ",".join(map(str, range(1, d["players"] + 1))), {form.SKILLS[k] for k in d.get("skills", [])} | ({11} if any(u.type == "Zerg Lurker" for u in P.forms) else set())     # 11 은 땅에 묻기
    for t in range(44):
        who = people if t in skills else "none"
        cli.edit("tech", "set", path, str(t), "--uses-default", "none", "--available", who, "--researched", who)
    for u in range(61):
        cli.edit("upgrade", "set", path, str(u), "--start-level", "0", "--max-level", "0")
    hurt(cli, hits)


def chunks(raw: bytes):
    pos = 0
    while pos + 8 <= len(raw):
        size = struct.unpack_from("<i", raw, pos + 4)[0]
        yield raw[pos:pos + 4], pos + 8, size
        pos += 8 + size


def hurt(cli, hits: dict[int, int]) -> None:
    """무기 피해를 적는다. CLI 에 이 명령이 없어 CHK 의 UNIx 를 고쳐 다시 싼다."""
    with tempfile.TemporaryDirectory() as tmp:
        chk, new = os.path.join(tmp, "a.chk"), os.path.join(tmp, "a.scx")
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            raw = bytearray(f.read())
        for name, at, _size in list(chunks(raw)):
            if name == b"UNIx":
                for weapon, amount in hits.items():
                    struct.pack_into("<H", raw, at + 3648 + 2 * weapon, amount)
                    struct.pack_into("<H", raw, at + 3648 + 260 + 2 * weapon, 0)
        with open(chk, "wb") as f:
            f.write(raw)
        cli.run("roundtrip", chk, new)
        shutil.copyfile(new, cli.path)


def reread(cli, P: form.Plan, hits, where, text: str) -> list[str]:
    """저장한 맵을 다시 읽어 설계와 견준다. 모의가 본 수치와 게임이 볼 수치가 같아야 한다."""
    bad = []
    for unit, v in P.units().items():
        rows = dict(re.findall(r"^\s*(\S[^:\n]*?)\s*: (.*)$", cli.run("unitdef", "get", cli.path, unit), re.M))
        have = (rows["표시 이름"].rpartition(" [")[0], int(re.match(r"\d+", rows["체력"])[0]), int(re.match(r"\d+", rows["방어력"])[0]))
        if have != (v["name"], v["hp"], v["armor"]) or rows["기본값"] != "아니오":
            bad.append(f"{unit}: 설계는 {v['name']} 체력 {v['hp']} 방어 {v['armor']}, 맵은 {have}")
    with tempfile.TemporaryDirectory() as tmp:
        cli.run("chk", cli.path, os.path.join(tmp, "a.chk"))
        with open(os.path.join(tmp, "a.chk"), "rb") as f:
            raw = f.read()
    for name, at, _size in chunks(raw):
        if name == b"UNIx":
            bad += [f"무기 {w}: 설계는 {n}, 맵은 {struct.unpack_from('<H', raw, at + 3648 + 2 * w)[0]}" for w, n in hits.items() if struct.unpack_from("<H", raw, at + 3648 + 2 * w)[0] != n]
        if name == b"TRIG":                                  # 조건 종류 15 가 Deaths, 7~11 이 P8~P12 다
            rows = [raw[a:a + 20] for t in range(at, at + _size, 2400) for a in range(t, t + 320, 20)]
            seats = {struct.unpack_from("<I", r, 4)[0] + 1 for r in rows if r[15] == 15 and 7 <= struct.unpack_from("<I", r, 4)[0] < 12}
            sets = [raw[a:a + 32] for t in range(at, at + _size, 2400) for a in range(t + 320, t + 320 + 2048, 32)]
            want = {P.stats[n]["id"]: n for n in re.findall(r'Deaths\("[^"]*", "([^"]+)"', text) if n in P.stats}
            have = {struct.unpack_from("<H", r, 12)[0] for r in rows if r[15] == 15} | {struct.unpack_from("<H", r, 24)[0] for r in sets if r[26] == 45}
            bad += [f"변수로 쓰는 유닛 {n}({i}번)이 다른 번호로 저장됐습니다. 두 변수가 한 칸을 쓰게 됩니다. rules.py 의 NEVER 에 넣으세요" for i, n in sorted(want.items()) if i not in have]
            bad += [f"P{n} 의 죽은 수를 읽는 트리거가 있습니다. P9~P12 에는 Set Deaths 가 먹히지 않고 P8 은 중립입니다. P7 이나 사람 칸을 쓰세요" for n in sorted(seats)]
    have = collections.Counter((u["type_name"], u["x"], u["y"]) for u in cli.units())
    bad += [f"미리 놓은 유닛이 빠졌습니다: {n} ({x}, {y})" for n, x, y, _s in placed(P) if not have[n, x, y]]
    seen = {n.strip(): tuple(map(int, b)) for *b, n in re.findall(r"\((\d+), (\d+)\) - \((\d+), (\d+)\)\s+\(.*?\)\s+(.+)", cli.run("location", "list", cli.path))}
    bad += [f"로케이션이 다릅니다: {n}" for n, (x, y, a, b) in where.items() if n in seen and seen[n] != tuple(int(v * 32) for v in (x, y, x + a, y + b))]
    return bad


def busy(extra: str, more: dict) -> set[str]:
    """더 얹은 것에 나오는 유닛. 그 죽은 수는 변수로 쓰지 않는다."""
    return {*re.findall(r'"([^"\\]+)"', extra), *(u["unit"] for u in more.get("units", []))}


def build(out: str, P: form.Plan, stats: dict, extra: str = "", more: dict | None = None, draft: bool = False) -> None:
    d, more = P.d, more or {}
    where, (hits, _bad) = rules.places(P), damages(P)
    R = rules.Rules(P, busy(extra, more))
    text = R.build(extra)
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(out))) as tmp:
        path = os.path.join(tmp, os.path.basename(tmp) + ".scx")
        cli = dig(path, d)
        keep = [(x - 1, y - 1, a + 2, b + 2) for n, (x, y, a, b) in where.items() if not n.startswith("zone")]
        ground.decorate(cli, scmap, d, keep)
        cli.set_map_name(("[쓰지 마세요] " if draft else "") + d["title"], d["description"])
        settings(cli, P, stats, hits)
        for name, (x, y, a, b) in where.items():
            cli.edit("location", "add", path, *(str(int(v * 32)) for v in (x, y, x + a, y + b)), "--name", name)
        x, y = P.at(0, P.areas[0]["in"])
        for n in [*range(1, d["players"] + 1), 7, 8]:
            cli.edit("unit", "place", path, "Start Location", str(int(x * 32 + 16)), str(int(y * 32 + 16)), "--owner", str(n))
        for loc in more.get("locations", []):
            cli.edit("location", "add", path, *(str(int(v * 32)) for v in (loc["x"], loc["y"], loc["x"] + loc["w"], loc["y"] + loc["h"])), "--name", loc["name"])
        rows = [(n, px, py, 8, s) for n, px, py, s in placed(P)] + [(u["unit"], int(u["x"] * 32 + 16), int(u["y"] * 32 + 16), u["owner"], u.get("invincible", False)) for u in more.get("units", [])]
        for name, px, py, owner, safe in rows:
            cli.edit("unit", "place", path, name, str(px), str(py), "--owner", str(owner))
        for u in cli.units():
            if any(s and n == u["type_name"] and (px, py) == (u["x"], u["y"]) for n, px, py, _o, s in rows):
                cli.edit("unit", "set", path, str(u["index"]), "--invincible", "on")
        cli.apply_triggers(text)
        cli.apply_briefing(briefing(d, R))
        fix_names.apply(path)
        if not cli.roundtrip():
            raise CliError("다시 저장했더니 CHK 가 달라졌습니다")
        wrong = reread(cli, P, hits, where, text)
        if wrong:
            raise CliError("저장한 맵이 설계와 다릅니다:\n  - " + "\n  - ".join(wrong))
        for line in spawn_spots.nudge(path):
            print("자리 옮김:", line)
        os.replace(path, out)


# --- 명령줄 ---

def guide() -> str:
    out = ["설계 파일이 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다.", "NOTES.md 의 '새 맵을 설계하는 순서' 를 따라 JSON 하나를 쓰고 --design 으로 주세요.", "", "구역의 종류(areas[].kind)"]
    out += [f"  {k:8s} {v}" for k, v in form.KINDS.items()] + ["", "보스의 요령(areas[].boss.style)"] + [f"  {k:8s} {v}" for k, v in form.STYLES.items()]
    out += ["", "난이도(difficulty): " + ", ".join(form.LEVELS), "일부러 푸는 검사(bend. 사용자가 바랄 때만 까닭을 적는다)"] + [f"  {k:8s} {v}" for k, v in form.BEND.items()]
    out += ["", "글 칸(text)"] + [f"  {k:14s} {v}" for k, v in form.WORDS.items()] + ["", "소리 칸(sounds): " + ", ".join(form.SOUNDS)] + [f"  {k:8s} {v}" for k, v in form.SOUND.items()]
    out += ["", "타일셋: 이름, 벽, 바닥에 얹는 것(map.ground), 벽 위에 얹는 것(map.top)"]
    out += [f"  {n} {name:12s} {wall:14s} {', '.join(soft)} / {', '.join(top) or '없음'}" for n, (name, wall, _f, soft, top) in ground.SETS.items()]
    return "\n".join(out)


def units(stats: dict) -> str:
    T = form.facts.table()
    walkers = [n for n, r in T.items() if not form.facts.building(n) and not form.missing(n) and form.stays(n) and (form.facts.pace(n) or n in form.SIEGE) and (not r["flyer"] or form.facts.gun(n))]
    out = ["쓸 수 있는 유닛. 체력·피해·방어는 설계에서 정한다. 사거리·간격·알아채는 거리·속도는 못 바꾼다.",
           "피해 종류: 일반은 그대로, 폭발은 소형 절반·중형 3/4, 진동은 중형 절반·대형 1/4", ""]
    kinds = {1: "폭발", 2: "진동", 3: "일반", 4: "일반", 0: "-"}
    for name in sorted(walkers, key=lambda n: (n not in form.SPEED, T[n]["id"])):
        u = form.Unit({"unit": name, "name": name, "hp": 1, "damage": 1}, stats)
        out.append(f"{name:32s} {['', '소형', '중형', '대형'][u.size]} 속도 {u.speed:.1f}타일/초  시야 {u.sight}  알아챔 {u.notice}  사거리 땅 {u.range:.1f} 하늘 {u.up:.1f}"
                   f"  간격 {u.gap:.2f}초 x{u.hits}  {kinds[u.gun['ground_dmg_type']]}/{kinds[u.gun['air_dmg_type']]}" + ("  (무기 없음)" if not u.notice else "") + ("  (요원으로만. 적이 되면 먼저 볼 수 없다)" if form.unseen(u) else "") + (f"  (모의가 잘 못 잼: {form.facts.rough(name)})" if form.facts.rough(name) else ""))
    return "\n".join([*out, "", "그림이 같은 짝(fake 보스): " + " / ".join(" = ".join(g) for g in form.alike()), "감시 드론(props.drone): " + ", ".join(form.drones()),
                      "문(props.gate): " + ", ".join(f"{n} {w}x{h}" for n in T if not form.gate_fault(n) for w, h in [form.gate_size(n)])])


def parser():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일(JSON). 꼭 있어야 한다")
    ap.add_argument("--units", action="store_true", help="쓸 수 있는 유닛과 못 바꾸는 값을 보여 준다")
    ap.add_argument("--check", action="store_true", help="맵을 남기지 않고 모두 잰다")
    ap.add_argument("--look", nargs="+", metavar="구역", help="구역 id 만 골라 사람 넷으로 재 본다. all 이면 모두")
    ap.add_argument("--people", type=int, default=1, help="--look 을 몇 명으로 잴지")
    ap.add_argument("--games", type=int, default=20, help="--look 의 판 수")
    ap.add_argument("--draft", action="store_true", help="떨어져도 눈으로 볼 맵을 <이름>-draft.scx 로 남긴다")
    ap.add_argument("--unlike", action="append", default=[], metavar="설계.json", help="앞서 만든 설계. 이것과도 닮지 않았는지 본다")
    ap.add_argument("--extra-triggers", help="레시피 트리거 뒤에 붙일 트리거 글")
    ap.add_argument("--extra-objects", help="더 놓을 로케이션과 유닛 (JSON)")
    return ap


def make(args) -> None:
    d, stats = form.load(args.design), unit_stats()
    bad = form.shape(d)
    if bad:
        raise Refused({"형식": bad})
    groups, tips = {"구성": form.judge(d, stats), "닮음": [], "땅": [], "난이도": []}, []
    examples = os.path.join(HERE, "examples")
    for path in [os.path.join(examples, f) for f in sorted(os.listdir(examples)) if f.endswith(".json")] + args.unlike:
        other = form.load(path)
        if "areas" in other and os.path.realpath(path) != os.path.realpath(args.design) and "alike" not in d.get("bend", {}):
            groups["닮음"] += likeness(d, other, os.path.basename(path))
    try:                                                     # 종류나 유닛이 틀리면 뒤를 잴 수 없다
        P = form.Plan(d, stats)
        tips = form.advise(d, stats)
    except (KeyError, ValueError, IndexError, TypeError):
        if not groups["구성"]:
            raise
        raise Refused(groups) from None
    groups["구성"] += damages(P)[1]
    more = form.load(args.extra_objects) if args.extra_objects else {}
    n = len(rules.places(P)) + len(more.get("locations", []))
    if n > PLACES:
        groups["구성"].append(f"areas: 로케이션이 {n}개입니다({PLACES}개까지). 순찰 자리나 구역을 줄이세요")
    extra = ""
    if args.extra_triggers:
        with open(args.extra_triggers, encoding="utf-8") as f:
            extra = f.read()
    try:
        if not groups["구성"]:
            rules.Rules(P, busy(extra, more)).build(extra)
    except ValueError as e:
        groups["구성"].append(str(e))
    with tempfile.TemporaryDirectory() as tmp:
        try:
            land = ground.Land(dig(os.path.join(tmp, os.path.basename(tmp) + ".scx"), d), scmap, d)
            W = [watch.Field(land, P, i) for i in range(len(P.areas))]
            groups["땅"], more_tips = terrain_faults(P, land, W)
            tips += more_tips
        except (CliError, KeyError, IndexError, ValueError) as e:
            if not groups["구성"]:
                raise
            groups["땅"] = [f"구성이 틀려 재지 못했습니다({e})"]
    if args.look:
        if any(not f.pools[0] for f in W):
            raise Refused(groups)
        ids = [a["id"] for a in P.areas]
        wrong = [k for k in args.look if k not in ids and k != "all"]
        if wrong:
            raise ValueError(f"--look: 모르는 구역 {wrong[0]}. 있는 것: {', '.join(ids)}")
        print("\n".join(f"[{k}] {x}" for k, v in groups.items() for x in v))
        torn = [k for k in ids if (k in args.look or "all" in args.look) and any(x.startswith(f"areas[{k}]") for x in groups["땅"])]
        if torn:
            print(f"땅이 틀려 재지 않은 구역: {', '.join(torn)}")
        print(watch.look(P, W, [i for i, k in enumerate(ids) if (k in args.look or "all" in args.look) and k not in torn], args.people, args.games))
        return
    if not groups["구성"] and not groups["땅"]:
        report, groups["난이도"], more_tips = watch.judge(P, W)
        tips += more_tips
        print(report, flush=True)
    elif not groups["난이도"]:
        print("구성과 땅이 맞아야 난이도를 잽니다.")
    if tips:
        print("알림(거절하지 않습니다. 뜻한 것이면 그대로 두세요)\n  - " + "\n  - ".join(dict.fromkeys(tips)))
    if any(groups.values()):
        if args.draft and args.out:
            path = args.out[:-4] + "-draft.scx"
            build(path, P, stats, extra, more, draft=True)
            print(f"검사에 떨어졌습니다. 눈으로만 볼 맵: {path}")
        raise Refused(groups)
    if args.check or not args.out:
        print("모두 통과했습니다")
        return
    build(args.out, P, stats, extra, more)
    print(f"만들었습니다: {args.out}")


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.units:
            print(units(unit_stats()))
            return 0
        if not args.design:
            print(guide(), file=sys.stderr)
            return 2
        if args.out and not args.out.lower().endswith(".scx"):
            raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
        make(args)
    except (ValueError, OSError, CliError) as e:
        print(f"실패: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
