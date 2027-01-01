"""설계 파일을 읽고, 맵을 만들지 않아도 알 수 있는 잘못을 모두 모아 알린다.

정할 것과 차례는 NOTES.md 의 "새 맵을 설계하는 순서" 에 있다. 난이도는 balance.py, 땅과 자리는 recipe.py 가 잰다.
놀 수 없는 것만 거절한다(check). 취향은 알려 주기만 하고(remarks), 사용자가 한 말을 bend 에 적으면 그 알림이 멎는다.
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, os.pardir, os.pardir, "scripts"))
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import scmap     # noqa: E402
from scmap import CliError  # noqa: E402,F401

KEEP, FOE = 7, 8              # 마을 쪽(건물·전시·맡긴 표식), 적
MOST = 6                      # 사람 자리. P7, P8 은 컴퓨터가 쓴다
CLOCK = .672                  # 화면 시계의 1초가 실제로 걸리는 초
# 업그레이드 번호 -> 연구 건물
LABS = {7: "Terran Engineering Bay", 0: "Terran Engineering Bay", 8: "Terran Armory", 1: "Terran Armory",
        13: "Protoss Forge", 5: "Protoss Forge", 10: "Zerg Evolution Chamber", 11: "Zerg Evolution Chamber",
        3: "Zerg Evolution Chamber"}
# 2단계부터 있어야 하는 건물. 이것이 없으면 1단계에서 버튼이 멈춘다
NEEDS = {"Terran Engineering Bay": ("Terran Science Facility",), "Terran Armory": ("Terran Science Facility",),
         "Protoss Forge": ("Protoss Pylon", "Protoss Templar Archives"), "Zerg Evolution Chamber": ("Zerg Hive",)}
HORDE = 24                    # 한 싸움터에 한꺼번에 나오는 부하의 상한. 더 많으면 꽉 차 영웅이 못 움직인다
GATES = {"Mature Crysalis", "Terran Supply Depot", "Protoss Shield Battery", "Zerg Creep Colony"}      # 길을 막는 데 쓸 수 있는 건물
BEACONS = {"Terran Beacon", "Protoss Beacon", "Zerg Beacon", "Terran Flag Beacon", "Protoss Flag Beacon", "Zerg Flag Beacon"}
SIGNS = {"pad": "Terran Beacon", "inn": "Protoss Flag Beacon", "promote": "Protoss Beacon", "portal": "Zerg Beacon"}
# 이름: (기술 번호, 쓰는 유닛)
SKILLS = {"stim": (0, {"Terran Marine", "Jim Raynor (Marine)", "Terran Firebat", "Gui Montag (Firebat)"}),
          "lockdown": (1, {"Terran Ghost", "Samir Duran (Ghost)", "Sarah Kerrigan (Ghost)", "Alexei Stukov (Ghost)"}),
          "mines": (3, {"Terran Vulture", "Jim Raynor (Vulture)"})}
ORDERS = ("first", "second", "third")
SIDES = ("left", "right", "top", "bottom", "center")
TRICKS = {"rise": {"hp"}, "summon": {"every", "times", "group"}, "leap": {"every"}, "guard": set()}
GIVES = {"points": {"n"}, "salve": set(), "watch": set(), "mate": {"id"}}
HARD = {"쉬움": (.85, 1.0), "보통": (.6, .97), "어려움": (.35, .85), "아주 어려움": (.1, .6)}      # 안내한 레벨로 간 보스전의 승률
FEEL = {"쉬움": .78, "보통": .6, "위험": .38}      # 그 지역 레벨로 한 번 싸우고 남는 체력
CALLS = ("모두", "가까운 사람", "닿은 사람")
MOVES = ("돌기", "버티기", "쫓기")
BEND = {"similar", "solo", "no_lose", "terrain", "hard", "length", "upgrade", "gate", "same", "early", "hero", "chief", "trap"}

TOP = {"concept", "worries", "aim", "players", "size", "terrain", "roads", "token", "hall", "rooms", "party", "arenas",
       "home", "villages", "zones", "foes", "classes", "growth", "promote", "fall", "text"}
OPEN = {"final", "lose", "gate_unit", "mates", "options", "signs", "sounds", "skills", "bend"}      # 빼도 되는 큰 칸
INNER = {"aim": {"players", "hard", "minutes"}, "party": {"size"},
         "hall": {"at", "size"}, "home": {"at", "radius", "heal", "houses"},
         "final": {"at", "size", "ours", "foes", "portal", "level", "gather", "bosses", "escort", "retry"},
         "villages": {"id", "at", "radius", "heal", "lair", "level", "arena", "houses", "boss", "escort", "exp", "gold", "gate", "gives"},
         "zones": {"id", "at", "radius", "level", "arena", "feel", "packs"}, "classes": {"id", "pad", "stages"},
         "growth": {"levels", "attack", "armor", "start"}, "promote": {"village", "at", "exp", "gold"}, "fall": {"exp", "hp"},
         "lose": {"clock", "falls"}}
MAY = {"gate", "escort", "gives", "retry", "clock", "falls"}
SHOPS = {"charm": {"at", "village", "price", "max", "name", "sign", "text"}, "forge": {"at", "village", "price", "points", "name", "sign", "text"}}
SHOP_TEXT = {"charm": ("shop", "cost", "bought", "poor", "full", "used"), "forge": ("shop", "cost", "bought", "poor")}
TEXT = ("title", "description", "forces", "names", "classes", "places", "foes", "briefing", "board", "goal_choose", "intro", "picked",
        "first", "goal", "zone", "battle", "win", "lose", "fallen", "heal", "level", "lair", "boss", "rescued", "wiped", "won", "lost")

GUIDE = """설계 파일이 필요합니다: python3 recipe.py --design 설계.json out.scx

