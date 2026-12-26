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
import struct
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import balance  # noqa: E402
import ground  # noqa: E402
import recipe  # noqa: E402
import scmap  # noqa: E402

STATS = recipe.unit_stats()
CMP = {"At least": lambda a, b: a >= b, "At most": lambda a, b: a <= b, "Exactly": lambda a, b: a == b}


DESERT, SNOW, MORE = (os.path.join(HERE, "examples", name) for name in ("desert.json", "snow.json", "desert-more.json"))
with open(MORE.replace(".json", ".txt"), encoding="utf-8") as _f:
    MORE_TEXT = _f.read()


def design(path=DESERT, change=None, **kw):
    """예시 설계에서 몇 칸만 바꾼 것. change 는 {"regions.0.home": 값} 꼴이다."""
    plan = recipe.load(path)
    for where, value in (change or {}).items():
        spot, *keys = plan, *where.split(".")
        for key in keys[:-1]:
            spot = spot[int(key) if isinstance(spot, list) else key]
        last = int(keys[-1]) if isinstance(spot, list) else keys[-1]
        if value is None:
            del spot[last]
        else:
            spot[last] = value
    return recipe.Design(plan, stats=STATS, **kw)


class Thing:
    def __init__(self, unit, owner, x, y):
        self.unit, self.owner, self.x, self.y, self.hp = unit, owner, x, y, 100


class World:
    def __init__(self, d, people, seed=0):
        self.d, self.rng = d, random.Random(seed)
        self.boxes = {**d.locations(), "Anywhere": (0, 0, *d.plan["map"]["size"])}
        self.things, self.t = [], 0
        self.deaths, self.score = collections.Counter(), collections.Counter()
        self.kills, self.ore, self.switch, self.ended = collections.Counter(), collections.Counter(), set(), {}
        self.said = collections.defaultdict(list)
        self.men = {row["name"] for row in STATS.values() if row["staredit_group"] & 0x8}
        self.rules = []
        self.script = recipe.Script(d)
        for block in self.script.build().split(scmap.TRIGGER_SEP):
            who = re.findall(r'"([^"]+)"', block[:block.index("{")])
            cond, act = block[block.index("Conditions:") + 11:].split("\nActions:\n")
            parse = lambda part: [self.call(line) for line in part.strip().splitlines() if line.strip(" }")]
            self.rules.append([who, parse(cond), parse(act), set()])
        self.players = [f"Player {i}" for i in range(1, people + 1)] + [recipe.GUARD, recipe.SYS]
        self.by_player = {me: [rule for rule in self.rules if me in rule[0]] for me in self.players}
        for r in d.regions:                     # 목표와 소굴만 세운다. 지키는 무리는 규칙과 상관이 없다
            self.things.append(Thing(d.foes[r["target"]["role"]]["unit"], recipe.SYS, *r["target"]["at"]))
            for nest in r.get("nests", ()):
                self.things.append(Thing(d.foes[nest["role"]]["unit"], recipe.SYS, *nest["at"]))

    @staticmethod
    def call(line):
        name, args = re.fullmatch(r"\s*([\w ]+?)\((.*)\);", line).groups()
        return name, [a.strip('"') for a in re.findall(r'"[^"]*"|[^,\s][^,]*', args)]

    def inside(self, thing, where):
        x, y, w, h = self.boxes[where]
        return x <= thing.x < x + w and y <= thing.y < y + h

    def find(self, owner, unit, where="Anywhere"):
        if owner == "Allies":
            return [t for t in self.things if t.owner in self.players[:-2] and t.owner != self.me and unit == t.unit]
        return [t for t in self.things if t.owner == owner and self.inside(t, where)
                and (unit in (t.unit, "Any unit") or unit == "Men" and t.unit in self.men)]

    def kill(self, thing, by=None):
        self.things.remove(thing)
        self.kills[by, thing.unit] += 1
        self.deaths[thing.owner, thing.unit] += 1

    def test(self, me, name, a):
        self.me, who = me, me if a and a[0] == "Current Player" else a[0] if a else None
        if name == "Always":
            return True
        if name == "Elapsed Time":
            return self.t / recipe.TICKS / .672 >= int(a[1])
        if name == "Switch":
            return (a[0] in self.switch) == (a[1] == "set")
        if name == "Deaths":
            return CMP[a[2]](self.deaths[who, a[1]], int(a[3]))
        if name == "Kill":
            n = sum(v for (by, unit), v in self.kills.items() if by == who and (unit == a[1] or a[1] == "Men" and unit in self.men))
            return CMP[a[2]](n, int(a[3]))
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
            for t in self.find(who, a[1], a[3])[:None if a[2] == "All" else int(a[2])]:
                t.x, t.y = x + w / 2, y + h / 2
        elif name == "Move Location":
            t, (_, _, w, h) = self.find(who, a[1], a[2])[0], self.boxes[a[3]]
            self.boxes[a[3]] = (t.x - w / 2, t.y - h / 2, w, h)
        elif name == "Modify Unit Hit Points":
            for t in self.find(who, a[1], a[4]):
                t.hp = int(a[2])
        elif name == "Display Text Message":
            self.said[me].append(a[1])
        elif name in ("Victory", "Defeat"):
            self.ended[me] = name
        elif name not in ("Preserve Trigger", "Wait", "Minimap Ping", "Center View", "Order", "Set Alliance Status",
                          "Set Invincibility", "Set Mission Objectives", "Leader Board Points",
                          "Leaderboard Computer Players", "Modify Unit Shield Points", "Modify Unit Energy"):
            raise AssertionError(f"모르는 액션 {name}")

    def run(self, seconds):
        for _ in range(round(seconds * recipe.TICKS)):
            self.t += 1
            for me in self.players:
                for _, conds, acts, spent in self.by_player[me]:
                    if me not in spent and me not in self.ended and all(self.test(me, *c) for c in conds):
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

    def own(self, me, name):
        return self.deaths[me, self.script.own[name]]

    def ticket(self, me, kind="draw"):
        return self.find(me, self.d.plan["tickets"][kind])

    def add(self, me, name, where="arrive"):
        """이름이나 별로 캐릭터를 하나 세운다."""
        k = next(k for k in self.d.kinds if name in (k["name"], k["stars"]))
        self.things.append(Thing(k["unit"], me, 0, 0))
        self.put(self.things[-1], where)
        return self.things[-1]


