"""설계 파일의 모양, 거기서 셈해 내는 값, 맵을 만들기 전에 할 수 있는 검사. 맵은 건드리지 않는다."""
from __future__ import annotations

import collections
import difflib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(1, os.path.join(HERE, "..", "..", "scripts"))
import unit_facts as facts  # noqa: E402

CYCLE = 31 * 0.042                     # 트리거가 한 바퀴 도는 데 걸리는 실제 초(하이퍼 트리거를 안 쓴다)
TIMER_UNIT = 0.672                     # 화면 시계 1의 실제 초
FPS = 1 / 0.042
SIZES = (64, 96, 128, 192, 256)
PICKER = "Terran Civilian"             # 상점과 작은 지도에서 고르는 유닛의 기본값. picker.unit 으로 바꾼다
COLORS = {"기본": 2, "노랑": 3, "흰색": 4, "빨강": 6, "초록": 7}

# 이동 속도(픽셀/프레임). 맵이 바꿀 수 없다. 널리 알려진 값이고 게임에서 재지는 않았다. 쓸 수 있는 유닛의 목록이 아니다. 여기 없는 유닛은 unit_facts 에서 읽는다
SPEED = {"Terran Marine": 4.0, "Terran Firebat": 4.0, "Terran Ghost": 4.0, "Terran Vulture": 6.4, "Terran Goliath": 4.57,
         "Terran Siege Tank (Tank Mode)": 4.0, "Terran Wraith": 6.67, "Terran Battlecruiser": 2.5, "Terran Valkyrie": 6.6,
         "Zerg Zergling": 5.49, "Zerg Hydralisk": 3.66, "Zerg Ultralisk": 5.12, "Zerg Mutalisk": 6.67, "Zerg Guardian": 2.5, "Zerg Devourer": 5.0,
         "Protoss Zealot": 4.0, "Protoss Dragoon": 5.0, "Protoss Dark Templar": 4.92, "Protoss Archon": 5.0, "Protoss Scout": 5.0, "Protoss Corsair": 6.67,
         "Jim Raynor (Marine)": 4.0, "Gui Montag (Firebat)": 4.0, "Sarah Kerrigan (Ghost)": 4.0, "Jim Raynor (Vulture)": 6.4, "Alan Schezar (Goliath)": 4.57,
         "Hunter Killer (Hydralisk)": 5.5, "Devouring One (Zergling)": 8.0, "Torrasque (Ultralisk)": 7.0, "Kukulza (Mutalisk)": 6.67,
         "Fenix (Zealot)": 6.0, "Fenix (Dragoon)": 5.0, "Zeratul (Dark Templar)": 4.92, "Tassadar/Zeratul (Archon)": 5.0,
         "Terran SCV": 5.0, "Zerg Drone": 5.0, "Protoss Probe": 5.0, "Terran Civilian": 4.0, "Zerg Overlord": 3.33, "Terran Dropship": 5.47,
         "Protoss Shuttle": 4.43, "Protoss Observer": 3.33, "Terran Science Vessel": 5.0, "Infested Terran": 5.8, "Terran Medic": 4.0}
FLYERS = {"Terran Wraith", "Terran Battlecruiser", "Terran Valkyrie", "Zerg Mutalisk", "Zerg Guardian", "Zerg Devourer", "Protoss Scout", "Protoss Corsair",
          "Kukulza (Mutalisk)", "Zerg Overlord", "Terran Dropship", "Protoss Shuttle", "Protoss Observer", "Terran Science Vessel"}
# 땅에 세워 본 건물. 이 밖의 건물은 site_problem 이 규칙으로 가린다. 만들 수 있는 유닛 버튼은 레시피가 모두 끈다.
SITES = ("Zerg Hatchery", "Zerg Lair", "Zerg Hive", "Zerg Sunken Colony", "Zerg Spore Colony", "Zerg Creep Colony", "Zerg Hydralisk Den", "Zerg Spawning Pool",
         "Zerg Evolution Chamber", "Zerg Spire", "Zerg Greater Spire", "Zerg Queen's Nest", "Zerg Ultralisk Cavern", "Zerg Cerebrate", "Mature Crysalis",
         "Protoss Nexus", "Protoss Pylon", "Protoss Gateway", "Protoss Forge", "Protoss Cybernetics Core", "Protoss Citadel of Adun", "Protoss Templar Archives",
         "Protoss Stargate", "Protoss Robotics Facility", "Protoss Fleet Beacon", "Protoss Observatory", "Protoss Robotics Support Bay", "Protoss Arbiter Tribunal",
         "Terran Supply Depot", "Terran Academy", "Terran Armory", "Terran Missile Turret", "Norad II (Crashed)", "Ion Cannon", "Warp Gate", "Power Generator", "Stasis Cell/Prison")
# 수정탑 동력이 있어야 서는 건물(units.dat 의 깃발). 빈 땅에 트리거로 세우면 안 설 수 있다
POWERED = ("Protoss Gateway", "Protoss Forge", "Protoss Cybernetics Core", "Protoss Citadel of Adun", "Protoss Templar Archives", "Protoss Stargate", "Protoss Robotics Facility", "Protoss Fleet Beacon",
           "Protoss Observatory", "Protoss Robotics Support Bay", "Protoss Arbiter Tribunal")
HATCHES = ("Zerg Hatchery", "Zerg Lair", "Zerg Hive")
BEACONS = ("Terran Beacon", "Protoss Beacon", "Zerg Beacon", "Terran Flag Beacon", "Protoss Flag Beacon", "Zerg Flag Beacon")      # 상점 물건마다 하나. 비콘 이름에 물건과 값을 적는다
# 사람만 쓰는 업그레이드: 번호와 그것을 파는 건물. 컴퓨터는 못 올리므로 방어가 단계마다 1 씩 오르는 것만으로도 크게 벌어진다. 모의로 맞춘다
UPGRADES = {"보병 공격": (7, "Terran Engineering Bay"), "차량 공격": (8, "Terran Armory"), "저그 근접": (10, "Zerg Evolution Chamber"), "저그 사격": (11, "Zerg Evolution Chamber"),
            "저그 공중": (12, "Zerg Spire"), "프로토스 지상": (13, "Protoss Forge"), "프로토스 공중": (14, "Protoss Cybernetics Core"), "함선 공격": (9, "Terran Armory"),
            "보병 방어": (0, "Terran Engineering Bay"), "차량 방어": (1, "Terran Armory"), "함선 방어": (2, "Terran Armory"), "저그 방어": (3, "Zerg Evolution Chamber"), "저그 공중 방어": (4, "Zerg Spire"),
            "프로토스 지상 방어": (5, "Protoss Forge"), "프로토스 공중 방어": (6, "Protoss Cybernetics Core")}
MAX_LEVEL = 255                       # 업그레이드의 끝 단계. 게임이 담을 수 있는 가장 큰 값이고 원본도 이렇게 열어 둔다
AT_ONCE = .63                         # 업그레이드 한 단계에 걸리는 초(15프레임). 누르면 바로 끝나는 것이 기본이다
ARMORS = range(7)                      # 방어 업그레이드의 번호

UP_NEEDS = {7: "Terran Science Facility", 8: "Terran Science Facility", 9: "Terran Science Facility", 10: "Zerg Hive", 11: "Zerg Hive", 12: "Zerg Hive", 13: "Protoss Templar Archives", 14: "Protoss Fleet Beacon",
            0: "Terran Science Facility", 1: "Terran Science Facility", 2: "Terran Science Facility", 3: "Zerg Hive", 4: "Zerg Hive", 5: "Protoss Templar Archives", 6: "Protoss Fleet Beacon"}      # 2단계부터 있어야 하는 건물
LIFTS = ("Terran Engineering Bay", "Terran Science Facility")      # 띄워서 판 위로 가져오면 땅을 세는 데 섞인다. 판에 들어오면 지운다
HIDING = ("마인", "레이스 은신", "고스트 은신", "버로우")      # 숨은 것을 칸에 남기는 기술. 적이 하나라도 있으면 땅이 안 서므로, 볼 수단이 없는 판에서는 그 칸이 영영 막힌다
# 처음부터 쓸 수 있게 열어 둘 기술: 번호. 스캐너는 컴샛이 있어야 하고 커맨드 센터 감염은 커맨드 센터가 없어 뺐다
TECHS = {"스팀팩": 0, "락다운": 1, "EMP": 2, "마인": 3, "시즈 모드": 5, "디펜시브 매트릭스": 6, "이레디에이트": 7, "야마토 포": 8, "레이스 은신": 9, "고스트 은신": 10, "버로우": 11,
         "스폰 브루들링": 13, "다크 스웜": 14, "플레이그": 15, "컨슘": 16, "인스네어": 17, "패러사이트": 18, "사이오닉 스톰": 19, "할루시네이션": 20, "리콜": 21, "스테이시스 필드": 22,
         "아칸 합체": 23, "리스토레이션": 24, "디스럽션 웹": 25, "마인드 컨트롤": 27, "다크 아칸 합체": 28, "피드백": 29, "옵티컬 플레어": 30, "마엘스트롬": 31, "러커 변태": 32}
TECH_USERS = {"스팀팩": ("Terran Marine", "Terran Firebat", "Jim Raynor (Marine)", "Gui Montag (Firebat)"), "락다운": ("Terran Ghost", "Sarah Kerrigan (Ghost)", "Samir Duran (Ghost)", "Alexei Stukov (Ghost)", "Infested Duran"),
              "EMP": ("Terran Science Vessel", "Magellan (Science Vessel)"), "마인": ("Terran Vulture", "Jim Raynor (Vulture)"), "시즈 모드": ("Terran Siege Tank (Tank Mode)", "Edmund Duke (Tank Mode)"),
              "디펜시브 매트릭스": ("Terran Science Vessel", "Magellan (Science Vessel)"), "이레디에이트": ("Terran Science Vessel", "Magellan (Science Vessel)"),
              "야마토 포": ("Terran Battlecruiser", "Hyperion (Battlecruiser)", "Norad II (Battlecruiser)", "Gerard DuGalle (BattleCruiser)", "Arcturus Mengsk (Battlecruiser)"),
              "레이스 은신": ("Terran Wraith", "Tom Kazansky (Wraith)"), "고스트 은신": ("Terran Ghost", "Sarah Kerrigan (Ghost)", "Samir Duran (Ghost)", "Alexei Stukov (Ghost)", "Infested Duran", "Infested Kerrigan (Infested Terran)"),
              "스폰 브루들링": ("Zerg Queen", "Matriarch (Queen)"), "인스네어": ("Zerg Queen", "Matriarch (Queen)", "Infested Kerrigan (Infested Terran)"), "패러사이트": ("Zerg Queen", "Matriarch (Queen)"),
              "다크 스웜": ("Zerg Defiler", "Unclean One (Defiler)"), "플레이그": ("Zerg Defiler", "Unclean One (Defiler)"), "컨슘": ("Zerg Defiler", "Unclean One (Defiler)", "Infested Kerrigan (Infested Terran)"),
              "사이오닉 스톰": ("Protoss High Templar", "Tassadar (Templar)", "Infested Kerrigan (Infested Terran)"), "할루시네이션": ("Protoss High Templar", "Tassadar (Templar)"), "아칸 합체": ("Protoss High Templar",),
              "리콜": ("Protoss Arbiter", "Danimoth (Arbiter)"), "스테이시스 필드": ("Protoss Arbiter", "Danimoth (Arbiter)"), "리스토레이션": ("Terran Medic",), "옵티컬 플레어": ("Terran Medic",),
              "디스럽션 웹": ("Protoss Corsair", "Raszagal (Corsair)"), "마인드 컨트롤": ("Protoss Dark Archon",), "피드백": ("Protoss Dark Archon",), "마엘스트롬": ("Protoss Dark Archon",), "다크 아칸 합체": ("Protoss Dark Templar",),
              "러커 변태": ("Zerg Hydralisk",)}
