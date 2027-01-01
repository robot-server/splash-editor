"""설계 파일의 칸과 꼴, 그리고 설계만 보고 알 수 있는 잘못. 맵마다 다른 값은 여기 없다."""
from __future__ import annotations

import json
import math
import os
import re

import ground

HERE = os.path.dirname(os.path.realpath(__file__))
KINDS = {
    "sneak": "순찰을 피해 승강기까지 간다. pickup 을 두면 무기를 주워야 승강기가 열린다",
    "steal": "여러 곳 가운데 한 곳에 있는 물건을 찾아 챙긴다. 다른 구역의 문을 여는 열쇠로도 쓴다",
    "hostage": "방 여럿 가운데 하나에 갇힌 인질을 찾아 승강기까지 데려간다. 데리고 나서면 개가 풀리거나 경보가 울리게 할 수 있다",
    "missile": "조종기를 밟고 나온 유도 미사일을 경비 사이로 몰아 과녁을 맞히면 문이 열린다",
    "mines": "지뢰밭을 건넌다. 줄마다 안전한 칸이 하나이고 정비병만 그 길을 안다",
    "boss": "보스를 잡아야 승강기가 열린다. style 마다 요령이 다르다",
}
STYLES = {
    "runner": "빠르게 자리를 옮기며 쏜다. 벽 뒤에 있다가 가까이 왔을 때만 쏜다",
    "sniper": "사거리가 길다. 더 긴 총으로 사거리 끝에서 쏜다. 가끔 자리를 옮긴다",
    "tank": "멀리서는 한 방에 크게 다친다. 벽을 따라 바짝 붙으면 못 쏜다",
    "fake": "똑같이 생긴 여럿 가운데 진짜만 걸어 다닌다. 가짜를 죽이면 punish 대로 벌을 받는다",
    "air": "날아다닌다. 하늘을 쏘는 무기가 있어야 한다. 다가올 때 쏘고 벽을 끼고 물러나 회복한다",
}
# 이동 속도(픽셀/프레임). 널리 알려진 값이고 맵이 바꿀 수 없다. 여기 있는 유닛만 쓸 수 있다.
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
         {"Protoss Zealot", "Fenix (Zealot)"}, {"Terran Ghost", "Alexei Stukov (Ghost)"}]       # 그림이 같은 짝
UNARMED = {"Terran Civilian", "Terran Medic", "Terran SCV", "Protoss Probe"}
SIEGE = {"Terran Siege Tank (Siege Mode)", "Edmund Duke (Siege Mode)"}
ITEMS = ("Psi Emitter", "Data Disc", "Young Chrysalis", "Khaydarin Crystal", "Uraj Crystal", "Khalis Crystal", "Flag",
         "Protoss Vespene Gas Orb Type 1", "Terran Vespene Gas Tank Type 1", "Zerg Vespene Gas Sac Type 1")
PADS = ("Terran Beacon", "Zerg Beacon", "Protoss Beacon", "Terran Flag Beacon", "Zerg Flag Beacon", "Protoss Flag Beacon")
GATES = {"Terran Supply Depot": (3, 2), "Protoss Shield Battery": (3, 2), "Terran Academy": (3, 2), "Protoss Pylon": (2, 2), "Zerg Creep Colony": (2, 2), "Terran Missile Turret": (2, 2)}
DRONES = ("Terran Science Vessel", "Magellan (Science Vessel)", "Terran Dropship", "Protoss Shuttle", "Zerg Overlord", "Zerg Queen")     # 떠 있기만 하는 유닛
SOUNDS = ("Buzz", "Button", "PError", "PRescue", "TRescue", "ZRescue", "Transmission", "YouWin", "YouLose", "ZOvTra01", "PPwrDown")
SKILLS = {"은신": 10, "스팀팩": 0, "락다운": 1}      # 이름 → 기술 번호
END = "끝"
LEVELS = {                                       # 난이도 → 정한 인원으로 했을 때 (보통 낮게, 보통 높게, 잘함 낮게, 막무가내 높게, 답을 알고 달림 높게)
    "쉬움": (60, 100, 70, 45, 50), "보통": (35, 85, 50, 20, 25), "어려움": (12, 60, 25, 10, 15), "아주 어려움": (2, 35, 8, 5, 10)}
BEND = {"memorize": "답을 외우면 안 보고 달려도 깨지는 맵", "rush": "보지 않고 막 달려도 되는 맵", "alike": "예시나 앞서 만든 맵과 일부러 비슷한 맵"}

