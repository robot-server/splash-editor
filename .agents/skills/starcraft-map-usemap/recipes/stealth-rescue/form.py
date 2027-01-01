"""설계 파일의 칸과 꼴, 그리고 설계만 보고 알 수 있는 잘못. 맵마다 다른 값은 여기 없다."""
from __future__ import annotations

import itertools
import json
import math
import os
import re
import sys

import ground

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.append(os.path.join(HERE, "..", "..", "scripts"))
import unit_facts as facts  # noqa: E402
KINDS = {
    "sneak": "순찰의 길과 박자를 보고 틈에 지나가 문까지 간다. pickup 을 두면 무기를 주워야 문이 열린다",
    "steal": "놓인 물건을 챙긴다. 다른 구역의 문을 여는 열쇠로 쓴다",
    "hostage": "(선택) 갇힌 인질을 찾아 나가는 곳까지 데려간다. 원본처럼 만나서 말만 나누는 것은 어느 구역에나 meet 으로 둔다",
    "missile": "조종기를 밟고 나온 유도 미사일을 경비 사이로 몰아 과녁을 맞히면 문이 열린다. 한 사람에 하나뿐이다",
    "mines": "안 보이는 죽는 자리를 지난다. 줄마다 안전한 칸이 하나이고 늘 같다",
    "boss": "보스가 길을 막고 오간다. style 마다 요령이 다르다. 꼭 잡아야 열리게 하려면 must",
}
STYLES = {
    "runner": "빠르게 자리를 옮기며 쏜다. 벽 뒤에 있다가 가까이 왔을 때만 쏜다",
    "sniper": "사거리가 길다. 더 긴 총으로 사거리 끝에서 쏜다. 가끔 자리를 옮긴다",
    "tank": "멀리서는 한 방에 크게 다친다. 벽을 따라 바짝 붙으면 못 쏜다",
    "fake": "똑같이 생긴 여럿 가운데 진짜만 걸어 다닌다. 가짜를 죽이면 punish 대로 벌을 받는다",
    "air": "날아다닌다. 하늘을 쏘는 무기가 있어야 한다. 다가올 때 쏘고 벽을 끼고 물러나 회복한다",
}
# 이동 속도(픽셀/프레임). 널리 알려진 값이고 맵이 바꿀 수 없다. 여기 없는 유닛은 공용 표(unit_facts)에서 읽는다.
# 페닉스(질럿), 헌터 킬러, 모조, 아르타니스는 속도 업그레이드가 붙은 채 나온다(OpenBW update_unit_speed_upgrades). 1.5배로 적었다.
SPEED = {
    "Terran Civilian": 4, "Terran Marine": 4, "Jim Raynor (Marine)": 4, "Terran Ghost": 4, "Sarah Kerrigan (Ghost)": 4, "Samir Duran (Ghost)": 4,
    "Alexei Stukov (Ghost)": 4, "Infested Duran": 4, "Terran Firebat": 4, "Gui Montag (Firebat)": 4, "Terran Medic": 4, "Terran SCV": 5,
    "Terran Goliath": 4.57, "Alan Schezar (Goliath)": 4.57, "Terran Vulture": 6.4, "Jim Raynor (Vulture)": 6.4,
    "Terran Siege Tank (Siege Mode)": 0, "Edmund Duke (Siege Mode)": 0,
    "Zerg Zergling": 5.49, "Devouring One (Zergling)": 5.49, "Zerg Hydralisk": 3.66, "Hunter Killer (Hydralisk)": 5.49,
    "Protoss Zealot": 4, "Fenix (Zealot)": 6, "Protoss Dragoon": 5, "Fenix (Dragoon)": 5, "Tassadar (Templar)": 3.33, "Aldaris (Templar)": 3.33,
    "Protoss Probe": 5, "Terran Wraith": 6.67, "Tom Kazansky (Wraith)": 6.67, "Mojo (Scout)": 7.5, "Artanis (Scout)": 7.5, "Protoss Scout": 5,
    "Hyperion (Battlecruiser)": 2.5, "Gerard DuGalle (BattleCruiser)": 2.5,
}
TWINS = [{"Terran Marine", "Jim Raynor (Marine)"}, {"Terran Firebat", "Gui Montag (Firebat)"}, {"Terran Goliath", "Alan Schezar (Goliath)"},
         {"Terran Vulture", "Jim Raynor (Vulture)"}, {"Zerg Hydralisk", "Hunter Killer (Hydralisk)"}, {"Protoss Dragoon", "Fenix (Dragoon)"},
         {"Protoss Zealot", "Fenix (Zealot)"}, {"Terran Ghost", "Alexei Stukov (Ghost)"}]       # 그림이 같은 짝. 더 있는 것은 twins 가 찾는다
UNARMED = {"Terran Civilian", "Terran Medic", "Terran SCV", "Protoss Probe"}
WORKERS = {"Terran SCV", "Protoss Probe", "Zerg Drone"}
SIEGE = {"Terran Siege Tank (Siege Mode)", "Edmund Duke (Siege Mode)"}
ITEMS = ("Psi Emitter", "Data Disc", "Young Chrysalis", "Khaydarin Crystal", "Uraj Crystal", "Khalis Crystal", "Flag",
         "Protoss Vespene Gas Orb Type 1", "Terran Vespene Gas Tank Type 1", "Zerg Vespene Gas Sac Type 1")
PADS = ("Terran Beacon", "Zerg Beacon", "Protoss Beacon", "Terran Flag Beacon", "Zerg Flag Beacon", "Protoss Flag Beacon")
GATES = {                                        # 문이 되는 건물의 크기. 없는 건물은 설치본에서 읽는다(gate_size)
    "Terran Supply Depot": (3, 2), "Protoss Shield Battery": (3, 2), "Terran Academy": (3, 2), "Protoss Pylon": (2, 2), "Zerg Creep Colony": (2, 2), "Terran Missile Turret": (2, 2)}
GAS = ("Terran Refinery", "Zerg Extractor", "Protoss Assimilator")          # 사라진 자리에 간헐천이 남아 문이 안 열린다
AMMO = {"Protoss Reaver": 5, "Warbringer (Reaver)": 5, "Protoss Carrier": 4, "Gantrithor (Carrier)": 4}          # 탄을 채워야 때리는 유닛과 채울 수
SOUNDS = ("Buzz", "Button", "PError", "PRescue", "TRescue", "ZRescue", "Transmission", "YouWin", "YouLose", "ZOvTra01", "PPwrDown")
SKILLS = {"은신": 10, "스팀팩": 0, "락다운": 1}      # 이름 → 기술 번호
END = "끝"
GROW = [1, 1.3, 1.6, 1.9, 2.2, 2.5]                # 사람이 1~6명일 때 적의 수를 혼자일 때의 몇 배로 하는가
SEATS = 6                                        # 사람 자리의 최대. 경비가 P7, 물건과 문과 인질이 P8 을 쓴다
LEVELS = {                                       # 난이도 → 혼자, 절반, 가득 찬 인원 모두에서 (보통 낮게, 보통 높게, 잘함 낮게, 막무가내 높게)
    "쉬움": (60, 100, 70, 45), "보통": (35, 85, 50, 20), "어려움": (12, 60, 25, 10), "아주 어려움": (2, 35, 8, 5)}
BEND = {"rush": "보지 않고 막 달려도 되는 맵", "alike": "예시나 앞서 만든 맵과 일부러 비슷한 맵", "seats": "사람 자리를 6보다 적게 둔 맵"}

UNIT = {"unit": "글", "name": "글", "hp": "정수", "damage?": "정수", "armor?": "정수"}
PATROL = {"who": "글", "nodes": ["자리"], "count?": "몫", "order?": "글", "beat?": "수"}
AREA = {"id": "글", "kind": "글", "at": "자리", "size": "자리", "style?": "글", "tile?": "글", "floor": ["도형"], "cover?": ["네모"], "pit?": ["네모"], "ground?": ["무늬"],
        "in": "자리", "out?": "자리", "next?": "글", "need?": ["글"], "form?": "글", "door?": "네모",
        "doors?": [{"at": "자리", "to": "글", "need?": ["글"], "form?": "글", "door?": "네모"}], "enter": "글",
        "notes?": [{"at": "자리", "say": "글", "light?": "자리"}], "meet?": {"at": "자리", "unit": "글", "name": "글", "hp": "정수", "say": ["글"], "objectives?": "글"}, "guards?": [PATROL], "strip?": "글",
        "pickup?": {"form": "글", "spots": ["자리"], "say": "글"}, "loot?": {"spots": ["자리"], "say": "글"}, "food?": ["자리"], "extra?": ["자리"], "lures?": ["자리"],
        "eyes?": [{"box": "네모", "on": "수", "off": "수", "does": "글"}], "quiet?": "참",
        "cells?": ["자리"], "dogs?": {"count": "몫", "from": ["자리"], "at?": "자리"}, "wake?": "참",
        "panel?": "자리", "launch?": "자리", "target?": "자리", "gate?": "네모",
        "field?": {"at": "자리", "columns": "정수", "rows": "정수", "safe?": ["정수"], "draw?": "참"},
        "boss?": {"style": "글", "unit": "글", "name": "글", "hp": "정수", "damage": "정수", "armor?": "정수", "spots": ["자리"],
                  "must?": "참", "order?": "글", "pace?": "수", "rage?": {"after": "수", "pace": "수", "call": "정수"}, "fake?": "글", "fake_damage?": "정수", "punish?": "글", "say": "글"}}
WORDS = {
    "start": "시작할 때 모두에게", "waiting": "승강기에 섰는데 아직 안 왔을 때(lift 에 기다림이 있을 때)", "locked": "무기나 할 일이 모자라 문이 안 열릴 때", "dead": "죽었을 때. {수} 는 남은 재투입",
    "back": "다시 들어왔을 때", "out": "죽어서 끝난 사람에게", "food": "치료약을 먹었을 때", "extra": "재투입 상자를 주웠을 때", "lure": "미끼를 켰을 때",
    "hostage": "인질을 만났을 때 모두에게", "saved": "인질을 내보냈을 때 모두에게", "lost": "인질이 죽었을 때 모두에게",
    "launch": "미사일이 나왔을 때 조종하는 사람에게", "gate": "문이 열렸을 때 모두에게", "stripped": "무기를 빼앗겼을 때", "mine": "지뢰를 밟았을 때",
    "eye": "감시 드론에 걸려 죽었을 때", "fake": "가짜를 죽였을 때 모두에게", "alarm": "경보가 울렸을 때 모두에게. {수} 는 앞으로 몇 번 더 걸려도 되는지", "calm": "경보가 꺼졌을 때 모두에게",
    "team": "마지막 승강기에서 다른 사람을 기다릴 때", "win": "이겼을 때", "lose_out": "모두 재투입까지 잃었을 때", "lose_hostage": "살릴 수 있는 인질이 모자랄 때",
    "lose_alarm": "경보가 너무 많이 울렸을 때", "lose_missile": "모두 미사일을 다 쓰고 문을 못 열어 더 갈 길이 없을 때(다른 길로 끝에 갈 수 있는 설계에서는 안 진다. 적지 않는다)", "lose_time": "시간이 다 됐을 때"}