MORPHS = {"아칸 합체": "Protoss Archon", "다크 아칸 합체": "Protoss Dark Archon", "러커 변태": "Zerg Lurker"}      # 그 기술로 생기는 유닛. 병력과 똑같이 능력치와 이름을 적는다
LEFTOVERS = {"마인": "Spider Mine", "스폰 브루들링": "Zerg Broodling"}      # 그 기술로 생겼다 죽는 유닛. 죽음 수를 변수로 쓰면 어긋난다
SHORT_LIVED = "Zerg Broodling"         # 저절로 죽는다


def flies(u):
    return u in FLYERS if u in SPEED else bool(facts.table()[u]["flyer"])


def speed(u):
    """픽셀/프레임. 표에 있던 유닛은 그 값을 그대로 쓴다(지금 맵의 난이도가 안 바뀌게)."""
    return SPEED[u] if u in SPEED else facts.pace(u) or 0      # 공용 표에 속도가 없는 것은 깃발이나 수정처럼 움직이지 않는 것이다


def hits(u, kind):
    """땅(ground)이나 하늘(air)을 때리는가."""
    return facts.gun(u, kind) is not None


def fights(u):
    return hits(u, "ground") or hits(u, "air")


def hides(u):
    return u == "Zerg Lurker" or bool(facts.table()[u]["permanent_cloak"])


def unit_problem(u, by="create"):
    """움직이는 유닛으로 쓸 수 없는 까닭. 없으면 None. 이름 목록으로 막지 않고 게임이 막는 것만 가린다."""
    if u not in facts.table():
        near = difflib.get_close_matches(u, facts.table(), 1)
        return "모르는 유닛입니다." + (f" '{near[0]}' 을 잘못 적었나요?" if near else " 이름은 python3 ../../scripts/unit_facts.py 로 보세요.")
    why = facts.limits(u, by)
    if why:
        return ". ".join(why) + "."
    if facts.building(u):
        return "건물입니다. 움직이는 유닛을 적으세요."
    return None if speed(u) else "움직이지 못해 다른 칸으로 갈 수 없습니다."


def site_problem(b):
    """땅에 세울 수 없는 까닭. 없으면 None."""
    if b in SITES:
        return None
    if b not in facts.table():
        near = difflib.get_close_matches(b, facts.table(), 1)
        return "모르는 건물입니다." + (f" '{near[0]}' 을 잘못 적었나요?" if near else "")
    row, why = facts.table()[b], facts.limits(b)
    if why:
        return ". ".join(why) + "."
    if not facts.building(b):
        return "건물이 아닙니다."
    for bit, text in ((0x2, "애드온이라 혼자 서지 못합니다"), (0x20, "띄울 수 있어 땅을 들고 다니게 됩니다"), (0x2000, "자원이거나 가스 위에만 섭니다")):
        if row["flags"] & bit:
            return text + "."
    return "깨지지 않아 아무도 땅을 못 뺏습니다." if row["invincible"] else None


def mover_problem(u):
    """나르는 유닛이나 일꾼으로 쓸 수 없는 까닭."""
    return unit_problem(u) or ("저 혼자 돌아다녀 엉뚱한 땅에 섭니다." if any(w in u for w in facts.STRAY) else None)


CREEP_HELP = "Zerg Hatchery"           # 크립 없이 서고, 서는 순간 발밑에 크립을 깐다. 성큰 따위가 안 설 때 잠깐 세웠다 치운다
CREEPERS = ("Zerg Hatchery", "Zerg Lair", "Zerg Hive", "Zerg Creep Colony", "Zerg Spore Colony", "Zerg Sunken Colony")


def needs_creep(b):
    """주인이 지금 보고 있는 칸이면 크립 위라야 서는 건물(OpenBW can_place_building)."""
    return bool(facts.table().get(b, {}).get("flags", 0) & 0x20000)


def powered(b):
    return b in POWERED or b not in SITES and bool(facts.table().get(b, {}).get("flags", 0) & 0x80000)

LEVELS = {"쉬움": (.70, 1.0), "보통": (.40, .85), "어려움": (.15, .55), "아주 어려움": (.02, .30)}      # 웬만큼 하는 사람이 players 명 앉았을 때 사람 쪽이 이기는 비율
WANTS = ("빈 땅", "약한 땅", "앞선 편", "사람", "특별한 땅", "아무 데나")
NEED = "글"
UNIT = {"name": "글", "hp": "양수", "shields?": "정수", "armor?": "정수", "damage": "정수", "bonus?": "정수"}
PERK = {"ore?": "양수", "cap?": "양수", "extra?": {"unit": "글", "n": "양수", "every": "양수"}, "heal?": "양수"}
SHAPE = {
    "concept": "글", "size": "자리", "level": "글", "players": "양수", "length": "자리",
    "ground": {"tileset": "정수", "how": "글", "wall": "글", "cell": "글", "room": "글", "line?": "글", "core?": "글", "core_on?": {"*": "글"}, "areas?": [{"rect": "네모", "terrain": "글"}], "patches?": [{"rect": "네모", "terrain": "글"}],
               "walls?": ["네모"], "decor": "비율"},
    "cells": [{"id": "글", "rect": "네모", "floor?": "글", "name?": "글", "kind?": "글", "perk?": PERK, "guard?": {"unit": "글", "n": "양수"}}],
    "roads?": [["글"]],
    "seats": [{"seat": "양수", "who": "글", "team": "글", "home": ["글"], "kind?": "글", "troops?": {"unit": "글", "n": "양수"}, "rival?": "글", "stand_in?": "정수"}],
    "teams": {"*": {"name": "글"}},
    "kinds": [{"id": "글", "building": "글", "name": "글", "hp": "양수", "armor?": "정수", "damage?": "정수", "unit": "글", "n": "양수", "every": "양수", "next?": "글", "after?": "양수"}],
    "units": {"*": UNIT},
    "claim": {"how": ["글"], "price": "정수", "need": "양수", "kind?": "글", "courier?": {"unit": "글", "name": "글", "hp": "양수"},
              "carriers?": [{"id": "글", "unit": "글", "name": "글", "hp": "양수", "price": "정수", "gives": "아무"}], "grow?": "글"},
    "money": {"start": "정수", "every": "양수", "ore": "정수", "kill": "정수", "raze": "정수"},
    "cap": {"base": "정수", "land": "양수"},
    "comeback": {"aid?": {"every": "양수", "ore": "양수"}, "mend?": {"every": "양수", "n": "양수"}, "under?": {"lands": "양수", "every": "양수", "ore": "양수"},
                 "refund?": "양수", "reborn?": {"every": "양수", "unit": "글", "n": "양수"}, "upkeep?": {"lands": "양수", "every": "양수", "ore": "양수"}},
    "win": {"lands?": {"count": "양수", "hold": "양수", "who?": "글"}, "crown?": {"cells": ["글"], "seconds": "양수", "how": "글", "who?": "글"}, "time?": {"minutes": "양수", "tie": "글"}},
    "landless": "양수",
    "left": "글", "empty?": "글",
    "rivals": {"*": {"think": "양수", "wait": "정수", "troops": "양수", "send": "글", "wants": ["글"], "weak?": "양수", "guard?": "양수", "stick?": "정수", "miss?": "정수",
                     "income": "정수", "army?": "양수", "by_people?": {"on?": "참거짓", "army?": ["양수"], "buys?": ["양수"], "troops?": ["정수"]}, "grow?": "양수", "buys?": [{"unit": "글", "n": "양수", "price": "양수", "after?": "정수"}], "later?": [{"after": "양수", "unit": "글"}]}},
    "shop?": {"rect": "네모", "goods": [{"kind": "글", "name": "글", "price": "양수", "unit?": "글", "n?": "양수", "carrier?": "글", "say": "글"}]},
    "panel?": {"rect": "네모", "floor": "글", "pad": "글"},
    "picker?": {"unit": "글"},
    "upgrades?": {"rect": "네모", "rows": [{"what": "글", "name": "글", "building": "글", "price": "양수", "step": "정수", "start?": "정수", "levels?": "양수", "seconds?": "초", "why?": "글"}]},
    "techs?": ["글"],
    "scenery?": [{"unit": "글", "at": "자리", "name": "글"}],
    "seen?": ["글"],
    "text": {"title": "글", "description": "글", "goals": "글", "briefing": ["글"], "picker?": "글", "board": "글", "forces": ["글"], "tips": [{"at": "양수", "say": "글"}], "say": {"*": "글"}},
    "sounds?": {"*": "소리"},
    "bend?": {"*": "글"},
}
# 글 칸: (언제 필요한가, 들어 있어야 하는 자리). 언제는 설계를 받아 참/거짓을 준다
SAYS = {
    "start": (lambda D: True, ()), "take": (lambda D: True, ()), "lose_land": (lambda D: True, ()), "landless": (lambda D: True, ()),
    "out": (lambda D: any(len(s) == 1 and s[0] in D.humans for s in D.team_seats.values()), ()), "full": (lambda D: True, ()),
    "gone": (lambda D: True, ()), "win": (lambda D: True, ()), "lose": (lambda D: True, ()),
    "nospot": (lambda D: bool(D.goods), ()),
    "grow": (lambda D: any(k.get("next") for k in D.kinds.values()), ()), "failed": (lambda D: bool({"일꾼", "배달"} & set(D.how)), ()), "foes": (lambda D: bool({"일꾼", "배달"} & set(D.how)), ()),
    "courier": (lambda D: "배달" in D.how, ()),
    "aid": (lambda D: "aid" in D.back, ()), "reborn": (lambda D: "reborn" in D.back, ()),
    "near_lands": (lambda D: "lands" in D.win, ("편",)), "near_crown": (lambda D: "crown" in D.win, ("편",)), "crown_half": (lambda D: "crown" in D.win, ("편",)),
    "time_left": (lambda D: "time" in D.win, ()), "tie": (lambda D: "time" in D.win and D.win["time"]["tie"] == "연장", ()),
}
SOUNDS = ("take", "lose_land", "buy", "alarm", "win", "lose")


