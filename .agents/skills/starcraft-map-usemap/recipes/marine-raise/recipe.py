"""약한 유닛 몇 기로 시작해 적 건물을 하나씩 부수며 밀고 나가는 맵을 만든다. 1~4인용.

    python3 recipe.py out.scx [--unit 드라군] [--foes 프로토스] [--theme 내글.json]
                              [--rules 내수치.json] [--extra 더얹을것.json] [--extra-triggers 내트리거.txt]

SPLASH_CLI(splash-cli 경로)와 SC_INSTALL(StarCraft 설치 폴더)이 필요하다. 설계와 수치는 NOTES.md.
"""
import argparse
import json
import math
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
from collections import deque

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, *[os.pardir] * 5))
sys.path[:0] = [HERE, os.path.join(ROOT, "tools", "mapgen")]
import scmap     # noqa: E402
import terrain   # noqa: E402

SEATS = range(1, 5)
ALLY, FOE, NEUTRAL = 7, 8, 12
CYCLE = 1.26                      # 하이퍼 트리거 없이 트리거가 한 바퀴 도는 초
FRAMES = 1000 / 42                # 1초의 프레임 수(Fastest)
ROLES = ("swarm", "shooter", "tank", "boss")
MULTIPLY = {1: (.5, .75, 1), 2: (1, .5, .25), 3: (1, 1, 1), 4: (1, 1, 1)}   # 공격 형태 → 소·중·대형
PARTICLES = {"를": ("을", "를"), "가": ("이", "가"), "는": ("은", "는"), "로": ("으로", "로")}
# 죽음 수를 변수로 쓰는 유닛. 이 맵에 나타나지 않는 것만 고른다
PRESENT = "Dark Swarm"            # 사람 칸: 자리에 사람이 있으면 1 이상
FRONT, HEAT, PULSE, ALARM, DONE = ("Dark Swarm", "Disruption Web", "Scanner Sweep",
                                   "Nuclear Missile", "Cantina (Unused)")          # Player 8 칸
CLOCKS = ("Cave-in (Unused)", "Ruins (Unused)")                                    # 거점마다: 쏟아지는 시계
OPENS = ("Mining Platform (Unused)", "Khadarin Crystal Formation (Unused)")        # 거점마다: 습격을 보내는가
# 본진 안 자리(타일, 왼쪽 위 기준)
YARDS = ((6, 69), (17, 69), (6, 83), (17, 83))
YARD_SIZE = (10, 8)
SPOTS = {"producer": (0, 0), "forge": (5, 0), "supply": (0, 4), "kit": (3, 4), "lab": (6, 4)}
HQ = (32, 71)
PADS = {"sortie": (39, 82), "clinic": (31, 87), "arrive": (33, 80)}
BEACONS = {"sortie": "Terran Beacon", "clinic": "Protoss Beacon", "back": "Terran Flag Beacon"}


class RecipeError(Exception):
    pass


def load(name):
    with open(name if os.path.isabs(name) else os.path.join(HERE, "data", name), encoding="utf-8") as f:
        return json.load(f)


def particle(word, pair):
    last = word[-1] if word else ""
    final = "013678".find(last) >= 0 if last.isdigit() else 0
    if not last.isdigit():
        code = ord(last) - 0xAC00 if last else -1
        final = code % 28 if 0 <= code < 11172 else 0
    rieul = last in "178" if last.isdigit() else final == 8
    return pair[0] if final and not (pair[0] == "으로" and rieul) else pair[1]


def install():
    path = os.environ.get("SC_INSTALL")
    if not path:
        raise RecipeError("SC_INSTALL 에 StarCraft 설치 폴더를 적어 주세요.")
    return path


def unit_table():
    """설치본 units.dat·weapons.dat 를 읽는다."""
    out = subprocess.run([scmap.find_cli(), "unit-stats", install(), "--json"],
                         capture_output=True, stdin=subprocess.DEVNULL)
    if out.returncode:
        raise RecipeError("설치본을 읽지 못했습니다: " + out.stderr.decode("utf-8", "replace").strip())
    return json.loads(out.stdout)


