"""설계 파일의 형식과, 맵을 짓지 않고도 잴 수 있는 조건.

    python3 design.py            # NOTES.md 에 넣는 형식 표를 낸다

문제는 하나에서 멈추지 않고 모두 모아 (종류, 설계의 칸, 까닭) 으로 돌려준다.
"""
from __future__ import annotations

import copy
import difflib
import json
import math
import os
import sys

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))       # 공용 표 unit_facts.py

LABS = {0: "Terran Engineering Bay", 7: "Terran Engineering Bay",      # 업그레이드마다 연구하는 건물
        1: "Terran Armory", 2: "Terran Armory", 8: "Terran Armory", 9: "Terran Armory",
        3: "Zerg Evolution Chamber", 10: "Zerg Evolution Chamber", 11: "Zerg Evolution Chamber",
        4: "Zerg Spire", 12: "Zerg Spire", 5: "Protoss Forge", 13: "Protoss Forge",
        6: "Protoss Cybernetics Core", 14: "Protoss Cybernetics Core"}
POWERED = ("Protoss Forge", "Protoss Cybernetics Core")     # 파일런이 있어야 돌아간다
UPGRADES = {0: "Terran Infantry Armor", 1: "Terran Vehicle Plating", 2: "Terran Ship Plating", 3: "Zerg Carapace", 4: "Zerg Flyer Carapace",
            5: "Protoss Armor", 6: "Protoss Plating", 7: "Terran Infantry Weapons", 8: "Terran Vehicle Weapons", 9: "Terran Ship Weapons",
            10: "Zerg Melee Attacks", 11: "Zerg Missile Attacks", 12: "Zerg Flyer Attacks", 13: "Protoss Ground Weapons", 14: "Protoss Air Weapons"}
UNLOCKS = {**dict.fromkeys((0, 1, 2, 7, 8, 9), "Terran Science Facility"), **dict.fromkeys((3, 4, 10, 11, 12), "Zerg Hive"),
           5: "Protoss Templar Archives", 13: "Protoss Templar Archives", 6: "Protoss Fleet Beacon", 14: "Protoss Fleet Beacon"}     # 2, 3단계로 올릴 때 있어야 하는 건물

# 연구하지 않아도 쓰는 기술 {유닛: 기술}. "사용 불가" 로 막으면 이 유닛도 못 쓴다.
# OpenBW 의 unit_can_use_tech 에서 옮겼고 게임에서 확인하지는 않았다.
OWN_TECH = {10: [0], 20: [0], 19: [3], 23: [5], 25: [5], 9: [6, 7], 22: [2, 6, 7], 28: [8], 29: [8],
            102: [8], 34: [34], 103: [11], 52: [11, 14, 15, 16], 53: [11], 54: [11], 45: [12, 13, 17, 18],
            49: [12, 13, 17, 18], 46: [14, 15, 16], 51: [16, 17, 19], 104: [16], 79: [19, 20],
            87: [19, 20], 86: [21, 22], 98: [25]}
MINES, VULTURE = 3, 2
SIEGED = {5: 30, 23: 25}     # 시즈 모드로 바꾸면 다른 유닛 번호가 된다. 능력치와 이름을 따로 넣어 줘야 한다
SIEGE_TIMES = 2              # 시즈 모드의 피해는 탱크 모드의 몇 배인가 (게임 기본값 30 -> 70 에 가깝다)

# 일꾼이 지을 수 있는 건물과 먼저 있어야 하는 건물 (게임의 규칙). 가스 건물과 애드온은 지을 자리가 없어 뺐다.
# 성큰과 스포어는 크립 콜로니를 짓고 바꾼다
WORKERS = ("Protoss Probe", "Terran SCV", "Zerg Drone")
COLONY, MORPHS = "Zerg Creep Colony", ("Zerg Sunken Colony", "Zerg Spore Colony")
BUILDS = {name: (tuple(first), worker) for worker, rows in zip(WORKERS, (
    {"Protoss Pylon": [], "Protoss Nexus": [], "Protoss Gateway": ["Protoss Nexus"], "Protoss Forge": ["Protoss Nexus"], "Protoss Photon Cannon": ["Protoss Forge"],
     "Protoss Shield Battery": ["Protoss Gateway"], "Protoss Cybernetics Core": ["Protoss Gateway"], "Protoss Robotics Facility": ["Protoss Cybernetics Core"],
     "Protoss Stargate": ["Protoss Cybernetics Core"], "Protoss Citadel of Adun": ["Protoss Cybernetics Core"], "Protoss Observatory": ["Protoss Robotics Facility"],
     "Protoss Robotics Support Bay": ["Protoss Robotics Facility"], "Protoss Fleet Beacon": ["Protoss Stargate"], "Protoss Templar Archives": ["Protoss Citadel of Adun"],
     "Protoss Arbiter Tribunal": ["Protoss Templar Archives", "Protoss Stargate"]},
    {"Terran Command Center": [], "Terran Supply Depot": [], "Terran Barracks": ["Terran Command Center"], "Terran Engineering Bay": ["Terran Command Center"],
     "Terran Missile Turret": ["Terran Engineering Bay"], "Terran Academy": ["Terran Barracks"], "Terran Bunker": ["Terran Barracks"], "Terran Factory": ["Terran Barracks"],
     "Terran Armory": ["Terran Factory"], "Terran Starport": ["Terran Factory"], "Terran Science Facility": ["Terran Starport"]},
    {"Zerg Hatchery": [], COLONY: [], "Zerg Evolution Chamber": ["Zerg Hatchery"], "Zerg Spawning Pool": ["Zerg Hatchery"], "Zerg Sunken Colony": ["Zerg Spawning Pool"],
     "Zerg Spore Colony": ["Zerg Evolution Chamber"], "Zerg Hydralisk Den": ["Zerg Spawning Pool"], "Zerg Spire": ["Zerg Lair"], "Zerg Queen's Nest": ["Zerg Lair"],
     "Zerg Ultralisk Cavern": ["Zerg Hive"], "Zerg Defiler Mound": ["Zerg Hive"], "Zerg Nydus Canal": ["Zerg Hive"]})) for name, first in rows.items()}
HATCHERIES = ("Zerg Hatchery", "Zerg Lair", "Zerg Hive")       # 크립을 깔고, 셋 가운데 하나가 있으면 해처리가 있는 것으로 친다
DEPOT = "Protoss Nexus"      # 안 적었을 때 미네랄을 받는 건물. 어느 일꾼이든 어느 종족의 것이든 쓴다
# 플레이어마다 하나씩 쓰는 값. 이 맵에 나올 수 없는 건물의 죽음 수에 적는다.
SLOTS = {
    "on": "Terran Machine Shop", "bye": "Terran Comsat Station", "act": "Terran Nuclear Silo",
    "type": "Terran Control Tower", "clock": "Terran Covert Ops", "steps": "Terran Physics Lab",
    "roll": "Norad II (Crashed)", "tier": "Terran Academy", "owed": "Terran Starport",
    "aim": "Terran Factory", "think": "Terran Barracks", "won": "Terran Refinery",
    "end": "Terran Command Center",
    "beat": "Zerg Greater Spire",             # 이번 바퀴에 유닛이 나온다 (간격이 때나 단계마다 다를 때)
    "want": "Zerg Creep Colony",              # 컴퓨터가 사려고 모으는 영웅
    "hush": "Zerg Spore Colony",              # 시민이 모자란다는 글을 다시 띄울 때까지
    "cash": "Zerg Sunken Colony",             # 킬로 돈을 받은 횟수
    "wage": "Zerg Extractor",                 # 시간마다 받는 돈의 시계
    "sold1": "Infested Command Center", "sold2": "Mature Crysalis",             # 상점 물건을 산 횟수
    "sold3": "Unused Zerg Building 1", "sold4": "Ruins (Unused)",        # Unused Zerg Building 2 는 CLI 가 sold3 의 칸(145번)으로 저장한다
    "spare": "Unused Protoss Building 2",     # 컴퓨터가 시민을 더 받을 차례
    "lead": "Ion Cannon",                     # 앞장 유닛을 따라가라는 명령을 다시 내릴 때까지
    "bar": "Unused Protoss Building 1",       # 시간이 다 됐는데 1등이 이미 떨어졌을 때 내려가는 문턱 (board 칸)
    "over": "Terran Supply Depot",            # 판 전체의 값이라 마지막 컴퓨터의 칸(board)에만 적는다
}
# 위의 칸이나 팀전의 칸이 설계에 나온 유닛과 겹치면 대신 쓰는 칸. 게임에 나오지 않는 것들이다
SPARES = ("Starbase (Unused)", "Repair Bay (Unused)", "Independent Command Center (Unused)", "Independent Starport (Unused)", "Independent Jump Gate (Unused)",
          "Khadarin Crystal Formation (Unused)", "Mining Platform (Unused)", "Cantina (Unused)", "Cave (Unused)", "Cave-in (Unused)", "Overmind Cocoon")
HUES = "\x02\x03\x04\x06\x07"        # 글에 쓰는 색: 기본, 노랑, 흰색, 빨강, 초록
# 연구해야 쓰는 기술 {유닛: 기술}. 무기 없이 마법으로 싸우는 영웅에게 연다 (OpenBW 의 unit_can_use_tech)
CASTS = {34: [24, 30], 67: [19, 20, 31], 45: [13, 17], 46: [15, 16], 9: [2], 63: [31]}
DETECTOR = {"unit": "Protoss Observer", "name": "감시 옵저버"}       # 숨는 유닛이 나올 수 있는 판에서 자리마다 하나씩 받는다
SIZES = (64, 96, 128, 192, 256)
KINDS = ("random", "one", "stages")         # 무엇이 나오나: 랜덤 한 종류, 모두 같은 한 종류, 킬로 바뀌는 단계
SIGHTS = ("hide", "center", "all")
DRIVES = ("beacon", "leader", "hand")       # 사람이 부대를 모는 법: 공격 비콘, 앞장 유닛을 끌기, 손으로만
SPELLS = {"matrix": 6, "irradiate": 7}      # 앞장 유닛이 베슬일 때 쓰는 기술. 배운 맵도 하나씩 열어 둔다
CASTERS = (9, 22)                           # 그 기술을 쓰는 유닛: 사이언스 베슬, 마젤란
SELLS = ("chooser", "heal", "troops")       # 상점 비콘이 파는 것
# 설계가 정한 인원이 모두 때를 보며 할 때, 사람 하나가 컴퓨터 하나보다 몇 배 자주 이기는지의 폭
LEVELS = {"쉬움": (3, math.inf), "보통": (1.2, 30), "어려움": (.4, 3), "아주 어려움": (.05, 1.2)}
RIVALS = "사람끼리"           # 컴퓨터가 없는 판의 난이도. 견줄 컴퓨터가 없어 길이와 고를 것만 본다
STEPS = 80                   # 킬로 받는 시민의 가장 많은 횟수 (횟수마다 트리거가 하나다)
WAGES = 200                  # 킬로 받는 돈의 가장 많은 횟수
SALES = 20                   # 값이 오르는 물건은 이만큼 산 뒤로 값이 그대로다

def board(design: dict) -> str:
    """판 전체의 값을 적는 자리. 마지막 컴퓨터다. 컴퓨터가 없는 판은 여기에 안 적고 스위치를 쓴다. 게임은 P9~P12 의 Set Deaths 를 무시하고 읽으면 늘 0 이라 거기에는 못 적는다."""
    return f"Player {design['players']['humans'] + design['players']['computers']}"


