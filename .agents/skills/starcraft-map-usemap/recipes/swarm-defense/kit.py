"""게임에서 정해진 것들의 표. 맵 내용은 하나도 없다.

사거리, 이동 속도, 공격 간격은 맵 설정으로 못 바꾸므로 여기 값으로 모의한다. 피해, 체력, 값은 설계가 정한다.
"""

FRAMES = 1000 / 42            # Fastest 1초의 프레임 수
CYCLE = 31 / FRAMES           # 트리거가 한 바퀴 도는 시간(초). 하이퍼 트리거를 쓰지 않는다
CLOCK = .672                  # Countdown Timer 와 Elapsed Time 의 1 은 실제로 이만큼(초)

RACES = ("terran", "zerg", "protoss")
RACE_KO = {"terran": "테란", "zerg": "저그", "protoss": "프로토스"}
WORKER = {"terran": "Terran SCV", "zerg": "Zerg Drone", "protoss": "Protoss Probe"}
HALL = {"terran": "Terran Command Center", "zerg": "Zerg Hatchery", "protoss": "Protoss Nexus"}
SUPPLY = {"terran": "Terran Supply Depot", "zerg": "Zerg Overlord", "protoss": "Protoss Pylon"}
GAS = {"terran": "Terran Refinery", "zerg": "Zerg Extractor", "protoss": "Protoss Assimilator"}