SOUND = {"pick": "무기나 물건", "alarm": "경보, 개, 가짜, 지뢰, 무기를 빼앗길 때", "good": "인질, 문, 보스, 훔친 물건", "lift": "다음 구역으로", "win": "승리", "lose": "패배"}
PROPS = ("weapon", "loot", "food", "extra", "spot", "out", "door", "lure", "panel", "target", "plate", "gate", "drone")
SHAPE = {
    "concept": "글", "choices": ["글"], "title": "글", "description": "글", "briefing": ["글"], "objectives": "글", "board?": "글", "forces": ["글"],
    "players?": "정수", "difficulty": "글", "minutes": "수", "win": "글", "lead?": "자리", "stay?": "참", "food_once?": "참",
    "map": {"size": "자리", "tileset": "정수", "style": "글", "outside?": "글", "seed?": "정수", "ground": ["무늬"], "top?": ["무늬"], "doodads?": "수"},
    "lives?": "정수", "lift?": "자리", "beat?": "수", "need?": "정수", "respawn?": "수", "again?": "수",
    "forms": [{"id": "글", **UNIT}], "guards": {"*": UNIT}, "dog?": UNIT, "hostage?": UNIT, "guide?": UNIT, "missile?": UNIT,
    "alarm?": {"near?": "수", "kill?": "참", "fall?": "참", "last": "수", "limit?": "정수", "lock?": "참", "backup": UNIT, "count": "몫"},
    "escape?": {"from": "글", "clock": "정수", "say": "글"}, "skills?": ["글"], "scale?": "글", "grow?": ["수"], "bend?": {"*": "글"},
    "props": {k + "?": "글" for p in PROPS for k in (p, p + "_name")}, "text": {k + "?": "글" for k in WORDS}, "sounds": {k: "글" for k in SOUND}, "areas": [AREA],
}
DEFAULTS = {                                     # 빼도 되는 칸 → 안 적으면 쓰는 값. 쓴 것은 만들 때 알린다
    "players": SEATS, "scale": "켬", "grow": GROW,
    "respawn": 4, "lives": 0, "lift": [5, 0], "beat": 1.3, "lead": [0, 0], "map.seed": 1, "map.outside": "벽", "map.doodads": 1}
PACE = {"runner": 1.5, "sniper": 9, "fake": 5, "air": 4, "tank": 0}              # 보스가 주사위로 다닐 때 머무는 초
GRIP = 2                                         # 문짝에서 이만큼 가까이 서면 문 앞이다


def missing(name: str, by: str = "create") -> str:
    """맵에 못 내놓는 까닭. 되면 빈 글. by 는 트리거로 만드는지(create) 미리 놓는지(placed)."""
    return ". ".join(facts.limits(name, by))


def stays(name: str) -> bool:
    """시킨 자리에 서 있는가. 동물은 저 혼자 돌아다니고 브루들링은 곧 죽는다."""
    return not any(w in name for w in facts.STRAY) and name != "Zerg Broodling"


def hidden(name: str) -> bool:
    """늘 숨어 있는가."""
    return facts.table()[name]["permanent_cloak"]


def twins(a: str, b: str) -> bool:
    """그림이 같은 두 유닛인가."""
    T = facts.table()
    return a != b and ({a, b} in TWINS or T[a]["flingy"] == T[b]["flingy"] and not hidden(a) and not hidden(b))


def drones() -> list[str]:
    """감시 드론이 되는 유닛: 날고, 무기가 없고, 눈에 보이고, 제자리에 떠 있다."""
    return [n for n, r in facts.table().items() if r["flyer"] and not r["permanent_cloak"] and not facts.gun(n) and not facts.gun(n, "air") and facts.pace(n) and stays(n) and not missing(n)]


def gate_size(name: str) -> tuple[int, int]:
    r = facts.table()[name]
    return GATES.get(name) or (r["place_w"], r["place_h"])


def gate_fault(name: str) -> str:
    """문이 못 되는 까닭. 되면 빈 글."""
    if name in GATES:
        return ""
    if name not in facts.table() or not facts.building(name):
        return "건물이 아닙니다"
    if name in PADS or any(w in name for w in ("Marker", "Beacon", "Start Location", "Mineral", "Geyser")) and name != "Protoss Fleet Beacon":
        return "밟고 지나가거나 자원인 것은 길을 못 막습니다"
    if name in GAS:
        return "사라진 자리에 간헐천이 남아 문이 안 열립니다"
    if facts.gun(name):
        return "땅을 쏘는 건물이라 지나가는 경비와 싸웁니다"
    return missing(name, "placed")


def full(d: dict) -> dict:
    """빠진 칸을 원본의 방식으로 채운 설계. 원본은 목숨 하나, 늘 열린 통로, 쉬지 않고 오가는 순찰, 길 안내 없음이다."""
    return {**{k: v for k, v in DEFAULTS.items() if "." not in k}, **d}


def dice(row: dict) -> bool:
    """순찰이나 보스가 다음 자리를 주사위로 고르는가. 안 적으면 적은 차례대로 돈다."""
    return row.get("order", "차례") == "주사위"


def load(path: str) -> dict:
    def once(pairs):
        keys = [k for k, _ in pairs]
        twice = {k for k in keys if keys.count(k) > 1}
        if twice:
            raise ValueError(f"{path}: 같은 칸을 두 번 적었습니다: {', '.join(sorted(twice))}")
        return dict(pairs)
    with open(path, encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=once)


def _is(kind: str, v) -> bool:
    num = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)
    if kind == "글":
        return isinstance(v, str) and bool(v.strip())
    if kind in ("정수", "수"):
        return num(v) and (kind == "수" or isinstance(v, int))
    if kind == "자리":
        return isinstance(v, list) and len(v) == 2 and all(map(num, v))
    if kind == "네모":
        return isinstance(v, list) and len(v) == 4 and all(map(num, v))
    if kind == "몫":
        whole = lambda x: isinstance(x, int) and not isinstance(x, bool)
        return whole(v) or isinstance(v, list) and len(v) == 6 and all(map(whole, v))
    if kind == "참":
        return isinstance(v, bool)
    if kind == "무늬":
        return isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and num(v[1])
    return isinstance(v, list) and len(v) >= 5 and v[0] in ("b", "o", "r") and all(map(num, v[1:])) and (v[0] != "r" or len(v) >= 6 and len(v) % 2 == 0)


HINT = {"글": "빈칸이 아닌 글", "정수": "정수", "수": "수", "자리": "[가로, 세로]", "네모": "[x, y, 너비, 높이]", "몫": "정수 하나(혼자일 때의 수)나 1~6명일 때의 정수 여섯 개", "참": "true 나 false",
        "무늬": "[지형 이름, 문턱]", "도형": '["b", x, y, 너비, 높이] / ["o", x, y, rx, ry] / ["r", 반폭, x1, y1, x2, y2, ...]'}


def shape(v, want=None, path="") -> list[str]:
    """모르는 칸, 빠진 칸, 꼴이 다른 칸을 모두 낸다."""
    want = SHAPE if want is None else want
    if isinstance(want, str):
        return [] if _is(want, v) else [f"{path}: {HINT[want]} 이어야 합니다. 지금은 {json.dumps(v, ensure_ascii=False)[:60]}"]
    if isinstance(want, list):
        if not isinstance(v, list):
            return [f"{path}: 목록이어야 합니다"]
        return [b for i, x in enumerate(v) for b in shape(x, want[0], f"{path}[{x.get('id', i) if isinstance(x, dict) else i}]")]
    if not isinstance(v, dict):
        return [f"{path or '설계'}: 칸이 있는 묶음이어야 합니다"]
    dot = path + "." if path else ""
    if "*" in want:                              # 이름을 마음대로 짓는 묶음
        return [b for k, x in v.items() for b in shape(x, want["*"], dot + k)]
    keys = {k.rstrip("?"): (k, sub) for k, sub in want.items()}
    bad = [f"{dot}{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join(keys)}" for k in v if k not in keys]
    for k, (raw, sub) in keys.items():
        if k in v:
            bad += shape(v[k], sub, dot + k)
        elif not raw.endswith("?"):
            bad.append(f"{dot}{k}: 빠졌습니다")
    return bad


def by(table, people: int) -> int:
    return table[people - 1] if isinstance(table, list) else table


def crowd(count, d: dict) -> list[int]:
    """적의 수를 사람 수마다 편 표. 정수 하나면 혼자일 때의 수이고 grow 배로 는다. scale 이 끔이면 몇 명이 하든 가득 찬 인원의 수다."""
    row = list(count) if isinstance(count, list) else [math.floor(count * k + .5) for k in d["grow"]]
    return row if d["scale"] == "켬" else [row[d["players"] - 1]] * SEATS