class Plan:
    """옵션과 데이터로 맵 내용을 정한다. 게임 파일은 stats 로만 받는다."""

    def __init__(self, stats, unit="마린", foes=None, theme=None, rules=None, extra=None, extra_triggers=None):
        self.stats = stats
        self.ids = {s["name"]: int(i) for i, s in stats.items()}
        self.roster, self.rules, self.theme = load("units.json"), load("rules.json"), load("theme.json")
        if rules:
            self._change_rules(load(os.path.abspath(rules)) if isinstance(rules, str) else rules)
        if theme:
            self._change_theme(load(os.path.abspath(theme)) if isinstance(theme, str) else theme)
        self.extra = {"locations": {}, "units": [], "names": {}, "triggers": []}
        if extra:
            self.extra.update(load(os.path.abspath(extra)) if isinstance(extra, str) else extra)
        if extra_triggers:
            with open(extra_triggers, encoding="utf-8") as f:
                self.extra["triggers"] = self.extra["triggers"] + [f.read().strip()]
        self.hero = dict(self.find(unit))
        for key, value in self.rules["hero"].items():
            if key not in self.hero:
                raise RecipeError(f"키우는 유닛에 없는 항목입니다: {key}")
            self.hero[key] = value
        kind = foes or self.hero["foes"]
        if kind not in self.roster["foes"]:
            raise RecipeError(f"적은 {', '.join(self.roster['foes'])} 가운데서 고르세요.")
        self.foes = self.roster["foes"][kind]
        if self.foes["race"] == self.hero["race"]:
            raise RecipeError(f"{self.hero['label']} 키우기에는 {kind} 적을 쓸 수 없습니다. "
                              "양쪽이 같은 유닛을 쓰면 체력과 피해를 따로 정할 수 없습니다.")
        self.race = self.roster["races"][self.hero["race"]]
        self.ore = self.rules["ore_per_50_score"][kind]
        self.sites = self.rules["sites"]
        self._check_sites()
        own = self.theme["labels"]
        base = {"hero": self.hero["label"], "elite": self.hero["elite_label"], "hq": self.race["hq_label"],
                "lab": self.hero["lab_label"], **{r: self.foes[r]["label"] for r in (*ROLES, "turret")}}
        self.labels = {k: own.get(k) or v for k, v in base.items()}

    # --- 고르기와 검사 ---

    def find(self, word):
        """번호, 영문 이름, 한국어 이름(앞부분만 적어도 된다)으로 유닛을 찾는다."""
        key = str(word).strip().lower().replace(" ", "")

        def names(number, label):
            full = self.stats[str(number)]["name"]
            return [n.lower().replace(" ", "") for n in (str(number), label, full, full.split(" ", 1)[-1])]
        for test in (lambda n: n == key, lambda n: len(key) >= 2 and n.startswith(key)):
            for row in self.roster["heroes"]:
                if any(test(n) for n in names(row["id"], row["label"])):
                    return row
        for group in self.roster["blocked"]:
            known = [n.lower().replace(" ", "") for n in group["names"]]
            known += [n for i in group["ids"] for n in names(i, "-")]
            if key and any(n.startswith(key) for n in known):
                raise RecipeError(f"'{word}' 유닛은 키울 수 없습니다. {group['why']}.")
        raise RecipeError(f"'{word}' 유닛을 모르겠습니다. --list-units 로 고를 수 있는 유닛을 보세요.")

    def _change_rules(self, mine):
        for key, value in mine.items():
            if key == "add_sites":
                self.rules["sites"] = self.rules["sites"] + value
            elif key not in self.rules:
                raise RecipeError(f"수치에 없는 항목입니다: {key}")
            elif isinstance(value, dict):
                self.rules[key].update(value)
            else:
                self.rules[key] = value

    def _change_theme(self, mine):
        for key, value in mine.items():
            if key not in self.theme or type(value) is not type(self.theme[key]):
                raise RecipeError(f"테마에 없거나 꼴이 다른 항목입니다: {key}")
            if isinstance(value, dict):
                self.theme[key].update(value)
            else:
                self.theme[key] = value
        if len(set(self.theme["forces"])) != 3:
            raise RecipeError("forces 는 서로 다른 이름 세 개여야 합니다.")

    def _check_sites(self):
        seen, last = [], [s for s in self.sites if s.get("final")]
        if len(last) != 1 or "boss" not in "".join(k for b in last[0]["bursts"] for k in b):
            raise RecipeError("final 거점은 꼭 하나여야 하고, 거기서 boss 가 나와야 합니다.")
        if len(self.sites) > 16:
            raise RecipeError("거점은 16개까지 둘 수 있습니다.")
        kinds = [s["building"] for s in self.sites]
        for s in self.sites:
            if s["id"] in seen or not set(s["from"]) <= {x["id"] for x in self.sites}:
                raise RecipeError(f"거점 이름이 겹치거나 from 이 없는 거점입니다: {s['id']}")
            if s["building"] not in self.foes["buildings"] or kinds.count(s["building"]) > 1:
                raise RecipeError(f"건물 역할이 없거나 두 거점이 같이 씁니다: {s['building']}")
            x, y = s["at"]
            if not (s["r"] <= x <= terrain.SIZE - s["r"] and s["r"] <= y <= terrain.SIZE - s["r"]):
                raise RecipeError(f"거점이 맵 밖으로 나갑니다: {s['id']}")
            for other in self.sites:
                if other is not s and math.dist(other["at"], s["at"]) < other["r"] + s["r"] + 3:
                    raise RecipeError(f"두 거점이 너무 가깝습니다: {s['id']}, {other['id']}")
            seen.append(s["id"])

    # --- 값 ---

    def name(self, number):
        return self.stats[str(number)]["name"]

    def building(self, site):
        return self.foes["buildings"][site["building"]][0]

    def site_label(self, site):
        return self.theme["buildings"].get(site["building"]) or self.foes["buildings"][site["building"]][1]

    def inside(self, site):
        """부수면 한 사람당 나오는 적을 글로 적는다."""
        total = {r: sum(b.get(r, 0) for b in site["bursts"]) for r in ROLES}
        return ", ".join(f"{self.labels[r]} {n}" for r, n in sorted(total.items(), key=lambda i: -i[1]) if n)

    def depots(self):
        """(처음 보급, 보상 한 번에 느는 보급). 인구 건물 하나는 유닛 데이터의 supply_provided 만큼 준다."""
        each = self.stats[str(self.hero["id"])]["supply"]
        gives = self.stats[str(self.ids[self.race["supply"]])]["supply_provided"]
        return math.ceil(self.hero["cap"] * each / gives), math.ceil(self.hero["cap"] / 3 * each / gives)

    def supply_steps(self):
        return sum(s["reward"].get("supply", 0) for s in self.sites)

    def guns(self, number):
        """유닛이 쓰는 무기 번호."""
        s = self.stats[str(number)]
        parts = [s] + ([self.stats[str(s["subunit1"])]] if s["subunit1"] != 228 else [])
        return {p[k + "_weapon"] for p in parts for k in ("ground", "air")} - {130}

    def ground_gun(self, number):
        s = self.stats[str(number)]
        parts = [s] + ([self.stats[str(s["subunit1"])]] if s["subunit1"] != 228 else [])
        return next(p for p in parts if p["ground_weapon"] < 130)

    def multiplier(self, attacker, victim):
        kind = self.ground_gun(attacker)["ground_dmg_type"]
        return MULTIPLY[kind][self.stats[str(victim)]["size"] - 1]

    def foe_hit(self, role):
        """시작 방어력을 단 아군에게 정해진 초당 피해가 들어가도록 무기 값을 정한다."""
        foe, me = self.foes[role], self.hero
        want = self.rules["foes"][role]["dps"] * self.ground_gun(foe["id"])["ground_cooldown"] / FRAMES
        return round(want / foe.get("hits", 1) / self.multiplier(foe["id"], me["id"])) + self.rules["start_level"]

    def definitions(self):
        """유닛 번호 → 체력·방어·값·무기 {번호: (피해, 강화 한 번에 느는 피해)}."""
        r, h = self.rules, self.hero
        base = h["hit"] - h["bonus"] * r["start_level"]
        out = {h["id"]: {"hp": h["hp"], "armor": 0, "minerals": h["minerals"], "seconds": h["seconds"],
                         "weapons": {g: (base, h["bonus"]) for g in self.guns(h["id"])}}}
        e = r["elite"]
        out[h["elite"]] = {"hp": round(h["hp"] * e["hp"]), "armor": e["armor"], "minerals": 0, "seconds": 1, "weapons": {
            g: (round(h["hit"] * e["hit"]) - round(h["bonus"] * e["hit"]) * r["start_level"], round(h["bonus"] * e["hit"]))
            for g in self.guns(h["elite"])}}
        for role in (*ROLES, "turret"):
            d, n = r["foes"][role], self.foes[role]["id"]
            out[n] = {"hp": d["hp"], "armor": d["armor"], "minerals": 0, "seconds": 1,
                      "weapons": {g: (self.foe_hit(role), 0) for g in self.guns(n)}}
        for site in self.sites:
            out[self.ids[self.building(site)]] = {"hp": site["hp"], "armor": site["armor"], "minerals": 0, "seconds": 1, "weapons": {}}
        out[self.ids[self.race["hq"]]] = {**r["hq"], "minerals": 0, "seconds": 1, "weapons": {}}
        return out

    # --- 글 ---

    def values(self):
        first, final = self.sites[0], next(s for s in self.sites if s.get("final"))
        return {**self.labels, "start": self.hero["start"], "stipend": self.rules["stipend"],
                "lab_gives": self.theme["labels"].get("lab_gives") or self.hero["lab_gives"],
                "first": self.site_label(first), "first_inside": self.inside(first), "core": self.site_label(final)}

    def say(self, key, **extra):
        text, values = self.theme.get(key, key), {**self.values(), **extra}

        def fill(m):
            word = m[1]
            if word in values:
                return str(values[word])
            if word[:-1] in values and word[-1] in PARTICLES:
                base = str(values[word[:-1]])
                return base + particle(base, PARTICLES[word[-1]])
            raise RecipeError(f"모르는 자리표시입니다: ${{{word}}}")
        text = re.sub(r"\$\{([^}]+)\}", fill, text)
        if '"' in text:
            raise RecipeError("글에는 큰따옴표를 쓸 수 없습니다: " + text[:30])
        return text

    def line(self, key, **extra):
        """트리거에 넣을 글. 줄바꿈은 이스케이프로 적는다."""
        return self.say(key, **extra).replace("\n", "\\r\\n")

    def names(self):
        """맵에 보이는 유닛 이름."""
        h, out = self.hero, {}
        out[self.name(h["id"])], out[self.name(h["elite"])] = self.labels["hero"], self.labels["elite"]
        for role in (*ROLES, "turret"):
            out[self.name(self.foes[role]["id"])] = self.labels[role]
        for site in self.sites:
            out[self.building(site)] = self.say("building_name", site=self.site_label(site), inside=self.inside(site))
        out[self.race["hq"]] = self.labels["hq"]
        for key, unit in BEACONS.items():
            out[unit] = self.theme["beacons"][key]
        out.update(self.extra["names"])
        return out

    # --- 자리 ---

    def around(self, site):
        """거점 안 자리. 습격은 본진 쪽 문에서 나오고, 귀환 비콘은 옆에 있다."""
        x, y = site["at"]
        before = [s["at"] for s in self.sites if s["id"] in site["from"]] or [terrain.HOME]
        dx, dy = before[0][0] - x, before[0][1] - y
        n = math.hypot(dx, dy)
        dx, dy = dx / n, dy / n
        turrets = []
        for i in range(site.get("turrets", 0)):
            a = math.atan2(dy, dx) + (i - (site["turrets"] - 1) / 2) * 1.1
            turrets.append((round(x + 4.6 * math.cos(a)), round(y + 4.2 * math.sin(a))))
        side = 1 if 8 < x - dy * 5 < terrain.SIZE - 8 and 8 < y + dx * 5 < terrain.SIZE - 8 else -1
        return {"gate": (x + dx * 6, y + dy * 6), "back": (round(x - dy * 5 * side), round(y + dx * 5 * side)),
                "land": (x + dy * 3 * side, y - dx * 3 * side), "turrets": turrets}

    def pylons(self, site, spot):
        """포토캐논마다 바로 옆에 파일런을 하나씩 둔다. 다른 건물, 비콘, 문과 겹치지 않는 곳을 고른다."""
        guns, (x, y), out = spot["turrets"], site["at"], []
        busy = [(x, y, 4, 3), (*spot["back"], 3, 2), (*spot["gate"], 4, 4), (*spot["land"], 5, 5), *((a, b, 2, 2) for a, b in guns)]
        for gun in guns:
            free = [(a, b) for a in range(gun[0] - 4, gun[0] + 5) for b in range(gun[1] - 4, gun[1] + 5)
                    if all(abs(a - c) >= w / 2 + 1.5 or abs(b - d) >= h / 2 + 1.5 for c, d, w, h in busy)]
            if not free:
                raise RecipeError(f"파일런을 놓을 자리가 없습니다: {site['id']}")
            out.append(min(free, key=lambda at: (math.dist(at, gun), math.dist(at, (x, y)))))
            busy.append((*out[-1], 2, 2))
        return out

    def units(self):
        """미리 놓는 유닛: (번호, 가운데 픽셀 x, y, 주인, 무적). 건물은 칸에 맞춘다."""
        out, h = [], self.hero

        def put(name, x, y, owner, safe=False, middle=False):
            n = self.ids[name]
            w, t = self.stats[str(n)]["place_w"], self.stats[str(n)]["place_h"]
            x, y = (round(x - w / 2), round(y - t / 2)) if middle else (x, y)
            out.append((n, x * 32 + w * 16, y * 32 + t * 16, owner, safe))
        first, step = self.depots()
        for seat, (x, y) in zip(SEATS, YARDS):
            at = {k: (x + a, y + b) for k, (a, b) in SPOTS.items()}
            put(h["producer"], *at["producer"], seat, True)
            for name in h["forges"]:
                put(name, *at["forge"], seat, True)
            for name in h["kit"]:
                put(name, *at["kit"], seat, True)
            for _ in range(first):
                put(self.race["supply"], *at["supply"], seat, True)
            # 거점을 부수면 받을 건물. 그때까지는 중립이다
            for _ in range(step * self.supply_steps()):
                put(self.race["supply"], *at["supply"], NEUTRAL, True)
            if any(s["reward"].get("lab") for s in self.sites):
                put(h["lab"], *at["lab"], NEUTRAL, True)
            down = 1 if y < terrain.HOME[1] else -1
            row = y + YARD_SIZE[1] + .6 if down > 0 else y - 1.6
            for i in range(h["start"]):
                out.append((h["id"], round((x + 2 + i * 1.4) * 32), round(row * 32) + 16, seat, False))
            out.append((214, (x + 5) * 32, round(row * 32), seat, False))
            for site in self.sites:
                out.append((101, site["at"][0] * 32 + seat * 4, site["at"][1] * 32, seat, False))
        put(self.race["hq"], *HQ, ALLY)
        for key in ("sortie", "clinic"):
            put(BEACONS[key], *PADS[key], NEUTRAL, True, True)
        for site in self.sites:
            spot = self.around(site)
            put(self.building(site), *site["at"], FOE, False, True)
            put(BEACONS["back"], *spot["back"], NEUTRAL, True, True)
            for x, y in spot["turrets"]:
                put(self.name(self.foes["turret"]["id"]), x, y, FOE, False, True)
            if self.foes["race"] == "protoss" and spot["turrets"]:
                for x, y in self.pylons(site, spot):
                    put("Protoss Pylon", x, y, FOE, False, True)
        out.append((214, HQ[0] * 32 + 64, HQ[1] * 32 + 160, ALLY, False))
        final = next(s for s in self.sites if s.get("final"))
        out.append((214, final["at"][0] * 32, final["at"][1] * 32 + 160, FOE, False))
        for name, x, y, owner in self.extra["units"]:
            put(name, x, y, owner, owner == NEUTRAL, True)
        return out

    def locations(self):
        """로케이션 이름 → 픽셀 상자."""
        def box(x, y, w, h):
            size = terrain.SIZE * 32
            return tuple(max(0, min(size, round(v * 32))) for v in (x - w / 2, y - h / 2, x + w / 2, y + h / 2))
        hx, hy = terrain.HOME
        out = {"home": box(hx, hy, 40, 25), "hq": box(HQ[0] + 2, HQ[1] + 1.5, 6, 5),
               "sortie": box(*PADS["sortie"], 3, 2.4), "clinic": box(*PADS["clinic"], 5, 4), "arrive": box(*PADS["arrive"], 5, 4)}
        for seat, (x, y) in zip(SEATS, YARDS):
            out[f"yard{seat}"] = box(x + 5, y + 4, YARD_SIZE[0], YARD_SIZE[1])
        for s in self.sites:
            spot = self.around(s)
            out[f"site-{s['id']}"] = box(*s["at"], s["r"] * 1.7, s["r"] * 1.5)
            out[f"gate-{s['id']}"] = box(*spot["gate"], 4, 4)
            out[f"land-{s['id']}"] = box(*spot["land"], 5, 5)
            out[f"back-{s['id']}"] = box(*spot["back"], 3, 2.4)
        for name, (a, b, c, d) in self.extra["locations"].items():
            out[name] = (a * 32, b * 32, c * 32, d * 32)
        return out

    # --- 트리거 ---

    def switch(self, i):
        return f"Switch {i + 1}"

    def slot(self, table, i):
        """거점 번호 → 죽음 수 칸 (플레이어, 유닛)."""
        return f'"Player {i % 8 + 1}", "{table[i // 8]}"'

    def state(self):
        """더 얹는 사람이 볼 표: 거점마다 쓰는 스위치·로케이션과 비어 있는 것."""
        rows = [f"{s['id']}\t{self.site_label(s)}\t{self.switch(i)}\tsite-{s['id']} gate-{s['id']} land-{s['id']} back-{s['id']}"
                for i, s in enumerate(self.sites)]
        return "거점\t건물\t부수면 켜지는 스위치\t로케이션\n" + "\n".join(rows) + f"\n빈 스위치: {len(self.sites) + 1}~256"

    def triggers(self):
        r, h, out = self.rules, self.hero, []
        hero, elite, hq = self.name(h["id"]), self.name(h["elite"]), self.race["hq"]
        foe, ally, me = f'"Player {FOE}"', f'"Player {ALLY}"', '"Current Player"'
        humans = ", ".join(f'"Player {p}"' for p in SEATS)

        def add(owner, conditions, actions, keep=False):
            rows = list(actions) + (["Preserve Trigger()"] if keep else [])
            if len(conditions) > 16 or len(rows) > 64:
                raise RecipeError("트리거 한 개에 들어갈 수 있는 줄을 넘었습니다.")
            out.append(f"Trigger({owner}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
                       + "\nActions:\n" + "".join(f"\t{a};\n" for a in rows) + "}")

        def show(*lines):
            return 'Display Text Message(Always Display, "' + "\\r\\n".join(lines) + '")'

        def var(unit, how, n):
            return f'Deaths({foe}, "{unit}", {how}, {n})'

        def put(unit, how, n):
            return f'Set Deaths({foe}, "{unit}", {how}, {n})'

        def here(p):
            return f'Deaths("Player {p}", "{PRESENT}", At least, 1)'

        def spawn(group, place):
            return [f'Create Unit({foe}, "{self.name(self.foes[role]["id"])}", {n}, "{place}")'
                    for role, n in group.items() if n]

        def march(place):
            return f'Order({foe}, "Men", "{place}", "hq", attack)'

        # 사람: 시작
        add(humans, ["Always()"], [f'Set Deaths({me}, "{PRESENT}", Set To, 4)'], keep=True)
        for p in SEATS:
            friends = [q for q in SEATS if q != p] + [ALLY]
            add(f'"Player {p}"', ["Always()"],
                [f'Set Alliance Status("Player {q}", Allied Victory)' for q in friends]
                + [f'Set Alliance Status({foe}, Enemy)'] + [f'Run AI Script("+Vi{q - 1}")' for q in friends]
                + [f'Center View("yard{p}")', f'Set Resources({me}, Set To, {r["start_minerals"]}, ore)',
                   f'Set Mission Objectives("{self.line("objectives")}")', "Leaderboard Computer Players(disabled)",
                   f'Leader Board Points("{self.line("board")}", Custom)', show(self.line("start"))])
        add(humans, ["Elapsed Time(At least, 30)"], [show(self.line("tip_upgrade"))])
        # 사람: 끝
        add(humans, ["Elapsed Time(At least, 5)", f'Command({ally}, "{hq}", At most, 0)'], [show(self.line("defeat")), "Defeat()"])
        add(humans, [var(DONE, "At least", 1)], [show(self.line("victory")), "Victory()"])
        # 사람: 잡은 점수를 미네랄로 바꾼다. 큰 단위부터 바꿔 한 번에 많이 잡아도 밀리지 않는다
        for bit in range(8, -1, -1):
            n = 1 << bit
            add(humans, [f"Score({me}, Kills, At least, {50 * n})"],
                [f"Set Score({me}, Subtract, {50 * n}, Kills)", f"Set Resources({me}, Add, {self.ore * n}, ore)"], keep=True)
        # 사람: 습격이 올 때마다 받는 지원금
        add(humans, [var(PULSE, "At least", 1)], [f'Set Resources({me}, Add, {r["stipend"]}, ore)'], keep=True)
        # 사람: 회복, 출격, 귀환
        add(humans, [f'Bring({me}, "Men", "clinic", At least, 1)', f'Bring({foe}, "Men", "home", At most, 0)'],
            [f'Modify Unit Hit Points({me}, "Men", 100, 0, "clinic")'], keep=True)
        for i, s in enumerate(self.sites):
            add(humans, [f'Bring({me}, "Men", "sortie", At least, 1)', var(FRONT, "Exactly", i + 1)],
                [f'Move Unit({me}, "Men", All, "sortie", "land-{s["id"]}")'], keep=True)
            add(humans, [f'Switch("{self.switch(i)}", set)', f'Bring({me}, "Men", "back-{s["id"]}", At least, 1)'],
                [f'Move Unit({me}, "Men", All, "back-{s["id"]}", "arrive")'], keep=True)
        # 사람: 거점을 부순 보상과 안내
        for i, s in enumerate(self.sites):
            label, inside, reward = self.site_label(s), self.inside(s), s["reward"]
            says = [self.line("final" if s.get("final") else "broken", site=label, inside=inside)]
            acts = [f"Set Score({me}, Add, 1, Custom)", f'Minimap Ping("site-{s["id"]}")']
            if reward.get("minerals"):
                acts.append(f'Set Resources({me}, Add, {reward["minerals"]}, ore)')
                says.append(self.line("reward_minerals", n=reward["minerals"]))
            if reward.get("income"):
                says.append(self.line("reward_income", n=reward["income"]))
                add(humans, [var(PULSE, "At least", 1), f'Switch("{self.switch(i)}", set)'],
                    [f'Set Resources({me}, Add, {reward["income"]}, ore)'], keep=True)
            if reward.get("elite"):
                acts.append(f'Create Unit({me}, "{elite}", {reward["elite"]}, "arrive")')
                says.append(self.line("reward_elite", n=reward["elite"]))
            gifts = [(h["lab"], 1, "reward_lab")] if reward.get("lab") else []
            if reward.get("supply"):
                gifts.append((self.race["supply"], self.depots()[1] * reward["supply"], "reward_supply"))
            says += [self.line(key) for _u, _n, key in gifts]
            if not s.get("final"):
                says += [self.line("sortie_open")] if i == 0 else []
            add(humans, [f'Switch("{self.switch(i)}", set)'], acts + [show(*says)])
            for p in SEATS if gifts else ():
                add(f'"Player {p}"', [f'Switch("{self.switch(i)}", set)'],
                    [f'Give Units to Player("Player {NEUTRAL}", {me}, "{unit}", {n}, "yard{p}")' for unit, n, _k in gifts])
        steps = [s["from"] for s in r["heat"]]
        if steps:
            add(humans, [var(PULSE, "At least", 1), var(HEAT, "Exactly", steps[0])], [show(self.line("heat")), show(self.line("tip_armor"))])
            add(humans, [var(PULSE, "At least", 1), var(HEAT, "Exactly", steps[-1])], [show(self.line("heat_top"))], keep=True)
        add(humans, [var(ALARM, "Exactly", 24)], [show(self.line("alarm")), 'Minimap Ping("hq")'], keep=True)

        # 본부: 사람과 동맹을 맺고 시야를 나눈다
        add(ally, ["Always()"], [f'Set Alliance Status("Player {p}", Allied Victory)' for p in SEATS]
            + [f'Run AI Script("+Vi{p - 1}")' for p in SEATS] + [f"Set Alliance Status({foe}, Enemy)"])

        # 적: 시작과 지키는 병력
        add(foe, ["Always()"], [f'Set Countdown Timer(Set To, {scmap.game_ticks(r["first_raid"])})', f"Set Alliance Status({ally}, Enemy)"]
            + [f'Set Alliance Status("Player {p}", Enemy)' for p in SEATS])
        for p in SEATS:
            add(foe, ["Elapsed Time(At least, 2)", here(p)],
                [a for s in self.sites for a in spawn(s["guards"], f"site-{s['id']}")])
        # 적: 거점이 부서졌다
        add(foe, [var(PULSE, "At least", 1)], [put(PULSE, "Set To", 0)], keep=True)
        for i, s in enumerate(self.sites):
            add(foe, ["Elapsed Time(At least, 5)", f'Bring({foe}, "{self.building(s)}", "site-{s["id"]}", At most, 0)'],
                [f'Set Switch("{self.switch(i)}", set)', put(FRONT, "Set To", i + 1), put(HEAT, "Set To", 0),
                 f"Set Deaths({self.slot(CLOCKS, i)}, Set To, 1)",
                 f'Set Countdown Timer(Set To, {scmap.game_ticks(r["calm"])})',
                 f'Modify Unit Hit Points({ally}, "{hq}", 100, 0, "hq")'])
        # 적: 앞 거점이 부서졌거나 앞 거점이 없으면 습격을 보낸다
        order = {s["id"]: i for i, s in enumerate(self.sites)}
        for i, s in enumerate(self.sites):
            for before in s["from"] or [None]:
                when = [f'Switch("{self.switch(order[before])}", set)'] if before else ["Always()"]
                add(foe, when, [f"Set Deaths({self.slot(OPENS, i)}, Set To, 1)"])
        # 적: 습격. 머뭇거린 만큼 커진다
        add(foe, ["Elapsed Time(At least, 5)", "Countdown Timer(At most, 0)", var(DONE, "Exactly", 0)],
            [put(PULSE, "Set To", 1), put(HEAT, "Add", 1), f'Set Countdown Timer(Set To, {scmap.game_ticks(r["raid_every"])})'], keep=True)
        room = f'Command({foe}, "Men", At most, {r["foe_limit"]})'
        for i, s in enumerate(self.sites):
            gate = f"gate-{s['id']}"
            ready = [var(PULSE, "At least", 1), f"Deaths({self.slot(OPENS, i)}, At least, 1)", f'Switch("{self.switch(i)}", not set)', room]
            for p in SEATS:
                add(foe, ready + [here(p)], spawn(s["raid"], gate) + [march(gate)], keep=True)
                for step in r["heat"]:
                    add(foe, ready + [here(p), var(HEAT, "At least", step["from"])], spawn(step["add"], gate) + [march(gate)], keep=True)
        # 적: 부서진 자리에서 몇 번에 나눠 쏟아진다
        for i, s in enumerate(self.sites):
            clock, end = self.slot(CLOCKS, i), self.burst_tick(len(s["bursts"]))
            for b, group in enumerate(s["bursts"]):
                for p in SEATS:
                    add(foe, [f"Deaths({clock}, Exactly, {self.burst_tick(b)})", here(p)],
                        spawn(group, f"site-{s['id']}") + [march(f"site-{s['id']}")])
            add(foe, [f"Deaths({clock}, At least, 1)", f"Deaths({clock}, At most, {end})"], [f"Set Deaths({clock}, Add, 1)"], keep=True)
            if s.get("final"):
                add(foe, [f"Deaths({clock}, At least, {end})", f'Command({foe}, "{self.name(self.foes["boss"]["id"])}", At most, 0)'],
                    [put(DONE, "Set To", 1)])
        # 적: 본진에 닿으면 본부를 친다. 알림은 30초에 한 번만 띄운다
        add(foe, [f'Bring({foe}, "Men", "home", At least, 1)', var(ALARM, "Exactly", 0)], [put(ALARM, "Set To", 26), march("home")], keep=True)
        add(foe, [var(ALARM, "At least", 1)], [put(ALARM, "Subtract", 1)], keep=True)
        for p in SEATS:
            add(foe, [here(p)], [f'Set Deaths("Player {p}", "{PRESENT}", Subtract, 1)'], keep=True)
        return scmap.TRIGGER_SEP.join(out + self.extra["triggers"])

    def burst_tick(self, b):
        return 1 + round(b * self.rules["burst_gap"] / CYCLE)

    def briefing(self):
        return scmap.briefing_text([self.line(t) for t in self.theme["briefing"]], self.line("objectives"), 7000,
                                   [(self.name(self.hero["id"]), 0)])


