"""설계에 적은 유닛이 이 놀이에서 제 몫을 하는지 본다. 이름 목록으로 막지 않는다.

까닭은 둘로 가른다. faults 는 게임이 막거나 놀이가 안 되는 것이라 거절하고, notes 는 만들어 주되 게임에서 볼 것이다.
값은 공용 표(scripts/unit_facts.py)에서 읽는다. 오래 써 온 유닛은 course.py 와 boss.py 에 적힌 값을 그대로 쓰고 표를 읽지 않는다.
"""
from __future__ import annotations

import functools
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import scmap  # noqa: E402
import unit_facts  # noqa: E402

import course  # noqa: E402

MEN = 8                         # staredit_group: 트리거가 "Men" 으로 세고 죽이는 유닛
CELL = 31                       # 땅에 선 유닛의 가로세로가 이보다 크면 한 칸(32픽셀)에 못 들어간다
SNUG = 24                       # 이보다 큰 장애물은 한 칸 길에 꽉 찬다
# 오래 써 온 폭탄과 예고. 막는 목록이 아니라, 잘 보이는 것을 아는 목록이다.
BOMBS = ("Zerg Scourge", "Terran Firebat", "Protoss Zealot", "Terran Marine", "Terran Medic",
         "Terran SCV", "Protoss Probe", "Zerg Drone", "Zerg Zergling", "Zerg Hydralisk",
         "Zerg Broodling", "Protoss High Templar", "Kakaru (Twilight)")
MARKS = ("Zerg Scourge", "Terran Wraith", "Protoss Corsair", "Protoss Scout", "Zerg Mutalisk")
KNOWN = frozenset(course.RUNNERS)
LOOK = "게임에서 한 번 확인하세요"


def row(unit: str) -> dict:
    return unit_facts.table()[unit]


def size(unit: str) -> tuple[int, int]:
    """가로세로 몇 픽셀인가."""
    left, up, right, down = row(unit)["body"]
    return left + right + 1, up + down + 1


def common(unit: str) -> list[str]:
    """어느 역할로도 못 쓰는 까닭."""
    if unit == "Map Revealer":
        return ["눈에 안 보이는 유닛이고, 이 맵이 길을 밝히는 데 씁니다"]
    try:
        return list(unit_facts.limits(unit))
    except scmap.CliError as e:
        return [f"처음 쓰는 유닛은 설치본에서 값을 읽어야 합니다. {e}"]


def men(unit: str) -> list[str]:
    return [] if row(unit)["staredit_group"] & MEN else ["트리거가 \"Men\" 으로 세지 않아 터져도 안 죽고 치울 수도 없습니다"]


def fits(unit: str) -> list[str]:
    wide, tall = size(unit)
    return [f"몸집이 {wide}x{tall}픽셀이라 한 칸(32픽셀)에 들어가지 않습니다"] if not row(unit)["flyer"] and max(wide, tall) > CELL else []


@functools.lru_cache(maxsize=None)
def spills(unit: str) -> tuple:
    """칸 가운데에 놓으면 몸이 넘어가는 이웃 칸의 방향. 거기가 벽이면 걸려서 안 나온다. 오래 써 온 유닛은 모두 한 칸 안에 든다."""
    if unit in KNOWN or unit in BOMBS or row(unit)["flyer"]:
        return ()
    half = course.TILE // 2
    return tuple(way for way, far, room in zip(((-1, 0), (0, -1), (1, 0), (0, 1)), row(unit)["body"], (half, half, half - 1, half - 1)) if far > room)


def moves(unit: str) -> list[str]:
    pace = unit_facts.pace(unit)
    return ["빠르기를 몰라 잴 수 없습니다. facts 에 [한 프레임에 가는 픽셀, 몸집] 을 적으세요"] if pace is None else [] if pace else ["움직이지 못합니다"]


def slides(unit: str) -> list[str]:
    """셈은 누르자마자 제 빠르기로 걷고 바로 선다고 친다."""
    return [f"{unit} 는 미끄러지듯 빨라지고 멈춥니다. 셈은 바로 서는 것으로 쳤으니 {LOOK}"] if row(unit)["move_control"] == 0 else []


def learn(unit: str) -> None:
    """표에 없는 유닛의 빠르기와 몸집을 공용 표에서 가져온다."""
    if unit not in KNOWN and not common(unit) and not moves(unit):
        course.RUNNERS[unit] = unit_facts.pace(unit), max(size(unit))


