"""레시피 검사: python3 test_recipe.py [Draw] [Flow] [Hosts] [Refused] [Change] [Built] [Fights] [Bunker] [BunkerRefused] [BunkerBuilt]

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
import optional
import scmap

STATS = recipe.unit_table()
STEP = 1 / recipe.CYCLES                 # 트리거가 한 바퀴 도는 초
FOE = 8
EXAMPLES = sorted(glob.glob(os.path.join(recipe.HERE, "examples", "*", "design.json")))
FIRST = EXAMPLES[0]
BUILD = os.path.join(os.path.dirname(FIRST), "bunker.json")               # 선택 항목 build 를 켜는 조각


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
    """도중에 나간 사람(leave)의 유닛은 게임에서처럼 그 순간 중립(12)이 되고, 그 사람의 트리거는 멈춘다.

    빈 칸, 나간 사람 칸, P9~P12 에는 게임처럼 아무것도 안 적히고 유닛도 안 생긴다. 읽으면 0 이고, stale 이면 나가기 전 값이다.
    P12 유닛을 로케이션으로 치우는 것은 듣는다고 본다.

    kill 은 길에서 잡는 비율, choose(게임, 사람) 은 밟을 비콘 번호(없으면 안 고름), mode 는 방장이 밟을 난이도, go 면 다 고른 뒤 시작을 밟는다."""

    def __init__(self, design, people, kill=1.0, seed=1, choose=None, leave=None, mode="normal", go=True, stale=False):
        self.stale = stale
        self.d, self.people, self.kill, self.rng = design, set(people), kill, random.Random(seed)
        self.choose, self.leave, self.mode, self.go = choose or (lambda g, p: 1), leave or {}, mode, go
        maker = recipe.Maker(design)
        rows = [r for r in parse(maker.triggers()) if not any(n == "Wait" for n, _a in r[2])]
        self.rows = {p: [r for r in rows if p in r[0]] for p in range(1, 9)}
        self.deaths, self.switch, self.ignored = collections.Counter(), set(), collections.Counter()
        self.said, self.result, self.spawned, self.history = [], {}, collections.Counter(), []
        self.ore, self.moved = {}, {}                # 미네랄, 옮긴 로케이션이 있는 곳
        self.time, self.clock, self.next, self.life, self.phase = 0.0, 0, {}, 100, 0
        boxes = design.locations()
        inside = lambda x, y: next((n for n, b in sorted(boxes.items(), key=lambda b: b[0][:4] != "wall") if not n.startswith(("seat", "room")) and b[0] * 32 <= x <= b[2] * 32 and b[1] * 32 <= y <= b[3] * 32), "road")
        # 미리 놓은 유닛만 다섯째 칸에 자리(타일)를 적는다. 사람이 없는 칸의 유닛은 게임이 만들지 않는다
        self.units = [[owner, STATS[str(unit)]["name"], inside(x, y), 0, (x / 32, y / 32)] for unit, x, y, owner in maker.units() if unit != 214 and (owner > 6 or owner in self.people)]
        self.boxes = boxes

    def v(self, name, who=8):
        return self.deaths[who, name]

    def owner(self, k):
        who, what = recipe.owner(k)
        return self.v(what, int(who.split()[-1]))

    def share(self, p):
        who, what = recipe.share(p)
        return self.v(what, int(who.split()[-1]))

    def active(self, who):
        return who in self.people or who in (7, 8)

    def who(self, word, me):
        return me if word == "Current Player" else int(word.split()[-1])

    def neutral(self):
        """중립 유닛: (종류, 어디) 마다 몇인가."""
        return collections.Counter((u[1], u[2]) for u in self.units if u[0] == 12)

    def spot(self, u):
        """유닛이 있는 타일."""
        if len(u) > 4:
            return u[4]
        if u[2] in self.boxes:
            a = self.boxes[u[2]]
            return (a[0] + a[2]) / 2, (a[1] + a[3]) / 2
        return self.d.seats[0]["at"]                     # 길 위, 시험이 지어낸 자리

    def inside(self, u, place):
        a, (x, y) = self.boxes[place], self.spot(u)
        return a[0] <= x <= a[2] and a[1] <= y <= a[3]

    def left(self, p):
        """나간다. 가진 것이 모두 중립이 된다."""
        self.people.discard(p)
        for u in self.units:
            if u[0] == p:
                u[0] = 12

    @staticmethod
    def compare(value, how, n):
        n = int(n)
        return value >= n if how == "At least" else value <= n if how == "At most" else value == n

    def at(self, owner, unit, place=None):
        men = lambda name: name not in ("Map Revealer", *(self.d.name(k) for k in ("work", "frame") if k in self.d.units))
        place = self.moved.get(place, place)
        return [u for u in self.units if u[0] == owner and (unit == "Any unit" or unit == "Men" and men(u[1]) or unit == u[1]) and (place in (None, "Anywhere", u[2]) or str(place).startswith("free") and self.inside(u, place) or str(place).startswith("room") and u[2].startswith((f"hall{place[4:]}", f"pick{place[4:]}_")))]

    def captains(self, p):
        """방장 유닛. 고르는 유닛과 종류가 같아 자리로 가른다."""
        return [u for u in self.at(p, self.d.name("picker")) if u[2] in ("host", "easy", "normal", "hard", "go")]

    def pickers(self, p):
        return [u for u in self.at(p, self.d.name("picker")) if u not in self.captains(p)]

    def holds(self, me, name, a):
        if name == "Deaths":
            who = self.who(a[0], me)
            return self.compare(self.deaths[who, a[1]] if self.stale or self.active(who) else 0, a[2], a[3])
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
        if name in ("Set Deaths", "Set Resources", "Create Unit", "Create Unit with Properties", "Remove Unit") and not self.active(self.who(a[0], me)):
            self.ignored[name, a[1]] += 1
            return
        if name == "Set Deaths":
            key, n = (self.who(a[0], me), a[1]), int(a[3])
            self.deaths[key] = n if a[2] == "Set To" else max(0, self.deaths[key] + (n if a[2] == "Add" else -n))
        elif name in ("Create Unit", "Create Unit with Properties"):
            owner = self.who(a[0], me)
            self.units += [[owner, a[1], self.moved.get(a[3], a[3]), 0] for _ in range(int(a[2]))]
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
                u[2] = self.moved.get(a[4], a[4])
        elif name == "Order":
            for u in self.at(self.who(a[0], me), a[1], a[2]):
                if u[2] == "gate":
                    u[2], u[3] = "road", self.time + 3
        elif name == "Set Switch":
            (self.switch.add if a[1] == "set" or a[1] == "randomize" and self.rng.random() < .5 else self.switch.discard)(a[0])
        elif name == "Set Resources":
            who = self.who(a[0], me)
            self.ore[who] = int(a[2]) if a[1] == "Set To" else self.ore.get(who, 0) + int(a[2]) * (1 if a[1] == "Add" else -1)
        elif name == "Move Location":
            found = self.at(self.who(a[0], me), a[1], a[2])
            self.moved[a[3]] = found[0][2] if found else a[2]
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
            if phase == recipe.PREP and self.v(recipe.SAW, p) and self.share(p) and not self.v(recipe.PICK, p) and self.next.get(p, 0) <= self.time:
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
                if self.time >= when and p in self.people:
                    self.left(p)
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
                self.history.append([self.owner(k) for k in range(1, self.d.n + 1)])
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
            while not any(g.owner(k) for k in range(1, d.n + 1)):
                g.run(limit=g.time + .2)
            seen[next(k for k in range(1, d.n + 1) if g.owner(k))] += 1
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

    def test_left_troops(self):
        """언제 나가든 그 사람의 부대와 고르는 유닛은 바로 사라지고, 견본과 비콘은 하나도 안 없어지고, 빈 자리는 남은 사람이 채운다."""
        for path in EXAMPLES:
            for phase in (recipe.PREP, recipe.FIGHT, recipe.REST):
                for gone in ([3], [1, 2]) if path == FIRST else ([1],):
                    with self.subTest(path=os.path.basename(os.path.dirname(path)), phase=phase, gone=gone):
                        d = self.short(3, source=path)
                        g = Game(d, [1, 2, 3], choose=lambda g, p: 1 + p)
                        while g.v(recipe.PHASE) != phase or phase == recipe.PREP and not any(u[0] == gone[0] and u[2].startswith("seat") for u in g.units):
                            g.run(limit=g.time + .1)
                        still = g.neutral()
                        for p in gone:
                            g.left(p)
                        eyes = lambda: collections.Counter({k: n for k, n in g.neutral().items() if k[0] != "Map Revealer"})
                        self.assertGreater(sum((eyes() - still).values()), 0)          # 남긴 것이 정말 있었다
                        g.run(limit=g.time + .2)
                        self.assertEqual(eyes(), still)
                        fights = len(g.history)
                        self.assertEqual(g.run().result, {p: "Victory" for p in g.people})
                        self.assertEqual(eyes(), still)
                        self.assertGreater(len(g.history), fights)
                        for row in g.history[fights:]:
                            self.assertEqual(set(row), g.people)
                        self.assertEqual(len(g.captains(min(g.people))), 1)

    def test_leaves_in_fight(self):
        """싸우다 나가면 그 자리에 바로 새 부대가 선다. 옛 부대와 섞이지 않는다."""
        d = self.short(3)
        g = Game(d, [1, 2], choose=lambda g, p: 2)
        while g.v(recipe.PHASE) != recipe.FIGHT:
            g.run(limit=g.time + .1)
        g.run(limit=g.time + .3)
        mine = [k for k in range(1, d.n + 1) if g.owner(k) == 2]
        self.assertTrue(mine)
        g.left(2)
        g.run(limit=g.time + 5)
        want = sorted(d.name(k) for k, n in d.group(d.halls[0]["sets"][0]).items() for _ in range(n))
        for k in mine:
            self.assertEqual(g.owner(k), 1)
            self.assertEqual([(u[0], u[1]) for u in sorted(g.units) if u[2] == f"seat{k}" and u[1] != "Map Revealer"], [(1, name) for name in want])
        self.assertEqual(g.run().result, {1: "Victory"})

    def test_any_seat_any_leaver(self):
        """누가 어느 칸에 앉든, 그 가운데 누가 언제 나가든 남은 사람이 모든 자리를 채우고 끝까지 간다. 게임이 무시하는 칸에 기대는 값이 없다."""
        d = self.short(3)
        for people, gone, when in (([3], [], 0), ([4], [], 0), ([2, 4], [2], 4), ([2, 4], [4], 13.5), ([1, 3], [1], 13.5), ([2, 3, 4], [2, 3], 25), ([1, 2, 3, 4], [1, 2, 4], 40)):
            for stale in (False, True):
                with self.subTest(people=people, gone=gone, when=when, stale=stale):
                    g = Game(d, people, leave={p: when for p in gone}, stale=stale).run(limit=400)
                    left = set(people) - set(gone)
                    self.assertEqual(g.result, {p: "Victory" for p in left})
                    self.assertEqual(set(g.history[-1]), left)
                    self.assertEqual(g.v(recipe.HOST), min(left))
                    self.assertEqual(g.ignored, {})

    def test_told_to_choose_again(self):
        """다 고른 뒤 누가 나가면, 몫을 받은 사람에게 몇 번 더 고르는지 한 번 알린다."""
        d = self.short(3)
        g = Game(d, [1, 2], go=False)
        while not (g.v(recipe.PHASE) == recipe.PREP and g.v(recipe.SAW, 1) == 2):
            g.run(limit=g.time + .1)
        lost, said = sum(g.owner(k) == 2 for k in range(1, d.n + 1)), len(g.said)
        g.left(2)
        g.next[1] = g.time + 5                           # 바로 고르지 않는다
        g.run(limit=g.time + 4)
        self.assertEqual([t for p, t, _w in g.said[said:] if p == 1], [d.line("choose", left=lost)])
        self.assertEqual(g.run().result, {1: "Victory"})

    def test_samples_kept(self):
        """처음부터 중립인 것은 치우는 네모에 하나도 안 걸리고, 부대가 설 수 있는 곳은 모두 네모 안이다."""
        extra = os.path.join(self.dir.name, "place.json")
        for path in EXAMPLES:
            low = P.load(path)["map"]["size"][1] - 3
            with open(extra, "w", encoding="utf-8") as f:
                json.dump({"place": [[0, 3, low, 12], [15, 6, low, 12]]}, f)
            for add in ([], [extra]):
                d = P.Design(path, STATS, add=add)
                alone, shared, free = d.left_behind()
                self.assertFalse(set(alone) & {u for u, _x, _y, p in recipe.Maker(d).units() if p == 12})
                for unit, x, y, p in recipe.Maker(d).units():
                    if p == 12 and unit in shared:
                        far = [max(a[0] - x / 32, x / 32 - a[2], a[1] - y / 32, y / 32 - a[3]) for a in free]
                        self.assertGreaterEqual(min(far), P.ROOM - 1 / 32)
                size = sum((a[2] - a[0]) * (a[3] - a[1]) for a in free)
                self.assertGreater(size, d.w * d.h * .85)
                for name in ["camp"] + [f"{k}{i}" for k in ("seat", "front", "back") for i in range(1, d.n + 1)]:
                    b = d.locations()[name]
                    over = sum(max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1])) for a in free)
                    self.assertAlmostEqual(over, (b[2] - b[0]) * (b[3] - b[1]), msg=name)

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

    def test_neutral_too_close(self):
        """대기실에 견본이 붙어 있으면 나간 사람의 부대를 가려 치울 수 없다."""
        self.refuse(lambda d: d["halls"][0]["shows"].__setitem__(0, [d["places"]["camp"][0] + 3, d["places"]["camp"][1] + 3]), "places.camp", "나간 사람")

    def test_core(self):
        self.refuse(lambda d: d["places"]["seats"].reverse(), "places.seats", "닿는 차례")
        self.refuse(lambda d: d["stages"][-1].update(waves=d["stages"][0]["waves"]), "마지막 단계")
        self.refuse(lambda d: d["stages"][0].update(answer=["gun"]), "stages.1.answer")
        self.refuse(lambda d: [s.pop("random") and s.update(units={"marine": 3}) for s in d["sets"].values() if "random" in s], "랜덤 상자")

    def test_theme(self):
        self.refuse(lambda d: d["theme"].update(seat="자리가 정해졌습니다"), "theme.seat")
        self.refuse(lambda d: d["theme"].update(fight="적이(가) 옵니다"), "theme.fight")

    def test_colors(self):
        """임무 목표와 알리는 글에는 색이 있어야 하고, 정한 다섯 색만 쓴다."""
        self.refuse(lambda d: d["theme"].update(objectives=P.plain(d["theme"]["objectives"])), "theme.objectives", "임무 목표에 색")
        self.refuse(lambda d: d["theme"].update(clear=P.plain(d["theme"]["clear"])), "theme.clear", "색이 없습니다")
        self.refuse(lambda d: d["theme"].update(fight="\\x11몰려옵니다!"), "theme.fight", "\\x11")
        for path in EXAMPLES:
            maker = recipe.Maker(P.Design(path, STATS))
            texts = set(re.findall(r'Display Text Message\(Always Display, "([^"]*)"\)', maker.triggers()))
            self.assertGreater(sum(bool(P.colors(t) & {3, 6, 7}) for t in texts), .8 * len(texts))
            self.assertFalse(P.colors(maker.d.line("objectives")) - set(P.COLORS))
            self.assertFalse(P.colors(maker.briefing()))
            for t in texts:
                self.assertLessEqual(len(P.colors(t) - {2}), 3, t)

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


class Bunker(Triggers):
    """선택 항목 build. 트리거를 해석기로 돌려 돈과 건물을 본다."""

    def built(self, n=2, **more):
        return self.short(n, add=[BUILD], **more)

    def game(self, people, sets, lazy=False, **more):
        """sets 의 세트만 고르고, 돈이 있으면 바로 짓는 판. 단계마다 본 것을 log 에 모은다."""
        d = self.built(3)
        log = collections.defaultdict(lambda: collections.defaultdict(set))
        base = Game.play

        class Played(Game):
            def play(self):
                base(self)
                job, phase, stage = d.build, self.v(recipe.PHASE), self.v(recipe.STAGE)
                for p in list(self.people):
                    seat = next((u for u in self.at(p, d.name("worker")) if u[2].startswith("seat")), None)
                    while not lazy and seat and self.ore.get(p, 0) >= job.price:
                        self.ore[p] -= job.price
                        log[stage, p]["지은 때"].add(phase)
                        self.units += [[p, d.name(job.made), f"spot{p}{self.ore[p]}", 0], [p, STATS["0"]["name"], f"spot{p}{self.ore[p]}", 0]]
                    row = log[stage, p]
                    row["벙커"].add((phase, len(self.at(p, d.name("work")))))
                    row["서플라이"].add((phase, len(self.at(p, d.name(job.made)))))
                    row["돈"].add((phase, self.ore.get(p, 0)))
                    row["일꾼"].add(len(self.at(p, d.name("worker"))))
        hall = lambda g: d.halls[d.stages[max(1, g.v(recipe.STAGE)) - 1]["hall"] - 1]["sets"]
        g = Played(d, people, choose=lambda g, p: next((i for i, s in enumerate(hall(g), 1) if s in sets), 1), **more).run()
        return d, g, log

    def test_build(self):
        """돈은 정해진 만큼만 받고, 지으면 벙커로 바뀌고, 단계가 끝나면 다 사라진다."""
        for people in ([1], [1, 2, 3, 4]):
            d, g, log = self.game(people, set(P.load(BUILD)["options"]["build"]["sets"]))
            self.assertEqual(g.result, dict.fromkeys(people, "Victory"))
            job = d.build
            for (stage, p), row in log.items():
                if not stage:
                    continue
                with self.subTest(people=people, stage=stage, p=p):
                    self.assertEqual(max(n for _f, n in row["벙커"]), job.limit)
                    self.assertEqual({n for f, n in row["벙커"] if f == recipe.FIGHT}, {job.limit})
                    self.assertEqual({n for f, n in row["서플라이"] if f == recipe.FIGHT}, {0})
                    self.assertEqual(row["지은 때"], {recipe.PREP})
                    self.assertEqual({n for f, n in row["돈"] if f == recipe.FIGHT}, {job.repair})
                    self.assertLess(job.repair, job.price)
                    self.assertIn((recipe.PREP, 0), row["벙커"])                # 지난 단계의 것이 남아 있지 않다
                    if stage < len(d.stages):
                        self.assertIn((recipe.REST, 0), row["벙커"])

    def test_money_never_piles_up(self):
        """안 지어도 남은 돈이 다음 단계로 넘어가지 않는다."""
        d, g, log = self.game([1, 2], set(P.load(BUILD)["options"]["build"]["sets"]), lazy=True)
        self.assertEqual(g.result, {1: "Victory", 2: "Victory"})
        self.assertLessEqual(max(n for row in log.values() for _f, n in row["돈"]), d.build.money)
        self.assertEqual({n for row in log.values() for _f, n in row["벙커"]}, {0})

    def test_no_worker_no_money(self):
        """일꾼이 없는 세트만 고르면 돈도 안내도 없다."""
        d, g, log = self.game([1, 2], {"gun", "ray"})
        self.assertEqual(g.result, {1: "Victory", 2: "Victory"})
        self.assertEqual({n for row in log.values() for _f, n in row["돈"]}, {0})
        self.assertFalse([t for _p, t, _w in g.said if d.label("work") in t])

    def test_blocked_spot(self):
        """적이 서 있어 바로 못 놓으면 놓일 때까지 다시 놓고, 두 채가 되지 않는다."""
        d = self.built()
        maker = recipe.Maker(d)
        g = Game(d, [1])
        me, frame, work = 1, d.name("frame"), d.name("work")
        rows = [r for r in parse(maker.triggers()) if 1 in r[0] and any(n in ("Bring", "Deaths") and "site1" in a or n == "Deaths" and a[1] == optional.SWAP for n, a in r[1])]
        g.units = [[1, frame, "spot", 0], [1, STATS["0"]["name"], "spot", 0]]
        stuck, act = 3, g.act

        def turn():
            nonlocal stuck
            for _who, when, do, _keep, _done in rows:
                if all(g.holds(me, *c) for c in when):
                    for name, a in do:
                        if name == "Create Unit" and stuck:
                            stuck -= 1
                            continue
                        act(me, name, a)
        for _ in range(10):
            turn()
        self.assertEqual(sorted(u[1] for u in g.units), sorted([work, STATS["0"]["name"]]))
        self.assertEqual({u[2] for u in g.units}, {"spot"})

    def test_rest_stops_swap(self):
        """단계가 끝날 때 바꾸는 중이었어도 쉬는 시간에 건물이 다시 생기지 않는다."""
        d = self.built()
        g = Game(d, [1])
        g.deaths[8, recipe.PHASE], g.deaths[1, optional.SWAP], g.time = recipe.REST, 1, 0
        for _ in range(3):
            for _who, when, do, _keep, _done in g.rows[1]:
                if any(n == "Deaths" and (a[1] == optional.SWAP or a[1:] == [recipe.PHASE, "Exactly", str(recipe.REST)]) for n, a in when) and all(g.holds(1, *c) for c in when):
                    for name, a in do:
                        g.act(1, name, a)
            self.assertFalse(g.at(1, d.name("work")))

    def test_leaver(self):
        """나간 사람의 유닛은 중립이 된다. 그 건물은 치워지고, 이어받은 사람의 건물은 그대로 있다."""
        d = self.built(3)
        for when in (18, 30):
            g = Game(d, [1, 3], leave={3: when}, choose=lambda g, p: 4)
            g.run(limit=when - .5)
            g.units += [[3, d.name("work"), "seat1", 0], [3, d.name("frame"), "seat1", 0], [1, d.name("work"), "seat2", 0]]
            g.run(limit=when - .3)
            self.assertTrue(g.at(3, d.name("work")))
            g.run(limit=when + .3)
            self.assertNotIn(3, g.people)
            self.assertFalse(g.at(12, d.name("work")) + g.at(12, d.name("frame")))
            self.assertTrue(g.at(1, d.name("work")) or g.v(recipe.PHASE) in (recipe.REST, recipe.NEW))
            g.run()
            self.assertEqual(g.result, {1: "Victory"})

    def test_no_clash(self):
        """새로 쓰는 죽음 수와 로케이션이 뼈대의 것과 겹치지 않고, EUD 와 Wait 를 쓰지 않는다."""
        plain, built = recipe.Maker(self.design()), recipe.Maker(self.design(add=[BUILD]))
        before, after = plain.triggers(), built.triggers()
        for name in (optional.PAID, optional.SWAP):
            self.assertIn(name, {u["name"] for u in STATS.values()})
            self.assertNotIn(name, before)
            self.assertIn(name, after)
        # 지을 수 있는 건물은 사람 칸을 변수로 쓰지 않는다. 부서지면 그 칸이 저절로 바뀐다
        kept = {recipe.SAW, recipe.PICK, recipe.DRAWN, recipe.QUOTA, recipe.CAPTAIN, optional.PAID, optional.SWAP}
        self.assertFalse(kept & {STATS[i]["name"] for i in P.CATALOG["build"]["works"]})
        self.assertIn(built.d.name("worker"), built.troops())
        # 컴퓨터 칸의 변수끼리 겹치지 않고, 그 컴퓨터의 유닛(라이프, 바리케이드, 적)과도 안 겹친다
        whole = [recipe.PHASE, recipe.STAGE, recipe.WAVE, recipe.TICK, recipe.HOST, recipe.MODE, recipe.BUSY, recipe.LOST, recipe.DONE, recipe.MOVE, recipe.ORDER, recipe.ALERT, recipe.LEFT, recipe.POOL]
        used = [*whole, *recipe.MAN, *recipe.SPOT]
        self.assertEqual(len(used), len(set(used)))
        self.assertLessEqual(set(used), {u["name"] for u in STATS.values()})
        self.assertFalse(set(used) & {STATS[i]["name"] for i, row in P.CATALOG["units"].items()})
        self.assertEqual(before.count("Wait("), after.count("Wait("))
        self.assertFalse(re.search(r"Memory|EUD|Player 1[3-9]|Player [2-9]\d|Set Doodad State", after))
        extra = set(built.d.locations()) - set(plain.d.locations())
        self.assertEqual(extra, {f"{k}{p}" for k in ("site", "pad") for p in range(1, plain.d.n + 1)})

    def test_other_kinds(self):
        """서플라이와 파일런은 바꾸지 않고 그대로 짓는다."""
        for worker, work, more in ((7, 109, {}), (64, 156, {"shields": 100})):
            def change(d, worker=worker, work=work, more=more):
                d["options"] = P.load(BUILD)["options"]
                b = d["options"]["build"]
                b["worker"]["id"], b["work"]["id"] = worker, work
                b["work"].update(more)
                if worker == 64:
                    del b["repair"]
            d = self.design(change)
            self.assertEqual(d.faults.text(), "")
            text = recipe.Maker(d).triggers()
            self.assertNotIn("frame", d.units)
            self.assertNotIn("Move Location", text)
            self.assertIn("Set Resources", text)


class BunkerRefused(Folder):
    """선택 항목의 잘못된 값은 까닭과 칸을 알리고 거절한다."""

    def refuse(self, change, *words):
        def turn(d):
            d["options"] = P.load(BUILD)["options"]
            change(d, d["options"]["build"])
        with self.assertRaises(P.RecipeError) as e:
            d = self.design(turn)
            d.faults.stop()
        for word in words:
            self.assertIn(word, str(e.exception))

    def test_format(self):
        self.refuse(lambda d, b: b.update(limt=2), "모르는 칸", "options.build.limt")
        self.refuse(lambda d, b: d["options"].update(bild={}), "모르는 칸", "options.bild")
        self.refuse(lambda d, b: b.pop("price"), "빠진 칸", "options.build.price")
        self.refuse(lambda d, b: b.update(limit=0), "options.build.limit")
        self.refuse(lambda d, b: b["text"].update(start=" "), "options.build.text.start")

    def test_values(self):
        self.refuse(lambda d, b: b["worker"].update(id=0), "worker.id", "SCV")
        self.refuse(lambda d, b: b["work"].update(id=156), "work.id", "벙커")
        self.refuse(lambda d, b: b.update(repair=100), "options.build.repair")
        self.refuse(lambda d, b: (b["worker"].update(id=64), b["work"].update(id=156)), "수리를 못 합니다")
        self.refuse(lambda d, b: b["sets"].update(nope=b["sets"]["siege"]), "sets.nope")
        self.refuse(lambda d, b: b["sets"].update(box1=b["sets"]["siege"]), "sets.box1")
        self.refuse(lambda d, b: b["sets"]["siege"]["units"].update(nope=1), "units.nope")
        self.refuse(lambda d, b: d["units"].update(worker=d["units"]["marine"]), "units.worker")
        self.refuse(lambda d, b: b["sets"]["siege"].update(units={"tank": 3}), "들어갈 유닛이 0기")

    def test_choice(self):
        """고민이 없어지는 배치는 거절한다."""
        self.refuse(lambda d, b: b["sets"].update(gun=b["sets"]["siege"]), "첫 세트")
        self.refuse(lambda d, b: b["sets"].update({k: b["sets"]["siege"] for k in ("gun", "fire", "wall")}), "모두 일꾼")

    def test_time(self):
        self.refuse(lambda d, b: b.update(limit=4), "준비 시간", "options.build.work.seconds")

    def test_twice(self):
        path = self.path(lambda d: d.update(options=P.load(BUILD)["options"]))
        with self.assertRaisesRegex(P.RecipeError, "options.build"):
            P.Design(path, STATS, add=[BUILD])

    def test_wall_off(self):
        """길을 막을 수 있는 수와 지을 데가 없는 바닥은 지형 검사가 거절한다."""
        for limit, source, word in ((2, FIRST, "길이 막힙니다"), (1, FIRST, "")):
            path = self.path(lambda d, limit=limit: d.update(options={"build": {**P.load(BUILD)["options"]["build"], "limit": limit}}), source)
            d, faults = P.Design(path, STATS), P.Faults()
            cli, trims = ground.build(d, os.path.join(os.path.dirname(path), "t.scx"), recipe.install())
            ground.check(cli, d, trims, faults)
            self.assertIn(word, faults.text())
            if not word:
                self.assertEqual(faults.text(), "")
                d.build.spots = []
                rows, real = cli.tiles(0, 0, d.w, d.h), P.Faults()
                d.build.ground(cli, ground.steady_grid(cli, d), {v: (0,) * 5 for row in rows for v in row}, real)
                self.assertIn("놓을 데가 0곳", real.text())


class BunkerBuilt(Folder):
    """선택 항목을 켠 맵을 한 장 만들어 다시 읽고, 싸움의 모의에서 건물이 하는 일을 본다."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.made, cls.scx = P.Design(FIRST, STATS, add=[BUILD]), os.path.join(cls.dir.name, "b.scx")
        cls.report = recipe.build(cls.made, cls.scx, judge=False)
        chk = os.path.join(cls.dir.name, "b.chk")
        subprocess.run([scmap.find_cli(), "chk", cls.scx, chk], check=True, capture_output=True)
        with open(chk, "rb") as f:
            cls.sections = dict(recipe.read_sections(f.read()))
        cli, _trims = ground.build(cls.made, os.path.join(cls.dir.name, "t.scx"), recipe.install())
        cls.field = balance.Field(cls.made, ground.steady_grid(cli, cls.made))

    def test_only_one_building(self):
        """지을 수 있는 것은 서플라이 하나뿐이다."""
        puni = self.sections["PUNI"]
        self.assertEqual({i % 228 for i, v in enumerate(puni[:228 * 13]) if v}, {109})

    def test_price_and_time(self):
        s, job = self.sections["UNIx"], self.made.build
        word = lambda at, unit: int.from_bytes(s[at + unit * 2:at + unit * 2 + 2], "little")
        for unit in (109, 125):
            self.assertEqual(word(228 * 10, unit), job.price)
            self.assertEqual(word(228 * 8, unit), round(job.o["work"]["seconds"] * P.FRAMES))

    def test_roundtrip(self):
        out = subprocess.run([scmap.find_cli(), "roundtrip", self.scx], capture_output=True, text=True, check=True).stdout
        self.assertIn("CHK 바이트 일치 : 예", out)

    def test_bunker_helps(self):
        """벙커를 지으면 안 지을 때보다 덜 깎인다."""
        for i, sid in ((2, "siege"), (6, "cannon")):
            loss = {w: sum(balance.one(self.field, i, [sid] * 4, balance.SKILL["party"], s, where=w).loss for s in (1, 2, 3)) for w in ("front", None)}
            self.assertLess(loss["front"], loss[None])

    def test_alone(self):
        """혼자면 여러 자리에 일꾼이 있어도 한도만큼만 짓는다."""
        count = lambda skill: sum(bool(u.cells) for u in balance.Fight(self.field, self.made.stages[2], ["siege"] * 4, balance.SKILL[skill], 1, where="front").ours)
        self.assertEqual((count("solo"), count("party")), (self.made.build.limit, self.made.build.limit * 4))


if __name__ == "__main__":
    unittest.main()
