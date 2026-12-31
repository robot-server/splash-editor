"""설계 파일을 읽어 놀 수 있는지 본다. 못 노는 것은 거절하고(bad), 취향은 알려 주기만 한다(look)."""
import copy
import json
import math
import os
import re

import kit
import land

TEAM, SWARM, MOTHERS = "Player 8", ["Player 8", "Player 6", "Player 5"], "Player 7"
PARTICLES = {"를": ("을", "를"), "가": ("이", "가"), "는": ("은", "는"), "로": ("으로", "로"), "와": ("과", "와")}
PARTICLES.update({pair[0]: pair for pair in list(PARTICLES.values()) if len(pair[0]) == 1})      # ${이름이} 로 적어도 된다
SLOTS = 5                             # 한 단계에서 저마다 박자를 갖는 줄의 수
SKILLS = {"아주 쉬움": (0, .2), "쉬움": (.1, .38), "보통": (.25, .62), "어려움": (.5, .85), "아주 어려움": (.72, 1.0)}
BENDS = {"similar": "예시와 닮은 맵", "steal": "말없이 돈을 빼앗는 맵", "still": "길에 선 유닛이 하나도 안 부서지는 맵"}
NEED = object()


class RecipeError(Exception):
    pass


def once(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise RecipeError(f"설계에 '{key}' 를 두 번 적었습니다. 유닛 능력치는 종류마다 하나뿐이라 마지막 값만 남습니다. 하나만 적으세요.")
        out[key] = value
    return out


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f, object_pairs_hook=once)
    except json.JSONDecodeError as e:
        raise RecipeError(f"{os.path.basename(path)} 의 {e.lineno}번째 줄 {e.colno}번째 글자 근처 문법이 틀렸습니다.") from None


# 칸마다 (꼴, 빼면 쓰는 값). NEED 면 꼭 적고, None 이면 안 쓰는 것이다. 꼴: (작은 수, 큰 수) 정수, (.., .., "실수"), 글, [고를 것], point
TEXT, POINT, ANY = "글", "[x, y]", "무엇이든"
FORM = {
    "": {"concept": (TEXT, NEED), "worries": (ANY, NEED), "difficulty": (ANY, NEED), "headcount": (ANY, None), "land": (ANY, NEED), "mothers": (ANY, NEED), "mouths": (ANY, None),
         "foes": (ANY, NEED), "stages": (ANY, NEED), "clock": (["stage", "survive", "lose", "none"], "stage"), "win": (ANY, NEED), "lose": (ANY, NEED), "income": (ANY, NEED),
         "start": (ANY, NEED), "works": (ANY, NEED), "upgrades": (ANY, None), "arms": (ANY, NEED), "text": (ANY, NEED), "sounds": (ANY, None), "bend": (ANY, None)},
    "difficulty": {"skill": (ANY, NEED), "people": ((1, 6), NEED), "minutes": (ANY, NEED)},
    "headcount": {"lay": (ANY, None), "goal": (ANY, None), "limit": (ANY, None)},
    "land": {"size": (ANY, NEED), "tileset": (list(land.TILESETS), NEED), "how": (["isom", "rect", "mix"], NEED), "palette": (ANY, NEED), "seed": ((0, 99999), 1), "dress": ((0, 300), 60),
             "reveal": (ANY, {"what": "road", "seconds": 13}), "roads": (ANY, NEED), "bases": (ANY, NEED), "mines": (ANY, None), "features": (ANY, NEED)},
    "land.palette": {k: (TEXT, None if k in ("block", "hill") else NEED) for k in ("floor", "road", "field", "yard", "block", "hill")},
    "land.reveal": {"what": (["road", "none"], NEED), "seconds": ((5, 120), 13)},
    "roads[]": {"width": ((4, 14), NEED), "corners": (ANY, NEED)},
    "bases[]": {"at": (POINT, NEED), "open": (list(land.SIDES), NEED), "race": (list(kit.RACES), None), "mines": (ANY, None)},
    "mines": {"patches": ((1, 20), NEED), "gas": ((0, 2), NEED), "shape": (list(land.SHAPES), "말굽"), "spots": (ANY, None), "ore": ((500, 60000), 50000)},
    "features[]": {"kind": (list(land.KINDS), NEED), "line": (ANY, None), "width": ((1, 200), None), "box": (ANY, None)},
    "mothers[]": {"id": (TEXT, NEED), "unit": (list(kit.QUEENS), NEED), "label": (TEXT, NEED), "road": ((0, 2), 0), "from": ((0, 40), 0), "way": (["앞", "뒤"], "앞"), "crush": (ANY, None),
                  "buildings": ([True, False], False), "hp": ((1, 9999), None), "armor": ((0, 100), 0), "stops": (ANY, None), "prize": (ANY, None), "gone": (TEXT, None), "sound": (TEXT, None)},
    "stops": {"go": ((3, 600), NEED), "rest": ((3, 120), NEED)},
    "money": {"ore": ((-20000, 20000), 0), "gas": ((-20000, 20000), 0)},
    "mouths[]": {"id": (TEXT, NEED), "at": (POINT, NEED)},
    "foes[]": {"label": (TEXT, NEED), "hp": ((1, 9999), NEED), "armor": ((0, 100), 0)},
    "stages[]": {"start": (ANY, None), "lay": (ANY, NEED), "say": (TEXT, NEED), "sound": (TEXT, None)},
    "start_when": {"kills": ((1, 60000), None), "seconds": ((3, 3600), None), "left": ((0, 1500), None)},
    "lay[]": {"unit": (ANY, NEED), "count": ((1, 40), NEED), "every": ((1, 400), NEED), "at": (TEXT, None), "burst": (ANY, None), "only": (["stopped"], None)},
    "burst": {"on": ((2, 300), NEED), "off": ((2, 600), NEED)},
    "win": {"kills": ((20, 60000), None), "survive": ((60, 7200), None), "mothers": ([True], None), "need": (["any", "all"], None)},
    "lose": {"limit": ((20, 1500), NEED), "seconds": ((60, 7200), None)},
    "income": {"purse": (ANY, []), "bounty": (ANY, None), "wage": (ANY, None)},
    "purse[]": {"kills": ((1, 5000), NEED), "ore": ((-20000, 20000), 0), "gas": ((-20000, 20000), 0), "say": (TEXT, NEED), "warning": (TEXT, None), "warn": ((1, 200), 10), "sound": (TEXT, None)},
    "bounty": {"every": ((1, 1000), NEED), "ore": ((0, 5000), 0), "gas": ((0, 5000), 0)},
    "wage": {"every": ((3, 600), NEED), "ore": ((0, 5000), 0), "gas": ((0, 5000), 0)},
    "start": {"ore": ((0, 50000), NEED), "gas": ((0, 50000), 0)},
    "works": {"price": ((0, 5, "실수"), NEED), "seconds": ((1, 120), NEED), "unit_seconds": ((1, 120), NEED), "worker": ((0, 1000), NEED), "supply": ((0, 1000), NEED), "hatchery": ((0, 2000), None), "prices": (ANY, {})},
    "upgrades": {"levels": ((1, 255), NEED), "ore": ((0, 20000), NEED), "gas": ((0, 20000), NEED), "more": ((0, 5000), NEED), "seconds": ((1, 300), NEED), "lines": (ANY, {})},
    "arm": {"minerals": ((0, 20000), NEED), "gas": ((0, 20000), NEED), "damage": (ANY, None), "air": (ANY, None), "siege": (ANY, None), "name": (TEXT, None)},
    "text": {"title": (TEXT, NEED), "description": (TEXT, NEED), "forces": (ANY, NEED), "briefing": (ANY, NEED), "objectives": (TEXT, NEED), "start": (TEXT, NEED), "tips": (ANY, []), "alarms": (ANY, NEED),
             "progress": (ANY, None), "victory": (TEXT, NEED), "defeat": (TEXT, NEED), "board": (TEXT, NEED)},
    "tips[]": {"at": ((1, 7200), NEED), "say": (TEXT, NEED), "sound": (TEXT, None)},
    "alarms[]": {"at": ((.05, .99, "실수"), NEED), "say": (TEXT, NEED), "rest": ((3, 300), 18), "sound": (TEXT, None)},
    "progress": {"every": ((5, 60000), None), "at": (ANY, None), "say": (TEXT, NEED)},
    "sounds": {"start": (TEXT, None), "victory": (TEXT, None), "defeat": (TEXT, None)},
}


