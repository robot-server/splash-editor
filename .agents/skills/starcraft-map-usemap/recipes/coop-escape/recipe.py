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
import terrain  # noqa: E402
import tune  # noqa: E402
from missions import SPEC, placed  # noqa: E402
from scmap import CliError  # noqa: E402

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))
import fix_names     # noqa: E402
import spawn_spots   # noqa: E402

STATS = form.STATS
# 바닥 표시. 이름은 종류마다 하나라 쓰임마다 다른 종류를 쓴다.
PADS = {"shield": "Terran Beacon", "heal": "Protoss Beacon", "signal": "Zerg Beacon", "well": "Protoss Flag Beacon"}
TEXTS = {
    "objectives": "목표창(F2). 이기는 법과 지는 법", "briefing": "시작 전 브리핑. 줄마다 한 번에 나온다", "intro": "게임이 시작되자마자",
    "stage": "섬에 들어갈 때. {number} {title} {goal} {tip}", "token": "점수가 차서 기술병을 받을 때", "shield": "누가 무적을 썼을 때",
    "heal": "누가 회복을 썼을 때", "room": "리콜 섬에서 적이 나올 방이 정해졌을 때", "well_good": "샘에서 마력을 채웠을 때",
    "well_bad": "샘에서 죽었을 때", "three": "신호 셋", "two": "신호 둘", "one": "신호 하나", "go": "신호 시작",
    "wiped": "섬에서 모두 죽었을 때. {title} {lost}", "timeout": "시간이 다 됐을 때. {title} {lost}", "won": "모든 섬을 빠져나왔을 때",
    "board": "점수판 제목", "forces": "세력 이름 셋(사람, 표시, 적)", "pads": "발판 이름 shield, heal, signal, well",
}
BURROW, SCARAB = 11, 85    # 기술 번호, 유닛 번호
CLOCKS = re.compile(r"\d+ ?(?:초|분)(?!의)")
MISSION_TEXTS = {"title": "섬 이름", "goal": "할 일 한 줄", "tip": "요령 한 줄", "lost": "졌을 때 왜 졌는지, 다음에 뭘 할지"}
SOUNDS = {"enter": "섬에 들어갈 때", "token": "기술병을 받을 때", "shield": "무적", "heal": "회복", "warn": "경고", "good": "샘 성공",
          "bad": "샘 실패", "count": "신호", "lose": "패배", "win": "승리"}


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
    for row in out.values():
        row["armed"] = bool(row["ground_damage"] or row["air_damage"])
    return out


def pace(name: str, row: dict) -> float:
    """실제로 달리는 속도(픽셀/프레임). 표에 없는 걷는 유닛은 따로 재어 둔 값을 쓴다."""
    return UNITS["speed"].get(name, row["speed"] / 256)


def stuck(kind: str, role: str, name: str, row: dict) -> bool:
    """걸어야 하는 역할인데 못 걷거나 속도를 모르는 유닛"""
    return kind != "recall" and (role == "hero" or kind in ("chase", "kite", "towers", "bomber") and role != "guard") and pace(name, row) < .5


# --- 설계 확인 ---

def fits(row: dict, need: dict) -> str:
    """유닛이 역할에 맞지 않는 까닭. 맞으면 빈 글."""
    if "any" in need:
        return "" if row["name"] in need["any"] else "쓸 수 있는 것은 " + ", ".join(need["any"])
    if row["name"] in need.get("not", []):
        return "땅에 묻혀야 쏠 수 있다"
    label = {"flyer": "나는 유닛", "armed": "공격하는 유닛", "ground_range": "지상 사거리", "air_range": "공중 사거리", "ground_damage": "지상 피해"}
    for key, want in need.items():
        if key == "not":
            continue
        base = key[4:] if key[:4] in ("min_", "max_") else key
        have = row.get(base) or 0
        if key.startswith("min_") and have < want or key.startswith("max_") and have > want:
            return f"{label[base]} {have} (필요: {want} {'이상' if key[1] == 'i' else '이하'})"
        if key == base and bool(have) != want:
            return f"{label[base]}이라서" if have else f"{label[base]}이 아니라서"
    return ""


