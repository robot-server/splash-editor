#!/usr/bin/env python3
"""설계 파일을 받아 섬 탈출 협동 컨트롤 맵을 만든다. 정해진 맵은 없다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py                                   # 무엇을 정해야 하는지
    python3 recipe.py --fields                          # 설계 파일의 칸: 뜻, 단위, 값, 빼도 되는지
    python3 recipe.py --kinds                           # 과제 종류마다 정할 것과 폭
    python3 recipe.py --tilesets                        # 타일셋마다 쓸 수 있는 바닥
    python3 recipe.py --units kite                      # 그 과제의 역할마다 쓸 수 있는 유닛과 능력치
    python3 recipe.py --design my.json --check          # 맵을 남기지 않고 설계, 지형, 난이도를 모두 잰다
    python3 recipe.py --design my.json out.scx          # 모두 통과해야 맵이 나온다
    python3 recipe.py --design my.json out.scx --draft  # 떨어져도 눈으로 볼 맵을 out-draft.scx 로 남긴다
    python3 recipe.py --design my.json --options 조각.json out.scx  # 선택 항목만 적은 파일을 얹는다
    python3 recipe.py --design my.json out.scx --unlike 앞맵.json   # 앞서 만든 맵과 닮지 않았는지도 본다

설계하는 순서와 기댈 자료는 NOTES.md 에 있다. examples/ 는 보고 배우는 것이지 기본값이 아니다.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import compare_maps  # noqa: E402
import form  # noqa: E402
import likeness  # noqa: E402
import missions  # noqa: E402
import rules  # noqa: E402
import scmap  # noqa: E402
import unit_facts  # noqa: E402
import terrain  # noqa: E402
import tune  # noqa: E402
from missions import SPEC, placed  # noqa: E402
from scmap import CliError  # noqa: E402

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))
import fix_names     # noqa: E402
import spawn_spots   # noqa: E402

STATS = form.STATS
# 바닥 표시. 이름은 종류마다 하나라 쓰임마다 다른 종류를 쓴다. 여섯 가지까지다.
BEACONS = ("Terran Beacon", "Protoss Beacon", "Zerg Beacon", "Protoss Flag Beacon", "Terran Flag Beacon", "Zerg Flag Beacon")
MARKS = {"signal": "신호 발판", "well": "storm 의 샘", "swap": "유닛을 바꾸는 발판", "exit": "run 의 끝"}
EFFECTS = {"shield": "ticks", "calm": "ticks", "strike": "kills", "heal": None, "revive": None}
TEXTS = {
    "objectives": "목표창(F2). 이기는 법과 지는 법", "briefing": "시작 전 브리핑. 줄마다 한 번에 나온다", "intro": "게임이 시작되자마자",
    "stage": "섬에 들어갈 때. {number} {title} {goal} {tip}", "wiped": "섬에서 모두 죽었을 때. {title} {lost}", "won": "모든 섬을 빠져나왔을 때",
    "forces": "세력 이름 셋(사람, 표시, 적)", "timeout": "시간이 다 됐을 때. {title} {lost}", "again": "졌지만 다시 할 때. {left} 는 남은 횟수",
    "back": "죽은 사람이 되살아났을 때", "step": "차례를 섞었을 때 몇 번째 섬인지. {number}", "token": "점수가 차서 기술병을 받을 때", "board": "점수판 제목",
    "room": "리콜 섬에서 적이 나올 방이 정해졌을 때", "well_good": "샘에서 마력을 채웠을 때", "well_bad": "샘에서 죽었을 때",
    "three": "신호 셋", "two": "신호 둘", "one": "신호 하나", "go": "신호 시작", "marks": "바닥 표시 이름. 쓰는 것만: " + ", ".join(f"{k}({v})" for k, v in MARKS.items()),
}
BURROW, SCARAB = 11, 85    # 기술 번호, 유닛 번호
CLOCKS = re.compile(r"\d+ ?(?:초|분)(?!의)")
MISSION_TEXTS = {"title": "섬 이름", "goal": "할 일 한 줄", "tip": "요령 한 줄", "lost": "졌을 때 왜 졌는지, 다음에 뭘 할지"}
SOUNDS = {"enter": "섬에 들어갈 때", "token": "기술병을 받을 때", "warn": "경고", "good": "샘 성공",
          "bad": "샘 실패, 졌지만 다시 할 때", "count": "신호", "lose": "패배", "win": "승리"}


class Refused(ValueError):
    """설계가 최소 품질에 못 미친다. groups 는 종류 → 까닭과 고칠 칸."""

    def __init__(self, groups: dict[str, list[str]]):
        self.groups = {k: v for k, v in groups.items() if v}
        self.faults = [f for v in self.groups.values() for f in v]
        super().__init__("설계를 이대로는 맵으로 만들지 않습니다. 앞에 적힌 칸을 고치세요.\n" + "\n".join(
            f"[{k}] {len(v)}가지\n  - " + "\n  - ".join(v) for k, v in self.groups.items()))


load = form.load
UNITS = load(os.path.join(HERE, "data", "units.json"))


def unit_stats() -> dict:
    """설치본의 유닛 능력치. 이름 → 줄."""
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"], capture_output=True, stdin=subprocess.DEVNULL)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    out = {}
    for i, row in json.loads(proc.stdout).items():
        row["id"] = int(i)
        out.setdefault(row["name"], row)
    for row in list(out.values()):           # 골리앗·탱크는 포탑이 쏜다
        gun = next((r for r in out.values() if r["id"] == row.get("subunit1") != 228), None)
        if gun:
            row.update({k: gun[k] for k in gun if k.startswith(("ground_", "air_")) and not row[k]})
    for name in missions.AMMO:               # 캐리어와 리버는 탄에 무기가 있다
        for kind in ("ground", "air"):
            gun = unit_facts.gun(name, kind)
            if gun:
                out[name].update({f"{kind}_damage": gun["damage"], f"{kind}_hits": gun["hits"], f"{kind}_range": gun["range"], f"{kind}_dmg_type": gun["type"],
                                  "ground_cooldown": gun["cooldown"], "splash_outer": gun["splash"]})
    for row in out.values():
        row["armed"] = bool(row["ground_damage"] or row["air_damage"])
    return out


def unmade(stats: dict) -> set[str]:
    """트리거의 Create Unit 으로는 안 나오는 유닛. staredit_avail 에 2 가 없는 것과, 이 맵의 검은 땅에는 못 서는 건물
    (OpenBW 의 trigger_create_unit, can_place_building)."""
    return {n for n, r in stats.items() if not r["staredit_avail"] & 2 or r["flags"] & 1}


def pace(name: str, row: dict) -> float:
    """실제로 달리는 속도(픽셀/프레임). 표에 없는 걷는 유닛은 따로 재어 둔 값을 쓴다."""
    if name in UNITS["speed"] or row["speed"] > 1:
        return UNITS["speed"].get(name, row["speed"] / 256)
    return unit_facts.pace(name) or 0        # 여기 표에 없는 유닛만 공용 표에서 가져온다


def rooted(name: str, row: dict) -> bool:
    """아예 못 걷는 유닛. 설치본 표의 속도 1 은 못 걷는다는 말이 아니라 표에 없다는 말이다."""
    return not row["speed"] or unit_facts.pace(name) == 0


def stuck(kind: str, role: str, name: str, row: dict) -> bool:
    """걸어야 하는 역할인데 못 걷거나 속도를 모르는 유닛"""
    return kind != "recall" and (role == "hero" or kind in ("chase", "kite", "towers", "bomber") and role != "guard") and pace(name, row) < .5


# --- 설계 확인 ---

def fits(row: dict, need: dict) -> str:
    """유닛이 역할에 맞지 않는 까닭. 맞으면 빈 글."""
    if "any" in need:
        return "" if row["name"] in need["any"] else "쓸 수 있는 것은 " + ", ".join(need["any"])
    if row["name"] in need.get("not", []):
        name = row["name"]
        return "떠서 다녀 마인이 못 알아챈다" if name in missions.HOVER else "다른 건물이나 가스에 붙어야 선다" if name in missions.ATTACHED else "땅에 묻혀야 쏠 수 있다" if name == missions.LURKER else "때리면 죽는다"
    label = {"flyer": "나는 유닛", "armed": "공격하는 유닛", "ground_range": "지상 사거리", "air_range": "공중 사거리", "ground_damage": "지상 피해", "air_damage": "공중 피해", "building": "건물"}
    for key, want in need.items():
        if key == "not":
            continue
        base = key[4:] if key[:4] in ("min_", "max_") else key
        have = row["flags"] & 1 if key == "building" else row.get(base) or 0
        if key == "splash":                  # 때릴 때 둘레까지 맞나
            if not row["splash_outer"]:
                return "둘레를 함께 때리지 않아서"
            continue
        if key.startswith("min_") and have < want or key.startswith("max_") and have > want:
            return f"{label[base]} {have} (필요: {want} {'이상' if key[1] == 'i' else '이하'})"
        if key == base and bool(have) != want:
            return f"{label[base]}이라서" if have else f"{label[base]}이 아니라서"
    return ""


def marks(d: dict) -> list[str]:
    """이 맵에 놓을 바닥 표시. 발판은 pad1 부터, 나머지는 MARKS 의 이름이다."""
    out = [f"pad{i}" for i in range(1, len((d.get("skills") or {}).get("pads", [])) + 1)]
    kinds = {m["kind"] for m in d["missions"]}
    out += ["signal"] * ("signal" in d.get("room", {})) + ["well"] * ("storm" in kinds) + ["exit"] * ("run" in kinds)
    return out + ["swap"] * any(m.get("share") == "pick" for m in d["missions"])


def needs(d: dict) -> set[str]:
    """이 설계에서 쓰이는 글과 소리. 안 쓰는 것은 안 적어도 된다."""
    kinds, room = {m["kind"] for m in d["missions"]}, d.get("room", {})
    out = {"objectives", "briefing", "intro", "stage", "wiped", "won", "forces", "enter", "lose", "win"}
    for on, keys in ((any(rules.Rules.timed(m) for m in d["missions"]), ("timeout",)), (d.get("retry"), ("again", "bad")), (d.get("revive"), ("back",)), (d.get("route"), ("step",)),
                     (d.get("skills"), ("token", "board")), ("recall" in kinds, ("room", "warn")), ("storm" in kinds, ("well_good", "well_bad", "good", "bad")),
                     ("signal" in room, ("three", "two", "one", "go", "count")), (set(marks(d)) & set(MARKS), ("marks",))):
        out |= set(keys) if on else set()
    return out


def crowds(d: dict, m: dict) -> list[str]:
    """사람 수에 따라 바뀌는 것은 나오는 적의 수뿐이고, 사람이 늘 때 줄지 않는다."""
    who, out = f"missions[{m['id']}]", []
    rows = [(k, m[k]) for k in missions.PARTY.get(m["kind"], {}) if k in m and k != "relief"] + [("relief", r["count"]) for r in m.get("relief", [])]
    for key, value in rows:
        low, high = missions.LIMITS.get(key) or SPEC[m["kind"]]["numbers"][key][:2]
        counts = [value] if isinstance(value, int) else value
        if len(counts) not in (1, 2, d["players"]) or any(not low <= v <= high for v in counts) or any(a > b for a, b in zip(counts, counts[1:])):
            out.append(f"{who}.{key}: {value}. {low}~{high} 의 수 하나, [혼자, 가득], 또는 1명부터 {d['players']}명까지 차례로 적습니다. 사람이 늘 때 줄면 안 됩니다")
    for key in ("eggs", "guns", "nests", "mines"):
        extra = [p for p in m.get(key, []) if isinstance(p, list) and len(p) > 2] if isinstance(m.get(key), list) else []
        if extra and missions.CROWD.get(m["kind"]) != key or any(not 2 <= p[2] <= d["players"] for p in extra):
            out.append(f"{who}.{key}: [x, y, 몇 명부터] 는 없애야 하는 것({', '.join(f'{k} 의 {v}' for k, v in missions.CROWD.items())})에만 쓰고, 2~{d['players']} 를 적습니다")
        elif extra and len(m[key]) - len(extra) < SPEC[m["kind"]]["spots"][key][0]:
            out.append(f"{who}.{key}: 혼자일 때도 {SPEC[m['kind']]['spots'][key][0]}개 이상이어야 합니다")
    return out


def shape(d: dict, stats: dict) -> list[str]:
    """이대로는 못 노는 것만 거절한다. 취향은 taste 가 알려 준다. 형식은 form.check 가 먼저 본다."""
    want, bad = needs(d), []
    for part, table in (("text", TEXTS), ("sounds", SOUNDS)):
        bad += [f"{part}.{k}: 빠졌거나 비었습니다. {v}" for k, v in table.items() if k in want and not d[part].get(k)]
        bad += [f"{part}.{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join(table)}" for k in d[part] if k not in table]
    if bad:
        return bad
    if not {"\x06", "\x07"} <= set(d["text"]["objectives"]):
        bad.append("text.objectives: 이기는 조건에 초록(\\u0007), 지는 조건에 빨강(\\u0006)을 넣으세요. 여러 줄이 기본색뿐이면 무엇을 봐야 할지 안 보입니다")
    signs, used = d["text"].get("marks", {}), marks(d)
    bad += [f"text.marks.{k}: 빠졌습니다. {MARKS[k]}의 이름" for k in used if k in MARKS and k not in signs]
    bad += [f"text.marks.{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join(MARKS)}" for k in signs if k not in MARKS]
    if len(used) > len(BEACONS):
        bad.append(f"바닥 표시가 {len(used)}가지입니다({', '.join(used)}). 이름을 따로 붙일 수 있는 비콘은 {len(BEACONS)}가지뿐이니 발판이나 과제를 줄이세요")
    if len(d["text"]["forces"]) != 3 or len(set(d["text"]["forces"])) != 3:
        bad.append("text.forces: 서로 다른 이름 셋(사람, 표시, 적)을 적으세요")
    bad += [f"sounds.{k}: {v} 는 스타에 없습니다. 쓸 수 있는 것: {', '.join(UNITS['sounds'])}" for k, v in d["sounds"].items() if v not in UNITS["sounds"]]
    bad += [f"keep_closed.{k}: 기술 번호(0~43)와 까닭을 적으세요" for k, v in d["keep_closed"].items() if not k.isdigit() or int(k) > 43 or not v]
    if not 1 <= d["players"] <= rules.MOST:
        bad.append(f"players: 1~{rules.MOST} 입니다. 8번은 적이고, 7번은 적의 가시에 맞아야 하는 알과 섬을 밝히는 리빌러의 주인이라 사람이 못 앉습니다")
    elif d["players"] < rules.MOST and not d.get("bend", {}).get("players"):
        bad.append(f"players: {d['players']}명이라 사람 자리가 {rules.MOST - d['players']}개 남습니다. 칸을 지우면 {rules.MOST}명이 됩니다. 사용자가 바라거나 컨셉에 꼭 필요하면 bend.players 에 까닭을 적으세요")
    if len(d["choices"]) < 2 or not d["concept"].strip():
        bad.append("concept, choices: 컨셉과 고민 두 가지 이상을 먼저 적으세요. 넣는 것마다 여기에 비춰 봅니다")
    bad += choices(d) + workshop(d, stats)
    if "room" not in d and any(b.startswith("room:") for b in bad):
        return bad
    if not 12 <= d["hold_ticks"] <= 120 or not 24 <= d["intro_ticks"] <= 400:
        bad.append("hold_ticks, intro_ticks: 12~120, 24~400 바퀴입니다")
    w, h = d["map"]["size"]
    if w not in terrain.SIZES or h not in terrain.SIZES or d["map"]["tileset"] not in terrain.SETS:
        return bad + [f"map.size, map.tileset: 크기 {w}x{h} 와 타일셋 {d['map']['tileset']} 가운데 안 되는 것이 있습니다. "
                      f"크기는 가로세로 {terrain.SIZES} 중에서(표준 크기가 아니면 열리지 않는 판본이 있습니다), 타일셋은 {sorted(terrain.SETS)} 중에서 고르세요"]
    soft = terrain.SETS[d["map"]["tileset"]][3]
    for where, spot in [("map", d["map"]), *((n if n == "room" else f"missions[{n}]", s) for n, s in terrain.places(d))]:
        if spot.get("paint", "isom") not in ("isom", "rect") or spot.get("paint") == "rect" and d["map"]["tileset"] not in terrain.WALLS:
            bad.append(f"{where}.paint: isom 이나 rect 입니다. rect 의 벽은 타일셋 {', '.join(map(str, terrain.WALLS))} 에만 있습니다")
        for name, low in spot.get("ground", []):
            if name not in soft or not -.9 <= low <= .9:
                bad.append(f"{where}.ground: {name} {low}. 이 타일셋에서는 {', '.join(soft)} 와 문턱 -0.9~0.9 를 씁니다. 다른 바닥은 가장자리가 길을 막습니다(--tilesets)")
    ids = [m.get("id") for m in d["missions"]]
    if not 2 <= len(ids) <= 20:
        bad.append(f"missions: 섬이 {len(ids)}개입니다. 2~20개입니다")
    if len(set(ids)) != len(ids) or "room" in ids:
        bad.append("missions 의 id: 서로 달라야 하고 room 은 쓸 수 없습니다")
    kinds = [m["kind"] for m in d["missions"]]
    if len(set(kinds)) * 2 < len(kinds) and not d.get("bend", {}).get("kinds"):
        bad.append(f"missions 의 kind: 섬 {len(kinds)}개에 과제가 {len(set(kinds))}가지입니다. 섬마다 요령이 바뀌는 것이 이 놀이라 절반은 서로 달라야 합니다. 사용자가 같은 과제를 이어서 하고 싶어 하면 bend.kinds 에 그 말을 적으세요")
    for i, m in enumerate(d["missions"]):
        twin = next((o["id"] for o in d["missions"][:i] if o["kind"] == m["kind"] and o["units"] == m["units"] and likeness.numbers(o) == likeness.numbers(m)), None)
        if twin:
            bad.append(f"missions[{m['id']}]: {twin} 과 과제, 유닛, 수가 모두 같습니다. 하나는 바꾸세요")
        bad += one_mission(d, m, stats)
    still = {missions.laid(m): m["id"] for m in d["missions"] if missions.laid(m)}
    bad += [f"missions[{m['id']}].units: {u} 은 missions[{still[u]}] 에 미리 놓인 것이라, 이 섬을 떠날 때 함께 지워집니다. 둘 가운데 하나를 바꾸세요"
            for m in d["missions"] for u in missions.theirs(m) if u in still]
    counters = {*rules.VARS.values(), *rules.SPARE, rules.GUARD, rules.RANK, rules.FALL, rules.SWAP}
    bad += [f"missions[{m['id']}].units: {missions.laid(m)} 은 트리거가 수를 세는 데 써서, 부서지면 판이 어긋납니다. 다른 건물을 쓰세요" for m in d["missions"] if missions.laid(m) in counters]
    team = cast(d)
    bad += [f"names.{u}: 빠졌습니다. 맵에 나오는 유닛이라 이름이 필요합니다" for u in sorted(team) if not d["names"].get(u)]
    for part in ("stats", "names"):
        bad += [f"{part}.{u}: {'없는 유닛입니다. 이름은 --units 로 보세요' if u not in stats else '맵에 안 나오는 유닛이라 쓰이지 않습니다. 지우거나 이름을 확인하세요'}"
                for u in d[part] if u not in team]
    try:
        fixed_units(d)
    except Refused as e:
        bad += e.faults
    return bad + overlaps(d)


def choices(d: dict) -> list[str]:
    """차례, 다시 하기, 되살리기, 시야처럼 판을 바꾸는 칸."""
    import balance
    bad, ids, route = [], [m["id"] for m in d["missions"]], d.get("route")
    if d["difficulty"] not in balance.LEVELS:
        bad.append(f"difficulty: {', '.join(balance.LEVELS)} 가운데 하나입니다")
    if route:
        ends = route["first"] + route["last"]
        if set(ends) - set(ids) or len(set(ends)) != len(ends):
            bad.append(f"route.first, route.last: 섬 id 를 한 번씩만 적으세요. 있는 섬: {', '.join(ids)}")
        elif not 1 <= route.get("draw", 1) <= len(ids) - len(ends) or len(ids) - len(ends) < 2:
            bad.append(f"route: 섞을 섬이 둘 이상이어야 하고 draw 는 1~{len(ids) - len(ends)} 입니다")
        elif "{number}" in d["text"]["stage"]:
            bad.append("text.stage: 차례를 섞으면 섬마다 번호가 정해지지 않습니다. {number} 는 text.step 에 적으세요")
    if d.get("retry") and not (1 <= d["retry"]["times"] <= 19 or d["retry"]["times"] == 99):
        bad.append("retry.times: 1~19, 끝없이는 99 입니다")
    if d.get("revive") and not (24 <= d["revive"]["ticks"] <= 960 and 0 <= d["revive"]["lives"] <= 99):
        bad.append("revive: ticks 는 24~960 바퀴, lives 는 0~99 입니다")
    if d["sight"]["mode"] not in ("now", "been", "all") or d["sight"]["mode"] == "all" and not d["sight"].get("why"):
        bad.append("sight.mode: now, been, all 가운데 하나입니다. all 은 처음부터 다 보여야 하는 까닭을 sight.why 에 적으세요")
    if set(d.get("bend", {})) - {"kinds", "similar", "players"}:
        bad.append("bend: 풀 수 있는 것은 kinds, similar, players 입니다. 나머지는 놀 수 있는지를 재는 것이거나 이미 칸이 있습니다")
    return bad


def workshop(d: dict, stats: dict) -> list[str]:
    """점수로 사는 것과 기술 방."""
    bad, room, skills = [], d.get("room", {}), d.get("skills")
    need = {"tokens": bool(skills), "caller": "signal" in room}
    if not room:
        why = ["skills"] * bool(skills) + [m["id"] for m in d["missions"] if m["kind"] in missions.BUILDINGS and (m["kind"] != "raid" or m.get("morph"))]
        return [f"room: {', '.join(why)} 때문에 기술 방이 있어야 합니다"] if why else []
    bad += [f"room.{k}: 빠졌습니다. {form.TOP['room.' + k][3]}" for k, on in need.items() if on and k not in room]
    for role, on in (("token", bool(skills)), ("signal", "signal" in room)):
        unit = room["units"].get(role)
        if not on:
            bad += [f"room.units.{role}: 이 맵에서는 쓰이지 않습니다. 지우세요"] * bool(unit)
            continue
        row = stats.get(unit)
        if not row or row["flyer"] or role == "token" and row["armed"] or unit in unmade(stats):
            bad.append(f"room.units.{role}: {unit} 은 쓸 수 없습니다. {form.TOP['room.units.' + role][2]} 이어야 합니다")
        elif any(unit in missions.ours(m) + missions.names(m) for m in d["missions"]):
            bad.append(f"room.units.{role}: {unit} 이 섬에도 나옵니다. 섬을 떠날 때 같이 지워지니 다른 유닛을 쓰세요")
    if room.get("signal_for", "first") not in ("first", "all"):
        bad.append("room.signal_for: first 나 all 입니다")
    if not skills:
        return bad
    if not 100 <= skills["points"] <= 3000 or not 1 <= len(skills["pads"]) <= 4:
        bad.append("skills: points 는 100~3000 점, pads 는 1~4개입니다")
    for i, pad in enumerate(skills["pads"], 1):
        who, effect = f"skills.pads[{i}]", pad["effect"]
        if effect not in EFFECTS:
            bad.append(f"{who}.effect: {effect}. 쓸 수 있는 것: {', '.join(EFFECTS)}")
            continue
        if EFFECTS[effect] and EFFECTS[effect] not in pad or {"ticks", "kills"} & set(pad) - {EFFECTS[effect]}:
            bad.append(f"{who}: {effect} 에는 {EFFECTS[effect] or '더 적을 수가 없습니다. ticks 와 kills 를 지우세요'}" + (" 를 적고 다른 수는 지우세요" if EFFECTS[effect] else ""))
        if pad.get("who", "all") not in ("all", "me") or pad.get("who") == "me" and effect not in ("shield", "heal"):
            bad.append(f"{who}.who: all 이나 me 입니다. me 는 shield 와 heal 에만 됩니다")
        if not 1 <= pad["cost"] <= 5 or not 6 <= pad.get("ticks", 6) <= 120 or not 1 <= pad.get("kills", 1) <= 30:
            bad.append(f"{who}: cost 1~5, ticks 6~120, kills 1~30 입니다")
        if "{cost}" not in pad["name"]:
            bad.append(f"{who}.name: 값이 안 보입니다. '전원 무적 {{cost}}명' 처럼 {{cost}} 를 넣으세요")
        if pad["sound"] not in UNITS["sounds"]:
            bad.append(f"{who}.sound: {pad['sound']} 는 없습니다. 쓸 수 있는 것: {', '.join(UNITS['sounds'])}")
        if effect == "strike" and not any(missions.prey(m) for m in d["missions"]):
            bad.append(f"{who}: 여럿이 나오는 적이 없어 지울 것이 없습니다")
    return bad


def taste(d: dict) -> list[str]:
    """거절하지 않고 알려 주기만 하는 것. 사용자가 바란 것이면 그대로 둔다."""
    tips, kinds, want = [], [m["kind"] for m in d["missions"]], needs(d)
    idle = [f"{part}.{k}" for part in ("text", "sounds") for k in d[part] if k not in want] + [f"text.marks.{k}" for k in d["text"].get("marks", {}) if k not in marks(d)]
    if idle:
        tips.append(f"{', '.join(idle)}: 이 맵에서는 쓰이지 않습니다")
    if (kinds[0], kinds[-1]) == ("barrage", "ace"):
        tips.append(f"첫 섬 {kinds[0]}, 마지막 섬 {kinds[-1]} 은 용암 예시와 같습니다. 컨셉에 맞는 다른 시작과 끝이 있는지 보세요")
    tips += [f"{a} 가 이어서 나옵니다. 손놀림이 같아 한 섬처럼 느껴질 수 있습니다" for a, b in zip(kinds, kinds[1:]) if a == b and not d.get("route")]
    for where, text in [(f"text.{k}", str(v)) for k, v in d["text"].items()] + [(f"missions[{m['id']}].text.{k}", v) for m in d["missions"] for k, v in m["text"].items()]:
        if CLOCKS.search(text):
            tips.append(f"{where}: '{CLOCKS.search(text)[0]}' 는 실제 시간인지 보세요. 화면 시계는 1.5배 빨리 줄어, 제한 시간이면 {{clock}} 으로 적어야 맞습니다")
    if len({tuple(m["size"]) for m in d["missions"]}) * 2 < len(kinds):
        tips.append("missions 의 size: 섬 크기가 거의 같습니다. 일부러 그런 것이 아니면 과제에 맞게 나누세요")
    return tips + strays(d)


def strays(d: dict) -> list[str]:
    """원본과 다르게 고른 것. 사용자가 바랐거나 컨셉에 꼭 필요한지 다시 보라고 알려 준다."""
    clock = [m["id"] for m in d["missions"] if rules.Rules.timed(m)]
    rows = [(clock, f"missions 의 limit({', '.join(clock)}): 원본은 시계가 없고 모두 죽어야만 집니다"),
            (d.get("retry"), "retry: 원본은 한 섬에서 모두 죽으면 그대로 끝입니다"),
            (d.get("revive"), "revive: 원본은 죽으면 다음 섬까지 구경합니다"),
            (d.get("route"), "route: 원본은 섬의 차례가 늘 같습니다"),
            (any(len(missions.heroes(m)) > 1 for m in d["missions"]), "units.hero 목록: 원본은 모두가 같은 유닛을 받습니다"),
            (not d.get("skills"), "skills 없음: 원본은 점수를 모아 모두 무적과 모두 회복을 삽니다"),
            (d.get("skills") and {p["effect"] for p in d["skills"]["pads"]} - {"shield", "heal"}, "skills.pads: 원본에서 파는 것은 모두 무적과 모두 회복 둘입니다")]
    return [f"원본과 다르게 고른 것: {text}" for on, text in rows if on]


def tally(d: dict) -> str:
    """인원 보정이 켜졌는지와, 섬마다 나오는 적의 수"""
    n, out = d["players"], []
    for m in d["missions"]:
        rows = [(k, missions.heads(d, m, k)) for k in missions.PARTY.get(m["kind"], {}) if k != "relief" and (k != "mix_count" or "mix" in m["units"])]
        rows += [(r["unit"], missions.heads(d, m, "relief", r["count"])) for r in m.get("relief", [])]
        key = missions.CROWD.get(m["kind"])
        if key and any(least > 1 for _p, least in missions.stands(d, m[key])):
            rows.append((key, [sum(least <= k for _p, least in missions.stands(d, m[key])) for k in range(1, n + 1)]))
        if rows:
            out.append(f"  {m['id']:<10} " + ", ".join(f"{k} {'·'.join(map(str, v))}" for k, v in rows))
    head = "켜짐. 사람이 늘면 나오는 적의 수만 늡니다(1명부터 차례로)" if d.get("scaling", True) else "꺼짐. 몇 명이 하든 가득 찼을 때의 수가 나옵니다"
    return "\n".join([f"인원 보정: {head}", *out])


def unsure(d: dict, stats: dict) -> list[str]:
    """막지는 않지만 모의가 못 재는 것."""
    out = [f"missions[{m['id']}]({m['kind']}): 난이도를 못 쟀습니다. {missions.UNMEASURED[m['kind']]}. 게임에서 해 보고 {missions.KNOBS[m['kind']][0]} 을 고치세요" for m in d["missions"] if m["kind"] in missions.UNMEASURED]
    for m in d["missions"]:
        for role, units_ in m["units"].items():
            for name in units_ if isinstance(units_, list) else [units_]:
                if stuck(m["kind"], role, name, stats[name]) and not rooted(name, stats[name]):
                    out.append(f"missions[{m['id']}].units.{role}: {name} 은 걷는 속도가 표에 없어 난이도를 못 쟀습니다. 마린만큼 걷는다고 보았습니다")
        for name in {u for _o, u in missions.loaded(m)} | ({missions.LURKER} & set(missions.heroes(m))):
            out.append(f"missions[{m['id']}]: {name} 은 {unit_facts.rough(name)}. 모의가 힘을 잘 못 재니 게임에서 확인하세요")
        for name in missions.heroes(m) if m["kind"] == "sweep" else []:
            row, mine = stats[name], {**stats[missions.MINE], **d["stats"].get(missions.MINE, {})}
            hit = (row["ground_damage"] * {1: .5}.get(row["ground_dmg_type"], 1) - mine["armor"] / 2) * max(1, row["ground_hits"])
            if hit < mine["hp"]:
                out.append(f"missions[{m['id']}].units.hero: {name} 은 마인을 한 발에 못 잡습니다(작은 몸에 {hit:.0f}, 마인 체력 {mine['hp']}). 둘이 함께 쏴야 합니다")
    return out


def one_mission(d: dict, m: dict, stats: dict) -> list[str]:
    spec, who, bad = SPEC[m["kind"]], f"missions[{m['id']}]", []
    must = {r for r, row in spec["roles"].items() if len(row) < 3}
    if not must <= set(m["units"]) <= set(spec["roles"]):
        return bad + [f"{who}.units: 꼭 적을 역할은 {', '.join(sorted(must))}, 빼도 되는 역할은 {', '.join(sorted(set(spec['roles']) - must)) or '없음'} 입니다. 지금은 {', '.join(m['units']) or '비었습니다'}"]
    men = missions.heroes(m)
    if any(isinstance(v, list) for r, v in m["units"].items() if r != "hero") or not all(isinstance(u, str) for u in men) or not 1 <= len(men) <= 6:
        return bad + [f"{who}.units: 목록으로 적을 수 있는 것은 hero 뿐이고 1~6개입니다"]
    aides = set(m.get("support", []))
    if aides - set(men) or not set(men) - aides or aides & {men[0]}:
        bad.append(f"{who}.support: hero 목록 가운데 첫째가 아닌 것만 적습니다. 첫째는 혼자서도 깰 수 있는 유닛이어야 합니다(혼자 하면 그것을 받습니다)")
    if len(men) > 1 and m["kind"] in ("storm", "brood", "recall", "minelay", "towers"):
        bad.append(f"{who}.units.hero: {m['kind']} 는 그 유닛의 기술로 푸는 과제라 한 가지만 됩니다")
    if m.get("share", "seat") not in ("seat", "pick") or m.get("share") == "pick" and (len(set(men)) != len(men) or len(m.get("swaps", [])) != len(men) or m.get("squad", 1) != 1):
        bad.append(f"{who}.share: pick 이면 서로 다른 hero 를 적고, swaps 를 hero 수만큼, squad 는 1 로 두세요")
    for role, row in spec["roles"].items():
        want, what = row[:2]
        for name in men if role == "hero" else [m["units"][role]] if role in m["units"] else []:
            why = "" if name in aides and name in stats else fits(stats[name], want) if name in stats else "없는 유닛"
            if name in UNITS["never"] and name not in want.get("any", []):
                why = UNITS["never"][name]
            elif not why and stuck(m["kind"], role, name, stats[name]) and rooted(name, stats[name]):
                why = "걷지 못한다"
            if not why and name in unmade(stats) and name != missions.laid(m):
                why = "트리거로 만들어도 게임에 안 나온다"
            if why:
                bad.append(f"{who}.units.{role}: {name} 을 쓸 수 없습니다({why}). 이 자리는 {what} 입니다. 고를 것은 --units {m['kind']}")
    mine = {*men, *([m["units"]["helper"]] if "helper" in m["units"] else [])}
    if mine & set(missions.theirs(m)):
        bad.append(f"{who}.units: 사람과 적이 같은 유닛이면 구별이 안 되고 섬을 떠날 때 함께 지워집니다")
    for name, (low, high, what) in spec["numbers"].items():
        if name not in missions.PARTY.get(m["kind"], {}) and not low <= m[name] <= high:
            bad.append(f"{who}.{name}: {m[name]}. {low}~{high} 로 하세요 ({what})")
    bad += crowds(d, m)
    for v in [m.get("target_hp", 100)]:
        if not 10 <= v <= 100:
            bad.append(f"{who}.target_hp: {v}. 10~100 퍼센트입니다. 더 단단하게 하려면 stats 의 hp 를 올리세요")
    for k, most in (("title", 14), ("goal", 34), ("tip", 90), ("lost", 60)):
        if not m["text"][k].strip() or len(m["text"][k]) > most:
            bad.append(f"{who}.text.{k}: 비었거나 {most}자를 넘습니다({len(m['text'][k])}자). 싸우면서 읽을 글이라 짧아야 합니다")
    if not 1 <= m.get("squad", 1) <= 4:
        bad.append(f"{who}.squad: 한 사람이 받는 유닛 수는 1~4 입니다")
    cw, ch = m["size"]
    keys = [(k, *row) for k, row in spec["spots"].items()] + ([("swaps", 1, "바꾸는 발판")] if "swaps" in m else [])
    for key, least, what in keys:
        many = isinstance(m[key][0], list)
        if many and len(m[key]) < least:
            bad.append(f"{who}.{key}: {least}개 이상 있어야 합니다 ({what})")
        for p in m[key] if many else [m[key]]:
            if not (1 <= p[0] <= cw - 2 and 1 <= p[1] <= ch - 2):
                bad.append(f"{who}.{key}: {p} 가 섬 상자({cw}x{ch}) 밖입니다. 좌표는 섬의 왼쪽 위에서 잽니다")
    if m.get("limit") is None and m["kind"] == "shelling" or m.get("limit") and (not 60 <= m.get("limit") <= 900 or m.get("limit") % 30):
        bad.append(f"{who}.limit: {m.get('limit')}. 화면 시계의 숫자로 60~900, 30 단위입니다(360 은 6:00, 실제로는 4분쯤). 없애려면 칸을 지우세요. shelling 은 버틸 시간이라 꼭 적습니다")
    if d.get("skills"):
        s = m.get("score", {})
        if not ("kill" in s and s["kill"][1] > 0 or s.get("risk")) or m["kind"] in ("shelling", "run", "bait") and not s.get("risk"):
            bad.append(f"{who}.score: 점수를 벌 길이 있어야 합니다. 잡을 적이 없는 섬은 risk 를 주세요")
        if s.get("risk") and "danger" not in m and m["kind"] not in ("chase", "bomber", "towers"):
            bad.append(f"{who}.score: risk 를 주려면 danger 상자가 있어야 합니다")
    return bad + special(m, who, stats, d)


def far(a, b) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** .5


def special(m: dict, who: str, stats: dict, d: dict) -> list[str]:
    """종류마다 어긋나면 과제가 성립하지 않는 것."""
    bad, k = [], m["kind"]

    def hp(name):
        return {**stats[name], **d["stats"].get(name, {})}["hp"]
    for p, _ in placed(m["mines"]) if k == "sweep" else ():
        if far(p, m["start"]) < 7:
            bad.append(f"{who}.mines: {p} 가 시작 자리에서 {far(p, m['start']):.0f}타일입니다. 7타일 넘게 떼세요. 나오는 자리에서 가만히 있어도 튀어나옵니다")
    foes = [m[x] for x in ("den", "nest") if x in m] + [p[:2] for x in ("gates",) for p in m.get(x, [])]
    for p in foes:
        if far(p, m["start"]) < 6:
            bad.append(f"{who}.start: 적 자리 {p} 가 시작 자리에서 {far(p, m['start']):.0f}타일입니다. 6타일 넘게 떼세요. 풀리자마자 맞습니다")
    if k == "bait":
        low = missions.heads(d, m, "spikes")[0] * 20
        if low < hp(m["units"]["target"]):
            bad.append(f"{who}.spikes: 가시 피해가 {low} 인데 알 체력은 {hp(m['units']['target'])} 입니다. 알이 매 바퀴 회복하므로 한 번에 깨져야 합니다")
        for p, _ in placed(m["eggs"]):
            if not 2 <= far(p, m["nest"]) <= 5:
                bad.append(f"{who}.eggs: {p} 은 가시 자리에서 2~5타일이어야 끌어온 가시에 맞습니다")
    if k == "recall":
        spots = [p for p, _ in placed(m["nests"])] + [m["start"]]
        if not 3 <= len(m["nests"]) <= 4 or len(m["nests"]) != len(m["mouths"]):
            bad.append(f"{who}.nests, mouths: 굴은 3~4개, mouths 는 굴과 같은 수입니다")
        if min(far(a, b) for i, a in enumerate(spots) for b in spots[:i]) < 13:
            bad.append(f"{who}.nests: 굴끼리, 굴과 시작 자리는 13타일 넘게 떼세요. 시즈 사거리 12 안이면 한자리에서 다 부숩니다")
    if k == "raid":
        relief = m.get("relief", [])
        if any(r["left"] >= len(m["guns"]) or not stats.get(r["unit"], {}).get("flyer") for r in relief):
            bad.append(f"{who}.relief: unit 은 공중 유닛이고, left 는 건물 수보다 작아야 합니다")
        bad += [f"{who}.relief: {r['unit']} 은 트리거로 만들어도 게임에 안 나옵니다" for r in relief if r["unit"] in unmade(stats)]
        if set(m.get("morph", [])) - set(missions.MORPHS) or m.get("morph") and missions.heroes(m) != ["Zerg Mutalisk"]:
            bad.append(f"{who}.morph: 뮤탈리스크일 때 {', '.join(missions.MORPHS)} 중에서 고릅니다")
    cannons = k == "raid" and m["units"]["gun"] == "Protoss Photon Cannon"
    if cannons and any(not any(abs(p[0] - q[0]) <= 5 and abs(p[1] - q[1]) <= 3 for q in m.get("power", [])) for p, _ in placed(m["guns"])):
        bad.append(f"{who}.power: 포토 캐논은 파일런이 가까이 있어야 쏩니다. 캐논마다 가로 5, 세로 3타일 안에 파일런 자리를 적으세요")
    if "power" in m and not cannons:
        bad.append(f"{who}.power: units.gun 이 Protoss Photon Cannon 일 때만 적습니다")
    for role in ("foe", "mix", "bomb", "boss", "target") if k not in ("unseen", "storm") else ():
        if role in m["units"] and stats[m["units"][role]].get("permanent_cloak"):
            bad.append(f"{who}.units.{role}: {m['units'][role]} 은 늘 숨어 있는데 볼 수단이 없어 못 잡습니다. 숨은 적을 잡는 섬은 unseen 입니다")
    if k == "towers" and far(*m["route"]) < 12:
        bad.append(f"{who}.route: 두 끝은 12타일 넘게 떼세요. 앞질러 지을 거리가 있어야 합니다")
    if k == "kite":
        flow = m.get("flow", "burst")
        if flow not in missions.FLOWS or (flow == "drip") != ("gap" in m) or not 4 <= m.get("gap", 4) <= 120:
            bad.append(f"{who}.flow: {', '.join(missions.FLOWS)} 가운데 하나입니다. drip 이면 gap(4~120 바퀴)을 적고, 아니면 지우세요")
        if ("mix" in m["units"]) != ("mix_count" in m):
            bad.append(f"{who}.mix_count: units.mix 와 함께 적습니다. 1~20 입니다")
    for role in ("mark", "foe") if k in ("shelling", "run") else ():
        if role in m["units"] and stats[m["units"][role]].get("permanent_cloak"):
            bad.append(f"{who}.units.{role}: {m['units'][role]} 은 늘 숨어 있어 안 보입니다. 보고 피하는 섬이니 보이는 유닛을 쓰세요")
    if k == "shelling":
        if any(not 1 <= c <= len(m["cells"]) for row in m["drops"] for c in row) or any(len(set(row)) >= len(m["cells"]) for row in m["drops"]):
            bad.append(f"{who}.drops: 칸 번호는 1~{len(m['cells'])} 이고, 한 번에 모든 칸이 터지면 피할 데가 없습니다")
        if m["order"] not in ("turn", "random") or m["order"] == "random" and len(m["drops"]) > 8:
            bad.append(f"{who}.order: turn 이나 random 입니다. random 은 묶음 8개까지입니다")
    if k == "run":
        if len(m["lanes"]) % 2 or len(m["lanes"]) > 16:
            bad.append(f"{who}.lanes: 두 끝을 짝지어 적습니다. 길은 8개까지입니다")
        else:
            boxes = [lane_box(a, b) for a, b in zip(m["lanes"][::2], m["lanes"][1::2])]
            for i, (x, y, w, h) in enumerate(boxes):
                if any(x < x2 + w2 and x2 < x + w and y < y2 + h2 and y2 < y + h for x2, y2, w2, h2 in boxes[:i]):
                    bad.append(f"{who}.lanes: {i + 1}번째 길이 앞의 길과 겹칩니다. 길 상자끼리 떨어져야 저마다 따라다닙니다")
        if far(m["exit"], m["start"]) < 12:
            bad.append(f"{who}.exit: 시작 자리에서 12타일 넘게 떼세요")
    if k == "storm" and "23" not in d["keep_closed"]:
        bad.append(f'{who}: keep_closed 에 "23"(아콘 합체)과 까닭을 적으세요. 둘이 합치면 스톰을 못 쓰고 전멸로 셉니다')
    if k == "towers" and m["cost"] != d["stats"].get(missions.TURRET, {}).get("minerals", stats[missions.TURRET]["minerals"]):
        bad.append(f"{who}.cost: {m['cost']} 이 터렛 값(stats 의 {missions.TURRET}.minerals)과 다릅니다. 같게 적으세요. 모자라면 못 짓고 남으면 화면이 헷갈립니다")
    if "kill" in m.get("score", {}):         # 킬 점수는 적의 destroy_score 로 쌓인다
        worth = sum(stats[m["units"][r]]["destroy_score"] for r in ("target", "boss", "foe", "gun") if r in m["units"] and k != "barrage" or r == "target" and r in m["units"])
        if worth and m["score"]["kill"][0] > worth * 12:
            bad.append(f"{who}.score.kill: 앞 숫자 {m['score']['kill'][0]} 이 너무 큽니다. 이 섬의 적은 한 마리에 {worth} 점쯤입니다")
    if k == "chase" and not 4 <= len(m["runs"]) <= 8:
        bad.append(f"{who}.runs: 4~8개입니다")
    return bad


def lane_box(a, b):
    """run 에서 하나가 오가는 길의 상자. 두 끝에 1타일씩 여유를 둔다."""
    return min(a[0], b[0]) - 1, min(a[1], b[1]) - 1, abs(a[0] - b[0]) + 3, abs(a[1] - b[1]) + 3


def cast(d: dict) -> set[str]:
    """맵에 나오는 유닛 이름."""
    out = set(d.get("room", {}).get("units", {}).values())
    for m in d["missions"]:
        out |= set(missions.names(m)) | set(missions.makes(m)) | {r["unit"] for r in m.get("relief", [])}
        if m["kind"] in missions.BUILDINGS and (m["kind"] != "raid" or m.get("morph")):
            out.add(missions.BUILDINGS[m["kind"]])
        out |= {missions.PYLON} if m.get("power") else set()
        out |= {"brood": {missions.LURKER_EGG}, "minelay": {missions.MINE}, "raid": {missions.COCOON} if m.get("morph") else set()}.get(m["kind"], set())
    return out


def overlaps(d: dict) -> list[str]:
    w, h = d["map"]["size"]
    boxes, bad = [(n if n == "room" else f"missions[{n}]", *s["at"], *s["size"]) for n, s in terrain.places(d)], []
    for n, x, y, a, b in boxes:
        if x < 0 or y < 0 or x + a > w or y + b > h:
            bad.append(f"{n}.at: ({x}, {y}) 에 {a}x{b} 상자를 놓으면 맵 {w}x{h} 밖으로 나갑니다")
    for i, (n, x, y, a, b) in enumerate(boxes):
        for o, x2, y2, a2, b2 in boxes[:i]:
            if x < x2 + a2 and x2 < x + a and y < y2 + b2 and y2 < y + b:
                bad.append(f"{n}.at: {o} 의 상자와 겹칩니다. 트리거가 두 섬을 헷갈립니다. {o} 는 ({x2}, {y2}) 부터 ({x2 + a2}, {y2 + b2}) 까지입니다")
    return bad


# --- 글 ---

JOSA = {"은": ("은", "는"), "이": ("이", "가"), "을": ("을", "를"), "과": ("과", "와"), "으로": ("으로", "로")}


def josa(word: str, kind: str) -> str:
    """받침을 보고 조사를 고른다."""
    last = next((c for c in reversed(word) if c.isalnum()), "")
    if "가" <= last <= "힣":
        tail = (ord(last) - ord("가")) % 28
    else:
        tail = {"0": 1, "1": 8, "3": 1, "6": 1, "7": 8, "8": 8}.get(last, 0)
    return JOSA[kind][0 if tail and not (kind == "으로" and tail == 8) else 1]


class Say:
    """설계에서 글을 꺼내 자리표를 채운다. {foe|을} 처럼 적으면 받침에 맞는 조사가 붙는다."""

    def __init__(self, d: dict):
        self.d = d
        self.base = {"count": rules.length(d), "players": d["players"], "retry": d.get("retry", {}).get("times", 0), "lives": (d.get("revive") or {}).get("lives", 0)}
        self.base.update({"points": d["skills"]["points"]} if d.get("skills") else {}, **{k: d["names"][u] for k, u in d.get("room", {}).get("units", {}).items()})

    def fill(self, text: str, table: dict, where: str) -> str:
        def one(m):
            key, _, tail = m[1].partition("|")
            if key not in table or (tail and tail not in JOSA):
                raise ValueError(f"글 {where} 에 모르는 자리표가 있습니다: {{{m[1]}}}. 쓸 수 있는 것: {', '.join(sorted(table))}")
            return str(table[key]) + (josa(str(table[key]), tail) if tail else "")
        return re.sub(r"\{([^{}]+)\}", one, text)

    def pad(self, pad: dict, part: str = "text") -> str:
        return self.fill(pad[part], {**self.base, "cost": pad["cost"], "kills": pad.get("kills", 0)}, f"skills.pads.{part}")

    def __call__(self, key: str, mission: dict | None = None, number: int = 0, left="") -> str:
        table = {**self.base, "number": number, "left": left}
        if mission:
            table.update({r: "·".join(self.d["names"][x] for x in dict.fromkeys(u if isinstance(u, list) else [u])) for r, u in mission["units"].items()})
            # 사람 수마다 다른 적의 수는 글에 못 적는다. {count} 는 늘 섬의 수다
            table.update({k: v for k, v in mission.items() if isinstance(v, int) and k != "limit" and k not in missions.PARTY.get(mission["kind"], {})})
            if mission.get("limit"):
                table["clock"] = f"{mission.get('limit') // 60}:{mission.get('limit') % 60:02d}"
            table.update({k: self.fill(v, table, f"{mission['id']}.{k}") for k, v in {**mission["text"], **tune.words(self.d, mission)}.items()})
        more = tune.option(self.d) if key == "objectives" else None
        return self.fill(self.d["text"][key] + ("\n\n" + more["objectives"] if more else ""), table, key)


def briefing(d: dict, say: Say) -> str:
    goal = re.sub(r"[\x01-\x08\x0e-\x1f]", "", say("objectives"))      # 대기실은 색이 달라 빼고 넣는다
    who, body = 'Briefing("All players"){\n', [f'\tShow Portrait("{missions.heroes(d["missions"][0])[0]}", 0);\n']
    for i, line in enumerate(d["text"]["briefing"]):
        line = say.fill(line, say.base, f"briefing[{i}]")
        ms = 3000 + 90 * len(line)           # 글자 수만큼 읽을 시간을 준다
        body.append(f'\tText Message("{rules.esc(line)}", {ms});\n\tWait({ms + 500});\n')
    return rules.SEP.join([f'{who}\tMission Objectives("{rules.esc(goal)}");\n}}', who + "".join(body) + "}"])


# --- 조립 ---

def box(p, w, h=None):
    """p 를 가운데로 하는 타일 상자."""
    h = h or w
    return p[0] - w / 2 + .5, p[1] - h / 2 + .5, w, h


def mission_boxes(m: dict, players: int) -> dict[str, tuple]:
    """섬 안에서 트리거가 쓰는 자리. 섬 안 좌표."""
    k, (w, h) = m["kind"], m["size"]
    out = {"zone": (0, 0, w, h), "start": box(m["start"], 5, 3)}
    if "danger" in m:
        out["danger"] = tuple(m["danger"])
    elif m.get("score", {}).get("risk"):
        out["danger"] = box(m["start"], 7)       # 적을 따라다닌다. follow 가 옮긴다
    for key, size in (("den", 3), ("nest", 3), ("well", 2), ("gate", 3)):
        if key in m:
            out[key] = box(m[key], size)
    for key, name, size in (("eggs", "egg", 2), ("runs", "run", 3), ("gates", "gate", 3), ("mines", "mine", 1), ("route", "route", 3), ("mouths", "mouth", 3)):
        out.update({f"{name}{i}": box(p, size) for i, (p, _) in enumerate(placed(m.get(key, [])), 1)})
    for key, name in (("guns", "gun"),) if k == "raid" else (("nests", "nest"),):
        out.update({f"{name}{i}": (p[0], p[1], *foot(m)) for i, (p, _) in enumerate(placed(m.get(key, [])), 1)})
    out.update({f"eye{i}": (x - .5, y - .5, 1, 1) for i, (x, y) in enumerate(missions.eyes(m), 1)})
    out.update({f"swap{i}": box(p, 3, 2) for i, p in enumerate(m.get("swaps", []) if m.get("share") == "pick" else [], 1)})
    if k == "shelling":
        out.update({f"cell{i}": box(p, m["wide"], m["tall"]) for i, (p, _) in enumerate(placed(m["cells"]), 1)})
    if k == "run":
        out["exit"] = box(m["exit"], 4, 3)
        for i, (a, b) in enumerate(zip(m["lanes"][::2], m["lanes"][1::2]), 1):
            out.update({f"lane{i}": lane_box(a, b), f"turn{i}": box(a, 1), f"back{i}": box(b, 1), f"post{i}": box(a, m["touch"])})
    if k in ("chase", "bomber", "towers"):
        out["near"] = box(m["start"], m.get("near", 5))
    if k in ("bomber", "brood"):
        out["hunt"] = box(m["start"], 2)
    if k == "brood":
        out.update({f"hatch{i}": box(m["start"], 2) for i in range(1, players + 1)})
    if k in missions.FLYING:
        out.update({"edge1": (-3, -3, w + 6, 3), "edge2": (-3, h, w + 6, 3), "edge3": (-3, -3, 3, h + 6), "edge4": (w, -3, 3, h + 6)})
    return out


def locations(d: dict) -> dict[str, tuple]:
    room, (w, h), out = d.get("room", {}), d["map"]["size"], {}
    if room:
        ox, oy = room["at"]
        out["room"] = (ox, oy, *room["size"])
        pads = {f"pad{i}": p["at"] for i, p in enumerate((d.get("skills") or {}).get("pads", []), 1)}
        for key, spot in {**{k: room[k] for k in ("tokens", "signal", "caller") if k in room}, **pads}.items():
            x, y, a, b = box(spot, 2 if key == "caller" else 3, 2)
            out[key] = (x + ox, y + oy, a, b)
    for i, m in enumerate(d["missions"], 1):
        ox, oy = m["at"]
        for name, (x, y, a, b) in mission_boxes(m, d["players"]).items():
            if name.startswith("eye") and d["sight"]["mode"] == "all":
                continue
            x0, y0, x1, y1 = max(0, x + ox), max(0, y + oy), min(w, x + ox + a), min(h, y + oy + b)
            if name.startswith("edge") and (x1 - x0 <= 0 or y1 - y0 <= 0):   # 맵 끝에 붙은 쪽은 나갈 데가 없다
                x0, y0, x1, y1 = (0, 0, .5, .5)
            out[f"s{i} {name}"] = (x0, y0, x1 - x0, y1 - y0)
    return out


def foot(m: dict) -> tuple[int, int]:
    """미리 놓는 것이 차지하는 타일"""
    if missions.LAID[m["kind"]][1] == "eggs":
        return 1, 1
    row = unit_facts.table()[missions.laid(m)]
    return row["place_w"], row["place_h"]


def fixed_units(d: dict) -> list[tuple[str, float, float, int, bool]]:
    """미리 놓는 것: (유닛, 픽셀 x, y, 주인, 무적). 좌표는 가운데다. 알, 굴, 방공 건물은 트리거로 못 만드는 것이라 여기서 놓는다."""
    out, room, sign = [], d.get("room", {}), dict(zip(marks(d), BEACONS))

    def put(name, origin, p, owner, safe=True, w=1, h=1):
        out.append((name, (origin[0] + p[0]) * 32 + w * 16, (origin[1] + p[1]) * 32 + h * 16, owner, safe))
    for i, pad in enumerate((d.get("skills") or {}).get("pads", []), 1):
        put(sign.get(f"pad{i}", BEACONS[0]), room["at"], pad["at"], 7)
    if "signal" in room:
        put(sign["signal"], room["at"], room["signal"], 7)
    halls = missions.halls(d)
    if any(spot is None for *_x, spot in halls):
        raise Refused({"자리": [f"room.build: {len(room.get('build', []))}자리뿐입니다. {', '.join(dict.fromkeys(n for n, *_x in halls))} 을 사람마다 하나씩, 모두 {len(halls)}자리가 필요합니다"]})
    for name, p, spot in halls:
        put(name, room["at"], spot, p, True, *missions.FOOT[name])
    for m in d["missions"]:
        if missions.laid(m):                 # 알은 가시에 맞아야 하니 처음부터 무적이 아니다. 건물은 섬에 들어갈 때 푼다
            _role, key, owner = missions.LAID[m["kind"]]
            for p, _least in placed(m[key]):
                put(missions.laid(m), m["at"], p, int(owner[-1]), owner == rules.SYSTEM, *foot(m))
            for spot in m.get("power", []):
                put(missions.PYLON, m["at"], spot, 8, True, 2, 2)
        for key, mark in (("well", "well"), ("exit", "exit")):
            if key in m and mark in sign:
                put(sign[mark], m["at"], m[key], 7)
        if m.get("share") == "pick":
            for spot, hero in zip(m.get("swaps", []), missions.heroes(m)):
                put(sign.get("swap", BEACONS[0]), m["at"], spot, 7)
                put(hero, m["at"], (spot[0], spot[1] - 3), 7)          # 무엇으로 바뀌는지 보이는 견본
    return out


def check_extra(extra: dict, taken, w: int, h: int) -> None:
    if set(extra) - {"locations", "units"}:
        raise ValueError("얹는 자리 파일에는 locations 와 units 만 적습니다")
    for loc in extra.get("locations", []):
        if loc["name"] in taken:
            raise ValueError(f"이미 있는 로케이션 이름입니다: {loc['name']}")
        if not (0 <= loc["x"] and 0 <= loc["y"] and loc["w"] > 0 and loc["h"] > 0 and loc["x"] + loc["w"] <= w and loc["y"] + loc["h"] <= h):
            raise ValueError(f"로케이션 {loc['name']} 이 맵 밖입니다")
    for u in extra.get("units", []):
        if not (0 <= u["x"] < w and 0 <= u["y"] < h):
            raise ValueError(f"유닛 {u['unit']} 이 맵 밖입니다")


def techs(d: dict, stats: dict) -> set[int]:
    """열어 둘 기술: 과제가 쓰는 것과, 조종하는 유닛이 연구 없이 쓰는 것. keep_closed 에 적은 것은 뺀다."""
    out = {t for m in d["missions"] for t in missions.TECHS.get(m["kind"], ())}
    for m in d["missions"]:
        for u in missions.ours(m):
            out |= set(UNITS["born_with"].get(u, []))
    return out - {int(t) for t in d["keep_closed"]}


def buttons(cli, d: dict, stats: dict) -> None:
    """모두 닫고, 섬에서 쓰는 기술과 생산만 연다."""
    people = ",".join(str(p) for p in range(1, d["players"] + 1))
    on = techs(d, stats)
    # 가시는 버로우한 채 나와야 쏜다. 만드는 주인에게 기술이 막혀 있으면 버로우하지 않은 채 나올 수 있다.
    # 러커는 연구 없이 버로우한다. 연구까지 켜면 그 주인의 히드라와 저글링이 스스로 숨을 수 있어 사용 가능만 연다.
    digs = [rules.SYSTEM.split()[-1]] if any("spike" in m["units"] for m in d["missions"]) else []
    for t in range(44):
        who = people if t in on else "none"
        may = ",".join([people] * (t in on) + digs * (t == BURROW)) or "none"
        free = ["--default-costs", "off", "--energy", "0"] if t == 21 and t in on else []     # 리콜은 마력을 안 쓴다
        cli.edit("tech", "set", cli.path, str(t), *free, "--available", may, "--researched", who, "--uses-default", "none")
    for u in range(61):
        cli.edit("upgrade", "set", cli.path, str(u), "--start-level", "0", "--max-level", "0")
    can = {stats[u]["id"] for m in d["missions"] for u in missions.makes(m)}
    # 스캐럽이 막힌 주인의 리버는 게임에서 트리거로 채워지지 않았다. 리버 자체는 막혀 있어도 된다.
    need = {(rules.SYSTEM, missions.AMMO[m["units"]["gun"]][0]) for m in d["missions"] if m["kind"] == "barrage"} | {(o, missions.AMMO[u][0]) for m in d["missions"] for o, u in missions.loaded(m)}
    for u in range(228):
        balls = [people if o == rules.TEAM else o.split()[-1] for o, ball in sorted(need) if stats[ball]["id"] == u]
        who = ",".join([people] * (u in can) + balls) or "none"
        cli.edit("unitdef", "set", cli.path, str(u), "--buildable", who, "--uses-default", "none")


def ground(draft: str, d: dict, where: dict):
    """빈 맵에 섬을 그리고 잰다. (맵, 어긋난 것) 을 돌려준다."""
    (w, h), tileset = d["map"]["size"], d["map"]["tileset"]
    cli = scmap.new_map(draft, w, h, tileset, terrain=terrain.SETS[tileset][1], melee=False)
    terrain.paint(cli, d)
    terrain.rooms(cli, scmap, d)
    faults = terrain.check(cli, scmap, d)
    if not faults:
        keep = [(x - 1, y - 1, a + 2, b + 2) for name, (x, y, a, b) in where.items()
                if not name.endswith((" zone", " danger", "room")) and not re.search(" (edge|eye|lane)", name)]
        for _name, spot in terrain.places(d):
            keep += [(spot["at"][0] + x - 1, spot["at"][1] + y - 1, a + 2, b + 2) for x, y, a, b in terrain.buildings(spot, d)]
        terrain.decorate(cli, scmap, d, keep)
        faults = terrain.check(cli, scmap, d)            # 장식이 길을 막지 않았는지 다시 잰다
    return cli, faults


def survey(d: dict) -> tuple[list[str], list[str]]:
    """맵을 남기지 않고 지형만 잰다."""
    with tempfile.TemporaryDirectory() as tmp:
        cli, faults = ground(os.path.join(tmp, "survey.scx"), d, locations(d))
        return faults, terrain.looks(cli, scmap, d)


def armed(path: str, stats: dict) -> list[str]:
    """저장한 맵에서 안 나오는 유닛을 만드는 트리거, 러커를 만드는 트리거와 리버를 채우는 트리거를 찾아, 게임에서 정말 쏠지 바이트로 본다.

    트리거의 프리셋 번호 M 은 1부터라 게임은 UPRP 의 M-1 자리를 읽는다."""
    chk = compare_maps.load(path)
    trig, uprp, tech, bad = chk["TRIG"], chk["UPRP"], chk["PTEx"], set()
    load_ = {stats[n]["id"]: stats[ball]["id"] for n, (ball, _k) in missions.AMMO.items()}
    ghosts = {stats[n]["id"]: n for n in unmade(stats)}
    may_make = chk["PUNI"]                                 # 플레이어마다 228칸 x 12, 기본값 228칸, 기본값을 쓰는지 228칸 x 12
    for a in (t + 320 + 32 * i for t in range(0, len(trig), 2400) for i in range(64)):
        owner, m, unit, kind = struct.unpack_from("<IIHB", trig, a + 16)
        if kind in (11, 44) and unit in ghosts:            # Create Unit. 건물은 크립이 없거나 주인이 안 가 본 땅이면 못 선다
            bad.add(f"{ghosts[unit]} 은 트리거로 만들어도 게임에 안 나옵니다. 미리 놓아야 합니다")
        if kind == 53 and unit in load_:                   # Modify Unit Hanger Count
            word, ball = ("리버", "스캐럽") if load_[unit] == SCARAB else ("캐리어", "인터셉터")
            for p in range(12) if owner > 11 else [owner]:      # 세력이면 사람마다 본다
                if owner > 11 and chk["OWNR"][p] != 6:
                    continue
                if not may_make[(13 + p) * 228 + load_[unit]] and not may_make[p * 228 + load_[unit]]:
                    bad.add(f"{word}를 채우는 P{p + 1} 에게 {ball} 생산이 막혀 있습니다. {word}가 채워지지 않아 쏘지 못합니다")
        if (kind, unit) != (11, 103):                      # Create Unit with Properties, 러커
            continue
        valid, on = (struct.unpack_from("<H", uprp, 20 * (m - 1) + k)[0] & 2 if 1 <= m <= 64 else 0 for k in (0, 14))
        if not on:
            bad.add(f"러커를 만드는 트리거의 프리셋 {m}번(UPRP {m - 1}번 자리)에 버로우가 없습니다")
        elif not valid:
            bad.add(f"프리셋 {m}번의 버로우에 유효 표시가 없어 게임이 무시합니다. splash-cli 가 오래됐습니다. 새로 빌드하세요")
        # PTEx: 플레이어마다 사용 가능 44칸 x 12, 연구됨 44칸 x 12, 기본값 88칸, 기본값을 쓰는지 44칸 x 12
        may, done, default = (tech[(k + owner) * 44 + BURROW] for k in (0, 12, 26)) if owner < 12 else (0, 0, 0)
        if not may or default:
            bad.add(f"러커를 만드는 P{owner + 1} 에게 버로우 기술이 열려 있지 않습니다")
        elif done:
            bad.add(f"러커를 만드는 P{owner + 1} 에게 버로우가 연구돼 있습니다. 그 주인의 다른 저그(히드라, 저글링)가 스스로 땅에 숨을 수 있습니다. 사용 가능만 켜세요")
    return sorted(bad)


def reread(cli, d: dict, stats: dict, where: dict, fixed: list, extra: str = "") -> list[str]:
    """저장한 맵을 다시 읽어 설계와 견준다. 모의가 본 수치와 게임이 볼 수치가 같아야 한다."""
    bad, keys = [], {"체력": "hp", "방패": "shields", "방어력": "armor", "생산 시간": "build_time", "미네랄": "minerals", "가스": "gas"}
    for unit in sorted(cast(d)):
        rows = dict(re.findall(r"^\s*(\S[^:\n]*?)\s*: (.*)$", cli.run("unitdef", "get", cli.path, unit), re.M))
        if rows.get("표시 이름", "").rpartition(" [")[0] != d["names"][unit]:
            bad.append(f"names.{unit}: 설계는 {d['names'][unit]}, 맵은 {rows.get('표시 이름')}")
        for label, key in keys.items():
            want = d["stats"].get(unit, {}).get(key, stats[unit][key])
            have = int(re.match(r"\d+", rows[label])[0]) if rows["기본값"] == "아니오" else stats[unit][key]
            if have != want:
                bad.append(f"stats.{unit}.{key}: 설계는 {want}, 맵은 {have}")
    placed_ = [(u["type_name"], u["x"], u["y"], u["owner"]) for u in cli.units()]
    bad += [f"미리 놓은 유닛이 다릅니다: {n} ({x:.0f}, {y:.0f}) P{o}" for n, x, y, o, _s in fixed if (n, int(x), int(y), o) not in placed_]
    seen = {n.strip(): tuple(map(int, box)) for *box, n in re.findall(r"\((\d+), (\d+)\) - \((\d+), (\d+)\)\s+\(.*?\)\s+(.+)", cli.run("location", "list", cli.path))}
    bad += [f"로케이션이 다릅니다: {n} {seen.get(n)}" for n, (x, y, a, b) in where.items() if seen.get(n) != tuple(int(v * 32) for v in (x, y, x + a, y + b))]
    want, have = [row for rows in tune.memory(d, stats) for row in rows] + tune.read(rules.fill(extra, d)), tune.read(cli.trigger_text())
    if sorted(want) != sorted(have):
        bad.append(f"options: EUD 로 적을 칸은 {len(want)}개인데 맵에는 {len(have)}개이거나 값이 다릅니다")
    return bad + armed(cli.path, stats)


def build(out: str, d: dict, stats: dict, extra_triggers: str = "", extra_objects: dict | None = None, draft_only: bool = False) -> list[str]:
    """맵을 만든다. draft_only 면 지형이 어긋나도 끝까지 만들고 이름에 쓰지 말라고 적는다. 어긋난 것을 돌려준다."""
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    say, more = Say(d), extra_objects or {}
    (w, h), n, tileset = d["map"]["size"], d["players"], d["map"]["tileset"]
    where = locations(d)
    check_extra(more, where, w, h)
    if len(where) + len(more.get("locations", [])) > 254:
        raise Refused({"자리": [f"missions: 로케이션이 {len(where) + len(more.get('locations', []))}개입니다(254개까지). 섬이나 runs·eggs·gates 를 줄이세요"]})
    clash = tune.judge(d, stats, rules.fill(extra_triggers, d), more)
    if clash:
        raise Refused({"선택 항목": clash})
    logic = rules.Rules(d, say, [tune.write(rows) for rows in tune.memory(d, stats)]).build(extra_triggers)
    fixed = fixed_units(d)
    # 임시 폴더에서 만들고 다 된 것만 옮긴다. CLI 가 파일 이름으로 임시 자리를 잡아, 초안
    # 이름이 같으면 나란히 돌린 다른 실행과 부딪친다.
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(out))) as tmp:
        draft = os.path.join(tmp, os.path.basename(tmp) + ".scx")
        cli, faults = ground(draft, d, where)
        if faults and not draft_only:
            raise Refused({"지형": faults})
        cli.set_map_name(("[쓰지 마세요] " if draft_only else "") + d["title"], "\n".join([d["description"], *([tune.option(d)["description"]] if tune.option(d) else [])]).replace("\n", "\r\n"))
        scmap.setup_usemap_players(cli, n, [7, 8], "terran", "zerg")
        cli.edit("player", "set", draft, "8", "--force", "3")
        for i, name in enumerate(d["text"]["forces"], 1):
            cli.edit("force", "set", draft, str(i), "--name", name)
        for name, (x, y, a, b) in where.items():
            cli.edit("location", "add", draft, *(str(int(v * 32)) for v in (x, y, x + a, y + b)), "--name", name)

        # 하나라도 정한 유닛은 기본값이 꺼지므로 나머지 칸도 설치본 값으로 채운다.
        for unit in sorted(cast(d) | set(d["stats"])):
            args = []
            if unit in d["stats"]:
                row = {**stats[unit], **d["stats"][unit]}
                for key in STATS:
                    args += ["--" + key.replace("_", "-"), str(row[key])]
            cli.edit("unitdef", "set", draft, unit, *args, "--name", d["names"].get(unit, unit))
        for key, beacon in zip(marks(d), BEACONS):
            name = say.pad(d["skills"]["pads"][int(key[3:]) - 1], "name") if key.startswith("pad") else d["text"]["marks"][key]
            cli.edit("unitdef", "set", draft, beacon, "--name", name)
        cli.edit("unitdef", "sync-weapons", draft, cli.install)
        cli.edit("preset", "set", draft, "0", "--burrowed", "on")     # CLI 는 0부터, 트리거는 1부터 센다. 트리거의 1번이 이 자리다
        buttons(cli, d, stats)

        base = d.get("room") or d["missions"][0]
        cx, cy = next(base[k] for k in ("caller", "tokens", "start") if k in base) if "size" in base else (0, 0)
        for p in [*range(1, n + 1), 7, 8]:
            cli.place("Start Location", base["at"][0] + cx, base["at"][1] + cy + 1, owner=p)
        for name, x, y, owner, safe in fixed:
            at = len(cli.units()) if safe else 0
            cli.edit("unit", "place", draft, name, str(int(x)), str(int(y)), "--owner", str(owner))
            if safe:
                cli.edit("unit", "set", draft, str(at), "--invincible", "on")
        for loc in more.get("locations", []):
            cli.edit("location", "add", draft, *(str(v * 32) for v in (loc["x"], loc["y"], loc["x"] + loc["w"], loc["y"] + loc["h"])),
                     "--name", loc["name"])
        for u in more.get("units", []):
            at = len(cli.units())
            cli.place(u["unit"], u["x"], u["y"], owner=u["owner"])
            if u.get("invincible"):
                cli.edit("unit", "set", draft, str(at), "--invincible", "on")
        if d["sight"]["mode"] == "all":
            scmap.reveal_for_all(cli, n, spacing=16)
        cli.apply_triggers(logic)
        cli.apply_briefing(briefing(d, say))
        fix_names.apply(draft)     # 지은 이름이 게임에 나오게 한다. 능력치와 무기 피해는 그대로다
        if not cli.roundtrip():
            raise CliError("다시 저장했더니 CHK 가 달라졌습니다")
        wrong = reread(cli, d, stats, where, fixed, extra_triggers)
        if wrong:
            raise CliError("저장한 맵이 설계와 다릅니다:\n  - " + "\n  - ".join(wrong))
        spawn_spots.nudge(draft)   # 벽 그림이 만들 때마다 달라 적이 나오는 자리가 걸릴 수 있다
        os.replace(draft, out)
    return faults


# --- 명령줄 ---

def guide() -> str:
    out = ["설계 파일이 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다.", "NOTES.md 의 '새 맵을 설계하는 순서' 를 따라 JSON 하나를 쓰고 --design 으로 주세요.", "", "정할 것(자세한 꼴과 값은 --fields):"]
    out += [f"  {k:13s} {v[3]}" for k, v in form.TOP.items() if "." not in k]
    out += ["", "과제 종류와 폭은 --kinds, 바닥은 --tilesets, 유닛은 --units 로 봅니다. 과제: " + ", ".join(SPEC)]
    return "\n".join(out)


def fields() -> str:
    """설계 파일의 칸을 모두 표로. NOTES 의 표도 이것을 옮긴 것이다."""
    head = ["| 칸 | 꼴 | 쓸 수 있는 값 | 필요 | 뜻 |", "|---|---|---|---|---|"]
    out = ["**맨 바깥**", ""] + head + form.table(form.TOP)
    out += ["", "**섬 하나** (`missions` 의 한 줄). 좌표는 섬의 왼쪽 위가 (0, 0) 이다.", ""] + head + form.table(form.MISSION)
    out += ["", "**선택 항목 `options.eud_islands.islands` 의 한 줄.** 무엇인지는 '선택 항목' 절에 있다.", ""] + head + form.table(form.TUNE)
    out += ["", "**과제마다 더 적는 칸.** `units` 의 역할은 표 첫 줄에 있다.", ""] + head
    for kind, spec in SPEC.items():
        out.append(f"| **{kind}** | | | | {spec['what']}. 역할: {', '.join(f'`{r}`' + ('(빼도 됨)' if len(v) > 2 else '') for r, v in spec['roles'].items())} |")
        out += form.table({k: v for k, v in form.mission_fields(kind).items() if k not in form.MISSION})
    out += ["", "**`skills.pads` 의 한 줄** (발판 하나).", ""] + head + form.table(form.PAD)
    out += ["", "**`text`** (섬과 상관없는 글. 이 맵에서 쓰이는 것만 적는다. 무엇이 쓰이는지는 `--check` 가 알려 준다)", "", "| 칸 | 언제, 무엇 |", "|---|---|"] + [f"| `text.{k}` | {v} |" for k, v in TEXTS.items()]
    out += ["", f"**`sounds`** (이 맵에서 쓰이는 것만). 고를 것: {', '.join(UNITS['sounds'])}", "", "| 칸 | 언제 |", "|---|---|"]
    return "\n".join(out + [f"| `sounds.{k}` | {v} |" for k, v in SOUNDS.items()])


def tilesets() -> str:
    out = []
    for n, (name, void, ground_, soft) in terrain.SETS.items():
        out += [f"{n} {name}: 못 걷는 바탕 {void}, 섬 바닥 {ground_}(건물 지을 수 있음)"]
        out += [f"    {k:14s} {'건물 지을 수 있음' if ok else '건물 못 지음'}  {look}" for k, (ok, look) in soft.items()]
        out += [f"    쓰지 않는 것(가장자리가 길을 막음): {terrain.RIMS[n]}"]
    return "\n".join(out)


def units(kind: str) -> str:
    """그 과제의 역할마다 쓸 수 있는 유닛. 능력치는 설치본 값이라 stats 로 고칠 출발점이다."""
    if kind not in SPEC:
        raise ValueError(f"모르는 과제 {kind}. 쓸 수 있는 것: {', '.join(SPEC)}")
    out = [f"{kind}: {SPEC[kind]['what']}", "    (속도 픽셀/프레임, 사거리 타일, 간격 프레임. 피해·속도는 바꿀 수 없다. 사거리와 간격은 선택 항목 eud_islands 로만 바꾼다)"]
    ghosts = unmade(unit_stats())
    for role, (want, what, *_free) in SPEC[kind]["roles"].items():
        out.append(f"  {role}: {what}")
        for name, row in unit_stats().items():
            if fits(row, want) or name in UNITS["never"] and "any" not in want or row["id"] > 105 and not {"any", "building"} & set(want) or name in ghosts and missions.LAID.get(kind, ("",))[0] != role or not row["hp"] or stuck(kind, role, name, row) and rooted(name, row):
                continue
            speed = pace(name, row)
            guns = [f"{ko} {row[k + '_damage']}x{max(1, row[k + '_hits'])} 사거리 {row[k + '_range'] / 32:.0f}" for k, ko in (("ground", "지상"), ("air", "공중")) if row[k + "_damage"]]
            out.append(f"    {name:34s} 체력 {row['hp']}+{row['shields']} 방어 {row['armor']} 속도 {speed:.1f} 킬 점수 {row['destroy_score']} {', '.join(guns)}")
    return "\n".join(out)


def kinds() -> str:
    out = []
    for k, s in SPEC.items():
        out += [f"{k}: {s['what']}", f"    요령  {s['trick']}"]
        out += [f"    유닛  {r}: {what}" + (f" [{', '.join(c['any'])}]" if "any" in c else "") for r, (c, what, *_free) in s["roles"].items()]
        own = {**s["spots"], **s["numbers"], **form.EXTRA.get(k, {})}
        out += [f"    칸    {r}: {why} ({form.TYPES[t][1]}{', ' + allowed if allowed else ''}{'' if need else ', 빼도 됨'})"
                for r, (t, need, allowed, why) in form.mission_fields(k).items() if r in own or r == "target_hp"]
        out += [f"    고치기  어려움: {missions.KNOBS[k][0]} / 걸리는 시간: {missions.KNOBS[k][1]}"]
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일(JSON). 꼭 있어야 한다")
    ap.add_argument("--options", metavar="조각.json", help="선택 항목(options)만 적은 파일. 설계에 얹는다")
    ap.add_argument("--fields", action="store_true", help="설계 파일의 칸을 모두 보여 준다")
    ap.add_argument("--kinds", action="store_true", help="과제 종류마다 정할 것과 폭을 보여 준다")
    ap.add_argument("--tilesets", action="store_true", help="타일셋마다 쓸 수 있는 바닥을 보여 준다")
    ap.add_argument("--units", metavar="과제", help="그 과제의 역할마다 쓸 수 있는 유닛을 보여 준다")
    ap.add_argument("--check", action="store_true", help="맵을 남기지 않고 설계, 지형, 난이도를 잰다")
    ap.add_argument("--draft", action="store_true", help="떨어져도 눈으로 볼 맵을 <이름>-draft.scx 로 남긴다")
    ap.add_argument("--unit", action="append", default=[], metavar="섬.역할=유닛", help="설계의 유닛 하나를 바꿔 본다")
    ap.add_argument("--unlike", action="append", default=[], metavar="설계.json", help="앞서 만든 설계. 이것과도 닮지 않았는지 본다")
    ap.add_argument("--games", type=int, help="난이도를 셀 때 섬마다 되풀이할 수. 안 적으면 24")
    ap.add_argument("--extra-triggers", help="레시피 트리거 뒤에 붙일 트리거 글")
    ap.add_argument("--extra-objects", help="더 놓을 로케이션·유닛 (JSON)")
    args = ap.parse_args(argv)
    try:
        for on, show in ((args.fields, fields), (args.kinds, kinds), (args.tilesets, tilesets), (args.units, lambda: units(args.units))):
            if on:
                print(show())
                return 0
        if not args.design:
            print(guide(), file=sys.stderr)
            return 2
        make(args)
    except (ValueError, KeyError, OSError, CliError) as e:
        print(f"실패: {type(e).__name__ + ' ' if isinstance(e, KeyError) else ''}{e}", file=sys.stderr)
        return 1
    return 0


def make(args) -> None:
    import balance
    d, stats = load(args.design), unit_stats()
    if args.options:
        piece = load(args.options)
        if set(piece) != {"options"} or "options" in d:
            raise ValueError("--options 파일에는 options 만 적고, 설계에는 options 가 없어야 합니다")
        d.update(piece)
    faults = form.check(d)
    if faults:
        raise Refused({"형식": faults})
    before = cast(d)
    for pair in args.unit:
        spot, sep, unit = pair.partition("=")
        m = next((m for m in d["missions"] if m["id"] == spot.partition(".")[0]), None)
        if not sep or not m or spot.partition(".")[2] not in m["units"]:
            raise ValueError(f"--unit 은 섬.역할=유닛 꼴입니다: {pair}")
        m["units"][spot.partition(".")[2]] = unit.strip()
    for gone in before - cast(d):            # 바꿔서 맵에 안 나오게 된 유닛의 능력치와 이름도 함께 뺀다
        d["stats"].pop(gone, None)
        d["names"].pop(gone, None)
    groups = {"구성": shape(d, stats), "선택 항목": [], "닮음": []}
    if not groups["구성"]:                   # 유닛과 섬이 맞아야 무기를 견줄 수 있다
        groups["선택 항목"] = tune.judge(d, stats)
    examples = os.path.join(HERE, "examples")
    for path in [os.path.join(examples, f) for f in sorted(os.listdir(examples)) if f.endswith(".json")] + args.unlike:
        other = load(path)                   # 얹는 자리를 적은 JSON 은 설계가 아니다. 예시를 그대로 만들 때는 저와 견주지 않는다
        if "missions" in other and os.path.realpath(path) != os.path.realpath(args.design):
            groups["닮음"] += [] if d.get("bend", {}).get("similar") else likeness.judge(d, other, os.path.basename(path))
    tips = []
    # 한 가지가 틀려도 나머지를 함께 잰다. 구성이 틀려 잴 수 없는 것만 건너뛴다.
    try:
        rules.Rules(d, Say(d)).build()
        table = balance.measure(d, stats, args.games or 24)
        print(balance.report(d, table), flush=True)
        groups["난이도"], more = balance.judge(d, table)
        tips = (taste(d) + unsure(d, stats) if not groups["구성"] else []) + more
    except (KeyError, TypeError, IndexError, ZeroDivisionError, StopIteration, ValueError) as e:
        if not groups["구성"] and not groups["선택 항목"]:
            raise
        groups["난이도"] = [f"구성이 틀려 재지 못했습니다({e})"]
    try:
        groups["지형"], more = survey(d) if args.check or any(groups.values()) else ([], [])
        tips += more
    except (KeyError, IndexError, CliError) as e:
        if not groups["구성"]:
            raise
        groups["지형"] = [f"구성이 틀려 재지 못했습니다({e})"]
    if tips:
        print("알림 (거절은 아닙니다)\n  - " + "\n  - ".join(tips), flush=True)
    if not groups["구성"]:
        print(tally(d))
    failed = Refused(groups)
    extra = ""
    if args.extra_triggers:
        with open(args.extra_triggers, encoding="utf-8") as f:
            extra = f.read()
    more = load(args.extra_objects) if args.extra_objects else None
    if failed.faults:
        if args.draft and args.out:
            path = args.out[:-4] + "-draft.scx"
            try:
                build(path, d, stats, extra, more, draft_only=True)
                print(f"검사에 떨어졌습니다. 눈으로만 볼 맵: {path}")
            except (KeyError, TypeError, IndexError) as e:      # 빠진 칸이 있으면 초안도 못 만든다. 무엇이 빠졌는지는 거절에 있다
                print(f"빠진 칸이 있어 볼 맵도 만들지 못했습니다({e})", file=sys.stderr)
        raise failed
    if args.check or not args.out:
        print("모두 통과했습니다")
        return
    build(args.out, d, stats, extra, more)
    if tune.option(d):
        print(tune.notice(d, stats))
    print(f"만들었습니다: {args.out}")


if __name__ == "__main__":
    sys.exit(main())