# 싸우는 유닛. need: 뽑는 곳과 있어야 하는 건물, reach: (땅, 하늘) 사거리 타일(사거리 업그레이드가 된 값), beat: 공격 간격(프레임),
# kind: 피해 형식, area: 한 대가 덮는 넓이(제곱 타일, 0 이면 하나만), road: 길 위에 서야 때린다, chase: 길 위에서 적을 쫓으며 때리는 길이(타일, 어림), gun: 피해를 적는 유닛,
# spell: 마법만 쓰는 유닛이 처음부터 아는 기술(모의에 안 셈), twin: 라바 하나에서 나오는 수, hits: 한 번에 때리는 수, kids: 안에 든 유닛 수(맵 유닛 수에 들어간다), still: 건물이라 인구를 안 쓴다
ARMS = {
    "Terran Marine": dict(race="terran", need=["Terran Barracks"], reach=(5, 5), beat=15, kind="일반"),
    "Terran Firebat": dict(race="terran", need=["Terran Barracks", "Terran Academy"], reach=(1, 0), beat=22, kind="진동", area=1.6, road=True, chase=5),
    "Terran Vulture": dict(race="terran", need=["Terran Factory"], reach=(5, 0), beat=30, kind="진동"),
    "Terran Goliath": dict(race="terran", need=["Terran Factory", "Terran Armory"], reach=(6, 8), beat=22, kind="일반", air_kind="폭발", air_hits=2),
    "Terran Siege Tank (Tank Mode)": dict(race="terran", need=["Terran Factory", "Terran Machine Shop"], reach=(12, 0), beat=75, kind="폭발", area=3.2),
    "Terran Wraith": dict(race="terran", need=["Terran Starport"], reach=(5, 5), beat=30, kind="일반", air_kind="폭발"),
    "Terran Valkyrie": dict(race="terran", need=["Terran Starport", "Terran Control Tower", "Terran Armory"], reach=(0, 6), beat=64, kind="폭발", area=5.0, hits=8),
    "Terran Battlecruiser": dict(race="terran", need=["Terran Starport", "Terran Control Tower", "Terran Physics Lab"], reach=(6, 6), beat=30, kind="일반"),
    "Terran Ghost": dict(race="terran", need=["Terran Barracks", "Terran Academy", "Terran Covert Ops"], reach=(7, 7), beat=22, kind="진동"),
    "Terran Science Vessel": dict(race="terran", need=["Terran Starport", "Terran Control Tower", "Terran Science Facility"], spell=[7]),
    "Terran Missile Turret": dict(race="terran", need=["Terran Engineering Bay"], reach=(0, 7), beat=15, kind="폭발", still=True),
    "Zerg Zergling": dict(race="zerg", need=["Zerg Spawning Pool"], reach=(1, 0), beat=8, kind="일반", road=True, chase=12, twin=2),
    "Zerg Hydralisk": dict(race="zerg", need=["Zerg Hydralisk Den"], reach=(5, 5), beat=15, kind="폭발"),
    "Zerg Lurker": dict(race="zerg", need=["Zerg Hydralisk Den"], base="Zerg Hydralisk", reach=(6, 0), beat=37, kind="일반", area=4.0),
    "Zerg Mutalisk": dict(race="zerg", need=["Zerg Spire"], reach=(3, 3), beat=30, kind="일반", area=1.2, road=True, chase=14),
    "Zerg Guardian": dict(race="zerg", need=["Zerg Greater Spire"], base="Zerg Mutalisk", reach=(8, 0), beat=30, kind="일반"),
    "Zerg Devourer": dict(race="zerg", need=["Zerg Greater Spire"], base="Zerg Mutalisk", reach=(0, 6), beat=100, kind="폭발", area=3.0),
    "Zerg Ultralisk": dict(race="zerg", need=["Zerg Ultralisk Cavern"], reach=(1, 0), beat=15, kind="일반", road=True, chase=12),
    "Zerg Sunken Colony": dict(race="zerg", need=["Zerg Creep Colony"], reach=(7, 0), beat=32, kind="폭발", still=True),
    "Zerg Spore Colony": dict(race="zerg", need=["Zerg Creep Colony", "Zerg Evolution Chamber"], reach=(0, 7), beat=15, kind="일반", still=True),
    "Protoss Zealot": dict(race="protoss", need=["Protoss Gateway"], reach=(1, 0), beat=22, kind="일반", hits=2, road=True, chase=10),
    "Protoss Dark Templar": dict(race="protoss", need=["Protoss Gateway", "Protoss Templar Archives"], reach=(1, 0), beat=30, kind="일반", road=True, chase=9),
    "Protoss High Templar": dict(race="protoss", need=["Protoss Gateway", "Protoss Templar Archives"], spell=[19]),
    "Protoss Dragoon": dict(race="protoss", need=["Protoss Gateway", "Protoss Cybernetics Core"], reach=(6, 6), beat=30, kind="폭발"),
    "Protoss Archon": dict(race="protoss", need=["Protoss Gateway", "Protoss Templar Archives"], from_two="Protoss High Templar", pair=2, reach=(2, 2), beat=20, kind="일반", area=2.4, road=True, chase=8),
    "Protoss Reaver": dict(race="protoss", need=["Protoss Robotics Facility", "Protoss Robotics Support Bay"], reach=(8, 0), beat=60, kind="일반", area=5.0, gun=85, kids=5),
    "Protoss Scout": dict(race="protoss", need=["Protoss Stargate"], reach=(4, 4), beat=30, kind="일반", air_kind="폭발", air_hits=2),
    "Protoss Corsair": dict(race="protoss", need=["Protoss Stargate"], reach=(0, 5), beat=8, kind="폭발", area=5.0),
    "Protoss Carrier": dict(race="protoss", need=["Protoss Stargate", "Protoss Fleet Beacon"], reach=(8, 8), beat=37, kind="일반", hits=4, gun=73, kids=4),
    "Protoss Photon Cannon": dict(race="protoss", need=["Protoss Forge"], reach=(7, 7), beat=22, kind="일반", still=True),
}
# 건물마다 먼저 있어야 하는 것
AFTER = {
    "Terran Refinery": [], "Terran Supply Depot": [], "Terran Barracks": [], "Terran Engineering Bay": [], "Terran Academy": ["Terran Barracks"],
    "Terran Factory": ["Terran Barracks"], "Terran Machine Shop": ["Terran Factory"], "Terran Armory": ["Terran Factory"],
    "Terran Starport": ["Terran Factory"], "Terran Control Tower": ["Terran Starport"], "Terran Science Facility": ["Terran Starport"],
    "Terran Physics Lab": ["Terran Science Facility"], "Terran Covert Ops": ["Terran Science Facility"], "Terran Missile Turret": ["Terran Engineering Bay"],
    "Zerg Extractor": [], "Zerg Spawning Pool": [], "Zerg Evolution Chamber": [], "Zerg Hydralisk Den": ["Zerg Spawning Pool"],
    "Zerg Creep Colony": ["Zerg Spawning Pool"], "Zerg Lair": ["Zerg Spawning Pool"], "Zerg Spire": ["Zerg Lair"], "Zerg Queen's Nest": ["Zerg Lair"],
    "Zerg Hive": ["Zerg Queen's Nest"], "Zerg Greater Spire": ["Zerg Spire", "Zerg Hive"], "Zerg Ultralisk Cavern": ["Zerg Hive"],
    "Protoss Assimilator": [], "Protoss Pylon": [], "Protoss Gateway": ["Protoss Pylon"], "Protoss Forge": ["Protoss Pylon"],
    "Protoss Cybernetics Core": ["Protoss Gateway"], "Protoss Citadel of Adun": ["Protoss Cybernetics Core"],
    "Protoss Templar Archives": ["Protoss Citadel of Adun"], "Protoss Robotics Facility": ["Protoss Cybernetics Core"],
    "Protoss Robotics Support Bay": ["Protoss Robotics Facility"], "Protoss Stargate": ["Protoss Cybernetics Core"],
    "Protoss Fleet Beacon": ["Protoss Stargate"],
}
# 본건물을 바꾸는 것(새로 짓지 않는다). 저그 본건물은 여러 채 지을 수 있어야 라바가 는다
MORPHS = {"Zerg Lair", "Zerg Hive", "Zerg Greater Spire"}
# 공격 업그레이드: 번호 → (이름, 하는 곳, 2단계부터 있어야 하는 것, 3단계부터 있어야 하는 것)
UPGRADES = {
    7: ("보병 공격", "Terran Engineering Bay", "Terran Science Facility", None), 8: ("메카닉 공격", "Terran Armory", "Terran Science Facility", None),
    9: ("비행선 공격", "Terran Armory", "Terran Science Facility", None), 10: ("근접 공격", "Zerg Evolution Chamber", "Zerg Lair", "Zerg Hive"),
    11: ("원거리 공격", "Zerg Evolution Chamber", "Zerg Lair", "Zerg Hive"), 12: ("비행 공격", "Zerg Spire", "Zerg Lair", "Zerg Hive"),
    13: ("지상 공격", "Protoss Forge", "Protoss Templar Archives", None), 14: ("공중 공격", "Protoss Cybernetics Core", "Protoss Fleet Beacon", None),
}
ARM_UP = {"Terran Ghost": 7, "Zerg Zergling": 10, "Protoss Dark Templar": 13, "Terran Marine": 7, "Terran Firebat": 7, "Terran Vulture": 8, "Terran Goliath": 8, "Terran Siege Tank (Tank Mode)": 8, "Terran Wraith": 9,
          "Terran Valkyrie": 9, "Terran Battlecruiser": 9, "Zerg Hydralisk": 11, "Zerg Lurker": 11, "Zerg Mutalisk": 12, "Zerg Guardian": 12,
          "Zerg Devourer": 12, "Zerg Ultralisk": 10, "Protoss Zealot": 13, "Protoss Dragoon": 13, "Protoss Archon": 13, "Protoss Scout": 14,
          "Protoss Corsair": 14}