def shape(d: dict, stats: dict) -> list[str]:
    """폭을 벗어난 값, 역할에 안 맞는 유닛, 원본의 핵심을 벗어난 것. 형식은 form.check 가 먼저 본다."""
    bad = [f"text.{k}: 빠졌거나 비었습니다. {v}" for k, v in TEXTS.items() if not d["text"].get(k)]
    bad += [f"text.{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join(TEXTS)}" for k in d["text"] if k not in TEXTS]
    if bad:
        return bad
    for where, text in [(f"text.{k}", str(v)) for k, v in d["text"].items()] + [(f"missions[{m['id']}].text.{k}", v) for m in d["missions"] for k, v in m["text"].items()]:
        if CLOCKS.search(text):
            bad.append(f"{where}: '{CLOCKS.search(text)[0]}' 라고 적으면 화면 시계와 어긋납니다. 시계는 실제보다 1.5배 빨리 줄어듭니다. 제한 시간은 {{clock}} 으로 적으세요(6:00 처럼 나옵니다)")
        elif where == "text.objectives" and not {"\x06", "\x07"} <= set(text):
            bad.append("text.objectives: 이기는 조건에 초록(\\u0007), 지는 조건에 빨강(\\u0006)을 넣으세요. 여러 줄이 기본색뿐이면 무엇을 봐야 할지 안 보입니다")
    bad += [f"text.pads.{k}: 빠졌습니다. {PADS[k]} 에 붙는 이름" for k in PADS if not d["text"]["pads"].get(k)]
    bad += [f"text.pads.{k}: 모르는 칸입니다" for k in d["text"]["pads"] if k not in PADS]
    if len(d["text"]["forces"]) != 3 or len(set(d["text"]["forces"])) != 3:
        bad.append("text.forces: 서로 다른 이름 셋(사람, 표시, 적)을 적으세요")
    bad += [f"sounds.{k}: 빠졌습니다. {v}" for k, v in SOUNDS.items() if k not in d["sounds"]]
    bad += [f"sounds.{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join(SOUNDS)}" for k in d["sounds"] if k not in SOUNDS]
    bad += [f"sounds.{k}: {v} 는 스타에 없습니다. 쓸 수 있는 것: {', '.join(UNITS['sounds'])}" for k, v in d["sounds"].items() if v not in UNITS["sounds"]]
    bad += [f"keep_closed.{k}: 기술 번호(0~43)와 까닭을 적으세요" for k, v in d["keep_closed"].items() if not k.isdigit() or int(k) > 43 or not v]
    for role, unit in d["room"]["units"].items():
        row = stats.get(unit)
        if not row or row["flyer"] or role == "token" and row["armed"]:
            bad.append(f"room.units.{role}: {unit} 은 쓸 수 없습니다. {form.TOP['room.units.' + role][2]} 이어야 합니다")
        elif any(unit in missions.ours(m) + list(m["units"].values()) for m in d["missions"]):
            bad.append(f"room.units.{role}: {unit} 이 섬에도 나옵니다. 섬을 떠날 때 같이 지워지니 다른 유닛을 쓰세요")
    if not 1 <= d["players"] <= 6:
        bad.append("players: 1~6 입니다. 7, 8번은 표시와 적이 씁니다")
    if len(d["choices"]) < 2 or not d["concept"].strip():
        bad.append("concept, choices: 컨셉과 고민 두 가지 이상을 먼저 적으세요. 넣는 것마다 여기에 비춰 봅니다")
    if not 300 <= d["skills"]["points"] <= 1500 or not 6 <= d["skills"]["shield_ticks"] <= 36:
        bad.append("skills: points 는 300~1500 점, shield_ticks 는 6~36 바퀴입니다. 무적이 길면 컨트롤이 필요 없어집니다")
    if not 24 <= d["hold_ticks"] <= 80 or not 24 <= d["intro_ticks"] <= 400:
        bad.append("hold_ticks, intro_ticks: 24~80, 24~400 바퀴입니다")
    w, h = d["map"]["size"]
    if w not in terrain.SIZES or h not in terrain.SIZES or d["map"]["tileset"] not in terrain.SETS:
        return bad + [f"map.size, map.tileset: 크기 {w}x{h} 와 타일셋 {d['map']['tileset']} 가운데 안 되는 것이 있습니다. "
                      f"크기는 가로세로 {terrain.SIZES} 중에서(표준 크기가 아니면 열리지 않는 판본이 있습니다), 타일셋은 {sorted(terrain.SETS)} 중에서 고르세요"]
    soft = terrain.SETS[d["map"]["tileset"]][3]
    for where, spot in [("map", d["map"]), *((n if n == "room" else f"missions[{n}]", s) for n, s in terrain.places(d))]:
        for name, low in spot.get("ground", []):
            if name not in soft or not -.9 <= low <= .9:
                bad.append(f"{where}.ground: {name} {low}. 이 타일셋에서는 {', '.join(soft)} 와 문턱 -0.9~0.9 를 씁니다. 다른 바닥은 가장자리가 길을 막습니다(--tilesets)")
    if not 8 <= len(d["missions"]) <= 16:
        bad.append(f"missions: 섬이 {len(d['missions'])}개입니다. 8~16개로 하세요. 섬마다 다른 조작을 하며 이어 가는 길이가 이 놀이의 핵심입니다")
    ids = [m.get("id") for m in d["missions"]]
    if len(set(ids)) != len(ids) or "room" in ids:
        bad.append("missions 의 id: 서로 달라야 하고 room 은 쓸 수 없습니다")
    kinds = [m.get("kind") for m in d["missions"]]
    if len(set(kinds)) < min(8, len(kinds)):
        bad.append(f"missions 의 kind: 과제 종류가 {len(set(kinds))}가지뿐입니다. 8가지 이상 쓰세요. 숫자만 바꾼 같은 과제가 되풀이됩니다")
    for k in {k for k in kinds if kinds.count(k) > 1}:
        same = [m for m in d["missions"] if m["kind"] == k]
        if len(same) > 2 or len({m["units"].get("hero") for m in same}) < len(same) or any(a == b == k for a, b in zip(kinds, kinds[1:])):
            bad.append(f"missions 의 kind: {k} 가 되풀이됩니다. 두 번까지, 떨어뜨려서, 조종하는 유닛을 바꿔 쓰세요")
    for i, m in enumerate(d["missions"]):
        bad += one_mission(d, m, stats)
        if m["kind"] == "chase" and i >= len(kinds) / 2:
            bad.append(f"missions[{m['id']}]: chase 는 다 같이 붙기만 해도 깨지는 몸풀기입니다. 앞 절반에 두세요")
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