정해진 맵은 없습니다. 아래를 차례로 정해 설계 파일을 새로 쓰세요. 고를 수 있는 것과 까닭은 NOTES.md 의
"새 맵을 설계하는 순서" 에 있습니다. examples/ 는 보고 배우는 것이지 고쳐 쓰는 밑그림이 아닙니다.

  1. concept, worries      상황 한 문장, 계속 하는 고민 두세 가지
  2. aim, players, size    몇 명이 얼마나 어렵게 몇 분, 사람 자리 1~6, 맵 크기
  3. final, lose           끝맺음: 마지막 싸움을 둘지, 무엇으로 지는지(시계, 쓰러진 횟수)
  4. home, villages, zones 시작 마을, 구할 마을과 보스의 요령(tricks), 마을이 주는 것(gives), 싸움 지역
  5. roads, terrain        무엇과 무엇이 이어지나, 붓(isom)인지 네모(rect)인지, 칠할 차례
  6. arenas, hall, rooms   싸움터 하나 이상과 적이 나오는 쪽, 고르는 방, 대기실
  7. party, classes, foes  한 사람이 데리고 다닐 영웅 수(1~3), 고를 영웅과 승급한 모습, 적
  8. growth, promote       레벨이 오르는 경험치, 승급(없어도 되고 세 번까지)
  9. text                  제목과 안내문 전부

적과 보스의 수치는 python3 tune.py 설계.json --write 새설계.json 이 aim 에 맞춰 찾아 줍니다.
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
        names = [k for k, _ in pairs]
        twice = sorted({k for k in names if names.count(k) > 1})
        if twice:       # JSON 은 같은 이름을 두 번 적으면 말없이 뒤의 것만 남긴다
            raise ValueError(f"{os.path.basename(path)}: 같은 칸을 두 번 적었습니다: {', '.join(twice)}")
        return dict(pairs)
    with open(path, encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=once)


_known: dict = {}


def known_units() -> dict:
    """이 놀이에 쓸 수 있는 유닛의 표. 이름은 네 칸 뒤에 역할이 붙는다."""
    if not _known:
        _known.update({k: v for k, v in load(os.path.join(HERE, "data", "units.json")).items() if k != "_"})
    return _known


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


def fixed(stats: dict, name: str) -> bool:
    return bool(stats[name]["staredit_group"] & 16)


# --- 설계에서 읽는 값 ---

def orders(design: dict) -> tuple[str, ...]:
    return ORDERS[:design["party"]["size"]]


def signs(design: dict) -> dict[str, str]:
    return {**SIGNS, **design.get("signs", {})}


def skills(design: dict) -> list[str]:
    """여는 기술. 안 적으면 쓰는 영웅이 있을 때 스팀팩만 연다."""
    names = {s["unit"] for c in design["classes"] for s in c["stages"]}
    return [k for k in design.get("skills", ["stim"]) if SKILLS[k][1] & names]


def gives(village: dict, do: str) -> list[dict]:
    return [g for g in village.get("gives", []) if g["do"] == do]


def trick(boss: dict, do: str) -> dict | None:
    return next((t for t in boss.get("tricks", []) if t["do"] == do), None)


def seconds(clock: str) -> int:
    """화면 시계 "40:00" 의 초."""
    m, s = clock.split(":")
    return int(m) * 60 + int(s)


def places(design: dict) -> dict[str, list]:
    """길로 이을 수 있는 자리: 이름 -> 타일."""
    out = {"home": design["home"]["at"]}
    if design.get("final"):
        out["portal"] = design["final"]["portal"]
    out.update({v["id"]: v["at"] for v in design["villages"]})
    out.update({z["id"]: z["at"] for z in design["zones"]})
    return out


def halls(design: dict) -> list[tuple[str, list, list]]:
    """걸어서는 못 가는 방: (이름, 가운데, [너비, 높이])."""
    out = [(f"arena {k}", a["at"], a["size"]) for k, a in design["arenas"].items()]
    out += [("final", design["final"]["at"], design["final"]["size"])] if design.get("final") else []
    out.append(("hall", design["hall"]["at"], design["hall"]["size"]))
    return out + [(f"room {n}", at, design["rooms"]["size"]) for n, at in enumerate(design["rooms"]["at"], 1)]


def fields(design: dict) -> dict[str, dict]:
    """싸움이 벌어지는 방: 로케이션 이름 -> 칸(at, size, ours, foes)."""
    out = {f"arena {k}": a for k, a in design["arenas"].items()}
    return {**out, **({"final": design["final"]} if design.get("final") else {})}


def chiefs(design: dict) -> list[tuple[str, dict]]:
    out = [(f"villages {v['id']}.boss", v["boss"]) for v in design["villages"]]
    return out + [(f"final.bosses {n}", b) for n, b in enumerate((design.get("final") or {}).get("bosses", []), 1)]


def fighters(design: dict) -> list[tuple[str, dict]]:
    """능력치를 새로 정하는 유닛: (어디에 적힌 것인지, 설정)."""
    out = [(f"classes {c['id']} {k}단계", s) for c in design["classes"] for k, s in enumerate(c["stages"], 1)]
    out += [(f"mates {key}", s) for key, s in design.get("mates", {}).items()]
    return out + [(f"foes {key}", s) for key, s in design["foes"].items()] + chiefs(design)


def upgrades_of(stats: dict, cls: dict) -> tuple[int, int]:
    """그 영웅이 쓰는 (공격, 방어) 업그레이드 번호. 이것이 곧 계열이다."""
    attack = {guns(stats, s["unit"])["ground_dmg_upgrade"] for s in cls["stages"]}
    armor = {stats[s["unit"]]["armor_upgrade"] for s in cls["stages"]}
    if len(attack) != 1 or len(armor) != 1:
        raise ValueError(f"영웅 {cls['id']}: 승급하면 공격이나 방어 업그레이드가 달라져 올려 둔 강화가 사라집니다. 한 계열로 맞추세요")
    return attack.pop(), armor.pop()


def lab_of(stats: dict, cls: dict) -> str:
    return LABS[upgrades_of(stats, cls)[0]]


