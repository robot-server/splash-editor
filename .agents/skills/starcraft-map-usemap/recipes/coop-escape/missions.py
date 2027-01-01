"""섬에서 풀 과제의 종류. 종류마다 정할 것(SPEC)과 그것을 만드는 트리거가 짝을 이룬다.

여기에는 기술만 있다. 자리·유닛·수·시간·글은 모두 설계 파일이 정한다. SPEC 은 설계 검사와
안내(python3 recipe.py --kinds)가 함께 쓰는 표다.
"""
from __future__ import annotations

import rules
from rules import FIGHT, ME, PROPS, SPAWN, SYSTEM, TEAM, trio as heroes

# 유닛 조건: 이름은 unit-stats 의 칸. not 은 안 되는 유닛, min_ 은 그 값 이상, 나머지는 같아야 한다.
GROUND, AIR = {"flyer": False}, {"flyer": True}
# 떠서 다니는 유닛. 마인이 못 알아채 밟고 지나가도 안 튀어나온다
# 다른 건물이나 가스에 붙어야 서는 건물
ATTACHED = ["Terran Comsat Station", "Terran Nuclear Silo", "Terran Control Tower", "Terran Covert Ops", "Terran Physics Lab", "Terran Machine Shop",
            "Terran Refinery", "Zerg Extractor", "Protoss Assimilator"]
# 탄을 채워야 때리는 유닛 → (탄, 한 번에 채우는 수). 섬에서 쓰면 트리거가 채운다
AMMO = {"Protoss Carrier": ("Protoss Interceptor", 8), "Gantrithor (Carrier)": ("Protoss Interceptor", 8),
        "Protoss Reaver": ("Protoss Scarab", 5), "Warbringer (Reaver)": ("Protoss Scarab", 5)}