def one_mission(d: dict, m: dict, stats: dict) -> list[str]:
    spec, who, bad = SPEC[m["kind"]], f"missions[{m['id']}]", []
    if set(m["units"]) != set(spec["roles"]):
        return bad + [f"{who}.units: 역할은 {', '.join(spec['roles'])} 입니다. 지금은 {', '.join(m['units']) or '비었습니다'}"]
    for role, (want, what) in spec["roles"].items():
        name = m["units"][role]
        why = fits(stats[name], want) if name in stats else "없는 유닛"
        if name in UNITS["never"]:
            why = UNITS["never"][name]
        elif not why and stuck(m["kind"], role, name, stats[name]):
            why = "움직이는 속도가 표에 없어 난이도를 못 잰다"
        if why:
            bad.append(f"{who}.units.{role}: {name} 을 쓸 수 없습니다({why}). 이 자리는 {what} 입니다. 고를 것은 --units {m['kind']}")
    mine = {m["units"][r] for r in ("hero", "helper") if r in m["units"]}
    if mine & (set(m["units"][r] for r in m["units"]) - mine):
        bad.append(f"{who}.units: 사람과 적이 같은 유닛이면 구별이 안 됩니다")
    for name, (low, high, what) in spec["numbers"].items():
        for v in m[name] if isinstance(m[name], list) else [m[name]]:
            if not low <= v <= high:
                bad.append(f"{who}.{name}: {v}. {low}~{high} 로 하세요 ({what})")
    for v in m["target_hp"] if isinstance(m.get("target_hp"), list) else [m.get("target_hp", 100)]:
        if not 10 <= v <= 100:
            bad.append(f"{who}.target_hp: {v}. 10~100 퍼센트입니다. 더 단단하게 하려면 stats 의 hp 를 올리세요")
    for k, most in (("title", 14), ("goal", 34), ("tip", 90), ("lost", 60)):
        if not m["text"][k].strip() or len(m["text"][k]) > most:
            bad.append(f"{who}.text.{k}: 비었거나 {most}자를 넘습니다({len(m['text'][k])}자). 싸우면서 읽을 글이라 짧아야 합니다")
    if not all(1 <= v <= 4 for v in rules.squad(m, 2)):
        bad.append(f"{who}.squad: 한 사람이 받는 유닛 수는 1~4 입니다. 하나로 못 푸는 과제에서 혼자일 때만 늘리려면 [3, 1] 처럼 적으세요")
    cw, ch = m["size"]
    for key, (least, what) in spec["spots"].items():
        many = isinstance(m[key][0], list)
        if many and len(m[key]) < least:
            bad.append(f"{who}.{key}: {least}개 이상 있어야 합니다 ({what})")
        for p in m[key] if many else [m[key]]:
            if not (1 <= p[0] <= cw - 2 and 1 <= p[1] <= ch - 2):
                bad.append(f"{who}.{key}: {p} 가 섬 상자({cw}x{ch}) 밖입니다. 좌표는 섬의 왼쪽 위에서 잽니다")
    if not 90 <= m["limit"] <= 630 or m["limit"] % 30:
        bad.append(f"{who}.limit: {m['limit']}. 화면 시계의 숫자로 90~630, 30 단위입니다(360 은 6:00, 실제로는 4분쯤). 숨어 버텨 판이 안 끝나는 것만 막으면 되니 넉넉히 두세요")
    if m["score"]["kill"][1] < 1 or m["score"].get("risk") and "danger" not in m and m["kind"] not in ("chase", "bomber", "towers"):
        bad.append(f"{who}.score: 잡았을 때 점수가 있어야 하고, risk 를 주려면 danger 상자가 있어야 합니다")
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
            bad.append(f"{who}.start: 적 자리 {p} 가 시작 자리에서 {far(p, m['start']):.0f}타일입니다. 8타일 넘게 떼세요. 풀리자마자 맞습니다")
    if k == "bait":
        low = rules.scale(m["spikes"], d["players"])[0] * 20
        if low < hp(m["units"]["target"]):
            bad.append(f"{who}.spikes: 혼자일 때 가시 피해가 {low} 인데 알 체력은 {hp(m['units']['target'])} 입니다. 알이 매 바퀴 회복하므로 한 번에 깨져야 합니다")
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
        if not relief or any(r["left"] >= len(m["guns"]) or not stats.get(r["unit"], {}).get("flyer") for r in relief):
            bad.append(f"{who}.relief: [남은 건물 수, 공중 지원군, 수] 를 하나 이상 적으세요. left 는 건물 수보다 작아야 합니다")
        if set(m.get("morph", [])) - set(missions.MORPHS) or m.get("morph") and m["units"]["hero"] != "Zerg Mutalisk":
            bad.append(f"{who}.morph: 뮤탈리스크일 때 {', '.join(missions.MORPHS)} 중에서 고릅니다")
        if any(p[2:] and p[2] > 1 for p in m["guns"][:3]):
            bad.append(f"{who}.guns: 앞의 셋은 혼자일 때도 있어야 합니다")
    if k == "towers" and far(*m["route"]) < 12:
        bad.append(f"{who}.route: 두 끝은 12타일 넘게 떼세요. 앞질러 지을 거리가 있어야 합니다")
    if k == "kite":
        a, b = (pace(m["units"][r], stats[m["units"][r]]) for r in ("hero", "foe"))
        if a < b * 1.3:
            bad.append(f"{who}.units: {m['units']['hero']} 의 속도 {a:.1f} 가 {m['units']['foe']} 의 {b:.1f} 보다 1.3배 넘게 빨라야 물러나며 쏠 수 있습니다. 속도는 --units kite")
    if k == "storm" and "23" not in d["keep_closed"]:
        bad.append(f'{who}: keep_closed 에 "23"(아콘 합체)과 까닭을 적으세요. 둘이 합치면 스톰을 못 쓰고 전멸로 셉니다')
    if k == "towers" and m["cost"] != d["stats"].get(missions.TURRET, {}).get("minerals", stats[missions.TURRET]["minerals"]):
        bad.append(f"{who}.cost: {m['cost']} 이 터렛 값(stats 의 {missions.TURRET}.minerals)과 다릅니다. 같게 적으세요. 모자라면 못 짓고 남으면 화면이 헷갈립니다")
    if "score" in m:                         # 킬 점수는 적의 destroy_score 로 쌓인다
        worth = sum(stats[m["units"][r]]["destroy_score"] for r in ("target", "boss", "foe", "gun") if r in m["units"] and k != "barrage" or r == "target" and r in m["units"])
        if worth and m["score"]["kill"][0] > worth * 12:
            bad.append(f"{who}.score.kill: 앞 숫자 {m['score']['kill'][0]} 이 너무 큽니다. 이 섬의 적은 한 마리에 {worth} 점쯤입니다")
    if k == "chase" and not 4 <= len(m["runs"]) <= 8:
        bad.append(f"{who}.runs: 4~8개입니다")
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
    boxes, bad = [(n if n == "room" else f"missions[{n}]", *s["at"], *s["size"]) for n, s in terrain.places(d)], []
    for n, x, y, a, b in boxes:
        if x < 0 or y < 0 or x + a > w or y + b > h:
            bad.append(f"{n}.at: ({x}, {y}) 에 {a}x{b} 상자를 놓으면 맵 {w}x{h} 밖으로 나갑니다")
    for i, (n, x, y, a, b) in enumerate(boxes):
        for o, x2, y2, a2, b2 in boxes[:i]:
            if x < x2 + a2 and x2 < x + a and y < y2 + b2 and y2 < y + b:
                bad.append(f"{n}.at: {o} 의 상자와 겹칩니다. 트리거가 두 섬을 헷갈립니다. {o} 는 ({x2}, {y2}) 부터 ({x2 + a2}, {y2 + b2}) 까지입니다")
    if len({(b[3], b[4]) for b in boxes}) < 5:
        bad.append("missions 의 size: 섬 크기가 거의 같습니다. 과제마다 필요한 넓이가 다르니 다섯 가지 이상으로 나누세요")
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
            table.update({k: v for k, v in mission.items() if isinstance(v, int) and k != "limit"}, clock=f"{mission['limit'] // 60}:{mission['limit'] % 60:02d}")
            table.update({k: self.fill(v, table, f"{mission['id']}.{k}") for k, v in {**mission["text"], **tune.words(self.d, mission)}.items()})
        more = tune.option(self.d) if key == "objectives" else None
        return self.fill(self.d["text"][key] + ("\n\n" + more["objectives"] if more else ""), table, key)


