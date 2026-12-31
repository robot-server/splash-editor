"""레시피 자체 검사. 배운 맵은 쓰지 않는다: python3 test_recipe.py [시험이름]   (SPLASH_CLI, SC_INSTALL 필요)

여러 터미널에서 나눠 돌릴 수 있다: python3 test_recipe.py Shape Rules Triggers / python3 test_recipe.py FirstMap / python3 test_recipe.py SecondMap More
"""
import copy
import glob
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import flow            # noqa: E402
import ground          # noqa: E402
import quality         # noqa: E402
import recipe          # noqa: E402
import scmap           # noqa: E402
from fight import Battle, Land                      # noqa: E402
from plan import FIGHTERS, Plan, Refused, read      # noqa: E402

FORD, LAVA = (os.path.join(HERE, "examples", n) for n in ("ford-bridges.json", "lava-fort.json"))
STATS = recipe.unit_table()


def planned(path=FORD, change=None):
    raw = copy.deepcopy(read(path))
    if change:
        change(raw)
    return Plan(raw, STATS)


def lands(plan):
    return recipe.survey_only(plan)


class Base(unittest.TestCase):
    def refused(self, change, *words, path=FORD, land=False):
        """설계를 망치면 거절되고, 까닭에 고칠 칸이 적혀 있어야 한다."""
        with self.assertRaises(Refused) as e:
            plan = planned(path, change)
            if land:
                lands(plan)
        for w in words:
            self.assertIn(w, str(e.exception))
        return str(e.exception)


