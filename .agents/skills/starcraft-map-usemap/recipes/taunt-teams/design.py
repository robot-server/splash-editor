"""설계 파일의 모양과 맵을 만들기 전에 할 수 있는 검사. 셈만 하고 맵은 건드리지 않는다.

거절(bad)은 못 노는 것만이다. 취향은 알림(notes)으로 말하고 만든다. 뼈대를 일부러 풀 때는 `bend` 에 사용자가 한 말을 적는다."""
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
COLORS = {"기본": 2, "노랑": 3, "흰색": 4, "빨강": 6, "초록": 7}
SIZES = (64, 96, 128, 192, 256)
PLACES = 254
SIDES = ("citizen", "tagger")

# 이동 속도(픽셀/프레임). 맵이 바꿀 수 없다. 널리 알려진 값이고 게임에서 재지는 않았다. 표에 없는 유닛은 칸에 `speed` 를 적으면 쓸 수 있다.
SPEED = {"Terran Civilian": 4.0, "Terran SCV": 5.0, "Protoss Probe": 5.0, "Zerg Drone": 5.0, "Zerg Zergling": 5.49, "Devouring One (Zergling)": 8.2,
         "Terran Marine": 4.0, "Terran Ghost": 4.0, "Terran Firebat": 4.0, "Jim Raynor (Marine)": 4.0, "Gui Montag (Firebat)": 4.0, "Sarah Kerrigan (Ghost)": 4.0,
         "Alexei Stukov (Ghost)": 4.0, "Samir Duran (Ghost)": 4.0, "Infested Duran": 4.0, "Terran Goliath": 4.57, "Alan Schezar (Goliath)": 4.57,
         "Terran Vulture": 6.4, "Jim Raynor (Vulture)": 6.4, "Terran Siege Tank (Tank Mode)": 4.0, "Edmund Duke (Tank Mode)": 4.0,
         "Fenix (Zealot)": 6.0, "Fenix (Dragoon)": 5.0, "Tassadar/Zeratul (Archon)": 5.0, "Protoss Zealot": 4.0, "Protoss Archon": 5.0, "Protoss Dragoon": 5.0,
         "Protoss High Templar": 3.2, "Zerg Hydralisk": 3.66, "Hunter Killer (Hydralisk)": 5.5, "Zerg Ultralisk": 5.12, "Torrasque (Ultralisk)": 7.7,
         "Infested Kerrigan (Infested Terran)": 4.0, "Infested Terran": 5.82}
# 은신처: 짓는 유닛, 지으려면 가지고 있어야 하는 건물, 들어가 숨는가(inside) 곁에 있으면 안 맞는가(beside)
SHELTERS = {"Terran Bunker": ("Terran SCV", ("Terran Barracks",), "inside"), "Terran Supply Depot": ("Terran SCV", ("Terran Command Center",), "beside"),
            "Terran Missile Turret": ("Terran SCV", ("Terran Engineering Bay",), "beside"), "Protoss Pylon": ("Protoss Probe", ("Protoss Nexus",), "beside")}
# 여는 업그레이드: 번호, 하는 건물, 2단계부터 가지고 있어야 하는 건물들. 건물이 같으면 이름도 같다
UPGRADES = {"보병 무기": (7, "Terran Engineering Bay", ("Terran Science Facility",)), "보병 방어": (0, "Terran Engineering Bay", ("Terran Science Facility",)),
            "차량 무기": (8, "Terran Armory", ("Terran Science Facility",)), "차량 방어": (1, "Terran Armory", ("Terran Science Facility",)),
            "프로토스 지상 무기": (13, "Protoss Forge", ("Protoss Templar Archives",)), "프로토스 지상 방어": (5, "Protoss Forge", ("Protoss Templar Archives",)),
            "프로토스 실드": (15, "Protoss Forge", ("Protoss Cybernetics Core",)), "저그 근접 무기": (10, "Zerg Evolution Chamber", ("Zerg Lair", "Zerg Hive")),
            "저그 원거리 무기": (11, "Zerg Evolution Chamber", ("Zerg Lair", "Zerg Hive")), "저그 지상 방어": (3, "Zerg Evolution Chamber", ("Zerg Lair", "Zerg Hive"))}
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
PICKERS = ("Zerg Zergling", "Devouring One (Zergling)", "Terran Firebat", "Terran Marine", "Terran Civilian", "Protoss Zealot", "Infested Terran")