def tools_of(design: dict, stats: dict, cls: dict) -> list[str]:
    """그 영웅을 고르면 받는 건물. 0단계에서 시작하면 2단계부터 요구하는 건물도 함께 준다."""
    lab = lab_of(stats, cls)
    need = NEEDS[lab] if design["growth"]["start"] < 3 else [n for n in NEEDS[lab] if n == "Protoss Pylon"]
    return [*need, lab]


def yard_of(design: dict, stats: dict) -> list[str]:
    """대기실에 놓는 건물."""
    return sorted({u for c in design["classes"] for u in tools_of(design, stats, c)})


def kinds(design: dict, stats: dict) -> list[tuple[int, int]]:
    return sorted({upgrades_of(stats, c) for c in design["classes"]})


def scale(design: dict, what: str, heads: int) -> float:
    """인원수 보정. 사용자가 바라서 options.scale 을 적었을 때만 1 이 아니다."""
    return design.get("options", {}).get("scale", {}).get(what, [1] * MOST)[heads - 1]


def crew(design: dict, group: list, heads: int) -> list[tuple[str, int]]:
    return [(k, max(1, round(n * scale(design, "escort", heads)))) for k, n in group]


def shown(design: dict, key: str) -> str:
    """foes 의 이름표가 화면에서 불리는 이름."""
    return design["text"]["foes"][key]


# --- 검사 ---

def wanted_texts(design: dict) -> list[str]:
    """이 설계에서 화면에 나오는 글."""
    out, party = list(TEXT), design["party"]["size"]
    out += ["more", "same", "mixed"] if party > 1 else []
    out += ["promoted", "poor"] if design["promote"] else []
    final = design.get("final")
    out += ["open", "gather", "last", "out"] if final else []
    out += ["again"] if final and final.get("retry") else []
    out += ["few"] if design.get("lose", {}).get("falls") else []
    out += ["rise"] if any(trick(b, "rise") for _, b in chiefs(design)) else []
    return out


def wanted_names(design: dict) -> list[str]:
    out = ["home", "token", "lab", "folk", "pad", "beacon"]
    return out + ["promote", "cost"] * bool(design["promote"]) + ["portal"] * bool(design.get("final")) + ["gate"] * any("gate" in v for v in design["villages"])


def shape(design: dict) -> list[str]:
    """빠진 칸과 모르는 칸."""
    bad = [f"{key} 가 없습니다" for key in sorted(TOP - set(design))]
    more = sorted(set(design) - TOP - OPEN)
    for name, allow in INNER.items():
        rows = design.get(name)
        for row in rows if isinstance(rows, list) else [rows] if rows else []:
            bad += [f"{name} {row.get('id', '')}: {k} 가 없습니다" for k in sorted(allow - MAY - set(row))]
            more += [f"{name}.{k}" for k in sorted(set(row) - allow)]
    for key, a in design.get("arenas", {}).items():
        bad += [f"arenas.{key}: {k} 가 없습니다" for k in sorted({"at", "size", "ours", "foes"} - set(a))]
    ground = design.get("terrain", {})
    bad += [f"terrain.{k} 가 없습니다" for k in ("tileset", "style", "base", "layers") if k not in ground]
    if ground.get("style", "isom") not in ("isom", "rect"):
        bad.append("terrain.style 은 isom(지형 붓)이나 rect(타일을 네모로 까는 것)입니다. 섞으려면 네모로 깔 층에 rect: true 를 적으세요")
    if more:
        bad.append(f"모르는 칸입니다: {', '.join(more)}. 새 규칙은 설계에 넣지 않고 --extra-triggers 로 얹습니다")
    more = sorted(set(design.get("options", {})) - {*SHOPS, "scale"})
    if more:
        bad.append(f"options 에 모르는 항목이 있습니다: {', '.join(more)}. 있는 것: charm, forge, scale")
    more = sorted(set(design.get("bend", {})) - BEND)
    if more:
        bad.append(f"bend 에 모르는 이름이 있습니다: {', '.join(more)}. 있는 것: {', '.join(sorted(BEND))}")
    bad += [f"bend.{k} 에는 사용자가 한 말을 적으세요" for k, v in design.get("bend", {}).items() if not isinstance(v, str) or len(v.strip()) < 2]
    if bad:
        return bad
    if design["party"]["size"] not in (1, 2, 3):
        return ["party.size 는 한 사람이 데리고 다닐 영웅 수 1~3 입니다"]
    text = design["text"]
    bad += [f"text.{k} 가 비었습니다" for k in wanted_texts(design) if not text.get(k)]
    bad += [f"text.names.{k} 가 비었습니다" for k in wanted_names(design) if not text.get("names", {}).get(k)]
    for row in design["classes"]:
        mine = text.get("classes", {}).get(row["id"], {})
        if len(mine.get("names", [])) != len(row["stages"]) or not mine.get("hint"):
            bad.append(f"text.classes.{row['id']} 에 stages 수만큼의 names 와 hint 를 적으세요")
    for key, need in (("villages", ("name", "boss", "hint", "next")), ("zones", ("name", "hint"))):
        for row in design[key]:
            bad += [f"text.places.{row['id']}.{k} 가 비었습니다" for k in need if not text.get("places", {}).get(row["id"], {}).get(k)]
    bad += [f"text.foes.{k} 가 비었습니다" for k in design["foes"] if not text.get("foes", {}).get(k)]
    bad += [f"text.mates.{k} 가 비었습니다" for k in design.get("mates", {}) if not text.get("mates", {}).get(k)]
    bad += words(design, text)
    return bad


