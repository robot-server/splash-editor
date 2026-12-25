"""네 사람이 길을 하나씩 맡아 떼로 오는 적을 막는 맵을 만든다.

    python3 recipe.py out.scx [--unit 히드라] [--leader 울트라] [--hordes 200] [--theme 내글.json]
                              [--add 더할것.json] [--extra-triggers 더할것.txt]

SPLASH_CLI(splash-cli 경로)와 SC_INSTALL(StarCraft 설치 폴더)이 필요하다. 설계와 수치는 NOTES.md.
"""
import argparse
import contextlib
import json
import os
import random
import re
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, *[os.pardir] * 5))
sys.path[:0] = [HERE, os.path.join(ROOT, "tools", "mapgen")]
import place     # noqa: E402
import scmap     # noqa: E402
import terrain   # noqa: E402
import waves     # noqa: E402

SEATS = range(1, 5)
FOE = "Player 8"
HUMANS = ", ".join(f'"Player {p}"' for p in SEATS)
# 죽음 수를 변수로 쓰는 칸. 이 맵에 나타나지 않는 유닛만 고른다
HERE_NOW = "Dark Swarm"        # 플레이어별: 자리에 사람이 있으면 1 이상
QUEUE = "Disruption Web"       # 플레이어별: 적이 나오는 곳에서 나올 부대 수
WAVE = "Dark Swarm"            # Player 8: 지금까지 나온 웨이브 번호
LIFE = "Disruption Web"        # Player 8: 남은 라이프
DONE = "Scanner Sweep"         # Player 8: 다 막았으면 1
HEADS = "Nuclear Missile"      # Player 8: 시작한 사람 수
RESCUED = "Terran Civilian"    # Player 8: 신전이 적을 쓸어 냈으면 1
ALERT = "Terran Bunker"        # 플레이어별: 길이 뚫렸다고 알린 뒤 쉬는 주기
STAY = ["Zerg Hatchery", "Zerg Lair", "Zerg Hive", "Zerg Nydus Canal", "Zerg Hydralisk Den",
        "Zerg Defiler Mound"]                     # 플레이어별: 그 비콘에 머문 주기
BOUGHT = ["Terran Barracks", "Terran Academy", "Terran Factory", "Terran Starport", "Terran Refinery",
          "Terran Armory"]                        # 플레이어별: 산 횟수
BEACONS = [196, 195, 194, 199, 198, 197]          # 비콘마다 종류가 달라야 이름을 따로 붙일 수 있다
ADDABLE = {"bosses", "shop", "theme", "defence", "locations", "units", "triggers"}
PARTICLES = {"를": ("을", "를"), "가": ("이", "가"), "는": ("은", "는"), "로": ("으로", "로")}
HORDE_RANGE = (20, 1000)


class RecipeError(Exception):
    pass


def load(name):
    with open(name if os.path.isabs(name) else os.path.join(HERE, "data", name), encoding="utf-8") as f:
        return json.load(f)


