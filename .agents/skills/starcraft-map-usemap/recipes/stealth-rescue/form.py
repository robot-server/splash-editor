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
    "hostage": "방 여럿 가운데 하나에 갇힌 인질을 찾아 승강기까지 데려간다. 인질을 데리고 나서면 개가 풀린다",
    "missile": "조종기를 밟고 나온 유도 미사일을 경비 사이로 몰아 과녁을 맞히면 문이 열린다",
    "mines": "무기를 빼앗긴 채 지뢰밭을 건넌다. 줄마다 안전한 칸이 하나이고 정비병만 그 길을 안다",
    "boss": "보스를 잡아야 승강기가 열린다. style 마다 요령이 다르다",
}
STYLES = {
    "runner": "빠르게 자리를 옮기며 쏜다. 벽 뒤에 있다가 가까이 왔을 때만 쏜다",
    "sniper": "사거리가 길다. 더 긴 총으로 사거리 끝에서 쏜다. 가끔 자리를 옮긴다",
    "tank": "멀리서는 한 방에 크게 다친다. 벽을 따라 바짝 붙으면 못 쏜다",
    "fake": "똑같이 생긴 여럿 가운데 진짜만 걸어 다닌다. 가짜를 죽이면 적이 더 온다",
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
GUARDS = ("watch", "heavy", "elite", "ace")      # 한 구역의 순찰은 저마다 종류가 달라야 따로 명령할 수 있다
ITEMS = ("Psi Emitter", "Data Disc", "Young Chrysalis", "Khaydarin Crystal", "Uraj Crystal", "Khalis Crystal", "Flag",
         "Protoss Vespene Gas Orb Type 1", "Terran Vespene Gas Tank Type 1", "Zerg Vespene Gas Sac Type 1")
PADS = ("Terran Beacon", "Zerg Beacon", "Protoss Beacon", "Terran Flag Beacon", "Zerg Flag Beacon", "Protoss Flag Beacon")
GATES = {"Terran Supply Depot": (3, 2), "Protoss Shield Battery": (3, 2), "Terran Academy": (3, 2), "Protoss Pylon": (2, 2), "Zerg Creep Colony": (2, 2), "Terran Missile Turret": (2, 2)}
SOUNDS = ("Buzz", "Button", "PError", "PRescue", "TRescue", "ZRescue", "Transmission", "YouWin", "YouLose", "ZOvTra01", "PPwrDown")

UNIT = {"unit": "글", "name": "글", "hp": "정수", "damage?": "정수", "armor?": "정수"}
PATROL = {"who": "글", "nodes": ["자리"], "count?": "사람표"}
AREA = {"id": "글", "kind": "글", "at": "자리", "size": "자리", "floor": ["도형"], "cover?": ["네모"], "ground?": ["무늬"],
        "in": "자리", "out": "자리", "enter": "글", "guards?": [PATROL],
        "pickup?": {"form": "글", "spots": ["자리"], "say": "글"}, "food?": ["자리"],
        "cells?": ["자리"], "dogs?": {"count": "사람표", "from": ["자리"]},
        "panel?": "자리", "launch?": "자리", "target?": "자리", "gate?": "네모",
        "field?": {"at": "자리", "columns": "정수", "rows": "정수"},
        "boss?": {"style": "글", "unit": "글", "name": "글", "hp": "정수", "damage": "정수", "armor?": "정수", "share": "사람표", "spots": ["자리"],
                  "fake?": "글", "fake_damage?": "정수", "say": "글"}}
WORDS = {
    "start": "시작할 때 모두에게", "waiting": "승강기에 섰는데 아직 안 왔을 때", "locked": "할 일이 남아 승강기가 안 열릴 때", "dead": "죽었을 때. {수} 는 남은 재투입",
    "back": "다시 들어왔을 때", "out": "재투입이 없을 때 죽은 사람에게", "food": "치료약을 먹었을 때", "hostage": "인질을 만났을 때 모두에게",
    "saved": "인질을 내보냈을 때 모두에게", "lost": "인질이 죽었을 때 모두에게", "launch": "미사일이 나왔을 때 조종하는 사람에게", "gate": "문이 열렸을 때 모두에게",
    "stripped": "무기를 빼앗겼을 때", "mine": "지뢰를 밟았을 때", "fake": "가짜를 죽였을 때 모두에게",
    "win": "이겼을 때", "lose_out": "모두 재투입까지 잃었을 때", "lose_hostage": "살릴 수 있는 인질이 모자랄 때"}
SOUND = {"pick": "무기나 치료약", "alarm": "개, 가짜, 지뢰, 무기를 빼앗길 때", "good": "인질, 문, 보스", "lift": "다음 구역으로", "win": "승리", "lose": "패배"}
SHAPE = {
    "concept": "글", "choices": ["글"], "title": "글", "description": "글", "briefing": ["글"], "objectives": "글", "board": "글", "forces": ["글"],
    "map": {"size": "자리", "tileset": "정수", "seed?": "정수", "ground": ["무늬"], "top?": ["무늬"]},
    "lives": "사람표", "lift": "자리", "beat": "수", "need": "정수",
    "forms": [{"id": "글", **UNIT}], "guards": {k + ("?" if k in ("elite", "ace") else ""): UNIT for k in GUARDS}, "dog": UNIT, "hostage": UNIT, "guide": UNIT, "missile": UNIT,
    "props": {"weapon": "글", "weapon_name": "글", "food": "글", "food_name": "글", "spot": "글", "spot_name": "글", "out": "글", "out_name": "글",
              "panel": "글", "panel_name": "글", "target": "글", "target_name": "글", "plate": "글", "plate_name": "글", "gate": "글", "gate_name": "글"},
    "text": {k: "글" for k in WORDS}, "sounds": {k: "글" for k in SOUND}, "areas": [AREA],
}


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
    if kind == "사람표":
        return isinstance(v, list) and len(v) == 6 and all(isinstance(x, int) and not isinstance(x, bool) for x in v)
    if kind == "무늬":
        return isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and num(v[1])
    return isinstance(v, list) and len(v) >= 5 and v[0] in ("b", "o", "r") and all(map(num, v[1:])) and (v[0] != "r" or len(v) >= 6 and len(v) % 2 == 0)


HINT = {"글": "빈칸이 아닌 글", "정수": "정수", "수": "수", "자리": "[가로, 세로]", "네모": "[x, y, 너비, 높이]", "사람표": "정수 여섯 개(1명일 때부터 6명일 때까지)",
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
    keys = {k.rstrip("?"): (k, sub) for k, sub in want.items()}
    dot = path + "." if path else ""
    bad = [f"{dot}{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join(keys)}" for k in v if k not in keys]
    for k, (raw, sub) in keys.items():
        if k in v:
            bad += shape(v[k], sub, dot + k)
        elif not raw.endswith("?"):
            bad.append(f"{dot}{k}: 빠졌습니다")
    return bad


def by(table, people: int) -> int:
    return table[people - 1] if isinstance(table, list) else table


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
        self.forms = [Unit(f, stats) for f in d["forms"]]
        self.form_no = {f["id"]: i for i, f in enumerate(d["forms"])}
        self.guards = {k: Unit(v, stats) for k, v in d["guards"].items()}
        self.dog, self.hostage, self.guide, self.missile = (Unit(d[k], stats) for k in ("dog", "hostage", "guide", "missile"))
        self.boss = {i: Unit(a["boss"], stats) for i, a in enumerate(self.areas) if "boss" in a}
        self.fake = {i: Unit({**a["boss"], "unit": a["boss"]["fake"], "damage": a["boss"].get("fake_damage", 0)}, stats)
                     for i, a in enumerate(self.areas) if a.get("boss", {}).get("fake")}
        self.held, now = [], 0                       # 구역에 들어갈 때 들고 있는 무기
        for a in self.areas:
            if a["kind"] == "mines":
                now = 0
            self.held.append(now)
            if "pickup" in a:
                now = self.form_no[a["pickup"]["form"]]
        self.patrols = []                            # (구역, 유닛, 자리들, 사람표, 다음 자리를 고르는 간격)
        for i, a in enumerate(self.areas):
            for g in a.get("guards", []):
                self.patrols.append((i, self.guards[g["who"]], [self.at(i, p) for p in g["nodes"]], g.get("count", [1] * 6), d["beat"]))
            if i in self.boss and a["boss"]["style"] != "tank":
                pace = {"runner": 1.5, "sniper": 9, "fake": 5, "air": 4}[a["boss"]["style"]]
                self.patrols.append((i, self.boss[i], [self.at(i, p) for p in a["boss"]["spots"]], [1] * 6, pace))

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
        yield from ((k, d[k]) for k in ("dog", "hostage", "guide", "missile"))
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
            if "pickup" in a:
                out[f"spot {i}"] = len(a["pickup"]["spots"])
            if "cells" in a:
                out[f"cell {i}"], out[f"dog {i}"] = len(a["cells"]), len(a["dogs"]["from"])
            if "field" in a:
                out.update({f"row {i}.{r}": a["field"]["columns"] for r in range(a["field"]["rows"])})
        return out


CELL = (4, 4, 2)                                     # 지뢰밭 한 칸의 너비, 줄 간격, 줄 두께


def spots_of(a: dict):
    """구역에서 사람이나 적이 서야 하는 자리 (칸 이름, 자리)."""
    yield "in", a["in"]
    yield "out", a["out"]
    for key in ("panel", "launch", "target"):
        if key in a:
            yield key, a[key]
    for i, g in enumerate(a.get("guards", [])):
        yield from ((f"guards[{i}].nodes[{k}]", p) for k, p in enumerate(g["nodes"]))
    for key, rows in (("pickup.spots", a.get("pickup", {}).get("spots", [])), ("food", a.get("food", [])), ("cells", a.get("cells", [])),
                      ("dogs.from", a.get("dogs", {}).get("from", [])), ("boss.spots", a.get("boss", {}).get("spots", []))):
        yield from ((f"{key}[{k}]", p) for k, p in enumerate(rows))


def judge(d: dict, stats: dict) -> list[str]:
    """꼴은 맞지만 놀이가 안 되는 설계."""
    bad, m = [], d["map"]
    w, h = m["size"]
    if w not in ground.SIZES or h not in ground.SIZES or m["tileset"] not in ground.SETS:
        return [f"map: 크기는 {ground.SIZES}, 타일셋은 {sorted(ground.SETS)} 가운데서 고르세요"]
    _n, _wall, _floor, soft, top = ground.SETS[m["tileset"]]
    for where, rows, ok in [("map.ground", m["ground"], soft), ("map.top", m.get("top", []), top)] + [(f"areas[{a['id']}].ground", a.get("ground", []), soft) for a in d["areas"]]:
        bad += [f"{where}: {n} 은 이 타일셋에서 쓰지 않습니다. 고를 것: {', '.join(ok) or '없음'}. 문턱은 -0.9~0.9" for n, low in rows if n not in ok or not -.9 <= low <= .9]
    ids = [f["id"] for f in d["forms"]]
    kinds = [a["kind"] for a in d["areas"]]
    if len(set(ids)) != len(ids) or not 4 <= len(ids) <= 6:
        bad.append("forms: 서로 다른 id 로 4~6개. 첫째는 맨몸, 다음부터 줍는 차례입니다")
    for a in d["areas"]:
        w_ = f"areas[{a['id']}]"
        if a["kind"] not in KINDS:
            bad.append(f"{w_}.kind: {a['kind']}. 고를 것: {', '.join(KINDS)}")
        if a.get("pickup") and a["pickup"]["form"] not in ids[1:]:
            bad.append(f"{w_}.pickup.form: {a['pickup']['form']} 이 forms 에 없습니다")
        must = {"hostage": ("cells", "dogs"), "missile": ("panel", "launch", "target", "gate"), "mines": ("field",), "boss": ("boss",)}
        for kind, keys in must.items():
            miss = [k for k in keys if (k in a) != (a["kind"] == kind)]
            if miss:
                bad.append(f"{w_}: {', '.join(miss)} 은 kind 가 {kind} 일 때만, 그때는 꼭 적습니다")
        if a.get("boss", {}).get("style", "tank") not in STYLES:
            bad.append(f"{w_}.boss.style: 고를 것: {', '.join(STYLES)}")
        bad += [f"{w_}.guards.who: {g['who']} 가 guards 에 없습니다" for g in a.get("guards", []) if g["who"] not in d["guards"]]
    if bad:
        return bad
    for role, spec in _roles(d):
        if spec["unit"] not in stats or spec["unit"] not in SPEED:
            bad.append(f"{role}.unit: {spec['unit']} 은 쓸 수 없습니다. 속도를 아는 유닛만 됩니다(--units)")
        elif not 1 <= spec["hp"] <= 60000 or not 0 <= spec.get("damage", 0) <= 2000 or not 0 <= spec.get("armor", 0) <= 50:
            bad.append(f"{role}: hp 는 1~60000, damage 는 0~2000, armor 는 0~50 입니다")
    if bad:
        return bad
    P = Plan(d, stats)
    return bad + _cast(P) + _flow(P) + _rooms(P) + _words(d)


def _roles(d):
    yield from Plan.cast(type("Bare", (), {"d": d, "areas": d["areas"]})())


def _cast(P: Plan) -> list[str]:
    bad, seen, d = [], {}, P.d
    for role, spec in P.cast():
        if spec["unit"] in seen:
            bad.append(f"{role}.unit: {spec['unit']} 은 {seen[spec['unit']]} 이 이미 씁니다. 능력치와 이름은 종류마다 하나라 섞입니다")
        seen[spec["unit"]] = role
    if P.forms[0].type not in UNARMED or P.hostage.type not in UNARMED - {"Terran SCV", "Protoss Probe"} or P.guide.type not in UNARMED:
        bad.append(f"forms[0], hostage, guide: 무기가 없는 유닛이어야 합니다({', '.join(sorted(UNARMED))}). 인질은 물건을 줍는 일꾼이 아니어야 합니다")
    for i, u in enumerate(P.forms[1:], 1):
        if u.flies or not u.notice or not u.damage:
            bad.append(f"forms[{d['forms'][i]['id']}]: 땅에서 쏘는 유닛이고 damage 가 있어야 합니다")
    for k, u in P.guards.items():
        if u.flies or not u.damage or u.notice > 5 or not u.speed:
            bad.append(f"guards.{k}: 걸어 다니며 쏘고 알아채는 거리가 5 이하인 유닛이어야 합니다. {u.type} 은 {u.notice}. 요원의 시야({P.forms[0].sight})보다 짧아야 먼저 보고 피합니다")
    if not P.dog.damage or P.dog.speed <= P.forms[0].speed or P.dog.range > 1.5:
        bad.append("dog: 요원보다 빠르고 붙어서 무는 유닛이어야 합니다")
    if P.missile.flies or P.missile.speed <= P.forms[0].speed * 1.3 or P.missile.hp > 3 * min(u.damage for u in P.guards.values()):
        bad.append("missile: 요원보다 훨씬 빠른 지상 유닛이고, 경비병에게 세 대 안에 터져야 몰고 가는 맛이 있습니다")
    for i, b in P.boss.items():
        s, who = P.areas[i]["boss"], f"areas[{P.areas[i]['id']}].boss"
        mine = P.forms[P.held[i]]
        if not b.damage or (s["style"] == "air") != b.flies or (s["style"] == "tank") != (b.type in SIEGE):
            bad.append(f"{who}.unit: {b.type} 은 {s['style']} 에 안 맞습니다. air 는 나는 유닛, tank 는 시즈 모드({', '.join(sorted(SIEGE))}), 나머지는 걷는 유닛")
        if s["style"] == "air" and not mine.up:
            bad.append(f"{who}: 여기서 드는 {mine.type} 은 하늘을 못 쏩니다. 앞 구역의 pickup 에 하늘을 쏘는 무기를 두세요")
        if s["style"] == "sniper" and mine.range <= b.range:
            bad.append(f"{who}: 여기서 드는 {mine.type} 의 사거리 {mine.range:.0f} 이 저격수의 {b.range:.0f} 보다 길어야 합니다")
        if s["style"] == "runner" and b.speed <= mine.speed:
            bad.append(f"{who}.unit: runner 는 요원보다 빨라야 합니다")
        if (s["style"] == "fake") != bool(s.get("fake")) or s.get("fake") and {s["unit"], s["fake"]} not in TWINS:
            bad.append(f"{who}.fake: fake 일 때만, 그림이 같은 짝으로 적습니다. 짝: {' / '.join(' = '.join(sorted(t)) for t in TWINS)}")
        if not (3 if s["style"] in ("fake", "runner", "air") else 2) <= len(s["spots"]) <= 4:
            bad.append(f"{who}.spots: runner, fake, air 는 3~4곳, sniper 와 tank 는 2~4곳입니다")
        if any(not 5 <= x <= 100 for x in s["share"]) or sorted(s["share"]) != s["share"]:
            bad.append(f"{who}.share: 사람 수마다 보스 체력의 퍼센트입니다. 5~100 이고 사람이 늘면 줄지 않아야 합니다")
        least = 12 if i == len(P.areas) - 1 else 5
        quick = [f"{n}명 {t:.0f}초" for n, t in enumerate(last(b, mine, s["share"]), 1) if t < least]
        if quick:
            bad.append(f"{who}.share, hp: 모두 쉬지 않고 쏘면 {', '.join(quick)} 만에 죽습니다. {least}초 넘게 버티게 올리세요({mine.type} 한 발에 {mine.bite(b):.1f} 들어갑니다)")
    return bad


def last(boss: Unit, form: Unit, share) -> list[float]:
    """모두가 쉬지 않고 쏠 때 보스가 버티는 초. 사람 수마다."""
    return [boss.hp * k / 100 / max(.1, n * form.bite(boss) / form.gap) for n, k in enumerate(share, 1)]


def _flow(P: Plan) -> list[str]:
    bad, d, kinds = [], P.d, [a["kind"] for a in P.areas]
    say = bad.append
    if not 8 <= len(kinds) <= 12:
        say(f"areas: {len(kinds)}개입니다. 8~12개로 하세요. 적으면 5분 안에 끝나고 많으면 로케이션이 모자랍니다")
    if kinds[0] != "sneak" or "pickup" in P.areas[0]:
        say("areas[0]: 맨몸으로 숨어드는 sneak 이고 무기가 없어야 합니다. 순찰을 보고 피하는 것부터 배웁니다")
    if kinds[-1] != "boss":
        say("areas 의 마지막: boss 여야 합니다. 마지막 보스를 잡고 승강기를 타면 이깁니다")
    if not 2 <= kinds.count("hostage") <= 3 or not 1 <= d["need"] <= kinds.count("hostage"):
        say(f"areas, need: hostage 는 2~3곳, need 는 1 이상 {kinds.count('hostage')} 이하입니다")
    if kinds.count("mines") != 1 or kinds.count("missile") != 1:
        say("areas: missile 과 mines 는 하나씩 있어야 합니다. 배운 맵의 핵심입니다")
    styles = [a["boss"]["style"] for a in P.areas if "boss" in a]
    if len(styles) < 3 or len(set(styles)) != len(styles):
        say(f"areas 의 boss.style: 서로 다른 보스가 3가지 이상이어야 합니다. 지금은 {', '.join(styles) or '없음'}")
    if any(a == b == "boss" for a, b in zip(kinds, kinds[1:])):
        say("areas: 보스가 잇달아 나옵니다. 사이에 숨어드는 구역을 두세요")
    got = [a["pickup"]["form"] for a in P.areas if "pickup" in a]
    if not set(f["id"] for f in d["forms"][1:]) <= set(got):
        say("areas 의 pickup: forms 의 무기는 모두 한 번 이상 주울 수 있어야 합니다")
    for i, a in enumerate(P.areas):
        who = f"areas[{a['id']}]"
        if a["kind"] == "boss" and not P.held[i]:
            say(f"{who}: 맨몸으로 보스를 만납니다. 앞 구역에 pickup 을 두세요")
        if "pickup" in a and not 2 <= len(a["pickup"]["spots"]) <= 4:
            say(f"{who}.pickup.spots: 2~4곳입니다. 판마다 한 곳에만 놓입니다")
        if "pickup" in a and P.form_no[a["pickup"]["form"]] <= P.held[i]:
            say(f"{who}.pickup.form: 이미 {P.forms[P.held[i]].name} 을 들고 옵니다. 주울 까닭이 없습니다. forms 의 차례대로 더 뒤의 무기를 두세요")
        if "cells" in a and (not 2 <= len(a["cells"]) <= 4 or not 1 <= len(a["dogs"]["from"]) <= 4):
            say(f"{who}: cells 는 2~4곳, dogs.from 은 1~4곳입니다")
        if a["kind"] != "boss" and not a.get("guards"):
            say(f"{who}.guards: 순찰이 있어야 합니다")
        names = [g["who"] for g in a.get("guards", [])]
        if len(set(names)) != len(names):
            say(f"{who}.guards: 한 구역의 순찰은 who 가 저마다 달라야 합니다. 같으면 한 명령에 함께 움직입니다. 고를 것: {', '.join(d['guards'])}")
        for g in a.get("guards", []):
            if not 2 <= len(g["nodes"]) <= 4 or any(not 0 <= n <= 3 for n in g.get("count", [1])):
                say(f"{who}.guards[{g['who']}]: nodes 는 2~4곳, count 는 0~3명입니다")
        if "field" in a and not (3 <= a["field"]["rows"] <= 6 and 2 <= a["field"]["columns"] <= 4):
            say(f"{who}.field: rows 는 3~6, columns 는 2~4 입니다")
    if not all(0 <= x <= 5 for x in d["lives"]) or sorted(d["lives"], reverse=True) != d["lives"]:
        say("lives: 한 사람이 다시 들어올 수 있는 수입니다. 0~5 이고 사람이 늘면 늘지 않아야 합니다")
    if not 2 <= d["beat"] <= 8 or not 3 <= d["lift"][0] <= 10 or not 2 <= d["lift"][1] <= 14:
        say("beat 는 2~8초, lift 는 [서 있는 3~10초, 안 오는 2~14초] 입니다")
    return bad


def _rooms(P: Plan) -> list[str]:
    bad, (w, h) = [], P.d["map"]["size"]
    boxes = [(a["id"], *a["at"], *a["size"]) for a in P.areas]
    for n, x, y, a, b in boxes:
        if x < 0 or y < 0 or x + a > w or y + b > h or x % 2:
            bad.append(f"areas[{n}].at: 맵 {w}x{h} 안이고 가로가 짝수여야 합니다")
        bad += [f"areas[{n}].at: {o} 의 상자와 겹칩니다" for o, x2, y2, a2, b2 in boxes if o < n and x < x2 + a2 and x2 < x + a and y < y2 + b2 and y2 < y + b]
    for a in P.areas:
        for key, p in spots_of(a):
            if ground.inside(a, *p) < 1:
                bad.append(f"areas[{a['id']}].{key}: {p} 가 바닥 밖이거나 벽에 너무 붙었습니다. floor 안쪽으로 1타일 넘게 옮기세요")
            if any(cx - 1 <= p[0] < cx + cw + 1 and cy - 1 <= p[1] < cy + ch + 1 for cx, cy, cw, ch in a.get("cover", [])):
                bad.append(f"areas[{a['id']}].{key}: {p} 가 벽 조각(cover)과 겹칩니다. 1타일 넘게 떼세요")
        for i, g in enumerate(a.get("guards", [])):
            for k, p in enumerate(g["nodes"]):
                if far(p, a["in"]) < 8:
                    bad.append(f"areas[{a['id']}].guards[{i}].nodes[{k}]: {p} 는 들어오는 자리에서 {far(p, a['in']):.1f}타일입니다. 8타일 넘게 떼세요. 들어오자마자 맞습니다")
        for p in a.get("dogs", {}).get("from", []) + a.get("boss", {}).get("spots", []):
            if far(p, a["in"]) < 8:
                bad.append(f"areas[{a['id']}]: 적 자리 {p} 가 들어오는 자리에서 8타일이 안 됩니다")
    return bad


TAG = re.compile(r"\{([^{}]*)\}")
COLORS = {"기본": 2, "노랑": 3, "흰색": 4, "빨강": 6, "초록": 7}


def _words(d: dict) -> list[str]:
    bad = [f"sounds.{k}: 고를 것: {', '.join(SOUNDS)}" for k, v in d["sounds"].items() if v not in SOUNDS]
    p = d["props"]
    bad += [f"props.{k}: {p[k]}. 고를 것: {', '.join(ITEMS)}" for k in ("weapon", "food") if p[k] not in ITEMS]
    bad += [f"props.{k}: {p[k]}. 고를 것: {', '.join(PADS)}" for k in ("spot", "out", "panel", "target", "plate") if p[k] not in PADS]
    if p["gate"] not in GATES:
        bad.append(f"props.gate: 고를 것: {', '.join(GATES)}")
    used = [p[k] for k in ("weapon", "food", "spot", "out", "panel", "target", "plate", "gate")]
    if len(set(used)) != len(used):
        bad.append("props: 쓰임마다 다른 종류를 쓰세요. 이름은 종류마다 하나입니다")
    if len(d["forces"]) != 2 or len(d["choices"]) < 2 or not 3 <= len(d["briefing"]) <= 6:
        bad.append("forces 는 이름 둘(사람, 적), choices 는 고민 둘 이상, briefing 은 3~6줄입니다")
    rows = [(f"text.{k}", v, 60) for k, v in d["text"].items()] + [(f"areas[{a['id']}].enter", a["enter"], 70) for a in d["areas"]]
    rows += [(f"areas[{a['id']}].{k}.say", a[k]["say"], 60) for a in d["areas"] for k in ("pickup", "boss") if k in a]
    for where, v, most in rows + [("title", d["title"], 24), ("objectives", d["objectives"], 260), ("description", d["description"], 120)]:
        bad += [f"{where}: 모르는 표시 {{{t}}}. 색은 {', '.join(COLORS)}, 값은 재투입, 인질, 필요, 수" for t in TAG.findall(v) if t not in (*COLORS, "재투입", "인질", "필요", "수")]
        if len(TAG.sub("", v)) > most:
            bad.append(f"{where}: {most}자를 넘습니다. 쫓기면서 읽을 글이라 짧아야 합니다")
        if re.search(r"[가-힣]\([가-힣]{1,2}\)", v):
            bad.append(f"{where}: '을(를)' 처럼 적지 말고 받침에 맞게 쓰세요")
    lost = [c for c in ("노랑", "초록", "빨강") if "{" + c + "}" not in d["objectives"]]
    if lost:
        bad.append(f"objectives: 제목은 {{노랑}}, 이기는 조건은 {{초록}}, 지는 조건은 {{빨강}} 으로 띄우세요. 빠진 색: {', '.join(lost)}")
    plain = [w for w, v, _m in rows if not set(TAG.findall(v)) & {"노랑", "흰색", "빨강", "초록"} and w != "text.back"]
    if plain:
        bad.append(f"{', '.join(plain[:6])}: 색이 없습니다. 가야 할 곳, 조심할 것, 얻은 것 가운데 낱말 하나를 색으로 띄우세요")
    if "{수}" not in d["text"]["dead"]:
        bad.append("text.dead: 남은 재투입 {수} 가 있어야 합니다")
    return bad