def briefing(d: dict, say: Say) -> str:
    goal = re.sub(r"[\x01-\x08\x0e-\x1f]", "", say("objectives"))      # 대기실은 색이 달라 빼고 넣는다
    who, body = 'Briefing("All players"){\n', [f'\tShow Portrait("{d["missions"][0]["units"]["hero"]}", 0);\n']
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
    elif m["score"].get("risk"):
        out["danger"] = box(m["start"], 7)       # 적을 따라다닌다. follow 가 옮긴다
    for key, size in (("den", 3), ("nest", 3), ("well", 2), ("gate", 3)):
        if key in m:
            out[key] = box(m[key], size)
    for key, name, size in (("eggs", "egg", 2), ("runs", "run", 3), ("gates", "gate", 3), ("route", "route", 3), ("mouths", "mouth", 3)):
        out.update({f"{name}{i}": box(p, size) for i, (p, _) in enumerate(placed(m.get(key, [])), 1)})
    for key, name in (("guns", "gun"),) if k == "raid" else (("nests", "nest"),):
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
    halls = missions.halls(d)
    if any(spot is None for *_x, spot in halls):
        raise Refused({"자리": [f"room.build: {len(room.get('build', []))}자리뿐입니다. {', '.join(dict.fromkeys(n for n, *_x in halls))} 을 사람마다 하나씩, 모두 {len(halls)}자리가 필요합니다"]})
    for name, p, spot in halls:
        put(name, room["at"], spot, p, True, *missions.FOOT[name])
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
    feeds = [rules.SYSTEM.split()[-1]] if any(m["kind"] == "barrage" for m in d["missions"]) else []
    for u in range(228):
        who = ",".join([people] * (u in can) + feeds * (u == SCARAB)) or "none"
        cli.edit("unitdef", "set", cli.path, str(u), "--buildable", who, "--uses-default", "none")