# 물건이 하는 일: 살 수 있는 편, 더 적을 칸. 유닛이 아닌 것은 show(전시할 물건)와 name 이 있어야 한다
KINDS = {
    "life": ("citizen", ("say",)), "builder": ("citizen", ("say",)), "worker": ("tagger", ("say",)), "unit": ("citizen tagger", ("unit", "name", "hp", "damage", "say")),
    "guard": ("citizen", ("times", "say")), "jam": ("citizen", ("seconds",)), "lock": ("tagger", ("seconds", "target")), "heal": ("tagger", ("say",)),
    "warp": ("citizen", ("say",)), "freeze": ("citizen", ("seconds", "say")), "shield": ("citizen", ("seconds", "say")), "recall": ("citizen", ("say",)),
    "spy": ("tagger", ("seconds", "say")), "steal": ("citizen tagger", ("money", "say")), "gamble": ("citizen tagger", ("win", "odds", "say", "miss")),
    "open": ("citizen tagger", ("line", "say")), "custom": ("citizen tagger", ("acts", "say"))}
HARASS = ("jam", "lock", "warp", "freeze", "steal", "spy")          # 상대를 방해하는 물건. 이 놀이의 뼈대다
EVENTS = {"open": ("lines",), "crumble": (), "horde": ("good", "count"), "gift": ("side", "good", "count"), "cash": ("side", "money"), "double": ("seconds",), "reveal": (), "say": ()}
SIGHTS = ("shop", "home", "pads", "traps", "guard", "all")
BEND = {"goods": "방해하는 물건이 없는 상점", "pads": "돈줄의 수와 거리", "length": "한 판의 길이", "habits": "한 가지만 해도 이기는 것", "similar": "예시와 비슷한 설계", "sight": "맵 전체를 보여 주는 것", "open": "넓은 광장과 무늬 적은 바닥"}
LEVELS = {"쉬움": (.6, 1), "보통": (.35, .72), "어려움": (.12, .48), "아주 어려움": (.02, .25)}      # 컴퓨터를 상대할 때 사람 편 승률

UNIT = {"unit": "글", "name": "글", "hp": "정수", "armor?": "정수", "shields?": "정수", "damage?": "정수", "bonus?": "정수", "speed?": "수"}
GOOD = {"id": "글", "kind": "글", "price": "정수", "unit?": "글", "name?": "글", "hp?": "정수", "armor?": "정수", "shields?": "정수", "damage?": "정수", "speed?": "수",
        "bonus?": "정수", "count?": "정수", "limit?": "정수", "show?": "글", "seconds?": "정수", "times?": "정수", "target?": "글", "money?": "정수", "win?": "정수", "odds?": "정수",
        "line?": "정수", "acts?": ["글"], "miss?": "글", "say?": "글", "at?": "자리"}