# --- 형식 --------------------------------------------------------------------
# (칸, 꼴, 가장 작은 값, 가장 큰 값, 단위, 뜻). 칸의 [] 는 목록의 한 줄, * 는 마음대로 짓는 이름이다.
# 꼴 끝의 ? 는 빼도 되는 칸이다. 글과 목록은 값 대신 길이를 잰다.
FORMAT = [
    ("options", "칸?", 0, 0, "", "켤 선택 항목. 빼면 뼈대 그대로다. 칸은 \"선택 항목\" 절의 표에 있다"),
    ("concept", "글", 10, 200, "자", "플레이어가 처한 상황 한 문장. 맵에는 안 나온다"),
    ("dilemmas", "목록", 2, 4, "개", "계속 하게 되는 고민"),
    ("dilemmas[]", "글", 10, 300, "자", "무엇을 두고 고르며 결과가 언제 돌아오는지"),
    ("play", "칸", 0, 0, "", "얼마나 어렵고 긴 판인가. 모의가 이 폭에 드는지 본다"),
    ("play.level", "글", 1, 10, "", "`쉬움` `보통` `어려움` `아주 어려움`. 잘하는 사람 하나가 컴퓨터 하나보다 이기는 횟수가 차례로 3배 이상, 1.2~30배, 0.4~3배, 0.05~1.2배. 컴퓨터가 없으면 `사람끼리`"),
    ("play.people", "정수", 1, 8, "명", "난이도와 길이를 맞출 사람 수. 이보다 적게 들어와도 아무것도 보태거나 빼지 않는다"),
    ("play.minutes", "수 2개", 3, 90, "분", "그 인원이 하는 한 판의 [가장 짧게, 가장 길게]"),
    ("players", "칸", 0, 0, "", "자리. 둘을 더한 것이 방의 수다. 여덟 자리를 다 쓰는 것이 기본이다"),
    ("players.humans", "정수", 1, 8, "명", "사람 자리. `rooms` 의 앞쪽을 쓴다"),
    ("players.computers", "정수", 0, 7, "명", "컴퓨터. `rooms` 의 뒤쪽을 쓴다. 하나는 두는 것이 기본이다. 0 이면 사람끼리만 하는 판이라 혼자서는 싸울 상대가 없다"),
    ("players.why", "글?", 5, 200, "자", "여덟 자리를 다 안 쓰면 꼭. 사용자가 바랐거나 컨셉에 꼭 필요한 까닭"),
    ("map", "칸", 0, 0, "", "구도와 지형. 좌표는 모두 타일이고 왼쪽 위가 0, 0 이다"),
    ("map.size", "수 2개", 64, 256, "타일", "[폭, 높이]. 64, 96, 128, 192, 256 만 된다"),
    ("map.tileset", "정수", 0, 7, "번호", "타일셋. 2 는 쓸 수 없다"),
    ("map.base", "글", 1, 40, "", "못 걷는 바탕 지형 이름"),
    ("map.floor", "글", 1, 40, "", "비콘 자리와 업그레이드 마당의 바닥. 건물이 되는 지형"),
    ("map.layers", "목록", 1, 8, "개", "까는 차례. 첫 지형이 모든 땅에 먼저 깔린다"),
    ("map.layers[]", "글", 1, 40, "", "지형 이름"),
    ("map.field", "수 4개", 0, 256, "타일", "싸움터를 감싸는 네모 [왼쪽, 위, 폭, 높이]"),
    ("map.center", "수 3개", 0, 256, "타일", "가운데 [x, y, 크기]. 특별 영웅이 나오는 곳"),
    ("map.rooms", "목록", 3, 8, "개", "방마다 유닛이 나오는 자리. 지키는 건물(`units.core`)도 여기 선다"),
    ("map.rooms[]", "수 2개", 0, 256, "타일", "[x, y]"),
    ("map.booths", "칸", 0, 0, "", "비콘 자리의 가운데"),
    ("map.booths.attack", "수 2개?", 0, 256, "타일", "공격할 곳을 고르는 비콘들. `rules.drive` 가 `beacon` 이면 꼭. 20x19칸을 쓴다"),
    ("map.booths.hero", "수 2개?", 0, 256, "타일", "시민이 나오고 영웅을 뽑거나 사는 곳. 비콘 하나면 15x8칸, 둘이면 17x8칸, 더 많으면 26x22칸"),
    ("map.booths.shop", "수 2개?", 0, 256, "타일", "유닛 바꾸기와 상점. 비콘 둘까지 17x8칸, 넷까지 17x14칸, 여섯까지 17x20칸"),
    ("map.yard", "수 4개?", 0, 256, "타일", "업그레이드 마당 [왼쪽, 위, 폭, 높이]. 건물 하나에 5x4칸. `rules.upgrade` 를 켜면 꼭. 싸우는 땅과 떨어진 곳에 둔다"),
    ("map.yard_why", "글?", 5, 200, "자", "`yard` 를 빼고 업그레이드 건물을 저마다 제 방에 놓을 때 꼭. 싸우는 땅에 있어야 하는 까닭"),
    ("map.sight", "글?", 1, 10, "", "빼면 `center` 로 가운데가 늘 보인다. `hide` 가운데도 가린다, `all` 다 보인다. 비콘 자리는 늘 보인다"),
    ("map.sight_why", "글?", 5, 200, "자", "`all` 일 때 꼭. 다 보여야 하는 까닭"),
    ("map.open_why", "글?", 5, 200, "자", "싸움터를 탁 트인 벌판으로 둘 때 꼭. 땅이 80% 를 넘거나 한 지형이 72% 를 넘어도 된다"),
    ("map.decor", "수?", 0, 1, "", "장식의 밀도. 빼면 0.25, 0 이면 없음"),
    ("map.ground", "목록", 1, 80, "개", "지형을 그리는 차례. 뒤에 적은 것이 앞의 것을 덮는다"),
    ("map.ground[]", "칸", 0, 0, "", "도형 하나"),
    ("map.ground[].shape", "글", 1, 10, "", "`ellipse`, `box`, `path`, `ring` 가운데 하나"),
    ("map.ground[].terrain", "글/null", 1, 40, "", "지형 이름. `null` 이면 도려내 바탕을 드러낸다"),
    ("map.ground[].each", "글?", 4, 4, "", "`room` 이면 방마다 한 번씩, 방에서 가운데로 가는 방향에 맞춰 그린다"),
    ("map.ground[].at", "수 2개?", -99, 256, "타일", "가운데 (`path` 가 아닐 때)"),
    ("map.ground[].size", "수 2개?", .5, 256, "타일", "`ellipse`, `ring` 은 [가로, 세로] 반지름, `box` 는 [폭, 높이]"),
    ("map.ground[].points", "목록?", 2, 20, "개", "`path` 가 지나는 점"),
    ("map.ground[].points[]", "수 2개", -99, 256, "타일", "[x, y]. `each` 면 [방 0 ~ 가운데 1, 옆으로 벗어난 칸]"),
    ("map.ground[].width", "수?", 1, 60, "타일", "`path`, `ring` 의 폭"),
    ("map.ground[].rough", "수?", 0, 3, "타일", "가장자리를 구불구불하게 하는 정도. 빼면 0"),
    ("rules", "칸", 0, 0, "", "규칙. 빼도 되는 칸은 적어야 켜진다. 적지 않은 것은 만들 때 한 줄씩 알려 준다"),
    ("rules.goal", "정수?", 100, 20000, "킬", "먼저 채우면 이기는 킬. 빼면 킬로는 안 이긴다"),
    ("rules.minutes", "정수?", 3, 90, "분", "게임 시계로 이만큼 지나면 킬이 가장 많은 사람이 이긴다. 시계의 1분은 실제 40초쯤이다"),
    ("rules.spawn", "칸", 0, 0, "", "기본 유닛"),
    ("rules.spawn.kind", "글", 1, 10, "", "`random` 사람마다 랜덤 한 종류, `one` 모두 같은 한 종류, `stages` 킬이 쌓이면 다음 단계 (`units.lines`)"),
    ("rules.spawn.seconds", "수", .5, 12, "초", "끝없이 나오는 간격 (게임 속도 Fastest)"),
    ("rules.spawn.phases", "목록?", 1, 5, "개", "시간이 지나면 간격이 달라진다"),
    ("rules.spawn.phases[]", "칸", 0, 0, "", "이때부터"),
    ("rules.spawn.phases[].after", "수", .5, 80, "분", "실제 시간"),
    ("rules.spawn.phases[].times", "수", .2, 4, "배", "`seconds` 에 곱하는 값. 0.5 면 두 배로 자주 나온다"),
    ("rules.spawn.lines", "글?", 1, 10, "", "계열이 둘 이상일 때 꼭. `random` 사람마다 랜덤, `seat` 자리 번호대로"),
    ("rules.drive", "글?", 1, 10, "", "사람이 부대를 모는 법. `beacon` 시민을 공격 비콘에 올린다(빼면 이것), `leader` 한 유닛을 끌면 부대가 어택땅으로 따라온다(진화 블러드는 베슬), `hand` 손으로만"),
    ("rules.reset", "칸?", 0, 0, "", "유닛(이나 계열) 바꾸기 비콘"),
    ("rules.reset.price", "정수", 0, 5000, "미네랄", "0 이면 공짜"),
    ("rules.reset.keep", "참거짓", 0, 0, "", "`true` 면 있던 기본 유닛이 남는다"),
    ("rules.tickets", "칸?", 0, 0, "", "킬로 받는 시민. 영웅을 뽑거나 살 때 꼭"),
    ("rules.tickets.every", "정수", 10, 500, "킬", "시민 하나를 받는 간격"),
    ("rules.tickets.bonus_every", "정수?", 20, 5000, "킬", "더 받는 간격. `every` 의 배수"),
    ("rules.tickets.bonus", "정수?", 0, 5, "명", "그때 더 받는 수"),
    ("rules.shop", "목록?", 1, 4, "개", "미네랄로 사는 비콘"),
    ("rules.shop[]", "칸", 0, 0, "", "물건 하나"),
    ("rules.shop[].sells", "글", 1, 10, "", "`chooser` 시민, `heal` 내 유닛 모두 회복, `troops` 지금 나오는 유닛을 한꺼번에"),
    ("rules.shop[].count", "정수?", 1, 20, "", "시민이나 유닛의 수. `heal` 에는 안 적는다"),
    ("rules.shop[].price", "정수", 10, 5000, "미네랄", "값"),
    ("rules.shop[].step", "정수?", 0, 1000, "미네랄", "살 때마다 오르는 값. 빼면 그대로"),
    ("rules.shop[].pad", "글", 1, 40, "자", "비콘을 눌렀을 때의 이름. 들어갈 값: `{price}`. 값이 오르면 첫 값이 들어가니 \"{price}부터\" 처럼 적는다"),
    ("rules.shop[].done", "글", 1, 60, "자", "샀을 때. 값이 오르면 다음 값 `{next}` 를 꼭 알린다"),
    ("rules.income", "칸?", 0, 0, "", "일꾼 말고 미네랄이 들어오는 길"),
    ("rules.income.kills", "칸?", 0, 0, "", "킬을 할 때마다"),
    ("rules.income.kills.every", "정수", 5, 500, "킬", "간격"),
    ("rules.income.kills.ore", "정수", 1, 5000, "미네랄", "받는 양"),
    ("rules.income.time", "칸?", 0, 0, "", "시간이 갈 때마다"),
    ("rules.income.time.every", "정수", 2, 300, "초", "간격"),
    ("rules.income.time.ore", "정수", 1, 5000, "미네랄", "받는 양"),
    ("rules.merge", "글?", 1, 10, "", "조합식이 있으면 꼭. `auto` 모이면 저절로, `beacon` 시민을 조합 비콘에 올려야"),
    ("rules.draw", "칸?", 0, 0, "", "영웅 뽑기"),
    ("rules.draw.weights", "목록", 1, 4, "개", "등급마다 확률. 1등급부터, 합이 16"),
    ("rules.draw.weights[]", "정수", 1, 16, "/16", "16분의 몇"),
    ("rules.upgrade", "칸?", 0, 0, "", "공격·방어 업그레이드. 빼면 업그레이드가 없는 판이다"),
    ("rules.upgrade.start", "정수?", 0, 254, "단계", "시작 단계. 빼면 0"),
    ("rules.upgrade.max", "정수?", 1, 255, "단계", "가장 높은 단계. 빼면 255"),
    ("rules.upgrade.seconds", "수?", 0, 600, "초", "한 단계를 올리는 시간. 빼면 1초"),
    ("rules.upgrade.why", "글?", 5, 200, "자", "`start` 가 0, `max` 가 255, `seconds` 가 1 이하가 아니면 꼭. 사용자가 한 말이나 그래야 놀이가 되는 까닭"),
    ("rules.upgrade.kinds", "목록?", 1, 2, "개", "`attack` 공격, `armor` 방어 가운데 여는 것. 빼면 둘 다"),
    ("rules.upgrade.kinds[]", "글", 5, 6, "자", ""),
    ("rules.upgrade.each", "이름표?", 1, 15, "개", "업그레이드마다 다르게 할 때. 이름은 `Terran Infantry Weapons` 처럼 게임의 영어 이름이다. 적은 값만 달라진다"),
    ("rules.upgrade.each.*", "칸", 0, 0, "", "업그레이드 하나"),
    ("rules.upgrade.each.*.off", "참거짓?", 0, 0, "", "`true` 면 이 업그레이드는 안 연다"),
    ("rules.upgrade.each.*.start", "정수?", 0, 254, "단계", ""),
    ("rules.upgrade.each.*.max", "정수?", 1, 255, "단계", ""),
    ("rules.upgrade.each.*.seconds", "수?", 0, 600, "초", ""),
    ("rules.upgrade.each.*.ore", "정수?", 10, 20000, "미네랄", ""),
    ("rules.upgrade.each.*.step", "정수?", 0, 500, "미네랄", ""),
    ("rules.boosts", "글?", 3, 4, "", "속도, 사거리, 마나 업그레이드. `done` 처음부터 되어 있다(빼면 이것), `off` 없다"),
    ("rules.upgrade.ore", "정수", 10, 20000, "미네랄", "첫 단계의 값. `step` x `start` 이상"),
    ("rules.upgrade.step", "정수", 0, 500, "미네랄", "단계마다 오르는 값"),
    ("rules.upgrade.armor", "칸?", 0, 0, "", "방어 업그레이드의 값을 따로 정할 때"),
    ("rules.upgrade.armor.ore", "정수", 10, 2000, "미네랄", "첫 단계의 값"),
    ("rules.upgrade.armor.step", "정수", 0, 500, "미네랄", "단계마다 오르는 값"),
    ("rules.fair", "글?", 1, 10, "", "유닛이나 계열이 여럿일 때 꼭. `even` 서로 힘이 비슷해야 한다, `wild` 대박과 꽝이 있다"),
    ("rules.computer", "칸?", 0, 0, "", "컴퓨터의 성격. `players.computers` 가 0 이면 빼고, 아니면 꼭"),
    ("rules.computer.think", "정수", 10, 180, "초", "갈 곳을 다시 고르는 간격"),
    ("rules.computer.rush", "정수", 0, 16, "/16", "남의 방으로 쳐들어가는 몫. 나머지는 가운데로 간다"),
    ("rules.computer.guard", "정수", 0, 30, "기", "제 방에 적이 이만큼 들어오면 돌아와 지킨다. 0 이면 안 지킨다"),
    ("rules.computer.tickets", "정수?", 0, 5, "명", "컴퓨터가 시민을 받을 때마다 더 받는 수. 난이도를 올리는 칸이다. 사람 수와는 상관없다"),
    ("rules.computer.each", "목록?", 1, 7, "개", "컴퓨터마다 성격이 다를 때. 자리 차례로 적고, 모자라면 앞에서부터 되풀이한다"),
    ("rules.computer.each[]", "칸", 0, 0, "", "컴퓨터 하나. 적은 값만 달라진다"),
    ("rules.computer.each[].think", "정수?", 10, 180, "초", ""),
    ("rules.computer.each[].rush", "정수?", 0, 16, "/16", ""),
    ("rules.computer.each[].guard", "정수?", 0, 30, "기", ""),
    ("rules.computer.each[].tickets", "정수?", 0, 5, "명", ""),
    ("rules.times", "칸?", 0, 0, "", "글과 시작의 때. 빼면 첫 유닛 6초, 도움말 45초마다, 탈락 뒤 25초에 나감"),
    ("rules.times.first", "정수?", 3, 60, "초", "첫 유닛이 정해지는 때"),
    ("rules.times.tips", "정수?", 15, 300, "초", "도움말 간격"),
    ("rules.times.leave", "정수?", 5, 120, "초", "탈락한 뒤 나갈 때까지"),
    ("units", "칸", 0, 0, "", "명단. 유닛 이름은 `splash-cli unit types` 의 영어 이름"),
    ("units.portrait", "글", 1, 40, "", "브리핑 얼굴로 쓸 영웅이나 기본 유닛의 역할 이름"),
    ("units.squads", "이름표", 1, 12, "종", "기본 유닛. 역할 이름은 마음대로 짓는다"),
    ("units.squads.*", "칸", 0, 0, "", "기본 유닛 하나"),
    ("units.squads.*.unit", "글", 1, 60, "", "유닛"),
    ("units.squads.*.name", "글?", 1, 20, "자", "화면에 보일 이름. 빼면 `text.unit_names` 에서 찾는다"),
    ("units.squads.*.count", "정수?", 1, 12, "기", "한 번에 나오는 수. 빼면 1. `stages` 면 단계에 적는다"),
    ("units.squads.*.hp", "정수", 30, 1000, "체력", "`simulate.py --balance` 가 고른 값을 찾아 준다"),
    ("units.squads.*.armor", "정수", 0, 20, "방어", "업그레이드의 `start` 단계만큼 여기에 더해진다"),
    ("units.squads.*.damage", "정수", 1, 200, "피해", "한 번 때리는 피해"),
    ("units.squads.*.bonus", "정수?", 0, 20, "피해", "업그레이드 한 단계에 오르는 피해. 빼면 1"),
    ("units.lines", "이름표?", 1, 8, "개", "`stages` 의 계열. 하나면 모두 같은 차례로 진화한다"),
    ("units.lines.*", "칸", 0, 0, "", "계열 하나"),
    ("units.lines.*.name", "글", 1, 20, "자", "화면에 보일 이름"),
    ("units.lines.*.steps", "목록", 2, 12, "단계", "약한 것부터"),
    ("units.lines.*.steps[]", "칸", 0, 0, "", "단계 하나"),
    ("units.lines.*.steps[].kills", "정수", 0, 20000, "킬", "이 킬부터. 첫 단계는 0"),
    ("units.lines.*.steps[].squad", "글", 1, 40, "", "나오는 기본 유닛의 역할"),
    ("units.lines.*.steps[].count", "정수", 1, 12, "기", "한 번에 나오는 수"),
    ("units.lines.*.steps[].seconds", "수?", .5, 12, "초", "이 단계의 간격. 빼면 `rules.spawn.seconds`"),
    ("units.heroes", "이름표", 0, 32, "명", "영웅. 역할 이름은 마음대로 짓는다"),
    ("units.heroes.*", "칸", 0, 0, "", "영웅 하나"),
    ("units.heroes.*.tier", "정수?", 1, 4, "등급", "뽑는 영웅은 꼭. 1 이 흔하다. `weights` 의 순서와 같다"),
    ("units.heroes.*.price", "정수?", 1, 9, "명", "적으면 시민을 이만큼 모아 비콘에 올려 고를 수 있다"),
    ("units.heroes.*.draw", "참거짓?", 0, 0, "", "`false` 면 뽑기에 안 나온다. 사거나, 조합하거나, 킬 보상으로만 얻는다"),
    ("units.heroes.*.unit", "글", 1, 60, "", "유닛"),
    ("units.heroes.*.name", "글?", 1, 20, "자", "화면에 보일 이름"),
    ("units.heroes.*.note", "글", 2, 60, "자", "무엇을 잘하는지. 뽑을 때 보인다"),
    ("units.heroes.*.energy", "참거짓?", 0, 0, "", "`true` 면 에너지를 계속 채운다"),
    ("units.heroes.*.hp", "정수", 100, 30000, "체력", ""),
    ("units.heroes.*.armor", "정수", 0, 60, "방어", ""),
    ("units.heroes.*.damage", "정수?", 1, 3000, "피해", "탱크는 시즈 모드에서 두 배가 된다. 때리는 무기가 없는 영웅은 빼고, 아니면 꼭"),
    ("units.heroes.*.bonus", "정수?", 0, 200, "피해", "업그레이드 한 단계에 오르는 피해. 빼면 1"),
    ("units.merges", "목록", 0, 12, "개", "조합식. 없으면 빈 목록"),
    ("units.merges[]", "칸", 0, 0, "", "조합 하나"),
    ("units.merges[].from", "이름표", 1, 4, "종", "재료 영웅의 역할과 수"),
    ("units.merges[].from.*", "정수", 1, 4, "명", "필요한 수"),
    ("units.merges[].to", "글", 1, 40, "", "나오는 영웅의 역할"),
    ("units.specials", "목록", 0, 24, "개", "킬이 차면 저절로 나오는 영웅"),
    ("units.specials[]", "칸", 0, 0, "", "특별 영웅 하나"),
    ("units.specials[].kills", "정수", 10, 20000, "킬", "나오는 때. `goal` 보다 작다"),
    ("units.specials[].hero", "글", 1, 40, "", "영웅의 역할"),
    ("units.specials[].at", "글", 1, 10, "", "`center` 가운데에 나와 데리러 간다, `home` 내 방에 나온다"),
    ("units.core", "칸?", 0, 0, "", "지키는 건물. 부서지면 탈락하고 혼자 남으면 이긴다. 빼면 아무도 탈락하지 않는다"),
    ("units.core.unit", "글", 1, 60, "", "건물. 떠오르는 것, 애드온, 가스 건물만 안 된다"),
    ("units.core.name", "글?", 1, 20, "자", "이름"),
    ("units.core.hp", "정수", 2000, 200000, "체력", ""),
    ("units.core.armor", "정수", 0, 255, "방어", "기본 유닛의 피해보다 높이면 영웅이 있어야 부서진다"),
    ("units.chooser", "칸", 0, 0, "", "비콘에 올리는 유닛"),
    ("units.chooser.unit", "글", 1, 60, "", "걷거나 나는 유닛. 저 혼자 돌아다니는 동물과 무기를 들고 나는 유닛은 안 된다"),
    ("units.chooser.name", "글?", 1, 20, "자", "이름"),
    ("units.leader", "칸?", 0, 0, "", "`rules.drive` 가 `leader` 면 꼭. 부대가 따라가는 유닛. 사람마다 하나, 다치지 않는다"),
    ("units.leader.unit", "글", 1, 60, "", "움직이는 유닛. 배운 맵은 `Terran Science Vessel`. 땅으로 걷는 것도 되고, 무기가 있으면 피해를 0 으로 둔다"),
    ("units.leader.name", "글?", 1, 20, "자", "이름"),
    ("units.leader.spell", "글?", 1, 10, "", "베슬(사이언스 베슬, 마젤란)일 때 쓰는 기술. `matrix` 방어막(빼면 이것), `irradiate` 이레디에이트, `none` 없음"),
    ("units.detector", "칸?", 0, 0, "", "숨는 유닛이 명단에 있을 때 자리마다 하나씩 받는 탐지 유닛. 부대와 함께 다니고 다치지 않는다. 빼면 옵저버"),
    ("units.detector.unit", "글", 1, 60, "", "움직이는 탐지 유닛"),
    ("units.detector.name", "글?", 1, 20, "자", "이름"),
    ("units.depot", "칸?", 0, 0, "", "방에 놓는 미네랄과 그것을 받는 건물 (사람 자리만). 일꾼 영웅이 있으면 꼭"),
    ("units.depot.unit", "글?", 1, 60, "", "미네랄을 받는 건물. 빼면 `Protoss Nexus`. 커맨드 센터, 해처리, 레어, 하이브도 된다"),
    ("units.depot.patches", "정수", 2, 8, "덩이", "미네랄 덩이의 수"),
    ("units.depot.ore", "정수", 500, 50000, "미네랄", "한 덩이의 양"),
    ("units.build", "목록", 0, 3, "개", "일꾼이 지을 수 있는 건물"),
    ("units.build[]", "칸", 0, 0, "", "건물 하나"),
    ("units.build[].unit", "글", 1, 60, "", "`Protoss Pylon`, `Protoss Photon Cannon`, `Terran Missile Turret`"),
    ("units.build[].name", "글", 1, 20, "자", "이름"),
    ("units.build[].ore", "정수", 10, 5000, "미네랄", "값"),
    ("units.build[].hp", "정수", 50, 30000, "체력", ""),
    ("units.build[].armor", "정수", 0, 60, "방어", ""),
    ("units.build[].damage", "정수?", 1, 3000, "피해", "쏘는 건물만"),
    ("units.build[].bonus", "정수?", 0, 200, "피해", "빼면 1. 0 을 권한다"),
    ("text", "칸", 0, 0, "", "화면에 보이는 모든 글. 칸마다의 뜻은 글 표를 본다"),
    ("text.ranks", "목록?", 1, 4, "개", "등급 이름. 낮은 것부터"),
    ("text.ranks[]", "글", 1, 10, "자", "등급 이름"),
    ("text.briefing", "목록", 3, 8, "개", "시작 전 안내"),
    ("text.briefing[]", "글", 5, 90, "자", "한 문장이나 두 문장"),
    ("text.tips", "목록", 3, 12, "개", "차례로 하나씩 나오는 도움말"),
    ("text.tips[]", "글", 5, 90, "자", "한두 문장"),
    ("text.building_names", "이름표?", 1, 20, "개", "넥서스와 업그레이드 건물의 이름. 무엇을 올리는지 적는다"),
    ("text.building_names.*", "글", 1, 30, "자", "그 건물의 이름"),
    ("text.unit_names", "이름표", 0, 60, "개", "`--unit` 으로 바꿀 때 쓸 이름"),
    ("text.unit_names.*", "글", 1, 20, "자", "그 유닛을 부르는 이름"),
]
# 글 칸: (쓰는 때, 꼭 들어가야 하는 값, 길이). 쓰는 때가 비면 늘 쓴다. 쓰는 때는 uses 의 이름이고, | 는 "하나라도" 다.
# 꼭 들어가야 하는 값 뒤의 ? 는 그 규칙을 켰을 때만이다
TEXT = {
    "title": ("", (), 40), "description": ("", ("goal?", "minutes?", "humans?"), 120), "people": ("", (), 12), "computers": ("bots", (), 12), "alone": ("rivals", (), 110),
    "board": ("", ("goal?",), 24),
    "objectives": ("", ("goal?", "minutes?", "core?", "every?", "recipes?", "stages?", "prices?", "leader?"), 700),
    "recipe": ("merges", ("parts", "to"), 40), "part": ("merges", ("name", "count"), 30),
    "line": ("stages", ("steps",), 40), "stage": ("stages", ("name", "kills"), 40), "price": ("priced", ("price", "names"), 60),
    "intro": ("", ("core?", "leader?"), 110), "new_squad": ("random|lines", ("name",), 60), "evolved": ("stages", ("name",), 80),
    "ticket": ("tickets", ("kills",), 80),
    "drawn": ("draw", ("rank", "name", "note"), 60), "special": ("specials", ("name",), 80), "merged": ("merges", ("name",), 60),
    "hired": ("priced", ("name",), 60), "few": ("priced", ("price",), 60),
    "out_me": ("core", ("core",), 110), "out_other": ("core", ("player",), 60),
    "won": ("goal", ("goal",), 60), "won_last": ("core|rivals", (), 60), "won_time": ("minutes", (), 60),
    "lost": ("goal|core", ("goal?",), 110), "lost_time": ("minutes", (), 110),
    "pad_attack": ("aims", (), 30), "pad_center": ("aims", (), 30), "pad_draw": ("draw", (), 30), "pad_hero": ("priced", (), 30),
    "pad_merge": ("beacon", (), 30), "pad_reset": ("reset", ("price?",), 30),
}
WHEN = {"stages": "`spawn.kind` 가 `stages`", "random|lines": "유닛이나 계열이 랜덤", "merges": "조합식이 있음", "priced": "값이 있는 영웅이 있음",
        "tickets": "`rules.tickets`", "draw": "`rules.draw`", "specials": "`units.specials`", 
        "core": "`units.core`", "goal": "`rules.goal`", "minutes": "`rules.minutes`", "goal|core": "`rules.goal` 이나 `units.core`",
        "aims": "`rules.drive` 가 `beacon`(빼도 같다)", "beacon": "`rules.merge` 가 `beacon`", "bots": "컴퓨터가 있음", "rivals": "컴퓨터가 없음",
        "core|rivals": "`units.core` 가 있거나 컴퓨터가 없음", "reset": "`rules.reset`"}
