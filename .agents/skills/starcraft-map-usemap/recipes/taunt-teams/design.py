"""설계 파일의 모양과 맵을 만들기 전에 할 수 있는 검사. 셈만 하고 맵은 건드리지 않는다.

거절(bad)은 못 노는 것만이다. 취향은 알림(notes)으로 말하고 만든다. 뼈대를 일부러 풀 때는 `bend` 에 사용자가 한 말을 적는다."""
from __future__ import annotations

import collections
import difflib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [p for p in (os.path.join(HERE, "..", "..", "scripts"),) if p not in sys.path]
import unit_facts as facts  # noqa: E402    표에 없는 유닛의 값과 게임이 막는 것은 여기서 읽는다
CYCLE = 31 * 0.042                     # 트리거가 한 바퀴 도는 데 걸리는 실제 초(하이퍼 트리거를 안 쓴다)
TIMER_UNIT = 0.672                     # 화면 시계 1초의 실제 초
FPS = 1 / 0.042
COLORS = {"기본": 2, "노랑": 3, "흰색": 4, "빨강": 6, "초록": 7}
SIZES = (64, 96, 128, 192, 256)
PLACES = 254
SIDES = ("citizen", "tagger")

# 아래 표들은 허용 목록이 아니다. 지금 맵의 난이도를 그대로 두려고 이미 써 온 유닛의 값만 적어 두었고, 없는 유닛은 unit_facts 가 준다.
# 이동 속도(픽셀/프레임). 맵이 바꿀 수 없다. 널리 알려진 값이고 게임에서 재지는 않았다. 칸에 `speed` 를 적으면 그 값을 쓴다.
SPEED = {"Terran Civilian": 4.0, "Terran SCV": 5.0, "Protoss Probe": 5.0, "Zerg Drone": 5.0, "Zerg Zergling": 5.49, "Devouring One (Zergling)": 8.2,
         "Terran Marine": 4.0, "Terran Ghost": 4.0, "Terran Firebat": 4.0, "Jim Raynor (Marine)": 4.0, "Gui Montag (Firebat)": 4.0, "Sarah Kerrigan (Ghost)": 4.0,
         "Alexei Stukov (Ghost)": 4.0, "Samir Duran (Ghost)": 4.0, "Infested Duran": 4.0, "Terran Goliath": 4.57, "Alan Schezar (Goliath)": 4.57,
         "Terran Vulture": 6.4, "Jim Raynor (Vulture)": 6.4, "Terran Siege Tank (Tank Mode)": 4.0, "Edmund Duke (Tank Mode)": 4.0,
         "Fenix (Zealot)": 6.0, "Fenix (Dragoon)": 5.0, "Tassadar/Zeratul (Archon)": 5.0, "Protoss Zealot": 4.0, "Protoss Archon": 5.0, "Protoss Dragoon": 5.0,
         "Protoss High Templar": 3.2, "Zerg Hydralisk": 3.66, "Hunter Killer (Hydralisk)": 5.5, "Zerg Ultralisk": 5.12, "Torrasque (Ultralisk)": 7.7,
         "Infested Kerrigan (Infested Terran)": 4.0, "Infested Terran": 5.82,
         # 나는 유닛과 마법 유닛. 설치본의 flingy 최고 속도(1/256 픽셀)에서 옮겼다. 메딕은 마린과 같다
         "Terran Wraith": 6.67, "Tom Kazansky (Wraith)": 6.67, "Terran Battlecruiser": 2.5, "Hyperion (Battlecruiser)": 2.5, "Norad II (Battlecruiser)": 2.5, "Terran Valkyrie": 6.6,
         "Terran Science Vessel": 5.0, "Magellan (Science Vessel)": 5.0, "Protoss Scout": 5.0, "Mojo (Scout)": 5.0, "Artanis (Scout)": 5.0, "Protoss Corsair": 6.67, "Protoss Carrier": 3.33,
         "Gantrithor (Carrier)": 3.33, "Zerg Mutalisk": 6.67, "Kukulza (Mutalisk)": 6.67, "Zerg Guardian": 2.5, "Zerg Devourer": 5.0, "Zerg Scourge": 6.67, "Zerg Queen": 6.67, "Matriarch (Queen)": 6.67,
         "Terran Medic": 4.0, "Tassadar (Templar)": 3.33, "Protoss Dark Archon": 5.0, "Zerg Defiler": 4.0, "Unclean One (Defiler)": 4.0}
# 땅을 때리는 무기: 간격(프레임), 한 번에 때리는 수, 피해 꼴(1 폭발형, 2 진동형, 3 일반형). 설치본에서 옮겼다. 컴퓨터 술래가 얼마나 맞았는지 어림할 때 쓴다
SHOTS = {"Protoss Carrier": (22, 1, 3),       # 어림값. 지금 맵이 이 값으로 맞춰져 있다
         "Terran Marine": (15, 1, 3), "Terran Ghost": (22, 1, 2), "Terran Vulture": (30, 1, 2), "Terran Goliath": (22, 1, 3), "Terran Siege Tank (Tank Mode)": (37, 1, 1),
         "Terran SCV": (15, 1, 3), "Terran Wraith": (30, 1, 3), "Gui Montag (Firebat)": (22, 3, 2), "Terran Battlecruiser": (30, 1, 3), "Sarah Kerrigan (Ghost)": (22, 1, 2),
         "Alan Schezar (Goliath)": (22, 1, 3), "Jim Raynor (Vulture)": (22, 1, 2), "Jim Raynor (Marine)": (15, 1, 3), "Tom Kazansky (Wraith)": (30, 1, 3),
         "Edmund Duke (Tank Mode)": (37, 1, 1), "Hyperion (Battlecruiser)": (22, 1, 3), "Norad II (Battlecruiser)": (30, 1, 3), "Terran Firebat": (22, 3, 2), "Zerg Zergling": (8, 1, 3),
         "Zerg Hydralisk": (15, 1, 1), "Zerg Ultralisk": (15, 1, 3), "Zerg Drone": (22, 1, 3), "Zerg Mutalisk": (30, 1, 3), "Zerg Guardian": (30, 1, 3), "Torrasque (Ultralisk)": (15, 1, 3),
         "Infested Terran": (1, 1, 1), "Infested Kerrigan (Infested Terran)": (15, 1, 3), "Hunter Killer (Hydralisk)": (15, 1, 1), "Devouring One (Zergling)": (8, 1, 3),
         "Kukulza (Mutalisk)": (30, 1, 3), "Protoss Probe": (22, 1, 3), "Protoss Zealot": (22, 2, 3), "Protoss Dragoon": (30, 1, 1), "Protoss Archon": (20, 1, 3),
         "Protoss Scout": (30, 1, 3), "Tassadar/Zeratul (Archon)": (20, 1, 3), "Fenix (Zealot)": (22, 2, 3), "Fenix (Dragoon)": (22, 1, 1), "Tassadar (Templar)": (22, 1, 3),
         "Mojo (Scout)": (30, 1, 3), "Artanis (Scout)": (30, 1, 3), "Samir Duran (Ghost)": (22, 1, 2), "Alexei Stukov (Ghost)": (22, 1, 2), "Infested Duran": (22, 1, 2)}
# 몸 크기가 대형(3)이 아닌 유닛: 1 소형, 2 중형
BULK = {"Terran Marine": 1, "Terran Ghost": 1, "Terran Vulture": 2, "Terran SCV": 1, "Gui Montag (Firebat)": 1, "Terran Civilian": 1, "Sarah Kerrigan (Ghost)": 1, "Jim Raynor (Vulture)": 2,
        "Jim Raynor (Marine)": 1, "Terran Firebat": 1, "Terran Medic": 1, "Zerg Zergling": 1, "Zerg Hydralisk": 2, "Zerg Drone": 1, "Zerg Mutalisk": 1, "Zerg Queen": 2, "Zerg Defiler": 2,
        "Zerg Scourge": 1, "Matriarch (Queen)": 2, "Infested Terran": 1, "Infested Kerrigan (Infested Terran)": 1, "Unclean One (Defiler)": 2, "Hunter Killer (Hydralisk)": 2,
        "Devouring One (Zergling)": 1, "Kukulza (Mutalisk)": 1, "Protoss Corsair": 2, "Protoss Probe": 1, "Protoss Zealot": 1, "Protoss High Templar": 1, "Fenix (Zealot)": 1,
        "Tassadar (Templar)": 1, "Samir Duran (Ghost)": 1, "Alexei Stukov (Ghost)": 1, "Infested Duran": 1}
# 벙커에 들어가는 유닛: 테란이고 자리를 1 차지하는 것(OpenBW unit_can_load_target, 설치본 units.dat 의 자리 값). 네 명까지 든다
GUESTS = ("Terran Civilian", "Terran Marine", "Terran Firebat", "Terran Ghost", "Terran Medic", "Terran SCV", "Jim Raynor (Marine)", "Gui Montag (Firebat)", "Sarah Kerrigan (Ghost)",
          "Alexei Stukov (Ghost)", "Samir Duran (Ghost)")
# 은신처로 지을 수 있는 건물: 짓는 유닛, 지으려면 가지고 있어야 하는 건물. 벙커만 들어가 숨고(inside) 나머지는 곁에 서면 안 맞는다(beside)
CC, NX, HT = "Terran Command Center", "Protoss Nexus", "Zerg Hatchery"
BUILT = {"Terran SCV": {"Terran Bunker": ("Terran Barracks",), "Terran Supply Depot": (CC,), "Terran Missile Turret": ("Terran Engineering Bay",), CC: (), "Terran Barracks": (CC,), "Terran Engineering Bay": (CC,),
                        "Terran Academy": ("Terran Barracks",), "Terran Factory": ("Terran Barracks",), "Terran Armory": ("Terran Factory",), "Terran Starport": ("Terran Factory",), "Terran Science Facility": ("Terran Starport",)},
         "Protoss Probe": {"Protoss Pylon": (NX,), NX: (), "Protoss Gateway": (NX,), "Protoss Forge": (NX,), "Protoss Photon Cannon": ("Protoss Forge",), "Protoss Cybernetics Core": ("Protoss Gateway",),
                           "Protoss Shield Battery": ("Protoss Gateway",), "Protoss Robotics Facility": ("Protoss Cybernetics Core",), "Protoss Stargate": ("Protoss Cybernetics Core",),
                           "Protoss Citadel of Adun": ("Protoss Cybernetics Core",), "Protoss Templar Archives": ("Protoss Citadel of Adun",), "Protoss Observatory": ("Protoss Robotics Facility",),
                           "Protoss Robotics Support Bay": ("Protoss Robotics Facility",), "Protoss Fleet Beacon": ("Protoss Stargate",), "Protoss Arbiter Tribunal": ("Protoss Templar Archives", "Protoss Stargate")},
         "Zerg Drone": {HT: (), "Zerg Creep Colony": (HT,), "Zerg Evolution Chamber": (HT,), "Zerg Spawning Pool": (HT,), "Zerg Hydralisk Den": ("Zerg Spawning Pool",), "Zerg Spire": ("Zerg Lair",),
                        "Zerg Queen's Nest": ("Zerg Lair",), "Zerg Ultralisk Cavern": ("Zerg Hive",), "Zerg Defiler Mound": ("Zerg Hive",)}}
