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
import unit_facts  # noqa: E402
from kinds import KINDS, MAKERS, MINE, SIEGED, WIDE, box, several  # noqa: E402
from scmap import CliError  # noqa: E402
from skill import UNITS, pace  # noqa: E402

PAD_WHAT = {"door": "칸 문", "spot": "서야 하는 자리", "goal": "도착하는 곳"}
BEACONS = ("Terran Beacon", "Protoss Beacon", "Zerg Beacon", "Terran Flag Beacon", "Protoss Flag Beacon", "Zerg Flag Beacon")
JOSA = {"을": ("을", "를"), "를": ("을", "를"), "이": ("이", "가"), "가": ("이", "가"), "은": ("은", "는"), "는": ("은", "는"), "과": ("과", "와"), "와": ("과", "와"), "으로": ("으로", "로"), "로": ("으로", "로")}
_STATS = None
SEATS = 7                                    # 사람 자리. 여덟 가운데 8번만 방해하는 컴퓨터가 쓴다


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
        d = json.load(f, object_pairs_hook=once)
    if isinstance(d, dict):
        d.setdefault("players", SEATS)
    for m in d.get("rooms", []) if isinstance(d, dict) else []:
        if isinstance(m, dict) and isinstance(m.get("mix"), dict) and "count" not in m:
            m["count"] = sum(v for v in m["mix"].values() if isinstance(v, int))
    return d


# --- 유닛 ---

# 게임이 만들어 주기는 하지만 혼자서는 유닛 노릇을 못 하는 것
ODD = {"Map Revealer": "화면에 안 보이는 것입니다", "Spider Mine": "mine 방이 스스로 놓는 것입니다. 마인을 피하는 방은 mine 으로 하세요"}


def fits(want: str, name: str, stats: dict) -> str | None:
    """이 역할에 못 쓰면 까닭. 게임이 막는 것과 그 역할이 안 되는 것만 거절한다. 힘이 모자란지는 난이도를 재서 본다."""
    r = stats.get(name)
    if r is None:
        return "그런 유닛이 없습니다"
    if want == "maker":
        return None if name in MAKERS else f"트리거로 놓아 바로 뽑을 수 있는 건물은 {', '.join(MAKERS)} 입니다"
    if want == "tank":
        return None if name in SIEGED else f"시즈할 수 있는 유닛은 {', '.join(SIEGED)} 뿐입니다"
    no = unit_facts.limits(name) or [v for k, v in ODD.items() if k == name]
    if no:
        return no[0].rstrip(".")
    still, flies = unit_facts.building(name), r["flyer"]
    moves = not still and pace(name, stats) > 0
    if want in ("prey", "fighters") and still and r["flags"] & 0x80000:
        return "파일런이 있어야 켜지는 건물이라 시험장에서는 안 움직이고 안 쏩니다"
    if want == "prey":
        return "때릴 수 없는 물건입니다" if r["invincible"] or not r["hp"] or 128 <= r["id"] <= 129 or 215 <= r["id"] <= 227 else None
    if want == "fighters":
        return None if moves or still else "제자리에서 움직이지 않습니다"
    if not moves:
        return "움직이는 유닛이 아닙니다"
    if want in ("hero", "heroes"):
        return None
    if r["permanent_cloak"] and want in ("flyer", "pacer", "mover"):
        return "투명해서 안 보입니다"
    if want in ("flyer", "flyers"):
        return None if flies and pace(name, stats) > .5 else "나는 유닛이어야 합니다"
    if want == "pacer":
        return None if pace(name, stats) > .5 else "너무 느립니다"
    if want == "gunner":
        dmg, reach, _c, _k = skill.gun(name, stats, True)
        return None if dmg and reach >= 128 and not flies else "공중을 쏘는 사거리 4 이상의 지상 유닛이어야 합니다"
    if flies:
        return "지상 유닛이어야 합니다"
    dmg, reach, _c, _k = skill.gun(name, stats)
    if want == "shooter":
        return None if dmg and reach >= 32 and not r["splash_outer"] and name not in unit_facts.AMMO else "멀리서 쏘고 옆으로 안 튀는 유닛이어야 합니다"
    return None


def eye(d: dict) -> str | None:
    """숨은 적이 나오는 방에서 사람에게 주는 탐지 유닛. 설계가 안 쓰는 것으로 고른다."""
    if not any(kinds.hidden(m) for m in d["rooms"]):
        return None
    used = {d["runner"]} | {u for m in d["rooms"] for us in m["units"].values() for u in several(us)}
    return next(u for u in ("Protoss Observer", "Terran Science Vessel", "Magellan (Science Vessel)", "Zerg Overlord", "Yggdrasill (Overlord)") if u not in used)


def store_units(d: dict) -> list[str]:
    """사람마다 미리 가져야 하는 건물. 종류마다 하나."""
    out = []
    for m in d["rooms"]:
        if m["kind"] == "order" and m["units"]["maker"] in MAKERS:
            makes, supply, *_ = MAKERS[m["units"]["maker"]]
            for need in [supply] + [n for t in several(m["units"]["types"]) for n in makes.get(t, [])]:
                if need not in out:
                    out.append(need)
    return out


def cast(d: dict) -> dict[str, str]:
    """맵에 나오는 유닛 → 어디에 쓰나."""
    out = {d["runner"]: "runner", d["gate"]: "gate", d["mark"]: "mark", **{d["pads"][k]: v for k, v in PAD_WHAT.items() if k != "spot" or any(m["kind"] in ("bays", "sync") for m in d["rooms"])}}
    out.update({m["pad"]: f"modes[{m['id']}] 의 발판" for m in d["modes"] if "pad" in m})
    if not any(m["kind"] in ("bays", "mine", "sync", "siege") for m in d["rooms"]):
        out.pop(d["mark"])
    for u in store_units(d):
        out[u] = "store 의 건물"
    for m in d["rooms"]:
        if kinds.hidden(m):
            out[eye(d)] = f"rooms[{m['id']}] 의 탐지 유닛(숨은 적을 보라고 레시피가 준다)"
        if m["kind"] == "order" and m["units"]["maker"] in kinds.NESTS:
            out.update({u: f"rooms[{m['id']}] 의 둥지" for u in ("Zerg Larva", "Zerg Egg")})
        if m["kind"] == "mine":
            out[MINE] = f"rooms[{m['id']}] 의 마인"
        for r, us in m["units"].items():
            for u in several(us):
                out[u] = f"rooms[{m['id']}] 의 {r}"
                if u in SIEGED:
                    out[SIEGED[u]] = f"rooms[{m['id']}] 의 {r}(시즈)"
    return out