# --- CHK ---

def read_sections(blob):
    out, at = [], 0
    while at + 8 <= len(blob):
        name, size = blob[at:at + 4], struct.unpack_from("<i", blob, at + 4)[0]
        out.append([name.decode("latin1"), bytearray(blob[at + 8:at + 8 + size])])
        at += 8 + size
    return out


def fill_tables(sections, plan):
    """유닛 배치, 능력치, 생산 목록, 업그레이드, 기술을 채운다. 나머지 섹션은 건드리지 않는다."""
    table, r, h = {name: body for name, body in sections}, plan.rules, plan.hero
    unix = table["UNIx"]
    hp, sh, ar, time, ore, gas = (228 * k for k in (1, 5, 7, 8, 10, 12))
    gun, more = 228 * 16, 228 * 16 + 260
    for n, d in plan.definitions().items():
        for part in [n] + ([plan.stats[str(n)]["subunit1"]] if plan.stats[str(n)]["subunit1"] != 228 else []):
            unix[part] = 0
            struct.pack_into("<I", unix, hp + part * 4, d["hp"] * 256)
            struct.pack_into("<H", unix, sh + part * 2, 0)
            unix[ar + part] = d["armor"]
            struct.pack_into("<H", unix, time + part * 2, round(d["seconds"] * FRAMES))
            struct.pack_into("<H", unix, ore + part * 2, d["minerals"])
            struct.pack_into("<H", unix, gas + part * 2, 0)
        for g, (damage, bonus) in d["weapons"].items():
            struct.pack_into("<H", unix, gun + g * 2, damage)
            struct.pack_into("<H", unix, more + g * 2, bonus)
    # 생산: 키우는 유닛만 만든다. 컴퓨터와 중립은 트리거가 막히지 않게 모두 열어 둔다
    puni = table["PUNI"]
    for p in range(12):
        allow = {h["id"], h["elite"]} if p < 4 else range(228)
        puni[p * 228:p * 228 + 228] = bytes(int(i in allow) for i in range(228))
    puni[228 * 12:228 * 13] = bytes(228)
    puni[228 * 13:] = bytes(228 * 12)
    # 강화: 요구 건물이 필요 없도록 3단계에서 시작한다
    u, sp = r["upgrade"], r["special"]
    base = u["first"] - u["step"] * r["start_level"]
    if base < 0:
        raise RecipeError("upgrade.first 는 step × start_level 보다 커야 합니다.")
    costs = {i: (base, u["step"], u["seconds"]) for i in (h["weapon"], h["armor"])}
    costs.update({i: (sp["minerals"], 0, sp["seconds"]) for i in h["lab_upgrades"] + h.get("kit_upgrades", [])})
    upgx, pupx = table["UPGx"], table["PUPx"]
    pupx[:] = bytes(61 * 26) + bytes(61 * 12)
    for i, (first, step, seconds) in costs.items():
        upgx[i] = 0
        for column, value in enumerate((first, step, 0, 0, round(seconds * FRAMES), 0)):
            struct.pack_into("<H", upgx, 62 + column * 122 + i * 2, value)
        start = r["start_level"] if i in (h["weapon"], h["armor"]) else 0
        for p in range(4):
            pupx[p * 61 + i], pupx[732 + p * 61 + i] = start + (u["levels"] if start else 1), start
    tecx, ptex = table["TECx"], table["PTEx"]
    ptex[:] = bytes(len(ptex))
    for i in h["lab_techs"]:
        tecx[i] = 0
        for column, value in enumerate((sp["minerals"], 0, round(sp["seconds"] * FRAMES), 0)):
            struct.pack_into("<H", tecx, 44 + column * 88 + i * 2, value)
        for p in range(4):
            ptex[p * 44 + i] = 1
    table["UNIT"][:] = b"".join(
        struct.pack("<IHHHHHHBBBBIHHII", n + 1, x, y, unit, 0, 16, 3 if unit in (101, 214) else 7,
                    owner - 1, 100, 100, 100, 0, 0, 16 * safe, 0, 0)
        for n, (unit, x, y, owner, safe) in enumerate(plan.units()))