WAVE = {"at": "시계", "good": "글", "count": "정수", "by_people?": ["정수"]}
SHAPE = {
    "concept": "글", "size": "자리", "bend?": {k + "?": "글" for k in BEND},
    "sides": {"citizens": "정수", "taggers": "정수"},
    "aim": {"win": ["수"], "minutes": ["수"], "level": "글", "against_computer": ["정수"]},
    "ground": {"tileset": "정수", "wall": "정수", "floor": "정수", "mat": "정수", "areas?": ["네모"], "rect?": ["네모"], "patches?": [{"rect": "네모", "terrain": "정수"}], "dress": "정수"},
    "homes": ["자리"], "gate": "자리", "den": "네모", "den_doors": [{"at": "자리", "to": "자리"}],
    "shops": {"citizen": "네모", "tagger": "네모"},
    "pads": [{"rect": "네모", "side": "글", "grade": "정수"}],
    "pay": {"citizen": ["정수"], "tagger": ["정수"], "names": {"citizen": ["글"], "tagger": ["글"]}},
    "barrier_kinds": [{"unit": "글", "name": "글", "hp": "정수", "armor": "정수"}],
    "barriers?": [{"at": "자리", "to": "자리", "kind": "정수"}],
    "traps?": [{"nook": "네모", "mouth": "자리"}],
    "scenery?": [{"unit": "글", "at": "자리", "name": "글"}],
    "people": {"civilian": {"unit": "글", "name": "글", "hp": "정수", "start": "정수", "speed?": "수"}, "tagger": UNIT, "builder?": UNIT, "worker?": UNIT,
               "shelter?": {"unit": "글", "name": "글", "hp": "정수", "armor": "정수", "price": "정수", "seconds": "정수", "heals": "정수"},
               "picker": {"unit": "글", "name": "글"}, "shop": "글", "needed": "글"},
    "goods": {"citizen": [GOOD], "tagger": [GOOD]},
    "upgrades": {k: [{"kind": "글", "name": "글", "price": "정수", "step": "정수", "seconds": "정수", "levels": "정수"}] for k in SIDES},
    "rules": {"limit": "시계", "release": "시계", "timeout": "글", "sight": {k: ["글"] for k in SIDES}, "board": "글",
              "base": {k: "정수" for k in SIDES}, "start": {k: "정수" for k in SIDES}, "kill": "정수", "trap_left?": "정수",
              "back?": {k + "?": {"times": "정수", "after": "정수"} for k in SIDES},
              "goals?": [{"kind": "글", "side?": "글", "amount?": "정수", "unit?": "글", "at?": "자리", "name?": "글", "hp?": "정수", "armor?": "정수", "holds?": "정수"}]},
    "events": [{"at": "시계", "kind": "글", "say": "글", "lines?": ["정수"], "good?": "글", "count?": "정수", "side?": "글", "money?": "정수", "seconds?": "정수"}],
    "handicap?": [{"citizens": "정수", "taggers": "정수", "citizen?": "정수", "tagger?": "정수", "citizen_pay?": "정수", "tagger_pay?": "정수", "citizen_goods?": ["글"], "tagger_goods?": ["글"]}],
    "computer": {"think": "정수", "breaks": "정수", "taggers": [{**UNIT, "from": "정수"}], "waves": [WAVE], "lives": "정수", "guards": [WAVE], "goal?": "정수"},
    "text": {"title": "글", "description": "글", "citizens": "글", "taggers": "글", "computer": "글", "goals_citizen": "글", "goals_tagger": "글", "board": "글", "price": "글",
             "colors": ["글"], "briefing": ["글"], "messages": "글들"},
    "sounds": {k: "소리" for k in ("buy", "poor", "pad", "alarm", "tease", "caught", "win", "lose")},
}
EMPTY_OK = ("areas", "rect", "patches", "barriers", "traps", "scenery", "_goods", "goals", "events", "handicap", "waves", "guards", "upgrades.citizen", "upgrades.tagger", "sight.citizen", "sight.tagger")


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
        self.d, self.size, self.people, self.rules = data, data["size"], data["people"], data["rules"]
        self.C, self.T = data["sides"]["citizens"], data["sides"]["taggers"]
        self.goods = data["goods"]
        self.by_id = {side: {g["id"]: g for g in rows} for side, rows in self.goods.items()}
        self.limit, self.release = ticks(self.rules["limit"]), ticks(self.rules["release"])
        self.pads, self.bend, self.events = data["pads"], data.get("bend", {}), data["events"]
        self.barriers, self.traps, self.goals = data.get("barriers", []), data.get("traps", []), self.rules.get("goals", [])
        self.back = self.rules.get("back", {})
        self.shelter = self.people.get("shelter")
        self.inside = bool(self.shelter) and SHELTERS.get(self.shelter["unit"], (0, 0, ""))[2] == "inside"
        self.words = data["text"]["messages"]
        self.civilian, self.hero, self.picker = self.people["civilian"]["unit"], self.people["tagger"]["unit"], self.people["picker"]["unit"]
        crumble = [ticks(e["at"]) for e in self.events if e["kind"] == "crumble"]
        self.crumble = max(crumble) if crumble else -1
        self.areas = [*data["ground"].get("areas", []), *data["ground"].get("rect", [])]
        self.notes = []

    def note(self, key, where, text):
        """취향에 관한 알림. bend 에 까닭이 적혀 있으면 조용하다."""
        if key not in self.bend:
            self.notes.append((where, text))

    def good_unit(self, side, g):
        """이 물건이 만드는 유닛. 유닛이 아니면 None."""
        role = {"builder": "builder", "worker": "worker"}.get(g["kind"])
        return self.civilian if g["kind"] == "life" else self.people[role]["unit"] if role else g.get("unit") if g["kind"] == "unit" else None

    def good_name(self, g):
        return g.get("name") or self.people[{"life": "civilian"}.get(g["kind"], g["kind"])]["name"]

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
        return out + [(f"computer.taggers[{i}]", t["unit"], t, t["name"]) for i, t in enumerate(self.d["computer"]["taggers"])]

    def speeds(self):
        return {**SPEED, **{u: s["speed"] for _w, u, s, _n in self.specs() if "speed" in s}}

    # -- 상점: 위에 업그레이드 건물 줄(건물 종류마다 한 줄), 아래에 물건과 비콘 ---------------
    def works(self, side):
        """업그레이드 건물 종류: {건물: 이름}"""
        return {UPGRADES[u["kind"]][1]: u["name"] for u in self.d["upgrades"][side] if u["kind"] in UPGRADES}

    def needs(self, side):
        """가지고만 있으면 되는 건물들. 한자리에 겹쳐 둔다."""
        out = [b for u in self.d["upgrades"][side] if u["levels"] > 1 and u["kind"] in UPGRADES for b in UPGRADES[u["kind"]][2]]
        if side == "citizen" and self.shelter and any(g["kind"] == "builder" for g in self.goods["citizen"]):
            out += [b for b in SHELTERS[self.shelter["unit"]][1] if b not in self.works(side)]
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
        for side in SIDES:
            out[f"{side} wait"] = around(self.shop_wait(side), 2)
            out.update({f"{side} {i}": [a, b + 2, 3, 2] for i, (a, b) in enumerate(self.shop_rows(side))})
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
        for k, t in enumerate(self.traps):
            out[f"nook {k}"], out[f"mouth {k}"] = t["nook"], around(t["mouth"], 1)
        for k, g in enumerate(self.goals):
            if g["kind"] == "guard":
                out[f"guard {k}"], out[f"near guard {k}"] = around(g["at"], 2), around(g["at"], 9)
        if any(g["kind"] == "freeze" for g in self.goods["citizen"]):
            out.update({f"froze {n}": around((x + w // 2, y + h // 2), 2) for n in range(self.T + len(d["computer"]["taggers"]))})
        W, H = self.size                              # 맵 밖으로 나간 로케이션은 자른다
        return {k: [max(0, a), max(0, b), min(W, a + c) - max(0, a), min(H, b + e) - max(0, b)] for k, (a, b, c, e) in out.items()}

    def values(self):
        return {"시간": shown(self.limit), "준비": shown(self.limit - self.release), "처치": self.rules["kill"], "막판": shown(max(0, self.crumble))}

    def needed_words(self):
        """켜 둔 규칙마다 있어야 하는 글: {칸: 꼭 들어갈 자리}. 안 켠 것의 글은 안 적어도 된다."""
        kinds = {g["kind"] for rows in self.goods.values() for g in rows}
        out = {"start_citizen": (), "start_tagger": (), "release": (), "computer_tagger": (), "computer_citizen": (), "poor": ("값",), "pad": ("돈",),
               "caught": ("색",), "out": (), "tagger_down": ("색",), "tagger_out": (), "win_kill": (), "lose_kill": (), "win_catch": (), "lose_catch": (), "win_time": (), "lose_time": ()}
        for key, on, slots in (("closed", kinds & {"jam", "lock"}, ()), ("lock", "lock" in kinds, ("물건",)), ("guarded", "guard" in kinds and "lock" in kinds, ()), ("jam", "jam" in kinds, ()),
                               ("warp", "warp" in kinds, ()), ("freeze", "freeze" in kinds, ()), ("steal", "steal" in kinds, ("색",)), ("trap", self.traps, ()), ("bonus", self.d.get("handicap"), ("돈",)),
                               ("full", any("limit" in g for r in self.goods.values() for g in r), ()), ("back", self.back, ("초",)), ("win_goal", self.goals, ()), ("lose_goal", self.goals, ()), ("siege", any(g["kind"] == "guard" for g in self.goals), ()),
                               ("open", self.barriers and (True), ())):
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
    if not 1 <= D.C <= 6 or not 1 <= D.T <= 6 or D.C + D.T > 7:
        say("sides", "두 편을 합쳐 7명까지입니다. 여덟째 자리는 빈 편을 맡는 컴퓨터입니다.")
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
                       ("traps", [t["mouth"] for t in D.traps]), ("rules.goals", goals)):
        for i, at in enumerate(spots):
            if not floor(at):
                say(f"{key}[{i}]", f"{at} 이 바닥 밖입니다.")
    for i, a in enumerate(d["homes"]):
        for j, b in enumerate(d["homes"][:i]):
            if abs(a[0] - b[0]) < 5 and abs(a[1] - b[1]) < 4:
                say(f"homes[{i}]", f"homes[{j}] 와 너무 붙었습니다. 옆으로 5칸이나 위아래로 4칸 떼세요.")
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
        if p["rect"][2] < 5 or p["rect"][3] < 4:
            say(f"pads[{i}].rect", "5x4 이상으로 하세요. 비콘 옆에 은신처를 지을 자리가 있어야 합니다.")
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
    speeds = D.speeds()
    for where, unit, spec, _name in D.specs():
        if unit not in speeds:
            say(where + ".speed", f"{unit} 의 이동 속도를 모릅니다. speed 에 픽셀/프레임을 적으세요(마린 4.0, 저글링 5.49).")
        if not 1 <= spec["hp"] <= 60000 or spec.get("armor", 0) > 255 or spec.get("damage", 0) > 60000 or spec.get("bonus", 0) > 255:
            say(where, "hp 1~60000, armor 0~255, damage 0~60000, bonus 0~255 이어야 맵에 그대로 저장됩니다.")
        if where in ("people.tagger",) or where.startswith("computer"):
            if not spec.get("damage"):
                say(where + ".damage", "술래는 때릴 수 있어야 합니다.")
    if D.shelter:
        S = SHELTERS.get(D.shelter["unit"])
        if not S:
            say("people.shelter.unit", f"쓸 수 있는 은신처: {', '.join(f'{k}({v[2]})' for k, v in SHELTERS.items())}. inside 는 들어가 숨고, beside 는 곁에 있으면 안 맞습니다.")
        else:
            if S[2] == "inside" and D.civilian != "Terran Civilian":
                say("people.civilian.unit", "벙커에는 Terran Civilian 만 들어갑니다. 다른 유닛을 쓰려면 곁에 숨는 은신처(beside)를 고르세요.")
            if "builder" in P and P["builder"]["unit"] != S[0]:
                say("people.builder.unit", f"{D.shelter['unit']} 은 {S[0]} 이 짓습니다.")
        if not 1 <= D.shelter["heals"] <= 30:
            say("people.shelter.heals", "체력이 몇 초마다 가득 차는지입니다. 1~30. 1 이면 1.3초마다 찹니다.")
    if D.picker not in PICKERS:
        say("people.picker.unit", f"혼자 안 움직이고 버튼이 없는 유닛이어야 합니다: {', '.join(PICKERS)}")
    # 능력치와 이름은 맵 전체에서 유닛 종류마다 하나뿐이다
    seen = {D.picker: "people.picker", SHOP_BEACON: "상점 비콘"}
    rows = [(w, u) for w, u, *_ in D.specs()] + [(f"barrier_kinds[{i}]", k["unit"]) for i, k in enumerate(d["barrier_kinds"])]
    rows += [(f"goods.{s}[{i}]", g["show"]) for s in SIDES for i, g in enumerate(D.goods[s]) if "show" in g] + ([("people.shelter", D.shelter["unit"])] if D.shelter else [])
    for where, unit in rows + [("상점 줄의 건물", b) for s in SIDES for b in (*D.works(s), *D.needs(s), *D.power(s))]:
        if unit in seen and seen[unit] != where:
            say(where + ".unit", f"{unit} 은 {seen[unit]} 에도 있습니다. 체력·피해·이름은 유닛 종류마다 하나뿐입니다. 다른 유닛을 쓰세요.")
        seen.setdefault(unit, where)
    dressed = {}
    for i, s in enumerate([*d.get("scenery", []), *[{"unit": g["unit"], "name": g["name"]} for g in D.goals if g["kind"] == "guard" and "unit" in g and "name" in g]]):
        if s["unit"] not in SCENERY:
            say(f"scenery[{i}].unit", f"{s['unit']} 은 쓸 수 없습니다. 장식이나 지킬 건물: {', '.join(SCENERY)}")
        if s["unit"] in seen or dressed.setdefault(s["unit"], s["name"]) != s["name"]:
            say(f"scenery[{i}].unit", f"{s['unit']} 은 다른 곳에 쓰였습니다. 이름은 유닛 종류마다 하나뿐입니다.")
    for i, k in enumerate(d["barrier_kinds"]):
        if k["unit"] not in BARRIERS:
            say(f"barrier_kinds[{i}].unit", f"{k['unit']} 은 틈으로 샙니다. 쓸 수 있는 건물: {', '.join(BARRIERS)}")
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
            if "show" in g and g["show"] not in SHOWS:
                say(f"{where}.show", f"전시할 물건입니다. 쓸 수 있는 것: {', '.join(SHOWS)}")
            if g["kind"] == "lock" and g.get("target") not in D.by_id["citizen"]:
                say(f"{where}.target", "goods.citizen 에 있는 id 여야 합니다.")
            if g["kind"] == "open" and g.get("line", 0) >= len(D.barriers):
                say(f"{where}.line", "barriers 의 번호여야 합니다.")
            if g["kind"] == "gamble" and g.get("odds") not in (2, 4, 8):
                say(f"{where}.odds", "2, 4, 8 가운데 하나입니다. 4 면 네 번에 한 번 맞습니다.")
            if "seconds" in g and not 5 <= g["seconds"] <= 180:
                say(f"{where}.seconds", "5~180초여야 합니다.")
            if not 1 <= g["price"] <= 60000:
                say(f"{where}.price", "1~60000 이어야 합니다.")
        for k in ("life", "builder", "worker"):
            if have[k] > 1:
                say(f"goods.{side}", f"{k} 는 하나만 팝니다. 유닛 종류가 같아 이름과 값이 하나뿐입니다.")
        if have["lock"] > 3:
            say(f"goods.{side}", "lock 은 셋까지입니다.")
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
            elif not 1 <= u["levels"] <= 60 or not 1 <= u["seconds"] <= 300:
                say(f"upgrades.{side}[{i}]", "levels 1~60, seconds 1~300 이어야 합니다.")
    silent = [name for _w, _u, s, name in D.specs() if s.get("damage") and "bonus" not in s]
    if silent:
        D.notes.append(("bonus", f"업그레이드해도 안 세지는 유닛: {', '.join(silent)}. 일부러가 아니면 bonus 를 적으세요."))
    return bad


def rule_problems(D):
    d, R, bad = D.d, D.rules, []
    say = lambda where, why: bad.append(("규칙", where, why))
    if set(D.bend) - set(BEND):
        say("bend", f"풀 수 있는 것: {', '.join(BEND)}")
    if not 120 <= D.limit <= 5400 or D.limit % 10:
        say("rules.limit", "화면 시계로 2:00~90:00, 10초 단위로 적으세요. 화면 시계 1초는 실제 0.67초입니다.")
    if not 0 < D.release < D.limit or D.release % 10:
        say("rules.release", "술래가 풀려나는 때의 화면 시계입니다. limit 보다 작게, 10초 단위로 적으세요.")
    if R["timeout"] not in SIDES:
        say("rules.timeout", '시계가 다 됐을 때 이기는 편입니다: "citizen" 이나 "tagger".')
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
        if ticks(e["at"]) >= D.release:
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
    for i, g in enumerate(D.goals):
        if g["kind"] == "money" and (g.get("side") not in SIDES or not g.get("amount")):
            say(f"rules.goals[{i}]", 'money 에는 side 와 amount 를 적습니다. 그 편의 한 사람이 그만큼 모으면 이깁니다.')
        elif g["kind"] == "guard" and not all(k in g for k in ("unit", "at", "name", "hp", "armor", "holds")):
            say(f"rules.goals[{i}]", "guard 에는 unit, at, name, hp, armor, holds 를 적습니다. 그 건물이 부서지면 술래가 이깁니다. holds 는 컴퓨터 술래가 그 앞에 모두 몇 초 머물면 부서지는지입니다.")
        elif g["kind"] not in ("money", "guard"):
            say(f"rules.goals[{i}].kind", "money 나 guard 입니다.")
    if R["timeout"] == "tagger" and not any(g.get("side") == "citizen" for g in D.goals):
        D.notes.append(("rules.timeout", "시계가 다 되면 술래가 이기고 시민의 다른 목표가 없습니다. 시민은 술래를 다 잡아야만 이깁니다."))
    seen = set()
    for i, r in enumerate(d.get("handicap", [])):
        k = (r["citizens"], r["taggers"])
        if k in seen or not (0 <= k[0] <= D.C and 0 <= k[1] <= D.T) or k == (0, 0):
            say(f"handicap[{i}]", "인원마다 한 줄이고 sides 안이어야 합니다. 0 은 그 편을 컴퓨터가 맡을 때입니다.")
        seen.add(k)
        for side in SIDES:
            for g in r.get(side + "_goods", []):
                if g not in D.by_id[side] or not D.good_unit(side, D.by_id[side][g]):
                    say(f"handicap[{i}].{side}_goods", f"{g} 는 goods.{side} 의 유닛 id 가 아닙니다.")
    if seen:
        D.notes.append(("handicap", f"인원 보정을 켰습니다({len(seen)}줄). 사용자가 바란 것이 아니면 지우세요. 기본은 몇 명이 하든 같습니다."))
    c = d["computer"]
    for key, side in (("waves", "tagger"), ("guards", "citizen")):
        for i, w in enumerate(c[key]):
            g = D.by_id[side].get(w["good"])
            if not g or g["kind"] != "unit":
                say(f"computer.{key}[{i}].good", f"goods.{side} 의 싸우는 유닛 id 여야 합니다.")
            if ticks(w["at"]) > D.release:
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
    if not 1 <= c["lives"] <= 40:
        say("computer.lives", "컴퓨터가 시민일 때 시민 수입니다. 1~40.")
    if not 2 <= c["think"] <= 30 or not 1 <= c["breaks"] <= 60:
        say("computer", "think 2~30초, breaks 1~60초여야 합니다.")
    a = d["aim"]
    if a["level"] not in LEVELS:
        say("aim.level", f"컴퓨터를 상대할 때의 난이도입니다: {', '.join(LEVELS)}")
    if len(a["win"]) != 2 or not 0 <= a["win"][0] < a["win"][1] <= 1 or len(a["minutes"]) != 2 or not 0 < a["minutes"][0] < a["minutes"][1]:
        say("aim", "win 은 다 모였을 때 시민 편 승률의 폭(반반이면 [0.35, 0.65]), minutes 는 한 판의 실제 분의 폭입니다.")
    if len(a["against_computer"]) != 2 or not 1 <= a["against_computer"][0] <= D.C or not 1 <= a["against_computer"][1] <= D.T:
        say("aim.against_computer", "[시민 몇 명이 컴퓨터 술래와 할 때, 술래 몇 명이 컴퓨터 시민과 할 때] 그 난이도인지 적습니다.")
    return bad


def texts(D):
    t, d = D.d["text"], D.d
    rows = [(f"text.{k}", v) for k, v in t.items() if isinstance(v, str)] + [(f"text.{k}[{i}]", v) for k in ("briefing", "colors") for i, v in enumerate(t[k])]
    rows += [(f"text.messages.{k}", v) for k, v in t["messages"].items()] + [(f"events[{i}].say", e["say"]) for i, e in enumerate(D.events)]
    rows += [(where + ".name", name) for where, _u, _s, name in D.specs()]
    rows += [(f"goods.{s}[{i}].{k}", g[k]) for s in SIDES for i, g in enumerate(D.goods[s]) for k in ("name", "say", "miss") if k in g and not (k == "name" and g["kind"] == "unit")]
    rows += [(f"{key}[{i}].name", x["name"]) for key in ("barrier_kinds", "scenery") for i, x in enumerate(d.get(key, []))]
    rows += [(f"pay.names.{s}[{i}]", v) for s in SIDES for i, v in enumerate(d["pay"]["names"][s])]
    rows += [("people.picker.name", D.people["picker"]["name"]), ("people.shop", D.people["shop"]), ("people.needed", D.people["needed"])]
    rows += [("people.shelter.name", D.shelter["name"])] if D.shelter else []
    return rows + [(f"upgrades.{s}[{i}].name", u["name"]) for s in SIDES for i, u in enumerate(d["upgrades"][s])] + [(f"rules.goals[{i}].name", g["name"]) for i, g in enumerate(D.goals) if "name" in g]


ROUGH = re.compile("병신|새끼(?! (?:늑대|곰|양|돼지|오리|고양이|호랑이|거미|용))|빡치|빡쳐|닥쳐|꺼져|뒤져라|뒤질|찐따|틀딱|한남충|김치녀|지랄|씨발|시발|좆|존나|미친놈|미친년|멍청|저능|등신|호구|장애(?!물)|애자|(?<![가-힣])고자(?![가-힣])")


def text_problems(D):
    bad, needed = [], D.needed_words()
    if len(D.d["text"]["colors"]) != D.C + D.T:
        bad.append(("글", "text.colors", f"P1~P{D.C + D.T} 의 색 이름 {D.C + D.T}개가 있어야 합니다."))
    for key in needed:
        if key not in D.words:
            bad.append(("글", f"text.messages.{key}", "켜 둔 규칙에 필요한 글입니다. NOTES.md '글 칸' 을 보고 채우세요."))
    if "{이름}" not in D.d["text"]["price"] or "{값}" not in D.d["text"]["price"]:
        bad.append(("글", "text.price", '상점 물건의 이름 꼴입니다. {이름} 과 {값} 이 있어야 사기 전에 값이 보입니다(예: "{이름} {값}원").'))
    for key in ("goals_citizen", "goals_tagger"):
        lack = [c for c in ("초록", "빨강") if "{%s}" % c not in D.d["text"][key]]
        if lack:
            bad.append(("글", f"text.{key}", f"{', '.join(lack)} 색이 없습니다. 이기는 조건은 초록, 지는 조건은 빨강으로 칠하고 {{기본}} 으로 돌아오세요."))
    for where, text in texts(D):
        key = where.rsplit(".", 1)[-1]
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
        flow = lambda X: [sorted(g["kind"] for g in r) for r in X.goods.values()] + [[(e["kind"]) for e in X.events], X.rules["timeout"], bool(X.shelter), X.C, X.T]
        if flow(D) == flow(E):
            D.notes.append(("짜임", f"상점 구성, 사건의 차례, 인원, 끝맺음이 모두 examples/{name} 과 같습니다. 다른 고민이 생기게 하나쯤 바꿔 보세요."))
    return bad
