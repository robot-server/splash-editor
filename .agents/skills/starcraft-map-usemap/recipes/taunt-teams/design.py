"""설계 파일의 모양과 맵을 만들기 전에 할 수 있는 검사. 셈만 하고 맵은 건드리지 않는다."""
from __future__ import annotations

import collections
import difflib
import json
import os
import re

HERE = os.path.dirname(os.path.realpath(__file__))
CYCLE = 31 * 0.042                     # 트리거가 한 바퀴 도는 데 걸리는 실제 초(하이퍼 트리거를 안 쓴다)
TIMER_UNIT = 0.672                     # 화면 시계 1초의 실제 초
FPS = 1 / 0.042
CITIZENS, TAGGERS = 5, 2               # 자리 수. P1~P5 시민, P6~P7 술래, P8 컴퓨터
COLORS = {"기본": 2, "노랑": 3, "흰색": 4, "빨강": 6, "초록": 7}
SIZES = (64, 96, 128, 192, 256)
PLACES = 254

# 유닛마다 이동 속도(픽셀/프레임). 맵이 바꿀 수 없다. 널리 알려진 값이고 게임에서 재지는 않았다.
CIVILIAN, BUNKER, PICKER = "Terran Civilian", "Terran Bunker", "Zerg Zergling"
HEROES = {"Fenix (Zealot)": 6.0, "Tassadar/Zeratul (Archon)": 5.0, "Fenix (Dragoon)": 5.0}
SHOOTERS = {"Terran Marine": 4.0, "Terran Ghost": 4.0, "Jim Raynor (Marine)": 4.0, "Sarah Kerrigan (Ghost)": 4.0,
            "Alexei Stukov (Ghost)": 4.0, "Samir Duran (Ghost)": 4.0, "Terran Goliath": 4.57, "Alan Schezar (Goliath)": 4.57,
            "Terran Vulture": 6.4, "Jim Raynor (Vulture)": 6.4}
ESCORTS = {"Protoss Zealot": 4.0, "Protoss Archon": 5.0, "Protoss Dragoon": 5.0, "Fenix (Dragoon)": 5.0,
           "Tassadar/Zeratul (Archon)": 5.0, "Zerg Hydralisk": 3.66, "Hunter Killer (Hydralisk)": 5.5, "Zerg Ultralisk": 5.12}
BUILDERS, WORKERS = {"Terran SCV": 5.0}, {"Protoss Probe": 5.0, "Zerg Drone": 5.0}
SPEED = {CIVILIAN: 4.0, PICKER: 5.49, **SHOOTERS, **ESCORTS, **HEROES, **BUILDERS, **WORKERS}
# 길막으로 쓸 수 있는 건물과 차지하는 타일. 나란히 세웠을 때 틈이 좁아 시민과 질럿이 못 새는 것만 있다(units.dat 의 몸 크기로 셈)
BARRIERS = {"Terran Machine Shop": (2, 2), "Terran Control Tower": (2, 2), "Terran Armory": (3, 2), "Terran Academy": (3, 2), "Zerg Nydus Canal": (2, 2),
            "Zerg Spire": (2, 2), "Zerg Greater Spire": (2, 2), "Zerg Creep Colony": (2, 2), "Zerg Hydralisk Den": (3, 2), "Mature Crysalis": (2, 2),
            "Norad II (Crashed)": (3, 2), "Protoss Cybernetics Core": (3, 2), "Protoss Fleet Beacon": (3, 2), "Protoss Arbiter Tribunal": (3, 2)}
# 장식으로 놓아도 놀이에 끼어들지 않는 건물
SCENERY = ("Xel'Naga Temple", "Protoss Temple", "Zerg Overmind", "Psi Disrupter", "Power Generator", "Khaydarin Crystal Formation", "Warp Gate", "Terran Command Center",
           "Terran Factory", "Terran Starport", "Protoss Nexus", "Protoss Gateway", "Protoss Stargate", "Zerg Cerebrate", "Zerg Spawning Pool", *BARRIERS)
SHOWS = ("Khalis Crystal", "Uraj Crystal", "Khaydarin Crystal", "Young Chrysalis", "Psi Emitter", "Data Disc",
         "Terran Vespene Gas Tank Type 1", "Terran Vespene Gas Tank Type 2", "Protoss Vespene Gas Orb Type 1", "Zerg Vespene Gas Sac Type 1")
PAD_BEACONS = {"citizen": ("Terran Beacon", "Terran Flag Beacon", "Protoss Beacon"), "tagger": ("Zerg Beacon", "Zerg Flag Beacon")}
SHOP_BEACON = "Protoss Flag Beacon"
NEEDS = {"citizen": ("Terran Barracks", "Terran Science Facility"), "tagger": ("Protoss Templar Archives",)}     # 벙커와 업그레이드 2단계에 필요한 건물
UPGRADES = {"citizen": (7, "Terran Engineering Bay"), "tagger": (13, "Protoss Forge")}
KINDS = {"citizen": ("life", "builder", "unit", "guard", "jam"), "tagger": ("worker", "unit", "heal", "lock")}

