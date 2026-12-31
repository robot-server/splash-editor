"""자체 검사: python3 test_recipe.py   (SPLASH_CLI 와 SC_INSTALL 이 있어야 한다)

World 는 레시피가 쓴 트리거 글을 읽어 한 바퀴씩 돌리는 작은 해석기다. 싸움은 흉내 내지
않고 검사가 유닛을 직접 죽인다. 진행 규칙이 막히지 않는지를 보는 것이지 게임 검증은 아니다.
"""
import collections
import contextlib
import hashlib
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
OPTIONS = os.path.join(HERE, "examples", "desert-options.json")
ROLES = os.path.join(HERE, "examples", "desert-roles.json")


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
    """트리거를 한 바퀴씩 돌려 본다. people 은 사람 수(P1부터 앉는다)이거나 앉은 자리의 목록이다.

    게임처럼, 아무도 없는 자리와 나간 사람 자리와 P9~P12 의 Set Deaths 와 Create Unit 은 무시한다. 나간 사람 칸에는 옛 값이 남는다.
    """

    def __init__(self, d, people, seed=0):
        self.d, self.rng = d, random.Random(seed)
        self.boxes = {**d.locations(), "Anywhere": (0, 0, *d.plan["map"]["size"])}
        self.things, self.t = [], 0
        self.deaths, self.score = collections.Counter(), collections.Counter()
        self.kills, self.ore, self.switch, self.ended = collections.Counter(), collections.Counter(), set(), {}
        self.said, self.ignored = collections.defaultdict(list), []
        self.men = {row["name"] for row in STATS.values() if row["staredit_group"] & 0x8}
        self.rules = []
        self.script = recipe.Script(d)
        for block in self.script.build().split(scmap.TRIGGER_SEP):
            who = re.findall(r'"([^"]+)"', block[:block.index("{")])
            cond, act = block[block.index("Conditions:") + 11:].split("\nActions:\n")
            parse = lambda part: [self.call(line) for line in part.strip().splitlines() if line.strip(" }")]
            self.rules.append([who, parse(cond), parse(act), set()])
        seats = range(1, people + 1) if isinstance(people, int) else sorted(people)
        self.players = [f"Player {i}" for i in seats] + [recipe.GUARD, recipe.SYS]
        self.things += [Thing("Map Revealer", me, 0, 0) for me in self.players[:-2]]      # 사람마다 처음부터 가진 유닛. 빈자리에는 안 나온다
        self.by_player = {me: [rule for rule in self.rules if me in rule[0]] for me in self.players}
        for r in d.regions:                     # 목표와 소굴만 세운다. 지키는 무리는 규칙과 상관이 없다
            if not (d.boss and r is d.regions[-1]):         # 보스는 트리거가 내보낸다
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
        if name in ("Create Unit", "Set Deaths", "Set Resources", "Set Score") and who not in self.players:
            self.ignored.append((me, name, *a))
        elif name == "Create Unit":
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
        elif name == "Kill Unit At Location":
            for t in self.find(who, a[1], a[3])[:None if a[2] == "All" else int(a[2])]:
                self.kill(t)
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
            for me in list(self.players):
                for _, conds, acts, spent in self.by_player[me]:
                    if me not in spent and me not in self.ended and all(self.test(me, *c) for c in conds):
                        if ("Preserve Trigger", []) not in acts:
                            spent.add(me)
                        for a in acts:
                            self.do(me, *a)

    def leave(self, me):
        """게임에서 나간다. 트리거가 멈추고 유닛은 중립이 되고, 죽음 수는 그대로 남아 못 바꾼다."""
        self.players.remove(me)
        for t in self.things:
            if t.owner == me:
                t.owner = "Neutral"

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
                ({"enemies.chief.hp": 9000000}, "8388607"), ({"enemies.chief.armor": 300}, "255"), ({"enemies.dog.hp": 990.0}, "정수로"),
                ({"boss.fewer.0.unit": "Infested Duran"}, "같은 유닛"), ({"boss.fewer.0.unit": "Jim Raynor (Marine)"}, "같은 유닛"), ({"boss.fewer.1.upto": 1}, "앞의 것보다"),
                ({"boss.fewer.0.unit": "Zerg Mutalisk"}, "걸어 다니는"), ({"boss.fewer.0.hp": 9000000}, "8388607"), ({"boss.call.mob": "tower"}, "움직이는 졸개"),
                ({"boss.call.count": [2, 1, 1, 1, 1, 1]}, "뒤로 갈수록"), ({"boss.call.cap": [1, 1, 1, 1, 1, 1]}, "작을 수 없습니다"), ({"boss.call.every": 1}, "8~120초"),
                ({"boss.call.say": " "}, "빈 글"), ({"boss": {}}, "꼴입니다"), ({"enemies.chief.unit": "Zerg Hatchery"}, "움직이는 유닛일 때만"),
                ({"enemies.idle": {"unit": "Terran Civilian", "hp": 9}}, "names"),
                ({"regions.0.nests": []}, "나오지 않는"), ({"regions.1.groups.2.mobs": {"snake": 9}}, "탐지기"),
                ({"regions": base["regions"][:2]}, "3~12"), ({"regions.0.locked": True}, "모르는 항목"),
                ({"base.guards": [{"unit": "Terran Bunker", "at": [93, 44]}]}, "혼자 쏘지"),
                ({"base.guards": [{"unit": "Protoss Photon Cannon", "at": [93, 44], "damage": 9}]}, "Pylon"),
                ({"base.guards.2.damage": 999}, "damage 가 150 과 999"),
                ({"enemies.cage.unit": "Terran Science Facility"}, "업그레이드 건물"), ({"characters.15.armor": 400}, "0~255"),
                ({"characters.8.unit": "Terran Siege Tank (Siege Mode)"}, "혼자 움직이지"), ({"characters.0.hp": 90000}, "체력이"),
                ({"mob_percent": [100, 80, 60, 40, 20, 10]}, "커져야"), ({"mob_percent": [50]}, "사람 수만큼"), ({"few": {"draw": [0, 1, 2, 3, 4, 5], "say": "x"}}, "few 는"),
                ({"few": {"draw": [2, 1, 0, 0, 0, 0], "say": " "}}, "few 는"),
                ({"objectives": "목표를 모두 부수세요"}, "objectives 에 색이 없습니다"), ({"texts.gift": "\\x11대박!"}, "texts.gift"), ({"grades.3.color": "\\x08"}, "grades 4번째"),
                ({"boss.call.say": "\\x1C부하!"}, "boss.call.say"),
                ({"names.pad_buy": "뽑기권 사기"}, "값 800"), ({"names.pad_gift": "돈 보내기"}, "{gift}"), ({"names.pad_jump": "순간이동 (1000)"}, "값 100"),
                ({"names.pad_bank": "환전 ({bank_gold} = {bank_ore})"}, "10000, 1100"), ({"rewards.0.when": {"luck": 1}}, "rewards"),
                ({"unique_merge_from": 9}, "unique_merge_from")):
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
            need |= {"few", *plan["few"], "boss", *plan["boss"], *plan["boss"]["call"], *plan["boss"]["fewer"][0]} - {"_"}
        self.assertEqual(sorted(need - words), [])

    def test_all_reasons_at_once(self):
        with self.assertRaises(recipe.RecipeError) as e:
            design(change={"characters.0.unit": "Protoss Corsair", "enemies.chief.hp": 9000000, "enemies.dog.armor": 300})
        for why in ("땅을 때리지", "8388607", "0~255"):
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
                w.run(3)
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

    def test_small_merges_may_repeat(self):
        """합계가 작은 합치기는 팀에 이미 있는 캐릭터도 준다. 큰 합치기는 뽑기권처럼 안 겹친다."""
        for change, total, repeats in ((None, 6, True), (None, 7, False), ({"unique_merge_from": 6}, 6, False), ({"unique_from": 0}, 7, True)):
            with self.subTest(change=change, total=total):
                w = World(design(change=change), 2, 3)
                w.run(1)
                have = [k["unit"] for k in w.d.kinds if k["stars"] >= 3]
                for unit in have:
                    w.things.append(Thing(unit, P2, 0, 0))
                hits = 0
                for _ in range(12):
                    before = len(w.cast(P1))
                    w.deaths[P1, w.script.own["req"]] = w.script.pool_id[f"merge{total}"]
                    w.run(1)
                    hits += len(w.cast(P1)) > before
                    w.deaths[P1, w.script.own["req"]] = 0
                    w.run(1)
                got = [t.unit for t in w.cast(P1) if t.unit in have]
                self.assertEqual(bool(got), repeats, got)
                if repeats:
                    self.assertGreaterEqual(hits, 6)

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
        nest = w.d.regions[0]["nests"][0]
        self.assertEqual(len(w.find(SYS, pup)), w.d.brood(nest["cap"], 2) // w.d.brood(nest["count"], 2) * w.d.brood(nest["count"], 2))
        self.assertEqual({t.hp for t in w.find(SYS, pup)}, {100})
        pit = w.find(SYS, w.d.foes["pit"]["unit"])[0]
        w.kill(pit, P1)
        for t in w.find(SYS, pup):
            w.kill(t, P1)
        w.run(30)
        self.assertFalse(w.find(SYS, pup))              # 소굴을 부수면 더 안 나온다
        w.put(w.add(P1, "소총수"), "amb3")
        w.run(1)
        self.assertEqual(len(w.find(SYS, w.d.foes["bandit"]["unit"], "from3")), w.d.share(w.d.regions[2]["ambush"]["mobs"]["bandit"], 2))
        w.run(20)
        self.assertEqual(len(w.find(SYS, w.d.foes["bandit"]["unit"])), w.d.share(w.d.regions[2]["ambush"]["mobs"]["bandit"], 2))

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
                foe = w.d.body(2) if r is w.d.regions[-1] else w.d.foes[r["target"]["role"]]
                w.kill(next(t for t in w.find(SYS, foe["unit"]) if (t.x, t.y) == box), P1)
                w.run(1)
                self.assertGreaterEqual(w.score[P2, "Kills and razings"] - before, r.get("bonus", {}).get("gold", 0))
            self.assertEqual(w.ended, {P1: "Victory", P2: "Victory"})

    def test_boss_fits_the_crowd(self):
        """사람 수에 맞는 보스가 하나만 나온다."""
        for path in (DESERT, SNOW):
            for people in range(1, 7):
                w = World(design(path), people)
                units = {w.d.body(n)["unit"] for n in range(1, 7)}
                w.run(1)
                self.assertFalse([t for t in w.things if t.unit in units])
                w.run(8)
                boss = [t for t in w.things if t.unit in units]
                self.assertEqual([(t.unit, t.hp, t.owner) for t in boss], [(w.d.body(people)["unit"], 100, SYS)])
                self.assertNotIn(w.script.done[len(w.d.regions)], [int(x.split()[-1]) for x in w.switch])     # 나오기 전에 이긴 것으로 치지 않는다
        lives = [design().body(n)["hp"] for n in range(1, 7)]
        self.assertEqual(lives, sorted(lives))

    def test_fewer_foes_for_fewer_people(self):
        """적의 체력은 깎지 않는다. 사람이 적으면 무리에서 덜어 내고 뽑기권을 더 준다."""
        for path in (DESERT, SNOW):
            self.assertNotIn('Modify Unit Hit Points("Player 8"', recipe.Script(design(path)).build())
            for people in (1, 3, 6):
                w = World(design(path), people)
                d, want = w.d, collections.Counter()
                for r in d.regions:
                    for g in r["groups"]:
                        for m, k in g["mobs"].items():
                            w.things += [Thing(d.foes[m]["unit"], SYS, *g["at"]) for _ in range(k)]
                            want[d.foes[m]["unit"]] += d.share(k, people)
                w.run(2.5)
                self.assertEqual({u: len(w.find(SYS, u)) for u in want}, want)
                self.assertEqual({t.hp for t in w.find(SYS, "Any unit")}, {100})
                more = d.plan["few"]["draw"][people - 1]
                self.assertEqual(len(w.ticket(P1)), d.plan["start"]["draw"] + more)
                self.assertEqual(any("사람이 적어서" in line for line in w.said[P1]), more > 0)
        d = design()
        self.assertEqual([d.share(10, n) for n in (1, 6)], [round(d.plan["mob_percent"][0] / 10), 10])
        self.assertGreater(d.brood(10, 1), d.share(10, 1))

    def test_any_seat(self):
        """P1 이 비거나 띄엄띄엄 앉아도 사람 수를 바로 세고, 끝까지 깨진다."""
        for path in (DESERT, SNOW):
            for seats in ([3], [6], [2, 5], [1, 4, 6]):
                w = World(design(path), seats)
                n, people = len(seats), w.players[:-2]
                w.run(6)
                self.assertEqual(w.deaths[SYS, w.script.shared["people"]], n)
                self.assertEqual(len(w.find(SYS, w.d.body(n)["unit"])), 1)
                for me in people:
                    self.assertEqual(len(w.ticket(me)), w.d.plan["start"]["draw"] + w.d.plan["few"]["draw"][n - 1])
                    w.put(w.ticket(me)[0], "draw")
                w.run(4)
                for me in people:
                    self.assertTrue(w.cast(me) or len(w.ticket(me)) > w.d.plan["start"]["draw"])
                self.assertFalse(w.ended)
                for r in w.d.regions:
                    foe = w.d.body(n) if r is w.d.regions[-1] else w.d.foes[r["target"]["role"]]
                    w.kill(next(t for t in w.find(SYS, foe["unit"]) if (t.x, t.y) == tuple(r["target"]["at"])), people[0])
                w.run(2)
                self.assertEqual(w.ended, dict.fromkeys(people, "Victory"))
                self.assertEqual([x for x in w.ignored if x[1] != "Set Resources"], [])

    def test_leaving(self):
        """나간 사람 때문에 지거나, 글이 되풀이되거나, 소굴이 멈추지 않는다. 남은 사람이 다 쓰러지면 진다."""
        d = design()
        w = World(d, [2, 3, 5])
        w.run(6)
        out, a, b = w.players[:3]
        for me in (out, a, b):
            w.add(me, 1)
        w.deaths[out, w.script.own["news"]] = 1 + next(k["index"] for k in d.kinds if k["stars"] == d.stars)       # 높은 별을 뽑은 순간에 나간다
        w.leave(out)
        w.run(10)
        self.assertFalse(w.ended)
        self.assertLessEqual(sum("2번" in line for line in w.said[a]), 1)
        self.assertEqual(w.deaths[SYS, w.script.shared["people"]], 3)
        pup, nest = d.foes["puppy"]["unit"], d.regions[0]["nests"][0]
        for t in w.find(SYS, pup):
            w.kill(t, a)
        w.run(nest["every"] + 1)
        self.assertEqual(len(w.find(SYS, pup)), d.brood(nest["count"], 3))
        for me in (a, b):
            w.deaths[me, w.script.own["used"]] = 2
            for t in w.cast(me) + w.ticket(me):
                w.things.remove(t)
        w.run(8)
        self.assertEqual(w.ended, {a: "Defeat", b: "Defeat"})

    def test_no_gift_to_nobody(self):
        """빈자리나 나간 사람의 비콘에 올라가면 돈을 안 내고 까닭을 듣는다."""
        w = World(design(), [1, 3])
        w.run(1)
        w.ore[P1], n = 1400, w.d.plan["prices"]["gift"]
        hero = w.add(P1, "소총수", "gift3")
        w.run(1)
        self.assertEqual((w.ore[P1], w.ore["Player 3"]), (1400 - n, n))
        w.leave("Player 3")
        for seat in (2, 3):
            w.put(hero, f"gift{seat}")
            w.run(1)
            self.assertEqual(w.ore[P1], 1400 - n)
            self.assertIn("사람이 없", w.said[P1][-1])
            self.assertTrue(w.inside(hero, "aside"))
        self.assertEqual(w.ignored, [])

    def test_prices_are_on_the_spot(self):
        """돈이 드는 자리마다 거기 서 있는 것의 이름에 값이 있고, 값을 바꾸면 이름도 바뀐다."""
        for d in (design(), design(change={"prices.draw": 777, "prices.jump": 66, "prices.gift": 55, "bank.gold": 444}), design(SNOW)):
            label = {r["unit"]: r["label"] for r in recipe.numbers(d)}
            p, bank = d.plan["prices"], d.plan["bank"]
            for unit, costs in ((recipe.PADS["buy"], [p["draw"]]), (recipe.PADS["jump"], [p["jump"]]), (recipe.GIFT_FLAG, [p["gift"]]),
                                (recipe.PADS["bank"], [bank["gold"], bank["ore"], *bank["bulk"]])):
                self.assertLessEqual({str(n) for n in costs}, set(re.findall(r"\d+", label[unit])), unit)

    def test_words_that_matter_are_colored(self):
        """나온 글의 절반 넘게는 색으로 띄운다. 글은 기본색으로 돌아오거나 끝까지 한 색이다."""
        for d in (design(), design(SNOW), optional()):
            said = set(re.findall(r'Display Text Message\(Always Display, "([^"]*)"\)', recipe.Script(d).build()))
            lit = [t for t in said if re.search(r"\\x0[367]", t)]
            self.assertGreater(len(lit), .7 * len(said))
            for t in said:
                self.assertLessEqual(len(set(re.findall(r"\\x0([3467])", t))), 4, t)

    def test_boss_calls_for_help(self):
        """사람이 곁에 있을 때만 부하를 부르고, 다 안 잡으면 cap 에서 멈춘다. 보스가 죽으면 그친다."""
        w = World(design(), 1)
        call, at = w.d.boss["call"], w.d.regions[-1]["target"]["at"]
        mobs = lambda: len(w.find(SYS, w.d.foes[call["mob"]]["unit"], "duel"))
        w.run(3 * call["every"])
        self.assertEqual(mobs(), 0)
        hero = w.add(P1, "소총수")
        hero.x, hero.y = at
        w.run(call["every"] + 2)
        self.assertEqual(mobs(), call["count"][0])
        self.assertEqual(sum("불렀습니다" in line for line in w.said[P1]), 1)
        w.run(4 * call["every"])
        self.assertEqual(mobs(), call["cap"][0])
        for t in w.find(SYS, w.d.foes[call["mob"]]["unit"], "duel"):
            w.things.remove(t)
        w.kill(w.find(SYS, w.d.body(1)["unit"])[0], P1)
        w.run(2 * call["every"])
        self.assertEqual(mobs(), 0)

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


def optional(change=None, only=None, path=OPTIONS, **kw):
    """사막 예시에 선택 항목을 켠 설계. change 는 {"skill.price": 값} 꼴이고 값이 None 이면 그 칸을 뺀다."""
    extra = recipe.load(path)
    opts = extra["design"]["options"]
    for where, value in (change or {}).items():
        spot, *keys = opts, *where.split(".")
        for key in keys[:-1]:
            spot = spot[int(key) if isinstance(spot, list) else key]
        last = int(keys[-1]) if isinstance(spot, list) else keys[-1]
        if value is None:
            del spot[last]
        else:
            spot[last] = value
    if only:
        extra["design"]["options"] = {only: opts[only]}
    return design(extras=[extra], **kw)


class Options(unittest.TestCase):
    """선택 항목: 직접 쓰는 스킬."""

    # 선택 항목을 넣기 전의 코드로 뽑은 값. 뼈대의 트리거나 수치를 일부러 바꿨을 때만 새로 적는다.
    BEFORE = {DESERT: "704ad4af5b4711209a5a7233ba3c567396fa130d", SNOW: "9147f70bbc492556dde48622b4d875e703671ea1"}

    @staticmethod
    def print_of(d):
        whole = [recipe.Script(d).build(), list(d.locations().items()), recipe.numbers(d), recipe.briefing(d), d.spare, d.shop_buildings()]
        return hashlib.sha1(json.dumps(whole, ensure_ascii=False).encode()).hexdigest()

    def test_off_is_the_same_as_before(self):
        for path, want in self.BEFORE.items():
            self.assertEqual(self.print_of(design(path)), want)
            self.assertEqual(self.print_of(design(path, {"options": {}})), want)

    def test_skill_opens_no_tech(self):
        self.assertEqual(optional().techs(), design().techs())

    def press(self, w, me=P1, seconds=1):
        """스킬 버튼을 누른 것: 값을 내고 유닛이 나온다."""
        s = w.d.skill
        w.ore[me] -= s["price"]
        w.things.append(Thing(s["unit"], me, 105, 23))
        w.run(seconds)
        self.assertFalse(w.find(me, s["unit"]))
        self.assertEqual(w.own(me, "cast"), 0)

    def crowd(self, w, at, **mobs):
        for role, n in mobs.items():
            w.things += [Thing(w.d.foes[role]["unit"], SYS, at[0] + i % 3 - 1, at[1]) for i in range(n)]
        return lambda role: len([t for t in w.find(SYS, w.d.foes[role]["unit"]) if abs(t.x - at[0]) < 4])

    def test_skill_kills_only_what_it_lists(self):
        d = design(change={"boss.call.every": 120}, extras=[recipe.load(OPTIONS)])       # 보스가 부르는 부하가 안 섞이게
        s = d.skill
        w = World(d, 2)
        w.run(6)
        hero = w.add(P1, "번개 거인", "zone6")
        hero.x, hero.y = 12, 47                         # 보스 바로 옆
        w.run(1)
        self.assertEqual(sum("벼락" in line for line in w.said[P1]), 1)       # 처음 얻을 때 한 번 알려 준다
        left = self.crowd(w, (12, 47), bandit=11, rhino=5, tower=2, cobra=3)
        w.ore[P1], gold = 1000, w.score[P1, "Kills and razings"]
        self.press(w)
        self.assertEqual((left("bandit"), left("rhino")), (3, 3))
        self.assertEqual((left("tower"), left("cobra"), len(w.find(SYS, d.body(2)["unit"]))), (2, 3, 1))      # 건물, 목록에 없는 적, 보스는 그대로
        self.assertEqual((w.ore[P1], w.score[P1, "Kills and razings"]), (1000 - s["price"], gold))
        self.assertFalse(w.find(P1, s["casts"][0]["effect"]["unit"]))
        self.assertIn(hero, w.things)
        self.press(w)                                   # 바로 또 누르면 돈만 돌아온다
        self.assertEqual((left("bandit"), w.ore[P1]), (3, 1000 - s["price"]))
        self.assertIn("아직", w.said[P1][-1])
        w.run(s["cooldown"] - 4)
        self.assertNotIn("다시 쓸 수", w.said[P1][-1])
        w.run(4)
        self.assertIn("다시 쓸 수", w.said[P1][-1])
        self.press(w)
        self.assertEqual((left("bandit"), left("rhino"), w.ore[P1]), (0, 1, 1000 - 2 * s["price"]))
        self.assertFalse(w.ended)

    def test_skill_gives_money_back(self):
        """캐릭터가 없거나 둘레에 적이 없으면 까닭을 알리고 돈을 돌려준다. 남의 캐릭터로는 못 쓴다."""
        w = World(optional(), 2)
        w.run(3)                                        # 사람 수에 맞춰 적을 덜어 낸 뒤
        w.ore[P1] = 500
        left = self.crowd(w, (70, 45), dog=4)
        other = w.add(P2, "불사신")
        other.x, other.y = 70, 45
        w.add(P1, "소총수")
        self.press(w)
        self.assertEqual((w.ore[P1], left("dog"), w.own(P1, "cool")), (500, 4, 0))
        self.assertIn("불사신", w.said[P1][-1])
        mine = w.add(P1, "불사신")
        self.press(w)
        self.assertEqual((w.ore[P1], left("dog"), w.own(P1, "cool")), (500, 4, 0))
        self.assertTrue(any("둘레에 잡을 적" in line for line in w.said[P1]))
        mine.x, mine.y = 70, 45
        self.press(w)
        self.assertEqual((w.ore[P1], left("dog")), (500 - w.d.skill["price"], 0))
        self.assertEqual(w.own(P2, "cool"), 0)          # 재사용 시간은 사람마다 따로다

    def test_first_skill_that_can_hit(self):
        """스킬 캐릭터가 둘이면 목록 차례대로 보고, 둘레에 적이 있는 쪽이 쓴다."""
        w = World(optional(), 1)
        w.run(1)
        w.ore[P1] = 500
        w.add(P1, "번개 거인")
        far = w.add(P1, "불사신")
        far.x, far.y = 70, 45
        left = self.crowd(w, (70, 45), snake=10)
        self.press(w)
        self.assertEqual(left("snake"), 10 - w.d.skill["casts"][1]["kills"]["snake"])

    def test_broken_options_are_refused(self):
        for change, why in (
                ({"skill.building": "Terran Barracks"}, "짝 중에서"), ({"skill.unit": "Protoss Reaver"}, "짝 중에서"), ({"skill.price": 0}, "1~65535"),
                ({"skill.cooldown": 3}, "10~600"), ({"skill.casts": []}, "1~4개"), ({"skill.casts.0.character": "없는 사람"}, "명단에 없는"),
                ({"skill.casts.0.character": "대포차"}, "시즈 모드"), ({"skill.casts.0.reach": 40}, "4~16"), ({"skill.casts.0.kills": {"chief": 1}}, "보스"),
                ({"skill.casts.0.kills": {"hive": 1}}, "건물"), ({"skill.casts.0.kills": {"용": 1}}, "없는 역할"), ({"skill.casts.0.kills": {"dog": 99}}, "1~30"),
                ({"skill.casts.0.effect.unit": "Terran Medic"}, "나는 유닛"), ({"skill.casts.0.effect.unit": "Terran Wraith"}, "같은 유닛"),
                ({"skill.casts.0.effect.count": 50}, "1~12"), ({"skill.casts.1.character": "번개 거인"}, "하나입니다"), ({"skill.casts.0.say": " "}, "빈 글"),
                ({"skill.texts.none": ""}, "빈 글"), ({"skill.texts.bye": "x"}, "모르는 글"), ({"skill.wait": 3}, "모르는 항목"), ({"skill.price": None}, "빠진 항목"),
                ({"revive": {}}, "모르는 항목"), ({"skill": 3}, "꼴로"), ({"sell": {}}, "모르는 항목")):
            with self.subTest(change), self.assertRaises(recipe.RecipeError) as e:
                optional(change)
            self.assertIn(why, str(e.exception))
        with self.assertRaises(recipe.RecipeError) as e:       # 틀린 칸은 한꺼번에 알린다
            optional({"skill.price": 0, "skill.cooldown": 3, "skill.casts.0.reach": 40})
        self.assertGreaterEqual(str(e.exception).count("\n"), 2)
        with self.assertRaises(recipe.RecipeError):
            recipe.Script(optional({"skill.texts.cool": "{seconds}"})).build()

    def test_map_with_options(self):
        """켠 맵이 만들어지고, 버튼은 하나만 열리고, 글이 모두 설계에서 온다."""
        with tempfile.TemporaryDirectory() as tmp:
            d, out = optional(players=3), os.path.join(tmp, "x.scx")
            with contextlib.redirect_stdout(io.StringIO()):
                recipe.build(out, d, games=0)
            cli = scmap.Cli(out)
            self.assertTrue(cli.roundtrip())
            s = recipe.sections(cli)
            shuttle = d.ids["Protoss Shuttle"]
            self.assertEqual([i for i, v in enumerate(s[b"PUNI"][:228 * 13]) if v], [228 * q + shuttle for q in range(3)])
            units = cli.units()
            count = lambda name: sum(u["type"] == d.ids[name] for u in units)
            self.assertEqual(count("Protoss Robotics Facility"), 3)
            self.assertEqual(count("Protoss Pylon"), 3 * recipe.PYLONS + 2)       # 기지 경비 곁의 둘
            text = cli.trigger_text()
            waits = lambda d: recipe.Script(d).build().count("Wait(")
            self.assertEqual(waits(d), waits(design(players=3)))        # 하이퍼 트리거 말고는 기다리지 않는다
            self.assertIn("벼락", text)

    def test_snow_can_turn_it_on_too(self):
        """다른 명단, 다른 땅에서도 코드를 고치지 않고 켜진다."""
        say = {k: "x" for k in recipe.SKILL_TEXTS}
        opts = {"skill": {"building": "Protoss Nexus", "building_name": "x", "unit": "Protoss Probe", "unit_name": "x", "price": 90, "cooldown": 40, "texts": say,
                          "casts": [{"character": "빛 덩어리", "name": "x", "reach": 8, "kills": {"burner": 9, "robot": 5}, "say": "x",
                                     "effect": {"unit": "Zerg Queen", "count": 4}}]}}
        d = design(SNOW, {"options": opts, "base.shop_size": [10, 9], "base.shops": [[47, 41], [57, 41]], "players": 2})
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            recipe.build(os.path.join(tmp, "x.scx"), d, games=0)
            self.assertIn("Protoss Nexus", [u["type_name"] for u in scmap.Cli(os.path.join(tmp, "x.scx")).units()])

    def test_quality_gates(self):
        """안 써도 이기고, 그것만으로는 못 이기고, 쓸 때가 있는지를 잰다. 못 쓸 만큼 비싸거나 너무 세면 걸린다."""
        far = {r["id"]: 34 + 14 * i for i, r in enumerate(design().regions)}
        def gate(change):
            d, bad = optional(change), []
            balance.extra(d, lambda people, who, luck="normal", n=8: balance.trial(d, far, people, 8, who, luck), [1], bad)
            return "\n".join(bad)
        self.assertIn("쓸 만한 때", gate({"skill.price": 60000}))

    @staticmethod
    def roles(change=None, **kw):
        """사막 예시에 eud_roles 를 켠 설계. change 는 {캐릭터: {칸: 값}} 이고 값이 None 이면 그 칸을 뺀다."""
        extra = recipe.load(ROLES)
        for r in extra["design"]["options"]["eud_roles"]["roles"]:
            r.update((change or {}).get(r["character"], {}))
            for key in [k for k, v in r.items() if v is None]:
                del r[key]
        return design(extras=[extra], **kw)

    def test_eud_is_off_unless_asked(self):
        for d in (design(), design(SNOW), optional(), self.roles().without_eud()):
            self.assertEqual(d.eud, [])
            self.assertNotIn("Memory", recipe.Script(d).build())
        self.assertEqual(self.print_of(self.roles().without_eud()), self.BEFORE[DESERT])

    def test_eud_changes_only_its_own_bytes(self):
        d, plain = self.roles(), design()
        lines = re.findall(r"Set Memory Masked\((\d+), Set To, (\d+), 0x([0-9A-F]+)\)", recipe.Script(d).build())
        self.assertEqual(len(lines), len(d.eud))
        memory = collections.defaultdict(lambda: 0xAA)                  # 게임 메모리 대신 바이트마다 0xAA 를 채워 둔다
        for epd, value, mask in lines:
            at, value, mask = 0x58A364 + 4 * int(epd), int(value), int(mask, 16)
            self.assertEqual(value & ~mask, 0)
            for i in range(4):
                if mask >> 8 * i & 255:
                    memory[at + i] = value >> 8 * i & 255
        want = {}
        for name, n, value in d.eud:
            base, size = recipe.EUD_AT[name]
            want.update({base + n * size + i: value >> 8 * i & 255 for i in range(size)})
        self.assertEqual(dict(memory), want)
        got = {(name, n): v for name, n, v in d.eud}
        ghost, ship, stats = d.ids["Terran Ghost"], d.ids["Terran Battlecruiser"], d.stats
        self.assertEqual(got["cooldown", stats[ghost]["ground_weapon"]], round(stats[ghost]["ground_cooldown"] * 1.5))
        self.assertEqual(got["maxRange", stats[ghost]["ground_weapon"]], stats[ghost]["ground_range"] + 64)
        self.assertEqual(got["seekRange", ghost], 9)                    # 사거리만 늘리면 예전 거리에서야 때리기 시작한다
        self.assertNotIn(("seekRange", d.ids["Terran Marine"]), got)     # 줄일 때는 그대로 둔다
        self.assertEqual(got["topSpeed", stats[ship]["flingy"]], round(stats[ship]["speed"] * .75))
        now, was = ({k["name"]: k for k in x.kinds} for x in (d, plain))
        self.assertGreater(now["저격수"]["guns"]["ground"]["damage"], was["저격수"]["guns"]["ground"]["damage"])
        self.assertLess(now["소총수"]["guns"]["ground"]["damage"], was["소총수"]["guns"]["ground"]["damage"])
        self.assertEqual({n: k["hp"] for n, k in now.items() if n not in d.roles}, {n: k["hp"] for n, k in was.items() if n not in d.roles})

    def test_broken_roles_are_refused(self):
        for change, why in (
                ({"소총수": {"interval": 20}}, "50~250"), ({"저격수": {"range": 9}}, "-4~5"), ({"저격수": {"range": 3}}, "시야"), ({"소총수": {"character": "용"}}, "명단에 없"),
                ({"소총수": {"character": "대포차", "range": None}}, "시즈 모드"), ({"소총수": {"character": "칼잡이"}}, "붙어서"), ({"소총수": {"speed": 130}}, "걸음이"),
                ({"소총수": {"range": 1, "interval": None}}, "좋아지기만"), ({"소총수": {"power": None}}, "나빠지기만"), ({"번개 거인": {"interval": None, "speed": None, "power": 1.2}}, "달라지는 것이"),
                ({"소총수": {"note": " "}}, "꼭 적고"), ({"소총수": {"color": 3}}, "만 적습니다")):
            with self.subTest(change), self.assertRaises(recipe.RecipeError) as e:
                self.roles(change)
            self.assertIn(why, str(e.exception))
        extra = recipe.load(ROLES)
        spec = extra["design"]["options"]["eud_roles"]
        for broken, why in ((spec | {"notice": "재미있는 맵"}, "EUD 를 쓴다고"), (spec | {"roles": spec["roles"][:1]}, "둘은"), ({"roles": []}, "꼴입니다")):
            with self.subTest(why), self.assertRaises(recipe.RecipeError) as e:
                design(extras=[{"design": {"options": {"eud_roles": broken}}}])
            self.assertIn(why, str(e.exception))
        with self.assertRaises(recipe.RecipeError) as e:       # 적과 속도 칸을 나눠 쓰면 적까지 빨라진다
            self.roles(change=None, units={"wasp": "Jim Raynor (Vulture)"})
        self.assertIn("나눠 써서", str(e.exception))

    def test_map_with_eud(self):
        """켠 맵에는 적은 자리만 있고 설명에 EUD 라고 나온다. 끈 맵에는 한 줄도 없다."""
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            on, off, d = os.path.join(tmp, "on.scx"), os.path.join(tmp, "off.scx"), self.roles(players=2)
            recipe.build(on, d, games=0)
            recipe.build(off, design(players=2), games=0)
            self.assertEqual(recipe.eud_list(on).count("SetMemory"), len(d.eud))
            self.assertNotIn("SetMemory", recipe.eud_list(off))
            info = subprocess.run([scmap.find_cli(), "info", on], capture_output=True, stdin=subprocess.DEVNULL).stdout.decode()
            self.assertIn("EUD 를 쓰는 맵", info)
            self.assertTrue(scmap.Cli(on).roundtrip())

    def test_notes_cover_options(self):
        with open(os.path.join(HERE, "NOTES.md"), encoding="utf-8") as f:
            part = f.read().split("## 선택 항목")[1].split("\n## ")[0]
        need = set().union(*recipe.OPTION_FIELDS.values(), recipe.SKILL_TEXTS, recipe.ROLE_FIELDS, recipe.EUD_AT)
        self.assertEqual(sorted(need - set(re.findall(r"\w+", part))), [])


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
        self.refuse({"enemies.snake.damage": 120, "regions.0.bonus.gold": 1000}, "막힙니다")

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

    def test_boss_dies_too_fast(self):
        """boss 를 안 적어 체력이 하나뿐이거나, 적었어도 너무 약하거나 너무 질기면 거절한다."""
        plan = recipe.load(DESERT)
        far = {r["id"]: 34 + 14 * i for i, r in enumerate(plan["regions"])}
        def told(change=None, drop=False):
            p = recipe.copy.deepcopy(plan)
            if drop:
                del p["boss"]
                p["enemies"]["chief"]["hp"] = 83000
            for role, hp in (change or {}).items():
                (p["enemies"]["chief"] if role == "chief" else p["boss"]["fewer"][role])["hp"] = hp
            return "\n".join(balance.verdict(recipe.Design(p, stats=STATS, players=2), far, 6)[1])
        self.assertIn("boss 를 적어", told(drop=True))
        self.assertIn("1인이 마지막 보스를", told({0: 20000}))
        self.assertIn("2인이 마지막 보스와", told({1: 600000}))

    def test_first_character_kills_quickly(self):
        """막 뽑은 별 1 이 졸개 하나를 오래 때리면 거절한다. 두 예시는 10초 안이다."""
        far = {r["id"]: 60 for r in recipe.load(DESERT)["regions"]}
        self.assertLess(balance.first_kill(design(), far), 10)
        self.assertGreater(balance.first_kill(design(change={"enemies.puppy.hp": 780}), far), 10)
        self.assertLess(balance.first_kill(design(SNOW), {r["id"]: 60 for r in recipe.load(SNOW)["regions"]}), 10)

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
        def misread(s):                                 # 11번을 110번으로 읽던 CLI 가 있었다
            t = s[b"TRIG"]
            at = next(p for t0 in range(0, len(t), 2400) for p in range(t0, t0 + 320, 20) if t[p + 15] == 11 and t[p + 16] == 10)
            t[at + 16] = 109
        self.assertIn("[110]", broken(misread))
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