# 여는 업그레이드: 번호, 하는 건물, 2단계부터 가지고 있어야 하는 건물들. 건물이 같으면 이름도 같다
UPGRADES = {"보병 무기": (7, "Terran Engineering Bay", ("Terran Science Facility",)), "보병 방어": (0, "Terran Engineering Bay", ("Terran Science Facility",)),
            "차량 무기": (8, "Terran Armory", ("Terran Science Facility",)), "차량 방어": (1, "Terran Armory", ("Terran Science Facility",)),
            "프로토스 지상 무기": (13, "Protoss Forge", ("Protoss Templar Archives",)), "프로토스 지상 방어": (5, "Protoss Forge", ("Protoss Templar Archives",)),
            "프로토스 실드": (15, "Protoss Forge", ("Protoss Cybernetics Core",)), "저그 근접 무기": (10, "Zerg Evolution Chamber", ("Zerg Lair", "Zerg Hive")),
            "저그 원거리 무기": (11, "Zerg Evolution Chamber", ("Zerg Lair", "Zerg Hive")), "저그 지상 방어": (3, "Zerg Evolution Chamber", ("Zerg Lair", "Zerg Hive")),
            "함선 무기": (9, "Terran Armory", ("Terran Science Facility",)), "함선 방어": (2, "Terran Armory", ("Terran Science Facility",)),
            "저그 공중 무기": (12, "Zerg Spire", ("Zerg Lair", "Zerg Hive")), "저그 공중 방어": (4, "Zerg Spire", ("Zerg Lair", "Zerg Hive")),
            "프로토스 공중 무기": (14, "Protoss Cybernetics Core", ("Protoss Fleet Beacon",)), "프로토스 공중 방어": (6, "Protoss Cybernetics Core", ("Protoss Fleet Beacon",))}
# 길막으로 권하는 건물과 차지하는 타일. 나란히 세운 틈으로 이 맵의 유닛이 새는지는 맵마다 몸 크기로 잰다(leaks). 같은 건물도 저글링이 있으면 샐 수 있다
BARRIERS = {"Terran Machine Shop": (2, 2), "Terran Control Tower": (2, 2), "Terran Armory": (3, 2), "Terran Academy": (3, 2), "Zerg Nydus Canal": (2, 2),
            "Zerg Spire": (2, 2), "Zerg Greater Spire": (2, 2), "Zerg Creep Colony": (2, 2), "Zerg Hydralisk Den": (3, 2), "Mature Crysalis": (2, 2),
            "Norad II (Crashed)": (3, 2), "Protoss Cybernetics Core": (3, 2), "Protoss Fleet Beacon": (3, 2), "Protoss Arbiter Tribunal": (3, 2)}
# 장식, 지킬 건물, 부술 것으로 권하는 건물(추천일 뿐이다)
SCENERY = ("Xel'Naga Temple", "Protoss Temple", "Zerg Overmind", "Psi Disrupter", "Power Generator", "Khaydarin Crystal Formation", "Warp Gate", "Terran Command Center",
           "Terran Factory", "Terran Starport", "Protoss Nexus", "Protoss Gateway", "Protoss Stargate", "Zerg Cerebrate", "Zerg Spawning Pool", *BARRIERS)
PORTALS = ("Warp Gate", "Zerg Nydus Canal", "Terran Machine Shop", "Terran Control Tower", "Protoss Fleet Beacon", "Protoss Arbiter Tribunal")       # 권하는 포탈 건물
SHOWS = ("Khalis Crystal", "Uraj Crystal", "Khaydarin Crystal", "Young Chrysalis", "Psi Emitter", "Data Disc",
         "Terran Vespene Gas Tank Type 1", "Terran Vespene Gas Tank Type 2", "Protoss Vespene Gas Orb Type 1", "Zerg Vespene Gas Sac Type 1")
PAD_BEACONS = {"citizen": ("Terran Beacon", "Terran Flag Beacon", "Protoss Beacon"), "tagger": ("Zerg Beacon", "Zerg Flag Beacon")}
SHOP_BEACON = "Protoss Flag Beacon"
PICKERS = ("Zerg Zergling", "Devouring One (Zergling)", "Terran Firebat", "Terran Marine", "Terran Civilian", "Protoss Zealot", "Infested Terran")
# 시민 상점 안에서 손으로 옮기는 표로 권하는 유닛
TOKENS = ("Zerg Defiler", "Unclean One (Defiler)", "Protoss High Templar", "Protoss Dark Archon", *PICKERS)
# 마법 이름 → 기술 번호. 물건에 spells 로 적으면 그 편이 처음부터 쓸 수 있다
SPELLS = {"스팀팩": 0, "락다운": 1, "EMP": 2, "디펜시브 매트릭스": 6, "이레디에이트": 7, "야마토": 8, "레이스 클로킹": 9, "고스트 클로킹": 10, "브루들링": 13, "다크 스웜": 14, "플레이그": 15, "인스네어": 17,
          "패러사이트": 18, "사이오닉 스톰": 19, "할루시네이션": 20, "스테이시스": 22, "리스토레이션": 24, "디스럽션 웹": 25, "마인드 컨트롤": 27, "피드백": 29, "옵티컬 플레어": 30, "마엘스트롬": 31, "치료": 34}
# 안에 든 작은 유닛이 대신 싸우는 유닛: 피해는 그 유닛의 무기에 적는다
INSIDES = {"Protoss Carrier": "Protoss Interceptor", "Gantrithor (Carrier)": "Protoss Interceptor", "Protoss Reaver": "Protoss Scarab", "Warbringer (Reaver)": "Protoss Scarab"}

# 물건이 하는 일: 살 수 있는 편, 더 적을 칸. 유닛이 아닌 것은 show(전시할 물건)와 name 이 있어야 한다
POWERUPS = {*SHOWS, "Flag", "Mineral Cluster Type 1", "Mineral Cluster Type 2", "Protoss Vespene Gas Orb Type 2", "Zerg Vespene Gas Sac Type 2"}      # 일꾼이 집어 갈 수 있는 것
WORKERS = tuple(BUILT)
CARRY = ("Terran Dropship", "Protoss Shuttle", "Zerg Overlord", "Yggdrasill (Overlord)")


def foot(unit):
    """건물이 덮는 타일(가로, 세로). 건물이 아니면 1x1."""
    if unit in BARRIERS:
        return BARRIERS[unit]
    row = facts.table().get(unit, {})
    return (row["place_w"], row["place_h"]) if row and facts.building(unit) else (1, 1)


def shots(unit):
    """땅을 때리는 무기의 (간격, 한 번에 때리는 수, 피해 꼴)."""
    g = None if unit in SHOTS else facts.gun(unit)
    return SHOTS.get(unit) or (g["cooldown"], g["hits"], g["type"] or 3) if unit in SHOTS or g else (22, 1, 3)


def bulk(unit):
    return BULK.get(unit, 3) if unit in SPEED else facts.table()[unit]["size"]


def body(unit):
    """몸의 크기(픽셀 가로, 세로)."""
    left, up, right, down = facts.table()[unit]["body"]
    return left + right + 1, up + down + 1


def why_not(unit, by="placed"):
    """게임이 막는 까닭. 없으면 빈 글."""
    return "; ".join(facts.limits(unit, by))


def stands(unit):
    """맵에 놓아 둘 수 있는 건물인가."""
    return not why_not(unit) and facts.building(unit)


def stray(unit):
    return unit in facts.table() and "Critter" in unit


def fades(unit):
    """가만두어도 저절로 죽는 유닛이면 그 말."""
    return next((w for w in facts.needs(unit) if "저절로 죽" in w), "") if unit in facts.table() else ""


def leaks(unit, walkers):
    """이 건물을 나란히 세운 틈으로 빠져나가는 유닛."""
    (w, h), (bw, bh) = foot(unit), body(unit)
    gap = w * 32 - bw, h * 32 - bh
    return [u for u in walkers if body(u)[0] <= gap[0] or body(u)[1] <= gap[1]]


KINDS = {
    "life": ("citizen tagger", ("say",)), "builder": ("citizen", ("say",)), "worker": ("tagger", ("say",)), "unit": ("citizen tagger", ("unit", "name", "hp", "say")),
    "guard": ("citizen", ("say",)), "jam": ("citizen", ("seconds",)), "lock": ("tagger", ()), "raze": ("citizen tagger", ("say",)), "drain": ("citizen tagger", ("say",)), "heal": ("tagger", ("say",)),
    "warp": ("citizen", ("say",)), "freeze": ("citizen", ("seconds", "say")), "shield": ("citizen", ("seconds", "say")), "recall": ("citizen", ("say",)),
    "spy": ("tagger", ("seconds", "say")), "steal": ("citizen tagger", ("money", "say")), "gamble": ("citizen tagger", ("win", "odds", "say", "miss")),
    "open": ("citizen tagger", ("line", "say")), "custom": ("citizen tagger", ("acts", "say"))}
HARASS = ("jam", "lock", "raze", "drain", "warp", "freeze", "steal", "spy")          # 상대를 방해하는 물건. 이 놀이의 뼈대다
EVENTS = {"open": ("lines",), "crumble": (), "horde": ("good", "count"), "gift": ("side", "good", "count"), "cash": ("side", "money"), "double": ("seconds",), "reveal": (), "say": ()}
SIGHTS = ("shop", "home", "pads", "traps", "guard", "all")
BEND = {"goods": "방해하는 물건이 없는 상점", "pads": "돈줄의 수와 거리", "length": "한 판의 길이", "habits": "한 가지만 해도 이기는 것", "similar": "예시와 비슷한 설계", "sight": "맵 전체를 보여 주는 것", "open": "넓은 광장과 무늬 적은 바닥", "upgrades": "기다려야 끝나는 업그레이드", "levels": "0단계가 아닌 시작이나 255단계보다 낮은 최대"}
MOST = 255                             # 업그레이드의 최대 단계. 성장을 막지 않고 상대의 힘으로 맞춘다
AT_ONCE = 15                           # 업그레이드에 걸리는 프레임(0.63초). 누르면 바로 끝나는 것이 기본이다
LEVELS = {"쉬움": (.6, 1), "보통": (.35, .72), "어려움": (.12, .48), "아주 어려움": (.02, .25)}      # 컴퓨터를 상대할 때 사람 편 승률

UNIT = {"unit": "글", "name": "글", "hp": "정수", "armor?": "정수", "shields?": "정수", "damage?": "정수", "bonus?": "정수", "speed?": "수"}
CAST = {"energy?": "정수", "spells?": ["글"], "hangar?": "정수"}
GOOD = {**CAST, "rise?": "정수", "id": "글", "kind": "글", "price": "정수", "unit?": "글", "name?": "글", "hp?": "정수", "armor?": "정수", "shields?": "정수", "damage?": "정수", "speed?": "수",
        "bonus?": "정수", "count?": "정수", "limit?": "정수", "show?": "글", "seconds?": "정수", "times?": "정수", "target?": "글", "money?": "정수", "win?": "정수", "odds?": "정수",
        "line?": "정수", "acts?": ["글"], "miss?": "글", "say?": "글", "at?": "자리"}