# --- 설계가 말이 되나 ---

def shape(d: dict, stats: dict, notes: list | None = None) -> list[str]:
    """놀 수 없게 되는 것만 돌려준다. 취향은 notes 에 적어 알려 주기만 한다."""
    bad, n, notes = [], d["players"], notes if notes is not None else []
    (w, h), rooms, bend = d["map"]["size"], d["rooms"], d.get("bend", {})
    if not 1 <= n <= 7:
        bad.append("players: 1~7 명입니다. 8번 자리는 방해하는 컴퓨터가 씁니다")
    if n < SEATS and "seats" not in bend:
        bad.append(f"players: {n}명이면 {SEATS - n}자리가 빕니다. {SEATS} 로 하거나, 꼭 적어야 하면 까닭을 bend.seats 에 적으세요")
    for m in (m for m in d["rooms"] if m["kind"] == "raid"):
        many = [sum(f[2] for w in m["waves"] for f in kinds.squad({**d, "headcount": True}, m, w, k)) for k in (1, n)]
        notes.append(f"rooms[{m['id']}]: 인원 보정 " + (f"켬. 나오는 적이 혼자면 {many[0]}마리, {n}명이면 {many[1]}마리입니다" if d.get("headcount", True) else f"끔. 몇 명이 하든 {many[1]}마리가 나옵니다"))
    if w not in terrain.SIZES or h not in terrain.SIZES or d["map"]["tileset"] not in terrain.SETS:
        return bad + [f"map: 크기는 가로세로 {terrain.SIZES}, 타일셋은 {sorted(terrain.SETS)} 가운데 고르세요"]
    t = d["map"]["tileset"]
    soft, flat = terrain.SETS[t][3], set(scmap.group_terrain_name(t).values()) - {terrain.SETS[t][1]}
    for where, a in [("map", d["map"])] + list(terrain.places(d)):
        bad += [f"{where}.ground: {g} 은 이 타일셋에 없습니다. {', '.join(soft)} 가운데 고르세요" for g, _ in a.get("ground", []) if g not in soft]
        if where != "map" and (a["at"][0] < 0 or a["at"][1] < 0 or a["at"][0] + a["size"][0] > w or a["at"][1] + a["size"][1] > h):
            bad.append(f"{where}: 상자가 맵 밖으로 나갑니다. at 이나 booths 를 옮기세요")
        for s in terrain.squares(a) if where != "map" else []:
            bad += [f"{where}.land: {s} 의 바닥 {g} 은 이 타일셋에 없습니다. {', '.join(sorted(flat))} 가운데 고르세요" for g in (s[5:] or [d["map"].get("floor")]) if g not in flat]
            if d["map"].get("walls") and ((a["at"][0] + s[1]) % 2 or s[3] % 2 or s[3] < 4 or s[4] < 3):
                bad.append(f"{where}.land: {s} 의 왼쪽 끝(맵 좌표)과 너비는 짝수, 크기는 4x3 이상이어야 벽 그림이 이어집니다")
    if any(terrain.squares(a) for _n, a in terrain.places(d)):
        bad += [f"map.{k}: 네모 땅(#)을 쓰면 꼭 적습니다" for k in ("floor", "walls") if k not in d["map"]]
        if d["map"].get("dark") and any(s[0] not in "-#" for _n, a in terrain.places(d) for s in a["land"]):
            bad.append("map.dark: 붓으로 그린 땅이 섞여 있으면 땅끝이 잘립니다. false 로 하거나 네모 땅만 쓰세요")
        if d["map"].get("walls") and t not in terrain.WALLS:
            bad.append(f"map.walls: 타일셋 {t} 에는 벽으로 쓸 건물 지형이 없습니다. false 로 하거나 {sorted(terrain.WALLS)} 가운데 고르세요")
    if d["sight"] == "all" and "sight" not in bend:
        bad.append("sight: 안 가 본 곳은 가리는 것이 기본입니다. 정말 다 보여야 하면 까닭을 bend.sight 에 적으세요. 구경이 목적이면 room 으로 됩니다")
    if not 2 <= len(d["choices"]) <= 3:
        notes.append("choices: 고민을 2~3개 적으면 방을 고르기 쉽습니다")
    ks = [m["kind"] for m in rooms]
    alike = [f"{a['id']}, {b['id']}" for i, a in enumerate(rooms) for b in rooms[:i] if a["kind"] == b["kind"] and a["units"] == b["units"] and likeness.numbers(a) == likeness.numbers(b)]
    if alike:
        notes.append(f"rooms: 유닛과 수가 모두 같은 방이 있습니다({'; '.join(alike)}). 일부러가 아니면 하나를 바꾸세요")
    if len(rooms) > 3 and len(set(ks)) < 3:
        notes.append(f"rooms 의 kind: {len(rooms)}방에 {len(set(ks))}가지입니다. 한 가지만 파는 맵이 아니면 종류를 섞으세요")
    ids = [m["id"] for m in rooms]
    if len(set(ids)) != len(ids) or set(ids) & {"lobby", "goal", "store"} or any("#" in i for i in ids):
        bad.append("rooms 의 id: 서로 달라야 하고 lobby, goal, store 와 # 은 쓸 수 없습니다")
    if len({m["id"] for m in d["modes"]}) < len(d["modes"]):
        bad.append("modes 의 id: 서로 달라야 합니다")
    beacons = [d["pads"][k] for k in PAD_WHAT] + [m["pad"] for m in d["modes"] if "pad" in m]
    if set(beacons) - set(BEACONS):
        bad.append(f"pads, modes 의 pad: {', '.join(BEACONS)} 가운데 고르세요")
    if len(set(beacons)) < len(beacons):
        bad.append("pads, modes 의 pad: 쓰임마다 다른 비콘으로 하세요. 이름이 종류마다 하나뿐입니다")
    # 유닛
    if fits("ground", d["runner"], stats):
        bad.append(f"runner: {d['runner']}. {fits('ground', d['runner'], stats)}")
    elif unit_facts.STRAY[0] in d["runner"]:
        bad.append(f"runner: {d['runner']} 은 저 혼자 돌아다녀 발판을 밟습니다. 다른 유닛으로 하세요")
    elif pace(d["runner"], stats) < 2.5:
        notes.append(f"runner: {d['runner']} 은 느립니다({pace(d['runner'], stats):.1f}픽셀/프레임). 문까지 걷는 데 오래 걸립니다")
    elif kinds.cloaked(d["runner"]):
        notes.append(f"runner: {d['runner']} 은 늘 숨어 있어 남의 말이 안 보입니다")
    if d["runner"] in UNITS["workers"] and {"bays", "mine", "sync"} & set(ks):
        bad.append(f"runner: {d['runner']} 은 일꾼이라 표시로 쓰는 물건을 집어 들고 다닙니다. 다른 유닛으로 하세요")
    if d.get("swift") and d["runner"] not in unit_facts.FASTER:
        bad.append(f"swift: {d['runner']} 에는 이동 속도 업그레이드가 없습니다. {', '.join(u for u in unit_facts.FASTER if not stats[u]['flyer'])} 만 됩니다")
    if "mine" in ks and d["runner"] in kinds.HOVER:
        bad.append(f"runner: {d['runner']} 은 떠서 다녀 마인이 안 달려듭니다. mine 방에서 가만히 서 있어도 됩니다. 다른 유닛으로 하거나 mine 방을 빼세요")
    elif "mine" in ks and not fits("ground", d["runner"], stats):
        last = skill.dodge(d, stats)
        if last < 5:
            notes.append(f"runner: mine 방에서 {d['runner']} 로는 마인을 달고 {last:.0f}초쯤 버팁니다(OpenBW 규칙으로 어림). 마인은 9프레임마다 따라붙습니다. 저글링에 swift 를 켜면 오래 버팁니다")
    if d["gate"] not in stats or not unit_facts.building(d["gate"]) or unit_facts.limits(d["gate"], "placed"):
        bad.append("gate: 건물이어야 합니다. Terran Machine Shop, Protoss Pylon, Zerg Spore Colony 처럼 작은 것이 어울립니다")
    elif stats[d["gate"]]["place_w"] > 4 or stats[d["gate"]]["place_h"] > 3:
        bad.append(f"gate: {d['gate']} 은 {stats[d['gate']]['place_w']}x{stats[d['gate']]['place_h']}타일이라 문 앞뒤의 자리까지 덮습니다. 4x3 까지로 하세요")
    elif unit_facts.gun(d["gate"]) and not stats[d["gate"]]["flags"] & 0x80000:
        notes.append(f"gate: {d['gate']} 은 쏘는 건물입니다. 말은 무적이지만 적이 나오는 방에서는 가까운 시험장의 유닛을 쏠 수 있습니다")
    if d["mark"] not in UNITS["marks"]:
        bad.append(f"mark: {', '.join(UNITS['marks'])} 가운데 고르세요. 겹쳐도 생기고 길을 안 막는 것이어야 합니다")
    for m in rooms:
        where, seen, before = f"rooms[{m['id']}]", [], len(bad)
        for r, (want, why) in KINDS[m["kind"]].ROLES.items():
            for u in several(m["units"].get(r, [])):
                if want != "types":
                    no = fits(want if want != "mover" else "ground", u, stats)
                    if no:
                        bad.append(f"{where}.units.{r}: {u}. {no}. {why}")
                if u in seen or u in (d["runner"], d["gate"], d["mark"]):
                    bad.append(f"{where}.units.{r}: {u} 은 이 방의 다른 역할이나 runner 와 겹칩니다. 지울 때 함께 지워집니다")
                seen.append(u)
                if want not in ("maker", "types", "tank") and len(bad) == before and want != "mover":
                    what = unit_facts.rough(u) if want in ("hero", "heroes", "fighters") else None
                    if what:
                        notes.append(f"{where}.units.{r}: {u} 은 {what}. 난이도 모의가 힘을 잘 못 잽니다. 게임에서 확인하세요")
        if kinds.hidden(m) and len(bad) == before:
            notes.append(f"{where}: 숨은 적이 있어 들어간 사람에게 탐지 유닛({eye(d)})을 하나씩 줍니다")
        if len(bad) == before:               # 유닛이 맞아야 나머지를 잴 수 있다
            bad += [f"{where}: {x}" for x in kind_check(d, m, stats, notes)]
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
    for k, v in d["sounds"].items():
        if v not in UNITS["sounds"] and not has_sound(v):
            bad.append(f"sounds.{k}: {v} 가 설치본에 없습니다. {', '.join(UNITS['sounds'])} 가운데 고르거나 sound\\Terran\\Marine\\TMaDth00.wav 처럼 있는 경로를 적으세요")
    for m in d["modes"]:
        if not 1 <= m.get("lives", 1) <= 99 or not (m["clock"] == 0 or 60 <= m["clock"] <= 9000):
            bad.append(f"modes[{m['id']}]: lives 는 1~99, clock 은 0(없음)이나 60~9000 입니다")
    gifts = [(m["id"], m["reward"]) for m in rooms if "reward" in m]
    bad += [f"rooms[{i}].reward.lives: 목숨을 세는 방식이 없어 아무도 못 받습니다" for i, g in gifts if g.get("lives") and not any(m["fall"] in rules.COUNTED for m in d["modes"])]
    bad += [f"rooms[{i}].reward.clock: 시계가 있는 방식이 없어 아무도 못 받습니다" for i, g in gifts if g.get("clock") and not any(m["clock"] for m in d["modes"])]
    if "lobby" in d:
        spots = [("start", d["lobby"]["start"])] + [(m["id"], m["at"]) for m in d["modes"]]
        bad += [f"lobby: {a} 와 {b} 발판이 너무 가깝습니다. 4타일 넘게 띄우세요" for i, (a, p) in enumerate(spots) for b, q in spots[:i] if math.dist(p, q) < 4]
    say = Say(d)
    for k in (k for k in [*form.TEXTS, "reward"] if k in d["text"] and k != "forces"):
        for m in rooms if k != "reward" else [m for m in rooms if "reward" in m]:
            try:
                say(k, m)
                say.room("story", m)
            except ValueError as e:
                bad.append(str(e))
                break
    return bad


