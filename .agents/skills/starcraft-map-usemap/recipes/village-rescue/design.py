"""설계 파일을 읽고, 맵을 만들지 않아도 알 수 있는 잘못을 모두 모아 알린다.

정할 것과 차례는 NOTES.md 의 "새 맵을 설계하는 순서" 에 있다. 난이도는 balance.py, 땅과 자리는 recipe.py 가 잰다.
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
START_LEVEL = 3               # 3단계에서 시작해야 요구 건물 없이 계속 올라간다
# 업그레이드 번호 -> 연구 건물
LABS = {7: "Terran Engineering Bay", 0: "Terran Engineering Bay", 8: "Terran Armory", 1: "Terran Armory",
        13: "Protoss Forge", 5: "Protoss Forge", 10: "Zerg Evolution Chamber", 11: "Zerg Evolution Chamber",
        3: "Zerg Evolution Chamber"}
HORDE = 24                    # 보스와 함께 나오는 부하를 모두 합친 상한. 더 많으면 싸움터가 꽉 차 영웅이 못 움직인다
GATES = {"Mature Crysalis", "Terran Supply Depot", "Protoss Shield Battery", "Zerg Creep Colony"}      # 길을 막는 데 쓸 수 있는 건물
STIM = {"Terran Marine", "Jim Raynor (Marine)", "Terran Firebat", "Gui Montag (Firebat)"}

TOP = {"concept", "worries", "players", "size", "terrain", "roads", "token", "hall", "rooms", "arena", "final",
       "home", "villages", "gate_unit", "zones", "foes", "classes", "growth", "promote", "crowd", "swarm", "fall", "text"}
INNER = {"hall": {"at", "size"}, "arena": {"at", "size"}, "home": {"at", "radius", "heal", "houses"},
         "final": {"at", "size", "portal", "level", "gather", "bosses", "escort"},
         "villages": {"id", "at", "radius", "heal", "lair", "level", "houses", "boss", "escort", "exp", "gold", "gate"},
         "zones": {"id", "at", "radius", "level", "packs"}, "classes": {"id", "pad", "stages"},
         "growth": {"levels", "attack", "armor"}, "promote": {"village", "at", "exp", "gold"}, "fall": {"exp", "hp"}}
MAY = {"gate", "escort"}
TEXT = ("title", "description", "forces", "names", "classes", "places", "foes", "briefing", "board", "goal_choose", "intro", "picked",
        "first", "same", "mixed", "goal", "battle", "win", "lose", "fallen", "heal", "level", "lair", "boss", "rescued", "wiped",
        "promoted", "poor", "open", "gather", "last", "out", "won", "lost")
NAMES = ("home", "token", "lab", "folk", "pad", "beacon", "promote", "portal", "gate", "cost")

GUIDE = """설계 파일이 필요합니다: python3 recipe.py --design 설계.json out.scx

정해진 맵은 없습니다. 아래를 차례로 정해 설계 파일을 새로 쓰세요. 자세한 폭과 까닭은 NOTES.md 의
"새 맵을 설계하는 순서" 에 있습니다. examples/ 는 보고 배우는 것이지 고쳐 쓰는 밑그림이 아닙니다.

  1. concept, worries      상황 한 문장, 계속 하는 고민 두세 가지
  2. players, size         사람 1~4, 맵 크기
  3. home, villages, zones 시작 마을, 구할 마을과 그 앞의 보스, 사이의 싸움 지역
  4. roads, terrain        무엇과 무엇이 이어지나, 칠할 차례
  5. arena, final, hall, rooms   따로 떨어진 방: 싸움터, 마지막 싸움터, 고르는 방, 대기실
  6. classes, foes         고를 영웅과 승급한 모습, 적
  7. growth, promote       레벨이 오르는 경험치, 승급 값
  8. text                  제목과 안내문 전부

적과 보스의 수치는 python3 tune.py 설계.json --write 새설계.json 이 레벨에 맞춰 찾아 줍니다.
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