# 처음부터 돼 있는 사거리·속도 업그레이드와 기술. 버튼이 남지 않는다
READY = {"Zerg Zergling": [27, 28], "Terran Marine": [16], "Terran Vulture": [17], "Terran Goliath": [54], "Zerg Hydralisk": [29, 30], "Zerg Ultralisk": [53],
         "Protoss Zealot": [34], "Protoss Dragoon": [33]}
TECHS = {"Protoss Archon": [23], "Terran Siege Tank (Tank Mode)": [5], "Zerg Lurker": [32, 11]}
SIEGE = 30

# 적으로 쓸 수 있는 유닛과 이동 속도(픽셀/프레임). 플레이어가 뽑을 수 없는 것만 쓴다
FOES = {
    "Zerg Zergling": 5.5, "Devouring One (Zergling)": 5.5, "Hunter Killer (Hydralisk)": 3.7, "Infested Kerrigan (Infested Terran)": 4.0,
    "Zerg Defiler": 4.0, "Unclean One (Defiler)": 4.0, "Zerg Drone": 0, "Infested Terran": 5.8, "Zerg Queen": 6.7, "Matriarch (Queen)": 6.7,
    "Kukulza (Mutalisk)": 6.7, "Kukulza (Guardian)": 2.5, "Zerg Scourge": 6.7, "Terran Ghost": 4.0, "Terran Medic": 4.0, "Terran Civilian": 4.0,
    "Jim Raynor (Marine)": 4.0, "Jim Raynor (Vulture)": 6.7, "Alan Schezar (Goliath)": 4.6, "Gui Montag (Firebat)": 4.0,
    "Terran Dropship": 5.5, "Terran Science Vessel": 5.0, "Tom Kazansky (Wraith)": 6.7, "Protoss High Templar": 3.3,
    "Fenix (Zealot)": 4.0, "Fenix (Dragoon)": 5.0, "Tassadar/Zeratul (Archon)": 5.0, "Mojo (Scout)": 5.0, "Artanis (Scout)": 5.0,
    "Protoss Shuttle": 4.4, "Raszagal (Corsair)": 6.7,
}
for _name, _speed in (("Terran Marine", 4.0), ("Terran Firebat", 4.0), ("Terran Vulture", 6.7), ("Terran Goliath", 4.6), ("Terran Wraith", 6.7),
                      ("Terran Valkyrie", 6.6), ("Terran Battlecruiser", 2.5), ("Zerg Hydralisk", 3.7), ("Zerg Mutalisk", 6.7), ("Zerg Guardian", 2.5),
                      ("Zerg Devourer", 5.0), ("Zerg Ultralisk", 5.1), ("Protoss Zealot", 4.0), ("Protoss Dragoon", 5.0), ("Protoss Archon", 5.0),
                      ("Protoss Scout", 5.0), ("Protoss Corsair", 6.7), ("Protoss Carrier", 3.3)):
    FOES[_name] = _speed
