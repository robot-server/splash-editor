"""설계를 맵에 들어갈 것으로 옮긴다: 자리, 로케이션, 유닛 값, 변수 칸, 라운드, 이름과 글.

터(field)는 사람마다 하나이거나 모두 하나다. 트리거, 땅, 모의가 모두 이 파일의 lanes(터의 번호)로 되풀이한다.
"""
import collections
import functools
import math

import form
from common import BEACONS, CYCLE, DAMAGE, FLOATS, FOE, FPS, LINES, MINE, SIEGED, SIGNS, SPARE, PSI, SPELLS, SWARM, SYS, TILESETS, RecipeError, by_id, cycles, deep, pace, ticks, unit_facts, unit_table

SPECIAL = ("ore", "gas", "lives", "bomb", "weaken")       # 받는 것 가운데 유닛이 아닌 것. 마나는 "mana 유닛이름표" 로 적는다. bomb 내 길의 적을 없앤다(보스는 남는다), weaken 체력을 이 %로 맞춘다
DROP, DESK, PAD = 5, 3, 3                             # 유닛이 나오는 네모, 토큰이 서는 네모, 비콘에서 밟은 것으로 보는 네모의 크기
COOLDOWN, MAX_RANGE, SEEK_RANGE, DEATHS = 0x656FB8, 0x657470, 0x662DB8, 0x58A364      # EUD 자리: 무기의 간격(1바이트)과 사거리(4바이트), 유닛이 적을 찾는 거리(1바이트), EPD 0 의 주소
PICTURE = .3                                       # 나눠 올리는 그림을 상점의 이만큼으로 줄여 그린다
NEAR = 7.5                                         # 판매가 끝나면 비콘에서 이만큼(지름) 안의 견본을 치운다
FOOD = 10                                          # 버튼 건물 곁에 겹쳐 두는 인구 건물의 수
HEADS = [100, 190, 275, 355, 430, 500, 570]         # 함께 막는 길의 처음 값. 여럿이면 화력이 모이지만 겹치기도 해서 사람 수보다 조금 덜 는다
CROWD = 14                                         # 나오는 곳에 이만큼 서 있으면 더 내주지 않는다. 설 자리가 없으면 값만 빠진다
BORN = {"Terran Comsat Station": "Scanner Sweep", "Terran Nuclear Silo": "Nuclear Missile"}      # 건물이 만들어 내 저절로 사라지는 것
HIDERS = {"Protoss Arbiter", "Danimoth (Arbiter)"}                                               # 저는 보이지만 곁의 유닛을 숨긴다
# 무기가 딸린 유닛에 있는 것: 딸린 유닛, 사거리(칸), 간격(프레임), 한 번에 나가는 수, 안에 든 수
CARRY = {"Protoss Carrier": ("Protoss Interceptor", 8, 37, 4, 4), "Gantrithor (Carrier)": ("Protoss Interceptor", 8, 37, 4, 4),
         "Protoss Reaver": ("Protoss Scarab", 8, 60, 1, 5), "Warbringer (Reaver)": ("Protoss Scarab", 8, 60, 1, 5)}


def outcomes(row):
    """give 나 draw 를 [(칸 수, 받는 것이나 None, 크게 알릴까)] 로."""
    if row.get("draw"):
        return [(x[0], x[1], len(x) > 2 and x[2] == "big") for x in row["draw"]]
    return [(1, row.get("give"), False)]