# --- 지형 검사와 꾸미기 ---

def dress(cli, plan, seed=11, want=110):
    """벽 위와 길가에 바위와 풀을 놓고 로케이션을 만든다. 길에는 걸을 수 있는 것만 놓는다."""
    rng = random.Random(seed)
    kinds, walk = scmap.group_terrain_name(terrain.TILESET), scmap.doodad_walk_table(terrain.TILESET)
    grid, pool = cli.tiles(0, 0, terrain.SIZE, terrain.SIZE), {}
    for d in cli.doodad_catalogue():
        if d["w"] * d["h"] <= 30 and (d["kind"].startswith("High") or walk.get(d["id"], {}).get("walk")):
            pool.setdefault(d["kind"], []).append(d)
    used = {(x // 32 + a, y // 32 + b) for unit, x, y, *_ in plan.units() if unit != 101 for a in range(-3, 4) for b in range(-3, 4)}
    lines = [terrain.bend(*link) for link in terrain.links(plan.sites)]

    def beside(x, y):
        """길 한가운데와 싸움터를 비켜난 바닥인가."""
        return (min(terrain.near(x, y, line) for line in lines) > 3.4
                and all(math.dist((x, y), s["at"]) > s["r"] - 2 for s in plan.sites))
    rows = []
    for _ in range(want * 40):
        if len(rows) >= want:
            break
        x, y = rng.randrange(1, terrain.SIZE - 7), rng.randrange(1, terrain.SIZE - 7)
        kind = kinds.get(grid[y][x] >> 4)
        if kind not in pool or not kind.startswith("High") and not beside(x + 1, y + 1):
            continue
        d = rng.choice(pool[kind])
        cells = {(x + i, y + j) for i in range(d["w"]) for j in range(d["h"])}
        if cells & used or any(b >= terrain.SIZE or a >= terrain.SIZE or kinds.get(grid[b][a] >> 4) != kind for a, b in cells):
            continue
        rows.append(f"doodad {x * 32 + d['w'] * 16} {y * 32 + d['h'] * 16} {d['id']} 0 1")
        used |= {(a + i, b + j) for a, b in cells for i in (-1, 0, 1) for j in (-1, 0, 1)}
    # 로케이션도 같은 묶음에 실어 한 번에 넣는다. 하나씩 넣으면 그때마다 맵을 열고 저장한다
    rows += [f"location {a} {b} {c} {d} 0 {name}" for name, (a, b, c, d) in plan.locations().items()]
    with tempfile.NamedTemporaryFile("w", suffix=".objects") as f:
        f.write(f"splash-objects 1\n{terrain.SIZE} {terrain.SIZE}\n" + "\n".join(rows) + "\n")
        f.flush()
        cli.edit("object", "paste", cli.path, "0", "0", f.name, "--install", cli.install)
    cli._tile_grid = None


def distances(cli, plan):
    """본진에서 거점까지 걷는 길이(타일)를 앞 거점마다 잰다. 막혔으면 오류."""
    grid, size = scmap.walk_grid(cli, terrain.TILESET, 0, 0, terrain.SIZE, terrain.SIZE), terrain.SIZE * 4
    # 유닛 몸집이 지나갈 폭이 있는 칸만 길로 본다
    wide = [[all(0 <= y + b < size and 0 <= x + a < size and grid[y + b][x + a] for a in (-3, 0, 3) for b in (-3, 0, 3))
             for x in range(size)] for y in range(size)]

    def flood(start):
        far, todo = {start: 0}, deque([start])
        while todo:
            x, y = todo.popleft()
            for near in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if 0 <= near[0] < size and 0 <= near[1] < size and wide[near[1]][near[0]] and near not in far:
                    far[near] = far[x, y] + 1
                    todo.append(near)
        return far
    spots = {s["id"]: tuple(round(v * 4) for v in plan.around(s)["gate"]) for s in plan.sites}
    home = tuple(v * 4 for v in PADS["arrive"])
    out = {}
    for key, start in {"home": home, **spots}.items():
        far = flood(start)
        for other, at in spots.items():
            if at not in far:
                raise RecipeError(f"길이 막혔습니다: {key} → {other}")
            out[key, other] = far[at] / 4
        out[key, "home"] = far[home] / 4
    shortcuts(plan, wide)
    return out


def shortcuts(plan, walk):
    """from 으로 잇지 않은 두 방이 벽 없이 이어지면 오류. 거점을 건너뛰고 갈 수 있게 된다."""
    size, hx, hy = terrain.SIZE * 4, *terrain.HOME
    owner, todo = {}, deque()
    for s in [{"id": "home"}, *plan.sites]:
        for y in range(size):
            for x in range(size):
                a, b = x / 4, y / 4
                inside = (abs(a - hx) <= terrain.HOME_HALF[0] and abs(b - hy) <= terrain.HOME_HALF[1] if s["id"] == "home"
                          else math.dist((a, b), s["at"]) <= s["r"])
                if inside and walk[y][x]:
                    owner[x, y] = s["id"]
                    todo.append((x, y))
    # 방에서 바깥으로 함께 번져 나가다가 만나는 두 방이 이어진 방이다
    linked = {frozenset((before, s["id"])) for s in plan.sites for before in s["from"] or ["home"]}
    while todo:
        x, y = todo.popleft()
        for near in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if not (0 <= near[0] < size and 0 <= near[1] < size and walk[near[1]][near[0]]):
                continue
            if near not in owner:
                owner[near] = owner[x, y]
                todo.append(near)
            elif owner[near] != owner[x, y] and frozenset((owner[near], owner[x, y])) not in linked:
                raise RecipeError(f"{owner[x, y]} 와 {owner[near]} 사이에 지름길이 생겼습니다. 두 방을 더 띄우거나 from 으로 이으세요.")


def ground_faults(cli, plan):
    """건물과 유닛 밑이 모두 걸을 수 있는 땅인지, 건물끼리 겹치지 않는지 본다."""
    tiles = scmap.tileset_tiles(cli, terrain.TILESET)
    grid, taken, out = cli.tiles(0, 0, terrain.SIZE, terrain.SIZE), {}, []
    for unit, x, y, owner, _safe in plan.units():
        s = plan.stats[str(unit)]
        if unit in (101, 214) or s["flyer"]:
            continue
        w, h = s["place_w"], s["place_h"]
        left, top = (x - w * 16) // 32, (y - h * 16) // 32
        for a in range(left, left + w):
            for b in range(top, top + h):
                if not tiles[grid[b][a]][1]:
                    out.append(f"{s['name']} ({a},{b}) P{owner}")
                # 인구 건물은 한자리에 겹쳐 놓는다. 자리를 아끼려는 것이고 게임에서도 겹친 채로 있다
                elif w > 1 and taken.setdefault((a, b), (unit, x, y)) != (unit, x, y):
                    out.append(f"겹침 {s['name']} ({a},{b}) P{owner}")
    for name in plan.locations():
        if name.startswith(("land-", "gate-", "arrive")):
            x0, y0, x1, y1 = (v // 32 for v in plan.locations()[name])
            bad = [(a, b) for a in range(x0, x1) for b in range(y0, y1) if not tiles[grid[b][a]][1]]
            if bad:
                out.append(f"로케이션 {name} {bad[0]}")
    return out


# --- 만들기 ---

def make_land(plan, path):
    """지형과 로케이션만 있는 맵을 만들고 거점 사이 길이를 돌려준다."""
    cli = scmap.new_map(path, terrain.SIZE, terrain.SIZE, terrain.TILESET, terrain.BASE, melee=False, install=install())
    terrain.draw(cli, plan.sites)
    scmap.scatter_tile_variants(cli, terrain.TILESET, random.Random(5), .5)
    faults = ground_faults(cli, plan)
    if faults:
        raise RecipeError("놓을 수 없는 자리가 있습니다: " + ", ".join(faults[:8]))
    dress(cli, plan)
    return distances(cli, plan)


def furnish(plan, path):
    """지형 맵에 사람, 글, 유닛, 능력치, 트리거를 넣는다."""
    cli, chk = scmap.Cli(path, install()), path + ".chk"
    try:
        cli.set_map_name(plan.say("title"), plan.say("description"))
        scmap.setup_usemap_players(cli, len(SEATS), [ALLY, FOE], plan.hero["race"], plan.foes["race"])
        cli.edit("player", "set", path, str(ALLY), "--race", plan.hero["race"], "--force", "2")
        cli.edit("player", "set", path, str(FOE), "--force", "3")
        for number, name in enumerate(plan.theme["forces"], 1):
            cli.edit("force", "set", path, str(number), "--name", name, "--random-allies", "off")
        cli.edit("force", "set", path, "4", "--name", " ", "--random-allies", "off")
        cli.edit("unitdef", "sync-weapons", path, install())
        for name, shown in plan.names().items():
            cli.edit("unitdef", "set", path, name, "--name", shown)
        cli.run("chk", path, chk)
        with open(chk, "rb") as f:
            sections = read_sections(f.read())
        fill_tables(sections, plan)
        with open(chk, "wb") as f:
            for name, body in sections:
                f.write(name.encode("latin1") + struct.pack("<i", len(body)) + body)
        os.unlink(path)
        cli.run("roundtrip", chk, path)
        cli.apply_triggers(plan.triggers())
        cli.apply_briefing(plan.briefing())
    finally:
        if os.path.exists(chk):
            os.unlink(chk)


def build(plan, out):
    """맵을 만들고 거점 사이 길이를 돌려준다. 다 된 뒤에만 out 자리에 놓는다."""
    work = os.path.abspath(out) + ".making.scx"
    try:
        lengths = make_land(plan, work)
        furnish(plan, work)
        os.replace(work, out)
        return lengths
    finally:
        if os.path.exists(work):
            os.unlink(work)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", nargs="?", help="만들 .scx 경로")
    p.add_argument("--unit", default="마린", help="키우는 유닛 (기본 마린)")
    p.add_argument("--foes", help="적 종족: 저그, 프로토스 (기본은 유닛마다 정해진 쪽)")
    p.add_argument("--theme", help="바꿀 글만 적은 JSON")
    p.add_argument("--rules", help="바꿀 수치만 적은 JSON. add_sites 로 거점을 더한다")
    p.add_argument("--extra", help="더 얹을 locations, units, names, triggers 를 적은 JSON")
    p.add_argument("--extra-triggers", help="맨 뒤에 붙일 트리거 글 파일")
    p.add_argument("--list-units", action="store_true", help="고를 수 있는 유닛을 보여 준다")
    p.add_argument("--show-state", action="store_true", help="거점마다 쓰는 스위치와 로케이션을 보여 준다")
    args = p.parse_args()
    stats = unit_table()
    if args.list_units:
        for row in load("units.json")["heroes"]:
            print(row["id"], row["label"], stats[str(row["id"])]["name"], "적: " + row["foes"], sep="\t")
        return
    plan = Plan(stats, args.unit, args.foes, args.theme, args.rules, args.extra, args.extra_triggers)
    if args.show_state:
        print(plan.state())
        return
    if not args.out or not args.out.lower().endswith(".scx"):
        raise RecipeError("만들 맵의 경로를 .scx 로 적어 주세요.")
    lengths = build(plan, args.out)
    print(f"{plan.labels['hero']} 키우기, 거점 {len(plan.sites)}곳 → {args.out}")
    print("본진에서 거점까지(타일):", ", ".join(f"{s['id']} {lengths['home', s['id']]:.0f}" for s in plan.sites))


if __name__ == "__main__":
    try:
        main()
    except (RecipeError, scmap.CliError) as e:
        sys.exit(f"오류: {e}")
