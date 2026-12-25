"""자체 검사: python3 test_recipe.py   (SPLASH_CLI 와 SC_INSTALL 이 있어야 한다)

World 는 레시피가 쓴 트리거 글을 읽어 한 바퀴씩 돌리는 작은 해석기다. 싸움은 흉내 내지
않고 검사가 유닛을 직접 죽인다. 진행 규칙이 막히지 않는지를 보는 것이지 게임 검증은 아니다.
"""
import collections
import contextlib
import io
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import balance  # noqa: E402
import layout  # noqa: E402
import recipe  # noqa: E402
import scmap  # noqa: E402

STATS = recipe.unit_stats()
CMP = {"At least": lambda a, b: a >= b, "At most": lambda a, b: a <= b, "Exactly": lambda a, b: a == b}


def design(**kw):
    return recipe.Design(stats=STATS, **kw)


class Thing:
    def __init__(self, unit, owner, x, y):
        self.unit, self.owner, self.x, self.y, self.hp = unit, owner, x, y, 100


class World:
    def __init__(self, d, people, seed=0):
        self.d, self.rng = d, random.Random(seed)
        self.boxes = dict(layout.locations(), Anywhere=(0, 0, layout.W, layout.H))
        self.things, self.t = [], 0
        self.deaths, self.score = collections.Counter(), collections.Counter()
        self.ore, self.switch, self.ended = collections.Counter(), set(), {}
        self.said = collections.defaultdict(list)
        self.men = {row["name"] for row in STATS.values() if row["staredit_group"] & 0x8}
        self.rules = []
        for block in recipe.Script(d).build().split(scmap.TRIGGER_SEP):
            who = re.findall(r'"([^"]+)"', block[:block.index("{")])
            cond, act = block[block.index("Conditions:") + 11:].split("\nActions:\n")
            parse = lambda part: [self.call(line) for line in part.strip().splitlines() if line.strip(" }")]
            self.rules.append([who, parse(cond), parse(act), set()])
        self.players = [f"Player {i}" for i in range(1, people + 1)] + [recipe.SYS]

    @staticmethod
    def call(line):
        name, args = re.fullmatch(r"\s*([\w ]+?)\((.*)\);", line).groups()
        return name, [a.strip('"') for a in re.findall(r'"[^"]*"|[^,\s][^,]*', args)]

    def inside(self, thing, where):
        x, y, w, h = self.boxes[where]
        return x <= thing.x < x + w and y <= thing.y < y + h

    def find(self, owner, unit, where="Anywhere"):
        return [t for t in self.things if t.owner == owner and self.inside(t, where)
                and (unit in (t.unit, "Any unit") or unit == "Men" and t.unit in self.men)]

    def kill(self, thing):
        self.things.remove(thing)
        self.deaths[thing.owner, thing.unit] += 1

    def test(self, me, name, a):
        who = me if a and a[0] == "Current Player" else a[0] if a else None
        if name == "Always":
            return True
        if name == "Elapsed Time":
            return self.t / recipe.TICKS / .672 >= int(a[1])
        if name == "Switch":
            return (a[0] in self.switch) == (a[1] == "set")
        if name == "Deaths":
            return CMP[a[2]](self.deaths[who, a[1]], int(a[3]))
        if name == "Command":
            return CMP[a[2]](len(self.find(who, a[1])), int(a[3]))
        if name == "Bring":
            return CMP[a[3]](len(self.find(who, a[1], a[2])), int(a[4]))
        if name == "Accumulate":
            return CMP[a[1]](self.ore[who], int(a[2]))
        if name == "Score":
            return CMP[a[2]](self.score[who, a[1]], int(a[3]))
        raise AssertionError(f"모르는 조건 {name}")

    def do(self, me, name, a):
        who = me if a and a[0] == "Current Player" else a[0] if a else None

        def change(table, key, how, n):
            table[key] = {"Set To": n, "Add": table[key] + n, "Subtract": max(0, table[key] - n)}[how]
        if name == "Create Unit":
            x, y, w, h = self.boxes[a[3]]
            self.things += [Thing(a[1], who, x + w / 2, y + h / 2) for _ in range(int(a[2]))]
        elif name == "Set Deaths":
            change(self.deaths, (who, a[1]), a[2], int(a[3]))
        elif name == "Set Score":
            change(self.score, (who, a[3]), a[1], int(a[2]))
        elif name == "Set Resources":
            change(self.ore, who, a[1], int(a[2]))
        elif name == "Set Switch":
            on = {"set": True, "clear": False, "randomize": self.rng.random() < .5}[a[1]]
            (self.switch.add if on else self.switch.discard)(a[0])
        elif name == "Remove Unit At Location":
            for t in self.find(who, a[1], a[3])[:int(a[2])]:
                self.things.remove(t)
        elif name == "Remove Unit":
            self.things = [t for t in self.things if t not in self.find(who, a[1])]
        elif name == "Kill Unit":
            for t in self.find(who, a[1]):
                self.kill(t)
        elif name == "Move Unit":
            x, y, w, h = self.boxes[a[4]]
            for t in self.find(who, a[1], a[3]):
                t.x, t.y = x + w / 2, y + h / 2
        elif name == "Modify Unit Hit Points":
            for t in self.find(who, a[1], a[4]):
                t.hp = int(a[2])
        elif name == "Display Text Message":
            self.said[me].append(a[1])
        elif name in ("Victory", "Defeat"):
            self.ended[me] = name
        elif name not in ("Preserve Trigger", "Wait", "Minimap Ping", "Center View", "Order", "Set Alliance Status",
                          "Set Invincibility", "Set Mission Objectives", "Leader Board Points",
                          "Leaderboard Computer Players", "Modify Unit Shield Points"):
            raise AssertionError(f"모르는 액션 {name}")

    def run(self, seconds):
        for _ in range(round(seconds * recipe.TICKS)):
            self.t += 1
            for me in self.players:
                for who, conds, acts, spent in self.rules:
                    if me in who and me not in spent and me not in self.ended and all(self.test(me, *c) for c in conds):
                        if ("Preserve Trigger", []) not in acts:
                            spent.add(me)
                        for a in acts:
                            self.do(me, *a)

    def put(self, thing, where):
        x, y, w, h = self.boxes[where]
        thing.x, thing.y = x + w / 2, y + h / 2

    def cast(self, me):
        units = {k["unit"] for k in self.d.kinds}
        return [t for t in self.things if t.owner == me and t.unit in units]

    def helper(self, me, where):
        self.put(self.find(me, recipe.HELPER)[0], where)


