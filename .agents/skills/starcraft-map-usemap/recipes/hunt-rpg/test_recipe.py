"""hunt-rpg 골격 검사. 원본 맵 없이 돈다.

    export SPLASH_CLI=... SC_INSTALL=...
    python3 test_recipe.py            # 모두 (2~3분)
    python3 test_recipe.py Play       # 트리거를 돌려 보는 검사만 (맵을 만들지 않음)
    python3 test_recipe.py Reject     # 망친 설계가 거절되는지
    python3 test_recipe.py Maps       # 맵을 만들어 보는 검사만
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import re
import tempfile
import unittest

import balance
import design as D
import recipe
import rules
import scmap
from rules import CHOOSING, CPS, HUNT, LOST, OUT, PLAYING, WON

EXAMPLES = os.path.join(recipe.HERE, "examples")
JUNGLE, FROST = (D.load(os.path.join(EXAMPLES, f"{n}.json")) for n in ("jungle", "frost"))
STATS = D.unit_stats()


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
        hold = lambda u, *where: self.units.append([D.KEEP, u, self.near(*where)])
        for c in design["classes"]:
            hold(rules.beacon(c), f"pad {c['id']}")
            hold(c["stages"][0]["unit"], f"show {c['id']}")
            for lab in D.labs_of(STATS, c):
                hold(lab, f"lab {c['id']}")
                if lab in D.POWERED:
                    hold("Protoss Pylon", f"lab {c['id']}")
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

    def near(self, *names):
        """그 자리를 품는 더 큰 로케이션까지."""
        out = set(names)
        for n in names:
            kind, _, rest = n.partition(" ")
            if kind in ("start", "evolve", "upgrade", "store", "wreck", "pad", "show", "lab"):
                out.add("home")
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
            if u[0] != owner or not (where == "Anywhere" or where in u[2]):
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
        if name == "Set Deaths":
            self.shift(self.deaths, (who, a[1]), a[2], int(a[3]))
        elif name == "Set Resources":
            self.shift(self.ore, who, a[1], int(a[2]))
        elif name == "Set Score":
            self.shift(self.score, who, a[1], int(a[2]))
        elif name == "Create Unit":
            self.units += [[who, a[1], self.near(a[3])] for _ in range(int(a[2]))]
        elif name in ("Remove Unit", "Remove Unit At Location", "Kill Unit"):
            for u in self.find(who, a[1], a[3] if name.endswith("Location") else "Anywhere"):
                self.units.remove(u)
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
        w.gone.add(2)
        w.choose({1: "gun"})
        self.assertEqual((w.our("phase"), w.my(2, "state"), w.have(2)), (HUNT, 0, []))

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
        return cli, info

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


if __name__ == "__main__":
    unittest.main()