def ground(draft: str, d: dict, where: dict):
    """빈 맵에 섬을 그리고 잰다. (맵, 어긋난 것) 을 돌려준다."""
    (w, h), tileset = d["map"]["size"], d["map"]["tileset"]
    cli = scmap.new_map(draft, w, h, tileset, terrain=terrain.SETS[tileset][1], melee=False)
    terrain.paint(cli, d)
    faults = terrain.check(cli, scmap, d)
    if not faults:
        keep = [(x - 1, y - 1, a + 2, b + 2) for name, (x, y, a, b) in where.items()
                if not name.endswith((" zone", " danger", "room")) and " edge" not in name]
        for _name, spot in terrain.places(d):
            keep += [(spot["at"][0] + x - 1, spot["at"][1] + y - 1, a + 2, b + 2) for x, y, a, b in terrain.buildings(spot, d)]
        terrain.decorate(cli, scmap, d, keep)
        faults = terrain.check(cli, scmap, d)            # 장식이 길을 막지 않았는지 다시 잰다
    return cli, faults


def survey(d: dict) -> list[str]:
    """맵을 남기지 않고 지형만 잰다."""
    with tempfile.TemporaryDirectory() as tmp:
        return ground(os.path.join(tmp, "survey.scx"), d, locations(d))[1]