P1, SYS = "Player 1", recipe.SYS


class Rules(unittest.TestCase):
    def test_odds_are_exact(self):
        d = design()
        for pool, rows in d.pools.items():
            rolls = [n for _, lo, hi in rows for n in range(lo, hi + 1)]
            self.assertEqual(rolls, list(range(recipe.ROLL)), pool)
        share = collections.Counter()
        for k, lo, hi in d.pools["draw"]:
            share[k["stars"]] += hi - lo + 1
        self.assertEqual([share[g] for g in (1, 2, 3, 4)], d.rules["odds"]["draw"])

    def test_power_climbs_with_stars(self):
        d = design()
        for foe in d.foes.values():         # 어느 적에게든 별이 높으면 더 세다
            best = [[balance.dps(k, 0, foe) * k["hp"] for k in d.kinds if k["grade"] == g] for g in range(4)]
            for low, high in zip(best, best[1:]):
                self.assertGreater(min(high), max(low), foe["role"])

    def test_worst_luck_still_wins(self):
        d = design()
        x = balance.trial(d.rules, d.kinds, d.foes, 1, 10, skill="good", luck="worst")
        self.assertEqual(x["win"], 1)
        rash = balance.trial(d.rules, d.kinds, d.foes, 1, 10, skill="rash")
        self.assertLess(rash["win"], .5)

    def test_particles(self):
        v = {"a": "나무", "b": "돌", "c": "산", "d": "Tank"}
        self.assertEqual(recipe.fill("{a:이} {c:이} {a:을} {b:을} {a:으로} {b:으로} {c:으로} {d:은}", v),
                         "나무가 산이 나무를 돌을 나무로 돌로 산으로 Tank는")

    def test_rejects(self):
        cast = design().theme["characters"]
        for kw in ({"units": {"검투사": "Zerg Zergling"}},              # mob1 이 쓴다
                   {"units": {"검투사": "Protoss Dark Templar"}},       # 숨는다
                   {"units": {"검투사": "Terran Wraith"}}, {"units": {"검투사": "Terran Barracks"}},
                   {"units": {"검투사": "Zerg Drone"}},                  # 강화할 무기가 아니다
                   {"units": {"없는 역할": "Terran Marine"}}, {"units": {"bomber": "Zerg Drone"}},
                   {"rules": {"enemies": {"boss": {"hp": 90000}}}},
                   {"rules": {"odds": {"draw": [128, 1, 0, 0]}}}, {"rules": {"players": 5}}, {"rules": {"plaeyrs": 2}},
                   {"theme": {"characters": cast[:-1]}}, {"theme": {"texts": {"없는 글": ""}}}):
            with self.subTest(kw), self.assertRaises(recipe.RecipeError):
                design(**kw)