def words(design: dict, text: dict) -> list[str]:
    bad, final = [], design.get("final")
    need = [("\x07", "초록(이기는 조건)"), ("\x03", "노랑(제목이나 할 일)")] + [("\x06", "빨강(지는 조건)")] * bool(final or design.get("lose"))
    need = [f"\\u{ord(c):04d} {what}" for c, what in need if text.get("goal") and c not in text["goal"]]
    if need:
        bad.append(f"text.goal 에 색이 없습니다: {', '.join(need)}. 그 낱말만 물들이고 \\u0002 로 되돌리세요")
    if design["promote"] and any(f"{{{k}}}" not in text.get("names", {}).get("cost", "{need_gold}{need_exp}") for k in ("need_gold", "need_exp")):
        bad.append("text.names.cost 는 승급 비콘 옆 값 표시의 이름입니다. {need_gold} 와 {need_exp} 를 모두 넣으세요")
    if text.get("goal_choose") and not set(text["goal_choose"]) & set("\x03\x04\x06\x07"):
        bad.append("text.goal_choose 에 색이 없습니다. 밟을 비콘을 \\u0003 노랑으로 띄우고 \\u0002 로 되돌리세요")
    if final and len(text.get("foes", {}).get("last", [])) != len(final["bosses"]):
        bad.append("text.foes.last 에 마지막 보스들의 이름을 final.bosses 와 같은 수만큼 적으세요")
    clock = design.get("lose", {}).get("clock")
    if clock and "{clock}" not in text.get("goal", ""):
        bad.append("text.goal 에 {clock} 이 없습니다. 시계가 다 되면 진다는 것을 알려야 합니다")
    if design.get("lose", {}).get("falls") and "{falls}" not in text.get("goal", ""):
        bad.append("text.goal 에 {falls} 가 없습니다. 몇 번 쓰러지면 지는지 알려야 합니다")
    whole = json.dumps(text, ensure_ascii=False)
    if re.search(r"을\(를\)|이\(가\)|은\(는\)|과\(와\)|\(으\)로", whole):
        bad.append("글에 을(를) 같은 조사가 있습니다. {이름|을} 로 적으면 받침을 보고 고릅니다")
    slip = re.search(r"\{\w+\}[\x00-\x1f]*(은|는|이|가|을|를|과|와|으로)(?![가-힣])", whole.replace("\\u0002", "").replace("\\u0004", ""))
    if slip:
        bad.append(f"글의 '{slip[0]}' 은 값에 따라 조사가 틀립니다(4은, 3는). {{이름|은}} 처럼 적으면 받침을 보고 고릅니다")
    return bad


def order(design: dict) -> list[str]:
    """마을을 구할 수 있는 차례. 문이 영영 안 열리는 마을은 빠진다."""
    done, left = [], sorted(design["villages"], key=lambda v: v["level"])
    while True:
        now = [v for v in left if set(v.get("gate", {}).get("after", [])) <= set(done)]
        if not now:
            return done
        done.append(now[0]["id"])
        left.remove(now[0])