def places(design: dict) -> dict[str, list]:
    """길로 이을 수 있는 자리: 이름 -> 타일."""
    out = {"home": design["home"]["at"], "portal": design["final"]["portal"]}
    out.update({v["id"]: v["at"] for v in design["villages"]})
    out.update({z["id"]: z["at"] for z in design["zones"]})
    return out


def halls(design: dict) -> list[tuple[str, list, list]]:
    """걸어서는 못 가는 방: (이름, 가운데, [너비, 높이])."""
    out = [(k, design[k]["at"], design[k]["size"]) for k in ("arena", "final", "hall")]
    return out + [(f"room {n}", at, design["rooms"]["size"]) for n, at in enumerate(design["rooms"]["at"], 1)]


def fighters(design: dict) -> list[tuple[str, dict]]:
    """능력치를 새로 정하는 유닛: (어디에 적힌 것인지, 설정)."""
    out = [(f"classes {c['id']} {k}단계", s) for c in design["classes"] for k, s in enumerate(c["stages"], 1)]
    out += [(f"foes {key}", s) for key, s in design["foes"].items()]
    out += [(f"villages {v['id']}.boss", v["boss"]) for v in design["villages"]]
    return out + [(f"final.bosses {n}", b) for n, b in enumerate(design["final"]["bosses"], 1)]


def upgrades_of(stats: dict, cls: dict) -> tuple[int, int]:
    """그 영웅이 쓰는 (공격, 방어) 업그레이드 번호. 이것이 곧 계열이다."""
    attack = {guns(stats, s["unit"])["ground_dmg_upgrade"] for s in cls["stages"]}
    armor = {stats[s["unit"]]["armor_upgrade"] for s in cls["stages"]}
    if len(attack) != 1 or len(armor) != 1:
        raise ValueError(f"영웅 {cls['id']}: 승급하면 공격이나 방어 업그레이드가 달라져 올려 둔 강화가 사라집니다. 한 계열로 맞추세요")
    return attack.pop(), armor.pop()


def lab_of(stats: dict, cls: dict) -> str:
    return LABS[upgrades_of(stats, cls)[0]]


def kinds(design: dict, stats: dict) -> list[tuple[int, int]]:
    return sorted({upgrades_of(stats, c) for c in design["classes"]})


def escort(design: dict, spot: dict, heads: int) -> list[tuple[str, int]]:
    """heads 명일 때 한 사람 몫으로 나오는 부하. spot 은 마을이나 final 이다."""
    return [(k, max(1, round(n * design["swarm"][heads - 1]))) for k, n in spot.get("escort", [])]


def shown(design: dict, key: str) -> str:
    """foes 의 이름표가 화면에서 불리는 이름."""
    return design["text"]["foes"][key]


# --- 검사 ---