UNIT = {"unit": "글", "name": "글", "hp": "정수", "damage?": "정수", "armor?": "정수"}
PATROL = {"who": "글", "nodes": ["자리"], "count?": "몫", "order?": "글", "beat?": "수"}
AREA = {"id": "글", "kind": "글", "at": "자리", "size": "자리", "style?": "글", "tile?": "글", "floor": ["도형"], "cover?": ["네모"], "pit?": ["네모"], "ground?": ["무늬"],
        "in": "자리", "out": "자리", "next?": "글", "need?": ["글"], "doors?": [{"at": "자리", "to": "글", "need?": ["글"]}], "enter": "글", "guards?": [PATROL], "strip?": "글",
        "pickup?": {"form": "글", "spots": ["자리"], "say": "글"}, "loot?": {"spots": ["자리"], "say": "글"}, "food?": ["자리"], "extra?": ["자리"], "lures?": ["자리"],
        "eyes?": [{"box": "네모", "on": "수", "off": "수", "does": "글"}], "quiet?": "참",
        "cells?": ["자리"], "dogs?": {"count": "몫", "from": ["자리"]}, "wake?": "참",
        "panel?": "자리", "launch?": "자리", "target?": "자리", "gate?": "네모",
        "field?": {"at": "자리", "columns": "정수", "rows": "정수"},
        "boss?": {"style": "글", "unit": "글", "name": "글", "hp": "정수", "damage": "정수", "armor?": "정수", "share?": "몫", "spots": ["자리"],
                  "pace?": "수", "rage?": {"after": "수", "pace": "수", "call": "정수"}, "fake?": "글", "fake_damage?": "정수", "punish?": "글", "say": "글"}}
WORDS = {
    "start": "시작할 때 모두에게", "waiting": "승강기에 섰는데 아직 안 왔을 때", "locked": "할 일이 남아 승강기가 안 열릴 때", "dead": "죽었을 때. {수} 는 남은 재투입",
    "back": "다시 들어왔을 때", "out": "재투입이 없을 때 죽은 사람에게", "food": "치료약을 먹었을 때", "extra": "재투입 상자를 주웠을 때", "lure": "미끼를 켰을 때",
    "hostage": "인질을 만났을 때 모두에게", "saved": "인질을 내보냈을 때 모두에게", "lost": "인질이 죽었을 때 모두에게",
    "launch": "미사일이 나왔을 때 조종하는 사람에게", "gate": "문이 열렸을 때 모두에게", "stripped": "무기를 빼앗겼을 때", "mine": "지뢰를 밟았을 때",
    "eye": "감시 드론에 걸려 죽었을 때", "fake": "가짜를 죽였을 때 모두에게", "alarm": "경보가 울렸을 때 모두에게. {수} 는 앞으로 몇 번 더 걸려도 되는지", "calm": "경보가 꺼졌을 때 모두에게",
    "team": "마지막 승강기에서 다른 사람을 기다릴 때", "win": "이겼을 때", "lose_out": "모두 재투입까지 잃었을 때", "lose_hostage": "살릴 수 있는 인질이 모자랄 때",
    "lose_alarm": "경보가 너무 많이 울렸을 때", "lose_time": "시간이 다 됐을 때"}
SOUND = {"pick": "무기나 물건", "alarm": "경보, 개, 가짜, 지뢰, 무기를 빼앗길 때", "good": "인질, 문, 보스, 훔친 물건", "lift": "다음 구역으로", "win": "승리", "lose": "패배"}
PROPS = ("weapon", "loot", "food", "extra", "spot", "out", "door", "lure", "panel", "target", "plate", "gate", "drone")
SHAPE = {
    "concept": "글", "choices": ["글"], "title": "글", "description": "글", "briefing": ["글"], "objectives": "글", "board": "글", "forces": ["글"],
    "players": "정수", "crew": "정수", "difficulty": "글", "minutes": "수", "win": "글", "lead": "자리",
    "map": {"size": "자리", "tileset": "정수", "style": "글", "outside?": "글", "seed?": "정수", "ground": ["무늬"], "top?": ["무늬"], "doodads?": "수"},
    "lives": "몫", "lift": "자리", "beat": "수", "need?": "정수", "respawn?": "수", "again?": "수",
    "forms": [{"id": "글", **UNIT}], "guards": {"*": UNIT}, "dog?": UNIT, "hostage?": UNIT, "guide?": UNIT, "missile?": UNIT,
    "alarm?": {"near?": "수", "kill?": "참", "fall?": "참", "last": "수", "limit?": "정수", "lock?": "참", "backup": UNIT, "count": "몫"},
    "escape?": {"from": "글", "clock": "정수", "say": "글"}, "skills?": ["글"], "scale?": "글", "bend?": {"*": "글"},
    "props": {k + "?": "글" for p in PROPS for k in (p, p + "_name")}, "text": {k + "?": "글" for k in WORDS}, "sounds": {k: "글" for k in SOUND}, "areas": [AREA],
}
DEFAULTS = {                                     # 빼도 되는 칸 → 안 적으면 쓰는 값. 쓴 것은 만들 때 알린다
    "respawn": 4, "again": 6, "map.seed": 1, "map.outside": "벽", "map.doodads": 1}
