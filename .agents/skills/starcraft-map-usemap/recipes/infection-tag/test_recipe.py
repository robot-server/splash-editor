#!/usr/bin/env python3
"""감염 술래잡기 레시피 검사. 참고한 맵 없이 돈다.

    python3 test_recipe.py            # 전부
    python3 test_recipe.py Flow       # 트리거 흐름만 (설치본도 CLI 도 필요 없다)
    python3 test_recipe.py Refuse     # 망친 설계를 거절하는지 (설치본도 CLI 도 필요 없다)

두 예시 설계의 트리거 글을 작은 해석기로 돌려 감염·진화·문·빌리기·승패·컴퓨터 술래가 이어지는지 본다.
SPLASH_CLI 와 SC_INSTALL 이 있으면 맵도 만들어 글·유닛 바꾸기, 더 얹기, 거절된 맵 남기기를 본다.
"""
import collections
import contextlib
import copy
import io
import json
import math
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import recipe  # noqa: E402
import simulate  # noqa: E402

EX = os.path.join(HERE, "examples")
EXTRAS = os.path.join(HERE, "extras")
DESIGNS = [os.path.join(EX, n) for n in sorted(os.listdir(EX))]
LAB = os.path.join(EX, "underground-lab.json")
MARK = "@"
HANGUL = re.compile("[가-힣]")
P7, P8 = recipe.PROPS, recipe.FOE
READY = all(os.environ.get(k) for k in ("SPLASH_CLI", "SC_INSTALL"))


def marked(data):
    """플레이어가 보는 글 앞에 모두 표시를 붙인다. 설계를 거치지 않은 글이 있으면 표시가 없어 드러난다."""
    mark = lambda v: {k: mark(x) for k, x in v.items()} if isinstance(v, dict) else [mark(x) for x in v] if isinstance(v, list) else MARK + v
    data = copy.deepcopy(data)
    data["text"] = mark(data["text"])
    for row in [data["runner"], *data["forms"], *data["blockers"], *data.get("scenery", []), *(d[e] for d in data["doors"] for e in "ab")]:
        for key in ("name", "say"):
            if row.get(key):
                row[key] = MARK + row[key]
    return data


class Unit:
    def __init__(self, owner, kind, x, y):
        self.owner, self.kind, self.x, self.y, self.goal = owner, kind, x, y, None


