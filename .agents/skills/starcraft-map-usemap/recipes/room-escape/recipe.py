#!/usr/bin/env python3
"""설계 파일을 받아 방 탈출 맵을 만든다. 정해진 맵은 없다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py                               # 무엇을 정해야 하는지
    python3 recipe.py --fields                      # 설계 파일의 칸
    python3 recipe.py --kinds                       # 방 종류마다 하는 일, 역할, 어려움을 고치는 칸
    python3 recipe.py --tilesets                    # 타일셋마다 쓸 수 있는 바닥
    python3 recipe.py --units kite                  # 그 방의 역할마다 쓸 수 있는 유닛
    python3 recipe.py --design my.json --check      # 맵을 남기지 않고 설계, 난이도, 지형을 잰다
    python3 recipe.py --design my.json out.scx      # 모두 통과해야 맵이 나온다
    python3 recipe.py --design my.json out.scx --draft          # 떨어져도 눈으로 볼 맵을 out-draft.scx 로 남긴다
    python3 recipe.py --design my.json out.scx --unlike 앞맵.json  # 앞서 만든 맵과 닮지 않았는지도 본다
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import fix_names  # noqa: E402
import form  # noqa: E402
import kinds  # noqa: E402
import likeness  # noqa: E402
import rules  # noqa: E402
import scmap  # noqa: E402
import skill  # noqa: E402
import spawn_spots  # noqa: E402
import terrain  # noqa: E402
from kinds import FOOT, KINDS, MAKERS, SIEGED, box  # noqa: E402
from scmap import CliError  # noqa: E402
from skill import UNITS, pace  # noqa: E402

# 바닥 표시. 이름은 종류마다 하나라 쓰임마다 다른 종류를 쓴다.
PADS = {"lives": "Terran Beacon", "one": "Protoss Beacon", "coin": "Zerg Beacon", "door": "Terran Flag Beacon", "spot": "Protoss Flag Beacon", "goal": "Zerg Flag Beacon"}
PAD_WHAT = {"lives": "목숨제 발판", "one": "한 명만 발판", "coin": "아무도 안 죽기 발판", "door": "칸 문", "spot": "서야 하는 자리", "goal": "도착하는 곳"}
JOSA = {"을": ("을", "를"), "를": ("을", "를"), "이": ("이", "가"), "가": ("이", "가"), "은": ("은", "는"), "는": ("은", "는"), "과": ("과", "와"), "와": ("과", "와"), "으로": ("으로", "로"), "로": ("으로", "로")}
_STATS = None


class Refused(ValueError):
    def __init__(self, groups: dict):
        self.faults = {k: v for k, v in groups.items() if v}
        super().__init__("설계를 이대로는 맵으로 만들지 않습니다. 앞에 적힌 칸을 고치세요.\n" + "\n".join(
            f"[{k}] {len(v)}가지\n" + "\n".join("  - " + x for x in v) for k, v in self.faults.items()))


def unit_stats() -> dict:
    global _STATS
    if _STATS is None:
        run = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"], capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL)
        _STATS = {v["name"]: {**v, "id": int(k)} for k, v in json.loads(run.stdout).items()}
    return _STATS


def load(path: str) -> dict:
    def once(pairs):
        seen = [k for k, _ in pairs]
        twice = {k for k in seen if seen.count(k) > 1}
        if twice:
            raise ValueError(f"{path}: 두 번 적은 칸이 있습니다: {', '.join(sorted(twice))}")
        return dict(pairs)
    with open(path, encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=once)


# --- 유닛 ---

def fits(want: str, name: str, stats: dict) -> str | None:
    """이 역할에 못 쓰면 까닭."""
    r = stats.get(name)
    if r is None:
        return "그런 유닛이 없습니다"
    if name in UNITS["never"]:
        return "혼자 돌아다니거나 트리거가 어긋나는 유닛입니다"
    if want == "maker":
        return None if name in MAKERS else f"쓸 수 있는 것: {', '.join(MAKERS)}"
    if want == "tank":
        return None if name in SIEGED else f"쓸 수 있는 것: {', '.join(SIEGED)}"
    if r["id"] > 105 or not r["hp"] or name in SIEGED.values() or name == "Infested Duran":
        return "움직이는 유닛이 아닙니다"
    if r["permanent_cloak"] and want != "shooter":
        return "투명해서 안 보입니다"
    if want == "flyer":
        return None if r["flyer"] and pace(name, stats) > .5 else "나는 유닛이어야 합니다"
    if want == "gunner":
        dmg, reach, _c, _k = skill.gun(name, stats, True)
        return None if dmg and reach >= 128 and not r["flyer"] else "공중을 쏘는 사거리 4 이상의 지상 유닛이어야 합니다"
    if r["flyer"]:
        return "지상 유닛이어야 합니다"
    dmg, reach, _c, _k = skill.gun(name, stats)
    if want == "melee":
        return None if dmg and reach <= 32 else "근접 유닛이어야 합니다"
    if want == "shooter":
        return None if dmg and reach >= 32 and not r["splash_outer"] else "멀리서 쏘고 옆으로 안 튀는 유닛이어야 합니다"
    return None if pace(name, stats) > 1 or name in UNITS["speed"] else "걷는 유닛이어야 합니다"


def store_units(d: dict) -> list[str]:
    """사람마다 미리 가져야 하는 건물. 종류마다 하나."""
    out = []
    for m in d["rooms"]:
        if m["kind"] == "order" and m["units"]["maker"] in MAKERS:
            makes, supply, *_ = MAKERS[m["units"]["maker"]]
            for need in [supply] + [n for t in m["units"]["types"] for n in makes.get(t, [])]:
                if need not in out:
                    out.append(need)
    return out


def cast(d: dict) -> dict[str, str]:
    """맵에 나오는 유닛 → 어디에 쓰나."""
    out = {d["runner"]: "runner", d["gate"]: "gate", d["mark"]: "mark", **{PADS[k]: v for k, v in PAD_WHAT.items()}}
    for u in store_units(d):
        out[u] = "store 의 건물"
    for m in d["rooms"]:
        for r, us in m["units"].items():
            for u in us if isinstance(us, list) else [us]:
                out[u] = f"rooms[{m['id']}] 의 {r}"
                if u in SIEGED:
                    out[SIEGED[u]] = f"rooms[{m['id']}] 의 {r}(시즈)"
    return out


# --- 설계가 말이 되나 ---

def shape(d: dict, stats: dict) -> list[str]:
    bad, n = [], d["players"]
    (w, h), rooms = d["map"]["size"], d["rooms"]
    if not 1 <= n <= 7:
        bad.append("players: 1~7 명입니다. 8번 자리는 방해하는 컴퓨터가 씁니다")
    if w not in terrain.SIZES or h not in terrain.SIZES or d["map"]["tileset"] not in terrain.SETS:
        return bad + [f"map: 크기는 가로세로 {terrain.SIZES}, 타일셋은 {sorted(terrain.SETS)} 가운데 고르세요"]
    soft = terrain.SETS[d["map"]["tileset"]][3]
    for where, a in [("map", d["map"])] + list(terrain.places(d)):
        bad += [f"{where}.ground: {g} 은 이 타일셋에 없습니다. {', '.join(soft)} 가운데 고르세요" for g, _ in a.get("ground", []) if g not in soft]
        if where != "map" and (a["at"][0] < 0 or a["at"][1] < 0 or a["at"][0] + a["size"][0] > w or a["at"][1] + a["size"][1] > h):
            bad.append(f"{where}: 상자가 맵 밖으로 나갑니다. at 이나 booths 를 옮기세요")
    if not 2 <= len(d["choices"]) <= 3:
        bad.append("choices: 고민을 2~3개 적으세요")
    if not 5 <= len(rooms) <= 9:
        bad.append(f"rooms: 방이 {len(rooms)}개입니다. 5~9개로 하세요")
    ks = [m["kind"] for m in rooms]
    if len(set(ks)) < 5:
        bad.append(f"rooms 의 kind: {len(set(ks))}가지뿐입니다. 5가지 이상 쓰세요. 방마다 다른 조작을 시험하는 것이 이 놀이의 핵심입니다")
    if ks[-1:] != ["sync"]:
        bad.append("rooms: 마지막 방은 sync 로 하세요. 따로 시험을 본 사람들이 끝에 함께 버티는 것이 이 놀이의 마무리입니다")
    if ks.count("sync") > 1 or any(a == b for a, b in zip(ks, ks[1:])) or max(map(ks.count, ks)) > 2:
        bad.append("rooms 의 kind: 같은 종류는 두 번까지, 떨어뜨려 놓고, sync 는 한 번만 씁니다")
    ids = [m["id"] for m in rooms]
    if len(set(ids)) != len(ids) or set(ids) & {"lobby", "goal", "store"} or any("#" in i for i in ids):
        bad.append("rooms 의 id: 서로 달라야 하고 lobby, goal, store 와 # 은 쓸 수 없습니다")
    # 유닛
    if fits("ground", d["runner"], stats):
        bad.append(f"runner: {d['runner']}. {fits('ground', d['runner'], stats)}")
    if d["runner"] in UNITS["workers"]:
        bad.append(f"runner: {d['runner']} 은 일꾼이라 표시로 쓰는 물건을 집어 들고 다닙니다. 다른 유닛으로 하세요")
    if d["gate"] not in UNITS["gates"]:
        bad.append(f"gate: {', '.join(UNITS['gates'])} 가운데 고르세요")
    if d["mark"] not in UNITS["marks"]:
        bad.append(f"mark: {', '.join(UNITS['marks'])} 가운데 고르세요. 겹쳐도 생기고 길을 안 막는 것이어야 합니다")
    for m in rooms:
        where, seen, before = f"rooms[{m['id']}]", [], len(bad)
        for r, (want, why) in KINDS[m["kind"]].ROLES.items():
            for u in m["units"][r] if isinstance(m["units"][r], list) else [m["units"][r]]:
                if want != "types":
                    no = fits(want if want != "mover" else "ground", u, stats)
                    if no:
                        bad.append(f"{where}.units.{r}: {u}. {no}. {why}")
                if u in seen or u in (d["runner"], d["gate"], d["mark"]) or u in rules.VARS.values():
                    bad.append(f"{where}.units.{r}: {u} 은 이 방의 다른 역할이나 runner 와 겹칩니다. 지울 때 함께 지워집니다")
                seen.append(u)
        if len(bad) == before:               # 유닛이 맞아야 나머지를 잴 수 있다
            bad += [f"{where}: {x}" for x in kind_check(d, m, stats)]
    for k in {k for k in ks if ks.count(k) == 2 and k != "sync"}:
        a, b = [m["units"] for m in rooms if m["kind"] == k]
        if a == b:
            bad.append(f"rooms 의 {k} 둘: 같은 유닛입니다. 다른 유닛으로 다른 느낌을 주세요")
    if any(k == "order" for k in ks):
        need = store_units(d)
        if "store" not in d or len(d["store"]["build"]) < len(need):
            bad.append(f"store.build: {', '.join(need)} 를 놓을 자리가 {len(need)}개 있어야 합니다. 없으면 버튼이 안 눌립니다")
    for u in d["stats"]:
        if u not in cast(d):
            bad.append(f"stats.{u}: 맵에 안 나오는 유닛입니다")
    for u, why in cast(d).items():
        if u not in d["names"]:
            bad.append(f"names.{u}: 빠졌습니다. {why} 로 나오는 유닛입니다")
    bad += [f"names.{u}: 맵에 안 나오는 유닛입니다" for u in d["names"] if u not in cast(d)]
    bad += [f"sounds.{k}: {v}. {', '.join(UNITS['sounds'])} 가운데 고르세요" for k, v in d["sounds"].items() if v not in UNITS["sounds"]]
    lives, clock = rules.scale(d["lives"], max(1, n)), rules.scale(d["clock"], max(1, n))
    if min(lives) < 3 or max(lives) > 20:
        bad.append("lives: 3~20 으로 하세요")
    if min(clock) < 300 or max(clock) > 3000:
        bad.append("clock: 300~3000 으로 하세요. 화면 시계의 숫자입니다")
    if n > 1 and clock[-1] < clock[0]:
        bad.append("clock: 사람이 많으면 차례를 기다리느라 더 오래 걸립니다. 뒤 숫자를 크게 하세요")
    for a, b in ((d["lobby"][x], d["lobby"][y]) for x, y in (("lives", "one"), ("one", "coin"), ("lives", "coin"), ("start", "lives"), ("start", "one"), ("start", "coin"))):
        if math.dist(a, b) < 4:
            bad.append(f"lobby: {a} 와 {b} 이 너무 가깝습니다. 4타일 넘게 띄우세요")
    say = Say(d)
    for k in form.TEXTS:
        for m in rooms:
            try:
                say(k, m)
            except ValueError as e:
                bad.append(str(e))
                break
    return bad


def kind_check(d: dict, m: dict, stats: dict) -> list[str]:
    """그 종류의 놀이가 되는 조건."""
    bad, k, u, a, n = [], m["kind"], m["units"], m.get("arena", {}), d["players"]
    spots = m.get("doors", []) + m.get("bays", [])
    if any(math.dist(p, q) < 3 for i, p in enumerate(spots) for q in spots[:i]) or any(math.dist(p, m["back"]) < 4 for p in spots):
        bad.append("doors, bays, back: 서로 3타일, back 에서는 4타일 넘게 띄우세요. 되돌려 보낸 말이 다시 문을 밟습니다")
    if "gate" in m and (math.dist(m["gate"], m["back"]) < 5 or math.dist(m["gate"], m["entry"]) < 5):
        bad.append("gate: entry 와 back 에서 5타일 넘게 띄우세요")
    if k in ("bays", "sync") and len(spots) < n:
        bad.append(f"{'bays' if k == 'bays' else 'doors'}: {len(spots)}개입니다. 사람 수({n})만큼 있어야 모두 들어갑니다")
    if k == "bays":
        v = pace(u["raider"], stats) * skill.FPS / 32
        for i, p in enumerate(m["bays"]):
            sec = math.dist(p, m["nest"]) / v
            if not 1.1 <= sec <= 4:
                bad.append(f"bays[{i}]: 날아오는 데 {sec:.1f}초입니다(1.1~4초). nest 를 옮기거나 raider 를 바꾸세요")
            for j, q in enumerate(m["bays"]):
                t = max(0, min(1, ((q[0] - m["nest"][0]) * (p[0] - m["nest"][0]) + (q[1] - m["nest"][1]) * (p[1] - m["nest"][1])) / (math.dist(p, m["nest"]) ** 2 or 1)))
                if i != j and math.dist(q, [m["nest"][0] + (p[0] - m["nest"][0]) * t, m["nest"][1] + (p[1] - m["nest"][1]) * t]) < 2.2:
                    bad.append(f"bays: nest 에서 {i + 1}번 자리로 가는 길이 {j + 1}번 자리를 지납니다. 지나가다 죽입니다. nest 를 가운데로 옮기세요")
    if k == "order":
        makes = MAKERS[u["maker"]][0]
        if not 2 <= len(u["types"]) <= 4 or any(t not in makes for t in u["types"]):
            bad.append(f"units.types: {u['maker']} 이 만드는 {', '.join(makes)} 가운데 2~4종을 고르세요")
        if math.dist(a["pad"], a["board"]) < 9:
            bad.append("arena: pad 와 board 를 9타일 넘게 띄우세요. 뽑은 유닛이 전시 유닛 사이에 섞입니다")
    if k in ("pick", "kite") and skill.hits(u["hero"], u["target" if k == "pick" else "foe"], d, stats) > 2:
        bad.append(f"stats: {u['hero']} 이 {u['target' if k == 'pick' else 'foe']} 를 {skill.hits(u['hero'], u['target' if k == 'pick' else 'foe'], d, stats)}대 때려야 잡습니다. 2대 안에 죽게 hp 를 낮추세요. 때리는 시간이 아니라 고르고 피하는 솜씨를 보는 방입니다")
    if k == "pick":
        reach = skill.gun(u["hero"], stats)[1] / 32
        if reach < 4:
            bad.append("units.hero: 사거리가 4 이상이어야 서서 고릅니다")
        for i, p in enumerate(a["marks"]):
            if not 2 <= math.dist(p, a["post"]) <= reach + 2.5 or any(math.dist(p, q) < 2 for q in a["marks"][:i]):
                bad.append(f"arena.marks[{i}]: post 에서 2~{reach + 2.5:.0f}타일, 서로 2타일 넘게 띄우세요")
    if k == "kite":
        hv, fv = pace(u["hero"], stats), pace(u["foe"], stats)
        if hv < fv * 1.15:
            bad.append(f"units: {u['hero']} 속도 {hv:.1f} 이 {u['foe']} 의 {fv:.1f} 보다 1.15배 넘게 빨라야 거리를 벌립니다")
        if skill.hits(u["foe"], u["hero"], d, stats) > 2:
            bad.append(f"stats.{u['hero']}: 두 대 넘게 버팁니다. hp 를 낮추세요. 맞으면서 때려도 깨집니다")
        if any(math.dist(p, a["post"]) < 7 for p in a["dens"]):
            bad.append("arena.dens: post 에서 7타일 넘게 띄우세요. 화면을 보기도 전에 맞습니다")
    if k == "siege":
        if m["period"] < m["warn"] + 14:
            bad.append(f"period: warn({m['warn']}) 보다 14바퀴 넘게 커야 달릴 틈이 있습니다")
        for z in a["zones"]:
            if any(z[0] - 1 < p[0] + .5 < z[0] + z[2] + 1 and z[1] - 1 < p[1] + .5 < z[1] + z[3] + 1 for p in (a["post"], a["finish"])):
                bad.append("arena.zones: post 와 finish 는 터지는 칸 밖에 있어야 합니다")
        line = [a["post"]] + [[z[0] + z[2] / 2, z[1] + z[3] / 2] for z in a["zones"]] + [a["finish"]]
        if any(math.dist(p, q) > 11 for p, q in zip(line, line[1:])):
            bad.append("arena.zones: 칸 사이가 11타일을 넘습니다. 적은 차례대로 길을 따라 이어 놓으세요. 빈틈으로 그냥 지나갑니다")
    if k == "gun":
        ghost = "Ghost" in u["hero"]
        if ghost != ("energy" in m):
            bad.append("energy: 고스트일 때만, 그리고 고스트면 꼭 적으세요")
        if ghost and not stats[u["foe"]]["mechanical"]:
            bad.append(f"units.foe: {u['foe']} 은 기계가 아니라 락다운이 안 듣습니다. 버튼이 쓸모없어집니다")
        if skill.hits(u["hero"], u["foe"], d, stats, True) > 3:
            bad.append(f"stats.{u['foe']}: 3대 안에 죽게 hp, shields 를 낮추세요")
        if math.dist(a["path"][-1], a["post"]) > 12 or math.dist(a["path"][0], a["post"]) < 8:
            bad.append("arena.path: 첫 점은 post 에서 8타일 넘게, 마지막 점은 12타일 안에 두세요")
    if k == "sync":
        gap = math.dist(*a["pads"])
        if not 5 <= gap <= 14:
            bad.append(f"arena.pads: 두 발판 사이가 {gap:.0f}타일입니다. 5~14타일로 하세요")
        if min(m["gaps"]) < m["grace"] + 6:
            bad.append(f"gaps: 가장 짧은 {min(m['gaps'])} 이 grace({m['grace']}) 보다 6바퀴 넘게 커야 합니다. 따라가기도 전에 또 옮겨 갑니다")
    return bad


# --- 글 ---

def josa(word: str, tail: str) -> str:
    code = ord(word[-1]) - 0xAC00
    jong = code % 28 if 0 <= code < 11172 else {"0": 1, "1": 8, "3": 1, "6": 1, "7": 8, "8": 8}.get(word[-1], 0)
    return JOSA[tail][0 if jong and not (tail in ("으로", "로") and jong == 8) else 1]


class Say:
    """설계에서 글을 꺼내 자리표를 채운다. {foe|을} 처럼 적으면 받침에 맞는 조사가 붙는다."""

    def __init__(self, d: dict):
        self.d = d
        lives, clock = rules.scale(d["lives"], max(1, d["players"])), rules.scale(d["clock"], max(1, d["players"]))
        show = lambda v, f=str: f(v[0]) if v[0] == v[-1] else f"{f(min(v))}~{f(max(v))}"
        self.base = {"rooms": len(d["rooms"]), "players": d["players"], "lives": show(lives), "clock": show(clock, lambda c: f"{c // 60}:{c % 60:02d}"),
                     "runner": d["names"].get(d["runner"], ""), "mark": d["names"].get(d["mark"], "")}

    def fill(self, text: str, table: dict, where: str) -> str:
        def one(m):
            key, _, tail = m[1].partition("|")
            if key not in table or tail and tail not in JOSA:
                raise ValueError(f"글 {where} 에 모르는 자리표가 있습니다: {{{m[1]}}}. 쓸 수 있는 것: {', '.join(sorted(table))}")
            return str(table[key]) + (josa(str(table[key]), tail) if tail else "")
        return re.sub(r"\{([^{}]+)\}", one, text)

    def __call__(self, key: str, room: dict | None = None) -> str:
        table = dict(self.base)
        if room:
            table.update({r: self.d["names"].get(u, u) for r, u in room["units"].items() if isinstance(u, str)}, number=self.d["rooms"].index(room) + 1)
            table.update({k: v for k, v in room.items() if isinstance(v, int)})
            if room.get("limit"):
                table["seconds"] = room["limit"] // 12
            table.update({k: self.fill(v, table, f"{room['id']}.{k}") for k, v in room["text"].items()})
        return self.fill(self.d["text"][key], table, key)


def briefing(d: dict, say: Say) -> str:
    who, body = 'Briefing("All players"){\n', [f'\tShow Portrait("{d["runner"]}", 0);\n']
    for i, line in enumerate(d["text"]["briefing"]):
        line = say.fill(line, say.base, f"briefing[{i}]")
        ms = 3000 + 90 * len(line)           # 글자 수만큼 읽을 시간을 준다
        body.append(f'\tText Message("{rules.esc(line)}", {ms});\n\tWait({ms + 500});\n')
    goal = re.sub("[\2-\7]", "", say("objectives"))      # 브리핑에서는 같은 코드가 다른 색이다
    return rules.SEP.join([f'{who}\tMission Objectives("{rules.esc(goal)}");\n}}', who + "".join(body) + "}"])


# --- 자리 ---

def locations(d: dict) -> dict[str, tuple]:
    out = {}

    def put(name, at, b):
        out[name] = (at[0] + b[0], at[1] + b[1], b[2], b[3])
    lobby = d["lobby"]
    for k, size in (("start", 6), ("lives", 3), ("one", 3), ("coin", 3)):
        put(f"lobby {k}", lobby["at"], box(lobby[k], size))
    put("goal", d["goal"]["at"], box(d["goal"]["spot"], 4))
    for n, m in enumerate(d["rooms"], 1):
        K = KINDS[m["kind"]]
        put(f"r{n} back", m["at"], box(m["back"], 4, 3))
        if n > 1:
            put(f"r{n} entry", m["at"], box(m["entry"], 4, 3))
            put(f"r{n} gate", m["at"], box(m["gate"], 4))
        for b, p in enumerate(m.get("doors", []), 1):
            put(f"r{n} door{b}", m["at"], box(p, 2))
        if "arena" not in m:
            for k, b in K.boxes(m).items():
                put(f"r{n} {k}", m["at"], b)
            continue
        (aw, ah) = m["arena"]["size"]
        for b, o in enumerate(m["booths"], 1):
            flip = o[2] if len(o) > 2 else ""
            for k, (x, y, w, h) in {"arena": (0, 0, aw, ah), **K.boxes(m["arena"])}.items():
                put(f"r{n}b{b} {k}", o, (aw - x - w if "x" in flip else x, ah - y - h if "y" in flip else y, w, h))
    w, h = d["map"]["size"]
    return {k: (max(0, x), max(0, y), min(w, x + a) - max(0, x), min(h, y + b) - max(0, y)) for k, (x, y, a, b) in out.items()}


def halls(d: dict) -> list[tuple]:
    """건물이 서는 곳 (유닛, 왼쪽 위 x, y, 너비, 높이). 생산 건물은 트리거가 짓지만 땅은 미리 본다."""
    out = []
    if "store" in d:
        ox, oy = d["store"]["at"]
        out += [(u, int(ox + p[0]), int(oy + p[1]), *FOOT[u]) for u, p in zip(store_units(d), d["store"]["build"])]
    where = locations(d)
    for n, m in enumerate(d["rooms"], 1):
        if m["kind"] == "order":
            for b in range(1, len(m["booths"]) + 1):
                x, y = map(int, where[f"r{n}b{b} post"][:2])
                out.append((m["units"]["maker"], x, y, 4, 3))
                if MAKERS[m["units"]["maker"]][3]:
                    flip = "x" in "".join(map(str, m["booths"][b - 1][2:]))
                    out.append(("Protoss Pylon", x + 5 if flip else x - 3, y, 2, 2))
    return out


def fixed_units(d: dict) -> list[tuple]:
    """미리 놓는 것: (유닛, 픽셀 x, y, 주인, 무적). 좌표는 가운데다."""
    out, where = [], locations(d)

    def mid(name, key, owner=12):
        x, y, a, b = where[key]
        out.append((name, int((x + a / 2) * 32), int((y + b / 2) * 32), owner, True))
    for k in ("lives", "one", "coin"):
        mid(PADS[k], f"lobby {k}")
    mid(PADS["goal"], "goal")
    for key in where:
        tail = key.split(" ")[-1]
        if tail == "finish":                 # 발판은 건물이라 그 위에서 시즈하면 탱크가 죽을 수 있다(OpenBW). 물건을 둔다
            mid(d["mark"], key)
        elif tail.startswith(("door", "bay", "pad")):
            mid(PADS["door" if tail.startswith("door") else "spot"], key)
        elif tail == "gate":                 # 열 때 트리거로 부순다. P12 것은 게임이 안 부술 수 있어(OpenBW) P8 것으로 둔다
            mid(d["gate"], key, 8)
    makers = {m["units"]["maker"] for m in d["rooms"] if m["kind"] == "order"}
    for u, x, y, w, h in halls(d):
        if u not in makers:                  # 사람마다 하나씩 같은 자리에 겹쳐 둔다. 없는 사람의 것은 게임이 안 만든다
            out += [(u, x * 32 + w * 16, y * 32 + h * 16, p, True) for p in range(1, d["players"] + 1)]
    return out


def check_extra(extra: dict, taken, w: int, h: int) -> None:
    if set(extra) - {"locations", "units"}:
        raise ValueError("얹는 자리 파일에는 locations 와 units 만 적습니다")
    for loc in extra.get("locations", []):
        if loc["name"] in taken or not (0 <= loc["x"] and 0 <= loc["y"] and loc["w"] > 0 and loc["h"] > 0 and loc["x"] + loc["w"] <= w and loc["y"] + loc["h"] <= h):
            raise ValueError(f"로케이션 {loc['name']} 이 이미 있거나 맵 밖입니다")
    for u in extra.get("units", []):
        if not (0 <= u["x"] < w and 0 <= u["y"] < h):
            raise ValueError(f"유닛 {u['unit']} 이 맵 밖입니다")


# --- 만들기 ---

def buttons(cli, d: dict, stats: dict) -> None:
    """모두 닫고, 방에서 쓰는 것만 연다."""
    people, on = ",".join(str(p) for p in range(1, d["players"] + 1)), {}
    for m in d["rooms"]:
        if m["kind"] == "siege":
            on[5] = []
        if "energy" in m:
            on[1] = ["--default-costs", "off", "--minerals", "0", "--gas", "0", "--energy", str(m["energy"])]
    for t in range(44):
        who = people if t in on else "none"
        cli.edit("tech", "set", cli.path, str(t), *on.get(t, []), "--available", who, "--researched", who, "--uses-default", "none")
    for u in range(61):
        cli.edit("upgrade", "set", cli.path, str(u), "--start-level", "0", "--max-level", "0")
    can = {stats[t]["id"] for m in d["rooms"] if m["kind"] == "order" for t in m["units"]["types"]}
    for u in range(228):
        cli.edit("unitdef", "set", cli.path, str(u), "--buildable", people if u in can else "none", "--uses-default", "none")


def ground(draft: str, d: dict):
    """빈 맵에 땅을 그리고 잰다. (맵, 어긋난 것)."""
    (w, h), tileset, where = d["map"]["size"], d["map"]["tileset"], locations(d)
    cli = scmap.new_map(draft, w, h, tileset, terrain=terrain.SETS[tileset][1], melee=False)
    terrain.paint(cli, d)
    scmap.settle_tile_variants(cli, tileset, d["map"]["seed"])
    faults = terrain.check(cli, scmap, d, where, halls(d))
    if not faults:
        keep = [(x - 1, y - 1, a + 2, b + 2) for name, (x, y, a, b) in where.items() if not name.endswith(("arena", "air")) and " zone" not in name]
        keep += [b for name, b in where.items() for n, m in enumerate(d["rooms"], 1) if m["kind"] == "siege" and name.startswith(f"r{n}b") and name.endswith("arena")]
        terrain.decorate(cli, scmap, d, keep + [(x - 1, y - 1, a + 2, b + 2) for _u, x, y, a, b in halls(d)])
        faults = terrain.check(cli, scmap, d, where, halls(d))       # 장식이 길을 막지 않았는지 다시 잰다
    return cli, faults


def full_stats(d: dict, stats: dict, unit: str) -> dict:
    """그 유닛의 능력치 한 벌. 뽑는 유닛과 생산 건물은 공짜로, 누르자마자 나온다."""
    row = {k: stats[unit][k] for k in form.STAT}
    if any(m["kind"] == "order" and unit in (m["units"]["maker"], *m["units"]["types"]) for m in d["rooms"]):
        row.update(minerals=0, gas=0, build_time=1)      # 0 이면 체력이 10% 로 나온다(OpenBW)
    tank = next((k for k, v in SIEGED.items() if v == unit), unit)
    return {**row, **d["stats"].get(tank, {}), **d["stats"].get(unit, {})}


def reread(cli, d: dict, stats: dict, where: dict, fixed: list) -> list[str]:
    """저장한 맵을 다시 읽어 설계와 견준다."""
    bad = []
    for unit in sorted(cast(d)):
        rows = dict(re.findall(r"^\s*(\S[^:\n]*?)\s*: (.*)$", cli.run("unitdef", "get", cli.path, unit), re.M))
        if rows.get("표시 이름", "").rpartition(" [")[0] != d["names"][unit] or rows["기본값"] != "아니오":
            bad.append(f"names.{unit}: 설계는 {d['names'][unit]}, 맵은 {rows.get('표시 이름')}")
        want = full_stats(d, stats, unit)
        for key, label in form.STAT.items():
            have = int(re.match(r"\d+", rows[label.split("(")[0]])[0])
            if have != want[key]:
                bad.append(f"stats.{unit}.{key}: 설계는 {want[key]}, 맵은 {have}")
    put = [(u["type_name"], u["x"], u["y"], u["owner"]) for u in cli.units()]
    bad += [f"미리 놓은 유닛이 다릅니다: {n} ({x}, {y}) P{o}" for n, x, y, o, _s in fixed if (n, x, y, o) not in put]
    seen = {n.strip(): tuple(map(int, b)) for *b, n in re.findall(r"\((\d+), (\d+)\) - \((\d+), (\d+)\)\s+\S+\s+(.+)", cli.run("location", "list", cli.path))}
    bad += [f"로케이션이 다릅니다: {n} {seen.get(n)}" for n, (x, y, a, b) in where.items() if seen.get(n) != tuple(int(v * 32) for v in (x, y, x + a, y + b))]
    return bad


def build(out: str, d: dict, stats: dict, extra_triggers: str = "", extra_objects: dict | None = None, draft_only: bool = False) -> list[str]:
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    say, more, (w, h), n = Say(d), extra_objects or {}, d["map"]["size"], d["players"]
    where, fixed = locations(d), fixed_units(d)
    check_extra(more, where, w, h)
    if len(where) + len(more.get("locations", [])) > 254:
        raise Refused({"자리": [f"rooms: 로케이션이 {len(where)}개입니다(254개까지). doors 와 booths 를 줄이세요"]})
    logic = rules.Rules(d, say).build(extra_triggers)
    # CLI 가 파일 이름으로 임시 자리를 잡아, 나란히 돌린 실행끼리 부딪치지 않게 폴더 이름을 파일 이름으로 쓴다
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(out))) as tmp:
        draft = os.path.join(tmp, os.path.basename(tmp) + ".scx")
        cli, faults = ground(draft, d)
        if faults and not draft_only:
            raise Refused({"지형": faults})
        cli.set_map_name(("[쓰지 마세요] " if draft_only else "") + d["title"], d["description"].replace("\n", "\r\n"))
        scmap.setup_usemap_players(cli, n, [8], "terran", "zerg")
        for i, name in enumerate(d["text"]["forces"][:2], 1):
            cli.edit("force", "set", draft, str(i), "--name", name)
        # 로케이션과 유닛은 한 번에 붙인다. 하나씩 놓으면 그때마다 맵을 열고 저장해 몇십 초가 더 든다
        x, y, a, b = where["lobby start"]
        starts = [("Start Location", int((x + a / 2) * 32), int((y + b / 2) * 32), p, False) for p in [*range(1, n + 1), 8]]
        lines = [f"unit {x} {y} {stats[name]['id']} {owner - 1} 100 100 100 0 0 {16 if safe else 0} -1 nydus" for name, x, y, owner, safe in starts + fixed]
        lines += [f"location {int(x * 32)} {int(y * 32)} {int((x + a) * 32)} {int((y + b) * 32)} 0 {name}" for name, (x, y, a, b) in where.items()]
        paste = os.path.join(tmp, "all.objects")
        with open(paste, "w", encoding="utf-8") as f:
            f.write(f"splash-objects 1\n{w} {h}\n" + "\n".join(lines) + "\n")
        cli.edit("object", "paste", draft, "0", "0", paste, "--install", cli.install)
        numbers = {l.split("  ")[-1].strip(): l.split()[0] for l in cli.run("location", "list", draft).splitlines() if l.strip()[:1].isdigit()}
        for name in where:
            if name.endswith(" air"):
                cli.edit("location", "elevation", draft, numbers[name], "저공,중공,고공")
        for unit in sorted(cast(d)):
            args = [v for k, x in full_stats(d, stats, unit).items() for v in ("--" + k.replace("_", "-"), str(x))]
            cli.edit("unitdef", "set", draft, unit, "--default", "off", *args, "--name", d["names"][unit])
        cli.edit("unitdef", "sync-weapons", draft, cli.install)
        # preset 의 자리는 0부터, 트리거의 번호는 1부터다. 트리거의 M 은 자리 M-1 을 읽는다
        cli.edit("preset", "set", draft, str(rules.FULL - 1), "--energy", "100")
        buttons(cli, d, stats)
        for loc in more.get("locations", []):
            cli.edit("location", "add", draft, *(str(v * 32) for v in (loc["x"], loc["y"], loc["x"] + loc["w"], loc["y"] + loc["h"])), "--name", loc["name"])
        for u in more.get("units", []):
            cli.place(u["unit"], u["x"], u["y"], owner=u["owner"])
        scmap.reveal_for_all(cli, n, spacing=16)     # 남이 하는 시험을 구경하는 것도 재미다
        cli.apply_triggers(logic)
        cli.apply_briefing(briefing(d, say))
        fix_names.apply(draft)
        if not cli.roundtrip():
            raise CliError("다시 저장했더니 CHK 가 달라졌습니다")
        wrong = reread(cli, d, stats, where, fixed)
        if wrong:
            raise CliError("저장한 맵이 설계와 다릅니다:\n  - " + "\n  - ".join(wrong[:20]))
        try:
            for line in spawn_spots.nudge(draft):
                print("자리를 옮겼습니다:", line)
        except CliError as e:
            if not draft_only:
                raise
            print(e)                         # 눈으로 보고 고치려고 남기는 맵이다
        os.replace(draft, out)
    return faults


# --- 명령줄 ---

def guide() -> str:
    return "\n".join(["설계 파일이 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다.", "NOTES.md 의 '새 맵을 설계하는 순서' 를 따라 JSON 하나를 쓰고 --design 으로 주세요.", "", "정할 것(자세한 꼴은 --fields):"]
                     + [f"  {k:12s} {v[2]}" for k, v in form.TOP.items()] + ["", "방 종류는 --kinds, 바닥은 --tilesets, 유닛은 --units 로 봅니다."])


def show_kinds() -> str:
    out = []
    for k, K in KINDS.items():
        outer, inner = form.own(k)
        out += [f"{k}: {K.__doc__}", "    역할  " + ("; ".join(f"{r}: {why}" for r, (_, why) in K.ROLES.items()) or "없음"),
                "    칸    " + ", ".join([*outer, *("arena." + x for x in inner)]), f"    어려움을 고치는 칸: {skill.KNOB[k][0]}"]
    return "\n".join(out)


def tilesets() -> str:
    out = []
    for n, (name, void, floor, soft) in terrain.SETS.items():
        out += [f"{n} {name}: 바탕 {void}(못 걷는다), 땅 {floor}"] + [f"    {k:14s} {look}{'' if ok else ', 건물 못 지음'}" for k, (ok, look) in soft.items()]
    return "\n".join(out)


def show_units(kind: str) -> str:
    if kind not in KINDS:
        raise ValueError(f"모르는 종류 {kind}. {', '.join(KINDS)}")
    stats, out = unit_stats(), [f"{kind}: {KINDS[kind].__doc__}", "    (속도 픽셀/프레임, 사거리 타일, 간격 프레임. 체력과 방패는 stats 로 바꾸고 나머지는 못 바꾼다)"]
    for role, (want, why) in KINDS[kind].ROLES.items():
        out.append(f"  {role}: {why}")
        if want == "types":
            out += [f"    {k}: {', '.join(f'{t}({kinds.KEYS[t]})' for t in v[0])}" for k, v in MAKERS.items()]
            continue
        for name, r in stats.items():
            if not fits("ground" if want == "mover" else want, name, stats):
                dmg, reach, cool, _k = skill.gun(name, stats, want == "gunner")
                out.append(f"    {name:36s} 체력 {r['hp']}+{r['shields']} 속도 {pace(name, stats):.1f} 피해 {dmg} 사거리 {reach / 32:.0f} 간격 {cool} 그림 {r['flingy']}{' 기계' if r['mechanical'] else ''}")
    return "\n".join(out)


def judge(d: dict, stats: dict, args, me: str = "") -> dict:
    """맵을 만들기 전에 볼 수 있는 것을 모두 본다."""
    groups = {"구성": shape(d, stats), "닮음": [], "난이도": [], "지형": []}
    folder = os.path.join(HERE, "examples")
    for path in [os.path.join(folder, f) for f in sorted(os.listdir(folder)) if f.endswith(".json")] + list(args.unlike):
        if os.path.realpath(path) != os.path.realpath(me):
            other = load(path)
            if "rooms" in other:
                groups["닮음"] += likeness.judge(d, other, os.path.basename(path))
    if not groups["구성"]:
        rules.Rules(d, Say(d)).build()
        table = skill.measure(d, stats, args.tries, args.games)
        print(skill.report(d, table), flush=True)
        groups["난이도"] = skill.judge(d, table)
    return groups


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일(JSON)")
    ap.add_argument("--fields", action="store_true")
    ap.add_argument("--kinds", action="store_true")
    ap.add_argument("--tilesets", action="store_true")
    ap.add_argument("--units", metavar="종류")
    ap.add_argument("--check", action="store_true", help="맵을 남기지 않고 재기만 한다")
    ap.add_argument("--draft", action="store_true", help="떨어져도 눈으로 볼 맵을 <이름>-draft.scx 로 남긴다")
    ap.add_argument("--unlike", action="append", default=[], metavar="설계.json", help="앞서 만든 설계. 이것과도 닮지 않았는지 본다")
    ap.add_argument("--tries", type=int, default=160, help="칸 하나를 되풀이해 볼 수")
    ap.add_argument("--games", type=int, default=200, help="한 판을 되풀이해 볼 수")
    ap.add_argument("--extra-triggers", help="레시피 트리거에 얹을 트리거 글")
    ap.add_argument("--extra-objects", help="더 놓을 로케이션·유닛 (JSON)")
    args = ap.parse_args(argv)
    try:
        for on, show in ((args.fields, form.table), (args.kinds, show_kinds), (args.tilesets, tilesets), (args.units, lambda: show_units(args.units))):
            if on:
                print(show())
                return 0
        if not args.design:
            print(guide(), file=sys.stderr)
            return 2
        d, stats = load(args.design), unit_stats()
        faults = form.check(d)
        if faults:
            raise Refused({"형식": faults})
        groups = judge(d, stats, args, args.design)
        shown = args.out[:-4] + "-draft.scx" if args.draft and args.out else ""
        if shown and os.path.exists(shown):  # 옛 그림을 새것으로 알고 보지 않게
            os.unlink(shown)
        if args.check or args.draft or any(groups.values()):
            with tempfile.TemporaryDirectory() as tmp:
                if not groups["구성"]:
                    groups["지형"] = ground(os.path.join(tmp, "survey.scx"), d)[1]
        extra = open(args.extra_triggers, encoding="utf-8").read() if args.extra_triggers else ""
        more = load(args.extra_objects) if args.extra_objects else None
        if any(groups.values()):
            if shown and not groups["구성"]:
                build(shown, d, stats, extra, more, draft_only=True)
                print(f"검사에 떨어졌습니다. 눈으로만 볼 맵: {shown}")
            raise Refused(groups)
        if args.check or not args.out:
            print("모두 통과했습니다")
            return 0
        build(args.out, d, stats, extra, more)
        print(f"만들었습니다: {args.out}")
    except (ValueError, KeyError, OSError, CliError) as e:
        print(f"실패: {type(e).__name__ + ' ' if isinstance(e, KeyError) else ''}{e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