class Shape(Base):
    def test_no_design(self):
        out = subprocess.run([sys.executable, os.path.join(HERE, "recipe.py")], capture_output=True, text=True)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("새 맵을 설계하는 순서", out.stderr)

    def test_unknown_and_missing(self):
        text = self.refused(lambda d: (d.pop("clock"), d.update(speed=3)), "clock: 빠졌습니다", "speed: 모르는 칸")
        self.assertGreaterEqual(text.count("\n  - "), 2)              # 하나씩이 아니라 한꺼번에 알려 준다

    def test_twice(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as f:
            f.write('{"people": 1, "people": 2}')
            f.flush()
            with self.assertRaises(Refused):
                read(f.name)

    def test_values(self):
        self.refused(lambda d: d["rounds"].pop(), "3의 배수")
        self.refused(lambda d: d["rounds"][0]["foes"].update({"다크 템플러": 3}), "rounds 1번째.foes", "숨은 유닛")
        self.refused(lambda d: d["rounds"][0]["mine"][0].update({"스커지": 1}), "우리 유닛으로")
        self.refused(lambda d: d["rounds"][0]["mine"][0].update({"벌처": 7}), "1~6")
        self.refused(lambda d: d["rounds"][0].update(tip=""), "rounds 1번째.tip")
        self.refused(lambda d: d["clock"].update(limit=20), "clock.limit")
        self.refused(lambda d: d["text"].update(round="{n}"), "text.round", "{foes}")
        self.refused(lambda d: d["text"].update(start="적을(를) 잡으세요"), "을(를)")
        self.refused(lambda d: d["units"]["벌처"].update(range=9), "units.벌처.range")
        self.refused(lambda d: d["map"].update(size=[100, 100]), "map.size")


class Rules(Base):
    def test_blocks(self):
        for path in (FORD, LAVA):
            kinds = [r["kind"] for r in planned(path).rounds[:-1]]
            self.assertEqual(kinds, [("field", "hold")[i // 3 % 2] for i in range(len(kinds))])

    def test_matchups(self):
        self.refused(lambda d: d["rounds"].__setitem__(3, copy.deepcopy(d["rounds"][0])), "rounds 4번째", "같은 대진")
        self.refused(lambda d: d["rounds"][1].update(mine=[{"벌처": 2}]), "바로 앞 판과 같은 유닛")
        self.refused(lambda d: d["rounds"][0].update(foes={"뮤탈": 6}), "rounds 1번째", "못 때립니다")
        self.refused(lambda d: d["rounds"][6].update(foes={"울트라": 2}), "rounds 7번째.foes", "질 수가 없습니다")
        self.assertNotIn("질 수가", self.refused(lambda d: d["rounds"][13].update(foes={"가디언": 2, "뮤탈": 4}) or d["final"].update(foes={"저글링": 40}), "final.foes"))
        self.refused(lambda d: [r.update(mine=r["mine"][:1]) for r in [*d["rounds"], d["final"]]], "사람마다 다른 유닛")

    def test_goal_needs_color(self):
        for t in ("적을 다 잡으면 이깁니다. 다 죽으면 집니다.", r"\x04적을 다 잡으면 이깁니다.\r\n\x02다 죽으면 집니다.", r"\x07적을 다 잡으면\x02 이깁니다. 다 죽으면 집니다."):
            self.refused(lambda d: d["text"].update(objectives=t), "text.objectives", "\\x07", "\\x06")

    def test_same_weapon(self):
        self.refused(lambda d: d["units"].update({"아칸": {"name": "헌터 킬러"}}), "이름이 둘")
        self.refused(lambda d: d["units"].update({"배틀크루저": {"hp": 9}}), "라운드에 안 나오는")

    def test_crowd_follows_people(self):
        for path in (FORD, LAVA):
            plan = planned(path)
            for r in plan.rounds:
                mass = [sum(n * hp for _u, n, hp in plan.crowd(r, h)) for h in range(1, plan.people + 1)]
                self.assertGreater(mass[-1], mass[0], r["mine"])
                for h in range(1, plan.people + 1):
                    owners = {who for who, _kit in plan.kits(r, h)}
                    self.assertEqual(owners, set(range(h)))              # 들어온 사람은 모두 유닛을 받는다

    def test_copy(self):
        plan = planned(FORD, lambda d: d.update(concept=d["concept"] + " 조금 고침"))
        bad = "\n".join(recipe.copies(plan, "new.json"))
        for word in ("같은 대진", "똑같은 글", "모양이"):
            self.assertIn(word, bad)
        for a, b in ((FORD, LAVA), (LAVA, FORD)):
            self.assertEqual(recipe.copies(planned(a), a), [])

    def test_bad_land(self):
        self.refused(lambda d: d["hold"].update(gaps=[{"at": [19, 66], "width": 10}], mine=[31, 55]) or d["hold"]["wall"].update(line=[[20, 66], [60, 66]]),
                     "새는 곳", land=True)
        self.refused(lambda d: d["hold"]["wall"].update(line=[[4, 58], [60, 58]]), "hold", land=True)
        self.refused(lambda d: d["map"].update(base="Lava"), "map.base", "없는 지형", land=True)
        self.refused(lambda d: d["field"].update(mine=[30, 22], foe=[40, 22]), "16타일")
        self.refused(lambda d: d["hold"].update(box=[8, 40, 56, 88]), "사이가", land=True)


class Fighting(Base):
    def setUp(self):
        tiles = {(x, y) for x in range(8, 56) for y in range(8, 36)}
        self.land = Land(tiles, [8, 8, 56, 36], [14, 22], [49, 22])

    def score(self, mine, foes, style, games=6):
        plan = planned()
        s = lambda u: plan.specs.get(u) or plan.spec(u)
        return sum(Battle(self.land, [(0, s(u), n) for u, n in mine.items()], [(s(u), n, 1.) for u, n in foes.items()], 200, False, style, g).run()[0] for g in range(games)) / games

    def test_control_matters(self):
        self.assertGreater(self.score({"벌처": 2}, {"질럿": 6}, "good"), .5)
        self.assertLess(self.score({"벌처": 2}, {"질럿": 6}, "plain"), 0)

    def test_more_foes_is_harder(self):
        got = [self.score({"드라군": 2}, {"파이어뱃": n}, "good") for n in (2, 8, 24)]
        self.assertGreater(got[0], got[1])
        self.assertGreater(got[1], got[2])

    def test_same_every_time(self):
        self.assertEqual(self.score({"마린": 3}, {"저글링": 6}, "good", 3), self.score({"마린": 3}, {"저글링": 6}, "good", 3))

    def test_order_does_not_matter(self):
        """먼저 다른 판을 재고 와도 같은 판은 같은 결과가 나온다."""
        def one(warm):
            self.setUp()
            if warm:
                self.score({"히드라": 3}, {"울트라": 2}, "good", 2)
            return self.score({"벌처": 2}, {"질럿": 6}, "good", 3)
        self.assertEqual(one(False), one(True))

    def test_too_easy_and_too_hard(self):
        """모두 통과시키지 않는지. 적을 거의 없애거나 세 배로 늘린 설계는 거절된다."""
        for change, word in ((.05, "어택땅으로 못 넘기는 라운드가"), (3., "컨트롤을 잘해도")):
            plan = planned()
            for r in plan.rounds:
                r["share"] = [v * change for v in r["share"]]
            found = quality.measure(plan, lands(plan), heads=[2], games=6)
            old, quality.GAMES = quality.GAMES, 6
            try:
                self.assertIn(word, "\n".join(quality.judge(plan, found)))
            finally:
                quality.GAMES = old


class Machine:
    """트리거 글을 그대로 읽어 돌린다. 싸움은 하지 않고 시키는 대로 한쪽을 없앤다.

    게임처럼 P9~P12, 빈자리, 나간 사람, 진 사람 자리에 하는 일은 무시하고, 그 자리의 유닛은 0 으로 센다. 무시한 Set Deaths 는 lost 에 모은다.
    leave 는 {라운드 또는 (라운드, 단계): [나갈 사람]}. 라운드만 적으면 싸우다 나간다."""

    def __init__(self, plan, seats, ending=lambda n: "win", leave=None):
        self.plan, self.seats, self.ending, self.leave = plan, set(seats), ending, leave or {}
        self.deaths, self.units, self.count, self.result, self.done = {}, {}, 0, {}, set()
        self.said, self.waited, self.log, self.lost = {}, 0, [], []
        self.rows = []
        for block in flow.Flow(plan).text().split(scmap.TRIGGER_SEP):
            if "Wait(0)" in block:
                continue
            who = [int(n) for n in re.findall(r"Player (\d)", block[:block.index("{")])]
            head, body = block.split("Actions:")
            calls = lambda part: [(n, [a.strip('"') for a in re.findall(r'\s*("[^"]*"|[^,]+)', args)]) for n, args in re.findall(r"^\t([A-Z][^(\n]*)\((.*)\);$", part, re.M)]
            self.rows.append((who, calls(head), calls(body)))
        self.mine = {p: [(n, when, do) for n, (who, when, do) in enumerate(self.rows) if p in who] for p in range(1, 9)}

    def active(self, p):
        return p in (7, 8) or p in self.seats and p not in self.result

    def quit(self, players):
        for p in players:                                              # 나간 사람의 유닛은 중립(P12)이 된다
            self.seats.discard(p)
            for u, n in self.units.pop(p, {}).items():
                self.units.setdefault(12, {})[u] = self.units.get(12, {}).get(u, 0) + n

    def who(self, word, me):
        return me if word == "Current Player" else int(word[-2:])

    def test(self, me, name, a):
        fit = {"At least": lambda v, n: v >= n, "At most": lambda v, n: v <= n, "Exactly": lambda v, n: v == n}
        if name == "Always":
            return True
        if name == "Deaths":
            return fit[a[2]](self.deaths.get((self.who(a[0], me), a[1]), 0), int(a[3]))
        if name == "Command":
            who = self.who(a[0], me)
            return fit[a[2]](sum(self.units.get(who, {}).values()) if self.active(who) else 0, int(a[3]))
        if name == "Countdown Timer":
            return fit[a[0]](self.count, int(a[1]))
        if name == "Bring":
            return False                                               # 라인 밖으로는 안 나간다고 친다
        raise AssertionError(name)

    def act(self, me, name, a):
        if name == "Set Deaths":
            key, n = (self.who(a[0], me), a[1]), int(a[3])
            if not self.active(key[0]):
                self.lost.append((me, *key))
                return
            self.deaths[key] = n if a[2] == "Set To" else max(0, self.deaths.get(key, 0) + (n if a[2] == "Add" else -n))
        elif name.startswith("Create Unit"):
            if not self.active(self.who(a[0], me)):
                return
            mine = self.units.setdefault(self.who(a[0], me), {})
            mine[a[1]] = mine.get(a[1], 0) + int(a[2])
        elif name == "Remove Unit":
            if self.active(self.who(a[0], me)):
                self.units[self.who(a[0], me)] = {}
        elif name == "Set Countdown Timer":
            self.count = int(a[1])
        elif name in ("Victory", "Defeat"):
            self.result[me] = name
        elif name == "Display Text Message":
            self.said.setdefault(me, []).append(a[1])

    def cycle(self):
        for me in [*sorted(self.seats), 7, 8]:
            for n, when, do in self.mine[me]:
                if me not in self.result and (n, me) not in self.done and all(self.test(me, *c) for c in when):
                    for a in do:
                        self.act(me, *a)
                    if ("Preserve Trigger", [""]) not in do and not any(d[0] == "Preserve Trigger" for d in do):
                        self.done.add((n, me))

    def run(self, most=20000):
        var = lambda name: self.deaths.get((8, flow.VARS[name]), 0)
        seen = None
        for t in range(most):
            self.cycle()
            self.count = max(0, self.count - 1)
            n = var("round")
            self.quit(self.leave.pop((n, var("phase")), []))
            if var("phase") == flow.FIGHT and self.units.get(8) and seen != n:
                seen, self.waited = n, 0
                self.log.append((n, len(self.seats), {p: dict(self.units.get(p, {})) for p in self.seats}, dict(self.units[8])))
            if var("phase") == flow.FIGHT:
                self.waited += 1
                if self.waited == 5 and n in self.leave:             # 싸우다 나간 사람의 유닛은 중립이 된다
                    self.quit(self.leave.pop(n))
                if self.waited == 10:
                    end = self.ending(n)
                    if end in ("win", "draw"):
                        self.units[8] = {}
                    if end in ("lose", "draw"):
                        for p in self.seats:
                            self.units[p] = {}
            if self.seats and all(p in self.result for p in self.seats):
                return self
        return self


class Triggers(Base):
    def check_log(self, plan, m):
        for n, heads, mine, foes in m.log:
            r = plan.rounds[n - 1]
            want = {}
            for u, c, _hp in plan.crowd(r, heads):
                want[plan.specs[u]["unit"]] = want.get(plan.specs[u]["unit"], 0) + c
            self.assertEqual(foes, want, f"{n}라운드 {heads}명")
            seats, given = sorted(mine), {}
            for who, kit in plan.kits(r, heads):
                for u, c in kit.items():
                    row = given.setdefault(seats[who], {})
                    row[plan.specs[u]["unit"]] = row.get(plan.specs[u]["unit"], 0) + c
            self.assertEqual(mine, given, f"{n}라운드 {heads}명")

    def test_every_crew_wins(self):
        for path in (FORD, LAVA):
            plan = planned(path)
            for seats in (*({p} for p in range(1, plan.people + 1)), {2, 4}, {3, 4}, set(range(2, plan.people + 1)), set(range(1, plan.people + 1))):
                m = Machine(plan, seats).run()
                self.assertEqual(m.result, dict.fromkeys(seats, "Victory"), (path, seats))
                self.assertEqual([row[0] for row in m.log], list(range(1, len(plan.rounds) + 1)))
                self.check_log(plan, m)
                self.assertEqual(m.lost, [], (path, seats))

    def test_leaver(self):
        plan = planned()
        m = Machine(plan, {1, 2, 3, 5}, leave={3: [1], 8: [3, 5]}).run()
        self.assertEqual(m.result, {2: "Victory"})
        self.assertEqual([row[1] for row in m.log[:9]], [4, 4, 4, 3, 3, 3, 3, 3, 1])
        self.check_log(plan, m)
        self.assertEqual(m.lost, [])

    def test_leaving_at_any_time(self):
        """어느 단계에서 나가도, 남은 사람은 끝까지 가고 다음 라운드부터 남은 사람 수에 맞는 적이 나온다."""
        for path in (FORD, LAVA):
            plan = planned(path)
            for phase in range(flow.COUNT, flow.CLEAR + 1):
                for gone in ([1], [1, 3], [4]):
                    m = Machine(plan, {1, 3, 4, 2}, leave={(4, phase): gone}).run()
                    self.assertEqual(m.result, {p: "Victory" for p in {1, 2, 3, 4} - set(gone)}, (path, phase, gone))
                    self.assertEqual([row[0] for row in m.log], list(range(1, len(plan.rounds) + 1)))
                    m.log = [row for row in m.log if row[0] != 4]
                    self.check_log(plan, m)
                    self.assertEqual(m.lost, [])

    def test_machine_ignores_dead_slots(self):
        """시험 도구가 정말 게임처럼 무시하는지. 이것이 틀리면 위 시험이 모두 헛것이다."""
        m = Machine(planned(), {2})
        for p in (1, 3, 9, 12, 2, 8):
            m.act(8, "Set Deaths", [f"Player {p}", "Data Disc", "Set To", "1"])
            m.act(8, "Create Unit", [f"Player {p}", "Terran Marine", "1", "field mine"])
        self.assertEqual((m.deaths, set(m.units)), ({(2, "Data Disc"): 1, (8, "Data Disc"): 1}, {2, 8}))
        self.assertEqual([k[1] for k in m.lost], [1, 3, 9, 12])
        m.quit([2])
        self.assertFalse(m.test(8, "Command", ["Player 2", "Men", "At least", "1"]))
        self.assertEqual(m.units[12], {"Terran Marine": 1})

    def test_losing(self):
        plan = planned()
        for end, key in (("lose", "defeat"), ("draw", "defeat"), ("late", "timeout")):
            m = Machine(plan, {1, 2}, ending=lambda n: end if n == 4 else "win").run()
            self.assertEqual(m.result, {1: "Defeat", 2: "Defeat"}, end)
            self.assertEqual(m.said[1][-1], plan.text[key])
            self.assertEqual(m.log[-1][0], 4)

    def test_says_the_right_numbers(self):
        plan = planned()
        m = Machine(plan, {2, 3, 6}).run()
        for i in range(len(plan.rounds)):
            self.assertIn(plan.line(i, 3), m.said[2])


class MapTest(Base):
    """예시 하나를 정말 만들어 공통 검사까지 돌린다."""
    path = None

    @classmethod
    def setUpClass(cls):
        if cls.path is None:
            raise unittest.SkipTest("")
        cls.dir = tempfile.TemporaryDirectory()
        cls.map = os.path.join(cls.dir.name, "out.scx")
        cls.plan = planned(cls.path)
        cls.found = recipe.build(cls.plan, cls.map, cls.path, tell=lambda *_a: None)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def test_common_checks(self):
        for script in ("check_map.py", "check_buttons.py"):
            out = subprocess.run([sys.executable, os.path.join(HERE, "..", "..", "scripts", script), self.map], capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_quality(self):
        rows = quality.tally(self.plan, self.found)
        self.assertEqual(set(rows), set(quality.crews(self.plan)))
        for row in rows.values():
            self.assertGreaterEqual(row["good"], quality.CLEAR[0])
            self.assertLessEqual(row["plain"], quality.PLAIN)

    def test_presets(self):
        """트리거의 프리셋 번호 M(1부터)마다 저장된 맵의 M-1 자리(0부터)에 뜻한 체력·방패·마나가 들어 있어야 한다."""
        with tempfile.TemporaryDirectory() as t:
            scmap.Cli(self.map).run("chk", self.map, os.path.join(t, "a.chk"))
            with open(os.path.join(t, "a.chk"), "rb") as f:
                rows = {n: bytes(b) for n, b in recipe.sections(f.read())}["UPRP"]
        plan, wanted, found = self.plan, set(), set()
        real = lambda u: plan.specs[u]["unit"]
        for r in plan.rounds:
            for heads in range(1, plan.people + 1):
                wanted |= {("Player 8", real(u), n, (hp, hp, None)) for u, n, hp in plan.crowd(r, heads) if hp < 100}
            wanted |= {("Current Player", real(u), n, (100, 100, 100)) for kit in r["mine"] for u, n in kit.items() if plan.specs[u]["heals"] or plan.specs[u]["storms"]}
        for who, unit, n, m in re.findall(r'Create Unit with Properties\("([^"]+)", "([^"]+)", (\d+), "[^"]+", (\d+)\)', scmap.Cli(self.map).trigger_text()):
            row = rows[(int(m) - 1) * 20:int(m) * 20]
            valid = int.from_bytes(row[2:4], "little")           # 2 체력, 4 방패, 8 마나
            found.add((who, unit, int(n), tuple(row[at] if valid & bit else None for at, bit in ((5, 2), (6, 4), (7, 8)))))
        self.assertTrue(wanted)
        self.assertEqual(found, wanted)

    def test_seen_from_the_start(self):
        """안 가 본 곳은 검게 시작하고, 두 판은 귀퉁이까지 처음부터 보인다. 시야는 P7 의 리빌러에게서 받는다."""
        with tempfile.TemporaryDirectory() as t:
            scmap.Cli(self.map).run("chk", self.map, os.path.join(t, "a.chk"))
            with open(os.path.join(t, "a.chk"), "rb") as f:
                table = {n: bytes(b) for n, b in recipe.sections(f.read())}
        self.assertEqual(set(table["MASK"]), {255})
        eyes = [(x // 32, y // 32) for x, y, unit, owner in ((*struct.unpack_from("<HHH", table["UNIT"], at + 4), table["UNIT"][at + 16]) for at in range(0, len(table["UNIT"]), 36))
                if unit == 101 and owner == 6]
        sight = STATS["101"]["sight"] - 1                    # 둥근 시야의 가장자리는 이가 빠져서 한 칸 줄여 잰다
        for p in ground.places(self.plan).values():
            l, t, r, b = p.box
            dark = [(x, y) for x in range(l, r) for y in range(t, b) if all(math.dist((x, y), e) > sight for e in eyes)]
            self.assertEqual(dark, [], p.name)
        for i in range(1, self.plan.people + 1):             # 켜는 쪽이 시야를 받는다
            self.assertTrue(any(f'"Player {i}"' in b.split("{")[0] and '"+Vi6"' in b for b in scmap.Cli(self.map).trigger_text().split("Trigger(")), i)

    def test_no_eud(self):
        out = scmap.Cli(self.map).run("eud", "list", self.map)
        self.assertNotIn("Memory(", scmap.Cli(self.map).trigger_text(), out)

    def test_nothing_left(self):
        self.assertEqual(os.listdir(self.dir.name), ["out.scx"])


class FirstMap(MapTest):
    path = FORD


class SecondMap(MapTest):
    path = LAVA


class More(Base):
    def test_words_are_not_in_code(self):
        """글에 모두 표시를 붙이면 표시 없는 한글이 맵에 하나도 없어야 한다."""
        def mark(d):
            for k, v in d["text"].items():
                d["text"][k] = "ZQ" + v if isinstance(v, str) and k not in ("kills", "control", "defense") else v
            d["text"].update(kills="ZQ", control="ZQ", defense="ZQ", briefing=["ZQ1", "ZQ2"], forces=["ZQ1", "ZQ2", "ZQ3"])
            for r in [*d["rounds"], d["final"]]:
                r["tip"] = "ZQtip"
            d["units"] = {u: {**d["units"].get(u, {}), "name": f"ZQ{i}"} for i, u in enumerate(dict.fromkeys(
                u for r in [*d["rounds"], d["final"]] for g in (*r["mine"], r["foes"]) for u in g))}
        with tempfile.TemporaryDirectory() as t:
            out = os.path.join(t, "o.scx")
            recipe.build(planned(FORD, mark), out, FORD, measure=False)
            said = scmap.Cli(out).trigger_text() + scmap.Cli(out).run("string", "list", out)
        for line in said.splitlines():
            if re.search("[가-힣]", re.sub(r"\(체력 \d+%\)", "", line)):
                self.assertTrue("ZQ" in line or "문자열" in line or "트리거" in line, line)

    def test_swap_and_extra(self):
        raw = recipe.swap(copy.deepcopy(read(FORD)), ["벌처=골리앗", "골리앗=벌처"])
        self.assertNotIn("share", raw["rounds"][0])
        self.assertEqual(raw["rounds"][0]["mine"], [{"골리앗": 1}])
        plan = Plan(raw, STATS)
        with open(os.path.join(HERE, "examples", "extra-cheer.txt"), encoding="utf-8") as f:
            extra = f.read()
        with tempfile.TemporaryDirectory() as t:
            out = os.path.join(t, "o.scx")
            recipe.build(plan, out, FORD, extra, read(os.path.join(HERE, "examples", "extra-cheer.json")), measure=False)
            said = scmap.Cli(out).trigger_text()
        self.assertIn("Terran Beacon", said)
        self.assertNotIn("@", re.sub(r'"[^"]*"', "", said))
        with self.assertRaises(Refused):
            flow.Flow(plan, "@nope@").text()

    def test_refused_leaves_nothing(self):
        plan = planned(FORD, lambda d: d.update(concept="베낀 설계입니다. 거절돼야 합니다"))
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(Refused):
                recipe.build(plan, os.path.join(t, "o.scx"), "other.json", measure=False)
            self.assertEqual(os.listdir(t), [])

    def test_every_unit_builds(self):
        """자료표의 유닛이 모두 설치본에 있고 능력치를 읽을 수 있다."""
        plan = planned()
        for u, fact in FIGHTERS.items():
            s = plan.spec(u)
            self.assertIn(fact["unit"], plan.ids)
            self.assertTrue(s["ground"] or s["air"] or s["dig"] or s["heals"] or s["storms"], u)

    def test_no_names(self):
        """배운 맵의 제목이나 제작자가 폴더에 남지 않았는지. 표시만 확인한다."""
        for path in glob.glob(os.path.join(HERE, "**", "*.*"), recursive=True):
            with open(path, encoding="utf-8") as f:
                self.assertNotRegex(f.read(), "E" + r"\.x\.c")


if __name__ == "__main__":
    unittest.main()