class Flow(unittest.TestCase):
    def test_draw_merge_and_pity(self):
        w = World(design(), 1)
        w.run(3)
        self.assertEqual(w.ore[P1], 300)
        w.helper(P1, "draw")
        w.run(8)
        self.assertEqual(len(w.cast(P1)), 3)            # 시작 돈으로 꼭 세 번
        self.assertLess(w.ore[P1], 100)
        w.run(2)
        self.assertTrue(all(w.inside(t, "plaza") for t in w.cast(P1)))
        w.helper(P1, "helper")
        for g, start in ((1, "Terran Marine"), (2, "Terran Goliath"), (3, "Terran Ghost")):
            w.things = [t for t in w.things if t not in w.cast(P1)]
            w.things += [Thing(start, P1, 0, 0) for _ in range(2)]
            for t in w.cast(P1):
                w.put(t, "merge")
            w.run(3)
            stars = {k["unit"]: k["stars"] for k in w.d.kinds}
            self.assertEqual([stars[t.unit] for t in w.cast(P1)], [g + 1])
        # 별 셋이 계속 안 나오면 열 번째는 보장
        w.deaths[P1, dict(zip(recipe.OWN, recipe.SPARE))["dry"]] = 9
        w.things = [t for t in w.things if t not in w.cast(P1)]
        w.ore[P1] = 100
        w.helper(P1, "draw")
        w.run(1)
        self.assertGreaterEqual(stars[w.cast(P1)[0].unit], 3)

    def test_slots_and_demotion(self):
        w = World(design(), 1)
        w.run(1)
        w.ore[P1] = 5000
        w.helper(P1, "draw")
        w.run(30)
        self.assertEqual(len(w.cast(P1)), 8)
        w.helper(P1, "helper")
        w.things = [t for t in w.things if t not in w.cast(P1)]
        a = Thing("Protoss Archon", P1, 0, 0)
        w.things.append(a)
        stars = {k["unit"]: k["stars"] for k in w.d.kinds}
        for expect in ([3], [2], [1], []):
            w.kill(w.cast(P1)[0])
            w.run(1)
            self.assertEqual([stars[t.unit] for t in w.cast(P1)], expect)

    def clear(self, people):
        d = design()
        w = World(d, people, seed=people)
        me = w.players[:-1]
        w.run(6)
        self.assertEqual(len(w.find(SYS, d.foes["mob1"]["unit"], "zone1")), d.rules["zones"][0]["keep"][people - 1])
        for p in me:
            w.helper(p, "draw")
        w.run(6)
        for p in me:
            w.helper(p, "helper")                       # 뽑기 발판에 두면 보상까지 바로 써 버린다
        for z in (1, 2, 3):
            guard = d.foes[f"guard{z}"]["unit"]
            self.assertEqual(len(w.find(SYS, guard, f"guard{z}")), people)
            hero = w.cast(P1)[0]
            w.put(hero, f"gate{z + 1}")
            w.run(.3)
            self.assertFalse(w.inside(hero, f"zone{z + 1}"), "닫힌 발판으로 넘어갔다")
            w.put(hero, "plaza")
            before = w.ore[P1]
            for g in w.find(SYS, guard)[1:]:
                w.kill(g)
            w.run(.5)
            self.assertNotIn(f"Switch {recipe.Script.OPEN[z + 1]}", w.switch)
            w.kill(w.find(SYS, guard)[0])
            w.run(.5)
            self.assertGreaterEqual(w.ore[P1] - before, d.rules["enemies"][f"guard{z}"]["reward"])
        hero = w.cast(P1)[0]
        w.put(hero, "gate4")
        w.run(3)
        self.assertTrue(w.inside(hero, "zone4"))
        boss, bomber = d.foes["boss"]["unit"], d.foes["bomber"]["unit"]
        for phase in range(d.lives):
            self.assertEqual([t.hp for t in w.find(SYS, boss)], [d.rules["boss"]["hp_percent"][people - 1]])
            w.run(45)                                   # 자폭병과 졸개가 온다
            self.assertGreaterEqual(len(w.find(SYS, bomber, "zone4")), 2 * people)
            self.assertGreaterEqual(len(w.find(SYS, d.foes["mob1"]["unit"], "zone4")), 4 * people)
            self.assertFalse(w.ended)
            w.kill(w.find(SYS, boss)[0])
            w.run(3)
        self.assertEqual(w.ended, dict.fromkeys(me, "Victory"))
        return w

    def test_solo_clear(self):
        self.clear(1)

    def test_four_clear(self):
        w = self.clear(4)
        self.assertTrue(all(w.said[p] for p in w.players[:-1]))

    def test_news_reaches_everyone_once(self):
        w = World(design(), 4)
        w.run(1)
        kind = next(k for k in w.d.kinds if k["stars"] == 4)
        for p in w.players[:-1]:
            w.said.clear()
            w.things += [Thing("Terran Ghost", p, 0, 0), Thing("Terran Ghost", p, 0, 0)]
            for t in w.cast(p):
                w.put(t, "merge")
            w.run(3)
            for q in w.players[:-1]:
                self.assertEqual(sum(kind["name"] in s for s in w.said[q]), 1, (p, q))

    def test_defeat_only_when_no_hope(self):
        w = World(design(), 2)
        w.run(12)
        for p in w.players[:-1]:
            w.ore[p] = 0
        w.run(3)
        self.assertFalse(w.ended)                       # 잠깐은 봐준다
        w2 = World(design(), 1)
        w2.run(3)
        w2.helper(P1, "draw")
        w2.run(12)                                      # 뽑은 캐릭터가 있으면 돈이 없어도 지지 않는다
        w2.ore[P1] = 0
        w2.run(20)
        self.assertFalse(w2.ended)
        w2.helper(P1, "helper")
        for t in w2.cast(P1):
            w2.things.remove(t)
        w2.ore[P1] = 0
        w2.run(7)
        self.assertEqual(w2.ended, {P1: "Defeat"})

    def test_income(self):
        w = World(design(), 1)
        w.run(5)
        w.ore[P1], w.score[P1, "Kills"] = 0, 1300       # 셋째 섬 몬스터 한 마리
        w.run(1)
        self.assertEqual(w.ore[P1] % 12, 78 % 12)
        self.assertGreaterEqual(w.ore[P1], 78)