def mine_check(d: dict, m: dict, notes: list, stats: dict) -> list[str]:
    bad, a, where = [], m["arena"], f"rooms[{m['id']}]"
    near = lambda p, z: math.hypot(max(0, z[0] - p[0] - .5, p[0] + .5 - z[0] - z[2]), max(0, z[1] - p[1] - .5, p[1] + .5 - z[1] - z[3]))
    if any(math.dist(p, a["post"]) > WIDE for p in a["dens"]):
        bad.append(f"arena.dens: post 에서 {WIDE}타일 안에 두세요. 더 멀면 마인이 안 깨어나 피할 것이 없습니다")
    p, q = a["sides"]
    if p[0] < q[0] + q[2] and q[0] < p[0] + p[2] and p[1] < q[1] + q[3] and q[1] < p[1] + p[3]:
        bad.append("arena.sides: 두 쪽이 겹칩니다. 어디 서 있어도 맞습니다")
    for s, f in zip(a["sides"], a["flags"]):
        if near(f, s) > 3:
            bad.append("arena.flags: 저마다 제 쪽(sides) 안이나 바로 옆에 두세요. 어느 쪽인지 헷갈립니다")
        if min(s[2:]) < 4:
            notes.append(f"{where}.arena.sides: 한쪽이 {s[2]}x{s[3]}타일입니다. 마인을 달고 원을 그리며 돌려면 5타일 넘게 하세요")
    if "exit" in a and any(near(a["exit"], s) < .1 for s in a["sides"]):
        bad.append("arena.exit: sides 밖에 두세요. 피하다가 밟아 저절로 나갑니다")
    areas = [(o[0], o[1], *a["size"]) for o in m["booths"]]
    if any(max(p[0] - q[0] - q[2], q[0] - p[0] - p[2], p[1] - q[1] - q[3], q[1] - p[1] - p[3]) < 1 for i, p in enumerate(areas) for q in areas[:i]):
        notes.append(f"{where}.booths: 시험장 상자가 붙어 있습니다. 옆 줄의 마인은 {WIDE}타일 안을 알아챕니다. 땅끼리 4타일 넘게 떨어졌는지 보세요")
    sec = math.dist(*m["bar"]) * 32 / (pace(m["units"]["walker"], stats) * skill.FPS)
    if not 3 <= sec <= 40:
        notes.append(f"{where}.bar: 막대가 끝까지 가는 데 {sec:.0f}초입니다. 원본은 길이로 보아 20초 안팎입니다")
    return bad