class Refused(Exception):
    """설계가 기준에 못 미친다. 문제는 (종류, 설계의 칸, 까닭과 고칠 방향) 이고 한꺼번에 알려 준다."""

    def __init__(self, bad):
        self.bad = [("설계", "", bad)] if isinstance(bad, str) else list(bad)
        out = []
        for kind in dict.fromkeys(k for k, _w, _m in self.bad):
            rows = [(w, m) for k, w, m in self.bad if k == kind]
            out += [f"[{kind}] {len(rows)}가지"] + [f"  {w}: {m}" if w else f"  {m}" for w, m in rows]
        super().__init__("\n".join(out))


whole = lambda v: isinstance(v, int) and not isinstance(v, bool)
CHECKS = {
    "글": ("글", lambda v: isinstance(v, str) and bool(v.strip())), "정수": ("0 이상의 정수", lambda v: whole(v) and v >= 0), "양수": ("1 이상의 정수", lambda v: whole(v) and v >= 1),
    "초": ("0.1 이상의 수(초)", lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v >= .1),
    "참거짓": ("true 또는 false", lambda v: isinstance(v, bool)),
    "비율": ("0~1", lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1),
    "자리": ("[정수, 정수]", lambda v: isinstance(v, list) and len(v) == 2 and all(map(whole, v))),
    "네모": ("[왼쪽, 위, 너비, 높이] (타일)", lambda v: isinstance(v, list) and len(v) == 4 and all(map(whole, v)) and min(v) >= 0 and min(v[2:]) > 0),
    "소리": ('["소리 경로", 밀리초]', lambda v: isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and whole(v[1])),
    "아무": ("값", lambda v: True),
}


def shape_problems(data, shape=SHAPE, path=""):
    """빠진 칸, 모르는 칸, 꼴이 다른 값. 모르는 칸을 말없이 버리면 고친 줄 알고 넘어간다."""
    name = path.lstrip(".") or "설계"
    if isinstance(shape, str):
        want, ok = CHECKS[shape]
        return [] if ok(data) else [("형식", name, f"{want} 이어야 합니다(지금 {json.dumps(data, ensure_ascii=False)[:40]}).")]
    if isinstance(shape, list):
        if not isinstance(data, list):
            return [("형식", name, "목록이어야 합니다.")]
        return [x for i, row in enumerate(data) for x in shape_problems(row, shape[0], f"{path}[{i}]")]
    if not isinstance(data, dict):
        return [("형식", name, "{칸: 값} 꼴이어야 합니다.")]
    if "*" in shape:
        return [x for k, v in data.items() for x in shape_problems(v, shape["*"], f"{path}.{k}")]
    bad, known = [], {k.rstrip("?"): k for k in shape}
    for key in data:
        if key not in known:
            near = difflib.get_close_matches(key, known, 1)
            bad.append(("형식", f"{path}.{key}".lstrip("."), "모르는 칸입니다. " + (f"'{near[0]}' 을 잘못 적었나요?" if near else f"쓸 수 있는 칸: {', '.join(known)}")))
    for key, raw in known.items():
        if key in data:
            bad += shape_problems(data[key], shape[raw], f"{path}.{key}")
        elif not raw.endswith("?"):
            bad.append(("형식", f"{path}.{key}".lstrip("."), "빠졌습니다. 무엇을 정하는 칸인지 NOTES.md '설계 파일' 표를 보세요."))
    return bad


def read(path):
    with open(path, encoding="utf-8") as f:
        try:
            data = json.load(f)
        except ValueError as e:
            raise Refused(f"{path} 를 읽지 못했습니다: {e}")
    bad = shape_problems(data)
    if bad:
        raise Refused(bad)
    return data


def cycles(seconds):
    return max(1, round(seconds / CYCLE))


def ticks(seconds):
    return max(1, round(seconds / TIMER_UNIT))


def shown(seconds):
    m, s = divmod(round(seconds), 60)
    return " ".join([f"{m}분"] * (m > 0) + [f"{s}초"] * (s > 0 or not m))


def fill(text, values):
    for k, v in values.items():
        text = text.replace("{%s}" % k, str(v))
    return text


def rich(text, values=()):
    """{노랑} 같은 색 이름과 {값} 을 바꾸고 트리거 글에 넣을 수 있게 한다."""
    text = fill(text, dict(values))
    for name, code in COLORS.items():
        text = text.replace("{%s}" % name, f"\\x{code:02X}")
    return text.replace('"', "'").replace("\n", "\\n")


def plain(text, values=()):
    text = fill(text, dict(values))
    for name in COLORS:
        text = text.replace("{%s}" % name, "")
    return text