class Plan:
    def __init__(self, design, folder="."):
        self.folder, self.d = folder, deep(design)
        self.bad, self.filled = form.fill(self.d)
        if self.bad:
            raise RecipeError("설계의 꼴이 틀렸습니다.\n" + "\n".join(f"- {b}" for b in self.bad[:40]))
        self.stats, d = unit_table(), self.d
        # 적과 골격은 8번 한 자리를 함께 쓴다. 잡을 수 있는 산란체가 있는데 "다 잡기" 를 세야 하면 산란체와 적을 갈라야 해서 7번도 쓴다
        count = "clear" in d["win"]["by"] or any(w["next"] == "clear" or isinstance(w["next"], dict) and "left" in w["next"] for w in d["waves"])
        self.computers = [7, 8] if count and any(m["hp"] for m in d["mothers"]) else [8]
        self.most, self.foe = 8 - len(self.computers), f"Player {self.computers[0]}"
        d["players"] = d["players"] or self.most
        self.people, self.humans = d["players"], range(1, d["players"] + 1)
        self.each = d["field"]["share"] == "each"
        self.lanes = list(self.humans) if self.each else [1]
        self.roads, self.win, self.lose, self.text = d["field"]["roads"], d["win"], d["lose"], d["text"]
        self.ring = all(r["loop"] for r in self.roads)
        self.units, self.foes, self.tokens, self.pads, self.waves = d["units"], d["foes"], d["tokens"], d["pads"], d["waves"]
        self.mothers, self.arena, self.merge, self.sell, self.buttons, self.build = d["mothers"], d["arena"], d["merge"], d["sell"], d["buttons"], d["build"]
        self.open, self.fence = d["field"]["open"] == 1, d["field"]["open"] == 2
        self.gift, self.patterns, self.guides, self.skip = d["gift"], d["patterns"], d["guides"], d["options"].get("skip") or {}
        self.race = (lambda r: r if isinstance(r, list) else [r] * self.people)(self.build["race"]) if self.build else ["terran"] * self.people
        self.races = ["terran", "zerg", "protoss"] if "pick" in self.race else list(dict.fromkeys(self.race))      # 이 맵에 나올 수 있는 종족
        self.slots = {SYS: {}, FOE: {}, "me": {}}
        self._names()
        for i, w in enumerate(self.waves):
            for g in w["groups"]:
                g["foes"] = g["foe"] if isinstance(g["foe"], list) else [g["foe"]]
        # 모의와 검사가 함께 보는 "낼 것과 받을 것". 나눠 올리는 그림도 토큰을 한꺼번에 내는 비콘과 같다
        self.offers = self.pads + [{"id": f"pattern {k}", "pay": {self.pay_of(x): sum(x["put"].values())}, "give": x["give"], "draw": x["draw"], "pity": None, "stock": None, "waves": None, "later": None, "own": None, "trade": None, "name": x["name"]} for k, x in enumerate(self.patterns)]

    def pay_of(self, pattern):
        """그림에 올리는 토큰."""
        return next(iter(next(p for p in self.pads if p["id"] in pattern["put"])["pay"]))

    def cost(self, pad, i):
        """i 번(1부터) 라운드의 값."""
        return pad["later"]["pay"] if pad["later"] and i >= pad["later"]["from"] else pad["pay"]

    @functools.cached_property
    def zaps(self):
        """한 번 쓸 때마다 길의 적을 없애는 것 [(이름표, 나타나는 유닛, 없앨 수)]."""
        return [(k, MINE if "Spider Mines" in v["spells"] else SWARM, v["zap"]) for k, v in self.units.items() if v["zap"] and v["spells"]]

    def spells(self):
        """처음부터 쓸 수 있는 기술 {이름: {mana, damage}}."""
        out = {}
        for v in self.units.values():
            for name, x in (v["spells"] or {}).items():
                out[name] = {"mana": x if isinstance(x, (int, float)) else x.get("mana", SPELLS[name][1]), "damage": SPELLS[name][3] if isinstance(x, (int, float)) else x.get("damage", SPELLS[name][3])}
        return out

    def seat_race(self, p, turn=0):
        """모의에서 이 사람이 하는 종족. 대기실에서 고르는 자리는 셋을 차례로 맡기고, 판마다(turn) 돌린다."""
        race = self.race[p - 1]
        return race if race != "pick" else self.__dict__.get("all_race") or self.races[(p - 1 + turn) % 3]

    def unsure(self):
        """모의가 재지 못하는 것의 이름들. 막지는 않고 알려 주기만 한다."""
        out = [self.name(k) for k, v in self.units.items() if v["spells"]]
        out += ["직접 연구하는 기술"] * bool(self.build and self.build["techs"]) + ["벙커와 포탑, 마법 유닛"] * bool(self.build and self.build["extra"])
        out += [self.name(k) for k in self.fighters if self.units[k]["unit"] in unit_facts.DIES]
        out += ["보스 건물"] * bool(self.arena) + ["다음 라운드 부르기"] * bool(self.skip) + ["유닛 선물"] * bool(self.gift) + ["모아서 얻는 마지막 유닛"] * any(p["own"] for p in self.pads)
        return out

    # --- 이름이 맞는지. 여기서 틀리면 뒤를 셈할 수 없어 바로 멈춘다 ---

    def _names(self):
        d, bad = self.d, []
        rows = [(f"units.{k}", v["unit"]) for k, v in self.units.items()] + [(f"foes.{k}", v["unit"]) for k, v in self.foes.items()]
        rows += [(f"tokens.{k}", v["unit"]) for k, v in self.tokens.items()] + ([("runner", d["runner"]["unit"])] if d["runner"] else [])
        rows += [(f"mothers.{m['id']}", m["unit"]) for m in self.mothers] + [(f"arena.bosses[{i}]", b["unit"]) for i, b in enumerate(self.arena.get("bosses", []))]
        for where, unit in rows + [(f"pads.{p['id']}.beacon", p["beacon"]) for p in self.pads] + [(f"pads.{p['id']}.show", p["show"]) for p in self.pads if p["show"] not in (None, "none")]:
            if unit not in self.stats:
                near = [n for n in self.stats if any(w.lower() in n.lower() for w in str(unit).split()[-1:])][:5]
                bad.append(f"{where}: 모르는 유닛 이름 {unit!r}. 비슷한 것: {', '.join(near) or '없음'}")
        same = collections.defaultdict(list)
        for where, unit in rows:
            same[unit].append(where)
        bad += [f"{' 과 '.join(w)} 가 모두 {u} 입니다. 능력치와 이름은 유닛 종류마다 맵에 하나뿐이라 서로 다른 유닛을 써야 합니다" for u, w in same.items() if len(w) > 1]
        if d["map"]["tileset"] not in TILESETS:
            bad.append(f"map.tileset: {', '.join(TILESETS)} 가운데 고르세요")
        ids = {"units": self.units, "foes": self.foes}
        keys = [k for g in (self.units, self.tokens) for k in g]
        bad += [f"이름표 {k} 를 units 와 tokens 에 두 번 적었습니다" for k, n in collections.Counter(keys + list(SPECIAL)).items() if n > 1]
        known = set(keys) | set(SPECIAL) | {f"mana {k}" for k, v in self.units.items() if v["spells"]}
        ids_ = {p["id"] for p in self.pads}
        for i, x in enumerate(self.patterns):
            bad += [f"patterns[{i}].put: pads 에 없는 {k}" for k in x["put"] if k not in ids_]
        for p in self.pads:
            bad += [f"pads.{p['id']}.{w}: units 에 없는 {k}" for w in ("own", "trade") for k in p[w] or {} if k not in self.units]
        for i, x in enumerate(d["income"]["packs"]):
            bad += [f"income.packs[{i}].foes: foes 에 없는 {k}" for k in x.get("foes", {"(빈칸)": 1}) if k not in self.foes]
        for where, names in [(f"units.{k}.spells", v["spells"] or {}) for k, v in self.units.items()] + [("build.techs", self.build.get("techs") or {})]:
            bad += [f"{where}: 모르는 기술 {n}. 쓸 수 있는 것: {', '.join(SPELLS)}" for n in names if n not in SPELLS]
        for where, give in self.gives():
            bad += [f"{where}: 모르는 것 {k}. 받을 수 있는 것: {', '.join(sorted(known))}" for k in give if k not in known]
        for where, g in self.groups():
            bad += [f"{where}.foe: foes 에 없는 {f}" for f in (g["foe"] if isinstance(g["foe"], list) else [g["foe"]]) if f not in ids["foes"]]
        for where, names in ([(f"merge.rules[{i}].needs", r["needs"]) for i, r in enumerate(self.merge.get("rules", []))] + [("sell.prices", self.sell.get("prices", {}))]
                             + [("build.arms", self.build.get("arms", {}))]):
            bad += [f"{where}: units 에 없는 {k}" for k in names if k not in self.units]
        for p in self.pads:
            if len(p["pay"]) != 1 or not set(p["pay"]) <= {"ore", *self.tokens}:
                bad.append(f"pads.{p['id']}.pay: 내는 것은 ore 나 토큰 하나입니다({', '.join(self.tokens) or '토큰이 없습니다'})")
            if p["later"] and (set(p["later"]) != {"from", "pay"} or set(p["later"]["pay"]) != set(p["pay"])):
                bad.append(f"pads.{p['id']}.later: {{\"from\": 라운드, \"pay\": {{...}}}} 꼴이고, 내는 것의 종류는 pay 와 같아야 합니다")
            if p["beacon"] not in BEACONS:
                bad.append(f"pads.{p['id']}.beacon: {', '.join(BEACONS)} 가운데 고르세요")
        if bad:
            raise RecipeError("설계에 적은 이름이 맞지 않습니다.\n" + "\n".join(f"- {b}" for b in bad))

    def gives(self):
        """받는 것이 적힌 모든 곳: [(자리, 묶음)]."""
        d, out = self.d, []
        for p in self.pads:
            out += [(f"pads.{p['id']}", g) for _n, g, _b in outcomes(p) if g] + ([(f"pads.{p['id']}.pity", p["pity"]["give"])] if p["pity"] else [])
        for i, r in enumerate(self.merge.get("rules", [])):
            out += [(f"merge.rules[{i}]", g) for _n, g, _b in outcomes(r) if g]
        out += [(f"sell.prices.{k}", g) for k, g in self.sell.get("prices", {}).items()] + [(f"patterns[{i}]", g) for i, x in enumerate(self.patterns) for _n, g, _b in outcomes(x) if g]
        out += [(f"income.packs[{i}]", x.get("give") or {}) for i, x in enumerate(d["income"]["packs"])]
        out += [("income.start", d["income"]["start"])] + [(f"income.{k}[{i}]", x["give"]) for k in ("kills", "seconds") for i, x in enumerate(d["income"][k])]
        out += [(f"foes.{k}.prize", f["prize"]) for k, f in self.foes.items() if f["prize"]] + [(f"waves[{i}].give", w["give"]) for i, w in enumerate(self.waves) if w["give"]]
        out += [(f"mothers.{m['id']}.prize", m["prize"]) for m in self.mothers if m["prize"]]
        return out + [(f"arena.bosses[{i}].prize", b["prize"]) for i, b in enumerate(self.arena.get("bosses", [])) if b.get("prize")]

    def groups(self):
        return [(f"waves[{i}].groups[{k}]", g) for i, w in enumerate(self.waves) for k, g in enumerate(w["groups"])]

    # --- 자리 ---

    def flip(self, size, how, x, y):
        return (size[0] - x if "h" in how else x), (size[1] - y if "v" in how else y)

    def place(self, lane, x, y):
        """터의 자리 → 맵의 자리."""
        if not self.each:
            return x, y
        s = self.d["field"]["spots"][lane - 1]
        x, y = self.flip(self.d["field"]["size"], s.get("flip", ""), x, y)
        return s["at"][0] + x, s["at"][1] + y

    def hall_place(self, n, x, y):
        s = self.d["hall"]["spots"][n - 1]
        x, y = self.flip(self.d["hall"]["size"], s.get("flip", ""), x, y)
        return s["at"][0] + x, s["at"][1] + y

    @staticmethod
    def _box(put, b):
        (ax, ay), (bx, by) = put(b[0], b[1]), put(b[2], b[3])
        return min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)

    def box(self, lane, b):
        return self._box(functools.partial(self.place, lane), b)

    def hall_box(self, n, b):
        return self._box(functools.partial(self.hall_place, n), b)

    def psi(self, boss):
        """이 보스를 켤 파일런의 자리들. 보스 자리 셋의 사이라 둘이면 모두 닿는다."""
        return ["arena_psi1", "arena_psi2"] if self.stats[boss["unit"]]["flags"] & PSI else []

    def arena_place(self, x, y):
        return self.arena["at"][0] + x, self.arena["at"][1] + y

    @functools.cached_property
    def halls(self):
        """상점마다 쓰는 사람들."""
        return [s.get("people") or list(self.humans) for s in self.d["hall"].get("spots", [])]

    def hall_of(self, p):
        return next((n for n, who in enumerate(self.halls, 1) if p in who), None)

    def lane(self, p):
        """사람이 지키는 터."""
        return p if self.each else 1

    def drop(self, p):
        d = self.d["field"]["drop"]
        if self.each:
            return self.place(p, *d)
        return tuple(d if isinstance(d[0], (int, float)) else d[min(p, len(d)) - 1])

    def desk(self, p):
        """심부름꾼과 토큰이 서는 곳의 가운데. 함께 쓰는 사람 수만큼 상점의 네모를 옆으로 나눈다."""
        n = self.hall_of(p)
        x0, y0, x1, y1 = self.hall_box(n, self.d["hall"]["desk"])
        who = self.halls[n - 1]
        wide, high = x1 - x0, y1 - y0
        cols = max(1, min(len(who), int(wide // DESK)))
        rows, i = math.ceil(len(who) / cols), who.index(p)
        return x0 + wide * (i % cols + .5) / cols, y0 + high * (i // cols + .5) / rows

    def points(self, lane, r):
        return [self.place(lane, *q) for q in self.roads[r]["points"]]

    def corners(self, r):
        return len(self.roads[r]["points"])

    def after(self, r, i):
        """i 번 점 다음에 갈 점. 출구면 None."""
        n = self.corners(r)
        return (i + 1) % n if self.roads[r]["loop"] else i + 1 if i + 1 < n else None

    def exits(self):
        """출구가 있는 길의 번호와 출구인 점. 같은 자리로 모이는 길은 하나로 친다."""
        out = {}
        for r, x in enumerate(self.roads):
            if not x["loop"]:
                out.setdefault(tuple(x["points"][-1]), (r, len(x["points"]) - 1))
        return list(out.values())

    @functools.cached_property
    def doors(self):
        """적이 나오는 곳: [(길, 점)]. 번호는 1부터다."""
        return [(r, i) for r, x in enumerate(self.roads) for i in x["doors"]]

    def doors_of(self, g):
        """무리가 나오는 문들. 산란체면 빈 목록."""
        door = g["door"]
        if isinstance(door, str) and door != "all":
            return []
        pick = range(1, len(self.doors) + 1) if door == "all" else door if isinstance(door, list) else [door]
        return [self.doors[k - 1] for k in pick]

    def mother_of(self, g):
        return next((k for k, m in enumerate(self.mothers) if m["id"] == g["door"]), None)

    def strips(self, lane, r):
        """토막마다 모퉁이 사이를 덮는 네모들 [(네모, 갈 점)]. 멈춘 적과 산란체가 낳은 적에게 다시 갈 곳을 일러 준다.

        다른 길과 엇갈리는 자리는 뺀다. 거기서 일러 주면 지나가던 적이 모두 한쪽 길로 몰린다."""
        out = self._strips(lane, r)
        for c in self.crossings(lane) if len(self.roads) > 1 else ():
            cut = []
            for (x0, y0, x1, y1), to in out:
                if x1 <= c[0] or c[2] <= x0 or y1 <= c[1] or c[3] <= y0:
                    cut.append(((x0, y0, x1, y1), to))
                elif x1 - x0 >= y1 - y0:
                    cut += [(b, to) for b in ((x0, y0, c[0], y1), (c[2], y0, x1, y1)) if b[2] - b[0] > 1]
                else:
                    cut += [(b, to) for b in ((x0, y0, x1, c[1]), (x0, c[3], x1, y1)) if b[3] - b[1] > 1]
            out = cut
        return out

    @functools.lru_cache(None)
    def crossings(self, lane):
        """두 길이 엇갈리는 네모들. 두 길이 같은 점으로 만나는 곳은 엇갈림이 아니다."""
        out = []
        for a in range(len(self.roads)):
            for b in range(a + 1, len(self.roads)):
                same = set(self.points(lane, a)) & set(self.points(lane, b))
                for p, _t in self._strips(lane, a):
                    for q, _u in self._strips(lane, b):
                        c = max(p[0], q[0]), max(p[1], q[1]), min(p[2], q[2]), min(p[3], q[3])
                        if c[2] - c[0] > .5 and c[3] - c[1] > .5 and not any(c[0] <= x <= c[2] and c[1] <= y <= c[3] for x, y in same):
                            out.append(c)
        return out

    def _strips(self, lane, r):
        pts, half = self.points(lane, r), self.roads[r]["width"] / 2
        out = []
        for i in range(len(pts)):
            to = self.after(r, i)
            if to is None:
                continue
            (ax, ay), (bx, by) = pts[i], pts[to]
            n = 1 if ax == bx or ay == by else max(1, math.ceil(math.dist(pts[i], pts[to]) / (half * 3)))
            for k in range(n):
                x0, y0, x1, y1 = (a + (b - a) * u / n for u in (k, k + 1) for a, b in ((ax, bx), (ay, by)))
                out.append(((min(x0, x1) - half, min(y0, y1) - half, max(x0, x1) + half, max(y0, y1) + half), to))
        return out

    @functools.cached_property
    def pairs(self):
        """[(상점 번호, 비콘)]."""
        return [(n, p) for n in range(1, len(self.halls) + 1) for p in self.pads]

    def locations(self):
        """이름 → 네모(타일). 여기 있는 것이 로케이션의 전부다."""
        w, h = self.d["map"]["size"]
        around = lambda at, size: (at[0] - size / 2, at[1] - size / 2, at[0] + size / 2, at[1] + size / 2)
        out = {}
        for n in self.lanes:
            if self.each:
                out[f"L{n} zone"] = self.box(n, [0, 0, *self.d["field"]["size"]])
            for r, x in enumerate(self.roads):
                out.update({f"L{n} r{r} c{i}": around(at, x["width"]) for i, at in enumerate(self.points(n, r))})
                out.update({f"L{n} r{r} s{i}": b for i, (b, _to) in enumerate(self.strips(n, r))})
            for key, at in (("mix", self.merge.get("at")), ("sell", self.sell.get("at")), ("hold", self.buttons.get("hold")), ("send", self.arena.get("send")), ("give", self.gift.get("send"))):
                if at:
                    out[f"L{n} {key}"] = around(self.place(n, *at), PAD)
        for p in self.humans:
            out[f"P{p} drop"] = around(self.drop(p), DROP)
            if self.d["annex"]:
                out[f"P{p} annex"] = tuple(self.d["annex"][p - 1])
            if self.halls:
                out[f"P{p} desk"] = around(self.desk(p), DESK)
            for k, (unit, at) in enumerate(self.lifting(p)):
                out[f"P{p} lift{k}"] = around(at, 1)
        for n, p in self.pairs:
            out[f"H{n} {p['id']}"] = around(self.hall_place(n, *p["at"]), PAD)
            out[f"H{n} ~{p['id']}"] = around(self.hall_place(n, *p["at"]), NEAR)
        for n in range(1, len(self.halls) + 1):
            out.update({f"H{n} mode{i}": around(self.hall_place(n, *m["at"]), PAD) for i, m in enumerate(self.d["modes"], 1)})
            out.update({f"H{n} guide{i}": around(self.hall_place(n, *x["at"]), PAD) for i, x in enumerate(self.guides, 1)})
            if self.skip:
                out[f"H{n} skip"] = around(self.hall_place(n, *self.skip["at"]), PAD)
            if self.d["options"].get("send"):
                out.update({f"H{n} send{q}": around(self.hall_place(n, *at), PAD) for q, at in zip(self.humans, self.d["options"]["send"]["at"])})
        out.update({f"cross{k}": b for k, b in enumerate(self.crossings(1) if self.mothers else [])})
        for k, m in enumerate(self.mothers):
            out[f"nest{k}"] = around(self.points(1, m["road"] - 1)[m["from"] - 1], max(4, m["crush"]))
        if self.arena:
            out.update({f"arena_boss{k}": around(self.arena_place(self.arena["boss"][0] + x, self.arena["boss"][1]), 7) for k, x in ((2, -12), (3, 12))})
            if any(self.psi(b) for b in self.arena["bosses"]):
                out.update({at: around(self.arena_place(self.arena["boss"][0] + x, self.arena["boss"][1]), 3) for at, x in (("arena_psi1", -6), ("arena_psi2", 6))})
            out.update(arena_boss=around(self.arena_place(*self.arena["boss"]), 7), arena_in=around(self.arena_place(*self.arena["enter"]), DROP), arena_out=around(self.arena_place(*self.arena["exit"]), PAD))
            if self.tricks():
                (x, y), (a, b) = self.arena["at"], self.arena["size"]
                out.update({"arena_all": (x, y, x + a, y + b), **{f"arena_far{i}": around((x + (5 if i % 2 else a - 5), y + (5 if i > 1 else b - 5)), 4) for i in range(4)}})
        if self.gift:
            (x, y) = self.gift["at"]
            out["gift_in"] = around((x + self.gift["enter"][0], y + self.gift["enter"][1]), DROP)
            out.update({f"gift{q}": around((x + a, y + b), PAD) for q, (a, b) in zip(self.humans, self.gift["pads"])})
        out = {k: (max(0, b[0]), max(0, b[1]), min(w, b[2]), min(h, b[3])) for k, b in out.items()}
        if len(out) > 245:
            raise RecipeError(f"로케이션이 {len(out)}개 필요해 게임의 한도(255)에 가깝습니다. 비스듬한 길을 줄이거나, 꺾이는 점이나 사람 수를 줄이세요")
        return out

    @property
    def riders(self):
        """적과 같은 자리를 쓰는 산란체의 수. 적을 셀 때 그만큼 더해진다."""
        return len(self.mothers) if len(self.computers) == 1 else 0

    # --- 인원 보정: 사람 수에 따라 적의 수만 바꾼다 ---

    @functools.cached_property
    def heads(self):
        """혼자, 둘, ... 일 때 나오는 적의 %. 저마다 자기 길이면 있는 사람의 길에만 나오는 것이 보정이라 안 적으면 None 이다."""
        given = self.d["options"].get("headcount")
        table = given.get("count") if isinstance(given, dict) else None
        if self.each and not table:
            return None
        table = list(table or HEADS[:self.people])
        return [table[-1]] * self.people if self.fixed else table

    @property
    def fixed(self):
        """보정을 껐나. 그러면 몇 명이든 가득 찬 수가 나온다."""
        given = self.d["options"].get("headcount")
        return given == "off" or isinstance(given, dict) and bool(given.get("off"))

    def scaled(self, n, people):
        """적과 함께 느는 수(쌓임 한도, 잡을 수)."""
        return n and max(1, round(n * self.heads[people - 1] / 100)) if self.heads else n

    def downs(self, people):
        """잡을 수 있는 산란체를 몇 번 떨어뜨려야 하나. 체력은 그대로 두고 수를 늘린다."""
        return max(1, round(self.heads[people - 1] / 150)) if self.heads else 1

    def bosses_at(self, people):
        """함께 부수는 보스 건물이 한 번에 몇 채 나오나."""
        return 3 if self.fixed else min(3, 1 + (people - 1) // 2)

    def told(self, people):
        """사람 수에 따라 달라지는 글의 값."""
        return {"people": people, "limit": self.scaled(self.lose["pile"], people) or 0, "kills": self.scaled(self.win["kills"], people) or 0, "downs": self.downs(people)} if self.heads else {}

    def pictures(self, n):
        """n 번 상점에 작게 그려 두는 그림 [(x, y, 토큰 수)]."""
        spot = {p["id"]: p["at"] for p in self.pads}
        return [(*self.hall_place(n, x["picture"][0] + spot[k][0] * PICTURE, x["picture"][1] + spot[k][1] * PICTURE), many) for x in self.patterns if x["picture"] for k, many in x["put"].items()]

    def tricks(self):
        """보스의 방해 [(보스 번호, 방해)]."""
        return [(k, t) for k, b in enumerate(self.arena.get("bosses", [])) for t in b.get("tricks") or []]

    def posts(self, lane, role):
        """미리 서 있는 포탑의 자리."""
        return [self.place(lane, *q) for q in self.units[role]["posts"] or []]

    # --- 변수 칸 ---

    @functools.cached_property
    def spare(self):
        """변수로 쓸 죽음 수의 유닛. 이 맵에 나오는 것은 죽을 때 수가 바뀌니 뺀다."""
        seen = {v["unit"] for g in (self.units, self.foes, self.tokens) for v in g.values()} | {x["unit"] for x in self.pressed().values()}
        seen |= {m["unit"] for m in self.mothers} | {b.get("unit") for b in self.arena.get("bosses", [])} | {p["show"] for p in self.pads}
        made = set(self.build.get("extra") or {}) | ({self.d["runner"]["unit"]} if self.d["runner"] else set())
        seen |= made | {BORN[n] for n in made if n in BORN}
        return [u for u in SPARE if u not in seen]

    @functools.cached_property
    def hidden(self):
        """늘 숨어 있거나 곁을 숨겨 주는 적들. 있으면 사람들이 적의 시야를 받아 그대로 보고 쏜다."""
        rows = [self.foes[f] for f in {f for _w, g in self.groups() for f in g["foes"]}] + list(self.mothers) + list(self.arena.get("bosses", []))
        return sorted({x["name"] for x in rows if x["unit"] in HIDERS or self.stats[x["unit"]]["permanent_cloak"]})

    def slot(self, owner, key):
        """(칸의 주인, 유닛). 컴퓨터가 둘이면 8번 칸이 다 찼을 때 7번 칸을 쓴다."""
        who, spare = owner, self.spare
        if owner == SYS and len(self.computers) > 1 and key not in self.slots[SYS] and (key in self.slots[FOE] or len(self.slots[SYS]) >= len(spare)):
            who = FOE
        book = self.slots[who]
        if key not in book:
            if len(book) >= len(spare):
                raise RecipeError("트리거의 변수로 쓸 칸이 모자랍니다. 비콘, 산란체, 무리의 수를 줄이세요")
            book[key] = spare[len(book)]
        return who, book[key]

    # --- 유닛 ---

    def stat(self, role):
        return self.stats[(self.units.get(role) or self.foes.get(role) or self.tokens.get(role))["unit"]]

    def flies(self, foe):
        return self.stats[self.foes[foe]["unit"]]["flyer"]

    @functools.cached_property
    def sky(self):
        return any(self.flies(f) for _w, g in self.groups() for f in g["foes"])

    @property
    def fighters(self):
        return [k for k, v in self.units.items() if v["power"]]

    def weapon(self, role, air=False):
        """{weapon, damage, range(픽셀), cooldown, hits, type, line, splash}. 못 치면 None. 포탑에 무기가 달린 유닛은 포탑을 본다."""
        key = role, air
        if key in self.__dict__.setdefault("_guns", {}):
            return self._guns[key]
        row, side = self.units[role], "air" if air else "ground"
        s = self.stats[row["unit"]]
        carry = CARRY.get(row["unit"])
        if carry:
            s = self.stats[carry[0]]
        elif s["ground_weapon"] >= 130 and s["air_weapon"] >= 130 and s["subunit1"] != 228:
            s = by_id()[s["subunit1"]]
        out, power, made = None, row["power"], self.build and role in self.build["arms"]
        if s[f"{side}_weapon"] < 130 and power:
            cooldown, hits, kind = (carry[2], carry[3], s[f"{side}_dmg_type"]) if carry else (s["ground_cooldown"] or 22, max(1, s[f"{side}_hits"]), s[f"{side}_dmg_type"])
            if air and row["air"] and s["air_weapon"] != s["ground_weapon"]:
                power = row["air"]
            eud = row["eud"] or {}
            mean = sum(DAMAGE.get(kind, (1, 1, 1))) / 3
            # power 는 초당 피해의 평균이다. 유닛을 바꿔도 화력이 그대로이게 간격과 타수에서 한 발의 피해를 거꾸로 셈한다
            damage = max(1, round(power * cooldown / FPS / hits / mean))
            reach = eud["range"] * 32 if eud.get("range") else carry[1] * 32 if carry else s[f"{side}_range"]
            if made:                                  # 뽑는 유닛은 사거리 업그레이드가 처음부터 돼 있다
                import base
                reach = base.ARMS[row["unit"]][3 if air else 2] * 32 if row["unit"] in base.ARMS else reach
            splash = (s["splash_medium"] + s["splash_outer"]) / 2 if not air or s["air_weapon"] == s["ground_weapon"] else 0
            out = {"weapon": s[f"{side}_weapon"], "damage": damage, "range": reach,
                   "cooldown": eud.get("cooldown") or cooldown, "hits": hits, "type": kind, "line": None if row["posts"] else s[f"{side}_dmg_upgrade"], "splash": splash}
        self._guns[key] = out
        return out

    def guns(self, role):
        return list({g["weapon"]: g for g in (self.weapon(role), self.weapon(role, True)) if g}.values())

    @functools.cached_property
    def lines(self):
        """강화하는 건물 → {ore, step, percent, levels, numbers, needs}. 가진 유닛의 무기에서 저절로 정해진다."""
        up, out = self.d["upgrade"], {}
        for role in self.fighters if up else ():
            for g in self.guns(role):
                if g["line"] in LINES:
                    house, more = LINES[g["line"]]
                    row = out.setdefault(house, {**{k: up[k] for k in ("ore", "step", "percent", "levels", "start")}, **up["lines"].get(house, {}), "numbers": set(), "needs": more})
                    row["numbers"].add(g["line"])
        return out

    def bonus(self, gun):
        """강화 한 단계에 느는 한 발의 피해."""
        row = next((x for x in self.lines.values() if gun["line"] in x["numbers"]), None)
        return max(1, round(gun["damage"] * row["percent"] / 100)) if row else 0

    def houses(self, p=None):
        """사람마다 놓는 강화 건물과 요구 건물의 차례. 프로토스 건물에는 파일런이 먼저 온다."""
        if self.build:                                # 기지를 짓는 맵에서는 사람이 직접 짓는다
            return []
        out = list(self.lines) + [x["needs"] for x in self.lines.values() if x["levels"] > 1]
        out = list(dict.fromkeys(out))
        return ["Protoss Pylon"] * any(h.startswith("Protoss") for h in out) + out

    def yard(self, p):
        """강화 건물의 자리 [(유닛, (x, y))]. 네모 안에 왼쪽 위부터 줄지어 놓는다."""
        houses = self.houses()
        if not houses:
            return []
        yard = self.d["field"]["yard"]
        if not yard:
            raise RecipeError(f"field.yard: 강화 건물 {len(houses)}채({', '.join(houses)})를 놓을 네모가 없습니다")
        b = self.box(p, yard) if self.each else yard[p - 1] if isinstance(yard[0], (list, tuple)) else yard
        x, y, line, out = math.ceil(b[0]), math.ceil(b[1]), 0, []
        for h in houses:
            w, t = self.stats[h]["place_w"], self.stats[h]["place_h"]
            if x + w > b[2]:
                x, y, line = math.ceil(b[0]), y + line, 0
            if x + w > b[2] or y + t > b[3]:
                raise RecipeError(f"field.yard: {h} 를 놓을 자리가 없습니다. 건물은 {len(houses)}채({', '.join(houses)})입니다. 네모를 넓히거나 강화 계열을 줄이세요")
            out.append((h, (x + w / 2, y + t / 2)))
            x, line = x + w, max(line, t)
        return out

    def pressed(self):
        """버튼으로 하는 일 → {unit, name}."""
        return {k: self.buttons[k] for k in ("mix", "sell", "gift", "arena") if self.buttons.get(k)} if self.buttons else {}

    def props(self, p):
        """사람마다 놓는 건물 모두 [(유닛, (x, y))]: 강화 건물과 버튼 건물. 기지를 짓는 맵의 본건물은 base 가 놓는다."""
        if self.d["annex"]:
            return self.row(p)
        out = self.yard(p)
        if self.buttons:
            at = lambda q: self.place(self.lane(p), *q)
            food = "Protoss Pylon" if self.buttons["house"]["unit"].startswith("Protoss") else "Terran Supply Depot"
            out += [(food, at(self.buttons["food"]))] * 3 + [(self.buttons["house"]["unit"], at(self.buttons["house"]["at"]))]
            out += [(u, at(q)) for u, q in (self.buttons["needs"] or {}).items()]
        return out

    def row(self, p):
        """떨어진 건물 땅에 한 줄로 놓는다. 프로토스 건물은 둘마다 사이에 파일런을 끼워 모두 힘을 받게 한다."""
        want = [h for h in self.houses() if h != "Protoss Pylon"]
        if self.buttons:
            want += [self.buttons["house"]["unit"], *(self.buttons["needs"] or [])]
        want = list(dict.fromkeys(want))
        toss = [h for h in want if h.startswith("Protoss")]
        lots = [[h] for r in ("Terran", "Zerg") for h in want if h.startswith(r)]
        lots += [[*toss[i:i + 1], "Protoss Pylon", *toss[i + 1:i + 2]] for i in range(0, len(toss), 2)]
        b, size = self.d["annex"][p - 1], lambda u: (self.stats[u]["place_w"], self.stats[u]["place_h"])
        left, right, x, y, out = math.ceil(b[0]) + 1, b[2] - 1, math.ceil(b[0]) + 1, math.ceil(b[1]) + 1, []
        for lot in lots:
            if x > left and x + sum(size(u)[0] for u in lot) > right:
                x, y = left, y + 3
            for u in lot:
                w, h = size(u)
                out.append((u, (x + w / 2, y + 3 - h / 2)))
                x += w
            if x > right or y + 3 > b[3] - 1 + .01:
                raise RecipeError(f"annex[{p - 1}]: 건물 {len(want)}채가 다 안 들어갑니다. 한 줄이면 가로 {sum(size(u)[0] for v in lots for u in v) + 2}칸, 세로 5칸이 듭니다. 네모를 넓히거나 강화 계열을 줄이세요")
        if self.buttons:                                   # 버튼 유닛도 인구를 먹는다. 싸우는 유닛이 많아도 눌리게 인구 건물을 겹쳐 둔다
            kind = "Protoss Pylon" if toss and self.buttons["house"]["unit"] in toss else "Terran Supply Depot"
            at = next((q for u, q in out if u == kind), out[0][1])
            out += [(kind, at)] * FOOD
        return out

    def dark(self, p):
        """파일런의 힘이 안 닿는 프로토스 건물."""
        rows = self.props(p)
        on = [q for u, q in rows if u == "Protoss Pylon"]
        return [u for u, (x, y) in rows if u.startswith("Protoss") and u != "Protoss Pylon" and not any(abs(x - a) < 7 and abs(y - b) < 3 for a, b in on)]

    def lifting(self, p):
        """떠오를 수 있는 건물과 제자리. 벗어나면 데려온다."""
        return list({u: (u, at) for u, at in self.props(p) if u in FLOATS}.values())

    # --- 라운드 ---

    def clock(self, i):
        """i 번(0부터) 라운드의 화면 시계 숫자."""
        return ticks(self.waves[i]["seconds"] + (self.win["last"] if i == len(self.waves) - 1 else 0))

    @staticmethod
    def face(n):
        """화면 시계에 보이는 꼴."""
        return f"{n // 60}:{n % 60:02d}"

    def pulses(self, i, g, percent=100):
        """무리가 몇 번에 나눠 나오나. 끝없이 나오면 라운드의 길이에서 셈한다."""
        if g["count"]:
            return max(1, math.ceil(g["count"] * percent / 100 / g["burst"]))
        long = self.waves[i]["seconds"] + (self.win["last"] if i == len(self.waves) - 1 and not {"clear", "boss"} & set(self.win["by"]) else 0)      # 치우는 판이 아니면 끝까지 나온다
        return max(1, int((long - g["start"]) / g["gap"]) + 1)

    def pace(self, g):
        """실제로 나오는 간격(초). room 마리 이하일 때 나오니 문에는 room + 1 마리까지 함께 있다. 문을 벗어나는 시간 동안 그만큼이 나온다."""
        if not g["room"]:
            return g["gap"]
        r, _c = (self.doors_of(g) or self.doors[:1])[0]
        slow = min(pace(self.foes[f]["unit"]) for f in g["foes"])
        return max(cycles(g["gap"]) * CYCLE, (self.roads[r]["width"] / 2 + .5) * 32 / slow / FPS * g["burst"] / (g["room"] + 1))

    def born(self, i, g, percent=100):
        """이 무리의 모든 수(터 하나)."""
        n = self.pulses(i, g, percent)
        if g["room"]:                                      # 문이 비는 만큼만 나온다
            n = min(n, int((self.clock(i) * .672 - g["start"]) / self.pace(g)) + 1)
        return n * g["burst"] * max(1, len(self.doors_of(g)))

    def crowd(self):
        """터 하나에 함께 있을 수 있는 적의 수. 쌓이면 지는 맵이면 한도이고, 출구로 가는 길이면 길을 다 걷는 동안 나오는 만큼이다."""
        if self.lose["pile"]:
            return (self.scaled(self.lose["pile"], self.people) if self.heads else self.lose["pile"]) + 12
        most = 0
        for i, w in enumerate(self.waves):
            n = 0
            for g in w["groups"]:
                r = (self.doors_of(g) or self.doors[:1])[0][0]
                pts = self.roads[r]["points"]
                slow = min(pace(self.foes[f]["unit"]) for f in g["foes"])
                walk = sum(math.dist(a, b) for a, b in zip(pts, pts[1:])) * 32 / slow / FPS
                n += min(self.born(i, g), (math.ceil(walk / self.pace(g)) + 1) * g["burst"] * max(1, len(self.doors_of(g))))
            most = max(most, n)
        return round(most * 1.15 * max(self.heads or [100]) / 100)

    @functools.cached_property
    def levels(self):
        """고를 난이도. 없으면 하나."""
        return self.d["modes"] or [{"name": "", "level": self.d["target"]["level"], "hp": 100, "count": 100, "pay": 100}]

    @functools.cached_property
    def presets(self):
        """쓰는 체력 비율의 목록. 번호는 1부터."""
        return sorted({self.percent(g, m) for _w, g in self.groups() for m in self.levels}, reverse=True)

    @staticmethod
    def percent(g, m):
        return max(1, min(100, round(g["hp"] * m["hp"] / 100)))

    def boss_groups(self):
        """보스가 낀 무리 [(라운드, 무리 번호, 무리, 이름표)]."""
        return [(i, k, g, f) for i, w in enumerate(self.waves) for k, g in enumerate(w["groups"]) for f in g["foes"] if self.foes[f]["boss"]]

    def minutes(self):
        return sum(self.clock(i) for i in range(len(self.waves))) * 672 / 60000

    def income_marks(self):
        """저마다 잡은 수로 받는 것: {잡은 수: [받는 것, ...]}."""
        most = max(m["count"] for m in self.levels)       # 나올 수 있는 가장 많은 수까지 준다. 어림한 수에서 끊으면 잘 잡는 사람이 도중에 못 받는다
        total = sum(self.pulses(i, g, most) * g["burst"] * max(1, len(self.doors_of(g))) for i, w in enumerate(self.waves) for g in w["groups"])
        total = math.ceil(total * max(self.heads or [100]) / 100)
        out = collections.defaultdict(list)
        for x in self.d["income"]["kills"]:
            for n in range(x["every"], min(x.get("upto") or total, total) + 1, x["every"]):
                if n >= x.get("from", 0):
                    out[n].append(x["give"])
        if len(out) > 700:
            raise RecipeError(f"income.kills: 받는 때가 {len(out)}번이라 트리거가 너무 많습니다. every 를 {math.ceil(total / 600)} 이상으로 하고 주는 것을 그만큼 늘리세요")
        return dict(sorted(out.items()))

    # --- 글 ---

    def name(self, key):
        row = self.units.get(key) or self.tokens.get(key) or self.foes.get(key)
        return row["name"] if row else key

    def say(self, key, **more):
        return form.say(self.text[key], {**self.common, **more}) if isinstance(self.text[key], str) else [form.say(x, {**self.common, **more}) for x in self.text[key]]

    @functools.cached_property
    def common(self):
        """어느 글에서나 쓸 수 있는 값."""
        d = self.d
        out = {k: v["name"] for g in (self.units, self.tokens, self.foes) for k, v in g.items()}
        out |= {m["id"]: m["name"] for m in self.mothers} | {p["id"]: p["name"] for p in self.pads}
        out |= {f"{p['id']}_price": self.price(p["pay"]) for p in self.pads} if "ore" in self.text else {}
        out |= {"waves": len(self.waves), "players": self.people, "limit": self.lose["pile"] or 0, "lives": self.lose["lives"] or 0, "kills": self.win["kills"] or 0, "downs": 1,
                "minutes": round(self.minutes()), "runner": d["runner"].get("name", "")}
        if d["upgrade"]:
            out |= {"upgrade": d["upgrade"]["ore"], "step": d["upgrade"]["step"], "levels": d["upgrade"]["levels"], "percent": d["upgrade"]["percent"]}
        for i, x in enumerate(d["income"]["kills"], 1):
            out[f"every{i}"] = x["every"]
        return out

    def price(self, pay):
        (k, n), = pay.items()
        if not n:
            return form.say(self.text["free"], {})
        return form.say(self.text["ore"], {"n": n}) if k == "ore" else form.say(self.text["token"], {"n": n, "name": self.name(k)})

    def tag(self, pad):
        """비콘의 값. 도중에 바뀌면 그것까지."""
        return self.price(pad["pay"]) + (form.say(self.text["later"], {"n": pad["later"]["from"], "price": self.price(pad["later"]["pay"])}) if pad["later"] else "") + self.hours(pad)

    def hours(self, pad):
        """언제부터, 언제까지 파는지."""
        lo, hi = pad["waves"] or (1, len(self.waves))
        return (form.say(self.text["since"], {"n": lo}) if lo > 1 else "") + (form.say(self.text["till"], {"n": hi}) if hi < len(self.waves) else "")

    def what(self, give, spare=""):
        """받는 것을 글로."""
        out = []
        for k, n in (give or {}).items():
            if k == "ore":
                out.append(form.say(self.text.get("ore") or "${n}", {"n": n}))
            elif k in ("lives", "gas"):
                out.append(form.say(self.text["life" if k == "lives" else "gas"], {"n": n}))
            elif k not in SPECIAL and not k.startswith("mana "):
                out.append(form.say(self.text["item"], {"name": self.name(k), "n": n}))
        return self.text["join"].join(out) or spare

    def cast(self, i):
        """라운드의 적을 글로."""
        names = dict.fromkeys(self.name(f) for g in self.waves[i]["groups"] for f in g["foes"])
        return self.text["join"].join(names)

    def flags(self):
        """이 설계에서 나올 글의 갈래."""
        d, out, rows = self.d, set(), [x for p in self.offers for x in outcomes(p)] + [x for r in self.merge.get("rules", []) for x in outcomes(r)]
        put = lambda k, ok: out.add(k) if ok else None
        put("ore", any("ore" in g for _w, g in self.gives()) or any("ore" in p["pay"] for p in self.pads)); put("pads", self.pads); put("tokens", self.tokens); put("stock", any(p["stock"] for p in self.pads)); put("blank", any(not g for _n, g, _b in rows))
        put("big", any(b for *_x, b in rows)); put("pity", any(p["pity"] for p in self.pads)); put("merge", self.merge); put("merge_pad", self.merge.get("at"))
        put("sell_pad", self.sell.get("at")); put("sell", self.sell); put("recipe", any(not r["hidden"] for r in self.merge.get("rules", [])))
        put("rest", any(not w["groups"] for w in self.waves)); put("given", any(w["give"] for w in self.waves)); put("idle", d["income"]["idle"])
        put("pile", self.lose["pile"]); put("grace", self.lose["pile"] and self.lose["grace"]); put("lives", self.lose["lives"])
        put("give_lives", any("lives" in g for _w, g in self.gives())); put("give_gas", any("gas" in g for _w, g in self.gives()))
        bosses = self.boss_groups()
        put("boss", bosses or self.arena); put("gone", any(g["must"] not in (None, "lose") for *_x, g, _f in bosses) or any(b.get("fail", "lose") != "lose" for b in self.arena.get("bosses", [])))
        pads, last = self.pads, len(self.waves)
        put("later", any(p["later"] for p in pads)); put("free", any(not n for p in pads for n in p["pay"].values())); put("own", any(p["own"] for p in pads)); put("trade", any(p["trade"] for p in pads))
        put("early", any(p["waves"] and p["waves"][0] > 1 for p in pads)); put("closing", any(p["waves"] and p["waves"][1] < last for p in pads)); put("stock", any(p["waves"] and p["waves"][1] < last for p in pads) or any(self.units[k]["posts"] for p in pads for _n, g, _b in outcomes(p) for k in g or {} if k in self.units))
        put("fewer", self.heads and not self.fixed); put("guide", self.guides); put("skip", self.skip); put("packs", d["income"]["packs"]); put("tolls", d["income"]["tolls"]); put("zap", self.zaps); put("until", any(v["until"] for v in self.units.values())); put("gift", self.gift)
        for _k, t in self.tricks():
            out.add(t["do"])
        put("give_gas", any("gas" in x for x in d["income"]["tolls"])); put("ore", d["income"]["tolls"])
        put("keep", d["upgrade"] and d["upgrade"]["keep"]); put("modes", d["modes"]); put("send", d["options"].get("send")); put("mother_dead", any(m["hp"] for m in self.mothers))
        put("late", "time" not in self.win["by"])
        return out

    HOUSE = {"Terran Engineering Bay": "엔지니어링 베이", "Terran Armory": "아머리", "Zerg Evolution Chamber": "에볼루션 챔버", "Zerg Spire": "스파이어",
             "Protoss Forge": "포지", "Protoss Cybernetics Core": "사이버네틱스 코어"}

    def house_name(self, unit):
        return self.HOUSE.get(unit, unit)

    @functools.cached_property
    def mode_beacon(self):
        """난이도를 고르는 비콘의 종류. 고른 뒤 그 종류만 치우므로 다른 비콘과 달라야 한다."""
        used = {p["beacon"] for p in self.pads} | set(self.field_beacons().values())
        left = [b for b in BEACONS if b not in used]
        if not left:
            raise RecipeError("modes: 난이도를 고르는 비콘에 쓸 종류가 남지 않았습니다. pads[].beacon 의 종류를 줄이세요")
        return left[0]

    def field_beacons(self):
        """터의 비콘이 쓰는 종류."""
        used = {p["beacon"] for p in self.pads}
        free = [b for b in reversed(BEACONS) if b not in used] + list(reversed(BEACONS))
        want = [k for k, ok in (("mix", self.merge.get("at")), ("sell", self.sell.get("at")), ("hold", self.buttons), ("arena", self.arena), ("gift", self.gift), ("guide", self.guides), ("skip", self.skip)) if ok]
        return dict(zip(want, free))

    def memory(self):
        """units[].eud 가 바꾸는 자리 [(EPD, 값, 마스크)]: 무기의 공격 간격과 사거리, 유닛이 적을 찾는 거리.

        찾는 거리는 게임이 열릴 때 사거리에서 한 번 셈해 두므로 사거리를 바꾸면 함께 적는다. 골리앗은 몸이 찾고 포탑이 쏘므로 둘 다 적는다."""
        out = []
        for k in self.fighters:
            eud, s = self.units[k]["eud"], self.stat(k)
            if not eud:
                continue
            cells = []
            for g in self.guns(k):
                cells += [(COOLDOWN + g["weapon"], g["cooldown"], 0xFF)] * bool(eud.get("cooldown")) + [(MAX_RANGE + g["weapon"] * 4, g["range"], 0xFFFFFFFF)] * bool(eud.get("range"))
            if eud.get("range"):
                cells += [(SEEK_RANGE + i, eud["range"], 0xFF) for i in {s["id"], s["subunit1"]} - {228}]
            for address, value, mask in cells:
                shift = address % 4 * 8
                out.append(((address - DEATHS) // 4, value << shift, f"0x{mask << shift:X}"))
        return out

    def sample(self, p):
        """비콘 곁에 세울 견본 유닛. 없으면 None."""
        if p["show"]:
            return None if p["show"] == "none" else p["show"]
        got = [k for _n, g, _b in outcomes(p) for k in g or {} if k in self.units]
        return self.units[got[0]]["unit"] if len(set(got)) == 1 else None

    def signs(self):
        """비콘마다 값을 적을 물건: {비콘 이름표: (유닛, 값)}. 같은 값을 적은 이름이 종류마다 하나라 비콘마다 다른 것을 쓴다."""
        rows = [(p["id"], next(iter(p["pay"].values()))) for p in self.pads] + ([("send", self.d["options"]["send"]["ore"])] if self.d["options"].get("send") else [])
        used = {u["unit"] for u in (*self.units.values(), *self.foes.values(), *self.tokens.values())} | {self.sample(p) for p in self.pads}
        pool = [s for s in SIGNS if s not in used and not (self.build and s.startswith("Mineral Field"))]
        if len(rows) > len(pool):
            raise RecipeError(f"pads: 값을 적어 둘 물건이 {len(pool)}가지라 비콘은 {len(pool)}개까지입니다. 지금 {len(rows)}개")
        return {k: (s, n) for (k, n), s in zip(rows, pool)}