def clash(k: str, m: dict, heroes: list, foes: list, stats: dict, notes: list) -> list[str]:
    """싸움이 되는 짝인가. 못 때리는 사이면 이길 수도 질 수도 없다."""
    bad, can = [], lambda a, b: bool(skill.gun(a, stats, stats[b]["flyer"])[0])
    for h in heroes:
        if not any(can(f, h) for f in foes):
            bad.append(f"units: 적 가운데 {h} 을 때릴 수 있는 것이 없습니다. 가만히 있어도 안 집니다. {'공중' if stats[h]['flyer'] else '땅'}을 때리는 적을 넣거나 hero 를 바꾸세요")
        if stats[h]["flyer"]:
            notes.append(f"rooms[{m['id']}].units.hero: {h} 은 날아서 시험장 밖으로 나갈 수 있습니다. 나가면 실패로 칩니다. 글에 적어 주세요")
    if m["win"] == "kill":
        for f in foes:
            if not any(can(h, f) for h in heroes):
                bad.append(f"units: {f} 을 때릴 수 있는 유닛이 없어 다 잡을 수 없습니다. {'공중' if stats[f]['flyer'] else '땅'}을 때리는 hero 로 하거나 win 을 hold 로 하세요")
            elif not all(can(h, f) for h in heroes):
                notes.append(f"rooms[{m['id']}]: {', '.join(h for h in heroes if not can(h, f))} 은 {f} 을 못 때립니다. 그 유닛을 받은 사람만 있으면 못 깹니다")
    elif all(f == kinds.LURKER or unit_facts.building(f) for f in foes):
        bad.append("units.foe: 모두 제자리에서만 때려, 멀리 서 있으면 저절로 버텨집니다. 쫓아오는 적을 섞거나 win 을 kill 로 하세요")
    return bad


