"""여러 파일이 함께 쓰는 것: 공용 도구 불러오기, 설치본 읽기, 게임이 정한 수."""
import functools
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
sys.path.append(os.path.normpath(os.path.join(HERE, "..", "..", "scripts")))
import scmap     # noqa: E402
import unit_facts     # noqa: E402

# FOE 는 길을 도는 적의 자리표다. 트리거를 다 짠 뒤 plan.foe 로 바꾼다. 보통은 골격(SYS)과 한 자리를 쓰고, 나눠야 하면 7번이다
FOE, SYS, NEUTRAL = "<적>", "Player 8", 12             # SYS 판 전체의 값과 산란하는 것, NEUTRAL 견본과 비콘
ME = "Current Player"
FPS = 1000 / 42                       # Fastest 1초의 프레임
CYCLE = 2 / FPS                       # 하이퍼 트리거를 깔았을 때 트리거가 한 바퀴 도는 초
TICK = .672                           # 화면 시계와 Elapsed Time 의 1 은 실제로 이만큼(초)
SIZES = (64, 96, 128, 192, 256)
TILESETS = {"Badlands": 0, "Space": 1, "Installation": 2, "Ashworld": 3, "Jungle": 4, "Desert": 5, "Ice": 6, "Twilight": 7}
DAMAGE = {1: (.5, .75, 1), 2: (1, .5, .25)}        # 폭발형 1, 진동형 2 → 작은·중간·큰 유닛에 들어가는 몫. 나머지는 모두 1
# 픽셀/프레임. units.dat 은 걷는 유닛의 속도를 애니메이션에 맡겨 1 로 적는다. 표에 없는 유닛은 pace 가 공용 표에서 찾는다
SPEED = {
    "Zerg Zergling": 5.5, "Devouring One (Zergling)": 5.5, "Zerg Hydralisk": 3.7, "Hunter Killer (Hydralisk)": 3.7, "Infested Terran": 5.8,
    "Zerg Ultralisk": 5.1, "Torrasque (Ultralisk)": 5.1, "Zerg Lurker": 5.8, "Protoss High Templar": 3.2, "Tassadar (Templar)": 3.2,
    "Aldaris (Templar)": 3.2, "Protoss Dragoon": 5.2, "Fenix (Dragoon)": 5.0, "Protoss Archon": 5.0, "Protoss Dark Archon": 5.0,
    "Tassadar/Zeratul (Archon)": 5.0, "Protoss Reaver": 1.8, "Warbringer (Reaver)": 1.8, "Terran Goliath": 4.6, "Alan Schezar (Goliath)": 4.6,
    "Terran SCV": 4.9, "Zerg Drone": 4.9, "Protoss Probe": 4.9, "Terran Vulture": 6.7, "Jim Raynor (Vulture)": 6.7, "Zerg Queen": 6.7,
    "Matriarch (Queen)": 6.7, "Zerg Mutalisk": 6.7, "Kukulza (Mutalisk)": 6.7, "Zerg Scourge": 6.7, "Zerg Guardian": 2.5, "Kukulza (Guardian)": 2.5,
    "Zerg Devourer": 5.0, "Zerg Overlord": .8, "Terran Wraith": 6.7, "Tom Kazansky (Wraith)": 6.7, "Terran Valkyrie": 6.6, "Terran Battlecruiser": 2.5,
    "Norad II (Battlecruiser)": 2.5, "Hyperion (Battlecruiser)": 2.5, "Terran Dropship": 5.5, "Terran Science Vessel": 5.0, "Magellan (Science Vessel)": 5.0,
    "Protoss Scout": 5.0, "Mojo (Scout)": 5.0, "Artanis (Scout)": 5.0, "Protoss Corsair": 6.7, "Raszagal (Corsair)": 6.7, "Protoss Carrier": 3.3,
    "Gantrithor (Carrier)": 3.3, "Protoss Shuttle": 4.4, "Protoss Arbiter": 5.0,
}
# 공격 업그레이드: 번호 → (하는 건물, 2단계부터 있어야 하는 건물)
LINES = {7: ("Terran Engineering Bay", "Terran Science Facility"), 8: ("Terran Armory", "Terran Science Facility"), 9: ("Terran Armory", "Terran Science Facility"),
         10: ("Zerg Evolution Chamber", "Zerg Hive"), 11: ("Zerg Evolution Chamber", "Zerg Hive"), 12: ("Zerg Spire", "Zerg Hive"),
         13: ("Protoss Forge", "Protoss Templar Archives"), 14: ("Protoss Cybernetics Core", "Protoss Fleet Beacon")}