def shape(design: dict) -> list[str]:
    """빠진 칸과 모르는 칸."""
    bad = [f"{key} 가 없습니다" for key in sorted(TOP - set(design))]
    more = sorted(set(design) - TOP - {"options"})
    for name, allow in INNER.items():
        rows = design.get(name)
        for row in rows if isinstance(rows, list) else [rows] if rows else []:
            bad += [f"{name} {row.get('id', '')}: {k} 가 없습니다" for k in sorted(allow - MAY - set(row))]
            more += [f"{name}.{k}" for k in sorted(set(row) - allow)]
    if more:
        bad.append(f"모르는 칸입니다: {', '.join(more)}. 새 규칙은 설계에 넣지 않고 --extra-triggers 로 얹습니다")
    more = sorted(set(design.get("options", {})) - {"charm"})
    if more:
        bad.append(f"options 에 모르는 항목이 있습니다: {', '.join(more)}. 있는 것은 charm 하나입니다")
    text = design.get("text", {})
    bad += [f"text.{k} 가 비었습니다" for k in TEXT if not text.get(k)]
    bad += [f"text.names.{k} 가 비었습니다" for k in NAMES if not text.get("names", {}).get(k)]
    for row in design.get("classes", []):
        for k in ("name", "up", "hint"):
            if not text.get("classes", {}).get(row.get("id"), {}).get(k):
                bad.append(f"text.classes.{row.get('id')}.{k} 가 비었습니다")
    for row in design.get("villages", []):
        for k in ("name", "boss", "hint", "next"):
            if not text.get("places", {}).get(row.get("id"), {}).get(k):
                bad.append(f"text.places.{row.get('id')}.{k} 가 비었습니다")
    for row in design.get("zones", []):
        for k in ("name", "hint"):
            if not text.get("places", {}).get(row.get("id"), {}).get(k):
                bad.append(f"text.places.{row.get('id')}.{k} 가 비었습니다")
    bad += [f"text.foes.{k} 가 비었습니다" for k in design.get("foes", {}) if not text.get("foes", {}).get(k)]
    # 순서대로: 이기는 조건, 지는 조건, 제목이나 할 일
    need = [f"\\u{ord(c):04d} {what}" for c, what in (("\x07", "초록(이기는 조건)"), ("\x06", "빨강(지는 조건)"), ("\x03", "노랑(제목이나 할 일)"))
            if text.get("goal") and c not in text["goal"]]
    if need:
        bad.append(f"text.goal 에 색이 없습니다: {', '.join(need)}. 그 낱말만 물들이고 \\u0002 로 되돌리세요")
    if any(f"{{{k}}}" not in text.get("names", {}).get("cost", "{need_gold}{need_exp}") for k in ("need_gold", "need_exp")):
        bad.append("text.names.cost 는 승급 비콘 옆 값 표시의 이름입니다. {need_gold} 와 {need_exp} 를 모두 넣으세요")
    if text.get("goal_choose") and not set(text["goal_choose"]) & set("\x03\x04\x06\x07"):
        bad.append("text.goal_choose 에 색이 없습니다. 밟을 비콘을 \\u0003 노랑으로 띄우고 \\u0002 로 되돌리세요")
    if len(text.get("foes", {}).get("last", [])) != len(design.get("final", {}).get("bosses", [])):
        bad.append("text.foes.last 에 마지막 보스들의 이름을 final.bosses 와 같은 수만큼 적으세요")
    if re.search(r"을\(를\)|이\(가\)|은\(는\)|과\(와\)|\(으\)로", json.dumps(text, ensure_ascii=False)):
        bad.append("글에 을(를) 같은 조사가 있습니다. {이름|을} 로 적으면 받침을 보고 고릅니다")
    slip = re.search(r"\{\w+\}[\x00-\x1f]*(은|는|이|가|을|를|과|와|으로)(?![가-힣])", json.dumps(text, ensure_ascii=False).replace("\\u0002", "").replace("\\u0004", ""))
    if slip:
        bad.append(f"글의 '{slip[0]}' 은 값에 따라 조사가 틀립니다(4은, 3는). {{이름|은}} 처럼 적으면 받침을 보고 고릅니다")
    return bad


def order(design: dict) -> list[str]:
    """마을을 구할 수 있는 차례. 문이 영영 안 열리는 마을은 빠진다."""
    done, left = [], list(design["villages"])
    while True:
        now = [v for v in left if set(v.get("gate", {}).get("after", [])) <= set(done)]
        if not now:
            return done
        done += [v["id"] for v in now]
        left = [v for v in left if v not in now]