PACE = {"runner": 1.5, "sniper": 9, "fake": 5, "air": 4, "tank": 0}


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


HINT = {"글": "빈칸이 아닌 글", "정수": "정수", "수": "수", "자리": "[가로, 세로]", "네모": "[x, y, 너비, 높이]", "몫": "정수 하나(사람 수를 보정하려면 1~6명일 때의 정수 여섯 개와 scale)", "참": "true 나 false",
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
        self.type, self.name, self.row, self.gun = spec["unit"], spec["name"], row, gun
        self.hp, self.damage, self.armor = spec["hp"], spec.get("damage", 0), spec.get("armor", 0)
        self.speed = SPEED.get(spec["unit"], 0) / 32 / .042                                       # 타일/초
        self.range = max(gun["ground_range"], 0) / 32
        self.up = gun["air_range"] / 32 if gun["air_weapon"] < 130 else 0
        more = {"Alan Schezar (Goliath)": 3, "Fenix (Dragoon)": 2}.get(spec["unit"], 0)          # 영웅에게 처음부터 붙어 있는 사거리·경계 거리
        if spec["unit"] == "Fenix (Dragoon)":
            self.range += more
        if self.up:
            self.up += more
        self.notice = more + max([gun["target_range"], gun["ground_range"] // 32, gun["air_range"] // 32]) if gun["ground_weapon"] < 130 or gun["air_weapon"] < 130 else 0
        self.inner = 2 if spec["unit"] in SIEGE else 0
        self.gap = (gun["ground_cooldown"] or 22) * .042 * (.5 if spec["unit"] == "Devouring One (Zergling)" else 1)     # 이 영웅은 두 배로 빨리 문다
        self.hits = max(1, gun["ground_hits"]) if gun["ground_hits"] < 4 else 1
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
        self.d, self.stats, self.areas = d, stats, d["areas"]
        self.no = {a["id"]: i for i, a in enumerate(self.areas)}
        self.forms = [Unit(f, stats) for f in d["forms"]]
        self.form_no = {f["id"]: i for i, f in enumerate(d["forms"])}
        self.guards = {k: Unit(v, stats) for k, v in d["guards"].items()}
        self.dog, self.hostage, self.guide, self.missile = (Unit(d[k], stats) if k in d else None for k in ("dog", "hostage", "guide", "missile"))
        if not any(a["kind"] == "hostage" for a in self.areas):
            self.hostage = None                      # 적어 두었어도 인질 구역이 없으면 안 쓴다
        self.backup = Unit(d["alarm"]["backup"], stats) if "alarm" in d else None
        self.boss = {i: Unit(a["boss"], stats) for i, a in enumerate(self.areas) if "boss" in a}
        self.fake = {i: Unit({**a["boss"], "unit": a["boss"]["fake"], "damage": a["boss"].get("fake_damage", 0)}, stats)
                     for i, a in enumerate(self.areas) if a.get("boss", {}).get("fake")}
        self.gives = {i: self.form_no[a["pickup"]["form"]] for i, a in enumerate(self.areas) if "pickup" in a}
        self.strip = {i: self.form_no[a["strip"]] for i, a in enumerate(self.areas) if "strip" in a}
        self.loud = [i for i, a in enumerate(self.areas) if "alarm" in d and not a.get("quiet")]          # 경보가 울리는 구역
        self.patrols = []                            # (구역, 유닛, 자리들, 수, 머무는 초, 차례대로 도는지)
        for i, a in enumerate(self.areas):
            for g in a.get("guards", []):
                self.patrols.append((i, self.guards[g["who"]], [self.at(i, p) for p in g["nodes"]], g.get("count", 1), g.get("beat", d["beat"]), g.get("order") == "차례"))
            if i in self.boss and a["boss"]["style"] != "tank":
                self.patrols.append((i, self.boss[i], [self.at(i, p) for p in a["boss"]["spots"]], 1, a["boss"].get("pace", PACE[a["boss"]["style"]]), False))
        self.enters, self.stuck = self.walk()        # 구역마다 들어올 때 들고 있을 수 있는 무기, 끝에 못 가는 길

    def exits(self, i: int) -> list[dict]:
        """구역에서 나가는 승강기. to 가 None 이면 끝. need 는 할 일을 마쳐야 하는 구역, arm 은 여기 무기를 주워야 하는지."""
        a, after = self.areas[i], [*[x["id"] for x in self.areas[1:]], END]
        rows = [(f"out {i}", a["out"], a.get("next", after[i]), a.get("need", [a["id"]]))]
        rows += [(f"door {i}.{k}", x["at"], x["to"], x.get("need", [a["id"]])) for k, x in enumerate(a.get("doors", []))]
        return [{"name": n, "at": at, "to": self.no.get(to), "need": [self.no[k] for k in need], "arm": i in self.gives and a["id"] in need} for n, at, to, need in rows]

    def can_beat(self, i: int, form: int) -> bool:
        return i not in self.boss or bool(self.forms[form].damage) and (not self.boss[i].flies or bool(self.forms[form].up))

    def walk(self):
        """혼자 갈 수 있는 모든 길을 따라가 본다. (구역 → 들어올 때의 무기들, 끝에 못 가는 길의 설명)."""
        enter = lambda i, f: min(f, self.strip.get(i, f))
        free = lambda i: self.areas[i]["kind"] in ("sneak", "mines")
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
            for f2, d2 in {(f, done | {i} if free(i) else done), (armed, done | {i} if self.can_beat(i, armed) else done)}:
                for x in self.exits(i):
                    if not set(x["need"]) <= d2 or x["arm"] and f2 < self.gives[i]:
                        continue
                    if x["to"] is None:
                        if len(rescue & d2) >= self.d.get("need", 0):
                            edges[now].add(END)
                    else:
                        to = (x["to"], enter(x["to"], f2), d2)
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
        lost = sorted({(self.areas[i]["id"], " ".join(self.areas[k]["id"] for k in sorted(done)) or "없음") for i, _f, done in edges if (i, _f, done) not in good}, key=lambda r: len(r[1]))
        return forms, [f"{a} 에 들어왔는데 마친 구역이 [{b}] 이면 끝까지 못 갑니다" for a, b in lost]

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
            if "boss" in a:
                b = a["boss"]
                yield f"areas[{a['id']}].boss", b
                if b.get("fake"):
                    yield f"areas[{a['id']}].boss.fake", {**b, "unit": b["fake"], "damage": b.get("fake_damage", 0)}

    def draws(self) -> dict[str, int]:
        """판마다 뽑는 것 → 가짓수."""
        out = {}
        for i, a in enumerate(self.areas):
            out[f"seed {i}"] = 4
            for key, name in (("pickup", "spot"), ("loot", "loot")):
                if key in a:
                    out[f"{name} {i}"] = len(a[key]["spots"])
            if "cells" in a:
                out[f"cell {i}"] = len(a["cells"])
            if "dogs" in a:
                out[f"dog {i}"] = len(a["dogs"]["from"])
            if "field" in a:
                out.update({f"row {i}.{r}": a["field"]["columns"] for r in range(a["field"]["rows"])})
        return out


CELL = (4, 4, 2)                                     # 지뢰밭 한 칸의 너비, 줄 간격, 줄 두께


def spots_of(a: dict):
    """구역에서 사람이나 적이 서야 하는 자리 (칸 이름, 자리)."""
    yield "in", a["in"]
    yield "out", a["out"]
    yield from ((f"doors[{k}]", x["at"]) for k, x in enumerate(a.get("doors", [])))
    for key in ("panel", "launch", "target"):
        if key in a:
            yield key, a[key]
    for i, g in enumerate(a.get("guards", [])):
        yield from ((f"guards[{i}].nodes[{k}]", p) for k, p in enumerate(g["nodes"]))
    for key, rows in (("pickup.spots", a.get("pickup", {}).get("spots", [])), ("loot.spots", a.get("loot", {}).get("spots", [])), ("food", a.get("food", [])), ("extra", a.get("extra", [])),
                      ("lures", a.get("lures", [])), ("cells", a.get("cells", [])), ("dogs.from", a.get("dogs", {}).get("from", [])), ("boss.spots", a.get("boss", {}).get("spots", []))):
        yield from ((f"{key}[{k}]", p) for k, p in enumerate(rows))


# --- 검사. 못 노는 것만 거절하고(judge), 취향과 채운 값은 알려 준다(advise) ---

def judge(d: dict, stats: dict) -> list[str]:
    """꼴은 맞지만 놀이가 안 되는 설계."""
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
    pick("win", d["win"], ("한 명", "모두"))
    if not 1 <= d["players"] <= 6 or not 1 <= d["crew"] <= d["players"]:
        bad.append("players, crew: players 는 1~6(자리 수), crew 는 1 이상 players 이하(난이도를 맞출 사람 수)입니다")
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
        for key in ("pickup.form", "strip"):
            v = a.get("pickup", {}).get("form") if key == "pickup.form" else a.get("strip")
            if v is not None:
                pick(f"{w_}.{key}", v, ids)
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
        if ("dogs" in a or "wake" in a) and a["kind"] != "hostage":
            bad.append(f"{w_}: dogs, wake 는 인질을 만났을 때의 일이라 kind 가 hostage 일 때만 적습니다")
        if (a.get("wake") or any(e["does"] == "경보" for e in a.get("eyes", [])) or a.get("boss", {}).get("punish") == "경보") and ("alarm" not in d or a.get("quiet")):
            bad.append(f"{w_}: 경보를 울리는 장치가 있습니다. alarm 을 적고 이 구역의 quiet 는 빼세요")
        for k, e in enumerate(a.get("eyes", [])):
            pick(f"{w_}.eyes[{k}].does", e["does"], ("경보", "죽음"))
            if not 1 <= e["on"] <= 20 or not 1.5 <= e["off"] <= 20 or not (2 <= e["box"][2] <= 10 and 2 <= e["box"][3] <= 10):
                bad.append(f"{w_}.eyes[{k}]: on 은 1~20초, off 는 1.5~20초(지나갈 틈), box 는 한 변 2~10타일입니다")
        if "boss" in a:
            pick(f"{w_}.boss.style", a["boss"]["style"], STYLES)
            pick(f"{w_}.boss.punish", a["boss"].get("punish", "없음"), ("개", "경보", "없음"))
        for g in a.get("guards", []):
            pick(f"{w_}.guards.who", g["who"], d["guards"])
            pick(f"{w_}.guards.order", g.get("order", "주사위"), ("주사위", "차례"))
    if "escape" in d:
        pick("escape.from", d["escape"]["from"], names)
    if bad:
        return bad
    kinds = {a["kind"] for a in d["areas"]}
    dogs = any("dogs" in a or a.get("boss", {}).get("punish") == "개" or a.get("boss", {}).get("rage", {}).get("call") for a in d["areas"])
    for key, on, why in (("dog", dogs, "개가 나오는 구역(dogs, punish, rage.call)"), ("hostage", "hostage" in kinds, "hostage 구역"), ("guide", "mines" in kinds, "mines 구역"), ("missile", "missile" in kinds, "missile 구역")):
        if on and key not in d:
            bad.append(f"{key}: {why} 이 있으니 적어야 합니다")
    for key in needs(d):
        where, k = key.split(".")
        if k not in d[where]:
            bad.append(f"{key}: 이 설계에서 쓰는 칸인데 빠졌습니다")
    for role, spec in _roles(d):
        if spec["unit"] not in stats or spec["unit"] not in SPEED:
            bad.append(f"{role}.unit: {spec['unit']} 은 쓸 수 없습니다. 속도를 아는 유닛만 됩니다(--units)")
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
    pace = [f"{a['id']} {PACE[a['boss']['style']]}초" for a in P.areas if "boss" in a and "pace" not in a["boss"] and a["boss"]["style"] != "tank"]
    out = [f"안 적어서 채운 값: {', '.join(filled)}"] if filled else []
    out += [f"boss.pace 를 안 적어 채운 값: {', '.join(pace)}"] if pace else []
    return out + _cast(P)[1] + _flow(P)[1] + _rooms(P)[1] + _words(d)[1]


def needs(d: dict) -> list[str]:
    """이 설계가 실제로 쓰는 물건과 글."""
    has, A = lambda k: any(a.get(k) for a in d["areas"]), d["areas"]
    kinds, boss = {a["kind"] for a in A}, [a["boss"] for a in A if "boss" in a]
    props = {"out"} | {p for p, on in (("weapon", has("pickup")), ("loot", has("loot")), ("spot", has("pickup") or has("loot")), ("food", has("food")), ("extra", has("extra")), ("door", has("doors")),
                                       ("lure", has("lures")), ("drone", has("eyes")), ("panel", "missile" in kinds), ("target", "missile" in kinds), ("gate", "missile" in kinds), ("plate", "mines" in kinds)) if on}
    text = {"start", "locked", "dead", "back", "out", "win", "lose_out"} | {t for t, on in (
        ("waiting", d["lift"][1] > 0), ("food", has("food")), ("extra", has("extra")), ("lure", has("lures")), ("hostage", "hostage" in kinds), ("saved", "hostage" in kinds), ("lost", "hostage" in kinds),
        ("lose_hostage", "hostage" in kinds), ("launch", "missile" in kinds), ("gate", "missile" in kinds), ("stripped", has("strip")), ("mine", "mines" in kinds), ("eye", any(e["does"] == "죽음" for a in A for e in a.get("eyes", []))),
        ("fake", any(b["style"] == "fake" for b in boss)), ("alarm", "alarm" in d), ("calm", "alarm" in d), ("lose_alarm", d.get("alarm", {}).get("limit")), ("team", d["win"] == "모두"), ("lose_time", "escape" in d)) if on}
    return [f"props.{k}" for p in sorted(props) for k in (p, p + "_name")] + [f"text.{t}" for t in sorted(text)]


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
    if drone and (drone not in DRONES or drone in seen):
        bad.append(f"props.drone: 떠 있기만 하는 유닛이어야 합니다. 고를 것: {', '.join(DRONES)}")
    if P.hostage and P.hostage.type not in UNARMED - {"Terran SCV", "Protoss Probe"} or P.guide and P.guide.type not in UNARMED:
        bad.append(f"hostage, guide: 무기가 없는 유닛이어야 합니다({', '.join(sorted(UNARMED))}). 인질은 물건을 줍는 일꾼이 아니어야 합니다")
    for i, u in enumerate(P.forms):
        if u.flies or not u.speed or bool(u.damage) != bool(u.notice):
            bad.append(f"forms[{d['forms'][i]['id']}]: 땅을 걷는 유닛이어야 하고, 무기가 있는 유닛이면 damage 를 적고 없으면({', '.join(sorted(UNARMED))}) 뺍니다")
    slow = min(u.speed for u in P.forms)
    for k, u in [*((f"guards.{k}", u) for k, u in P.guards.items()), *([("alarm.backup", P.backup)] if P.backup else [])]:
        if u.flies or not u.damage or not u.speed:
            bad.append(f"{k}: 걸어 다니며 쏘는 유닛이어야 합니다")
        elif u.notice >= P.forms[0].sight and k != "alarm.backup":
            bad.append(f"{k}: {u.type} 은 {u.notice}타일에서 알아챕니다. 요원의 시야({P.forms[0].sight})보다 짧아야 먼저 보고 피합니다")
        elif u.notice > 5:
            tips.append(f"{k}: {u.type} 은 {u.notice}타일에서 알아챕니다. 요원 시야({P.forms[0].sight})와 차이가 작아 피할 틈이 짧습니다")
    if P.dog and (not P.dog.damage or P.dog.speed <= slow or P.dog.range > 1.5):
        bad.append("dog: 요원보다 빠르고 붙어서 무는 유닛이어야 합니다")
    if P.missile and (P.missile.flies or P.missile.speed <= slow * 1.3 or P.missile.damage):
        bad.append("missile: 요원보다 훨씬 빠른 지상 유닛이고 damage 는 안 적습니다. 쏘고 다니면 미사일이 아닙니다")
    elif P.missile and P.guards and P.missile.hp > 3 * min(u.damage for u in P.guards.values()):
        tips.append("missile.hp: 경비병에게 네 대 넘게 버팁니다. 그냥 뚫고 가게 됩니다")
    for i, b in P.boss.items():
        s, who = P.areas[i]["boss"], f"areas[{P.areas[i]['id']}].boss"
        if not b.damage or (s["style"] == "air") != b.flies or (s["style"] == "tank") != (b.type in SIEGE):
            bad.append(f"{who}.unit: {b.type} 은 {s['style']} 에 안 맞습니다. air 는 나는 유닛, tank 는 시즈 모드({', '.join(sorted(SIEGE))}), 나머지는 걷는 유닛")
        if (s["style"] == "fake") != bool(s.get("fake")) or s.get("fake") and {s["unit"], s["fake"]} not in TWINS:
            bad.append(f"{who}.fake: fake 일 때만, 그림이 같은 짝으로 적습니다. 짝: {' / '.join(' = '.join(sorted(t)) for t in TWINS)}")
        if not (3 if s["style"] in ("fake", "runner", "air") else 1 if s["style"] == "tank" else 2) <= len(s["spots"]) <= 4:
            bad.append(f"{who}.spots: runner, fake, air 는 3~4곳, sniper 는 2~4곳, tank 는 1~4곳입니다")
        if any(not 5 <= by(s.get("share", 100), n) <= 100 for n in range(1, 7)):
            bad.append(f"{who}.share: 보스 체력의 퍼센트입니다. 5~100")
        for f in sorted(P.enters[i]):
            mine = P.forms[max(f, P.gives.get(i, f))]
            if not mine.damage or b.flies and not mine.up:
                bad.append(f"{who}: {mine.name or mine.type} 으로 들어오면 이 보스를 못 잡습니다. 앞에서 {'하늘을 쏘는 ' if b.flies else ''}무기를 주거나(pickup) 그 길을 막으세요")
                continue
            if s["style"] == "sniper" and mine.range <= b.range:
                tips.append(f"{who}: {mine.type} 의 사거리 {mine.range:.0f} 이 저격수의 {b.range:.0f} 보다 짧습니다. 벽을 끼고 붙어야만 잡습니다")
            if s["style"] == "runner" and b.speed <= mine.speed:
                tips.append(f"{who}.unit: 요원보다 느려서 runner 답지 않습니다")
            t = last(b, mine, s, d["crew"])
            if t < 5:
                bad.append(f"{who}.hp: {d['crew']}명이 쉬지 않고 쏘면 {t:.0f}초 만에 죽습니다. 5초는 넘게 버티게 올리세요({mine.type} 한 발에 {mine.bite(b):.1f} 들어갑니다)")
    return bad, tips


def last(boss: Unit, form: Unit, spec: dict, n: int) -> float:
    """n 명이 쉬지 않고 쏠 때 보스가 버티는 초."""
    return boss.hp * by(spec.get("share", 100), n) / 100 / max(.1, n * form.bite(boss) / form.gap)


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
    tables = {"lives": d["lives"], "alarm.count": d.get("alarm", {}).get("count", 0)}
    for i, a in enumerate(P.areas):
        who = f"areas[{a['id']}]"
        tables.update({f"{who}.guards[{g['who']}].count": g.get("count", 1) for g in a.get("guards", [])})
        tables.update({f"{who}.dogs.count": a.get("dogs", {}).get("count", 0), f"{who}.boss.share": a.get("boss", {}).get("share", 100)})
        for key in ("pickup", "loot"):
            if key in a and not 1 <= len(a[key]["spots"]) <= 4:
                bad.append(f"{who}.{key}.spots: 1~4곳입니다. 판마다 한 곳에만 놓입니다")
            elif key in a and len(a[key]["spots"]) == 1 and "memorize" not in d.get("bend", {}):
                tips.append(f"{who}.{key}.spots: 한 곳이면 두 번째 판부터 찾을 일이 없습니다")
        if i in P.gives and P.enters[i] and min(P.enters[i]) >= P.gives[i]:
            bad.append(f"{who}.pickup.form: 언제나 그보다 나은 것을 들고 옵니다. 주울 까닭이 없습니다. forms 의 차례대로 더 뒤의 무기를 두세요")
        if "cells" in a and not 1 <= len(a["cells"]) <= 4 or "dogs" in a and not 1 <= len(a["dogs"]["from"]) <= 4 or len(a.get("eyes", [])) > 4 or len(a.get("doors", [])) > 3:
            bad.append(f"{who}: cells, dogs.from, eyes 는 4곳까지, doors 는 3개까지입니다")
        if a["kind"] != "boss" and not a.get("guards") and not a.get("eyes"):
            tips.append(f"{who}: 순찰도 감시 드론도 없습니다. 그냥 걸어가는 구역입니다")
        names = [g["who"] for g in a.get("guards", [])]
        if len(set(names)) != len(names):
            bad.append(f"{who}.guards: 한 구역의 순찰은 who 가 저마다 달라야 합니다. 같은 종류는 한 명령에 함께 움직입니다. 고를 것: {', '.join(d['guards'])}")
        for g in a.get("guards", []):
            if not 1 <= len(g["nodes"]) <= 4 or any(not 0 <= by(g.get("count", 1), n) <= 4 for n in range(1, 7)) or not .5 <= g.get("beat", d["beat"]) <= 20:
                bad.append(f"{who}.guards[{g['who']}]: nodes 는 1~4곳(한 곳이면 서 있는 보초), count 는 0~4명, beat 는 0.5~20초입니다")
        if "field" in a and not (2 <= a["field"]["rows"] <= 6 and 2 <= a["field"]["columns"] <= 4):
            bad.append(f"{who}.field: rows 는 2~6, columns 는 2~4 입니다")
        r = a.get("boss", {}).get("rage")
        if r and not (5 <= r["after"] <= 180 and .5 <= r["pace"] <= 20 and 0 <= r["call"] <= 6):
            bad.append(f"{who}.boss.rage: after 는 5~180초, pace 는 0.5~20초, call 은 0~6마리입니다")
        if a["kind"] == "boss" == kinds[i - 1] and i:
            tips.append(f"{who}: 보스가 잇달아 나옵니다. 숨어드는 맛이 옅어집니다")
        if any(k != a["id"] for x in [a, *a.get("doors", [])] for k in x.get("need", [])) and not any(x["to"] is not None and x["to"] != i for x in P.exits(i) if not x["need"]):
            tips.append(f"{who}: 다른 구역의 일을 마쳐야 열리는 문이 있습니다. 어디로 가야 하는지 enter 에 적으세요")
    odd = [k for k, t in tables.items() if varies(t)]
    if odd and "scale" not in d:
        bad.append(f"{', '.join(odd[:4])}: 사람 수에 따라 다릅니다. 보정은 사용자가 바랄 때만 합니다. 숫자 하나로 적거나, 바란 말을 scale 에 적으세요")
    if any(not 0 <= by(d["lives"], n) <= 9 for n in range(1, 7)):
        bad.append("lives: 한 사람이 다시 들어올 수 있는 수입니다. 0~9")
    if not .5 <= d["beat"] <= 20 or not 2 <= d["lift"][0] <= 20 or not 0 <= d["lift"][1] <= 20 or 0 < d["lift"][1] < 1:
        bad.append("beat 는 0.5~20초, lift 는 [서 있는 2~20초, 안 오는 0초(늘 열림)나 1~20초] 입니다")
    if d["lead"][0] and not .5 <= d["lead"][0] <= 4 or d["lead"][1] and not 10 <= d["lead"][1] <= 120:
        bad.append("lead: [들어설 때 승강기를 비추는 초, 미니맵에 다시 찍는 초] 입니다. 끄려면 0, 켜면 0.5~4 와 10~120")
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
    steady = [a["id"] for a in P.areas if a.get("guards") and all(g.get("order") == "차례" for g in a["guards"])]
    if steady and "memorize" not in d.get("bend", {}):
        tips.append(f"{', '.join(steady)}: 순찰이 모두 정해진 차례로만 돕니다. 한 번 보면 외웁니다")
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
        for key, p in foes:
            if far(p, a["in"]) < 6:
                bad.append(f"areas[{a['id']}].{key}: {p} 는 들어오는 자리에서 {far(p, a['in']):.1f}타일입니다. 6타일 넘게 떼세요. 들어오자마자 맞습니다")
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
    for k, ok in (("weapon", ITEMS), ("loot", ITEMS), ("food", ITEMS), ("extra", ITEMS), ("spot", PADS), ("out", PADS), ("door", PADS), ("lure", PADS), ("panel", PADS), ("target", PADS), ("plate", PADS), ("gate", GATES)):
        if k in p:
            used.append(p[k])
            if p[k] not in ok:
                bad.append(f"props.{k}: {p[k]}. 고를 것: {', '.join(ok)}")
    twice = {v for v in used if used.count(v) > 1}
    if twice:
        bad.append(f"props: {', '.join(sorted(twice))} 을 두 번 씁니다. 이름은 종류마다 하나라 쓰임마다 달라야 합니다")
    if len(d["forces"]) != 2 or not 1 <= len(d["briefing"]) <= 8:
        bad.append("forces 는 이름 둘(사람, 적), briefing 은 1~8줄입니다")
    if len(d["choices"]) < 2:
        tips.append("choices: 사람이 계속 하게 되는 고민을 둘 이상 적어 보세요. 없으면 할 일만 있고 고를 것이 없는 맵입니다")
    rows = [(f"text.{k}", v, 60) for k, v in d["text"].items()] + [(f"areas[{a['id']}].enter", a["enter"], 80) for a in d["areas"]]
    rows += [(f"areas[{a['id']}].{k}.say", a[k]["say"], 60) for a in d["areas"] for k in ("pickup", "loot", "boss") if k in a]
    rows += [("escape.say", d["escape"]["say"], 60)] if "escape" in d else []
    for where, v, most in rows + [("title", d["title"], 24), ("objectives", d["objectives"], 260), ("description", d["description"], 120)]:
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
    if "{수}" not in d["text"]["dead"]:
        bad.append("text.dead: 남은 재투입 {수} 가 있어야 합니다")
    if d.get("alarm", {}).get("limit") and "{수}" not in d["text"]["alarm"]:
        bad.append("text.alarm: 경보 횟수로 지는 맵이니 앞으로 몇 번 남았는지 {수} 가 있어야 합니다")
    return bad, tips