PYLON = "Protoss Pylon"
HOVER = ["Terran Vulture", "Jim Raynor (Vulture)"]
SHOOTER = {"flyer": False, "min_ground_range": 96, "not": ["Zerg Lurker"]}
# 역할의 셋째 값이 있으면 빼도 되는 역할이다. hero 는 유닛 하나, 또는 여럿을 적은 목록이다(사람마다 다른 유닛).
# 각 줄: what 무엇을 하는 과제, trick 조작의 핵심, roles 역할→(조건, 설명), spots 자리→(최소 개수, 설명), numbers 이름→(최소, 최대, 설명)
SPEC = {
    "barrage": {
        "what": "가운데서 한 발씩 날아오는 폭탄을 피하며 목표를 쏜다",
        "trick": "한 발이 떨어진 직후에 들어가 쏘고, 다음 발이 나오기 전에 사거리 밖으로 뺀다",
        "roles": {"hero": ({"flyer": False, "min_air_range": 96, "min_ground_range": 96}, "공중도 쏘는 지상 유닛"),
                  "target": ({"armed": False}, "공격하지 않는 목표"),
                  "gun": ({"any": ["Protoss Reaver", "Warbringer (Reaver)"]}, "한 발씩 쏘는 포. 스캐럽 한 발만 채워 다시 만든다")},
        "spots": {"den": (1, "목표와 포가 있는 가운데")},
        "numbers": {"period": (30, 90, "한 발의 간격(바퀴)"), "guns": (1, 4, "한 번에 쏘는 수")}},
    "bait": {
        "what": "체력이 계속 차는 알을, 적의 가시를 끌어와 깬다",
        "trick": "알 뒤에 서서 가시가 알을 지나가게 하고 옆으로 비켜 피한다",
        "roles": {"hero": (GROUND, "가시를 끌 지상 유닛"),
                  "target": ({"any": ["Zerg Egg", "Lurker Egg", "Mutalisk Cocoon"]}, "맞기만 하는 알"),
                  "spike": ({"any": ["Zerg Lurker"]}, "묻힌 채로 나타났다 사라진다")},
        "spots": {"nest": (1, "가시가 솟는 곳"), "eggs": (3, "알. 가시 사거리 6 안")},
        "numbers": {"quiet": (18, 80, "가시가 쉬는 바퀴"), "up": (8, 40, "가시가 나와 있는 바퀴"), "spikes": (2, 12, "한 번에 나오는 가시 수")}},
    "chase": {
        "what": "다가가면 달아나는 빠른 적 하나를 몰아서 잡는다",
        "trick": "혼자 붙으면 총에 맞아 죽는다. 다 같이 붙어 지나갈 때 때린다. 서서 쏘기만 해도 비슷해 쉬운 섬이 된다",
        "roles": {"hero": ({"flyer": False, "min_ground_damage": 1}, "빠른 지상 유닛"),
                  "target": (SHOOTER, "달아나며 쏘는 적")},
        "spots": {"den": (1, "적이 처음 있는 곳"), "runs": (4, "달아날 곳. 4~8")},
        "numbers": {"flee": (8, 80, "한 번 달아난 뒤 다시 달아나기까지의 바퀴"), "near": (5, 12, "이만큼 다가가면 달아난다(타일)")}},
    "unseen": {
        "what": "안 보이는 근접 적을 알 옆에서 함께 때려 잡는다",
        "trick": "쏠 수 있는 것은 알뿐이다. 적이 알 옆에 왔을 때 알을 쳐 둘레를 함께 태운다",
        "roles": {"hero": ({"flyer": False, "splash": True, "min_ground_damage": 1, "not": ["Zerg Lurker", "Infested Terran", "Spider Mine"]}, "둘레를 함께 때리는 유닛"),
                  "foe": ({"any": ["Protoss Dark Templar", "Zeratul (Dark Templar)", "Protoss Dark Templar (Hero)"]}, "늘 안 보이는 근접 적"),
                  "helper": ({"any": ["Terran Medic"]}, "늘 무적인 치료 유닛", 0),
                  "dummy": ({"any": ["Zerg Egg", "Lurker Egg"]}, "체력이 계속 차는 알")},
        "spots": {"den": (1, "적이 나오는 곳"), "eggs": (3, "때릴 알")},
        "numbers": {"count": (1, 12, "적의 수"), "foe_hp": (20, 100, "적의 체력 퍼센트")}},
    "bomber": {
        "what": "머리 위로 쫓아와 적을 떨구는 적을 쏘아 떨어뜨린다",
        "trick": "한 명이 끌고 다니고 나머지가 쏜다. 떨어진 적은 붙기 전에 쏜다",
        "roles": {"hero": ({"flyer": False, "min_air_range": 96, "min_ground_range": 96}, "공중과 지상을 모두 쏘는 유닛"),
                  "boss": (AIR, "쫓아오는 적"),
                  "bomb": ({"flyer": False, "min_ground_damage": 1, "max_ground_range": 32}, "떨어지는 근접 적. 인페스티드 테란이면 부딪쳐 터진다")},
        "spots": {"den": (1, "적이 처음 있는 곳")},
        "numbers": {"drop": (12, 80, "떨구는 간격(바퀴)"), "near": (3, 7, "이만큼 가까우면 떨군다(타일)"), "boss_hp": (20, 100, "적의 체력 퍼센트")}},
    "kite": {
        "what": "떼로 달려드는 근접 적을 물러나며 쏜다",
        "trick": "쏘고 물러나기를 되풀이한다. 서서 쏘면 둘러싸인다",
        "roles": {"hero": ({"flyer": False, "min_ground_range": 96}, "사거리가 긴 지상 유닛"),
                  "foe": ({"flyer": False, "min_ground_damage": 1, "max_ground_range": 32}, "달려드는 근접 적"),
                  "mix": ({"flyer": False, "min_ground_damage": 1}, "함께 나오는 다른 적. 수는 mix_count", 0)},
        "spots": {"gates": (1, "적이 나오는 곳")},
        "numbers": {"count": (3, 48, "한 번에 나오는 수"), "waves": (1, 4, "몇 번 나오는지")}},
    "raid": {
        "what": "날아다니는 유닛으로 방공 건물을 하나씩 부순다. 부술 때마다 지원군이 온다",
        "trick": "어느 건물부터 부술지, 언제 다른 모습으로 바꿀지 정한다",
        "roles": {"hero": ({"flyer": True, "min_ground_range": 64}, "지상을 쏘는 공중 유닛"),
                  "gun": ({"any": ["Terran Missile Turret", "Zerg Spore Colony", "Protoss Photon Cannon"]}, "제자리에서 하늘을 쏘는 건물. 포토 캐논이면 power 에 파일런 자리도 적는다")},
        "spots": {"guns": (3, "방공 건물"), "gate": (1, "지원군이 나오는 곳")},
        "numbers": {}},
    "storm": {
        "what": "흩어져 떠다니는 적을 몇 번 안 되는 마법으로 지운다",
        "trick": "모였을 때 써서 아낀다. 마력이 떨어지면 샘에 목숨을 걸 수 있다",
        "roles": {"hero": ({"any": ["Protoss High Templar", "Tassadar (Templar)", "Infested Kerrigan (Infested Terran)"]}, "사이오닉 스톰을 쓰는 유닛"),
                  "foe": ({"flyer": True, "armed": False}, "공격하지 않는 공중 적")},
        "spots": {"den": (1, "적이 나오는 곳"), "well": (1, "마력을 거는 샘")},
        "numbers": {"count": (3, 48, "적의 수"), "odds": (1, 3, "샘이 1/2, 1/4, 1/8 로 성공한다")}},
    "minelay": {
        "what": "빠른 유닛 둘과 마인으로 뭉친 적을 끌어내 잡는다",
        "trick": "마인을 깔고 적을 건드려 그 위로 끌고 온다",
        "roles": {"hero": ({"any": ["Terran Vulture", "Jim Raynor (Vulture)"]}, "마인을 까는 유닛"),
                  "foe": ({"flyer": False, "min_ground_damage": 1, "not": ["Zerg Lurker"]}, "제자리에 뭉쳐 있는 지상 적")},
        "spots": {"den": (1, "적이 뭉친 곳")},
        "numbers": {"count": (2, 30, "적의 수")}},
    "sweep": {
        "what": "땅에 묻힌 마인을, 튀어나오는 순간 쏘아 모두 없앤다",
        "trick": "안 보이는 마인 쪽으로 조금씩 다가간다. 튀어나오면 멈춰서 쏘고, 닿기 전에 뒤로 뺀다",
        "roles": {"hero": ({"flyer": False, "min_ground_range": 96, "not": ["Zerg Lurker", *HOVER]}, "땅을 딛고 걷는 원거리 유닛. 마인 하나에 한 발이면 좋다"),
                  "foe": ({"any": ["Spider Mine"]}, "묻혀서 안 보이는 적의 마인. 3타일 안에 들어오면 튀어나와 쫓아온다")},
        "spots": {"mines": (3, "마인이 묻힌 곳. 시작 자리에서 7타일 넘게")},
        "numbers": {}},
    "towers": {
        "what": "천천히 지나가는 거대한 적의 길목에 미사일 터렛을 지어 떨어뜨린다",
        "trick": "호위기가 때리는 둘레를 피해 앞질러 짓는다",
        "roles": {"hero": ({"any": ["Terran SCV"]}, "터렛을 짓는 유닛"),
                  "boss": ({"flyer": True, "armed": False}, "느리고 단단한 공중 적"),
                  "guard": ({"flyer": True, "min_ground_damage": 1}, "잠깐씩 나타나 둘레를 때리는 무적 호위기")},
        "spots": {"route": (2, "적이 지나는 처음과 끝")},
        "numbers": {"guards": (1, 12, "호위기 수"), "period": (24, 90, "호위기가 나타나는 간격(바퀴)"),
                    "strike": (8, 40, "호위기가 머무는 바퀴"), "boss_hp": (10, 100, "적의 체력 퍼센트")}},
    "brood": {
        "what": "방패가 계속 차는 적을, 유닛을 불려 한꺼번에 쏴서 뚫는다",
        "trick": "변태해서 둘로 늘리는 동안은 못 쏜다. 물결 사이에 늘린다",
        "roles": {"hero": ({"any": ["Zerg Hydralisk", "Hunter Killer (Hydralisk)"]}, "러커로 변태하면 둘로 늘어나는 유닛"),
                  "boss": (AIR, "제자리에 떠 있는 적"),
                  "foe": ({"flyer": True, "min_ground_damage": 1}, "체력 1로 몰려오는 공중 적")},
        "spots": {"den": (1, "적이 떠 있는 곳")},
        "numbers": {"wave": (60, 240, "몰려오는 간격(바퀴)"), "count": (2, 36, "한 번에 오는 수"),
                    "shield": (1, 20, "바퀴마다 되차는 방패 퍼센트"), "boss_hp": (10, 100, "적의 체력 퍼센트"), "cap": (4, 12, "한 사람이 불릴 수 있는 수")}},
    "recall": {
        "what": "못 움직이는 시즈탱크를 아비터로 불러 방마다 있는 굴을 부순다",
        "trick": "적이 나올 방을 보고 탱크를 다른 방으로 불러들인다",
        "roles": {"hero": ({"any": ["Terran Siege Tank (Siege Mode)", "Edmund Duke (Siege Mode)"]}, "제자리에서 쏘는 탱크"),
                  "helper": ({"any": ["Protoss Arbiter", "Danimoth (Arbiter)"]}, "리콜하는 유닛"),
                  "target": ({"building": True, "armed": False, "not": ATTACHED}, "방마다 있는 건물. 적이 여기서 나온다"),
                  "omen": ({}, "적이 나올 방에서 먼저 터지는 그림. 만들자마자 죽인다. 안 적으면 오버로드", 0),
                  "foe": ({"flyer": False, "min_ground_damage": 1, "max_ground_range": 32}, "굴에서 나오는 근접 적")},
        "spots": {"nests": (3, "굴. 3~4. 서로 13타일 넘게"), "mouths": (3, "그 방에서 적이 나오는 곳. 굴과 같은 차례")},
        "numbers": {"gap": (15, 60, "적이 나온 뒤 쉬는 바퀴"), "warn": (12, 40, "나올 방을 알리고 나오기까지의 바퀴"), "count": (1, 16, "한 번에 나오는 수")}},
    "ace": {
        "what": "조금씩 이어서 날아오는 공중 적을 떨군다",
        "trick": "날아가며 돌아서서 쏜다. 멈추면 맞는다",
        "roles": {"hero": ({"flyer": True, "min_air_range": 96}, "공중을 쏘는 공중 유닛"),
                  "foe": ({"flyer": True, "min_air_damage": 1}, "공중 적. 스커지면 부딪쳐 터진다")},
        "spots": {"gates": (1, "적이 나오는 곳. 1~4")},
        "numbers": {"total": (5, 80, "모두 떨굴 수"), "alive": (1, 10, "동시에 떠 있는 수")}},
    "shelling": {
        "what": "찍힌 칸에 폭격이 떨어지는 동안 시계가 0 이 될 때까지 살아남는다",
        "trick": "표시가 뜨면 그 칸에서 나와 이미 터진 칸으로 옮긴다",
        "roles": {"hero": (GROUND, "피해 다닐 지상 유닛"), "mark": ({"armed": False}, "떨어질 자리에 먼저 서는 표시. 무적이고 아무것도 안 한다"),
                  "boom": ({}, "터지는 그림. 만들자마자 죽인다")},
        "spots": {"cells": (2, "폭격이 떨어지는 칸의 가운데")},
        "numbers": {"wide": (2, 9, "칸 하나의 너비(타일)"), "tall": (2, 9, "칸 하나의 높이(타일)"), "warn": (10, 60, "표시가 뜨고 터지기까지의 바퀴"), "rest": (2, 60, "터진 뒤 다음 표시까지의 바퀴")}},
    "run": {
        "what": "오가는 것에 닿지 않고 끝까지 간다. 한 명만 닿아도 깨진다",
        "trick": "지나간 바로 뒤를 따라 들어간다. 다 같이 가지 말고 한 명씩 틈을 본다",
        "roles": {"hero": (GROUND, "달릴 지상 유닛"), "foe": ({"armed": False}, "정해진 길을 오가는 것. 무적이고 닿으면 죽는다")},
        "spots": {"exit": (1, "닿으면 깨지는 곳"), "lanes": (2, "오가는 길의 두 끝을 차례로: [x1, y1], [x2, y2], … 짝마다 하나. 길끼리 겹치지 않게")},
        "numbers": {"touch": (1, 4, "닿으면 죽는 너비(타일)")}},
}
# 종류마다 어렵고 쉬움을 바꾸는 칸, 걸리는 시간을 바꾸는 칸. 거절할 때 어디를 고칠지 알려 준다.
KNOBS = {
    "barrage": ("guns, period, stats 의 hero.hp", "target_hp"), "bait": ("spikes, up, stats 의 hero.hp", "eggs 의 수, quiet"),
    "chase": ("target_hp, squad, stats 의 hero.hp", "target_hp, near"), "unseen": ("count, squad, stats 의 hero.hp", "foe_hp, count"),
    "bomber": ("bombs, drop, near, squad, stats 의 hero.hp", "boss_hp"), "kite": ("count, waves, land(크게 돌 고리), stats 의 hero.hp", "count, waves"),
    "raid": ("relief 의 count, target_hp, squad, stats 의 hero.hp", "target_hp, guns 의 수"), "storm": ("count, squad, odds", "count, stats 의 foe.hp"),
    "minelay": ("count, stats 의 foe.hp", "count"), "towers": ("guards, strike, stats 의 터렛 hp", "boss_hp"),
    "sweep": ("mines 의 수와 사이, stats 의 hero.hp", "mines 의 수"),
    "brood": ("count, wave, shield, stats 의 hero.hp", "boss_hp, cap"), "recall": ("count, warn, target_hp", "target_hp, gap"),
    "ace": ("alive, stats 의 hero.hp", "total"),
    "shelling": ("warn, rest, wide, drops 한 줄의 칸 수", "limit"), "run": ("lanes 의 수, touch, squad", "exit 를 가까이"),
}
# 과제에 꼭 필요한 기술과 생산. 방마다 사람이 지어 두는 건물은 room.build 에 놓는다.
TECHS = {"storm": (19,), "minelay": (3,), "recall": (21,), "unseen": (34,), "brood": (32,)}
BUILDINGS = {"towers": "Terran Engineering Bay", "raid": "Zerg Greater Spire"}
FOOT = {"Terran Engineering Bay": (4, 3), "Zerg Greater Spire": (2, 2)}
MORPHS = ("Zerg Guardian", "Zerg Devourer")
LURKER, LURKER_EGG, COCOON = "Zerg Lurker", "Lurker Egg", "Mutalisk Cocoon"
MINE, TURRET, SUICIDER = "Spider Mine", "Terran Missile Turret", "Infested Terran"
FLOWS = ("burst", "drip", "turns")           # 적이 나오는 방식: 한꺼번에, 쉬지 않고 조금씩, 문마다 차례로
FLYING = ("raid", "ace", "recall")           # 물 위로 나갈 수 있어 울타리가 필요한 과제
# 모의로 못 재는 과제와 까닭. 막지 않고, 못 쟀다고 알려 주기만 한다
UNMEASURED = {"sweep": "마인이 튀어나와 달려드는 짧은 순간에 누가 먼저 쏘는지는 모의에 없다"}
# 사람이 늘면 느는 것: 나오는 적의 수. 과제 → 칸 → 수를 하나만 적었을 때 가득 찼을 때까지 몇 배가 되나.
# 플레이어가 받는 것, 적의 체력과 공격력, 시간은 사람 수에 따라 바꾸지 않는다.
PARTY = {"barrage": {"guns": 2, "bosses": 2}, "bait": {"spikes": 2}, "unseen": {"count": 3}, "bomber": {"bombs": 2, "bosses": 2}, "kite": {"count": 3, "mix_count": 3}, "raid": {"relief": 4},
         "storm": {"count": 3}, "minelay": {"count": 3}, "towers": {"guards": 2, "bosses": 2}, "brood": {"count": 2, "bosses": 2}, "recall": {"count": 3}, "ace": {"total": 3, "alive": 2}}