# 직접 쓰는 기술: 이름 → (번호, 안 적었을 때의 마나, 피해를 적는 무기 번호나 None, 그 피해의 원래 값, 쓰는 유닛)
SPELLS = {
    "Stim Packs": (0, 0, None, 0, ("Terran Marine", "Jim Raynor (Marine)", "Terran Firebat", "Gui Montag (Firebat)")),
    "Lockdown": (1, 100, None, 0, ("Terran Ghost", "Sarah Kerrigan (Ghost)", "Samir Duran (Ghost)", "Alexei Stukov (Ghost)", "Infested Duran")),
    "EMP Shockwave": (2, 100, None, 0, ("Terran Science Vessel", "Magellan (Science Vessel)")),
    "Spider Mines": (3, 0, 6, 125, ("Terran Vulture", "Jim Raynor (Vulture)")),
    "Tank Siege Mode": (5, 0, None, 0, ("Terran Siege Tank (Tank Mode)", "Edmund Duke (Tank Mode)")),
    "Irradiate": (7, 75, 34, 250, ("Terran Science Vessel", "Magellan (Science Vessel)")),
    "Yamato Gun": (8, 150, 30, 260, ("Terran Battlecruiser", "Norad II (Battlecruiser)", "Hyperion (Battlecruiser)", "Arcturus Mengsk (Battlecruiser)", "Gerard DuGalle (BattleCruiser)")),
    "Dark Swarm": (14, 100, None, 0, ("Zerg Defiler", "Unclean One (Defiler)")),
    "Plague": (15, 150, None, 0, ("Zerg Defiler", "Unclean One (Defiler)")),
    "Ensnare": (17, 75, None, 0, ("Zerg Queen", "Matriarch (Queen)")),
    "Psionic Storm": (19, 75, 84, 14, ("Protoss High Templar", "Tassadar (Templar)", "Aldaris (Templar)", "Infested Kerrigan (Infested Terran)")),
    "Scanner Sweep": (4, 50, None, 0, ("Terran Comsat Station",)),
    "Defensive Matrix": (6, 100, None, 0, ("Terran Science Vessel", "Magellan (Science Vessel)")),
    "Cloaking Field": (9, 25, None, 0, ("Terran Wraith", "Tom Kazansky (Wraith)")),
    "Personnel Cloaking": (10, 25, None, 0, ("Terran Ghost", "Sarah Kerrigan (Ghost)", "Samir Duran (Ghost)", "Alexei Stukov (Ghost)", "Infested Duran")),
    "Burrowing": (11, 0, None, 0, ("Zerg Zergling", "Zerg Hydralisk", "Zerg Lurker", "Zerg Drone", "Zerg Defiler", "Infested Terran", "Unclean One (Defiler)", "Hunter Killer (Hydralisk)", "Devouring One (Zergling)")),
    "Spawn Broodlings": (13, 150, None, 0, ("Zerg Queen", "Matriarch (Queen)")),
    "Consume": (16, 0, None, 0, ("Zerg Defiler", "Unclean One (Defiler)", "Infested Kerrigan (Infested Terran)", "Infested Duran")),
    "Parasite": (18, 75, None, 0, ("Zerg Queen", "Matriarch (Queen)")),
    "Hallucination": (20, 100, None, 0, ("Protoss High Templar", "Tassadar (Templar)")),
    "Recall": (21, 150, None, 0, ("Protoss Arbiter", "Danimoth (Arbiter)")),
    "Stasis Field": (22, 100, None, 0, ("Protoss Arbiter", "Danimoth (Arbiter)")),
    "Restoration": (24, 50, None, 0, ("Terran Medic",)),
    "Disruption Web": (25, 125, None, 0, ("Protoss Corsair", "Raszagal (Corsair)")),
    "Mind Control": (27, 150, None, 0, ("Protoss Dark Archon",)),
    "Feedback": (29, 50, None, 0, ("Protoss Dark Archon",)),
    "Optical Flare": (30, 75, None, 0, ("Terran Medic",)),
    "Maelstrom": (31, 100, None, 0, ("Protoss Dark Archon",)),
    "Healing": (34, 1, None, 0, ("Terran Medic",)),
}
ATONCE = {"Spawn Broodlings", "Mind Control"}          # 체력에 상관없이 적 하나를 바로 없앤다. 체력으로 잰 난이도가 안 맞을 수 있어 알린다
SIEGED = {"Terran Siege Tank (Tank Mode)": (27, 70 / 30), "Edmund Duke (Tank Mode)": (28, 150 / 70)}      # 시즈 모드의 무기 번호와, 탱크 모드에 견준 피해
MINE, SWARM = "Vulture Spider Mine", "Dark Swarm"                                                          # 트리거 글의 이름
FLOATS = {"Terran Barracks", "Terran Factory", "Terran Starport", "Terran Engineering Bay", "Terran Science Facility", "Terran Command Center"}
WORKERS = {"Terran SCV", "Zerg Drone", "Protoss Probe"}
# 트리거의 변수로 쓰는 죽음 수의 유닛. 맵에 나올 수 없고 저절로 죽지 않는 것만 모았다. 주인(사람, 7번, 8번)이 다르면 같은 유닛을 나눠 쓴다
SPARE = ["Dark Swarm", "Disruption Web", "Scanner Sweep", "Nuclear Missile", "Terran Marker", "Zerg Marker", "Protoss Marker", "Norad II (Crashed)", "Ion Cannon",
         "Psi Disrupter", "Power Generator", "Infested Command Center", "Stasis Cell/Prison", "Protoss Temple", "Xel'Naga Temple", "Warp Gate", "Cantina (Unused)",
         "Mining Platform (Unused)", "Ruins (Unused)", "Khadarin Crystal Formation (Unused)", "Overmind Cocoon", "Independent Command Center (Unused)",
         "Independent Starport (Unused)", "Independent Jump Gate (Unused)", "Mature Crysalis", "Zerg Overmind", "Zerg Overmind (With Shell)", "Zerg Cerebrate Daggoth", "Zerg Cerebrate",
         "Left Upper Level Door", "Right Upper Level Door", "Left Pit Door", "Right Pit Door", "Left Wall Flame Trap", "Right Wall Flame Trap"]