def core(design: dict) -> list[str]:
    """원본의 핵심: 표식으로 다니는 지도, 영웅 둘, 싸움터 하나, 구할 마을, 마지막 싸움."""
    bad, n = [], design["players"]
    if not 1 <= n <= 4:
        bad.append("players 는 1~4 입니다")
    if not 2 * n <= len(design["classes"]) <= 10 or len(design["classes"]) < 5:
        bad.append(f"영웅이 {len(design['classes'])}명입니다. 한 사람이 둘씩, 겹치지 않게 고르므로 인원의 두 배 이상, 5~10명이어야 합니다")
    if len(design["rooms"]["at"]) != n:
        bad.append(f"대기실(rooms.at)이 {len(design['rooms']['at'])}개입니다. 사람 수({n})와 같게 하세요")
    if not 3 <= len(design["villages"]) <= 6:
        bad.append(f"구할 마을이 {len(design['villages'])}곳입니다. 3~6곳으로 하세요")
    if len(design["zones"]) < len(design["villages"]):
        bad.append(f"싸움 지역이 {len(design['zones'])}곳입니다. 마을 수({len(design['villages'])}) 이상이어야 레벨에 맞는 곳을 고를 수 있습니다")
    if not 1 <= len(design["final"]["bosses"]) <= 3:
        bad.append("final.bosses 는 1~3마리입니다")
    ids = [v["id"] for v in design["villages"]] + [z["id"] for z in design["zones"]]
    if len(set(ids)) != len(ids) or not all(re.fullmatch(r"[a-z][a-z0-9_]*", i) for i in ids) or {"home", "portal"} & set(ids):
        bad.append("마을과 지역의 id 는 영어 소문자로, 서로 다르게 적으세요(home, portal 은 이미 씁니다)")
        return bad
    names = {v["id"] for v in design["villages"]}
    for v in design["villages"]:
        for a in v.get("gate", {}).get("after", ["?"] if "gate" in v else []):
            if a not in names - {v["id"]}:
                bad.append(f"villages {v['id']}.gate.after 의 {a} 는 다른 마을의 id 가 아닙니다")
    stuck = names - set(order(design))
    if stuck:
        bad.append(f"villages: {', '.join(sorted(stuck))} 로 가는 문이 영영 안 열립니다. gate.after 가 서로 물렸는지 보세요")
    if sum(1 for v in design["villages"] if "gate" in v) == 0:
        bad.append("문(gate)이 하나도 없습니다. 마을을 구하면 새 길이 열리는 것이 이 놀이의 흐름이니 하나 이상 두세요")
    if design["promote"]["village"] not in names:
        bad.append("promote.village 는 구할 마을의 id 여야 합니다. 마을을 구해야 승급이 열립니다")
    where = places(design)
    for road in design["roads"]:
        if len(road) not in (2, 3) or any(p not in where for p in road[:2]):
            bad.append(f"roads {road}: [자리, 자리] 나 [자리, 자리, 휘는 칸] 으로 적으세요. 쓸 수 있는 자리: {', '.join(where)}")
    levels = design["growth"]["levels"]
    if not 10 <= len(levels) <= 30 or levels != sorted(set(levels)) or levels[0] <= 0:
        bad.append("growth.levels 는 커지는 경험치 10~30개입니다")
    advice = [v["level"] for v in design["villages"]] + [design["final"]["level"]]
    if max(advice) > len(levels) or min(advice) < 2:
        bad.append(f"level 은 2~{len(levels)}(growth.levels 의 수)입니다")
    if design["final"]["level"] <= max(v["level"] for v in design["villages"]):
        bad.append("final.level 은 모든 마을의 level 보다 높아야 합니다")
    if not any(z["level"] <= 1 for z in design["zones"]):
        bad.append("level 1 인 싸움 지역이 하나는 있어야 처음에 갈 곳이 있습니다")
    if len(design["crowd"]) != n or design["crowd"] != sorted(design["crowd"]) or not 0 < design["crowd"][0] or design["crowd"][-1] != 100:
        bad.append(f"crowd 는 1인부터 {n}인까지 보스 체력의 %입니다. {n}개를 작은 것부터 적고 마지막은 100 으로 하세요")
    if len(design["swarm"]) != n or design["swarm"] != sorted(design["swarm"]) or design["swarm"][0] != 1 or design["swarm"][-1] > 5:
        bad.append(f"swarm 은 1인부터 {n}인까지 한 사람 몫의 부하에 곱할 배수입니다. {n}개를 작은 것부터 적고 첫 값은 1, 끝은 5 이하로 하세요")
    if design["growth"]["attack"] + design["growth"]["armor"] <= len(levels):
        bad.append("growth.attack + armor 가 레벨 수보다 커야 무엇을 올릴지 고를 것이 생깁니다")
    if not 5 <= design["fall"]["hp"] <= 50 or design["fall"]["exp"] < 0:
        bad.append("fall.hp 는 쓰러진 영웅이 돌아올 때의 체력 5~50%, fall.exp 는 잃는 경험치입니다")
    if not 5 <= design["final"]["gather"] <= 60:
        bad.append("final.gather 는 마지막 싸움까지 기다리는 5~60초입니다")
    return bad