def runner(unit: str, given: bool = False) -> tuple[list[str], list[str]]:
    """조종 유닛. given: 설계가 facts 에 빠르기를 적었다."""
    if unit in KNOWN:
        return [], []
    if faults := common(unit):
        return faults, []
    if row(unit)["flyer"]:
        return ["날아다녀서 길도 폭탄도 무시하고 도착점까지 갑니다"], []
    notes, big = slides(unit), max(size(unit))
    if big > SNUG:
        notes.append(f"{unit} 는 {big}픽셀이라 한 칸 안에 서도 옆 칸 폭발을 피할 틈이 {CELL + 1 - big}픽셀뿐입니다. 못 건너는 스테이지가 나오면 쉼터(.)나 주머니를 넣으세요")
    return men(unit) + fits(unit) + ([] if given else moves(unit)), notes


def bomb(unit: str) -> tuple[list[str], list[str]]:
    if unit in BOMBS:
        return [], []
    if faults := common(unit):
        return faults, []
    faults, notes = men(unit) + fits(unit), [f"폭탄 {unit} 가 터지는 모습이 잘 보이는지 {LOOK}"]
    if max(size(unit)) > CELL + 1:
        notes.append(f"폭탄 {unit} 는 {'x'.join(map(str, size(unit)))}픽셀이라 한 칸보다 큽니다. 어느 칸이 터지는지 헷갈릴 수 있습니다")
    return faults, notes


def warning(unit: str) -> tuple[list[str], list[str]]:
    """터지기 전에 떠 있을 유닛."""
    if unit in MARKS:
        return [], []
    if faults := common(unit):
        return faults, []
    faults = [] if row(unit)["flyer"] else ["땅에 서서 길을 막습니다. 떠 있는 유닛을 쓰세요"]
    if any(word in unit for word in unit_facts.STRAY):
        faults.append("저 혼자 돌아다녀 알려 줄 칸을 벗어납니다")
    big = max(size(unit)) > CELL + 13      # 뮤탈리스크까지는 오래 써 왔다
    return faults, [f"예고 {unit} 는 {'x'.join(map(str, size(unit)))}픽셀이라 한 칸보다 큽니다. 어느 칸인지 헷갈릴 수 있습니다"] if big else []


def walker(unit: str) -> tuple[list[str], list[str]]:
    """돌아다니는 장애물."""
    if unit in KNOWN and course.RUNNERS[unit][1] <= SNUG:
        return [], []
    if faults := common(unit):
        return faults, []
    notes = slides(unit)
    if not row(unit)["flyer"] and max(size(unit)) > SNUG:
        notes.append(f"돌아다니는 {unit} 는 한 칸 길에 꽉 찹니다. 모퉁이에 걸리지 않는지 {LOOK}")
    return fits(unit) + ([] if unit in course.RUNNERS else moves(unit)), notes


def boss(unit: str, fights: bool) -> tuple[list[str], list[str]]:
    if faults := common(unit):
        return faults, []
    faults, notes = fits(unit), [f"보스 {unit} 가 제자리를 지키고 맞는지 {LOOK}"]
    if unit in unit_facts.DIES and fights:
        faults.append("때리면서 저도 죽어 저절로 잡힙니다. fights 를 false 로 적으면 가만히 있습니다")
    elif fights and not fighter(unit):
        notes.append(f"보스 {unit} 는 땅을 때리는 무기가 없거나, 탄을 채우거나 땅에 묻어야 때립니다. 반격하지 않고 맞기만 합니다")
    return faults, notes


def fighter(unit: str) -> bool:
    """그냥 세워 두어도 땅에 있는 사람을 때리나."""
    return bool(unit_facts.gun(unit)) and unit not in unit_facts.AMMO and unit not in unit_facts.DIES and unit != "Zerg Lurker"


def striker(unit: str, target: str) -> tuple[list[str], list[str]]:
    """조종 유닛이 보스를 때릴 수 있나."""
    if faults := common(unit):
        return faults, []
    air = row(target)["flyer"]
    if unit in unit_facts.DIES:
        return ["때리면 저도 죽습니다"], []
    if not (gun := unit_facts.gun(unit, "air" if air else "ground")):
        return [f"{'하늘' if air else '땅'}을 때리는 무기가 없습니다"], []
    return [], [f"{unit} 는 거리에 따라 피해가 달라 가장 적게 들어가는 것으로 쟀습니다. {LOOK}"] if gun["splash"] and gun["hits"] > 1 else []


@functools.lru_cache(maxsize=None)
def cloaked(unit: str) -> bool:
    """늘 숨어 있나. 그러면 보아야 하는 쪽에 시야를 나눠 준다."""
    return unit not in KNOWN and unit not in BOMBS and unit not in MARKS and bool(row(unit)["permanent_cloak"])


def near(unit: str, gun: dict) -> int:
    """시키지 않아도 다가가거나 쏘는 거리(타일)."""
    return row(unit)["target_range"] or math.ceil(gun["range"] / course.TILE)