class Plan:
    """설계 하나. 어긋난 칸은 한꺼번에 모아 알린다."""

    def __init__(self, stats, design, extra=()):
        self.stats, self.ids = stats, {s["name"]: int(i) for i, s in stats.items()}
        self.design = d = copy.deepcopy(design)
        self.extra, self.bad, self.look, self.filled, self._arms = list(extra), [], [], [], {}
        d.pop("_설명", None)
        self.shape()
        self.stop()
        self.stages, self.mothers, self.bend = d["stages"], d["mothers"], d["bend"] or {}
        self.races, self.seats = [r for r in kit.RACES if r in d["arms"]], len(d["land"]["bases"])
        self.people = d["difficulty"]["people"]
        self.land = land.Land(d["land"])
        self.rings = self.land.rings
        self.mouths = [(m["id"], tuple(m["at"]), min(range(len(self.rings)), key=lambda r: self.rings[r].far(*m["at"]))) for m in d["mouths"] or []]
        self.flying = all(n in self.ids and self.stat(n)["flyer"] for n in d["foes"])       # 모두 날아다니면 길은 하늘길이다
        self.rules()
        self.stop()
        import balance
        self.foes = {n: balance.Foe(self, n, f["hp"], f["armor"], kit.FOES[n]) for n, f in d["foes"].items()}

    def stop(self):
        if self.bad:
            raise RecipeError("설계를 고쳐야 합니다.\n- " + "\n- ".join(dict.fromkeys(self.bad)))

    def stat(self, name):
        return self.stats[str(self.ids[name])]

    def arm(self, race, name):
        import balance
        if (race, name) not in self._arms:
            self._arms[race, name] = balance.Arm(self, race, name)
        return self._arms[race, name]

    # --- 꼴 ---

    def take(self, where, row, form):
        """칸의 이름과 꼴을 본다. 빼도 되는 칸은 채우고, 채운 것을 적어 둔다."""
        if not isinstance(row, dict):
            self.bad.append(f"{where or '설계'}: 중괄호로 묶은 칸들이어야 합니다")
            return False
        ok, form, at = True, FORM[form], f"{where}." if where else ""
        for key in sorted(set(row) - set(form)):
            self.bad.append(f"{at}{key}: 모르는 칸입니다. 쓸 수 있는 것: {', '.join(form)}")
            ok = False
        for key, (kind, default) in form.items():
            if key not in row:
                if default is NEED:
                    self.bad.append(f"{at}{key}: 빠졌습니다" + (f"({', '.join(map(str, kind))} 가운데 하나)" if isinstance(kind, list) else f"({kind[0]}~{kind[1]})" if isinstance(kind, tuple) else ""))
                    ok = False
                else:
                    row[key] = copy.deepcopy(default)
                    if default not in (None, False, [], {}, 0):
                        self.filled.append(f"{at}{key} = {json.dumps(default, ensure_ascii=False)}")
                continue
            v, why = row[key], None
            if v is None and default is not NEED:
                continue
            if isinstance(kind, tuple):
                number = isinstance(v, (int, float)) and not isinstance(v, bool)
                if not number or not kind[0] <= v <= kind[1] or len(kind) == 2 and v != int(v):
                    why = f"{kind[0]}~{kind[1]} 사이의 {'수' if len(kind) == 3 else '정수'}를 적습니다"
            elif isinstance(kind, list):
                why = None if v in kind else f"{', '.join(map(str, kind))} 가운데 하나입니다"
            elif kind == TEXT:
                why = None if isinstance(v, str) and v.strip() else "글을 적습니다"
            elif kind == POINT:
                why = None if point(v) else "[x, y] 입니다"
            if why:
                self.bad.append(f"{at}{key}: {why}. 지금 {json.dumps(v, ensure_ascii=False)[:60]}")
                ok = ok and isinstance(kind, tuple) and isinstance(v, (int, float))       # 폭만 벗어난 수면 나머지도 마저 본다
        return ok

    def rows(self, where, rows, form, low=0, high=99):
        if not isinstance(rows, list) or not low <= len(rows) <= high:
            self.bad.append(f"{where}: {low}~{high}개의 목록입니다")
            return False
        return all([self.take(f"{where}[{i}]", r, form) for i, r in enumerate(rows)])

    def pair(self, where, value, low=0, high=1e9):
        if not (point(value) and low <= value[0] <= value[1] <= high):
            self.bad.append(f"{where}: [작은 값, 큰 값] 입니다({low}~{high})")

    def shape(self):
        d, bad = self.design, self.bad
        if not self.take("", d, ""):
            return
        g, t, inc = d["land"], d["text"], d["income"]
        parts = [("difficulty",) * 2, ("land",) * 2, ("win",) * 2, ("lose",) * 2, ("income",) * 2, ("start",) * 2, ("works",) * 2, ("text",) * 2]
        parts += [(k, k) for k in ("headcount", "upgrades", "sounds") if d[k] is not None]
        if not all([self.take(k, d[k], f) for k, f in parts]):
            return
        ok = [self.take("land.palette", g["palette"], "land.palette"), self.take("land.reveal", g["reveal"], "land.reveal"), self.rows("land.roads", g["roads"], "roads[]", 1, 3),
              self.rows("land.bases", g["bases"], "bases[]", 1, 6), self.rows("land.features", g["features"], "features[]"), self.rows("mothers", d["mothers"], "mothers[]", 0, 3),
              self.rows("mouths", d["mouths"] or [], "mouths[]", 0, 8), self.rows("stages", d["stages"], "stages[]", 1, 20), self.rows("income.purse", inc["purse"], "purse[]"),
              self.rows("text.tips", t["tips"], "tips[]"), self.rows("text.alarms", t["alarms"], "alarms[]", 1, 5)]
        ok += [self.take(f"foes.{n}", f, "foes[]") for n, f in d["foes"].items()]
        ok += [self.take(f"income.{k}", inc[k], k) for k in ("bounty", "wage") if inc[k] is not None]
        if t["progress"] is not None:
            ok.append(self.take("text.progress", t["progress"], "progress"))
        for where, m in [("land.mines", g["mines"])] + [(f"land.bases[{i}].mines", b.get("mines")) for i, b in enumerate(g["bases"])]:
            if m is not None:
                ok.append(self.take(where, m, "mines"))
        if not all(ok):
            return
        for i, m in enumerate(d["mothers"]):
            ok += [self.take(f"mothers[{i}].{k}", m[k], f) for k, f in (("stops", "stops"), ("prize", "money")) if m[k] is not None]
            if m["crush"] is not None and not (point(m["crush"]) and all(1 <= v <= 40 for v in m["crush"])):
                bad.append(f"mothers[{i}].crush: 밟아 부수는 칸의 [가로, 세로] 타일입니다. 안 부수면 null")
        for i, s in enumerate(d["stages"]):
            if i == 0 and s["start"] is not None or i and s["start"] is None:
                bad.append(f"stages[{i}].start: 첫 단계는 안 적고, 다음부터는 kills(팀이 잡은 수), seconds(앞 단계가 시작되고 지난 초), left(남은 적이 이만큼 아래) 가운데 하나를 적습니다")
            elif i:
                ok.append(self.take(f"stages[{i}].start", s["start"], "start_when"))
                if sum(v is not None for v in s["start"].values()) != 1:
                    bad.append(f"stages[{i}].start: kills, seconds, left 가운데 꼭 하나만 적습니다")
            ok.append(self.rows(f"stages[{i}].lay", s["lay"], "lay[]", 0, SLOTS))
            if ok[-1]:
                ok += [self.take(f"stages[{i}].lay[{j}].burst", x["burst"], "burst") for j, x in enumerate(s["lay"]) if x["burst"] is not None]
        for race, rows in d["arms"].items():
            if race not in kit.RACES or not isinstance(rows, dict) or not rows:
                bad.append(f"arms.{race}: terran, zerg, protoss 가운데 여는 종족만 적고, 그 안에 유닛을 적습니다")
                continue
            for name, a in rows.items():
                where, k = f"arms.{race}.{name}", kit.ARMS.get(name, {})
                if k.get("race") != race:
                    bad.append(f"{where}: {kit.RACE_KO[race]} 유닛 표에 없습니다. 쓸 수 있는 것: {', '.join(n for n, x in kit.ARMS.items() if x['race'] == race)}")
                    continue
                if not self.take(where, a, "arm"):
                    continue
                for key in ("damage", "air", "siege"):
                    if a[key] is not None and not (point(a[key]) and 1 <= a[key][0] <= 9999 and 0 <= a[key][1] <= 2000):
                        bad.append(f"{where}.{key}: [한 대 피해, 업그레이드마다 느는 피해] 입니다")
                if (a["damage"] is None) != ("spell" in k):
                    bad.append(f"{where}.damage: " + ("마법 유닛은 적지 않습니다" if "spell" in k else "빠졌습니다"))
                if (a["siege"] is not None) != ("Tank" in name):
                    bad.append(f"{where}.siege: 시즈 탱크에만, 꼭 적습니다")
                if a["air"] is not None and self.guns(name)[0] == self.guns(name)[1]:
                    bad.append(f"{where}.air: 땅과 하늘을 같은 무기로 때려 따로 못 줍니다")
                if k.get("base") and k["base"] not in rows:
                    bad.append(f"{where}: {k['base']} 에서 바뀌는 유닛이라 그것도 적어야 합니다")
                two = k.get("from_two")
                if two in rows and (rows[two]["minerals"], rows[two]["gas"]) != (a["minerals"], a["gas"]):
                    bad.append(f"{where}: 값은 {two} 한 기 값입니다. 두 곳에 같게 적으세요")
        point_ok = all(isinstance(r["corners"], list) and all(map(point, r["corners"])) for r in g["roads"])
        if not point_ok:
            bad.append("land.roads[].corners: [x, y] 의 목록입니다")
        for i, f in enumerate(g["features"]):
            line = isinstance(f["line"], list) and f["line"] and all(map(point, f["line"])) and f["width"]
            box = isinstance(f["box"], list) and len(f["box"]) == 4
            if bool(line) == bool(box) or f["kind"] == "벽" and not box:
                bad.append(f"land.features[{i}]: 꺾은선 line 과 width, 또는 네모 box [x, y, 너비, 높이] 가운데 하나로 적습니다(벽은 box)")
        if len(g["size"]) != 2 or any(n not in land.SIZES for n in g["size"]):
            bad.append(f"land.size: {land.SIZES} 가운데 두 수입니다")
        if not isinstance(d["worries"], list) or not 2 <= len(d["worries"]) <= 5:
            bad.append("worries: 플레이어가 계속 할 고민 2~5개입니다")
        if len(t["forces"]) != 3 or not t["briefing"]:
            bad.append("text.forces 는 이름 셋(사람, 떼, 산란하는 것), text.briefing 은 문장 목록입니다")
        k = d["difficulty"]
        if k["skill"] not in SKILLS if isinstance(k["skill"], str) else not (point(k["skill"]) and 0 <= k["skill"][0] < k["skill"][1] <= 1):
            bad.append(f"difficulty.skill: {', '.join(SKILLS)} 가운데 하나이거나 [낮게, 높게](0 처음 하는 사람, 1 아주 잘하는 사람)입니다")
        self.pair("difficulty.minutes", k["minutes"], 1, 120)
        for key, form in (d["bend"] or {}).items():
            if key not in BENDS or not isinstance(form, str) or not form.strip():
                bad.append(f"bend.{key}: 풀 수 있는 것은 {', '.join(f'{a}({b})' for a, b in BENDS.items())} 이고, 사용자가 한 말을 까닭으로 적습니다")
        for key, rows in (d["headcount"] or {}).items():
            if rows is not None and not (isinstance(rows, list) and len(rows) == len(g["bases"]) and all(isinstance(v, (int, float)) and .05 <= v <= 10 for v in rows)):
                bad.append(f"headcount.{key}: 1명일 때부터 {len(g['bases'])}명일 때까지 곱할 수를 차례로 적습니다")
        for key, line in ((d["upgrades"] or {}).get("lines") or {}).items():
            if key not in map(str, kit.UPGRADES) or not isinstance(line, dict) or set(line) - {"levels", "ore", "gas", "more", "seconds"}:
                bad.append(f"upgrades.lines.{key}: 업그레이드 번호({', '.join(map(str, kit.UPGRADES))})마다 levels ore gas more seconds 가운데 다르게 할 것만 적습니다")
        for key, v in d["works"]["prices"].items():
            if key not in kit.AFTER or not point(v) or min(v) < 0:
                bad.append(f"works.prices.{key}: 건물 이름마다 [미네랄, 가스] 입니다")

    # --- 셈 ---

    def guns(self, name):
        """(땅 무기, 하늘 무기) 번호."""
        s = self.stats[str(kit.ARMS.get(name, {}).get("gun", self.ids[name]))]
        if s["subunit1"] != 228:
            s = self.stats[str(s["subunit1"])]
        return s["ground_weapon"], s["air_weapon"]

    def units_of(self, lay):
        return [lay["unit"]] if isinstance(lay["unit"], str) else lay["unit"]

    def rate(self, stage, air=None):
        """1초에 나오는 (마리, 체력). 몰려 나오는 것과 멈췄을 때만 나오는 것은 평균한다."""
        n = hp = 0
        for lay in stage["lay"]:
            share = lay["burst"]["on"] / (lay["burst"]["on"] + lay["burst"]["off"]) if lay["burst"] else 1
            stops = next((m["stops"] for m in self.mothers if m["id"] == lay["at"]), None)
            share *= stops["rest"] / (stops["go"] + stops["rest"]) if lay["only"] and stops else 1
            kinds = self.units_of(lay)
            for u in kinds:
                if air is None or self.stat(u)["flyer"] == air:
                    each = share * lay["count"] / (lay["every"] * kit.CYCLE) / len(kinds)
                    n, hp = n + each, hp + each * self.design["foes"][u]["hp"]
        return n, hp

    def need(self, stage):
        """지금과 다음 단계에서 나올 땅·하늘 적의 체력."""
        return tuple(sum(self.rate(s, air)[1] for s in self.stages[stage:stage + 2]) for air in (False, True))

    def crowd(self):
        """한 사람이 가장 많이 둘 수 있는 유닛 수(종족마다). 인구 200 과 안에 든 유닛, 건물까지 센다."""
        out = {}
        for race, rows in self.design["arms"].items():
            most = max([200 * (1 + kit.ARMS[n].get("kids", 0)) / (self.stat(n)["supply"] / 2) for n in rows if not kit.ARMS[n].get("still")] or [200])
            still = kit.STILLS * any(kit.ARMS[n].get("still") for n in rows)
            out[race] = round(max(200, most) + 25 + kit.HOUSES + still + (36 if race == "zerg" else 0))
        return out

    def unit_sum(self):
        """맵의 유닛이 가장 많을 때: (적 한도, 우리 편, 나머지, 합)."""
        mines = sum(len(o) + len(w) for o, w in self.land.mines())
        rest = mines + len(self.mothers) + kit.SLACK + max(sum(x["count"] for x in s["lay"]) for s in self.stages)
        limit = round(self.design["lose"]["limit"] * max((self.design["headcount"] or {}).get("limit") or [1]))
        ours = max(self.crowd().values()) * self.seats
        return limit, ours, rest, limit + ours + rest

    def money(self):
        """돈이 오가는 때마다 글에 쓸 이름: p1.kills, p1.ore, p1.gas …"""
        return {f"p{i}.{k}": abs(r[k]) for i, r in enumerate(self.design["income"]["purse"], 1) for k in ("kills", "ore", "gas")}

    # --- 놀이가 되는가 ---

    def rules(self):
        d, bad, look = self.design, self.bad, self.look
        g, foes = d["land"], d["foes"]
        for i, ring in enumerate(self.rings):
            bad += [f"land.roads[{i}]{x}" for x in ring.faults(self.land.width, self.land.height)]
        if len(self.rings) + self.seats > 7:
            bad.append(f"land: 길 {len(self.rings)}개와 자리 {self.seats}개는 플레이어 칸이 모자랍니다. 둘을 더해 7 아래로 하세요(길마다 컴퓨터 하나를 씁니다)")
        if self.people > self.seats:
            bad.append(f"difficulty.people: 자리는 {self.seats}개인데 {self.people}명에 맞춘다고 적었습니다")
        # 종족: 셋이면 대기실에서 고르고, 아니면 자리마다 정한다
        fixed = [b["race"] for b in g["bases"]]
        for i, r in enumerate(fixed):
            if r and r not in self.races:
                bad.append(f"land.bases[{i}].race: arms 에 {r} 이 없습니다")
        if len(self.races) == 1:
            for b in g["bases"]:
                b["race"] = self.races[0]
        elif any(fixed) and not all(fixed) or len(self.races) == 2 and not all(fixed):
            bad.append("land.bases[].race: 두 종족만 열거나 자리마다 종족을 정하려면 모든 자리에 적습니다. 대기실에서 고르게 하려면 arms 에 세 종족을 다 적고 race 는 모두 뺍니다")
        # 나오는 곳
        names = [m["id"] for m in self.mothers] + [m[0] for m in self.mouths]
        if not names or len(set(names)) < len(names):
            bad.append("mothers, mouths: 나오는 곳이 하나는 있어야 하고 id 가 서로 달라야 합니다")
        if len({m["unit"] for m in self.mothers}) < len(self.mothers):
            bad.append("mothers[].unit: 서로 다른 유닛을 고르세요. 트리거가 유닛 종류로 따라다닙니다")
        for i, m in enumerate(self.mothers):
            if m["road"] >= len(self.rings) or m["from"] >= len(self.rings[m["road"]].corners):
                bad.append(f"mothers[{i}]: road 는 0~{len(self.rings) - 1}, from 은 그 길의 꺾이는 점 번호입니다")
                continue
            step, width = kit.QUEENS[m["unit"]] * 31 / 32, self.rings[m["road"]].width
            if m["crush"] and min(m["crush"]) < step:
                bad.append(f"mothers[{i}].crush: 한 바퀴마다 {step:.1f}타일씩 가므로 그보다 작으면 건너뛰는 자리가 생깁니다")
            if m["crush"] and max(m["crush"]) > width + 1:
                look.append(f"{m['label']} 의 밟는 칸이 길({width})보다 넓습니다. 길가에 선 유닛도 부서지니 글로 알리세요")
            if m["crush"] and min(m["crush"]) < width - 3:
                look.append(f"{m['label']} 의 밟는 칸이 길({width})보다 많이 좁습니다. 길 가장자리에 서면 안 부서집니다")
            if m["hp"] and not m["gone"]:
                bad.append(f"mothers[{i}].gone: 잡을 수 있는 것이면 잡았을 때 띄울 글을 적습니다")
            lap = self.rings[m["road"]].lap / step * kit.CYCLE
            if not 40 <= lap <= 240:
                look.append(f"{m['label']} 이 한 바퀴 도는 데 {lap:.0f}초입니다")
        for i, (name, at, r) in enumerate(self.mouths):
            if self.rings[r].far(*at) > self.rings[r].width / 2 - 1:
                bad.append(f"mouths[{i}].at: 길 위의 점이어야 합니다. 가장 가까운 길은 {r}번입니다")
        # 유닛 종류가 겹치지 않는다. 능력치와 이름이 종류마다 하나뿐이다
        ours = set(kit.WORKER.values()) | set(kit.SUPPLY.values()) | {n for rows in d["arms"].values() for n in rows}
        ours |= {kit.ARMS[n]["from_two"] for n in ours if "from_two" in kit.ARMS.get(n, {})}
        for n in list(foes) + [m["unit"] for m in self.mothers]:
            if n in ours:
                bad.append(f"{n}: 플레이어가 뽑는 유닛이기도 합니다. 능력치와 이름은 종류마다 하나뿐이니 다른 유닛을 고르세요")
        for n in foes:
            if n not in kit.FOES:
                bad.append(f"foes: {n} 은 적으로 못 씁니다. NOTES.md 의 '적' 표에서 고르세요")
            if n in [m["unit"] for m in self.mothers]:
                bad.append(f"foes.{n}: mothers 와 같은 유닛입니다")
        used = set()
        for i, s in enumerate(self.stages):
            for j, x in enumerate(s["lay"]):
                where, kinds = f"stages[{i}].lay[{j}]", self.units_of(x)
                if len(kinds) not in (1, 2, 4) or any(u not in foes for u in kinds):
                    bad.append(f"{where}.unit: foes 에 적은 이름 하나, 또는 그때그때 랜덤으로 나올 이름 2개나 4개의 목록입니다")
                    continue
                used |= set(kinds)
                if x["at"] is None and len(names) == 1:
                    x["at"] = names[0]
                if x["at"] not in names:
                    bad.append(f"{where}.at: 나오는 곳이 여럿이면 어디인지 적습니다: {', '.join(names)}")
                    continue
                m = next((m for m in self.mothers if m["id"] == x["at"]), None)
                if x["only"] and not (m and m["stops"]):
                    bad.append(f"{where}.only: 멈출 때만 나오게 하려면 {x['at']} 에 stops 를 적습니다")
                if m and m["crush"] and any(u in kit.FOES and abs(kit.FOES[u] - kit.QUEENS[m["unit"]]) < .4 for u in kinds) and not m["stops"] and m["way"] == "앞":
                    look.append(f"{where}: {foes[kinds[0]]['label']} 과 {m['label']} 의 빠르기가 거의 같아 늘 붙어 다닙니다. 길 위에 서는 유닛은 때릴 틈이 적습니다")
                if not m and x["count"] / x["every"] > 12:
                    look.append(f"{where}: 가만히 있는 한 자리에서 한 바퀴에 {x['count'] / x['every']:.0f}마리씩 나오면 자리가 모자라 덜 나올 수 있습니다")
        bad += [f"foes.{n}: 어느 단계에서도 안 나옵니다" for n in foes if n not in used]
        if bad:
            return
        self.endings(names)
        self.taste()
        # 엔진 한도
        *_x, total = self.unit_sum()
        if total > kit.CAP:
            bad.append(f"lose.limit: 부대가 다 찬 판에서 맵의 유닛이 {total}개가 되어 게임 한도 {kit.CAP}을 넘습니다. {d['lose']['limit'] - (total - kit.CAP)} 아래로 내리거나, 자리를 줄이거나, "
                       "인구에 견줘 수가 많은 유닛(저글링, 리버)을 빼세요")
        area = sum(r.lap * r.width for r in self.rings)
        if d["lose"]["limit"] * 2.2 > area:
            bad.append(f"land.roads: 길 넓이가 {area:.0f}칸인데 한도가 {d['lose']['limit']}마리입니다. 한 마리에 2.2칸은 있어야 막히지 않고 돕니다")
        kinds = {self.stat(n)["flyer"] for n in foes} | {self.stat(m["unit"])["flyer"] for m in self.mothers if m["hp"]}
        for race, rows in d["arms"].items():
            for air in kinds:
                if not any(kit.ARMS[n].get("reach", (0, 0))[air] for n in rows):
                    bad.append(f"arms.{race}: {'하늘' if air else '땅'}을 때리는 유닛이 하나도 없습니다")
        for i, (b, side) in enumerate(self.land.bases):
            dist, _run, q = min((r.nearest(b) for r in self.rings), key=lambda x: x[0])
            ring = min(self.rings, key=lambda r: r.nearest(b)[0])
            gap = dist - ring.width / 2
            if gap < 5:
                bad.append(f"land.bases[{i}]: 본건물이 길가에서 {gap:.0f}타일입니다. 5타일은 떼야 일꾼과 건물이 섭니다")
            elif gap > 24:
                look.append(f"land.bases[{i}]: 본건물에서 길가까지 {gap:.0f}타일입니다. 병력이 오래 걸어갑니다")
            if (q[0] - b[0]) * side[0] + (q[1] - b[1]) * side[1] <= 0:
                look.append(f"land.bases[{i}].open: 가장 가까운 길이 그쪽이 아닙니다. 미네랄이 길 쪽에 설 수 있습니다")
        if self.seats > 1:
            runs = [min(r.nearest(b)[0] - r.width / 2 for r in self.rings) for b, _s in self.land.bases]
            if max(runs) - min(runs) > 6:
                look.append(f"land.bases: 길가까지의 거리가 자리마다 다릅니다({[round(x) for x in runs]}). 일부러 그런 것이 아니면 맞추세요")
        self.tokens()
        self.colors()

    def endings(self, names):
        """이기는 길과 지는 길이 정말 나는가."""
        d, bad = self.design, self.bad
        w, killable = d["win"], [m for m in self.mothers if m["hp"]]
        ways = [k for k in ("kills", "survive", "mothers") if w[k]]
        if not ways:
            bad.append("win: kills(팀이 잡은 수), survive(버틴 초), mothers(true, 산란하는 것을 모두 잡기) 가운데 하나는 적습니다")
        if len(ways) > 1 and not w["need"]:
            bad.append('win.need: 이기는 길이 여럿이면 "any"(하나만 되면) 인지 "all"(모두 돼야) 인지 적습니다')
        if w["mothers"] and len(killable) < len(self.mothers) or w["mothers"] and not self.mothers:
            bad.append("win.mothers: 산란하는 것을 모두 잡아 이기려면 mothers 모두에 hp 를 적습니다")
        if self.mothers and len(killable) == len(self.mothers) and not self.mouths and "kills" in ways and ("mothers" not in ways or w["need"] == "all"):
            bad.append("win.kills: 산란하는 것을 다 잡으면 적이 더 안 나와 정한 수를 못 채울 수 있습니다. win.mothers 를 함께 적고 need 를 any 로 하거나, 하나는 못 잡게(hp 를 빼고) 하거나, mouths 를 두세요")
        if d["lose"]["seconds"] and w["survive"] and d["lose"]["seconds"] <= w["survive"]:
            bad.append("lose.seconds: 버텨서 이기는 때보다 먼저 집니다")
        for i, s in enumerate(self.stages[1:], 1):
            if s["start"]["kills"] and w["kills"] and s["start"]["kills"] >= w["kills"] and w["need"] != "all":
                bad.append(f"stages[{i}].start.kills: 이기는 수({w['kills']})보다 크거나 같아 이 단계가 안 나옵니다")
            before = self.stages[i - 1]
            if s["start"]["kills"] and before["start"] and (before["start"]["kills"] or 0) >= s["start"]["kills"]:
                bad.append(f"stages[{i}].start.kills: 앞 단계보다 커야 합니다")
            if s["start"]["left"] is not None and not before["lay"]:
                self.look.append(f"stages[{i}].start.left: 앞 단계에 나오는 것이 없어 남은 것만 치우면 바로 넘어옵니다")
        if not self.stages[-1]["lay"]:
            bad.append("stages: 마지막 단계에 나오는 것이 없으면 끝이 안 날 수 있습니다. 쉬는 단계는 사이에 두세요")
        if all(not s["lay"] for s in self.stages[:2]) and len(self.stages) > 1:
            self.look.append("stages: 처음 두 단계에 적이 없습니다")

    def taste(self):
        """못 노는 것은 아니지만 알고 정해야 하는 것."""
        d, look = self.design, self.look
        rates = [self.rate(s) for s in self.stages]
        hp = [r[1] for r in rates if r[0]]
        if len(hp) > 1 and hp[-1] < max(hp) * .8:
            look.append("stages: 가장 센 때가 마지막이 아닙니다. 끝에서 긴장이 풀릴 수 있습니다")
        if len(hp) > 2 and max(hp) < hp[0] * 2:
            look.append("stages: 처음과 끝의 세기가 두 배도 차이 나지 않습니다. 부대가 커질수록 쉬워집니다")
        for i, r in enumerate(rates[:1]):
            if r[1] and self.rate(self.stages[i], True)[1]:
                look.append("stages[0]: 처음부터 나는 적이 나옵니다. 대공을 바로 갖출 수 있는지 보세요")
        if not any(self.stat(n)["flyer"] for n in d["foes"]):
            look.append("foes: 나는 적이 없습니다. 땅만 때리는 유닛 하나로 끝까지 갈 수 있습니다")
        if len(d["foes"]) < 3:
            look.append("foes: 적이 세 가지가 안 됩니다. 부대를 바꿀 일이 적습니다")
        if d["lose"]["limit"] < 100:
            look.append(f"lose.limit: {d['lose']['limit']}마리는 떼로 안 보일 수 있습니다")
        if d["win"]["kills"] and d["win"]["kills"] < 3 * d["lose"]["limit"]:
            look.append("win.kills: 한도의 세 배가 안 됩니다. 쌓이고 줄어드는 고비가 적습니다")
        for race, rows in d["arms"].items():
            k = [kit.ARMS[n] for n in rows]
            if not any(a.get("area") for a in k):
                look.append(f"arms.{race}: 뭉친 적을 한꺼번에 때리는 유닛이 없습니다")
            if any(m["crush"] for m in self.mothers) and not any(a.get("road") for a in k):
                look.append(f"arms.{race}: 길 위에 서는 유닛이 없어 산란하는 것을 피할 일이 없습니다")
            spells = [n for n in rows if "spell" in kit.ARMS[n]]
            if spells:
                look.append(f"arms.{race}: {', '.join(spells)} 의 마법은 모의에 안 셉니다. 셈보다 쉬워집니다")
        if any(k for k in (d["headcount"] or {}).values()):
            look.append("headcount: 사람 수에 따라 달라지게 켰습니다. 사용자가 바란 것이 맞는지 보세요")
        if not any(m["crush"] for m in self.mothers) and "still" not in self.bend and not self.flying:
            self.bad.append("mothers[].crush: 길에 선 유닛을 부수는 것이 하나도 없으면, 무적인 병력을 길 위에 세워 길을 막는 것으로 이깁니다. 하나는 crush 를 적거나, 사용자가 바란 것이면 bend.still 에 까닭을 적으세요")
        for i, r in enumerate(self.rings):
            if any(m["crush"] and m["road"] == i for m in self.mothers) or not any(m["crush"] for m in self.mothers):
                continue
            look.append(f"land.roads[{i}]: 이 길에는 밟는 것이 안 지나갑니다. 병력을 세워 막을 수 있습니다")

    # --- 글 ---

    def line(self, text, **more):
        """${칸} 을 채운다. 받침에 따라 조사를 고른다: ${여왕가}, ${Zerg Zergling를}."""
        d = self.design
        words = {**{m["id"]: m["label"] for m in d["mothers"]}, **{n: f["label"] for n, f in d["foes"].items()}, **{k: str(v) for k, v in {**self.money(), **more}.items()}}

        def put(m):
            key, tail = m[1], ""
            if key not in words and key[-1:] in PARTICLES and key[:-1] in words:
                key, tail = key[:-1], key[-1]
            if key not in words:
                raise RecipeError(f"글의 ${{{m[1]}}} 는 모르는 칸입니다. 쓸 수 있는 것: {', '.join(words)}")
            word = words[key]
            if tail:
                code = ord(word[-1]) - 0xAC00
                last = code % 28 if 0 <= code < 11172 else {"0": 21, "1": 8, "3": 16, "6": 1, "7": 8, "8": 8}.get(word[-1], 0)
                tail = PARTICLES[tail][0 if last and not (tail in "으로" and last == 8) else 1]
            return word + tail
        return re.sub(r"\$\{([^}]*)\}", put, text).replace("\\", "").replace('"', "'").replace("\n", "\\r\\n")

    def spoken(self):
        """게임 안에서 뜨는 글: (칸 이름, 글, 쓸 수 있는 이름들)."""
        t, d = self.design["text"], self.design
        out = [("text.start", t["start"], ()), ("text.victory", t["victory"], ()), ("text.defeat", t["defeat"], ())]
        out += [(f"text.tips[{i}].say", x["say"], ()) for i, x in enumerate(t["tips"])] + [(f"stages[{i}].say", s["say"], ()) for i, s in enumerate(self.stages)]
        out += [(f"text.alarms[{i}].say", x["say"], ("alive", "limit")) for i, x in enumerate(t["alarms"])]
        out += [(f"mothers[{i}].gone", m["gone"], ("ore", "gas")) for i, m in enumerate(self.mothers) if m["gone"]]
        out += [(f"income.purse[{i}].{k}", r[k], ("ore", "gas")) for i, r in enumerate(d["income"]["purse"]) for k in ("say", "warning") if r[k]]
        return out + ([("text.progress.say", t["progress"]["say"], ("kills", "left"))] if t["progress"] else [])

    def tokens(self):
        t, bad = self.design["text"], self.bad
        flat = [("text.title", t["title"], ()), ("text.description", t["description"], ()), ("text.board", t["board"], ())] + [("text.briefing", x, ()) for x in t["briefing"]]
        for where, text, more in self.spoken() + flat + [("text.objectives", t["objectives"], ("goal", "limit", "minutes"))]:
            try:
                done = self.line(text, **dict.fromkeys(more, 0))
                if re.search(r"[을이은]\([를가는]\)|\([으이]\)", done):
                    bad.append(f"{where}: 을(를) 같은 표기가 있습니다. ${{이름를}} 처럼 적으면 알아서 고릅니다")
            except RecipeError as e:
                bad.append(f"{where}: {e}")
        # 잡은 만큼, 지난 만큼 주는 돈은 때마다 트리거가 하나씩 든다
        inc, w = self.design["income"], self.design["win"]
        for key, most, cap in (("bounty", w["kills"] or 4000, 150), ("wage", w["survive"] or 90 * self.design["difficulty"]["minutes"][1], 200)):
            if inc[key] and most / inc[key]["every"] > cap:
                bad.append(f"income.{key}.every: 트리거가 {most // inc[key]['every']}개 필요합니다. {math.ceil(most / cap)} 보다 크게 적고 한 번에 주는 돈을 늘리세요")
        # 빼앗기는 돈은 언제 얼마인지 미리 보여야 한다
        for i, r in enumerate(self.design["income"]["purse"]):
            taken = [k for k in ("ore", "gas") if r[k] < 0]
            if not taken or "steal" in self.bend:
                continue
            shown = [k for k in taken if r["warning"] and re.search(r"\$\{(p%d\.)?%s\W?.?\}" % (i + 1, k), r["warning"])]
            if shown != taken:
                bad.append(f"income.purse[{i}].warning: 빼앗기 전에 얼마인지 알려야 합니다. {' 와 '.join('${%s}' % k for k in taken)} 를 넣으세요")
            if f"${{p{i + 1}.kills" not in t["objectives"]:
                bad.append(f"text.objectives: {i + 1}번째로 빼앗기는 때와 값이 임무 목표에 없습니다. ${{p{i + 1}.kills}}, ${{p{i + 1}.ore}}, ${{p{i + 1}.gas}} 로 적으세요")
        labels = [f["label"] for f in self.design["foes"].values()] + [m["label"] for m in self.mothers]
        bad += [f"이름 '{x}' 이 깁니다. 14자 안으로 적으세요" for x in labels if len(x) > 14]

    def colors(self):
        """다섯 색만 쓴다. 이기는 줄과 지는 줄은 색이 갈려야 한다. 나머지 색 쓰임은 알려 주기만 한다."""
        t, bad, hue = self.design["text"], self.bad, lambda s: {ord(c) for c in s if ord(c) < 32} - {10}
        said = {where: s for where, s, _m in self.spoken()}
        for where, s in {**said, "text.objectives": t["objectives"]}.items():
            if hue(s) - {2, 3, 4, 6, 7}:
                bad.append(f"{where}: 색은 \\u0002 \\u0003 \\u0004 \\u0006 \\u0007 만 씁니다")
        if not {6, 7} <= hue(t["objectives"]):
            bad.append("text.objectives: 이기는 조건은 \\u0007(초록), 지는 조건은 \\u0006(빨강)으로 갈라 적으세요. 제목은 \\u0003(노랑), 숫자는 \\u0004(흰색)이고 \\u0002 로 끕니다")
        plain = [k for k, s in said.items() if not hue(s) & {3, 6, 7} and len(hue(s)) < 2]
        if len(plain) * 4 > len(said):
            self.look.append(f"색으로 띄운 낱말이 없는 글이 {len(said)}개 가운데 {len(plain)}개입니다: {', '.join(plain[:6])}")
        for where, s in [("text.title", t["title"]), ("text.description", t["description"])] + [("text.briefing", x) for x in t["briefing"]] + [("text.forces", x) for x in t["forces"]]:
            if hue(s):
                bad.append(f"{where}: 여기에는 색을 넣지 않습니다. 게임 안과 색이 다르게 나옵니다")

    # --- 표 ---

    def price(self, name):
        """건물·일꾼·보급의 (미네랄, 가스)."""
        w = self.design["works"]
        if name in w["prices"]:
            return tuple(w["prices"][name])
        if name in kit.SUPPLY.values():
            return w["supply"], 0
        if name in kit.WORKER.values():
            return w["worker"], 0
        if name == "Zerg Hatchery" and w["hatchery"] is not None:
            return w["hatchery"], 0
        s, five = self.stat(name), lambda v: round(v * w["price"] / 5) * 5
        return five(s["minerals"]), five(s["gas"])

    def upgrade(self, number):
        """업그레이드 하나의 단계, 값, 시간."""
        u = self.design["upgrades"]
        return {**{k: u[k] for k in ("levels", "ore", "gas", "more", "seconds")}, **u["lines"].get(str(number), {})} if u else {"levels": 0}

    def works_of(self, race):
        """그 종족에게 여는 건물. 유닛과 업그레이드에 필요한 것만 연다."""
        rows = self.design["arms"][race]
        want = {b for n in rows for b in kit.ARMS[n]["need"]} | {n for n in rows if kit.ARMS[n].get("still")}
        for up in self.ups(race):
            _n, place, two, three = kit.UPGRADES[up]
            want |= {b for b, at in ((place, 1), (two, 2), (three, 3)) if b and self.upgrade(up)["levels"] >= at}
        out = kit.closure(want) | {kit.SUPPLY[race]}
        if self.uses_gas(race):
            out.add(kit.GAS[race])
        return out | {"Zerg Hatchery"} if race == "zerg" else out

    def uses_gas(self, race):
        rows = self.design["arms"][race]
        return any(a["gas"] for a in rows.values()) or any(self.upgrade(u).get("gas") for u in self.ups(race)) or any(self.price(b)[1] for b in kit.closure({b for n in rows for b in kit.ARMS[n]["need"]}))

    def ups(self, race):
        return sorted(i for i in {kit.ARM_UP[n] for n in self.design["arms"][race] if n in kit.ARM_UP} if self.upgrade(i)["levels"])

    def open_units(self):
        out = set()
        for race in self.races:
            out |= self.works_of(race) | {kit.WORKER[race]} | set(self.design["arms"][race])
        return out | {kit.ARMS[n]["from_two"] for n in out if "from_two" in kit.ARMS.get(n, {})}

    def definitions(self):
        """유닛 번호 → 체력, 방패, 방어력, 값, 초, 무기 {번호: (피해, 오름)}."""
        out, w = {}, self.design["works"]

        def row(i, **k):
            s = self.stats[str(i)]
            out[i] = {"hp": s["hp"], "shields": s["shields"], "armor": s["armor"], "minerals": s["minerals"], "gas": s["gas"], "seconds": 1, "guns": {}, **k}
        for name in self.open_units():
            if name not in kit.ARMS or kit.ARMS[name].get("still") and name in kit.AFTER:
                ore, gas = self.price(name)
                row(self.ids[name], minerals=ore, gas=gas, seconds=w["unit_seconds"] if name in list(kit.WORKER.values()) + ["Zerg Overlord"] else w["seconds"])
        for rows in self.design["arms"].values():
            for name, a in rows.items():
                k, s = kit.ARMS[name], self.stat(name)
                cost = dict(minerals=a["minerals"], gas=a["gas"], seconds=w["seconds"] if k.get("still") else w["unit_seconds"])
                ground, air = self.guns(name)
                guns = {g: tuple(v) for g, v in ((air, a["air"] or a["damage"]), (ground, a["damage"])) if g != 130 and v}
                row(self.ids[name], **cost, guns=guns)
                if "from_two" in k:
                    row(self.ids[k["from_two"]], **cost)
                if a["siege"]:
                    row(kit.SIEGE, **cost, guns={27: tuple(a["siege"])})
                for child in {s["subunit1"], k.get("gun", 228)} - {228}:
                    row(child, minerals=0, gas=0, guns=guns)
        for name, f in self.design["foes"].items():
            row(self.ids[name], hp=f["hp"], shields=0, armor=f["armor"])
        for m in self.mothers:
            row(self.ids[m["unit"]], hp=m["hp"] or 9999, shields=0, armor=m["armor"] if m["hp"] else 100)
        return out

    def names(self):
        out = {n: a["name"] for rows in self.design["arms"].values() for n, a in rows.items() if a["name"]}
        return {**out, **{n: f["label"] for n, f in self.design["foes"].items()}, **{m["unit"]: m["label"] for m in self.mothers}}

    def fixed(self):
        """종족을 자리마다 정했나. 아니면 대기실에서 고르고 본건물과 일꾼이 저절로 나온다."""
        return bool(self.design["land"]["bases"][0]["race"])

    def units(self):
        """(번호, 픽셀 x, y, 주인 1~12, 자원, 무적)."""
        g, rows = self.land, []
        for p, ((x, y), side) in enumerate(g.bases, 1):
            hx, hy = round(int(x) * 32), round(int(y) * 32 + 16)
            rows.append((214, hx, hy, p, 0, False))
            race = self.design["land"]["bases"][p - 1]["race"]
            if race:
                rows.append((self.ids[kit.HALL[race]], hx, hy, p, 0, False))
                for i in range(4):
                    rows.append((self.ids[kit.WORKER[race]], hx + side[0] * 96 + (i * 32 - 48) * abs(side[1]), hy + side[1] * 80 + (i * 32 - 48) * abs(side[0]), p, 0, False))
                if race == "zerg":
                    rows.append((self.ids["Zerg Overlord"], hx - side[0] * 64, hy - side[1] * 64, p, 0, False))
        cx, cy = self.rings[0].corners[0]
        for i, owner in enumerate([7, 8] + [6, 5][:len(self.rings) - 1]):
            rows.append((214, round(cx * 32) + i * 32, round(cy * 32), owner, 0, False))
        for ores, wells, amount in g.mines(amount=True):
            rows += [(176 + i % 3, round(x * 32), round(y * 32), 12, amount, False) for i, (x, y) in enumerate(ores)]
            rows += [(188, round(int(x) * 32), round(int(y) * 32), 12, amount, False) for x, y in wells]
        if self.design["land"]["reveal"]["what"] == "road":
            rows += [(self.ids["Map Revealer"], round(x * 32), round(y * 32), 7, 0, True) for r in self.rings for x, y in r.lamps()]
        for m in self.mothers:
            x, y = self.rings[m["road"]].corners[m["from"]]
            rows.append((self.ids[m["unit"]], round(x * 32), round(y * 32), 7, 0, not m["hp"]))
        return rows