def parts(design: dict, stats: dict) -> list[str]:
    """유닛과 수치가 서로 부딪치지 않는지."""
    bad, known, seen, armed = [], known_units(), {}, {}
    for where, s in fighters(design):
        name, role = s.get("unit"), where.split()[0]
        if name not in known:
            bad.append(f"{where}: {name} 은 쓸 수 없습니다. data/units.json 에서 고르세요")
            continue
        need = "적" if role != "classes" else "승급" if where.endswith("2단계") else "영웅"
        if need not in known[name][4]:
            bad.append(f"{where}: {name} 은 '{need}' 자리에 못 씁니다. data/units.json 의 역할을 보세요")
        if name in seen:
            bad.append(f"{where} 과 {seen[name]} 이 같은 유닛({name})입니다. 능력치와 이름은 종류마다 하나뿐이라 한쪽을 바꿔야 합니다")
        seen[name] = where
        for k in ("hp", "armor", "damage"):
            if not isinstance(s.get(k), int):
                bad.append(f"{where}: {k} 를 정수로 적으세요")
        if any(not isinstance(s.get(k), int) for k in ("hp", "armor", "damage")):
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
        if len(c["stages"]) != 2:
            bad.append(f"영웅 {c['id']}: stages 는 처음 모습과 승급한 모습 둘입니다")
            continue
        try:
            upgrades_of(stats, c)
        except (ValueError, KeyError) as e:
            bad.append(str(e))
        for s in c["stages"]:
            if s.get("bonus", 0) < 1 or s.get("damage", 0) < START_LEVEL * s.get("bonus", 0):
                bad.append(f"영웅 {c['id']}: {s['unit']} 의 bonus(공격 강화 한 번의 몫)는 1 이상, damage 의 3분의 1 이하입니다")
        a, b = c["stages"]
        if b.get("hp", 0) + b.get("shields", 0) <= a.get("hp", 0) + a.get("shields", 0) or b.get("damage", 0) <= a.get("damage", 0):
            bad.append(f"영웅 {c['id']}: 승급해도 체력이나 피해가 늘지 않습니다")
    foes, marks = design["foes"], set()
    for z in design["zones"]:
        if not 1 <= len(z["packs"]) <= 3:
            bad.append(f"zones {z['id']}.packs 는 1~3줄입니다")
        for p in z["packs"]:
            gone = {k for k in ("mark", "roam", "group", "gold") if k not in p}
            if gone:
                bad.append(f"zones {z['id']}.packs: {', '.join(sorted(gone))} 가 없습니다")
                continue
            if any(k not in foes for k, _ in p["group"]) or p["mark"] not in [k for k, _ in p["group"]]:
                bad.append(f"zones {z['id']}.packs {p['mark']}: group 은 foes 의 이름이고, 밖에서 보이는 mark 가 그 안에 있어야 합니다. "
                           "보고 피할지 싸울지 정하므로 모습과 내용이 달라서는 안 됩니다")
            if (z["id"], p["mark"]) in marks:
                bad.append(f"zones {z['id']}: mark 가 같은 줄이 둘입니다({p['mark']}). 닿은 적의 종류로 무엇이 나올지 정하므로 한 지역 안에서는 서로 달라야 합니다")
            marks.add((z["id"], p["mark"]))
            if not 1 <= p["roam"] <= 4 or not 1 <= sum(n for _, n in p["group"]) <= 12:
                bad.append(f"zones {z['id']}.packs {p['mark']}: roam(돌아다니는 수)은 1~4, group 의 합은 1~12 입니다")
    for v in [*design["villages"], {"id": "final", **design["final"]}]:
        if any(k not in foes for k, _ in v.get("escort", [])):
            bad.append(f"villages {v['id']}.escort 에 모르는 적이 있습니다")
        if sum(n for _, n in v.get("escort", [])) > 6:
            bad.append(f"villages {v['id']}.escort: 부하는 끌려온 사람마다 나옵니다. 한 사람 몫을 6마리 이하로 하세요")
    blow = lambda x: x["damage"] * max(1, guns(stats, x["unit"])["ground_hits"])
    for v in [*design["villages"], {"id": "final", **design["final"]}]:
        chief = max(blow(b) for b in v.get("bosses", [v.get("boss")])) if not bad else 0
        if not bad and any(chief < 1.2 * foes[k]["damage"] for k, _ in v.get("escort", [])):
            bad.append(f"villages {v['id']}: 보스의 한 방이 부하의 한 방보다 약하거나 비슷합니다. 부하를 줄이거나 약한 적으로 바꾸고 보스의 damage 를 올리세요")
    for v in [*design["villages"], {"id": "final", **design["final"]}]:
        many = design["players"] * sum(n for _, n in escort(design, v, design["players"]))
        if many > HORDE:
            bad.append(f"villages {v['id']}.escort: {design['players']}인이면 부하가 {many}마리 나옵니다. {HORDE}마리 이하가 되게 escort 나 swarm 을 줄이세요")
    unused = set(foes) - {k for z in design["zones"] for p in z["packs"] for k, _ in p.get("group", [])} - \
        {k for v in [*design["villages"], design["final"]] for k, _ in v.get("escort", [])}
    if unused:
        bad.append(f"foes 의 {', '.join(sorted(unused))} 가 아무 데도 안 나옵니다")
    # 원래 값을 쓰는 것들과 겹치면 이름과 능력치가 섞인다
    plain = {design["token"]: "token", design["text"]["names"].get("folk_unit", "Terran SCV"): "text.names.folk_unit"}
    for h in [design["home"], *design["villages"]]:
        for row in h["houses"]:
            if row[0] not in stats or not fixed(stats, row[0]):
                bad.append(f"houses: {row[0]} 은 건물이 아닙니다")
            elif row[0] in set(LABS.values()) | {"Protoss Pylon", design["gate_unit"]}:
                bad.append(f"houses: {row[0]} 은 강화 건물이나 문으로 쓰입니다. 다른 건물로 바꾸세요")
    if design["gate_unit"] not in GATES:
        bad.append(f"gate_unit 은 {', '.join(sorted(GATES))} 가운데 하나입니다")
    for name, where in plain.items():
        if name not in stats:
            bad.append(f"{where}: {name} 은 없는 유닛입니다")
        elif name in seen:
            bad.append(f"{where} 과 {seen[name]} 이 같은 유닛({name})입니다")
        elif weapons(stats, name) and where == "token":
            bad.append(f"token: {name} 은 때릴 수 있습니다. 지도에서 다니는 표식은 못 때리는 유닛(Terran Civilian)이어야 합니다")
    if "Critter" in design["token"]:
        bad.append("token: 크리터는 저 혼자 돌아다녀 비콘을 밟습니다. Terran Civilian 을 쓰세요")
    charm = design.get("options", {}).get("charm")
    if charm is not None:
        gone = {"at", "village", "price", "max", "name", "sign", "text"} - set(charm)
        if gone:
            bad.append(f"options.charm: {', '.join(sorted(gone))} 가 없습니다")
        else:
            if charm["village"] not in {v["id"] for v in design["villages"]}:
                bad.append("options.charm.village 는 구할 마을의 id 여야 합니다")
            if charm["sign"] not in {"Terran Flag Beacon", "Zerg Flag Beacon"}:
                bad.append("options.charm.sign 은 Terran Flag Beacon 이나 Zerg Flag Beacon 입니다. 다른 비콘은 이미 다른 이름으로 씁니다")
            if not 1 <= charm["max"] <= 3 or charm["price"] < 10:
                bad.append("options.charm: max 는 1~3, price 는 10 이상입니다")
            bad += [f"options.charm.text.{k} 가 비었습니다" for k in ("shop", "cost", "bought", "poor", "full", "used") if not charm["text"].get(k)]
            if "{price}" not in charm["text"].get("cost", "{price}"):
                bad.append("options.charm.text.cost 는 비콘 옆 값 표시의 이름입니다. {price} 를 넣으세요")
    return bad