class World:
    """트리거를 도는 순서 그대로 돌린다. 유닛은 벽 없이 곧장 걷는다. 단위는 타일이다."""

    LINE = re.compile(r"^\t(.+?)\((.*)\);$", re.M)
    ARG = re.compile(r'\s*(?:"((?:[^"\\]|\\.)*)"|([^,"]+))')
    SPEED = {k: v * recipe.FPS / 32 / recipe.CYCLES for k, v in {**{u: r[0] for u, r in recipe.RUNNERS.items()}, **recipe.ZOMBIES}.items()}

    def __init__(self, people, design=LAB, seed=1, extras=()):
        data = recipe.read(design)
        data["text"]["messages"] = {k: f"#{k}#" + "".join(re.findall(r"\{[^}]*\}", v)) for k, v in data["text"]["messages"].items()}
        self.D = D = recipe.Design(data)
        self.text = recipe.Script(D).build()
        self.forms = [f["unit"] for f in D.forms]
        self.runner, self.blocks = D.runner["unit"], [b["unit"] for b in D.blockers]
        self.rng, self.box, self.units, self.orders = random.Random(seed), {}, [], []
        # 로케이션 자리는 실제로 맵을 만드는 함수에게서 그대로 얻는다.
        maker = recipe.Builder.__new__(recipe.Builder)
        maker.D = D
        maker.area = lambda name, x, y, w, h: self.box.__setitem__(name, [x + w / 2, y + h / 2, w / 2, h / 2])
        maker.locations()
        for name in extras:
            path = os.path.join(EXTRAS, name)
            with open(path, encoding="utf-8") as f:
                if name.endswith(".txt"):
                    self.text += recipe.SEP + recipe.tokens(f.read().strip(), D)
                else:
                    for loc in json.load(f)["locations"]:
                        maker.area(loc["name"], *loc["rect"])
        self.people = [f"Player {i}" for i in range(1, people + 1)]
        self.units += [Unit(f"Player {i}", self.runner, *self.mid(at)) for i, at in enumerate(data["starts"], 1)]
        self.units += [Unit(P7, p["unit"], *self.mid(p["at"])) for p in data["props"]]
        self.live = {w: [] for w in [*recipe.HUMANS, P7, P8]}
        for block in self.text.split(recipe.SEP.strip()):
            cond, act = block.split("Actions:")
            acts = self.calls(act)
            if {n for n, _ in acts} <= {"Wait", "Preserve Trigger"}:     # 하이퍼 트리거
                continue
            one = (self.calls(cond), acts, any(n == "Preserve Trigger" for n, _ in acts))
            for who in re.findall(r'"([^"]+)"', block.strip().split("\n")[0]):
                self.live[who].append(one)
        self.deaths, self.switch, self.money, self.said, self.ended = {}, {}, {}, [], {}
        self.ally, self.centers = {}, []
        self.timer = self.clock = 0.0

    @staticmethod
    def mid(at):
        return at[0] + .5, at[1] + .5

    def calls(self, part):
        return [(n, [a or b.strip() for a, b in self.ARG.findall(v)]) for n, v in self.LINE.findall(part)]

    # -- 유닛 ---------------------------------------------------------
    def isa(self, u, kind):
        return kind in (u.kind, "Any unit", "Men")               # 이 맵에서 움직이는 것은 모두 Men 이다

    def find(self, who, kind, where="Anywhere"):
        out = [u for u in self.units if (u.owner == who or who == "Force 1" and u.owner != P8) and self.isa(u, kind)]
        if where == "Anywhere":
            return out
        x, y, w, h = self.box[where]
        return [u for u in out if abs(u.x - x) <= w and abs(u.y - y) <= h]

    def drop(self, gone):
        self.units = [u for u in self.units if not any(u is g for g in gone)]

    def holds(self, me, name, a):
        a = [me if x == recipe.ME else x for x in a]
        test = lambda v, how, n: {"At least": v >= int(n), "At most": v <= int(n), "Exactly": v == int(n)}[how]
        if name == "Always":
            return True
        if name == "Deaths":
            return test(self.deaths.get((a[0], a[1]), 0), a[2], a[3])
        if name == "Bring":
            return test(len(self.find(a[0], a[1], a[2])), a[3], a[4])
        if name == "Command":
            return test(len(self.find(a[0], a[1])), a[2], a[3])
        if name == "Switch":
            return self.switch.get(a[0], False) == (a[1] == "set")
        if name == "Accumulate":
            return test(self.money.get((a[0], a[3]), 0), a[1], a[2])
        if name == "Countdown Timer":
            return test(math.ceil(self.timer), a[0], a[1])
        if name == "Elapsed Time":
            return test(int(self.clock), a[0], a[1])
        raise AssertionError(f"모르는 조건 {name}")

    def act(self, me, name, a):
        a = [me if x == recipe.ME else x for x in a]
        change = lambda old, how, n: {"Set To": int(n), "Add": old + int(n), "Subtract": max(0, old - int(n))}[how]
        if name == "Set Deaths":
            self.deaths[a[0], a[1]] = change(self.deaths.get((a[0], a[1]), 0), a[2], a[3])
        elif name == "Set Switch":
            self.switch[a[0]] = self.rng.random() < .5 if a[1] == "randomize" else a[1] == "set"
        elif name == "Set Resources":
            self.money[a[0], a[3]] = change(self.money.get((a[0], a[3]), 0), a[1], a[2])
        elif name == "Set Countdown Timer":
            self.timer = change(self.timer, a[0], a[1])
        elif name == "Create Unit":
            self.units += [Unit(a[0], a[1], *self.box[a[3]][:2]) for _ in range(int(a[2]))]
        elif name == "Remove Unit":
            self.drop(self.find(a[0], a[1]))
        elif name == "Give Units to Player":
            for u in self.find(a[0], a[2], a[4]):
                u.owner = a[1]
        elif name == "Set Alliance Status":
            self.ally[me, a[0]] = a[1]
        elif name == "Center View":
            self.centers.append((me, a[0]))
        elif name == "Move Unit":
            for u in self.find(a[0], a[1], a[3]):
                u.x, u.y, u.goal = *self.box[a[4]][:2], None
        elif name == "Move Location":
            got = self.find(a[0], a[1], a[2])
            if got:
                self.box[a[3]][:2] = [got[0].x, got[0].y]
        elif name == "Order":
            for u in self.find(a[0], a[1], a[2]):
                u.goal = tuple(self.box[a[3]][:2])
                self.orders.append((a[2], a[3], a[4]))
        elif name == "Display Text Message":
            self.said.append((me, a[1]))
        elif name in ("Victory", "Defeat"):
            self.ended[me] = name

    def cycle(self):
        for who in [*self.people, P7, P8]:
            keep = []
            for t in self.live[who]:
                conds, acts, again = t
                fire = all(self.holds(who, *c) for c in conds)
                if fire:
                    for a in acts:
                        self.act(who, *a)
                if again or not fire:
                    keep.append(t)
            self.live[who] = keep
        for u in self.units:
            if u.goal and u.kind in self.SPEED:
                dx, dy, step = u.goal[0] - u.x, u.goal[1] - u.y, self.SPEED[u.kind]
                far = math.hypot(dx, dy)
                u.x, u.y = u.goal if far <= step else (u.x + dx / far * step, u.y + dy / far * step)
        tick = 1 / recipe.CYCLES / recipe.TIMER_UNIT
        self.clock += tick
        self.timer = max(0, self.timer - tick)

    def run(self, seconds, until=None):
        for _ in range(round(seconds * recipe.CYCLES)):
            self.cycle()
            if until and until():
                return True
        return False

    # -- 검사하는 쪽에서 쓰는 것 -----------------------------------------
    def var(self, who, name):
        return self.deaths.get((who, recipe.VAR[name]), 0)

    def heard(self, who, key):
        return sum(w == who and f"#{key}#" in s for w, s in self.said)

    def go(self, at, who="Player 1"):
        u = self.me(who)
        u.x, u.y, u.goal = *at, None

    def me(self, who="Player 1"):
        return next(u for u in self.units if u.owner == who and u.kind in (self.runner, *self.forms))

    def drop_foes(self):
        """컴퓨터 술래를 치워 한 가지 규칙만 본다."""
        self.drop(self.find(P8, "Men"))
        self.live[P8] = [t for t in self.live[P8] if not any(n == "Create Unit" and a[0] == P8 for n, a in t[1])
                         and not any(n == "Set Deaths" and a[1] == recipe.VAR["phase"] and a[3] == str(recipe.NO_ZOMBIE) for n, a in t[1])]

    def begin(self):
        """첫 술래가 나온 직후까지 돌린다."""
        assert self.run(60, lambda: self.var(P8, "phase") == recipe.PLAY)
        self.run(0.3)
        return self

    def roles(self, n):
        return [p for p in self.people if self.var(p, "role") == n]

    def side(self, i, key):
        return self.mid(self.D.sides[i][key])

    def empty(self, room):
        """그 방에서 막을 유닛과 문에서 떨어진 자리."""
        c = self.D.room_of.index(room)
        x, y, w, h = self.D.cells[c]
        busy = [(u.x, u.y) for u in self.units if u.owner == P7] + [self.side(i, "mouth") for i in range(len(self.D.sides))]
        return max(((x + i + .5, y + j + .5) for i in range(w) for j in range(h)), key=lambda t: min(math.dist(t, b) for b in busy))