def core(design: dict) -> list[str]:
    """이것이 어긋나면 시작이 안 되거나 끝이 안 난다."""
    bad, n, party, final, lose = [], design["players"], design["party"]["size"], design.get("final"), design.get("lose", {})
    if not 1 <= n <= MOST:
        bad.append(f"players 는 1~{MOST} 입니다")
        return bad
    aim = design["aim"]
    if not 1 <= aim["players"] <= n or aim["hard"] not in HARD or not 3 <= aim["minutes"] <= 180:
        bad.append(f"aim 은 players(맞출 인원 1~{n}), hard({', '.join(HARD)}), minutes(3~180) 입니다")
    if not party * n <= len(design["classes"]) <= 18:
        bad.append(f"영웅이 {len(design['classes'])}명입니다. 겹치지 않게 {party}명씩 고르므로 {party * n}명 이상, 18명 이하여야 합니다")
    if len(design["rooms"]["at"]) != n:
        bad.append(f"대기실(rooms.at)이 {len(design['rooms']['at'])}개입니다. 사람 수({n})와 같게 하세요")
    if not 1 <= len(design["villages"]) <= 8:
        bad.append(f"구할 마을이 {len(design['villages'])}곳입니다. 1~8곳으로 하세요")
    if not design["zones"]:
        bad.append("싸움 지역(zones)이 없습니다. 레벨을 올릴 곳이 하나는 있어야 합니다")
    ids = [v["id"] for v in design["villages"]] + [z["id"] for z in design["zones"]]
    if len(set(ids)) != len(ids) or not all(re.fullmatch(r"[a-z][a-z0-9_]*", i) for i in [*ids, *design["arenas"]]) or {"home", "portal"} & set(ids):
        bad.append("마을·지역·싸움터의 id 는 영어 소문자로, 서로 다르게 적으세요(home, portal 은 이미 씁니다)")
        return bad
    names = {v["id"] for v in design["villages"]}
    for v in design["villages"]:
        for a in v.get("gate", {}).get("after", ["?"] if "gate" in v else []):
            if a not in names - {v["id"]}:
                bad.append(f"villages {v['id']}.gate.after 의 {a} 는 다른 마을의 id 가 아닙니다")
    stuck = names - set(order(design))
    if stuck:
        bad.append(f"villages: {', '.join(sorted(stuck))} 로 가는 문이 영영 안 열립니다. gate.after 가 서로 물렸는지 보세요")
    if any("gate" in v for v in design["villages"]) and design.get("gate_unit") not in GATES:
        bad.append(f"gate_unit 은 {', '.join(sorted(GATES))} 가운데 하나입니다")
    where = places(design)
    for road in design["roads"]:
        if len(road) not in (2, 3) or any(p not in where for p in road[:2]):
            bad.append(f"roads {road}: [자리, 자리] 나 [자리, 자리, 휘는 칸] 으로 적으세요. 쓸 수 있는 자리: {', '.join(where)}")
    # 끝맺음
    if not final and not lose and "no_lose" not in design.get("bend", {}):
        bad.append("지는 길이 없습니다. final(마지막 싸움)이나 lose.clock, lose.falls 를 적으세요. 사용자가 지는 것이 없는 맵을 바라면 그 말을 bend.no_lose 에 적으세요")
    if final and final.get("retry") and not lose and "no_lose" not in design.get("bend", {}):
        bad.append("마지막 싸움을 다시 할 수 있으면(final.retry) 지는 길이 없습니다. lose.clock 이나 lose.falls 를 함께 적으세요")
    if lose.get("clock") and not re.fullmatch(r"\d{1,3}:\d\d", lose["clock"]):
        bad.append('lose.clock 은 화면 시계의 시간 "40:00" 입니다')
    if "falls" in lose and not 2 <= lose["falls"] <= 200:
        bad.append("lose.falls 는 모두 합쳐 몇 번 쓰러지면 지는지 2~200 입니다")
    if final and not 1 <= len(final["bosses"]) <= 3:
        bad.append("final.bosses 는 1~3마리입니다")
    if final and not 5 <= final["gather"] <= 60:
        bad.append("final.gather 는 마지막 싸움까지 기다리는 5~60초입니다")
    # 싸움터
    for key, a in fields(design).items():
        if a["ours"] not in SIDES or not a["foes"] or set(a["foes"]) - set(SIDES) or a["ours"] in a["foes"]:
            bad.append(f"{key}: ours 는 {', '.join(SIDES)} 가운데 하나, foes 는 그 나머지에서 하나 이상입니다")
    for row in [*design["villages"], *design["zones"]]:
        if row["arena"] not in design["arenas"]:
            bad.append(f"{row['id']}.arena 의 {row['arena']} 는 arenas 에 없습니다")
    # 자라기
    grow = design["growth"]
    levels = grow["levels"]
    if not 3 <= len(levels) <= 40 or levels != sorted(set(levels)) or levels[0] <= 0:
        bad.append("growth.levels 는 커지는 경험치 3~40개입니다")
    advice = [v["level"] for v in design["villages"]] + ([final["level"]] if final else [])
    if max(advice) > len(levels) or min(advice) < 1:
        bad.append(f"level 은 1~{len(levels)}(growth.levels 의 수)입니다")
    if grow["start"] not in (0, 1, 2, 3) or grow["attack"] < 0 or grow["armor"] < 0 or max(grow["attack"], grow["armor"]) + grow["start"] > 60:
        bad.append("growth.start 는 강화가 시작하는 단계 0~3, attack·armor 는 거기서 더 올릴 수 있는 수입니다")
    if not any(z["level"] <= 1 for z in design["zones"]):
        bad.append("level 1 인 싸움 지역이 하나는 있어야 처음에 갈 곳이 있습니다")
    if not 1 <= design["fall"]["hp"] <= 100 or design["fall"]["exp"] < 0:
        bad.append("fall.hp 는 쓰러진 영웅이 돌아올 때의 체력 1~100%, fall.exp 는 잃는 경험치입니다")
    ups = design["promote"]
    if not isinstance(ups, list) or len(ups) > 3:
        bad.append("promote 는 승급마다 한 줄인 목록이고 세 번까지입니다. 승급이 없으면 [] 로 적으세요")
        return bad
    for k, up in enumerate(ups, 1):
        if up["village"] not in names:
            bad.append(f"promote {k}번째의 village 는 구할 마을의 id 여야 합니다")
        if len(up["at"]) != party:
            bad.append(f"promote {k}번째의 at 은 데리고 다니는 영웅 수({party})만큼의 비콘 자리입니다")
    if len(ups) + len(set(SHOPS) & set(design.get("options", {}))) > 3:
        bad.append("값 표시(미네랄)는 종류가 셋뿐이라 승급과 가게를 합쳐 셋까지 됩니다. 하나를 빼거나 --extra-objects 로 놓으세요")
    # 마을이 주는 것, 인원수 보정
    for v in design["villages"]:
        for g in v.get("gives", []):
            if g.get("do") not in GIVES or set(g) != {"do", *GIVES[g["do"]]}:
                bad.append(f"villages {v['id']}.gives {g}: " + ", ".join(f"{k}({', '.join(sorted(x)) or '더 적을 것 없음'})" for k, x in GIVES.items()) + " 가운데서 고르세요")
            elif g["do"] == "mate" and g["id"] not in design.get("mates", {}):
                bad.append(f"villages {v['id']}.gives: {g['id']} 는 mates 에 없습니다")
    lost = set(design.get("mates", {})) - {g["id"] for v in design["villages"] for g in gives(v, "mate")}
    if lost:
        bad.append(f"mates 의 {', '.join(sorted(lost))} 를 주는 마을이 없습니다")
    by = design.get("options", {}).get("scale")
    if by is not None and (set(by) - {"boss", "escort"} or any(len(x) != n or min(x) <= 0 for x in by.values())):
        bad.append(f"options.scale 은 인원수 보정입니다. boss 와 escort 에 1인부터 {n}인까지의 배수를 적습니다. 사용자가 바랄 때만 켭니다")
    return bad