class Build(unittest.TestCase):
    def make(self, *args):
        out = os.path.join(self.tmp, f"{len(os.listdir(self.tmp))}.scx")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(recipe.main([out, *args]), 0)
        return scmap.Cli(out)

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.tmp = self._dir.name

    def tearDown(self):
        self._dir.cleanup()

    def test_default(self):
        cli, d = self.make(), design()
        self.assertTrue(cli.roundtrip())
        self.assertEqual(len(cli.trigger_text().split('Trigger("')) - 1,
                         recipe.Script(d).build().count("Trigger(\""))
        guns = cli.run("unitdef", "weapons", cli.path)
        for k in d.kinds:
            self.assertRegex(guns, rf"(?m)\b{k['weapon']}\b.*\b{k['damage']}\b")

    def test_other_cast_leaves_no_old_name(self):
        """글 전부와 유닛 둘, 캐릭터 수를 바꾸면 옛 이름과 옛 유닛이 남지 않는다."""
        base = design()
        cast = [{"name": f"요리사{chr(0xAC00 + 28 * i)}", "stars": c["stars"], "unit": c["unit"], "note": "맛있습니다."}
                for i, c in enumerate(base.theme["characters"]) if c["unit"] != "Terran Vulture"]
        cast[0]["unit"] = "Jim Raynor (Marine)"
        theme = {"noun": "요리사", "currency": "식권", "title": "주방의 {noun}", "characters": cast,
                 "names": {k: f"새이름{k}" for k in base.theme["names"] if k != "lab"}}
        path = os.path.join(self.tmp, "theme.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(theme, f, ensure_ascii=False)
        cli = self.make("--theme", path, "--unit", "mob2=Zerg Drone", "--players", "2")
        text = cli.trigger_text()
        chk = os.path.join(self.tmp, "x.chk")
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            everything = f.read().decode("utf-8", "replace")
        old = [c["name"] for c in base.theme["characters"]] + [v for k, v in base.theme["names"].items() if k != "lab"]
        old += [base.theme["currency"], "캐릭터"]
        self.assertEqual([n for n in old if n in everything], [])
        for unit in ("Terran Marine", "Terran Vulture", "Zerg Hydralisk"):
            self.assertNotIn(f'"{unit}"', text)
            self.assertNotIn(unit, [u["type_name"] for u in cli.units()])
        self.assertIn('"Jim Raynor (Marine)"', text)


if __name__ == "__main__":
    unittest.main()
