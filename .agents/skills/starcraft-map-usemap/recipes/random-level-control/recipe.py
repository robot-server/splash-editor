#!/usr/bin/env python3
"""뽑힌 번호의 적을 편대로 치고 빠지며 잡는 맵의 골격. 맵은 설계가 있어야 나온다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design my-map/design.json out.scx
    python3 recipe.py --design my-map/design.json --check-balance

설계는 폴더 하나다: design.json(수치·적·보스), text.json(보이는 글), ground.py(지형과 자리).
무엇을 어떤 차례로 정하는지는 NOTES.md 의 "새 맵을 설계하는 순서" 에 있다.
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import balance  # noqa: E402
import check  # noqa: E402
import kit  # noqa: E402
import rules  # noqa: E402
import scmap  # noqa: E402
import simulate  # noqa: E402
import spawn_spots  # noqa: E402
import unit_facts  # noqa: E402
import words  # noqa: E402
from scmap import CliError  # noqa: E402

ASK = """설계가 없습니다. 이 레시피는 뼈대라 설계 없이는 맵을 만들지 않습니다.

먼저 NOTES.md 를 읽고, 폴더 하나에 아래를 정해 적으세요. 노는 방식을 안 적으면 배운 맵대로 놀고, 사람 자리는 일곱입니다.
  design.json  컨셉과 고민, 난이도, 몇 단계인지, 적이 정해지는 법(추첨, 차례대로), 끝맺음(먼저 깬 사람, 다 함께, 팀),
               편대와 다시 받는 법, 번호마다의 적과 오는 법, 깨는 법(다 잡기, 정한 적만, 버티기), 보스가 있는지, 보상과 업그레이드
  ground.py    싸움터 하나의 모양(붓이나 네모 타일), 편대가 나오는 곳, 건물 자리, 적의 자리 1~8곳
  text.json    보이는 글 전부 (이 설계에 필요한 칸은 --design 설계 --slots)