def armed(path: str) -> list[str]:
    """저장한 맵에서 러커를 만드는 트리거와 리버를 채우는 트리거를 찾아, 게임에서 정말 쏠지 바이트로 본다.

    트리거의 프리셋 번호 M 은 1부터라 게임은 UPRP 의 M-1 자리를 읽는다."""
    chk = compare_maps.load(path)
    trig, uprp, tech, bad = chk["TRIG"], chk["UPRP"], chk["PTEx"], set()
    may_make = chk["PUNI"]                                 # 플레이어마다 228칸 x 12, 기본값 228칸, 기본값을 쓰는지 228칸 x 12
    for a in (t + 320 + 32 * i for t in range(0, len(trig), 2400) for i in range(64)):
        owner, m, unit, kind = struct.unpack_from("<IIHB", trig, a + 16)
        if kind == 53 and unit in (81, 83):                # Modify Unit Hanger Count, 리버
            if owner > 11 or not may_make[(13 + owner) * 228 + SCARAB] and not may_make[owner * 228 + SCARAB]:
                bad.add(f"리버를 채우는 P{owner + 1} 에게 스캐럽 생산이 막혀 있습니다. 리버가 채워지지 않아 쏘지 못합니다")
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
    return bad + armed(cli.path)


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
        for key, pad in PADS.items():
            cli.edit("unitdef", "set", draft, pad, "--name", d["text"]["pads"][key])
        cli.edit("unitdef", "sync-weapons", draft, cli.install)
        cli.edit("preset", "set", draft, "0", "--burrowed", "on")     # CLI 는 0부터, 트리거는 1부터 센다. 트리거의 1번이 이 자리다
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
        out.append(f"| **{kind}** | | | | {spec['what']}. 역할: {', '.join(f'`{r}`' for r in spec['roles'])} |")
        out += form.table({k: v for k, v in form.mission_fields(kind).items() if k not in form.MISSION})
    out += ["", "**`text`** (섬과 상관없는 글. 모두 꼭 적는다)", "", "| 칸 | 언제, 무엇 |", "|---|---|"] + [f"| `text.{k}` | {v} |" for k, v in TEXTS.items()]
    out += ["", f"**`sounds`** (모두 꼭 적는다). 고를 것: {', '.join(UNITS['sounds'])}", "", "| 칸 | 언제 |", "|---|---|"]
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
    for role, (want, what) in SPEC[kind]["roles"].items():
        out.append(f"  {role}: {what}")
        for name, row in unit_stats().items():
            if fits(row, want) or name in UNITS["never"] or row["id"] > 105 and "any" not in want or not row["hp"] or stuck(kind, role, name, row):
                continue
            speed = pace(name, row)
            slow = kind == "kite" and role == "hero" and speed < 1.3 * 3.7
            if slow:                         # 가장 느린 근접 적보다도 못 벌린다
                continue
            guns = [f"{ko} {row[k + '_damage']}x{max(1, row[k + '_hits'])} 사거리 {row[k + '_range'] / 32:.0f}" for k, ko in (("ground", "지상"), ("air", "공중")) if row[k + "_damage"]]
            out.append(f"    {name:34s} 체력 {row['hp']}+{row['shields']} 방어 {row['armor']} 속도 {speed:.1f} 킬 점수 {row['destroy_score']} {', '.join(guns)}")
    return "\n".join(out)


