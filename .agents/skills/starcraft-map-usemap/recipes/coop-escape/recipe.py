#!/usr/bin/env python3
"""설계 파일을 받아 섬 탈출 협동 컨트롤 맵을 만든다. 정해진 맵은 없다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py                                   # 무엇을 정해야 하는지
    python3 recipe.py --kinds                           # 과제 종류마다 정할 것과 폭
    python3 recipe.py --design my.json --check          # 맵을 만들지 않고 설계와 난이도만 본다
    python3 recipe.py --design my.json out.scx

설계하는 순서와 기댈 자료는 NOTES.md 에 있다. examples/ 는 보고 배우는 것이지 기본값이 아니다.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import missions  # noqa: E402
import rules  # noqa: E402
import scmap  # noqa: E402
import terrain  # noqa: E402
from missions import SPEC, placed  # noqa: E402
from scmap import CliError  # noqa: E402

STATS = ("hp", "shields", "armor", "minerals", "gas", "build_time")
# 바닥 표시. 이름은 종류마다 하나라 쓰임마다 다른 종류를 쓴다.
PADS = {"shield": "Terran Beacon", "heal": "Protoss Beacon", "signal": "Zerg Beacon", "well": "Protoss Flag Beacon"}
TOP = {
    "title": "맵 이름", "description": "로비에서 보이는 설명", "concept": "컨셉 한 문장: 플레이어가 처한 상황",
    "choices": "플레이어가 계속 하는 고민 두세 가지", "players": "사람 수 1~6", "map": "size, tileset, seed, ground(바닥과 문턱)",
    "room": "기술 방: at, size, land, tokens, shield, heal, signal, caller, build, units", "skills": "points(기술병 값), shield_ticks(무적 바퀴)",
    "stats": "유닛마다 바꿀 체력·방패·방어력·비용", "names": "유닛마다 보이는 이름", "missions": "섬 목록. 놓인 차례가 푸는 차례",
    "text": "섬과 상관없는 글", "sounds": "때마다 부를 소리", "keep_closed": "일부러 막은 기술과 까닭",
    "intro_ticks": "첫 섬까지 기다리는 바퀴", "hold_ticks": "섬에 들어가 묶여 있는 바퀴",
}
TEXTS = {
    "objectives": "목표창(F2). 이기는 법과 지는 법", "briefing": "시작 전 브리핑. 줄마다 한 번에 나온다", "intro": "게임이 시작되자마자",
    "stage": "섬에 들어갈 때. {number} {title} {goal} {tip}", "token": "점수가 차서 기술병을 받을 때", "shield": "누가 무적을 썼을 때",
    "heal": "누가 회복을 썼을 때", "room": "리콜 섬에서 적이 나올 방이 정해졌을 때", "well_good": "샘에서 마력을 채웠을 때",
    "well_bad": "샘에서 죽었을 때", "three": "신호 셋", "two": "신호 둘", "one": "신호 하나", "go": "신호 시작",
    "wiped": "섬에서 모두 죽었을 때. {title} {lost}", "timeout": "시간이 다 됐을 때. {title} {lost}", "won": "모든 섬을 빠져나왔을 때",
    "board": "점수판 제목", "forces": "세력 이름 셋(사람, 표시, 적)", "pads": "발판 이름 shield, heal, signal, well",
}
MISSION_TEXTS = {"title": "섬 이름", "goal": "할 일 한 줄", "tip": "요령 한 줄", "lost": "졌을 때 왜 졌는지, 다음에 뭘 할지"}
SOUNDS = {"enter": "섬에 들어갈 때", "token": "기술병을 받을 때", "shield": "무적", "heal": "회복", "warn": "경고", "good": "샘 성공",
          "bad": "샘 실패", "count": "신호", "lose": "패배", "win": "승리"}


class Refused(ValueError):
    """설계가 최소 품질에 못 미친다. faults 에 까닭과 고칠 방향이 있다."""

    def __init__(self, faults):
        super().__init__("설계를 이대로는 맵으로 만들지 않습니다:\n  - " + "\n  - ".join(faults))
        self.faults = faults


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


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
    for row in out.values():
        row["armed"] = bool(row["ground_damage"] or row["air_damage"])
    return out


# --- 설계 확인 ---

def fits(row: dict, need: dict) -> str:
    """유닛이 역할에 맞지 않는 까닭. 맞으면 빈 글."""
    if "any" in need:
        return "" if row["name"] in need["any"] else "쓸 수 있는 것은 " + ", ".join(need["any"])
    label = {"flyer": "나는 유닛", "armed": "공격하는 유닛", "ground_range": "지상 사거리", "air_range": "공중 사거리", "ground_damage": "지상 피해"}
    for key, want in need.items():
        base = key[4:] if key[:4] in ("min_", "max_") else key
        have = row.get(base) or 0
        if key.startswith("min_") and have < want or key.startswith("max_") and have > want:
            return f"{label[base]} {have} (필요: {want} {'이상' if key[1] == 'i' else '이하'})"
        if key == base and bool(have) != want:
            return f"{label[base]}이라서" if have else f"{label[base]}이 아니라서"
    return ""


def shape(d: dict, stats: dict) -> list[str]:
    """빠진 칸, 모르는 칸, 폭을 벗어난 값, 역할에 안 맞는 유닛, 원본의 핵심을 벗어난 것."""
    bad = [f"빠진 칸 {k}: {v}" for k, v in TOP.items() if k not in d] + [f"모르는 칸 {k}" for k in d if k not in TOP]
    if bad:
        return bad
    bad += [f"text 에 빠진 글 {k}: {v}" for k, v in TEXTS.items() if not d["text"].get(k)]
    bad += [f"text 에 모르는 글 {k}" for k in d["text"] if k not in TEXTS]
    bad += [f"sounds 에 빠진 소리 {k}: {v}" for k, v in SOUNDS.items() if k not in d["sounds"]]
    bad += [f"소리 {v} 는 스타에 없습니다. 쓸 수 있는 것: {', '.join(UNITS['sounds'])}" for v in d["sounds"].values() if v not in UNITS["sounds"]]
    if not 1 <= d["players"] <= 6:
        bad.append("players 는 1~6 입니다. 7, 8번은 표시와 적이 씁니다")
    if len(d["choices"]) < 2 or not d["concept"].strip():
        bad.append("concept 와 choices(두 가지 이상)를 먼저 적으세요. 넣는 것마다 여기에 비춰 봅니다")
    if not 300 <= d["skills"]["points"] <= 1500 or not 6 <= d["skills"]["shield_ticks"] <= 36:
        bad.append("skills: points 는 300~1500, shield_ticks 는 6~36 바퀴입니다. 무적이 길면 컨트롤이 필요 없어집니다")
    if not 24 <= d["hold_ticks"] <= 80 or not 24 <= d["intro_ticks"] <= 400:
        bad.append("hold_ticks 는 24~80, intro_ticks 는 24~400 바퀴입니다")
    w, h = d["map"]["size"]
    if w not in terrain.SIZES or h not in terrain.SIZES or d["map"]["tileset"] not in terrain.SETS:
        return bad + [f"map.size 는 {terrain.SIZES} 중에서, tileset 은 {sorted(terrain.SETS)} 중에서 고르세요"]
    soft = terrain.SETS[d["map"]["tileset"]][3]
    for where, spot in [("map", d["map"]), *terrain.places(d)]:
        for name, low in spot.get("ground", []):
            if name not in soft or not -.9 <= low <= .9:
                bad.append(f"{where}.ground: {name} {low}. 이 타일셋에서는 {', '.join(soft)} 와 문턱 -0.9~0.9 를 씁니다")
    if not 8 <= len(d["missions"]) <= 16:
        bad.append(f"섬이 {len(d['missions'])}개입니다. 8~16개로 하세요. 섬마다 다른 조작을 하며 이어 가는 길이가 이 놀이의 핵심입니다")
    ids = [m.get("id") for m in d["missions"]]
    if len(set(ids)) != len(ids) or "room" in ids:
        bad.append("섬 id 는 서로 달라야 하고 room 은 쓸 수 없습니다")
    kinds = [m.get("kind") for m in d["missions"]]
    if set(kinds) - set(SPEC):
        return bad + [f"모르는 과제 {k}. 쓸 수 있는 것: {', '.join(SPEC)}" for k in set(kinds) - set(SPEC)]
    if len(set(kinds)) < min(8, len(kinds)):
        bad.append(f"과제 종류가 {len(set(kinds))}가지뿐입니다. 8가지 이상 쓰세요. 숫자만 바꾼 같은 과제가 되풀이됩니다")
    for k in {k for k in kinds if kinds.count(k) > 1}:
        same = [m for m in d["missions"] if m["kind"] == k]
        if len(same) > 2 or len({m["units"].get("hero") for m in same}) < len(same) or any(a == b == k for a, b in zip(kinds, kinds[1:])):
            bad.append(f"과제 {k} 가 되풀이됩니다. 두 번까지, 떨어뜨려서, 조종하는 유닛을 바꿔 쓰세요")
    for m in d["missions"]:
        bad += one_mission(d, m, stats)
    bad += [f"names 에 이름이 없습니다: {u}" for u in sorted(cast(d)) if not d["names"].get(u)]
    bad += [f"stats 에 모르는 유닛이나 칸이 있습니다: {u}" for u, s in d["stats"].items() if u not in stats or set(s) - set(STATS)]
    return bad + overlaps(d)


def one_mission(d: dict, m: dict, stats: dict) -> list[str]:
    spec, who, bad = SPEC[m["kind"]], f"섬 {m['id']}", []
    need = {"id", "kind", "at", "size", "land", "start", "units", "limit", "score", "text", *spec["spots"], *spec["numbers"]}
    extra = {"ground", "danger", "squad", "target_hp", "near", "relief", "morph", "cost"}
    if set(m) - need - extra or need - set(m):
        return [f"{who}: 모르는 칸 {', '.join(sorted(set(m) - need - extra)) or '없음'} / 빠진 칸 {', '.join(sorted(need - set(m))) or '없음'}"]
    bad += [f"{who}: 글 {k} 이 비었습니다: {v}" for k, v in MISSION_TEXTS.items() if not m["text"].get(k)]
    if set(m["units"]) != set(spec["roles"]):
        return bad + [f"{who}: units 에는 {', '.join(spec['roles'])} 를 적습니다"]
    for role, (want, what) in spec["roles"].items():
        name = m["units"][role]
        why = fits(stats[name], want) if name in stats else "없는 유닛"
        if name in UNITS["never"]:
            why = UNITS["never"][name]
        if why:
            bad.append(f"{who}: {role} 에 {name} 을 쓸 수 없습니다({why}). {role} 은 {what} 입니다")
    mine = {m["units"][r] for r in ("hero", "helper") if r in m["units"]}
    if mine & (set(m["units"][r] for r in m["units"]) - mine):
        bad.append(f"{who}: 사람과 적이 같은 유닛이면 구별이 안 됩니다")
    for name, (low, high, what) in spec["numbers"].items():
        for v in m[name] if isinstance(m[name], list) else [m[name]]:
            if not low <= v <= high:
                bad.append(f"{who}: {name} {v}. {low}~{high} 로 하세요 ({what})")
    if not all(1 <= v <= 4 for v in rules.scale(m.get("squad", 1), 2)):
        bad.append(f"{who}: squad(한 사람이 받는 유닛 수)는 1~4 입니다. 하나로 못 푸는 과제에서 혼자일 때만 늘리려면 [3, 1] 처럼 적으세요")
    cw, ch = m["size"]
    for key, (least, what) in spec["spots"].items():
        many = isinstance(m[key][0], list)
        if many and len(m[key]) < least:
            bad.append(f"{who}: {key} 가 {least}개 이상 있어야 합니다 ({what})")
        for p in m[key] if many else [m[key]]:
            if not (1 <= p[0] <= cw - 2 and 1 <= p[1] <= ch - 2):
                bad.append(f"{who}: {key} {p} 가 섬 상자({cw}x{ch}) 밖입니다")
    if not 60 <= m["limit"] <= 420:
        bad.append(f"{who}: limit 은 60~420초입니다. 숨어 버텨 판이 안 끝나는 것만 막으면 되니 넉넉히 두세요")
    if m["score"]["kill"][1] < 1 or m["score"].get("risk") and "danger" not in m and m["kind"] not in ("chase", "bomber", "towers"):
        bad.append(f"{who}: 잡았을 때 점수가 있어야 하고, risk 를 주려면 danger 상자가 있어야 합니다")
    return bad + special(m, who, stats, d)


def far(a, b) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** .5


def special(m: dict, who: str, stats: dict, d: dict) -> list[str]:
    """종류마다 어긋나면 과제가 성립하지 않는 것."""
    bad, k = [], m["kind"]

    def hp(name):
        return {**stats[name], **d["stats"].get(name, {})}["hp"]
    foes = [m[x] for x in ("den", "nest") if x in m] + [p[:2] for x in ("gates",) for p in m.get(x, [])]
    for p in foes:
        if far(p, m["start"]) < 8:
            bad.append(f"{who}: 적 자리 {p} 가 시작 자리에서 {far(p, m['start']):.0f}타일입니다. 8타일 넘게 떼세요. 풀리자마자 맞습니다")
    if k == "bait":
        low = rules.scale(m["spikes"], d["players"])[0] * 20
        if low < hp(m["units"]["target"]):
            bad.append(f"{who}: 혼자일 때 가시 피해가 {low} 인데 알 체력은 {hp(m['units']['target'])} 입니다. 알이 매 바퀴 회복하므로 한 번에 깨져야 합니다")
        for p, _ in placed(m["eggs"]):
            if not 2 <= far(p, m["nest"]) <= 5:
                bad.append(f"{who}: 알 {p} 은 가시 자리에서 2~5타일이어야 끌어온 가시에 맞습니다")
    if k == "recall":
        spots = [p for p, _ in placed(m["nests"])] + [m["start"]]
        if not 3 <= len(m["nests"]) <= 4 or len(m["nests"]) != len(m["mouths"]):
            bad.append(f"{who}: 굴은 3~4개, mouths 는 굴과 같은 수입니다")
        if min(far(a, b) for i, a in enumerate(spots) for b in spots[:i]) < 13:
            bad.append(f"{who}: 굴끼리, 굴과 시작 자리는 13타일 넘게 떼세요. 시즈 사거리 12 안이면 한자리에서 다 부숩니다")
    if k == "raid":
        relief = m.get("relief", [])
        if not relief or any(r["left"] >= len(m["guns"]) or not stats.get(r["unit"], {}).get("flyer") for r in relief):
            bad.append(f"{who}: relief 에 [남은 건물 수, 공중 지원군, 수] 를 하나 이상 적으세요. left 는 건물 수보다 작아야 합니다")
        if set(m.get("morph", [])) - set(missions.MORPHS) or m.get("morph") and m["units"]["hero"] != "Zerg Mutalisk":
            bad.append(f"{who}: morph 는 뮤탈리스크일 때 {', '.join(missions.MORPHS)} 중에서 고릅니다")
        if any(p[2:] and p[2] > 1 for p in m["guns"][:3]):
            bad.append(f"{who}: 건물 앞의 셋은 혼자일 때도 있어야 합니다")
    if k == "towers" and far(*m["route"]) < 12:
        bad.append(f"{who}: route 두 끝은 12타일 넘게 떼세요. 앞질러 지을 거리가 있어야 합니다")
    if k == "towers" and not m.get("cost"):
        bad.append(f"{who}: cost(터렛 값)를 적으세요. 바퀴마다 이만큼 채워 줍니다")
    if k == "chase" and not 4 <= len(m["runs"]) <= 8:
        bad.append(f"{who}: runs 는 4~8개입니다")
    return bad


def cast(d: dict) -> set[str]:
    """맵에 나오는 유닛 이름."""
    out = {d["room"]["units"][k] for k in ("token", "signal")}
    for m in d["missions"]:
        out |= set(m["units"].values()) | set(missions.makes(m)) | {r["unit"] for r in m.get("relief", [])}
        if m["kind"] in missions.BUILDINGS and (m["kind"] != "raid" or m.get("morph")):
            out.add(missions.BUILDINGS[m["kind"]])
        out |= {"brood": {missions.LURKER_EGG}, "minelay": {missions.MINE}, "raid": {missions.COCOON} if m.get("morph") else set()}.get(m["kind"], set())
    return out


def overlaps(d: dict) -> list[str]:
    w, h = d["map"]["size"]
    boxes, bad = [(n, *s["at"], *s["size"]) for n, s in terrain.places(d)], []
    for n, x, y, a, b in boxes:
        if x < 0 or y < 0 or x + a > w or y + b > h:
            bad.append(f"{n}: at {x},{y} 크기 {a}x{b} 가 맵 {w}x{h} 밖입니다")
    for i, (n, x, y, a, b) in enumerate(boxes):
        for o, x2, y2, a2, b2 in boxes[:i]:
            if x < x2 + a2 and x2 < x + a and y < y2 + b2 and y2 < y + b:
                bad.append(f"{n} 과 {o} 의 상자가 겹칩니다. 트리거가 두 섬을 헷갈립니다")
    if len({(b[3], b[4]) for b in boxes}) < 5:
        bad.append("섬 크기가 거의 같습니다. 과제마다 필요한 넓이가 다르니 다섯 가지 이상으로 나누세요")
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
        self.base = {"points": d["skills"]["points"], "count": len(d["missions"]), "players": d["players"],
                     "token": d["names"][d["room"]["units"]["token"]], "signal": d["names"][d["room"]["units"]["signal"]]}

    def fill(self, text: str, table: dict, where: str) -> str:
        def one(m):
            key, _, tail = m[1].partition("|")
            if key not in table or (tail and tail not in JOSA):
                raise ValueError(f"글 {where} 에 모르는 자리표가 있습니다: {{{m[1]}}}. 쓸 수 있는 것: {', '.join(sorted(table))}")
            return str(table[key]) + (josa(str(table[key]), tail) if tail else "")
        return re.sub(r"\{([^{}]+)\}", one, text)

    def __call__(self, key: str, mission: dict | None = None, number: int = 0) -> str:
        table = dict(self.base)
        if mission:
            table.update({r: self.d["names"][u] for r, u in mission["units"].items()}, number=number)
            table.update({k: v for k, v in mission.items() if isinstance(v, int)})
            table.update({k: self.fill(v, table, f"{mission['id']}.{k}") for k, v in mission["text"].items()})
        return self.fill(self.d["text"][key], table, key)


def briefing(d: dict, say: Say) -> str:
    who, body = 'Briefing("All players"){\n', [f'\tShow Portrait("{d["missions"][0]["units"]["hero"]}", 0);\n']
    for i, line in enumerate(d["text"]["briefing"]):
        line = say.fill(line, say.base, f"briefing[{i}]")
        ms = 3000 + 90 * len(line)           # 글자 수만큼 읽을 시간을 준다
        body.append(f'\tText Message("{rules.esc(line)}", {ms});\n\tWait({ms + 500});\n')
    return rules.SEP.join([f'{who}\tMission Objectives("{rules.esc(say("objectives"))}");\n}}', who + "".join(body) + "}"])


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
    elif m["score"].get("risk"):
        out["danger"] = box(m["start"], 7)       # 적을 따라다닌다. follow 가 옮긴다
    for key, size in (("den", 3), ("nest", 3), ("well", 2), ("gate", 3)):
        if key in m:
            out[key] = box(m[key], size)
    for key, name, size in (("eggs", "egg", 2), ("runs", "run", 3), ("gates", "gate", 3), ("route", "route", 3), ("mouths", "mouth", 3)):
        out.update({f"{name}{i}": box(p, size) for i, (p, _) in enumerate(placed(m.get(key, [])), 1)})
    for key, name in (("guns", "gun"), ("nests", "nest")):
        out.update({f"{name}{i}": (p[0], p[1], 2, 2) for i, (p, _) in enumerate(placed(m.get(key, [])), 1)})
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
    room, (w, h) = d["room"], d["map"]["size"]
    ox, oy = room["at"]
    out = {"room": (ox, oy, *room["size"])}
    for key, size in (("tokens", 3), ("shield", 3), ("heal", 3), ("signal", 3), ("caller", 2)):
        x, y, a, b = box(room[key], size, 2)
        out[key] = (x + ox, y + oy, a, b)
    for i, m in enumerate(d["missions"], 1):
        ox, oy = m["at"]
        for name, (x, y, a, b) in mission_boxes(m, d["players"]).items():
            x0, y0, x1, y1 = max(0, x + ox), max(0, y + oy), min(w, x + ox + a), min(h, y + oy + b)
            if name.startswith("edge") and (x1 - x0 <= 0 or y1 - y0 <= 0):   # 맵 끝에 붙은 쪽은 나갈 데가 없다
                x0, y0, x1, y1 = (0, 0, .5, .5)
            out[f"s{i} {name}"] = (x0, y0, x1 - x0, y1 - y0)
    return out


def fixed_units(d: dict) -> list[tuple[str, float, float, int, bool]]:
    """미리 놓는 것: (유닛, 픽셀 x, y, 주인, 무적). 좌표는 가운데다."""
    out, room = [], d["room"]

    def put(name, origin, p, owner, safe=True, w=1, h=1):
        out.append((name, (origin[0] + p[0]) * 32 + w * 16, (origin[1] + p[1]) * 32 + h * 16, owner, safe))
    for key in ("shield", "heal", "signal"):
        put(PADS[key], room["at"], room[key], 7)
    put(room["units"]["signal"], room["at"], room["caller"], 1)
    need = [missions.BUILDINGS[m["kind"]] for m in d["missions"]
            if m["kind"] in missions.BUILDINGS and (m["kind"] != "raid" or m.get("morph"))]
    slots = iter(room.get("build", []))
    for name in dict.fromkeys(need):
        for p in range(1, d["players"] + 1):
            spot = next(slots, None)
            if spot is None:
                raise Refused([f"room.build 자리가 모자랍니다. {', '.join(dict.fromkeys(need))} 을 사람마다 하나씩 놓을 자리가 필요합니다"])
            put(name, room["at"], spot, p, True, *((4, 3) if name == "Terran Engineering Bay" else (2, 2)))
    for m in d["missions"]:
        for key, role, owner in {"bait": [("eggs", "target", 7)], "unseen": [("eggs", "dummy", 12)], "raid": [("guns", "gun", 8)],
                                 "recall": [("nests", "target", 8)]}.get(m["kind"], []):
            for p, _ in placed(m[key]):
                put(m["units"][role], m["at"], p, owner, True, *((1, 1) if key == "eggs" else (2, 2)))
        if m["kind"] == "storm":
            put(PADS["well"], m["at"], m["well"], 7)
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
    for t in range(44):
        who = people if t in on else "none"
        free = ["--default-costs", "off", "--energy", "0"] if t == 21 and t in on else []     # 리콜은 마력을 안 쓴다
        cli.edit("tech", "set", cli.path, str(t), *free, "--available", who, "--researched", who, "--uses-default", "none")
    for u in range(61):
        cli.edit("upgrade", "set", cli.path, str(u), "--start-level", "0", "--max-level", "0")
    can = {stats[u]["id"] for m in d["missions"] for u in missions.makes(m)}
    for u in range(228):
        cli.edit("unitdef", "set", cli.path, str(u), "--buildable", people if u in can else "none", "--uses-default", "none")


def build(out: str, d: dict, stats: dict, extra_triggers: str = "", extra_objects: dict | None = None) -> None:
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    say, more = Say(d), extra_objects or {}
    (w, h), n, tileset = d["map"]["size"], d["players"], d["map"]["tileset"]
    where = locations(d)
    check_extra(more, where, w, h)
    if len(where) + len(more.get("locations", [])) > 254:
        raise Refused(["로케이션이 254개를 넘습니다. 섬이나 자리를 줄이세요"])
    logic = rules.Rules(d, say).build(extra_triggers)
    fixed = fixed_units(d)
    # 임시 폴더에서 만들고 다 된 것만 옮긴다. CLI 가 파일 이름으로 임시 자리를 잡아, 초안
    # 이름이 같으면 나란히 돌린 다른 실행과 부딪친다.
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(out))) as tmp:
        draft = os.path.join(tmp, os.path.basename(tmp) + ".scx")
        cli = scmap.new_map(draft, w, h, tileset, terrain=terrain.SETS[tileset][1], melee=False)
        terrain.paint(cli, d)
        faults = terrain.check(cli, scmap, d)
        if faults:
            raise Refused(faults)
        keep = [(x - 1, y - 1, a + 2, b + 2) for name, (x, y, a, b) in where.items()
                if not name.endswith((" zone", " danger", "room")) and " edge" not in name]
        terrain.decorate(cli, scmap, d, keep)
        cli.set_map_name(d["title"], d["description"].replace("\n", "\r\n"))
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
        for key, pad in PADS.items():
            cli.edit("unitdef", "set", draft, pad, "--name", d["text"]["pads"][key])
        cli.edit("unitdef", "sync-weapons", draft, cli.install)
        cli.edit("preset", "set", draft, "1", "--burrowed", "on")
        buttons(cli, d, stats)

        ox, oy = d["room"]["at"]
        cx, cy = d["room"]["caller"]
        for p in [*range(1, n + 1), 7, 8]:
            cli.place("Start Location", ox + cx, oy + cy + 1, owner=p)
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
        scmap.reveal_for_all(cli, n, spacing=16)
        cli.apply_triggers(logic)
        cli.apply_briefing(briefing(d, say))
        if not cli.roundtrip():
            raise CliError("다시 저장했더니 CHK 가 달라졌습니다")
        os.replace(draft, out)


# --- 명령줄 ---

def guide() -> str:
    out = ["설계 파일이 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다.", "NOTES.md 의 '새 맵을 설계하는 순서' 를 따라 JSON 하나를 쓰고 --design 으로 주세요.", "", "정할 것:"]
    out += [f"  {k:13s} {v}" for k, v in TOP.items()] + ["", "text 에 쓸 글:"] + [f"  {k:13s} {v}" for k, v in TEXTS.items()]
    out += ["", "섬마다 쓸 글: " + ", ".join(f"{k}({v})" for k, v in MISSION_TEXTS.items()), "", "과제 종류와 폭은 --kinds 로 봅니다: " + ", ".join(SPEC)]
    return "\n".join(out)


def kinds() -> str:
    out = []
    for k, s in SPEC.items():
        out += [f"{k}: {s['what']}", f"    요령  {s['trick']}"]
        out += [f"    유닛  {r}: {what}" + (f" [{', '.join(c['any'])}]" if "any" in c else "") for r, (c, what) in s["roles"].items()]
        out += [f"    자리  {r}: {what} ({least}개 이상)" for r, (least, what) in s["spots"].items()]
        out += [f"    수    {r}: {what} {low}~{high}" for r, (low, high, what) in s["numbers"].items()]
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일(JSON). 꼭 있어야 한다")
    ap.add_argument("--kinds", action="store_true", help="과제 종류마다 정할 것과 폭을 보여 준다")
    ap.add_argument("--check", action="store_true", help="맵을 만들지 않고 설계와 난이도만 본다")
    ap.add_argument("--unit", action="append", default=[], metavar="섬.역할=유닛", help="설계의 유닛 하나를 바꿔 본다")
    ap.add_argument("--games", type=int, default=12, help="난이도를 셀 때 섬마다 되풀이할 수")
    ap.add_argument("--extra-triggers", help="레시피 트리거 뒤에 붙일 트리거 글")
    ap.add_argument("--extra-objects", help="더 놓을 로케이션·유닛 (JSON)")
    args = ap.parse_args(argv)
    if args.kinds:
        print(kinds())
        return 0
    if not args.design:
        print(guide(), file=sys.stderr)
        return 2
    try:
        import balance
        d, stats = load(args.design), unit_stats()
        for pair in args.unit:
            spot, sep, unit = pair.partition("=")
            m = next((m for m in d["missions"] if m["id"] == spot.partition(".")[0]), None)
            if not sep or not m or spot.partition(".")[2] not in m["units"]:
                raise ValueError(f"--unit 은 섬.역할=유닛 꼴입니다: {pair}")
            m["units"][spot.partition(".")[2]] = unit.strip()
        faults = shape(d, stats)
        if faults:
            raise Refused(faults)
        Say(d), rules.Rules(d, Say(d)).build()
        table = balance.measure(d, stats, args.games)
        print(balance.report(d, table), flush=True)
        faults = balance.judge(d, table)
        if faults:
            raise Refused(faults)
        if args.check or not args.out:
            return 0
        extra = ""
        if args.extra_triggers:
            with open(args.extra_triggers, encoding="utf-8") as f:
                extra = f.read()
        build(args.out, d, stats, extra, load(args.extra_objects) if args.extra_objects else None)
        print(f"만들었습니다: {args.out}")
    except (ValueError, KeyError, OSError, CliError) as e:
        print(f"실패: {type(e).__name__ + ' ' if isinstance(e, KeyError) else ''}{e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