COMBO = {**UNIT, **CAST, "buy": "글", "with": ["글"], "uses?": [{"id": "글", "count": "정수"}], "count?": "정수", "limit?": "정수", "say": "글"}
WAVE = {"at": "때", "good": "글", "count": "정수", "by_people?": ["정수"]}
SHAPE = {
    "concept": "글", "size": "자리", "bend?": {k + "?": "글" for k in BEND},
    "sides": {"citizens": "정수", "taggers": "정수"},
    "aim": {"win": ["수"], "minutes": ["수"], "level?": "글", "against_computer?": ["정수"]},
    "ground": {"tileset": "정수", "wall": "정수", "floor": "정수", "mat": "정수", "areas?": ["네모"], "rect?": ["네모"], "patches?": [{"rect": "네모", "terrain": "정수"}], "dress": "정수"},
    "homes": ["자리"], "gate": "자리", "den": "네모", "den_doors": [{"at": "자리", "to": "자리"}],
    "shops": {"citizen": "네모", "tagger": "네모"},
    "pads": [{"rect": "네모", "side": "글", "grade": "정수"}],
    "pay": {"citizen": ["정수"], "tagger": ["정수"], "names": {"citizen": ["글"], "tagger": ["글"]}},
    "barrier_kinds": [{"unit": "글", "name": "글", "hp": "정수", "armor": "정수"}],
    "barriers?": [{"at": "자리", "to": "자리", "kind": "정수"}],
    "traps?": [{"nook": "네모", "mouth": "자리"}],
    "scenery?": [{"unit": "글", "at": "자리", "name": "글"}],
    "portals?": [{"at": "자리", "to": "자리", "side": "글", "unit": "글", "name": "글", "line?": "정수"}],
    "loot?": [{"at": "자리", "unit": "글", "name": "글", "how": "글", "money": "정수", "hp?": "정수", "armor?": "정수"}],
    "combos?": {"citizen?": [COMBO], "tagger?": [COMBO]},
    "people": {"civilian": {"unit": "글", "name": "글", "hp": "정수", "start": "정수", "speed?": "수"}, "tagger": UNIT, "builder?": UNIT, "worker?": UNIT,
               "shelter?": {"unit": "글", "name": "글", "hp": "정수", "armor": "정수", "price": "정수", "seconds": "정수", "heals": "정수"},
               "picker": {"unit": "글", "name": "글"}, "shop": "글", "needed": "글"},
    "goods": {"citizen": [GOOD], "tagger": [GOOD]},
    "upgrades": {k: [{"kind": "글", "name": "글", "price": "정수", "step": "정수", "seconds?": "정수", "levels?": "정수", "start?": "정수"}] for k in SIDES},
    "rules": {"limit?": "시계", "release": "때", "timeout?": "글", "sight": {k: ["글"] for k in SIDES}, "board": "글",
              "base": {k: "정수" for k in SIDES}, "start": {k: "정수" for k in SIDES}, "kill": "정수", "trap_left?": "정수",
              "back?": {k + "?": {"times": "정수", "after": "정수"} for k in SIDES},
              "goals?": [{"kind": "글", "side?": "글", "amount?": "정수", "unit?": "글", "at?": "자리", "name?": "글", "hp?": "정수", "armor?": "정수", "holds?": "정수"}]},
    "events": [{"at": "때", "kind": "글", "say": "글", "lines?": ["정수"], "good?": "글", "count?": "정수", "side?": "글", "money?": "정수", "seconds?": "정수"}],
    "computer?": {"think": "정수", "breaks": "정수", "taggers": [{**UNIT, "from": "정수"}], "waves": [WAVE], "lives": "정수", "guards": [WAVE], "goal?": "정수",
                  "retreat?": {"left": "정수", "rest": "정수", "heal": "정수", "times": "정수"}},
    "text": {"title": "글", "description": "글", "citizens": "글", "taggers": "글", "computer?": "글", "goals_citizen": "글", "goals_tagger": "글", "board": "글", "price": "글",
             "colors": ["글"], "briefing": ["글"], "messages": "글들"},
    "sounds": {k: "소리" for k in ("buy", "poor", "pad", "alarm", "tease", "caught", "win", "lose")},
}
EMPTY_OK = ("areas", "rect", "patches", "barriers", "traps", "scenery", "portals", "loot", "combos.citizen", "combos.tagger", "spells", "with", "uses", "_goods", "goals", "events", "waves", "guards", "upgrades.citizen", "upgrades.tagger", "sight.citizen", "sight.tagger")


class Refused(Exception):
    """설계가 기준에 못 미친다. 문제는 (종류, 설계의 칸, 까닭과 고칠 방향) 이고 한꺼번에 알려 준다."""

    def __init__(self, bad):
        self.bad = [("설계", "", bad)] if isinstance(bad, str) else list(bad)
        super().__init__(told(self.bad))


def told(rows):
    out = []
    for kind in dict.fromkeys(k for k, _w, _m in rows):
        mine = [(w, m) for k, w, m in rows if k == kind]
        out += [f"[{kind}] {len(mine)}가지"] + [f"  {w}: {m}" if w else f"  {m}" for w, m in mine]
    return "\n".join(out)


whole = lambda v: isinstance(v, int) and not isinstance(v, bool)
CHECKS = {
    "글": ("글", lambda v: isinstance(v, str)), "정수": ("0 이상의 정수", lambda v: whole(v) and v >= 0),
    "수": ("숫자", lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)),
    "글들": ("{칸: 글}", lambda v: isinstance(v, dict) and all(isinstance(x, str) for x in v.values())),
    "자리": ("[정수, 정수]", lambda v: isinstance(v, list) and len(v) == 2 and all(map(whole, v))),
    "네모": ("[왼쪽, 위, 너비, 높이]", lambda v: isinstance(v, list) and len(v) == 4 and all(map(whole, v)) and min(v[2:]) > 0),
    "시계": ('화면 시계 그대로 "분:초" (예: "18:00")', lambda v: isinstance(v, str) and bool(re.fullmatch(r"\d{1,2}:[0-5]\d", v))),
    "때": ('화면 시계 "14:00" 이나 시작하고 지난 때 "+14:00"', lambda v: isinstance(v, str) and bool(re.fullmatch(r"\+?\d{1,2}:[0-5]\d", v))),
    "소리": ('["소리 경로", 밀리초]', lambda v: isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and whole(v[1])),
}


def shape_problems(data, shape=SHAPE, path=""):
    """빠진 칸, 모르는 칸, 꼴이 다른 값. 모르는 칸을 말없이 버리면 고친 줄 알고 넘어간다."""
    name = path.lstrip(".") or "설계"
    if isinstance(shape, str):
        want, ok = CHECKS[shape]
        return [] if ok(data) else [("형식", name, f"{want} 이어야 합니다(지금 {json.dumps(data, ensure_ascii=False)[:40]}).")]
    if isinstance(shape, list):
        if not isinstance(data, list) or (not data and not name.endswith(EMPTY_OK)):
            return [("형식", name, "한 줄 이상 있는 목록이어야 합니다.")]
        return [x for i, row in enumerate(data) for x in shape_problems(row, shape[0], f"{path}[{i}]")]
    if not isinstance(data, dict):
        return [("형식", name, "{칸: 값} 꼴이어야 합니다.")]
    bad, known = [], {k.rstrip("?"): k for k in shape}
    for key in data:
        if key not in known:
            near = difflib.get_close_matches(key, known, 1)
            bad.append(("형식", f"{path}.{key}".lstrip("."), "모르는 칸입니다. " + (f"'{near[0]}' 을 잘못 적었나요?" if near else f"쓸 수 있는 칸: {', '.join(known)}")))
    for key, raw in known.items():
        if key in data:
            bad += shape_problems(data[key], shape[raw], f"{path}.{key}")
        elif not raw.endswith("?"):
            bad.append(("형식", f"{path}.{key}".lstrip("."), "정하지 않았습니다. NOTES.md '설계 파일 형식' 을 보고 정하세요."))
    return bad


def ticks(clock):
    m, s = clock.lstrip("+").split(":")
    return int(m) * 60 + int(s)


def shown(n):
    m, s = divmod(n, 60)
    return " ".join([f"{m}분"] * (m > 0) + [f"{s}초"] * (s > 0 or not m))


def cycles(seconds):
    return max(1, round(seconds / CYCLE))


def plain(text, **values):
    for k, v in values.items():
        text = text.replace("{%s}" % k, str(v))
    return re.sub(r"\{(%s)\}" % "|".join(COLORS), "", text)


def rich(text, **values):
    """트리거 글 문법으로 바꾼다. 색은 \\xNN, 줄바꿈(|)은 \\n 이다."""
    for k, v in values.items():
        text = text.replace("{%s}" % k, str(v))
    text = text.replace("\\", "\\\\").replace('"', '\\"').replace("|", "\\n")
    text = re.sub(r"\{(%s)\}" % "|".join(COLORS), lambda m: "\\x%02X" % COLORS[m.group(1)], text)
    left = re.search(r"\{[^}]*\}", text)
    if left:
        raise Refused(f"채우지 못한 자리가 있습니다: {left.group()}")
    return "\\x02" + text


def read(path):
    def once(pairs):
        twice = [k for k, n in collections.Counter(k for k, _ in pairs).items() if n > 1]
        if twice:
            raise Refused(f"같은 칸이 두 번 있습니다: {', '.join(twice)}")
        return dict(pairs)
    with open(path, encoding="utf-8") as f:
        try:
            return json.load(f, object_pairs_hook=once)
        except json.JSONDecodeError as e:
            raise Refused(f"{path} 를 읽지 못했습니다: {e}")