def kinds() -> str:
    out = []
    for k, s in SPEC.items():
        out += [f"{k}: {s['what']}", f"    요령  {s['trick']}"]
        out += [f"    유닛  {r}: {what}" + (f" [{', '.join(c['any'])}]" if "any" in c else "") for r, (c, what) in s["roles"].items()]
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
    ap.add_argument("--games", type=int, help="난이도를 셀 때 섬마다 되풀이할 수. 안 적으면 12, eud_islands 를 켰으면 24")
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
            groups["닮음"] += likeness.judge(d, other, os.path.basename(path))
    # 한 가지가 틀려도 나머지를 함께 잰다. 구성이 틀려 잴 수 없는 것만 건너뛴다.
    try:
        rules.Rules(d, Say(d)).build()
        table = balance.measure(d, stats, args.games or (24 if tune.option(d) else 12))
        print(balance.report(d, table), flush=True)
        groups["난이도"] = balance.judge(d, table)
    except (KeyError, TypeError, IndexError, ZeroDivisionError, StopIteration, ValueError) as e:
        if not groups["구성"] and not groups["선택 항목"]:
            raise
        groups["난이도"] = [f"구성이 틀려 재지 못했습니다({e})"]
    try:
        groups["지형"] = survey(d) if args.check or any(groups.values()) else []
    except (KeyError, IndexError, CliError) as e:
        if not groups["구성"]:
            raise
        groups["지형"] = [f"구성이 틀려 재지 못했습니다({e})"]
    failed = Refused(groups)
    extra = ""
    if args.extra_triggers:
        with open(args.extra_triggers, encoding="utf-8") as f:
            extra = f.read()
    more = load(args.extra_objects) if args.extra_objects else None
    if failed.faults:
        if args.draft and args.out:
            path = args.out[:-4] + "-draft.scx"
            build(path, d, stats, extra, more, draft_only=True)
            print(f"검사에 떨어졌습니다. 눈으로만 볼 맵: {path}")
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