FORMAT += [(f"text.{slot}", "글" + ("?" if when else ""), 1, size, "자",
            (f"{WHEN[when]}일 때 꼭. " if when else "")
            + ("들어갈 값: " + " ".join(f"`{{{v}}}`" for v in must) + (" (? 는 그 규칙을 켰을 때)" if "?" in "".join(must) else "") if must else ""))
           for slot, (when, must, size) in TEXT.items()]
FORMAT += [("effects", "이름표?", 1, 20, "개", "순간마다 낼 소리. 이름은 글 칸의 이름이다 (`drawn`, `special`, `merged`, `evolved`, `won` 따위)"),
           ("effects.*", "글", 5, 80, "자", "스타에 원래 있는 소리의 경로. 보기: `sound\\Misc\\TPwrDown.wav`. 배운 맵의 소리는 옮기지 않는다")]


def table() -> dict[str, dict]:
    """설치본에서 읽은 유닛의 표 {이름: 값}. scripts/unit_facts.py 의 것이다."""
    import unit_facts
    return unit_facts.table()


def depot_of(units: dict) -> str:
    return units.get("depot", {}).get("unit", DEPOT)


def labs_for(unit: str, units: dict) -> list[str]:
    """이 건물을 지으려면 미리 있어야 하는데 일꾼이 받는 것만으로는 없는 건물."""
    have = {depot_of(units)} if "depot" in units else set()
    have |= set(HATCHERIES[:HATCHERIES.index(next(iter(have)))]) if have & set(HATCHERIES) else set()     # 하이브는 레어와 해처리를 겸한다
    return [n for n in BUILDS.get(unit, ((),))[0] if n not in have]


def hidden(name: str) -> bool:
    """늘 숨어 있거나 숨는 기술을 원래 가진 유닛인지."""
    row = table().get(name)
    return bool(row) and (row["permanent_cloak"] or bool(row["cloakable"] and row["id"] in OWN_TECH) or "Dark Templar" in name)


