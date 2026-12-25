"""라운드마다 자리를 새로 뽑아 물량을 막는 맵을 만든다.

    python3 recipe.py out.scx [--cast 역할=유닛 ...] [--theme 내글.json] [--rounds N]
                              [--add 더할것.json] [--extra-triggers 더할것.txt]

SPLASH_CLI(splash-cli 경로)와 SC_INSTALL(StarCraft 설치 폴더)이 필요하다. 설계와 수치는 NOTES.md.
"""
import argparse
import itertools
import json
import os
import random
import re
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, *[os.pardir] * 5))
sys.path[:0] = [HERE, os.path.join(ROOT, "tools", "mapgen")]
import plan as P     # noqa: E402
import scmap         # noqa: E402
import terrain       # noqa: E402
from plan import RecipeError   # noqa: E402

PEOPLE = range(1, 5)
FOE, MERC, NEUTRAL = "Player 8", "Player 7", "Player 12"
HUMANS = ", ".join(f'"Player {p}"' for p in PEOPLE)
LANES = ("main", "side")
# 죽음 수를 변수로 쓰는 칸. 이 맵에 나타나지 않는 건물만 고른다.
# 사람마다 (Player 1~4 가 사람 번호)
SEAT, LAST, HERE_NOW, SAW, PAID = ("Zerg Hatchery", "Zerg Lair", "Zerg Hive", "Zerg Nydus Canal", "Zerg Hydralisk Den")
# 자리마다 (Player 1~4 가 자리 번호)
OWNER, LEVEL, PEND, DEPLOY, HELP, ALERT = ("Protoss Gateway", "Protoss Forge", "Protoss Pylon", "Protoss Assimilator",
                                           "Protoss Observatory", "Protoss Stargate")
# 맵 전체 (Player 8)
PHASE, ROUND, LIFE, HEADS, BAD, SETUP, READY, LOADED, LEAKED, DONE = (
    "Terran Barracks", "Terran Academy", "Terran Factory", "Terran Starport", "Terran Refinery", "Terran Armory",
    "Terran Engineering Bay", "Terran Supply Depot", "Terran Bunker", "Terran Science Facility")
FLAG = {"main": "Zerg Spire", "side": "Zerg Queen's Nest"}      # Player 8: 이번 주기에 굴에서 내보낸다
QUEUE = {"main": "Zerg Evolution Chamber", "side": "Zerg Defiler Mound"}   # Player 1~4: 역할 차례대로 나올 수
DRAW, PREP, FIGHT, REST = 1, 2, 3, 4
KIT_BEACONS, HELP_BEACON, LEVEL_BEACON = [194, 195, 196], 198, 199
MINE = 13
ALIVE = 24                    # 사람이 있다고 보는 남은 주기
TROOPS = ("flame", "guard", "gun", "gun_set", "walker", "medic", "ship", "bike", "rifle")
ENERGY = ("medic", "ship")    # 마나를 가득 채워 만드는 역할
PARTICLES = {"을": ("을", "를"), "를": ("을", "를"), "이": ("이", "가"), "가": ("이", "가"), "은": ("은", "는"), "는": ("은", "는"),
             "으로": ("으로", "로"), "로": ("으로", "로")}
ADDABLE = {"rounds", "kits", "theme", "units", "locations", "triggers"}


def install():
    path = os.environ.get("SC_INSTALL")
    if not path:
        raise RecipeError("SC_INSTALL 에 StarCraft 설치 폴더를 적어 주세요.")
    return path


def unit_table():
    out = subprocess.run([scmap.find_cli(), "unit-stats", install(), "--json"], capture_output=True, stdin=subprocess.DEVNULL)
    if out.returncode:
        raise RecipeError("설치본을 읽지 못했습니다: " + out.stderr.decode("utf-8", "replace").strip())
    return json.loads(out.stdout)


def with_particle(word, tail):
    """받침을 보고 조사를 고른다."""
    pair, code = PARTICLES[tail], ord(word[-1]) - 0xAC00 if word else -1
    final = code % 28 if 0 <= code < 11172 else 0
    return word + (pair[0] if final and not (pair[0] == "으로" and final == 8) else pair[1])