MESSAGES = {  # 칸: 그 글에 꼭 있어야 하는 자리
    "start_citizen": (), "start_tagger": (), "release": (), "computer_tagger": (), "computer_citizen": (), "bonus": ("돈",),
    "poor": ("값",), "closed": (), "full": (), "pad": ("돈",), "caught": ("색",), "out": (), "tagger_down": ("색",), "tagger_out": (),
    "lock": ("물건",), "guarded": (), "jam": (), "trap": (), "open": (), "crumble": (), "minute": (),
    "win_kill": (), "win_time": (), "win_catch": (), "lose_kill": (), "lose_time": (), "lose_catch": ()}
SOUNDS = ("buy", "poor", "pad", "alarm", "tease", "caught", "win", "lose")
UNIT = {"unit": "글", "name": "글", "hp": "정수", "armor?": "정수", "shields?": "정수", "damage?": "정수", "bonus?": "정수"}
GOOD = {"id": "글", "kind": "글", "price": "정수", "unit?": "글", "name?": "글", "hp?": "정수", "armor?": "정수", "shields?": "정수", "damage?": "정수",
        "bonus?": "정수", "count?": "정수", "limit?": "정수", "show?": "글", "seconds?": "정수", "times?": "정수", "target?": "글", "say?": "글"}
WAVE = {"at": "시계", "good": "글", "each": "정수"}
SHAPE = {
    "concept": "글", "size": "자리",
    "ground": {"tileset": "정수", "wall": "정수", "floor": "정수", "mat": "정수", "areas": ["네모"], "patches?": [{"rect": "네모", "terrain": "정수"}]},
    "homes": ["자리"], "gate": "자리", "den": "네모", "den_doors": [{"at": "자리", "to": "자리"}],
    "shops": {"citizen": "네모", "tagger": "네모"},
    "pads": [{"rect": "네모", "side": "글", "grade": "정수"}],
    "pay": {"citizen": ["정수"], "tagger": ["정수"], "names": {"citizen": ["글"], "tagger": ["글"]}},
    "barrier_kinds": [{"unit": "글", "name": "글", "hp": "정수", "armor": "정수"}],
    "barriers": [{"at": "자리", "to": "자리", "kind": "정수", "opens?": "시계"}],
    "traps": [{"nook": "네모", "mouth": "자리"}],
    "scenery?": [{"unit": "글", "at": "자리", "name": "글"}],
    "people": {"civilian": {"name": "글", "hp": "정수", "start": "정수"}, "tagger": UNIT, "builder": UNIT, "worker": UNIT,
               "bunker": {"name": "글", "hp": "정수", "armor": "정수", "price": "정수", "seconds": "정수", "heals": "정수"}, "picker": "글", "shop": "글", "needed": "글"},
    "goods": {"citizen": [GOOD], "tagger": [GOOD]},
    "upgrades": {k: {"name": "글", "price": "정수", "step": "정수", "seconds": "정수", "levels": "정수"} for k in ("citizen", "tagger")},
    "numbers": {"limit": "시계", "release": "시계", "crumble": "시계", "base": {"citizen": "정수", "tagger": "정수"}, "kill": "정수", "trap_left": "정수"},
    "handicap": [{"citizens": "정수", "taggers": "정수", "citizen": "정수", "tagger": "정수", "citizen_pay?": "정수", "tagger_pay?": "정수", "citizen_goods?": ["글"], "tagger_goods?": ["글"]}],
    "computer": {"think": "정수", "breaks": "정수", "taggers": [{**UNIT, "from": "정수"}], "waves": [{"at": "시계", "good": "글", "counts": ["정수"]}], "lives": ["정수"], "guards": [WAVE]},
    "text": {"title": "글", "description": "글", "citizens": "글", "taggers": "글", "computer": "글", "goals_citizen": "글", "goals_tagger": "글",
             "colors": ["글"], "briefing": ["글"], "messages": {k: "글" for k in MESSAGES}},
    "sounds": {k: "소리" for k in SOUNDS},
}


class Refused(Exception):
    """설계가 기준에 못 미친다. 문제는 (종류, 설계의 칸, 까닭과 고칠 방향) 이고 한꺼번에 알려 준다."""

    def __init__(self, bad):
        self.bad = [("설계", "", bad)] if isinstance(bad, str) else list(bad)
        kinds, out = list(dict.fromkeys(k for k, _w, _m in self.bad)), []
        for kind in kinds:
            rows = [(w, m) for k, w, m in self.bad if k == kind]
            out += [f"[{kind}] {len(rows)}가지"] + [f"  {w}: {m}" if w else f"  {m}" for w, m in rows]
        super().__init__("\n".join(out))


whole = lambda v: isinstance(v, int) and not isinstance(v, bool)
CHECKS = {
    "글": ("글", lambda v: isinstance(v, str)), "정수": ("0 이상의 정수", lambda v: whole(v) and v >= 0),
    "자리": ("[정수, 정수]", lambda v: isinstance(v, list) and len(v) == 2 and all(map(whole, v))),
    "네모": ("[왼쪽, 위, 너비, 높이]", lambda v: isinstance(v, list) and len(v) == 4 and all(map(whole, v)) and min(v[2:]) > 0),
    "시계": ('화면 시계 그대로 "분:초" (예: "18:00")', lambda v: isinstance(v, str) and bool(re.fullmatch(r"\d{1,2}:[0-5]\d", v))),
    "소리": ('["소리 경로", 밀리초]', lambda v: isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and whole(v[1])),
}