def room(design: dict) -> list[str]:
    """맵 밖으로 나가거나 서로 겹치는 자리."""
    bad, (wide, high) = [], design["size"]
    if wide not in (96, 128) or high not in (96, 128):
        return ["size 는 96 이나 128 입니다. 더 크면 그림으로 확인할 수 없습니다"]
    for name, at, (w, h) in halls(design):
        if at[0] - w / 2 < 2 or at[1] - h / 2 < 2 or at[0] + w / 2 > wide - 2 or at[1] + h / 2 > high - 3:
            bad.append(f"{name} 방이 맵 밖으로 나갑니다")
    least = {"arena": (14, 11), "final": (18, 13), "hall": (14, 10)}
    for name, at, (w, h) in halls(design):
        a, b = least.get(name, (11, 9))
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
            if math.hypot(dx, dy) < r + 4:
                bad.append(f"{name} 이 {hall} 방과 붙었습니다. 걸어서 넘어가지 않게 더 띄우세요")
    zones = design["zones"]
    for n, z in enumerate(zones):       # 표식이 선 지역으로 무엇이 나올지 정하므로 네모끼리도 겹치면 안 된다
        for o in zones[n + 1:]:
            if all(abs(a - b) < z["radius"] + o["radius"] for a, b in zip(z["at"], o["at"])):
                bad.append(f"지역 {z['id']} 과 {o['id']} 의 네모가 겹칩니다. 가로나 세로로 {z['radius'] + o['radius']}칸 넘게 띄우세요")
    return bad


def check(design: dict, stats: dict) -> None:
    bad = shape(design)
    if not bad:
        bad = core(design) + parts(design, stats) + room(design)
    if bad:
        raise Rejected({"설계": bad})


def swap(design: dict, pairs: list[str], stats: dict) -> None:
    """--unit 자리=유닛. 자리는 영웅.1, 영웅.2, 적 이름, 마을.boss 이다."""
    names = {v[0]: k for k, v in known_units().items()}
    slots = {f"{c['id']}.{k}": s for c in design["classes"] for k, s in enumerate(c["stages"], 1)}
    slots.update(design["foes"])
    slots.update({f"{v['id']}.boss": v["boss"] for v in design["villages"]})
    for pair in pairs:
        where, _, unit = pair.partition("=")
        if where not in slots:
            raise ValueError(f"--unit 의 자리 {where} 를 모릅니다. 있는 자리: {', '.join(slots)}")
        spec = slots[where]
        spec["unit"] = names.get(unit, unit)
        if spec.get("shields") and not stats.get(spec["unit"], {"shields": 1})["shields"]:
            spec["hp"] += spec.pop("shields")       # 실드가 없는 유닛이면 그만큼을 체력에 얹는다
