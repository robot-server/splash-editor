"""hunt-rpg 골격 검사. 원본 맵 없이 돈다.

    export SPLASH_CLI=... SC_INSTALL=...
    python3 test_recipe.py            # 모두 (2~3분)
    python3 test_recipe.py Play       # 트리거를 돌려 보는 검사만 (맵을 만들지 않음)
    python3 test_recipe.py Reject     # 망친 설계가 거절되는지
    python3 test_recipe.py Maps       # 맵을 만들어 보는 검사만
    python3 test_recipe.py Options    # 선택 항목만 (1분 안쪽)
    python3 test_recipe.py Table      # 유닛 표만 (몇 초)
"""
from __future__ import annotations

import ast
import contextlib
import copy
import hashlib
import io
import json
import math
import os
import re
import tempfile
import unittest

import balance
import design as D
import options as O
import recipe
import rules
import scmap
from rules import CHOOSING, CPS, HUNT, LOST, OUT, PLAYING, WON

EXAMPLES = os.path.join(recipe.HERE, "examples")
JUNGLE, FROST = (D.load(os.path.join(EXAMPLES, f"{n}.json")) for n in ("jungle", "frost"))
STATS = D.unit_stats()


# 사거리·속도·공격 속도·방어를 바꾸는 업그레이드. 누가 받는지는 check_buttons.py 의 표(OpenBW 에서 옮긴 것)로 본다
REACH_UP, SPEED_UP, OTHER_UP = {16, 30, 33}, {17, 27, 29, 34, 42, 53}, {28, 52}
INNATE_REACH = {"Fenix (Dragoon)"}                  # 업그레이드 없이 게임이 늘 더한다 (OpenBW weapon_max_range)
INNATE_SPEED = {"Fenix (Zealot)", "Hunter Killer (Hydralisk)", "Mojo (Scout)", "Artanis (Scout)"}   # update_unit_speed_upgrades


def takers():
    """업그레이드 번호 -> 받는 유닛 번호. check_buttons.py 는 부르면 맵을 찾으므로 표만 읽는다."""
    path = os.path.join(recipe.HERE, os.pardir, os.pardir, "scripts", "check_buttons.py")
    with open(path, encoding="utf-8") as f:
        return next(ast.literal_eval(n.value) for n in ast.parse(f.read()).body
                    if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "UUSE")


def gifts(name):
    """그 유닛이 받는, 처음부터 붙어 있어야 하는 업그레이드."""
    return {up for up, who in takers().items() if up in REACH_UP | SPEED_UP | OTHER_UP and STATS[name]["id"] in who}


def extra(name):
    with open(os.path.join(EXAMPLES, "more", name), encoding="utf-8") as f:
        return f.read()