그다음:  python3 recipe.py --design 폴더/design.json out.scx
examples/ 와 닮은 설계는 거절합니다. 구도와 적을 새로 정하세요."""
RACES = {1: "zerg", 2: "terran", 4: "protoss"}
STATS = ("hp", "shields", "armor", "minerals", "gas", "build_time")
# 편대의 무기 업그레이드 번호 → (연구하는 건물, 높은 단계에 필요한 건물들). 방어 업그레이드는 유닛 표에서 읽는다.
LABS = {12: ("Zerg Greater Spire", ()), 9: ("Terran Armory", ("Terran Science Facility",)),
        14: ("Protoss Cybernetics Core", ("Protoss Fleet Beacon", "Protoss Pylon")),
        7: ("Terran Engineering Bay", ("Terran Science Facility",)), 8: ("Terran Armory", ("Terran Science Facility",)),
        10: ("Zerg Evolution Chamber", ()), 11: ("Zerg Evolution Chamber", ()), 13: ("Protoss Forge", ("Protoss Templar Archives", "Protoss Pylon")),
        35: ("Protoss Robotics Support Bay", ("Protoss Pylon",))}
ARMOR_LABS = {0: 7, 1: 8, 2: 9, 3: 11, 4: 12, 5: 13, 6: 14}      # 방어 업그레이드 번호 → 같은 건물을 쓰는 무기 업그레이드
# 땅 유닛의 연구소에서 눌리지만 팔지 않는 업그레이드와 기술. 그 건물을 놓을 때만 감춘다
LAB_BUTTONS = {"Terran Engineering Bay": ((0, 7), ()), "Zerg Evolution Chamber": ((3, 10, 11), ()), "Protoss Forge": ((5, 13, 15), ()),
               "Protoss Templar Archives": ((40, 49), (19, 20, 27, 31)), "Protoss Robotics Support Bay": ((35, 36, 37), ())}
# 둥지와 연구소에서 눌리지만 이 맵에서 할 일이 없는 것들. 연구할 건물이 없는 나머지는 버튼이 안 뜬다.
HIDDEN_UNITS = ("Zerg Drone", "Zerg Zergling", "Zerg Hydralisk", "Zerg Mutalisk", "Zerg Ultralisk", "Zerg Scourge",
                "Zerg Queen", "Zerg Defiler", "Terran Covert Ops", "Terran Physics Lab")
HIDDEN_UPGRADES = (1, 2, 4, 6, 8, 9, 12, 14, 19, 24, 25, 26, 33, 41, 42, 43, 47)
HIDDEN_TECHS = (2, 7, 11, 25)
# 편대 유닛이 원래 쓰는 기술과, 연구할 곳이 없어 처음부터 끝내 두는 능력 업그레이드.
# 영웅은 기술이 "사용 불가" 면 연구 없이 쓰던 것도 못 쓴다.
CLOAK = 9
SKILLS = {"Terran Wraith": ((CLOAK,), ()), "Tom Kazansky (Wraith)": ((CLOAK,), ()),
          "Terran Battlecruiser": ((8,), (23,)), "Norad II (Battlecruiser)": ((8,), ()),
          "Hyperion (Battlecruiser)": ((8,), ()), "Gerard DuGalle (BattleCruiser)": ((8,), ()),
          "Protoss Scout": ((), (41, 42)), "Protoss Arbiter": ((21, 22), (44,)), "Danimoth (Arbiter)": ((21, 22), ()),
          "Protoss Corsair": ((25,), (47,)), "Raszagal (Corsair)": ((25,), ()),
          "Terran Marine": ((0,), (16,)), "Jim Raynor (Marine)": ((0,), ()), "Terran Firebat": ((0,), ()), "Gui Montag (Firebat)": ((0,), ()),
          "Terran Ghost": ((1,), ()), "Terran Vulture": ((), (17,)), "Jim Raynor (Vulture)": ((), (17,)), "Terran Goliath": ((), (54,)),
          "Zerg Zergling": ((), (27, 28)), "Zerg Hydralisk": ((), (29, 30)), "Zerg Ultralisk": ((), (52, 53)), "Zerg Lurker": ((11,), ()),
          "Protoss Zealot": ((), (34,)), "Protoss Dragoon": ((), (33,)),
          "Terran Medic": ((24, 30), ()), "Terran Science Vessel": ((2, 7), ()), "Magellan (Science Vessel)": ((2, 7), ()), "Zerg Queen": ((13, 17), ()),
          "Matriarch (Queen)": ((13, 17), ()), "Zerg Defiler": ((15,), ()), "Unclean One (Defiler)": ((15,), ()), "Protoss High Templar": ((19,), ()),
          "Tassadar (Templar)": ((19,), ()), "Protoss Dark Archon": ((31,), ())}
# 편대가 쓰면 놀이가 깨져 막는 기술: 유닛 → (기술들, 무엇을, 까닭)
SHUT = {**dict.fromkeys(("Terran Vulture", "Jim Raynor (Vulture)"), ((3,), "마인은 막았습니다", "깔아 둔 마인이 다음 단계까지 남습니다")),
        **dict.fromkeys(("Terran Siege Tank (Tank Mode)", "Edmund Duke (Tank Mode)"), ((5,), "시즈 모드는 막았습니다", "게임이 다른 유닛으로 세어 편대가 전멸한 것으로 봅니다")),
        **dict.fromkeys(("Terran Ghost", "Sarah Kerrigan (Ghost)", "Samir Duran (Ghost)", "Alexei Stukov (Ghost)", "Infested Kerrigan (Infested Terran)", "Infested Duran"),
                        ((10,), "고스트의 클로킹은 막았습니다", "적에게 탐지 수단이 없으면 숨는 순간 아무도 못 때립니다")),
        "Protoss High Templar": ((20, 23), "합체와 환상은 막았습니다", "게임이 다른 유닛으로 셉니다"),
        **dict.fromkeys(("Protoss Dark Templar", "Protoss Dark Templar (Hero)"), ((28,), "합체는 막았습니다", "게임이 다른 유닛으로 셉니다")),
        "Zerg Hydralisk": ((32,), "럴커 변태는 막았습니다", "게임이 다른 유닛으로 셉니다"),
        **dict.fromkeys(("Zerg Defiler", "Unclean One (Defiler)"), ((16,), "컨슘은 막았습니다", "제 편대를 먹습니다")),
        "Protoss Dark Archon": ((27,), "마인드 컨트롤은 막았습니다", "뺏은 적이 다음 단계까지 남습니다")}
WHERE, NAMES = {"air": "공중을", "ground": "땅을"}, {"air": "공중", "ground": "땅"}
# 쏘지 않고 마법을 쓰는 적. 배운 맵에도 나온다. 메딕의 치료만 모의가 센다
CASTERS = ("Terran Medic", "Protoss High Templar", "Tassadar (Templar)", "Aldaris (Templar)", "Zerg Defiler", "Unclean One (Defiler)",
           "Terran Science Vessel", "Magellan (Science Vessel)", "Protoss Dark Archon", "Zerg Queen", "Matriarch (Queen)", "Protoss Arbiter", "Danimoth (Arbiter)")


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class Refused(ValueError):
    """설계를 거절한다. 문제마다 고칠 방향이 붙는다."""

    def __init__(self, title: str, found):
        super().__init__(title + "\n" + "\n".join(f"  - {what}\n      → {how}" for what, how in found))


def refuse(title: str, found) -> None:
    if found:
        raise Refused(title, found)


def refuse_all(*groups) -> None:
    """(제목, 문제) 묶음을 한꺼번에 알린다. 한 가지를 고친 뒤에야 다음 문제가 보이는 일이 없게 한다."""
    groups = [g for g in groups if g[1]]
    if groups:
        rest = "".join("\n" + str(Refused(*g)) for g in groups[1:])
        first = Refused(*groups[0])
        first.args = (str(first) + rest,)
        raise first


def unit_stats() -> dict:
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                          capture_output=True, stdin=subprocess.DEVNULL)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    return json.loads(proc.stdout)


# --- 유닛 ---

def _why_not(role: str, row: dict, game: dict, stats: dict, by_name: dict) -> str | None:
    """이 역할에 이 유닛을 쓰면 놀이가 깨지는 까닭. 괜찮으면 None. 이름 목록으로 막지 않고 게임이 막는 것과 놀이가 안 되는 것만 막는다."""
    name, ours = row["name"], [r for r, _n in game["squad"]]
    stuck = unit_facts.limits(name)
    if stuck or row["invincible"]:
        return "; ".join(stuck) or "늘 무적이라 잡을 수 없습니다"
    if unit_facts.pace(name) is None and name != "Spider Mine":
        return "움직이지도 싸우지도 않는 물건입니다"
    if name == rules.GIVE_UP and game["rules"]["give_up"]:
        return "라바에서 뽑는 포기 버튼으로 씁니다. rules.give_up 을 false 로 하면 쓸 수 있습니다"
    if role not in ours and name == rules.COUNTERS["beat"]:
        return "순위표를 세는 칸으로 씁니다"
    if role not in ours and name in {u for pair in rules.strike_fx(game).values() for u in pair}:
        return "폭격 보스의 표시나 폭발 그림으로 이미 씁니다. 그 보스의 strike 에 mark 나 blast 로 다른 유닛을 적으면 쓸 수 있습니다"
    air, ground = (balance._gun(stats, row, k) for k in ("air", "ground"))
    if role in ours:
        if not unit_facts.pace(name):
            return "움직이지 못합니다"
        if "Critter" in name:
            return "저 혼자 돌아다녀 몰 수 없습니다"
        if name in unit_facts.DIES and role == ours[0]:
            return "한 번 부딪치면 사라집니다. squad 의 둘째부터 섞을 수 있습니다"
        if not air and not ground and role == ours[0]:
            return "공격하지 못합니다. 탐지나 치료로 거드는 유닛은 squad 의 둘째부터 섞을 수 있습니다"
        shop = game["upgrades"]
        if role == ours[0] and shop and shop["attack"] and balance.gun_line(stats, row)[0] not in LABS:
            return "공격 업그레이드가 없는 유닛입니다. upgrades.attack 을 0 으로 하고 bend.upgrades 에 까닭을 적거나 upgrades 를 null 로 하세요"
        return None
    team = [stats[str(by_name[game["roles"][r]["unit"]])] for r in ours if game["roles"][r]["unit"] in by_name]
    if team and not any(balance._gun(stats, u, "air" if row["flyer"] else "ground") for u in team):
        return "편대의 어느 유닛도 이 적을 때리지 못합니다"
    return None


def hidden(row: dict) -> bool:
    """숨어서 싸우는 유닛인가. 탐지가 없으면 못 때리므로 rules 가 서로 시야를 나눠 보이게 한다."""
    return bool(row["permanent_cloak"]) or row["name"] in ("Zerg Lurker", "Spider Mine")


def threats(game: dict, ids: dict, stats: dict) -> tuple[list, list]:
    """(거절할 것, 알릴 것). 편대를 해칠 것이 하나도 없는 싸움은 거절하고, 모의로 못 재는 마법은 알린다."""
    bad, notes, name = [], [], {r: stats[str(i)]["name"] for r, i in ids.items()}
    ours, seen = [r for r, _n in game["squad"]], set()
    kinds = {"air" if stats[str(ids[r])]["flyer"] else "ground" for r in ours if not game["roles"][r].get("helper")}
    hits = lambda r: any(balance._gun(stats, stats[str(ids[r])], k) for k in kinds)
    for f in rules.fights(game):
        rows = f["first"] + [g for _a, gs in f["waves"] for g in gs]
        foes = {r for r, _n, _at in rows}
        seen |= foes
        tricks = {k["kind"] for k in f["boss"]["gimmicks"]} if f["boss"] else set()
        if not any(hits(r) or name[r] in CASTERS and name[r] != "Terran Medic" for r in foes) and not tricks & {"touch", "summon", "strike"}:
            bad.append((f"{f['kind']}.{f['id']} 에 편대를 해칠 적이 없습니다", f"{' 나 '.join(WHERE[k] for k in sorted(kinds))} 쏘는 적을 섞으세요. 메딕은 그 적을 치료하는 몫입니다"))
        lit = {at for r, _n, at in rows if name[r] == "Protoss Pylon"}
        dark = sorted({r for r, _n, at in rows if stats[str(ids[r])]["flags"] & 0x80000 and at not in lit})
        if dark:
            bad.append((f"{f['kind']}.{f['id']} 의 {', '.join(dark)} 는 파일런이 없어 꺼져 있습니다", "Protoss Pylon 역할을 만들어 foes 에서 그 건물보다 앞에, 같은 자리에 하나 넣으세요"))
    for r in sorted(seen - set(ours)):
        if name[r] in CASTERS and name[r] != "Terran Medic":
            notes.append((f"{r}({name[r]})의 마법은 난이도에 안 셌습니다", "컴퓨터가 마법을 얼마나 쓰는지는 게임에서 봐야 합니다" + (". 둘레의 적을 숨기니 이것부터 잡아야 합니다" if "Arbiter" in name[r] else "")))
        elif not hits(r) and name[r] != "Terran Medic" and not any(b["role"] == r for b in game["bosses"]):
            notes.append((f"{r}({name[r]})은 {'이나 '.join(NAMES[k] for k in sorted(kinds))}을 못 때립니다", "몸으로 막는 몫밖에 안 됩니다. 일부러 섞은 것이면 그대로 두세요"))
    for r in sorted(seen | set(ours)):
        why = unit_facts.rough(name[r])
        if why and name[r] != "Zerg Scourge" and name[r] not in CASTERS:
            notes.append((f"{r}({name[r]})은 {why}. 모의가 힘을 잘 못 잽니다", "게임에서 확인하세요" + (". 컴퓨터의 러커가 스스로 묻는지도 보세요" if name[r] == "Zerg Lurker" and r not in ours else "")))
    helpers = [r for r in ours if game["roles"][r].get("helper")]
    if helpers:
        notes.append((f"squad 의 {', '.join(helpers)} 는 싸우지 못해 난이도에 안 셌습니다", "이것만 남으면 전멸로 칩니다"))
    return bad, notes


def unbuilt(game: dict, spots: dict) -> list:
    """적으로 세우는 건물 가운데 게임이 안 세울 것. 싸움마다 나오는 차례대로 세워 본다."""
    out, yards, now = [], rules.yards(game, spots), rules.beats(game)
    unit = {r: s["unit"] for r, s in game["roles"].items()}
    if not yards["kind"]:
        return out
    for f in rules.fights(game):
        where, w = f"{f['kind']}.{f['id']}", simulate.World("", [1], yards=yards)
        early, late, waves = rules.muster(f, game, spots)
        for turn, rows in ((0, early), (2, late), *((60 * k, rows) for k, rows in enumerate(waves, 1))):
            w.now = turn
            w.eyes.update(dict.fromkeys([s for v in w.units.values() for s in v], turn))       # 뒤에 오는 떼 때는 앞의 적이 아직 남아 보고 있다고 친다
            for role, n, name in rows:
                w.act("Player 1", "Create Unit", ["Player 8", unit[role], str(n), name + " 1"])
        for name, why in dict.fromkeys((name, why) for name, _spot, why in w.unbuilt):
            out.append((f"{where} 의 {name} 이 게임에서 안 섭니다: {why}",
                        f"저그 건물은 처음부터, 서로 {rules.SIGHT}타일 넘게 떨어진 자리에 하나씩 두세요" if "크립" in why else "파일런을 같은 자리에 함께 적으세요" if "파일런" in why else "자리를 나누세요"))
        if any(yards["kind"].get(unit[r]) == "creep" for r, _n, _s in sum(waves, [])):
            out.append((f"{where}: 뒤에 오는 떼(after)의 저그 건물은 게임에서 안 섭니다", "먼저 나온 적이 돌아다니며 보고 있는 땅이라 크립이 있어야 합니다. after 를 빼서 처음부터 세우거나 터렛으로 바꾸세요"))
        rows = early + late + sum(waves, [])
        if any("+" in s and int(s.split("+")[1]) >= len(rules.SIDES) for _r, _n, s in rows):
            out.append((f"{where}: 한 자리에 건물이 {len(rules.SIDES)}채를 넘습니다", "자리를 나누세요"))
        if any(yards["kind"].get(unit[r]) == "creep" for r, _n, _s in rows):
            if any(game["roles"][r].get("hidden") for r, _n in game["squad"]):
                out.append((f"{where}: 숨는 편대면 저그 건물이 안 섭니다", "적이 사람의 시야를 받아 늘 보고 있는 땅이 됩니다. 터렛으로 바꾸세요"))
            if 2 * (rules.WON_END - rules.WON + now["SPAWN"] - rules.READY) <= rules.STALE:
                out.append((f"{where}: 앞 싸움의 적이 보던 땅이 아직 보여 저그 건물이 안 섭니다", "rules.notice 나 spin 을 늘리세요"))
    tricks = [(b["id"], k["foe"][0]) for b in game["bosses"] for k in b["gimmicks"] if "foe" in k and yards["kind"].get(unit[k["foe"][0]])]
    return out + [(f"bosses.{b}: 건물({r})은 부하로 부를 수 없습니다", "움직이는 유닛을 적으세요") for b, r in tricks]


def resolve(game: dict, stats: dict) -> tuple[dict[str, int], list]:
    """역할마다 유닛 번호를 찾고, 놀이가 깨지는 유닛을 까닭과 함께 막는다."""
    by_name = {row["name"]: int(n) for n, row in stats.items()}
    ids, bad = {}, []
    used = {r for r, _n in game["squad"]} | {r for f in rules.fights(game) for r, _n, _at in f["first"] + [g for _a, gs in f["waves"] for g in gs]}
    used |= {k["foe"][0] for b in game["bosses"] for k in b["gimmicks"] if "foe" in k}      # 안 나오는 역할은 무엇이든 괜찮다
    for role, spec in game["roles"].items():
        name = spec.get("unit")
        if name not in by_name:
            bad.append((f"{role}: 모르는 유닛 {name}", "splash-cli unit types 의 영어 이름으로 적으세요"))
            continue
        why = role in used and _why_not(role, stats[str(by_name[name])], game, stats, by_name)
        if why:
            bad.append((f"{role}: {name} 은 쓸 수 없습니다", why))
        elif by_name[name] in ids.values():
            other = next(r for r, i in ids.items() if i == by_name[name])
            bad.append((f"{role} 과 {other} 이 같은 유닛({name})입니다", "이름과 능력치가 유닛 종류마다 하나라 나눌 수 없습니다"))
        ids[role] = by_name[name]
        spec["fixed"] = unit_facts.pace(name) == 0
        row, guns_ = stats[str(by_name[name])], [balance._gun(stats, stats[str(by_name[name])], k) for k in ("ground", "air")]
        for key, on in (("helper", role in [r for r, _n in game["squad"]] and not any(guns_)), ("hidden", hidden(row)), ("detector", row["detector"])):
            if on:
                spec[key] = True
    return ids, bad


def abilities(game: dict, ids: dict, stats: dict) -> dict:
    """편대가 쓰는 연구소·업그레이드·기술. 여기 없는 버튼은 모두 감춘다."""
    techs, done, notes, shut, shop = set(), set(), [], set(), game["upgrades"]
    for role, _n in game["squad"]:
        name = stats[str(ids[role])]["name"]
        have, ready = SKILLS.get(name, ((), ()))
        if name in SHUT:
            notes.append(SHUT[name][1:])
            shut |= set(SHUT[name][0])
        if CLOAK in have and not game["rules"].get("cloak"):
            notes.append(("클로킹은 막았습니다", "적에게 탐지 수단이 없으면 숨는 순간 아무도 못 때립니다. 탐지하는 적을 모든 번호에 넣고 rules.cloak 을 true 로 하면 열립니다"))
            continue                         # 숨는 데 쓰는 에너지 업그레이드도 함께 뺀다
        techs, done = techs | set(have), done | set(ready)
    row = stats[str(ids[game["squad"][0][0]])]
    weapon, armor = balance.gun_line(stats, row)[0], row["armor_upgrade"]
    sold = [line for line, top in ((weapon, shop["attack"]), (ARMOR_LABS[armor], shop["armor"])) if top] if shop else []
    return {"research": {up: top for up, top in ((weapon, shop["attack"]), (armor, shop["armor"])) if top} if shop else {},
            "labs": tuple(dict.fromkeys(name for line in sold for name in (LABS[line][0], *LABS[line][1]))), "shut": shut, "techs": tuple(techs), "done": tuple(done), "notes": notes}


def parts(stats: dict, uid: int) -> list[int]:
    """무기가 따로 든 것: 포탑, 인터셉터, 스캐럽."""
    shot = unit_facts.AMMO.get(stats[str(uid)]["name"])
    return [i for i in (stats[str(uid)]["subunit1"],) if i != 228] + [int(k) for k, v in stats.items() if v["name"] == shot]


def guns(stats: dict, uid: int) -> set:
    """유닛과 포탑, 탄이 쓰는 무기 번호."""
    return {stats[str(i)][k] for i in (uid, *parts(stats, uid)) for k in ("ground_weapon", "air_weapon")} - {130}


def more_faults(game: dict, ids: dict, stats: dict) -> list:
    """유닛 표나 설치본을 봐야 아는 잘못: 무기를 함께 쓰는 유닛, 없는 소리, 숨은 편대를 못 보는 번호."""
    out, shot = [], {}
    for role, uid in ids.items():
        for gun in guns(stats, uid):
            other = shot.setdefault(gun, role)
            if other != role and game["roles"][role].get("stats", {}).get("damage") != game["roles"][other].get("stats", {}).get("damage"):
                out.append((f"roles.{role} 과 roles.{other} 는 같은 무기를 써서 damage 를 따로 줄 수 없습니다", "둘에 같은 값을 적거나 다른 유닛을 쓰세요"))
    for key, path in game["sounds"].items():
        if subprocess.run([scmap.find_cli(), "has-asset", scmap.find_install(), path], capture_output=True, stdin=subprocess.DEVNULL).stdout.decode("utf-8", "replace").strip()[:2] != "있음":
            out.append((f"sounds.{key}: 게임에 {path} 가 없습니다", "splash-cli has-asset 으로 있는 소리를 찾아 적으세요"))
    for who, pair in rules.strike_fx(game).items():
        names = {v["name"]: v for v in stats.values()}
        for name in pair:
            if name not in names or unit_facts.limits(name) or not unit_facts.pace(name):
                out.append((f"bosses.{who} 의 폭격 그림 {name} 을 쓸 수 없습니다", "mark 와 blast 에는 트리거로 만들 수 있는 움직이는 유닛의 영어 이름을 적으세요"))
    if game["rules"].get("cloak"):
        blind = [f"{f['kind']}.{f['id']}" for f in rules.fights(game) if not any(game["roles"][r].get("detector") for r, _n, _at in f["first"])]
        if blind:
            out.append((f"rules.cloak 인데 탐지하는 적이 없는 싸움: {', '.join(blind)}", "처음부터 터렛, 스포어, 베슬, 이그드라실처럼 탐지하는 것이 나오게 하세요"))
    return out


# --- 설계 읽기 ---

def read_design(path: str, stats: dict, changes: dict | None = None, extra_text: dict | None = None, others=()):
    """(설계, 땅, 글 자료, 유닛 번호, 알릴 것). 꼴이 틀리면 까닭을 모아 거절한다."""
    game = load(path)
    for key, value in (changes or {}).items():
        if key == "units":
            for role, unit in value.items():
                if role not in game.get("roles", {}):
                    raise ValueError(f"--unit 의 역할이 없습니다: {role}. 역할: {', '.join(game.get('roles', {}))}")
                game["roles"][role]["unit"] = unit
        elif key == "players_why":
            if value:
                game.setdefault("bend", {})["players"] = value
        elif value is not None:
            game[key] = value
    filled = rules.settle(game)
    here = os.path.dirname(os.path.abspath(path))
    ground = kit.Ground(os.path.join(here, game.get("ground", "ground.py")), max(1, min(int(game["players"]), rules.SEATS)))
    text = load(os.path.join(here, game.get("text", "text.json")))
    text["extra"] = {**text.get("extra", {}), **(extra_text or {})}
    wrong, notes = check.design(game, ground.spots)
    ids, units = ({}, []) if wrong else resolve(game, stats)
    if not wrong and not units:
        units, more = threats(game, ids, stats)
        units, notes = units + more_faults(game, ids, stats) + unbuilt(game, ground.spots), notes + more
    if filled:
        notes.insert(0, ("안 적은 칸은 배운 맵의 방식으로 채웠습니다: " + ", ".join(filled), "다르게 하려면 그 칸을 적으세요"))
    lines, quiet = ([], []) if wrong else words.problems(text, game)
    paths = sorted(glob.glob(os.path.join(HERE, "examples", "*", "design.json")))
    twins = check.fresh(game, ground, text, path, [*paths, *others]) if not wrong and "similar" not in game.get("bend", {}) else []
    refuse_all(("설계가 골격에 맞지 않습니다. (design.json)", wrong), ("유닛을 쓸 수 없습니다. (design.json 의 roles)", units),
               ("글이 모자랍니다. (text.json, 칸 설명은 --slots)", lines),
               ("앞서 만든 맵과 닮았습니다.", twins))
    return game, ground, text, ids, notes + quiet


def make_plan(game: dict, ground, grid, ids: dict, stats: dict) -> dict:
    """balance 가 쓰는 꼴. 자리와 걷기 칸은 싸움터 하나의 것이다."""
    done = {r: SKILLS.get(stats[str(ids[r])]["name"], ((), ()))[1] for r, _n in game["squad"]}
    units = {r: balance.fighter(stats, ids[r], s.get("stats"), done.get(r, ())) for r, s in game["roles"].items()}
    px = lambda p: (p[0] * 32 + 16, p[1] * 32 + 16)
    return dict({k: v for k, v in game.items() if k not in ("concept", "worries")}, units=units, grid=grid, fights=rules.fights(game),
                start=px(ground.start), spots={k: px(p) for k, p in ground.spots.items()})


# --- 조립 ---

def locations(game: dict, ground) -> dict[str, tuple[int, int, int, int]]:
    """이름 → 픽셀 상자."""
    out = {}
    for p in range(1, game["players"] + 1):
        out[f"arena {p}"] = tuple(v * 32 for v in ground.territory(p))
        out[f"start {p}"] = tuple(v * 32 for v in ground.spot_box(p, "start"))
        for s in ground.spots:
            out[f"{s} {p}"] = tuple(v * 32 for v in ground.spot_box(p, s))
        for name, (a, b) in rules.plots(game, ground.spots).items():      # 한 자리에 건물이 여럿이면 옆으로 벌린 자리
            left, top, right, bottom = out[f"{name.split('+')[0]} {p}"]
            out[f"{name} {p}"] = (left + a * 32, top + b * 32, right + a * 32, bottom + b * 32)
        x, y = out[f"start {p}"][:2]
        out[f"wing {p}"] = (x, y, x + 64, y + 64)
        size = lambda b, kind: next((k["size"] for k in b["gimmicks"] if k["kind"] == kind), 2) * 32
        for n, b in enumerate(game["bosses"], 1):
            out[f"boss {n} {p}"] = (x, y, x + size(b, "touch"), y + size(b, "touch"))
        wide = max([size(b, "strike") for b in game["bosses"]] or [64])
        out[f"mark {p}"] = (x, y, x + wide, y + wide)
    if ground.spare():
        out[f"spare {ground.players}"] = tuple(v * 32 for v in ground.spare())
    if len(out) > 230:
        raise ValueError(f"로케이션이 {len(out)}개입니다. 자리나 보스를 줄이세요 (맵 하나에 255개까지)")
    return out


def check_extra_objects(extra: dict, taken, ground) -> None:
    if set(extra) - {"locations", "units"}:
        raise ValueError("얹는 자리 파일에는 locations 와 units 만 적습니다")
    for loc in extra.get("locations", []):
        if loc["name"] in taken:
            raise ValueError(f"이미 있는 로케이션 이름입니다: {loc['name']}")
        if not (0 <= loc["x"] and 0 <= loc["y"] and loc["w"] > 0 and loc["h"] > 0
                and loc["x"] + loc["w"] <= ground.w and loc["y"] + loc["h"] <= ground.h):
            raise ValueError(f"로케이션 {loc['name']} 이 싸움터 밖입니다")
    for u in extra.get("units", []):
        if u["owner"] not in (12, "me"):
            raise ValueError(f"{u['unit']}: owner 는 12(중립)나 \"me\"(그 사람)로 적으세요. 1~7 은 사람이 앉는 자리이고, 8 은 적이라 단계가 끝나지 않습니다")


def build(out: str, design: str, stats: dict, extra_triggers="", extra_objects=None, changes=None,
          extra_text=None, seeds=3, quick=False, keep=False, others=()) -> dict:
    """맵을 만든다. 설계가 기준에 못 미치면 Refused 를 던지고 아무것도 남기지 않는다.

    quick 은 테스트용이다. 승산만 건너뛴다. keep 이면 거절된 지형을 볼 수 있게 `이름-REJECTED.scx` 로 남긴다."""
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    game, ground, text_data, ids, notes = read_design(design, stats, changes, extra_text, others)
    text = words.Text(text_data, game)
    where, more = locations(game, ground), extra_objects or {}
    check_extra_objects(more, where, ground)
    logic = rules.build(game, text, ground, extra_triggers, [loc["name"] for loc in more.get("locations", [])])
    n, roles, skill = game["players"], game["roles"], abilities(game, ids, stats)

    # 임시 폴더에서 만들고 다 된 것만 옮긴다. CLI 가 파일 이름으로 임시 자리를 잡아, 초안
    # 이름이 같으면 나란히 돌린 다른 실행과 부딪친다.
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(out))) as tmp:
        draft = os.path.join(tmp, os.path.basename(tmp) + ".scx")
        cli = scmap.new_map(draft, *ground.size, ground.tileset, terrain=ground.base, melee=False)
        grid = kit.paint(cli, scmap, ground)
        plan = make_plan(game, ground, grid, ids, stats)
        sizes = {v["name"]: (v["place_w"], v["place_h"]) for v in stats.values()}
        row = [(name, *sizes[name]) for name in (rules.NEST, *skill["labs"])]
        land, seen = check.land(grid, ground, plan)
        land += flat_home(cli, ground, sum(w for _n, w, _h in row), max(h for _n, _w, h in row))
        land += firm_spots(cli, ground, plan)
        flow, odds = check.flow(logic, plan), []
        notes += seen + skill["notes"]
        if not quick and not land:           # 땅이 틀리면 적이 못 걸어 승산은 재나 마나다
            odds, said = check.odds(plan, balance.study(plan, seeds))
            if odds:                         # 판 수가 적어 튄 것일 수 있으니 거절하기 전에 세 배로 다시 센다
                odds, said = check.odds(plan, balance.study(plan, seeds * 3))
            notes += said
        try:
            refuse_all(("지형이 기준에 못 미칩니다. (ground.py)", land), ("진행이 끝나지 않습니다. (얹은 트리거)", flow),
                       ("고른 난이도와 맞지 않습니다. 자세한 표는 --check-balance 로 봅니다. (design.json)", odds))
        except Refused:
            if keep:
                cli.set_map_name("REJECTED", "REJECTED")
                os.replace(draft, out[:-4] + "-REJECTED.scx")
            raise

        cli.set_map_name(text("title"), text("description").replace("\n", "\r\n"))
        race = RACES.get(stats[str(ids[game["squad"][0][0]])]["staredit_group"] & 7, "zerg")
        scmap.setup_usemap_players(cli, n, [8], race, "terran")
        for i, key in enumerate(("force_players", "force_foes"), 1):
            cli.edit("force", "set", draft, str(i), "--name", text(key))
        if game["rules"]["finish"] == "first":      # 배운 맵처럼 사람 세력의 동맹 승리를 꺼, 먼저 깬 한 사람만 이긴다
            cli.edit("force", "set", draft, "1", "--allied-victory", "off")
        if game["rules"]["view"] == "own":          # 켜 두면 남의 싸움터가 저절로 보인다
            cli.edit("force", "set", draft, "1", "--shared-vision", "off")
        for name, box in where.items():
            cli.edit("location", "add", draft, *map(str, box), "--name", name)
        set_units(cli, draft, game, ids, stats, text, skill)

        people = [str(p) for p in range(1, n + 1)]
        for p in (*range(1, n + 1), 8):  # 처음 화면이 잡히는 표시일 뿐이라 건물과 겹쳐도 된다
            ox, oy = ground.origin(p if p <= n else 1)
            cli.place("Start Location", ox + ground.home[0] + 5 + (p > n), oy + ground.home[1] + 1, owner=p, check=False)
        fixed = len(cli.units())            # 여기부터 놓는 건물은 모두 무적이다
        for p in range(1, n + 1):
            ox, oy = ground.origin(p)
            left, top = (ox + ground.home[0]) * 32, (oy + ground.home[1]) * 32
            for name, wide, tall in row:        # 짓는 칸에 맞춰 왼쪽부터 붙여 놓는다
                x, y = left + wide * 16, top + tall * 16
                cli.place(name, x // 32, y // 32, owner=p, sub_x=x % 32, sub_y=y % 32, check=False)
                left += wide * 32
        for i in range(fixed, len(cli.units())):
            cli.edit("unit", "set", draft, str(i), "--invincible", "on")
        for p in people:                    # 얹는 것은 싸움터마다 하나씩 놓는다
            ox, oy = ground.origin(int(p))
            for loc in more.get("locations", []):
                box = (ox + loc["x"], oy + loc["y"], ox + loc["x"] + loc["w"], oy + loc["y"] + loc["h"])
                cli.edit("location", "add", draft, *(str(v * 32) for v in box), "--name", f"{loc['name']} {p}")
            for u in more.get("units", []):
                at = len(cli.units())
                cli.place(u["unit"], ox + u["x"], oy + u["y"], owner=int(p) if u["owner"] == "me" else u["owner"])
                if u.get("invincible"):
                    cli.edit("unit", "set", draft, str(at), "--invincible", "on")
        for p in range(1, n + 1):           # 저마다 자기 싸움터만 밝힌다. 맵의 나머지는 검게 가려진 채다
            scmap.reveal_rect(cli, n, *ground.origin(p), ground.w, ground.h, spacing=14, owners=[p])

        cli.apply_triggers(logic)
        cli.apply_briefing(words.briefing(text, roles[game["squad"][0][0]]["unit"]))
        notes += [(line, "벽에 걸려 유닛이 안 나올 뻔한 자리를 옮겼습니다") for line in spawn_spots.nudge(draft)]
        # 게임은 주인이 안 가 본 검은 땅에는 건물을 안 세운다. 컴퓨터 것만 걷는다. 사람 화면은 그대로 검다
        cli.edit("fog", "all", draft, "8", "off")
        if any(b & 0x80 for b in chunk(cli, "MASK")[0]):
            raise CliError("컴퓨터의 가리개가 안 걷혔습니다")
        if not cli.roundtrip():
            raise CliError("다시 저장했더니 CHK 가 달라졌습니다")
        refuse("저장된 맵의 값이 설계와 다릅니다.", saved_values(cli, game, ids, stats, skill))
        os.replace(draft, out)
    return {"notes": notes, "plan": plan}


def saved_values(cli, game, ids, stats, skill) -> list[tuple[str, str]]:
    """맵을 다시 읽어 능력치와 업그레이드가 설계와 같은지 견준다. 모의는 설계 값으로 셌으니 다르면 승산이 거짓이 된다."""
    out = []

    def number(got, label):
        return int(re.search(rf"^\s*{label}\s*: *(\d+)", got, re.M).group(1))
    for role, spec in game["roles"].items():
        got = cli.run("unitdef", "get", cli.path, str(ids[role]))
        own = spec.get("stats", {})
        if re.search(r"기본값\s*: 예", got):
            if own:
                out.append((f"roles.{role}.stats 가 맵에 들어가지 않았습니다", "같은 유닛을 다른 곳에서 되돌리는지 보세요"))
            continue
        for key, label in (("hp", "체력"), ("shields", "방패"), ("armor", "방어력")):
            want, have = own.get(key, stats[str(ids[role])][key]), number(got, label)
            if want != have:
                out.append((f"roles.{role} 의 {key}: 설계 {want}, 맵 {have}", "유닛 능력치는 종류마다 하나입니다. 같은 유닛에 값을 두 번 적었는지 보세요"))
        if "damage" in own:
            body = chunk(cli, "UNIx")[0]
            have = {struct.unpack_from("<H", body, DAMAGE_AT + g * 2)[0] for g in guns(stats, ids[role])}
            if have != {own["damage"]}:
                out.append((f"roles.{role} 의 damage: 설계 {own['damage']}, 맵 {sorted(have)}", "같은 무기를 쓰는 유닛에 다른 값을 적었는지 보세요"))
    for up, top in skill["research"].items():
        got, shop = cli.run("upgrade", "get", cli.path, str(up)), game["upgrades"]
        have = tuple(int(re.search(p, got).group(1)) for p in (r"최대 (\d+)", r"시작 (\d+)", r"미네랄\s*: (\d+)", r"미네랄\s*: \d+ \(\+(\d+)"))
        if have != (top, shop["start"], shop["cost"], shop["step"]):
            out.append((f"upgrades: 설계 {(top, shop['start'], shop['cost'], shop['step'])}, 맵 {have}", "업그레이드를 다른 곳에서 고치는지 보세요"))
    return out


def flat_home(cli, ground, wide: int, tall: int) -> list[tuple[str, str]]:
    """건물 줄이 놓일 땅이 평평한가. 아니면 놓을 수 있는 자리를 알려 준다."""
    ox, oy = ground.origin(1)

    def fits(x, y):
        cells = [cli._prop_at(ox + a, oy + b) for b in range(y, y + tall) for a in range(x, x + wide)]
        return all(c and c[1] and c[2] and c[0] == cells[0][0] for c in cells)
    hx, hy = ground.home
    if not fits(hx, hy):
        near = sorted((math.dist((x, y), (hx, hy)), x, y) for y in range(ground.h - tall) for x in range(ground.w - wide) if fits(x, y))
        spots = ", ".join(f"({x}, {y})" for _d, x, y in near[:3])
        return [(f"HOME {ground.home} 에 건물 줄({wide}x{tall}타일)을 놓을 수 없습니다. 지을 수 없는 땅이 섞였습니다",
                 f"HOME 을 {spots} 쪽으로 옮기세요" if spots else "HOME 둘레의 땅을 넓히세요. 못 짓는 바닥은 NOTES.md 의 타일셋 표에 있습니다")]
    return []


def firm_spots(cli, ground, plan) -> list[tuple[str, str]]:
    """적으로 세우는 건물이 차지할 칸은 걷기만 되어서는 모자라고 지을 수 있어야 한다. 아니면 게임이 안 만든다."""
    ox, oy = ground.origin(1)
    out, at, sizes = [], rules.yards(plan, ground.spots)["at"], unit_facts.table()
    for f in plan["fights"]:
        early, late, waves = rules.muster(f, plan, ground.spots)
        for role, _n, name in early + late + sum(waves, []):
            unit = plan["roles"][role]["unit"]
            if not unit_facts.building(unit):
                continue
            (x, y), w, h = at[name], max(3, sizes[unit]["place_w"]), max(3, sizes[unit]["place_h"])      # 로케이션 한가운데에 선다
            x, y = x - w // 2, y - h // 2
            inside = x >= 1 and y >= 1 and x + w < ground.w and y + h < ground.h
            if not inside or not all((c := cli._prop_at(ox + a, oy + b)) and c[2] for a in range(x, x + w) for b in range(y, y + h)):
                out.append((f"SPOTS 의 자리 {name.split('+')[0]} 둘레에 지을 수 없는 바닥이 있어 {role} 이 안 나올 수 있습니다",
                            f"그 자리 둘레 {w}x{h} 를 지을 수 있는 바닥으로 칠하세요" + (". 한 자리에 건물이 여럿이면 옆으로 벌려 세우니 그만큼 넓어야 합니다" if "+" in name else "") + ". NOTES.md 의 타일셋 표를 보세요"))
    return sorted(set(out))


DAMAGE_AT = 3648                             # UNIx 안에서 무기 피해가 시작하는 자리


def chunk(cli, name: str) -> tuple[bytes, bytes, int]:
    """(덩어리, CHK 전체, 덩어리가 시작하는 자리)."""
    raw = cli.path + ".chk"
    try:
        cli.run("chk", cli.path, raw)
        with open(raw, "rb") as f:
            data = f.read()
    finally:
        if os.path.exists(raw):
            os.unlink(raw)
    at = 0
    while data[at:at + 4] != name.encode():
        at += 8 + struct.unpack_from("<i", data, at + 4)[0]
    size = struct.unpack_from("<i", data, at + 4)[0]
    return data[at + 8:at + 8 + size], data, at + 8


def set_damage(cli, game, ids, stats) -> None:
    """무기 피해는 CLI 에 고치는 명령이 없어 UNIx 표에 직접 적는다. 나머지 바이트는 그대로 둔다."""
    want = {g: s["stats"]["damage"] for r, s in game["roles"].items() if "damage" in s.get("stats", {}) for g in guns(stats, ids[r])}
    if not want:
        return
    body, data, at = chunk(cli, "UNIx")
    body = bytearray(body)
    for gun, damage in want.items():
        struct.pack_into("<H", body, DAMAGE_AT + gun * 2, damage)
    for uid in ids.values():                 # 포탑의 기본값도 꺼야 포탑 무기의 피해가 먹는다
        for part in parts(stats, uid) if guns(stats, uid) & set(want) else ():
            body[part] = 0
    raw, packed = cli.path + ".raw.chk", cli.path + ".packed.scx"
    with open(raw, "wb") as f:
        f.write(data[:at] + bytes(body) + data[at + len(body):])
    cli.run("roundtrip", raw, packed)
    os.replace(packed, cli.path)
    os.unlink(raw)


def set_units(cli, draft, game, ids, stats, text, skill) -> None:
    """능력치와 이름, 그리고 열어 둘 버튼. 포기 버튼과 편대 업그레이드 둘만 남기고 모두 감춘다."""
    # 하나라도 정한 유닛은 기본값이 꺼지므로 나머지 칸도 설치본 값으로 채운다.
    for role, spec in game["roles"].items():
        args = []
        if spec.get("stats") or text.data.get("unit_names", {}).get(role):     # 기본값을 꺼야 이름도 게임에 나온다
            row = dict(stats[str(ids[role])], **spec.get("stats", {}))
            for key in STATS:
                args += ["--" + key.replace("_", "-"), str(row[key])]
        if text.data.get("unit_names", {}).get(role):
            args += ["--name", text.data["unit_names"][role]]
        if args:
            cli.edit("unitdef", "set", draft, str(ids[role]), *args)
    if game["rules"]["give_up"]:
        row = next(v for v in stats.values() if v["name"] == rules.GIVE_UP)
        cli.edit("unitdef", "set", draft, rules.GIVE_UP, "--name", text("give_up_name"), "--hp", str(row["hp"]), "--shields", "0",
                 "--armor", "0", "--minerals", "0", "--gas", "0", "--build-time", "15")
    else:
        cli.edit("unitdef", "set", draft, rules.GIVE_UP, "--buildable", "none", "--uses-default", "none")
    for shot in sorted({unit_facts.AMMO[u] for r, _n in game["squad"] for u in [stats[str(ids[r])]["name"]] if u in unit_facts.AMMO}):
        row = next(v for v in stats.values() if v["name"] == shot)      # 탄은 트리거가 채운다. 버튼을 눌러도 미네랄이 안 들게 한다
        cli.edit("unitdef", "set", draft, shot, *(x for k in STATS for x in ("--" + k.replace("_", "-"), str(0 if k in ("minerals", "gas") else 15 if k == "build_time" else row[k]))))
    cli.edit("unitdef", "sync-weapons", draft, cli.install)
    set_damage(cli, game, ids, stats)
    squad = {stats[str(ids[r])]["name"] for r, _n in game["squad"]}
    more = ("Zerg Lurker",) if "Zerg Hydralisk" in squad else ()
    for worker, race in (("Terran SCV", 2), ("Protoss Probe", 4), ("Zerg Drone", 1)):       # 일꾼 편대는 건물을 못 짓는다
        if worker in squad:
            more += tuple(v["name"] for v in stats.values() if unit_facts.building(v["name"]) and v["staredit_group"] & 7 == race and v["minerals"] and not v["hero"])
    for name in HIDDEN_UNITS + ("Zerg Guardian", "Zerg Devourer") + more:
        cli.edit("unitdef", "set", draft, name, "--buildable", "none", "--uses-default", "none")
    extra_ups, extra_techs = ({n for lab in skill["labs"] for n in LAB_BUTTONS.get(lab, ((), ()))[k]} for k in (0, 1))
    for t in sorted({*HIDDEN_TECHS, CLOAK, *skill["techs"], *skill["shut"], *extra_techs}):
        on = "all" if t in skill["techs"] else "none"
        cli.edit("tech", "set", draft, str(t), "--available", on, "--researched", on, "--uses-default", "none")
    for up in sorted({*HIDDEN_UPGRADES, *extra_ups, *skill["done"], *skill["research"]}):
        if up in skill["research"]:
            cli.edit("upgrade", "set", draft, str(up), "--default-costs", "off", "--minerals", str(game["upgrades"]["cost"]), "--mineral-factor", str(game["upgrades"]["step"]),
                     "--gas", "0", "--gas-factor", "0", "--time", "15", "--time-factor", "0",
                     "--start-level", str(game["upgrades"]["start"]), "--max-level", str(skill["research"][up]))
        else:
            level = "1" if up in skill["done"] else "0"
            cli.edit("upgrade", "set", draft, str(up), "--start-level", level, "--max-level", level)


def slots(game: dict | None) -> str:
    """적어야 할 글 칸. 설계를 주면 그 설계가 쓰는 것만."""
    if game:
        rules.settle(game)
    rows = ["글 칸 | 언제 | 무엇을 | 글자 수 | 그 칸에서만 쓰는 자리표"]
    for k in words.needed(game) if game else words.SLOTS:
        when, what, most, more = words.SLOTS[k]
        rows.append(f"{k} | {when} | {what} | {most} | {' '.join('{' + m + '}' for m in more)}")
    rows += ["briefing | 시작 전 브리핑 | 2~5줄 목록 | 160 |", "levels.<id>, bosses.<id> | 무엇이 나올지 알릴 때 | title 과 tip | 110 |",
             "unit_names.<역할> | 유닛 이름 | 바꾸고 싶을 때만 | |", "",
             "어디서나 쓰는 자리표: 역할 이름({wing} 등), {goal} {players} {squad} {lives} {lives_cap} {boss_from} {stars_max} {top} {price}",
             "조사는 {wing:을/를} {wing:이/가} {wing:으로/로} 처럼 적으면 받침에 맞춰 고릅니다.", "",
             "색: \\u0002 기본, \\u0003 노랑(제목·할 일), \\u0004 흰색(이름·숫자), \\u0006 빨강(위험·실패), \\u0007 초록(획득·승리)"]
    return "\n".join(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일 (design.json)")
    ap.add_argument("--slots", action="store_true", help="적어야 할 글 칸을 보여 준다. --design 을 함께 주면 그 설계가 쓰는 것만")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛", help="역할의 유닛을 바꾼다")
    ap.add_argument("--difficulty", help=", ".join(check.DIFFICULTY))
    for key, about in (("players", "사람 자리 수"), ("goal", "깨야 하는 단계 수"), ("lives", "처음 목숨 수")):
        ap.add_argument("--" + key, type=int, help=about)
    ap.add_argument("--players-why", metavar="까닭", help=f"{rules.SEATS}명보다 적게 만드는 까닭")
    ap.add_argument("--against", action="append", default=[], metavar="design.json", help="앞서 만든 설계와도 닮았는지 본다")
    ap.add_argument("--extra-triggers", help="레시피 트리거에 얹을 트리거 글")
    ap.add_argument("--extra-objects", help="싸움터마다 더 놓을 로케이션·유닛 (JSON)")
    ap.add_argument("--extra-text", help="얹는 트리거가 {{text:이름}} 으로 부를 글 (JSON)")
    ap.add_argument("--check-balance", action="store_true", help="조종 실력과 버릇별 승산표를 보여 준다")
    ap.add_argument("--keep-rejected", action="store_true", help="거절돼도 지형을 눈으로 보게 이름-REJECTED.scx 로 남긴다. 쓰면 안 되는 맵이다")
    ap.add_argument("--quick", action="store_true", help="승산은 재지 않는다. 지형과 글을 다듬을 때만 쓴다")
    ap.add_argument("--seeds", type=int, default=3, help="같은 싸움을 몇 번 모의할지")
    args = ap.parse_args(argv)
    if not args.design and not args.slots:
        print(ASK, file=sys.stderr)
        return 2
    if args.slots:
        print(slots(load(args.design) if args.design else None))
        return 0
    if not args.out and not args.check_balance:
        ap.error("만들 맵이나 --check-balance 가 필요합니다")
    try:
        units = dict(pair.split("=", 1) for pair in args.unit if "=" in pair)
        if len(units) != len(args.unit):
            raise ValueError("--unit 은 역할=유닛 꼴로 적습니다")
        changes = {"units": units, **{k: getattr(args, k) for k in ("players", "players_why", "goal", "lives", "difficulty")}}
        stats = unit_stats()
        if args.check_balance:
            game, ground, _text, ids, _notes = read_design(args.design, stats, changes, others=args.against)
            with tempfile.TemporaryDirectory() as tmp:
                cli = scmap.new_map(os.path.join(tmp, "ground.scx"), *ground.size, ground.tileset, terrain=ground.base, melee=False)
                plan = make_plan(game, ground, kit.paint(cli, scmap, ground), ids, stats)
            got = balance.study(plan, args.seeds, [*balance.SKILLS, *balance.HABITS])
            print(balance.report(plan, got))
            for what, how in sum(check.odds(plan, got), []):
                print(f"  - {what}\n      → {how}")
        if args.out:
            extra = ""
            if args.extra_triggers:
                with open(args.extra_triggers, encoding="utf-8") as f:
                    extra = f.read()
            made = build(args.out, args.design, stats, extra, load(args.extra_objects) if args.extra_objects else None, changes,
                         load(args.extra_text) if args.extra_text else None, args.seeds, args.quick, args.keep_rejected, args.against)
            print(f"만들었습니다: {args.out}")
            print("\n".join(f"알림: {what}. {how}" for what, how in made["notes"]))
    except (ValueError, KeyError, OSError, CliError) as e:
        print(f"거절: {e}" if isinstance(e, Refused) else f"실패: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
