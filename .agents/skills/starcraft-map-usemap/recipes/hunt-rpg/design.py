"""설계 파일을 읽고, 놀이가 되는 설계인지 본다.

설계에는 맵마다 새로 정할 것이 모두 들어 있다. 무엇을 어떤 차례로 정하는지는 NOTES.md 의
"새 맵을 설계하는 순서" 에 있다. 여기서 재는 것은 맵을 만들지 않아도 알 수 있는 것뿐이고,
난이도는 balance.py, 지형과 자리는 recipe.py 가 잰다.
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, *[os.pardir] * 5))
if os.path.join(ROOT, "tools", "mapgen") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "tools", "mapgen"))
import options as O   # noqa: E402
import scmap     # noqa: E402
from scmap import CliError  # noqa: E402

SHIP, KEEP, FOE = 6, 7, 8     # 배와 수비대, 맡아 두는 쪽(고를 직업·강화 건물·디스크), 적
START_LEVEL = 3               # 3단계에서 시작해야 요구 건물 없이 계속 올라간다
# 공격 업그레이드 번호 -> 연구 건물. 방어 업그레이드를 다른 건물이 맡으면 둘 다 놓는다
LABS = {7: "Terran Engineering Bay", 0: "Terran Engineering Bay", 8: "Terran Armory", 1: "Terran Armory",
        9: "Terran Armory", 2: "Terran Armory", 13: "Protoss Forge", 5: "Protoss Forge",
        14: "Protoss Cybernetics Core", 6: "Protoss Cybernetics Core", 10: "Zerg Evolution Chamber",
        11: "Zerg Evolution Chamber", 3: "Zerg Evolution Chamber", 12: "Zerg Spire", 4: "Zerg Spire"}
# 연구하지 않아도 쓰는 기술. "사용 불가" 로 막으면 못 쓰게 되니 쓰는 유닛이 있으면 열어 둔다
FREE_TECH = {"Jim Raynor (Marine)": [0], "Gui Montag (Firebat)": [0], "Sarah Kerrigan (Ghost)": [1, 10],
             "Samir Duran (Ghost)": [1, 10], "Alexei Stukov (Ghost)": [1, 10],
             "Jim Raynor (Vulture)": [3], "Terran Medic": [34], "Tom Kazansky (Wraith)": [9],
             "Norad II (Battlecruiser)": [8], "Infested Kerrigan (Infested Terran)": [16, 17, 19],
             "Infested Duran": [1, 10, 16], "Hunter Killer (Hydralisk)": [11], "Devouring One (Zergling)": [11]}
DETECT = {"Zerg Spore Colony", "Protoss Photon Cannon", "Terran Missile Turret"}
POWERED = {"Protoss Photon Cannon", "Protoss Gateway", "Protoss Forge", "Protoss Cybernetics Core",
           "Protoss Shield Battery", "Protoss Robotics Facility", "Protoss Citadel of Adun",
           "Protoss Templar Archives", "Protoss Stargate", "Protoss Observatory"}

TOP = {"concept", "worries", "players", "size", "terrain", "ship", "growth", "classes", "foes", "buildings",
       "bases", "raid", "crowd", "disk", "disks", "text"}      # options 는 켤 때만 적는다(options.py)
INNER = {"ship": {"unit", "at", "radius", "start", "evolve", "upgrade", "store", "flying", "from", "chooser",
                  "choose_seconds", "guards", "posts"},
         "growth": {"point_every", "points", "evolve", "attack", "armor"},
         "classes": {"id", "pad", "beacon", "lab", "stages", "support"},
         "bases": {"id", "at", "radius", "nest", "buildings", "spawn", "raid"},
         "raid": {"first", "every"}, "disk": {"unit"}, "disks": {"at", "base"}}
TEXT = ("title", "description", "forces", "names", "classes", "bases", "briefing", "board", "intro", "goal_choose",
        "picked", "first", "goal", "upgrade", "point", "evolved", "enter", "nest_down", "disk", "raid", "wings",
        "helper", "out", "won", "lost")

GUIDE = """설계 파일이 필요합니다: python3 recipe.py --design 설계.json out.scx