class World:
    """트리거 글을 읽어 그대로 돌리는 작은 해석기. 위치는 로케이션 이름의 모음으로만 다룬다."""

    def __init__(self, design, players, more="", taken=()):
        self.g, self.players = design, list(players)
        self.slot = rules.slots(design, taken)
        self.now, self.deaths, self.score, self.ore = 0, {}, {}, {}
        self.seen, self.ended, self.gone = {p: [] for p in players}, {}, set()
        self.orders, self.enemy, self.safe, self.goal = [], set(), set(), {}
        self.units = []                                 # [주인, 유닛, 로케이션 모음]
        self.tied, self.healed = {"start"}, []          # near 가 붙어 있는 곳, 온몸을 채운 사람
        hold = lambda u, *where: self.units.append([D.KEEP, u, self.near(*where)])
        for c in design["classes"]:
            hold(rules.beacon(c), f"pad {c['id']}")
            hold(c["stages"][0]["unit"], f"show {c['id']}")
            for lab in D.labs_of(STATS, c):
                hold(lab, f"lab {c['id']}")
                if lab in D.POWERED:
                    hold("Protoss Pylon", f"lab {c['id']}")
        for good in O.goods(design):
            hold(good["unit"], f"shop {good['id']}")
        for name in O.signs(design):
            hold(name)
        for i, _ in enumerate(design["disks"], 1):
            hold(design["disk"]["unit"], f"disk {i}", f"air {i}")
        for g in design["ship"]["guards"]:
            self.units += [[D.SHIP, g["unit"], {"home"}] for _ in g["at"]]
        for b in design["bases"]:
            self.units.append([D.FOE, b["nest"], {f"base {b['id']}"}])
            for k, row in enumerate(b["buildings"], 1):
                where = {f"base {b['id']}"} | ({f"more {b['id']} {k}"} if len(row) > 3 else set())
                self.units += [[D.FOE, row[0], set(where)] for _ in range(row[1])]
        self.rules = {p: [] for p in range(1, 9)}
        for block in re.split(r"//-+//", rules.triggers(design, STATS, self.slot, more, taken)):
            head, rest = block.strip().split("){\nConditions:\n", 1)
            cond, act = rest.split("\nActions:\n")
            rule = [self.calls(cond), self.calls(act.rstrip().rstrip("}")), set()]
            for who in re.findall(r"Player (\d)", head):
                self.rules[int(who)].append(rule)

    def active(self, p):
        """게임이 동작을 들어주는 자리인가. 빈자리, 나간 사람, P9~P12 에 하는 일은 게임이 조용히 무시한다."""
        return p in (6, 7, 8) or p in self.players and p not in self.gone

    def leave(self, p):
        """도중에 나간다. 그 사람 트리거가 멈추고 유닛은 중립이 된다. 적어 둔 값은 옛것 그대로 읽힌다."""
        self.gone.add(p)
        for u in self.units:
            if u[0] == p:
                u[0] = 12
        return self.step(1)

    def near(self, *names):
        """그 자리를 품는 더 큰 로케이션까지."""
        if names == ("near",):
            return set(self.tied)
        out = set(names)
        for n in names:
            kind, _, rest = n.partition(" ")
            if kind in ("start", "evolve", "upgrade", "store", "wreck", "pad", "show", "lab", "shop", "shelf", "use"):
                out.add("home")
            if kind in ("shelf", "use"):
                out.add("bag")
            if kind == "spawn":
                out.add(f"base {rest}")
            if kind in ("disk", "air"):
                out |= {f"disk {rest}", f"air {rest}", f"base {self.g['disks'][int(rest) - 1]['base']}"}
        return out

    @staticmethod
    def calls(text):
        out = []
        for line in text.splitlines():
            if line.strip():
                m = re.match(r"\s*([\w ]+)\((.*)\);$", line)
                args = [a[1:-1] if a.startswith('"') else a.strip()
                        for a in re.findall(r'"(?:\\.|[^"\\])*"|[^,\s][^,]*', m[2])]
                out.append((m[1], args))
        return out

    def who(self, name, me):
        return me if name == "Current Player" else int(name.split()[-1])

    def find(self, owner, unit, where="Anywhere"):
        def fits(u):
            if u[0] != owner or not (where == "Anywhere" or where in u[2] or where == "near" and u[2] == self.tied):
                return False
            row = STATS[u[1]]
            if where.startswith("disk ") and row["flyer"]:
                return False                            # 공중을 뺀 로케이션
            men = bool(row["staredit_group"] & 8)
            return unit == "Any unit" or u[1] == unit or unit == "Men" and men
        return [u for u in self.units if fits(u)]

    def holds(self, me, name, a):
        if name == "Always":
            return True
        if name == "Elapsed Time":
            how, want, have = a[0], a[1], int(self.now / CPS / rules.TIMER)
        elif name == "Deaths":
            how, want, have = a[2], a[3], self.deaths.get((self.who(a[0], me), a[1]), 0)
        elif name == "Command":
            how, want, have = a[2], a[3], len(self.find(self.who(a[0], me), a[1]))
        elif name == "Bring":
            how, want, have = a[3], a[4], len(self.find(self.who(a[0], me), a[1], a[2]))
        elif name == "Accumulate":
            how, want, have = a[1], a[2], self.ore.get(self.who(a[0], me), 0)
        elif name == "Score":
            how, want, have = a[2], a[3], self.score.get(self.who(a[0], me), 0)
        else:
            raise AssertionError(f"모르는 조건 {name}")
        want = int(want)
        return {"At least": have >= want, "At most": have <= want, "Exactly": have == want}[how]

    @staticmethod
    def shift(table, key, how, n):
        old = table.get(key, 0)
        table[key] = n if how == "Set To" else old + n if how == "Add" else max(0, old - n)

    def act(self, me, name, a):
        who = self.who(a[0], me) if a and re.match(r"Current Player|Player \d", a[0]) else None
        if who and not self.active(who) or name == "Give Units to Player" and not self.active(self.who(a[1], me)):
            return
        if name == "Set Deaths":
            self.shift(self.deaths, (who, a[1]), a[2], int(a[3]))
        elif name == "Set Resources":
            self.shift(self.ore, who, a[1], int(a[2]))
        elif name == "Set Score":
            self.shift(self.score, who, a[1], int(a[2]))
        elif name == "Create Unit":
            self.units += [[who, a[1], self.near(a[3])] for _ in range(int(a[2]))]
        elif name in ("Remove Unit", "Remove Unit At Location", "Kill Unit"):
            found = self.find(who, a[1], a[3] if name.endswith("Location") else "Anywhere")
            for u in found[:int(a[2])] if name.endswith("Location") and a[2] != "All" else found:
                self.units.remove(u)
        elif name == "Move Location":
            self.tied = set(self.find(who, a[1], a[2])[0][2])
        elif name == "Modify Unit Hit Points" and a[4] == "Anywhere":
            self.healed.append(me)
        elif name == "Give Units to Player":
            found = self.find(who, a[2], a[4])
            for u in found if a[3] == "All" else found[:int(a[3])]:
                u[0] = self.who(a[1], me)
        elif name == "Move Unit":
            for u in self.find(who, a[1], a[3]):
                u[2] = self.near(a[4])
        elif name == "Order":
            self.orders.append(tuple(a))
            if a[4] == "move":
                for u in self.find(who, a[1], a[2]):
                    u[2] = self.near(a[3])
        elif name == "Set Alliance Status":
            (self.enemy.add if a[1] == "Enemy" else self.enemy.discard)((me, who))
        elif name == "Set Invincibility":
            self.safe.add(a[1])
        elif name == "Display Text Message":
            self.seen[me].append(a[1])
        elif name == "Set Mission Objectives":
            self.goal[me] = a[0]
        elif name in ("Victory", "Defeat"):
            self.ended.setdefault(me, name)
        elif name not in ("Preserve Trigger", "Run AI Script", "Run AI Script At Location", "Center View", "Minimap Ping",
                          "Leader Board Points", "Leaderboard Computer Players", "Wait", "Modify Unit Hit Points",
                          "Modify Unit Shield Points", "Modify Unit Energy"):
            raise AssertionError(f"모르는 동작 {name}")

    def step(self, seconds=0.0):
        for _ in range(max(1, round(seconds * CPS))):
            for p in [q for q in self.players if q not in self.gone] + [6, 7, 8]:
                for rule in self.rules[p]:
                    if p in rule[2] or not all(self.holds(p, *c) for c in rule[0]):
                        continue
                    if ("Preserve Trigger", []) not in rule[1]:
                        rule[2].add(p)
                    for a in rule[1]:
                        self.act(p, *a)
            self.now += 1
        return self

    # 놀이하는 손
    def our(self, key):
        return self.deaths.get((8, self.slot[key]), 0)

    def my(self, p, key):
        return self.deaths.get((p, self.slot[key]), 0)

    def have(self, p):
        return [u[1] for u in self.find(p, "Men")]

    def move(self, p, *where):
        for u in self.find(p, "Men"):
            u[2] = self.near(*where)
        return self.step(.2)

    def send(self, p, unit, *where):
        """그 유닛만 보낸다. 나머지는 제자리에 있다."""
        for u in self.find(p, unit):
            u[2] = self.near(*where)
        return self.step(.2)

    def kill(self, owner, unit, where="Anywhere"):
        for u in self.find(owner, unit, where):
            self.units.remove(u)
        return self.step(.2)

    def choose(self, picks):
        """{사람: 직업 id}. 추락 장면이 끝나 출발할 때까지 돌린다."""
        for p, c in picks.items():
            self.move(p, f"pad {c}")
        return self.step(10)

    def said(self, p, key, group=None):
        """그 글의 고정된 부분이 화면에 나왔는가."""
        text = self.g["text"][key] if not group else group
        bits = [rules.esc(b) for b in re.split(r"\{[^}]*\}", text) if len(b.strip()) > 2]
        return any(all(b in line for b in bits) for line in self.seen[p])