def particle(word, pair):
    code = ord(word[-1]) - 0xAC00 if word else -1
    final = code % 28 if 0 <= code < 11172 else 0
    return pair[0] if final and not (pair[0] == "으로" and final == 8) else pair[1]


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

    def __init__(self, stats, unit="저글링", leader=None, hordes=None, theme=None, add=(), extra=(), level="보통",
                 seed=1, shape=None, tileset=None):
        self.stats, self.rules = stats, load("rules.json")
        for word, table in ((shape, terrain.SHAPES), (tileset, terrain.PALETTES)):
            if word and word not in table:
                raise RecipeError(f"{word} 은(는) 없습니다. 고를 수 있는 것: " + ", ".join(table))
        look = random.Random(f"look-{seed}")
        picked = look.choice(sorted(terrain.SHAPES)), look.choice(sorted(terrain.PALETTES))
        self.seed, self.shape, self.tileset = seed, shape or picked[0], tileset or picked[1]
        self.ground, self.sites = terrain.Ground(f"{seed}-0", self.shape, self.tileset), None
        if level not in self.rules["levels"]:
            raise RecipeError("난이도는 " + ", ".join(self.rules["levels"]) + " 가운데 하나입니다.")
        self.rules.update(self.rules["levels"][level])
        self.roster, self.theme = load("units.json"), load("theme.json")
        self.stages, self.shop = load("stages.json")["bosses"], load("shop.json")["items"]
        self.more_units, self.more_places, self.more_triggers = [], {}, []
        self.hordes = self.rules["hordes"] if hordes is None else hordes
        if not HORDE_RANGE[0] <= self.hordes <= HORDE_RANGE[1]:
            raise RecipeError(f"부대 수는 {HORDE_RANGE[0]}~{HORDE_RANGE[1]} 이어야 합니다.")
        row = self.find(unit)
        boss = self.find(leader) if leader else self.by_id(row["leader"])
        self.unit, self.leader = row.get("twin", row["id"]), boss.get("twin", boss["id"])
        for name in add:
            self._add(load(os.path.abspath(name)))
        if theme:
            self._override(load(os.path.abspath(theme)))
        for name in extra:
            with open(name, encoding="utf-8") as f:
                self.more_triggers.append(f.read().strip())
        self.labels = {k: self.theme["labels"][k] or v
                       for k, v in (("unit", row["label"]), ("leader", boss["label"]))}
        self.sizes = waves.wave_sizes(self.hordes, self.rules)
        power = row.get("power", 1)
        self.rules["horde"]["dps"] *= power
        self.rules["horde"]["hp"] *= row.get("tough", 1 + (power - 1) / 3)
        self.horde_stats = waves.enemy_stats(stats, self.unit, self.rules["horde"])
        self.bosses = [b for row in self.stages for b in self._boss(row)]
        self.rules["boss_list"] = self.bosses
        self._check()

    def _add(self, more):
        """기본 목록 뒤에 더할 것을 붙인다. 이미 있는 것은 바꾸지 않는다."""
        if set(more) - ADDABLE - {"_설명"}:
            raise RecipeError("더할 수 없는 항목입니다: " + ", ".join(set(more) - ADDABLE))
        self.stages += more.get("bosses", [])
        self.shop += more.get("shop", [])
        self.rules["defence"].update(more.get("defence", {}))
        self.more_places.update(more.get("locations", {}))
        self.more_units += more.get("units", [])
        self.more_triggers += more.get("triggers", [])
        self._override(more.get("theme", {}))

    def _boss(self, row):
        """보스 목록 한 줄을 웨이브마다 나올 보스로 편다."""
        count = len(self.sizes)
        own = "unit" in row
        found = self.find(row["unit"]) if own else None
        unit = found.get("twin", found["id"]) if own else self.leader
        role = {**self.rules["boss"], **{k: row[k] for k in ("hp", "dps", "armor") if k in row}}
        stats = waves.enemy_stats(self.stats, unit, role)
        if row["when"] == "고비":
            when = [i for i in range(1, count + 1) if waves.is_crest(i, count, self.rules)]
        elif isinstance(row["when"], int) and 1 <= row["when"] <= count:
            when = [row["when"]]
        else:
            raise RecipeError(f"보스가 나올 때가 잘못됐습니다: {row['when']} (웨이브는 1~{count})")
        more = row.get("more_every", self.rules["boss_more"] if row["when"] == "고비" else 0)
        return [{"wave": i, "unit": unit, "label": found["label"] if own else None, "say": row.get("say"),
                 "count": row.get("count", 1) + (i // more if more else 0),
                 "life": row.get("life", self.rules["boss_life"]), **stats} for i in when]

    def _check(self):
        """함께 쓸 수 없는 것을 맵을 만들기 전에 거른다."""
        seen, guns = {}, {self.weapon(self.unit): self.unit}
        for b in self.bosses:
            spec = (b["hp"], b["damage"], b["armor"], b["life"])
            if seen.setdefault(b["unit"], spec) != spec:
                raise RecipeError(f"{self.name(b['unit'])} 보스의 능력치가 줄마다 다릅니다. 다른 유닛을 고르세요.")
            if b["unit"] == self.unit or guns.setdefault(self.weapon(b["unit"]), b["unit"]) != b["unit"]:
                raise RecipeError(f"{self.name(b['unit'])} 는 다른 적과 유닛이나 무기가 같아 능력치를 따로 줄 수 없습니다.")
        if len(self.shop) > len(BEACONS):
            raise RecipeError(f"상점 물건은 {len(BEACONS)}개까지입니다.")
        for item in self.shop:
            if item["id"] not in self.theme["shop"]:
                raise RecipeError(f"테마의 shop 에 {item['id']} 의 이름과 설명이 없습니다.")
            if isinstance(item["do"], str) and item["do"] not in ("sweep", "life", "call", "units"):
                raise RecipeError(f"상점에서 할 수 없는 일입니다: {item['do']}")
        clash = set(self.more_places) & set(self.place_names())
        if clash:
            raise RecipeError("이미 쓰는 로케이션 이름입니다: " + ", ".join(sorted(clash)))

    # --- 고르기 ---

    def by_id(self, number):
        return next(r for r in self.roster["enemies"] if r["id"] == number)

    def find(self, word):
        """번호, 영문 이름, 한국어 이름(앞부분만 적어도 된다)으로 유닛을 찾는다."""
        key = str(word).strip().lower().replace(" ", "")
        rows = [(r, [str(r["id"]), r["label"], self.name(r["id"]), self.name(r["id"]).split(" ", 1)[-1]])
                for r in self.roster["enemies"]]
        for test in (lambda n: n == key, lambda n: len(key) >= 2 and n.startswith(key)):
            hit = [r for r, names in rows if any(test(n.lower().replace(" ", "")) for n in names)]
            if hit:
                return hit[0]
        for group in self.roster["blocked"]:
            names = group["names"] + [str(i) for i in group["ids"]] + [self.name(i) for i in group["ids"]]
            names += [self.name(i).split(" ", 1)[-1] for i in group["ids"]]
            if any(n.lower().replace(" ", "").startswith(key) for n in names):
                raise RecipeError(f"'{word}' 은(는) 쓸 수 없습니다: {group['why']}.")
        raise RecipeError(f"'{word}' 을(를) 모르겠습니다. --list-units 로 고를 수 있는 유닛을 보세요.")

    def name(self, number):
        return self.stats[str(number)]["name"]

    def weapon(self, number):
        return waves.weapon_of(self.stats, number)[0]

    def _override(self, mine):
        for key, value in mine.items():
            if key not in self.theme:
                raise RecipeError(f"테마에 없는 항목입니다: {key}")
            if type(value) is not type(self.theme[key]):
                raise RecipeError(f"테마 항목의 꼴이 다릅니다: {key}")
            if isinstance(value, dict):
                for name, new in value.items():
                    old = self.theme[key].get(name)
                    self.theme[key][name] = {**old, **new} if isinstance(old, dict) else new
            else:
                self.theme[key] = value
        if len(self.theme["forces"]) != 2 or len(set(self.theme["forces"])) != 2:
            raise RecipeError("forces 는 서로 다른 이름 두 개여야 합니다.")

    # --- 글 ---

    def say(self, key, **extra):
        text = self.theme[key] if key in self.theme else key
        values = {**self.labels, "hordes": self.hordes, "total": self.hordes * waves.HORDE_SIZE, **extra}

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
        """트리거에 넣을 글. 줄바꿈과 색은 이스케이프로 적는다."""
        return self.say(key, **extra).replace("\n", "\\r\\n")

    def boss_name(self, boss):
        """보스 이름. 목록에서 따로 고른 보스는 테마 names 에 적은 이름이 먼저다."""
        own = self.theme["names"].get(self.name(boss["unit"]))
        return self.say("boss_name", boss=own or boss["label"] or self.labels["leader"])

    def goods(self, item):
        """상점 물건의 글에 채울 값."""
        values = {"price": item["price"], "limit": item["limit"], "amount": item.get("amount", ""),
                  "hordes_more": item.get("hordes", ""), "pay": item.get("pay", ""), "number": item.get("count", "")}
        text = self.theme["shop"][item["id"]]
        return {**values, "item": self.say(text["name"], **values), "text": self.say(text["text"], **values)}

    def objectives(self):
        lines = [self.say("shop_line", **self.goods(item)) for item in self.shop]
        return self.line("objectives", shop="\n".join(lines))

    # --- 자리 ---

    def units(self):
        """미리 놓는 유닛: (번호, 가운데 픽셀 x, y, 주인). settle 로 자리를 찾은 뒤에 부른다."""
        ids = {s["name"]: int(i) for i, s in self.stats.items()}
        out, g = [], self.ground

        def put(number, point, owner):
            out.append((number, round(point[0] * 32), round(point[1] * 32), owner))
        for seat in SEATS:
            mine = self.sites[seat]
            for name, x, y in mine["buildings"] + mine["troops"]:
                put(ids[name], (x, y), seat)
            for point in (g.nest, g.way("upper"), g.way("lower"), g.upper[1], g.lower[1], g.meet,
                          place.mix(g.meet, terrain.CORE, .7)):
                put(101, g.spot(point, seat), seat)
            for slot, point in enumerate(mine["shops"]):
                put(BEACONS[slot], point, seat)
            put(214, g.spot(g.meet, seat), seat)
        x, y = terrain.CORE
        put(175, (x - .5, y), 12)
        put(214, (x, 3), 8)
        for name, x, y, owner in self.more_units:
            if name not in ids:
                raise RecipeError(f"더할 유닛의 이름을 모르겠습니다: {name}")
            put(ids[name], (x, y), owner)
        return out

    def place_names(self):
        """레시피가 쓰는 로케이션 이름."""
        per_seat = ["nest", "upper", "lower", "view", "desk", "gate", "lane", "hall"]
        per_seat += [f"shop{slot + 1}_" for slot in range(len(self.shop))]
        return ["core"] + [f"{name}{seat}" for seat in SEATS for name in per_seat]

    def locations(self):
        """로케이션 이름 → 픽셀 상자. 더한 로케이션은 타일로 적는다."""
        def box(point, half, tall=None):
            x, y = point
            tall = half if tall is None else tall
            limit = terrain.SIZE * 32
            return tuple(min(limit, max(0, round(v * 32))) for v in (x - half, y - tall, x + half, y + tall))
        out, g = {"core": box(terrain.CORE, 5, 4)}, self.ground
        for seat in SEATS:
            for name, point, half in (("nest", g.nest, 4), ("upper", g.way("upper"), 4), ("lower", g.way("lower"), 4),
                                      ("view", g.meet, 1), ("gate", place.mix(g.meet, terrain.CORE, .5), 2.5)):
                out[f"{name}{seat}"] = box(g.spot(point, seat), half)
            out[f"desk{seat}"] = box(self.sites[seat]["desk"], 1)
            for slot, point in enumerate(self.sites[seat]["shops"]):
                out[f"shop{slot + 1}_{seat}"] = box(point, 1.5, 1)
            out[f"lane{seat}"] = tuple(round(v * 32) for v in g.area(g.zone, seat))
            out[f"hall{seat}"] = tuple(round(v * 32) for v in g.area(g.hall, seat))
        out.update({k: tuple(round(v * 32) for v in where) for k, where in self.more_places.items()})
        return out

    # --- 트리거 ---

    def triggers(self):
        r, unit = self.rules, self.name(self.unit)
        out = []

        def add(owner, conditions, actions, keep=False):
            owner = owner if owner.startswith('"') else f'"{owner}"'
            rows = list(actions) + (["Preserve Trigger()"] if keep else [])
            if len(conditions) > 16 or len(rows) > 64:
                raise RecipeError("트리거 한 개에 들어갈 수 있는 줄을 넘었습니다.")
            out.append(f"Trigger({owner}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
                       + "\nActions:\n" + "".join(f"\t{a};\n" for a in rows) + "}")

        def show(key, **extra):
            return f'Display Text Message(Always Display, "{self.line(key, **extra)}")'

        def wave_is(how, number):
            return f'Deaths("{FOE}", "{WAVE}", {how}, {number})'

        # 사람: 자리 표시와 시작
        add(HUMANS, ["Always()"], [f'Set Deaths("Current Player", "{HERE_NOW}", Set To, 4)'], keep=True)
        for p in SEATS:
            others = [q for q in SEATS if q != p]
            add(f"Player {p}", ["Always()"],
                [f'Set Alliance Status("Player {q}", Allied Victory)' for q in others]
                + [f'Set Alliance Status("{FOE}", Enemy)']
                + [f'Run AI Script("+Vi{q - 1}")' for q in others]
                + [f'Center View("view{p}")',
                   f'Set Resources("Current Player", Set To, {r["start_minerals"]}, ore)',
                   f'Set Deaths("{FOE}", "{LIFE}", Add, {r["life"]})',
                   f'Set Deaths("{FOE}", "{HEADS}", Add, 1)']
                + [f'Set Score("Player {q}", Add, {r["life"]}, Custom)' for q in SEATS]
                + [f'Set Mission Objectives("{self.objectives()}")',
                   'Leaderboard Computer Players(disabled)',
                   f'Leader Board Points("{self.line("board")}", Custom)', show("start")])
        # 사람: 끝
        add(HUMANS, ["Elapsed Time(At least, 5)", f'Deaths("{FOE}", "{LIFE}", At most, 0)'],
            [show("defeat"), "Defeat()"])
        add(HUMANS, [f'Deaths("{FOE}", "{DONE}", At least, 1)'], [show("victory"), "Victory()"])
        # 사람: 잡은 만큼 받는 광물. 큰 단위부터 바꿔 한 번에 127마리까지 처리한다
        score = self.stats[str(self.unit)]["destroy_score"]
        for bit in range(6, -1, -1):
            n = 1 << bit
            add(HUMANS, [f'Score("Current Player", Kills, At least, {score * n})'],
                [f'Set Score("Current Player", Subtract, {score * n}, Kills)',
                 f'Set Resources("Current Player", Add, {r["bounty"] * n}, ore)'], keep=True)
        # 사람: 안내
        add(HUMANS, ["Elapsed Time(At least, 20)"], [show("tower")])
        count, sent = len(self.sizes), 0
        lower = self.lower_from()
        for i, size in enumerate(self.sizes, 1):
            sent += size
            text = [show("wave", wave=i, size=size, count=size * waves.HORDE_SIZE, left=self.hordes - sent)]
            for b in self.bosses_at(i):
                text.append(f'Display Text Message(Always Display, "{self.boss_text(b)}")')
            if self.bosses_at(i + 1):
                text.append(show("next_boss"))
            if i == lower:
                text.append(show("lower"))
            if i == count:
                text.append(show("last"))
            add(HUMANS, [wave_is("Exactly", i)], text)
        # 사람: 어느 길이 뚫렸는지 알린다. 같은 길은 한동안 다시 알리지 않는다
        for p in SEATS:
            add(HUMANS, [f'Bring("{FOE}", "Men", "gate{p}", At least, 1)', f'Deaths("Player {p}", "{ALERT}", Exactly, 0)'],
                [show("leak", seat=self.theme["seats"][str(self.ground.clocks[p - 1])]), f'Minimap Ping("gate{p}")'], keep=True)
            add(FOE, [f'Bring("{FOE}", "Men", "gate{p}", At least, 1)', f'Deaths("Player {p}", "{ALERT}", Exactly, 0)'],
                [f'Set Deaths("Player {p}", "{ALERT}", Set To, 16)'], keep=True)
            add(FOE, [f'Deaths("Player {p}", "{ALERT}", At least, 1)'],
                [f'Set Deaths("Player {p}", "{ALERT}", Subtract, 1)'], keep=True)
        for slot, item in enumerate(self.shop):
            self.shop_triggers(add, show, slot, item)
        add(HUMANS, [f'Deaths("{FOE}", "{RESCUED}", At least, 1)'],
            [show("rescue", rescue=r["rescue_grant"]), 'Minimap Ping("core")',
             f'Set Resources("Current Player", Add, {r["rescue_grant"]}, ore)'])

        # 컴퓨터: 첫 무리까지 기다리는 시간
        add(FOE, ["Always()"], [f'Set Countdown Timer(Set To, {scmap.game_ticks(r["first_wait"])})',
                                *(f'Set Alliance Status("Player {p}", Enemy)' for p in SEATS)])
        # 컴퓨터: 웨이브. 네 길에 똑같이 보내고 빈 길은 바로 아래에서 치운다
        for i, size in enumerate(self.sizes, 1):
            crest = waves.is_crest(i, count, r)
            acts = [f'Set Deaths("{FOE}", "{WAVE}", Set To, {i})',
                    f'Set Countdown Timer(Set To, {scmap.game_ticks(r["crest_wait" if crest else "wave_wait"])})']
            for p in SEATS:
                acts.append(f'Set Deaths("Player {p}", "{QUEUE}", Add, {size})')
                if i > 1:
                    acts.append(f'Set Resources("Player {p}", Add, {r["wave_grant"]}, ore)')
                    acts.append(f'Order("{FOE}", "Men", "nest{p}", "core", attack)')
                for b in self.bosses_at(i):
                    acts.append(f'Create Unit("{FOE}", "{self.name(b["unit"])}", {b["count"]}, "nest{p}")')
            add(FOE, ["Elapsed Time(At least, 3)", "Countdown Timer(At most, 0)", wave_is("Exactly", i - 1)], acts)
        # 컴퓨터: 사람이 없는 길을 비운다. 도중에 나간 자리도 같다
        for p in SEATS:
            add(FOE, ["Elapsed Time(At least, 3)", f'Deaths("Player {p}", "{HERE_NOW}", Exactly, 0)'],
                [f'Set Deaths("Player {p}", "{QUEUE}", Set To, 0)', f'Remove Unit("Player {p}", "Any unit")',
                 *(f'Remove Unit At Location("{FOE}", "Any unit", All, "{zone}{p}")' for zone in ("lane", "hall"))], keep=True)
            add(FOE, [f'Deaths("Player {p}", "{HERE_NOW}", At least, 1)'],
                [f'Set Deaths("Player {p}", "{HERE_NOW}", Subtract, 1)'], keep=True)
        # 컴퓨터: 적이 나오는 곳에서 한 부대씩 나온다. 두 길은 번갈아 고른다
        add(FOE, ["Always()"], ['Set Switch("Switch 1", toggle)'], keep=True)
        for p in SEATS:
            ready = [f'Deaths("Player {p}", "{QUEUE}", At least, 1)',
                     f'Bring("{FOE}", "Men", "nest{p}", At most, {r["nest_room"]})',
                     f'Command("{FOE}", "Men", At most, {r["enemy_limit"]})']
            ways = [("upper", ['Switch("Switch 1", set)']),
                    ("upper", ['Switch("Switch 1", not set)', wave_is("At most", lower - 1)]),
                    ("lower", ['Switch("Switch 1", not set)', wave_is("At least", lower)])]
            # 앞 트리거가 줄인 대기열을 뒤 트리거가 또 줄이지 않도록 조건이 서로 겹치지 않는다
            for way, when in ways:
                add(FOE, ready + when,
                    [f'Create Unit("{FOE}", "{unit}", {waves.HORDE_SIZE}, "nest{p}")',
                     f'Set Deaths("Player {p}", "{QUEUE}", Subtract, 1)',
                     f'Order("{FOE}", "Men", "nest{p}", "{way}{p}", attack)'], keep=True)
            for way in ("upper", "lower"):
                add(FOE, [f'Bring("{FOE}", "Men", "{way}{p}", At least, 1)'],
                    [f'Order("{FOE}", "Men", "{way}{p}", "core", attack)'], keep=True)
        # 컴퓨터: 신전에 닿은 적은 라이프를 깎고 사라진다
        lost = {self.name(b["unit"]): b["life"] for b in self.bosses}
        for kind, n, cost in [(k, 1, v) for k, v in lost.items()] + [(unit, 20, 20), (unit, 5, 5), (unit, 1, 1)]:
            add(FOE, [f'Bring("{FOE}", "{kind}", "core", At least, {n})'],
                [f'Kill Unit At Location("{FOE}", "{kind}", {n}, "core")',
                 f'Set Deaths("{FOE}", "{LIFE}", Subtract, {cost})']
                + [f'Set Score("Player {p}", Subtract, {cost}, Custom)' for p in SEATS], keep=True)
        # 컴퓨터: 라이프가 많이 줄면 딱 한 번 적을 모두 쓸어 낸다. 기준은 시작한 사람 수에 맞춘다
        for n in SEATS:
            add(FOE, ["Elapsed Time(At least, 5)", f'Deaths("{FOE}", "{HEADS}", Exactly, {n})',
                      f'Deaths("{FOE}", "{LIFE}", At most, {round(n * r["life"] * r["rescue_at"])})',
                      f'Deaths("{FOE}", "{LIFE}", At least, 1)'],
                [f'Kill Unit("{FOE}", "Men")', f'Set Deaths("{FOE}", "{RESCUED}", Set To, 1)'])
        # 컴퓨터: 마무리. 길에서 멈춘 적이 남아 끝나지 않는 일을 막는다
        add(FOE, [wave_is("Exactly", count), "Countdown Timer(At most, 0)"],
            [f'Order("{FOE}", "Men", "Anywhere", "core", attack)',
             f"Set Countdown Timer(Set To, {scmap.game_ticks(20)})"], keep=True)
        add(FOE, [wave_is("Exactly", count), f'Command("{FOE}", "Men", At most, 0)']
            + [f'Deaths("Player {p}", "{QUEUE}", Exactly, 0)' for p in SEATS],
            [f'Set Deaths("{FOE}", "{DONE}", Set To, 1)'])
        return scmap.TRIGGER_SEP.join(out + self.more_triggers)

    def shop_triggers(self, add, show, slot, item):
        """비콘 하나. 올라가면 먼저 알려 주고, 세 주기 머물면 산 뒤 프로브를 비콘 밖으로 옮긴다."""
        stay, bought, words = STAY[slot], BOUGHT[slot], self.goods(item)
        for p in SEATS:
            me, place, now = f"Player {p}", f"shop{slot + 1}_{p}", f'"Player {p}", "{stay}"'
            here = f'Bring("{me}", "Protoss Probe", "{place}", At least, 1)'
            leave = [f'Set Deaths({now}, Set To, 0)', f'Move Unit("{me}", "Protoss Probe", All, "{place}", "desk{p}")']
            add(me, [f'Bring("{me}", "Protoss Probe", "{place}", Exactly, 0)', f'Deaths({now}, At least, 1)'],
                [f'Set Deaths({now}, Set To, 0)'], keep=True)
            add(me, [here], [f'Set Deaths({now}, Add, 1)'], keep=True)
            add(me, [here, f'Deaths({now}, Exactly, 1)'], [show("shop_info", **words)], keep=True)
            ready = [here, f'Deaths({now}, At least, 4)']
            add(me, ready + [f'Deaths("{me}", "{bought}", At least, {item["limit"]})'],
                leave + [show("shop_out", **words)], keep=True)
            add(me, ready + [f'Accumulate("{me}", At least, {item["price"]}, ore)'],
                [f'Set Resources("{me}", Subtract, {item["price"]}, ore)', f'Set Deaths("{me}", "{bought}", Add, 1)']
                + leave + self.effect(item, p) + [show("shop_done", **words)], keep=True)
            add(me, ready, leave + [show("shop_poor", **words)], keep=True)

    def effect(self, item, p):
        """산 물건이 하는 일."""
        do = item["do"]
        if do == "sweep":
            return [f'Kill Unit At Location("{FOE}", "Men", All, "lane{p}")']
        if do == "life":
            return [f'Set Deaths("{FOE}", "{LIFE}", Add, {item["amount"]})'] + [
                f'Set Score("Player {q}", Add, {item["amount"]}, Custom)' for q in SEATS]
        if do == "call":
            return [f'Set Deaths("Player {p}", "{QUEUE}", Add, {item["hordes"]})',
                    f'Set Resources("Player {p}", Add, {item["pay"]}, ore)']
        if do == "units":
            return [f'Create Unit("Player {p}", "{item["unit"]}", {item["count"]}, "desk{p}")']
        return [line.replace("${p}", str(p)) for line in do]

    def bosses_at(self, wave):
        return [b for b in self.bosses if b["wave"] == wave]

    def boss_text(self, boss):
        key = boss["say"]
        if key and key not in self.theme["texts"]:
            raise RecipeError(f"테마의 texts 에 {key} 가 없습니다.")
        return self.line(self.theme["texts"][key] if key else "boss", boss=self.boss_name(boss), count=boss["count"])

    def lower_from(self):
        """아랫길로도 오기 시작하는 웨이브."""
        return max(2, round(len(self.sizes) * self.rules["lower_path_from"]))

    def briefing(self):
        lines = [self.line(text) for text in self.theme["briefing"]]
        return scmap.briefing_text(lines, self.objectives(), 7000,
                                   [(self.name(self.unit), 0)])

    # --- 표 ---

    def names(self):
        """맵에 보이는 유닛 이름."""
        out = {k: self.say(v) for k, v in self.theme["names"].items()}
        out[self.name(self.unit)] = self.labels["unit"]
        for b in self.bosses:
            out[self.name(b["unit"])] = self.boss_name(b)
        for slot, item in enumerate(self.shop):
            out[self.name(BEACONS[slot])] = self.goods(item)["item"]
        return out

    def definitions(self):
        """유닛 번호 → 능력치와 무기 값."""
        ids = {s["name"]: int(i) for i, s in self.stats.items()}
        out = {}
        for name, d in self.rules["defence"].items():
            out[ids[name]] = {"weapons": {}, **d}
            if "damage" in d:
                s = self.stats[str(ids[name])]
                guns = {s["ground_weapon"], s["air_weapon"]} - {130}
                out[ids[name]]["weapons"] = {g: (d["damage"], d["bonus"]) for g in guns}
        for number, d in [(self.unit, self.horde_stats)] + [(b["unit"], b) for b in self.bosses]:
            s = self.stats[str(number)]
            parts = [number] + ([s["subunit1"]] if s["subunit1"] != 228 else [])
            guns = {self.stats[str(i)][k] for i in parts for k in ("ground_weapon", "air_weapon")} - {130}
            for i in parts:
                out[i] = {"hp": d["hp"], "shields": 0, "armor": d["armor"], "minerals": 0, "seconds": 1,
                          "weapons": {g: (d["damage"], 0) for g in guns}}
        return out


# --- CHK ---

def read_sections(blob):
    out, at = [], 0
    while at + 8 <= len(blob):
        name, size = blob[at:at + 4], struct.unpack_from("<i", blob, at + 4)[0]
        out.append([name.decode("latin1"), bytearray(blob[at + 8:at + 8 + size])])
        at += 8 + size
    return out


def fill_tables(sections, plan):
    """유닛 배치, 능력치, 생산 목록, 업그레이드를 채운다. 나머지 섹션은 건드리지 않는다."""
    table = dict((name, body) for name, body in sections)
    unix, frames = table["UNIx"], waves.FRAMES
    hp_at, sh_at, ar_at, time_at, ore_at, gas_at = 228, 228 * 5, 228 * 7, 228 * 8, 228 * 10, 228 * 12
    gun_at, bonus_at = 228 * 16, 228 * 16 + 260
    for number, d in plan.definitions().items():
        unix[number] = 0
        struct.pack_into("<I", unix, hp_at + number * 4, d["hp"] * 256)
        struct.pack_into("<H", unix, sh_at + number * 2, d["shields"])
        unix[ar_at + number] = d["armor"]
        struct.pack_into("<H", unix, time_at + number * 2, round(d["seconds"] * frames))
        struct.pack_into("<H", unix, ore_at + number * 2, d["minerals"])
        struct.pack_into("<H", unix, gas_at + number * 2, 0)
        for gun, (damage, bonus) in d["weapons"].items():
            struct.pack_into("<H", unix, gun_at + gun * 2, damage)
            struct.pack_into("<H", unix, bonus_at + gun * 2, bonus)
    ids = {s["name"]: int(i) for i, s in plan.stats.items()}
    kit = {ids[name] for name in plan.rules["defence"]}
    puni = table["PUNI"]
    puni[228 * 12:228 * 13] = bytes(int(i in kit) for i in range(228))
    puni[228 * 13:] = b"\1" * (228 * 12)
    upgx, pupx, chosen = table["UPGx"], table["PUPx"], plan.rules["upgrades"]
    for i in range(61):
        d = chosen.get(str(i))
        pupx[61 * 24 + i], pupx[61 * 25 + i] = int(d is not None), 0
        if d:
            upgx[i] = 0
            for column, value in enumerate((d["minerals"], 0, 0, 0, round(d["seconds"] * frames), 0)):
                struct.pack_into("<H", upgx, 62 + column * 122 + i * 2, value)
    pupx[61 * 26:] = b"\1" * (61 * 12)
    ptex = table["PTEx"]           # 기술은 하나도 쓰지 않으므로 모두 막고, 연구된 것도 지운다
    ptex[:44 * 26] = bytes(44 * 26)
    ptex[44 * 26:] = b"\1" * (44 * 12)
    table["UNIT"][:] = b"".join(
        struct.pack("<IHHHHHHBBBBIHHII", n + 1, x, y, unit, 0, 16 * (owner == 12),
                    3 if unit in (101, 214) else 7, owner - 1, 100, 100, 100, 0, 0, 0,
                    16 * (owner == 12), 0)      # 16 은 무적. 신전만 켠다
        for n, (unit, x, y, owner) in enumerate(plan.units()))


# --- 지형 ---

def dress(cli, plan, want=90):
    """언덕과 길가에 나무와 바위를 놓는다. 길에는 걸을 수 있는 것만 놓는다."""
    seed, tileset = f"dress-{plan.seed}", plan.ground.tileset
    rng = random.Random(seed)
    kinds, walk = scmap.group_terrain_name(tileset), scmap.doodad_walk_table(tileset)
    grid = cli.tiles(0, 0, terrain.SIZE, terrain.SIZE)
    pool = {}
    for d in cli.doodad_catalogue():
        high = d["kind"].startswith("High")
        if d["kind"] != terrain.PALETTES[plan.ground.palette][4] and d["w"] * d["h"] <= 30 and "Wall" not in d["kind"] and "Cliff" not in d["kind"]:
            if high or walk.get(d["id"], {}).get("walk"):
                pool.setdefault(d["kind"], []).append(d)
    used = {(x // 32 + dx, y // 32 + dy) for _u, x, y, _o in plan.units()
            for dx in range(-3, 4) for dy in range(-3, 4)}
    rows = []
    for _ in range(want * 40):
        if len(rows) >= want:
            break
        x, y = rng.randrange(1, terrain.SIZE - 7), rng.randrange(1, terrain.SIZE - 7)
        kind = kinds.get(grid[y][x] >> 4)
        if kind not in pool or not kind.startswith("High") and rng.random() > .25:
            continue
        d = rng.choice(pool[kind])
        cells = {(x + i, y + j) for i in range(d["w"]) for j in range(d["h"])}
        if not kind.startswith("High") and any(
                min(plan.ground.off_road(*plan.ground.back(c, s)) for s in SEATS) < 3 for c in cells):
            continue          # 길 한가운데는 비워 둔다
        if cells & used or any(kinds.get(grid[b][a] >> 4) != kind for a, b in cells):
            continue
        rows.append(f"doodad {x * 32 + d['w'] * 16} {y * 32 + d['h'] * 16} {d['id']} 0 1")
        used |= {(a + i, b + j) for a, b in cells for i in (-1, 0, 1) for j in (-1, 0, 1)}
    with tempfile.NamedTemporaryFile("w", suffix=".objects") as f:
        f.write(f"splash-objects 1\n{terrain.SIZE} {terrain.SIZE}\n" + "\n".join(rows) + "\n")
        f.flush()
        cli.edit("object", "paste", cli.path, "0", "0", f.name, "--install", cli.install)
    cli._tile_grid = None
    return len(rows)


@contextlib.contextmanager
def fixed_tiles(seed):
    """ISOM 붓이 고르는 바닥 그림도 지형 번호를 따르게 한다. 그래야 같은 번호가 같은 맵이 된다."""
    old = os.environ.get("SPLASH_SEED")
    os.environ["SPLASH_SEED"] = str(seed)
    try:
        yield
    finally:
        os.environ.pop("SPLASH_SEED")
        if old is not None:
            os.environ["SPLASH_SEED"] = old


def shape_land(plan, work, tries=30):
    """놓을 것이 다 들어가고 네 길의 조건이 같은 지형이 나올 때까지 뽑는다. 같은 seed 는 늘 같은 지형이다."""
    for i in range(tries):
        plan.ground = g = terrain.Ground(f"{plan.seed}-{i}", plan.shape, plan.tileset)
        cli = scmap.new_map(work, terrain.SIZE, terrain.SIZE, g.tileset, terrain.PALETTES[g.palette][1],
                            melee=False, install=install())
        g.draw(cli)
        try:
            plan.sites = place.settle(cli, g, plan.stats, len(plan.shop))
            scmap.scatter_tile_variants(cli, g.tileset, random.Random(f"tiles-{plan.seed}"), .5)
            cli._tile_grid = None
            dress(cli, plan)
            cli._tile_grid = None
            # 꾸민 뒤에도 길이 그대로인지 다시 본다
            size = {s["name"]: (s["place_w"], s["place_h"]) for s in plan.stats.values()}
            plan.sites["lengths"] = place.road_lengths(g, plan.sites, size, place.open_ground(cli, g))
            return cli
        except place.NoRoom as e:
            why = e
    raise RecipeError(f"지형을 {tries}번 뽑았지만 맞는 것이 없습니다({why}). --seed 를 바꿔 보세요.")


# --- 만들기 ---

def build(plan, out):
    """맵을 만든다. 고른 지형과 자리는 plan.ground, plan.sites 에 남는다."""
    work = os.path.abspath(out) + ".making.scx"
    chk = work + ".chk"
    try:
        with fixed_tiles(plan.seed):
            cli = shape_land(plan, work)
        cli.set_map_name(plan.say("title"), plan.say("description"))
        scmap.setup_usemap_players(cli, len(SEATS), [8], "protoss", race_of(plan.unit))
        for number, name in enumerate(plan.theme["forces"], 1):
            cli.edit("force", "set", work, str(number), "--name", plan.say(name), "--random-allies", "off")
        for name, (x0, y0, x1, y1) in plan.locations().items():
            cli.edit("location", "add", work, str(x0), str(y0), str(x1), str(y1), "--name", name)
        cli.edit("unitdef", "sync-weapons", work, install())
        for name, shown in plan.names().items():
            cli.edit("unitdef", "set", work, name, "--name", shown)
        cli.run("chk", work, chk)
        with open(chk, "rb") as f:
            sections = read_sections(f.read())
        fill_tables(sections, plan)
        with open(chk, "wb") as f:
            for name, body in sections:
                f.write(name.encode("latin1") + struct.pack("<i", len(body)) + body)
        os.unlink(work)
        cli.run("roundtrip", chk, work)
        cli.apply_triggers(plan.triggers())
        cli.apply_briefing(plan.briefing())
        os.replace(work, out)
    finally:
        for path in (work, chk):
            if os.path.exists(path):
                os.unlink(path)


def race_of(unit):
    return "zerg" if 35 <= unit < 60 else "protoss" if 60 <= unit < 89 else "terran"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", nargs="?", help="만들 .scx 경로")
    p.add_argument("--unit", default="저글링", help="몰려오는 적 (기본 저글링)")
    p.add_argument("--leader", help="고비에 나오는 보스 (기본은 적마다 정해진 짝)")
    p.add_argument("--hordes", type=int, help="길 하나에 오는 부대 수, 20~1000 (기본 100)")
    p.add_argument("--level", default="보통", help="난이도: 쉬움, 보통, 어려움 (기본 보통)")
    p.add_argument("--seed", type=int, help="지형 번호. 안 주면 만들 때마다 새로 뽑는다")
    p.add_argument("--shape", help="구도: " + ", ".join(terrain.SHAPES) + " (안 주면 지형 번호가 정한다)")
    p.add_argument("--tileset", help="타일셋: " + ", ".join(terrain.PALETTES) + " (안 주면 지형 번호가 정한다)")
    p.add_argument("--theme", help="바꿀 글만 적은 JSON")
    p.add_argument("--add", action="append", default=[], help="보스·상점·유닛·로케이션·트리거를 더 얹는 JSON (여러 번 가능)")
    p.add_argument("--extra-triggers", action="append", default=[], help="맨 뒤에 붙일 트리거 글 파일 (여러 번 가능)")
    p.add_argument("--list-units", action="store_true", help="고를 수 있는 적을 보여 준다")
    args = p.parse_args()
    stats = unit_table()
    if args.list_units:
        for row in load("units.json")["enemies"]:
            print(row["id"], row["label"], stats[str(row["id"])]["name"], sep="\t")
        return
    if not args.out or not args.out.lower().endswith(".scx"):
        raise RecipeError("만들 맵의 경로를 .scx 로 적어 주세요.")
    seed = random.SystemRandom().randrange(1, 100000) if args.seed is None else args.seed
    plan = Plan(stats, args.unit, args.leader, args.hordes, args.theme, args.add, args.extra_triggers, args.level,
                seed, args.shape, args.tileset)
    if not args.theme:
        print("알림: --theme 이 없어 예시 글을 그대로 씁니다. 맵마다 새로 써 주세요.", file=sys.stderr)
    build(plan, args.out)
    minutes = waves.length(plan.sizes, plan.rules) / 60
    print(f"{plan.labels['unit']} {plan.hordes}부대, 웨이브 {len(plan.sizes)}번, 약 {minutes:.0f}분 → {args.out}")
    g = plan.ground
    print(f"지형 --seed {seed} (구도 {g.shape}, 타일셋 {g.palette}), 길 길이(타일):",
          ", ".join(f"{s}번 {a}/{b}" for s, (a, b) in plan.sites["lengths"].items()))


if __name__ == "__main__":
    try:
        main()
    except (RecipeError, scmap.CliError) as e:
        sys.exit(f"오류: {e}")