def parts(design: dict, stats: dict) -> list[str]:
    """유닛과 수치가 서로 부딪치지 않는지."""
    bad, known, seen, armed, foes = [], known_units(), {}, {}, design["foes"]
    start = design["growth"]["start"]
    for where, s in fighters(design):
        name = s.get("unit")
        if name not in known:
            bad.append(f"{where}: {name} 은 쓸 수 없습니다. data/units.json 에서 고르세요")
            continue
        if where.startswith("classes") and name in ("Terran Siege Tank (Tank Mode)", "Edmund Duke (Tank Mode)", "Terran SCV", "Zerg Drone"):
            bad.append(f"{where}: {name} 은 적으로만 씁니다. 영웅으로 쓰면 못 쓰는 버튼(시즈모드, 건설)이 남습니다")
        if name in seen:
            bad.append(f"{where} 과 {seen[name]} 이 같은 유닛({name})입니다. 능력치와 이름은 종류마다 하나뿐이라 한쪽을 바꿔야 합니다")
        seen[name] = where
        if any(not isinstance(s.get(k), int) for k in ("hp", "armor", "damage")):
            bad.append(f"{where}: hp, armor, damage 를 정수로 적으세요")
            continue
        if not 1 <= s["hp"] <= 9999 or not 0 <= s["armor"] <= 50 or not 1 <= s["damage"] <= 2000:
            bad.append(f"{where}: hp 는 1~9999, armor 는 0~50, damage 는 1~2000 입니다")
        if s.get("shields") and not stats[name]["shields"]:
            bad.append(f"{where}: {name} 은 실드가 없는 유닛입니다. shields 를 빼고 hp 에 더하세요")
        for w in weapons(stats, name):
            if w in armed:
                bad.append(f"{where}: {name} 과 {armed[w]} 이 같은 무기를 써서 피해를 따로 정할 수 없습니다. 한쪽을 바꾸세요")
            armed[w] = name
    for c in design["classes"]:
        if not 1 <= len(c["stages"]) <= 1 + len(design["promote"]):
            bad.append(f"영웅 {c['id']}: stages 는 처음 모습과 승급한 모습을 합쳐 1~{1 + len(design['promote'])}개입니다")
            continue
        try:
            upgrades_of(stats, c)
        except (ValueError, KeyError) as e:
            bad.append(str(e))
        for s in c["stages"]:
            if s.get("bonus", 0) < 1 or s.get("damage", 0) <= start * s.get("bonus", 0):
                bad.append(f"영웅 {c['id']}: {s['unit']} 의 bonus(공격 강화 한 번의 몫)는 1 이상이고, damage 는 시작 단계 몫({start}번)보다 커야 합니다")
        for a, b in zip(c["stages"], c["stages"][1:]):
            if b.get("hp", 0) + b.get("shields", 0) <= a.get("hp", 0) + a.get("shields", 0) or b.get("damage", 0) <= a.get("damage", 0):
                bad.append(f"영웅 {c['id']}: 승급해도 체력이나 피해가 늘지 않습니다")
    marks, used = set(), set()
    for z in design["zones"]:
        if z["feel"] not in FEEL or not 1 <= len(z["packs"]) <= 4:
            bad.append(f"zones {z['id']}: feel 은 {', '.join(FEEL)} 가운데 하나, packs 는 1~4줄입니다")
        for p in z["packs"]:
            gone = {k for k in ("mark", "roam", "group", "gold") if k not in p}
            if gone or set(p) - {"mark", "roam", "group", "gold", "move", "trap"} or p.get("move", "돌기") not in MOVES:
                bad.append(f"zones {z['id']}.packs: mark, roam, group, gold 를 적고, move({', '.join(MOVES)})와 trap 은 빼도 됩니다")
                continue
            if any(k not in foes for k in [p["mark"], *dict(p["group"])]):
                bad.append(f"zones {z['id']}.packs {p['mark']}: mark 와 group 은 foes 의 이름입니다")
            elif p["mark"] not in dict(p["group"]) and not p.get("trap"):
                bad.append(f"zones {z['id']}.packs {p['mark']}: 밖에서 보이는 mark 가 group 에 없습니다. 보고 피할지 정하는 놀이라 다르면 속은 느낌이 듭니다. "
                           "일부러 놓은 함정이면 trap: true 를 적고 그 지역의 hint 에 함정이 있다고 알리세요")
            if (z["id"], p["mark"]) in marks:
                bad.append(f"zones {z['id']}: mark 가 같은 줄이 둘입니다({p['mark']}). 닿은 적의 종류로 무엇이 나올지 정하므로 한 지역 안에서는 서로 달라야 합니다")
            marks.add((z["id"], p["mark"]))
            used |= {p["mark"], *dict(p["group"])}
            if not 1 <= p["roam"] <= 6 or not 1 <= sum(n for _, n in p["group"]) <= HORDE:
                bad.append(f"zones {z['id']}.packs {p['mark']}: roam(돌아다니는 수)은 1~6, group 의 합은 1~{HORDE} 입니다")
    final = design.get("final")
    for v in [*design["villages"], *([{"id": "final", **final}] if final else [])]:
        bosses = v["bosses"] if "bosses" in v else [v["boss"]]
        called = [x for b in bosses for x in b.get("tricks", [])]
        for b in bosses:
            if b.get("call", "모두") not in CALLS or not 5 <= b.get("seconds", 30) <= 300:
                bad.append(f"{v['id']} 보스: call 은 {', '.join(CALLS)} 가운데 하나, seconds 는 바라는 싸움 길이 5~300초입니다")
            for x in b.get("tricks", []):
                need = TRICKS.get(x.get("do"))
                if need is None or not need <= set(x) or set(x) - need - {"do", "group"}:
                    bad.append(f"{v['id']} 보스의 tricks {x}: " + ", ".join(f"{k}({', '.join(sorted(n)) or '더 적을 것 없음'})" for k, n in TRICKS.items()) + " 가운데서 고르세요. rise 에는 group 도 됩니다")
        if len({x.get("do") for x in called}) != len(called):
            bad.append(f"{v['id']}: 같은 요령은 한 싸움에 하나만 둡니다")
        groups = [v.get("escort", []), *[x.get("group", []) for x in called]]
        if any(k not in foes for g in groups for k, _ in g):
            bad.append(f"{v['id']}: escort 나 tricks 의 group 에 모르는 적이 있습니다")
            continue
        used |= {k for g in groups for k, _ in g}
        most = max(scale(design, "escort", h) for h in range(1, design["players"] + 1))
        if sum(n for _, n in v.get("escort", [])) * most > HORDE:
            bad.append(f"{v['id']}.escort: 부하가 한꺼번에 {HORDE}마리 넘게 나옵니다. 줄이세요")
        for x in called:
            if x.get("do") == "summon" and (not 5 <= x.get("every", 0) <= 120 or not 1 <= x.get("times", 0) <= 8 or not 1 <= sum(n for _, n in x.get("group", [])) <= 12):
                bad.append(f"{v['id']}: summon 은 every 5~120초, times 1~8번, group 의 합 1~12마리입니다")
            if x.get("do") == "leap" and not 4 <= x.get("every", 0) <= 60:
                bad.append(f"{v['id']}: leap 의 every 는 4~60초입니다")
            if x.get("do") == "rise" and not 5 <= x.get("hp", 0) <= 100:
                bad.append(f"{v['id']}: rise 의 hp 는 다시 일어날 때의 체력 5~100% 입니다")
            if x.get("do") == "guard" and not (v.get("escort") or any(y.get("group") for y in called)):
                bad.append(f"{v['id']}: guard 는 부하가 살아 있는 동안 보스가 안 맞는 것입니다. escort 나 summon 이 있어야 합니다")
    for k, up in enumerate(design["promote"], 1):
        if not any(len(c["stages"]) > k for c in design["classes"]):
            bad.append(f"promote {k}번째에서 승급할 영웅이 없습니다. stages 를 늘리거나 그 줄을 지우세요")
    if set(foes) - used:
        bad.append(f"foes 의 {', '.join(sorted(set(foes) - used))} 가 아무 데도 안 나옵니다")
    return bad + props(design, stats, seen)