class Play(unittest.TestCase):
    def start(self, picks=None, design=JUNGLE, **kw):
        w = World(design, list(picks or {1: "gun"}), **kw).step(1)
        return w.choose(picks or {1: "gun"})

    def test_choosing_gives_the_unit_and_locks_the_class(self):
        w = World(JUNGLE, [1, 2]).step(1)
        self.assertEqual((w.have(1), w.my(1, "state")), (["Terran Civilian"], CHOOSING))
        w.move(1, "pad gun")
        self.assertEqual((w.have(1), w.my(1, "state")), (["Terran Marine"], PLAYING))
        w.move(2, "pad gun")
        self.assertEqual((w.have(2), w.my(2, "state")), (["Terran Civilian"], CHOOSING))
        self.assertFalse(w.find(7, "Terran Beacon", "pad gun"))
        self.assertEqual(w.our("phase"), 0)
        w.move(2, "pad blade").step(10)
        self.assertEqual(w.our("phase"), HUNT)
        self.assertFalse(w.find(7, "Terran Beacon"))
        self.assertTrue(w.said(1, "intro") and w.said(1, "first"))

    def test_nobody_fights_before_the_start(self):
        w = World(JUNGLE, [1, 2]).step(5)
        self.assertFalse(w.enemy)
        w.choose({1: "gun", 2: "wing"})
        self.assertTrue({(1, 8), (2, 8), (8, 1), (6, 8)} <= w.enemy)

    def test_idle_people_get_a_class(self):
        for design in (JUNGLE, FROST):
            people = list(range(1, design["players"] + 1))
            w = World(design, people).step(design["ship"]["choose_seconds"] + 3)
            self.assertEqual(w.our("phase"), HUNT)
            self.assertEqual(len({w.my(p, "class") for p in people}), len(people))
            self.assertTrue(all(len(w.have(p)) == 1 for p in people))

    def test_ship_lands(self):
        w = self.start()
        ship = JUNGLE["ship"]
        self.assertEqual(len(w.find(6, ship["unit"], "wreck")), 1)
        self.assertFalse(w.find(6, ship["flying"]))
        self.assertIn(ship["unit"], w.safe)

    def test_foes_grow_with_people(self):
        for people in ((1,), (1, 2, 3, 4)):
            w = self.start({p: c["id"] for p, c in zip(people, JUNGLE["classes"])})
            for b in JUNGLE["bases"]:
                for s in b["spawn"]:
                    have = len(w.find(8, JUNGLE["foes"][s["foe"]]["unit"], f"base {b['id']}"))
                    self.assertEqual(have, D.crowd(JUNGLE, s["cap"], len(people)), b["id"])

    def test_labs_are_lent_only_at_the_upgrade_spot(self):
        for design in (JUNGLE, FROST):
            for c in design["classes"]:
                w = self.start({1: c["id"]}, design)
                want = sorted(D.labs_of(STATS, c))
                mine = lambda: sorted(u[1] for u in w.units if u[0] == 1 and STATS[u[1]]["staredit_group"] & 16 and u[1] != "Protoss Pylon")
                self.assertEqual(mine(), [])
                w.move(1, "upgrade")
                self.assertEqual(mine(), want)
                w.move(1, "start")
                self.assertEqual(mine(), [])

    def test_points_and_evolution(self):
        for design in (JUNGLE, FROST):
            grow = design["growth"]
            for c in design["classes"]:
                w = self.start({1: c["id"]}, design)
                for k, need in enumerate(grow["evolve"], 1):
                    w.score[1] = need - 1
                    w.step(.3)
                    self.assertEqual(w.have(1), [c["stages"][k - 1]["unit"]])
                    w.score[1] = need
                    w.step(.3)
                    self.assertEqual(w.have(1), [c["stages"][k]["unit"]])
                    self.assertEqual(w.my(1, "state"), PLAYING)
                w.score[1] = 10 ** 7
                w.step(.3)
                self.assertEqual(w.ore[1], grow["points"])

    def test_walker_takes_all_disks_and_wins(self):
        for design in (JUNGLE, FROST):
            w = self.start({1: "gun"}, design)
            for i in range(1, len(design["disks"]) + 1):
                self.assertEqual((w.our("done"), w.our("phase")), (i - 1, HUNT))
                w.move(1, f"disk {i}")
                self.assertTrue(w.find(7, design["disk"]["unit"], "store"))
            w.step(.2)
            self.assertEqual(w.our("phase"), WON)
            w.step(rules.READ + 1)
            self.assertEqual(w.ended, {1: "Victory"})
            self.assertTrue(w.said(1, "won"))

    def test_flyer_needs_no_walker_left(self):
        w = self.start({1: "wing", 2: "gun"})
        w.move(1, "disk 1")
        self.assertEqual(w.our("done"), 0)
        w.kill(2, "Men").step(.3)
        w.move(1, "disk 1")
        self.assertEqual((w.my(2, "state"), w.our("done")), (OUT, 1))
        self.assertTrue(w.said(1, "wings") and w.said(2, "out"))

    def test_all_dead_loses_and_the_dead_share_the_win(self):
        w = self.start({1: "gun", 2: "blade"})
        w.kill(2, "Men")
        for i in range(1, 5):
            w.move(1, f"disk {i}")
        w.step(rules.READ + 1)
        self.assertEqual(w.ended, {1: "Victory", 2: "Victory"})
        w = self.start({1: "gun", 2: "blade"})
        w.kill(1, "Men")
        self.assertEqual(w.our("phase"), HUNT)
        w.kill(2, "Men").step(rules.READ + 1)
        self.assertEqual((w.our("phase"), w.ended), (LOST, {1: "Defeat", 2: "Defeat"}))

    def test_leaver_does_not_block(self):
        w = World(JUNGLE, [1, 2]).step(1)
        w.leave(2).choose({1: "gun"})                    # 고르기 전에 나가도 출발한다
        self.assertEqual((w.our("phase"), w.have(2)), (HUNT, []))
        w = self.start({1: "gun", 2: "blade"})           # 도중에 나간 사람을 산 사람으로 세지 않는다
        w.leave(2).kill(1, "Men").step(rules.READ + 1)
        self.assertEqual((w.our("phase"), w.ended), (LOST, {1: "Defeat"}))
        w = self.start({1: "wing", 2: "gun"})            # 걷는 사람이 나가면 나는 사람이 집는다
        w.leave(2).move(1, "disk 1")
        self.assertEqual(w.our("done"), 1)

    def test_any_seat_can_be_empty(self):
        for design in (JUNGLE, FROST, Options.SHOP, Options.SIGNAL):
            top, ids = design["players"], [c["id"] for c in design["classes"] if not D.flies(STATS, c)]
            for seats in [(p,) for p in range(1, top + 1)] + [(2, top), tuple(range(2, top + 1))]:
                w = self.start(dict(zip(seats, ids)), design)
                self.assertEqual((w.our("phase"), w.our("heads")), (HUNT, len(seats)), seats)
                for p in seats[1:]:
                    w.leave(p)
                self.assertEqual(w.our("phase"), HUNT)
                for i in range(1, len(design["disks"]) + 1):
                    w.move(seats[0], f"disk {i}")
                self.assertEqual(w.step(rules.READ + 1).ended, {seats[0]: "Victory"}, seats)
                w = self.start(dict(zip(seats, ids)), design)
                for p in seats:
                    w.kill(p, "Men")
                self.assertEqual(w.step(rules.READ + 1).ended, dict.fromkeys(seats, "Defeat"), seats)

    def test_values_about_everyone_live_in_a_computer_seat(self):
        # 남의 칸은 빈자리이거나 나간 사람일 수 있어 적어도 무시되고, 읽으면 옛 값이다
        for design in (JUNGLE, FROST, Options.SHOP, Options.SIGNAL):
            text = rules.triggers(design, STATS, rules.slots(design))
            self.assertEqual(set(re.findall(r'Deaths\("([^"]+)"', text)), {"Current Player", rules.SYS})

    def test_nest_stops_the_spawn(self):
        w, b = self.start(), JUNGLE["bases"][0]
        unit, cap = JUNGLE["foes"][b["spawn"][0]["foe"]]["unit"], b["spawn"][0]["cap"]
        w.kill(8, unit, f"base {b['id']}").step(b["spawn"][0]["every"] * (cap + 3))
        self.assertEqual(len(w.find(8, unit, f"base {b['id']}")), cap)       # 다시 차되 넘치지 않는다
        w.kill(8, b["nest"], f"base {b['id']}").kill(8, unit, f"base {b['id']}")
        w.step(60)
        self.assertEqual(len(w.find(8, unit, f"base {b['id']}")), 0)
        self.assertTrue(w.said(1, "nest_down"))

    def test_raids_come_and_stop_with_the_nest(self):
        w = self.start()
        first = min(b["raid"] for b in JUNGLE["bases"] if b.get("raid") is not None)
        w.step(max(first, JUNGLE["raid"]["first"]) + JUNGLE["raid"]["every"] + 20)
        self.assertTrue([o for o in w.orders if o[4] == "attack" and o[3] == "home"])
        self.assertTrue(w.said(1, "raid"))

    def test_helper_grows_while_posts_stand(self):
        for design in (JUNGLE, FROST):
            cls = next(c for c in design["classes"] if "support" in c)
            w = self.start({1: cls["id"]}, design)
            before = w.score.get(1, 0)
            w.step(10)
            self.assertAlmostEqual(w.score[1] - before, 10 * cls["support"]["xp"], delta=2 * cls["support"]["xp"])
            w.kill(6, design["ship"]["posts"]["unit"])
            before = w.score[1]
            w.step(10)
            self.assertEqual(w.score[1], before)

    def test_every_base_says_what_lives_there(self):
        for design in (JUNGLE, FROST):
            w = self.start({1: "gun"}, design)
            for b in design["bases"]:
                w.move(1, f"base {b['id']}")
                self.assertTrue(w.said(1, None, design["text"]["bases"][b["id"]]["hint"]), b["id"])
            self.assertTrue(w.goal[1])
            self.assertFalse([t for t in w.seen[1] if re.search(r"\{\w", t)])

    def test_extra_triggers_keep_the_game(self):
        w = self.start(more=extra("cache.txt"), taken=["Uraj Crystal"])
        w.units.append([7, "Uraj Crystal", {"cache"}])
        w.move(1, "cache").step(1)
        self.assertEqual(w.ore[1], 1)                    # 한 번만 준다
        self.assertFalse(w.find(7, "Uraj Crystal"))
        w = self.start(more=extra("last-wave.txt"))
        big = len(w.find(8, "Zerg Ultralisk"))
        for i in (1, 2, 3):
            w.move(1, f"disk {i}")
        self.assertEqual(len(w.find(8, "Zerg Ultralisk")), big + 2)
        w.move(1, "disk 4").step(rules.READ + 1)
        self.assertEqual(w.ended, {1: "Victory"})


