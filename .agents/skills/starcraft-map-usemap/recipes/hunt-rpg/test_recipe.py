"""hunt-rpg 골격 검사. 원본 맵 없이 돈다.

    export SPLASH_CLI=... SC_INSTALL=...
    python3 test_recipe.py            # 모두 (2~3분)
    python3 test_recipe.py Play       # 트리거를 돌려 보는 검사만 (맵을 만들지 않음)
    python3 test_recipe.py Pieces     # 맵마다 고르는 규칙 조각만
    python3 test_recipe.py Reject     # 망친 설계가 거절되는지
    python3 test_recipe.py Maps       # 맵을 만들어 보는 검사만
    python3 test_recipe.py Options    # 선택 항목만 (1분 안쪽)
    python3 test_recipe.py Table      # 유닛 표만 (몇 초)
    python3 test_recipe.py Free       # 전에 거절되던 유닛으로 바꾼 설계만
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
import struct
import tempfile
import unittest

import balance
import design as D
import options as O
import pieces as P
import recipe
import rules
import scmap
import spells as M
import terrain
import town as T
from rules import CHOOSING, CPS, DOWN, HUNT, LOST, OUT, PLAYING, WAITING, WON

EXAMPLES = os.path.join(recipe.HERE, "examples")
JUNGLE, FROST, STATION, VILLAGE = (D.load(os.path.join(EXAMPLES, f"{n}.json")) for n in ("jungle", "frost", "station", "village"))
STATS = D.unit_stats()


def counted(design):
    """적이 정한 수만 나오고 정한 때에 오는 방식(ai: false). 얼개를 보는 시험에 쓴다."""
    g = copy.deepcopy(design)
    g.update(ai=False, raid={"first": 240, "every": 180})
    g["text"]["raid"] = "\x06적이 본거지로 몰려옵니다."
    for b, when in zip(g["bases"], (240, 420)):
        b["raid"] = when
    for b in g["bases"]:
        for s in b["spawn"]:
            s["every"] /= 6
    return g


OLD, OLD_FROST = counted(JUNGLE), counted(FROST)


# 사거리·속도·공격 속도·방어를 바꾸는 업그레이드. 누가 받는지는 check_buttons.py 의 표(OpenBW 에서 옮긴 것)로 본다
REACH_UP, SPEED_UP, OTHER_UP = {16, 30, 33}, {17, 26, 27, 29, 34, 37, 39, 42, 53}, {28, 52}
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
        self.unborn = set()                             # 만들려 했으나 게임이 안 만드는 유닛
        self.scripts = []                               # 켠 AI: (누가, 이름, 어디)
        self.orders, self.enemy, self.safe, self.goal = [], set(), set(), {}
        self.units = []                                 # [주인, 유닛, 로케이션 모음]
        self.tied, self.healed = {"start"}, []          # near 가 붙어 있는 곳, 온몸을 채운 사람
        hold = lambda u, *where: self.units.append([D.KEEP, u, self.near(*where)])
        for c in design["classes"]:
            hold(rules.beacon(c), f"pad {c['id']}")
            for s in range(1, D.seats(c) + 1):
                hold(c["stages"][0]["unit"], f"show {c['id']}")
                for lab in D.tools(design, STATS, c):
                    hold(lab, f"lab {c['id']} {s}")
        for good in O.goods(design):
            hold(good["unit"], f"shop {good['id']}")
        for name in O.signs(design):
            hold(name)
        if "flying" not in design["ship"]:
            self.units.append([D.SHIP, design["ship"]["unit"], {"home", "wreck"}])
        for i, _ in enumerate(design["disks"], 1):
            hold(design["disk"]["unit"], f"disk {i}", f"air {i}")
        for c in design["classes"]:
            for s in D.bodies(c):
                assert T.on(design) is False or s["unit"] not in T.trains(design)
        for g in design["ship"]["guards"]:
            self.units += [[D.SHIP, g["unit"], {"home"}] for _ in g["at"]]
        for b in design["bases"]:
            self.units.append([D.FOE, b["nest"], {f"base {b['id']}", f"nest {b['id']}"}])
            for k, row in enumerate(b["buildings"], 1):
                where = {f"base {b['id']}"} | ({f"more {b['id']} {k}"} if len(row) > 3 else set())
                self.units += [[D.FOE, row[0], set(where)] for _ in range(row[1])]
        self.rules, self.steps = ({p: [] for p in range(1, 9)} for _ in range(2))
        for block in re.split(r"//-+//", rules.triggers(design, STATS, self.slot, more, taken)):
            head, rest = block.strip().split("){\nConditions:\n", 1)
            cond, act = rest.split("\nActions:\n")
            rule = [self.calls(cond), self.calls(act.rstrip().rstrip("}")), set()]
            # 점수만 보는 한 번짜리(강화 점수 510개)는 차례대로 하나씩만 본다. 모두 훑으면 시험이 몇 배 느리다
            once = [c[0] for c in rule[0]] == ["Score"] and ("Preserve Trigger", []) not in rule[1]
            for who in re.findall(r"Player (\d)", head):
                (self.steps if once else self.rules)[int(who)].append(rule)
        for rows in self.steps.values():
            rows.sort(key=lambda r: -int(r[0][0][1][3]))

    def active(self, p):
        """게임이 동작을 들어주는 자리인가. 빈자리, 나간 사람, P9~P12 에 하는 일은 게임이 조용히 무시한다."""
        return p in (D.SHIP, D.FOE) or p in self.players and p not in self.gone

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
            if kind in ("start", "evolve", "upgrade", "store", "wreck", "pad", "show", "shop", "shelf", "use", "fork", "rescue", "heal"):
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
            return unit == "Any unit" or u[1] == unit or unit == "Men" and men or unit == "Buildings" and row["staredit_group"] & 16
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
        moves = ("Give Units to Player", "Move Unit", "Remove Unit", "Remove Unit At Location")       # 중립의 유닛도 옮기고 넘기고 치울 수는 있다
        alive = lambda q: self.active(q) or q == D.KEEP and name in moves
        if who and not alive(who) or name == "Give Units to Player" and not alive(self.who(a[1], me)):
            return
        if name == "Set Deaths":
            self.shift(self.deaths, (who, a[1]), a[2], int(a[3]))
        elif name == "Set Resources":
            self.shift(self.ore, who, a[1], int(a[2]))
        elif name == "Set Score":
            self.shift(self.score, who, a[1], int(a[2]))
        elif name == "Create Unit" and D.U.limits(a[1]):
            self.unborn.add(a[1])                       # 게임은 만들 수 없는 유닛을 조용히 안 만든다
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
            if a[4] == "move" or a[3].startswith("way "):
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
        elif name == "Run AI Script At Location":
            self.scripts.append((me, a[0], a[1]))
        elif name not in ("Preserve Trigger", "Run AI Script", "Center View", "Minimap Ping",
                          "Leader Board Points", "Leaderboard Computer Players", "Wait", "Modify Unit Hit Points",
                          "Modify Unit Shield Points", "Modify Unit Energy", "Modify Unit Hanger Count"):
            raise AssertionError(f"모르는 동작 {name}")

    def step(self, seconds=0.0):
        for _ in range(max(1, round(seconds * CPS))):
            for p in [q for q in self.players if q not in self.gone] + [D.SHIP, D.FOE]:
                while self.steps[p] and self.holds(p, *self.steps[p][-1][0][0]):
                    for a in self.steps[p].pop()[1]:
                        self.act(p, *a)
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


class Hands(unittest.TestCase):
    def start(self, picks=None, design=JUNGLE, **kw):
        w = World(design, list(picks or {1: "gun"}), **kw).step(1)
        return w.choose(picks or {1: "gun"})

    def collect(self, w, design, p=1):
        for i in range(1, len(design["disks"]) + 1):
            w.move(p, f"disk {i}")
            if design["disk"].get("carry"):
                w.move(p, "store")
        return w.step(.5)


class Play(Hands):
    def test_choosing_gives_the_unit_and_locks_the_class(self):
        w = World(JUNGLE, [1, 2]).step(1)
        self.assertEqual((w.have(1), w.my(1, "state")), (["Terran Civilian"], CHOOSING))
        w.move(1, "pad gun")
        self.assertEqual((w.have(1), w.my(1, "state")), (["Terran Marine"], PLAYING))
        w.move(2, "pad gun")
        self.assertEqual((w.have(2), w.my(2, "state")), (["Terran Civilian"], CHOOSING))
        self.assertFalse(w.find(D.KEEP, "Terran Beacon", "pad gun"))
        self.assertEqual(w.our("phase"), 0)
        w.move(2, "pad blade").step(10)
        self.assertEqual(w.our("phase"), HUNT)
        self.assertFalse(w.find(D.KEEP, "Terran Beacon"))
        self.assertTrue(w.said(1, "intro") and w.said(1, "first"))

    def test_nobody_fights_before_the_start(self):
        w = World(JUNGLE, [1, 2]).step(5)
        self.assertFalse(w.enemy)
        w.choose({1: "gun", 2: "wing"})
        self.assertTrue({(1, 8), (2, 8), (8, 1), (D.SHIP, 8)} <= w.enemy)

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
        self.assertEqual(len(w.find(D.SHIP, ship["unit"], "wreck")), 1)
        self.assertFalse(w.find(D.SHIP, ship["flying"]))
        self.assertIn(ship["unit"], w.safe)

    def test_everything_made_by_triggers_really_comes_out(self):
        """게임이 못 만드는 유닛(멩스크 들)을 만들려 들지 않는다. 배가 날아와 떨어지는 장면도 나온다."""
        for design in (JUNGLE, FROST, STATION, VILLAGE, Options.SHOP, Options.SIGNAL):
            self.assertEqual(D.unborn(rules.triggers(design, STATS, rules.slots(design))), [])
        for design in (JUNGLE, FROST):
            w, made = World(design, [1]), []
            act = w.act
            w.act = lambda me, name, a: (act(me, name, a), made.append((a[1], len(w.find(D.SHIP, a[1])))) if name == "Create Unit" else None)
            w.step(5)
            self.assertEqual([row for row in made if row[0] in (design["ship"]["flying"], design["ship"]["unit"])], [(design["ship"]["flying"], 1), (design["ship"]["unit"], 1)])
            self.assertFalse(w.unborn)
        bad = copy.deepcopy(FROST)
        bad["ship"]["flying"] = "Arcturus Mengsk (Battlecruiser)"
        with self.assertRaisesRegex(D.Rejected, "ship.flying.*트리거로 만들 수 없습니다"):
            D.check(bad, STATS)
        self.assertEqual(D.unborn('Create Unit("Player 8", "Gerard DuGalle (BattleCruiser)", 1, "x");'), ["Gerard DuGalle (BattleCruiser)"])

    def test_more_people_bring_more_foes(self):
        """적의 수만 사람 수를 따라간다. 끄면 몇 명이 하든 가득 찬 인원의 수다."""
        for people, crowd in (((1,), None), ((2, 5, 6), None), (tuple(range(1, 7)), None), ((1,), False), ((1, 2), [1, 2, 2, 2, 2, 2])):
            g = {**JUNGLE, **({} if crowd is None else {"crowd": crowd})}
            D.check(g, STATS)
            w = self.start({p: c["id"] for p, c in zip(people, g["classes"])}, g)
            times = D.SWELL[5] if crowd is False else (crowd or D.SWELL)[len(people) - 1]
            for b in g["bases"]:
                for s in b["spawn"]:
                    have = len(w.find(8, g["foes"][s["foe"]]["unit"], f"base {b['id']}"))
                    self.assertEqual(have, max(1, round(s["cap"] * times)), (b["id"], people, crowd))
            self.assertEqual(len(w.find(8, "Zerg Drone")), round(4 * times) - 4)        # 혼자 몫의 일꾼은 맵에 놓여 있다

    def test_the_count_follows_whoever_is_still_here(self):
        """나가면 줄고, 죽어서 구경하는 사람은 그대로 센다. 새로 나오는 적도 그 수를 따른다."""
        w = self.start({1: "gun", 3: "blade", 6: "rider"}, JUNGLE)
        self.assertEqual(w.our("heads"), 3)
        w.kill(3, "Men").step(1)
        self.assertEqual((w.my(3, "state"), w.our("heads")), (OUT, 3))
        w.leave(6)
        self.assertEqual(w.our("heads"), 2)
        foe, row = JUNGLE["foes"]["small"]["unit"], JUNGLE["bases"][0]["spawn"][0]
        came = {}
        for n, people in ((1, (1,)), (3, (1, 2, 3)), (6, range(1, 7))):
            w = self.start(dict(zip(people, [c["id"] for c in JUNGLE["classes"]])))
            w.kill(8, foe)                              # 수의 한계에 걸리지 않게 비우고 센다
            w.step(row["every"] * 6)
            came[n] = len(w.find(8, foe, "base north"))
        self.assertAlmostEqual(came[1], 6, delta=1)
        self.assertAlmostEqual(came[3], 6 * D.SWELL[2], delta=1)
        self.assertAlmostEqual(came[6], 6 * D.SWELL[5], delta=1)

    def test_the_enemy_keeps_room_to_train(self):
        """적도 인구가 200 까지다. 지키는 적과 돌아다니는 적이 다 먹으면 AI 가 병력을 못 만든다."""
        for design in (JUNGLE, FROST):
            for h in range(1, 7):
                more = sum(n * STATS[design["foes"][k]["unit"]]["supply"] / 2 for k, n in T.spare(design, STATS, h).items())
                self.assertLess(T.eats(design, STATS, h) + more, T.ROOM + 10, h)

    def test_raids_bosses_and_waves_grow_too(self):
        for n in (1, 3, 6):
            people = range(1, n + 1)
            w = self.start({p: STATION["classes"][(p - 1) // 2]["id"] for p in people}, STATION)
            times = STATION["crowd"][n - 1]
            self.assertEqual(len(w.find(8, STATION["foes"]["patrol"]["unit"])), round(STATION["roam"][0]["cap"] * times))
            guard, gate = STATION["foes"]["guard"]["unit"], STATION["raid"]["gates"][0]
            w.kill(8, guard).kill(8, "Terran Barracks").kill(8, "Terran Command Center")
            for _ in range(60):                         # 문을 번갈아 쓰니 첫 번째 문 차례가 올 때까지 기다린다
                if not [o for o in w.orders if o[2] == "gate 1"]:
                    w.step(10)
            self.assertEqual(len(w.find(8, guard)), round(gate["foes"]["guard"] * times), n)
            robot = STATION["foes"]["walker"]["unit"]
            w.kill(8, robot)
            self.collect(w, STATION)
            self.assertEqual(len(w.find(8, STATION["finale"]["unit"])), 1)                 # 보스는 하나, 부하가 는다
            self.assertEqual(len(w.find(8, robot)), round(STATION["finale"]["with"]["walker"] * times))
            w = self.start({p: VILLAGE["classes"][(p - 1) // 2]["id"] for p in people}, VILLAGE)
            w.kill(8, "Any unit")
            self.collect(w, VILLAGE).step(1)
            dog = len(w.find(8, VILLAGE["foes"]["dog"]["unit"], "last 1"))
            self.assertEqual(dog, round(VILLAGE["finale"]["waves"]["dog"] * VILLAGE["crowd"][n - 1]))

    def test_nothing_else_follows_the_count(self):
        """사람 수를 보는 트리거는 적을 만들고 그 간격을 재는 것뿐이다. 사람의 돈·체력·목숨과 적의 체력은 안 건드린다."""
        for design in (JUNGLE, FROST, STATION, VILLAGE, Options.SHOP):
            slot = rules.slots(design)
            for block in re.split(r"//-+//", rules.triggers(design, STATS, slot)):
                cond, act = block.split("Actions:")
                if f'"Player 8", "{slot["heads"]}"' in cond:
                    self.assertTrue(block.strip().startswith('Trigger("Player 8")'))
                    self.assertNotRegex(act, "Set Resources|Modify Unit|Set Score|Set Invincibility|Current Player")

    def test_labs_are_lent_only_at_the_upgrade_spot(self):
        for design in (JUNGLE, FROST):
            for c in design["classes"]:
                w = self.start({1: c["id"]}, design)
                want = sorted(D.tools(design, STATS, c))
                self.assertTrue(set(D.labs_of(STATS, c) + D.techs_of(design, STATS, c)) <= set(want))      # 요구 건물도 함께 빌린다
                mine = lambda: sorted(u[1] for u in w.units if u[0] == 1 and STATS[u[1]]["staredit_group"] & 16)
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
                    w.score[1] = need - 20                     # 저절로 오르는 단계가 있다
                    w.step(.3)
                    self.assertEqual(w.have(1), [c["stages"][k - 1]["unit"]])
                    w.score[1] = need
                    w.step(.3)
                    self.assertEqual(w.have(1), [c["stages"][k]["unit"]])
                    self.assertEqual(w.my(1, "state"), PLAYING)
                w.score[1] = 10 ** 7
                w.step(.3)
                self.assertEqual(w.ore[1], 510)                        # 공격과 방어를 255 까지 다 올릴 만큼 나온다

    def test_walker_takes_all_disks_and_wins(self):
        for design in (JUNGLE, FROST):
            w = self.start({1: "gun"}, design)
            for i in range(1, len(design["disks"]) + 1):
                self.assertEqual((w.our("done"), w.our("phase")), (i - 1, HUNT))
                w.move(1, f"disk {i}")
                self.assertTrue(w.find(D.KEEP, design["disk"]["unit"], "store"))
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
        for design in (JUNGLE, FROST, STATION, VILLAGE, Options.SHOP, Options.SIGNAL):
            top, ids = design["players"], [c["id"] for c in design["classes"] for _ in range(D.seats(c)) if not D.flies(STATS, c)]
            for seats in [(p,) for p in range(1, top + 1)] + [(2, top), tuple(range(2, top + 1))]:
                w = self.start(dict(zip(seats, ids)), design)
                self.assertEqual((w.our("phase"), w.our("heads")), (HUNT, len(seats)), seats)
                for p in seats[1:]:
                    w.leave(p)
                self.assertEqual(w.our("phase"), HUNT)
                self.collect(w, design, seats[0])
                if design["finale"]["kind"] == "boss":
                    w.kill(8, design["finale"]["unit"])
                w.move(seats[0], "start").step(design["finale"].get("seconds", 0))
                self.assertEqual(w.step(rules.READ + 1).ended, {seats[0]: "Victory"}, seats)
                w = self.start(dict(zip(seats, ids)), design)
                for _ in range(design.get("lives", {}).get("count", 1)):
                    for p in seats:
                        w.kill(p, "Men")
                    w.step(design.get("lives", {}).get("seconds", 0))
                self.assertEqual(w.step(rules.READ + 1).ended, dict.fromkeys(seats, "Defeat"), seats)

    def test_values_about_everyone_live_in_a_computer_seat(self):
        # 남의 칸은 빈자리이거나 나간 사람일 수 있어 적어도 무시되고, 읽으면 옛 값이다
        for design in (JUNGLE, FROST, STATION, VILLAGE, Options.SHOP, Options.SIGNAL):
            text = rules.triggers(design, STATS, rules.slots(design))
            self.assertEqual(set(re.findall(r'Deaths\("([^"]+)"', text)), {"Current Player", rules.SYS})

    def test_nest_stops_the_spawn(self):
        w, b = self.start(design=OLD), OLD["bases"][0]
        unit, cap = JUNGLE["foes"][b["spawn"][0]["foe"]]["unit"], b["spawn"][0]["cap"]
        w.kill(8, unit, f"base {b['id']}").step(b["spawn"][0]["every"] * (cap + 3))
        self.assertEqual(len(w.find(8, unit, f"base {b['id']}")), cap)       # 다시 차되 넘치지 않는다
        w.kill(8, b["nest"], f"base {b['id']}").kill(8, unit, f"base {b['id']}")
        w.step(60)
        self.assertEqual(len(w.find(8, unit, f"base {b['id']}")), 0)
        self.assertTrue(w.said(1, "nest_down"))

    def test_raids_come_and_stop_with_the_nest(self):
        w = self.start(design=OLD)
        first = min(b["raid"] for b in OLD["bases"] if b.get("raid") is not None)
        w.step(max(first, OLD["raid"]["first"]) + OLD["raid"]["every"] + 20)
        self.assertTrue([o for o in w.orders if o[4] == "attack" and o[3] == "home"])
        self.assertTrue(w.said(1, "raid"))

    def test_helper_grows_while_posts_stand(self):
        for design in (JUNGLE, FROST):
            for cls in [c for c in design["classes"] if M.drip(c, D.nodes(c)[0])]:
                for a in D.nodes(cls):                   # 단계마다 적힌 만큼 오르고, 안 적힌 단계는 안 오른다
                    w = self.start({1: cls["id"]}, design)
                    w.score[1] = design["growth"]["evolve"][a["level"] - 1] if a["level"] else 0
                    before, xp = w.step(.5).score[1], M.drip(cls, a)
                    self.assertEqual(w.have(1)[0], a["spec"]["unit"])
                    w.step(10)
                    self.assertAlmostEqual(w.score[1] - before, 10 * xp, delta=2 * xp)
                    w.kill(D.SHIP, design["ship"]["posts"]["unit"])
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
        w.units.append([D.KEEP, "Uraj Crystal", {"cache"}])
        w.move(1, "cache").step(1)
        self.assertEqual(w.ore[1], 1)                    # 한 번만 준다
        self.assertFalse(w.find(D.KEEP, "Uraj Crystal"))
        w = self.start(more=extra("last-wave.txt"))
        big = len(w.find(8, "Zerg Ultralisk"))
        for i in (1, 2, 3):
            w.move(1, f"disk {i}")
        self.assertEqual(len(w.find(8, "Zerg Ultralisk")), big + 2)
        w.move(1, "disk 4").step(rules.READ + 1)
        self.assertEqual(w.ended, {1: "Victory"})


class Origin(Hands):
    """원본(BtfxfRpT)대로 노는지: 적 AI, 돌아다니는 적, 마법 직업."""

    def test_the_enemy_builds_for_itself_unless_told_not_to(self):
        for design, name in ((JUNGLE, "ZSUx"), (FROST, "PHIx")):
            w = World(design, [1, 2]).step(5)
            self.assertFalse([s for s in w.scripts if s[1] != "EnBk"])       # 고르는 동안에는 안 켠다
            w.choose({1: "gun", 2: "rider"}).step(60)
            self.assertEqual([s for s in w.scripts if s[2] == "town"], [(8, name, "town")])      # 한 번만 켠다
        bare = copy.deepcopy(JUNGLE)
        del bare["ai"]
        self.assertEqual((T.on(bare), T.script(bare)), (True, "ZSUx"))       # 아무 말이 없으면 가장 센 AI
        self.assertFalse([s for s in self.start(design=OLD).step(60).scripts if s[1] != "EnBk"])

    def test_it_wakes_whoever_sits_and_whoever_leaves(self):
        for seats in [(p,) for p in range(1, 7)] + [(1, 6)]:
            w = self.start(dict(zip(seats, ("gun", "blade"))))
            self.assertIn((8, "ZSUx", "town"), w.scripts)
            self.assertLessEqual({(8, p) for p in (*seats, D.SHIP)}, w.enemy)      # 배가 적이라 사람이 다 나가도 갈 곳이 있다
            for p in seats[1:]:
                w.leave(p)
            before = len([s for s in w.scripts if s[1] == "JYDg"])
            w.step(120)
            self.assertGreater(len([s for s in w.scripts if s[1] == "JYDg"]), before)

    def test_strays_come_one_by_one_and_stop_with_the_nest(self):
        w, b = self.start(), JUNGLE["bases"][0]
        unit, row = JUNGLE["foes"][b["spawn"][0]["foe"]]["unit"], b["spawn"][0]
        here = lambda: len(w.find(8, unit, f"base {b['id']}"))
        self.assertEqual(here(), row["cap"])
        w.step(row["every"] * 3 + 3)
        self.assertEqual(here(), row["cap"] + 3)
        self.assertIn((8, "JYDg", f"spawn {b['id']}"), w.scripts)
        w.kill(8, b["nest"], f"nest {b['id']}")
        now = here()
        w.step(row["every"] * 3)
        self.assertEqual(here(), now)
        self.assertTrue(w.said(1, "nest_down"))

    def test_what_the_enemy_builds_is_never_a_counter(self):
        """AI 가 짓고 잃는 건물의 죽은 수를 변수로 쓰면 승패가 저절로 바뀐다."""
        for design in (JUNGLE, FROST, {**STATION, "ai": {"race": "terran"}}):
            slot = rules.slots(design)
            self.assertFalse(set(slot.values()) & T.units(design))
            self.assertEqual(len({v for k, v in slot.items()} ), len(set(slot.values())))

    def test_magic_classes(self):
        magic = {c["id"] for d in (JUNGLE, FROST) for c in d["classes"] if any(M.casts(s) for s in D.bodies(c)[:2])}
        self.assertEqual(magic, {"mage", "fleet", "hex", "ray"})
        w = self.start({1: "fleet", 2: "gun"})
        w.score[1] = JUNGLE["growth"]["evolve"][0]
        w.step(.5)
        self.assertEqual(w.have(1), ["Protoss Arbiter"])
        with_reaver = self.reaver()
        w = self.start({1: "mage"}, with_reaver)
        for k, n in enumerate((0, 1, 0)):               # 리버 단계에만 셔틀이 있고, 진화하면 거둔다
            w.score[1] = [0, *with_reaver["growth"]["evolve"]][k]
            w.step(.5)
            self.assertEqual(w.have(1).count("Protoss Shuttle"), n, k)
        w = self.start({1: "mage"}, with_reaver)
        w.score[1] = with_reaver["growth"]["evolve"][0]
        w.step(.5).kill(1, "Warbringer (Reaver)")
        self.assertEqual((w.have(1), w.my(1, "state")), ([], OUT))

    @staticmethod
    def reaver():
        g = copy.deepcopy(JUNGLE)
        mage = next(c for c in g["classes"] if c["id"] == "mage")
        g["labs"] = [62, 3, 36, 6]                       # 서포트 베이가 하나 더 든다
        mage["stages"][1] = {"unit": "Warbringer (Reaver)", "hp": 500, "shields": 400, "armor": 5, "damage": 150, "bonus": 10,
                             "ride": {"unit": "Protoss Shuttle", "hp": 400, "shields": 200, "armor": 3}}
        return g


class Free(Hands):
    """유닛은 목록으로 막지 않는다. 전에 거절되던 유닛으로 바꿔도 놀이가 돌고 맵이 나온다."""

    @staticmethod
    def tanks():
        """직업에 시즈 탱크와 감염된 듀란, 나는 동료, 소모품은 옵저버."""
        g = copy.deepcopy(Options.SHOP)
        c = {c["id"]: c for c in g["classes"]}
        c["rider"]["stages"][1] = {"unit": "Terran Siege Tank (Tank Mode)", "hp": 800, "armor": 5, "damage": 90, "bonus": 5}
        c["gun"]["stages"][2] = {"unit": "Infested Duran", "hp": 950, "armor": 5, "damage": 110, "bonus": 4}
        g["labs"] = [60, 3, 40, 6]                       # 듀란은 강화 계열이 섞여 건물이 더 든다
        g["options"]["mates"]["kinds"][0].update(unit="Terran Valkyrie", name="용병 발키리")
        g["options"]["supplies"]["items"][0]["unit"] = "Protoss Observer"
        return g

    @staticmethod
    def strange():
        """적에 러커와 리버와 감염된 테란, 보스는 히페리온. 직업에 SCV."""
        g = copy.deepcopy(STATION)
        g["foes"]["walker"].update(unit="Protoss Reaver")
        g["foes"]["burner"].update(unit="Infested Terran")
        g["foes"]["patrol"].update(unit="Zerg Lurker")
        g["finale"].update(unit="Hyperion (Battlecruiser)")
        g["classes"][2]["stages"][0] = {"unit": "Terran SCV", "hp": 460, "armor": 3, "damage": 30}
        return g

    def test_a_sieged_tank_is_still_me(self):
        """시즈 모드로 바꾸면 유닛 종류가 달라진다. 그래도 살아 있고, 강화소와 상점을 쓰고, 진화한다."""
        g, tank, siege = self.tanks(), *D.forms("Terran Siege Tank (Tank Mode)")
        w, grow = World(g, [1]).step(1).choose({1: "rider"}), g["growth"]["evolve"]
        w.score[1] = grow[0]
        self.assertEqual(w.step(.5).have(1), [tank])
        w.find(1, tank)[0][1] = siege
        w.step(3)
        self.assertEqual((w.my(1, "state"), w.have(1)), (PLAYING, [siege]))
        w.move(1, "upgrade")
        self.assertEqual(w.my(1, "lab"), 1)
        w.move(1, "start")
        w.score[1] = grow[1]
        w.step(.5)
        self.assertEqual((w.have(1), w.my(1, "stage")), (["Jim Raynor (Vulture)"], 3))
        w = World(g, [1]).step(1).choose({1: "rider"})
        w.score[1] = grow[0]
        w.step(.5).find(1, tank)[0][1] = siege
        w.step(.5).kill(1, siege).step(.5)
        self.assertEqual(w.my(1, "state"), OUT)

    def test_they_say_what_to_watch(self):
        told = " ".join(D.hints(self.tanks(), STATS))
        for word in ("시즈 모드는 모의에 없습니다", "나는 동료라"):
            self.assertIn(word, told)
        told = " ".join(D.hints(self.strange(), STATS))
        for word in ("foes patrol(순찰대): 땅에 묻혀", "foes burner(화염병): 때리면 죽습니다", "탐지 수단"):
            self.assertIn(word, told)
        self.assertNotIn("모의가 힘을 잘 못", " ".join(D.hints(VILLAGE, STATS)))

    def test_korean_names_work(self):
        g = copy.deepcopy(STATION)
        D.swap(g, ["rider.2=시즈 탱크", "patrol=러커"])
        self.assertEqual((g["classes"][3]["stages"][1]["unit"], g["foes"]["patrol"]["unit"]), ("Terran Siege Tank (Tank Mode)", "Zerg Lurker"))

    def test_what_the_game_cannot_do_is_refused(self):
        for base, change, words in (
                (JUNGLE, lambda g: g["classes"][2]["stages"][1].update(unit="Terran Siege Tank (Siege Mode)"), ("움직이지 못합니다", "Tank Mode")),
                (JUNGLE, lambda g: g["classes"][0]["stages"][1].update(unit="Goliath Turret"), ("튕기거나",)),
                (FROST, lambda g: g["classes"][4]["stages"][1].update(unit="Aldaris (Templar)", damage=50, bonus=2), ("트리거로 만들 수 없습니다",)),
                (STATION, lambda g: g["classes"][0]["stages"][0].update(unit="Aldaris (Templar)"), ("트리거로 만들 수 없습니다",)),
                (VILLAGE, lambda g: g["classes"][0]["stages"][0].update(unit="Infested Terran"), ("한 번 때리면 죽어",)),
                (VILLAGE, lambda g: g["foes"]["dog"].update(unit="Data Disc"), ("움직이는 유닛이 아닙니다",)),
                (STATION, lambda g: g["foes"]["guard"].update(unit="Edmund Duke (Siege Mode)"), ("오지 않습니다",)),
                (Options.SHOP, lambda g: g["options"]["supplies"]["items"][0].update(unit="Terran SCV"), ("무기가 있어", "대신 쓸 만한 것"))):
            g = copy.deepcopy(base)
            change(g)
            with self.assertRaises(D.Rejected) as e:
                D.check(g, STATS)
            for word in words:
                self.assertIn(word, str(e.exception))
        g = {**copy.deepcopy(FROST), "ai": False}        # 비콘 옆에 놓아 두고 주는 첫 몸이면 된다
        g["classes"][4]["stages"][0].update(unit="Aldaris (Templar)", damage=30, bonus=1)
        D.check(g, STATS)


def trigger_print(design):
    """트리거와 브리핑의 지문. 습격 트리거끼리는 만들 때마다 차례가 바뀌어 줄을 세워 센다."""
    text = rules.triggers(design, STATS, rules.slots(design)) + "//-//" + rules.briefing(design)
    return hashlib.sha256("\n".join(sorted(b.strip() for b in re.split(r"//-+//", text))).encode()).hexdigest()[:16]


class Pieces(Hands):
    """맵마다 고르는 규칙 조각이 트리거로 정말 도는지."""

    def test_start_without_a_crash(self):
        w = self.start({1: "claw"}, STATION)
        self.assertEqual(len(w.find(D.SHIP, STATION["ship"]["unit"])), 1)
        self.assertFalse([r for r in w.rules[D.SHIP] if any(a[0] == "Order" for a in r[1])])

    def test_two_people_may_take_the_same_class(self):
        w = World(VILLAGE, [1, 2, 3]).step(1)
        for p in (1, 2, 3):
            w.move(p, "pad gun")
        self.assertEqual([w.have(p) for p in (1, 2, 3)], [["Terran Marine"], ["Terran Marine"], ["Terran Civilian"]])
        self.assertFalse(w.find(D.KEEP, "Terran Beacon", "pad gun"))
        w.move(3, "pad fire").step(6)
        for p in (1, 2):                                # 강화 건물도 저마다 하나씩이다
            w.move(p, "upgrade")
        self.assertEqual([len(w.find(p, "Terran Engineering Bay")) for p in (1, 2, 3)], [1, 1, 0])

    def test_picking_a_branch(self):
        for fork, unit in ((1, "Devouring One (Zergling)"), (2, "Zerg Ultralisk")):
            w = self.start({1: "claw"}, STATION)
            first, last = STATION["growth"]["evolve"]
            w.score[1] = first
            w.step(1)
            self.assertEqual(w.have(1), ["Zerg Zergling"])      # 고르기 전에는 그대로다
            self.assertTrue(w.said(1, "fork"))
            w.move(1, f"fork {fork}").step(.5)
            self.assertEqual(w.have(1), [unit])
            w.score[1] = last
            w.move(1, "start").step(.5)
            self.assertEqual(w.have(1), ["Torrasque (Ultralisk)"])
        w = self.start({1: "rider"}, STATION)                    # 갈래가 없는 직업은 저절로 진화한다
        w.score[1] = first
        self.assertEqual(w.step(.5).have(1), ["Jim Raynor (Vulture)"])

    def test_lives_come_back_and_run_out(self):
        wait = STATION["lives"]["seconds"]
        w = self.start({1: "claw"}, STATION)
        w.score[1] = STATION["growth"]["evolve"][0]
        w.move(1, "fork 2").step(.5)
        for left in (1, 0):
            w.kill(1, "Men").step(1)
            self.assertEqual((w.my(1, "state"), w.my(1, "lives"), w.our("phase")), (DOWN, left, HUNT))
            w.step(wait)
            self.assertEqual((w.my(1, "state"), w.have(1)), (PLAYING, ["Zerg Ultralisk"]))      # 진화한 몸 그대로 일어난다
        w.kill(1, "Men").step(1)
        self.assertEqual((w.my(1, "state"), w.our("phase")), (OUT, LOST))

    def test_a_friend_raises_the_fallen(self):
        w = self.start({1: "gun", 2: "fire"}, VILLAGE)
        w.kill(2, "Men").step(20)
        self.assertEqual((w.my(2, "state"), w.our("phase")), (WAITING, HUNT))
        w.move(1, "rescue").step(3).move(1, "start").step(10)       # 자리를 뜨면 멈춘다
        self.assertEqual(w.my(2, "state"), WAITING)
        w.move(1, "rescue").step(VILLAGE["lives"]["rescue"]["seconds"])
        self.assertEqual((w.my(2, "state"), w.have(2)), (PLAYING, ["Terran Firebat"]))
        w.kill(1, "Men").kill(2, "Men").step(rules.READ + 1)
        self.assertEqual(w.ended, {1: "Defeat", 2: "Defeat"})
        w = self.start({3: "gun"}, VILLAGE)                          # 혼자면 살릴 사람이 없다
        self.assertEqual(w.kill(3, "Men").step(rules.READ + 1).ended, {3: "Defeat"})

    def test_carrying(self):
        unit = VILLAGE["disk"]["unit"]
        w = self.start({1: "gun", 2: "fire"}, VILLAGE)
        w.move(1, "disk 1")
        self.assertEqual((w.my(1, "bag"), w.our("done"), len(w.find(D.KEEP, unit))), (1, 0, 1))
        w.move(1, "disk 2")                                          # 한 번에 하나만 든다
        self.assertEqual(w.my(1, "bag"), 1)
        w.kill(1, "Men").step(1)
        self.assertEqual((w.our("disk 1"), len(w.find(D.KEEP, unit, "disk 1"))), (0, 1))      # 죽으면 제자리로
        self.assertTrue(w.said(2, "dropped"))
        w.move(2, "disk 1").leave(2)
        self.assertEqual(len(w.find(D.KEEP, unit, "disk 1")), 1)          # 들고 나가도 제자리로
        w = self.start({1: "gun"}, VILLAGE)
        w.move(1, "disk 1").move(1, "store")
        self.assertEqual((w.my(1, "bag"), w.our("done"), len(w.find(D.KEEP, unit, "store"))), (0, 1, 1))

    def test_gates_take_turns(self):
        w = self.start({1: "claw"}, STATION)
        w.step(STATION["raid"]["gates"][1]["from"] + 4 * STATION["raid"]["every"])
        came = [o[2] for o in w.orders if o[3] == "home"]
        self.assertGreaterEqual({"gate 1", "gate 2"}, set(came) - {"Anywhere"})
        self.assertIn("gate 2", came)
        self.assertTrue(w.said(1, "raid"))

    def test_raids_may_go_elsewhere(self):
        design = copy.deepcopy(STATION)
        design["raid"].update(to=[79, 104], gates=design["raid"]["gates"][:1], turn=False)
        D.check(design, STATS)
        w = self.start({1: "claw"}, design).step(design["raid"]["first"] + design["raid"]["every"])
        self.assertIn(("Player 8", STATION["foes"]["guard"]["unit"], "gate 1", "raid to", "attack"), w.orders)

    def test_healing_at_one_spot(self):
        w = self.start({1: "gun"}, self.saying("정해진 자리에서만 낫게"))
        rule = next(r for r in w.rules[1] if any(a[0] == "Modify Unit Hit Points" for a in r[1]))
        self.assertFalse(all(w.holds(1, *c) for c in rule[0]))
        w.step(4).send(1, "Terran Marine", "heal")
        self.assertGreater(w.my(1, "rest"), 0)

    def test_roamers_walk_and_stop(self):
        row = STATION["roam"][0]
        unit = STATION["foes"][row["foe"]]["unit"]
        w = self.start({1: "claw"}, STATION)
        self.assertEqual(len(w.find(8, unit)), row["cap"])
        seen = set()
        for _ in range(len(row["path"]) * 2):
            seen |= {x for x in w.find(8, unit)[0][2] if x.startswith("way")}
            w.step(row["leg"] / 2)
        self.assertEqual(len(seen), len(row["path"]))
        w.kill(8, unit).step(row["every"] * 1.5)
        self.assertEqual(len(w.find(8, unit)), 1)
        w.kill(8, "Terran Command Center", "base armory").kill(8, unit).step(row["every"] * 3)
        self.assertEqual(len(w.find(8, unit)), 0)

    def test_boss(self):
        boss = STATION["finale"]["unit"]
        w = self.collect(self.start({1: "claw"}, STATION), STATION)
        self.assertEqual((w.our("phase"), len(w.find(8, boss, "final"))), (HUNT, 1))
        self.assertTrue(w.said(1, "final"))
        w.step(STATION["finale"]["comes"])
        self.assertIn((f"Player 8", boss, "Anywhere", "home", "attack"), w.orders)
        self.assertEqual(w.kill(8, boss).step(rules.READ + 1).ended, {1: "Victory"})

    def test_hold(self):
        f = VILLAGE["finale"]
        w = self.collect(self.start({1: "gun"}, VILLAGE), VILLAGE)
        w.move(1, "base hill").step(f["seconds"] + 10)               # 마을을 비우면 시간이 안 간다
        self.assertEqual(w.our("phase"), HUNT)
        self.assertGreater(len([o for o in w.orders if o[2].startswith("last")]), 3)
        w.move(1, "start").step(f["seconds"] * .8)
        self.assertEqual((w.our("phase"), w.said(1, "final_left")), (HUNT, True))
        self.assertEqual(w.step(f["seconds"] * .3 + rules.READ).ended, {1: "Victory"})

    def test_return(self):
        design = {**JUNGLE, "finale": {"kind": "return"}, "text": {**JUNGLE["text"], "final": "\x03탐사선으로 돌아오세요."}}
        D.check(design, STATS)
        w = self.collect(self.start({1: "gun", 2: "blade"}, design), design)
        w.move(2, "start").step(5)
        self.assertEqual(w.our("phase"), HUNT)                        # 한 사람이 아직 밖에 있다
        self.assertEqual(w.move(1, "start").step(rules.READ + 2).ended, {1: "Victory", 2: "Victory"})

    def test_slow_healing(self):
        w = self.start({1: "gun"}, VILLAGE)
        rule = next(r for r in w.rules[1] if any(a[0] == "Modify Unit Hit Points" for a in r[1]))
        w.step(1)
        fired = 0
        for _ in range(int(12 * CPS)):
            fired += all(w.holds(1, *c) for c in rule[0])
            w.step()
        self.assertLessEqual(fired, 3)

    # 사용자가 할 법한 말. 코드를 안 고치고 설계만 바꿔 되는지 본다. NOTES.md 의 표와 같은 차례다
    SAYINGS = {
        "보스 없이": (lambda d: d.update(finale={"kind": "instant"}), "STATION"),
        "두 군데서 번갈아 쳐들어오게": (lambda d: (d.update(ai=False), d["text"].update(raid="\x06적이 몰려옵니다."), d.update(raid=dict(first=240, every=180, turn=True, gates=[{"at": [62, 40], "foes": {"small": 6}}, {"at": [64, 95], "foes": {"small": 6}}])),
                                         [b.pop("raid", None) for b in d["bases"]]), "JUNGLE"),
        "10분짜리로": (lambda d: (d["aim"].update(minutes=[7, 14]), d["growth"].update(evolve=[3000])), "VILLAGE"),
        "업글은 20까지만": (lambda d: (d["growth"].update(attack=20, armor=20, points=40), d.update(bend={"levels": "업글은 20까지만"})), "JUNGLE"),
        "둘이서만 할 거야": (lambda d: d.update(players=2, bend={"players": "둘이서만 할 거야"}) or d["aim"].update(heads=2), "JUNGLE"),
        "아주 어렵게": (lambda d: (d["aim"].update(level="아주 어려움"), [r.update(damage=r["damage"] * 2) for r in d["foes"].values()]), "FROST"),
        "목숨 세 개로": (lambda d: (d.update(lives={"count": 3, "seconds": 20}), d["text"].update(down="\x06쓰러졌습니다.", back="\x07일어났습니다.")), "JUNGLE"),
        "친구랑 같은 직업을 고르게": (lambda d: (d["classes"][0].update(seats=2), d.update(labs=[2, 112, 24, 13])), "FROST"),
        "습격 없이 느긋하게": (lambda d: d.update(ai=False), "FROST"),
        "강화는 공격만": (lambda d: (d["growth"].update(armor=0, points=255), d.update(bend={"upgrade": "강화는 공격만 있는 단순한 맵으로"})), "JUNGLE"),
        "회로를 직접 들고 오게": (lambda d: (d["disk"].update(carry=True), d["text"].update(taken="\x07들었습니다.", dropped="\x06놓쳤습니다.")), "JUNGLE"),
        "추락 장면 없이": (lambda d: (d["ship"].pop("flying"), d["ship"].pop("from")), "FROST"),
        "뮤탈이 돌아다니게": (lambda d: (d["foes"].update(fly={"unit": "Zerg Mutalisk", "hp": 200, "armor": 0, "damage": 15}),
                                 d.update(roam=[{"foe": "fly", "cap": 3, "every": 30, "leg": 20, "path": [[62, 30], [100, 64], [66, 100], [26, 62]]}])), "JUNGLE"),
        "정해진 자리에서만 낫게": (lambda d: d["ship"].update(heal={"at": [64, 52], "every": 3}), "FROST"),
        "인원 보정은 꺼 줘": (lambda d: d.update(crowd=False), "JUNGLE"),
        "적이 정한 수만 나오게": (lambda d: d.update(ai=False), "JUNGLE"),
        "컴퓨터가 스스로 기지를 늘리게": (lambda d: (d.pop("raid"), d.update(ai={"level": "쉬움"})), "VILLAGE"),
        "마법사 직업을 넣어 줘": (lambda d: d["classes"][1].update(stages=[
            {"unit": "Tassadar (Templar)", "hp": 400, "shields": 200, "armor": 3, "damage": 20, "bonus": 2, "xp": 12},
            {"unit": "Zeratul (Dark Templar)", "hp": 600, "shields": 400, "armor": 5, "damage": 90, "bonus": 6},
            {"unit": "Tassadar/Zeratul (Archon)", "hp": 900, "shields": 900, "armor": 7, "damage": 160, "bonus": 10}]), "FROST"),
    }

    def saying(self, word):
        change, base = self.SAYINGS[word]
        design = copy.deepcopy(globals()[base])
        change(design)
        return design

    def test_what_people_may_say(self):
        for word in self.SAYINGS:
            with self.subTest(word):
                design = self.saying(word)
                D.check(design, STATS)
                w = self.start({2: design["classes"][0]["id"]}, design)
                self.assertEqual(w.step(20).our("phase"), HUNT)


class Options(unittest.TestCase):
    """선택 항목. 끄면 그대로이고, 켜면 뼈대를 건드리지 않고 하나씩 는다."""

    SHOP, SIGNAL = (O.merge(d, D.load(os.path.join(EXAMPLES, "more", f"{n}.json"))) for d, n in ((JUNGLE, "shop"), (FROST, "signal")))
    ORB, GUARD = "Unclean One (Defiler)", "Protoss Dragoon"

    def start(self, picks=None, design=None, ore=0):
        w = World(design or self.SHOP, list(picks or {1: "gun"})).step(1).choose(picks or {1: "gun"})
        w.ore = {p: ore for p in w.players}
        return w

    def test_off_is_the_same_as_before(self):
        # 선택 항목이 없던 때의 코드로 뽑은 지문이다. 뼈대나 예시를 일부러 고쳤을 때만 새로 적는다
        for design, want in ((JUNGLE, "bed3f97a1f517dd8"), (FROST, "02d6edb1608a7ad7")):
            self.assertEqual(trigger_print(design), want)
            self.assertFalse(O.slots(design) or O.units(design) or O.spots(design) or O.lines(design))

    def test_buying_costs_upgrade_points_and_not_experience(self):
        w = self.start(ore=7)
        w.score[1] = 1000
        w.move(1, "shop orb").step(3)
        self.assertEqual((len(w.find(1, self.ORB, "shelf")), w.ore[1], w.score[1]), (1, 4, 1000))
        self.assertIn("start", w.find(1, "Terran Marine")[0][2])                        # 사면 배 앞으로 돌아온다
        self.assertIn(self.ORB, w.safe)
        for want in ((2, 1), (2, 1)):                       # 다시 올려야 또 사고, 두 개가 끝이다
            w.send(1, "Terran Marine", "shop orb").step(1)
            self.assertEqual((len(w.find(1, self.ORB)), w.ore[1]), want)
        self.assertTrue(w.said(1, None, self.SHOP["options"]["supplies"]["text"]["full"]))

    def test_short_of_points_just_waits(self):
        """모자라면 밀어내지도 글을 띄우지도 않는다. 서 있다가 모이는 순간 하나만 사진다."""
        for good, unit in (("orb", self.ORB), ("guard", self.GUARD)):
            w = self.start(ore=2)
            seen = len(w.seen[1])
            w.move(1, f"shop {good}").step(5)
            self.assertEqual((w.find(1, unit), w.ore[1], len(w.seen[1])), ([], 2, seen))
            self.assertIn(f"shop {good}", w.find(1, "Terran Marine")[0][2])
            w.ore[1] = 9
            w.step(5)
            self.assertEqual((len(w.find(1, unit)), w.ore[1]), (1, 6))

    def test_nothing_comes_out_nothing_is_paid(self):
        w = self.start(ore=9)
        make = w.act
        w.act = lambda me, name, a: None if name == "Create Unit" and a[1] == self.ORB else make(me, name, a)
        w.move(1, "shop orb").step(2)
        self.assertEqual(w.ore[1], 9)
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
        """사도 진화는 제때 하고, 강화 점수는 버는 만큼 끝없이 나온다."""
        for design, shop in ((self.SHOP, "orb"), (self.SIGNAL, "backup")):
            grow, c = design["growth"], next(c for c in design["classes"] if c["id"] == "gun")
            w, price, paid = self.start(design=design), design["options"]["supplies"]["items"][0]["price"], 0
            for i in range(1, 41):
                w.score[1] = i * grow["point_every"]
                w.step(.3)
                hero = c["stages"][sum(w.score[1] >= e for e in grow["evolve"])]["unit"]
                self.assertEqual(len(w.find(1, hero)), 1)
                had = w.ore[1]
                w.send(1, hero, f"shop {shop}").step(.5).send(1, hero, "start")
                paid += had - w.ore[1]
                self.assertEqual(w.ore[1] + paid, i)
            self.assertEqual((paid % price, w.my(1, "stage")), (0, len(grow["evolve"]) + 1))
            self.assertGreater(paid, 0)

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
        for unit, word in (("Terran Medic", "classes medic 1단계"), ("Zerg Hydralisk", "foes mid"), ("Terran Siege Tank (Siege Mode)", "움직이지 못합니다")):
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
        mine = balance.series(design, STATS, design["aim"]["heads"], "섞어", 10)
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

    def test_upgrade_buildings_stay_apart(self):
        self.bad(lambda d: d.pop("labs"), "labs(강화 구역) 가 없습니다")
        self.bad(lambda d: d.update(labs=[1, 2]), "[x, y, 너비, 높이]")
        self.bad(lambda d: d["classes"][0].update(lab=[46, 67]), "bend.labs")
        design = copy.deepcopy(JUNGLE)                  # 까닭을 적으면 섞을 수 있다
        design["classes"][0]["lab"] = [46, 67]
        design["bend"] = {"labs": "대장간을 지키는 마을"}
        D.check(design, STATS)

    def test_the_frame_holds(self):
        self.bad(lambda d: d.update(disks=[]), "disks 가 비었습니다")
        self.bad(lambda d: d["classes"].__delitem__(slice(2, None)), "seats")
        self.bad(lambda d: d["growth"].update(evolve=[]), "bend.evolve")
        self.bad(lambda d: d["growth"].update(evolve=[5000]), "단계가 4개")
        self.bad(lambda d: d["bases"].__delitem__(slice(0, 2)), "사냥터", STATION)
        self.bad(lambda d: d["aim"].update(level="적당히"), "aim.level")
        self.bad(lambda d: d["aim"].update(minutes=[50, 20]), "aim.minutes")
        self.bad(lambda d: d["aim"].update(heads=9), "aim.heads")
        self.bad(lambda d: d.update(shop=[]), "모르는 칸")
        self.bad(lambda d: d.update(bend={"win": "그냥"}), "bend")
        self.bad(lambda d: d.pop("finale"), "finale")

    def test_taste_is_only_told(self):
        """구도와 습격은 취향이다. 거절하지 않고 알려 주기만 한다."""
        design = {**copy.deepcopy(JUNGLE), "ai": False}
        D.check(design, STATS)
        told = " ".join(D.hints(design, STATS))
        self.assertIn("습격이 없습니다", told)
        self.assertIn("가장 흔한 구도", told)
        self.assertNotIn("가장 흔한 구도", " ".join(D.hints(STATION, STATS)))
        told = " ".join(D.hints(JUNGLE, STATS))             # 모의로 못 재는 것은 막지 않고 못 쟀다고 알린다
        self.assertIn("습격은 모의에 없어 난이도를 못 쟀습니다", told)
        self.assertIn("(mage, fleet)은 난이도를 못 쟀습니다", told)
        self.assertIn("강화 계열이 바뀝니다", " ".join(D.hints(FROST, STATS)))

    def test_the_enemy_needs_what_it_builds_with(self):
        self.bad(lambda d: d.update(ai={"level": "쉽게"}), "ai.level")
        self.bad(lambda d: d.update(ai={"base": "moon"}), "없는 기지")
        self.bad(lambda d: d["classes"][4]["stages"].__setitem__(0, {"unit": "Zerg Mutalisk", "hp": 300, "armor": 1, "damage": 20, "bonus": 1}), "AI 가 만드는")
        self.bad(lambda d: d.update(mana={"번개": 3}), "mana")
        self.bad(lambda d: d["classes"][5]["stages"][0].pop("xp"), "xp")
        self.bad(lambda d: d["classes"][0]["stages"][0].update(spells=["스톰"]), "못 씁니다")

    def test_pieces_need_all_their_parts(self):
        f = lambda **k: lambda d: d["finale"].update(**k)
        self.bad(f(kind="party"), "finale.kind")
        self.bad(f(at=[31, 108]), "본거지 안", STATION)
        self.bad(lambda d: d["finale"].pop("hp"), "finale: hp", STATION)
        self.bad(lambda d: d["ship"].pop("heal"), "ship.heal.every", VILLAGE)
        self.bad(lambda d: d["text"].pop("final"), "text.final", STATION)
        self.bad(lambda d: d["text"].pop("fork"), "text.fork", STATION)
        self.bad(lambda d: d["growth"].pop("fork"), "growth.fork", STATION)
        self.bad(lambda d: d["growth"]["fork"].update(beacon="Terran Beacon"), "직업 비콘", STATION)
        self.bad(lambda d: d["roam"][0].update(foe="guard"), "다른 데서도", STATION)
        self.bad(lambda d: d["roam"][0].update(path=[[50, 50]]), "둘 이상", STATION)
        self.bad(lambda d: d["raid"]["gates"][0].update(foes={"ghost": 3}), "적 이름", STATION)
        self.bad(lambda d: d["raid"].pop("gates"), "올 적이 없습니다", STATION)
        self.bad(lambda d: d["lives"].pop("seconds"), "lives.seconds", STATION)
        self.bad(lambda d: d["lives"]["rescue"].update(at=[77, 53]), "4칸", VILLAGE)
        self.bad(lambda d: d["ship"].pop("from"), "함께")
        self.bad(lambda d: d["classes"][0]["stages"][1][1].update(after=9), "진화할 길이 없습니다", STATION)

    def test_copies_are_refused(self):
        for k in (0, 1, 2, 3):                          # 뒤집은 것도 같은 구도다
            twin = copy.deepcopy(JUNGLE)
            turn = lambda at: [127 - at[0] if k & 1 else at[0], 127 - at[1] if k & 2 else at[1]]
            twin["ship"]["at"] = turn(twin["ship"]["at"])
            for b in twin["bases"]:
                b["at"] = turn(b["at"])
            self.assertEqual(len(D.likeness(twin, JUNGLE, "정글")), 3, k)
        twin["bend"] = {"copy": "정글 맵이랑 비슷하게 해 줘"}
        self.assertEqual(D.likeness(twin, JUNGLE, "정글"), [])
        all_four = [JUNGLE, FROST, STATION, VILLAGE]
        for a in all_four:
            for b in all_four:
                if a is not b:
                    self.assertEqual(D.likeness(a, b, "다른 예시"), [])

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
        self.bad(lambda d: (d["classes"].__delitem__(2), d["classes"].__delitem__(0), d.update(players=2, bend={"players": "둘이서"}), d["aim"].update(heads=2)), "하늘을 쏘거나", VILLAGE)
        self.bad(lambda d: d["classes"][0]["stages"][1].update(damage=5), "약해집니다")
        self.bad(lambda d: d["growth"].update(armor=0, points=255), "bend.upgrade")

    def test_levels_and_seats_need_a_reason_to_be_less(self):
        """강화는 0~255, 사람은 여섯이 기본이다. 까닭을 적으면 적은 값대로 나온다."""
        for change in (dict(attack=16), dict(armor=14, points=269), dict(points=24), dict(start_level=3, attack=252, armor=252, points=504)):
            self.bad(lambda d: d["growth"].update(change), "bend.levels")
        self.bad(lambda d: d["growth"].update(attack=256), "255")
        self.bad(lambda d: d.update(players=4), "bend.players")
        self.bad(lambda d: d.update(players=7), "1~6")
        self.bad(lambda d: d.update(crowd=[1, 2]), "crowd")
        self.bad(lambda d: d.update(crowd=[1, 2, 3, 4, 5, 6]), "AI 가 병력을 못 만듭니다")
        self.bad(lambda d: d.update(crowd=[1.5, 2, 2, 2, 2, 2]), "crowd")
        told = " ".join(D.hints(JUNGLE, STATS))
        self.assertIn("인원 보정이 켜져 있습니다", told)
        self.assertIn("인원 보정을 껐습니다", " ".join(D.hints({**JUNGLE, "crowd": False}, STATS)))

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
        self.judge(hard, ("난이도 '보통' 에 안 맞습니다",))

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
        self.build(lambda d: d["terrain"].update(layers=[]), "빈 벌판")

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
        for name, (_, speed, ups, _, _) in D.own_units().items():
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
        for at in [c["pad"] for c in design["classes"]] + list(O.spots(design).values()) + list(P.home(design).values()):
            near = max(sight * 32 - math.dist(eye, [v * 32 + 16 for v in at]) for eye, sight in eyes)
            self.assertGreater(near, 48, f"{at} 이 시작할 때 안 보인다")

    def upgraded(self, cli, design):
        """사람이 부리는 유닛의 사업·속업이 저장한 맵에서 처음부터 되어 있는지."""
        cli.run("chk", cli.path, cli.path + ".chk")
        with open(cli.path + ".chk", "rb") as f:
            raw = f.read()
        pos = recipe.sections(raw)[b"PUPx"]
        mine = [s["unit"] for c in design["classes"] for s in D.bodies(c)] + [s["unit"] for _, s, _ in O.followers(design)]
        for name in mine:
            for up in gifts(name):
                for p in range(design["players"]):       # 가장 높은 단계, 시작 단계, 기본값을 쓰는지
                    got = [raw[pos + at + p * 61 + up] for at in (0, 732, 1586)]
                    self.assertEqual(got, [1, 1, 0], f"{name} 의 업그레이드 {up}, Player {p + 1}")

    def test_upgrade_buildings_are_where_nobody_walks(self):
        """저장한 맵: 강화 건물은 모두 강화 구역에 있고, 걸어서 못 가고, 무적이고, 본거지와 사냥터 밖이다."""
        for design in (JUNGLE, FROST, STATION, VILLAGE):
            cli, info = self.make(design)
            x, y, w, h = design["labs"]
            kinds = {n for c in design["classes"] for n in D.tools(design, STATS, c)}
            mine = [u for u in cli.units() if u["owner"] == D.KEEP and u["type_name"] in kinds]
            self.assertEqual(len(mine), sum(len(D.tools(design, STATS, c)) * D.seats(c) for c in design["classes"]))
            area = terrain.reach_map(scmap.walk_grid(cli, design["terrain"]["tileset"], 0, 0, *design["size"]), tuple(design["ship"]["start"]), (), 2)
            for u in mine:
                at = (u["x"] / 32, u["y"] / 32)
                self.assertTrue(x <= at[0] <= x + w and y <= at[1] <= y + h, u)
                self.assertFalse(any(math.dist((i / 4, j / 4), at) < 2 for i, j in area), u)
                self.assertGreater(math.dist(at, design["ship"]["at"]), design["ship"]["radius"] * 1.3)
                self.assertTrue(all(math.dist(at, b["at"]) > b["radius"] for b in design["bases"]), u)
            text = rules.triggers(design, STATS, info["slots"])
            for c in design["classes"]:
                self.assertIn(f'Center View("lab {c["id"]} 1")', text)
        design = copy.deepcopy(JUNGLE)                  # 언덕 대신 평지면 걸어 들어갈 수 있으니 거절한다
        next(lay for lay in design["terrain"]["layers"] if {"labs": 5} in lay.get("shapes", []))["paint"] = "Jungle"
        with self.assertRaisesRegex(D.Rejected, "걸어갈 수 있습니다"):
            self.make(design)
        design = copy.deepcopy(JUNGLE)
        design["labs"] = [64, 3, 20, 6]
        with self.assertRaisesRegex(D.Rejected, "다 안 들어갑니다"):
            self.make(design)

    def test_read_back_sees_a_changed_number(self):
        cli, _ = self.make(FROST)
        cli.edit("unitdef", "set", cli.path, str(STATS["Protoss Nexus"]["id"]), "--hp", "12000")
        self.assertIn("Protoss Nexus", " ".join(recipe.read_back(cli.path, FROST, STATS)))

    def test_every_word_comes_from_the_design(self):
        mark = lambda v: ({k: mark(x) for k, x in v.items()} if isinstance(v, dict)
                          else [mark(x) for x in v] if isinstance(v, list)
                          else "\n".join("@" + ln if ln else ln for ln in v.split("\n")))
        for design in (JUNGLE, FROST, STATION, VILLAGE):
            design = copy.deepcopy(design)
            design["text"] = mark(design["text"])
            for where, spec in D.fighters(design):
                if where.split()[0] in ("classes", "foes", "finale"):
                    spec["name"] = "@" + rules.shown(spec)
            for _, row in P.signs(design):
                row["sign"] = "@" + row["sign"]
            if "posts" in design["ship"]:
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
            design.update({k: plain[k] for k in ("aim", "ai", "mana")})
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

    def test_what_people_may_say_makes_maps(self):
        """말대로 바꾼 설계가 맵까지 나오는지. 난이도는 여기서 안 본다."""
        for word in ("두 군데서 번갈아 쳐들어오게", "정해진 자리에서만 낫게", "친구랑 같은 직업을 고르게", "추락 장면 없이", "뮤탈이 돌아다니게"):
            with self.subTest(word):
                self.make(Pieces().saying(word))

    def test_square_rooms(self):
        """네모난 방: 벽은 새지 않고, 틈으로만 드나든다."""
        ground = {"tileset": 5, "base": "Dirt", "seed": 3, "rects": [
            {"floor": "Dried Mud", "box": [0, 0, 64, 64]}, {"room": [10, 10, 20, 16], "floor": "Dirt", "gaps": [["s", 8, 4]]},
            {"room": [34, 10, 20, 16], "floor": "Compound"}, {"wall": [10, 40, 12, 4]}, {"void": [40, 40, 6, 6]}]}
        with tempfile.TemporaryDirectory() as folder:
            cli = scmap.new_map(os.path.join(folder, "x.scx"), 64, 64, 5, terrain="Dirt", melee=False)
            terrain.draw(cli, {"size": [64, 64], "terrain": ground, "ship": {"at": [5, 5], "radius": 2}, "bases": [], "disks": []}, 3)
            grid = scmap.walk_grid(cli, 5, 0, 0, 64, 64)
            area = terrain.reach_map(grid, (5, 5))
            inside = lambda x, y: (4 * x + 2, 4 * y + 2) in area
            self.assertTrue(inside(20, 16) and inside(5, 50))
            self.assertFalse(inside(44, 16) or inside(14, 41) or inside(42, 42) or inside(11, 10))
            for wrong, word in (({"room": [11, 10, 20, 16], "floor": "Dirt"}, "짝수"), ({"floor": "Lava", "box": [0, 0, 4, 4]}, "없습니다"), ({"pit": [0, 0, 2, 2]}, "하나의 꼴")):
                with self.assertRaisesRegex(ValueError, word):
                    terrain.draw(cli, {"size": [64, 64], "terrain": {**ground, "rects": [wrong]}, "ship": {"at": [5, 5], "radius": 2}, "bases": [], "disks": []}, 3)

    def test_copying_an_example_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path, err = os.path.join(folder, "mine.json"), io.StringIO()
            with open(path, "w", encoding="utf-8") as f:
                json.dump(JUNGLE, f, ensure_ascii=False)
            with contextlib.redirect_stderr(err):
                self.assertEqual(recipe.main(["--design", path, os.path.join(folder, "x.scx")]), 1)
            self.assertIn("[닮음]", err.getvalue())
            self.assertFalse(os.path.exists(os.path.join(folder, "x.scx")))
        self.assertEqual(recipe.alike(os.path.join(EXAMPLES, "jungle.json"), JUNGLE), [])

    def test_the_enemy_can_build_and_cast_what_it_should(self):
        """저장된 맵: 적은 모두 만들 수 있고, 사람은 못 만들고, 싸게 만든 마법은 적에게 막혀 있다."""
        for design in (JUNGLE, FROST, {**JUNGLE, "ai": False}, Origin.reaver()):
            cli, _ = self.make(design)
            cli.run("chk", cli.path, cli.path + ".chk")
            with open(cli.path + ".chk", "rb") as f:
                raw = f.read()
            at = recipe.sections(raw)
            puni, ptex, unix, tecx = (at[k] for k in (b"PUNI", b"PTEx", b"UNIx", b"TECx"))
            can = lambda p, u: raw[puni + (p - 1) * 228 + u] and not raw[puni + 2964 + (p - 1) * 228 + u]
            self.assertEqual(all(can(8, u) for u in range(228)), T.on(design))
            ammo = {STATS[M.AMMO[s["unit"]][0]]["id"] for c in design["classes"] for s in D.bodies(c) if s["unit"] in M.AMMO}
            self.assertEqual({u for u in range(228) if can(1, u)}, ammo)
            for tech, cost in M.mana(design, recipe.techs(design)).items():
                self.assertEqual(struct.unpack_from("<H", raw, tecx + 44 + 3 * 88 + 2 * tech)[0], cost)
                self.assertEqual([raw[ptex + (p - 1) * 44 + tech] for p in (1, 8)], [1, 0])
            row, ling = at[b"SIDE"], STATS[design["foes"][next(iter(design["foes"]))]["unit"]]
            self.assertEqual(raw[row + 7], {"zerg": 0, "protoss": 2}[T.race(design)])
            self.assertEqual(struct.unpack_from("<H", raw, unix + 228 * 8 + 2 * ling["id"])[0], ling["build_time"] if T.on(design) else 1)
            kinds = [u["type_name"] for u in cli.units() if u["type_name"] in (T.MINERAL, *[r[1] for r in T.RACES.values()])]
            self.assertEqual(len(kinds) > 11, T.on(design))

    def test_seats_levels_and_keeper_in_the_saved_map(self):
        """저장한 맵: 사람 여섯에 컴퓨터 둘, 강화는 0~255, 맡아 둔 것은 모두 중립. 까닭을 적은 설계는 적은 값대로다."""
        for design, people, top in ((STATION, 6, 255), (VILLAGE, 6, 255), (Pieces().saying("업글은 20까지만"), 6, 20), (Pieces().saying("둘이서만 할 거야"), 2, 255)):
            cli, _ = self.make(design)
            cli.run("chk", cli.path, cli.path + ".chk")
            with open(cli.path + ".chk", "rb") as f:
                raw = f.read()
            at = recipe.sections(raw)
            seats = [raw[at[b"OWNR"] + i] for i in range(8)]
            self.assertEqual(([i for i, v in enumerate(seats, 1) if v == 6], [i for i, v in enumerate(seats, 1) if v == 5]), (list(range(1, people + 1)), [7, 8]))
            for up in {u for c in design["classes"] for ups in D.upgrades_of(STATS, c) for u in ups}:
                for p in range(people):
                    self.assertEqual([raw[at[b"PUPx"] + k + p * 61 + up] for k in (0, 732, 1586)], [top, 0, 0], up)
            self.assertEqual(set(raw[at[b"MASK"]:at[b"MASK"] + design["size"][0] * design["size"][1]]), {0x3F})       # 사람 여섯은 검고 컴퓨터 둘은 걷혔다
            # 트리거로 세우는 건물: 주인이 가 본 땅이고, 지을 수 있는 평지라야 선다
            ground = terrain.build_grid(cli, design["terrain"]["tileset"], design["size"])
            x, y = design["ship"]["upgrade"]
            self.assertTrue(terrain.flat(ground, x - 1, y - 1, 3, 2))
            starts = [u["owner"] for u in cli.units() if u["type_name"] == "Start Location"]
            self.assertEqual(sorted(starts), [*range(1, people + 1), 7, 8])
            self.assertFalse({u["owner"] for u in cli.units()} - {7, 8, 12, *range(1, people + 1)})

    def test_free_units_make_maps(self):
        """저장한 맵을 다시 읽어 그 유닛이 적은 능력치로 들어 있는지 본다."""
        for g in (Free.tanks(), Free.strange()):
            D.check(g, STATS)
            cli, info = self.make(g)
            cli.run("chk", cli.path, cli.path + ".chk")
            with open(cli.path + ".chk", "rb") as f:
                raw = f.read()
            at, text = recipe.sections(raw), rules.triggers(g, STATS, info["slots"])
            for where, s in D.fighters(g):
                n = STATS[s["unit"]]["id"]
                self.assertEqual(raw[at[b"UNIx"] + n], 0, where)
                for w in D.weapons(STATS, s["unit"]):
                    self.assertEqual(struct.unpack_from("<H", raw, at[b"UNIx"] + 228 * 16 + 2 * w)[0], s["damage"], where)
            for s in g["foes"].values():
                self.assertIn(f'"{s["unit"]}"', text)
        self.assertIn('Modify Unit Hanger Count("Player 8", "Protoss Reaver"', text)
        self.assertEqual(raw[at[b"PTEx"] + 5], 0)         # 탱크가 없는 맵은 시즈 모드도 닫혀 있다

    def test_scouts_are_quick(self):
        # 스카웃의 강화 건물이 이 설계의 적 건물과 같아 적 건물을 바꿔 둔다
        design = json.loads(json.dumps(FROST).replace("Protoss Cybernetics Core", "Protoss Observatory"))
        design["ai"] = False                                # 프로토스 AI 가 스카웃을 만든다
        D.swap(design, ["bat.1=스카웃", "bat.2=모조", "bat.3=아르타니스"])
        D.check(design, STATS)
        self.make(design)


if __name__ == "__main__":
    unittest.main()