def props(design: dict, stats: dict, seen: dict) -> list[str]:
    """싸우지 않는 것들: 표식, 주민, 건물, 비콘, 기술. 원래 값을 쓰는 것들과 겹치면 이름과 능력치가 섞인다."""
    bad, labs = [], {*LABS.values(), *(u for row in NEEDS.values() for u in row)}
    for h in [design["home"], *design["villages"]]:
        for row in h["houses"]:
            if row[0] not in stats or not fixed(stats, row[0]):
                bad.append(f"houses: {row[0]} 은 건물이 아닙니다")
            elif row[0] in labs | {design.get("gate_unit")}:
                bad.append(f"houses: {row[0]} 은 강화 건물이나 문으로 쓰입니다. 다른 건물로 바꾸세요")
            if len(row) not in (2, 3):
                bad.append(f"houses {row}: [건물, 수] 나 [건물, 수, [x, y]] 입니다")
    for name, where in {design["token"]: "token", design["text"]["names"].get("folk_unit", "Terran SCV"): "text.names.folk_unit"}.items():
        if name not in stats:
            bad.append(f"{where}: {name} 은 없는 유닛입니다")
        elif name in seen:
            bad.append(f"{where} 과 {seen[name]} 이 같은 유닛({name})입니다")
        elif weapons(stats, name) and where == "token":
            bad.append(f"token: {name} 은 때릴 수 있습니다. 지도에서 다니는 표식은 못 때리는 유닛(Terran Civilian)이어야 합니다")
    if "Critter" in design["token"]:
        bad.append("token: 크리터는 저 혼자 돌아다녀 비콘을 밟습니다. Terran Civilian 을 쓰세요")
    row, options = signs(design), design.get("options", {})
    uses = {"pad": True, "inn": True, "promote": bool(design["promote"]), "portal": bool(design.get("final"))}
    taken = [row[k] for k, on in uses.items() if on]
    for key, need in SHOPS.items():
        shop = options.get(key)
        if shop is None:
            continue
        if need - set(shop):
            bad.append(f"options.{key}: {', '.join(sorted(need - set(shop)))} 가 없습니다")
            continue
        taken.append(shop["sign"])
        if shop["village"] not in {v["id"] for v in design["villages"]}:
            bad.append(f"options.{key}.village 는 구할 마을의 id 여야 합니다")
        if shop["price"] < 10 or not 1 <= shop.get("max", 1) <= 5 or not 1 <= shop.get("points", 1) <= 10:
            bad.append(f"options.{key}: price 는 10 이상, max 는 1~5, points 는 1~10 입니다")
        bad += [f"options.{key}.text.{k} 가 비었습니다" for k in SHOP_TEXT[key] if not shop["text"].get(k)]
        if "{price}" not in shop["text"].get("cost", "{price}"):
            bad.append(f"options.{key}.text.cost 는 비콘 옆 값 표시의 이름입니다. {{price}} 를 넣으세요")
    if set(row) - set(SIGNS) or set(taken) - BEACONS or len(set(taken)) != len(taken):
        bad.append(f"비콘은 쓰임마다 달라야 이름을 따로 붙일 수 있습니다(signs 와 가게의 sign). 쓸 수 있는 것: {', '.join(sorted(BEACONS))}")
    if set(design.get("skills", [])) - set(SKILLS):
        bad.append(f"skills 는 {', '.join(SKILLS)} 가운데서 고릅니다. 클로킹은 적이 못 보게 되어 뺐습니다")
    if any(not str(p).lower().endswith(".wav") for p in design.get("sounds", {}).values()) or set(design.get("sounds", {})) - set(design["text"]):
        bad.append("sounds 는 글 이름(level, boss, won 따위)마다 스타에 원래 있는 .wav 경로입니다. 그 글이 나올 때 함께 납니다")
    return bad


def room(design: dict) -> list[str]:
    """맵 밖으로 나가거나 서로 겹치는 자리."""
    bad, (wide, high) = [], design["size"]
    if wide not in (64, 96, 128, 192, 256) or high not in (64, 96, 128, 192, 256):
        return ["size 는 64, 96, 128, 192, 256 가운데서 고릅니다"]
    for name, at, (w, h) in halls(design):
        if at[0] - w / 2 < 2 or at[1] - h / 2 < 2 or at[0] + w / 2 > wide - 2 or at[1] + h / 2 > high - 3:
            bad.append(f"{name} 방이 맵 밖으로 나갑니다")
    least = {"arena": (13, 10), "final": (16, 12), "hall": (12, 10)}
    for name, at, (w, h) in halls(design):
        a, b = least.get(name.split()[0], (11, 9))
        if w < a or h < b:
            bad.append(f"{name} 방이 {w}x{h} 입니다. {a}x{b} 이상이어야 합니다")
    for c in design["classes"]:
        if abs(c["pad"][1] - design["hall"]["at"][1]) < 3:
            bad.append(f"classes {c['id']}.pad 가 고르는 방 한가운데와 너무 가깝습니다. 표식이 나오자마자 밟지 않게 위나 아래로 3칸 넘게 띄우세요")
    spots = [("home", design["home"]["at"], design["home"]["radius"])]
    spots += [(v["id"], v["at"], v["radius"]) for v in design["villages"]] + [(z["id"], z["at"], z["radius"]) for z in design["zones"]]
    for n, (name, at, r) in enumerate(spots):
        if not (r + 2 <= at[0] <= wide - r - 2 and r + 2 <= at[1] <= high - r - 3):
            bad.append(f"{name} 이 맵 밖으로 나갑니다")
        for other, to, far in spots[n + 1:]:
            if math.dist(at, to) < r + far:
                bad.append(f"{name} 과 {other} 이 겹칩니다. {r + far:.0f}칸 넘게 띄우세요")
        for hall, to, (w, h) in halls(design):
            dx, dy = max(0, abs(at[0] - to[0]) - w / 2), max(0, abs(at[1] - to[1]) - h / 2)
            if math.hypot(dx, dy) < r + 2:
                bad.append(f"{name} 이 {hall} 방과 붙었습니다. 걸어서 넘어가지 않게 더 띄우세요")
    zones = design["zones"]
    for n, z in enumerate(zones):       # 표식이 선 지역으로 무엇이 나올지 정하므로 네모끼리도 겹치면 안 된다
        for o in zones[n + 1:]:
            if all(abs(a - b) < z["radius"] + o["radius"] for a, b in zip(z["at"], o["at"])):
                bad.append(f"지역 {z['id']} 과 {o['id']} 의 네모가 겹칩니다. 가로나 세로로 {z['radius'] + o['radius']}칸 넘게 띄우세요")
    return bad