class Design:
    def __init__(self, data):
        bad = shape_problems(data)
        if bad:
            raise Refused(bad)
        self.d, self.size, self.people, self.rules = data, data["size"], data["people"], data["rules"]
        self.C, self.T = data["sides"]["citizens"], data["sides"]["taggers"]
        self.goods = data["goods"]
        self.full = self.C + self.T == 8             # 여덟 자리가 모두 사람이다. 빈 편을 맡는 컴퓨터가 없다
        self.computer = data.get("computer", {"think": 5, "breaks": 5, "taggers": [], "waves": [], "lives": 0, "guards": []})
        self.by_id = {side: {g["id"]: g for g in rows} for side, rows in self.goods.items()}
        self.retreat = {"left": 35, "rest": 12, "heal": 80, "times": 2, **self.computer.get("retreat", {})}      # 컴퓨터 술래도 다치면 물러나 회복한다
        self.limit, self.timeout = ticks(self.rules["limit"]) if "limit" in self.rules else None, self.rules.get("timeout")      # 둘 다 안 적는 것이 원본이다
        self.release = self.since(self.rules["release"])
        self.combos = {side: data.get("combos", {}).get(side, []) for side in SIDES}
        self.portals, self.loot = data.get("portals", []), data.get("loot", [])
        self.pads, self.bend, self.events = data["pads"], data.get("bend", {}), data["events"]
        self.barriers, self.traps, self.goals = data.get("barriers", []), data.get("traps", []), self.rules.get("goals", [])
        self.back = self.rules.get("back", {})
        self.shelter = self.people.get("shelter")
        self.inside = bool(self.shelter) and self.shelter["unit"] == "Terran Bunker"
        self.words = data["text"]["messages"]
        self.civilian, self.hero, self.picker = self.people["civilian"]["unit"], self.people["tagger"]["unit"], self.people["picker"]["unit"]
        crumble = [self.since(e["at"]) for e in self.events if e["kind"] == "crumble"]
        self.crumble = min(crumble) if crumble else None
        self.locks = {g["id"]: g for g in self.goods["tagger"] if g["kind"] == "lock" and "seconds" not in g}      # 물건을 영영 없애는 막기(원본). seconds 를 적으면 잠깐 막는 것이다
        self.once = bool(self.locks) or any(g["kind"] in ("raze", "drain") for rows in self.goods.values() for g in rows)      # 진열한 것이 사라지면 못 산다
        self.areas = [*data["ground"].get("areas", []), *data["ground"].get("rect", [])]
        self.notes = []

    def since(self, clock):
        """설계에 적은 때 → 시작하고 지난 초(화면 시계의 초). "+5:00" 은 그대로, "5:00" 은 시계가 그 숫자일 때다."""
        return ticks(clock) if clock.startswith("+") or self.limit is None else self.limit - ticks(clock)

    def note(self, key, where, text):
        """취향에 관한 알림. bend 에 까닭이 적혀 있으면 조용하다."""
        if key not in self.bend:
            self.notes.append((where, text))

    @staticmethod
    def wait(u):
        """업그레이드 한 단계에 걸리는 프레임."""
        return round(u["seconds"] / .042) if "seconds" in u else AT_ONCE

    @staticmethod
    def most(u):
        """올릴 수 있는 최대 단계. 안 적으면 255 다."""
        return u.get("levels", MOST)

    def good_unit(self, side, g):
        """이 물건이 만드는 유닛. 유닛이 아니면 None."""
        role = {"builder": "builder", "worker": "worker"}.get(g["kind"])
        return (self.civilian if side == "citizen" else self.hero) if g["kind"] == "life" else self.people[role]["unit"] if role else g.get("unit") if g["kind"] == "unit" else None

    def good_name(self, g, side="citizen"):
        return g.get("name") or self.people[{"life": "civilian" if side == "citizen" else "tagger"}.get(g["kind"], g["kind"])]["name"]

    def presets(self):
        """마나나 격납고를 정한 유닛들이 쓰는 프리셋: [(마나 %, 격납고)]. 트리거에는 여기에 1 을 더한 번호를 적는다."""
        rows = [*[g for r in self.goods.values() for g in r], *[c for r in self.combos.values() for c in r]]
        return list(dict.fromkeys((g.get("energy", 100), g.get("hangar", 0)) for g in rows if "energy" in g or "hangar" in g))

    def feet(self, k):
        """포탈 건물이 덮는 네모."""
        return [*self.portals[k]["at"], *foot(self.portals[k]["unit"])]

    def show(self, side, g):
        return self.good_unit(side, g) or g["show"]

    def pad_pay(self, p):
        return self.d["pay"][p["side"]][p["grade"]]

    def specs(self):
        """싸우거나 걷는 유닛의 능력치: [(설계의 칸, 유닛, 칸 값들, 이름)]"""
        P, out = self.people, []
        out += [(f"people.{k}", P[k]["unit"], P[k], P[k]["name"]) for k in ("civilian", "tagger", "builder", "worker") if k in P]
        for side, rows in self.goods.items():
            out += [(f"goods.{side}[{i}]", g["unit"], g, g["name"]) for i, g in enumerate(rows) if g["kind"] == "unit"]
            out += [(f"combos.{side}[{i}]", c["unit"], c, c["name"]) for i, c in enumerate(self.combos[side])]
        return out + [(f"computer.taggers[{i}]", t["unit"], t, t["name"]) for i, t in enumerate(self.computer["taggers"])]

    def speeds(self):
        new = {u: facts.pace(u) for _w, u, s, _n in self.specs() if u not in SPEED and "speed" not in s and u in facts.table()}
        return {**SPEED, **{u: v for u, v in new.items() if v}, **{u: s["speed"] for _w, u, s, _n in self.specs() if "speed" in s}}

    def room(self):
        """은신처가 차지하는 칸. 작은 것도 3x2 로 본다."""
        w, h = foot(self.shelter["unit"]) if self.shelter else (3, 2)
        return max(3, w), max(2, h)

    def walkers(self):
        """땅을 걷는 유닛들."""
        return [u for u in dict.fromkeys(u for _w, u, *_ in self.specs()) if u in facts.table() and not facts.table()[u]["flyer"]]

    def makers(self):
        """은신처를 짓는 유닛과 요구 건물. 안 지으면 (None, ())."""
        unit = self.shelter["unit"] if self.shelter else None
        who = next((w for w, rows in BUILT.items() if unit in rows), None)
        return who, BUILT[who][unit] if who else ()

    def powered(self):
        """은신처가 파일런 곁이라야 지어지는 건물인가."""
        return bool(self.shelter) and self.makers()[0] == "Protoss Probe" and self.shelter["unit"] not in ("Protoss Pylon", NX)

    def fliers_hold(self):
        """나는 것이라 문으로 못 가두는 술래인가."""
        return self.hero in facts.table() and bool(facts.table()[self.hero]["flyer"])

    def roams(self, unit):
        """상점을 벗어날 수 있는가(난다)."""
        return bool(facts.table().get(unit, {}).get("flyer"))

    def yard(self):
        """상점에서 벗어나면 되돌릴 유닛: {편: [유닛]}"""
        tokens = [g["show"] for rows in self.goods.values() for g in rows if g["kind"] in ("lock", "guard") and "seconds" not in g and "times" not in g and self.roams(g["show"])]
        return {side: [*([self.picker] if self.roams(self.picker) else []), *(tokens if side == "citizen" else [])] for side in SIDES}

    # -- 상점: 위에 업그레이드 건물 줄(건물 종류마다 한 줄), 아래에 물건과 비콘 ---------------
    def works(self, side):
        """업그레이드 건물 종류: {건물: 이름}"""
        return {UPGRADES[u["kind"]][1]: u["name"] for u in self.d["upgrades"][side] if u["kind"] in UPGRADES}

    def needs(self, side):
        """가지고만 있으면 되는 건물들. 한자리에 겹쳐 둔다."""
        out = [b for u in self.d["upgrades"][side] if self.most(u) > 1 and u["kind"] in UPGRADES for b in UPGRADES[u["kind"]][2]]
        if side == "citizen" and self.shelter and any(g["kind"] == "builder" for g in self.goods["citizen"]):
            out += [b for b in self.makers()[1] if b not in self.works(side)]
        return list(dict.fromkeys(out))

    def power(self, side):
        """프로토스 업그레이드 건물은 제 주인의 파일런이 옆에 있어야 켜진다."""
        return ["Protoss Pylon"] if any(w.startswith("Protoss") for w in self.works(side)) else []

    def seats(self, side):
        return range(1, self.C + 1) if side == "citizen" else range(self.C + 1, self.C + self.T + 1)

    def shop_top(self, side):
        return 4 * max(len(self.works(side)), 1 if self.needs(side) else 0)

    def shop_rows(self, side):
        """상점 비콘 자리(왼쪽 위 타일): 위 두 줄은 물건, 아래 두 줄은 비콘이다. 물건에 at 을 적으면 그 자리다."""
        x, y, w, _h = self.d["shops"][side]
        cols, top, out, k = max(1, (w - 2) // 4), y + 1 + self.shop_top(side), [], 0
        for g in self.goods[side]:
            if "at" in g:
                out.append(tuple(g["at"]))
            else:
                out.append((x + 1 + 4 * (k % cols), top + 5 * (k // cols)))
                k += 1
        return out

    def shop_need(self, side):
        n, people = sum("at" not in g for g in self.goods[side]), self.C if side == "citizen" else self.T
        wide = (4 * people if self.works(side) else 0) + 4 * len(self.needs(side)) + 2
        cols = max(1, (max(wide, self.d["shops"][side][2]) - 2) // 4)
        return max(6, wide), 1 + self.shop_top(side) + 5 * -(-n // cols) + 2

    def shop_wait(self, side):
        """고르는 유닛이 서 있는 자리(타일)."""
        x, y, w, h = self.d["shops"][side]
        return x + w // 2, y + h - 2

    def line(self, row, kind):
        """길막 한 줄: at 부터 to 까지 타일을 덮는 건물들의 자리(CLI 의 기준 타일)."""
        w, h = foot(self.d["barrier_kinds"][kind]["unit"])
        (x0, x1), (y0, y1) = (sorted((row["at"][i], row["to"][i])) for i in (0, 1))
        return [(x + w // 2, y + h // 2) for y in range(y0, max(y1, y0 + h - 1) + 1, h) for x in range(x0, max(x1, x0 + w - 1) + 1, w)]

    def cover(self, row, kind):
        """그 줄이 덮는 타일 네모."""
        w, h = foot(self.d["barrier_kinds"][kind]["unit"])
        spots = self.line(row, kind)
        x, y = min(a for a, _ in spots) - w // 2, min(b for _, b in spots) - h // 2
        return [x, y, max(a for a, _ in spots) - w // 2 + w - x, max(b for _, b in spots) - h // 2 + h - y]

    def places(self):
        """로케이션 이름 → 타일 네모. 맵을 만드는 쪽과 모의가 함께 쓴다."""
        d, out = self.d, {}
        around = lambda at, size: [at[0] + .5 - size / 2, at[1] + .5 - size / 2, size, size]
        grow = lambda r, n: [r[0] - n, r[1] - n, r[2] + 2 * n, r[3] + 2 * n]
        x, y, w, h = d["den"]
        out.update({"gate": around(d["gate"], 3), "den": around((x + w // 2, y + h // 2), 3), "prey": around(d["gate"], 2)})
        if self.computer["taggers"] and self.retreat["times"]:
            out["lair"] = d["den"]
            out.update({f"boss {n}": around((x + w // 2, y + h // 2), 13) for n in range(len(self.computer["taggers"]))})
        if self.fliers_hold():
            out["lair"] = d["den"]
        for side, units in self.yard().items():
            if units:
                out[f"{side} yard"] = d["shops"][side]
        for side in SIDES:
            out[f"{side} wait"] = around(self.shop_wait(side), 2)
            out.update({f"{side} {i}": [a, b + 2, 3, 2] for i, (a, b) in enumerate(self.shop_rows(side))})
            if self.once:                            # 진열한 물건까지 담은 자리. 막는 표가 여기에 닿거나, 다 팔리면 진열품이 사라진다
                out.update({f"{side} stand {i}": [a, b, 3, 4] for i, (a, b) in enumerate(self.shop_rows(side))})
        for i, p in enumerate(self.pads):
            out[f"pad {i}"] = p["rect"]
            if p["side"] == "citizen":
                out[f"alert {i}"] = grow(p["rect"], 7)
        if self.shelter and not self.inside:
            out.update({f"home {i}": [a - 2, b - 4, 5, 6] for i, (a, b) in enumerate(d["homes"])})
        for k, row in enumerate(d["den_doors"]):
            out[f"door {k}"] = self.cover(row, 0)
        for k, row in enumerate(self.barriers):
            out[f"bar {k}"], out[f"front {k}"] = self.cover(row, row["kind"]), grow(self.cover(row, row["kind"]), 3)
        for k, p in enumerate(self.portals):
            out[f"portal {k}"], out[f"exit {k}"] = grow(self.feet(k), 1), around(p["to"], 2)
        for k, r in enumerate(self.loot):
            out[f"loot {k}"] = around(r["at"], 2)
        for k, t in enumerate(self.traps):
            out[f"nook {k}"], out[f"mouth {k}"] = t["nook"], around(t["mouth"], 1)
        for k, g in enumerate(self.goals):
            if g["kind"] == "guard":
                out[f"guard {k}"], out[f"near guard {k}"] = around(g["at"], 2), around(g["at"], 9)
        if any(g["kind"] == "freeze" for g in self.goods["citizen"]):
            out.update({f"froze {n}": around((x + w // 2, y + h // 2), 2) for n in range(self.T + len(self.computer["taggers"]))})
        W, H = self.size                              # 맵 밖으로 나간 로케이션은 자른다
        return {k: [max(0, a), max(0, b), min(W, a + c) - max(0, a), min(H, b + e) - max(0, b)] for k, (a, b, c, e) in out.items()}

    def values(self):
        fall = self.crumble or 0                     # 무너지는 때: 시계가 있으면 시계의 숫자, 없으면 시작하고 지난 때
        return {**({"시간": shown(self.limit)} if self.limit else {}), "준비": shown(self.release), "처치": self.rules["kill"], "막판": shown(max(0, self.limit - fall) if self.limit else fall)}

    def needed_words(self):
        """켜 둔 규칙마다 있어야 하는 글: {칸: 꼭 들어갈 자리}. 안 켠 것의 글은 안 적어도 된다."""
        kinds = {g["kind"] for rows in self.goods.values() for g in rows}
        out = {"start_citizen": (), "start_tagger": (), "release": (), **({"alone": ()} if self.full else {"computer_tagger": (), "computer_citizen": (), **({"flee": ()} if self.retreat["times"] else {})}), "pad": ("돈",),
               "caught": ("색",), "out": (), "tagger_down": ("색",), "tagger_out": (), "win_kill": (), "lose_kill": (), "win_catch": (), "lose_catch": ()}
        for key, on, slots in (("win_time", self.timeout, ()), ("lose_time", self.timeout, ()), ("closed", kinds & {"jam", "lock", "raze", "drain"}, ()), ("lock", "lock" in kinds, ("물건",)),
                               ("guarded", "guard" in kinds and "lock" in kinds, ()), ("saved", "guard" in kinds and self.locks, ("물건",)), ("raze", "raze" in kinds, ("편",)), ("drain", "drain" in kinds, ("편",)),
                               ("loot", self.loot, ("돈",)), ("jam", "jam" in kinds, ()),
                               ("warp", "warp" in kinds, ()), ("freeze", "freeze" in kinds, ()), ("steal", "steal" in kinds, ("색",)), ("trap", self.traps, ()),
                               ("full", any("limit" in g for r in self.goods.values() for g in r), ()), ("back", self.back, ("초",)), ("win_goal", self.goals, ()), ("lose_goal", self.goals, ()), ("siege", not self.full and any(g["kind"] == "guard" for g in self.goals), ()),
                               ("open", self.barriers and not self.full, ())):
            if on:
                out[key] = slots
        return out


# ------------------------------------------------------------------ 맵을 만들기 전의 검사

def inside(rect, at, slack=0):
    x, y, w, h = rect
    return x + slack <= at[0] < x + w - slack and y + slack <= at[1] < y + h - slack


def plan_problems(D):
    return layout_problems(D) + unit_problems(D) + rule_problems(D) + text_problems(D)


def layout_problems(D):
    d, bad = D.d, []
    say = lambda where, why: bad.append(("구도", where, why))
    (w, h), areas = D.size, D.areas
    floor = lambda at: any(inside(a, at) for a in areas)
    middle = lambda r: [(r["at"][0] + r["to"][0]) // 2, (r["at"][1] + r["to"][1]) // 2]     # 길막은 벽을 덮을 만큼 길게 그으니 가운데만 본다
    if any(v not in SIZES for v in D.size):
        say("size", f"가로와 세로는 {', '.join(map(str, SIZES))} 중에서 고릅니다.")
    if not 1 <= D.C <= 6 or not 1 <= D.T <= 6 or D.C + D.T > 8:
        say("sides", "두 편을 합쳐 8명까지, 한 편은 6명까지입니다. 7명까지면 여덟째 자리가 빈 편을 맡는 컴퓨터이고, 8명이면 모두 사람이라 혼자서는 못 합니다.")
        return bad
    if not areas:
        say("ground", "바닥이 없습니다. 붓으로 그릴 땅은 areas, 타일을 네모로 깔 땅은 rect 에 적으세요. 둘을 섞어도 됩니다.")
        return bad
    for key, least in (("areas", 4), ("rect", 2)):
        for i, (x, y, p, q) in enumerate(d["ground"].get(key, [])):
            if x < 1 or y < 1 or x + p > w - 1 or y + q > h - 1 or p < least or q < least:
                say(f"ground.{key}[{i}]", f"맵 가장자리에서 한 칸 떼고 가로 세로 {least}칸 이상으로 하세요.")
    if len(d["homes"]) != D.C:
        say("homes", f"시민 수만큼 {D.C}곳이어야 합니다(지금 {len(d['homes'])}곳).")
    goals = [g["at"] for g in D.goals if g["kind"] == "guard" and "at" in g]
    for key, spots in (("homes", d["homes"]), ("gate", [d["gate"]]), ("den_doors", [middle(r) for r in d["den_doors"]]), ("barriers", [middle(r) for r in D.barriers]),
                       ("traps", [t["mouth"] for t in D.traps]), ("rules.goals", goals), ("loot", [r["at"] for r in D.loot]),
                       ("portals", [p["at"] for p in D.portals]), ("portals.to", [p["to"] for p in D.portals])):
        for i, at in enumerate(spots):
            if not floor(at):
                say(f"{key}[{i}]", f"{at} 이 바닥 밖입니다.")
    wide, tall = D.room()
    for i, a in enumerate(d["homes"]):
        for j, b in enumerate(d["homes"][:i]):
            if abs(a[0] - b[0]) < wide + 2 and abs(a[1] - b[1]) < tall + 2:
                say(f"homes[{i}]", f"homes[{j}] 와 너무 붙었습니다. 옆으로 {wide + 2}칸이나 위아래로 {tall + 2}칸 떼세요.")
    for side in SIDES:
        need_w, need_h = D.shop_need(side)
        _x, _y, sw, sh = d["shops"][side]
        if sw < need_w or sh < need_h:
            say(f"shops.{side}", f"업그레이드 건물과 물건 {len(D.goods[side])}개를 놓으려면 {need_w}x{need_h} 이상이어야 합니다(지금 {sw}x{sh}). 넓히면 줄 수가 줄어 낮아져도 됩니다.")
        if not floor(d["shops"][side][:2]):
            say(f"shops.{side}", "areas 나 rect 에 같은 네모를 넣어 바닥을 까세요.")
        for i, g in enumerate(D.goods[side]):
            if "at" in g and not inside(d["shops"][side], g["at"]):
                say(f"goods.{side}[{i}].at", "상점 네모 안이어야 합니다.")
    count = collections.Counter(p["side"] for p in D.pads)
    for i, p in enumerate(D.pads):
        if p["side"] not in SIDES or p["grade"] >= len(d["pay"].get(p["side"], [])):
            say(f"pads[{i}]", 'side 는 "citizen" 이나 "tagger", grade 는 pay 목록의 번호(0부터)입니다.')
            continue
        least = (wide + 2, tall + 2) if p["side"] == "citizen" else (5, 4)
        if p["rect"][2] < least[0] or p["rect"][3] < least[1]:
            say(f"pads[{i}].rect", f"{least[0]}x{least[1]} 이상으로 하세요. 비콘 옆에 은신처를 지을 자리가 있어야 합니다.")
        for j, o in enumerate(D.pads[:i]):
            a, b = p["rect"], o["rect"]
            if a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]:
                say(f"pads[{i}].rect", f"pads[{j}] 와 겹칩니다. 한자리에서 두 번 벌게 됩니다.")
    if not count["citizen"]:
        say("pads", "시민 돈줄이 없습니다. 하나는 있어야 나갈 까닭이 생깁니다.")
    elif not 4 <= count["citizen"] <= 14:
        D.note("pads", "pads", f"시민 돈줄이 {count['citizen']}곳입니다. 적으면 한곳을 두고 다투고, 많으면 흩어져 숨기 쉽습니다.")
    for side, table in PAD_BEACONS.items():
        pay, names = d["pay"][side], d["pay"]["names"][side]
        if not 1 <= len(pay) <= len(table) or len(names) != len(pay) or min(pay) < 1:
            say(f"pay.{side}", f"1~{len(table)}가지이고 이름도 같은 수여야 합니다. 비콘 종류마다 이름이 하나라 그보다 못 늘립니다.")
    for i, b in enumerate(D.barriers):
        if b["kind"] >= len(d["barrier_kinds"]):
            say(f"barriers[{i}].kind", "barrier_kinds 의 번호여야 합니다.")
    if len(D.barriers) > 12:
        say("barriers", "12줄까지입니다.")
    mouths = [[x - 1, y - 1, p + 2, q + 2] for x, y, p, q in map(D.feet, range(len(D.portals)))]
    for i, p in enumerate(D.portals):
        if p["side"] not in (*SIDES, "both"):
            say(f"portals[{i}].side", 'citizen, tagger, both 가운데 하나입니다. 원본은 시민용과 술래용을 따로 둡니다.')
        if not stands(p["unit"]):
            say(f"portals[{i}].unit", f"포탈은 건물이라야 합니다: {why_not(p['unit'])}. 권하는 건물: {', '.join(PORTALS)}")
        if p.get("line", 0) >= max(1, len(D.barriers)):
            say(f"portals[{i}].line", "barriers 의 번호여야 합니다. 그 길막이 없어져야 열리는 포탈입니다.")
        for j in range(len(D.portals)):
            if inside(mouths[j], p["to"]):
                say(f"portals[{i}].to", f"나오는 자리가 portals[{j}] 에 닿습니다. 나오자마자 또 옮겨집니다.")
    for i, t in enumerate(D.traps):
        x, y, a, b = t["nook"]
        if not any(p["side"] == "tagger" and p["rect"][0] < x + a and x < p["rect"][0] + p["rect"][2] and p["rect"][1] < y + b and y < p["rect"][1] + p["rect"][3] for p in D.pads):
            say(f"traps[{i}].nook", "함정 안에 술래 돈줄이 없습니다. 들어갈 까닭이 없으면 아무도 안 갇힙니다.")
    if D.traps and not D.shelter:
        say("traps", "입구를 막을 은신처(people.shelter)가 없습니다.")
    big = max(areas, key=lambda a: a[2] * a[3])
    if big[2] * big[3] > w * h // 6:
        D.note("open", "ground", f"{big} 하나가 맵의 6분의 1을 넘습니다. 일부러 만든 광장이 아니면 길과 방으로 나누세요. 텅 비어 보이지 않게 무늬와 장식을 두세요.")
    if len(d["ground"].get("patches", [])) * 3000 < w * h:
        D.note("open", "ground.patches", "바닥 무늬가 적어 어디가 어딘지 알아보기 어렵습니다.")
    return bad


def unit_problems(D):
    d, P, bad = D.d, D.people, []
    say = lambda where, why: bad.append(("유닛", where, why))
    speeds, sees, rough, care = D.speeds(), {}, [], []
    for side in SIDES:                               # 숨은 것을 보는 유닛이나 은신처가 있는 편
        mine = [g["unit"] for g in [*D.goods[side], *D.combos[side]] if "unit" in g] + ([D.shelter["unit"]] if side == "citizen" and D.shelter else [])
        sees[side] = any(facts.table().get(u, {}).get("detector") for u in mine)
    for where, unit, spec, name in D.specs():
        wrong = why_not(unit, "create")
        if wrong:
            say(where + ".unit", f"{unit} 은 쓸 수 없습니다: {wrong}.")
            continue
        row = facts.table()[unit]
        if facts.building(unit) or not speeds.get(unit) and facts.pace(unit) == 0:
            say(where + ".unit", f"{unit} 은 스스로 못 움직입니다. 산 유닛은 입구나 술래 방에 나와 걸어 나가야 합니다. 건물은 은신처, 길막, 포탈, 장식으로 쓰세요.")
        elif unit not in speeds:
            say(where + ".speed", f"{unit} 의 이동 속도를 모릅니다. speed 에 픽셀/프레임을 적으세요(마린 4.0, 저글링 5.49).")
        if fades(unit) and not where.startswith(("goods", "combos")):
            say(where + ".unit", f"{unit} 은 {fades(unit)}. 이 역할은 끝까지 살아 있을 수 있어야 합니다.")
        elif fades(unit):
            care.append(f"{name}: {fades(unit)}")
        boss = where == "people.tagger" or where.startswith("computer.taggers")
        if boss and unit in facts.DIES:
            say(where + ".unit", f"{unit} 은 한 번 때리면 죽습니다. 술래가 첫 공격에 스스로 쓰러집니다.")
        elif boss and not facts.gun(unit):
            say(where + ".unit", f"{unit} 은 땅에 있는 시민을 못 때립니다. 이길 길이 없습니다.")
        if row["permanent_cloak"]:
            if (boss or where == "people.civilian") and not sees["citizen" if boss else "tagger"]:
                say(where + ".unit", f"{unit} 은 늘 숨어 있어 상대가 못 때립니다. {'시민' if boss else '술래'} 편 상점에 탐지하는 유닛(Terran Science Vessel, Zerg Overlord 들)을 파세요{'. 터렛이나 포톤 캐논 은신처도 됩니다' if boss else ''}.")
            elif not boss:
                care.append(f"{name}: 늘 숨어 있습니다")
        if facts.rough(unit) and unit not in INSIDES and not spec.get("spells"):
            rough.append(f"{name}({facts.rough(unit)})")
        if stray(unit):
            care.append(f"{name}: 저 혼자 돌아다녀 돈줄에서 벗어나기도 합니다")
        if not 1 <= spec["hp"] <= 60000 or spec.get("armor", 0) > 255 or spec.get("damage", 0) > 60000 or spec.get("bonus", 0) > 255:
            say(where, "hp 1~60000, armor 0~255, damage 0~60000, bonus 0~255 이어야 맵에 그대로 저장됩니다.")
        if set(spec.get("spells", [])) - set(SPELLS):
            say(where + ".spells", f"쓸 수 있는 마법: {', '.join(SPELLS)}")
        if spec.get("energy", 0) > 100 or spec.get("hangar", 0) > 10:
            say(where, "energy 는 처음 마나(%) 0~100, hangar 는 처음 든 인터셉터나 스캐럽 0~10 입니다.")
        if where in ("people.tagger",) or where.startswith("computer"):
            if not spec.get("damage"):
                say(where + ".damage", "술래는 때릴 수 있어야 합니다.")
    if D.shelter:
        unit, (who, _needs), sold = D.shelter["unit"], D.makers(), any(g["kind"] == "builder" for g in D.goods["citizen"])
        if not stands(unit) or facts.table()[unit]["invincible"]:
            say("people.shelter.unit", f"{unit} 은 은신처가 못 됩니다: {why_not(unit) or '부술 수 있는 건물이 아닙니다'}.")
        else:
            if D.inside and D.civilian not in GUESTS:
                say("people.civilian.unit", f"{D.civilian} 은 벙커에 못 들어갑니다. 들어가는 유닛: {', '.join(GUESTS)}. 다른 유닛을 쓰려면 곁에 숨는 은신처를 고르세요.")
            if sold and not who:
                say("people.shelter.unit", f"{unit} 은 일꾼이 지을 수 없습니다. goods.citizen 의 builder 를 빼고 처음 받은 것만 쓰거나, 지을 수 있는 건물을 고르세요: {', '.join(b for rows in BUILT.values() for b in rows)}")
            elif who and "builder" in P and P["builder"]["unit"] != who:
                say("people.builder.unit", f"{unit} 은 {who} 이 짓습니다.")
            if sold and who == "Zerg Drone":
                care.append("은신처를 지으면 드론이 건물이 되어 없어집니다")
                if unit != HT and not any(facts.table().get(s["unit"], {}).get("staredit_group", 0) & 1 and s["unit"] in (HT, "Zerg Lair", "Zerg Hive", "Zerg Creep Colony") for s in d.get("scenery", [])):
                    say("people.shelter.unit", f"{unit} 은 크립 위에만 지어집니다. 크립 없이 지어지는 {HT} 로 바꾸거나, 돈줄 곁에 크립을 내는 건물({HT}, Zerg Creep Colony)을 scenery 로 놓으세요.")
                elif unit != HT:
                    care.append("은신처는 크립이 깔린 돈줄에만 지어집니다. 크립이 닿는지 게임에서 보세요")
            if sold and D.powered():
                care.append("은신처는 파일런 곁에만 지어집니다. 일꾼이 파일런도 공짜로 짓게 해 두었습니다")
            if unit in ("Terran Barracks", CC, "Terran Engineering Bay", "Terran Factory", "Terran Starport", "Terran Science Facility"):
                care.append("은신처가 떠오를 수 있습니다")
        if not 1 <= D.shelter["heals"] <= 30:
            say("people.shelter.heals", "체력이 몇 초마다 가득 차는지입니다. 1~30. 1 이면 1.3초마다 찹니다.")
    shown = {D.show(s, g) for s in SIDES for g in D.goods[s]} & POWERUPS

    def hand(where, unit, by, tips):
        """상점에서 손으로 옮기는 유닛이 될 수 있나."""
        wrong = why_not(unit, by)
        if wrong:
            say(where, f"{unit} 은 쓸 수 없습니다: {wrong}.")
        elif facts.building(unit) or not facts.pace(unit):
            say(where, f"{unit} 은 못 움직여서 비콘에 올릴 수 없습니다. 권하는 유닛: {', '.join(tips)}")
        elif fades(unit):
            say(where, f"{unit} 은 {fades(unit)}. 권하는 유닛: {', '.join(tips)}")
        elif stray(unit):
            say(where, f"{unit} 은 저 혼자 돌아다녀 비콘을 밟습니다. 권하는 유닛: {', '.join(tips)}")
        elif unit in WORKERS and shown:
            say(where, f"{unit} 은 일꾼이라 진열한 {', '.join(sorted(shown))} 을 집어 갑니다. 다른 유닛을 쓰거나 show 를 다른 것으로 바꾸세요.")
        elif unit in CARRY:
            care.append(f"{unit} 은 다른 유닛을 태울 수 있습니다")
    hand("people.picker.unit", D.picker, "placed", PICKERS)
    # 능력치와 이름은 맵 전체에서 유닛 종류마다 하나뿐이다
    seen = {D.picker: "people.picker", SHOP_BEACON: "상점 비콘"}
    rows = [(w, u) for w, u, *_ in D.specs()] + [(f"barrier_kinds[{i}]", k["unit"]) for i, k in enumerate(d["barrier_kinds"])]
    rows += [(f"goods.{s}[{i}]", g["show"]) for s in SIDES for i, g in enumerate(D.goods[s]) if "show" in g] + ([("people.shelter", D.shelter["unit"])] if D.shelter else [])
    for where, unit in rows + [("상점 줄의 건물", b) for s in SIDES for b in (*D.works(s), *D.needs(s), *D.power(s))]:
        if unit in seen and seen[unit] != where:
            say(where + ".unit", f"{unit} 은 {seen[unit]} 에도 있습니다. 체력·피해·이름은 유닛 종류마다 하나뿐입니다. 다른 유닛을 쓰세요.")
        seen.setdefault(unit, where)
    dressed = {}
    for i, r in enumerate(D.loot):
        if r["how"] not in ("pick", "break"):
            say(f"loot[{i}].how", "pick 은 유닛이 닿으면, break 는 부수면 돈이 들어옵니다.")
        elif why_not(r["unit"]):
            say(f"loot[{i}].unit", f"{r['unit']} 은 쓸 수 없습니다: {why_not(r['unit'])}.")
        elif r["how"] == "pick" and (facts.building(r["unit"]) or stray(r["unit"])):
            say(f"loot[{i}].unit", f"{r['unit']} 은 밟고 줍기에 안 맞습니다(건물이거나 저 혼자 돌아다닙니다). 권하는 것: {', '.join(SHOWS)}")
        elif r["how"] == "break" and facts.table()[r["unit"]]["invincible"]:
            say(f"loot[{i}].unit", f"{r['unit']} 은 부술 수 없습니다. 권하는 것: {', '.join(SCENERY)}")
        elif r["how"] == "break" and not r.get("hp"):
            say(f"loot[{i}].hp", "부수는 것에는 체력이 있어야 합니다.")
    for i, s in enumerate([*d.get("scenery", []), *D.portals, *D.loot, *[{"unit": g["unit"], "name": g["name"]} for g in D.goals if g["kind"] == "guard" and "unit" in g and "name" in g]]):
        if why_not(s["unit"]):
            say(f"scenery[{i}].unit", f"{s['unit']} 은 쓸 수 없습니다: {why_not(s['unit'])}.")
        if s["unit"] in seen or dressed.setdefault(s["unit"], s["name"]) != s["name"]:
            say(f"scenery[{i}].unit" if "side" not in s and "how" not in s else "portals, loot", f"{s['unit']} 은 다른 곳에 쓰였습니다. 이름은 유닛 종류마다 하나뿐입니다.")
    for i, k in enumerate(d["barrier_kinds"]):
        if not stands(k["unit"]) or facts.table()[k["unit"]]["invincible"]:
            say(f"barrier_kinds[{i}].unit", f"{k['unit']} 은 길막이 못 됩니다: {why_not(k['unit']) or '부술 수 있는 건물이라야 합니다'}.")
        elif leaks(k["unit"], D.walkers()):
            say(f"barrier_kinds[{i}].unit", f"{k['unit']} 을 나란히 세우면 틈으로 {', '.join(leaks(k['unit'], D.walkers())[:3])} 이 샙니다. 틈으로 안 새는 건물: {', '.join(b for b in BARRIERS if not leaks(b, D.walkers()))}")
    for side, rows in D.goods.items():
        ids, have = [g["id"] for g in rows], collections.Counter(g["kind"] for g in rows)
        if len(set(ids)) != len(ids):
            say(f"goods.{side}", "id 가 겹칩니다.")
        for i, g in enumerate(rows):
            where = f"goods.{side}[{i}]"
            who, need = KINDS.get(g["kind"], ("", ()))
            if side not in who:
                say(where + ".kind", f"이 편이 살 수 있는 것: {', '.join(k for k, v in KINDS.items() if side in v[0])}")
                continue
            for key in (*need, *(() if g["kind"] in ("life", "builder", "worker", "unit") else ("show", "name"))):
                if key not in g:
                    say(f"{where}.{key}", f"{g['kind']} 에는 있어야 합니다.")
            if g["kind"] in ("builder", "worker") and g["kind"] not in P:
                say(f"people.{g['kind']}", f"{where} 에서 파는데 어떤 유닛인지 적지 않았습니다.")
            token = g["kind"] in ("lock", "guard") and "seconds" not in g and "times" not in g
            if "show" in g and token:                # 사면 시민 상점에 나와 손으로 옮기는 유닛
                hand(f"{where}.show", g["show"], "create", TOKENS)
            elif "show" in g:
                size = foot(g["show"])
                if why_not(g["show"]) or stray(g["show"]) or size[0] > 3 or size[1] > 2:
                    say(f"{where}.show", f"{g['show']} 은 진열할 수 없습니다: {why_not(g['show']) or ('저 혼자 돌아다닙니다' if stray(g['show']) else '칸(3x2)보다 큽니다')}. 권하는 것: {', '.join(SHOWS)}")
            if token and "say" not in g:
                say(f"{where}.say", "산 사람에게 물건 위로 옮기라고 알려 주세요.")
            if "rise" in g and g["kind"] != "lock":
                say(f"{where}.rise", "쓸 때마다 값이 오르는 것은 lock 에만 적습니다.")
            if g["kind"] == "guard" and ("times" in g) == bool(D.locks):
                say(f"{where}.times", "막기가 물건을 영영 없애는 것(원본)이면 times 를 빼세요. 물건 하나를 골라 다시는 안 막히게 합니다. 잠깐 막는 lock(seconds)이면 몇 번 튕길지 times 를 적으세요.")
            if g["kind"] == "lock" and not token and g.get("target") not in D.by_id["citizen"]:
                say(f"{where}.target", "goods.citizen 에 있는 id 여야 합니다.")
            if g["kind"] == "open" and g.get("line", 0) >= len(D.barriers):
                say(f"{where}.line", "barriers 의 번호여야 합니다.")
            if g["kind"] == "gamble" and g.get("odds") not in (2, 4, 8):
                say(f"{where}.odds", "2, 4, 8 가운데 하나입니다. 4 면 네 번에 한 번 맞습니다.")
            if "seconds" in g and not 5 <= g["seconds"] <= 180:
                say(f"{where}.seconds", "5~180초여야 합니다.")
            if not 1 <= g["price"] <= 60000:
                say(f"{where}.price", "1~60000 이어야 합니다.")
        for k in ("life", "builder", "worker", "raze", "drain"):
            if have[k] > 1:
                say(f"goods.{side}", f"{k} 는 하나만 팝니다. 유닛 종류가 같아 이름과 값이 하나뿐입니다.")
        if have["lock"] > 3 or len(D.locks) > 1 or D.locks and have["lock"] > 1:
            say(f"goods.{side}", "영영 없애는 lock(원본)은 하나만 팝니다. 산 뒤에 어느 물건이든 고릅니다. 잠깐 막는 lock(seconds)은 셋까지입니다.")
        for i, c in enumerate(D.combos[side]):
            where = f"combos.{side}[{i}]"
            for key in [c["buy"], *c["with"], *[u["id"] for u in c.get("uses", [])]]:
                if key not in D.by_id[side] or not D.good_unit(side, D.by_id[side][key]):
                    say(where, f"{key} 는 goods.{side} 의 유닛 id 가 아닙니다. with 와 uses 를 가진 채 buy 를 사면 이 유닛이 대신 나옵니다.")
            if not c["with"] and not c.get("uses"):
                say(where + ".with", "가지고 있어야 할 유닛을 하나는 적으세요.")
        if not have["unit"]:
            D.note("goods", f"goods.{side}", "싸우는 유닛을 안 팝니다. 이 편은 상대를 직접 못 잡습니다.")
    kinds = {g["kind"] for rows in D.goods.values() for g in rows}
    if not kinds & set(HARASS) and "goods" not in D.bend:
        say("goods", f"상대를 방해하는 물건({', '.join(HARASS)})이 하나도 없습니다. 서로 놀리는 것이 이 놀이의 뼈대입니다. 사용자가 빼 달라고 했으면 bend.goods 에 그 말을 적으세요.")
    if D.shelter and "builder" not in kinds:
        D.note("goods", "goods.citizen", "은신처는 있는데 짓는 유닛을 안 팝니다. 처음 받은 것이 부서지면 끝입니다.")
    for side in SIDES:
        for i, u in enumerate(d["upgrades"][side]):
            if u["kind"] not in UPGRADES:
                say(f"upgrades.{side}[{i}].kind", f"쓸 수 있는 것: {', '.join(UPGRADES)}")
            elif not 1 <= D.most(u) <= MOST or not 0 <= u.get("start", 0) <= D.most(u) or not 1 <= u.get("seconds", 1) <= 300:
                say(f"upgrades.{side}[{i}]", "levels 1~255, start 0~levels, seconds 1~300 이어야 합니다.")
            elif u["price"] + u["step"] * D.most(u) > 65535:
                say(f"upgrades.{side}[{i}].step", f"{D.most(u)}단계의 값이 65535 를 넘어 게임이 못 담습니다. step 을 낮추세요.")
            elif (D.most(u) < MOST or u.get("start", 0)) and "levels" not in D.bend:
                say(f"upgrades.{side}[{i}].levels", "업그레이드는 0단계에서 시작해 255단계까지 오르는 것이 기본입니다. levels 와 start 를 빼고 상대 편의 힘으로 맞추세요. 사용자가 정한 단계면 bend.levels 에 그 말을 적으세요.")
            elif u.get("seconds", 1) > 1 and "upgrades" not in D.bend:
                say(f"upgrades.{side}[{i}].seconds", "업그레이드는 누르면 바로 끝나야 합니다. seconds 를 빼세요. 기다리는 것이 이 맵의 컨셉이면 bend.upgrades 에 까닭을 적으세요.")
    for side, other in (SIDES, SIDES[::-1]):
        kinds = {g["kind"] for g in D.goods[side]}
        if "raze" in kinds and not d["upgrades"][other]:
            say(f"goods.{side}", "raze 는 상대의 업그레이드 건물을 부숩니다. 상대에게 업그레이드가 없습니다.")
        if "drain" in kinds and not any(g.get("spells") for g in D.goods[other]):
            say(f"goods.{side}", "drain 은 상대의 마나를 없앱니다. 상대가 파는 유닛에 spells 가 없습니다.")
    silent = [name for _w, _u, s, name in D.specs() if s.get("damage") and "bonus" not in s]
    if rough:
        D.notes.append(("난이도", f"{', '.join(dict.fromkeys(rough))}: 모의가 힘을 잘 못 잽니다. 게임에서 확인하세요."))
    if care:
        D.notes.append(("확인", f"{'; '.join(dict.fromkeys(care))}. 게임에서 확인하세요."))
    never = [name for _w, _u, s, name in D.specs() if s.get("spells") or s.get("hangar")]
    if never:
        D.notes.append(("난이도", f"{', '.join(never)}의 난이도는 못 쟀습니다. 봇은 마법과 인터셉터를 쓸 줄 모릅니다. 직접 해 보세요."))
    if silent:
        D.notes.append(("bonus", f"업그레이드해도 안 세지는 유닛: {', '.join(silent)}. 일부러가 아니면 bonus 를 적으세요."))
    return bad


def rule_problems(D):
    d, R, bad = D.d, D.rules, []
    say = lambda where, why: bad.append(("규칙", where, why))
    if set(D.bend) - set(BEND):
        say("bend", f"풀 수 있는 것: {', '.join(BEND)}")
    if D.limit is not None and (not 120 <= D.limit <= 5400 or D.limit % 10):
        say("rules.limit", "화면 시계로 2:00~90:00, 10초 단위로 적으세요. 화면 시계 1초는 실제 0.67초입니다.")
    if D.limit is None:
        clocks = [("rules.release", R["release"]), *[(f"{key}[{i}].at", e["at"]) for key, rows in (("events", D.events), ("computer.waves", D.computer["waves"]), ("computer.guards", D.computer["guards"])) for i, e in enumerate(rows)]]
        for where, at in clocks:
            if not at.startswith("+"):
                say(where, f'화면 시계(rules.limit)가 없는 맵입니다. 시작하고 지난 때로 "+{at}" 처럼 적으세요.')
    if not 0 < D.release < (D.limit or 5400) or D.release % 10:
        say("rules.release", "술래가 풀려나는 때입니다. 시작한 뒤, limit 이 끝나기 전으로, 10초 단위로 적으세요.")
    if D.timeout is not None and (D.timeout not in SIDES or D.limit is None):
        say("rules.timeout", '시계가 다 됐을 때 이기는 편입니다: "citizen" 이나 "tagger". limit 도 있어야 합니다. 원본처럼 한 편이 다 쓰러질 때까지 하려면 빼세요.')
    if R["board"] not in ("civilians", "money", "kills", "none"):
        say("rules.board", "순위표: civilians, money, kills, none 가운데 하나입니다.")
    for side in SIDES:
        if set(R["sight"][side]) - set(SIGHTS):
            say(f"rules.sight.{side}", f"처음부터 밝힐 곳: {', '.join(SIGHTS)}")
        if "shop" not in R["sight"][side] and "all" not in R["sight"][side]:
            say(f"rules.sight.{side}", "상점(shop)은 처음부터 보여야 고를 수 있습니다.")
        if "all" in R["sight"][side] and "sight" not in D.bend:
            say(f"rules.sight.{side}", "맵 전체를 밝히려면 bend.sight 에 왜 다 보여야 하는지 적으세요. 안 가 본 곳은 검게 가리는 것이 기본입니다.")
    if D.traps and not 1 <= R.get("trap_left", 0) <= 100:
        say("rules.trap_left", "함정에 갇힌 술래에게 남는 체력(%)입니다. 1~100.")
    for i, e in enumerate(D.events):
        where, need = f"events[{i}]", EVENTS.get(e["kind"])
        if need is None:
            say(where + ".kind", f"쓸 수 있는 사건: {', '.join(EVENTS)}")
            continue
        for key in need:
            if key not in e:
                say(f"{where}.{key}", f"{e['kind']} 에는 있어야 합니다.")
        if D.since(e["at"]) <= D.release:
            say(where + ".at", "술래가 풀려난 뒤여야 합니다. 화면 시계는 줄어듭니다.")
        if any(k >= len(D.barriers) for k in e.get("lines", [])):
            say(where + ".lines", "barriers 의 번호여야 합니다.")
        side = "tagger" if e["kind"] == "horde" else e.get("side")
        if "side" in need and side not in (*SIDES, "both") or e["kind"] == "gift" and side == "both":
            say(where + ".side", '"citizen", "tagger" (cash 는 "both" 도) 입니다.')
        elif "good" in need and "good" in e and not D.good_unit(side, D.by_id[side].get(e["good"], {"kind": ""})):
            say(where + ".good", f"goods.{side} 의 유닛 id 여야 합니다.")
        if e["kind"] == "crumble" and not D.shelter:
            say(where, "무너질 은신처가 없습니다.")
        elif e["kind"] == "crumble" and not any(x["kind"] == "say" and "{막판}" in x["say"] and D.since(x["at"]) < D.since(e["at"]) for x in D.events):
            say(where, "은신처가 저절로 무너지는 것은 미리 알려야 합니다. 무너지기 전에 나오는 say 를 하나 두고 {막판} 으로 언제인지 적으세요.")
    for i, g in enumerate(D.goals):
        if g["kind"] == "money" and (g.get("side") not in SIDES or not g.get("amount")):
            say(f"rules.goals[{i}]", 'money 에는 side 와 amount 를 적습니다. 그 편의 한 사람이 그만큼 모으면 이깁니다.')
        elif g["kind"] == "guard" and "unit" in g and (not stands(g["unit"]) or facts.table()[g["unit"]]["invincible"]):
            say(f"rules.goals[{i}].unit", f"{g['unit']} 은 지킬 건물이 못 됩니다: {why_not(g['unit']) or '부술 수 있는 건물이라야 합니다'}. 권하는 건물: {', '.join(SCENERY)}")
        elif g["kind"] == "guard" and not all(k in g for k in ("unit", "at", "name", "hp", "armor", "holds")):
            say(f"rules.goals[{i}]", "guard 에는 unit, at, name, hp, armor, holds 를 적습니다. 그 건물이 부서지면 술래가 이깁니다. holds 는 컴퓨터 술래가 그 앞에 모두 몇 초 머물면 부서지는지입니다.")
        elif g["kind"] not in ("money", "guard"):
            say(f"rules.goals[{i}].kind", "money 나 guard 입니다.")
    if D.timeout == "tagger" and not any(g.get("side") == "citizen" for g in D.goals):
        D.notes.append(("rules.timeout", "시계가 다 되면 술래가 이기고 시민의 다른 목표가 없습니다. 시민은 술래를 다 잡아야만 이깁니다."))
    lack = [name for name, on in (("영영 막는 lock", D.locks), ("조합(combos)", D.combos["citizen"] or D.combos["tagger"]), ("포탈(portals)", D.portals), ("줍거나 부수는 돈(loot)", D.loot), ("마법 유닛(spells)", any("spells" in g for r in D.goods.values() for g in r))) if not on]
    if lack or D.timeout:
        D.notes.append(("원본과 다름", (f"원본에는 있는데 안 적은 것: {', '.join(lack)}. " if lack else "") + ("원본에는 시간으로 끝나는 길이 안 보입니다. " if D.timeout else "") + "사용자가 그렇게 해 달라고 했거나 이 맵의 컨셉이면 그대로 두세요."))
    a = d["aim"]
    if len(a["win"]) != 2 or not 0 <= a["win"][0] < a["win"][1] <= 1 or len(a["minutes"]) != 2 or not 0 < a["minutes"][0] < a["minutes"][1]:
        say("aim", "win 은 다 모였을 때 시민 편 승률의 폭(반반이면 [0.35, 0.65]), minutes 는 한 판의 실제 분의 폭입니다.")
    extra = [where for where, on in (("computer", "computer" in d), ("aim.level", "level" in a), ("aim.against_computer", "against_computer" in a), ("text.computer", "computer" in d["text"])) if on]
    if D.full:                                       # 여덟 명이 모두 사람인 판: 컴퓨터에 관한 것은 쓸 데가 없다
        for where in extra:
            say(where, "여덟 자리가 모두 사람이라 컴퓨터가 없습니다. 지우세요.")
        return bad
    for where in ("computer", "aim.level", "aim.against_computer", "text.computer"):
        if where not in extra:
            say(where, "정하지 않았습니다. 빈 편은 컴퓨터가 맡습니다. 컴퓨터 없이 사람 여덟이 하는 판이면 sides 를 합쳐 8 로 하세요.")
    if len(extra) < 4:
        return bad
    c = D.computer
    for key, side in (("waves", "tagger"), ("guards", "citizen")):
        for i, w in enumerate(c[key]):
            g = D.by_id[side].get(w["good"])
            if not g or g["kind"] != "unit":
                say(f"computer.{key}[{i}].good", f"goods.{side} 의 싸우는 유닛 id 여야 합니다.")
            if D.since(w["at"]) < D.release:
                say(f"computer.{key}[{i}].at", "술래가 풀려난 뒤여야 합니다.")
            n = D.C if key == "waves" else D.T
            if not 0 <= w["count"] <= 60 or "by_people" in w and (len(w["by_people"]) != n or max(w["by_people"]) > 60):
                say(f"computer.{key}[{i}]", f"count 는 0~60, by_people(인원 보정, 빼도 됨)은 {n}개입니다.")
            if "by_people" in w:
                D.notes.append((f"computer.{key}[{i}]", "사람 수에 따라 수가 달라집니다. 사용자가 바란 것이 아니면 by_people 을 지우세요."))
    order = [t["from"] for t in c["taggers"]]
    if not 1 <= len(order) <= 3 or order[0] != 1 or order != sorted(order) or order[-1] > 6:
        say("computer.taggers", "컴퓨터 술래는 1~3기입니다. from 은 시민이 몇 명부터 나오는지이고 1 에서 시작해 커집니다. 늘 둘이면 둘 다 1 로 적습니다.")
    elif order[-1] > D.C:
        D.notes.append(("computer.taggers", f"시민 자리가 {D.C}개라 from {order[-1]} 인 술래는 나올 일이 없습니다."))
    r = D.retreat
    if not 10 <= r["left"] <= 80 or not 3 <= r["rest"] <= 60 or not r["left"] < r["heal"] <= 100 or r["times"] > 9:
        say("computer.retreat", "left(물러날 때 남은 체력 %) 10~80, rest(술래 방에서 쉬는 초) 3~60, heal(쉬고 난 체력 %) left 보다 크고 100 까지, times(몇 번까지. 0 이면 안 물러난다) 0~9 입니다.")
    if not 1 <= c["lives"] <= 40:
        say("computer.lives", "컴퓨터가 시민일 때 시민 수입니다. 1~40.")
    if not 2 <= c["think"] <= 30 or not 1 <= c["breaks"] <= 60:
        say("computer", "think 2~30초, breaks 1~60초여야 합니다.")
    if a["level"] not in LEVELS:
        say("aim.level", f"컴퓨터를 상대할 때의 난이도입니다: {', '.join(LEVELS)}")
    if len(a["against_computer"]) != 2 or not 1 <= a["against_computer"][0] <= D.C or not 1 <= a["against_computer"][1] <= D.T:
        say("aim.against_computer", "[시민 몇 명이 컴퓨터 술래와 할 때, 술래 몇 명이 컴퓨터 시민과 할 때] 그 난이도인지 적습니다.")
    return bad


def texts(D):
    t, d = D.d["text"], D.d
    rows = [(f"text.{k}", v) for k, v in t.items() if isinstance(v, str)] + [(f"text.{k}[{i}]", v) for k in ("briefing", "colors") for i, v in enumerate(t[k])]
    rows += [(f"text.messages.{k}", v) for k, v in t["messages"].items()] + [(f"events[{i}].say", e["say"]) for i, e in enumerate(D.events)]
    rows += [(where + ".name", name) for where, _u, _s, name in D.specs()] + [(f"combos.{s}[{i}].say", c["say"]) for s in SIDES for i, c in enumerate(D.combos[s])]
    rows += [(f"goods.{s}[{i}].{k}", g[k]) for s in SIDES for i, g in enumerate(D.goods[s]) for k in ("name", "say", "miss") if k in g and not (k == "name" and g["kind"] == "unit")]
    rows += [(f"{key}[{i}].name", x["name"]) for key in ("barrier_kinds", "scenery", "portals", "loot") for i, x in enumerate(d.get(key, []))]
    rows += [(f"pay.names.{s}[{i}]", v) for s in SIDES for i, v in enumerate(d["pay"]["names"][s])]
    rows += [("people.picker.name", D.people["picker"]["name"]), ("people.shop", D.people["shop"]), ("people.needed", D.people["needed"])]
    rows += [("people.shelter.name", D.shelter["name"])] if D.shelter else []
    return rows + [(f"upgrades.{s}[{i}].name", u["name"]) for s in SIDES for i, u in enumerate(d["upgrades"][s])] + [(f"rules.goals[{i}].name", g["name"]) for i, g in enumerate(D.goals) if "name" in g]


ROUGH = re.compile("병신|새끼(?! (?:늑대|곰|양|돼지|오리|고양이|호랑이|거미|용))|빡치|빡쳐|닥쳐|꺼져|뒤져라|뒤질|찐따|틀딱|한남충|김치녀|지랄|씨발|시발|좆|존나|미친놈|미친년|멍청|저능|등신|호구|장애(?!물)|애자|(?<![가-힣])고자(?![가-힣])")


def text_problems(D):
    bad, needed = [], D.needed_words()
    if len(D.d["text"]["colors"]) != D.C + D.T:
        bad.append(("글", "text.colors", f"P1~P{D.C + D.T} 의 색 이름 {D.C + D.T}개가 있어야 합니다."))
    if D.full and not any("두 편" in line and "사람" in line for line in D.d["text"]["briefing"]):
        bad.append(("글", "text.briefing", "사람끼리만 하는 판입니다. 브리핑 한 줄에 '사람끼리 합니다. 두 편 모두 한 명은 있어야 합니다' 처럼 알려 주세요."))
    for key in needed:
        if key not in D.words:
            bad.append(("글", f"text.messages.{key}", "켜 둔 규칙에 필요한 글입니다. NOTES.md '글 칸' 을 보고 채우세요."))
    if "{이름}" not in D.d["text"]["price"] or "{값}" not in D.d["text"]["price"]:
        bad.append(("글", "text.price", '상점 물건의 이름 꼴입니다. {이름} 과 {값} 이 있어야 사기 전에 값이 보입니다(예: "{이름} {값}원").'))
    for key in ("goals_citizen", "goals_tagger"):
        lack = [c for c in ("초록", "빨강") if "{%s}" % c not in D.d["text"][key]]
        if lack:
            bad.append(("글", f"text.{key}", f"{', '.join(lack)} 색이 없습니다. 이기는 조건은 초록, 지는 조건은 빨강으로 칠하고 {{기본}} 으로 돌아오세요."))
        if D.crumble is not None and "{막판}" not in D.d["text"][key]:
            bad.append(("글", f"text.{key}", "은신처가 저절로 무너지는 맵입니다. 시계 {막판}에 모두 무너지고 새로 지어도 무너진다고 적으세요."))
    for where, text in texts(D):
        key = where.rsplit(".", 1)[-1]
        if D.crumble is None and "{막판}" in text:
            bad.append(("글", where, "{막판} 은 crumble 을 켠 맵에서만 씁니다. 이 맵의 은신처는 저절로 무너지지 않습니다."))
        slots = needed.get(key, ()) if where.startswith("text.messages.") else ("이름", "값") if where == "text.price" else ()
        if where.startswith("text.messages.") and key not in needed:
            D.notes.append((where, "안 켠 규칙의 글이거나 모르는 칸이라 맵에 안 나옵니다."))
            continue
        if not plain(text).strip():
            bad.append(("글", where, "비었습니다."))
            continue
        try:
            rich(text, **D.values(), **{k: "1" for k in slots})
        except Refused as e:
            bad.append(("글", where, f"{e} 쓸 수 있는 자리: {', '.join([*D.values(), *slots])}"))
        for k in slots:
            if "{%s}" % k not in text:
                bad.append(("글", where, "{%s} 가 없습니다. 무슨 일인지 알 수 없습니다." % k))
        rough = ROUGH.search(text)
        if rough:
            bad.append(("글", where, f"욕이나 비하로 읽힙니다: '{rough.group()}' ({plain(text)[:40]}). 놀리는 글은 가볍게 쓰세요."))
        if re.search(r"[을를이가은는와과으로]\([을를이가은는와과으로]\)", text):
            bad.append(("글", where, "조사를 괄호로 적었습니다. 조사가 필요 없게 쓰세요."))
        if where.startswith(("text.messages.", "events")) and len(plain(text)) > 110:
            bad.append(("글", where, f"{len(plain(text))}자입니다. 싸우면서 읽게 줄이세요."))
    return bad


def copy_problems(D, path):
    """예시를 조금 고친 설계를 거른다. 뒤집거나 돌리거나 옮긴 바닥도 같은 것으로 센다. 사용자가 비슷하게 해 달라고 했으면 bend.similar 로 푼다."""
    bad, here = [], os.path.join(HERE, "examples")
    if "similar" in D.bend:
        return bad
    for name in sorted(os.listdir(here)):
        other = os.path.join(here, name)
        if not name.endswith(".json") or (path and os.path.realpath(path) == os.path.realpath(other)):
            continue
        E = Design(read(other))
        if "similar" in E.bend:                      # 다른 예시를 일부러 비슷하게 바꾼 예시다. 그 바탕과 견주면 된다
            continue
        w, h = E.size
        best, mine = 0, D.areas
        for turn in range(8):
            votes = collections.Counter()
            for x, y, p, q in E.areas:
                x, y = (w - x - p if turn & 1 else x), (h - y - q if turn & 2 else y)
                if turn & 4:
                    x, y, p, q = y, x, q, p
                votes.update({((a - x + 1) // 2, (b - y + 1) // 2) for a, b, c, e in mine if abs(c - p) <= 1 and abs(e - q) <= 1})
            best = max(best, max(votes.values(), default=0))
        if best * 3 > len(mine):
            bad.append(("베낌", "ground", f"바닥 네모 {len(mine)}개 중 {best}개가 examples/{name} 과 같은 짜임입니다(뒤집은 것 포함). 구도를 새로 짜세요."))
        say, theirs = [v for k, v in texts(D) if k.startswith("text.") and "colors" not in k], {v for _k, v in texts(E)}
        same = sum(v in theirs for v in say)
        if same * 5 > len(say):
            bad.append(("베낌", "text", f"글 {len(say)}줄 중 {same}줄이 examples/{name} 과 같습니다. 컨셉에 맞춰 새로 쓰세요."))
        spec = lambda X: {(u, s["hp"], s.get("damage")) for _w, u, s, _n in X.specs()} | {(g["id"], g["price"]) for r in X.goods.values() for g in r}
        if len(spec(D) & spec(E)) * 2 > len(spec(D)):
            bad.append(("베낌", "goods, people", f"유닛 수치와 값 {len(spec(D))}가지 중 {len(spec(D) & spec(E))}가지가 examples/{name} 과 같습니다. 새로 정하세요."))
        flow = lambda X: [sorted(g["kind"] for g in r) for r in X.goods.values()] + [[(e["kind"]) for e in X.events], X.timeout, bool(X.shelter), X.C, X.T]
        if flow(D) == flow(E):
            D.notes.append(("짜임", f"상점 구성, 사건의 차례, 인원, 끝맺음이 모두 examples/{name} 과 같습니다. 다른 고민이 생기게 하나쯤 바꿔 보세요."))
    return bad