class Design:
    def __init__(self, d):
        self.d, self.size = d, tuple(d["size"])
        self.cells = {c["id"]: c for c in d["cells"]}
        self.order = list(self.cells)
        self.kinds = {k["id"]: k for k in d["kinds"]}
        self.units, self.claim, self.how, self.back, self.win = d["units"], d["claim"], d["claim"]["how"], d["comeback"], d["win"]
        self.carriers, self.courier = d["claim"].get("carriers", []), d["claim"].get("courier") if "배달" in self.how else None
        self.goods = d.get("shop", {}).get("goods", [])
        self.ups = [{"seconds": AT_ONCE, "levels": MAX_LEVEL, "start": 0, **u} for u in d.get("upgrades", {}).get("rows", [])]
        self.seats = {s["seat"]: s for s in d["seats"]}
        self.humans = [n for n, s in sorted(self.seats.items()) if s["who"] == "사람"]
        self.rivals = [n for n, s in sorted(self.seats.items()) if s["who"] == "컴퓨터"]
        self.wilds = [n for n, s in sorted(self.seats.items()) if s["who"] == "야생"]
        self.team_seats = collections.OrderedDict()
        for n, s in sorted(self.seats.items()):
            if s["who"] != "야생":
                self.team_seats.setdefault(s["team"], []).append(n)
        self.roads = self.neighbours()

    @property
    def flying(self):
        """나오는 유닛이 모두 공중이면 벽이 뜻이 없다."""
        return all(flies(k["unit"]) for k in self.kinds.values())

    def neighbours(self):
        """칸마다 맞붙은 칸. roads 를 적으면 그대로, 안 적으면 네모가 두 칸 안으로 붙어 있고 네 칸 넘게 마주 보는 것끼리."""
        out = {c: [] for c in self.order}
        if self.d.get("roads"):
            for a, b in (r for r in self.d["roads"] if len(r) == 2 and r[0] in out and r[1] in out):
                out[a].append(b)
                out[b].append(a)
            return out
        for i, a in enumerate(self.order):
            for b in self.order[i + 1:]:
                (x, y, w, h), (u, v, p, q) = self.cells[a]["rect"], self.cells[b]["rect"]
                gx, gy = max(x, u) - min(x + w, u + p), max(y, v) - min(y + h, v + q)
                if gx <= 2 and gy <= -4 or gy <= 2 and gx <= -4:
                    out[a].append(b)
                    out[b].append(a)
        return out

    def mid(self, c):
        x, y, w, h = self.cells[c]["rect"]
        return x + w // 2, y + h // 2

    def kind_of(self, seat, c):
        """처음 땅에 서는 건물."""
        return self.cells[c].get("kind") or self.seats[seat].get("kind") or self.claim.get("kind") or next(iter(self.kinds))

    def held_kind(self, c):
        """밀어내기로 그 칸을 얻으면 서는 건물."""
        return self.cells[c].get("kind") or self.claim.get("kind")

    @property
    def board(self):
        """모든 칸을 덮는 네모."""
        r = [c["rect"] for c in self.cells.values()]
        x, y = min(a for a, *_ in r), min(b for _a, b, *_ in r)
        return [x, y, max(a + w for a, _b, w, _h in r) - x, max(b + h for _a, b, _w, h in r) - y]

    def middle(self, c):
        """칸 한가운데의 픽셀. 로케이션의 가운데와 같다."""
        x, y, w, h = self.cells[c]["rect"]
        return x * 32 + w * 16, y * 32 + h * 16

    def foot(self, c, building):
        """트리거가 그 칸에 건물을 세우면 덮는 타일 [왼쪽, 위, 너비, 높이]."""
        (x, y), (w, h) = self.middle(c), self.place(building)
        return [(x - w * 16) // 32, (y - h * 16) // 32, w, h]

    def core(self, c, room=1):
        """건물 자리와 그 둘레. 세우기 전에 여기 선 유닛을 잠깐 치우고, 일꾼이 여기 오면 세운다."""
        feet = [self.foot(c, k["building"]) for k in self.kinds.values()]
        x, y = min(f[0] for f in feet), min(f[1] for f in feet)
        return [x - room, y - room, max(f[0] + f[2] for f in feet) - x + 2 * room, max(f[1] + f[3] for f in feet) - y + 2 * room]

    @staticmethod
    def place(building):
        big = {"Zerg Hatchery": (4, 3), "Zerg Lair": (4, 3), "Zerg Hive": (4, 3), "Protoss Nexus": (4, 3), "Protoss Gateway": (4, 3), "Protoss Stargate": (4, 3), "Power Generator": (4, 3), "Stasis Cell/Prison": (4, 3)}
        two = ("Zerg Sunken Colony", "Zerg Spore Colony", "Zerg Creep Colony", "Zerg Spire", "Zerg Greater Spire", "Mature Crysalis", "Protoss Pylon", "Terran Missile Turret")
        if building in big or building in two or building in SITES:
            return big.get(building, (2, 2) if building in two else (3, 2))
        row = facts.table().get(building, {"place_w": 3, "place_h": 2})
        return row["place_w"], row["place_h"]

    def stands(self):
        """땅마다 서야 하는 건물. 크립을 깔려고 잠깐 세우는 해처리도 바닥이 있어야 선다."""
        rows = [k["building"] for k in self.kinds.values()]
        return rows + [CREEP_HELP] * (CREEP_HELP not in rows and any(needs_creep(b) for b in rows))

    def side(self, c):
        """건물을 나르는 유닛이 나오는 자리. 칸 안이지만 터 밖이다. 터에서 나오면 그 칸이 비었을 때 시키지도 않은 건물이 선다."""
        x, y, w, h = self.cells[c]["rect"]
        a, b, u, v = self.core(c)
        spots = [(x + w - 3, y + 1), (x + 1, y + 1), (x + w - 3, y + h - 3), (x + 1, y + h - 3)]
        return next(([i, j, 2, 2] for i, j in spots if i + 2 < a or i > a + u or j + 2 < b or j > b + v), None)

    def pads(self):
        """작은 지도: 칸마다 2x2 발판의 왼쪽 위 타일."""
        if "panel" not in self.d:
            return {}
        x, y, w, h = self.d["panel"]["rect"]
        mids = [self.mid(k) for k in self.order]
        (a, c), (b, e) = ((min(m[i] for m in mids), max(m[i] for m in mids)) for i in (0, 1))
        out = {}
        for k, (u, v) in zip(self.order, mids):           # 방의 테두리 한 타일과 아래 세 타일(병사를 쉬게 할 자리)만 비운다
            out[k] = (x + 1 + int((u - a) / max(1, c - a) * (w - 4) + .5), y + 1 + int((v - b) / max(1, e - b) * (h - 6) + .5))      # round 는 반을 짝수로 보내 한 줄 안의 간격이 들쭉날쭉해진다
        return out

    def places(self):
        """이름 → 타일 네모. 이름이 겹치지 않게 앞에 갈래를 붙인다."""
        out = {"판": self.board}
        for c in self.order:
            out[f"땅 {c}"], out[f"터 {c}"] = self.cells[c]["rect"], self.core(c)
            if self.courier:
                out[f"옆 {c}"] = self.side(c) or self.core(c)
        if self.goods:
            x, y, w, h = self.d["shop"]["rect"]
            out["상점"], out["상점 자리"] = [x, y, w, h], [x + w // 2 - 1, y + h - 3, 2, 2]
            for i, at in enumerate(self.shop_spots()):
                out[f"물건 {i}"] = [at[0], at[1], 3, 2]
        for c, (x, y) in self.pads().items():
            out[f"발판 {c}"] = [x, y, 2, 2]
        if "panel" in self.d:
            x, y, w, h = self.d["panel"]["rect"]
            out["지도"], out["지도 자리"] = [x, y, w, h], [x + w // 2 - 1, y + h - 2, 2, 2]
        out["비켜"] = self.hole()
        if self.goods or "reborn" in self.back or any(r.get("buys") for r in self.d["rivals"].values()):
            out["나올 곳"] = [self.size[0] - 6, self.size[1] - 6, 2, 2]          # 트리거가 옮겨 다닌다
        return out

    def hole(self):
        """건물을 세우는 순간 터에 있던 유닛을 잠깐 옮겨 두는 외딴 방."""
        return [self.size[0] - 9, self.size[1] - 9, 8, 8]

    def shop_spots(self):
        x, y, w, _h = self.d["shop"]["rect"]
        n = len(self.goods)
        gap = (w - 2 - 3 * n) // max(1, n - 1) if n > 1 else 0
        left = x + 1 + (w - 2 - 3 * n - gap * (n - 1)) // 2
        return [(left + i * (3 + min(gap, 3)), y + 2) for i in range(n)] if gap else [(x + 1 + i * 3, y + 2) for i in range(n)]

    def price_tag(self, name, price):
        """사기 전에 그 자리에서 값이 보이게 이름 뒤에 붙인다."""
        return f"{name} {price}원"

    def site_name(self, k):
        """병력으로 얻는 땅의 건물 이름. 세우는 값이 함께 보인다."""
        return self.price_tag(k["name"], self.claim["price"]) if "밀어내기" in self.how and k["id"] in {self.held_kind(c) for c in self.order} else k["name"]

    def values(self):
        """글에 넣을 수 있는 값."""
        out = {"값": self.claim["price"], "시작돈": self.d["money"]["start"], "땅돈": self.d["money"]["ore"], "땅돈초": self.d["money"]["every"], "땅수": len(self.cells)}
        for c in self.carriers:
            out[f"값:{c['id']}"], out[f"이름:{c['id']}"] = c["price"], c["name"]
        for i, g in enumerate(self.goods, 1):
            out[f"물건값{i}"], out[f"물건{i}"] = g["price"], g["name"]
        for k in self.kinds.values():
            out[f"건물:{k['id']}"], out[f"유닛:{k['id']}"] = k["name"], self.units.get(k["unit"], {}).get("name", k["unit"])
        if "lands" in self.win:
            out["목표땅"], out["버틸초"] = self.win["lands"]["count"], self.win["lands"]["hold"]
        if "crown" in self.win:
            out["왕좌초"] = self.win["crown"]["seconds"]
        if "time" in self.win:
            out["제한시간"] = self.win["time"]["minutes"]
        return out

    def troops(self):
        """병력으로 쓰는 유닛 종류."""
        rows = [k["unit"] for k in self.kinds.values()] + [c["guard"]["unit"] for c in self.cells.values() if "guard" in c] + [s["troops"]["unit"] for s in self.seats.values() if "troops" in s]
        rows += [c["perk"]["extra"]["unit"] for c in self.cells.values() if c.get("perk", {}).get("extra")] + [g["unit"] for g in self.goods if g["kind"] == "병력"]
        rows += [b["unit"] for r in self.d["rivals"].values() for b in [*r.get("buys", []), *r.get("later", [])]] + ([self.back["reborn"]["unit"]] if "reborn" in self.back else [])
        rows += [MORPHS[t] for t in self.d.get("techs", []) if t in MORPHS]
        return list(dict.fromkeys(rows))

    @property
    def picker(self):
        return self.d.get("picker", {}).get("unit", PICKER)

    def movers(self):
        """건물을 나르는 유닛과 일꾼."""
        return [c["unit"] for c in self.carriers] + ([self.courier["unit"]] if self.courier else [])

    def hidden(self):
        """칸에 숨어서 남을 수 있는 것."""
        return [u for u in [*self.troops(), *self.movers()] if u in facts.table() and hides(u)] + [t for t in self.d.get("techs", []) if t in HIDING]

    def spotters(self):
        """사람이 쓸 수 있는 움직이는 탐지 유닛."""
        rows = [k["unit"] for k in self.kinds.values()] + [g["unit"] for g in self.goods if g["kind"] == "병력"] + self.movers()
        return [u for u in dict.fromkeys(rows) if facts.table().get(u, {}).get("detector")]

    def up_buildings(self):
        """업그레이드를 파는 건물과 2단계부터 필요한 건물."""
        rows = [UPGRADES[u["what"]] for u in self.ups if u["what"] in UPGRADES]
        return list(dict.fromkeys([b for _n, b in rows] + [UP_NEEDS[n] for (n, _b), u in zip(rows, self.ups) if u["levels"] > 1]))

    def needs_pylon(self):
        """업그레이드 건물이 동력을 먹으면 그 방에 수정탑을 하나씩 놓는다."""
        return any(powered(b) for b in self.up_buildings())

    def up_rows(self):
        """업그레이드 방의 줄: ([(건물, 위에서 몇 타일)], [파일런이 위에서 몇 타일], 방의 높이). 사람은 가로로 네 타일씩 떼어 선다."""
        rows, pylons, y = [], [], 1
        for i, b in enumerate(self.up_buildings()):
            rows.append((b, y))
            y += 3
            if self.needs_pylon() and i % 2 == 0:            # 파일런은 두 줄 사이에 끼운다. 세로로 다섯 타일만 떨어져도 힘이 안 닿아 건물이 꺼진다
                pylons.append(y)
                y += 2
        return rows, pylons, y + 1

    def up_corner(self):
        """업그레이드 건물 무리의 왼쪽 위 타일. 방이 넉넉하면 가운데에 놓아 비스듬한 벼랑에 걸리지 않게 한다."""
        x, y, w, h = self.d["upgrades"]["rect"]
        return x + (w - 4 * len(self.humans) - 2) // 2, y + (h - self.up_rows()[2]) // 2

    def group(self, team):
        """그 편을 가리키는 트리거 이름. 여럿이면 세력으로 묶는다."""
        seats = self.team_seats[team]
        return f"Player {seats[0]}" if len(seats) == 1 else f"Force {self.forces()[seats[0]]}"

    def forces(self):
        """자리 → 세력 번호. 여럿인 편이 하나씩 갖고, 혼자인 편은 남은 세력에 모은다(서로 적이다)."""
        out, n = {}, 0
        for seats in self.team_seats.values():
            if len(seats) > 1:
                n += 1
                out.update(dict.fromkeys(seats, n))
        lone = [s for seats in self.team_seats.values() if len(seats) == 1 for s in seats]
        people, pcs = [s for s in lone if s in self.humans], [s for s in lone if s in self.rivals]
        rest = [g for g in (people, pcs, self.wilds) if g]
        while n + len(rest) > 4 and len(rest) > 1:
            rest[0:2] = [rest[0] + rest[1]]
        for g in rest:
            n += 1
            out.update(dict.fromkeys(g, n))
        return out

    def may_win(self, key):
        """그 조건(lands, crown)으로 이길 수 있는 편. who 가 '사람' 이면 컴퓨터만 있는 편은 처음부터 땅이 많아도 그것으로 못 이긴다."""
        return [t for t, seats in self.team_seats.items() if self.win[key].get("who") != "사람" or any(s in self.humans for s in seats)]

    def filler(self, seat):
        """사람 자리가 비었을 때 그 땅을 맡는 컴퓨터. 자리의 stand_in 이 먼저다(0 이면 비워 둔다). 안 적었으면 empty 를 따라 같은 편 컴퓨터끼리, 개인전이면 따로 있는 컴퓨터끼리 돌아가며 나눠 맡는다."""
        s = self.seats[seat]
        if "stand_in" in s:
            return s["stand_in"] or None
        if self.d.get("empty", "컴퓨터") != "컴퓨터":
            return None
        team = self.team_seats[s["team"]]
        mates = [n for n in team if n in self.rivals]
        apart = [n for n in self.rivals if not any(h in self.humans for h in self.team_seats[self.seats[n]["team"]])]
        pool = mates or (apart if len(team) == 1 else [])
        peers = [h for h in self.humans if (h in team if mates else len(self.team_seats[self.seats[h]["team"]]) == 1)]
        return pool[peers.index(seat) % len(pool)] if pool else None

    def no_computer(self):
        """싸우는 컴퓨터가 하나도 없는가. P8 은 판을 세기만 한다."""
        return not self.wilds and not any(self.seats[n]["home"] for n in self.rivals) and not any(self.filler(h) for h in self.humans)

    def crowd(self, r, key):
        """사람이 1명, 2명, … 일 때의 값. 안 적었으면 None, 꺼 두었으면 늘 가득 찬 인원의 값."""
        by = r.get("by_people", {})
        return by.get(key) and ([by[key][-1]] * len(by[key]) if not by.get("on", True) else by[key])

    def peak(self):
        """동시에 있을 수 있는 병력의 셈한 최댓값. 상한은 사람마다 base + 땅 x land 이고 땅은 나눠 갖는다."""
        perk = sum(c.get("perk", {}).get("cap", 0) for c in self.cells.values())
        most = max([100] + [v for r in self.d["rivals"].values() for v in [r.get("army", 100), *r.get("by_people", {}).get("army", [])]])
        return (len(self.seats) * self.d["cap"]["base"] + len(self.cells) * self.d["cap"]["land"]) * most // 100 + perk + sum(k["n"] for k in self.kinds.values()) * 2


def rects_touch(a, b, gap=0):
    return a[0] < b[0] + b[2] + gap and b[0] < a[0] + a[2] + gap and a[1] < b[1] + b[3] + gap and b[1] < a[1] + a[3] + gap


def plan_problems(D):
    """맵을 만들지 않고 알 수 있는 문제. 취향은 여기서 막지 않는다(notices 가 알려 주기만 한다)."""
    d, bad = D.d, []
    say = lambda where, why, kind="설계": bad.append((kind, where, why))
    known = lambda where, v, pool, what: v in pool or say(where, f"{v} 은(는) {what} 에 없습니다. 쓸 수 있는 것: {', '.join(map(str, pool))}")
    W, H = D.size
    if W not in SIZES or H not in SIZES:
        say("size", f"가로와 세로는 {', '.join(map(str, SIZES))} 가운데 하나입니다.")
    known("level", d["level"], LEVELS, "난이도")
    known("ground.how", d["ground"]["how"], ("네모", "붓", "섞기"), "지형을 까는 방법")
    if d["players"] > len(D.humans):
        say("players", f"사람 자리가 {len(D.humans)}개인데 {d['players']}명에 맞춘다고 했습니다.")
    if not 1 <= d["length"][0] < d["length"][1] <= 120:
        say("length", "[짧으면 몇 분, 길면 몇 분] 입니다. 1~120분 안에서 적으세요.")
    # 칸
    if len(D.cells) != len(d["cells"]):
        say("cells", "id 가 겹칩니다.")
    if not 5 <= len(D.cells) <= 40:
        say("cells", f"{len(D.cells)}칸입니다. 5~40칸이어야 합니다. 더 적으면 고를 땅이 없고, 많으면 로케이션과 트리거가 모자랍니다.")
    rows = list(D.cells.values())
    big = D.core(D.order[0])
    for i, c in enumerate(rows):
        x, y, w, h = c["rect"]
        where = f"cells[{i}]({c['id']})"
        if not re.fullmatch(r"[0-9A-Za-z가-힣_-]{1,12}", c["id"]):
            say(where, "id 는 글자, 숫자, -, _ 로 12자까지입니다. 로케이션 이름이 됩니다.")
        if x + w > W or y + h > H:
            say(where, f"맵({W}x{H})을 벗어납니다.")
        if w < big[2] + 2 or h < big[3] + 2:
            say(where, f"{w}x{h} 는 좁습니다. 건물 둘레에 병력이 설 수 있게 {big[2] + 2}x{big[3] + 2} 은 되어야 합니다.")
        for k in rows[:i]:
            if rects_touch(c["rect"], k["rect"]):
                say(where, f"{k['id']} 와 겹칩니다.")
        if "kind" in c:
            known(where + ".kind", c["kind"], D.kinds, "kinds")
        if rects_touch(c["rect"], D.hole()):
            say(where, f"오른쪽 아래 끝 {D.hole()} 은 건물을 세울 때 유닛을 잠깐 옮기는 곳이라 비워 둡니다.")
        if not D.roads[c["id"]]:
            say(where, "이웃한 칸이 없습니다. 붙여 놓거나 roads 에 [칸, 칸] 을 적으세요.")
    for i, r in enumerate(d.get("roads", [])):
        if len(r) != 2 or any(x not in D.cells for x in r) or r[0] == r[1]:
            say(f"roads[{i}]", f"{r} 은 [칸 id, 다른 칸 id] 가 아닙니다.")
    seen, todo = set(), [D.order[0]]
    while todo:
        c = todo.pop()
        if c not in seen:
            seen.add(c)
            todo += D.roads[c]
    if len(seen) < len(D.cells):
        say("roads" if d.get("roads") else "cells", f"서로 이어지지 않은 칸이 있습니다: {', '.join(c for c in D.order if c not in seen)}")
    # 자리와 편
    if len(D.seats) != len(d["seats"]) or any(not 1 <= n <= 8 for n in D.seats):
        say("seats", "seat 는 1~8 이고 겹치지 않아야 합니다.")
    owned = collections.Counter(h for s in d["seats"] for h in s["home"])
    for i, s in enumerate(d["seats"]):
        where = f"seats[{i}](P{s['seat']})"
        known(where + ".who", s["who"], ("사람", "컴퓨터", "야생"), "자리의 갈래")
        for h in s["home"]:
            known(where + ".home", h, D.cells, "cells")
            if owned[h] > 1:
                say(where + ".home", f"{h} 의 주인이 둘입니다.")
        if "stand_in" in s and (s["who"] != "사람" or s["stand_in"] and s["stand_in"] not in D.rivals):
            say(where + ".stand_in", f"사람 자리에만 적습니다. 그 자리가 비면 맡을 컴퓨터의 번호({', '.join(map(str, D.rivals))})이거나, 비워 두려면 0 입니다.")
        if not s["home"] and not (s["who"] == "컴퓨터" and (s["seat"] in map(D.filler, D.humans) or s["seat"] == 8 and D.no_computer())):      # 빈자리를 맡는 컴퓨터와 판만 세는 P8 은 제 땅이 없어도 된다
            say(where + ".home", "처음 땅이 없습니다.")
        if s["who"] != "야생" and s["team"] not in d["teams"]:
            say(where + ".team", f"teams 에 {s['team']} 이 없습니다.")
        if s["who"] == "컴퓨터" and s.get("rival") not in d["rivals"]:
            say(where + ".rival", f"어떻게 구는 컴퓨터인지 rivals 의 이름을 적으세요. 있는 것: {', '.join(d['rivals'])}")
        if "kind" in s:
            known(where + ".kind", s["kind"], D.kinds, "kinds")
    if 8 not in D.seats or D.seats[8]["who"] == "사람":
        say("seats", "P8 은 컴퓨터나 야생이어야 합니다. 판 전체의 값을 P8 에 적는데, 사람 자리는 비거나 나가면 게임이 적지 않습니다.")
    if not D.humans:
        say("seats", "사람 자리가 없습니다.")
    if D.no_computer() and d["players"] < 2:
        say("players", "싸우는 컴퓨터가 없는 맵입니다. 혼자면 상대가 없으니 2명 이상으로 적으세요.")
    if d["left"] == "컴퓨터" and not D.rivals:
        say("left", "맡을 컴퓨터가 없습니다. '빈 땅' 으로 적으세요.")
    for team, seats in D.team_seats.items() if not D.no_computer() else ():
        if any(s in D.humans for s in seats) and not any(s in D.rivals for t, other in D.team_seats.items() if t != team for s in other):
            say("seats", f"{team} 편의 사람이 혼자 앉으면 상대가 없습니다. 다른 편에 컴퓨터를 하나 넘게 두세요.")
    if len({n for n in D.forces().values()}) > 4:
        say("seats", "여럿인 편은 세력을 하나씩 쓰므로 편이 넷까지입니다.")
    # 건물과 유닛
    if not 1 <= len(D.kinds) <= 8:
        say("kinds", "1~8가지여야 합니다.")
    if len({k["building"] for k in D.kinds.values()}) < len(D.kinds):
        say("kinds", "building 이 겹칩니다. 어떤 땅인지 건물 종류로 가립니다.")
    makes = [k["building"] for k in d["kinds"]]
    if any(powered(b) for b in makes) and "동력" not in d.get("bend", {}):
        say("kinds", f"{', '.join(b for b in makes if powered(b))} 은 수정탑 동력이 없는 땅에 안 설 수 있습니다. 동력이 필요 없는 것(Protoss Pylon, Protoss Nexus, Warp Gate, Power Generator, Stasis Cell/Prison)을 쓰세요. 게임에서 서는 것을 봤으면 bend.동력 에 적으세요.")
    if any(b.startswith("Zerg ") or b == "Mature Crysalis" for b in makes) and not all(b.startswith("Zerg ") or b == "Mature Crysalis" for b in makes) and "크립" not in d.get("bend", {}):
        say("kinds", "저그 건물과 다른 종족 건물을 섞었습니다. 저그 건물이 부서진 자리에 크립이 남아 다른 종족 건물이 안 섭니다. 한쪽으로 맞추세요. 게임에서 서는 것을 봤으면 bend.크립 에 적으세요.")
    for i, k in enumerate(d["kinds"]):
        where = f"kinds[{i}]({k['id']})"
        why = site_problem(k["building"])
        if why:
            say(where + ".building", f"{k['building']} 은(는) 땅에 못 세웁니다. {why}")
        if k.get("next"):
            known(where + ".next", k["next"], D.kinds, "kinds")
            if k["next"] == k["id"]:
                say(where + ".next", "자기 자신입니다.")
            if not k.get("after") and D.claim.get("grow") != "일꾼":
                say(where + ".next", "언제 커지는지 없습니다. after(초)를 적거나 claim.grow 를 '일꾼' 으로 하세요.")
        elif k.get("after"):
            say(where + ".after", "next 가 없는데 after 만 있습니다.")
        if k["every"] < 3:
            say(where + ".every", "3초보다 자주 나오면 유닛이 한자리에 막혀 안 나옵니다.")
    for u in D.troops():
        why = unit_problem(u)
        if why:
            say("units", f"{u} 은(는) 병력으로 못 씁니다. {why}")
        elif u not in D.units:
            say(f"units.{u}", "나오는 유닛인데 능력치가 없습니다. 이름, 체력, 피해를 정하세요.")
    for u in D.units:
        if u not in D.troops():
            say(f"units.{u}", "아무 데서도 나오지 않는 유닛입니다. 지우거나 kinds 에 넣으세요.")
        elif D.units[u]["damage"] < 1 and u in facts.table() and fights(u):
            say(f"units.{u}.damage", "0 이면 싸우지 못합니다.")
    men = [u for u in D.troops() if not unit_problem(u)]
    movers = [u for u in D.movers() if not unit_problem(u)]
    ground = [u for u in men if not flies(u)]
    if ground and len(ground) < len(men) and not any(hits(u, "air") for u in ground):
        say("units", "공중 유닛이 있는데 땅에서 공중을 칠 수 있는 유닛이 하나도 없습니다.")
    if men and any(flies(u) for u in movers) and not any(hits(u, "air") for u in men):
        say("claim", f"{', '.join(u for u in movers if flies(u))} 은(는) 날아다니는데 공중을 칠 수 있는 병력이 없습니다. 칸 위에 띄워만 두어도 남이 그 땅을 영영 못 얻습니다. 땅으로 다니는 유닛을 쓰거나 공중을 치는 병력을 넣으세요.")
    makers = [k["unit"] for k in D.kinds.values() if k["unit"] in men]
    if makers and not any(hits(u, "ground") and u != "Zerg Lurker" for u in makers):
        say("kinds", "땅에서 나오는 유닛 가운데 건물을 칠 수 있는 것이 없습니다. 건물을 부술 수 없어 땅을 못 뺏습니다(러커는 컴퓨터가 땅에 묻지 않아 세지 않습니다). 땅을 때리는 유닛이 나오는 건물을 하나 넣으세요.")
    if D.hidden() and not D.spotters():
        say("units", f"{', '.join(D.hidden())} 은(는) 숨은 것을 칸에 남깁니다. 적이 하나라도 있으면 땅이 안 서는데 볼 수도 칠 수도 없어 그 칸이 영영 막힙니다. 탐지하는 유닛을 넣으세요: 나르는 유닛을 Zerg Overlord 나 Terran Science Vessel 로 하거나, kinds 나 shop 에 그런 유닛을 넣습니다. 컴퓨터는 레시피가 볼 수 있게 해 줍니다.")
    guns = {}
    for u in men:
        for g in filter(None, (facts.gun(u), facts.gun(u, "air"))) if u in D.units else ():
            other, spec = guns.setdefault(g["weapon"], (u, (D.units[u]["damage"], D.units[u].get("bonus", 0))))
            if spec != (D.units[u]["damage"], D.units[u].get("bonus", 0)):
                say(f"units.{u}.damage", f"{other} 와 같은 무기를 씁니다. 피해와 bonus 를 같게 적으세요. 게임은 무기마다 값을 하나만 갖습니다.")
    for u in movers:
        for g in filter(None, (facts.gun(u), facts.gun(u, "air"))):
            if g["weapon"] in guns:
                say("claim", f"나르는 유닛이나 일꾼인 {u} 은(는) 병력 {guns[g['weapon']][0]} 와 같은 무기를 씁니다. 나르는 쪽은 안 싸우게 피해를 0 으로 두므로 병력도 못 싸웁니다. 둘 가운데 하나를 바꾸세요.")
    if D.goods or "panel" in d:
        row = facts.table().get(D.picker, {})
        alone = bool(row) and bool(facts.limits(D.picker)) and not row["hero"]      # 라바, 인터셉터처럼 홀로 놓으면 죽거나 제멋대로인 것. 미리 놓기만 되는 영웅은 된다
        why = unit_problem(D.picker, "placed") or ("혼자 놓아 두면 가만히 있지 않습니다." if alone else None) or ("저 혼자 돌아다녀 비콘을 밟습니다." if any(w in D.picker for w in facts.STRAY) else "75초쯤 지나면 저절로 죽습니다." if D.picker == SHORT_LIVED else None)
        if why:
            say("picker.unit", f"{D.picker} 은(는) 고르는 유닛으로 못 씁니다. {why}")
        elif D.picker in {*D.troops(), *D.movers()}:
            say("picker.unit", f"고르는 유닛 {D.picker} 이(가) 병력이나 나르는 유닛과 같습니다. 이름은 종류마다 하나뿐이고 명령이 고르는 유닛까지 끌고 갑니다. 서로 다른 유닛을 쓰세요.")
    # 땅을 얻는 법
    for h in D.how:
        known("claim.how", h, ("밀어내기", "일꾼", "배달"), "땅을 얻는 법")
    if not D.how:
        say("claim.how", "'배달'(돈이 모이면 나오는 유닛을 고른 칸 한가운데로 데려간다), '일꾼'(일꾼을 사서 터에 데려간다), '밀어내기'(병력이 서 있으면 저절로 선다) 에서 고르세요.")
    if "배달" in D.how:
        if len(D.how) > 1:
            say("claim.how", "'배달' 은 혼자 씁니다. 다른 방법과 섞으면 고르지 않은 칸에도 건물이 서거나 무엇을 데려가야 하는지 헷갈립니다.")
        if not D.courier:
            say("claim.courier", "건물을 나르는 유닛이 없습니다. {unit, name, hp} 를 적으세요.")
        else:
            why = mover_problem(D.courier["unit"])
            if why:
                say("claim.courier.unit", f"{D.courier['unit']} 은(는) 나르는 유닛으로 못 씁니다. {why}")
            if D.courier["unit"] in D.troops():
                say("claim.courier.unit", "병력이나 고르는 유닛과 같습니다. 이름은 종류마다 하나뿐이라 가릴 수 없습니다.")
            if str(D.claim["price"]) in D.courier["name"]:
                say("claim.courier.name", "값을 적지 마세요. 레시피가 claim.price 를 읽어 이름 뒤에 붙입니다.")
            for c in D.order:
                if not D.side(c):
                    say(f"cells.{c}", "칸이 좁아 나르는 유닛이 터 밖에 나올 자리가 없습니다. 칸을 넓히세요.")
    elif "courier" in D.claim:
        say("claim.courier", "how 가 '배달' 일 때만 씁니다.")
    if D.claim.get("kind") is not None:
        known("claim.kind", D.claim["kind"], D.kinds, "kinds")
    elif any("kind" not in c for c in rows):
        say("claim.kind", "밀어내기로 얻은 칸(컴퓨터는 늘 밀어내기로 얻습니다)에 어떤 건물이 서는지 적거나, 모든 칸에 kind 를 적으세요.")
    if "일꾼" in D.how and not D.carriers:
        say("claim.carriers", "일꾼으로 땅을 얻는데 일꾼이 없습니다.")
    if D.claim.get("grow") not in (None, "일꾼"):
        say("claim.grow", "'일꾼' 만 쓸 수 있습니다(내 땅의 터에 일꾼을 데려가면 다음 단계로 커집니다). 저절로 커지게 하려면 kinds 의 after 를 쓰세요.")
    sold = {g.get("carrier") for g in D.goods if g["kind"] == "일꾼"}
    for i, c in enumerate(D.carriers):
        where = f"claim.carriers[{i}]({c['id']})"
        why = mover_problem(c["unit"])
        if why:
            say(where + ".unit", f"{c['unit']} 은(는) 일꾼으로 못 씁니다. {why}")
        if c["id"] not in sold:
            say(where, "상점에서 안 팝니다. shop.goods 에 {\"kind\": \"일꾼\", \"carrier\": \"%s\"} 를 넣으세요." % c["id"])
        gives = c["gives"]
        if not isinstance(gives, dict) or not gives or any(k not in D.kinds or not whole(v) or v < 1 for k, v in gives.items()) or sum(gives.values()) != 100:
            say(where + ".gives", '{"건물 id": 확률} 이고 더해서 100 이어야 합니다. 늘 같은 것이면 {"id": 100} 입니다.')
    if D.carriers and D.goods and len({g["price"] for g in D.goods if g["kind"] == "일꾼"} ^ {c["price"] for c in D.carriers}) > 0:
        say("shop.goods", "일꾼의 price 가 claim.carriers 와 다릅니다.")
    if len({c["unit"] for c in D.carriers} | set(D.troops())) < len(D.carriers) + len(D.troops()):
        say("claim.carriers", f"일꾼끼리, 또는 병력과 같은 유닛입니다. 이름은 종류마다 하나뿐이라 가릴 수 없습니다.")
    # 돈과 한도
    peak = D.peak()
    if peak > 1200:
        say("cap", f"병력이 {peak}기까지 쌓일 수 있습니다. 게임은 1700기에서 멈추고 길 찾기도 무거워집니다. 1200 아래로 base 나 land 를 줄이세요.")
    if D.d["cap"]["base"] + D.d["cap"]["land"] < D.claim["need"] * 2:
        say("cap", "땅 하나일 때의 상한이 너무 작아 빈 칸을 차지할 병력이 안 모입니다.")
    if d["money"]["start"] < D.claim["price"] and not d["money"]["ore"] and not d["money"]["kill"]:
        say("money", "첫 땅 값을 벌 길이 없습니다.")
    # 이기는 조건
    if "crown" in D.win:
        for c in D.win["crown"]["cells"]:
            known("win.crown.cells", c, D.cells, "cells")
        known("win.crown.how", D.win["crown"]["how"], ("이어서", "더해서"), "세는 법")
    if "lands" in D.win and not len(D.cells) * .3 <= D.win["lands"]["count"] <= len(D.cells):
        say("win.lands.count", f"{len(D.cells)}칸 가운데 {D.win['lands']['count']}칸입니다. 30% 에서 모두까지입니다.")
    if "time" in D.win:
        known("win.time.tie", D.win["time"]["tie"], ("연장", "함께"), "비겼을 때")
    known("left", d["left"], ("빈 땅", "컴퓨터"), "나간 사람의 땅을 어떻게 할지")
    known("empty", d.get("empty", "컴퓨터"), ("빈 땅", "컴퓨터"), "안 들어온 사람의 땅을 어떻게 할지")
    for key in ("lands", "crown"):
        known(f"win.{key}.who", D.win.get(key, {}).get("who", "모두"), ("모두", "사람"), "그 조건으로 이길 수 있는 편")
    if "reborn" in D.back and not any(len(s) > 1 for s in D.team_seats.values()):
        say("comeback.reborn", "땅을 모두 잃은 사람이 같은 편 땅에서 되살아나는 장치입니다. 여럿인 편이 없으면 쓸 수 없습니다. aid 나 refund 를 쓰세요.")
    # 컴퓨터
    for name, r in d["rivals"].items():
        for w in r["wants"]:
            known(f"rivals.{name}.wants", w, WANTS, "노리는 땅")
        if "아무 데나" not in r["wants"]:
            say(f"rivals.{name}.wants", "맨 끝에 '아무 데나' 를 넣으세요. 노리는 땅이 없으면 가만히 서 있습니다.")
        if "특별한 땅" in r["wants"] and "crown" not in D.win:
            say(f"rivals.{name}.wants", "win.crown 이 없는데 '특별한 땅' 을 노립니다.")
        if "약한 땅" in r["wants"] and not r.get("weak"):
            say(f"rivals.{name}.weak", "몇 기까지를 약한 땅으로 볼지 적으세요.")
        known(f"rivals.{name}.send", r["send"], ("옆 칸", "두 칸", "모두"), "보내는 병력")
        by = r.get("by_people", {})
        for key in (k for k in by if k != "on"):
            if len(by[key]) != len(D.humans):
                say(f"rivals.{name}.by_people.{key}", f"사람이 1명일 때부터 {len(D.humans)}명일 때까지 {len(D.humans)}개 적으세요.")
            elif by[key] != sorted(by[key]):
                say(f"rivals.{name}.by_people.{key}", "사람이 늘 때 컴퓨터의 수가 줄면 안 됩니다. 작은 것부터 적으세요.")
        shares = [r.get("army", 100), *by.get("army", [])]
        if not all(10 <= v <= 300 for v in shares):
            say(f"rivals.{name}.army", "병력 상한의 몇 % 인지 10~300 으로 적으세요.")
        least = (d["cap"]["base"] + d["cap"]["land"]) * min(by.get("army") or [r.get("army", 100)]) // 100
        if r["troops"] > least:
            say(f"rivals.{name}.troops", f"{r['troops']}기가 모여야 움직이는데 땅이 하나면 상한이 {least}기라 영영 가만히 있습니다. {least} 아래로 줄이거나 cap, army 를 올리세요.")
        if r.get("grow") and not any(k.get("next") for k in D.kinds.values()):
            say(f"rivals.{name}.grow", "kinds 에 next 가 없어 키울 것이 없습니다.")
        if not 0 <= r.get("miss", 0) <= 7:
            say(f"rivals.{name}.miss", "여덟 번에 몇 번 쉬는가(0~7)입니다.")
        if name not in {s.get("rival") for s in d["seats"]}:
            say(f"rivals.{name}", "쓰는 자리가 없습니다.")
    # 따로 떨어진 방
    rooms = [(k, d[k]["rect"]) for k in ("shop", "panel", "upgrades") if k in d] + [("비켜 두는 방(오른쪽 아래 끝)", D.hole())]
    for i, (name, r) in enumerate(rooms):
        if r[0] + r[2] > W or r[1] + r[3] > H:
            say(f"{name}.rect", "맵을 벗어납니다.")
        for c in rows:
            if rects_touch(r, c["rect"], 2):
                say(f"{name}.rect", f"칸 {c['id']} 와 두 타일 안으로 붙었습니다. 떼세요.")
        for other, o in rooms[:i]:
            if rects_touch(r, o, 1):
                say(f"{name}.rect", f"{other} 과 붙었습니다.")
    if "shop" in d:
        x, y, w, h = d["shop"]["rect"]
        if not 1 <= len(D.goods) <= len(BEACONS):
            say("shop.goods", f"1~{len(BEACONS)}가지입니다. 비콘 종류마다 이름을 하나씩 쓰기 때문입니다.")
        elif w < 3 * len(D.goods) + 2 or h < 8:
            say("shop.rect", f"물건이 {len(D.goods)}가지면 너비 {3 * len(D.goods) + 2}, 높이 8 은 되어야 합니다.")
        for i, g in enumerate(D.goods):
            where = f"shop.goods[{i}]"
            known(where + ".kind", g["kind"], ("일꾼", "병력", "회복"), "물건의 갈래")
            if g["kind"] == "병력" and not ("unit" in g and "n" in g):
                say(where, "무슨 유닛이 몇 기 나오는지(unit, n) 적으세요.")
            if g["kind"] == "일꾼" and g.get("carrier") not in {c["id"] for c in D.carriers}:
                say(where + ".carrier", "claim.carriers 의 id 를 적으세요.")
    if "panel" in d:
        pads = list(D.pads().items())
        for i, (a, (x, y)) in enumerate(pads):
            for b, (u, v) in pads[:i]:
                if abs(x - u) < 3 and abs(y - v) < 3:
                    say("panel.rect", f"작은 지도에서 {a} 와 {b} 의 발판이 붙습니다. 방을 넓히세요.")
        gaps = [min(max(abs(x - u), abs(y - v)) for j, (_b, (u, v)) in enumerate(pads) if j != i) for i, (_a, (x, y)) in enumerate(pads)] if len(pads) > 1 else [3]
        if sorted(gaps)[len(gaps) // 2] > 5:
            say("panel.rect", f"발판이 서로 {sorted(gaps)[len(gaps) // 2] - 2}타일씩 떨어져 병사가 옮겨 가는 데 오래 걸립니다. 방을 줄여 세 타일 안으로 붙이세요.")
    for i, u in enumerate(D.ups):
        where = f"upgrades.rows[{i}]"
        known(where + ".what", u["what"], UPGRADES, "업그레이드")
        if u["seconds"] > 1 and not u.get("why"):
            say(where + ".seconds", f"한 단계에 {u['seconds']}초 걸립니다. 유즈맵의 업그레이드는 누르면 바로 끝나야 합니다. seconds 를 지우세요(기본 {AT_ONCE}초). 컨셉 때문에 오래 걸려야 하면 why 에 까닭을 적으세요.")
        if not 1 <= u["levels"] <= MAX_LEVEL or u["start"] >= u["levels"]:
            say(where + ".levels", f"끝 단계는 1~{MAX_LEVEL}, 시작 단계는 그보다 작아야 합니다. 지우면 0에서 {MAX_LEVEL}까지입니다.")
        elif (u["levels"] < MAX_LEVEL or u["start"]) and not u.get("why"):
            say(where + ".levels", f"{u['start']}~{u['levels']}단계로 정했습니다. 까닭이 없으면 0에서 {MAX_LEVEL}까지 엽니다. 사용자가 정해 준 것이면 그 말을 why 에 적으세요. 쉬워져서 막는 것이면 지우고 컴퓨터를 더 세게 하세요(rivals 의 buys, after).")
        if u["price"] + u["step"] * u["levels"] > 65535:
            say(where + ".step", "끝 단계의 값이 65535 를 넘어 게임이 담지 못합니다. step 을 줄이세요.")
        if u["what"] in UPGRADES and UPGRADES[u["what"]][0] not in ARMORS and not any(D.units.get(t, {}).get("bonus") for t in D.troops()):
            say(where, "units 의 bonus(업그레이드마다 오르는 피해)가 모두 0 이라 올려도 소용이 없습니다.")
    if D.ups:
        need = 4 * len(D.humans) + 2
        tall = D.up_rows()[2]
        if d["upgrades"]["rect"][2] < need or d["upgrades"]["rect"][3] < tall:
            say("upgrades.rect", f"사람마다 건물을 하나씩 놓으므로 너비 {need}, 높이 {tall} 은 되어야 합니다.")
    for t in d.get("techs", []):
        known("techs", t, TECHS, "열어 둘 기술")
    used = [k["building"] for k in D.kinds.values()] + D.up_buildings() + [s["unit"] for s in d.get("scenery", [])]
    twice = [u for u, n in collections.Counter(dict.fromkeys(used[:len(D.kinds)], 1)).items() if used[len(D.kinds):].count(u)]
    if twice:
        say("kinds", f"{', '.join(twice)} 을 땅의 건물과 다른 데에 함께 씁니다. 이름과 체력은 종류마다 하나뿐입니다.")
    for i, s in enumerate(d.get("scenery", [])):
        if rects_touch([*s["at"], 4, 3], D.board):
            say(f"scenery[{i}].at", "칸들이 있는 판 안에는 놓지 않습니다. 나간 사람의 것을 치우는 트리거가 함께 지웁니다.")
    for c in d.get("seen", []):
        known("seen", c, D.cells, "cells")
    if len(D.places()) > 250:
        say("cells", f"로케이션이 {len(D.places())}개라 게임 한도 255 에 걸립니다. panel 을 빼거나 칸을 줄이세요.")
    bad += word_problems(D)
    return bad


def psi(dx, dy):
    """파일런에서 그만큼(픽셀) 떨어진 곳에 힘이 닿는가. OpenBW 의 is_in_psionic_matrix_range: 가로 8칸, 세로 5칸, 모서리는 깎인다."""
    dx, dy = abs(dx), abs(dy)
    return dx < 256 and dy < 160 and dx // 32 < (8, 8, 7, 6, 3)[dy // 32]


def dark_problems(placed):
    """미리 놓는 건물 [(종류, 주인, 픽셀 x, y)] 가운데 파일런 힘이 안 닿는 것. 버튼이 보여도 눌리지 않는다."""
    pylons = [(own, x, y) for u, own, x, y in placed if u == "Protoss Pylon"]
    return [("동력", f"P{own} {u}", f"타일 ({x // 32}, {y // 32}) 에 같은 주인의 파일런 힘이 안 닿아 꺼져 있습니다. 파일런을 가로 7타일, 세로 2타일 안에 두세요.")
            for u, own, x, y in placed if powered(u) and not any(o == own and psi(x - a, y - b) for o, a, b in pylons)]


def word_problems(D):
    """글 칸이 빠졌는가, 없는 이름표를 썼는가, 읽히는가."""
    d, bad = D.d, []
    t = d["text"]
    need = {k: v for k, v in SAYS.items() if v[0](D)}
    for k, (_f, slots) in need.items():
        if k not in t["say"]:
            bad.append(("글", f"text.say.{k}", "빠졌습니다. 언제 나오는 글인지 NOTES.md '글 칸' 을 보세요."))
        else:
            bad += [("글", f"text.say.{k}", "{%s} 가 들어 있어야 합니다." % s) for s in slots if "{%s}" % s not in t["say"][k]]
    for k in t["say"]:
        if k not in SAYS:
            bad.append(("글", f"text.say.{k}", f"모르는 칸입니다. 쓸 수 있는 것: {', '.join(SAYS)}"))
    if len(t["forces"]) != len(set(D.forces().values())):
        bad.append(("글", "text.forces", f"세력이 {len(set(D.forces().values()))}개인데 이름이 {len(t['forces'])}개입니다. 세력: {D.forces()}"))
    if len(set(t["forces"])) < len(t["forces"]) or any(f in ("Foes", "Allies", "Current Player", "All players") or re.match(r"(Force|Player) \d", f) for f in t["forces"]):
        bad.append(("글", "text.forces", "세력 이름이 겹치거나 트리거가 쓰는 말과 같습니다. 서로 다른 이름을 지으세요."))
    if (D.goods or "panel" in d) and "picker" not in t:
        bad.append(("글", "text.picker", "상점과 작은 지도에서 고르는 유닛의 이름을 적으세요."))
    for i, g in enumerate(D.goods):
        if str(g["price"]) in g["name"]:
            bad.append(("글", f"shop.goods[{i}].name", "값을 적지 마세요. 레시피가 price 를 읽어 비콘 이름 뒤에 붙입니다. 따로 적으면 값을 바꿨을 때 어긋납니다."))
    known = {*D.values(), *COLORS, "편"}
    for where, text in every_text(d):
        for slot in re.findall(r"\{([^{}]*)\}", text):
            if slot not in known:
                bad.append(("글", where, "{%s} 은 없는 이름표입니다. 쓸 수 있는 것: %s" % (slot, ", ".join(sorted(known)))))
        if re.search(r"을\(를\)|이\(가\)|은\(는\)|으로\(로\)", text):
            bad.append(("글", where, "'을(를)' 같은 말은 화면에 내지 않습니다. 말을 바꾸세요."))
        if any(len(line) > 60 for line in plain(text).split("\n")) and "description" not in where and "briefing" not in where:
            bad.append(("글", where, "한 줄이 60자를 넘어 화면에서 잘립니다. 줄이거나 \\n 으로 나누세요."))
        hues = set(re.findall(r"\{(%s)\}" % "|".join(COLORS), text)) - {"기본"}
        if len(hues) > 3 and "goals" not in where:
            bad.append(("글", where, f"색이 {len(hues)}가지입니다. 한 글에 두세 가지까지입니다."))
    if not all("{%s}" % c in t["goals"] for c in ("노랑", "초록", "빨강")):
        bad.append(("글", "text.goals", "제목은 {노랑}, 이기는 조건은 {초록}, 지는 조건은 {빨강} 으로 적으세요."))
    return bad


def every_text(d):
    t = d["text"]
    out = [("text.title", t["title"]), ("text.description", t["description"]), ("text.goals", t["goals"]), ("text.board", t["board"])]
    out += [(f"text.briefing[{i}]", x) for i, x in enumerate(t["briefing"])] + [(f"text.tips[{i}]", x["say"]) for i, x in enumerate(t["tips"])]
    out += [(f"text.say.{k}", v) for k, v in t["say"].items()] + [(f"shop.goods[{i}].say", g["say"]) for i, g in enumerate(d.get("shop", {}).get("goods", []))]
    return out


def unit_notices(D):
    """새로 쓰는 유닛마다 맵이 챙긴 것과 모의가 못 재는 것. 막지 않고 알려 주기만 한다."""
    out, men = [], [u for u in D.troops() if not unit_problem(u)]
    for u in dict.fromkeys([*men, *D.movers(), *([D.picker] if D.goods or "panel" in D.d else [])]):
        if unit_problem(u, "placed"):
            continue
        rows = []
        if u in facts.AMMO and u in men:
            rows.append("탄은 레시피가 채웁니다")
        if u in facts.DIES and u in men:
            rows.append("때리면 죽습니다")
        if u == "Zerg Lurker" and u in men:
            rows.append("땅에 묻혀야 때립니다. 컴퓨터 것은 묻지 않아 못 싸웁니다")
        if u == SHORT_LIVED:
            rows.append("75초쯤 지나면 저절로 죽습니다")
        if hides(u) and u in men:
            rows.append("숨어 있습니다. 컴퓨터는 볼 수 있게 해 두었고, 사람은 " + ", ".join(D.spotters()) + " (으)로 찾습니다")
        if u in men and not fights(u):
            rows.append("무기가 없어 모의에서는 아무 일도 안 합니다")
        elif u in men and facts.rough(u):
            rows.append("모의가 힘을 잘 못 잽니다")
        if u in D.movers() and speed(u) < 2:
            rows.append("느려서 한 칸 건너는 데 오래 걸립니다")
        if rows:
            out.append(f"{u}: " + ". ".join(rows) + ". 게임에서 확인하세요.")
    for t in D.d.get("techs", []):
        who = TECH_USERS.get(t)
        if who and not any(u in who for u in men):
            out.append(f"기술 '{t}' 을(를) 쓸 유닛이 없습니다. {', '.join(who[:2])} 따위를 넣거나 techs 에서 빼세요.")
    return out


def notices(D):
    """거절하지 않고 알려 주기만 하는 것."""
    out = unit_notices(D)
    if not D.back:
        out.append("comeback 이 비었습니다. 앞선 사람이 계속 불어나 뒤집기 어려운 판이 됩니다. 일부러 그런 것이면 그대로 두세요.")
    out.append("빈자리: " + ", ".join(f"P{h} → " + (f"컴퓨터 P{D.filler(h)}" if D.filler(h) else "빈 땅") for h in D.humans) + (". 싸우는 컴퓨터가 없어 혼자 시작하면 바로 이깁니다" if D.no_computer() else ""))
    if "time" in D.win:
        out.append(f"제한 시간 {D.win['time']['minutes']}분이 켜져 있습니다. 원본에는 없고 기본은 꺼짐입니다. 사용자가 바란 것이 아니면 win.time 을 지우세요.")
    if not D.win:
        out.append("win 이 비었습니다. 원본처럼 상대 땅을 모두 없애야 끝납니다(모의가 끝나는지 봅니다).")
    if len(D.cells) > 30 and "panel" not in D.d:
        out.append("칸이 서른을 넘는데 작은 지도(panel)가 없습니다. 병력을 일일이 끌고 다녀야 합니다.")
    if D.claim.get("price") == 0 and "일꾼" not in D.how:
        out.append("땅이 공짜라 돈을 쓸 곳이 상점뿐입니다.")
    if "밀어내기" in D.how:
        out.append("밀어내기라 돈만 있으면 병력이 지나간 칸에도 건물이 저절로 서고 돈이 나갑니다. 사용자가 저절로 서는 것을 바란 것이 아니면 '배달' 을 쓰세요.")
    low = [f"{u['name']} {u['start']}~{u['levels']}단계({u['why']})" for u in D.ups if (u["levels"] < MAX_LEVEL or u["start"]) and u.get("why")]
    if low:
        out.append("업그레이드 단계를 따로 정했습니다: " + ", ".join(low))
    if any(r.get("by_people") for r in D.d["rivals"].values()):
        on = [n for n, r in D.d["rivals"].items() if r.get("by_people", {}).get("on", True) and r.get("by_people")]
        out.append("인원 보정이 켜져 있습니다. 사람이 늘수록 컴퓨터의 병력 수만 늡니다: " + ", ".join(on) if on else "인원 보정이 꺼져 있습니다(by_people.on). 몇 명이 하든 가득 찬 인원의 컴퓨터가 나옵니다.")
    elif len({D.seats[s]["team"] for s in D.humans}) == 1 and len(D.humans) > 1:
        out.append("사람끼리 한편인데 인원 보정(by_people)이 없습니다. 몇 명이 하든 컴퓨터가 같아 혼자가 훨씬 어렵습니다.")
    return out


# ------------------------------------------------------------------ 예시나 먼저 만든 맵과 닮았는가

def traits(d):
    """놀이의 짜임새를 낱말로. 겹치는 비율을 잰다."""
    D = Design(d)
    rows = {f"얻는 법:{h}" for h in D.how} | {f"커짐:{D.claim.get('grow')}/{any(k.get('after') for k in D.kinds.values())}"}
    rows |= {f"승리:{k}" for k in D.win} or {"승리:전멸"}
    rows |= {f"뒤집기:{k}" for k in D.back} | {f"유닛:{u}" for u in D.troops()} | {f"건물:{k['building']}" for k in D.kinds.values()}
    rows |= {f"편:{sorted(len(s) for s in D.team_seats.values())}", f"사람:{len(D.humans)}", f"야생:{bool(D.wilds)}", f"상점:{sorted(g['kind'] for g in D.goods)}", f"지도:{'panel' in d}", f"강화:{bool(D.ups)}"}
    rows |= {f"칸 덤:{k}" for c in D.cells.values() for k in c.get("perk", {})} | {f"보내기:{r['send']}" for r in d["rivals"].values()}
    return rows


def spread(D):
    """칸의 가운데를 판 크기로 나눈 것. 돌리고 뒤집은 여덟 가지로."""
    x, y, w, h = D.board
    pts = [((D.mid(c)[0] - x) / w, (D.mid(c)[1] - y) / h) for c in D.order]
    for flip in (0, 1):
        for turn in range(4):
            row = [(1 - a, b) if flip else (a, b) for a, b in pts]
            for _ in range(turn):
                row = [(1 - b, a) for a, b in row]
            yield row


def alike(d, other):
    """(짜임새, 배치, 글) 이 겹치는 비율."""
    a, b = traits(d), traits(other)
    A, B = Design(d), Design(other)
    base = list(next(spread(A)))
    near = max(sum(any(abs(x - u) < .06 and abs(y - v) < .06 for u, v in row) for x, y in base) / max(len(base), len(row)) for row in map(list, spread(B)))
    if abs(len(base) - len(B.order)) > max(len(base), len(B.order)) * .25:
        near *= .6
    words = lambda q: {plain(x) for _w, x in every_text(q)}
    text = len(words(d) & words(other)) / max(1, len(words(d)))
    return len(a & b) / len(a | b), near, text


def copy_problems(D, path, against=()):
    """예시와 견준다. against 로 먼저 만든 맵의 설계도 줄 수 있다. 사용자가 비슷하게 해 달라고 했으면 bend.닮음 에 까닭을 적어 푼다."""
    if "닮음" in D.d.get("bend", {}):
        return []
    bad, folder = [], os.path.join(HERE, "examples")
    files = [os.path.join(folder, f) for f in sorted(os.listdir(folder)) if f.endswith(".json")] if os.path.isdir(folder) else []
    for f in [*files, *against]:
        if os.path.realpath(f) == os.path.realpath(path or ""):
            continue
        with open(f, encoding="utf-8") as g:
            other = json.load(g)
        if other == D.d and f in files:
            bad.append(("닮음", os.path.basename(f), "예시를 그대로 옮겼습니다."))
            continue
        rule, place, text = alike(D.d, other)
        why = [f"짜임새 {rule:.0%}"] * (rule > .6) + [f"칸 배치 {place:.0%}"] * (place > .8) + [f"글 {text:.0%}"] * (text > .15)
        if rule > .6 or place > .8 and rule > .45 or text > .15:
            bad.append(("닮음", os.path.basename(f), f"너무 닮았습니다({', '.join(why)}). 땅을 얻는 법, 칸의 구도, 이기는 조건, 나오는 유닛 가운데 둘 넘게 바꾸고 글은 새로 쓰세요. 사용자가 비슷하게 해 달라고 했으면 bend.닮음 에 까닭을 적으세요."))
    return bad