def kind_check(d: dict, m: dict, stats: dict, notes: list) -> list[str]:
    """그 종류의 놀이가 되는 조건."""
    bad, k, u, a, n = [], m["kind"], m["units"], m.get("arena", {}), d["players"]
    spots = m.get("doors", []) + m.get("bays", [])
    if any(math.dist(p, q) < 3 for i, p in enumerate(spots) for q in spots[:i]) or any(math.dist(p, m["back"]) < 4 for p in spots):
        bad.append("doors, bays, back: 서로 3타일, back 에서는 4타일 넘게 띄우세요. 되돌려 보낸 말이 다시 문을 밟습니다")
    if "gate" in m and (math.dist(m["gate"], m["back"]) < 5 or math.dist(m["gate"], m["entry"]) < 5):
        bad.append("gate: entry 와 back 에서 5타일 넘게 띄우세요")
    if k in ("bays", "mine", "sync") and len(spots) < n:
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
        makes, types = MAKERS[u["maker"]][0], several(u["types"])
        if not 1 <= len(types) <= 4 or any(t not in makes for t in types):
            bad.append(f"units.types: {u['maker']} 이 만드는 {', '.join(makes)} 가운데 1~4종을 고르세요")
        if isinstance(m["mix"], dict) and (set(m["mix"]) != set(types) or not 2 <= m["count"] <= 20 or m["count"] != sum(m["mix"].values())):
            bad.append("mix: units.types 의 유닛마다 수를 적고 모두 2~20기로 하세요. count 는 빼도 됩니다")
        twins = [t for t in types if t in kinds.TWINS]
        if twins and (m["mix"] == "random" and len(twins) == len(types) and m.get("count", 2) % 2 or isinstance(m["mix"], dict) and any(m["mix"].get(t, 2) % 2 for t in twins)):
            bad.append(f"mix, count: {', '.join(twins)} 은 알 하나에서 둘이 나옵니다. 짝수로 하세요")
        if "count" not in m:
            bad.append("count: mix 가 random 이면 몇 기를 뽑을지 적으세요")
        if math.dist(a["pad"], a["board"]) < 9:
            bad.append("arena: pad 와 board 를 9타일 넘게 띄우세요. 뽑은 유닛이 전시 유닛 사이에 섞입니다")
    fly = k == "pick" and stats[u["target"]]["flyer"]
    if k == "pick":
        for p in (u["target"], u["decoy"]):
            if not skill.gun(u["hero"], stats, stats[p]["flyer"])[0]:
                bad.append(f"units: {u['hero']} 은 {p} 을 못 때립니다. {'공중' if stats[p]['flyer'] else '땅'}을 쏘는 유닛으로 하거나 다른 것을 세우세요")
            if unit_facts.building(p) and min((math.dist(x, y) for i, x in enumerate(a["marks"]) for y in a["marks"][:i]), default=9) < max(stats[p]["place_w"], stats[p]["place_h"]) + 1:
                bad.append(f"arena.marks: {p} 은 {stats[p]['place_w']}x{stats[p]['place_h']}타일 건물이라 서로 더 띄워야 다 섭니다")
    if k == "pick" and not bad and skill.hits(u["hero"], u["target"], d, stats, fly) > 6:
        bad.append(f"stats.{u['target']}: {u['hero']} 이 {skill.hits(u['hero'], u['target'], d, stats, fly)}대 때려야 잡습니다. 고르는 방인데 때리느라 시간이 다 갑니다. 6대 안에 죽게 하세요")
    if k == "pick":
        reach = skill.gun(u["hero"], stats, fly)[1] / 32
        if reach < 4:
            bad.append("units.hero: 사거리가 4 이상이어야 서서 고릅니다")
        for i, p in enumerate(a["marks"]):
            if not 2 <= math.dist(p, a["post"]) <= reach + 2.5 or any(math.dist(p, q) < 2 for q in a["marks"][:i]):
                bad.append(f"arena.marks[{i}]: post 에서 2~{reach + 2.5:.0f}타일, 서로 2타일 넘게 띄우세요")
    if k in ("kite", "raid"):
        foes, top = several(u["foe"]), max(f[0] for w in m["waves"] for f in w["foes"])
        if len(several(u["hero"])) > (1 if k == "kite" else 7) or len(foes) > (4 if k == "kite" else 6):
            bad.append("units: 적은 kite 4종, raid 6종까지, 내 유닛은 kite 1종, raid 7종까지입니다")
        if top != len(foes) or max(f[1] for w in m["waves"] for f in w["foes"]) > len(a["dens"]):
            bad.append("waves: foe 번호와 den 번호는 1부터 적은 수까지입니다. 적은 foe 는 모두 한 번은 나와야 합니다")
        bad += clash(k, m, several(u["hero"]), foes, stats, notes)
        ats = [w["at"] for w in m["waves"] if w["at"] != "clear"]
        if ats != sorted(ats) or ats and max(ats) >= m["limit"] > 0:
            bad.append("waves: at 은 앞에서부터 커지고 limit 보다 작아야 합니다")
        if m["win"] == "hold" and m["limit"] < 60:
            bad.append("limit: hold 면 버틸 시간입니다. 60바퀴(5초)는 넘기세요")
        if any(math.dist(p, a["post"]) < 6 for p in a["dens"]):
            bad.append("arena.dens: post 에서 6타일 넘게 띄우세요. 화면을 보기도 전에 맞습니다")
        if any(not kinds.squad({**d, "headcount": True}, m, w, 1) for w in m["waves"]):
            bad.append("waves: 혼자일 때 아무도 안 나오는 물결이 있습니다. 적어도 하나는 나오게 하세요")
        if sum(f[2] for w in m["waves"] for f in kinds.squad(d, m, w, n)) > 200:
            bad.append(f"waves: 한 방에 200마리까지입니다. {n}명일 때의 수로 셉니다")
    if k == "siege":
        if any(not 1 <= z <= len(a["zones"]) for g in m["waves"] for z in g):
            bad.append(f"waves: 칸 번호는 1~{len(a['zones'])} 입니다")
        elif {z for g in m["waves"] for z in g} != set(range(1, len(a["zones"]) + 1)):
            bad.append("waves: 한 번도 안 터지는 칸이 있습니다. 거기 서 있으면 끝입니다")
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
        foes = several(u["foe"])
        if ghost and not any(stats[f]["mechanical"] for f in foes):
            bad.append("units.foe: 기계가 하나도 없어 락다운이 안 듣습니다. 버튼이 쓸모없어집니다")
        if any(skill.hits(u["hero"], f, d, stats, True) > 20 for f in foes):
            bad.append("stats: foe 는 20대 안에 죽게 hp, shields 를 낮추세요")
        if {f for f, _ in m["line"]} != set(range(1, len(foes) + 1)) or {p for _, p in m["line"]} != set(range(1, len(a["paths"]) + 1)) or len(foes) > 4:
            bad.append("line: foe 와 paths 를 모두 한 번은 쓰고, 없는 번호는 쓰지 마세요. foe 는 4종까지입니다")
        if any(math.dist(p[-1], a["post"]) > 12 or math.dist(p[0], a["post"]) < 8 for p in a["paths"]):
            bad.append("arena.paths: 첫 점은 post 에서 8타일 넘게, 마지막 점은 12타일 안에 두세요")
    if k == "mine":
        bad += mine_check(d, m, notes, stats)
    if k == "gun" and ("walker" in u) != ("walk" in a):
        bad.append("walker, walk: 둘을 함께 적거나 함께 빼세요")
    if k == "gun" and "walker" not in u:
        notes.append(f"rooms[{m['id']}]: 시계 유닛(walker, walk)이 없습니다. 원본은 시계가 다 걸어오기 전에 모두 잡아야 합니다")
    if k == "sync":
        gaps = [math.dist(p, q) for i, p in enumerate(a["pads"]) for q in a["pads"][:i]]
        if not 4 <= min(gaps) or max(gaps) > 16:
            bad.append(f"arena.pads: 발판 사이가 {min(gaps):.0f}~{max(gaps):.0f}타일입니다. 4~16타일로 하세요")
        walk = (max(gaps if m["pick"] == "random" else [math.dist(p, q) for p, q in zip(a["pads"], a["pads"][1:] + a["pads"][:1])]) * 32 - 64) / (skill.gait(d, stats) * skill.FPS)
        if m["grace"] * rules.TICK < walk + .55:
            bad.append(f"grace: 가장 먼 발판까지 걷는 데만 {walk:.1f}초인데 {m['grace'] * rules.TICK:.1f}초를 줍니다. {math.ceil((walk + .8) / rules.TICK)} 넘게 하거나 발판을 모으세요")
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
        self.base = {"rooms": len(d["rooms"]), "players": d["players"], "runner": d["names"].get(d["runner"], ""), "mark": d["names"].get(d["mark"], "")}
        for m in reversed(d["modes"]):       # 번호 없이 쓰면 첫 방식의 것
            for k, v in (("lives", str(m.get("lives", 0))), ("clock", f"{m['clock'] // 60}:{m['clock'] % 60:02d}")):
                if k != "lives" or "lives" in m:
                    self.base[k] = self.base[f"{k}:{m['id']}"] = v

    def fill(self, text: str, table: dict, where: str) -> str:
        def one(m):
            key, _, tail = m[1].partition("|")
            if key not in table or tail and tail not in JOSA:
                raise ValueError(f"글 {where} 에 모르는 자리표가 있습니다: {{{m[1]}}}. 쓸 수 있는 것: {', '.join(sorted(table))}")
            return str(table[key]) + (josa(str(table[key]), tail) if tail else "")
        return re.sub(r"\{([^{}]+)\}", one, text)

    def table(self, room: dict) -> dict:
        table = {**self.base, "number": self.d["rooms"].index(room) + 1, **{k: v for k, v in room.items() if isinstance(v, int)}}
        for r, us in room["units"].items():
            names = [self.d["names"].get(u, u) for u in several(us)]
            table.update({r: ", ".join(names)}, **{f"{r}{i}": x for i, x in enumerate(names, 1)})
        if room.get("limit"):
            table["seconds"] = room["limit"] // 12
        table.update({f"gift.{k}": v for k, v in room.get("reward", {}).items()})
        table.update({k: self.fill(v, table, f"{room['id']}.{k}") for k, v in room["text"].items()})
        return table

    def room(self, key: str, room: dict) -> str:
        return self.table(room).get(key, "")

    def mode(self, key: str, m: dict) -> str:
        return self.fill(m[key], self.base, f"modes[{m['id']}].{key}")

    def __call__(self, key: str, room: dict | None = None) -> str:
        return self.fill(self.d["text"][key], self.table(room) if room else self.base, key)