def trigger_print(design):
    """트리거와 브리핑의 지문. 습격 트리거끼리는 만들 때마다 차례가 바뀌어 줄을 세워 센다."""
    text = rules.triggers(design, STATS, rules.slots(design)) + "//-//" + rules.briefing(design)
    return hashlib.sha256("\n".join(sorted(b.strip() for b in re.split(r"//-+//", text))).encode()).hexdigest()[:16]


class Options(unittest.TestCase):
    """선택 항목. 끄면 그대로이고, 켜면 뼈대를 건드리지 않고 하나씩 는다."""

    SHOP, SIGNAL = (O.merge(d, D.load(os.path.join(EXAMPLES, "more", f"{n}.json"))) for d, n in ((JUNGLE, "shop"), (FROST, "signal")))
    ORB, GUARD = "Protoss Dark Archon", "Protoss Dragoon"

    def start(self, picks=None, design=None, ore=0):
        w = World(design or self.SHOP, list(picks or {1: "gun"})).step(1).choose(picks or {1: "gun"})
        w.ore = {p: ore for p in w.players}
        return w

    def test_off_is_the_same_as_before(self):
        # 선택 항목이 없던 때의 코드로 뽑은 지문이다. 뼈대나 예시를 일부러 고쳤을 때만 새로 적는다
        for design, want in ((JUNGLE, "cc88c7238866e83f"), (FROST, "4acdde13f7f20ad2")):
            self.assertEqual(trigger_print(design), want)
            self.assertFalse(O.slots(design) or O.units(design) or O.spots(design) or O.lines(design))

    def test_buying_costs_upgrade_points_and_not_experience(self):
        w = self.start(ore=7)
        w.score[1] = 1000
        w.move(1, "shop orb").step(3)
        self.assertEqual((len(w.find(1, self.ORB, "shelf")), w.ore[1], w.my(1, "owed"), w.score[1]), (1, 4, 3, 1000))
        self.assertIn(self.ORB, w.safe)
        for want in ((2, 1), (2, 1)):                       # 나갔다 와야 또 사고, 두 개가 끝이다
            w.send(1, "Terran Marine", "start").send(1, "Terran Marine", "shop orb").step(1)
            self.assertEqual((len(w.find(1, self.ORB)), w.ore[1]), want)
        self.assertTrue(w.said(1, None, self.SHOP["options"]["supplies"]["text"]["full"]))
        w = self.start(ore=2)
        w.move(1, "shop orb").step(3)
        self.assertEqual((w.find(1, self.ORB), w.ore[1]), ([], 2))
        self.assertEqual(sum("부족합니다" in t for t in w.seen[1]), 1)

    def test_nothing_comes_out_nothing_is_paid(self):
        w = self.start(ore=9)
        make = w.act
        w.act = lambda me, name, a: None if name == "Create Unit" and a[1] == self.ORB else make(me, name, a)
        w.move(1, "shop orb").step(2)
        self.assertEqual((w.ore[1], w.my(1, "owed")), (9, 0))
        w.act = make
        w.move(1, "start").move(1, "shop orb").step(1)
        self.assertEqual((w.ore[1], len(w.find(1, self.ORB))), (6, 1))

    def test_orb_heals_from_anywhere_and_then_rests(self):
        w = self.start({1: "gun", 2: "blade"}, ore=6)
        for _ in range(2):
            w.send(1, "Terran Marine", "shop orb").step(1).send(1, "Terran Marine", "base nw")
        w.send(1, self.ORB, "use")
        self.assertEqual((w.healed, len(w.find(1, self.ORB, "shelf"))), ([1], 1))        # 둘을 함께 보내도 하나만 쓴다
        w.send(1, self.ORB, "use")
        self.assertEqual((w.healed, len(w.find(1, self.ORB))), ([1], 1))
        self.assertTrue(w.said(1, None, self.SHOP["options"]["supplies"]["text"]["rest"]))
        w.step(self.SHOP["options"]["supplies"]["rest"]).send(1, self.ORB, "use")
        self.assertEqual((w.healed, w.find(1, self.ORB)), ([1, 1], []))

    def test_goods_stay_in_the_bag(self):
        w = self.start(ore=3)
        w.move(1, "shop orb").step(1).send(1, "Terran Marine", "start")
        for spot in ("disk 1", "upgrade", "base north"):
            w.send(1, self.ORB, spot)
            self.assertEqual((len(w.find(1, self.ORB, "shelf")), w.our("done"), w.my(1, "lab")), (1, 0, 0))

    def test_only_the_hero_counts(self):
        """동료는 디스크를 못 줍고, 강화소를 못 열고, 물건을 못 산다. 떨어지면 곁으로 온다."""
        w = self.start(ore=9)
        w.move(1, "shop guard").step(1)
        self.assertEqual((len(w.find(1, self.GUARD)), w.ore[1]), (1, 6))
        steps, w.step = w.step, lambda s=0: w                # 곁으로 불려 오기 전의 한순간을 본다
        for spot in ("disk 1", "upgrade", "shop orb"):
            w.send(1, "Terran Marine", "base north")
            w.send(1, self.GUARD, spot)
            steps(.1)
            self.assertEqual((w.our("done"), w.my(1, "lab"), w.ore[1]), (0, 0, 6), spot)
            self.assertEqual(w.find(1, self.GUARD)[0][2], w.find(1, "Terran Marine")[0][2])
            # 부르지 않는 거리 안에서 영웅은 옆에 서 있고 동료만 밟았을 때
            w.send(1, self.GUARD, spot)
            w.find(1, self.GUARD)[0][2].add("near")
            steps(.5)
            self.assertIn(spot, w.find(1, self.GUARD)[0][2])
            self.assertEqual((w.our("done"), w.my(1, "lab"), w.ore[1], w.said(1, "upgrade")), (0, 0, 6, False), spot)
        w.step = steps
        w.send(1, "Terran Marine", "disk 1")
        self.assertEqual(w.our("done"), 1)
        w.send(1, "Terran Marine", "upgrade")
        self.assertEqual(w.my(1, "lab"), 1)
        w.send(1, "Terran Marine", "start")
        self.assertEqual(w.my(1, "lab"), 0)

    def test_followers_of_two_people_do_not_mix(self):
        w = self.start({1: "gun", 2: "blade"}, ore=3)
        w.move(1, "shop guard").step(1).move(2, "shop guard").step(1)
        w.send(1, "Terran Marine", "base north").send(2, "Protoss Zealot", "base south").step(1)
        self.assertEqual([w.find(p, self.GUARD)[0][2] for p in (1, 2)], [{"base north"}, {"base south"}])

    def test_the_hero_is_still_the_only_life(self):
        w = self.start(ore=9)
        w.move(1, "shop orb").step(1).move(1, "shop guard").step(1)
        self.assertEqual(len(w.have(1)), 3)
        w.kill(1, "Terran Marine").step(.3)
        self.assertEqual((w.have(1), w.my(1, "state")), ([], OUT))
        w.step(rules.READ + 1)
        self.assertEqual((w.our("phase"), w.ended), (LOST, {1: "Defeat"}))

    def test_leaver_leaves_nothing(self):
        w = self.start({1: "gun", 2: "blade"}, ore=3)
        w.move(2, "shop guard").step(1)
        w.leave(2).step(5)                               # 게임이 중립으로 돌린다. 남은 몸과 동료는 아무것도 안 한다
        self.assertEqual((w.have(2), w.our("phase")), ([], HUNT))
        for u in w.find(12, "Men"):
            u[2] = w.near("disk 1")
        self.assertEqual(w.step(1).our("done"), 0)
        w.kill(1, "Men").step(rules.READ + 1)
        self.assertEqual(w.ended, {1: "Defeat"})

    def test_points_and_evolution_stay_right_after_shopping(self):
        """사도 진화는 제때 하고, 받는 강화 점수의 합은 뼈대와 같다."""
        for design, shop in ((self.SHOP, "orb"), (self.SIGNAL, "backup")):
            grow, c = design["growth"], next(c for c in design["classes"] if c["id"] == "gun")
            w = self.start(design=design)
            for i in range(1, grow["points"] + 1):
                w.score[1] = i * grow["point_every"]
                w.step(.3)
                hero = c["stages"][sum(w.score[1] >= e for e in grow["evolve"])]["unit"]
                self.assertEqual(len(w.find(1, hero)), 1)
                w.send(1, hero, f"shop {shop}").step(.5).send(1, hero, "start")
                self.assertEqual(w.ore[1] + w.my(1, "owed"), i)
            owed, top = w.my(1, "owed"), O.full(design)
            self.assertGreater(owed, 3)
            # 더 벌면 쓴 만큼만 돌아온다. 그동안 진화가 되돌아가거나 같은 점수를 두 번 받지 않는다
            w.send(1, w.have(1)[0], "start")
            w.score[1] = top + grow["point_every"] * (owed + 5)
            w.step(5)
            self.assertEqual((w.ore[1], w.my(1, "owed"), w.score[1]), (grow["points"], 0, top + 5 * grow["point_every"]))
            self.assertEqual(w.my(1, "stage"), len(grow["evolve"]) + 1)
            self.assertEqual(len(w.find(1, c["stages"][-1]["unit"])), 1)

    def test_called_help_comes_and_goes(self):
        w, opt = self.start(design=self.SIGNAL, ore=4), self.SIGNAL["options"]["supplies"]
        call = opt["items"][0]["call"]
        w.move(1, "shop backup").step(1).send(1, "Terran Marine", "base nw").send(1, self.ORB, "use")
        self.assertEqual(len(w.find(1, call["unit"], "base nw")), call["count"])
        w.send(1, call["unit"], "disk 2").step(1)
        self.assertEqual((w.our("done"), len(w.find(1, call["unit"], "near"))), (0, call["count"]))
        w.step(call["seconds"])
        self.assertEqual(w.find(1, call["unit"]), [])
        self.assertTrue(w.said(1, None, call["over"]))

    def test_walkers_and_flyers_win_as_before(self):
        w = self.start(ore=3)
        w.move(1, "shop guard").step(1)
        for i in range(1, 5):
            w.move(1, f"disk {i}")
        w.step(rules.READ + 1)
        self.assertEqual(w.ended, {1: "Victory"})
        w = self.start({1: "wing", 2: "gun"})
        w.move(1, "disk 1")
        self.assertEqual(w.our("done"), 0)
        w.kill(2, "Men").step(.3).move(1, "disk 1")
        self.assertEqual(w.our("done"), 1)

    def bad(self, change, word, base=None):
        design = copy.deepcopy(base or self.SHOP)
        change(design["options"])
        with self.assertRaises(D.Rejected) as e:
            D.check(design, STATS)
        self.assertIn(word, str(e.exception))

    def test_broken_options_are_refused(self):
        D.check(self.SHOP, STATS)
        D.check(self.SIGNAL, STATS)
        orb = lambda o: o["supplies"]["items"][0]
        guard = lambda o: o["mates"]["kinds"][0]
        self.bad(lambda o: o.clear(), "supplies, mates")
        self.bad(lambda o: o.update(revive={}), "모르는 선택 항목")
        self.bad(lambda o: o["supplies"].update(cost=3), "모르는 칸")
        self.bad(lambda o: o["supplies"].pop("rest"), "rest 가 없습니다")
        self.bad(lambda o: o["supplies"].update(rest=2), "15~180")
        self.bad(lambda o: o["supplies"].update(max=9), "1~3")
        self.bad(lambda o: orb(o).update(price=0), "1~12")
        self.bad(lambda o: orb(o).update(price="3"), "정수")
        self.bad(lambda o: orb(o).update(price=11), "3분의 1")
        self.bad(lambda o: orb(o).update(effect="revive"), "heal")
        self.bad(lambda o: orb(o).update(unit="Rhynadon (Badlands Critter)"), "돌아다닙니다")
        self.bad(lambda o: orb(o).update(unit="Terran Civilian"), "ship.chooser")
        self.bad(lambda o: orb(o).update(used=" "), "글이 비었습니다")
        self.bad(lambda o: orb(o).update(pad=[900, 2]), "맵 안의 타일")
        self.bad(lambda o: orb(o).update(pad=[20, 20]), "너무 멉니다")
        self.bad(lambda o: orb(o).update(pad=[68, 71]), "4칸 넘게")
        self.bad(lambda o: orb(o).update(pad=[70, 76]), "소모품을 두는 곳")
        self.bad(lambda o: o["supplies"].update(beacon="Terran Beacon"), "직업 비콘과 같은")
        self.bad(lambda o: o["mates"].update(beacon="Protoss Beacon"), "이름(sign)이 둘")
        self.bad(lambda o: o["mates"].update(leash=30), "동료만 사냥")
        self.bad(lambda o: guard(o).update(max=8), "1~3")
        self.bad(lambda o: guard(o).update(name="용병을(를)"), "조사")
        self.bad(lambda o: o["supplies"]["items"][0]["call"].update(seconds=80), "rest 보다", self.SIGNAL)

    def test_mates_may_not_share_a_unit(self):
        """능력치는 종류마다 하나라, 직업이나 적과 같은 유닛은 동료가 될 수 없다."""
        for unit, word in (("Terran Medic", "classes medic 1단계"), ("Zerg Hydralisk", "foes mid"), ("Protoss Scout", "지상 유닛")):
            self.bad(lambda o: o["mates"]["kinds"][0].update(unit=unit), word)

    def test_piece_goes_on_top_once(self):
        piece = {"options": self.SHOP["options"]}
        for design, part in ((self.SHOP, piece), (JUNGLE, {**piece, "players": 2})):
            with self.assertRaises(ValueError):
                O.merge(design, part)

    def told(self, buy, change):
        design = copy.deepcopy(self.SHOP)
        change(design["options"])
        D.check(design, STATS)
        mine = {h: balance.series(design, STATS, h, "섞어", 5) for h in (1, 2)}
        return " ".join(balance.judge_option(design, STATS, buy, mine)[0])

    def test_examples_are_worth_it_but_not_enough_alone(self):
        for design in (self.SHOP, self.SIGNAL):
            self.assertEqual(balance.judge(design, STATS)[0], [])

    def test_too_strong_and_too_weak(self):
        strong = self.told("mates", lambda o: o["mates"]["kinds"][0].update(hp=4000, damage=300, max=3, price=3))
        self.assertIn("첫 몸으로", strong)
        self.assertIn("동료만 사도", strong)
        self.assertIn("나아지는 때가", self.told("mates", lambda o: o["mates"]["kinds"][0].update(hp=1, shields=1, damage=1)))

    def test_cheap_goods_cannot_buy_the_first_dash(self):
        design = copy.deepcopy(self.SHOP)
        design["options"]["supplies"]["items"][0]["price"] = 1
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(D.Rejected) as e:
                recipe.build(os.path.join(folder, "x.scx"), design, STATS, measured=True)
        self.assertIn("price 를 3 이상", str(e.exception))