def point(v):
    return isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v)


# --- 예시와 닮았나 ---

def alike(plan, raw, root):
    """예시마다 겹치는 것을 (거절할 것, 알릴 것) 으로 모은다. 예시를 그대로 다시 만드는 것은 된다."""
    d, bad, look = plan.design, [], []
    lays = lambda e: [(str(x["unit"]), x["count"], x["every"]) for s in e["stages"] for x in s["lay"]]
    words = lambda e: {v for v in json.dumps(e["text"], ensure_ascii=False).split('"') if len(v) > 12}
    for name in sorted(os.listdir(root)):
        if not name.endswith(".json"):
            continue
        e = load(os.path.join(root, name))
        if {k: v for k, v in e.items() if k != "bend"} == {k: v for k, v in raw.items() if k != "bend"}:
            return [], []
        w, h = e["land"]["size"]
        turns = [lambda x, y: (x, y), lambda x, y: (w - x, y), lambda x, y: (x, h - y), lambda x, y: (w - x, h - y), lambda x, y: (y, x)]
        mine = sorted(c for r in plan.rings for c in r.corners)
        same = []
        if mine in [sorted(f(*c) for r in e["land"]["roads"] for c in r["corners"]) for f in turns]:
            same.append("길")
        if sum(x == y for x, y in zip(lays(e), lays(d))) * 2 > len(lays(d)):
            same.append("단계")
        if len(words(e) & words(d)) > 2:
            same.append("글")
        if any(rows == raw["arms"].get(r) for r, rows in e["arms"].items()):
            same.append("우리 편 유닛 값")
        if set(e["foes"]) == set(d["foes"]):
            same.append("적의 종류")
        if [m["unit"] for m in e["mothers"]] == [m["unit"] for m in d["mothers"]] and d["mothers"]:
            same.append("산란하는 유닛")
        if [b["at"] for b in e["land"]["bases"]] == [b["at"] for b in d["land"]["bases"]]:
            same.append("기지 자리")
        if e["land"]["features"] == raw["land"]["features"]:
            same.append("못과 언덕")
        if e["income"].get("purse") == raw["income"].get("purse") and raw["income"].get("purse"):
            same.append("돈이 오가는 때")
        hard = [x for x in same if x in ("길", "단계", "글", "우리 편 유닛 값")]
        if hard or len(same) > 2:
            bad.append(f"예시 {name} 과 같습니다: {', '.join(same)}")
        elif same:
            look.append(f"예시 {name} 과 같은 것: {', '.join(same)}")
    return ([], bad + look) if "similar" in plan.bend else (bad, look)