P1, P2, SYS = "Player 1", "Player 2", recipe.SYS


class Rules(unittest.TestCase):
    def test_odds_are_exact(self):
        for path in (DESERT, SNOW):
            for pool, rows in design(path).pools.items():
                self.assertEqual([n for _, lo, hi, _ in rows for n in range(lo, hi + 1)], list(range(recipe.ROLL)), pool)

    def test_particles(self):
        v = {"a": "나무", "b": "돌", "c": "산", "d": "Tank"}
        self.assertEqual(recipe.fill("{a:이} {c:이} {a:을} {b:을} {a:으로} {b:으로} {c:으로} {d:은}", v),
                         "나무가 산이 나무를 돌을 나무로 돌로 산으로 Tank는")

    def test_needs_design(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(recipe.main(["x.scx"]), 2)
        self.assertIn("컨셉", err.getvalue())
        self.assertFalse(os.path.exists("x.scx"))

    def test_broken_designs_are_refused(self):
        """말이 안 되거나 핵심에서 벗어난 설계는 까닭과 함께 거절한다."""
        base = recipe.load(DESERT)
        for change, why in (
                ({"texts.intro": ""}, "빈 글"), ({"concept": None}, "빠진 항목"), ({"time_limit": 10}, "모르는 항목"),
                ({"players": 7}, "1~6"), ({"map.tileset": "Mars"}, "tileset"), ({"choices": ["하나"]}, "choices"),
                ({"characters.0.unit": "Zerg Zergling"}, "같은 유닛"), ({"characters.0.unit": "Protoss Dark Templar"}, "숨어"),
                ({"characters.0.unit": "Protoss Reaver"}, "쓸 수 없"), ({"characters.0.unit": "Terran Barracks"}, "건물"),
                ({"characters.0.unit": "Protoss Corsair"}, "땅을 때리지"), ({"characters.0.stars": 9}, "stars"),
                ({"tickets.draw": "Terran SCV"}, "싸우지 않는"), ({"tickets.rare": "Scantid (Desert Critter)"}, "저 혼자 돌아다니다"),
                ({"tickets.draw": "Ursadon (Ice World Critter)"}, "저 혼자 돌아다니다"), ({"tickets.rare": "Protoss High Templar"}, "뽑기권이 싸웁니다"),
                ({"tickets.draw": "Zerg Defiler", "characters.12.unit": "Infested Kerrigan (Infested Terran)"}, "뽑기권이 싸웁니다"),
                ({"tickets": {"draw": "Zerg Defiler", "rare": "Unclean One (Defiler)"}}, "생김새"), ({"merge.4": None}, "합계 4"), ({"merge.4.lose": []}, "128"),
                ({"merge.4": {"win": [{"w": 128, "stars": 4}], "lose": []}}, "고민"), ({"odds.draw.0.w": 1}, "128"),
                ({"enemies.chief.hp": 90000}, "83886"), ({"enemies.chief.armor": 300}, "255"),
                ({"enemies.idle": {"unit": "Terran Civilian", "hp": 9}}, "names"),
                ({"regions.0.nests": []}, "나오지 않는"), ({"regions.1.groups.2.mobs": {"snake": 9}}, "탐지기"),
                ({"regions": base["regions"][:2]}, "3~12"), ({"regions.0.locked": True}, "모르는 항목"),
                ({"base.guards": [{"unit": "Terran Bunker", "at": [93, 44]}]}, "혼자 쏘지"),
                ({"base.guards": [{"unit": "Protoss Photon Cannon", "at": [93, 44], "damage": 9}]}, "Pylon"),
                ({"base.guards.2.damage": 999}, "damage 가 150 과 999"),
                ({"enemies.cage.unit": "Terran Science Facility"}, "업그레이드 건물"), ({"characters.15.armor": 400}, "0~255"),
                ({"characters.8.unit": "Terran Siege Tank (Siege Mode)"}, "혼자 움직이지"), ({"characters.0.hp": 900}, "체력이"),
                ({"hp_percent": [100, 80, 60, 40, 20, 10]}, "커져야"), ({"rewards.0.when": {"luck": 1}}, "rewards")):
            with self.subTest(change), self.assertRaises(recipe.RecipeError) as e:
                design(change=change)
            self.assertIn(why, str(e.exception))
        for kw in ({"units": {"없는 역할": "Terran Marine"}}, {"extras": [{"locations": {"bank": [1, 1, 2, 2]}}]},
                   {"extras": [{"locations": {"far": [127, 1, 9, 9]}}]}, {"extras": [{"units": [{"unit": "없는 유닛", "x": 1, "y": 1}]}]},
                   {"extras": [{"design": {"plaeyrs": 2}}]}, {"players": 9}):
            with self.subTest(kw), self.assertRaises(recipe.RecipeError):
                design(**kw)

    def test_notes_cover_every_field(self):
        """NOTES 의 형식 표에 설계의 칸이 모두 있다."""
        with open(os.path.join(HERE, "NOTES.md"), encoding="utf-8") as f:
            part = f.read().split("## 설계 파일 형식")[1].split("## 설계할 때 기댈 자료")[0]
        words = set(re.findall(r"\w+", part))
        need = {*recipe.TOP, *recipe.BASE_PLACES, *recipe.NAMES, *recipe.SKILLS, *(x for v in recipe.SKILLS.values() for x in v),
                *(lane for lane, *_ in recipe.LANES.values())}
        for path in (DESERT, SNOW):
            plan = recipe.load(path)
            for row in (plan["map"], plan["base"], plan["upgrade"], plan["bank"], plan["prices"], *plan["ground"], *plan["characters"],
                        *plan["enemies"].values(), *plan["regions"], *plan["grades"], *plan["rewards"]):
                need |= set(row)
        self.assertEqual(sorted(need - words), [])

    def test_all_reasons_at_once(self):
        with self.assertRaises(recipe.RecipeError) as e:
            design(change={"characters.0.unit": "Protoss Corsair", "enemies.chief.hp": 90000, "enemies.dog.armor": 300})
        for why in ("땅을 때리지", "83886", "0~255"):
            self.assertIn(why, str(e.exception))

    def test_unknown_word_in_text(self):
        with self.assertRaises(recipe.RecipeError):
            recipe.Script(design(change={"texts.got": "{nmae}"})).build()


class Flow(unittest.TestCase):
    def test_draw(self):
        """뽑기권을 비콘에 올리면 사라지고 캐릭터가 기지에 나온다."""
        for path in (DESERT, SNOW):
            w = World(design(path), 1)
            w.run(1)
            self.assertEqual(len(w.ticket(P1)), w.d.plan["start"]["draw"])
            for _ in range(12):
                for kind in ("draw", "rare"):
                    for t in w.ticket(P1, kind):
                        w.put(t, "draw")
                w.run(1)
            self.assertFalse(w.ticket(P1) + w.ticket(P1, "rare"))
            self.assertTrue(w.cast(P1))
            self.assertTrue(all(w.inside(t, "arrive") for t in w.cast(P1)))
            self.assertFalse(w.ended)

    def test_merge(self):
        """둘이 사라지고 별 합계의 주머니에 있는 것이 나온다. 하나만 올리면 그대로다."""
        for total, (a, b) in {2: (1, 1), 5: (2, 3), 8: (4, 4)}.items():
            for seed in range(6):
                w = World(design(), 1, seed)
                w.run(1)
                for t in w.ticket(P1):
                    w.things.remove(t)
                w.add(P1, a, "merge")
                w.run(1)
                self.assertEqual(len(w.cast(P1)), 1)
                w.add(P1, b, "merge")
                w.run(5)
                can = [k["unit"] if "unit" in k else k["give"] for k, *_ in w.d.pools[f"merge{total}"]]
                got = [t.unit for t in w.cast(P1)] + [k for k in ("draw", "rare") if w.ticket(P1, k)]
                self.assertEqual(len(got), 1, (total, seed))
                self.assertIn(got[0], can)

    def test_high_stars_do_not_repeat(self):
        w = World(design(), 2, 3)
        w.run(1)
        three = [k["unit"] for k in w.d.kinds if k["stars"] == 3]
        for unit in three[1:]:
            w.things.append(Thing(unit, P2, 0, 0))
        four = [k["unit"] for k in w.d.kinds if k["stars"] == 4]
        for unit in four:
            w.things.append(Thing(unit, P2, 0, 0))
        w.deaths[P1, w.script.own["req"]] = w.script.pool_id["rare"]
        w.run(2)
        self.assertTrue(all(t.unit not in three[1:] + four for t in w.cast(P1)))
        w.things.append(Thing(three[0], P2, 0, 0))      # 모두 나갔어도 뽑기는 멈추지 않는다
        w.deaths[P1, w.script.own["req"]] = w.script.pool_id["rare"]
        w.run(8)
        self.assertEqual(w.own(P1, "req"), 0)

    def test_money(self):
        w = World(design(), 2)
        w.run(1)
        a, p = w.add(P1, "소총수"), w.d.plan
        w.score[P1, "Kills and razings"] = 12300
        w.put(a, "bank")
        w.run(2)
        self.assertEqual((w.score[P1, "Kills and razings"], w.ore[P1]), (300, 1300))
        w.put(a, "buy")
        have = len(w.ticket(P1))
        w.run(1)
        self.assertEqual((w.ore[P1], len(w.ticket(P1))), (1300 - p["prices"]["draw"], have + 1))     # 서 있어도 한 장만
        self.assertTrue(w.inside(a, "aside"))
        w.ore[P1] = 600
        w.put(a, "gift2")
        w.run(1)
        self.assertEqual((w.ore[P1], w.ore[P2]), (100, 500))
        w.put(a, "jump")
        w.run(1)
        self.assertEqual(w.ore[P1], 0)
        i = next(i for i, r in enumerate(w.d.regions, 1) if r.get("jump") and w.inside(a, f"jump{i}"))
        w.put(a, f"home{i}")
        w.run(1)
        self.assertTrue(w.inside(a, "arrive"))
        # 환전 능력
        w.add(P1, "대장장이")
        w.score[P1, "Kills and razings"], w.ore[P1] = 1000, 0
        w.put(a, "bank")
        w.run(1)
        self.assertEqual(w.ore[P1], 150)

    def test_skill_rests_in_camp(self):
        w = World(design(), 1)
        w.run(1)
        a = w.add(P1, "조련사")
        w.run(40)
        self.assertFalse(w.find(P1, "Zerg Drone"))
        w.put(a, "zone1")
        w.run(100)
        self.assertEqual(len(w.find(P1, "Zerg Drone")), 3)

    def test_nest_ambush_and_crowd(self):
        w = World(design(), 2)
        w.run(120)
        pup = w.d.foes["puppy"]["unit"]
        self.assertEqual(len(w.find(SYS, pup)), 24)
        self.assertEqual({t.hp for t in w.find(SYS, pup)}, {w.d.plan["hp_percent"][1]})
        pit = w.find(SYS, w.d.foes["pit"]["unit"])[0]
        w.kill(pit, P1)
        for t in w.find(SYS, pup):
            w.kill(t, P1)
        w.run(30)
        self.assertFalse(w.find(SYS, pup))              # 소굴을 부수면 더 안 나온다
        w.put(w.add(P1, "소총수"), "amb3")
        w.run(1)
        self.assertEqual(len(w.find(SYS, w.d.foes["bandit"]["unit"], "from3")), w.d.regions[2]["ambush"]["mobs"]["bandit"])
        w.run(20)
        self.assertEqual(len(w.find(SYS, w.d.foes["bandit"]["unit"])), w.d.regions[2]["ambush"]["mobs"]["bandit"])

    def test_win(self):
        """목표를 어떤 순서로 부숴도 마지막 하나에서 모두 이긴다."""
        for path in (DESERT, SNOW):
            w = World(design(path), 2)
            w.run(6)
            order = list(range(len(w.d.regions)))
            random.Random(4).shuffle(order)
            for n, i in enumerate(order):
                self.assertFalse(w.ended)
                r, before = w.d.regions[i], w.score[P2, "Kills and razings"]
                box = (r["target"]["at"][0], r["target"]["at"][1])
                w.kill(next(t for t in w.find(SYS, w.d.foes[r["target"]["role"]]["unit"]) if (t.x, t.y) == box), P1)
                w.run(1)
                self.assertGreaterEqual(w.score[P2, "Kills and razings"] - before, r.get("bonus", {}).get("gold", 0))
            self.assertEqual(w.ended, {P1: "Victory", P2: "Victory"})

    def test_revive_once_then_lose(self):
        w = World(design(), 2)
        w.run(1)
        def wipe(me):
            for t in [t for t in w.things if t.owner == me]:
                w.kill(t)
        w.run(5)
        wipe(P1)
        w.run(5)
        self.assertEqual(len(w.ticket(P1)), 1)
        wipe(P1)
        w.run(12)
        self.assertFalse(w.ended)                       # 남은 사람이 있으면 지지 않는다
        self.assertFalse(w.ticket(P1))
        for _ in range(2):
            wipe(P2)
            w.run(8)
        self.assertEqual(w.ended, {P1: "Defeat", P2: "Defeat"})

    def test_rewards_come_once(self):
        w = World(design(), 1)
        w.run(6)
        have = len(w.ticket(P1))
        w.kills[P1, w.d.foes["puppy"]["unit"]] = 60
        w.run(5)
        self.assertEqual(len(w.ticket(P1)), have + 1)

    def test_added_triggers(self):
        d = design(extras=[recipe.load(MORE)], triggers=[MORE_TEXT])
        w = World(d, 1)
        w.run(6)
        a = w.add(P1, "번개 비행사", "spring")
        a.hp = 10
        w.run(4)
        self.assertEqual(a.hp, 10)
        w.kill(w.find(SYS, d.foes["store"]["unit"])[0], P1)
        w.run(4)
        self.assertEqual(a.hp, 100)


class Ground(unittest.TestCase):
    """놀 수 없는 땅과 난이도가 어긋난 설계는 맵을 내보내지 않는다."""

    def refuse(self, change, why, path=DESERT):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "x.scx")
            with self.assertRaises((recipe.RecipeError, ground.GroundError)) as e, contextlib.redirect_stdout(io.StringIO()):
                recipe.build(out, design(path, change), games=8)
            self.assertFalse(os.path.exists(out))
        self.assertIn(why, str(e.exception))

    def test_cut_road(self):
        self.refuse({"ground.12": {"on": "Tar", "blobs": [[22, 30, 9, 8]]}, "ground.8": {"on": "Tar", "blobs": [[22, 66, 6, 8]]}}, "걸어갈 수 없습니다")

    def test_bare_field(self):
        self.refuse({"ground": [{"on": "Dirt", "blobs": [[64, 48, 90, 70]]}]}, "단조롭습니다")

    def test_open_draw_room(self):
        self.refuse({"base.places.tickets": [106, 58, 4, 3], "base.places.draw": [112, 57, 4, 3]}, "뽑기 방")

    def test_wrong_terrain(self):
        self.refuse({"ground.0.on": "Snow"}, "지형이 없습니다")

    def test_pieces_in_notes(self):
        """NOTES 의 땅 조각은 그대로 칠해지고, 언덕은 못 올라가는 땅이 된다."""
        with open(os.path.join(HERE, "NOTES.md"), encoding="utf-8") as f:
            pieces = json.loads(re.search(r"```json\n(.*?)```", f.read(), re.S)[1])
        plan = {"map": {"size": [128, 96], "tileset": "Jungle", "void": "Water"}, "base": {"places": {}, "shops": []}, "regions": [],
                "ground": [{"on": "Dirt", "blobs": [[48, 48, 34, 26], [92, 60, 20, 24]]}, *pieces]}
        with tempfile.TemporaryDirectory() as tmp:
            cli = scmap.new_map(os.path.join(tmp, "x.scx"), 128, 96, ground.TILESETS.index("Jungle"), terrain="Water", melee=False)
            ground.paint(cli, plan)
            field = ground.Field(cli, plan)
        road = field.flood(field.middle((90, 70, 4, 4)))
        self.assertIn(field.middle((94, 42, 4, 4)), road)
        self.assertNotIn(field.middle((46, 46, 4, 4)), road)

    def test_too_easy(self):
        self.refuse({f"enemies.{r}.{k}": v for r in ("dog", "snake", "bandit", "wasp", "rhino", "chief") for k, v in (("armor", 0), ("damage", 5), ("hp", 300))},
                    "해도")

    def test_stuck_in_one_region(self):
        self.refuse({"enemies.snake.damage": 60, "regions.0.bonus.gold": 1000}, "막힙니다")

    def test_reasons_by_kind_and_kept_map(self):
        """땅과 난이도의 문제를 한꺼번에 알리고, 눈으로 볼 맵을 남긴다."""
        with tempfile.TemporaryDirectory() as tmp:
            keep = os.path.join(tmp, "x-REJECTED.scx")
            with self.assertRaises(recipe.RecipeError) as e, contextlib.redirect_stdout(io.StringIO()):
                recipe.build(os.path.join(tmp, "x.scx"), design(change={
                    "ground.12": {"on": "Dirt", "blobs": [[116, 70, 3, 2]]}, "ground.13": {"on": "Dirt", "blobs": [[116, 70, 3, 2]]},
                    "ground.11": {"on": "Dirt", "blobs": [[116, 70, 3, 2]]},
                    **{f"enemies.{r}.armor": 0 for r in ("dog", "snake", "bandit", "wasp", "rhino", "chief")}}), games=4, keep=keep)
            self.assertEqual(os.listdir(tmp), ["x-REJECTED.scx"])
            self.assertGreater(len(scmap.Cli(keep).units()), 300)
        self.assertIn("[땅", str(e.exception))
        self.assertIn("[난이도", str(e.exception))

    def test_too_hard(self):
        self.refuse({f"enemies.{r}.{k}": v for r in ("dog", "snake") for k, v in (("armor", 200), ("damage", 900))}, "잘해도")