del FOES["Zerg Drone"], FOES["Terran Civilian"]
# 산란하는 큰 것. 날거나 걷는다. 플레이어도 적도 안 쓰는 것만 고른다. 숨거나 남을 숨기는 것(아비터, 옵저버)은 뺐다
QUEENS = {"Protoss Shuttle": 4.43, "Terran Dropship": 5.47, "Zerg Queen": 6.67, "Matriarch (Queen)": 6.67, "Terran Science Vessel": 5.0, "Magellan (Science Vessel)": 5.0,
          "Protoss Scout": 5.0, "Mojo (Scout)": 5.0, "Artanis (Scout)": 5.0, "Protoss Carrier": 3.33, "Gantrithor (Carrier)": 3.33, "Zerg Devourer": 5.0, "Kukulza (Mutalisk)": 6.67,
          "Zerg Guardian": 2.5, "Kukulza (Guardian)": 2.5, "Terran Battlecruiser": 2.5, "Norad II (Battlecruiser)": 2.5, "Hyperion (Battlecruiser)": 2.5, "Zerg Overlord": .83,
          "Zerg Ultralisk": 5.12, "Torrasque (Ultralisk)": 5.12, "Protoss Archon": 5.0, "Tassadar/Zeratul (Archon)": 5.0, "Fenix (Dragoon)": 5.0, "Alan Schezar (Goliath)": 4.57,
          "Infested Kerrigan (Infested Terran)": 4.0, "Hunter Killer (Hydralisk)": 3.66, "Protoss Reaver": 1.78, "Warbringer (Reaver)": 1.78}

# 피해 형식 × 상대 크기(1 작음, 2 중간, 3 큼)
SCALE = {"일반": (1, 1, 1), "폭발": (.5, .75, 1), "진동": (1, .5, .25)}

# 게임이 한꺼번에 담는 유닛 수와, 그 가운데 우리가 셈에 넣는 몫
CAP = 1700
SLACK = 60                    # 알, 고치, 짓는 중인 것, 총알 노릇을 하는 유닛
STILLS = 30                   # 포토캐논 같은 방어 건물을 한 사람이 짓는 수의 어림
HOUSES = 16                   # 한 사람이 짓는 나머지 건물 수의 어림


def closure(names):
    """이 건물들을 지으려면 있어야 하는 것까지 모두."""
    out, todo = set(), list(names)
    while todo:
        n = todo.pop()
        if n not in out and n in AFTER:
            out.add(n)
            todo += AFTER[n]
    return out