# 비콘 옆에 놓고 이름으로 값을 보여 주는 물건. 미네랄은 남은 양도 값과 같게 맞춘다
SIGNS = ["Mineral Field (Type 1)", "Mineral Field (Type 2)", "Mineral Field (Type 3)", "Khaydarin Crystal", "Uraj Crystal", "Khalis Crystal", "Psi Emitter", "Data Disc",
         "Young Chrysalis", "Flag", "Mineral Cluster Type 1", "Mineral Cluster Type 2", "Protoss Vespene Gas Orb Type 1", "Protoss Vespene Gas Orb Type 2",
         "Zerg Vespene Gas Sac Type 1", "Zerg Vespene Gas Sac Type 2", "Terran Vespene Gas Tank Type 1", "Terran Vespene Gas Tank Type 2"]
PSI, CREEP = 0x80000, 0x20000                 # units.dat 의 깃발: 파일런이 있어야 하는 건물, 크립이 있어야 하는 건물
BEACONS = ["Terran Beacon", "Zerg Beacon", "Protoss Beacon", "Terran Flag Beacon", "Zerg Flag Beacon", "Protoss Flag Beacon"]


class RecipeError(Exception):
    pass


def install():
    path = os.environ.get("SC_INSTALL")
    if not path:
        raise RecipeError("SC_INSTALL 에 StarCraft 설치 폴더를 적어 주세요.")
    return path


@functools.lru_cache(1)
def unit_table():
    """설치본의 units.dat·weapons.dat. {이름: 줄}. 줄에 id 를 더한다."""
    out = subprocess.run([scmap.find_cli(), "unit-stats", install(), "--json"], capture_output=True, stdin=subprocess.DEVNULL)
    if out.returncode:
        raise RecipeError("설치본을 읽지 못했습니다: " + out.stderr.decode("utf-8", "replace").strip())
    return {v["name"]: {**v, "id": int(k)} for k, v in json.loads(out.stdout).items()}


@functools.lru_cache(1)
def by_id():
    return {v["id"]: v for v in unit_table().values()}


def pace(name):
    """걷거나 나는 속도(픽셀/프레임). SPEED 에 있으면 그것을, 없으면 공용 표의 값을 쓴다."""
    return SPEED.get(name) or unit_facts.pace(name) or 4.0


def cycles(seconds):
    return max(1, round(seconds / CYCLE))


def ticks(seconds):
    """실제 초 → 화면 시계의 숫자."""
    return max(1, round(seconds / TICK))


def deep(x):
    return json.loads(json.dumps(x, ensure_ascii=False))