def remarks(design: dict, stats: dict) -> list[str]:
    """거절하지 않고 알려 주는 것: 채워 넣은 값, 취향일 수도 있는 것. bend 에 까닭이 있으면 그 알림은 뺀다."""
    out, bend, final = [], design.get("bend", {}), design.get("final")
    note = lambda key, line: key in bend or out.append(line)
    filled = [f"text.names.folk_unit={design['text']['names'].get('folk_unit', 'Terran SCV')}"] * ("folk_unit" not in design["text"]["names"])
    filled += [f"terrain.doodads={design['terrain'].get('doodads', 400)}"] * ("doodads" not in design["terrain"])
    filled += [f"signs.{k}={v}" for k, v in SIGNS.items() if k not in design.get("signs", {}) and (k not in ("promote", "portal") or design["promote"] and k == "promote" or final and k == "portal")]
    filled += [f"skills={','.join(skills(design)) or '없음'}"] * ("skills" not in design)
    filled += [f"{v['id']} 보스 call=모두" for v in design["villages"] if "call" not in v["boss"]]
    filled += ["sounds 없음"] * (not design.get("sounds"))
    out.append("안 적어서 채운 값: " + ", ".join(filled)) if filled else None
    if not any("gate" in v for v in design["villages"]):
        note("gate", "문(gate)이 하나도 없습니다. 처음부터 어디든 갈 수 있으니 센 마을이 어디인지 글로 알려 주세요")
    if len(design["villages"]) > 1 and len({json.dumps(v.get("gives", []), sort_keys=True) + str(any(s["village"] == v["id"] for s in [*design["promote"], *[x for k, x in design.get("options", {}).items() if k in SHOPS]]))
                                           for v in design["villages"]}) == 1:
        note("same", "되찾은 마을이 주는 것이 모두 같습니다. gives, promote, options 로 마을마다 다르게 하면 어디부터 갈지 고민이 생깁니다")
    if len(design["villages"]) > 1 and not any(b.get("tricks") for _, b in chiefs(design)):
        note("same", "보스마다 싸우는 법이 같습니다. boss.tricks(rise, summon, leap, guard)를 마을마다 다르게 골라 보세요")
    if design["growth"]["attack"] + design["growth"]["armor"] <= len(design["growth"]["levels"]):
        note("upgrade", "growth.attack + armor 가 레벨 수보다 작아 무엇을 올릴지 고를 것이 없습니다")
    if final and final["level"] <= max(v["level"] for v in design["villages"]):
        note("hard", "final.level 이 어느 마을의 level 보다 높지 않습니다. 끝이 시시할 수 있습니다")
    for z in design["zones"]:
        if any(p.get("trap") for p in z["packs"]) and "함정" not in design["text"]["places"][z["id"]]["hint"]:
            note("trap", f"zones {z['id']} 에 함정 무리가 있는데 text.places.{z['id']}.hint 에 함정 이야기가 없습니다")
    blow = lambda x: x["damage"] * max(1, guns(stats, x["unit"])["ground_hits"])
    for v in [*design["villages"], *([{"id": "final", **final}] if final else [])]:
        chief = max(blow(b) for b in v.get("bosses", [v.get("boss")]))
        if any(chief < 1.2 * design["foes"][k]["damage"] for k, _ in v.get("escort", [])):
            note("chief", f"{v['id']}: 보스의 한 방이 부하의 한 방보다 약하거나 비슷합니다")
    return out


def check(design: dict, stats: dict) -> None:
    bad = shape(design)
    if not bad:
        bad = core(design)
    if not bad:
        bad = parts(design, stats) + room(design)
    if bad:
        raise Rejected({"설계": bad})


def swap(design: dict, pairs: list[str], stats: dict) -> None:
    """--unit 자리=유닛. 자리는 영웅.1, 영웅.2, 적 이름, 마을.boss 이다."""
    names = {v[0]: k for k, v in known_units().items()}
    slots = {f"{c['id']}.{k}": s for c in design["classes"] for k, s in enumerate(c["stages"], 1)}
    slots.update(design["foes"])
    slots.update(design.get("mates", {}))
    slots.update({f"{v['id']}.boss": v["boss"] for v in design["villages"]})
    for pair in pairs:
        where, _, unit = pair.partition("=")
        if where not in slots:
            raise ValueError(f"--unit 의 자리 {where} 를 모릅니다. 있는 자리: {', '.join(slots)}")
        spec = slots[where]
        spec["unit"] = names.get(unit, unit)
        if spec.get("shields") and not stats.get(spec["unit"], {"shields": 1})["shields"]:
            spec["hp"] += spec.pop("shields")       # 실드가 없는 유닛이면 그만큼을 체력에 얹는다