def shape_problems(data, shape=SHAPE, path=""):
    """빠진 칸, 모르는 칸, 꼴이 다른 값. 모르는 칸을 말없이 버리면 고친 줄 알고 넘어간다."""
    name = path.lstrip(".") or "설계"
    if isinstance(shape, str):
        want, ok = CHECKS[shape]
        return [] if ok(data) else [("형식", name, f"{want} 이어야 합니다(지금 {json.dumps(data, ensure_ascii=False)[:40]}).")]
    if isinstance(shape, list):
        if not isinstance(data, list) or (not data and not name.endswith(("patches", "scenery", "traps", "_goods"))):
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
            bad.append(("형식", f"{path}.{key}".lstrip("."), "빠졌습니다. NOTES.md '설계 파일 형식' 을 보세요."))
    return bad


def ticks(clock):
    m, s = clock.split(":")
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
        self.d, self.size, self.people = data, data["size"], data["people"]
        self.goods = data["goods"]
        self.by_id = {side: {g["id"]: g for g in rows} for side, rows in self.goods.items()}
        self.limit, self.release = ticks(data["numbers"]["limit"]), ticks(data["numbers"]["release"])
        self.crumble = ticks(data["numbers"]["crumble"])
        self.pads = data["pads"]
        self.words = data["text"]["messages"]

    def good_unit(self, side, g):
        """이 물건이 만드는 유닛. 유닛이 아니면 None."""
        return {"life": CIVILIAN, "builder": self.people["builder"]["unit"], "worker": self.people["worker"]["unit"]}.get(g["kind"], g.get("unit") if g["kind"] == "unit" else None)

    def good_name(self, g):
        return g.get("name") or self.people[{"life": "civilian"}.get(g["kind"], g["kind"])]["name"]

    def show(self, side, g):
        return self.good_unit(side, g) or g["show"]

    def pad_pay(self, p):
        return self.d["pay"][p["side"]][p["grade"]]

    def specs(self):
        """싸우거나 걷는 유닛의 능력치: [(설계의 칸, 유닛, 칸 값들, 이름)]"""
        P = self.people
        out = [("people.civilian", CIVILIAN, P["civilian"], P["civilian"]["name"])]
        out += [(f"people.{k}", P[k]["unit"], P[k], P[k]["name"]) for k in ("tagger", "builder", "worker")]
        for side, rows in self.goods.items():
            out += [(f"goods.{side}[{i}]", g["unit"], g, g["name"]) for i, g in enumerate(rows) if g["kind"] == "unit"]
        return out + [(f"computer.taggers[{i}]", t["unit"], t, t["name"]) for i, t in enumerate(self.d["computer"]["taggers"])]

    def shop_rows(self, side):
        """상점 비콘 자리(왼쪽 위 타일): 네 칸 너비, 다섯 칸 높이로 줄지어 놓는다. 위 두 줄은 물건, 아래 두 줄은 비콘이다."""
        x, y, w, _h = self.d["shops"][side]
        cols = max(1, (w - 2) // 4)
        top = y + 1 + (4 if side == "citizen" else 3)          # 업그레이드 건물 줄 아래
        return [(x + 1 + 4 * (i % cols), top + 5 * (i // cols)) for i in range(len(self.goods[side]))]

    def shop_need(self, side):
        """업그레이드 건물 줄이 들어가는 너비와, 그 너비나 지금 너비로 물건을 다 놓을 때 드는 높이."""
        n, least = len(self.goods[side]), CITIZENS * 4 + 10 if side == "citizen" else TAGGERS * 3 + 5
        cols = max(1, (max(least, self.d["shops"][side][2]) - 2) // 4)
        return least, 1 + (4 if side == "citizen" else 3) + 5 * -(-n // cols) + 2

    def shop_wait(self, side):
        """고르는 유닛이 서 있는 자리(타일)."""
        x, y, w, h = self.d["shops"][side]
        return x + w // 2, y + h - 2

    def line(self, row, kind):
        """길막 한 줄: at 부터 to 까지 타일을 덮는 건물들의 자리(CLI 의 기준 타일)."""
        w, h = BARRIERS[self.d["barrier_kinds"][kind]["unit"]]
        (x0, x1), (y0, y1) = (sorted((row["at"][i], row["to"][i])) for i in (0, 1))
        return [(x + w // 2, y + h // 2) for y in range(y0, max(y1, y0 + h - 1) + 1, h) for x in range(x0, max(x1, x0 + w - 1) + 1, w)]

    def cover(self, row, kind):
        """그 줄이 덮는 타일 네모."""
        w, h = BARRIERS[self.d["barrier_kinds"][kind]["unit"]]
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
        for side in KINDS:
            out[f"{side} wait"] = around(self.shop_wait(side), 2)
            out.update({f"{side} {i}": [a, b + 2, 3, 2] for i, (a, b) in enumerate(self.shop_rows(side))})
        for i, p in enumerate(self.pads):
            out[f"pad {i}"] = p["rect"]
            if p["side"] == "citizen":
                out[f"alert {i}"] = grow(p["rect"], 7)
        for k, row in enumerate(d["den_doors"]):
            out[f"door {k}"] = self.cover(row, 0)
        for k, row in enumerate(d["barriers"]):
            out[f"bar {k}"], out[f"front {k}"] = self.cover(row, row["kind"]), grow(self.cover(row, row["kind"]), 3)
        for k, t in enumerate(d["traps"]):
            out[f"nook {k}"], out[f"mouth {k}"] = t["nook"], around(t["mouth"], 1)
        W, H = self.size                              # 맵 밖으로 나간 로케이션은 자른다
        return {k: [max(0, a), max(0, b), min(W, a + c) - max(0, a), min(H, b + e) - max(0, b)] for k, (a, b, c, e) in out.items()}

    def values(self):
        return {"시간": shown(self.limit), "준비": shown(self.limit - self.release), "처치": self.d["numbers"]["kill"], "막판": shown(self.crumble)}


# ------------------------------------------------------------------ 맵을 만들기 전의 검사

def inside(rect, at, slack=0):
    x, y, w, h = rect
    return x + slack <= at[0] < x + w - slack and y + slack <= at[1] < y + h - slack


def plan_problems(D):
    return layout_problems(D) + unit_problems(D) + number_problems(D) + text_problems(D)


def layout_problems(D):
    d, bad = D.d, []
    say = lambda where, why: bad.append(("구도", where, why))
    w, h = D.size
    areas = d["ground"]["areas"]
    floor = lambda at: any(inside(a, at) for a in areas)
    middle = lambda r: [(r["at"][0] + r["to"][0]) // 2, (r["at"][1] + r["to"][1]) // 2]     # 길막은 벽을 덮을 만큼 길게 그으니 가운데만 본다
    if any(v not in SIZES for v in D.size):
        say("size", f"가로와 세로는 {', '.join(map(str, SIZES))} 중에서 고릅니다.")
    if not 6 <= len(areas) <= 60:
        say("ground.areas", f"바닥 네모는 6~60개로 그립니다(지금 {len(areas)}개). 너무 적으면 벌판 하나가 됩니다.")
    for i, (x, y, p, q) in enumerate(areas):
        if x < 1 or y < 1 or x + p > w - 1 or y + q > h - 1 or p < 4 or q < 4:
            say(f"ground.areas[{i}]", "맵 가장자리에서 한 칸 떼고 가로 세로 4칸 이상으로 하세요. 그보다 좁으면 벽 조각이 메웁니다.")
    if len(d["homes"]) != CITIZENS:
        say("homes", f"{CITIZENS}곳이어야 합니다(지금 {len(d['homes'])}곳).")
    for key, spots in (("homes", d["homes"]), ("gate", [d["gate"]]), ("den_doors", [middle(r) for r in d["den_doors"]]), ("barriers", [middle(r) for r in d["barriers"]]), ("traps", [t["mouth"] for t in d["traps"]])):
        for i, at in enumerate(spots):
            if not floor(at):
                say(f"{key}[{i}]", f"{at} 이 바닥(ground.areas) 밖입니다.")
    for i, a in enumerate(d["homes"]):
        for j, b in enumerate(d["homes"][:i]):
            if abs(a[0] - b[0]) < 5 and abs(a[1] - b[1]) < 4:
                say(f"homes[{i}]", f"homes[{j}] 와 너무 붙었습니다. 옆으로 5칸이나 위아래로 4칸 떼세요. 벙커가 서로 시민을 가둡니다.")
    shops = d["shops"]
    for side in KINDS:
        need_w, need_h = D.shop_need(side)
        if shops[side][2] < need_w or shops[side][3] < need_h:
            say(f"shops.{side}", f"물건 {len(D.goods[side])}개와 업그레이드 건물을 놓으려면 {need_w}x{need_h} 이상이어야 합니다(지금 {shops[side][2]}x{shops[side][3]}). 너비를 {4 * len(D.goods[side]) + 2} 로 하면 한 줄이라 높이 12 면 됩니다.")
        if not floor(shops[side][:2]):
            say(f"shops.{side}", "ground.areas 에 같은 네모를 넣어 바닥을 까세요.")
    count = collections.Counter(p["side"] for p in D.pads)
    grades = collections.defaultdict(set)
    for i, p in enumerate(D.pads):
        if p["side"] not in KINDS:
            say(f"pads[{i}].side", '"citizen" 이나 "tagger" 입니다.')
            continue
        if p["grade"] >= len(d["pay"][p["side"]]):
            say(f"pads[{i}].grade", f"0~{len(d['pay'][p['side']]) - 1} 입니다. pay 목록의 번호입니다.")
        grades[p["side"]].add(p["grade"])
        if p["rect"][2] < 5 or p["rect"][3] < 4:
            say(f"pads[{i}].rect", "5x4 이상으로 하세요. 비콘 옆에 벙커를 지을 자리가 있어야 합니다.")
        if not floor((p["rect"][0] + p["rect"][2] // 2, p["rect"][1] + p["rect"][3] // 2)):
            say(f"pads[{i}].rect", "바닥 밖입니다.")
        for j, o in enumerate(D.pads[:i]):
            a, b = p["rect"], o["rect"]
            if a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]:
                say(f"pads[{i}].rect", f"pads[{j}] 와 겹칩니다. 한자리에서 두 번 벌게 됩니다.")
    if not 6 <= count["citizen"] <= 14 or not 2 <= count["tagger"] <= 6:
        say("pads", f"시민 돈줄 6~14곳, 술래 돈줄 2~6곳이어야 합니다(지금 {count['citizen']}, {count['tagger']}). 적으면 한곳만 지키면 되고, 많으면 찾을 까닭이 없습니다.")
    for side, table in PAD_BEACONS.items():
        pay, names = d["pay"][side], d["pay"]["names"][side]
        if not 2 <= len(pay) <= len(table) or len(names) != len(pay) or sorted(set(pay)) != pay or not pay or pay[0] < 1:
            say(f"pay.{side}", f"작은 것부터 2~{len(table)}가지, 이름도 같은 수여야 합니다. 비콘 종류마다 이름이 하나라 그보다 못 늘립니다.")
        if len(grades[side]) < len(pay):
            say("pads", f"{side} 돈줄에 안 쓴 등급이 있습니다.")
    for i, b in enumerate(d["barriers"]):
        if b["kind"] >= len(d["barrier_kinds"]):
            say(f"barriers[{i}].kind", "barrier_kinds 의 번호여야 합니다.")
        if "opens" in b and not 60 <= ticks(b["opens"]) < D.release:
            say(f"barriers[{i}].opens", "술래가 풀려난 뒤, 1:00 보다 앞이어야 합니다.")
    if not 3 <= len(d["barriers"]) <= 12 or not any("opens" in b for b in d["barriers"]):
        say("barriers", "길막은 3~12개, 그 가운데 하나는 opens(저절로 열리는 때)가 있어야 합니다. 판이 뒤로 갈수록 숨을 곳이 줄어야 끝이 납니다.")
    if len(d["traps"]) > 3:
        say("traps", "함정은 3곳까지입니다. 많으면 술래가 돈을 못 법니다.")
    for i, t in enumerate(d["traps"]):
        x, y, a, b = t["nook"]
        if not any(p["side"] == "tagger" and p["rect"][0] < x + a and x < p["rect"][0] + p["rect"][2] and p["rect"][1] < y + b and y < p["rect"][1] + p["rect"][3] for p in D.pads):
            say(f"traps[{i}].nook", "함정 안에 술래 돈줄이 없습니다. 들어갈 까닭이 없으면 아무도 안 갇힙니다.")
    # 네모 칸만 늘어놓은 지형과 빈 벌판을 거른다
    big = [a for a in areas if a[2] * a[3] > w * h // 6]
    if big:
        say("ground.areas", f"{big[0]} 하나가 맵의 6분의 1을 넘습니다. 길과 방으로 나누세요.")
    if len(d["ground"].get("patches", [])) < 4:
        say("ground.patches", "바닥 무늬를 네 곳 넘게 넣으세요. 한 가지 바닥만 깔면 어디가 어딘지 모릅니다.")
    return bad


def unit_problems(D):
    d, P, bad = D.d, D.people, []
    say = lambda where, why: bad.append(("유닛", where, why))
    tables = {"people.tagger": HEROES, "people.builder": BUILDERS, "people.worker": WORKERS}
    for where, unit, spec, _name in D.specs():
        table = tables.get(where) or (SHOOTERS if where.startswith("goods.citizen") else ESCORTS if where.startswith("goods.tagger") else HEROES if where.startswith("computer") else {CIVILIAN: 0})
        if unit not in table:
            say(where + ".unit", f"{unit} 은 쓸 수 없습니다. 쓸 수 있는 유닛: {', '.join(table)}")
        if not 1 <= spec["hp"] <= 60000 or spec.get("armor", 0) > 255 or spec.get("damage", 0) > 60000 or spec.get("bonus", 0) > 255:
            say(where, "hp 1~60000, armor 0~255, damage 0~60000, bonus 0~255 이어야 맵에 그대로 저장됩니다.")
        if where not in ("people.civilian", "people.builder", "people.worker") and not spec.get("damage"):
            say(where + ".damage", "빠졌거나 0 입니다. 싸우는 유닛은 피해를 적으세요.")
    # 능력치와 이름은 맵 전체에서 유닛 종류마다 하나뿐이다
    seen = {CIVILIAN: "people.civilian", PICKER: "people.picker", BUNKER: "people.bunker", SHOP_BEACON: "상점 비콘"}
    for where, unit, *_ in [r for r in D.specs() if r[0] != "people.civilian"] + [(f"barrier_kinds[{i}]", k["unit"]) for i, k in enumerate(d["barrier_kinds"])] \
            + [(f"goods.{s}[{i}]", g["show"]) for s in KINDS for i, g in enumerate(D.goods[s]) if "show" in g]:
        if unit in seen:
            say(where + ".unit", f"{unit} 은 {seen[unit]} 에도 있습니다. 체력·피해·이름은 유닛 종류마다 하나뿐입니다. 다른 유닛을 쓰세요.")
        seen.setdefault(unit, where)
    dressed = {}
    for i, s in enumerate(d.get("scenery", [])):
        if s["unit"] not in SCENERY:
            say(f"scenery[{i}].unit", f"{s['unit']} 은 쓸 수 없습니다. 장식 건물: {', '.join(SCENERY)}")
        if s["unit"] in seen or s["unit"] in (*NEEDS["citizen"], *NEEDS["tagger"], *[u for _n, u in UPGRADES.values()]) or dressed.setdefault(s["unit"], s["name"]) != s["name"]:
            say(f"scenery[{i}].unit", f"{s['unit']} 은 다른 곳에 쓰였습니다. 이름은 유닛 종류마다 하나뿐입니다.")
    for i, k in enumerate(d["barrier_kinds"]):
        if k["unit"] not in BARRIERS:
            say(f"barrier_kinds[{i}].unit", f"{k['unit']} 은 쓸 수 없습니다. 쓸 수 있는 건물: {', '.join(BARRIERS)}")
    for side, rows in D.goods.items():
        ids = [g["id"] for g in rows]
        if len(set(ids)) != len(ids):
            say(f"goods.{side}", "id 가 겹칩니다.")
        have = collections.Counter(g["kind"] for g in rows)
        for i, g in enumerate(rows):
            where = f"goods.{side}[{i}]"
            if g["kind"] not in KINDS[side]:
                say(where + ".kind", f"{', '.join(KINDS[side])} 중 하나입니다.")
                continue
            need = {"unit": ("unit", "name", "hp", "damage", "say"), "guard": ("show", "name", "times", "say"), "jam": ("show", "name", "seconds"),
                    "heal": ("show", "name", "say"), "lock": ("show", "name", "seconds", "target")}.get(g["kind"], ("say",))
            for key in need:
                if key not in g:
                    say(f"{where}.{key}", f"{g['kind']} 에는 있어야 합니다.")
            if "show" in g and g["show"] not in SHOWS:
                say(f"{where}.show", f"전시할 물건입니다. 쓸 수 있는 것: {', '.join(SHOWS)}")
            if g["kind"] == "lock" and g.get("target") not in [x["id"] for x in D.goods["citizen"]]:
                say(f"{where}.target", "goods.citizen 에 있는 id 여야 합니다.")
            if g["kind"] in ("lock", "jam") and not 30 <= g.get("seconds", 0) <= 120:
                say(f"{where}.seconds", "30~120초여야 합니다. 짧으면 티가 안 나고 길면 놀이가 멈춥니다.")
            if not 1 <= g["price"] <= 5000:
                say(f"{where}.price", "1~5000 이어야 합니다.")
        want = {"citizen": {"life": 1, "builder": 1, "unit": 3, "guard": 1, "jam": 1}, "tagger": {"worker": 1, "unit": 3, "heal": 1, "lock": 1}}[side]
        lack = [k for k, n in want.items() if have[k] < n]
        if lack or have["life"] > 1 or have["builder"] > 1 or have["worker"] > 1 or have["lock"] > 3 or have["guard"] > 1 or have["jam"] > 1 or have["heal"] > 1:
            say(f"goods.{side}", f"{', '.join(f'{k} {n}개 이상' for k, n in want.items())} 이고, unit 말고는 하나씩(lock 은 셋까지)입니다. 서로 방해하는 물건이 있어야 이 놀이입니다." + (f" 모자란 것: {', '.join(lack)}" if lack else ""))
    return bad


def number_problems(D):
    d, n, bad = D.d, D.d["numbers"], []
    say = lambda where, why: bad.append(("수치", where, why))
    real = lambda t: t * TIMER_UNIT / 60
    if not 12 <= real(D.limit) <= 40 or D.limit % 30:
        say("numbers.limit", f"실제 12~40분이고 30초 단위여야 합니다(지금 실제 {real(D.limit):.0f}분). 화면 시계 1초는 실제 0.67초입니다.")
    if not 20 <= (D.limit - D.release) * TIMER_UNIT <= 90 or D.release % 10:
        say("numbers.release", "술래가 풀려나는 때의 화면 시계입니다. 시작하고 실제 20~90초 뒤, 10초 단위로 적으세요.")
    if not 2.5 <= D.crumble * TIMER_UNIT / 60 <= 7 or D.crumble % 30 or D.crumble * 2 > D.release:
        say("numbers.crumble", f"벙커가 모두 무너지는 때의 화면 시계입니다. \"4:00\"~\"10:00\" 사이에서 \"7:30\" 처럼 시계의 30초 단위로, release 의 절반({shown(D.release // 2)}) 안으로 적으세요. 없으면 벙커에 숨기만 해도 이기고, 짧으면 술래가 다 못 잡습니다.")
    if not 5 <= n["trap_left"] <= 80:
        say("numbers.trap_left", "갇힌 술래에게 남는 체력(%)입니다. 5~80 이어야 합니다. 0 이면 한 번에 판이 끝납니다.")
    if not 1 <= D.people["civilian"]["start"] <= 3:
        say("people.civilian.start", "처음 시민은 1~3명입니다.")
    rows = {(r["citizens"], r["taggers"]): r for r in d["handicap"]}
    want = {(c, t) for c in range(CITIZENS + 1) for t in range(TAGGERS + 1)} - {(0, 0)}
    if set(rows) != want or len(rows) != len(d["handicap"]):
        say("handicap", f"인원마다 한 줄씩 있어야 합니다. 빠진 줄(시민, 술래): {sorted(want - set(rows))[:6]}, 필요 없는 줄: {sorted(set(rows) - want)[:4]}. 술래 0 은 컴퓨터가 술래, 시민 0 은 컴퓨터가 시민일 때입니다.")
    for i, r in enumerate(d["handicap"]):
        for side in KINDS:
            for g in r.get(side + "_goods", []):
                if g not in D.by_id[side] or not D.good_unit(side, D.by_id[side][g]):
                    say(f"handicap[{i}].{side}_goods", f"{g} 는 goods.{side} 의 유닛 id 가 아닙니다.")
        for side in KINDS:                           # 처음부터 많이 받으면 모으는 재미가 없다
            goods = [D.by_id[side][g] for g in r.get(side + "_goods", []) if g in D.by_id[side]]
            worth, alone = r[side] + sum(g["price"] for g in goods), not r["citizens"] or not r["taggers"]
            top = 0 if alone else 800 if (r["citizens"], r["taggers"]) == (1, 2) else 400
            if worth > top or alone and r.get(side + "_pay"):
                say(f"handicap[{i}]", f"시작할 때 {side} 에게 {worth}원어치를 줍니다. " + ("빈 편이 컴퓨터일 때는 아무것도 주지 말고 computer 의 waves, lives, guards 로 맞추세요." if alone else f"{top}원어치까지입니다. 모자라면 _pay 로 판 내내 조금씩 주세요."))
        if max(r.get("citizen_pay", 0), r.get("tagger_pay", 0)) > 12 or min(r.get("citizen_pay", 0), r.get("tagger_pay", 0)) > 0:
            say(f"handicap[{i}]", "citizen_pay, tagger_pay 는 12까지이고 한 편에만 줍니다.")
    c = d["computer"]
    for key, side in (("waves", "tagger"), ("guards", "citizen")):
        times = [ticks(w["at"]) for w in c[key]]
        if times != sorted(times, reverse=True) or max(times) > D.release or min(times) < 30:
            say(f"computer.{key}", "화면 시계가 줄어드는 차례로, 술래가 풀려난 뒤부터 적으세요.")
        for i, w in enumerate(c[key]):
            g = D.by_id[side].get(w["good"])
            if not g or g["kind"] != "unit":
                say(f"computer.{key}[{i}].good", f"goods.{side} 의 싸우는 유닛 id 여야 합니다.")
            if key == "guards" and not 1 <= w["each"] <= 20:
                say(f"computer.guards[{i}].each", "1~20 입니다.")
            if key == "waves" and (len(w["counts"]) != CITIZENS or max(w["counts"]) > 40 or sorted(w["counts"]) != w["counts"]):
                say(f"computer.waves[{i}].counts", f"시민이 1~{CITIZENS}명일 때 나오는 졸개 수를 차례로 {CITIZENS}개 적으세요. 0~40, 시민이 많을수록 줄지 않게.")
    if [t["from"] for t in c["taggers"]] != [1, 4]:
        say("computer.taggers", "컴퓨터 술래는 시민 셋에 하나꼴입니다. from 은 1 과 4 로 두 기를 적으세요. 체력을 인원마다 바꾸지 않고 수로 맞춥니다.")
    if not 1 <= D.people["bunker"]["heals"] <= 15:
        say("people.bunker.heals", "벙커 체력이 몇 초마다 가득 차는지입니다. 1~15. 1 이면 1.3초마다 찹니다.")
    if len(c["lives"]) != TAGGERS or not all(2 <= v <= 10 for v in c["lives"]):
        say("computer.lives", "사람 술래가 1명일 때와 2명일 때 컴퓨터 시민 수입니다. 2~10.")
    if not 3 <= c["think"] <= 20 or not 3 <= c["breaks"] <= 30:
        say("computer.think, breaks", "think 3~20초, breaks 3~30초여야 합니다.")
    for side, u in d["upgrades"].items():
        if not 1 <= u["levels"] <= 10 or not 3 <= u["seconds"] <= 120:
            say(f"upgrades.{side}", "levels 1~10, seconds 3~120 이어야 합니다.")
    return bad


def texts(D):
    t, d = D.d["text"], D.d
    rows = [(f"text.{k}", v) for k, v in t.items() if isinstance(v, str)] + [(f"text.{k}[{i}]", v) for k in ("briefing", "colors") for i, v in enumerate(t[k])]
    rows += [(f"text.messages.{k}", v) for k, v in t["messages"].items()]
    rows += [(where + ".name", name) for where, _u, _s, name in D.specs()]
    rows += [(f"goods.{s}[{i}].{k}", g[k]) for s in KINDS for i, g in enumerate(D.goods[s]) for k in ("name", "say") if k in g and not (k == "name" and g["kind"] == "unit")]
    rows += [(f"{key}[{i}].name", x["name"]) for key in ("barrier_kinds", "scenery") for i, x in enumerate(d.get(key, []))]
    rows += [(f"pay.names.{s}[{i}]", v) for s in KINDS for i, v in enumerate(d["pay"]["names"][s])]
    rows += [("people.bunker.name", D.people["bunker"]["name"]), ("people.picker", D.people["picker"]), ("people.shop", D.people["shop"]), ("people.needed", D.people["needed"])]
    return rows + [(f"upgrades.{s}.name", d["upgrades"][s]["name"]) for s in KINDS]


ROUGH = ("병신", "새끼", "빡치", "빡쳐", "닥쳐", "꺼져", "뒤져", "뒤질", "고자", "찐따", "틀딱", "한남", "김치녀", "장애", "애자", "지랄", "씨발", "시발", "좆", "존나", "미친놈", "미친년", "멍청", "저능", "등신", "호구")


def text_problems(D):
    bad = []
    if len(D.d["text"]["colors"]) != CITIZENS + TAGGERS:
        bad.append(("글", "text.colors", f"P1~P{CITIZENS + TAGGERS} 의 색 이름 {CITIZENS + TAGGERS}개가 있어야 합니다."))
    for key in ("goals_citizen", "goals_tagger"):
        lack = [c for c in ("노랑", "초록", "빨강") if "{%s}" % c not in D.d["text"][key]]
        if lack:
            bad.append(("글", f"text.{key}", f"{', '.join(lack)} 색이 없습니다. 제목은 노랑, 이기는 조건은 초록, 지는 조건은 빨강으로 칠하고 {{기본}} 으로 돌아오세요."))
    for where, text in texts(D):
        key = where.rsplit(".", 1)[-1]
        slots = MESSAGES.get(key, ()) if where.startswith("text.messages.") else ()
        if not plain(text).strip():
            bad.append(("글", where, "비었습니다. NOTES.md '글 칸' 을 보고 채우세요."))
            continue
        try:
            rich(text, **D.values(), **{k: "1" for k in slots})
        except Refused as e:
            bad.append(("글", where, f"{e} 쓸 수 있는 자리: {', '.join([*D.values(), *slots])}"))
        for k in slots:
            if "{%s}" % k not in text:
                bad.append(("글", where, "{%s} 가 없습니다. 무슨 일인지 알 수 없습니다." % k))
        rough = [w for w in ROUGH if w in text]
        if rough:
            bad.append(("글", where, f"욕이나 비하입니다: {', '.join(rough)}. 놀리는 글은 가볍게 쓰세요."))
        if re.search(r"[을를이가은는와과으로]\([을를이가은는와과으로]\)", text):
            bad.append(("글", where, "조사를 괄호로 적었습니다. 조사가 필요 없게 쓰세요."))
        if where.startswith("text.messages.") and len(plain(text)) > 90:
            bad.append(("글", where, f"{len(plain(text))}자입니다. 싸우면서 읽게 90자 안으로 줄이세요."))
    return bad


def copy_problems(D, path):
    """예시를 조금 고친 설계를 거른다. 뒤집거나 돌리거나 옮긴 바닥도 같은 것으로 센다."""
    bad, here = [], os.path.join(HERE, "examples")
    for name in sorted(os.listdir(here)):
        other = os.path.join(here, name)
        if not name.endswith(".json") or (path and os.path.realpath(path) == os.path.realpath(other)):
            continue
        E = Design(read(other))
        w, h = E.size
        best, mine = 0, D.d["ground"]["areas"]
        for turn in range(8):
            votes = collections.Counter()
            for x, y, p, q in E.d["ground"]["areas"]:
                x, y = (w - x - p if turn & 1 else x), (h - y - q if turn & 2 else y)
                if turn & 4:
                    x, y, p, q = y, x, q, p
                votes.update({((a - x + 1) // 2, (b - y + 1) // 2) for a, b, c, e in mine if abs(c - p) <= 1 and abs(e - q) <= 1})
            best = max(best, max(votes.values(), default=0))
        if best * 3 > len(mine):
            bad.append(("베낌", "ground.areas", f"바닥 네모 {len(mine)}개 중 {best}개가 examples/{name} 과 같은 짜임입니다(뒤집은 것 포함). 3분의 1 이하가 되게 구도를 새로 짜세요."))
        say, theirs = [v for k, v in texts(D) if k.startswith("text.") and "colors" not in k], {v for _k, v in texts(E)}
        same = sum(v in theirs for v in say)
        if same * 5 > len(say):
            bad.append(("베낌", "text", f"글 {len(say)}줄 중 {same}줄이 examples/{name} 과 같습니다. 컨셉에 맞춰 새로 쓰세요."))
        spec = lambda X: {(u, s["hp"], s.get("damage")) for _w, u, s, _n in X.specs()} | {(g["id"], g["price"]) for r in X.goods.values() for g in r}
        if len(spec(D) & spec(E)) * 2 > len(spec(D)):
            bad.append(("베낌", "goods, people", f"유닛 수치와 값 {len(spec(D))}가지 중 {len(spec(D) & spec(E))}가지가 examples/{name} 과 같습니다. 절반 이하가 되게 정하세요."))
    return bad