정해진 맵은 없습니다. 아래를 차례로 정해 설계 파일을 새로 쓰세요. 자세한 폭과 까닭은 NOTES.md 의
"새 맵을 설계하는 순서" 에 있습니다. examples/ 는 보고 배우는 것이지 고쳐 쓰는 밑그림이 아닙니다.

  1. concept, worries   처한 상황 한 문장, 계속 하는 고민 두세 가지
  2. players, size      사람 1~5, 맵 크기
  3. terrain            타일셋과 칠할 차례(도형과 무늬)
  4. ship               가운데 기지: 추락한 배, 회복, 강화하는 곳, 수비대
  5. disks, bases       구석의 디스크와 그것을 지키는 적 기지, 사이의 사냥터
  6. foes, buildings    적과 건물의 체력·방어·피해
  7. classes            고르는 직업과 진화 순서
  8. growth, raid       경험치 몇 점마다 강화·진화하는지, 습격 간격
  9. text               제목과 안내문 전부

검사만 하려면 --check 를 붙입니다."""


class Rejected(ValueError):
    """기준에 못 미치는 설계. 까닭을 종류별로 모두 모아 알린다. reasons 는 목록이나 {종류: 목록}."""

    def __init__(self, reasons):
        groups = reasons if isinstance(reasons, dict) else {"": list(reasons)}
        self.reasons = [r for rows in groups.values() for r in rows]
        lines = ["이 설계로는 맵을 만들지 않습니다."]
        for name, rows in groups.items():
            lines += [f"[{name}]"] * bool(name and rows) + [f"  - {r}" for r in dict.fromkeys(rows)]
        super().__init__("\n".join(lines))


def load(path: str) -> dict:
    def once(pairs):
        # JSON 은 같은 이름을 두 번 적으면 말없이 뒤의 것만 남긴다
        names = [k for k, _ in pairs]
        twice = sorted({k for k in names if names.count(k) > 1})
        if twice:
            raise ValueError(f"{os.path.basename(path)}: 같은 칸을 두 번 적었습니다: {', '.join(twice)}. 능력치는 맵 전체에서 "
                             "유닛 종류마다 하나뿐이라 뒤에 적은 값만 남습니다. 하나로 합치거나 다른 유닛을 쓰세요")
        return dict(pairs)
    with open(path, encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=once)


def known_units() -> dict:
    return load(os.path.join(HERE, "data", "units.json"))


def unit_stats() -> dict:
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                          capture_output=True, stdin=subprocess.DEVNULL)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    return {row["name"]: {**row, "id": int(n)} for n, row in json.loads(proc.stdout).items()}


def guns(stats: dict, name: str) -> dict:
    """무기가 달린 줄. 골리앗은 포탑 쪽에 달려 있다."""
    row = stats[name]
    if row["ground_weapon"] >= 130 and row["subunit1"] != 228:
        return next(r for r in stats.values() if r["id"] == row["subunit1"])
    return row


def weapons(stats: dict, name: str) -> set[int]:
    gun = guns(stats, name)
    return {w for w in (gun["ground_weapon"], gun["air_weapon"]) if w < 130}


def crowd(design: dict, n: int, heads: int) -> int:
    """사람 수에 맞춘 적의 수. 배율은 설계의 crowd 에 1인부터 차례로 적는다."""
    return max(1, round(n * design["crowd"][heads - 1]))


def fixed(stats: dict, name: str) -> bool:
    """건물인가."""
    return bool(stats[name]["staredit_group"] & 16)


def flies(stats: dict, cls: dict) -> bool:
    return stats[cls["stages"][0]["unit"]]["flyer"]


def fighters(design: dict) -> list[tuple[str, dict]]:
    """능력치를 새로 정하는 유닛과 건물: (어디에 적힌 것인지, 설정)."""
    out = [(f"classes {c['id']} {k}단계", s) for c in design["classes"] for k, s in enumerate(c["stages"], 1)]
    out += [(f"foes {key}", s) for key, s in design["foes"].items()]
    out += [(f"buildings {name}", {"unit": name, **s}) for name, s in design["buildings"].items()]
    out += [(f"guards {g['unit']}", g) for g in design["ship"]["guards"]]
    return out + [(where, s) for where, s, _ in O.followers(design)]


def upgrades_of(stats: dict, cls: dict) -> tuple[int | None, int]:
    """그 직업이 쓰는 (공격, 방어) 업그레이드 번호."""
    attack = {guns(stats, s["unit"])["ground_dmg_upgrade"] for s in cls["stages"] if weapons(stats, s["unit"])}
    armor = {stats[s["unit"]]["armor_upgrade"] for s in cls["stages"]}
    if len(attack) != 1 or len(armor) != 1:
        raise ValueError(f"직업 {cls['id']}: 단계끼리 공격이나 방어 업그레이드가 다릅니다. 진화하면 올려 둔 강화가 "
                         "사라지니 한 계열로 맞추세요(테란 보병끼리, 프로토스 지상끼리)")
    return attack.pop(), armor.pop()


def labs_of(stats: dict, cls: dict) -> list[str]:
    return sorted({LABS[u] for u in upgrades_of(stats, cls)})


def shape(design: dict) -> list[str]:
    """빠진 칸과 이 놀이에 없는 규칙."""
    bad = [f"{key} 가 없습니다" for key in sorted(TOP - set(design))]
    more = sorted(set(design) - TOP - {"options"})
    for name, allow in INNER.items():
        rows = design.get(name)
        for row in rows if isinstance(rows, list) else [rows] if rows else []:
            need = allow - {"support", "raid", "beacon", "posts"}
            bad += [f"{name} {row.get('id', '')}: {k} 가 없습니다" for k in sorted(need - set(row))]
            more += [f"{name}.{k}" for k in sorted(set(row) - allow)]
    if more:
        bad.append(f"이 놀이에 없는 규칙이나 칸입니다: {', '.join(more)}. 원본에 없던 목숨·상점·제한 시간·보스 같은 "
                   "것은 설계에 넣지 않고, 필요하면 --extra-triggers 로 얹습니다")
    text = design.get("text", {})
    bad += [f"text.{k} 가 비었습니다" for k in TEXT if not text.get(k)]
    for group in ("classes", "bases"):
        for row in design.get(group, []):
            for k in ("name", "hint"):
                if not text.get(group, {}).get(row.get("id"), {}).get(k):
                    bad.append(f"text.{group}.{row.get('id')}.{k} 가 비었습니다")
    bad += [f"text.names.{k} 가 비었습니다" for k in ("ship", "chooser", "lab", "disk") if not text.get("names", {}).get(k)]
    if re.search(r"을\(를\)|이\(가\)|은\(는\)|과\(와\)|\(으\)로", json.dumps(text, ensure_ascii=False)):
        bad.append("글에 을(를) 같은 조사가 있습니다. {이름|을} 로 적으면 받침을 보고 고릅니다")
    if not bad:
        bad = colors(design) + O.shape(design)
    return bad


COLORS = {2: "기본색", 3: "노랑", 4: "흰색", 6: "빨강", 7: "초록"}        # 게임 안 글에 쓰는 색. 표는 recipes/README.md 의 "글"


def colors(design: dict) -> list[str]:
    """임무 목표에 색이 있는지, 정해진 색만 쓰는지. 맵 제목과 설명은 화면이 달라 안 본다."""
    bad, text = [], {k: v for k, v in design["text"].items() if k not in ("title", "description")}
    bad += [f"text.{k}: 임무 목표에 색이 없습니다. 이기는 조건은 \\u0007(초록), 할 일은 \\u0003(노랑), 목숨은 \\u0006(빨강), "
            "숫자와 이름은 \\u0004(흰색)로 띄우고 \\u0002 로 돌아옵니다" for k in ("goal_choose", "goal") if not re.search("[\3\4\6\7]", text[k])]

    def walk(where, v):
        for k, x in v.items() if isinstance(v, dict) else enumerate(v) if isinstance(v, list) else ():
            walk(f"{where}.{k}", x)
        if isinstance(v, str):
            odd = sorted({ord(c) for c in v if ord(c) < 32 and c != "\n"} - set(COLORS))
            if odd:
                bad.append(f"{where}: 쓰지 않는 색 코드 {', '.join(f'0x{n:02X}' for n in odd)}. "
                           f"쓸 수 있는 것: {', '.join(f'0x{n:02X} {name}' for n, name in COLORS.items())}")
    walk("text", text)
    walk("options", design.get("options", {}))
    return bad


FACTOR = {1: (.5, .75, 1), 2: (1, .5, .25)}       # 폭발형·진동형이 작은·중간·큰 유닛에 들어가는 몫


def power(stats: dict, spec: dict) -> float:
    """초당 피해. 작은 적과 큰 적에게 들어가는 몫의 평균으로 셈한다."""
    gun = guns(stats, spec["unit"])
    if not spec.get("damage"):
        return 0
    return (spec["damage"] * max(1, gun["ground_hits"]) / max(1, gun["ground_cooldown"]) * 23.81
            * sum(FACTOR.get(gun["ground_dmg_type"], (1, 1, 1))) / 3)


def core(design: dict, stats: dict) -> list[str]:
    """원본의 핵심: 가운데 배, 사방의 적 기지, 구석의 디스크, 직업 고르기, 진화."""
    bad, (wide, high) = [], design["size"]
    sx, sy = design["ship"]["at"]
    if not (.3 <= sx / wide <= .7 and .3 <= sy / high <= .7):
        bad.append(f"배가 가운데에 없습니다({sx},{sy}). 사방으로 나갔다 돌아오는 놀이라 맵 가운데 40% 안에 두세요")
    if not 3 <= len(design["disks"]) <= 6:
        bad.append(f"디스크가 {len(design['disks'])}개입니다. 3~6개로 하세요")
    angles = []
    for n, d in enumerate(design["disks"], 1):
        x, y = d["at"]
        if math.hypot((x - sx) / wide, (y - sy) / high) < .33:
            bad.append(f"디스크 {n} 이 배에서 너무 가깝습니다. 구석이나 가장자리로 옮기세요")
        angles.append(math.degrees(math.atan2(y - sy, x - sx)) % 360)
    angles.sort()
    if angles and max((b - a) % 360 or 360 for a, b in zip(angles, angles[1:] + angles[:1])) > 185:
        bad.append("디스크가 한쪽에 몰렸습니다. 배를 둘러싸게 흩어 놓으세요")
    ids = [b["id"] for b in design["bases"]]
    homes = [d["base"] for d in design["disks"]]
    if set(homes) - set(ids) or len(set(homes)) != len(homes):
        bad.append("디스크마다 지키는 기지(disks.base)가 하나씩 달라야 합니다")
    if len(ids) < len(design["disks"]) + 2:
        bad.append("디스크 없는 사냥터 기지가 둘 이상 있어야 어디부터 칠지 고를 수 있습니다")
    if not 1 <= design["players"] <= 5:
        bad.append("players 는 1~5 입니다")
    if len(design["classes"]) < max(4, design["players"]):
        bad.append(f"직업이 {len(design['classes'])}개입니다. 한 직업에 한 명이라 네 개 이상, 인원 이상이어야 합니다")
    steps = design["growth"]["evolve"]
    if not 2 <= len(steps) <= 4 or steps != sorted(set(steps)):
        bad.append("growth.evolve 는 커지는 점수 2~4개입니다(원본은 네 번 진화)")
    for c in design["classes"]:
        if len(c["stages"]) != len(steps) + 1:
            bad.append(f"직업 {c['id']}: 단계가 {len(c['stages'])}개입니다. 진화 점수가 {len(steps)}개라 "
                       f"{len(steps) + 1}개여야 합니다")
        for a, b in zip(c["stages"], c["stages"][1:]):
            if b["hp"] + b.get("shields", 0) <= a["hp"] + a.get("shields", 0) or power(stats, b) <= power(stats, a):
                bad.append(f"직업 {c['id']}: {b['unit']} 로 진화해도 체력이나 초당 피해가 늘지 않습니다. 진동형 무기(고스트·"
                           "벌처·파이어뱃)는 큰 유닛과 건물에 4분의 1만 들어가니 damage 를 더 크게 적으세요")
    if not any(b.get("raid") is not None for b in design["bases"]):
        bad.append("습격 오는 기지가 없습니다. bases.raid 에 몇 초부터 오는지 적으세요")
    return bad


def parts(design: dict, stats: dict) -> list[str]:
    """유닛과 수치가 서로 부딪치지 않는지."""
    bad, known, seen, armed = [], known_units(), {}, {}
    ids = [c["id"] for c in design["classes"]] + [b["id"] for b in design["bases"]]
    if len(set(ids)) != len(ids) or not all(re.fullmatch(r"[a-z0-9_]+", i) for i in ids):
        bad.append("직업과 기지의 id 는 영어 소문자로, 서로 다르게 적으세요")
    for where, spec in fighters(design):
        name = spec["unit"]
        if name not in stats:
            bad.append(f"{where}: {name} 은 없는 유닛입니다")
            continue
        if where.startswith("classes") and name not in known:
            bad.append(f"{where}: {name} 은 조종할 유닛으로 못 씁니다. data/units.json 에서 고르세요")
        if where.startswith("foes") and (name not in known or stats[name]["flyer"]):
            bad.append(f"{where}: 적은 data/units.json 의 지상 유닛이어야 합니다. 나는 적은 근접 직업이 혼자서 "
                       "못 잡습니다")
        if name in seen:
            bad.append(f"{where} 과 {seen[name]} 이 같은 유닛({name})입니다. 체력과 이름을 따로 정할 수 없습니다")
        seen[name] = where
        if where.startswith("buildings") and not fixed(stats, name):
            bad.append(f"{where}: 건물이 아닙니다")
        for w in weapons(stats, name):
            if spec.get("damage") is None:
                bad.append(f"{where}: {name} 은 때리는 유닛이라 damage 가 필요합니다")
            if armed.get(w, name) != name:
                bad.append(f"{where}: {name} 과 {armed[w]} 이 같은 무기를 써서 피해를 따로 정할 수 없습니다")
            armed[w] = name
        if not 1 <= spec.get("hp", 0) <= 9999 or not 0 <= spec.get("armor", -1) <= 50:
            bad.append(f"{where}: hp 는 1~9999, armor 는 0~50 입니다")
    if bad:
        return bad
    # 배·강화 건물처럼 원래 값을 쓰는 것이 겹치면 그 값이 설계 값을 덮어쓴다
    ship, plain = design["ship"], {}
    shown = {g["unit"]: f"options {g['id']}" for g in O.items(design)}
    for key in ("unit", "flying", "chooser"):
        plain[ship[key]] = f"ship.{key}"
    plain[design["disk"]["unit"]] = "disk.unit"
    for c in design["classes"]:
        plain[c.get("beacon", "Terran Beacon")] = f"classes {c['id']}.beacon"
        try:
            labs = labs_of(stats, c)
        except (ValueError, KeyError):
            continue
        for lab in labs:
            plain[lab] = f"classes {c['id']} 의 강화 건물"
    if len(shown) < len(O.items(design)):
        bad.append("options.supplies: 두 소모품이 같은 유닛입니다. 생김새도 이름도 같아 가려 쓸 수 없습니다")
    for name, where in shown.items():
        if name in seen or name in plain:
            bad.append(f"{where} 과 {seen.get(name) or plain[name]} 이 같은 유닛({name})입니다. 이름을 따로 정할 수 없습니다")
    for name, where in plain.items():
        if name not in stats:
            bad.append(f"{where}: {name} 은 없는 유닛입니다")
        elif name in seen:
            bad.append(f"{seen[name]} 과 {where} 이 같은 유닛({name})입니다. 능력치는 종류마다 하나뿐이니 한쪽을 다른 것으로 바꾸세요")
    for c in design["classes"]:
        if len({stats[s["unit"]]["flyer"] for s in c["stages"]}) > 1:
            bad.append(f"직업 {c['id']}: 지상과 공중이 섞였습니다. 공중은 디스크를 못 집으니 한쪽으로 맞추세요")
        try:
            upgrades_of(stats, c)
        except ValueError as e:
            bad.append(str(e))
        for s in c["stages"]:
            if s.get("damage") and s.get("bonus", 0) < 1:
                bad.append(f"직업 {c['id']}: {s['unit']} 의 bonus 가 없어 공격 강화가 헛돈입니다")
            if s.get("damage") and s["damage"] < START_LEVEL * s["bonus"]:
                bad.append(f"직업 {c['id']}: {s['unit']} 는 3단계에서 시작하므로 damage 가 bonus 의 세 배 이상이어야 합니다")
            if not s.get("damage") and "support" not in c:
                bad.append(f"직업 {c['id']}: {s['unit']} 는 못 때려서 경험치를 못 얻습니다. support 를 주세요")
        if "support" in c and "posts" not in design["ship"]:
            bad.append(f"직업 {c['id']}: support 는 ship.posts(지킬 건물)가 있어야 합니다")
    ground = [c for c in design["classes"] if not flies(stats, c)]
    if len(ground) < 3:
        bad.append("걸어 다니는 직업이 셋 이상이어야 합니다. 공중은 디스크를 못 집습니다")
    foes, places = design["foes"], design["buildings"]
    for b in design["bases"]:
        units = [b["nest"]] + [row[0] for row in b["buildings"]]
        for name in units:
            if name not in places:
                bad.append(f"기지 {b['id']}: {name} 의 능력치가 buildings 에 없습니다")
        if not b["spawn"] or any(s["foe"] not in foes for s in b["spawn"]):
            bad.append(f"기지 {b['id']}: spawn 이 비었거나 모르는 적입니다")
        if len({s["foe"] for s in b["spawn"]}) != len(b["spawn"]):
            bad.append(f"기지 {b['id']}: 같은 적을 두 줄로 적었습니다")
        if set(units) & POWERED and "Protoss Pylon" not in units:
            bad.append(f"기지 {b['id']}: 파일런이 없어 건물이 꺼져 있습니다")
        for row in b["buildings"]:
            if len(row) > 3 and row[1] != 1:
                bad.append(f"기지 {b['id']}: 사람이 많을 때만 세우는 건물은 한 줄에 하나씩 적으세요")
        for o in design["bases"]:
            if o["id"] < b["id"] and math.dist(o["at"], b["at"]) < o["radius"] + b["radius"] + 2:
                bad.append(f"기지 {b['id']} 와 {o['id']} 가 겹칩니다. radius 를 줄이거나 떼어 놓으세요")
        if math.dist(b["at"], design["ship"]["at"]) < b["radius"] + design["ship"]["radius"] + 6:
            bad.append(f"기지 {b['id']} 가 배에 너무 가깝습니다. 배에서 적과 싸우며 계속 회복하게 됩니다")
        for d in design["disks"]:
            if d["base"] == b["id"] and math.dist(d["at"], b["at"]) > b["radius"] + 2:
                bad.append(f"기지 {b['id']} 의 디스크가 기지 밖에 있습니다")
        if b["nest"] in [row[0] for row in b["buildings"]]:
            bad.append(f"기지 {b['id']}: 적이 나오는 건물(nest)과 같은 건물을 또 놓았습니다. 어느 것을 부숴야 하는지 알 수 없습니다")
    g = design["growth"]
    if not 8 <= g["points"] <= 40 or g["point_every"] <= 0:
        bad.append("growth.points 는 8~40 입니다")
    if g["attack"] + g["armor"] <= g["points"] or max(g["attack"], g["armor"]) > 60:
        bad.append("growth.attack + armor 는 points 보다 커야 어느 것을 올릴지 고민이 됩니다(각각 60 이하)")
    if g["attack"] < g["points"] * .5 or g["armor"] < g["points"] * .5:
        bad.append("attack 과 armor 는 각각 points 의 절반 이상 올릴 수 있어야 합니다")
    many = design["crowd"]
    if len(many) < design["players"] or many[0] != 1 or many != sorted(many):
        bad.append("crowd 는 인원마다 하나씩, 1 에서 시작해 늘어나는 배율입니다. 예: [1, 1.6, 2.1, 2.5, 2.8]")
    if not 60 <= design["raid"]["every"] <= 600:
        bad.append("raid.every 는 60~600초입니다")
    if not 15 <= design["ship"]["choose_seconds"] <= 90:
        bad.append("ship.choose_seconds 는 15~90초입니다. 길면 다 고른 사람이 기다립니다")
    if "posts" in design["ship"] and design["ship"]["posts"]["unit"] not in {x["unit"] for x in design["ship"]["guards"]}:
        bad.append("ship.posts.unit 은 guards 에 있는 건물이어야 합니다")
    return bad + O.clash(design, stats, known)


def check(design: dict, stats: dict) -> None:
    bad = shape(design)
    if bad:
        raise Rejected({"빠진 칸과 모르는 칸": bad})
    names = [(where, s["unit"]) for where, s in fighters(design) if s["unit"] not in stats]
    if names:
        raise Rejected({"유닛": [f"{where}.unit: {name} 은 없는 유닛입니다. NOTES.md 의 유닛 표에서 고르세요" for where, name in names]})
    found = {"원본의 핵심": core(design, stats), "유닛과 수치": parts(design, stats)}
    if any(found.values()):
        raise Rejected(found)


def swap(design: dict, pairs: list[str]) -> None:
    """--unit 자리=유닛. 자리는 '직업.단계' 나 적 이름이다. 한국어 이름도 된다. 수치는 그 자리 것을 쓴다."""
    korean = {v[0]: k for k, v in known_units().items()}
    spots = {f"{c['id']}.{k}": s for c in design["classes"] for k, s in enumerate(c["stages"], 1)}
    spots.update(design["foes"])
    for pair in pairs:
        spot, sep, name = (s.strip() for s in pair.partition("="))
        if not sep or spot not in spots:
            raise ValueError(f"--unit 은 자리=유닛 꼴입니다. 자리: {', '.join(spots)}")
        spots[spot]["unit"] = korean.get(name, name)
        spots[spot].pop("name", None)