LIMITS = {"bosses": (1, 4), "bombs": (1, 6), "mix_count": (1, 20), "relief": (1, 12)}      # numbers 에 없는 칸의 폭
CROWD = {"bait": "eggs", "raid": "guns", "recall": "nests", "sweep": "mines"}       # [x, y, 몇 명부터] 로 적어 여럿일 때만 더 세울 수 있는 자리
# 원본처럼 맵에 미리 놓는 것: 과제 → (역할, 자리, 주인). 알은 트리거로 만들 수 없고(units.dat 의 staredit_avail), 건물은 크립이
# 없거나 주인이 안 가 본 땅이면 트리거로 못 세운다(OpenBW 의 can_place_building). 섬에 들어갈 때 무적을 풀고 남는 것만 치운다
LAID = {"bait": ("target", "eggs", PROPS), "unseen": ("dummy", "eggs", PROPS), "raid": ("gun", "guns", SYSTEM), "recall": ("target", "nests", SYSTEM)}
SUICIDE, WANDER = 'Run AI Script("SuiR")', 'Run AI Script At Location("JYDg", "{}")'



def heads(d: dict, m: dict, key: str, value=None) -> list[int]:
    """사람 수마다(1명부터) 나오는 적의 수. 보정을 껐으면 몇 명이 하든 가득 찼을 때의 수다. 적의 수가 아닌 칸은 늘 같다."""
    n, grow = d["players"], PARTY.get(m["kind"], {}).get(key)
    value = m.get(key, 1) if value is None else value
    if grow is None:
        return [value] * n
    if isinstance(value, int):
        low, high = LIMITS.get(key) or SPEC[m["kind"]]["numbers"][key][:2]
        value = [value, max(value, min(high, round(value * grow)))]
    rows = rules.scale(value, n)
    return rows if d.get("scaling", True) else [rows[-1]] * n


