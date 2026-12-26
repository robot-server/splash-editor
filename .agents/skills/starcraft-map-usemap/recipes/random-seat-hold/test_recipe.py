"""레시피 검사: python3 test_recipe.py [Draw] [Flow] [Hosts] [Refused] [Change] [Built] [Fights]

SPLASH_CLI 와 SC_INSTALL 이 있어야 한다. 갈래끼리는 서로 기대지 않아 따로(동시에) 돌려도 된다.
Draw·Flow·Hosts 는 만들어진 트리거를 이 파일의 작은 해석기로 돌린다. 싸움은 정한 비율로 잡는 것으로 치므로 진행과 승패만 본다.
싸움의 난이도는 Fights 가 balance.py 로 본다. Fights 는 1분쯤 걸린다.
"""
import collections
import glob
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import unittest

import plan as P
import recipe
import balance
import ground
import scmap

STATS = recipe.unit_table()
STEP = 1 / recipe.CYCLES                 # 트리거가 한 바퀴 도는 초
FOE = 8
EXAMPLES = sorted(glob.glob(os.path.join(recipe.HERE, "examples", "*", "design.json")))
FIRST = EXAMPLES[0]


class Folder(unittest.TestCase):
    """설계를 고쳐 임시 폴더에 두고 읽는다."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def path(self, change=None, source=FIRST):
        folder = tempfile.mkdtemp(dir=self.dir.name)
        shutil.copy(os.path.join(os.path.dirname(source), "terrain.py"), folder)
        data = P.load(source)
        if change:
            change(data)
        out = os.path.join(folder, "design.json")
        with open(out, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        return out

    def design(self, change=None, source=FIRST, **more):
        d = P.Design(self.path(change, source), STATS, **more)
        d.faults.rows = [r for r in d.faults.rows if r[0] != "예시와 같음"]        # 예시를 고쳐 쓰는 것은 검사에서만
        return d


def parse(text):
    out = []
    for block in text.split(scmap.TRIGGER_SEP):
        owners = [int(n) for n in re.findall(r"Player (\d+)", block[:block.index("{")])]
        head, body = block.split("Actions:")
        rows = [[(name, [a.strip().strip('"') for a in re.findall(r'"[^"]*"|[^,]+', args)])
                 for name, args in re.findall(r"^\t([A-Z][^(\n]*)\((.*)\);$", part, re.M)] for part in (head, body)]
        keep = any(n == "Preserve Trigger" for n, _a in rows[1])
        out.append((owners, rows[0], [r for r in rows[1] if r[0] != "Preserve Trigger"], keep, set()))
    return out


class Game:
    """kill 은 길에서 잡는 비율, choose(게임, 사람) 은 밟을 비콘 번호(없으면 안 고름), mode 는 방장이 밟을 난이도, go 면 다 고른 뒤 시작을 밟는다."""

    def __init__(self, design, people, kill=1.0, seed=1, choose=None, leave=None, mode="normal", go=True):
        self.d, self.people, self.kill, self.rng = design, set(people), kill, random.Random(seed)
        self.choose, self.leave, self.mode, self.go = choose or (lambda g, p: 1), leave or {}, mode, go
        maker = recipe.Maker(design)
        rows = [r for r in parse(maker.triggers()) if not any(n == "Wait" for n, _a in r[2])]
        self.rows = {p: [r for r in rows if p in r[0]] for p in range(1, 9)}
        self.deaths, self.switch = collections.Counter(), set()
        self.said, self.result, self.spawned, self.history = [], {}, collections.Counter(), []
        self.time, self.clock, self.next, self.life, self.phase = 0.0, 0, {}, 100, 0
        boxes = design.locations()
        inside = lambda x, y: next((n for n, b in sorted(boxes.items(), key=lambda b: b[0][:4] != "wall") if not n.startswith(("seat", "room")) and b[0] * 32 <= x <= b[2] * 32 and b[1] * 32 <= y <= b[3] * 32), "road")
        self.units = [[owner, STATS[str(unit)]["name"], inside(x, y), 0] for unit, x, y, owner in maker.units() if unit != 214]

    def v(self, name, who=8):
        return self.deaths[who, name]

    def who(self, word, me):
        return me if word == "Current Player" else int(word.split()[-1])

    @staticmethod
    def compare(value, how, n):
        n = int(n)
        return value >= n if how == "At least" else value <= n if how == "At most" else value == n

    def at(self, owner, unit, place=None):
        men = lambda name: name not in ("Map Revealer",)
        return [u for u in self.units if u[0] == owner and (unit == "Any unit" or unit == "Men" and men(u[1]) or unit == u[1]) and (place in (None, "Anywhere", u[2]) or str(place).startswith("room") and u[2].startswith((f"hall{place[4:]}", f"pick{place[4:]}_")))]

    def captains(self, p):
        """방장 유닛. 고르는 유닛과 종류가 같아 자리로 가른다."""
        return [u for u in self.at(p, self.d.name("picker")) if u[2] in ("host", "easy", "normal", "hard", "go")]

    def pickers(self, p):
        return [u for u in self.at(p, self.d.name("picker")) if u not in self.captains(p)]

    def holds(self, me, name, a):
        if name == "Deaths":
            return self.compare(self.deaths[self.who(a[0], me), a[1]], a[2], a[3])
        if name == "Always":
            return True
        if name == "Bring":
            return self.compare(len(self.at(self.who(a[0], me), a[1], a[2])), a[3], a[4])
        if name == "Command":
            return self.compare(len(self.at(self.who(a[0], me), a[1])), a[2], a[3])
        if name == "Switch":
            return (a[0] in self.switch) == (a[1] == "set")
        if name == "Countdown Timer":
            return self.compare(int(self.clock), *a)
        if name == "Elapsed Time":
            return self.compare(int(self.time / .672), *a)
        raise AssertionError(f"모르는 조건 {name}")

    def act(self, me, name, a):
        if name == "Set Deaths":
            key, n = (self.who(a[0], me), a[1]), int(a[3])
            self.deaths[key] = n if a[2] == "Set To" else max(0, self.deaths[key] + (n if a[2] == "Add" else -n))
        elif name in ("Create Unit", "Create Unit with Properties"):
            owner = self.who(a[0], me)
            self.units += [[owner, a[1], a[3], 0] for _ in range(int(a[2]))]
            if owner == FOE:
                self.spawned[self.v(recipe.STAGE), a[1]] += int(a[2])
        elif name == "Remove Unit":
            gone = [id(u) for u in self.at(self.who(a[0], me), a[1])]
            self.units = [u for u in self.units if id(u) not in gone]
        elif name in ("Remove Unit At Location", "Kill Unit At Location"):
            gone = [id(u) for u in self.at(self.who(a[0], me), a[1], a[3])]
            self.units = [u for u in self.units if id(u) not in gone]
        elif name == "Move Unit":
            for u in self.at(self.who(a[0], me), a[1], a[3]):
                u[2] = a[4]
        elif name == "Order":
            for u in self.at(self.who(a[0], me), a[1], a[2]):
                if u[2] == "gate":
                    u[2], u[3] = "road", self.time + 3
        elif name == "Set Switch":
            (self.switch.add if a[1] == "set" or a[1] == "randomize" and self.rng.random() < .5 else self.switch.discard)(a[0])
        elif name == "Set Countdown Timer":
            self.clock = int(a[1])
        elif name == "Modify Unit Hit Points":
            self.life = int(a[2])
        elif name in ("Victory", "Defeat"):
            self.result[me] = name
        elif name == "Display Text Message":
            self.said.append((me, a[1], self.time))
        elif name not in ("Set Alliance Status", "Run AI Script", "Center View", "Set Mission Objectives",
                          "Leaderboard Computer Players", "Leader Board Kills", "Minimap Ping"):
            raise AssertionError(f"모르는 액션 {name}")

    def play(self):
        """사람이 비콘을 밟고, 적이 걷고 맞는다."""
        stage = max(1, self.v(recipe.STAGE))
        phase = self.v(recipe.PHASE)
        for p in self.people:
            if phase == recipe.PREP and self.v(recipe.SAW, p) and self.v(recipe.QUOTA, p) and not self.v(recipe.PICK, p) and self.next.get(p, 0) <= self.time:
                want = self.choose(self, p)
                for u in self.pickers(p):
                    if want:
                        u[2] = f"pick{self.d.stages[stage - 1]['hall']}_{want}"
                self.next[p] = self.time + 1
            for u in self.captains(p):
                if phase == recipe.LOBBY and self.mode and self.time > 3:
                    u[2] = self.mode
                elif phase == recipe.PREP and self.go and not self.v(recipe.BUSY) and self.next.get(p, 0) + 2 < self.time:
                    u[2] = "go"
        for u in self.units[:]:
            if u[0] == FOE and u[2] == "road" and u[3] and u[3] <= self.time:
                if self.rng.random() < self.kill:
                    self.units.remove(u)
                else:
                    u[2] = "core"
        if len(self.at(FOE, "Any unit", "core")) > 30:
            self.units = [u for u in self.units if not (u[0] == 7 and u[1] == self.d.name("core"))]

    def run(self, limit=1500):
        while self.time < limit and not self.people <= set(self.result):
            for p, when in self.leave.items():
                if self.time >= when:
                    self.people.discard(p)
            for me in sorted(self.people) + [7, 8]:
                for _owners, when, do, keep, done in self.rows[me]:
                    if me in done or me in self.result or not all(self.holds(me, *c) for c in when):
                        continue
                    if not keep:
                        done.add(me)
                    for call in do:
                        self.act(me, *call)
            now = self.v(recipe.PHASE)
            if now == recipe.FIGHT and self.phase != now:
                self.history.append([self.v(recipe.OWNER, k) for k in range(1, self.d.n + 1)])
                self.troops = {k: sorted(u[1] for u in self.units if u[2] == f"seat{k}" and u[1] != "Map Revealer") for k in range(1, self.d.n + 1)}
            self.phase = now
            self.play()
            self.time += STEP
            self.clock = max(0, self.clock - STEP / .672)
        return self


class Triggers(Folder):
    def short(self, n=2, **more):
        """앞의 n-1 단계와 마지막 단계만 남긴다. 해석기를 빨리 돌리기 위해서다."""
        d = self.design(**more)
        d.stages[n - 1:-1] = []
        d.rules.update(lobby=10, prep_first=20, prep=15, rest=3)
        return d


class Draw(Triggers):
    def test_every_party(self):
        """누가 앉든 자리가 모두 한 번씩 차고, 몫은 고르게 나뉜다."""
        d = self.short()
        for bits in range(1, 2 ** d.n):
            people = [p for p in range(1, d.n + 1) if bits >> p - 1 & 1]
            with self.subTest(people=people):
                g = Game(d, people, seed=bits).run()
                self.assertEqual(g.result, {p: "Victory" for p in people})
                self.assertEqual(len(g.history), 2)
                for row in g.history:
                    count = collections.Counter(row)
                    self.assertEqual(set(count), set(people))
                    self.assertLessEqual(max(count.values()) - min(count.values()), 1)

    def test_fair(self):
        """처음 뽑는 자리가 고르게 나온다."""
        d, seen = self.short(), collections.Counter()
        for seed in range(80):
            g = Game(d, [2], seed=seed)
            g.run(limit=0)
            while not any(g.v(recipe.OWNER, k) for k in range(1, d.n + 1)):
                g.run(limit=g.time + .2)
            seen[next(k for k in range(1, d.n + 1) if g.v(recipe.OWNER, k))] += 1
        self.assertEqual(set(seen), set(range(1, d.n + 1)))
        self.assertLess(max(seen.values()), 80 / d.n * 1.9)

    def test_changes(self):
        """같은 사람의 자리가 단계마다 달라진다."""
        d = self.short(5)
        g = Game(d, range(1, d.n + 1), seed=4).run()
        self.assertGreater(len({tuple(r) for r in g.history}), 2)


class Flow(Triggers):
    def test_full_game(self):
        """모든 단계를 끝까지 가고, 적은 설계에 적은 만큼 정확히 나온다."""
        for path in EXAMPLES:
            d = P.Design(path, STATS)
            g = Game(d, [1, 3]).run()
            self.assertEqual(g.result, {1: "Victory", 3: "Victory"})
            for i, st in enumerate(d.stages, 1):
                for key, n in d.foes(st).items():
                    self.assertEqual(g.spawned[i, d.name(key)], n)

    def test_undefended_loses(self):
        g = Game(self.short(), [1, 2], kill=0).run()
        self.assertEqual(g.result, {1: "Defeat", 2: "Defeat"})
        self.assertEqual(len(g.history), 1)

    def test_player_leaves(self):
        """고르기 전에 나가도, 싸우다 나가도 남은 사람이 몫을 이어받아 끝까지 간다."""
        for when in (13.5, 25):
            d = self.short(3)
            g = Game(d, [1, 3], leave={3: when}, choose=lambda g, p: 1 if p == 1 else None).run()
            self.assertEqual(g.result, {1: "Victory"})
            self.assertEqual(g.history[-1], [1] * d.n)

    def test_host_leaves(self):
        """방장이 나가면 다음 사람이 방장이 된다."""
        g = Game(self.short(3), [1, 2], leave={1: 18}).run()
        self.assertEqual(g.result, {2: "Victory"})
        self.assertEqual(g.v(recipe.HOST), 2)

    def test_one_picker_each(self):
        """고르는 유닛은 단계마다 하나만 있고, 종류가 같은 방장 유닛은 거두지 않는다."""
        for path in EXAMPLES:
            d = P.Design(path, STATS)
            g, seen = Game(d, [1, 2]), set()
            while not g.result:
                g.run(limit=g.time + .5)
                seen.add((len(g.captains(1)), len(g.captains(2))))
                self.assertLessEqual(max(len(g.pickers(p)) for p in (1, 2)), 1)
            self.assertLessEqual(seen, {(0, 0), (1, 0)})

    def test_nobody_chooses(self):
        """아무것도 고르지 않아도 싸움이 시작될 때 첫 세트가 자리마다 나가고, 같은 안내가 쏟아지지 않는다."""
        d = self.short()
        g = Game(d, [4], choose=lambda g, p: None, mode=None, go=False)
        for stage in (1, 2):
            while len(g.history) < stage:
                g.run(limit=g.time + .5)
            g.run(limit=g.time + 8)
            want = sorted(d.name(k) for k, n in d.group(d.halls[d.stages[stage - 1]["hall"] - 1]["sets"][0]).items() for _ in range(n))
            for k in range(1, d.n + 1):
                self.assertEqual(sorted(u[1] for u in g.units if u[2] == f"seat{k}"), want)
        self.assertEqual(g.run().result, {4: "Victory"})
        times = collections.defaultdict(list)
        for _p, text, when in g.said:
            times[text].append(when)
        for text, whens in times.items():
            self.assertLessEqual(len(whens), 3 * d.n, text)

    def test_troops(self):
        """고른 세트가 그대로 뽑힌 자리에 서고, 단계가 끝나면 모두 거둔다. 시야를 밝히는 유닛은 그대로 있다."""
        d = self.short()
        for pick, sid in enumerate(d.halls[0]["sets"], 1):
            g = Game(d, [1], choose=lambda g, p: pick if g.v(recipe.STAGE) == 1 else None)
            eyes = len(g.at(1, "Map Revealer"))
            while len(g.history) < 1:
                g.run(limit=g.time + .5)
            good = [sorted(d.name(k) for k, n in d.group(s).items() for _ in range(n)) for s in d.outcomes(sid)]
            for k in range(1, d.n + 1):
                self.assertIn(g.troops[k], good)
            while g.v(recipe.STAGE) < 2:
                g.run(limit=g.time + .1)
            g.run(limit=g.time + .2)
            self.assertFalse([u for u in g.units if u[0] == 1 and u[2].startswith("seat")])
            self.assertEqual(len(g.at(1, "Map Revealer")), eyes)

    def test_pushed_back(self):
        """자리 앞뒤로 나간 유닛은 제 자리로 돌아온다."""
        d = self.short()
        g = Game(d, [1])
        while len(g.history) < 1:
            g.run(limit=g.time + .5)
        for k in range(1, d.n + 1):
            for side in ("front", "back"):
                u = next(u for u in g.units if u[0] == 1 and u[2] == f"seat{k}")
                u[2] = f"{side}{k}"
                g.run(limit=g.time + .2)
                self.assertEqual(u[2], f"seat{k}")


class Hosts(Triggers):
    def test_modes(self):
        """난이도마다 바리케이드와 라이프가 다르다. 안 고르면 보통이다."""
        d = self.short()
        walls = {k: sum(len(w["at"]) for w in d.place["walls"] if w["keep"] == k) for k in ("easy", "normal")}
        want = {"easy": (sum(walls.values()), 100), "normal": (walls["normal"], d.rules["normal_life"]), "hard": (0, d.rules["hard_life"]), None: (walls["normal"], d.rules["normal_life"])}
        for mode, (left, life) in want.items():
            g = Game(d, [2, 3], mode=mode)
            g.run(limit=14)
            self.assertEqual((len(g.at(7, d.name("wall"))), g.life), (left, life), mode)

    def test_too_early(self):
        """안 고른 사람이 있으면 시작 비콘이 듣지 않는다."""
        d = self.short()
        g = Game(d, [1, 2], choose=lambda g, p: 1 if p == 1 else None, go=False)
        while g.v(recipe.PHASE) != recipe.PREP or g.time < 9:
            g.run(limit=g.time + .5)
        for u in g.captains(1):
            u[2] = "go"
        g.run(limit=g.time + .3)
        self.assertEqual(g.v(recipe.PHASE), recipe.PREP)
        self.assertTrue([t for p, t, _w in g.said if p == 1 and t == d.line("not_ready")])


class Refused(Folder):
    """망친 설계는 까닭과 고칠 칸을 알리고 거절한다."""

    def refuse(self, change, *words):
        with self.assertRaises(P.RecipeError) as e:
            d = self.design(change)
            d.faults.stop()
        for word in words:
            self.assertIn(word, str(e.exception))

    def test_format(self):
        self.refuse(lambda d: d["rules"].update(prap=3), "모르는 칸", "rules.prap")
        self.refuse(lambda d: d["theme"].update(helo="안녕"), "모르는 칸", "theme.helo")
        self.refuse(lambda d: d["units"]["ling"].pop("hp"), "빠진 칸", "units.ling.hp")
        self.refuse(lambda d: d["map"].update(size=[100, 96]), "map.size")
        self.refuse(lambda d: d["theme"].update(fight=" "), "theme.fight")

    def test_same_key_twice(self):
        name = self.path()
        with open(name, encoding="utf-8") as f:
            text = f.read()
        with open(name, "w", encoding="utf-8") as f:
            f.write(text.replace('"rules": {', '"rules": {"rest": 9, ', 1))
        with self.assertRaisesRegex(P.RecipeError, "두 번.*rest"):
            P.Design(name, STATS)

    def test_units(self):
        self.refuse(lambda d: d["units"]["marine"].update(id=37), "같은 유닛", "units.")
        self.refuse(lambda d: d["units"]["marine"].update(id=83), "units.marine.id")
        self.refuse(lambda d: d["units"]["marine"].pop("hit"), "units.marine.hit")

    def test_wandering_picker(self):
        """저 혼자 돌아다니는 유닛은 비콘을 밟는 유닛으로 못 쓴다. 대기 명령은 설치본에서 읽는다."""
        self.refuse(lambda d: d["units"]["picker"].update(id=89), "units.picker.id", "돌아다녀")
        for unit, row in P.CATALOG["units"].items():
            if "picker" in row["side"]:
                self.assertEqual(STATS[unit]["ai_human_idle"], STATS["0"]["ai_human_idle"], row["name"])

    def test_core(self):
        self.refuse(lambda d: d["places"]["seats"].reverse(), "places.seats", "닿는 차례")
        self.refuse(lambda d: d["stages"][-1].update(waves=d["stages"][0]["waves"]), "마지막 단계")
        self.refuse(lambda d: d["stages"][0].update(answer=["gun"]), "stages.1.answer")
        self.refuse(lambda d: [s.pop("random") and s.update(units={"marine": 3}) for s in d["sets"].values() if "random" in s], "랜덤 상자")

    def test_theme(self):
        self.refuse(lambda d: d["theme"].update(seat="자리가 정해졌습니다"), "theme.seat")
        self.refuse(lambda d: d["theme"].update(fight="적이(가) 옵니다"), "theme.fight")

    def test_copy(self):
        """예시를 조금만 고쳐 쓰면 거절한다."""
        d = P.Design(self.path(lambda d: d["theme"].update(title="다른 이름")), STATS)
        self.assertIn("예시와 같음", d.faults.text())

    def terrain(self, more, change=None):
        """지형 파일 끝에 붓질을 더해 지형만 검사한다."""
        path = self.path(change)
        with open(os.path.join(os.path.dirname(path), "terrain.py"), "a", encoding="utf-8") as f:
            f.write(more)
        d, faults = P.Design(path, STATS), P.Faults()
        cli, trims = ground.build(d, os.path.join(os.path.dirname(path), "t.scx"), recipe.install())
        ground.check(cli, d, trims, faults)
        return faults.text()

    def test_cut_road(self):
        text = self.terrain("""