def modern(design):
    """옛 칸 이름(units.vessel, rules.drive 의 vessel, 글의 {vessel})으로 적은 설계를 지금 이름으로 바꾼다. 고칠 것이 없으면 받은 것을 그대로 준다."""
    def words(node):
        if isinstance(node, str):
            return node.replace("{vessel}", "{leader}")
        if isinstance(node, dict):
            return {k: words(v) for k, v in node.items()}
        return [words(v) for v in node] if isinstance(node, list) else node
    if not isinstance(design, dict) or not all(isinstance(design.get(k, {}), dict) for k in ("rules", "units")):
        return design                       # 꼴이 틀린 것은 check_format 이 알린다
    rules, units = design.get("rules", {}), design.get("units", {})
    if rules.get("drive") != "vessel" and "vessel" not in units:
        return design
    design = words(design)
    if rules.get("drive") == "vessel":
        design["rules"]["drive"] = "leader"
    if "vessel" in units and "leader" not in units:
        design["units"] = {("leader" if k == "vessel" else k): v for k, v in design["units"].items()}
    return design


def dodge(design: dict, more=()) -> dict[str, str]:
    """숫자를 적는 칸 가운데 이 설계에 나오는 유닛과 겹치는 것과 대신 쓸 칸. 겹치는 것이 없으면 비어 있다."""
    import teams
    units = design["units"]
    used = {s["unit"] for s in named(units).values()} | {b["unit"] for b in units["build"]} | {n for b in units["build"] for n in labs_for(b["unit"], units)} | set(more)
    used |= {depot_of(units)} if "depot" in units else set()
    used |= {COLONY} if used & set(MORPHS) else set()
    cells = [*SLOTS.values(), *(teams.MORE.values() if teams.spec(design) else ())]
    free = [n for n in SPARES if n not in used]
    clash = [n for n in cells if n in used]
    if len(clash) > len(free):
        raise Refused([("유닛", "units", f"숫자를 적는 데 쓰는 건물과 {len(clash)}개가 겹치는데 대신 쓸 것이 {len(free)}개뿐입니다. 건물 종류를 줄이세요: {', '.join(clash)}")])
    return dict(zip(clash, free))


def uses(design: dict) -> dict:
    """이 설계가 켠 규칙. 칸이 있으면 켜진 것이다."""
    rules, units = design["rules"], design["units"]
    heroes, kind, drive = units["heroes"], rules["spawn"]["kind"], rules.get("drive", "beacon")
    lines = units.get("lines", {})
    on = {
        "random": kind == "random", "one": kind == "one", "stages": kind == "stages",
        "lines": kind == "stages" and len(lines) > 1 and rules["spawn"].get("lines") == "random",
        "goal": "goal" in rules, "minutes": "minutes" in rules, "core": "core" in units,
        "tickets": "tickets" in rules, "draw": "draw" in rules, "priced": any("price" in h for h in heroes.values()),
        "merges": bool(units["merges"]), "beacon": bool(units["merges"]) and rules.get("merge") == "beacon",
        "specials": bool(units["specials"]), "shop": bool(rules.get("shop")), "reset": "reset" in rules,
        "charge": rules.get("reset", {}).get("price", 0) > 0, "upgrade": "upgrade" in rules,
        "yard": "upgrade" in rules or any(labs_for(b["unit"], units) for b in units["build"]),       # 사람마다 받는 건물이 있는지
        "workers": any(h["unit"] in WORKERS for h in heroes.values()), "income": bool(rules.get("income")),
        "aims": drive == "beacon", "leader": drive in ("leader", "vessel"),
        "bots": design["players"]["computers"] > 0, "rivals": not design["players"]["computers"],
    }
    on["spend"] = on["shop"] or on["charge"] or on["upgrade"] or bool(units["build"])
    return on


def needed(when: str, on: dict) -> bool:
    return not when or any(on[w] for w in when.split("|"))


def must_have(slot: str, on: dict, values: tuple = None) -> list[str]:
    """이 글 칸에 꼭 들어가야 하는 값."""
    link = {"every": "tickets", "recipes": "merges", "stages": "stages", "prices": "priced", "humans": "rivals", "price": "charge"}
    return [v.rstrip("?") for v in (TEXT[slot][1] if values is None else values)
            if not v.endswith("?") or on[link.get(v[:-1], v[:-1])]]


def forms(design: dict) -> list[dict]:
    """나오는 꼴 모두. 죽음 수 type 에는 이 차례 + 1 이 적힌다. 단계가 있으면 (계열, 단계) 마다 하나다."""
    rules, units = design["rules"]["spawn"], design["units"]
    if rules["kind"] != "stages":
        return [{"squad": r, "count": s.get("count", 1), "seconds": rules["seconds"], "line": r, "step": 0, "kills": 0}
                for r, s in units["squads"].items()]
    return [{"seconds": rules["seconds"], **s, "line": name, "step": i}
            for name, line in units["lines"].items() for i, s in enumerate(line["steps"])]


def sight(design: dict) -> str:
    """처음부터 보이는 곳. 안 적으면 가운데가 늘 보인다."""
    return design["map"].get("sight", "center")


def minds(design: dict) -> list[dict]:
    """컴퓨터마다의 성격. 컴퓨터가 없으면 비어 있다."""
    if not design["players"]["computers"] or "computer" not in design["rules"]:
        return []
    base = {k: v for k, v in design["rules"]["computer"].items() if k != "each"}
    each = design["rules"]["computer"].get("each") or [{}]
    return [{**base, **each[i % len(each)]} for i in range(design["players"]["computers"])]


def top_kills(design: dict) -> int:
    """킬 보상을 주는 가장 많은 킬."""
    rules = design["rules"]
    return rules.get("goal") or rules.get("tickets", {}).get("every", 50) * STEPS


class Refused(ValueError):
    """설계가 최소 품질에 못 미친다. problems 는 (종류, 설계의 칸, 까닭) 의 목록이다."""

    def __init__(self, problems):
        self.problems = [("입력", "", problems)] if isinstance(problems, str) else list(problems)
        super().__init__(self.report())

    def report(self) -> str:
        out = [f"고칠 것 {len(self.problems)}개"]
        for kind in dict.fromkeys(k for k, *_ in self.problems):
            out.append(f"[{kind}]")
            out += [f"  - {path + ': ' if path else ''}{why}" for k, path, why in self.problems if k == kind]
        return "\n".join(out)


class Problems(list):
    """문제를 모은다. need 는 조건이 맞았는지를 돌려주어 뒤의 검사를 건너뛸지 정하게 한다."""

    def __init__(self, kind: str):
        super().__init__()
        self.kind = kind

    def need(self, ok, path: str, why: str) -> bool:
        if not ok and (self.kind, path, why) not in self:
            self.append((self.kind, path, why))
        return bool(ok)


def fail(path: str, why: str):
    raise Refused([("입력", path, why)])


def load_json(path: str) -> dict:
    """JSON 을 읽는다. 같은 칸이 두 번 있으면 마지막 값만 남는 것을 막는다."""
    def once(pairs):
        keys = [k for k, _ in pairs]
        twice = sorted({k for k in keys if keys.count(k) > 1})
        if twice:
            raise Refused([("형식", ", ".join(twice), f"{path} 에 같은 칸이 한 묶음 안에 두 번 있습니다 "
                            f"(함께 있는 칸: {', '.join(dict.fromkeys(keys))}). 하나만 남기세요")])
        return dict(pairs)
    with open(path, encoding="utf-8") as f:
        try:
            return json.load(f, object_pairs_hook=once)
        except json.JSONDecodeError as e:
            raise Refused([("형식", f"{path} {e.lineno}번째 줄", f"JSON 이 아닙니다: {e.msg}")]) from None


def with_options(design: dict, path: str | None) -> dict:
    """설계에 선택 항목만 담은 파일을 얹는다."""
    if not path:
        return design
    more = load_json(path)
    if not isinstance(more, dict) or set(more) != {"options"}:
        fail(path, "options 칸 하나만 있어야 합니다")
    return {**design, **more}


def check_format(design) -> Problems:
    """칸의 이름, 꼴, 폭을 잰다. 모르는 칸은 말없이 버리지 않는다."""
    import grades
    import teams
    p = Problems("형식")
    table = {row[0]: row for row in [*FORMAT, *teams.FORMAT, *grades.FORMAT]}
    children: dict[str, dict[str, str]] = {}
    for path in table:
        if not path.endswith("[]"):
            head, _, tail = path.rpartition(".")
            children.setdefault(head, {})[tail] = path

    def number(v, whole=False):
        return isinstance(v, int if whole else (int, float)) and not isinstance(v, bool)

    def walk(value, spec, shown):
        _, kind, low, high, unit, _ = table[spec]
        kind = kind.rstrip("?")
        span = f"{low}~{high}{unit}"
        if kind == "글/null":
            if value is None:
                return
            kind = "글"
        if kind == "글":
            if p.need(isinstance(value, str) and value.strip(), shown, "비어 있지 않은 글이어야 합니다"):
                p.need(low <= len(value) <= high, shown, f"길이가 {len(value)}자입니다 ({span})")
        elif kind in ("정수", "수"):
            if p.need(number(value, kind == "정수"), shown, f"{kind}여야 합니다 (지금 {value!r})"):
                p.need(low <= value <= high, shown, f"{value} 는 폭을 벗어납니다 ({span})")
        elif kind == "참거짓":
            p.need(isinstance(value, bool), shown, "true 나 false 여야 합니다")
        elif kind.startswith("수 "):
            n = int(kind[2])
            if p.need(isinstance(value, list) and len(value) == n and all(map(number, value)), shown,
                      f"숫자 {n}개여야 합니다 (지금 {value!r})"):
                p.need(all(low <= v <= high for v in value), shown, f"{value} 는 폭을 벗어납니다 ({span})")
        elif kind == "목록":
            if p.need(isinstance(value, list), shown, "목록이어야 합니다"):
                p.need(low <= len(value) <= high, shown, f"{len(value)}개입니다 ({span})")
                for i, one in enumerate(value, 1):
                    walk(one, spec + "[]", f"{shown}[{i}]")
        elif p.need(isinstance(value, dict), shown, "{ } 로 묶은 칸이어야 합니다"):
            if kind == "이름표":
                p.need(low <= len(value) <= high, shown, f"{len(value)}개입니다 ({span})")
                for key, one in value.items():
                    walk(one, spec + ".*", f"{shown}.{key}")
            else:
                fields(value, spec, shown)

    def fields(value, spec, shown):
        want = children[spec]
        dot = shown + "." if shown else ""
        for key in value:
            if key not in want:
                near = difflib.get_close_matches(key, want, 1)
                p.need(False, dot + key, "모르는 칸입니다. " + (f"{near[0]} 을 잘못 적은 것인가요? " if near else "")
                       + "쓸 수 있는 칸: " + ", ".join(want))
        for key, path in want.items():
            if key in value:
                walk(value[key], path, dot + key)
            else:
                p.need(table[path][1].endswith("?"), dot + key, f"꼭 있어야 하는 칸입니다. {table[path][5]}")

    if p.need(isinstance(design, dict), "", "설계는 { } 로 묶은 JSON 이어야 합니다"):
        fields(design, "", "")
    return p


# --- 명단 ---------------------------------------------------------------------

def fighters(units: dict) -> dict:
    return {**units["squads"], **units["heroes"]}


def named(units: dict) -> dict:
    """이름과 능력치를 새로 붙이는 유닛 모두."""
    return {**fighters(units), **{r: units[r] for r in ("core", "chooser", "leader", "detector") if r in units}}


def place_of(units: dict, role: str) -> str:
    """역할이 설계의 어느 칸인지."""
    return next((f"units.{g}.{role}" for g in ("squads", "heroes") if role in units[g]), f"units.{role}")


def drawable(units: dict, tier: int) -> list[str]:
    return [r for r, h in units["heroes"].items() if h.get("tier") == tier and h.get("draw", True)]


def guns_of(stats: dict, uid: int) -> tuple[int | None, int | None]:
    """지상 무기와 공중 무기 번호. 탱크와 골리앗은 포탑 쪽에, 캐리어와 리버는 탄 쪽에 달려 있다."""
    import unit_facts
    out, ammo = [], unit_facts.AMMO.get(stats[str(uid)]["name"])
    load = [table()[ammo]["id"]] if ammo else []
    for key in ("ground_weapon", "air_weapon"):
        found = None
        for n in (uid, stats[str(uid)]["subunit1"], *load):
            if found is None and str(n) in stats and stats[str(n)][key] < 130:
                found = stats[str(n)][key]
        out.append(found)
    return out[0], out[1]


def why_not(stats: dict, uid: int, part: str) -> str | None:
    """이 유닛을 이 자리(squads, heroes, core, chooser, leader, detector)에 못 쓰는 까닭. 게임이 막거나 놀이가 안 되는 것만 막는다."""
    import scmap
    import unit_facts
    row, (gun, flak) = stats[str(uid)], guns_of(stats, uid)
    name, building, flags = row["name"], bool(row["flags"] & 1), row["flags"]
    if name in scmap.CRASHING_UNITS or row["invincible"] or row["hp"] < 1 or row["staredit_group"] & 0x80 and not building:
        return "더미 유닛입니다"
    if part == "core":
        if not building or row["staredit_group"] & 0xC0:
            return "지킬 수 있는 건물이 아닙니다"
        return ("떠올라서 아무도 못 부수는 곳으로 날아갑니다" if flags & 0x20 else "다른 건물에 붙는 애드온입니다" if flags & 2 else
                "가스가 나오는 곳에만 섭니다" if flags & 0x2000 else None)
    limit = unit_facts.limits(name, "placed" if part in ("leader", "detector") else "create")
    if limit:
        return limit[0]
    if building or name.endswith("(Siege Mode)") or unit_facts.pace(name) == 0 or name in ("Zerg Larva", "Zerg Egg", "Zerg Cocoon", "Lurker Egg"):
        return "움직이지 못합니다"
    if name in ("Zerg Broodling", "Protoss Scarab", "Protoss Interceptor", "Spider Mine", "Vulture Spider Mine"):
        return "잠깐 있다 사라지거나 혼자 움직이지 못합니다"
    stray = any(w in name for w in unit_facts.STRAY)
    if part == "detector":
        return None if row["detector"] else "숨은 유닛을 못 봅니다. Protoss Observer, Zerg Overlord, Terran Science Vessel 같은 탐지 유닛을 쓰세요"
    if part == "leader":
        return "저 혼자 돌아다녀 부대가 딴 데로 갑니다" if stray else "때리면 죽어 없어집니다" if name in unit_facts.DIES else None
    if part == "chooser":
        return ("저 혼자 돌아다녀 비콘을 멋대로 밟습니다" if stray else
                "다치지 않는 유닛이라, 무기를 들고 날면 비콘 자리를 벗어나 싸움터에서 안 죽고 싸웁니다" if row["flyer"] and (gun, flak) != (None, None) else None)
    if (gun, flak) == (None, None) and (part == "squads" or stray):
        return "때리는 무기가 없어 이 유닛만 받은 사람은 킬을 못 합니다" if not stray else "싸우지 않고 저 혼자 돌아다닙니다"
    if name == "Zerg Lurker" and part == "squads":
        return "땅에 묻혀야 때리는데 부대는 명령을 받아 걷기만 해서 한 번도 못 때립니다. 영웅으로는 쓸 수 있습니다"
    return None