def stands(d: dict, spots) -> list[tuple[list, int]]:
    """(자리, 몇 명부터). 보정을 껐으면 모두 선다."""
    return [(p, least if d.get("scaling", True) else 1) for p, least in placed(spots)]


def laid(m: dict) -> str | None:
    """맵에 미리 놓는 유닛의 이름. 없으면 None."""
    return m["units"].get(LAID[m["kind"]][0]) if m["kind"] in LAID else None


def eyes(m: dict) -> list[tuple[float, float]]:
    """섬을 밝힐 리빌러 자리(섬 안 타일). 시야가 10타일이라 16타일 안에 하나씩이면 땅이 다 보인다."""
    (w, h), out = m["size"], []
    nx, ny = -(-w // 16), -(-h // 16)
    for j in range(ny):
        out += [((i + .5) * w / nx, (j + .5) * h / ny) for i in range(nx)]
    return out


def names(m: dict) -> list[str]:
    """이 섬의 역할에 적힌 유닛 모두"""
    return [u for v in m["units"].values() for u in (v if isinstance(v, list) else [v])]


def forms(m: dict) -> list[str]:
    """사람이 살아 있다고 볼 유닛. 모두 없으면 섬에서 전멸한 것이다. 못 싸우는 유닛(support)만 남아도 전멸이다."""
    more = {"brood": [LURKER, LURKER_EGG], "raid": [*m.get("morph", []), COCOON] if m.get("morph") else []}
    return [u for u in dict.fromkeys(heroes(m)) if u not in m.get("support", [])] + more.get(m["kind"], [])


def ours(m: dict) -> list[str]:
    """섬을 떠날 때 사람에게서 거둘 유닛"""
    more = {"minelay": [MINE], "towers": [TURRET]}.get(m["kind"], [])
    return list(dict.fromkeys([*forms(m), *heroes(m), *more, *([m["units"]["helper"]] if "helper" in m["units"] else [])]))


def theirs(m: dict) -> list[str]:
    """섬을 떠날 때 P7, P8 에게서 거둘 유닛. 다시 하려면 남은 것이 없어야 한다. 미리 놓은 것은 다시 만들 수 없어 그대로 둔다."""
    return sorted(({u for r, u in m["units"].items() if r not in ("hero", "helper")} | {r["unit"] for r in m.get("relief", [])}) - {laid(m)})


def loaded(m: dict) -> list[tuple[str, str]]:
    """탄을 채워 줘야 하는 (주인, 유닛). barrage 의 포는 한 발씩 따로 채운다."""
    mine = [(TEAM, u) for u in heroes(m)]
    foes = [(SYSTEM, u) for r, u in m["units"].items() if r not in ("hero", "helper") and (m["kind"], r) != ("barrage", "gun")] + [(SYSTEM, r["unit"]) for r in m.get("relief", [])]
    return [x for x in dict.fromkeys(mine + foes) if x[1] in AMMO]


def makes(m: dict) -> list[str]:
    """사람이 직접 만들 수 있어야 하는 유닛"""
    return {"towers": [TURRET], "brood": [LURKER], "raid": m.get("morph", [])}.get(m["kind"], [])


def prey(m: dict) -> list[str]:
    """폭격(strike) 으로 지울 수 있는 적. 목표 하나를 잡는 섬에는 없다."""
    return [m["units"][r] for r in ("foe", "mix", "bomb") if r in m["units"] and m["kind"] != "run"] + [r["unit"] for r in m.get("relief", [])]


class Mission:
    """섬 하나의 트리거. r 은 rules.Rules, n 은 섬 번호(설계에 적은 차례, 1부터)."""

    def __init__(self, r, n: int, m: dict):
        self.r, self.n, self.m, self.u = r, n, m, m["units"]
        self.men = heroes(m)[0] if len(heroes(m)) == 1 else "Men"
        self.F = [r.is_("phase", FIGHT), r.is_("stage", n)]
        self.S = [r.is_("phase", SPAWN), r.is_("stage", n)]
        self.zone, self.start = self.at("zone"), self.at("start")

    def at(self, spot):
        return f"s{self.n} {spot}"

    def create(self, role, n, spot, owner=SYSTEM):
        return f'Create Unit("{owner}", "{self.u.get(role, role)}", {n}, "{self.at(spot)}")'

    def many(self, key, value=None):
        return heads(self.r.d, self.m, key, value)

    def few(self, role, n=0, owner=SYSTEM):
        where = self.zone if role in ("gun", "target") else "Anywhere"
        return f'Bring("{owner}", "{self.u[role]}", "{where}", At most, {n})'

    def order(self, role, src, dst, how):
        return f'Order("{SYSTEM}", "{self.u[role]}", "{self.at(src)}", "{self.at(dst)}", {how})'

    def follow(self, who, unit, spot):
        return f'Move Location("{who}", "{unit}", "{self.zone}", "{self.at(spot)}")'

    def hp(self, role, pct, spot="zone", owner=SYSTEM):
        return f'Modify Unit Hit Points("{owner}", "{self.u[role]}", {pct}, 0, "{self.at(spot)}")'

    def shield(self, role, pct):
        return f'Modify Unit Shield Points("{SYSTEM}", "{self.u[role]}", {pct}, 0, "{self.zone}")'

    def safe(self, who, role):
        return f'Set Invincibility("{who}", "{self.u[role]}", "{self.zone}", enabled)'

    def tick(self, *actions):
        self.r.sys(self.F, list(actions))

    def every(self, var, ticks, actions, more=()):
        """var 를 하나씩 줄이다 0 이 되면 actions 를 하고 ticks 로 되감는다."""
        self.r.sys(self.F + [self.r.is_(var, 0), *more], [*actions, self.r.set_(var, ticks)])

    def down(self, *names):
        self.tick(*[self.r.put(v, "Subtract", 1) for v in names])

    def spawn(self, role, key, spot):
        """사람 수에 맞는 수를 만든다."""
        self.r.by_party(self.S, self.many(key), lambda c: [self.create(role, c, spot)])

    def boss(self, role, spot, pct=100):
        """큰 적을 만들고 체력을 정한다. 혼자면 하나고, 여럿이면 하나 더 나올 수 있다(bosses)."""
        self.r.by_party(self.S, self.many("bosses"), lambda c: [self.create(role, c, spot), self.hp(role, pct, spot)])

    def open(self, spot):
        """미리 놓은 것을 깨운다. 사람이 모자라 안 쓰는 것은 치우고, 무적을 풀고, 체력을 정한다. 다시 할 때 부서진 것은 부서진 채다."""
        (role, key, owner), d = LAID[self.m["kind"]], self.r.d
        spots = stands(d, self.m[key])
        for least in sorted({n for _p, n in spots if n > 1}):
            self.r.sys(self.S + [self.r.var("party", "At most", least - 1)], [f'Remove Unit At Location("{owner}", "{self.u[role]}", All, "{self.at(f"{spot}{i}")}")' for i, (_p, n) in enumerate(spots, 1) if n == least])
        if owner == SYSTEM:
            self.r.sys(self.S, [f'Set Invincibility("{owner}", "{self.u[role]}", "{self.zone}", disabled)', *([self.hp(role, self.m["target_hp"])] if "target_hp" in self.m else [])])

    def stand(self, role, key, spot, owner=SYSTEM):
        """자리마다 하나씩 세운다. 섬에 들어올 때마다 새로 세우므로 졌다가 다시 해도 처음과 같다."""
        spots = stands(self.r.d, self.m[key])
        for least in sorted({n for _p, n in spots}):
            self.r.sys(self.S + ([self.r.var("party", "At least", least)] if least > 1 else []),
                       [self.create(role, 1, f"{spot}{i}", owner) for i, (_p, n) in enumerate(spots, 1) if n == least])

    def rush(self, ticks=30):
        self.every("ai", ticks, [SUICIDE])
        self.down("ai")

    def build(self) -> list[str]:
        """트리거를 넣고, 이 섬을 끝내는 조건을 돌려준다."""
        ammo = loaded(self.m)
        if ammo:
            self.every("feed", 24, [f'Modify Unit Hanger Count("{owner}", "{unit}", {AMMO[unit][1]}, 0, "{self.zone}")' for owner, unit in ammo])
            self.down("feed")
        return getattr(self, "kind_" + self.m["kind"])()

    # --- 종류 ---
    def kind_barrage(self):
        r, m = self.r, self.m
        self.boss("target", "den", m.get("target_hp", 100))
        self.down("m1")
        r.by_party(self.F + [r.is_("m1", 0)], self.many("guns"), lambda c: [
            f'Remove Unit("{SYSTEM}", "{self.u["gun"]}")', self.create("gun", c, "den"), self.safe(SYSTEM, "gun"),
            f'Modify Unit Hanger Count("{SYSTEM}", "{self.u["gun"]}", 1, 0, "{self.at("den")}")', r.set_("m1", m["period"])])
        return [self.few("target")]

    def kind_bait(self):
        r, m = self.r, self.m
        self.open("egg")
        self.tick(self.hp("target", 100, owner=PROPS), r.put("m1", "Add", 1))
        r.by_party(self.F + [r.is_("m1", m["quiet"])], self.many("spikes"), lambda c: [
            f'Create Unit with Properties("{SYSTEM}", "{self.u["spike"]}", {c}, "{self.at("nest")}", 1)'])
        r.sys(self.F + [r.var("m1", "At least", m["quiet"] + m["up"])],
              [f'Remove Unit("{SYSTEM}", "{self.u["spike"]}")', r.set_("m1", 0)])
        return [self.few("target", owner=PROPS)]

    def kind_chase(self):
        r, m = self.r, self.m
        self.boss("target", "den", m.get("target_hp", 100))
        self.down("m1")
        self.tick(self.follow(SYSTEM, self.u["target"], "near"), *r.shuffle(3))
        close = f'Bring("{TEAM}", "{self.men}", "{self.at("near")}", At least, 1)'
        for k in range(8):
            for step in (0, 1):              # 이미 그 자리에 있으면 다음 자리로 간다
                run = f"run{(k + step) % len(m['runs']) + 1}"
                r.sys(self.F + [r.is_("m1", 0), close, *r.pick(3, k), f'Bring("{SYSTEM}", "{self.u["target"]}", "{self.at(run)}", At most, 0)'],
                      [self.order("target", "near", run, "move"), r.set_("m1", 999)])
        r.sys(self.F + [r.is_("m1", 999)], [r.set_("m1", m["flee"])])
        r.sys(self.F + [r.is_("m1", 0)], [self.order("target", "near", "near", "patrol"), r.set_("m1", 4)])
        return [self.few("target")]

    def kind_unseen(self):
        r, m = self.r, self.m
        self.open("egg")
        self.spawn("foe", "count", "den")
        r.sys(self.S, [self.hp("foe", m["foe_hp"], "den")])
        self.tick(self.hp("dummy", 100, owner=PROPS), self.shield("foe", 0), *([self.safe(TEAM, "helper")] if "helper" in self.u else []))
        self.rush()
        return [self.few("foe")]

    def kind_bomber(self):
        r, m = self.r, self.m
        self.boss("boss", "den", m["boss_hp"])
        self.down("m1", "m2")
        self.tick(self.follow(SYSTEM, self.u["boss"], "near"))
        self.every("m2", 15, [self.follow(TEAM, self.men, "hunt"), self.order("boss", "zone", "hunt", "move")])
        close = f'Bring("{TEAM}", "{self.men}", "{self.at("near")}", At least, 1)'
        r.by_party(self.F + [r.is_("m1", 0), close], self.many("bombs"), lambda c: [
            self.create("bomb", c, "near"), *([self.hp("bomb", 1, "near")] if self.u["bomb"] == SUICIDER else []), r.set_("m1", m["drop"])])
        return [self.few("boss")]

    def kind_kite(self):
        r, m = self.r, self.m
        gates, flow = len(m["gates"]), m.get("flow", "burst")
        sizes = r.cases(self.many("count"), self.many("mix_count") if "mix" in self.u else [0] * len(r.people))

        def pour(c, mix, only=None):
            """문 하나(only)나 모든 문에 나눠 낸다. 섞는 적은 맨 뒤 문부터 붙인다."""
            out = []
            for role, total in (("foe", c), ("mix", mix)):
                if role in self.u and total:
                    share = [total * (i == only) for i in range(gates)] if only is not None else [(total + i) // gates for i in range(gates)][::1 if role == "foe" else -1]
                    out += [self.create(role, k, f"gate{i}") for i, k in enumerate(share, 1) if k]
            return out
        clear = [self.few("foe", 1)] + ([self.few("mix", 1)] if "mix" in self.u else [])
        done = [self.few("foe"), *([self.few("mix")] if "mix" in self.u else [])]
        self.down("m2")
        if flow == "drip":                   # 쉬지 않고 하나씩. 문은 차례로 돈다
            for size, (c, mix) in sizes:
                each = c * m["waves"]
                for i in range(gates):
                    r.sys(self.F + size + [r.is_("m2", 0), r.is_("m3", i), r.var("m1", "At most", each - 1)],
                          [self.create("foe", 1, f"gate{i + 1}"), r.put("m1", "Add", 1), r.set_("m2", m["gap"]), r.set_("m3", (i + 1) % gates)])
                for k in range(1, mix + 1):
                    r.sys(self.F + size + [r.is_("m1", max(1, each * k // mix)), r.is_("m2", m["gap"])], [self.create("mix", 1, f"gate{(k - 1) % gates + 1}")])
                r.sys(self.F + size + [r.var("m1", "At least", each)], [r.set_("blast", 1)])
            self.rush(10)
            return done + [r.is_("blast", 1)]
        for only in range(gates) if flow == "turns" else [None]:
            when = [r.is_("m1", w) for w in range(m["waves"]) if w % gates == only] if flow == "turns" else [r.var("m1", "At most", m["waves"] - 1)]
            for w in when:
                for size, (c, mix) in sizes:
                    r.sys(self.F + size + [w, *clear, r.is_("m2", 0)], pour(c, mix, only) + [r.put("m1", "Add", 1), r.set_("m2", 12)])
        self.rush(10)
        return done + [r.is_("m1", m["waves"]), r.is_("m2", 0)]

    def kind_raid(self):
        r, m = self.r, self.m
        self.open("gun")
        for i, wave in enumerate(sorted(m.get("relief", []), key=lambda w: -w["left"])):
            r.by_party(self.F + [r.is_("m3", i), r.var("beat", "At least", 12), self.few("gun", wave["left"])], self.many("relief", wave["count"]),
                       lambda c, w=wave, i=i: ([self.create(w["unit"], c, "gate")] if c else []) + [r.set_("m3", i + 1)])
        if m.get("morph"):
            r.people_(self.F, [f'Set Resources("{ME}", Set To, 150, ore)', f'Set Resources("{ME}", Set To, 100, gas)'])
        self.rush()
        return [self.few("gun")]

    def kind_storm(self):
        r, m = self.r, self.m
        hero = heroes(m)[0]
        r.people_(self.S, [f'Modify Unit Energy("{ME}", "{hero}", 100, 0, "{self.start}")'])
        self.spawn("foe", "count", "den")
        self.every("ai", 30, [WANDER.format(self.zone)])
        self.down("ai")
        self.tick(*r.shuffle(m["odds"]))
        here = [*self.F, f'Bring("{ME}", "{hero}", "{self.at("well")}", At least, 1)']
        r.people_(here + r.pick(m["odds"], 0), [
            f'Move Unit("{ME}", "{hero}", All, "{self.at("well")}", "{self.start}")',
            f'Modify Unit Energy("{ME}", "{hero}", 100, 0, "{self.zone}")', r.text("well_good"), r.wav("good")])
        r.people_(here, [f'Kill Unit At Location("{ME}", "{hero}", All, "{self.at("well")}")', r.text("well_bad"), r.wav("bad")])
        return [self.few("foe")]

    def kind_minelay(self):
        self.spawn("foe", "count", "den")
        return [self.few("foe")]

    def kind_sweep(self):
        """마인은 만들고 2.5초쯤 뒤 스스로 묻힌다. 묶여 있는 사람은 무적이라 그동안은 안 쫓아온다. 터져서 없어진 것도 센다."""
        self.stand("foe", "mines", "mine")
        return [self.few("foe")]

    def kind_towers(self):
        r, m = self.r, self.m
        self.boss("boss", "route1", m["boss_hp"])
        r.sys(self.F + [r.is_("beat", 1)], [self.order("boss", "zone", "route2", "move")])
        self.tick(self.follow(SYSTEM, self.u["boss"], "near"), r.put("m1", "Add", 1))
        r.people_(self.F, [f'Set Resources("{ME}", Set To, {m["cost"]}, ore)'])
        r.by_party(self.F + [r.is_("m1", m["period"])], self.many("guards"), lambda c: [
            self.create("guard", c, "near"), self.safe(SYSTEM, "guard"), self.order("guard", "zone", "near", "attack")])
        r.sys(self.F + [r.var("m1", "At least", m["period"] + m["strike"])], [f'Remove Unit("{SYSTEM}", "{self.u["guard"]}")', r.set_("m1", 0)])
        return [self.few("boss")]

    def kind_brood(self):
        r, m = self.r, self.m
        hero = heroes(m)[0]
        self.boss("boss", "den", m["boss_hp"])
        self.tick(self.shield("boss", m["shield"]))
        self.tick(self.order("boss", "zone", "den", "move"),
                  self.follow(TEAM, hero, "hunt"))
        r.people_(self.F, [f'Set Resources("{ME}", Set To, 50, ore)', f'Set Resources("{ME}", Set To, 100, gas)'])
        for i, p in enumerate(r.people, 1):
            hatch = f's{self.n} hatch{i}'
            for full in (True, False):       # 상한에 닿으면 도로 하나만 준다
                r.human.append(r.trig([p], self.F + [f'Command("{ME}", "{LURKER}", At least, 1)',
                                                     f'Command("{ME}", "{hero}", {"At least" if full else "At most"}, {m["cap"] - (1 if full else 2)})'],
                                      [f'Move Location("{ME}", "{LURKER}", "{self.zone}", "{hatch}")',
                                       f'Remove Unit At Location("{ME}", "{LURKER}", 1, "{hatch}")',
                                       f'Create Unit("{ME}", "{hero}", {1 if full else 2}, "{hatch}")']))
        self.down("m1")
        r.sys(self.F + [r.is_("beat", 1)], [r.set_("m1", m["wave"])])
        r.by_party(self.F + [r.is_("m1", 0)], self.many("count"), lambda c: [
            self.create("foe", c, "den"), self.hp("foe", 1), self.shield("foe", 0),
            self.order("foe", "zone", "hunt", "attack"), r.set_("m1", m["wave"])])
        self.rush()
        return [self.few("boss")]

    def kind_recall(self):
        r, m = self.r, self.m
        rooms, omen = len(m["nests"]), self.u.get("omen", "Zerg Overlord")
        self.open("nest")
        self.tick(r.put("m1", "Add", 1), *r.shuffle(2))
        a, b = m["gap"], m["gap"] + m["warn"]
        for k in range(4):                   # 방을 고르고 그 자리에서 피를 튀겨 알린다
            room = k % rooms + 1
            r.sys(self.F + [r.is_("m1", a), *r.pick(2, k)], [r.set_("m2", room), f'Remove Unit("{SYSTEM}", "{self.u["foe"]}")', self.create(omen, 1, f"mouth{room}", PROPS),
                                                             f'Kill Unit("{PROPS}", "{omen}")', r.news("room")])
        for i in range(1, rooms + 1):
            r.people_(self.F + [r.is_("m1", a + 2), r.is_("m2", i)], [f'Minimap Ping("{self.at(f"mouth{i}")}")'])
            r.by_party(self.F + [r.is_("m1", b), r.is_("m2", i)], self.many("count"), lambda c, i=i: [
                self.create("foe", c, f"mouth{i}"), self.order("foe", f"mouth{i}", f"nest{i}", "patrol")])
        r.sys(self.F + [r.var("m1", "At least", b + 1)], [r.set_("m1", 0)])
        return [self.few("target")]

    def kind_ace(self):
        r, m = self.r, self.m
        gates, bits = len(m["gates"]), 2
        self.tick(*r.shuffle(bits), r.put("m2", "Subtract", 1))
        for size, (total, alive) in r.cases(self.many("total"), self.many("alive")):
            for k in range(4):
                r.sys(self.F + size + [r.is_("m2", 0), r.var("m1", "At most", total - 1), self.few("foe", alive - 1), *r.pick(bits, k)],
                      [self.create("foe", 1, f"gate{k % gates + 1}"), r.put("m1", "Add", 1), r.set_("m2", 3)])
            r.sys(self.F + size + [r.var("m1", "At least", total)], [r.set_("m3", 1)])
        self.rush(12)
        return [self.few("foe"), r.is_("m3", 1), r.is_("m2", 0)]

    def kind_shelling(self):
        """m1 은 박자, m2 는 떨어질 묶음(1부터), m3 은 다음에 볼 묶음. 터지는 순간은 blast 로 알려 사람마다 저를 지운다."""
        r, m = self.r, self.m
        drops, end = m["drops"], m["rest"] + m["warn"]
        mark, boom = (f'"{SYSTEM}", "{self.u[k]}"' for k in ("mark", "boom"))
        self.tick(r.put("m1", "Add", 1), *r.shuffle(3))
        for i, cells in enumerate(drops, 1):
            show = [r.set_("m2", i), *[self.create("mark", 1, f"cell{c}") for c in cells], self.safe(SYSTEM, "mark")]
            begin = self.F + [r.is_("m1", m["rest"]), r.is_("m2", 0)]
            if m.get("order", "turn") == "turn":
                r.sys(begin + [r.is_("m3", i - 1)], [*show, r.set_("m3", i % len(drops))])
            else:
                for k in range(8):
                    if k % len(drops) == i - 1:
                        r.sys(begin + r.pick(3, k), show)
            r.sys(self.F + [r.is_("m1", end), r.is_("m2", i)], [f"Remove Unit({mark})", *[self.create("boom", 1, f"cell{c}") for c in cells], f"Kill Unit({boom})", r.set_("blast", i)])
            for c in cells:
                r.people_(self.F + [r.is_("blast", i), f'Deaths("{ME}", "{r.GUARD}", Exactly, 0)'], [f'Kill Unit At Location("{ME}", "Men", All, "{self.at(f"cell{c}")}")'])
        r.sys(self.F + [r.var("m1", "At least", end + 2)], [r.set_("m1", 0), r.set_("m2", 0), r.set_("blast", 0)])
        return ["Countdown Timer(At most, 0)", r.var("beat", "At least", 24)]

    def kind_run(self):
        r, m = self.r, self.m
        ends = [p for p, _ in placed(m["lanes"])]
        for i in range(1, len(ends) // 2 + 1):
            r.sys(self.S, [self.create("foe", 1, f"turn{i}"), self.safe(SYSTEM, "foe")])
            r.sys(self.F + [r.is_("beat", 1)], [self.order("foe", f"lane{i}", f"back{i}", "patrol")])
            self.tick(f'Move Location("{SYSTEM}", "{self.u["foe"]}", "{self.at(f"lane{i}")}", "{self.at(f"post{i}")}")')
            r.people_(self.F + [r.var("beat", "At least", 3), f'Bring("{ME}", "Men", "{self.at(f"post{i}")}", At least, 1)', f'Deaths("{ME}", "{r.GUARD}", Exactly, 0)'],
                      [f'Kill Unit At Location("{ME}", "Men", All, "{self.at(f"post{i}")}")'])
        return [f'Bring("{TEAM}", "Men", "{self.at("exit")}", At least, 1)', r.var("beat", "At least", 12)]


def halls(d: dict) -> list[tuple[str, int, list]]:
    """기술 방에 미리 짓는 요구 건물: (건물, 주인, 자리). 자리가 모자라면 None 이다."""
    need = dict.fromkeys(BUILDINGS[m["kind"]] for m in d["missions"] if m["kind"] in BUILDINGS and (m["kind"] != "raid" or m.get("morph")))
    slots = iter(d.get("room", {}).get("build", []))
    return [(name, p, next(slots, None)) for name in need for p in range(1, d["players"] + 1)]


def placed(spots) -> list[tuple[list, int]]:
    """[x, y] 또는 [x, y, 몇 명부터] 를 (자리, 몇 명부터) 로 바꾼다."""
    return [(p[:2], p[2] if len(p) > 2 else 1) for p in spots]