class Flow(unittest.TestCase):
    def test_absent_players_and_first_computer_zombie(self):
        for path in DESIGNS:
            w = World(1, path)
            w.run(5)
            self.assertEqual([len(w.find(h, "Any unit")) for h in recipe.HUMANS], [1, 0, 0, 0, 0, 0])
            w.begin()
            self.assertEqual(w.roles(1), ["Player 1"])
            self.assertEqual([u.kind for u in w.find(P8, "Men")], [w.forms[w.D.d["alone"][0]["form"]]])
            self.assertEqual(w.heard("Player 1", "go"), 1)

    def test_computer_never_stands_still(self):
        """대원이 방을 옮겨 다녀도, 네모가 겹친 자리에서도 컴퓨터 술래는 서 있지 않고 마침내 잡는다."""
        for path in DESIGNS:
            w = World(1, path, seed=3).begin()
            w.deaths["Player 1", recipe.VAR["safe"]] = 10 ** 6      # 잡히지 않게 두고 움직임만 본다
            rooms, still, last, longest = len(w.D.d["rooms"]), collections.Counter(), {}, 0
            for n in range(200 * recipe.CYCLES):
                if n % (15 * recipe.CYCLES) == 0:
                    w.go(w.empty(n // (15 * recipe.CYCLES) % rooms))
                w.cycle()
                for u in w.find(P8, "Men"):
                    at = (round(u.x, 2), round(u.y, 2))
                    near = math.dist(at, (w.me().x, w.me().y)) < 1.5
                    still[u.kind] = still[u.kind] + 1 if last.get(u.kind) == at and not near else 0
                    last[u.kind] = at
                    longest = max(longest, still[u.kind])
            self.assertLess(longest / recipe.CYCLES, w.D.d["hunter"]["wander"] / 4 + 1.5, path)
            w = World(1, path).begin()
            w.go(w.empty(0))
            self.assertTrue(w.run(240, lambda: not w.roles(1)), path)

    def test_computer_breaks_a_blocked_door(self):
        w = World(1).begin()
        i = next(i for i, s in enumerate(w.D.sides) if s["door"] == 0)
        block, foe = w.find(P7, w.blocks[0])[0], w.find(P8, "Men")[0]
        block.x, block.y = w.side(i, "mouth")
        foe.x, foe.y, foe.goal = block.x, block.y, None
        w.orders.clear()
        w.run(0.5)
        self.assertIn((f"front {i}", f"mouth {i}", "attack"), w.orders)
        self.assertEqual(w.orders[-1][2], "attack")                    # 걸어가라는 명령에 밀리지 않는다

    def test_touch_turns_runner_and_loses_alone(self):
        w = World(1).begin()
        foe = w.find(P8, "Men")[0]
        at = foe.x, foe.y
        w.go(at)
        w.run(0.3)
        self.assertEqual((w.var("Player 1", "role"), w.me().kind), (2, w.forms[0]))
        self.assertLess(math.dist((w.me().x, w.me().y), at), 1.5)          # 그 자리에서 바뀐다
        w.run(4)
        self.assertEqual((w.ended["Player 1"], w.heard("Player 1", "lose_alone")), ("Defeat", 1))

    def test_killing_the_first_one_brings_the_next_at_once(self):
        w = World(1).begin()
        w.run(5)
        w.drop(w.find(P8, "Men"))
        w.run(1)
        self.assertFalse(w.ended)
        self.assertEqual([u.kind for u in w.find(P8, "Men")], [w.forms[w.D.d["alone"][1]["form"]]])
        self.assertEqual(w.heard("Player 1", "more"), 1)
        w.drop(w.find(P8, "Men"))
        w.run(1)
        self.assertEqual((w.ended["Player 1"], w.heard("Player 1", "win_kill")), ("Victory", 1))

    def test_one_first_zombie_for_every_crowd(self):
        for path in DESIGNS:
            for n in range(2, 7):
                for seed in range(3):
                    w = World(n, path, seed)
                    here = {p: (w.me(p).x, w.me(p).y) for p in w.people}
                    w.begin()
                    first = w.roles(2)
                    self.assertEqual(len(first), 1, (n, seed))
                    self.assertLess(math.dist((w.me(first[0]).x, w.me(first[0]).y), here[first[0]]), 0.1)
                    self.assertEqual((w.heard(first[0], "picked"), w.heard(first[0], "go")), (1, 0))
                    self.assertFalse(w.find(P8, "Men"))

    def test_catches_do_not_chain_and_evolve(self):
        for path in DESIGNS:
            w = World(6, path, seed=3).begin()
            w.drop_foes()
            host, crew = w.roles(2)[0], w.roles(1)
            for i, p in enumerate(crew):
                w.go(w.empty(0) if i < 2 else w.empty(i), p)
            w.run(2.1)
            w.go(w.empty(0), host)
            w.run(0.3)
            self.assertEqual(len(w.roles(1)), 4)                       # 붙어 있던 두 명이 한꺼번에 넘어가지 않는다
            w.run(1.5)
            self.assertEqual(len(w.roles(1)), 3)
            for r in w.roles(2):                                       # 방금 잡힌 사람은 치워 두고 한 명만 잡게 한다
                if r != host:
                    w.go(w.empty(1), r)
            for want in (1, 2):
                need = w.D.forms[want]["catches"]
                while w.money.get((host, "gas"), 0) < need:
                    p = w.roles(1)[0]
                    w.go((w.me(p).x, w.me(p).y), host)
                    self.assertTrue(w.run(3, lambda: w.var(p, "role") == 2))
                    w.go(w.empty(1), p)
                w.run(0.3)
                self.assertEqual(w.me(host).kind, w.forms[want], path)

    def test_who_wins(self):
        w = World(3, seed=2).begin()                                   # 모두 감염되면 술래가 이긴다
        host = w.roles(2)[0]
        for p in w.roles(1):
            w.go((w.me(host).x, w.me(host).y), p)
        w.run(8)
        self.assertEqual(set(w.ended.values()), {"Victory"})
        w = World(3, seed=2).begin()                                   # 시간이 다 되면 대원이 이긴다
        w.drop_foes()
        for k, p in enumerate(w.people):
            w.go(w.empty(k), p)
        self.assertFalse(w.run(w.D.n["survive"] - 5, lambda: w.ended))
        w.run(8)
        for p in w.people:
            self.assertEqual(w.ended[p], "Victory" if w.var(p, "role") == 1 else "Defeat")
        w = World(3, seed=2).begin()                                   # 술래가 모두 죽으면 대원이 이긴다
        host = w.roles(2)[0]
        w.drop(w.find(host, "Men"))
        w.run(4)
        self.assertEqual((w.ended[host], w.heard(host, "zombie_dead"), w.heard(host, "lose_dead")), ("Defeat", 1, 1))
        self.assertEqual([w.ended[p] for p in w.roles(1)], ["Victory"] * 2)

    def test_every_door_goes_to_its_partner(self):
        for path in DESIGNS:
            w = World(2, path).begin()
            w.drop_foes()
            p = w.roles(1)[0]
            for i, s in enumerate(w.D.sides):
                w.deaths[p, recipe.VAR["safe"]] = 10 ** 6
                w.go(w.side(i, "in"), p)
                w.run(0.5)                                             # 나온 뒤에 도로 빨려 들어가지 않는다
                self.assertEqual((w.me(p).x, w.me(p).y), w.side(i ^ 1, "out"), (path, i))
            far = [i for i, s in enumerate(w.D.sides) if s["say"]]
            self.assertEqual(sorted({b for q, b in w.centers if q == p}), sorted(f"exit {i}" for i in far))

    def test_borrow_until_leaving_the_room(self):
        """다가가면 내 유닛이 되고, 같은 방에서는 멀리 떨어져도 내 것이다. 방을 나가면 그 자리에 남는다."""
        for path in DESIGNS:
            w = World(2, path).begin()
            w.drop_foes()
            p, host = w.roles(1)[0], w.roles(2)[0]
            w.go((-9, -9), host)
            for block in w.find(P7, "Men"):
                cell = w.D.cell_at((int(block.x), int(block.y)))
                room, at = w.D.room_of[cell], (block.x, block.y)
                w.go(at, p)
                w.run(0.3)
                self.assertEqual(block.owner, p)
                for c in [c for c, r in enumerate(w.D.room_of) if r == room]:      # 방 안 어디로 가든, ㄴ자 방의 다른 네모여도
                    x, y, a, b = w.D.cells[c]
                    for spot in ((x, y), (x + a - 1, y), (x, y + b - 1), (x + a - 1, y + b - 1), w.D.middle(c)):
                        w.go(w.mid(spot), p)
                        w.run(0.2)
                        self.assertEqual(block.owner, p, (path, room, spot))
                w.go(w.empty((room + 1) % len(w.D.d["rooms"])), p)
                w.run(0.3)
                self.assertEqual((block.owner, block.x, block.y), (P7, *at))
            self.assertEqual(w.heard(p, "borrow"), 1)

    def test_borrowed_unit_returns_when_caught(self):
        w = World(2).begin()
        w.drop_foes()
        p, host = w.roles(1)[0], w.roles(2)[0]
        block = w.find(P7, w.blocks[0])[0]
        w.go((block.x + 1, block.y), host)                             # 술래는 못 빌리고, 막힌 것은 부술 수 있다
        w.run(0.3)
        self.assertEqual((block.owner, w.ally[host, P7]), (P7, "Enemy"))
        w.go((block.x + 1, block.y), p)                                # 빌린 채 잡혀도 돌려놓는다
        w.run(3)
        self.assertEqual((w.var(p, "role"), block.owner), (2, P7))

    def test_alliances_follow_roles(self):
        w = World(4, seed=1).begin()
        w.drop_foes()
        w.run(1)
        for a in w.people:
            for b in w.people:
                if a != b:
                    same = w.var(a, "role") == w.var(b, "role")
                    self.assertEqual(w.ally[a, b], "Ally" if same else "Enemy", (a, b))

    def test_clock_matches_text(self):
        """글이 나온 순간의 화면 시계가 글에 적힌 시간이다."""
        for path in DESIGNS:
            w, D = World(1, path), recipe.Design(recipe.read(path))
            w.cycle()
            self.assertAlmostEqual(w.timer, D.clock["scatter"], delta=0.5)
            w.begin()
            self.assertAlmostEqual(w.timer, D.clock["survive"], delta=1.5)
            w.deaths["Player 1", recipe.VAR["safe"]] = 10 ** 6
            self.assertTrue(w.run(D.n["survive"], lambda: w.heard("Player 1", "minute")))
            self.assertAlmostEqual(w.timer, 60, delta=0.5)
            told = {k: recipe.told_times(recipe.plain(D.d["text"]["messages"][k], **D.values())) for k in ("start", "go", "minute")}
            self.assertEqual(told, {"start": [D.clock["scatter"]], "go": [D.clock["survive"]], "minute": [60]})

    def test_left_count_and_dropped_player(self):
        w = World(4, seed=1).begin()
        for k, p in enumerate(w.people):
            w.go(w.empty(k), p)
        w.run(4)
        self.assertEqual([w.heard(p, "left") for p in w.people], [1] * 4)
        gone = w.roles(1)[0]
        block = w.find(P7, w.blocks[0])[0]
        w.people.remove(gone)
        block.owner = "Player 12"
        for u in w.find(gone, "Any unit"):
            u.owner = "Player 12"
        w.run(1)
        self.assertEqual((len(w.find("Player 12", "Any unit")), block.owner, w.var(P8, "crew")), (0, P7, 2))
        self.assertEqual([w.heard(p, "left") for p in w.people], [2] * 3)

    def test_messages_do_not_flood(self):
        """문을 드나들고 유닛을 빌리며 돌아다녀도 같은 글이 바퀴마다 되풀이되지 않는다."""
        for path in DESIGNS:
            w, last = World(3, path, seed=5).begin(), set()
            spots = [w.side(i, "in") for i in range(len(w.D.sides))] + [w.mid(p["at"]) for p in w.D.d["props"]]
            for n in range(60 * recipe.CYCLES):
                if n % (5 * recipe.CYCLES) == 0:
                    for p in w.people:
                        w.go(w.rng.choice(spots), p)
                w.said.clear()
                w.cycle()
                now = set(w.said)
                self.assertFalse(now & last)
                last = now

    def test_extras_run(self):
        w = World(2, extras=("late-blocker.json", "late-blocker.txt", "last-minute-ping.txt")).begin()
        w.drop_foes()
        for k, p in enumerate(w.people):
            w.go(w.empty(k), p)
        count = len(w.find(P7, w.blocks[0]))
        w.timer = 214
        w.run(1)
        self.assertEqual(len(w.find(P7, w.blocks[0])), count)
        w.run(6)
        self.assertEqual(len(w.find(P7, w.blocks[0])), count + 1)
        w.timer = 59
        w.run(0.5)
        self.assertEqual([sum("미니맵" in s for q, s in w.said if q == p) for p in w.people], [int(w.var(p, "role") == 2) for p in w.people])


class Data(unittest.TestCase):
    def test_no_eud_and_variables_do_not_collide(self):
        for path in DESIGNS:
            w = World(1, path)
            self.assertNotRegex(w.text, "EUD|Memory")
            self.assertLess(max(int(n) for n in re.findall(r'Deaths\([^)]*, (\d+)\)', w.text)), 100000)
            used = {*w.forms, w.runner, *w.blocks, *(s["unit"] for s in w.D.d["scenery"])}
            self.assertFalse(used & set(recipe.VAR.values()))
        names = list(recipe.VAR)
        people, foe = names[:names.index("phase")], names[names.index("phase"):]
        for part in (people, foe):
            self.assertEqual(len({recipe.VAR[k] for k in part}), len(part))

    def test_all_korean_comes_from_the_design(self):
        for path in DESIGNS:
            text = recipe.Script(recipe.Design(marked(recipe.read(path)))).build()
            for s in re.findall(r'"((?:[^"\\]|\\.)*)"', text):
                if HANGUL.search(s):
                    self.assertIn(MARK, s)

    def test_examples_pass_and_differ(self):
        for path in DESIGNS:
            data = recipe.read(path)
            self.assertEqual(recipe.shape_problems(data), [])
            D = recipe.Design(data)
            self.assertEqual(recipe.plan_problems(D) + recipe.copy_problems(D, path), [])
            for key, v in data["text"]["messages"].items():
                self.assertLessEqual(len(recipe.plain(v)), 50, key)

    def test_location_count(self):
        for path in DESIGNS:
            w = World(1, path)
            self.assertEqual(len(w.box), w.D.places())

    def test_notes_describe_every_field(self):
        """설계 파일의 칸과 글 칸이 모두 NOTES.md 에 있다."""
        with open(os.path.join(HERE, "NOTES.md"), encoding="utf-8") as f:
            notes = f.read()

        def fields(shape, path=""):
            if isinstance(shape, list):
                yield from fields(shape[0], path + "[]")
            elif isinstance(shape, dict):
                for k, v in shape.items():
                    if shape is recipe.DOOR:
                        yield "doors[].a." + k.rstrip("?")
                    else:
                        yield from fields(v, f"{path}.{k.rstrip('?')}".lstrip("."))
            else:
                yield path[:-2] if path.endswith("[]") else path
        missing = [f for f in dict.fromkeys(fields(recipe.SHAPE)) if f"`{f}`" not in notes]
        self.assertEqual(missing, [])
        for unit in [*recipe.RUNNERS, *recipe.ZOMBIES, *recipe.BLOCKERS]:
            self.assertIn(f"`{unit}`", notes)
        for title in ("새 맵을 설계하는 순서", "설계 파일 형식", "최소 품질", "핵심 트리거", "글 칸", "타일셋별 바닥"):
            self.assertRegex(notes, rf"(?m)^#+ .*{title}")


class Refuse(unittest.TestCase):
    """망친 설계를 거절하고, 고칠 칸을 가리키는지 본다."""

    def told(self, change, path=LAB):
        data = recipe.read(path)
        change(data)
        bad = recipe.shape_problems(data)
        return bad or recipe.plan_problems(recipe.Design(data))

    def assertTold(self, where, change):
        got = self.told(change)
        self.assertIn(where, [w for _k, w, _m in got], recipe.grouped(got))

    def test_hidden_names(self):
        """이름을 적고 "기본값 사용" 을 켜 둔 유닛을 찾아낸다. 이름이 없는 유닛은 켜져 있어도 된다."""
        x = bytearray(4168)
        x[:228] = b"\1" * 228
        for unit in (0, 109, 227):
            struct.pack_into("<H", x, 228 * 14 + 2 * unit, 5)
        x[0] = 0
        self.assertEqual(recipe.named_units(x), ({0, 109, 227}, {109, 227}))

    def test_shape(self):
        self.assertTold("numbers.survive", lambda d: d["numbers"].pop("survive"))
        self.assertTold("numbers.surviv", lambda d: d["numbers"].update(surviv="7:30"))
        self.assertTold("rooms[2].rects[0]", lambda d: d["rooms"][2].update(rects=[[1, 2, 3]]))
        self.assertTold("runner.hp", lambda d: d["runner"].update(hp="800"))
        self.assertTold("text.messages.go", lambda d: d["text"]["messages"].pop("go"))
        self.assertIn("'survive'", recipe.grouped(self.told(lambda d: d["numbers"].update(surviv="7:30"))))

    def test_same_key_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "d.json")
            with open(LAB, encoding="utf-8") as f, open(path, "w", encoding="utf-8") as out:
                out.write(f.read().replace('"scatter": "0:40",', '"scatter": "0:40", "scatter": "0:50",'))
            with self.assertRaisesRegex(recipe.Refused, "scatter: 같은 칸을 두 번"):
                recipe.read(path)

    def test_no_design(self):
        with self.assertRaisesRegex(recipe.Refused, "새 맵을 설계하는 순서"):
            recipe.main(["x.scx"])

    def test_plan(self):
        zealot = {"unit": "Protoss Zealot"}
        self.assertTold("size", lambda d: d.update(size=[80, 64]))
        self.assertTold("forms[1].unit", lambda d: d["forms"][1].update(zealot))                 # 같은 유닛에 다른 능력치
        self.assertTold("runner.unit", lambda d: d["runner"].update(unit="Terran Medic"))
        self.assertTold("forms[].unit", lambda d: d["forms"][2].update(unit="Fenix (Zealot)") or d["forms"].reverse())
        self.assertTold("forms[0].hp", lambda d: d["forms"][0].update(hp=60000))
        self.assertTold("blockers[0].hp", lambda d: d["blockers"][0].update(hp=50))
        self.assertTold("numbers.survive", lambda d: d["numbers"].update(survive="1:30"))
        self.assertTold("alone[].form", lambda d: d["alone"][1].update(form=0))
        self.assertTold("rooms[0]", lambda d: d.update(doors=[x for i, x in enumerate(d["doors"]) if i not in (1, 12)]))
        self.assertTold("doors", lambda d: d.update(doors=[x for i, x in enumerate(d["doors"]) if i not in (0, 1, 12)]))   # 길이 끊긴다
        self.assertTold("doors[0].a", lambda d: d["doors"][0]["a"].update(at=[12, 40]))
        self.assertTold("props", lambda d: d.update(props=d["props"][:2]))
        self.assertTold("rooms", lambda d: [r.pop("cut", None) for r in d["rooms"]])
        self.assertTold("ground.patches", lambda d: (d["ground"].update(patches=[]), d.update(scenery=[])))
        self.assertTold("text.messages.go", lambda d: d["text"]["messages"].update(go="{빨강} "))
        self.assertTold("text.messages.go", lambda d: d["text"]["messages"].update(go="{없는자리}초"))
        self.assertTold("text.messages.got", lambda d: d["text"]["messages"].update(got="대원을(를) 잡았습니다"))

    def test_clock_and_text_disagree(self):
        """글의 시간이 화면 시계와 다르거나 시계가 어중간한 값에서 시작하면 거절한다."""
        say = lambda key, text: lambda d: d["text"]["messages"].update({key: text})
        for where, change in (("text.messages.go", say("go", "300초 동안 버티세요.")), ("text.messages.go", say("go", "5분 버티세요.")),
                              ("text.messages.start", say("start", "25초 뒤 시작합니다.")), ("text.messages.minute", say("minute", "2분 남았습니다.")),
                              ("text.messages.hide", say("hide", "5:00 까지 숨으세요.")), ("text.messages.go", say("go", "{버틸시간}가 남았습니다.")),
                              ("text.briefing[0]", lambda d: d["text"]["briefing"].__setitem__(0, "{준비시간} 뒤, 그리고 7분을 버티세요.")),
                              ("numbers.survive", lambda d: d["numbers"].update(survive="7:26")), ("numbers.scatter", lambda d: d["numbers"].update(scatter="0:37")),
                              ("numbers.survive", lambda d: d["numbers"].update(survive=450))):
            self.assertTold(where, change)
        for text in ("7분 30초 버티세요.", "7:30 버티세요.", "450초 버티세요."):    # 시계와 같은 시간이면 된다
            self.assertEqual(self.told(say("go", text)), [])

    def test_copied_examples(self):
        """예시를 뒤집거나 옮기거나 숫자만 조금 고친 설계는 거절한다."""
        for path in DESIGNS:
            data = recipe.read(path)
            w = data["size"][0]
            for room in data["rooms"]:
                room["rects"] = [[w - x - p, y, p, q] for x, y, p, q in room["rects"]]
            for door in data["doors"]:
                for e in "ab":
                    door[e].update(at=[w - 1 - door[e]["at"][0], door[e]["at"][1]], wall={"W": "E", "E": "W"}.get(door[e]["wall"], door[e]["wall"]))
            self.assertEqual({w for _k, w, _m in recipe.copy_problems(recipe.Design(data), "new.json")}, {"rooms", "text", "forms, blockers"})

    def grid(self, D):
        """방과 문만 있는 걷기 표. 지형을 만들지 않고 난이도만 잰다."""
        out = [[0] * (D.size[0] * 4) for _ in range(D.size[1] * 4)]
        for x, y, w, h in [*D.cells, *((*s[k], 1, 1) for s in D.sides for k in ("in", "out", "mouth"))]:
            for my in range(y * 4, (y + h) * 4):
                out[my][x * 4:(x + w) * 4] = [1] * (w * 4)
        return out

    def test_too_easy_and_too_hard(self):
        def judge(change):
            data = recipe.read(LAB)
            change(data)
            D = recipe.Design(data)
            return recipe.grouped(simulate.judge(D, self.grid(D), 40)[1])
        easy = judge(lambda d: (d["hunter"].update(wander=20, clue=99), d.update(alone=d["alone"][:1])))
        self.assertRegex(easy, "너무 쉽습니다|되풀이해도")
        hard = judge(lambda d: (d["forms"][0].update(unit="Fenix (Zealot)"), d.update(props=d["props"][:1])))
        self.assertRegex(hard, "너무 어렵습니다")


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 없어 맵을 만들지 않는다")
class Maps(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.out = os.path.join(self.dir.name, "m.scx")

    def make(self, data, *extra):
        path = os.path.join(self.dir.name, "d.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        args = recipe.parser().parse_args([self.out, "--design", path, *extra])
        keep, recipe.copy_problems = recipe.copy_problems, lambda D, p: []       # 예시를 고쳐 쓰는 검사라 베낌은 보지 않는다
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                recipe.make(args)
        finally:
            recipe.copy_problems = keep

    def cli(self, *args):
        return subprocess.run([os.environ["SPLASH_CLI"], *args], capture_output=True, text=True, check=True).stdout

    def test_other_text_units_and_extras(self):
        data = marked(recipe.read(LAB))
        self.make(data, "--unit", "blocker1=Terran Vulture", "--extra-objects", f"{EXTRAS}/late-blocker.json",
                  "--extra-triggers", f"{EXTRAS}/late-blocker.txt", "--extra-triggers", f"{EXTRAS}/last-minute-ping.txt")
        strings = [s for s in self.cli("string", "list", self.out).splitlines() if re.match(r"\s*\d+\s", s)]
        korean = [s for s in strings if HANGUL.search(s)]
        self.assertGreater(len(korean), 40)
        plain = [s for s in korean if MARK not in s]
        self.assertEqual(len(plain), 2, plain)                          # 더 얹은 트리거의 글 둘뿐이다
        shown = os.path.join(self.dir.name, "m.trg")                    # 화면 출력은 중간이 잘린다
        self.cli("trigger", "show", self.out, shown, "--install", os.environ["SC_INSTALL"])
        with open(shown, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("late blocker", text)
        self.assertIn("Terran Vulture", text)
        self.assertNotIn("Terran Goliath", text)
        # 트리거가 돌기 전 첫 순간에 곁의 유닛이 대원을 때리지 않는다. 주인은 중립이고 같은 세력은 동맹으로 시작한다.
        slots, forces = self.cli("player", "list", self.out), self.cli("force", "list", self.out)
        self.assertRegex(slots, r"P 7 .*중립 +세력 1")
        self.assertRegex(forces, r"세력 1 .*무작위 동맹")
        # 지은 이름이 게임에 나온다. "기본값 사용" 이 켜져 있으면 에디터에만 보인다
        for row in [data["runner"], *data["forms"], *data["scenery"]]:
            self.assertRegex(self.cli("unitdef", "get", self.out, row["unit"]), r"기본값 *: 아니오", row["unit"])
        self.assertRegex(self.cli("unitdef", "get", self.out, "Terran Supply Depot"), r"체력 *: 500 ")   # 원래 능력치 그대로

    def test_added_trigger_with_wrong_clock_is_refused(self):
        with open(os.path.join(EXTRAS, "last-minute-ping.txt"), encoding="utf-8") as f:
            text = f.read().replace("{clock:1:00}", "{clock:1:30}")
        path = os.path.join(self.dir.name, "x.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        with self.assertRaisesRegex(recipe.Refused, "글에는 1분 인데 시계는 1분 30초"):
            self.make(recipe.read(LAB), "--extra-triggers", path)
        self.assertFalse(os.path.exists(self.out))

    def test_broken_ground_is_refused_and_kept_to_look_at(self):
        data = recipe.read(LAB)
        data["ground"].update(wall=3)                                   # 벽이 바닥과 같은 지형이라 방이 모두 이어진다
        data["sounds"]["door"] = ["sound\\Misc\\NoSuch.wav", 300]
        with self.assertRaises(recipe.Refused) as got:
            self.make(data, "--keep-refused")
        said = str(got.exception)
        self.assertRegex(said, "ground.wall: 벽이 뚫려")
        self.assertRegex(said, "sounds.door: 설치본에")
        self.assertFalse(os.path.exists(self.out))
        self.assertTrue(os.path.exists(os.path.join(self.dir.name, "m-거절됨.scx")))


if __name__ == "__main__":
    unittest.main()