_draw = draw


def draw(g):
    _draw(g)
    x, y = g.d.lane_point(60)[0]
    g.paint("Water", g.blob([x, y], 14, 14))
""")
        self.assertIn("[길]", text)
        self.assertIn("places.lane", text)

    def test_flat(self):
        text = self.terrain("""

def draw(g):
    g.paint("Dirt", lambda x, y: 1)
""")
        self.assertIn("[밋밋함]", text)
        self.assertIn("[새는 곳]", text)


class Change(Triggers):
    """유닛을 바꾸고 더 얹는다."""

    def test_every_unit(self):
        """목록에 있는 유닛은 모두 그 쪽에서 쓸 수 있다."""
        base = P.load(FIRST)
        us = next(iter(next(s["units"] for s in base["sets"].values() if "units" in s)))
        foe = max({w[0] for s in base["stages"] for w in s["waves"]}, key=lambda k: -base["units"][k]["hp"])
        used = {u["id"] for u in base["units"].values()}
        for unit, row in P.CATALOG["units"].items():
            for side, key in (("us", us), ("foe", foe), ("picker", "picker"), ("core", "core"), ("wall", "wall")):
                if side in row["side"] and int(unit) not in used:
                    with self.subTest(unit=row["name"], side=side):
                        d = self.design(cast={key: unit})
                        bad = [r for r in d.faults.rows if r[0] == "유닛" and "같은" not in r[2]]
                        self.assertEqual(bad, [])
                        maker = recipe.Maker(d)
                        self.assertIn(d.name(key), maker.triggers())
                        maker.briefing()

    def test_blocked(self):
        for group in P.CATALOG["blocked"]:
            for unit in group["ids"][:3]:
                with self.assertRaisesRegex(P.RecipeError, "쓸 수 없"):
                    self.design(cast={"marine": unit})

    def test_no_eud(self):
        for path in EXAMPLES:
            text = recipe.Maker(P.Design(path, STATS)).triggers()
            self.assertFalse(re.search(r"Memory|EUD|Player 1[3-9]|Player [2-9]\d", text))
            self.assertNotIn(".wav", text)

    def test_particles(self):
        self.assertEqual([P.with_particle(a, b) for a, b in (("마린", "을"), ("히드라", "을"), ("러커", "으로"), ("골리앗", "으로"), ("질럿", "이"))],
                         ["마린을", "히드라를", "러커로", "골리앗으로", "질럿이"])

    def test_more(self):
        """단계와 세트를 더 얹은 예가 끝까지 돌아간다."""
        folder = os.path.join(recipe.HERE, "examples")
        for name in sorted(glob.glob(os.path.join(folder, "more-*.json"))):
            more = P.load(name)
            d = P.Design(FIRST, STATS, add=[name])
            self.assertEqual(d.faults.text(), "", name)
            self.assertEqual(len(d.stages), len(P.load(FIRST)["stages"]) + len(more.get("stages", [])))
            self.assertEqual(Game(d, [1]).run().result, {1: "Victory"})

    def test_notes(self):
        """NOTES.md 의 표가 검사가 쓰는 목록과 같다."""
        with open(os.path.join(recipe.HERE, "NOTES.md"), encoding="utf-8") as f:
            notes = f.read()
        for table in (recipe.format_table(), recipe.unit_list(STATS), recipe.floor_list()):
            for line in table.strip().splitlines():
                if line.startswith("|"):
                    self.assertIn(line, notes)


class Built(Folder):
    """글에 모두 표시를 붙여 맵을 한 장 만들고 다시 읽는다."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        def mark(v):
            return "◆" + v.replace("\n", "\n◆") if isinstance(v, str) else [mark(x) for x in v]

        def change(d):
            d["theme"] = {k: mark(v) for k, v in d["theme"].items()}
            for row in [*d["places"]["seats"], *d["sets"].values(), *d["stages"], *d["units"].values()]:
                for k in ("note", "tip"):
                    if k in row:
                        row[k] = "◆" + row[k][:20]
            for key, u in d["units"].items():
                u["name"] = "◆" + key
            for i, s in enumerate(d["places"]["seats"], 1):
                s["name"] = f"◆{i}"
        d = cls("test_roundtrip").design(change)
        cls.made, cls.scx = d, os.path.join(cls.dir.name, "a.scx")
        recipe.build(d, cls.scx, judge=False)
        chk = os.path.join(cls.dir.name, "a.chk")
        subprocess.run([scmap.find_cli(), "chk", cls.scx, chk], check=True, capture_output=True)
        with open(chk, "rb") as f:
            cls.sections = dict(recipe.read_sections(f.read()))

    def test_roundtrip(self):
        out = subprocess.run([scmap.find_cli(), "roundtrip", self.scx], capture_output=True, text=True, check=True).stdout
        self.assertIn("CHK 바이트 일치 : 예", out)

    def test_all_text_from_theme(self):
        """표시가 없는 한글이 맵에 하나도 없어야 한다."""
        blob = bytes(self.sections["STRx" if "STRx" in self.sections else "STR "])
        for part in blob.split(b"\0"):
            for line in re.split(r"[\r\n]+", part.decode("utf-8", "replace")):
                if re.search("[가-힣]", line):
                    self.assertIn("◆", line)

    def test_tables(self):
        s = self.sections
        self.assertFalse(any(s["PUNI"][:228 * 13]))
        self.assertFalse(any(s["PUPx"][:61 * 26]))
        self.assertEqual((s["UPRP"][2], s["UPRP"][7]), (8, 100))

    def test_same_every_time(self):
        """같은 설계는 늘 같은 걷기 격자가 된다. 그래야 난이도 검사가 흔들리지 않는다."""
        d, seen = P.Design(FIRST, STATS), []
        for n in (1, 2):
            cli, _trims = ground.build(d, os.path.join(self.dir.name, f"s{n}.scx"), recipe.install())
            seen.append(ground.steady_grid(cli, d))
        self.assertEqual(seen[0], seen[1])


class Fights(Folder):
    """망친 난이도를 거절한다."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.d = P.Design(FIRST, STATS)
        cli, _trims = ground.build(cls.d, os.path.join(cls.dir.name, "g.scx"), recipe.install())
        cls.grid = ground.steady_grid(cli, cls.d)

    def judge(self, change):
        d, faults = self.design(change), P.Faults()
        balance.judge(d, self.grid, faults, games=2)
        return faults.text()

    def scale(self, by):
        def change(d):
            for st in d["stages"]:
                st["waves"] = [[k, max(1, min(40, round(n * by))), t] for k, n, t in st["waves"]]
        return change

    def test_too_easy(self):
        self.assertIn("너무 쉬움", self.judge(self.scale(.3)))

    def test_too_hard(self):
        self.assertIn("너무 어려움", self.judge(self.scale(1.7)))

    def test_one_set_wins(self):
        def change(d):
            for s in d["sets"].values():
                if "units" in s:
                    s["units"] = {k: min(20, n * 3) for k, n in s["units"].items()}
        self.assertIn("한 세트로 됨", self.judge(change))


if __name__ == "__main__":
    unittest.main()