def resolve(units: dict, stats: dict, p: Problems) -> dict[str, int]:
    """역할마다 유닛 번호를 찾고, 놀이가 깨지는 유닛을 적는다."""
    by_name = {row["name"]: int(n) for n, row in stats.items()}
    ids, guns, flaks = {}, {}, {}
    for role, spec in named(units).items():
        name, at = spec["unit"], place_of(units, role)
        part = at.split(".")[1]
        if name not in by_name:
            near = difflib.get_close_matches(name, by_name, 3)
            p.need(False, at + ".unit", f"모르는 유닛입니다: {name}." + (f" 비슷한 이름: {', '.join(near)}" if near else ""))
            continue
        uid, (gun, flak) = by_name[name], guns_of(stats, by_name[name])
        why = why_not(stats, uid, part)
        p.need(not why, at + ".unit", f"{name} 은 쓸 수 없습니다. {why}")
        if uid in ids.values():
            other = next(r for r, i in ids.items() if i == uid)
            p.need(False, at + ".unit", f"{place_of(units, other)} 와 같은 유닛({name})입니다. 이름과 능력치가 "
                   "종류마다 하나라 나눌 수 없습니다")
        elif part in ("squads", "heroes"):
            for g in {gun, flak} - {None}:
                p.need(g not in guns, at + ".unit", f"{guns.get(g)} 와 같은 무기를 씁니다. 피해가 무기마다 하나라 "
                       "따로 정할 수 없습니다")
                guns.setdefault(g, at)
            flaks[role] = flak is not None
        ids[role] = uid
    for role in ("leader",):                # 앞장 유닛의 무기는 피해를 0 으로 둔다. 무기를 나눠 쓰는 유닛까지 못 때리게 된다
        for g in {*guns_of(stats, ids[role])} - {None} if role in ids else ():
            p.need(g not in guns, f"units.{role}.unit", f"{guns.get(g)} 와 같은 무기를 씁니다. 다치지 않는 유닛이라 피해를 0 으로 두는데, 무기마다 하나라 함께 0 이 됩니다. 다른 유닛을 쓰세요")
    for role, spec in fighters(units).items():
        if role in ids:
            armed = guns_of(stats, ids[role]) != (None, None)
            p.need(armed == ("damage" in spec), place_of(units, role) + ".damage", "한 번 때리는 피해를 적으세요" if armed else "때리는 무기가 없는 유닛이라 안 씁니다. 빼세요")
    if p:
        return ids
    fly = lambda r: stats[str(ids[r])]["flyer"]
    sky = "core" not in units and all(fly(r) for r in fighters(units))
    for r in fighters(units):
        p.need(sky or guns_of(stats, ids[r]) == (None, None) or guns_of(stats, ids[r])[0] is not None, place_of(units, r) + ".unit", "공중만 때리는 유닛은 모두 날아다니고 지키는 건물이 없는 판에서만 씁니다")
        p.need(not sky or flaks[r] or guns_of(stats, ids[r]) == (None, None), place_of(units, r) + ".unit", "모두 날아다니는 판인데 공중을 못 때립니다")
    flyers = [r for r in units["heroes"] if fly(r)]
    hit = [r for r in units["squads"] if flaks[r]]
    p.need(not flyers or 2 * len(hit) >= len(units["squads"]), "units.squads",
           f"공중 영웅({', '.join(flyers)})이 있으면 기본 유닛의 절반은 공중을 때릴 수 있어야 합니다 "
           f"(지금 {len(units['squads'])}종 가운데 {len(hit)}종)")
    # 공중 기본 유닛은 끝없이 나온다. 함께 나올 수 있는 다른 기본 유닛이 모두 때릴 수 있어야 한다
    for r in units["squads"]:
        blind = [o for o in units["squads"] if o != r and not flaks[o]] if fly(r) else []
        if blind and not units.get("lines"):
            p.need(False, f"units.squads.{r}.unit", f"공중 유닛인데 {', '.join(blind)} 이 공중을 못 때려 맞기만 합니다. 모두 공중을 때리는 유닛으로 짜세요")
    for name, line in units.get("lines", {}).items():
        # 뒤처진 사람도 앞선 사람의 공중 유닛을 때릴 수 있어야 한다
        for step in line["steps"]:
            r = step["squad"]
            if r in ids and fly(r):
                for other, row in units["lines"].items():
                    late = [s["squad"] for s in row["steps"] if s["squad"] in flaks]
                    first = next((n for n, s in enumerate(late) if flaks[s]), len(late))
                    p.need(first <= 1, f"units.lines.{name}.steps", f"{r} 은 공중인데 {other} 계열은 {first + 1}단계가 되어야 공중을 때립니다. "
                           "뒤처진 사람이 맞기만 하지 않게 1~2단계에서 공중을 때리는 유닛을 넣으세요")
    p.need(not (MINES in open_techs(units, ids) and VULTURE in ids.values()), "units",
           "레이너 벌처가 마인을 쓰려면 마인을 열어야 하는데, 그러면 계속 나오는 기본 벌처도 마인을 세 개씩 깔아 "
           "맵이 마인으로 찹니다. 둘 중 하나를 다른 유닛으로 바꾸세요")
    return ids


def open_techs(units: dict, ids: dict) -> list[int]:
    """명단의 유닛이 원래 쓰는 기술. 이것만 열고, 회색으로 뜨지 않게 연구된 것으로 둔다."""
    spell = SPELLS.get(units["leader"].get("spell", "matrix")) if "leader" in units and ids.get("leader") in CASTERS else None
    import unit_facts
    names = {v["id"]: n for n, v in table().items()}
    bare = [ids[r] for r in units["heroes"] if not (unit_facts.gun(names[ids[r]]) or unit_facts.gun(names[ids[r]], "air"))]
    burrow = [11] if any(names[ids[r]] == "Zerg Lurker" for r in units["heroes"]) else []
    return sorted({t for r in fighters(units) for t in OWN_TECH.get(ids[r], [])} | {t for n in bare for t in CASTS.get(n, [])} | {*burrow} | {spell} - {None})


def upgrades(units: dict, stats: dict, ids: dict) -> dict[int, list[str]]:
    """명단의 유닛이 받는 공격·방어 업그레이드와 받는 역할."""
    out: dict[int, list[str]] = {}
    for role, spec in fighters(units).items():
        gun, flak = guns_of(stats, ids[role])
        body = stats[str(ids[role])]
        turret = stats.get(str(body["subunit1"]), body)
        found = {body["armor_upgrade"]}
        if spec.get("bonus", 1):
            for key, g in (("ground_dmg_upgrade", gun), ("air_dmg_upgrade", flak)):
                if g is not None:
                    found.add(body[key] if body[key] in LABS else turret[key])
        for up in found & set(LABS):
            out.setdefault(up, []).append(role)
    return dict(sorted(out.items()))


def upgrade_rows(design: dict, stats: dict, ids: dict) -> dict[int, dict]:
    """여는 업그레이드마다 {start, max, seconds, ore, step}. 안 켰으면 비어 있다."""
    up = design["rules"].get("upgrade")
    if not up:
        return {}
    base = {"start": 0, "max": 255, "seconds": 1, **{k: up[k] for k in ("start", "max", "seconds", "ore", "step") if k in up}}
    kinds, each = up.get("kinds", ("attack", "armor")), up.get("each", {})
    return {n: {**base, **(up.get("armor", {}) if n < 7 else {}), **each.get(UPGRADES[n], {})} for n in upgrades(design["units"], stats, ids)      # 0~6 이 방어다
            if ("armor" if n < 7 else "attack") in kinds and not each.get(UPGRADES[n], {}).get("off")}


def bodies(units: dict, ids: dict) -> list[tuple[str, int, dict]]:
    """싸우는 유닛마다 (역할, 번호, 능력치). 시즈 모드는 따로 한 줄로 넣는다."""
    out = []
    for role, spec in fighters(units).items():
        out.append((role, ids[role], spec))
        if ids[role] in SIEGED:
            out.append((role, SIEGED[ids[role]], {**spec, "damage": spec["damage"] * SIEGE_TIMES,
                                                  "bonus": spec.get("bonus", 1) * SIEGE_TIMES}))
    return out


def yard_items(design: dict, stats: dict, ids: dict) -> list[str]:
    """사람마다 받는 업그레이드 건물. 전기가 필요한 건물은 파일런 바로 옆에 오게 줄을 세운다."""
    rows = upgrade_rows(design, stats, ids)
    asked = [n for b in design["units"]["build"] for n in labs_for(b["unit"], design["units"])]      # 캐논이나 터렛을 지으려면 있어야 한다
    labs = list(dict.fromkeys([LABS[u] for u in rows] + asked))
    more = list(dict.fromkeys(UNLOCKS[u] for u, r in rows.items() if r["start"] < 3 and r["max"] > max(1, r["start"])))
    powered = [n for n in labs if n in POWERED]
    if powered:
        powered.insert(1, "Protoss Pylon")
    return list(dict.fromkeys(powered + [n for n in labs if n not in POWERED] + more))


# --- 조건 ---------------------------------------------------------------------

def pads(design: dict) -> list[dict]:
    """시민을 올리는 비콘 모두: name(로케이션), booth, beacon(비콘 유닛), text(눌렀을 때의 이름), at(자리의 가운데에서 떨어진 칸)."""
    on, text = uses(design), design["text"]
    out, heroes = [], design["units"]["heroes"]
    ring = [{"name": "pad draw", "slot": "pad_draw"}] if on["draw"] else []
    ring += [{"name": "pad merge", "slot": "pad_merge"}] if on["beacon"] else []
    ring += [{"name": f"buy {i}", "slot": "pad_hero", "hero": r} for i, r in enumerate(priced(design), 1)]
    for i, pad in enumerate(ring):
        # 시민이 가운데에서 곧장 걸어가도 다른 비콘을 안 밟게 둥글게 놓는다
        a = 2 * math.pi * i / len(ring)
        out.append({**pad, "booth": "hero", "at": (4, 0) if len(ring) == 1 else (8 * math.cos(a), 6.5 * math.sin(a)) if len(ring) > 2 else (5 - 10 * i, 0)})
    stall = [{"name": "pad reset", "slot": "pad_reset"}] if on["reset"] else []
    stall += [{"name": f"shop {i}", "item": i - 1} for i in range(1, len(design["rules"].get("shop", ())) + 1)]
    for pad, at in zip(stall, ((-5, 0), (5, 0), (-5, -5.5), (5, -5.5), (-5, 5.5), (5, 5.5))):
        out.append({**pad, "booth": "shop", "at": at})
    # 이름이 종류마다 하나라, 이름이 다른 비콘은 종류도 달라야 한다. 비콘은 여섯 종류뿐이다
    kinds = {"pad_attack": "Terran Beacon", "pad_center": "Terran Flag Beacon", "pad_draw": "Protoss Beacon", "pad_reset": "Zerg Beacon"}
    free = [b for b in ("Protoss Flag Beacon", "Zerg Flag Beacon", "Zerg Beacon", "Protoss Beacon")
            if b not in {kinds.get(p.get("slot")) for p in out}]
    for pad in out:
        key = pad.get("slot") or f"item {pad['item']}"
        if key not in kinds:
            kinds[key] = free.pop(0) if free else None
        pad["beacon"] = kinds[key]
        pad["text"] = text.get(pad["slot"], "") if "slot" in pad else design["rules"]["shop"][pad["item"]]["pad"]
    return out


def priced(design: dict) -> list[str]:
    """시민을 내고 고르는 영웅. 싼 것부터."""
    heroes = design["units"]["heroes"]
    return sorted((r for r in heroes if "price" in heroes[r]), key=lambda r: heroes[r]["price"])