class Plan:
    def __init__(self, stats, swaps=None, theme=None, rounds=None, add=(), extra=()):
        self.stats, self.cast = stats, P.Cast(stats, swaps)
        self.rules, self.layout, self.theme = P.load("rules.json"), P.load("layout.json"), P.load("theme.json")
        self.seats, self.rounds = P.load("seats.json")["seats"], P.load("rounds.json")["rounds"]
        self.more_units, self.more_places, self.more_triggers = [], {}, []
        for name in add:
            self._add(P.load(os.path.abspath(name)))
        if theme:
            self._override(P.load(os.path.abspath(theme)))
        for name in extra:
            with open(name, encoding="utf-8") as f:
                self.more_triggers.append(f.read().strip())
        if rounds is not None:
            if not 3 <= rounds <= len(self.rounds):
                raise RecipeError(f"라운드 수는 3~{len(self.rounds)} 이어야 합니다. 더 늘리려면 --add 로 라운드를 더하세요.")
            # 앞뒤를 고르게 남긴다. 첫 라운드와 마지막 보스 라운드는 늘 들어간다
            n = len(self.rounds) - 1
            self.rounds = [self.rounds[round(i * n / (rounds - 1))] for i in range(rounds)]
        self.labels = {r: self.theme["units"].get(r) or row["label"] for r, row in self.cast.rows.items()}
        self._check()
        self.rounds = self.cast.fit(self.rounds)

    def _add(self, more):
        if set(more) - ADDABLE - {"_설명"}:
            raise RecipeError("더할 수 없는 항목입니다: " + ", ".join(sorted(set(more) - ADDABLE)))
        for row in more.get("rounds", []):
            at = row.get("before", len(self.rounds) + 1)      # 몇 라운드 앞에 넣을지. 없으면 맨 뒤
            self.rounds.insert(at - 1, {k: v for k, v in row.items() if k != "before"})
        for seat, kits in more.get("kits", {}).items():
            found = [s for s in self.seats if s["id"] == seat]
            if not found:
                raise RecipeError(f"모르는 자리입니다: {seat}")
            found[0]["kits"] += kits
        self.more_places.update(more.get("locations", {}))
        self.more_units += more.get("units", [])
        self.more_triggers += more.get("triggers", [])
        self._override(more.get("theme", {}))

    def _override(self, mine):
        for key, value in mine.items():
            if key == "_설명":
                continue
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
        if len(self.theme["players"]) != 4 or len(self.theme["forces"]) != 3:
            raise RecipeError("players 는 네 개, forces 는 세 개여야 합니다.")

    def _check(self):
        roles = set(self.cast.rows) | {"gun_set"}
        for seat in self.seats:
            if not 2 <= len(seat["kits"]) <= 3:
                raise RecipeError(f"{seat['id']} 자리의 부대는 2~3개여야 합니다.")
            for kit in seat["kits"]:
                if kit["id"] not in self.theme["kits"]:
                    raise RecipeError(f"테마의 kits 에 {kit['id']} 설명이 없습니다.")
                if set(kit["units"]) - roles:
                    raise RecipeError(f"{kit['id']} 부대에 모르는 역할이 있습니다: {set(kit['units']) - roles}")
        for i, row in enumerate(self.rounds, 1):
            if not row.get("main"):
                raise RecipeError(f"{i}라운드의 큰길이 비어 있습니다.")
            if row.get("say") and row["say"] not in self.theme["texts"]:
                raise RecipeError(f"테마의 texts 에 {row['say']} 가 없습니다.")
            for lane in LANES:
                if set(row.get(lane, {})) - set(P.FOES):
                    raise RecipeError(f"{i}라운드에 모르는 적 역할이 있습니다. 쓸 수 있는 역할: {', '.join(P.FOES)}")
        clash = set(self.more_places) & set(self.locations(False))
        if clash:
            raise RecipeError("이미 쓰는 로케이션 이름입니다: " + ", ".join(sorted(clash)))

    # --- 글 ---

    def say(self, text, /, **extra):
        text = self.theme[text] if text in self.theme and isinstance(self.theme[text], str) else text
        r = self.rules
        values = {**self.labels, "rounds": len(self.rounds), "life": r["life"], "help_price": r["help_price"],
                  "help_limit": r["help_limit"], "level_price": r["level_prices"][0], "rush": r["rush_after"], **extra}

        def fill(m):
            word, tail = m[1], m[2] or ""
            if word not in values:
                raise RecipeError(f"모르는 자리표시입니다: ${{{word}}}")
            value = str(values[word])
            return with_particle(value, tail) if tail else value
        # ${이름} 뒤에 바로 붙은 조사는 받침에 맞춰 바꾼다
        text = re.sub(r"\$\{(\w+)\}(?:(으로|로|을|를|이|가|은|는)(?![가-힣]))?", fill, text)
        if '"' in text:
            raise RecipeError("글에는 큰따옴표를 쓸 수 없습니다: " + text[:30])
        return text

    def line(self, text, /, **extra):
        return self.say(text, **extra).replace("\n", "\\r\\n")

    def seat_name(self, k):
        return self.say(self.theme["seats"][self.seats[k - 1]["id"]]["name"])

    def group_text(self, group, heads):
        return ", ".join(self.say("count", name=self.labels[r], n=P.scaled(r, n, heads, self.rules)) for r, n in group.items())

    # --- 자리 ---

    def slot_x(self, k):
        return self.layout["slots"][str(len(self.seats[k - 1]["kits"]))]

    def room(self, k, dx, dy):
        x, y = terrain.ROOMS[k - 1]
        return x + dx, y + dy

    def locations(self, more=True):
        def box(point, w, h=None):
            (x, y), h = point, w if h is None else h
            return tuple(round(v * 32) for v in (x - w, y - h, x + w, y + h))
        lay, out = self.layout, {"core": box(terrain.CORE, 4, 3.5)}
        for lane in LANES:
            out[f"nest_{lane}"] = box(terrain.NESTS[lane], 4)
            out[f"gap_{lane}"] = box(lay["gaps"][lane], 2.5, 5)
        for k in PEOPLE:
            out[f"post{k}"] = box(terrain.POSTS[k - 1], 3)
            out[f"desk{k}"] = box(self.room(k, *lay["desk"]), 1)
            for j, x in enumerate(self.slot_x(k), 1):
                out[f"kit{k}_{j}"] = box(self.room(k, x, lay["beacon_y"]), 1.5, 1)
                out[f"show{k}_{j}"] = box(self.room(k, x, lay["show_y"]), 2.5, 2)
            out[f"help{k}"] = box(self.room(k, *lay["help"]), 1.5, 1)
            out[f"level{k}"] = box(self.room(k, *lay["level"]), 1.5, 1)
        if more:
            out.update({n: tuple(round(v * 32) for v in b) for n, b in self.more_places.items()})
        return out

    def units(self):
        """미리 놓는 유닛: (번호, 가운데 픽셀 x, y, 주인)."""
        out, lay = [], self.layout

        def put(unit, x, y, owner):
            out.append((unit, round(x * 32), round(y * 32), owner))
        for p in PEOPLE:
            put(214, *self.room(p, *lay["desk"]), p)
            for x, y in lay["revealers"]:
                put(101, x, y, p)
            for k in PEOPLE:
                put(101, *self.room(k, 0, -1), p)
        put(214, 14, 62, 7)
        put(214, *terrain.NESTS["main"], 8)
        core = self.cast.id("core")
        put(core, terrain.CORE[0], terrain.CORE[1] + (.5 if self.stats[str(core)]["place_h"] % 2 else 0), 12)
        for k, seat in enumerate(self.seats, 1):
            for j, x in enumerate(self.slot_x(k)):
                put(KIT_BEACONS[j], *self.room(k, x, lay["beacon_y"]), 12)
                show = [r for r, pair in seat["kits"][j]["units"].items() for _ in range(P.amount(pair, 0))]
                for n, role in enumerate(show):
                    put(self.cast.id(role), *self.room(k, x - 2.1 + n % 4 * 1.4, lay["show_y"] - 1 + n // 4 * 1.4), 12)
            put(HELP_BEACON, *self.room(k, *lay["help"]), 12)
            put(LEVEL_BEACON, *self.room(k, *lay["level"]), 12)
        ids = {s["name"]: int(i) for i, s in self.stats.items()}
        for name, x, y, owner in self.more_units:
            if name not in ids:
                raise RecipeError(f"더할 유닛의 이름을 모르겠습니다: {name}")
            put(ids[name], x, y, owner)
        return out

    # --- 트리거 ---

    def create(self, owner, group, level, place, before=None):
        """그 레벨의 부대를 만드는 액션. before 를 주면 그 레벨보다 늘어난 만큼만 만든다."""
        out = []
        for role, pair in group.items():
            n = P.amount(pair, level) - (P.amount(pair, before) if before is not None else 0)
            if n <= 0:
                continue
            if role in ENERGY:
                out.append(f'Create Unit with Properties({owner}, "{self.cast.name(role)}", {n}, "{place}", 1)')
            else:
                out.append(f'Create Unit({owner}, "{self.cast.name(role)}", {n}, "{place}")')
        return out

    def triggers(self):
        self.out = []
        self.human_triggers()
        self.system_triggers()
        return scmap.TRIGGER_SEP.join(self.out + self.more_triggers + scmap.hyper_triggers(FOE))

    def add(self, owner, conditions, actions, keep=True):
        owner = owner if owner.startswith('"') else f'"{owner}"'
        rows = list(actions) + (["Preserve Trigger()"] if keep else [])
        if len(conditions) > 16 or len(rows) > 64:
            raise RecipeError("트리거 한 개에 들어갈 수 있는 줄을 넘었습니다.")
        self.out.append(f"Trigger({owner}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
                        + "\nActions:\n" + "".join(f"\t{a};\n" for a in rows) + "}")

    def show(self, text, /, **extra):
        return f'Display Text Message(Always Display, "{self.line(text, **extra)}")'

    def human_triggers(self):
        r, add, show, me = self.rules, self.add, self.show, '"Current Player"'
        man = self.cast.name("commander")
        add(HUMANS, ["Always()"], [setd("Current Player", HERE_NOW, ALIVE)])
        for p in PEOPLE:
            others = [q for q in PEOPLE if q != p]
            add(f"Player {p}", ["Always()"],
                [f'Set Alliance Status("Player {q}", Allied Victory)' for q in others]
                + [f'Set Alliance Status("{MERC}", Allied Victory)', f'Set Alliance Status("{FOE}", Enemy)']
                + [f'Run AI Script("+Vi{q - 1}")' for q in others]
                + [f'Create Unit({me}, "{man}", 1, "desk{p}")', f'Set Resources({me}, Set To, {r["start_minerals"]}, ore)',
                   f'Set Score({me}, Set To, {r["life"]}, Custom)', 'Leaderboard Computer Players(disabled)',
                   f'Leader Board Points("{self.line("board")}", Custom)', f'Set Mission Objectives("{self.line("objectives")}")',
                   'Center View("core")', show("start")], keep=False)
        add(HUMANS, ["Elapsed Time(At least, 3)", isd(FOE, LIFE, 0)], [show("defeat"), "Defeat()"], keep=False)
        add(HUMANS, [isd(FOE, DONE, 1)], [show("victory"), "Victory()"], keep=False)
        # 자리를 다시 뽑는 동안 지난 부대를 거둔다
        gone = [self.cast.name(t) for t in TROOPS] + [self.stats[str(MINE)]["name"]]
        add(HUMANS, [isd(FOE, PHASE, DRAW), atl("Current Player", SAW, 1)],
            [f'Remove Unit({me}, "{u}")' for u in gone] + [setd("Current Player", SAW, 0), setd("Current Player", PAID, 0)])
        # 새 자리 안내. SAW 가 0 인 동안 한 번에 다 보여 주고 마지막에 1 로 바꾼다
        fresh = [isd(FOE, PHASE, PREP), isd(FOE, SETUP, 0), isd("Current Player", SAW, 0)]
        for k in PEOPLE:
            for level in range(P.LEVELS):
                seat = dict(seat=self.seat_name(k), level=level)
                for p in PEOPLE:
                    add(HUMANS, fresh + [isd(f"Player {k}", OWNER, p), isd(f"Player {k}", LEVEL, level)],
                        [show("lineup", player=self.theme["players"][p - 1], **seat)])
                add(HUMANS, fresh + [isd(f"Player {k}", OWNER, 0), isd(f"Player {k}", LEVEL, level)], [show("lineup_merc", **seat)])
        known = set()
        for i, row in enumerate(self.rounds, 1):
            hints = [f"hint_{t}" for t in P.FOES[1:] if t not in known and (t in row["main"] or t in row.get("side", {}))]
            known |= {h[5:] for h in hints}
            tail = [show(h) for h in hints] + ([show("last")] if i == len(self.rounds) else [])
            tail += [show(self.theme["texts"][row["say"]])] if row.get("say") else []
            for heads in PEOPLE:
                text = dict(round=i, main=self.group_text(row["main"], heads), side=self.group_text(row.get("side", {}), heads))
                add(HUMANS, fresh + [isd(FOE, ROUND, i), isd(FOE, HEADS, heads)],
                    [show("round_side" if row.get("side") else "round", **text)] + tail)
        for k, seat in enumerate(self.seats, 1):
            kits = "\n".join(self.say("kit_line", n=j, text=self.say(self.theme["kits"][kit["id"]]))
                             for j, kit in enumerate(seat["kits"], 1))
            job = self.say(self.theme["seats"][seat["id"]]["job"])
            add(HUMANS, fresh + [isd("Current Player", SEAT, k)],
                [show("mine", seat=self.seat_name(k), job=job, kits=kits), f'Move Unit({me}, "{man}", All, "Anywhere", "desk{k}")',
                 f'Center View("desk{k}")', setd("Current Player", SAW, 1)])
        for k, seat in enumerate(self.seats, 1):
            self.room_triggers(k, seat, man)
        add(HUMANS, [isd(FOE, PHASE, FIGHT), isd("Current Player", SAW, 1)], [show("wave"), setd("Current Player", SAW, 2)])
        # 뚫렸다고 알린다. 같은 길은 한동안 다시 알리지 않는다
        for n, lane in enumerate(LANES, 1):
            hit = [f'Bring("{FOE}", "Men", "gap_{lane}", At least, 1)', isd(f"Player {n}", ALERT, 0)]
            add(HUMANS, hit, [show(f"leak_{lane}"), f'Minimap Ping("gap_{lane}")'])
            add(FOE, hit, [setd(f"Player {n}", ALERT, 150)])
            add(FOE, [atl(f"Player {n}", ALERT, 1)], [setd(f"Player {n}", ALERT, 1, "Subtract")])
        # 라운드를 막은 값
        for i in range(1, len(self.rounds)):
            money = r["income"] + r["income_step"] * i
            done = [isd(FOE, PHASE, REST), isd(FOE, ROUND, i), isd("Current Player", PAID, 0)]
            add(HUMANS, done, [f"Set Resources({me}, Add, {money}, ore)", show("pay", money=money), setd("Current Player", PAID, 1)])
        add(HUMANS, [isd(FOE, PHASE, REST), isd(FOE, LEAKED, 0), isd("Current Player", PAID, 1)],
            [f'Set Resources({me}, Add, {r["clean_bonus"]}, ore)', show("pay_clean", money=r["clean_bonus"])])
        add(HUMANS, [isd(FOE, PHASE, REST), isd("Current Player", PAID, 1)], [setd("Current Player", PAID, 2)])

    def room_triggers(self, k, seat, man):
        """막사 하나: 부대, 지원군, 자리 강화."""
        r, add, show, me, slot = self.rules, self.add, self.show, '"Current Player"', f"Player {k}"
        name = dict(seat=self.seat_name(k))
        mine = isd("Current Player", SEAT, k)
        on = lambda place: f'Bring({me}, "{man}", "{place}", At least, 1)'
        back = lambda place: f'Move Unit({me}, "{man}", All, "{place}", "desk{k}")'
        for j, kit in enumerate(seat["kits"], 1):
            spot = f"kit{k}_{j}"
            add(HUMANS, [mine, on(spot), atl(slot, DEPLOY, 1)], [show("kit_again"), back(spot)])
            for level in range(P.LEVELS):
                add(HUMANS, [mine, on(spot), atl(FOE, PHASE, PREP), atm(FOE, PHASE, FIGHT), isd(slot, DEPLOY, 0), isd(slot, LEVEL, level)],
                    self.create(me, kit["units"], level, f"post{k}")
                    + [setd(slot, DEPLOY, 1), back(spot), show("kit_done", **name), f'Center View("post{k}")', f'Minimap Ping("post{k}")'])
        for level in range(P.LEVELS):
            add(HUMANS, [mine, isd(FOE, PHASE, FIGHT), isd(slot, DEPLOY, 0), isd(slot, LEVEL, level)],
                self.create(me, seat["kits"][0]["units"], level, f"post{k}")
                + [setd(slot, DEPLOY, 1), show("kit_auto", **name), f'Center View("post{k}")'])
        spot, price = f"help{k}", r["help_price"]
        fight = [mine, on(spot), atl(FOE, PHASE, PREP), atm(FOE, PHASE, FIGHT)]
        add(HUMANS, fight + [atl(slot, HELP, r["help_limit"])], [show("help_out"), back(spot)])
        add(HUMANS, fight + [f"Accumulate({me}, At least, {price}, ore)"],
            [f"Set Resources({me}, Subtract, {price}, ore)", setd(slot, HELP, 1, "Add")]
            + self.create(me, {t: [n, 0] for t, n in seat["help"].items()}, 0, f"post{k}") + [show("help_done"), back(spot)])
        add(HUMANS, fight, [show("poor", price=price), back(spot)])
        spot = f"level{k}"
        build = [mine, on(spot), atl(FOE, PHASE, PREP), atm(FOE, PHASE, REST)]
        add(HUMANS, build + [atl(slot, PEND, 1)], [show("level_wait"), back(spot)])
        add(HUMANS, build + [atl(slot, LEVEL, P.LEVELS - 1)], [show("level_max", **name), back(spot)])
        for level, price in enumerate(r["level_prices"]):
            now = build + [isd(slot, LEVEL, level)]
            add(HUMANS, now + [f"Accumulate({me}, At least, {price}, ore)"],
                [f"Set Resources({me}, Subtract, {price}, ore)", setd(slot, PEND, 1), show("level_done", price=price, **name), back(spot)])
            add(HUMANS, now, [show("poor", price=price), back(spot)])

    def system_triggers(self):
        r, add = self.rules, self.add
        add(FOE, ["Always()"], [setd(FOE, PHASE, DRAW), setd(FOE, LIFE, r["life"]), f'Set Alliance Status("{MERC}", Enemy)']
            + [f'Set Alliance Status("Player {p}", Enemy)' for p in PEOPLE], keep=False)
        add(MERC, ["Always()"], [f'Set Alliance Status("{FOE}", Enemy)']
            + [f'Set Alliance Status("Player {p}", Allied Victory)' for p in PEOPLE], keep=False)
        for p in PEOPLE:
            add(FOE, [atl(f"Player {p}", HERE_NOW, 1)], [setd(f"Player {p}", HERE_NOW, 1, "Subtract")])
        # 도중에 나간 자리는 용병이 이어받는다
        for p, k in itertools.product(PEOPLE, PEOPLE):
            add(FOE, ["Elapsed Time(At least, 3)", isd(f"Player {p}", HERE_NOW, 0), isd(f"Player {k}", OWNER, p)],
                [f'Remove Unit("Player {p}", "Any unit")', setd(f"Player {k}", OWNER, 0), setd(f"Player {k}", DEPLOY, 0)])
        self.draw_triggers()
        # 용병은 빈자리에 바로 선다
        for k, seat in enumerate(self.seats, 1):
            for level in range(P.LEVELS):
                add(FOE, [atl(FOE, PHASE, PREP), atm(FOE, PHASE, FIGHT), isd(f"Player {k}", OWNER, 0), isd(f"Player {k}", DEPLOY, 0),
                          isd(f"Player {k}", LEVEL, level)],
                    self.create(f'"{MERC}"', seat["merc"], level, f"post{k}") + [setd(f"Player {k}", DEPLOY, 1)])
        # 모두 골랐으면 기다리지 않는다
        add(FOE, [isd(FOE, PHASE, PREP), isd(FOE, READY, 0), f"Countdown Timer(At least, {scmap.game_ticks(r['ready_wait']) + 1})"]
            + [atl(f"Player {k}", DEPLOY, 1) for k in PEOPLE],
            [setd(FOE, READY, 1), f"Set Countdown Timer(Set To, {scmap.game_ticks(r['ready_wait'])})"])
        add(FOE, [isd(FOE, PHASE, PREP), "Countdown Timer(At most, 0)"],
            [setd(FOE, PHASE, FIGHT), f"Set Countdown Timer(Set To, {scmap.game_ticks(r['rush_after'])})"])
        for i, row in enumerate(self.rounds, 1):
            for heads in PEOPLE:
                acts = [setd(f"Player {n}", QUEUE[lane], P.scaled(role, row.get(lane, {}).get(role, 0), heads, r))
                        for lane in LANES for n, role in enumerate(P.FOES, 1)]
                add(FOE, [isd(FOE, PHASE, FIGHT), isd(FOE, LOADED, 0), isd(FOE, ROUND, i), isd(FOE, HEADS, heads)], acts + [setd(FOE, LOADED, 1)])
        # 굴이 비면 한 무리를 내보낸다. 큰 적은 무리마다 하나씩 섞인다
        batch = r["batch"]
        for lane in LANES:
            nest, flag = f"nest_{lane}", isd(FOE, FLAG[lane], 1)
            add(FOE, [isd(FOE, PHASE, FIGHT), isd(FOE, LOADED, 1), f'Bring("{FOE}", "Men", "{nest}", At most, 2)'], [setd(FOE, FLAG[lane], 1)])
            for n, role in enumerate(P.FOES, 1):
                count = f"Player {n}", QUEUE[lane]
                spawn = lambda c: [f'Create Unit("{FOE}", "{self.cast.name(role)}", {c}, "{nest}")', setd(*count, c, "Subtract")]
                if role == "swarm":
                    for c in range(1, batch):
                        add(FOE, [flag, isd(*count, c)], spawn(c))
                    add(FOE, [flag, atl(*count, batch)], spawn(batch))
                else:
                    add(FOE, [flag, atl(*count, 1)], spawn(1))
            add(FOE, [flag], [f'Order("{FOE}", "Men", "{nest}", "core", attack)', setd(FOE, FLAG[lane], 0)])
        # 오래 끌면 남은 적이 본부로 달린다
        add(FOE, [isd(FOE, PHASE, FIGHT), "Countdown Timer(At most, 0)"],
            [f'Order("{FOE}", "Men", "Anywhere", "core", move)', f"Set Countdown Timer(Set To, {scmap.game_ticks(8)})"])
        for role in P.FOES:
            for n in ((5, 1) if role == "swarm" else (1,)):
                cost = n * r["leak"][role]
                add(FOE, [f'Bring("{FOE}", "{self.cast.name(role)}", "core", At least, {n})'],
                    [f'Remove Unit At Location("{FOE}", "{self.cast.name(role)}", {n}, "core")', setd(FOE, LIFE, cost, "Subtract"),
                     setd(FOE, LEAKED, 1)] + [f'Set Score("Player {p}", Subtract, {cost}, Custom)' for p in PEOPLE])
        clear = [isd(FOE, PHASE, FIGHT), isd(FOE, LOADED, 1), f'Command("{FOE}", "Men", At most, 0)', atl(FOE, LIFE, 1)] + [
            isd(f"Player {n}", QUEUE[lane], 0) for lane in LANES for n in range(1, len(P.FOES) + 1)]
        add(FOE, clear + [isd(FOE, ROUND, len(self.rounds))], [setd(FOE, DONE, 1), setd(FOE, PHASE, 0)])
        add(FOE, clear, [setd(FOE, PHASE, REST), f"Set Countdown Timer(Set To, {scmap.game_ticks(r['rest'])})"])
        # 쉬는 시간이 끝나면 강화를 적용하고 다시 뽑는다
        over = [isd(FOE, PHASE, REST), "Countdown Timer(At most, 0)"]
        for i in r["merc_growth"]:
            for k in PEOPLE:
                add(FOE, over + [isd(FOE, ROUND, i), isd(f"Player {k}", OWNER, 0)], [setd(f"Player {k}", PEND, 1)])
        for k, seat in enumerate(self.seats, 1):
            for level in range(P.LEVELS - 2, -1, -1):        # 높은 레벨부터 봐야 한 번에 두 단계가 오르지 않는다
                grown = [a for j, kit in enumerate(seat["kits"], 1)
                         for a in self.create(f'"{NEUTRAL}"', kit["units"], level + 1, f"show{k}_{j}", before=level)]
                add(FOE, over + [isd(f"Player {k}", LEVEL, level), atl(f"Player {k}", PEND, 1)],
                    grown + [setd(f"Player {k}", LEVEL, level + 1), setd(f"Player {k}", PEND, 0)])
        add(FOE, over, [f'Remove Unit("{MERC}", "Any unit")', setd(FOE, PHASE, DRAW), setd(FOE, LOADED, 0), setd(FOE, LEAKED, 0)]
            + [setd(f"Player {k}", PEND, 0) for k in PEOPLE])

    def draw_triggers(self):
        """자리 뽑기. 스물네 가지 순서에서 하나를 고르고, 지난 자리가 또 나온 사람이 있으면 다음 주기에 다시 뽑는다."""
        r, add = self.rules, self.add
        now = [isd(FOE, PHASE, DRAW), "Elapsed Time(At least, 8)"]
        add(FOE, now, [setd(f"Player {p}", SEAT, 0) for p in PEOPLE] + [setd(FOE, BAD, 0)]
            + [f'Set Switch("Switch {n}", randomize)' for n in range(1, 6)])
        for n, order in enumerate(itertools.permutations(PEOPLE)):
            bits = [f'Switch("Switch {b + 1}", {"set" if n >> b & 1 else "not set"})' for b in range(5)]
            add(FOE, now + bits, [setd(f"Player {p}", SEAT, k) for p, k in zip(PEOPLE, order)])
        for p, k in itertools.product(PEOPLE, PEOPLE):
            add(FOE, now + [atl(f"Player {p}", HERE_NOW, 1), isd(f"Player {p}", SEAT, k), isd(f"Player {p}", LAST, k)], [setd(FOE, BAD, 1)])
        add(FOE, now + [atl("Player 1", SEAT, 1), isd(FOE, BAD, 0)],
            [setd(FOE, PHASE, PREP), setd(FOE, SETUP, 1), setd(FOE, READY, 0), setd(FOE, HEADS, 0), setd(FOE, ROUND, 1, "Add"),
             f"Set Countdown Timer(Set To, {scmap.game_ticks(r['prep'])})"]
            + [setd(f"Player {k}", v, 0) for k in PEOPLE for v in (OWNER, DEPLOY, HELP)])
        fresh = isd(FOE, SETUP, 1)
        for p, k in itertools.product(PEOPLE, PEOPLE):
            add(FOE, [fresh, atl(f"Player {p}", HERE_NOW, 1), isd(f"Player {p}", SEAT, k)],
                [setd(f"Player {k}", OWNER, p), setd(f"Player {p}", LAST, k), setd(FOE, HEADS, 1, "Add")])
        add(FOE, [fresh, isd(FOE, ROUND, 1)], [f"Set Countdown Timer(Set To, {scmap.game_ticks(r['first_prep'])})"])
        add(FOE, [fresh], [setd(FOE, SETUP, 0)])

    def briefing(self):
        return scmap.briefing_text([self.line(t) for t in self.theme["briefing"]], self.line("objectives"), 7000,
                                   [(self.cast.name("swarm"), 0)])

    # --- 표 ---

    def names(self):
        """맵에 보이는 유닛 이름."""
        out = {self.cast.name(r): self.labels[r] for r in self.cast.rows}
        out[self.cast.name("gun_set")] = self.labels["gun"]
        out[self.stats[str(MINE)]["name"]] = self.say(self.theme["units"]["mine"])
        words = self.theme["beacons"]
        for n, unit in enumerate(KIT_BEACONS, 1):
            out[self.stats[str(unit)]["name"]] = self.say(words["kit"], n=n)
        out[self.stats[str(HELP_BEACON)]["name"]] = self.say(words["help"])
        out[self.stats[str(LEVEL_BEACON)]["name"]] = self.say(words["level"])
        return out

    def definitions(self):
        """유닛 번호 → (능력치, 무기마다 피해)."""
        out = {}
        for role in self.cast.rows:
            hit = self.cast.damage(role, self.rules)
            guns = {g: hit for g in self.cast.weapons(role)} if hit else {}
            for unit in {self.cast.id(role)} | ({30} if role == "gun" else set()):
                out[unit] = (self.rules["stats"][role], guns)
        return out


def isd(who, what, n):
    return f'Deaths("{who}", "{what}", Exactly, {n})'


def atl(who, what, n):
    return f'Deaths("{who}", "{what}", At least, {n})'


def atm(who, what, n):
    return f'Deaths("{who}", "{what}", At most, {n})'


def setd(who, what, n, how="Set To"):
    return f'Set Deaths("{who}", "{what}", {how}, {n})'


# --- CHK ---

def read_sections(blob):
    out, at = [], 0
    while at + 8 <= len(blob):
        name, size = blob[at:at + 4], struct.unpack_from("<i", blob, at + 4)[0]
        out.append([name.decode("latin1"), bytearray(blob[at + 8:at + 8 + size])])
        at += 8 + size
    return out


def fill_tables(sections, plan):
    """배치, 능력치, 생산·업그레이드·기술, 유닛 프리셋을 채운다. 나머지 섹션은 건드리지 않는다."""
    table = {name: body for name, body in sections}
    unix = table["UNIx"]
    for unit, (spec, guns) in plan.definitions().items():
        unix[unit] = 0
        struct.pack_into("<I", unix, 228 + unit * 4, spec["hp"] * 256)
        struct.pack_into("<H", unix, 228 * 5 + unit * 2, spec.get("shields", 0))
        unix[228 * 7 + unit] = spec["armor"]
        struct.pack_into("<H", unix, 228 * 8 + unit * 2, 24)             # 뽑는 건물이 없어 쓰이지 않는 값
        struct.pack_into("<HH", unix, 228 * 10 + unit * 2, 0, 0)
        struct.pack_into("<H", unix, 228 * 12 + unit * 2, 0)
        for gun, hit in guns.items():
            struct.pack_into("<HH", unix, 228 * 16 + gun * 2, hit, hit)
            struct.pack_into("<H", unix, 228 * 16 + 260 + gun * 2, 0)
    # 생산·업그레이드는 모두 막는다. 트리거가 만드는 유닛은 여기에 막히지 않는다(NOTES.md)
    puni = table["PUNI"]
    puni[:228 * 13], puni[228 * 13:] = bytes(228 * 13), b"\1" * (228 * 12)
    pupx = table["PUPx"]
    pupx[:61 * 26], pupx[61 * 26:] = bytes(61 * 26), b"\1" * (61 * 12)
    # 기술은 부대가 바로 쓰는 것만 연구된 채로 연다: 스팀팩, 마인, 시즈 모드, 디펜시브 매트릭스, 이레디에이트, 치료
    ptex, ready = table["PTEx"], (0, 3, 5, 6, 7, 34)
    one = bytes(int(i in ready) for i in range(44))
    ptex[:44 * 12], ptex[44 * 12:44 * 24] = one * 12, one * 12
    ptex[44 * 24:44 * 25], ptex[44 * 25:44 * 26], ptex[44 * 26:] = one, one, b"\1" * (44 * 12)
    # 프리셋 1: 마나를 가득 채운다
    table["UPRP"][:20] = struct.pack("<HHBBBBIHHI", 0, 8, 0, 100, 100, 100, 0, 0, 0, 0)
    table["UPUS"][0] = 1
    fixed = {101, 214}
    table["UNIT"][:] = b"".join(
        struct.pack("<IHHHHHHBBBBIHHII", n + 1, x, y, unit, 0, 16 * (owner == 12), 3 if unit in fixed else 7,
                    owner - 1, 100, 100, 100, 0, 0, 16 * (owner == 12), 0, 0)      # 16 은 무적. 본부와 견본
        for n, (unit, x, y, owner) in enumerate(plan.units()))


# --- 지형 ---

def dress(cli, plan, seed=9, want=80):
    """높은 땅과 길가에 두대드를 놓는다. 걷는 땅에는 걸을 수 있는 것만 놓는다."""
    import tempfile
    rng = random.Random(seed)
    kinds, walk = scmap.group_terrain_name(terrain.TILESET), scmap.doodad_walk_table(terrain.TILESET)
    grid, pool = cli.tiles(0, 0, terrain.W, terrain.H), {}
    for d in cli.doodad_catalogue():
        if d["w"] * d["h"] <= 30 and (d["kind"].startswith("High") or walk.get(d["id"], {}).get("walk")):
            pool.setdefault(d["kind"], []).append(d)
    used = {(x // 32 + a, y // 32 + b) for u, x, y, _o in plan.units() if u != 101 for a in range(-2, 3) for b in range(-2, 3)}
    rows = []
    for _ in range(want * 60):
        if len(rows) >= want:
            break
        x, y = rng.randrange(1, terrain.W - 7), rng.randrange(1, terrain.H - 7)
        kind = kinds.get(grid[y][x] >> 4)
        if kind not in pool or not kind.startswith("High") and rng.random() > .3:
            continue
        d = rng.choice(pool[kind])
        cells = {(x + i, y + j) for i in range(d["w"]) for j in range(d["h"])}
        if cells & used or any(kinds.get(grid[b][a] >> 4) != kind for a, b in cells):
            continue
        rows.append(f"doodad {x * 32 + d['w'] * 16} {y * 32 + d['h'] * 16} {d['id']} 0 1")
        used |= {(a + i, b + j) for a, b in cells for i in (-1, 0, 1) for j in (-1, 0, 1)}
    with tempfile.NamedTemporaryFile("w", suffix=".objects") as f:
        f.write(f"splash-objects 1\n{terrain.W} {terrain.H}\n" + "\n".join(rows) + "\n")
        f.flush()
        cli.edit("object", "paste", cli.path, "0", "0", f.name, "--install", cli.install)
    cli._tile_grid = None
    return len(rows)


def ground_check(cli, plan):
    """두 길이 본부까지 이어지는지, 놓은 유닛과 만드는 자리가 걸을 수 있는 땅인지 본다."""
    from collections import deque
    grid = scmap.walk_grid(cli, terrain.TILESET, 0, 0, terrain.W, terrain.H)

    def flood(x, y):
        far, todo = {(x, y): 0}, deque([(x, y)])
        while todo:
            x, y = todo.popleft()
            for a, b in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if 0 <= a < terrain.W * 4 and 0 <= b < terrain.H * 4 and grid[b][a] and (a, b) not in far:
                    far[a, b] = far[x, y] + 1
                    todo.append((a, b))
        return far
    home = flood(14 * 4, 62 * 4)
    lengths, faults = {}, []
    for lane, (x, y) in terrain.NESTS.items():
        if (x * 4, y * 4) not in home:
            raise RecipeError(f"{lane} 길이 본부까지 이어지지 않습니다.")
        lengths[lane] = round(home[x * 4, y * 4] / 4)
    # 막사끼리, 막사와 전장이 이어지면 고르는 유닛이 밖으로 나간다
    for k in PEOPLE:
        x, y = (round(v * 4) for v in plan.room(k, *plan.layout["desk"]))
        room = flood(x, y)
        if (14 * 4, 62 * 4) in room or any(tuple(round(v * 4) for v in plan.room(q, *plan.layout["desk"])) in room for q in PEOPLE if q != k):
            faults.append(f"{k}번 막사가 다른 곳과 이어짐")
        for name, (x0, y0, x1, y1) in plan.locations(False).items():
            if name in (f"desk{k}", f"help{k}", f"level{k}") or name.startswith((f"kit{k}_", f"show{k}_")):
                if ((x0 + x1) // 16, (y0 + y1) // 16) not in room:
                    faults.append(f"{name} 에 걸어갈 수 없음")
    for unit, x, y, owner in plan.units():
        if unit not in (101, 214) and not grid[min(y // 8, terrain.H * 4 - 1)][min(x // 8, terrain.W * 4 - 1)]:
            faults.append(f"{plan.stats[str(unit)]['name']} ({x // 32},{y // 32}) P{owner} 걸을 수 없는 땅")
    for k, (x, y) in enumerate(terrain.POSTS, 1):
        open_cells = sum(grid[b][a] for a in range(x * 4 - 16, x * 4 + 16) for b in range(y * 4 - 16, y * 4 + 16)
                         if (a, b) in home)
        if open_cells < 32 * 32 * .75:
            faults.append(f"{k}번 자리가 좁음 ({open_cells * 100 // 1024}%)")
    if faults:
        raise RecipeError("맵에 고칠 곳이 있습니다: " + ", ".join(faults[:8]))
    return lengths


# --- 만들기 ---

def build(plan, out):
    work = os.path.abspath(out) + ".making.scx"
    chk = work + ".chk"
    try:
        cli = scmap.new_map(work, terrain.W, terrain.H, terrain.TILESET, "High Dirt", melee=False, install=install())
        terrain.draw(cli)
        scmap.scatter_tile_variants(cli, terrain.TILESET, random.Random(3), .5)
        dress(cli, plan)
        lengths = ground_check(cli, plan)
        cli.set_map_name(plan.say("title"), plan.say("description"))
        scmap.setup_usemap_players(cli, len(PEOPLE), [7, 8], "terran", "zerg")
        cli.edit("player", "set", work, "7", "--race", "terran", "--slot", "computer", "--force", "2")
        cli.edit("player", "set", work, "8", "--race", "zerg", "--slot", "computer", "--force", "3")
        for n, name in enumerate(plan.theme["forces"], 1):
            cli.edit("force", "set", work, str(n), "--name", plan.say(name), "--random-allies", "off", "--randomize-start", "off")
        for name, box in plan.locations().items():
            cli.edit("location", "add", work, *map(str, box), "--name", name)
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
        return lengths
    finally:
        for path in (work, chk):
            if os.path.exists(path):
                os.unlink(path)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", nargs="?", help="만들 .scx 경로")
    p.add_argument("--cast", action="append", default=[], metavar="역할=유닛", help="역할의 유닛을 바꾼다 (여러 번 가능)")
    p.add_argument("--theme", help="바꿀 글만 적은 JSON")
    p.add_argument("--rounds", type=int, help="라운드 수를 줄인다 (3 이상)")
    p.add_argument("--add", action="append", default=[], help="라운드·부대·유닛·로케이션·트리거·글을 더 얹는 JSON (여러 번 가능)")
    p.add_argument("--extra-triggers", action="append", default=[], help="레시피 트리거 뒤에 붙일 트리거 글 파일 (여러 번 가능)")
    p.add_argument("--list-units", action="store_true", help="역할마다 고를 수 있는 유닛을 보여 준다")
    a = p.parse_args()
    if a.list_units:
        for role, spec in P.load("units.json")["roles"].items():
            print(role, spec["side"], ", ".join(f"{c[1]}({c[0]})" for c in spec["choices"]), sep="\t")
        return
    if not a.out or not a.out.lower().endswith(".scx"):
        raise RecipeError("만들 맵의 경로를 .scx 로 적어 주세요.")
    if any("=" not in c for c in a.cast):
        raise RecipeError("--cast 는 역할=유닛 꼴로 적어 주세요. 예: --cast swarm=히드라")
    plan = Plan(unit_table(), dict(c.split("=", 1) for c in a.cast), a.theme, a.rounds, a.add, a.extra_triggers)
    if not a.theme:
        print("알림: --theme 이 없어 예시 글을 그대로 씁니다. 맵마다 새로 써 주세요.", file=sys.stderr)
    lengths = build(plan, a.out)
    print(f"{len(plan.rounds)}라운드, 트리거 {len(plan.out)}개, 큰길 {lengths['main']}타일, 샛길 {lengths['side']}타일 → {a.out}")


if __name__ == "__main__":
    try:
        main()
    except (RecipeError, scmap.CliError) as e:
        sys.exit(f"오류: {e}")