class Build(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.tmp = self._dir.name

    def tearDown(self):
        self._dir.cleanup()

    def make(self, d):
        """모의는 건너뛰고 맵만 만든다."""
        out = os.path.join(self.tmp, f"{len(os.listdir(self.tmp))}.scx")
        with contextlib.redirect_stdout(io.StringIO()):
            recipe.build(out, d, games=0)
        return scmap.Cli(out)

    def strings(self, cli):
        """맵에 든 글 전부."""
        chk = os.path.join(self.tmp, "x.chk")
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            data = f.read()
        pos, out = 0, []
        while pos + 8 <= len(data):
            name, size = data[pos:pos + 4], int.from_bytes(data[pos + 4:pos + 8], "little")
            if name in (b"STR ", b"STRx"):
                out = [s.decode("utf-8", "replace") for s in data[pos + 8:pos + 8 + size].split(b"\0")]
            pos += 8 + size
        self.assertTrue(out)
        return out

    def test_every_text_comes_from_design(self):
        """설계의 글에서 한글을 모두 바꾸면 조사 말고는 맵에 한글이 없다."""
        for path in (DESERT, SNOW):
            def blank(v, key=""):
                if isinstance(v, dict):
                    return {k: blank(x, f"{key}{k}") for k, x in v.items()}
                if isinstance(v, list):
                    return [blank(x, f"{key}{i}") for i, x in enumerate(v)]
                if not isinstance(v, str) or not re.search("[가-힣]", v):
                    return v
                parts = re.split(r"(\{[^}]*\})", v)
                return "".join(p if p.startswith("{") else re.sub("[가-힣]", "x", p) for p in parts) + key
            cli = self.make(recipe.Design(blank(recipe.load(path)), stats=STATS))
            left = [s for s in self.strings(cli) if re.search("[가-힣]", re.sub("[a-zA-Z0-9](으로|[가이를을는은와과로])", "", s))]
            self.assertEqual(left, [])
            self.assertTrue(cli.roundtrip())

    def test_numbers_reach_the_map(self):
        d = design()
        cli = self.make(d)
        guns = cli.run("unitdef", "weapons", cli.path)
        for k in d.kinds:
            g = k["guns"]["ground"]
            self.assertRegex(guns, rf"(?m)\b{g['weapon']}\b.*\b{g['damage']}\b")
        self.assertEqual(len(cli.trigger_text().split('Trigger("')) - 1, recipe.Script(d).build().count('Trigger("'))

    def test_saved_map_is_read_back(self):
        """두 역할이 한 유닛을 나눠 쓰면 마지막 값만 남는다. 앞의 검사를 피해 가도 저장한 맵과 견줄 때 걸린다."""
        d = design()
        cli = self.make(d)
        placed = [(u["type"], 0, 0, 0) for u in cli.units()]
        self.assertEqual([x for x in recipe.reread(cli, d, placed) if "유닛 배치" not in x], [])
        for unit in ("Terran Siege Tank (Siege Mode)", "Edmund Duke (Siege Mode)"):       # 버튼으로 바뀌는 짝
            row = next(r for r in recipe.numbers(d) if r["unit"] == unit)
            self.assertGreater(row["hp"], 800)
        # 이름을 지은 것은 비콘, 건물, 뽑기권까지 모두 기본값이 꺼져 있다. 켜거나 크리터를 주면 걸린다.
        named = {r["unit"]: r["label"] for r in recipe.numbers(d) if r["label"]}
        self.assertLessEqual({*recipe.PADS.values(), *d.plan["tickets"].values(), *d.shop_buildings()}, set(named))
        whole = recipe.sections
        def broken(change):
            def read(c):
                s = {k: bytearray(v) for k, v in whole(c).items()}
                change(s)
                return {k: bytes(v) for k, v in s.items()}
            with unittest.mock.patch.object(recipe, "sections", read):
                return "\n".join(recipe.reread(cli, d, placed))
        self.assertIn("원래 이름", broken(lambda s: s[b"UNIx"].__setitem__(d.ids["Terran Beacon"], 1)))
        self.assertIn("크리터", broken(lambda s: s[b"UNIT"].extend(struct.pack("<IHHHHHHBBBBIHHII", 0, 9, 9, d.ids["Ragnasaur (Ashworld Critter)"],
                                                                                 0, 0, 0, 0, 100, 100, 100, 0, 0, 0, 0, 0))))
        d.foes["dog"] = {**d.foes["dog"], "unit": d.foes["puppy"]["unit"], "hp": 12000}
        why = "\n".join(recipe.reread(cli, d, placed))
        self.assertIn("enemies.dog: 설계의 체력", why)

    def test_other_cast_and_more(self):
        """유닛을 바꾸고 사람을 줄이고 더 얹어도 만들어진다."""
        d = design(units={"소총수": "Gui Montag (Firebat)", "snake": "Zerg Guardian"}, players=2, extras=[recipe.load(MORE)], triggers=[MORE_TEXT])
        cli = self.make(d)
        self.assertTrue(cli.roundtrip())
        text, units = cli.trigger_text(), [u["type_name"] for u in cli.units()]
        for unit in ("Terran Marine", "Hunter Killer (Hydralisk)"):
            self.assertNotIn(f'"{unit}"', text)
            self.assertNotIn(unit, units)
        self.assertIn("회복 샘", text)
        self.assertIn("Zerg Queen's Nest", units)


if __name__ == "__main__":
    unittest.main()