def booth_boxes(design: dict) -> dict[str, list[float]]:
    count = lambda booth: sum(p["booth"] == booth for p in pads(design))
    size = {"attack": (20, 19), "hero": (15, 8) if count("hero") < 2 else (17, 8) if count("hero") == 2 else (26, 22), "shop": (17, 8 + 6 * ((max(1, count("shop")) - 1) // 2))}
    return {name: [x - size[name][0] / 2, y - size[name][1] / 2, *size[name]]
            for name, (x, y) in design["map"]["booths"].items() if (uses(design)["aims"] if name == "attack" else count(name))}


def check_layout(design: dict) -> Problems:
    p, plan = Problems("구도"), design["map"]
    seats = design["players"]["humans"] + design["players"]["computers"]
    w, h = plan["size"]
    p.need(w in SIZES and h in SIZES, "map.size", f"{w}x{h} 는 게임의 표준 크기가 아닙니다. 폭과 높이는 "
           f"{', '.join(map(str, SIZES))} 가운데서 고르세요")
    p.need(plan["tileset"] != 2, "map.tileset", "installation 에는 건물을 지을 바닥이 없습니다")
    p.need(3 <= seats <= 8, "players", f"사람과 컴퓨터를 더하면 3~8이어야 난투가 됩니다 (지금 {seats})")
    p.need(seats >= 8 or "why" in design["players"], "players.why", f"{8 - seats}자리가 남습니다. 컴퓨터 {design['players']['computers']}을 뺀 나머지를 모두 사람 자리로 두는 것이 기본입니다. "
           "humans 를 올리거나, 사용자가 적은 인원을 바랐으면 그 말을 players.why 에 적으세요")
    p.need(len(plan["rooms"]) == seats, "map.rooms", f"방은 사람 + 컴퓨터만큼 {seats}개여야 합니다 "
           f"(지금 {len(plan['rooms'])}개)")
    fx, fy, fw, fh = plan["field"]
    p.need(fx + fw <= w and fy + fh <= h, "map.field", f"맵({w}x{h}) 밖으로 나갑니다")
    cx, cy, _ = plan["center"]
    for i, (x, y) in enumerate(plan["rooms"], 1):
        at = f"map.rooms[{i}]"
        p.need(fx + 6 <= x <= fx + fw - 6 and fy + 6 <= y <= fy + fh - 6, at, "map.field 의 가장자리에서 6칸 안쪽이어야 합니다")
        for j, (a, b) in enumerate(plan["rooms"][:i - 1], 1):
            d = math.hypot(a - x, b - y)
            p.need(d >= 18, at, f"{j}번 방과 {d:.0f}칸 떨어졌습니다. 18칸 이상 띄우세요")
        d = math.hypot(x - cx, y - cy)
        p.need(d >= 18, at, f"map.center 와 {d:.0f}칸 떨어졌습니다. 18칸 이상 띄우세요")
    want = {pad["booth"] for pad in pads(design)} | ({"attack"} if uses(design)["aims"] else set())
    for booth in ("attack", "hero", "shop"):
        p.need(booth not in want or booth in plan["booths"], f"map.booths.{booth}", "이 설계가 켠 비콘을 놓을 자리입니다. [x, y] 를 적으세요")
    p.need(all(pad["beacon"] for pad in pads(design)), "rules.shop", "이름이 다른 비콘이 여섯 종류를 넘습니다. 비콘의 이름은 종류마다 하나라 더 못 놓습니다. "
           "유닛 바꾸기, 조합 비콘, 상점 물건 가운데 몇을 빼세요")
    p.need(sight(design) in SIGHTS, "map.sight", f"{', '.join(SIGHTS)} 가운데 하나여야 합니다")
    p.need(sight(design) != "all" or "sight_why" in plan, "map.sight_why", "안 가 본 곳은 가리는 것이 기본입니다. 다 보여야 하는 까닭을 적으세요")
    p.need("yard" in plan or "yard_why" in plan or not uses(design)["yard"], "map.yard", "업그레이드 건물은 싸우는 땅과 떨어진 마당에 모으는 것이 기본입니다. "
           "[왼쪽, 위, 폭, 높이] 를 적으세요. 방 안에 있어야 하는 컨셉이면 map.yard_why 에 까닭을 적으세요")
    p.need(not ("yard" in plan and "yard_why" in plan), "map.yard_why", "map.yard 를 적었으니 안 씁니다. 둘 가운데 하나만 적으세요")
    boxes = {f"map.booths.{n}": b for n, b in booth_boxes(design).items()}
    if "yard" in plan and uses(design)["yard"]:
        boxes["map.yard"] = plan["yard"]
    done = []
    for at, (x, y, bw, bh) in boxes.items():
        p.need(0 <= x and 0 <= y and x + bw <= w and y + bh <= h, at,
               f"왼쪽 {x:g}, 위 {y:g} 에서 {bw}x{bh}칸을 쓰므로 맵({w}x{h}) 밖으로 나갑니다")
        p.need(x >= fx + fw or x + bw <= fx or y >= fy + fh or y + bh <= fy, at, "map.field 와 겹칩니다")
        for other, (a, b, aw, ah) in done:
            p.need(x >= a + aw + 10 or a >= x + bw + 10 or y >= b + ah + 6 or b >= y + bh + 6, at,
                   f"{other} 와 붙어 있습니다. 지형 경계가 번지므로 옆으로 10칸이나 위아래로 6칸 띄우세요")
        done.append((at, (x, y, bw, bh)))
    for i, op in enumerate(plan["ground"], 1):
        at, shape = f"map.ground[{i}]", op["shape"]
        want = {"path": {"points", "width"}, "ring": {"at", "size", "width"}, "box": {"at", "size"},
                "ellipse": {"at", "size"}}
        if p.need(shape in want, at + ".shape", f"모르는 모양입니다: {shape} ({', '.join(want)})"):
            have = set(op) - {"shape", "terrain", "each", "rough"}
            p.need(have == want[shape], at, f"{shape} 는 {', '.join(sorted(want[shape]))} 를 씁니다 "
                   f"(지금 {', '.join(sorted(have)) or '없음'})")
        p.need(op.get("each", "room") == "room", at + ".each", 'each 는 "room" 만 됩니다')
        if op["terrain"]:
            p.need(op["terrain"] in plan["layers"], at + ".terrain", f"{op['terrain']} 가 map.layers 에 없습니다")
    p.need(plan["floor"] in plan["layers"], "map.floor", f"{plan['floor']} 가 map.layers 에 없습니다")
    return p


def check_rules(design: dict) -> Problems:
    p, rules, units, on = Problems("규칙과 조합"), design["rules"], design["units"], uses(design)
    heroes, spawn, goal = units["heroes"], rules["spawn"], rules.get("goal")
    play = design["play"]
    if on["bots"]:
        p.need(play["level"] in LEVELS, "play.level", f"{', '.join(LEVELS)} 가운데 하나여야 합니다")
        if not p.need("computer" in rules, "rules.computer", "꼭 있어야 하는 칸입니다. think, rush, guard 를 적으세요"):
            return p
    else:
        p.need(play["level"] == RIVALS, "play.level", f"컴퓨터가 없는 판이라 '{RIVALS}' 로 적습니다")
        p.need(play["people"] >= 2, "play.people", "컴퓨터가 없어 혼자서는 싸울 상대가 없습니다. 2명부터 적으세요")
        p.need("computer" not in rules, "rules.computer", "players.computers 가 0 이라 안 씁니다. 빼세요")
    p.need(play["people"] <= design["players"]["humans"], "play.people", f"사람 자리({design['players']['humans']})보다 많습니다")
    p.need(play["minutes"][0] < play["minutes"][1], "play.minutes", "[가장 짧게, 가장 길게] 차례로 적으세요")
    # 이기는 길
    p.need(on["goal"] or on["minutes"] or on["core"], "rules.goal", "이기는 길이 없습니다. rules.goal(킬), rules.minutes(시간이 되면 1등), "
           "units.core(혼자 남기) 가운데 하나는 있어야 합니다")
    # 부대를 모는 법
    p.need(rules.get("drive", "beacon") in DRIVES, "rules.drive", f"{', '.join(DRIVES)} 가운데 하나여야 합니다")
    if p.need(on["leader"] == ("leader" in units), "units.leader", "rules.drive 가 leader 면 사람마다 받을 앞장 유닛을 적습니다" if on["leader"] else "rules.drive 가 leader 가 아니라 안 씁니다. 빼세요") and on["leader"]:
        spell, caster = units["leader"].get("spell"), table().get(units["leader"]["unit"], {}).get("id") in CASTERS
        p.need(spell in (None, *SPELLS, "none"), "units.leader.spell", f"{', '.join(SPELLS)}, none 가운데 하나여야 합니다")
        p.need(caster or spell not in SPELLS, "units.leader.spell", "베슬만 쓰는 기술입니다. 빼거나 Terran Science Vessel, Magellan (Science Vessel) 을 쓰세요")
        p.need(all(not m["guard"] or m["guard"] > design["players"]["humans"] for m in minds(design)), "rules.computer.guard",
               f"앞장 유닛도 한 기로 세므로 사람 수({design['players']['humans']})보다 커야 합니다. 안 그러면 다치지 않는 그 유닛만 세워 두어도 컴퓨터가 제 방에서 못 나옵니다. 0(안 지킴)은 됩니다")
    if "detector" in units:
        seats = design["players"]["humans"] + design["players"]["computers"]
        p.need(all(not m["guard"] or m["guard"] >= seats for m in minds(design)), "rules.computer.guard",
               f"숨는 유닛을 비추는 유닛도 한 기로 세므로 {seats} 이상이거나 0(안 지킴)이어야 합니다. 안 그러면 다치지 않는 그 유닛 때문에 컴퓨터가 제 방에서 못 나옵니다")
    # 무엇이 나오나
    if p.need(spawn["kind"] in KINDS, "rules.spawn.kind", f"{', '.join(KINDS)} 가운데 하나여야 합니다"):
        p.need(spawn["kind"] != "one" or len(units["squads"]) == 1, "units.squads", f"one 은 모두 같은 유닛이라 한 종류만 적습니다 (지금 {len(units['squads'])}종)")
        p.need(spawn["kind"] != "random" or len(units["squads"]) >= 2, "units.squads", "랜덤이면 두 종류는 있어야 합니다. 한 종류면 spawn.kind 를 one 으로 적으세요")
        p.need((spawn["kind"] == "stages") == ("lines" in units), "units.lines", "stages 일 때 적고, 아니면 뺍니다")
        p.need("reset" not in rules or on["random"] or on["lines"], "rules.reset", "랜덤으로 정해지는 것이 없어 바꿀 것이 없습니다. 빼세요")
        several = on["random"] or len(units.get("lines", ())) > 1
        p.need(several == ("fair" in rules), "rules.fair", "유닛이나 계열이 여럿이면 even(고르게) 이나 wild(대박과 꽝) 를 고릅니다" if several else "나오는 것이 하나뿐이라 안 씁니다. 빼세요")
        p.need(rules.get("fair", "even") in ("even", "wild"), "rules.fair", "even 이나 wild 여야 합니다")
        many = len(units.get("lines", ())) > 1
        p.need(many == ("lines" in spawn), "rules.spawn.lines", "계열이 둘 이상이면 random 이나 seat 를 고릅니다" if many else "계열이 하나뿐이라 안 씁니다. 빼세요")
        p.need(spawn.get("lines", "seat") in ("random", "seat"), "rules.spawn.lines", "random 이나 seat 여야 합니다")
    after = [x["after"] for x in spawn.get("phases", ())]
    p.need(after == sorted(set(after)), "rules.spawn.phases", "after 가 앞에서 뒤로 커져야 합니다")
    used = set()
    for name, line in units.get("lines", {}).items():
        at, steps = f"units.lines.{name}.steps", line["steps"]
        kills = [s["kills"] for s in steps]
        p.need(kills[0] == 0 and kills == sorted(set(kills)), at, f"kills 는 0 에서 시작해 단계마다 커져야 합니다 (지금 {kills})")
        p.need(not goal or kills[-1] <= .8 * goal, at, f"마지막 단계({kills[-1]}킬)가 목표({goal}킬)의 80% 를 넘어 거의 못 써 봅니다")
        for s in steps:
            p.need(s["squad"] in units["squads"], at, f"명단에 없는 기본 유닛입니다: {s['squad']}")
            used.add(s["squad"])
        p.need(all((a["squad"], a["count"], a.get("seconds")) != (b["squad"], b["count"], b.get("seconds")) for a, b in zip(steps, steps[1:])), at,
               "앞 단계와 똑같은 단계가 있습니다")
    if on["stages"]:
        for r in units["squads"]:
            p.need(r in used, f"units.squads.{r}", "어느 계열에도 안 나옵니다")
            p.need("count" not in units["squads"][r], f"units.squads.{r}.count", "stages 면 수는 units.lines 의 단계에 적습니다")
    # 시민과 영웅
    asks = on["draw"] or on["priced"]
    p.need(on["tickets"] or not asks, "rules.tickets", "영웅을 뽑거나 사려면 시민이 있어야 합니다. 몇 킬마다 받는지 적으세요")
    p.need(asks or not on["tickets"], "rules.tickets", "시민을 받아도 쓸 곳이 없습니다. rules.draw 나 영웅의 price 를 적거나 이 칸을 빼세요")
    p.need(on["tickets"] or not any(m.get("tickets") for m in minds(design)), "rules.computer.tickets", "시민이 없는 판이라 안 씁니다. 빼세요")
    if on["tickets"]:
        every, more = rules["tickets"]["every"], rules["tickets"]
        p.need(not goal or goal % every == 0 and 8 <= goal // every <= STEPS, "rules.goal",
               f"rules.tickets.every({every})의 8~{STEPS}배여야 합니다 (지금 {(goal or 0) / every:.1f}배). 이만큼 시민을 받습니다")
        p.need(("bonus_every" in more) == ("bonus" in more), "rules.tickets.bonus_every", "bonus_every 와 bonus 는 함께 적거나 함께 뺍니다")
        p.need(more.get("bonus_every", every) % every == 0, "rules.tickets.bonus_every", f"every({every})의 배수여야 합니다")
    p.need(len(priced(design)) <= 9 - on["draw"] - on["beacon"], "units.heroes", f"price 가 있는 영웅이 {len(priced(design))}명입니다. 비콘 자리에 다 못 놓습니다 (뽑기와 조합 비콘까지 9개)")
    weights = rules["draw"]["weights"] if on["draw"] else []
    if on["draw"]:
        p.need(sum(weights) == 16, "rules.draw.weights", f"합이 16 이어야 합니다 (지금 {sum(weights)})")
        for role, h in heroes.items():
            p.need("tier" in h or not h.get("draw", True), f"units.heroes.{role}.tier", "뽑는 영웅이면 등급을 적으세요. 안 뽑을 영웅이면 draw 를 false 로 적으세요")
        for tier in range(1, 5):
            pool = drawable(units, tier)
            p.need(len(pool) <= 8, "units.heroes", f"{tier}등급에서 뽑을 영웅은 8명까지입니다 (지금 {len(pool)}명)")
            p.need(bool(pool) == (tier <= len(weights)), "units.heroes",
                   f"rules.draw.weights 는 {len(weights)}등급까지인데 {tier}등급에서 뽑을 영웅이 {len(pool)}명입니다")
    pool = [r for r, h in heroes.items() if h.get("draw", True)] if on["draw"] else []
    p.need(not on["draw"] or len(pool) >= 3, "units.heroes", f"뽑을 영웅이 셋은 되어야 합니다 (지금 {len(pool)}명)")
    p.need(units["portrait"] in fighters(units), "units.portrait", f"명단에 없는 유닛입니다: {units['portrait']}")

    def power(role):
        return heroes[role]["hp"] * heroes[role].get("damage", 1)
    p.need(on["merges"] == ("merge" in rules), "rules.merge", "조합식이 있으면 auto(저절로) 나 beacon(비콘에서) 를 고릅니다" if on["merges"] else "조합식이 없어 안 씁니다. 빼세요")
    p.need(rules.get("merge", "auto") in ("auto", "beacon"), "rules.merge", "auto 나 beacon 이어야 합니다")
    p.need(not on["beacon"] or on["tickets"], "rules.merge", "조합 비콘에 올릴 시민을 받을 길이 없습니다. auto 로 적으세요")
    for i, m in enumerate(units["merges"], 1):
        at = f"units.merges[{i}]"
        lost = [r for r in [*m["from"], m["to"]] if r not in heroes]
        if p.need(not lost, at, f"명단에 없는 영웅입니다: {', '.join(lost)}"):
            p.need(sum(m["from"].values()) >= 2, at + ".from", "재료가 둘 이상이어야 합니다")
            p.need(m["to"] not in m["from"], at + ".to", "결과가 재료에도 들어 있습니다")
            p.need(power(m["to"]) > max(map(power, m["from"])), at + ".to",
                   f"{m['to']} 이 재료보다 약합니다 (체력 x 피해). hp 나 damage 를 올리세요")
    last = top_kills(design)
    for i, s in enumerate(units["specials"], 1):
        at = f"units.specials[{i}]"
        p.need(s["hero"] in heroes, at + ".hero", f"명단에 없는 영웅입니다: {s['hero']}")
        p.need(s["at"] in ("center", "home"), at + ".at", "center 나 home 이어야 합니다")
        p.need(s["kills"] < last, at + ".kills", f"{'rules.goal' if goal else '받을 수 있는 가장 많은 킬'}({last})보다 늦어서 볼 수 없습니다")
    reach = {*pool, *priced(design), *(m["to"] for m in units["merges"]), *(s["hero"] for s in units["specials"])}
    for role in heroes:
        p.need(role in reach, f"units.heroes.{role}", "얻을 길이 없습니다. draw, price, 조합, 킬 보상 가운데 하나로 나오게 하세요")
    # 미네랄: 들어오는 길과 쓸 곳이 함께 있어야 한다
    workers = [r for r in reach if r in heroes and heroes[r]["unit"] in WORKERS]
    if on["spend"] and not on["income"]:
        sure = any(r in priced(design) or r in {s["hero"] for s in units["specials"]} for r in workers)
        odds = 1.0 if sure else 0.0
        if not sure and on["draw"]:
            miss = 1 - sum(weights[heroes[r]["tier"] - 1] / 16 / len(drawable(units, heroes[r]["tier"]))
                           for r in workers if r in pool and heroes[r]["tier"] <= len(weights))
            odds = 1 - miss ** (last // rules["tickets"]["every"] // 2) if on["tickets"] else 0
        p.need(odds >= .8, "rules.income", f"미네랄 쓸 곳은 있는데 판의 절반까지 일꾼 영웅을 얻을 확률이 {odds:.0%} 입니다 (80% 이상). rules.income 으로 킬이나 시간에 "
               f"미네랄을 주거나, {', '.join(WORKERS)} 가운데 하나를 흔한 등급에 두세요")
    p.need(on["spend"] or not (on["income"] or on["workers"]), "rules.income" if on["income"] else "units.heroes",
           "미네랄이 들어와도 쓸 곳이 없습니다. rules.shop 이나 rules.upgrade 를 켜거나 이것을 빼세요")
    if "depot" in units:
        p.need(table().get(depot_of(units), {}).get("flags", 0) & 0x1001 == 0x1001 and depot_of(units) != "Start Location", "units.depot.unit",
               "미네랄을 받는 건물이 아닙니다. Protoss Nexus, Terran Command Center, Zerg Hatchery, Zerg Lair, Zerg Hive 가운데 쓰세요")
        p.need(depot_of(units) != units.get("core", {}).get("unit"), "units.depot.unit", "units.core 와 같은 건물입니다. 집이 부서져도 탈락하지 않습니다")
    p.need(on["workers"] == ("depot" in units), "units.depot", "일꾼 영웅이 있으면 미네랄 자리를 적습니다" if on["workers"] else "캘 일꾼이 없어 안 씁니다. 빼세요")
    if on["income"] and "kills" in rules["income"]:
        gap = rules["income"]["kills"]["every"]
        p.need(last // gap <= WAGES, "rules.income.kills.every", f"{last}킬까지 {last // gap}번 받습니다 ({WAGES}번 이하). every 를 {math.ceil(last / WAGES)} 이상으로 올리세요")
    for i, item in enumerate(rules.get("shop", ()), 1):
        at = f"rules.shop[{i}]"
        p.need(item["sells"] in SELLS, at + ".sells", f"{', '.join(SELLS)} 가운데 하나여야 합니다")
        p.need((item["sells"] == "heal") != ("count" in item), at + ".count", "heal 에는 안 적고, 나머지에는 몇인지 적습니다")
        p.need(item["sells"] != "chooser" or asks, at + ".sells", "시민을 팔아도 쓸 곳이 없습니다")
    if on["upgrade"]:
        up = rules["upgrade"]
        p.need(set(up.get("kinds", ("attack",))) <= {"attack", "armor"}, "rules.upgrade.kinds", "attack, armor 가운데 골라야 합니다")
        for name in up.get("each", {}):
            p.need(name in UPGRADES.values(), f"rules.upgrade.each.{name}", f"모르는 업그레이드입니다. 쓸 수 있는 이름: {', '.join(UPGRADES.values())}")
    p.need(rules.get("boosts", "done") in ("done", "off"), "rules.boosts", "done, off 가운데 하나여야 합니다")
    have = [b["unit"] for b in units["build"]]
    for i, b in enumerate(units["build"], 1):
        at = f"units.build[{i}].unit"
        p.need(b["unit"] != units.get("core", {}).get("unit"), at, "units.core 와 같은 건물입니다. 하나 더 지으면 부서져도 탈락하지 않습니다")
        p.need(b["unit"] != depot_of(units) or "depot" not in units, at, "units.depot 과 같은 건물입니다. 능력치와 값은 종류마다 하나입니다")
        if p.need(b["unit"] in BUILDS, at, f"일꾼이 지을 수 없는 건물입니다. 지을 수 있는 것: {', '.join(BUILDS)}"):
            p.need(have.count(b["unit"]) == 1, at, f"{b['unit']} 이 두 번 있습니다. 능력치는 종류마다 하나입니다")
            row, worker = table()[b["unit"]], BUILDS[b["unit"]][1]
            p.need(worker in {heroes[r]["unit"] for r in workers}, at, f"지을 {worker} 를 얻을 길이 없습니다")
            p.need(("damage" in b) == bool(row["ground_weapon"] < 130 or row["air_weapon"] < 130), at[:-5],
                   "쏘는 건물에만 damage 를 적습니다")
            p.need(not row["flags"] & 0x80000 or "Protoss Pylon" in have, "units.build", f"{b['unit']} 을 지으려면 Protoss Pylon 도 넣어야 합니다")
            p.need(not row["flags"] & 0x20000 or {depot_of(units), *have} & {*HATCHERIES}, "units.depot.unit", f"{b['unit']} 은 크립 위에만 짓습니다. 미네랄을 받는 건물을 Zerg Hatchery 로 바꾸거나 "
                   "units.build 에 Zerg Hatchery 를 넣으세요")
    for slot in design.get("effects", {}):
        p.need(slot in TEXT and needed(TEXT[slot][0], on), f"effects.{slot}", "소리를 붙일 순간이 없습니다. 켠 규칙의 글 칸 이름을 적으세요")
    return p


def check_roster(design: dict, stats: dict) -> tuple[dict[str, int], Problems]:
    p, units, plan = Problems("유닛"), design["units"], design["map"]
    ids = resolve(units, stats, p)
    if p:
        return ids, p
    rows, up, has = upgrade_rows(design, stats, ids), design["rules"].get("upgrade", {}), {UPGRADES[n] for n in upgrades(units, stats, ids)}
    for n, r in rows.items():
        name = UPGRADES[n]
        at = f"rules.upgrade.each.{name}" if name in up.get("each", {}) else "rules.upgrade.armor" if n < 7 and "armor" in up else "rules.upgrade"
        p.need(r["start"] < r["max"], at, f"{name}: start({r['start']})가 max({r['max']})보다 작아야 합니다")
        p.need(r["ore"] >= r["start"] * r["step"], at + ".ore", f"{name}: step({r['step']})의 {r['start']}배 이상이어야 합니다. 게임은 시작 단계만큼 이미 오른 값을 받기 때문입니다")
        p.need(r["ore"] + (r["max"] - r["start"]) * r["step"] <= 65535, at + ".step", f"{name}: {r['max']}단계의 값이 65535 를 넘습니다. step 을 낮추세요")
    p.need("why" in up or all((r["start"], r["max"]) == (0, 255) and r["seconds"] <= 1 for r in rows.values()), "rules.upgrade.why",
           "0단계에서 시작해 255단계까지 바로 올리는 것이 기본입니다. 다르게 하려면 사용자가 한 말이나 그래야 놀이가 되는 까닭을 적으세요")
    for name in set(up.get("each", {})) & set(UPGRADES.values()) - has:
        p.need(False, f"rules.upgrade.each.{name}", f"명단에 이 업그레이드를 받는 유닛이 없습니다. 빼세요 (있는 것: {', '.join(sorted(has))})")
    yard = yard_items(design, stats, ids)
    items, core = len(yard), units.get("core", {}).get("unit")
    p.need(core not in yard, "units.core.unit", "업그레이드에 필요해 마당에 놓는 건물과 같습니다. 집이 부서져도 탈락하지 않으니 다른 건물로 바꾸세요")
    p.need(rows or not uses(design)["upgrade"], "rules.upgrade", "명단에 공격이나 방어 업그레이드를 받는 유닛이 없습니다. 빼세요")
    cols = int(plan["yard"][2] // 5) if items and "yard" in plan else 0
    if cols and p.need(cols >= 3, "map.yard", "폭이 15칸 이상이어야 합니다"):
        tall = design["players"]["humans"] * math.ceil(items / cols) * 4
        p.need(tall <= plan["yard"][3], "map.yard", f"이 명단은 업그레이드 건물이 한 사람에 {items}개라 폭 "
               f"{plan['yard'][2]} 이면 높이가 {tall}칸은 되어야 합니다")
    return ids, p


def check_text(design: dict) -> Problems:
    p, text, units = Problems("글"), design["text"], design["units"]
    import teams
    common, on = {*values(design)}, uses(design)
    extra = {"recipe": {"parts", "to"}, "part": {"name", "count"}, "new_squad": {"name", "count"}, "ticket": {"kills", "count"},
             "drawn": {"rank", "name", "note"}, "special": {"name", "kills"}, "merged": {"name"}, "out_other": {"player"},
             "line": {"line", "steps"}, "stage": {"name", "kills", "count"}, "price": {"price", "names"}, "evolved": {"name", "count", "kills"},
             "hired": {"name", "note", "price"}, "few": {"price", "name"}, "pad_reset": {"price"}}
    import string
    lines = []
    for slot, (when, _, _) in TEXT.items():
        if needed(when, on):
            if p.need(slot in text, f"text.{slot}", f"꼭 있어야 하는 칸입니다. {WHEN.get(when, '늘')}일 때 나오는 글입니다"):
                lines.append((f"text.{slot}", text[slot], must_have(slot, on), extra.get(slot, set())))
    lines += [(f"text.{part}[{i}]", line, (), set()) for part in ("briefing", "tips")
              for i, line in enumerate(text[part], 1)]
    for i, item in enumerate(design["rules"].get("shop", ()), 1):
        lines += [(f"rules.shop[{i}].pad", item["pad"], ("price",), {"price", "count"}),
                  (f"rules.shop[{i}].done", item["done"], ("next",) if item.get("step") else (), {"price", "count", "next"})]
    import grades
    lines = teams.text_rows(design, lines) + grades.text_rows(design)
    for at, line, must, more in lines:
        try:
            used = {name for _, name, *_ in string.Formatter().parse(line) if name is not None}
        except ValueError:
            p.need(False, at, "중괄호 { } 의 짝이 맞지 않습니다")
            continue
        for v in must:
            p.need(v in used, at, f"{{{v}}} 를 넣어 꼭 알려야 합니다")
        for v in used - common - more:
            p.need(False, at, f"{{{v}}} 는 이 칸에서 쓸 수 없습니다. 쓸 수 있는 값: {', '.join(sorted(common | more))}")
        if at.rpartition(".")[2] != "title":
            odd = sorted({f"\\u{ord(c):04x}" for c in line if c < " " and c not in "\n" + HUES})
            p.need(not odd, at, f"안 쓰는 색 {', '.join(odd)} 이 있습니다. 02 기본, 03 노랑, 04 흰색, 06 빨강, 07 초록만 씁니다")
        if at in ("text.objectives", "options.teams.text.objectives"):
            p.need(all(c in line for c in "\x03\x06\x07"), at, "색이 모자랍니다. 제목은 \\u0003(노랑), 이기는 조건은 "
                   "\\u0007(초록), 지는 조건은 \\u0006(빨강)으로 칠하고 \\u0002 로 돌아오세요")
    tiers = max([h["tier"] for h in units["heroes"].values() if "tier" in h], default=0) if on["draw"] else 0
    p.need(len(text.get("ranks", ())) >= tiers, "text.ranks", f"{tiers}등급까지 이름을 적으세요")
    names = show_names(design)
    names.update({f"build {b['unit']}": b["name"] for b in units["build"]})
    for name in {n for n in names.values() if list(names.values()).count(n) > 1}:
        p.need(False, "units", f"이름 '{name}' 을 둘 이상이 씁니다")

    def hunt(node, at):
        if isinstance(node, str):
            for bad in ("을(를)", "이(가)", "은(는)", "와(과)", "으로(로)"):
                p.need(bad not in node, at, f"{bad} 를 쓰지 않습니다. 조사가 필요 없게 고쳐 쓰세요")
        elif isinstance(node, (dict, list)):
            for k, v in node.items() if isinstance(node, dict) else enumerate(node, 1):
                hunt(v, f"{at}.{k}" if isinstance(node, dict) else f"{at}[{k}]")
    hunt({k: v for k, v in text.items() if k not in teams.again(design)}, "text")
    hunt(units, "units")
    hunt(design.get("options", {}), "options")
    return p


def dress(design: dict) -> dict:
    """켠 선택 항목의 글과 수치를 뼈대의 자리에 넣은 설계. 다 꺼져 있으면 받은 것을 그대로 돌려준다. 두 번 불러도 같다."""
    import grades
    import teams
    design = modern(design)
    if "detector" not in design["units"] and any(hidden(s["unit"]) for s in fighters(design["units"]).values()):
        design = {**design, "units": {**design["units"], "detector": dict(DETECTOR)}}
    return design if (grades.spec(design) or {}).get("dressed") else grades.dress(teams.dress(design))


def check(design: dict, stats: dict) -> tuple[dict[str, int], list]:
    """맵을 짓지 않고 잴 수 있는 것 모두. 형식이 틀리면 거기서 멈춘다."""
    design = modern(design)
    p = check_format(design)
    if p:
        raise Refused(p)
    import grades
    import teams
    twice = {s for s in design["units"]["squads"] if s in design["units"]["heroes"]}
    if twice:
        raise Refused([("형식", "units.heroes", f"기본 유닛과 영웅의 역할 이름이 같습니다: {', '.join(sorted(twice))}")])
    team = teams.check(design)
    design = dress(design)                  # 켠 선택 항목의 글과 수치를 넣은 채로 본다
    ids, roster = check_roster(design, stats)
    grade = grades.check(design, stats, ids)
    text = check_text(design)
    if len(ids) == len(named(design["units"])):
        built = {b["unit"] for b in design["units"]["build"]}
        for unit in dict.fromkeys(([depot_of(design["units"])] if uses(design)["workers"] else []) + yard_items(design, stats, ids) + ([COLONY] if built & set(MORPHS) else [])):
            text.need(unit in built or unit in design["text"].get("building_names", {}), f"text.building_names.{unit}",
                      "맵에 놓이는 건물입니다. 이름을 지어 무엇을 하는 건물인지 알리세요")
    return ids, [*check_layout(design), *([] if team else check_rules(design)), *roster, *text, *team, *grade]


# --- 설계에서 뽑는 값 -----------------------------------------------------------

def show_names(design: dict) -> dict[str, str]:
    """역할마다 화면에 보일 이름. --unit 으로 바꾼 역할은 unit_names 에서 찾는다."""
    table = design["text"]["unit_names"]
    return {role: spec.get("name") or table.get(spec["unit"], spec["unit"].split(" (")[0])
            for role, spec in named(design["units"]).items()}


def values(design: dict) -> dict:
    """모든 글에서 쓸 수 있는 자리표."""
    import grades
    import teams
    text, rules, names, units, on = design["text"], design["rules"], show_names(design), design["units"], uses(design)
    out = {"chooser": names["chooser"], "humans": design["players"]["humans"]}
    out.update({k: rules[k] for k in ("goal", "minutes") if on[k]})
    if on["core"]:
        out["core"] = names["core"]
    if on["leader"] and "leader" in names:
        out["leader"] = names["leader"]
    if on["tickets"]:
        out["every"] = rules["tickets"]["every"]
        out.update({"bonus": rules["tickets"]["bonus_every"]} if "bonus_every" in rules["tickets"] else {})
    try:                                             # 틀린 자리표나 빠진 칸은 check_text 가 알린다
        if on["merges"]:
            out["recipes"] = ""
            out["recipes"] = "\n".join(text["recipe"].format(
                parts=" + ".join(text["part"].format(name=names[r], count=n) for r, n in m["from"].items()),
                to=names[m["to"]]) for m in units["merges"])
        if on["stages"]:
            out["stages"] = ""
            out["stages"] = "\n".join(text["line"].format(line=line["name"], steps=" > ".join(
                text["stage"].format(name=names[s["squad"]], kills=s["kills"], count=s["count"]) for s in line["steps"])) for line in units["lines"].values())
        if on["priced"]:
            out["prices"], rows = "", {}
            for r in priced(design):
                rows.setdefault(units["heroes"][r]["price"], []).append(names[r])
            out["prices"] = "\n".join(text["price"].format(price=n, names=", ".join(who)) for n, who in rows.items())
    except (KeyError, ValueError, IndexError):
        pass
    return {**out, **teams.fill(design), **grades.fill(design)}


def notes(design: dict) -> list[str]:
    """적지 않아서 정해진 것과, 막지는 않지만 알아 둘 것."""
    rules, units, on = design["rules"], design["units"], uses(design)
    off = {"rules.goal": (not on["goal"], "목표 킬 없음"), "rules.minutes": (not on["minutes"], "시간이 되면 끝나는 규칙 없음"),
           "units.core": (not on["core"], "지키는 건물도 탈락도 없음"), "rules.draw": (not on["draw"], "영웅 뽑기 없음"),
           "units.heroes.*.price": (not on["priced"], "영웅 고르기 없음"), "units.specials": (not on["specials"], "킬 보상 영웅 없음"),
           "units.merges": (not on["merges"], "조합 없음"), "rules.reset": (not on["reset"], "유닛 바꾸기 없음"),
           "rules.shop": (not on["shop"], "상점 없음"), "rules.upgrade": (not on["upgrade"], "업그레이드 없음"),
           "effects": (not design.get("effects"), "순간마다 나는 소리 없음")}
    out = ["안 적어서 끈 것: " + ", ".join(f"{why}({at})" for at, (gone, why) in off.items() if gone)]
    table = design["text"]["unit_names"]
    bare = [f"{r}={spec['unit']}" for r, spec in named(units).items() if "name" not in spec and spec["unit"] not in table]
    if bare:
        out.append("이름을 안 적어 영어 이름이 나오는 유닛: " + ", ".join(bare))
    if on["rivals"]:
        out.append("컴퓨터가 없는 판입니다(players.computers 0). 혼자 들어오면 시작은 되지만 싸울 상대가 없습니다")
    out += unit_notes(design)
    if on["leader"] and not on["stages"]:
        out.append("rules.drive 의 leader 는 진화 블러드에서 쓰는 방식입니다. 배운 맵 가운데 랜덤 블러드와 한 유닛 블러드에는 없었습니다. 그대로 만들었습니다")
    if not on["aims"] and "attack" in design["map"]["booths"]:
        out.append("map.booths.attack 은 rules.drive 가 beacon 일 때만 써서 안 놓았습니다")
    if on["upgrade"]:
        up = rules["upgrade"]
        out.append(f"업그레이드는 {up.get('start', 0)}단계에서 {up.get('max', 255)}단계까지, 한 단계에 {up.get('seconds', 1):g}초입니다 (rules.upgrade 에서 바꾼다)")
    if "yard" not in design["map"] and on["yard"]:
        out.append("map.yard_why 를 적어 업그레이드 건물을 저마다 제 방에 놓았습니다")
    for slot, (when, _, _) in TEXT.items():
        if slot in design["text"] and not needed(when, on):
            out.append(f"text.{slot} 은 켜지 않은 규칙의 글이라 안 나옵니다")
    return out


def unit_notes(design: dict) -> list[str]:
    """쓸 수는 있지만 게임에서 봐야 하는 유닛. 막지 않고 알린다."""
    import unit_facts
    units, out, rows = design["units"], [], table()
    for r, s in fighters(units).items():
        name = s["unit"]
        if name not in rows:
            continue
        armed = unit_facts.gun(name) or unit_facts.gun(name, "air")
        if name in unit_facts.AMMO:
            out.append(f"{place_of(units, r)}: {name} 의 탄은 맵이 저절로 채웁니다")
        if name == "Zerg Lurker":
            out.append(f"{place_of(units, r)}: 러커는 사람이 손으로 묻어야 때립니다. 컴퓨터가 얻은 것은 못 때립니다")
        if not armed:
            out.append(f"{place_of(units, r)}: {name} 은 무기가 없습니다. 컴퓨터가 얻은 것은 기술을 안 씁니다")
        why = unit_facts.rough(name)
        if why:
            out.append(f"{place_of(units, r)}: 모의가 {name} 의 힘을 잘 못 잽니다({why}). 게임에서 확인하세요")
    if "detector" in units:
        out.append(f"숨는 유닛이 있어 자리마다 탐지 유닛({units['detector']['unit']})을 하나씩 줍니다. 부대와 함께 다니고 다치지 않습니다 (units.detector 에서 바꾼다)")
    for at, name in (("units.core", units.get("core", {}).get("unit")), ("units.depot", depot_of(units) if "depot" in units else None)):
        flags = rows.get(name, {}).get("flags", 0)
        if name in HATCHERIES:
            out.append(f"{at}: {name} 둘레에 크립이 깔리고 라바가 생깁니다. 라바로는 아무것도 못 뽑습니다")
        if at == "units.core" and rows.get(name, {}).get("regenerates_hp"):
            out.append(f"{at}: {name} 은 체력이 저절로 찹니다. 조금씩 깎아서는 안 부서집니다")
        if at == "units.core" and (rows.get(name, {}).get("ground_weapon", 130) < 130 or rows.get(name, {}).get("air_weapon", 130) < 130):
            out.append(f"{at}: {name} 은 스스로 쏘고 그 킬도 주인의 것입니다. 모의에는 안 넣었으니 게임에서 확인하세요")
        if at == "units.depot" and flags & 0x20:
            out.append(f"{at}: {name} 은 떠오를 수 있습니다. 띄우면 미네랄을 못 받습니다")
    lead = units.get("leader", {}).get("unit")
    if lead in rows and (unit_facts.gun(lead) or unit_facts.gun(lead, "air")):
        out.append(f"units.leader: {lead} 은 무기가 있어 피해를 0 으로 두었습니다. 그래도 게임은 한 번에 0.5 씩은 깎습니다")
    if lead in rows and not rows[lead]["flyer"]:
        out.append(f"units.leader: {lead} 은 땅으로 걸어서 물과 벼랑을 못 넘습니다")
    if any(BUILDS.get(b["unit"], ((), ""))[1] == "Zerg Drone" for b in units["build"]):
        out.append("units.build: 드론은 건물을 지으면 사라집니다")
    return out


# --- 닮은 설계 ------------------------------------------------------------------

def alike(design: dict, others: dict[str, dict]) -> Problems:
    """예시나 먼저 만든 맵과 많이 닮았는지. others 는 {이름: 설계}. 뒤집거나 돌린 구도도 같은 것으로 센다."""
    p = Problems("닮은 맵")

    def rooms(d):
        cx, cy, _ = d["map"]["center"]
        far = max(math.hypot(x - cx, y - cy) for x, y in d["map"]["rooms"]) or 1
        return [((x - cx) / far, (y - cy) / far) for x, y in d["map"]["rooms"]]

    def turned(spots, k):
        for x, y in spots:
            x = -x if k & 1 else x
            y = -y if k & 2 else y
            yield (y, x) if k & 4 else (x, y)
    kinds = lambda d, *parts: {s["unit"] for part in parts for s in d["units"][part].values()}
    numbers = lambda d: {(s["unit"], s["hp"], s.get("damage")) for s in fighters(d["units"]).values()}

    def recipes(d):
        roster = d["units"]["heroes"]
        unit = lambda r: roster.get(r, {}).get("unit", r)
        return {(tuple(sorted((unit(r), n) for r, n in m["from"].items())), unit(m["to"])) for m in d["units"]["merges"]}

    def words(node):
        if isinstance(node, str):
            line = "".join(c for c in node if c >= " ")
            return {line} if len(line) > 12 else set()
        return set().union(*map(words, node.values() if isinstance(node, dict) else node)) if isinstance(node, (dict, list)) else set()
    share = lambda a, b: len(a & b) / max(1, len(a))
    for name, other in others.items():
        mine, its = rooms(design), rooms(other)
        same = max(sum(any(math.hypot(a - x, b - y) < .15 for x, y in its) for a, b in turned(mine, k)) for k in range(8)) / len(mine)
        roster = share(kinds(design, "squads"), kinds(other, "squads"))
        heroes = share(kinds(design, "heroes"), kinds(other, "heroes"))
        if len(mine) == len(its):
            p.need(same < .8 or roster < .6 or design["rules"]["spawn"]["kind"] != other["rules"]["spawn"]["kind"], "map.rooms",
                   f"{name} 와 방 자리가 {same:.0%}, 기본 유닛이 {roster:.0%} 같습니다. 구도나 명단을 새로 정하세요")
        got = share(numbers(design), numbers(other))
        p.need(got <= .35 or len(numbers(design)) < 4, "units", f"{name} 와 유닛의 체력과 피해까지 {got:.0%} 같습니다. 수치를 옮기지 말고 이 컨셉에 맞춰 정하세요")
        p.need(len(kinds(design, "heroes")) < 5 or heroes <= .7 or roster <= .7, "units.heroes", f"{name} 와 영웅이 {heroes:.0%}, 기본 유닛이 {roster:.0%} 같습니다")
        both = recipes(design) & recipes(other)
        p.need(len(both) * 2 <= len(recipes(design)) or not both, "units.merges", f"{name} 와 조합식 {len(recipes(design))}개 가운데 {len(both)}개가 같습니다")
        got = share(words(design["text"]), words(other["text"]))
        p.need(got <= .2, "text", f"{name} 와 글이 {got:.0%} 같습니다. 이 맵의 말로 새로 쓰세요")
    return p


def apply_units(design: dict, pairs: list[str]) -> dict:
    """--unit 역할=유닛. 체력과 피해는 그 역할의 값을 이어받고 이름은 unit_names 에서 찾는다."""
    wrong = check_format(design) if pairs else []
    if wrong:
        raise Refused(wrong)
    design = copy.deepcopy(design)
    units = design["units"]
    for pair in pairs:
        role, sep, name = pair.partition("=")
        spot = next((units[g][role] for g in ("squads", "heroes") if role in units[g]),
                    units[role] if role in ("core", "chooser") else None)
        if not sep or spot is None:
            fail(f"--unit {pair}", "역할=유닛 꼴이어야 합니다. 역할: " + ", ".join(named(units)))
        spot["unit"] = name.strip()
        spot.pop("name", None)
    return design


def format_table(rows=None) -> str:
    """NOTES.md 에 넣는 형식 표. rows 를 안 주면 뼈대의 표다."""
    out = ["| 칸 | 꼴 | 폭 | 빼도 되나 | 뜻 |", "|---|---|---|---|---|"]
    for path, kind, low, high, unit, note in FORMAT if rows is None else rows:
        span = "" if low == high == 0 else f"{low}~{high} {unit}".strip()
        out.append(f"| `{path}` | {kind.rstrip('?')} | {span} | {'예' if kind.endswith('?') else ''} | {note} |")
    return "\n".join(out)


if __name__ == "__main__":
    import grades
    import teams
    print(format_table(), format_table(teams.FORMAT), format_table(grades.FORMAT), sep="\n\n")