class Reject(unittest.TestCase):
    """일부러 망친 설계는 까닭과 함께 거절된다."""

    def bad(self, change, word, base=JUNGLE):
        design = copy.deepcopy(base)
        change(design)
        with self.assertRaises(D.Rejected) as e:
            D.check(design, STATS)
        self.assertIn(word, str(e.exception))

    def test_examples_pass(self):
        for design in (JUNGLE, FROST):
            D.check(design, STATS)

    def test_no_design_stops_with_a_guide(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(recipe.main(["x.scx"]), 2)
        self.assertIn("설계 파일이 필요합니다", err.getvalue())
        self.assertFalse(os.path.exists("x.scx"))

    def test_leaving_the_original_core(self):
        self.bad(lambda d: d["ship"].update(at=[20, 20]), "가운데")
        self.bad(lambda d: d["disks"].__delitem__(slice(2, None)), "3~6개")
        self.bad(lambda d: d["disks"][0].update(at=[60, 60]), "너무 가깝습니다")
        self.bad(lambda d: d["classes"].__delitem__(slice(2, None)), "직업이 2개")
        self.bad(lambda d: d["growth"].update(evolve=[5000]), "진화")
        self.bad(lambda d: [b.pop("raid", None) for b in d["bases"]], "습격")
        self.bad(lambda d: d["bases"].__delitem__(slice(0, 3)), "사냥터")

    def test_rules_the_original_never_had(self):
        self.bad(lambda d: d.update(lives=3), "없는 규칙")
        self.bad(lambda d: d["ship"].update(shop=[]), "없는 규칙")

    def test_empty_or_careless_text(self):
        self.bad(lambda d: d["text"].update(goal=""), "text.goal")
        self.bad(lambda d: d["text"].update(goal="회로 {disks}개를 모아 탈출"), "임무 목표에 색이 없습니다")
        self.bad(lambda d: d["text"].update(won="\x0f탈출 성공!"), "0x0F")
        self.bad(lambda d: d["text"]["classes"]["gun"].pop("hint"), "text.classes.gun.hint")
        self.bad(lambda d: d["text"].update(won="회로을(를) 모았습니다"), "조사")

    def test_units_that_break_the_game(self):
        def swap(*pairs):
            return lambda d: D.swap(d, list(pairs))
        self.bad(swap("small=히드라"), "같은 유닛")
        self.bad(swap("gun.1=드라군"), "업그레이드가 다릅니다")
        self.bad(swap("small=뮤탈"), "지상 유닛")
        self.bad(lambda d: d["classes"][0]["stages"][1].update(damage=5), "늘지 않습니다")
        self.bad(lambda d: d["growth"].update(attack=5), "절반")

    def test_particles(self):
        self.assertEqual(rules.fill("{a|이} {b|이} {a|으로} {c|으로}", a="질럿", b="히드라", c="저글링들"),
                         "질럿이 히드라가 질럿으로 저글링들로")

    def test_one_unit_has_one_set_of_numbers(self):
        self.bad(lambda d: d["ship"].update(flying="Norad II (Battlecruiser)"), "ship.flying")
        self.bad(lambda d: d["buildings"].update({"Protoss Forge": {"hp": 500, "armor": 1}}), "강화 건물")
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "twice.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"buildings": {"Zerg Lair": {"hp": 1500}, "Zerg Lair": {"hp": 12000}}}')
            with self.assertRaisesRegex(ValueError, "Zerg Lair"):
                D.load(path)

    def test_stuck_between_steps(self):
        run = lambda *minutes: ("이김", 0, type("R", (), {"cls": JUNGLE["classes"], "when": dict(zip(
            ["진화 1", "진화 2", "진화 3", "디스크 1", "디스크 2", "디스크 3", "디스크 4"], [m * 60 for m in minutes]))}))
        self.assertEqual(balance.steps(JUNGLE, [run(8, 18, 30, 40, 43, 46, 50)], 1)[0], [])
        self.assertIn("막힙니다", " ".join(balance.steps(JUNGLE, [run(8, 18, 30, 75, 76, 77, 78)], 1)[0]))
        self.assertIn("지나갑니다", " ".join(balance.steps(JUNGLE, [run(8, 9, 20, 30, 33, 36, 40)], 1)[0]))

    def test_draft_shows_the_land(self):
        design = copy.deepcopy(JUNGLE)
        design["terrain"]["layers"] = []
        with tempfile.TemporaryDirectory() as folder:
            out, draft = (os.path.join(folder, n) for n in ("x.scx", "x-쓰지말것.scx"))
            with self.assertRaises(D.Rejected):
                recipe.build(out, design, STATS, measured=True, draft=draft)
            self.assertEqual((os.path.exists(out), os.path.exists(draft)), (False, True))

    def judge(self, change, words):
        design = copy.deepcopy(JUNGLE)
        change(design)
        D.check(design, STATS)
        told = " ".join(balance.judge(design, STATS)[0])
        self.assertTrue(any(w in told for w in words), told or "통과해 버렸다")

    def test_too_easy(self):
        def soft(d):
            for row in [*d["foes"].values(), *d["buildings"].values()]:
                row["hp"] = max(1, row["hp"] // 4)
                if "damage" in row:
                    row["damage"] = max(1, row["damage"] // 6)
        self.judge(soft, ("만에 끝납니다", "이깁니다. 디스크"))

    def test_impossible(self):
        def hard(d):
            for row in d["foes"].values():
                row["damage"] *= 5
        self.judge(hard, ("판만 이깁니다",))

    def build(self, change, word):
        design = copy.deepcopy(JUNGLE)
        change(design)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "x.scx")
            with self.assertRaises(D.Rejected) as e:
                recipe.build(path, design, STATS, measured=True)
            self.assertFalse(os.path.exists(path))
        self.assertIn(word, str(e.exception))

    def test_cut_road(self):
        self.build(lambda d: d["terrain"]["layers"].append(
            {"paint": "Water", "shapes": [{"ring": [62, 66, 29, 2.5]}]}), "나올 자리")

    def test_bare_field(self):
        self.build(lambda d: d["terrain"].update(layers=[]), "지형 종류")

    def test_running_past_the_guards(self):
        def weak(d):
            for b in d["bases"]:
                b["buildings"] = [r for r in b["buildings"] if "Colony" not in r[0]]
        self.build(weak, "달려가도")


class Table(unittest.TestCase):
    """data/units.json: 모의가 쓰는 사거리와 속도가 맵에서 실제로 나오는 값인지."""

    def test_the_numbers_belong_to_the_unit(self):
        for name, (_, _, ups, _, _) in D.known_units().items():
            self.assertEqual(set(ups), gifts(name), name)

    def test_longer_reach_has_a_reason(self):
        for name, (_, _, ups, reach, _) in D.known_units().items():
            self.assertEqual(reach > 0, bool(REACH_UP & set(ups)) or name in INNATE_REACH, name)

    def test_speed_is_the_same_body_with_or_without_the_upgrade(self):
        # flingy 번호가 같으면 원래 속도가 같다. 속업을 받거나 타고난 쪽만 1.5배다
        bodies = {}
        for name, (_, speed, ups, _, _) in D.known_units().items():
            fast = bool(SPEED_UP & set(ups)) or name in INNATE_SPEED
            bodies.setdefault(STATS[name]["flingy"], []).append((name, speed / (1.5 if fast else 1)))
        for rows in bodies.values():
            for name, base in rows:
                self.assertAlmostEqual(base, rows[0][1], delta=.1, msg=f"{name} 과 {rows[0][0]}")


class Maps(unittest.TestCase):
    """실제 맵을 만들어 본다. SC_INSTALL 이 있어야 한다."""

    def make(self, design, more="", things=None):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = os.path.join(folder.name, "x.scx")
        info = recipe.build(path, copy.deepcopy(design), STATS, more, things, measured=True)
        cli = scmap.Cli(path)
        self.assertIn("통과", cli.run("roundtrip", path))
        self.assertEqual(recipe.read_back(path, design, STATS), [])
        self.upgraded(cli, design)
        self.seen_at_start(cli, design)
        return cli, info

    def seen_at_start(self, cli, design):
        """안 가 본 곳이 검어도 고르는 비콘과 상점은 처음부터 보이는지. 사람은 고르는 유닛과 배 쪽(P6)의 눈으로 본다."""
        ship = design["ship"]
        eyes = [([v * 32 + 16 for v in ship["start"]], STATS[ship["chooser"]]["sight"])]
        eyes += [((u["x"], u["y"]), STATS[u["type_name"]]["sight"]) for u in cli.units() if u["owner"] == D.SHIP]
        for at in [c["pad"] for c in design["classes"]] + list(O.spots(design).values()):
            near = max(sight * 32 - math.dist(eye, [v * 32 + 16 for v in at]) for eye, sight in eyes)
            self.assertGreater(near, 48, f"{at} 이 시작할 때 안 보인다")

    def upgraded(self, cli, design):
        """사람이 부리는 유닛의 사업·속업이 저장한 맵에서 처음부터 되어 있는지."""
        cli.run("chk", cli.path, cli.path + ".chk")
        with open(cli.path + ".chk", "rb") as f:
            raw = f.read()
        pos = recipe.sections(raw)[b"PUPx"]
        mine = [s["unit"] for c in design["classes"] for s in c["stages"]] + [s["unit"] for _, s, _ in O.followers(design)]
        for name in mine:
            for up in gifts(name):
                for p in range(design["players"]):       # 가장 높은 단계, 시작 단계, 기본값을 쓰는지
                    got = [raw[pos + at + p * 61 + up] for at in (0, 732, 1586)]
                    self.assertEqual(got, [1, 1, 0], f"{name} 의 업그레이드 {up}, Player {p + 1}")

    def test_read_back_sees_a_changed_number(self):
        cli, _ = self.make(FROST)
        cli.edit("unitdef", "set", cli.path, str(STATS["Protoss Nexus"]["id"]), "--hp", "12000")
        self.assertIn("Protoss Nexus", " ".join(recipe.read_back(cli.path, FROST, STATS)))

    def test_every_word_comes_from_the_design(self):
        mark = lambda v: ({k: mark(x) for k, x in v.items()} if isinstance(v, dict)
                          else [mark(x) for x in v] if isinstance(v, list)
                          else "\n".join("@" + ln if ln else ln for ln in v.split("\n")))
        for design in (JUNGLE, FROST):
            design = copy.deepcopy(design)
            design["text"] = mark(design["text"])
            for where, spec in D.fighters(design):
                if where.split()[0] in ("classes", "foes"):
                    spec["name"] = "@" + D.known_units()[spec["unit"]][0]
            design["ship"]["posts"]["name"] = "@기지"
            cli, info = self.make(design)
            lines = re.findall(r"^\s*\d+\s+(.*)$", cli.run("string", "list", cli.path), re.M)
            self.assertGreater(sum(bool(re.search("[가-힣]", ln)) for ln in lines), 60)
            for line in lines:
                for part in re.split(r"\\r\\n|\\n|<[0-9A-F]{2}>", line):
                    if re.search("[가-힣]", part):
                        self.assertIn("@", part, f"설계 밖의 글: {line}")
            self.assertFalse(set(info["slots"].values()) & {u["type_name"] for u in cli.units()})

    def test_options(self):
        mark = lambda v, k="": ({n: mark(x, n) for n, x in v.items()} if isinstance(v, dict) else [mark(x) for x in v] if isinstance(v, list)
                                else "\n".join("@" + ln for ln in v.split("\n")) if isinstance(v, str) and re.search("[가-힣]", v) else v)
        for name, plain in (("SHOP", JUNGLE), ("SIGNAL", FROST)):
            design = mark(getattr(Options, name))
            for where, spec in D.fighters(design):
                if where.split()[0] in ("classes", "foes"):
                    spec["name"] = "@" + D.known_units()[spec["unit"]][0]
            cli, info = self.make(design)
            for line in re.findall(r"^\s*\d+\s+(.*)$", cli.run("string", "list", cli.path), re.M):
                for part in re.split(r"\\r\\n|\\n|<[0-9A-F]{2}>", line):
                    if re.search("[가-힣]", part):
                        self.assertIn("@", part, f"설계 밖의 글: {line}")
            places = cli.run("location", "list", cli.path)
            for want in [*O.spots(design), "bag", "near"]:
                self.assertIn(want, places)
            self.assertFalse(set(info["slots"].values()) & {u["type_name"] for u in cli.units()})
            self.assertGreaterEqual({u["type_name"] for u in cli.units()}, {g["unit"] for g in O.goods(design)} | set(O.signs(design)))
            with open(cli.path + ".chk", "wb"):
                pass
            cli.run("chk", cli.path, cli.path + ".chk")
            with open(cli.path + ".chk", "rb") as f:
                raw = f.read()
            pos = recipe.sections(raw)[b"UNIx"]
            for unit in O.units(design):                    # 이름을 지은 것은 기본값이 꺼져 있어야 게임에 나온다
                self.assertEqual(raw[pos + STATS[unit]["id"]], 0, unit)

    def test_prices_show_beside_the_beacon(self):
        design = copy.deepcopy(Options.SHOP)
        for good, price in ((design["options"]["supplies"]["items"][0], 4), (design["options"]["mates"]["kinds"][0], 5)):
            good["price"] = price                       # 값을 바꾸면 이름도 따라 바뀐다
        cli, _ = self.make(design)
        name = lambda unit: cli.run("unitdef", "get", cli.path, str(STATS[unit]["id"]))
        self.assertIn("회복 구슬 4점", name(Options.ORB))
        self.assertIn("용병 드라군 5점", name(Options.GUARD))
        cli.edit("unitdef", "set", cli.path, str(STATS[Options.GUARD]["id"]), "--name", "용병 드라군")
        bad = recipe.read_back(cli.path, design, STATS)
        self.assertEqual(len(bad), 1, bad)
        self.assertIn("options 의 guard", bad[0])

    def test_units_have_room_to_stand(self):
        """벽에 몸이 닿은 땅 유닛은 게임에서 안 나온다. 장식까지 놓은 맵에서 재고, 걸리면 맵을 내보내지 않는다."""
        floor = [[1] * 40 for _ in range(40)]
        floor[20][20] = 0
        look = lambda *units: recipe.no_room(STATS, floor, [(n, x, y, D.SHIP, False) for n, x, y in units])
        self.assertEqual(look(("Terran Marine", 164, 172)), [("Terran Marine", 5, 5)])
        self.assertEqual(look(("Terran Marine", 100, 100), ("Terran Wraith", 164, 172), ("Terran Bunker", 164, 172), ("Terran Beacon", 164, 172)), [])
        self.assertEqual(look(("Terran Marine", 100, 308)), [("Terran Marine", 3, 9)])          # 맵 아래 끝
        cli, _ = self.make(JUNGLE)
        grid = scmap.walk_grid(cli, JUNGLE["terrain"]["tileset"], 0, 0, *JUNGLE["size"])
        self.assertEqual(recipe.no_room(STATS, grid, [(u["type_name"], u["x"], u["y"]) for u in cli.units()]), [])
        # 못 걷는 곳에 세운 수비병은 자리까지 알려 주며 거절한다
        x, y = next((x, y) for y in range(30, 90) for x in range(30, 90) if not any(grid[4 * y + j][4 * x + i] for j in range(4) for i in range(4)))
        design = copy.deepcopy(JUNGLE)
        design["ship"]["guards"][2]["at"][0] = [x, y]
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "x.scx")
            with self.assertRaisesRegex(D.Rejected, re.escape(f"[{x}, {y}]")):
                recipe.build(path, design, STATS, measured=True)
            self.assertFalse(os.listdir(folder))

    def test_more_on_top(self):
        things = json.loads(extra("cache.json"))
        cli, _ = self.make(JUNGLE, extra("cache.txt"), things)
        self.assertIn("cache", cli.run("location", "list", cli.path))
        self.assertIn("Uraj Crystal", {u["type_name"] for u in cli.units()})

    def test_other_units(self):
        design = copy.deepcopy(JUNGLE)
        D.swap(design, ["small=헌터킬러", "blade.1=드라군"])
        D.check(design, STATS)
        cli, _ = self.make(design)
        self.assertIn("Protoss Dragoon", {u["type_name"] for u in cli.units()})

    def test_scouts_are_quick(self):
        # 스카웃의 강화 건물이 이 설계의 적 건물과 같아 적 건물을 바꿔 둔다
        design = json.loads(json.dumps(FROST).replace("Protoss Cybernetics Core", "Protoss Observatory"))
        D.swap(design, ["bat.1=스카웃", "bat.2=모조", "bat.3=아르타니스"])
        D.check(design, STATS)
        self.make(design)


if __name__ == "__main__":
    unittest.main()