def has_sound(path: str) -> bool:
    if "\\" not in path:
        return False
    run = subprocess.run([scmap.find_cli(), "has-asset", scmap.find_install(), path], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return "있음" in run.stdout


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
    if "lobby" in d:
        put("lobby start", d["lobby"]["at"], box(d["lobby"]["start"], 6))
        for i, m in enumerate(d["modes"], 1):
            put(f"lobby mode{i}", d["lobby"]["at"], box(m["at"], 3))
    put("goal", d["goal"]["at"], box(d["goal"]["spot"], 4))
    for n, m in enumerate(d["rooms"], 1):
        K = KINDS[m["kind"]]
        put(f"r{n} back", m["at"], box(m["back"], 4, 3))
        if n > 1:
            put(f"r{n} entry", m["at"], box(m["entry"], 4, 3))
            put(f"r{n} gate", m["at"], box(m["gate"], 4))
        for b, p in enumerate(m.get("doors", []), 1):
            put(f"r{n} door{b}", m["at"], box(p, 2))
        for k, b in K.hub(m).items():
            put(f"r{n} {k}", m["at"], b)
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
    if d["sight"] == "room":
        out.update(eyes(d, out)[1])
    return {k: (max(0, x), max(0, y), min(w, x + a) - max(0, x), min(h, y + b) - max(0, y)) for k, (x, y, a, b) in out.items()}


SEE = 9                                      # 리빌러가 밝히는 반지름(타일). 유닛 표는 10 이다


def eyes(d: dict, where: dict) -> tuple[dict, dict]:
    """방마다 리빌러를 만들 자리. 있는 로케이션을 먼저 쓰고, 모자란 곳만 새로 만든다. (방 번호 → 이름들, 새 자리)."""
    use, new = {}, {}
    for n, m in enumerate(d["rooms"], 1):
        dark = {(x + .5, y + .5) for who, a in terrain.places(d) if who.split("#")[0] == m["id"] for x in range(a["at"][0], a["at"][0] + a["size"][0], 2) for y in range(a["at"][1], a["at"][1] + a["size"][1], 2)
                if m["kind"] == "gun" and "#" in who or terrain.inside(a["land"], x - a["at"][0] + .5, y - a["at"][1] + .5) > 0}
        spots = {k: (x + a / 2, y + b / 2) for k, (x, y, a, b) in where.items() if k.startswith((f"r{n} ", f"r{n}b")) and " eye" not in k and not k.endswith(" hunt")}
        use[n], whole = [], len(dark)
        lit = lambda p: {c for c in dark if math.dist(p, c) <= SEE}
        while len(dark) > whole * .05:
            k = max(spots, key=lambda k: (len(lit(spots[k])), k))
            if len(lit(spots[k])) < min(len(dark), 45) * .6:
                p = max(dark, key=lambda c: (len(lit(c)), c))
                k = f"r{n} eye{1 + sum(x.startswith(f'r{n} eye') for x in new)}"
                new[k], spots[k] = (int(p[0]) - 1, int(p[1]) - 1, 2, 2), p
            use[n].append(k)
            dark -= lit(spots[k])
    return use, new


def halls(d: dict) -> list[tuple]:
    """건물이 서는 곳 (유닛, 왼쪽 위 x, y, 너비, 높이). 생산 건물은 트리거가 짓지만 땅은 미리 본다."""
    out = []
    if "store" in d:
        ox, oy = d["store"]["at"]
        out += [(u, int(ox + p[0]), int(oy + p[1]), unit_stats()[u]["place_w"], unit_stats()[u]["place_h"]) for u, p in zip(store_units(d), d["store"]["build"])]
    where = locations(d)
    for n, m in enumerate(d["rooms"], 1):
        if m["kind"] == "order":
            for b in range(1, len(m["booths"]) + 1):
                x, y = map(int, where[f"r{n}b{b} post"][:2])
                out.append((m["units"]["maker"], x, y, *MAKERS[m["units"]["maker"]][4]))
                if MAKERS[m["units"]["maker"]][3]:
                    flip = "x" in "".join(map(str, m["booths"][b - 1][2:]))
                    out.append(("Protoss Pylon", x + 5 if flip else x - 3, y, 2, 2))
    return out


def supply(d: dict, unit: str) -> int:
    """그 건물을 몇 개 겹쳐 두나. 알은 한꺼번에 여럿이 인구를 먹어 오버로드가 여럿 있어야 한다."""
    if unit != "Zerg Overlord":
        return 1
    return max(math.ceil(m["count"] * max(unit_stats()[t]["supply"] for t in several(m["units"]["types"])) / 16) for m in d["rooms"] if m["kind"] == "order" and m["units"]["maker"] in kinds.NESTS) + 1


def fixed_units(d: dict) -> list[tuple]:
    """미리 놓는 것: (유닛, 픽셀 x, y, 주인, 무적). 좌표는 가운데다."""
    out, where = [], locations(d)

    def mid(name, key, owner=12):
        x, y, a, b = where[key]
        out.append((name, int((x + a / 2) * 32), int((y + b / 2) * 32), owner, True))
    for i, m in enumerate(d["modes"], 1):
        if "pad" in m:
            mid(m["pad"], f"lobby mode{i}")
    mid(d["pads"]["goal"], "goal")
    for key in where:
        tail = key.split(" ")[-1]
        if tail == "finish":                 # 발판은 건물이라 그 위에서 시즈하면 탱크가 죽을 수 있다(OpenBW). 물건을 둔다
            mid(d["mark"], key)
        elif tail == "exit":
            mid(d["pads"]["door"], key)
        elif tail.startswith(("door", "bay", "pad")):
            mid(d["pads"]["door" if tail.startswith("door") else "spot"], key)
        elif tail == "gate":                 # 열 때 트리거로 부순다. P12 것은 게임이 안 부술 수 있어(OpenBW) P8 것으로 둔다
            mid(d["gate"], key, 8)
    makers = {m["units"]["maker"] for m in d["rooms"] if m["kind"] == "order"}
    for u, x, y, w, h in halls(d):
        if u not in makers:                  # 사람마다 하나씩 같은 자리에 겹쳐 둔다. 없는 사람의 것은 게임이 안 만든다
            out += [(u, x * 32 + w * 16, y * 32 + h * 16, p, True) for p in range(1, d["players"] + 1) for _ in range(supply(d, u))]
    for n, m in enumerate(d["rooms"], 1):    # 라바는 트리거로 못 만든다. P8 의 둥지를 겹쳐 두고 시험 볼 때마다 라바째 빌려준다
        if m["kind"] == "order" and m["units"]["maker"] in kinds.NESTS:
            for b in range(1, len(m["booths"]) + 1):
                x, y = map(int, where[f"r{n}b{b} post"][:2])
                out += [(m["units"]["maker"], x * 32 + 64, y * 32 + 48, 8, True)] * kinds.stack(m)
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

def sunk(d: dict) -> bool:
    """묻힌 채 나오는 적(러커)이 있나."""
    return any(m["kind"] in ("kite", "raid") and kinds.LURKER in several(m["units"]["foe"]) for m in d["rooms"])


def buttons(cli, d: dict, stats: dict) -> None:
    """모두 닫고, 방에서 쓰는 것만 연다."""
    people, on = ",".join(str(p) for p in range(1, d["players"] + 1)), {}
    for m in d["rooms"]:
        if m["kind"] == "siege":
            on[5] = []
        if m["kind"] in ("kite", "raid") and kinds.LURKER in several(m["units"]["hero"]):
            on[11] = []                      # 러커를 모는 사람은 묻을 수 있어야 때린다
        if "energy" in m:
            on[1] = ["--default-costs", "off", "--minerals", "0", "--gas", "0", "--energy", str(m["energy"])]
    for t in range(44):
        who = people if t in on else "none"
        cli.edit("tech", "set", cli.path, str(t), *on.get(t, []), "--available", who, "--researched", who, "--uses-default", "none")
    if sunk(d) and 11 not in on:             # 묻힌 러커는 P8 이 버로우를 쓸 수 있어야 나온다. 연구까지 켜면 히드라와 저글링도 묻힌다
        cli.edit("tech", "set", cli.path, "11", "--available", "8", "--researched", "none", "--uses-default", "none")
    for u in range(61):
        cli.edit("upgrade", "set", cli.path, str(u), "--start-level", "0", "--max-level", "0")
    if d.get("swift"):                       # 말만 빠르다. 적으로 나오는 같은 유닛은 그대로다
        for p in range(1, d["players"] + 1):
            cli.edit("upgrade", "set", cli.path, str(unit_facts.FASTER[d["runner"]]), "--start-level", "1", "--max-level", "1", "--player", str(p))
    can = {stats[t]["id"] for m in d["rooms"] if m["kind"] == "order" for t in several(m["units"]["types"])}
    for u in range(228):
        cli.edit("unitdef", "set", cli.path, str(u), "--buildable", people if u in can else "none", "--uses-default", "none")


def ground(draft: str, d: dict, notes: list | None = None):
    """빈 맵에 땅을 그리고 잰다. (맵, 어긋난 것)."""
    notes = notes if notes is not None else []
    (w, h), tileset, where = d["map"]["size"], d["map"]["tileset"], locations(d)
    air = lambda unit: unit_stats()[unit]["flyer"]
    cli = scmap.new_map(draft, w, h, tileset, terrain=terrain.SETS[tileset][1], melee=False)
    terrain.paint(cli, d)
    scmap.settle_tile_variants(cli, tileset, d["map"]["seed"])
    terrain.tile(cli, scmap, d)
    faults = terrain.check(cli, scmap, d, where, halls(d), notes, air)
    if not faults:
        keep = [(x - 1, y - 1, a + 2, b + 2) for name, (x, y, a, b) in where.items() if not name.endswith(("arena", "air")) and " zone" not in name]
        keep += [b for name, b in where.items() for n, m in enumerate(d["rooms"], 1) if m["kind"] == "siege" and name.startswith(f"r{n}b") and name.endswith("arena")]
        terrain.decorate(cli, scmap, d, keep + [(x - 1, y - 1, a + 2, b + 2) for _u, x, y, a, b in halls(d)])
        faults = terrain.check(cli, scmap, d, where, halls(d), [], air)   # 장식이 길을 막지 않았는지 다시 잰다
    return cli, faults


def full_stats(d: dict, stats: dict, unit: str) -> dict:
    """그 유닛의 능력치 한 벌. 뽑는 유닛과 생산 건물은 공짜로, 누르자마자 나온다."""
    row = {k: stats[unit][k] for k in form.STAT}
    if any(m["kind"] == "order" and unit in (m["units"]["maker"], *several(m["units"]["types"])) for m in d["rooms"]):
        row.update(minerals=0, gas=0, build_time=1)      # 0 이면 체력이 10% 로 나온다(OpenBW)
    if any(m["kind"] == "mine" for m in d["rooms"]):
        if unit == MINE:                     # 말이 물어 죽이지 못하게 한다
            row.update(hp=5000)
        if unit == d["runner"]:              # 평소에는 무적이라 체력을 안 쓴다. 마인은 작은 유닛에 반만 아프고 멀면 더 약해지므로, 스치면 죽게 낮춘다
            row.update(hp=10, shields=0, armor=0)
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


def triggers(d: dict, extra: str = "") -> str:
    return rules.Rules(d, Say(d), eyes(d, locations({**d, "sight": "self"}))[0] if d["sight"] == "room" else {}).build(extra)


def build(out: str, d: dict, stats: dict, extra_triggers: str = "", extra_objects: dict | None = None, draft_only: bool = False) -> list[str]:
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    say, more, (w, h), n = Say(d), extra_objects or {}, d["map"]["size"], d["players"]
    where, fixed = locations(d), fixed_units(d)
    check_extra(more, where, w, h)
    if len(where) + len(more.get("locations", [])) > 254:
        raise Refused({"자리": [f"rooms: 로케이션이 {len(where)}개입니다(254개까지). doors 와 booths 를 줄이세요"]})
    logic = triggers(d, extra_triggers)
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
        x, y, a, b = where["lobby start" if "lobby" in d else "r1 back"]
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
        if sunk(d):
            cli.edit("preset", "set", draft, str(rules.SUNK - 1), "--burrowed", "on")
        buttons(cli, d, stats)
        for loc in more.get("locations", []):
            cli.edit("location", "add", draft, *(str(v * 32) for v in (loc["x"], loc["y"], loc["x"] + loc["w"], loc["y"] + loc["h"])), "--name", loc["name"])
        for u in more.get("units", []):
            cli.place(u["unit"], u["x"], u["y"], owner=u["owner"])
        if d["sight"] == "all":
            scmap.reveal_for_all(cli, n, spacing=16)
            cli.edit("fog", "all", draft, "all", "off")
        else:                                # 안 가 본 곳은 검다. 고르는 발판이 있는 로비만 밝혀 두고, 방은 들어설 때 트리거가 밝힌다
            cli.edit("fog", "all", draft, "all", "on")
            if "lobby" in d:
                (x, y), (a, b) = d["lobby"]["at"], d["lobby"]["size"]
                scmap.reveal_rect(cli, n, x, y, a, b)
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
    groups, notes = {"구성": [], "닮음": [], "난이도": [], "지형": []}, []
    groups["구성"] = shape(d, stats, notes)
    folder = os.path.join(HERE, "examples")
    for path in [os.path.join(folder, f) for f in sorted(os.listdir(folder)) if f.endswith(".json")] + list(args.unlike):
        if os.path.realpath(path) != os.path.realpath(me):
            other = load(path)
            if "rooms" in other and "similar" not in d.get("bend", {}):
                groups["닮음"] += likeness.judge(d, other, os.path.basename(path))
    if not groups["구성"]:
        triggers(d)
        table = skill.measure(d, stats, args.tries, args.games)
        print(skill.report(d, table), flush=True)
        groups["난이도"] = skill.judge(d, table, notes)
    for x in notes:
        print("알림:", x, flush=True)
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