def sizes(d: dict) -> list[int]:
    """난이도를 재는 사람 수: 혼자, 절반, 가득."""
    return sorted({1, (d["players"] + 1) // 2, d["players"]})


def varies(*tables) -> bool:
    return any(isinstance(t, list) and len(set(t)) > 1 for t in tables)


def far(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


class Unit:
    """맵에 나오는 유닛 한 종류의 싸움 값. 못 바꾸는 값(사거리, 간격, 시야, 속도)은 설치본에서 읽는다."""
    KIND = {1: (.5, .75, 1), 2: (1, .5, .25), 3: (1, 1, 1), 4: (1, 1, 1), 0: (1, 1, 1)}         # 폭발, 진동, 일반 x 소·중·대

    def __init__(self, spec: dict, stats: dict):
        row = stats[spec["unit"]]
        gun = next((r for r in stats.values() if r["id"] == row["subunit1"]), row) if row["subunit1"] != 228 else row
        far = None if spec["unit"] in SPEED else facts.gun(spec["unit"])                         # 표에 없던 유닛. 탄을 쏘는 것은 탄의 무기를 쓴다
        if far:
            gun = stats[far["owner"]]
        self.type, self.name, self.row, self.gun = spec["unit"], spec["name"], row, gun
        self.hp, self.damage, self.armor = spec["hp"], spec.get("damage", 0), spec.get("armor", 0)
        self.speed = (SPEED[spec["unit"]] if spec["unit"] in SPEED else facts.pace(spec["unit"]) or 0) / 32 / .042                                       # 타일/초
        self.range = max(gun["ground_range"], 0) / 32
        self.up = gun["air_range"] / 32 if gun["air_weapon"] < 130 else 0
        more = {"Alan Schezar (Goliath)": 3, "Fenix (Dragoon)": 2}.get(spec["unit"], 0)          # 영웅에게 처음부터 붙어 있는 사거리·경계 거리
        if spec["unit"] == "Fenix (Dragoon)":
            self.range += more
        if self.up:
            self.up += more
        self.notice = more + max([gun["target_range"], gun["ground_range"] // 32, gun["air_range"] // 32]) if gun["ground_weapon"] < 130 or gun["air_weapon"] < 130 else 0
        if far:
            self.range = far["range"] / 32
            self.notice = max(self.notice, row["target_range"], far["range"] // 32)
        self.ground = gun["ground_weapon"] < 130     # 땅을 때리는가
        self.cloaked, self.dies = row["permanent_cloak"], spec["unit"] in facts.DIES
        self.inner = 2 if spec["unit"] in SIEGE else 0
        self.gap = (gun["ground_cooldown"] or 22) * .042 * (.5 if spec["unit"] == "Devouring One (Zergling)" else 1)     # 이 영웅은 두 배로 빨리 문다
        self.hits = max(1, gun["ground_hits"]) if gun["ground_hits"] < 4 else 1
        if far:
            self.gap = far["cooldown"] * .042
        self.sight, self.flies, self.size = row["sight"], row["flyer"], row["size"]
        if spec["unit"] in ("Terran Firebat", "Gui Montag (Firebat)"):
            self.hits = 1                                                                        # 세 갈래가 다 맞는 일은 드물다

    def bite(self, foe: "Unit") -> float:
        kind = self.gun["air_dmg_type"] if foe.flies else self.gun["ground_dmg_type"]
        each = max(.5, self.damage - foe.armor) * self.KIND[kind][max(1, min(3, foe.size)) - 1]
        return each * self.hits if self.damage else 0


class Plan:
    """설계를 트리거와 모의가 함께 쓰는 꼴로 편다. 좌표는 맵 타일이다."""

    def __init__(self, d: dict, stats: dict):
        d = full(d)
        self.d, self.stats, self.areas = d, stats, d["areas"]
        self.no = {a["id"]: i for i, a in enumerate(self.areas)}
        self.forms = [Unit(f, stats) for f in d["forms"]]
        self.form_no = {f["id"]: i for i, f in enumerate(d["forms"])}
        self.guards = {k: Unit(v, stats) for k, v in d["guards"].items()}
        self.dog, self.hostage, self.guide, self.missile = (Unit(d[k], stats) if k in d else None for k in ("dog", "hostage", "guide", "missile"))
        if not any(a["kind"] == "hostage" for a in self.areas):
            self.hostage = None                      # 적어 두었어도 인질 구역이 없으면 안 쓴다
        self.backup = Unit(d["alarm"]["backup"], stats) if "alarm" in d else None
        self.bare = any(u.cloaked or u.type == "Zerg Lurker" for u in self.forms)          # 요원이 숨는 유닛이면 경비가 사람의 시야를 함께 본다
        self.boss = {i: Unit(a["boss"], stats) for i, a in enumerate(self.areas) if "boss" in a}
        self.fake = {i: Unit({**a["boss"], "unit": a["boss"]["fake"], "damage": a["boss"].get("fake_damage", 0)}, stats)
                     for i, a in enumerate(self.areas) if a.get("boss", {}).get("fake")}
        self.gives = {i: self.form_no[a["pickup"]["form"]] for i, a in enumerate(self.areas) if "pickup" in a}
        self.strip = {i: self.form_no[a["strip"]] for i, a in enumerate(self.areas) if "strip" in a}
        self.loud = [i for i, a in enumerate(self.areas) if "alarm" in d and not a.get("quiet")]          # 경보가 울리는 구역
        self.squad = crowd(d["alarm"]["count"], d) if "alarm" in d else [0] * SEATS                       # 사람 수 → 한 번에 나오는 수. 증원, 개, 보스가 부르는 개
        self.pack = {i: crowd(a["dogs"]["count"], d) for i, a in enumerate(self.areas) if "dogs" in a}
        self.call = {i: crowd(a["boss"]["rage"]["call"], d) for i, a in enumerate(self.areas) if "rage" in a.get("boss", {})}
        self.punish = crowd(2, d)
        self.patrols = []                            # (구역, 유닛, 자리들, 사람 수마다의 수, 머무는 초, 차례대로 도는지)
        for i, a in enumerate(self.areas):
            rows = a.get("guards", [])
            for g, count in zip(rows, self.spread(rows)):
                self.patrols.append((i, self.guards[g["who"]], [self.at(i, p) for p in g["nodes"]], count, g.get("beat", d["beat"]), not dice(g)))
            if i in self.boss and a["boss"]["style"] != "tank":
                b = a["boss"]
                self.patrols.append((i, self.boss[i], [self.at(i, p) for p in b["spots"]], [1] * SEATS, b.get("pace", PACE[b["style"]] if dice(b) else d["beat"]), not dice(b)))
        self.leaves = [(i, x["to"], x["name"], x["door"]) for i in range(len(self.areas)) for x in self.exits(i) if x["door"]]       # 문: 구역, 저쪽 구역, 이름, 맵의 상자
        self.enters, self.stuck, _ends = self.walk()        # 구역마다 들어올 때 들고 있을 수 있는 무기, 끝에 못 가는 길
        self.wrecks, self.traps = self.dead_ends()          # 미사일을 모두 쓰면 정말 막히는 미사일 구역의 묶음, 어느 길로 왔느냐에 따라 갇히는 묶음

    def spread(self, rows: list[dict]) -> list[list[int]]:
        """한 구역의 순찰마다 사람 수에 따른 수. 길과 박자는 그대로 두고 같은 길을 함께 도는 수만 는다.
        정수로 적은 것들은 구역의 합을 grow 배로 하고, 는 몫은 적은 차례대로 하나씩 나눈다."""
        plain = [k for k, g in enumerate(rows) if not isinstance(g.get("count", 1), list) and g.get("count", 1)]
        base, out = sum(rows[k].get("count", 1) for k in plain), [g["count"] if isinstance(g.get("count"), list) else [0] * SEATS for g in rows]
        for n in range(SEATS):
            more = math.floor(base * self.d["grow"][n] + .5) - base
            for j, k in enumerate(plain):
                out[k][n] = rows[k].get("count", 1) + more // len(plain) + (j < more % len(plain))
        return [crowd(row, self.d) for row in out]

    def exits(self, i: int) -> list[dict]:
        """구역에서 나가는 곳. to 가 None 이면 끝. need 는 할 일을 마쳐야 하는 구역, form 은 이 몸이나 그보다 나은 몸이라야 열린다.
        door 가 있으면 문이다. 한 번 열리면 계속 열려 있고 걸어서 오간다. 없으면 밟는 대로 옮겨진다."""
        a, after = self.areas[i], [*[x["id"] for x in self.areas[1:]], END]
        rows = [(f"out {i}", a["out"], a.get("next", after[i]), a)] if "out" in a else []
        rows += [(f"door {i}.{k}", x["at"], x["to"], x) for k, x in enumerate(a.get("doors", []))]
        out = []
        for name, at, to, x in rows:
            need = x.get("need", [a["id"]])
            arm = self.gives[i] if i in self.gives and a["id"] in need else 0
            out.append({"name": name, "at": at, "to": self.no.get(to), "need": [self.no[k] for k in need], "form": max(arm, self.form_no.get(x.get("form"), 0)),
                        "door": (*self.at(i, x["door"][:2]), *x["door"][2:]) if "door" in x else None})
        return out

    def free(self, i: int) -> bool:
        """들어서기만 해도 할 일이 없는 구역. 보스는 must 일 때만 잡아야 한다."""
        a = self.areas[i]
        return a["kind"] in ("sneak", "mines") or a["kind"] == "boss" and not a["boss"].get("must")

    def den(self, i: int) -> str:
        """증원과 부하가 나오는 로케이션."""
        return f"out {i}" if "out" in self.areas[i] and "door" not in self.areas[i] else f"in {i}"

    def bodies(self, i: int) -> list[int]:
        """이 구역에서 가질 수 있는 몸."""
        out = set(self.enters[i])
        return sorted(out | {max(f, self.gives[i]) for f in out} if i in self.gives else out)

    def can_beat(self, i: int, form: int) -> bool:
        return i not in self.boss or bool(self.forms[form].damage) and (not self.boss[i].flies or bool(self.forms[form].up))

    def dead_ends(self):
        """미사일은 한 사람에 하나라 모두 쓰고 문을 못 열 수 있다. 그래도 다른 길로 끝에 가면 지면 안 된다.
        (문이 안 열리면 어디로도 끝에 못 가는 가장 작은 묶음들, 문이 안 열리면 온 길에 따라 갇히는 설명들)."""
        rooms, wrecks, traps = [i for i, a in enumerate(self.areas) if a["kind"] == "missile"], [], []
        if "again" in self.d:
            return wrecks, traps
        for n in range(1, len(rooms) + 1):
            for shut in map(frozenset, itertools.combinations(rooms, n)):
                if any(w <= shut for w in wrecks):
                    continue
                _forms, lost, ends = self.walk(shut)
                if not ends:
                    wrecks.append(shut)
                elif lost:
                    traps.append(f"{', '.join(self.areas[i]['id'] for i in sorted(shut))} 의 문을 못 열면 {lost[0]}")
        return wrecks, traps

    def walk(self, shut=frozenset()):
        """혼자 갈 수 있는 모든 길을 따라가 본다. shut 은 할 일을 끝내 못 마치는 구역. (구역 → 들어올 때의 무기들, 끝에 못 가는 길의 설명, 처음에서 끝에 닿는지)."""
        enter = lambda i, f: min(f, self.strip.get(i, f))
        free = self.free
        start, edges, forms = (0, enter(0, 0), frozenset()), {}, {i: set() for i in range(len(self.areas))}
        todo, rescue = [start], {i for i, a in enumerate(self.areas) if a["kind"] == "hostage"}
        while todo and len(edges) < 60000:
            now = todo.pop()
            if now in edges:
                continue
            i, f, done = now
            forms[i].add(f)
            edges[now] = set()
            armed = max(f, self.gives.get(i, f))
            for f2, d2 in {(f, done | {i} if free(i) else done), (armed, done | {i} if self.can_beat(i, armed) and i not in shut else done)}:
                for k, _j, name, _box in self.leaves:          # 열어 둔 문으로 되돌아간다
                    if _j == i and name in d2:
                        to = (k, enter(k, f2), d2)
                        edges[now].add(to)
                        todo.append(to)
                for x in self.exits(i):
                    if not set(x["need"]) <= d2 or f2 < x["form"]:
                        continue
                    if x["to"] is None:
                        if len(rescue & d2) >= self.d.get("need", 0):
                            edges[now].add(END)
                    else:
                        to = (x["to"], enter(x["to"], f2), d2 | {x["name"]} if x["door"] else d2)
                        edges[now].add(to)
                        todo.append(to)
        back, good, todo = {}, {END}, [END]
        for a, rows in edges.items():
            for b in rows:
                back.setdefault(b, []).append(a)
        while todo:
            for a in back.get(todo.pop(), []):
                if a not in good:
                    good.add(a)
                    todo.append(a)
        lost = sorted({(self.areas[i]["id"], " ".join(self.areas[k]["id"] for k in sorted(k for k in done if isinstance(k, int))) or "없음") for i, _f, done in edges if (i, _f, done) not in good}, key=lambda r: len(r[1]))
        return forms, [f"{a} 에 들어왔는데 마친 구역이 [{b}] 이면 끝까지 못 갑니다" for a, b in lost], start in good

    def at(self, i: int, p) -> tuple:
        ox, oy = self.areas[i]["at"]
        return ox + p[0], oy + p[1]

    def cell(self, i: int, r: int, c: int) -> tuple:
        """지뢰밭의 칸 (x, y, 너비, 높이). 끝 열은 벽 속까지 늘려 옆으로 못 돌아가게 한다."""
        f = self.areas[i]["field"]
        x, y = self.at(i, f["at"])
        x0, x1 = x + c * CELL[0], x + (c + 1) * CELL[0]
        return (x0 - (6 if c == 0 else 0), y + r * CELL[1], x1 - x0 + (6 if c == 0 else 0) + (6 if c == f["columns"] - 1 else 0), CELL[2])

    def step(self, i: int, r: int, c: int) -> tuple:
        x, y = self.at(i, self.areas[i]["field"]["at"])
        return x + c * CELL[0] + CELL[0] / 2 - .5, y + r * CELL[1] + CELL[2] / 2 - .5

    def lane(self, i: int, r: int, c: int) -> tuple:
        """r 째 줄 바로 위의 띠. r 이 줄 수와 같으면 마지막 줄 아래다."""
        x, y = self.step(i, r, c)
        return x, y - 2

    def banks(self, i: int) -> list[tuple]:
        """정비병이 쉬는 두 끝. 지뢰밭 위와 아래."""
        f = self.areas[i]["field"]
        x, y = self.at(i, f["at"])
        mid = x + f["columns"] * CELL[0] / 2 - .5
        return [(mid, y - 3), (mid, y + f["rows"] * CELL[1])]

    def units(self) -> dict[str, dict]:
        """맵에 나오는 유닛 → 이름과 값. 같은 종류를 두 역할에 쓰면 뒤의 것이 이긴다. clashes 가 먼저 막는다."""
        out = {}
        for _role, spec in self.cast():
            out[spec["unit"]] = {k: spec.get(k, 0) for k in ("name", "hp", "damage", "armor")}
        return out

    def cast(self):
        d = self.d
        yield from ((f"forms[{f['id']}]", f) for f in d["forms"])
        yield from ((f"guards.{k}", v) for k, v in d["guards"].items())
        yield from ((k, d[k]) for k in ("dog", "hostage", "guide", "missile") if k in d)
        if "alarm" in d:
            yield "alarm.backup", d["alarm"]["backup"]
        for a in self.areas:
            if "meet" in a:
                yield f"areas[{a['id']}].meet", a["meet"]
            if "boss" in a:
                b = a["boss"]
                yield f"areas[{a['id']}].boss", b
                if b.get("fake"):
                    yield f"areas[{a['id']}].boss.fake", {**b, "unit": b["fake"], "damage": b.get("fake_damage", 0)}

    def drawn(self, i: int) -> bool:
        """구역의 적이 서는 자리를 판마다 뽑는가."""
        a = self.areas[i]
        return any(map(dice, a.get("guards", []))) or "boss" in a and dice(a["boss"])

    def draws(self) -> dict[str, int]:
        """판마다 뽑는 것 → 가짓수."""
        out = {}
        for i, a in enumerate(self.areas):
            if self.drawn(i):
                out[f"seed {i}"] = 4
            for key, name in (("pickup", "spot"), ("loot", "loot")):
                if len(a.get(key, {}).get("spots", [])) > 1:          # 한 곳이면 늘 그 자리다
                    out[f"{name} {i}"] = len(a[key]["spots"])
            if "cells" in a:
                out[f"cell {i}"] = len(a["cells"])
            if "dogs" in a and "at" not in a["dogs"]:
                out[f"dog {i}"] = len(a["dogs"]["from"])
            if a.get("field", {}).get("draw"):
                out.update({f"row {i}.{r}": a["field"]["columns"] for r in range(a["field"]["rows"])})
        return out


CELL = (4, 4, 2)                                     # 지뢰밭 한 칸의 너비, 줄 간격, 줄 두께


def spots_of(a: dict):
    """구역에서 사람이나 적이 서야 하는 자리 (칸 이름, 자리)."""
    yield "in", a["in"]
    if "out" in a:
        yield "out", a["out"]
    yield from ((f"doors[{k}]", x["at"]) for k, x in enumerate(a.get("doors", [])))
    for key in ("panel", "launch", "target"):
        if key in a:
            yield key, a[key]
    yield from ((f"notes[{k}]", x["at"]) for k, x in enumerate(a.get("notes", [])))
    if "meet" in a:
        yield "meet", a["meet"]["at"]
    if "at" in a.get("dogs", {}):
        yield "dogs.at", a["dogs"]["at"]
    for i, g in enumerate(a.get("guards", [])):
        yield from ((f"guards[{i}].nodes[{k}]", p) for k, p in enumerate(g["nodes"]))
    for key, rows in (("pickup.spots", a.get("pickup", {}).get("spots", [])), ("loot.spots", a.get("loot", {}).get("spots", [])), ("food", a.get("food", [])), ("extra", a.get("extra", [])),
                      ("lures", a.get("lures", [])), ("cells", a.get("cells", [])), ("dogs.from", a.get("dogs", {}).get("from", [])), ("boss.spots", a.get("boss", {}).get("spots", []))):
        yield from ((f"{key}[{k}]", p) for k, p in enumerate(rows))


# --- 검사. 못 노는 것만 거절하고(judge), 취향과 채운 값은 알려 준다(advise) ---

def judge(d: dict, stats: dict) -> list[str]:
    """꼴은 맞지만 놀이가 안 되는 설계."""
    d = full(d)
    bad, m = [], d["map"]
    w, h = m["size"]
    if w not in ground.SIZES or h not in ground.SIZES or m["tileset"] not in ground.SETS:
        return [f"map: 크기는 {ground.SIZES}, 타일셋은 {sorted(ground.SETS)} 가운데서 고르세요"]
    _n, _wall, floor, soft, top = ground.SETS[m["tileset"]]
    pick = lambda where, v, ok: bad.append(f"{where}: {v}. 고를 것: {', '.join(map(str, ok))}") if v not in ok else None
    for where, rows, ok in [("map.ground", m["ground"], soft), ("map.top", m.get("top", []), top)] + [(f"areas[{a['id']}].ground", a.get("ground", []), soft) for a in d["areas"]]:
        bad += [f"{where}: {n} 은 이 타일셋에서 쓰지 않습니다. 고를 것: {', '.join(ok) or '없음'}. 문턱은 -0.9~0.9" for n, low in rows if n not in ok or not -.9 <= low <= .9]
    pick("map.style", m["style"], ("붓", "네모"))
    pick("map.outside", m.get("outside", "벽"), ("벽", "검정"))
    pick("difficulty", d["difficulty"], LEVELS)
    pick("win", d["win"], ("한 명", "닿은 사람", "모두"))
    if not 1 <= d["players"] <= SEATS:
        bad.append(f"players: 1~{SEATS} 입니다. 경비(P7)와 물건·문·인질(P8)이 두 자리를 씁니다")
    elif d["players"] < SEATS and "seats" not in d.get("bend", {}):
        bad.append(f"players: 사람 자리를 {SEATS - d['players']}개 비웁니다. 칸을 빼면 {SEATS}명입니다. 사용자가 바랐거나 컨셉에 꼭 필요하면 bend.seats 에 까닭을 적으세요")
    pick("scale", d["scale"], ("켬", "끔"))
    if len(d["grow"]) != SEATS or d["grow"][0] != 1 or sorted(d["grow"]) != list(d["grow"]) or d["grow"][-1] > 6:
        bad.append("grow: 1~6명일 때 적의 수를 혼자일 때의 몇 배로 할지 적는 수 여섯 개입니다. 첫째는 1이고 줄지 않으며 6 이하입니다")
    for k in d.get("skills", []):
        pick("skills", k, SKILLS)
    for k in d.get("bend", {}):
        pick("bend", k, BEND)
    ids, names = [f["id"] for f in d["forms"]], [a["id"] for a in d["areas"]]
    if len(set(ids)) != len(ids) or not 1 <= len(ids) <= 6:
        bad.append("forms: 서로 다른 id 로 1~6개. 첫째가 시작할 때의 몸이고, 다음부터 줍는 차례입니다")
    if len(set(names)) != len(names) or END in names or not 2 <= len(names) <= 14:
        bad.append(f"areas: 서로 다른 id 로 2~14개. '{END}' 은 이름으로 못 씁니다")
    for a in d["areas"]:
        w_ = f"areas[{a['id']}]"
        pick(f"{w_}.kind", a["kind"], KINDS)
        pick(f"{w_}.style", a.get("style", "붓"), ("붓", "네모"))
        if "tile" in a and (a["tile"] not in (floor, *soft) or not ground.square(d, a)):
            bad.append(f"{w_}.tile: 네모로 그리는 구역의 바닥입니다. 고를 것: {', '.join((floor, *soft))}")
        if ground.square(d, a) and m["tileset"] not in ground.WALLS:
            bad.append(f"{w_}.style: 이 타일셋에는 네모 벽으로 쓸 타일이 없습니다. 네모가 되는 타일셋: {sorted(ground.WALLS)}")
        for key, v in [("pickup.form", a.get("pickup", {}).get("form")), ("strip", a.get("strip")), ("form", a.get("form")), *[(f"doors[{k}].form", x.get("form")) for k, x in enumerate(a.get("doors", []))]]:
            if v is not None:
                pick(f"{w_}.{key}", v, ids)
        if "out" not in a and any(k in a for k in ("next", "need", "form", "door")) or "out" not in a and a is d["areas"][-1]:
            bad.append(f"{w_}: out 이 없습니다. next, need, form, door 는 out 에 딸린 칸이고 마지막 구역에는 out 이 꼭 있어야 합니다")
        if "field" in a and not a["field"].get("draw") and not (len(a["field"].get("safe", [])) == a["field"]["rows"] and all(1 <= c <= a["field"]["columns"] for c in a["field"]["safe"])):
            bad.append(f"{w_}.field: 줄마다 안전한 칸의 번호를 safe 에 적으세요(왼쪽이 1, rows 만큼). 판마다 뽑고 정비병이 알려 주게 하려면 draw")
        for key, to in [("next", a.get("next", END)), *[(f"doors[{k}].to", x["to"]) for k, x in enumerate(a.get("doors", []))]]:
            pick(f"{w_}.{key}", to, (*names, END))
        for key, rows in [("need", a.get("need", [])), *[(f"doors[{k}].need", x.get("need", [])) for k, x in enumerate(a.get("doors", []))]]:
            for v in rows:
                pick(f"{w_}.{key}", v, names)
        must = {"hostage": ("cells",), "missile": ("panel", "launch", "target", "gate"), "mines": ("field",), "boss": ("boss",), "steal": ("loot",)}
        for kind, keys in must.items():
            miss = [k for k in keys if (k in a) != (a["kind"] == kind)]
            if miss:
                bad.append(f"{w_}: {', '.join(miss)} 은 kind 가 {kind} 일 때만, 그때는 꼭 적습니다")
        if "wake" in a and a["kind"] != "hostage" or "dogs" in a and "at" not in a["dogs"] and a["kind"] != "hostage":
            bad.append(f"{w_}: 밟으면 나오는 개는 dogs.at 에 그 자리를 적습니다. dogs 를 at 없이 적거나 wake 를 적는 것은 kind 가 hostage 일 때만 됩니다")
        if (a.get("wake") or any(e["does"] == "경보" for e in a.get("eyes", [])) or a.get("boss", {}).get("punish") == "경보") and ("alarm" not in d or a.get("quiet")):
            bad.append(f"{w_}: 경보를 울리는 장치가 있습니다. alarm 을 적고 이 구역의 quiet 는 빼세요")
        for k, e in enumerate(a.get("eyes", [])):
            pick(f"{w_}.eyes[{k}].does", e["does"], ("경보", "죽음"))
            if not 1 <= e["on"] <= 20 or not 1.5 <= e["off"] <= 20 or not (2 <= e["box"][2] <= 10 and 2 <= e["box"][3] <= 10):
                bad.append(f"{w_}.eyes[{k}]: on 은 1~20초, off 는 1.5~20초(지나갈 틈), box 는 한 변 2~10타일입니다")
        if "boss" in a:
            pick(f"{w_}.boss.style", a["boss"]["style"], STYLES)
            pick(f"{w_}.boss.punish", a["boss"].get("punish", "없음"), ("개", "경보", "없음"))
            pick(f"{w_}.boss.order", a["boss"].get("order", "차례"), ("주사위", "차례"))
        for g in a.get("guards", []):
            pick(f"{w_}.guards.who", g["who"], d["guards"])
            pick(f"{w_}.guards.order", g.get("order", "차례"), ("주사위", "차례"))
    if "escape" in d:
        pick("escape.from", d["escape"]["from"], names)
    if bad:
        return bad
    kinds = {a["kind"] for a in d["areas"]}
    walker = any(a.get("field", {}).get("draw") for a in d["areas"])
    dogs = any("dogs" in a or a.get("boss", {}).get("punish") == "개" or a.get("boss", {}).get("rage", {}).get("call") for a in d["areas"])
    for key, on, why in (("dog", dogs, "개가 나오는 구역(dogs, punish, rage.call)"), ("hostage", "hostage" in kinds, "hostage 구역"), ("guide", walker, "field.draw 인 지뢰밭"), ("missile", "missile" in kinds, "missile 구역")):
        if on and key not in d:
            bad.append(f"{key}: {why} 이 있으니 적어야 합니다")
    for key in needs(d):
        where, k = key.split(".")
        if k not in d[where]:
            bad.append(f"{key}: 이 설계에서 쓰는 칸인데 빠졌습니다")
    if revive(d) and "board" not in d:
        bad.append("board: 다시 들어올 수 있는 맵이니 남은 수를 보이는 표의 이름을 적으세요")
    for role, spec in _roles(d):
        why = missing(spec["unit"], "placed" if role.endswith(".meet") else "create")
        if why or facts.building(spec["unit"]):
            bad.append(f"{role}.unit: {spec['unit']} 은 쓸 수 없습니다. {why or '건물입니다'}. 고를 것은 python3 recipe.py --units")
        elif not 1 <= spec["hp"] <= 60000 or not 0 <= spec.get("damage", 0) <= 2000 or not 0 <= spec.get("armor", 0) <= 50:
            bad.append(f"{role}: hp 는 1~60000, damage 는 0~2000, armor 는 0~50 입니다")
    if bad:
        return bad
    P = Plan(d, stats)
    return bad + _cast(P)[0] + _flow(P)[0] + _rooms(P)[0] + _words(d)[0]


def advise(d: dict, stats: dict) -> list[str]:
    """거절하지는 않지만 알아 둘 것. 안 적어서 채운 값도 여기서 알린다."""
    P, get = Plan(d, stats), lambda path: d.get(path) if "." not in path else d["map"].get(path.split(".")[1])
    filled = [f"{k}={v}" for k, v in DEFAULTS.items() if get(k) is None]
    pace = [f"{a['id']} {PACE[a['boss']['style']]}초" for a in P.areas if "boss" in a and "pace" not in a["boss"] and dice(a["boss"]) and a["boss"]["style"] != "tank"]
    out = [f"안 적어서 채운 값: {', '.join(filled)}"] if filled else []
    out += [f"boss.pace 를 안 적어 채운 값: {', '.join(pace)}"] if pace else []
    return out + _cast(P)[1] + _flow(P)[1] + _rooms(P)[1] + _words(d)[1]


def revive(d: dict) -> bool:
    """다시 들어올 수 있는 맵인가. 원본은 목숨이 하나다."""
    return bool(full(d)["lives"]) or any(a.get("extra") for a in d["areas"])


def needs(d: dict) -> list[str]:
    """이 설계가 실제로 쓰는 물건과 글."""
    d = full(d)
    has, A = lambda k: any(a.get(k) for a in d["areas"]), d["areas"]
    kinds, boss = {a["kind"] for a in A}, [a["boss"] for a in A if "boss" in a]
    pads = any("out" in a and "door" not in a for a in A)
    leaf, walker = any("door" in x for a in A for x in [a, *a.get("doors", [])]), any(a.get("field", {}).get("draw") for a in A)
    props = {p for p, on in (("out", pads), ("weapon", has("pickup")), ("loot", has("loot")), ("spot", has("pickup") or has("loot")), ("food", has("food")), ("extra", has("extra")), ("door", any("door" not in x for a in A for x in a.get("doors", []))),
                                       ("lure", has("lures")), ("drone", has("eyes")), ("panel", "missile" in kinds), ("target", "missile" in kinds), ("gate", "missile" in kinds or leaf), ("plate", walker)) if on}
    text = {"start", "out", "win"} | {t for t, on in (
        ("dead", revive(d)), ("back", revive(d)), ("lose_out", d.get("stay")), ("locked", bool(stops(d))), ("waiting", d["lift"][1] > 0), ("food", has("food")), ("extra", has("extra")), ("lure", has("lures")), ("hostage", "hostage" in kinds), ("saved", "hostage" in kinds), ("lost", "hostage" in kinds),
        ("lose_hostage", "hostage" in kinds), ("launch", "missile" in kinds), ("gate", "missile" in kinds or leaf), ("stripped", has("strip")), ("mine", "mines" in kinds), ("eye", any(e["does"] == "죽음" for a in A for e in a.get("eyes", []))),
        ("fake", any(b["style"] == "fake" for b in boss)), ("alarm", "alarm" in d), ("calm", "alarm" in d), ("lose_alarm", d.get("alarm", {}).get("limit")), ("team", d["win"] == "모두"), ("lose_time", "escape" in d)) if on}
    return [f"props.{k}" for p in sorted(props) for k in (p, p + "_name")] + [f"text.{t}" for t in sorted(text)]


def stops(d: dict) -> list[str]:
    """그냥 서서는 안 열릴 수 있는 문이 있는 구역."""
    lazy = lambda a: a["kind"] in ("sneak", "mines") or a["kind"] == "boss" and not a["boss"].get("must")
    kinds = {a["id"]: lazy(a) and "pickup" not in a for a in d["areas"]}
    return [a["id"] for a in d["areas"] for x in ([a] if "out" in a else []) + a.get("doors", []) if x.get("form") or not all(kinds.get(k) for k in x.get("need", [a["id"]])) or d.get("need") or d.get("alarm", {}).get("lock")]


def needs_text(d: dict) -> set[str]:
    return {k.split(".")[1] for k in needs(d) if k.startswith("text.")}


def _roles(d):
    yield from Plan.cast(type("Bare", (), {"d": d, "areas": d["areas"]})())


def _cast(P: Plan):
    bad, tips, seen, d = [], [], {}, P.d
    for role, spec in P.cast():
        if spec["unit"] in seen:
            bad.append(f"{role}.unit: {spec['unit']} 은 {seen[spec['unit']]} 이 이미 씁니다. 능력치와 이름은 종류마다 하나라 섞입니다")
        seen[spec["unit"]] = role
    drone = d["props"].get("drone")
    if drone and (drone not in drones() or drone in seen):
        bad.append(f"props.drone: 눈에 보이고 무기 없이 떠 있기만 하는 유닛이어야 합니다. 고를 것: {', '.join(drones())}")
    friends = [(k, u) for k, u in (("hostage", P.hostage), ("guide", P.guide)) if u] + [(f"areas[{a['id']}].meet", Unit(a["meet"], P.stats)) for a in P.areas if "meet" in a]
    for k, u in friends:
        if u.flies or not stays(u.type) or not u.speed:
            bad.append(f"{k}.unit: {u.type} 은 안 됩니다. 시킨 자리에 서 있고 땅을 걷는 유닛이어야 합니다")
        elif k == "guide" and u.cloaked:
            bad.append(f"guide.unit: {u.type} 은 늘 숨어 있습니다. 눈에 보여야 따라갑니다")
        elif k == "hostage" and u.type in WORKERS:
            bad.append(f"hostage.unit: {u.type} 은 일꾼이라 물건을 줍습니다. 일꾼이 아닌 유닛으로 바꾸세요")
        elif u.damage:
            bad.append(f"{k}.damage: 싸우지 않는 사람입니다. damage 를 빼세요. 무기가 있는 유닛이어도 피해를 0으로 둡니다")
        else:
            if u.notice and u.type not in UNARMED:
                tips.append(f"{k}: {u.type} 은 무기가 있는 유닛입니다. 피해는 0이지만 경비를 보면 쏘는 시늉을 할 수 있습니다. 게임에서 확인하세요")
            if u.cloaked:
                tips.append(f"{k}: {u.type} 은 늘 숨어 있어 가까이 가기 전에는 안 보입니다. enter 나 notes 에 어디 있는지 적으세요")
    for a in P.areas:
        if "meet" in a and not 1 <= len(a["meet"]["say"]) <= 5:
            bad.append(f"areas[{a['id']}].meet: say 는 1~5줄입니다")
    for i, u in enumerate(P.forms):
        who = f"forms[{d['forms'][i]['id']}]"
        if u.flies or not u.speed or not stays(u.type) or (bool(u.damage) != bool(u.notice) if u.type in SPEED else u.notice and not u.damage or u.damage and not u.ground):
            bad.append(f"{who}: 땅을 걷고 저 혼자 안 돌아다니는 유닛이어야 하고, 무기가 있는 유닛이면 damage 를 적고 없으면({', '.join(sorted(UNARMED))} 들) 뺍니다")
        if u.dies:
            tips.append(f"{who}: {u.type} 은 한 번 때리면 죽습니다. 싸움이 곧 끝이 됩니다")
        if u.type == "Zerg Lurker":
            tips.append(f"{who}: 땅에 묻혀야 때립니다. 묻기를 켜 두었습니다. 모의는 서서 쏘는 것으로 재니 게임에서 확인하세요")
    slow = min(u.speed for u in P.forms)
    for k, u in [*((f"guards.{k}", u) for k, u in P.guards.items()), *([("alarm.backup", P.backup)] if P.backup else [])]:
        if u.flies or not u.damage or not u.speed or not u.ground or not stays(u.type):
            bad.append(f"{k}: 걸어 다니며 땅을 쏘는 유닛이어야 합니다")
        elif unseen(u):
            bad.append(f"{k}: {unseen(u)}")
        elif u.notice >= P.forms[0].sight and k != "alarm.backup":
            bad.append(f"{k}: {u.type} 은 {u.notice}타일에서 알아챕니다. 요원의 시야({P.forms[0].sight})보다 짧아야 먼저 보고 피합니다")
        elif u.notice > 5:
            tips.append(f"{k}: {u.type} 은 {u.notice}타일에서 알아챕니다. 요원 시야({P.forms[0].sight})와 차이가 작아 피할 틈이 짧습니다")
    if P.dog and (not P.dog.damage or not P.dog.ground or P.dog.flies or P.dog.speed <= slow or P.dog.range > 1.5):
        bad.append("dog: 요원보다 빠르고 붙어서 무는 땅 유닛이어야 합니다")
    elif P.dog and unseen(P.dog):
        bad.append(f"dog: {unseen(P.dog)}")
    elif P.dog and not stays(P.dog.type):
        tips.append(f"dog: {P.dog.type} 은 나온 지 75초쯤 지나면 저절로 죽습니다")
    if P.missile and (P.missile.flies or P.missile.speed <= slow * 1.3 or P.missile.damage):
        bad.append("missile: 요원보다 훨씬 빠른 지상 유닛이고 damage 는 안 적습니다. 쏘고 다니면 미사일이 아닙니다")
    elif P.missile and P.guards and P.missile.hp > 3 * min(u.damage for u in P.guards.values()):
        tips.append("missile.hp: 경비병에게 네 대 넘게 버팁니다. 그냥 뚫고 가게 됩니다")
    for i, b in P.boss.items():
        s, who = P.areas[i]["boss"], f"areas[{P.areas[i]['id']}].boss"
        if not b.damage or (s["style"] == "air") != b.flies or (s["style"] == "tank") != (b.type in SIEGE):
            bad.append(f"{who}.unit: {b.type} 은 {s['style']} 에 안 맞습니다. air 는 나는 유닛, tank 는 시즈 모드({', '.join(sorted(SIEGE))}), 나머지는 걷는 유닛")
        elif not b.ground or not stays(b.type):
            bad.append(f"{who}.unit: {b.type} 은 땅에 있는 요원을 못 때리거나 곧 죽습니다. 땅을 때리는 유닛으로 바꾸세요")
        elif unseen(b):
            bad.append(f"{who}.unit: {unseen(b)}")
        if "Arbiter" in b.type:
            tips.append(f"{who}.unit: 아비터는 곁의 적을 숨깁니다. 이 구역의 경비가 안 보일 수 있습니다. 게임에서 확인하세요")
        if (s["style"] == "fake") != bool(s.get("fake")) or s.get("fake") and not twins(s["unit"], s["fake"]):
            bad.append(f"{who}.fake: fake 일 때만, 그림이 같은 짝으로 적습니다. 짝: {' / '.join(' = '.join(g) for g in alike())}")
        if not (1 if s["style"] == "tank" else 2) <= len(s["spots"]) <= 4:
            bad.append(f"{who}.spots: 2~4곳입니다. tank 는 1~4곳")
        if s["style"] == "tank" and len(s["spots"]) > 1 and not dice(s):
            bad.append(f"{who}.spots: 안 움직이는 보스가 설 자리가 여럿입니다. 한 곳만 적거나, 판마다 뽑으려면 order 를 주사위로 적으세요")
        for f in sorted(P.enters[i]) if s.get("must") else [min(P.enters[i], default=0)]:          # 꼭 안 잡아도 되는 보스는 처음 만날 때의 무기로만 본다
            mine = P.forms[max(f, P.gives.get(i, f))]
            if not s.get("must") and (not mine.damage or b.flies and not mine.up):
                tips.append(f"{who}: {mine.name} 으로는 못 잡습니다. 피해서 지나가야 합니다")
                continue
            if not mine.damage or b.flies and not mine.up:
                bad.append(f"{who}: {mine.name or mine.type} 으로 들어오면 이 보스를 못 잡습니다. 앞에서 {'하늘을 쏘는 ' if b.flies else ''}무기를 주거나(pickup) 그 길을 막으세요")
                continue
            if s["style"] == "sniper" and mine.range <= b.range:
                tips.append(f"{who}: {mine.type} 의 사거리 {mine.range:.0f} 이 저격수의 {b.range:.0f} 보다 짧습니다. 벽을 끼고 붙어야만 잡습니다")
            if s["style"] == "runner" and b.speed <= mine.speed:
                tips.append(f"{who}.unit: 요원보다 느려서 runner 답지 않습니다")
            half = sizes(d)[-2] if len(sizes(d)) > 1 else 1     # 여섯이 한데 모여 쉬지 않고 쏘는 일은 드물다
            t = last(b, mine, half)
            if t < 5:
                bad.append(f"{who}.hp: {half}명이 쉬지 않고 쏘면 {t:.0f}초 만에 죽습니다. 5초는 넘게 버티게 올리세요({mine.type} 한 발에 {mine.bite(b):.1f} 들어갑니다)")
    rough = [f"{u.type}({facts.rough(u.type)})" for u in {u.type: u for u in [*P.forms, *P.guards.values(), *P.boss.values(), *(x for x in (P.dog, P.backup) if x)] if u.type not in SPEED}.values() if facts.rough(u.type)]
    if rough:
        tips.append(f"모의가 힘을 잘 못 재는 유닛: {', '.join(rough)}. 난이도를 게임에서 확인하세요")
    if P.bare:
        near = max((u.notice for u in [*P.guards.values(), *P.boss.values()]), default=0)
        tips.append(f"forms: 요원이 숨는 유닛이라 경비가 사람의 시야를 함께 보게 했습니다. 벽 뒤라도 들킵니다(가장 멀리 보는 적이 {near}타일). 글에 벽 뒤는 안 보인다고 적었으면 고치세요")
    return bad, tips


def unseen(u: Unit) -> str:
    """요원이 먼저 보고 피할 수 없는 적인가. 걸어 다니는 탐지 유닛이 없어 맵이 챙겨 줄 수 없다."""
    if u.cloaked:
        return f"{u.type} 은 늘 숨어 있어 요원이 먼저 보고 피할 수 없습니다. 보이는 유닛으로 바꾸세요"
    if u.type == "Zerg Lurker":
        return "러커는 묻혀야 때립니다. 돌 때는 못 때리고 묻히면 안 보입니다. 걸어 다니며 쏘는 유닛으로 바꾸세요"
    return ""


def alike() -> list[list[str]]:
    """그림이 같은 걷는 유닛의 묶음."""
    rows = {}
    for n, r in facts.table().items():
        if facts.gun(n) and not r["flyer"] and facts.pace(n) and not hidden(n) and not missing(n):
            rows.setdefault(r["flingy"], []).append(n)
    return [g for g in rows.values() if len(g) > 1]


def last(boss: Unit, form: Unit, n: int) -> float:
    """n 명이 쉬지 않고 쏠 때 보스가 버티는 초."""
    return boss.hp / max(.1, n * form.bite(boss) / form.gap)


def _flow(P: Plan):
    bad, tips, d, kinds = [], [], P.d, [a["kind"] for a in P.areas]
    rescue = kinds.count("hostage")
    if rescue and "need" not in d or not (1 <= d["need"] <= rescue if rescue else d.get("need", 0) == 0):
        bad.append(f"need: 살려야 하는 인질 수입니다. hostage 구역이 {rescue}곳이니 {f'1~{rescue}' if rescue else '적지 않습니다'}")
    if not any(x["to"] is None for i in range(len(kinds)) for x in P.exits(i)):
        bad.append(f"areas: '{END}' 으로 나가는 승강기가 없습니다. 이길 수 없습니다")
    unseen = [a["id"] for i, a in enumerate(P.areas) if not P.enters[i]]
    if unseen:
        bad.append(f"areas: 아무 승강기도 가지 않거나 못 들어가는 구역: {', '.join(unseen)}")
    if P.stuck:
        bad.append(f"areas 의 next, doors, need: 갇히는 길이 있습니다. {' / '.join(P.stuck[:3])}{' …' if len(P.stuck) > 3 else ''}. 되돌아가는 문을 두거나 need 를 고치세요")
    elif P.traps:
        bad.append(f"areas 의 next, doors: 미사일은 한 사람에 하나라, 모두 쓰고 나면 온 길에 따라 갇힙니다. {P.traps[0]}. 되돌아가는 문을 두거나 again 을 적으세요")
    if P.wrecks and "lose_missile" not in d["text"]:
        bad.append("text.lose_missile: 이 설계에서 쓰는 칸인데 빠졌습니다. 미사일을 모두 쓰면 더 갈 길이 없어 집니다")
    if kinds.count("missile") > 5 and "again" not in d:
        bad.append("areas: 한 사람에 하나인 missile 구역은 5곳까지입니다. again 을 적으면 더 됩니다")
    if "missile" in kinds and "again" not in d and not P.wrecks and "lose_missile" in d["text"]:
        bad.append("text.lose_missile: 미사일을 모두 써도 다른 길로 끝에 갈 수 있으니 지지 않습니다. 이 글을 빼고, 미사일 구역의 enter 에 어디로 돌아가면 되는지 적으세요")
    tables = {"alarm.count": d.get("alarm", {}).get("count", 0)}
    for i, a in enumerate(P.areas):
        who = f"areas[{a['id']}]"
        tables.update({f"{who}.guards[{g['who']}].count": g.get("count", 1) for g in a.get("guards", [])})
        tables.update({f"{who}.dogs.count": a.get("dogs", {}).get("count", 0)})
        for key in ("pickup", "loot"):
            if key in a and not 1 <= len(a[key]["spots"]) <= 4:
                bad.append(f"{who}.{key}.spots: 1~4곳입니다. 한 곳이면 늘 그 자리에 있고, 여럿이면 판마다 한 곳에만 놓입니다")
        if i in P.gives and P.enters[i] and min(P.enters[i]) >= P.gives[i]:
            bad.append(f"{who}.pickup.form: 언제나 그보다 나은 것을 들고 옵니다. 주울 까닭이 없습니다. forms 의 차례대로 더 뒤의 무기를 두세요")
        if "cells" in a and not 1 <= len(a["cells"]) <= 4 or "dogs" in a and not 1 <= len(a["dogs"]["from"]) <= 4 or len(a.get("eyes", [])) > 4 or len(a.get("doors", [])) > 3 or len(a.get("notes", [])) > 4:
            bad.append(f"{who}: cells, dogs.from, eyes, notes 는 4곳까지, doors 는 3개까지입니다")
        for k, x in [("", a), *((f"doors[{k}].", x) for k, x in enumerate(a.get("doors", [])))]:
            if "door" in x:
                bx, by_, bw, bh = x["door"]
                at, to = x["at"] if k else a["out"], x.get("to", a.get("next", [*[y["id"] for y in P.areas[1:]], END][i]))
                if to == END:
                    bad.append(f"{who}.{k}door: 끝으로 나가는 곳은 문이 아니라 밟는 자리입니다. door 를 빼세요")
                if bw < 2 or bh < 2 or any(v != int(v) for v in x["door"]) or bx < 0 or by_ < 0 or bx + bw > a["size"][0] or by_ + bh > a["size"][1]:
                    bad.append(f"{who}.{k}door: 구역 상자 안의 정수이고 한 변이 2타일 이상이어야 합니다")
                elif not (bx - GRIP <= at[0] + .5 <= bx + bw + GRIP and by_ - GRIP <= at[1] + .5 <= by_ + bh + GRIP) or bx <= at[0] < bx + bw and by_ <= at[1] < by_ + bh:
                    bad.append(f"{who}.{k}{'at' if k else 'out'}: 문을 여는 자리는 문짝(door)에서 {GRIP}타일 안, 문짝 밖이어야 합니다")

        if a["kind"] not in ("boss", "mines") and not a.get("guards") and not a.get("eyes"):
            tips.append(f"{who}: 순찰도 감시 드론도 없습니다. 그냥 걸어가는 구역입니다")
        names = [g["who"] for g in a.get("guards", [])]
        if len(set(names)) != len(names):
            bad.append(f"{who}.guards: 한 구역의 순찰은 who 가 저마다 달라야 합니다. 같은 종류는 한 명령에 함께 움직입니다. 고를 것: {', '.join(d['guards'])}")
        for g in a.get("guards", []):
            if not 1 <= len(g["nodes"]) <= 4 or any(not 0 <= by(g.get("count", 1), n) <= 8 for n in range(1, 7)) or not .5 <= g.get("beat", d["beat"]) <= 20:
                bad.append(f"{who}.guards[{g['who']}]: nodes 는 1~4곳(한 곳이면 서 있는 보초), count 는 0~8명, beat 는 0.5~20초입니다")
        if "field" in a and not (2 <= a["field"]["rows"] <= 6 and 2 <= a["field"]["columns"] <= 4):
            bad.append(f"{who}.field: rows 는 2~6, columns 는 2~4 입니다")
        r = a.get("boss", {}).get("rage")
        if r and not (5 <= r["after"] <= 180 and .5 <= r["pace"] <= 20 and 0 <= r["call"] <= 6):
            bad.append(f"{who}.boss.rage: after 는 5~180초, pace 는 0.5~20초, call 은 0~6마리입니다")
        if a["kind"] == "boss" == kinds[i - 1] and i:
            tips.append(f"{who}: 보스가 잇달아 나옵니다. 숨어드는 맛이 옅어집니다")
        if any(k != a["id"] for x in [a, *a.get("doors", [])] for k in x.get("need", [])) and not any(x["to"] is not None and x["to"] != i for x in P.exits(i) if not x["need"]):
            tips.append(f"{who}: 다른 구역의 일을 마쳐야 열리는 문이 있습니다. 어디로 가야 하는지 enter 에 적으세요")
    down = [k for k, t in tables.items() if isinstance(t, list) and sorted(t) != t]
    if down:
        bad.append(f"{', '.join(down[:4])}: 사람이 늘수록 적이 줄어듭니다. 혼자일 때의 수부터 줄지 않게 적으세요")
    guards = [(i, count) for i, u, _n, count, *_r in P.patrols if u is not P.boss.get(i)]
    if d["scale"] == "켬":
        tips.append(f"인원 보정 켬: 적의 수만 늡니다. 서 있는 경비 {', '.join(f'{n}명일 때 {sum(by(t, n) for _i, t in guards)}' for n in sizes(d))}")
        alone = [P.areas[i]["id"] for i in P.boss if d["players"] > 1 and not any(k == i and by(t, d["players"]) for k, t in guards)]
        if alone:
            tips.append(f"보스만 있는 구역({', '.join(alone)}): 보스는 하나라 사람이 늘어도 그대로입니다. 여럿일 때만 나오는 부하를 guards 에 count [0, ...] 로 적을 수 있습니다")
    else:
        tips.append(f"인원 보정 끔: 몇 명이 하든 {d['players']}명일 때의 적이 나옵니다")
    if not 0 <= d["lives"] <= 9:
        bad.append("lives: 한 사람이 다시 들어올 수 있는 수입니다. 0~9(안 적으면 0, 목숨 하나)")
    if not .5 <= d["beat"] <= 20 or not 2 <= d["lift"][0] <= 20 or not 0 <= d["lift"][1] <= 20 or 0 < d["lift"][1] < 1:
        bad.append("beat 는 0.5~20초, lift 는 [서 있는 2~20초, 안 오는 0초(늘 열림)나 1~20초] 입니다")
    if d["lead"][0] and not .5 <= d["lead"][0] <= 4 or d["lead"][1] and not 10 <= d["lead"][1] <= 120:
        bad.append("lead: [들어설 때 승강기를 비추는 초, 미니맵에 다시 찍는 초] 입니다. 끄려면 0, 켜면 0.5~4 와 10~120")
    if not revive(d) and d.get("win") == "모두" and len(P.areas) > 6:
        tips.append("win: 목숨이 하나뿐인데 모두 모여야 끝납니다. 죽은 사람은 빼고 셉니다")
    if not 1 <= d.get("respawn", 4) <= 30 or not 1 <= d.get("again", 6) <= 30:
        bad.append("respawn, again: 1~30초입니다")
    if "alarm" in d:
        al = d["alarm"]
        if not any(al.get(k) for k in ("near", "kill", "fall")) and not any(a.get("wake") or a.get("eyes") for a in P.areas):
            bad.append("alarm: 울리는 까닭이 없습니다. near, kill, fall 가운데 하나를 적거나 구역에 eyes, wake 를 두세요")
        if al.get("near") and not 1 <= al["near"] <= 4 or not 4 <= al["last"] <= 60 or not 0 <= al.get("limit", 0) <= 9 or any(not 0 <= by(al["count"], n) <= 6 for n in range(1, 7)):
            bad.append("alarm: near 는 1~4타일, last 는 4~60초, limit 는 0(없음)~9번, count 는 0~6명입니다")
        if al.get("near", 0) > 2.5:
            tips.append(f"alarm.near: {al['near']}타일은 얇은 벽 너머에서도 걸립니다. 게임에는 시야를 재는 조건이 없어 거리로만 잽니다")
        if not P.loud:
            bad.append("alarm: 모든 구역이 quiet 입니다. 경보가 울릴 데가 없습니다")
    if "escape" in d and not 20 <= d["escape"]["clock"] <= 1500:
        bad.append("escape.clock: 화면 시계로 20~1500 입니다(시계 1은 실제 0.67초)")
    # 취향. 알려 주기만 한다
    if kinds[0] != "sneak" or "pickup" in P.areas[0]:
        tips.append("areas[0]: 숨어드는 것부터 배우는 구역이 아닙니다. enter 에 첫 할 일을 또렷이 적으세요")
    if len(P.forms) == 1 and P.boss:
        tips.append("forms 가 하나라 무기가 안 바뀝니다")
    unused = set(P.form_no.values()) - {0} - set(P.gives.values())
    if unused:
        tips.append(f"forms: 주울 수 없는 무기 {', '.join(d['forms'][k]['id'] for k in sorted(unused))}")
    if len(set(kinds)) < 3:
        tips.append(f"areas: 구역 종류가 {len(set(kinds))}가지입니다. 하는 일이 단조로울 수 있습니다")
    changed = [name for name, on in (("주사위 순찰", any(P.drawn(i) for i in range(len(P.areas)))), ("승강기 기다리기(lift)", d["lift"][1] > 0), ("다시 들어오기(lives)", revive(d)), ("인질 데려가기(hostage)", rescue),
                                     ("판마다 뽑는 지뢰밭(field.draw)", any(a.get("field", {}).get("draw") for a in P.areas)), ("잡아야 열리는 보스(boss.must)", any(a.get("boss", {}).get("must") for a in P.areas)),
                                     ("문 없이 옮겨 다니기", not P.leaves), ("길 안내(lead)", any(d["lead"])), ("경보(alarm)", "alarm" in d), ("감시 드론(eyes)", any(a.get("eyes") for a in P.areas)), ("시계(escape)", "escape" in d)) if on]
    if changed:
        tips.append(f"원본과 다르게 고른 것: {', '.join(changed)}")
    if d.get("skills"):
        tips.append("skills: 모의는 기술을 안 씁니다. 실제로는 더 쉽습니다")
    if any(a.get("lures") for a in P.areas):
        tips.append("lures: 모의는 미끼를 안 씁니다. 실제로는 더 쉽습니다")
    return bad, tips


def _rooms(P: Plan):
    bad, tips, (w, h) = [], [], P.d["map"]["size"]
    boxes = [(a["id"], *a["at"], *a["size"]) for a in P.areas]
    for n, x, y, a, b in boxes:
        if x < 0 or y < 0 or x + a > w or y + b > h or x % 2 or any(v != int(v) for v in (x, y)):
            bad.append(f"areas[{n}].at: 맵 {w}x{h} 안이고 가로가 짝수인 정수여야 합니다")
        bad += [f"areas[{n}].at: {o} 의 상자와 겹칩니다" for o, x2, y2, a2, b2 in boxes if o < n and x < x2 + a2 and x2 < x + a and y < y2 + b2 and y2 < y + b]
    for a in P.areas:
        sharp, walls = ground.square(P.d, a), [*a.get("cover", []), *a.get("pit", [])]
        for key, p in spots_of(a):
            if ground.inside(a, *p, sharp) < (.4 if sharp else 1):
                bad.append(f"areas[{a['id']}].{key}: {p} 가 바닥 밖이거나 벽에 너무 붙었습니다. floor 안쪽으로 1타일 넘게 옮기세요")
            if any(cx - 1 <= p[0] < cx + cw + 1 and cy - 1 <= p[1] < cy + ch + 1 for cx, cy, cw, ch in walls):
                bad.append(f"areas[{a['id']}].{key}: {p} 가 벽 조각(cover)이나 구덩이(pit)와 겹칩니다. 1타일 넘게 떼세요")
        foes = [(f"guards[{i}].nodes[{k}]", p) for i, g in enumerate(a.get("guards", [])) for k, p in enumerate(g["nodes"])]
        foes += [("dogs.from", p) for p in a.get("dogs", {}).get("from", [])] + [("boss.spots", p) for p in a.get("boss", {}).get("spots", [])]
        i = P.no[a["id"]]
        gates = [(box[0] + box[2] / 2 - a["at"][0], box[1] + box[3] / 2 - a["at"][1]) for _k, j, _n, box in P.leaves if j == i]
        for key, p in foes:
            for q in [a["in"], *gates]:
                if far(p, q) < 6:
                    bad.append(f"areas[{a['id']}].{key}: {p} 는 들어오는 자리 {[round(v, 1) for v in q]} 에서 {far(p, q):.1f}타일입니다. 6타일 넘게 떼세요. 들어오자마자 맞습니다")
                    break
        for k, e in enumerate(a.get("eyes", [])):
            x, y, bw, bh = e["box"]
            if x - 2 <= a["in"][0] <= x + bw + 1 and y - 2 <= a["in"][1] <= y + bh + 1:
                bad.append(f"areas[{a['id']}].eyes[{k}]: 들어오는 자리를 덮습니다. 2타일 넘게 떼세요")
    return bad, tips


TAG = re.compile(r"\{([^{}]*)\}")
COLORS = {"기본": 2, "노랑": 3, "흰색": 4, "빨강": 6, "초록": 7}


def _words(d: dict):
    good = re.compile(r"sound(\\[A-Za-z0-9 _-]+)+\.wav", re.I)
    bad = [f"sounds.{k}: {v}. 고를 것: {', '.join(SOUNDS)}, 아니면 게임에 든 소리의 경로(sound\\\\Misc\\\\Buzz.wav 꼴)" for k, v in d["sounds"].items() if v not in SOUNDS and not good.fullmatch(v)]
    tips, p, used = [], d["props"], []
    for k, ok in (("weapon", ITEMS), ("loot", ITEMS), ("food", ITEMS), ("extra", ITEMS), ("spot", PADS), ("out", PADS), ("door", PADS), ("lure", PADS), ("panel", PADS), ("target", PADS), ("plate", PADS)):
        if k in p:
            used.append(p[k])
            if p[k] not in ok:
                bad.append(f"props.{k}: {p[k]}. 고를 것: {', '.join(ok)}")
    if "gate" in p:
        used.append(p["gate"])
        why = gate_fault(p["gate"])
        if why:
            bad.append(f"props.gate: {p['gate']}. {why}. 길을 막는 건물이면 됩니다(추천: {', '.join(GATES)})")
        else:
            w, h = gate_size(p["gate"])
            small = [a["id"] for a in d["areas"] for x in [a, *a.get("doors", [])] for box in (x.get("door"), x.get("gate")) if box and (w - box[2] > 1 or h - box[3] > 1)]
            if small:
                bad.append(f"props.gate: {p['gate']} 은 {w}x{h}타일이라 {', '.join(dict.fromkeys(small))} 의 문 상자보다 큽니다. 작은 건물로 바꾸거나 문 상자와 통로를 넓히세요")
    twice = {v for v in used if used.count(v) > 1}
    if twice:
        bad.append(f"props: {', '.join(sorted(twice))} 을 두 번 씁니다. 이름은 종류마다 하나라 쓰임마다 달라야 합니다")
    if len(d["forces"]) != 2 or not 1 <= len(d["briefing"]) <= 8:
        bad.append("forces 는 이름 둘(사람, 적), briefing 은 1~8줄입니다")
    if len(d["choices"]) < 2:
        tips.append("choices: 사람이 계속 하게 되는 고민을 둘 이상 적어 보세요. 없으면 할 일만 있고 고를 것이 없는 맵입니다")
    rows = [(f"text.{k}", v, 60) for k, v in d["text"].items()] + [(f"areas[{a['id']}].enter", a["enter"], 80) for a in d["areas"]]
    rows += [(f"areas[{a['id']}].{k}.say", a[k]["say"], 60) for a in d["areas"] for k in ("pickup", "loot", "boss") if k in a]
    rows += [(f"areas[{a['id']}].notes[{k}].say", x["say"], 70) for a in d["areas"] for k, x in enumerate(a.get("notes", []))]
    talk = [(f"areas[{a['id']}].meet.say[{k}]", v, 70) for a in d["areas"] if "meet" in a for k, v in enumerate(a["meet"]["say"])]
    rows += [("escape.say", d["escape"]["say"], 60)] if "escape" in d else []
    for where, v, most in rows + talk + [(f"areas[{a['id']}].meet.objectives", a["meet"]["objectives"], 260) for a in d["areas"] if "objectives" in a.get("meet", {})] + [("title", d["title"], 24), ("objectives", d["objectives"], 260), ("description", d["description"], 120)]:
        bad += [f"{where}: 모르는 표시 {{{t}}}. 색은 {', '.join(COLORS)}, 값은 인질, 필요, 수" for t in TAG.findall(v) if t not in (*COLORS, "인질", "필요", "수")]
        if len(TAG.sub("", v)) > most:
            bad.append(f"{where}: {most}자를 넘습니다. 쫓기면서 읽을 글이라 짧아야 합니다")
        if re.search(r"[가-힣]\([가-힣]{1,2}\)", v):
            bad.append(f"{where}: '을(를)' 처럼 적지 말고 받침에 맞게 쓰세요")
    lost = [c for c in ("노랑", "초록", "빨강") if "{" + c + "}" not in d["objectives"]]
    if lost:
        bad.append(f"objectives: 제목은 {{노랑}}, 이기는 조건은 {{초록}}, 지는 조건은 {{빨강}} 으로 띄우세요. 빠진 색: {', '.join(lost)}")
    plain = [w for w, v, _m in rows if not set(TAG.findall(v)) & {"노랑", "흰색", "빨강", "초록"} and w != "text.back"]
    if plain:
        tips.append(f"{', '.join(plain[:6])}: 색이 없습니다. 가야 할 곳, 조심할 것, 얻은 것 가운데 낱말 하나를 색으로 띄우세요")
    if revive(d) and "{수}" not in d["text"]["dead"]:
        bad.append("text.dead: 남은 재투입 {수} 가 있어야 합니다")
    if d.get("alarm", {}).get("limit") and "{수}" not in d["text"]["alarm"]:
        bad.append("text.alarm: 경보 횟수로 지는 맵이니 앞으로 몇 번 남았는지 {수} 가 있어야 합니다")
    return bad, tips
