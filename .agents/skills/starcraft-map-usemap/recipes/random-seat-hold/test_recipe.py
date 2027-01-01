"""레시피 검사: python3 test_recipe.py [Draw] [Flow] [Hosts] [Rules] [Shop] [Dodging] [Original] [Phrases] [Refused] [Change] [Built] [Fights] [Bunker] [BunkerRefused] [BunkerBuilt]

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
        if data["rules"].get("people", P.PEOPLE) < P.PEOPLE:
            data.setdefault("bend", {}).setdefault("people", "시험에서 적은 인원으로 본다")
        out = os.path.join(folder, "design.json")
        with open(out, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        return out

    def design(self, change=None, source=FIRST, **more):
        d = P.Design(self.path(change, source), STATS, **more)
        d.faults.rows = [r for r in d.faults.rows if r[0] != "예시와 같음"]        # 예시를 고쳐 쓰는 것은 검사에서만
        return d

    def timer(self, d):
        """원본과 다른 시작: 시간이 되면 저절로 시작하고, 안 고른 사람에게 첫 세트가 나간다."""
        d["rules"].update(start="timer", prep_first=20, prep=15)
        d["theme"].update(auto="\\x06시간이 다 됐습니다.", not_ready="\\x06아직 안 고른 사람\\x02이 있습니다.")
        d["theme"].pop("missed", None)


def parties(n):
    """앉는 꼴: 칸마다 혼자, 한 칸씩 빈 것, 모두, 띄엄띄엄. 여섯이면 예순세 가지라 다 돌리지 않는다."""
    all_ = list(range(1, n + 1))
    rows = [[p] for p in all_] + [[q for q in all_ if q != p] for p in all_] + [all_, all_[::2], all_[1::2], all_[:2], all_[-2:], [1, n]]
    return [list(r) for r in dict.fromkeys(tuple(r) for r in rows if r)]


def fit(d, people, picks=1, party=None):
    """사람 수와 고르는 횟수를 바꾸고, 그것에 딸린 칸(정답의 수, 인원 보정의 비율)을 맞춘다."""
    d["rules"].update(people=people, picks=picks, party=party or max(1, people // 2))
    d["rules"].pop("crowd", None)
    for st in d["stages"]:
        st["answer"] = (st["answer"] * 4)[:d["rules"]["party"] * picks]


def four(d):
    """자리 넷에 네 명이 앉는 작은 맵으로. 자리가 모두 차는 때를 본다."""
    d["places"]["seats"], d["places"]["board"] = d["places"]["seats"][:4], d["places"]["board"][:4]
    fit(d, 4, party=3)


def two_lanes(d, lose="any", guard="building"):
    """첫 예시를 길 둘짜리로: 1~2번 자리는 1번 길, 3~4번 자리는 2번 길. 지형은 안 그리는 시험에서만 쓴다."""
    four(d)
    d["places"].update(cores=[[20, 90], [76, 90]], width=8, lanes=[{"gate": [8, 30, 20, 40], "line": [[14, 34], [14, 62], [20, 90]], "to": 1, "via": [[14, 62]]}, {"gate": [70, 30, 82, 40], "line": [[76, 34], [76, 90]], "to": 2}], walls=[])
    for seat, (at, lane) in zip(d["places"]["seats"], (([14, 49], 1), ([15.7, 70], 1), ([76, 49], 2), ([76, 69], 2))):
        seat.update(at=at, lane=lane, size=[6, 6])
    for m in d["rules"]["modes"]:
        m["walls"] = []
    d["rules"]["guard"] = guard
    if guard == "leaks":
        d["rules"]["leaks"], d["theme"]["lives"] = 40, "남은 수"
    else:
        d["rules"]["lose"] = lose
        d["theme"]["core_down"] = "\\x06하나가 부서졌습니다!"
    for i, st in enumerate(d["stages"]):
        st["waves"] = [[k, max(1, n // 2), t, i % 2 and j % 2 + 1] for j, (k, n, t) in enumerate(st["waves"])]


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

    kill 은 길에서 잡는 비율, choose(게임, 사람) 은 밟을 비콘 번호(없으면 안 고름), mode 는 방장이 밟을 난이도 번호, go 면 다 고른 뒤 시작을 밟는다."""

    def __init__(self, design, people, kill=1.0, seed=1, choose=None, leave=None, mode=2, go=True, stale=False):
        self.stale = stale
        self.d, self.people, self.kill, self.rng = design, set(people), kill, random.Random(seed)
        self.choose, self.leave, self.mode, self.go = choose or (lambda g, p: 1), leave or {}, mode, go
        maker = recipe.Maker(design)
        rows = [r for r in parse(maker.triggers()) if not any(n == "Wait" for n, _a in r[2])]
        self.rows = {p: [r for r in rows if p in r[0]] for p in range(1, 9)}
        self.deaths, self.switch, self.ignored = collections.Counter(), set(), collections.Counter()
        self.sent, self.heard, self.ran, self.runs = collections.Counter(), [], {}, {}
        self.said, self.result, self.spawned, self.history = [], {}, collections.Counter(), []
        self.ore, self.moved = {}, {}                # 미네랄, 옮긴 로케이션이 있는 곳
        self.calls = 0
        self.time, self.clock, self.next, self.life, self.phase, self.score, self.going = 0.0, 0, {}, 100, 0, {}, {}
        boxes = design.locations()
        inside = lambda x, y: next((n for n, b in sorted(boxes.items(), key=lambda b: b[0][:4] != "wall") if not n.startswith(("seat", "room", "leg", "free", "via", "bomb")) and b[0] * 32 <= x <= b[2] * 32 and b[1] * 32 <= y <= b[3] * 32), "road")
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
        return [u for u in self.at(p, self.d.name("picker")) if (u[2] in ("host", "go") or u[2].startswith("mode"))]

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
        if name == "Accumulate":
            return self.compare(self.ore.get(self.who(a[0], me), 0), a[1], a[2])
        if name == "Elapsed Time":
            return self.compare(int(self.time / .672), *a)
        raise AssertionError(f"모르는 조건 {name}")

    def act(self, me, name, a):
        if name in ("Set Deaths", "Set Score", "Set Resources", "Create Unit", "Create Unit with Properties", "Remove Unit") and not self.active(self.who(a[0], me)):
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
            gone = [id(u) for u in self.at(self.who(a[0], me), a[1], a[3])][:None if a[2] == "All" else int(a[2])]
            self.units = [u for u in self.units if id(u) not in gone]
        elif name == "Move Unit":
            for u in self.at(self.who(a[0], me), a[1], a[3]):
                u[2] = self.moved.get(a[4], a[4])
        elif name == "Order":
            for u in self.at(self.who(a[0], me), a[1], a[2]):
                if u[2].startswith(("gate", "via")):
                    self.sent[a[2], a[3]] += 1
                    u[2], u[3], self.going[id(u)] = "road", self.time + 3, a[3]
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
        elif name == "Set Score":
            who = self.who(a[0], me)
            self.score[who] = int(a[2]) if a[1] == "Set To" else self.score.get(who, 0) + int(a[2]) * (1 if a[1] == "Add" else -1)
        elif name == "Play WAV":
            self.heard.append((me, a[0]))
        elif name in ("Victory", "Defeat"):
            self.result[me] = name
        elif name == "Display Text Message":
            self.said.append((me, a[1], self.time))
        elif name not in ("Modify Unit Energy", "Modify Unit Hanger Count", "Set Alliance Status", "Run AI Script", "Center View", "Set Mission Objectives",
                          "Leaderboard Computer Players", "Leader Board Kills", "Leader Board Points", "Minimap Ping"):
            raise AssertionError(f"모르는 액션 {name}")

    def play(self):
        """사람이 비콘을 밟고, 적이 걷고 맞는다."""
        stage = max(1, self.v(recipe.STAGE))
        phase = self.v(recipe.PHASE)
        for p in self.people:
            for u in self.at(p, self.d.name(self.d.dodge.o["runner"])) if self.d.dodge else ():
                start, when = self.ran.setdefault(id(u), self.time), self.runs.get(p)
                if when and self.time >= start + when[0]:
                    u[2] = when[1]                        # "goal" 이나 터지는 칸
            if phase == recipe.PREP and self.v(recipe.SAW, p) and self.share(p) and not self.v(recipe.PICK, p) and self.next.get(p, 0) <= self.time:
                want = self.choose(self, p)
                for u in self.pickers(p):
                    if want:
                        u[2] = f"pick{self.d.stages[stage - 1]['hall']}_{want}"
                self.next[p] = self.time + 1
            for u in self.captains(p):
                if phase == recipe.LOBBY and self.mode and self.time > 3:
                    u[2] = f"mode{self.mode}" if len(self.d.modes) > 1 else u[2]
                elif phase == recipe.PREP and self.go and not self.v(recipe.BUSY) and self.next.get(p, 0) + 2 < self.time:
                    u[2] = "go"
        for u in self.units[:]:
            if u[0] == FOE and u[2] == "road" and u[3] and u[3] <= self.time:
                goal = self.going[id(u)]
                if goal.startswith("core") and self.rng.random() < self.kill:
                    self.units.remove(u)
                else:
                    u[2] = goal
        for c in range(1, len(self.d.cores) + 1):
            if len(self.at(FOE, "Any unit", f"core{c}")) > 30:
                self.units = [u for u in self.units if not (u[0] == 7 and u[1] == self.d.name("core") and u[2] == f"core{c}")]

    def run(self, limit=1500):
        # `while 아직: g.run(조금 더)` 꼴의 시험이 끝없이 돌지 않게 한다
        self.calls = self.calls + 1 if self.people <= set(self.result) else 0
        if self.time > 20000 or self.calls > 1000:
            raise AssertionError(f"판이 더 나아가지 않는다: {self.time:.0f}초, {self.v(recipe.STAGE)}단계, 상태 {self.v(recipe.PHASE)}")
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
        d.rules.update(lobby=10, rest=3, **({"prep_first": 20, "prep": 15} if d.rules.get("start") == "timer" else {}))
        if d.dodge:
            d.dodge.o["from"] = min(d.dodge.o["from"], len(d.stages))
        return d

class Draw(Triggers):
    def test_every_party(self):
        """누가 앉든 저마다 정한 횟수만 고르고, 나머지 자리는 빈다. 몇 명이 하든 한 사람이 받는 것은 같다."""
        for picks in (1, 2):
            d = self.short(change=lambda d, picks=picks: fit(d, 6 // picks, picks))
            for bits, people in enumerate(parties(d.people), 1):
                with self.subTest(people=people, picks=picks):
                    g = Game(d, people, seed=bits).run()
                    self.assertEqual(g.result, {p: "Victory" for p in people})
                    self.assertEqual(len(g.history), 2)
                    for row in g.history:
                        self.assertEqual(collections.Counter(row), {**{p: picks for p in people}, **({0: d.n - picks * len(people)} if d.n > picks * len(people) else {})})
                    self.assertEqual(g.ignored, {})

    def test_headcount(self):
        """사람이 적으면 나오는 적의 수만 준다. 안내의 수도 같다. 끄면 몇 명이 하든 가득 찼을 때의 수다."""
        for change in (None, lambda d: (d["rules"].update(headcount=False), d["rules"].pop("crowd", None))):
            d = self.short(change=change)
            for people in ([5], [2, 4, 6], [1, 2, 3, 4, 5, 6]):
                g = Game(d, people).run()
                self.assertEqual(g.result, {p: "Victory" for p in people})
                more = d.modes[1].get("more", 1) * d.portion(len(people))
                for i, st in enumerate(d.stages, 1):
                    self.assertEqual({k: g.spawned[i, d.name(k)] for k in d.foes(st, more)}, d.foes(st, more), (people, i))
                    self.assertTrue([t for _p, t, _w in g.said if d.foe_text(st, more).split(",")[0] in t], (people, i))       # 해석기는 글을 첫 쉼표까지만 읽는다
                self.assertEqual({p: g.ore.get(p, 0) for p in people}, dict.fromkeys(people, 0))
            size = lambda c: sum(d.foes(d.stages[0], d.portion(c)).values())
            self.assertTrue(size(1) < size(3) < size(6) if d.crowd else size(1) == size(3) == size(6))

    def test_headcount_follows_leavers(self):
        """적이 나올 때마다 지금 남은 사람을 센다. 싸우다 나가면 그 뒤로 나오는 묶음이 준다."""
        d = self.short()
        g = Game(d, [1, 2, 3, 4, 5, 6])
        while g.v(recipe.PHASE) != recipe.FIGHT or g.v(recipe.WAVE) < 3:
            g.run(limit=g.time + .1)
        self.assertEqual(g.v(recipe.HEADS), 6)
        key, size, times = d.stages[0]["waves"][0]
        first = g.spawned[1, d.name(key)]
        self.assertEqual(first % size, 0)
        for p in (2, 3, 4, 5, 6):
            g.left(p)
        g.run(limit=g.time + 2.1)                          # 나간 것을 알아채는 데 2초쯤 걸린다
        self.assertEqual(g.v(recipe.HEADS), 1)
        before, wave = g.spawned[1, d.name(key)], g.v(recipe.WAVE)
        while g.v(recipe.STAGE) < 2:
            g.run(limit=g.time + .5)
        self.assertEqual(g.spawned[1, d.name(key)] - before, (times + 1 - wave) * max(1, round(size * d.portion(1))))
        self.assertEqual(g.run().result, {1: "Victory"})

    def test_everything_else_stays(self):
        """사람 수로 바뀌는 것은 적이 나오는 수와 그 안내뿐이다. 돈, 체력, 고르는 횟수의 트리거에는 사람 수가 안 들어간다."""
        for path in EXAMPLES:
            d = P.Design(path, STATS)
            for _who, when, do, _keep, _done in parse(recipe.Maker(d).triggers()):
                if any(n == "Deaths" and a[1] == recipe.HEADS for n, a in when):
                    self.assertLessEqual({n for n, _a in do}, {"Create Unit", "Display Text Message"})
                    self.assertTrue(all(a[0] == "Player 8" for n, a in do if n == "Create Unit"))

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
        g = Game(d, range(1, d.people + 1), seed=4).run()
        self.assertGreater(len({tuple(r) for r in g.history}), 2)


class Flow(Triggers):
    def test_full_game(self):
        """모든 단계를 끝까지 가고, 적은 설계에 적은 만큼 정확히 나온다."""
        for path in EXAMPLES:
            d = P.Design(path, STATS)
            g = Game(d, [1, 3][:d.people]).run()
            self.assertEqual(set(g.result.values()), {"Victory"})
            more = d.modes[1 if len(d.modes) > 1 else 0].get("more", 1) * d.portion(len(g.people))
            for i, st in enumerate(d.stages, 1):
                if "hold" not in st:
                    for key, n in d.foes(st, more).items():
                        self.assertEqual(g.spawned[i, d.name(key)], n)

    def test_undefended_loses(self):
        g = Game(self.short(), [1, 2], kill=0).run()
        self.assertEqual(g.result, {1: "Defeat", 2: "Defeat"})
        self.assertEqual(len(g.history), 1)

    def test_player_leaves(self):
        """고르기 전에 나가도, 싸우다 나가도 남은 사람이 끝까지 간다."""
        for when in (13.5, 25):
            d = self.short(3)
            g = Game(d, [1, 3], leave={3: when}, choose=lambda g, p: 1 if p == 1 else None).run()
            self.assertEqual(g.result, {1: "Victory"})
            self.assertEqual(sorted(g.history[-1]), [0] * (d.n - 1) + [1])

    def test_left_troops(self):
        """언제 나가든 그 사람의 부대와 고르는 유닛은 바로 사라지고, 견본과 비콘은 하나도 안 없어진다."""
        for path in EXAMPLES[:2]:
            for phase in (recipe.PREP, recipe.FIGHT, recipe.REST):
                for gone in ([3], [1, 2]) if path == FIRST else ([1],):
                    with self.subTest(path=os.path.basename(os.path.dirname(path)), phase=phase, gone=gone):
                        d = self.short(3, source=path)
                        g = Game(d, [1, 2, 3][:d.people], choose=lambda g, p: 1 + p % 3)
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
                        for row in g.history[fights + 1:]:
                            self.assertEqual(set(row) - {0}, g.people)
                        self.assertEqual(len(g.captains(min(g.people))), 1)

    def test_any_seat_any_leaver(self):
        """누가 어느 칸에 앉든, 그 가운데 누가 언제 나가든 남은 사람이 끝까지 간다. 게임이 무시하는 칸에 기대는 값이 없다."""
        d = self.short(3)
        for people, gone, when in (([3], [], 0), ([4], [], 0), ([2, 4], [2], 4), ([2, 4], [4], 13.5), ([1, 3], [1], 13.5), ([2, 3, 4], [2, 3], 25), ([1, 2, 3, 4], [1, 2, 4], 40), ([6], [], 0), ([5, 6], [5], 25), ([1, 2, 3, 4, 5, 6], [1, 3, 5, 6], 25)):
            for stale in (False, True):
                with self.subTest(people=people, gone=gone, when=when, stale=stale):
                    g = Game(d, people, leave={p: when for p in gone}, stale=stale).run(limit=400)
                    left = set(people) - set(gone)
                    self.assertEqual(g.result, {p: "Victory" for p in left})
                    self.assertEqual(set(g.history[-1]), left | {0})
                    self.assertEqual(g.v(recipe.HOST), min(left))
                    self.assertEqual(g.ignored, {})

    def test_host_starts(self):
        """원본대로 방장이 밟아야 시작한다. 그때까지 안 고른 사람은 그 단계에 부대가 없고, 다음 단계에는 다시 고른다."""
        d = self.short(3)
        g = Game(d, [1, 2], choose=lambda g, p: 1 if p == 1 or g.v(recipe.STAGE) > 1 else None, go=False)
        while g.v(recipe.PHASE) != recipe.PREP or not any(g.owner(k) for k in range(1, d.n + 1)):
            g.run(limit=g.time + .5)
        g.run(limit=g.time + 120)
        self.assertEqual(g.v(recipe.PHASE), recipe.PREP)
        g.captains(1)[0][2] = "go"
        g.run(limit=g.time + 1)
        self.assertEqual(g.v(recipe.PHASE), recipe.FIGHT)
        self.assertEqual(sorted(g.history[0]), [0] * (d.n - 1) + [1])
        self.assertTrue([t for p, t, _w in g.said if p == 2 and t == d.line("missed")])
        g.go = True
        self.assertEqual(g.run().result, {1: "Victory", 2: "Victory"})
        self.assertEqual(sorted(g.history[1]), [0] * (d.n - 2) + [1, 2])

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
        for path in EXAMPLES[:2]:
            d = P.Design(path, STATS)
            g, seen = Game(d, [1, 2]), set()
            while not g.result:
                g.run(limit=g.time + .5)
                seen.add((len(g.captains(1)), len(g.captains(2))))
                self.assertLessEqual(max(len(g.pickers(p)) for p in (1, 2)), 1)
            self.assertLessEqual(seen, {(0, 0), (1, 0)})

    def test_nobody_chooses(self):
        """아무것도 고르지 않아도 싸움이 시작될 때 첫 세트가 나가고, 같은 안내가 쏟아지지 않는다."""
        d = self.short(change=self.timer)
        g = Game(d, [4], choose=lambda g, p: None, mode=None, go=False)
        for stage in (1, 2):
            while len(g.history) < stage:
                g.run(limit=g.time + .5)
            g.run(limit=g.time + 8)
            want = sorted(d.name(k) for k, n in d.group(d.halls[d.stages[stage - 1]["hall"] - 1]["sets"][0]).items() for _ in range(n))
            for k in range(1, d.n + 1):
                got = sorted(u[1] for u in g.units if u[2] == f"seat{k}")
                self.assertEqual(got, want if g.owner(k) else [])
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
                self.assertIn(g.troops[k], good if g.history[0][k - 1] else [[]])
            while g.v(recipe.STAGE) < 2:
                g.run(limit=g.time + .1)
            g.run(limit=g.time + .2)
            self.assertFalse([u for u in g.units if u[0] == 1 and u[2].startswith("seat")])
            self.assertEqual(len(g.at(1, "Map Revealer")), eyes)

    def test_pushed_back(self):
        """자리 앞뒤로 나간 유닛은 제 자리로 돌아온다."""
        d = self.short()
        g = Game(d, range(1, d.people + 1))
        while len(g.history) < 1:
            g.run(limit=g.time + .5)
        for k in [k for k in range(1, d.n + 1) if g.owner(k)]:
            for side in ("front", "back"):
                u = next(u for u in g.units if u[0] == g.owner(k) and u[2] == f"seat{k}" and u[1] != "Map Revealer")
                u[2] = f"{side}{k}"
                g.run(limit=g.time + .2)
                self.assertEqual(u[2], f"seat{k}")


class Hosts(Triggers):
    def test_modes(self):
        """난이도마다 바리케이드와 라이프가 다르다. 안 고르면 usual 이다."""
        d = self.short()
        for mode in (1, 2, 3, None):
            m = d.modes[(mode or d.usual) - 1]
            g = Game(d, [2, 3], mode=mode)
            g.run(limit=14)
            self.assertEqual((len(g.at(7, d.name("wall"))), g.life), (sum(len(d.place["walls"][w - 1]["at"]) for w in m["walls"]), m["life"]), mode)

    def test_one_mode(self):
        """난이도가 하나면 고르는 시간 없이 바로 시작하고, 난이도 비콘이 없다."""
        def one(d):
            d["rules"]["modes"], d["rules"]["usual"] = d["rules"]["modes"][1:2], 1
            del d["rules"]["lobby"], d["places"]["host"]["modes"]
            d["places"]["walls"] = d["places"]["walls"][1:]
            d["rules"]["modes"][0]["walls"] = [1]
        d = self.short(change=one)
        d.rules.pop("lobby")
        g = Game(d, [2])
        g.run(limit=5)
        self.assertEqual(g.v(recipe.PHASE), recipe.PREP)
        self.assertFalse([n for n in d.locations() if n.startswith("mode")])
        self.assertEqual(g.run().result, {2: "Victory"})

    def test_more_foes(self):
        """more 를 적은 난이도에서는 적이 그만큼 더 나오고, 안내의 수도 같다."""
        d = self.short(change=lambda d: d["rules"]["modes"][2].update(more=1.5))
        count = {}
        for mode in (2, 3):
            g = Game(d, [1], mode=mode).run()
            self.assertEqual(g.result, {1: "Victory"})
            count[mode] = sum(n for (stage, _u), n in g.spawned.items() if stage == 1)
            self.assertEqual(count[mode], sum(d.foes(d.stages[0], d.modes[mode - 1].get("more", 1) * d.portion(1)).values()))
            self.assertTrue([t for _p, t, _w in g.said if t == d.line("stage", stage=1, foes=d.foe_text(d.stages[0], d.modes[mode - 1].get("more", 1) * d.portion(1)))])
        self.assertGreater(count[3], count[2] * 1.3)

    def test_too_early(self):
        """timer 면 안 고른 사람이 있을 때 시작 비콘이 듣지 않는다."""
        d = self.short(change=self.timer)
        g = Game(d, [1, 2], choose=lambda g, p: 1 if p == 1 else None, go=False)
        while g.v(recipe.PHASE) != recipe.PREP or g.time < 9:
            g.run(limit=g.time + .5)
        for u in g.captains(1):
            u[2] = "go"
        g.run(limit=g.time + .3)
        self.assertEqual(g.v(recipe.PHASE), recipe.PREP)
        self.assertTrue([t for p, t, _w in g.said if p == 1 and t == d.line("not_ready")])


class Rules(Triggers):
    """설계가 고르는 진행: 길과 지킬 곳의 수, 나오는 방식, 끝맺음."""

    def test_two_lanes(self):
        """길마다 제 문에서 나와 중간 점을 거쳐 제 건물로 간다. 하나라도 부서지면 지는 맵과 다 부서져야 지는 맵."""
        d = self.short(change=two_lanes)
        g = Game(d, [1, 2]).run()
        self.assertEqual(g.result, {1: "Victory", 2: "Victory"})
        self.assertLessEqual({("gate1", "via1_1"), ("via1_1", "core1"), ("gate2", "core2")}, set(g.sent))
        self.assertFalse([k for k in g.sent if k[0] == "gate1" and k[1] != "via1_1" or k[0] == "gate2" and k[1] != "core2"])
        for lose, end in (("any", "Defeat"), ("all", "Victory")):
            d = self.short(change=lambda d, lose=lose: two_lanes(d, lose))
            g = Game(d, [1], seed=3)
            while g.v(recipe.PHASE) != recipe.FIGHT:
                g.run(limit=g.time + .1)
            g.units = [u for u in g.units if not (u[0] == 7 and u[2] == "core1")]
            g.run()
            self.assertEqual(g.result, {1: end}, lose)
            if lose == "all":
                self.assertEqual(len([t for _p, t, _w in g.said if t == d.line("core_down")]), 1)
        # 다 부서지면 진다
        g = Game(d, [1], kill=0)
        while g.v(recipe.PHASE) != recipe.FIGHT:
            g.run(limit=g.time + .1)
        g.units = [u for u in g.units if u[0] != 7]
        self.assertEqual(g.run().result, {1: "Defeat"})

    def test_leaks(self):
        """지나간 적은 사라지며 남은 수를 깎고, 점수판이 그 수를 보인다. 다 깎이면 진다."""
        d = self.short(change=lambda d: two_lanes(d, guard="leaks"))
        g = Game(d, [1, 2], kill=.95).run()
        self.assertEqual(set(g.result.values()), {"Victory"})
        left = g.v(recipe.LIVES)
        self.assertLess(left, round(d.leaks * .75))
        self.assertEqual(g.score, {1: left, 2: left})
        self.assertFalse(g.at(7, "Any unit"))
        g = Game(d, [1], kill=0).run()
        self.assertEqual(g.result, {1: "Defeat"})

    def test_hold(self):
        """버티는 단계는 시계가 다 갈 때까지 묶음을 되풀이하고, 끝나면 남은 적이 사라지며 넘어간다."""
        def change(d):
            for i in (0, -1):
                d["stages"][i].update(hold=40, gap=2)
            d["theme"]["hold"] = "\\x03${seconds}초\\x02만 버티세요."
        d = self.short(change=change)
        g, fights = Game(d, [1]), []
        while not g.result:
            g.run(limit=g.time + .1)
            if g.v(recipe.PHASE) == recipe.FIGHT:
                fights.append((g.v(recipe.STAGE), g.time))
                if len(fights) == 9:
                    g.units.append([FOE, d.name("ling"), "벽 틈", 0])          # 끝날 때 남아 있는 적
        self.assertEqual(g.result, {1: "Victory"})
        self.assertFalse(g.at(FOE, "Any unit", "벽 틈"))
        first = [t for i, t in fights if i == 1]
        self.assertAlmostEqual(first[-1] - first[0], 40, delta=1.5)
        self.assertGreater(sum(n for (i, _u), n in g.spawned.items() if i == 1), sum(round(size * d.portion(1)) * times for _k, size, times in d.stages[0]["waves"]))

    def test_flow(self):
        """차례대로, 번갈아, 한꺼번에."""
        d = self.design()
        st = {"waves": [["ling", 5, 2], ["hydra", 3, 1, 0]], "gap": 1}
        got = {flow: [[(k, n) for k, n, _l in beat] for beat in d.beats({**st, "flow": flow})] for flow in ("order", "mix", "together")}
        self.assertEqual(got, {"order": [[("ling", 5)], [("ling", 5)], [("hydra", 3)]], "mix": [[("ling", 5)], [("hydra", 3)], [("ling", 5)]], "together": [[("ling", 5), ("hydra", 3)], [("ling", 5)]]})
        d = self.design(two_lanes)
        self.assertEqual(d.beats({**st, "flow": "mix"})[1], [("hydra", 3, 1), ("hydra", 3, 2)])

    def test_stuck_foe(self):
        """원본대로 마지막 한 마리까지 잡아야 넘어간다. give_up 을 적으면 그 시간 뒤에 남은 적을 치우고 넘어간다."""
        for more, result in (({}, {}), ({"give_up": 240}, {1: "Victory"})):
            d = self.short(change=lambda d, more=more: d["rules"].update(more))
            g = Game(d, [1])
            while len(g.history) < 1:
                g.run(limit=g.time + .5)
            g.units.append([FOE, d.name("ling"), "벽 틈", 0])
            g.run(limit=700)
            self.assertEqual(g.result, result)
            self.assertEqual(g.v(recipe.STAGE), len(d.stages) if result else 1)

    def test_box(self):
        """상자는 몇 가지든 되고, 꽝이면 빈손으로 자리만 뽑는다."""
        def change(d):
            box = next(s for s in d["sets"].values() if "random" in s)
            box["random"] = ["gun", "-", "-"]
        d = self.short(change=change)
        n = next(i for i, s in enumerate(d.halls[0]["sets"], 1) if "random" in d.sets[s])
        seen = collections.Counter()
        for seed in range(12):
            g = Game(d, [1], seed=seed, choose=lambda g, p: n)
            while len(g.history) < 1:
                g.run(limit=g.time + .5)
            self.assertEqual(sorted(g.history[0]), [0] * (d.n - 1) + [1])
            got = len(g.troops[g.history[0].index(1) + 1])
            seen[got] += 1
            self.assertEqual(any(t == d.line("box_none") for _p, t, _w in g.said), not got)        # 꽝이면 꽝이라고 알린다
        self.assertEqual(set(seen), {0, sum(d.group("gun").values())})

    def test_no_box_eight_sets(self):
        """상자가 없어도 되고, 세트를 여덟 개까지 늘어놓을 수 있다."""
        def change(d):
            hall = d["halls"][0]
            hall["sets"] = ["gun", "fire", "wall", "siege", "ray", "phoenix", "cannon", "spike"]
            hall["beacons"] = [[4 + 3.4 * i, 14] for i in range(8)]
            hall["shows"] = [[4 + 3.4 * i, 10] for i in range(8)]
            for h in d["halls"]:
                h["sets"] = [s for s in h["sets"] if "random" not in d["sets"][s]]
                h["beacons"], h["shows"] = h["beacons"][:len(h["sets"])], h["shows"][:len(h["sets"])]
            d["sets"] = {k: v for k, v in d["sets"].items() if "random" not in v}
        d = self.short(change=change)
        self.assertEqual(d.faults.text(), "")
        g = Game(d, [1], choose=lambda g, p: 7 if g.v(recipe.STAGE) == 1 else 1)
        self.assertEqual(g.run().result, {1: "Victory"})
        names = recipe.Maker(d).names()
        self.assertEqual(names[STATS["194"]["name"]], d.say("name_set", n="1·6"))

    def test_hall_back_and_forth(self):
        """방을 번갈아 써도 된다."""
        d = self.short(5)
        d.stages[1] = {**d.stages[-1]}
        self.assertEqual([st["hall"] for st in d.stages][:3], [1, 2, 1])
        self.assertEqual(Game(d, [1, 2]).run().result, {1: "Victory", 2: "Victory"})

    def test_air(self):
        """공중 적은 그 방에 공중을 때리는 세트가 있을 때만 받는다."""
        def fly(d, hall=1):
            d["units"]["muta"] = {"id": 43, "hp": 60, "armor": 0, "hit": 6}
            d["units"]["goliath"]["hit_air"] = 20
            d["units"]["mojo"]["hit_air"] = 26
            d["stages"][0]["waves"] = [["muta", 6, 4]]
        d = self.design(fly)
        self.assertFalse([x for x in d.faults.rows if x[0] == "못 막음"])

        def ground_only(d):
            fly(d)
            d["halls"][0].update(sets=["fire", "wall2"], beacons=d["halls"][0]["beacons"][:2], shows=d["halls"][0]["shows"][:2])
            d["sets"]["wall2"] = {"units": {"zealot": 7}, "note": "붙어서 버팀"}
            for st in d["stages"]:
                if st["hall"] == 1:
                    st["answer"] = ["fire"] * 3
        with self.assertRaisesRegex(P.RecipeError, "공중을 때리는 세트가 없습니다"):
            self.design(ground_only)

    def test_sounds(self):
        d = self.short(change=lambda d: d.update(sounds={"fight": "sound\\Misc\\TRescue.wav"}))
        g = Game(d, [1]).run()
        self.assertEqual(len(g.heard), 2)

    def test_sight(self):
        """처음 보이는 넓이가 고른 대로 넓어진다. 어느 것이든 고르는 비콘과 지킬 곳은 보인다."""
        seen = []
        for sight in ("rooms", "seats", "lane", "all"):
            d = self.design(lambda d, sight=sight: (d["rules"].update(sight=sight), d.update(bend={"sight": "맵 전체를 보며 하는 놀이"})))
            eyes = recipe.Maker(d).eyes()
            seen.append(recipe.coverage([(x * 32, y * 32) for x, y in eyes], d.w, d.h))
            for at in d.cores + [b for h in d.halls for b in h["beacons"]] + [d.place["host"]["go"]]:
                self.assertLess(min(((x - at[0]) ** 2 + (y - at[1]) ** 2) ** .5 for x, y in eyes), recipe.SIGHT)
        self.assertEqual(seen, sorted(seen))
        self.assertGreater(seen[-1], .99)


def with_shop(d, **more):
    hall = d["halls"][0]
    goods = {"hall": 1, "tag": [28, 21]}
    d["options"] = {"shop": {"start": 100, "pay": 150, "items": [
        {"kind": "units", "name": "마린 셋", "price": 100, "units": {"marine": 3}, "beacon": [25, 21], "show": [28, 18], **goods},
        {"kind": "reroll", "name": "다시 뽑기", "price": 50, "beacon": [8, 21], "show": [6, 19], "hall": 1, "tag": [5, 21]},
        {"kind": "heal", "name": "수리", "price": 60, "amount": 100, "beacon": [12, 22], "show": [12, 24], "hall": 1, "tag": [9, 23]}],
        "text": {"bought": "\\x07${item}\\x02 \\x04${price}\\x02", "no_seat": "\\x06아직 자리가 없습니다.", "objective": "- 단계마다 \\x04${pay}\\x02 미네랄을 받습니다."}}}


class Shop(Triggers):
    def ready(self, g):
        while not (g.v(recipe.PHASE) == recipe.PREP and any(g.owner(k) for k in range(1, g.d.n + 1))):
            g.run(limit=g.time + .1)
        g.run(limit=g.time + .4)

    def test_buy(self):
        """산 부대는 뽑힌 자리로 가고 돈이 빠진다. 모자라면 아무 글 없이 그대로 서 있고, 돈이 모이면 바로 사진다."""
        d = self.short(3, change=with_shop)
        self.assertEqual(d.faults.text(), "")
        g = Game(d, [1], go=False)
        self.ready(g)
        k = next(k for k in range(1, d.n + 1) if g.owner(k))
        before = len(g.at(1, d.name("marine"), f"seat{k}"))
        for turn, want in ((1, 3), (2, 3)):
            for u in g.pickers(1):
                u[2] = "shop1"
            g.run(limit=g.time + .6)
            self.assertEqual(len(g.at(1, d.name("marine"), f"seat{k}")) - before, want)
            self.assertEqual(g.ore[1], 0)
        self.assertEqual([u[2] for u in g.pickers(1)], ["shop1"])
        g.ore[1] = 100
        g.run(limit=g.time + .6)
        self.assertEqual((len(g.at(1, d.name("marine"), f"seat{k}")) - before, g.ore[1]), (6, 0))
        self.assertEqual([u[2] for u in g.pickers(1)], ["hall1"])
        g.go = True
        while g.v(recipe.STAGE) < 2:
            g.run(limit=g.time + .5)
        self.assertEqual(g.ore[1], 150)
        self.assertEqual(g.run().result, {1: "Victory"})

    def test_reroll(self):
        """다시 뽑으면 부대가 함께 옮겨 가고, 앞 자리는 비고, 자리는 하나만 갖는다."""
        d, moved = self.short(3, change=with_shop), set()
        for seed in range(8):
            g = Game(d, [1], go=False, seed=seed)
            self.ready(g)
            g.run(limit=g.time + .3)
            old = next(k for k in range(1, d.n + 1) if g.owner(k))
            men = len([u for u in g.units if u[0] == 1 and u[2] == f"seat{old}" and u[1] != "Map Revealer"])
            for u in g.pickers(1):
                u[2] = "shop2"
            g.run(limit=g.time + 2)
            now = [k for k in range(1, d.n + 1) if g.owner(k)]
            self.assertEqual(len(now), 1)
            self.assertEqual(len([u for u in g.units if u[0] == 1 and u[2] == f"seat{now[0]}" and u[1] != "Map Revealer"]), men)
            self.assertEqual((g.ore[1], g.share(1), g.v(recipe.PICK, 1)), (50, 0, 0))
            moved.add(now[0] != old)
        self.assertIn(True, moved)

    def test_no_seat_yet(self):
        d = self.short(3, change=with_shop)
        g = Game(d, [1], go=False, choose=lambda g, p: None)
        while g.v(recipe.PHASE) != recipe.PREP or not g.pickers(1):
            g.run(limit=g.time + .1)
        for u in g.pickers(1):
            u[2] = "shop2"
        g.run(limit=g.time + .4)
        self.assertEqual(g.ore[1], 100)
        self.assertTrue([t for _p, t, _w in g.said if "아직 자리가" in t])

    def test_price_tags(self):
        """비콘마다 값만큼 남은 미네랄이 5타일 안에 놓인다."""
        d = self.design(with_shop)
        maker = recipe.Maker(d)
        tags = [(x, y) for unit, x, y, _o in maker.units() if unit == recipe.PRICE]
        self.assertEqual(len(tags), 3)

    def test_refused(self):
        bad = self.path(lambda d: (with_shop(d), d["options"]["shop"]["items"][0].pop("units")))
        with self.assertRaisesRegex(P.RecipeError, "options.shop.items.1.units"):
            P.Design(bad, STATS)


class Dodging(Triggers):
    """원본의 폭탄 피하기."""

    def start(self, people=(1,), stage=3, sure=False, **more):
        """그 단계의 고르는 시간까지 가서 도전 비콘을 밟는다. sure 면 상이 꼭 나온다."""
        d = self.short(4, **more)
        if sure:
            d.dodge.o["prizes"] = [next(s for s in d.dodge.o["prizes"] if s != "-")] * 2
        d.dodge.o["from"] = 3
        g = Game(d, people, choose=lambda g, p: None if g.v(recipe.STAGE) == stage and p == 1 else 1, go=False)
        while not (g.v(recipe.PHASE) == recipe.PREP and g.v(recipe.STAGE) == stage and g.v(recipe.SAW, 1)):
            g.go = g.v(recipe.STAGE) < stage
            g.run(limit=g.time + .2)
        g.go = False
        hall = d.stages[stage - 1]["hall"]
        door = next(i for i, row in enumerate(d.dodge.o["doors"], 1) if row[0] == hall)
        for u in g.pickers(1):
            u[2] = f"door{door}"
        g.run(limit=g.time + .4)
        return d, g

    def runner(self, d, g):
        return g.at(1, d.name("runner"))

    def test_too_early(self):
        d, g = self.start(stage=2)
        self.assertFalse(self.runner(d, g))
        self.assertTrue([t for _p, t, _w in g.said if t == d.line("dodge_early")])
        self.assertEqual(g.share(1), 1)

    def test_win_and_lose(self):
        """건너면 상이 나와 자리까지 뽑힌다. 꽝도 나온다. 죽으면 그 단계는 부대가 없고 다음 단계에는 다시 고른다."""
        seen = set()
        for seed in range(12):
            d, g = self.start()
            g.rng.seed(seed)
            self.assertEqual((len(self.runner(d, g)), g.share(1)), (1, 0))
            self.assertEqual(self.runner(d, g)[0][2], "run")
            g.runs[1] = (3, "goal")
            g.run(limit=g.time + 5)
            self.assertFalse(self.runner(d, g))
            mine = [k for k in range(1, d.n + 1) if g.owner(k)]
            got = sorted(u[1] for u in g.units if u[0] == 1 and u[2].startswith("seat") and u[1] != "Map Revealer")
            sets = {tuple(sorted(d.name(k) for k, n in d.group(s).items() for _ in range(n))) for s in d.dodge.o["prizes"] if s != "-"}
            self.assertTrue(tuple(got) in sets and len(mine) == 1 or not got and not mine, (got, mine))
            self.assertEqual((g.share(1), g.v(recipe.PICK, 1), g.v(recipe.RUN, 1)), (0, 0, 0))
            seen.add(bool(got))
        self.assertEqual(seen, {True, False})
        d, g = self.start()
        while self.runner(d, g):
            self.runner(d, g)[0][2] = "bomb1"             # 터질 때까지 그 칸에 서 있는다
            g.run(limit=g.time + .1)
        self.assertTrue([t for _p, t, _w in g.said if t == d.line("dodge_die")])
        self.assertFalse(any(g.owner(k) for k in range(1, d.n + 1)))
        g.go = True
        self.assertEqual(g.run().result, {1: "Victory"})
        self.assertEqual(sorted(g.history[-1]), [0] * (d.n - 1) + [1])

    def test_late_prize(self):
        """싸움이 시작된 뒤나 다음 단계에 건너도 그때 부대가 나와 싸움에 낀다. 자리가 모두 찼으면 이미 가진 자리로 간다."""
        d, g = self.start(people=(1, 2), sure=True)
        g.captains(1)[0][2] = "go"
        g.run(limit=g.time + 1)
        self.assertEqual(g.v(recipe.PHASE), recipe.FIGHT)
        self.assertTrue(self.runner(d, g))
        g.runs[1] = (0, "goal")
        g.run(limit=g.time + 2)
        self.assertEqual(sum(g.owner(k) == 1 for k in range(1, d.n + 1)), 1)
        g.go = True
        self.assertEqual(g.run().result, {1: "Victory", 2: "Victory"})

    def test_everyone_at_once(self):
        """모든 자리가 찬 뒤 상을 받아도 멈추지 않는다."""
        d, g = self.start(people=(1, 2, 3, 4), sure=True, change=four)
        for u in g.pickers(1):
            u[2] = "hall1"
        g.captains(1)[0][2] = "go"
        g.run(limit=g.time + 1)
        g.go, g.choose = True, lambda g, p: 1
        while g.v(recipe.STAGE) < 4 or g.v(recipe.PHASE) != recipe.FIGHT:
            g.run(limit=g.time + .5)
        self.assertEqual(sorted(g.history[-1]), [1, 2, 3, 4])
        self.assertTrue(self.runner(d, g))                 # 단계가 넘어가도 계속 달린다
        g.runs[1] = (0, "goal")
        g.run(limit=g.time + 2)
        self.assertEqual((g.share(1), g.v(recipe.PICK, 1)), (0, 0))
        self.assertEqual(g.run().result, {p: "Victory" for p in (1, 2, 3, 4)})

    def test_beats(self):
        """정한 차례대로 정한 사이를 두고 터지고, 그 단계 전에는 안 터진다."""
        d = self.short(4)
        text = recipe.Maker(d).triggers()
        for b, zones in enumerate(d.dodge.o["beats"]):
            for z in zones:
                self.assertIn(f'"bomb{z}")', text)
        g = Game(d, [1]).run()
        self.assertEqual(g.result, {1: "Victory"})
        self.assertFalse(g.at(7, STATS[str(d.dodge.o["bomb"])]["name"]))

    def test_refused(self):
        for change, word in ((lambda d: d["dodge"].update(runner="ling"), "dodge.runner"), (lambda d: d["dodge"].update(beats=[[99]]), "dodge.beats"),
                             (lambda d: d["dodge"].update(prizes=["box1", "-"]), "dodge.prizes")):
            with self.assertRaisesRegex(P.RecipeError, word):
                self.design(change)
        with self.assertRaisesRegex(P.RecipeError, "bend.dodge"):
            self.design(lambda d: [d.pop("dodge"), d["units"].pop("runner")])


class Original(Triggers):
    """원본에서 온 나머지: 마나, 리버 탄, 핵, 숨은 유닛, 상자가 보내는 방."""

    def test_refill_and_loads(self):
        text = recipe.Maker(self.design()).triggers()
        for place in ("camp", "front1", "back1"):
            self.assertIn(f'Modify Unit Energy("Current Player", "Men", 100, 0, "{place}")', text)
        self.assertIn('Modify Unit Hanger Count("Current Player", "Protoss Reaver", 10, 0, "Anywhere")', text)
        self.assertNotIn('100, 0, "front1")', recipe.Maker(self.design(lambda d: d["rules"].update(refill=False))).triggers())

    def test_foes_see_hidden(self):
        see = lambda d: [t for t in parse(recipe.Maker(d).triggers()) if t[0] == [8] and any(n == "Run AI Script" for n, _a in t[2])]
        self.assertTrue(see(self.design()))
        self.assertFalse(see(self.design(lambda d: d["rules"].update(blind=True))))

    def test_nuke(self):
        """고스트가 있으면 사람마다 무적 사일로와, 핵까지 만들 인구가 있다."""
        source = next(p for p in EXAMPLES if "lava-bridge" in p)
        d = self.design(source=source)
        units = recipe.Maker(d).units()
        for p in range(1, d.people + 1):
            self.assertEqual(sum(u == recipe.SILO and o == p for u, _x, _y, o in units), 1)
            room = 8 * sum(u == recipe.DEPOT and o == p for u, _x, _y, o in units)
            most = max(sum(n * STATS[str(d.units[k]["id"])]["supply"] / 2 for k, n in d.group(s).items() if d.units[k]["id"] < 35) for s in d.sets)
            self.assertGreaterEqual(room, most + 8)
        d = self.design(lambda d: (d["rules"].update(nuke=False), d["places"].pop("silos"), d["theme"].pop("nuke")), source=source)
        self.assertFalse([u for u in recipe.Maker(d).units() if u[0] == recipe.SILO])
        with self.assertRaisesRegex(P.RecipeError, "places.silos"):
            self.design(lambda d: d["places"].pop("silos"), source=source)

    def test_sent_to_other_hall(self):
        """상자가 다른 방으로 보내면 거기서 다시 고른다."""
        d = self.short(change=lambda d: d["sets"]["box1"].update(random=["@2", "@2"]))
        n = d.halls[0]["sets"].index("box1") + 1
        g = Game(d, [1], go=False, choose=lambda g, p: n)
        while not any(u[2] == "hall2" for u in g.pickers(1)):
            g.run(limit=g.time + .2)
        self.assertEqual((g.share(1), g.v(recipe.PICK, 1)), (1, 0))
        g.pickers(1)[0][2], g.choose = "pick2_1", lambda g, p: None
        g.run(limit=g.time + 2)
        k = next(k for k in range(1, d.n + 1) if g.owner(k))
        self.assertEqual(sorted(u[1] for u in g.units if u[2] == f"seat{k}"), sorted(d.name(key) for key, c in d.group(d.halls[1]["sets"][0]).items() for _ in range(c)))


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
        self.refuse(lambda d: d["units"]["marine"].update(id=27), "units.marine.id", "트리거로 만들 수 없습니다")
        self.refuse(lambda d: d["units"]["marine"].pop("hit"), "units.marine.hit")

    def test_nameless(self):
        """꽝을 알리는 글이 없거나, 나온 것의 이름이 빈칸이 되면 거절한다."""
        self.refuse(lambda d: d["theme"].pop("box_none"), "theme.box_none")
        self.refuse(lambda d: d["units"]["marine"].update(name=" "), "units.marine.name")
        self.refuse(lambda d: d["units"]["marine"].update(name="\\x04 \\x02"), "units.marine.name")
        self.refuse(lambda d: d["sets"]["gun"].update(units={}), "sets.gun")
        self.refuse(lambda d: d["sets"]["gun"].update(units={"marine": 0}), "sets.gun")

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
        self.refuse(lambda d: d["stages"][0].update(answer=["gun"]), "stages.1.answer")
        self.refuse(lambda d: d["stages"][0].update(waves=[["ling", 40, 30]]), "엔진 한계")
        self.refuse(lambda d: d["stages"][0].update(waves=[["ling", 5, 3, 2]]), "stages.1.waves", "길 번호")
        self.refuse(lambda d: d["rules"].update(picks=2), "rules.people", "자리가 12개")
        self.refuse(lambda d: d["rules"].update(party=0), "rules.party")
        self.refuse(lambda d: (d["rules"].update(guard="leaks"), d["theme"].update(lives="남은 수")), "rules.leaks")
        self.refuse(lambda d: d["rules"].update(usual=4), "rules.usual")
        self.refuse(lambda d: d["rules"].update(sight="all"), "rules.sight", "bend.sight")
        self.refuse(lambda d: d["rules"]["modes"][0].update(target="hell"), "rules.modes.1.target")
        self.refuse(lambda d: d["rules"]["modes"][0].update(walls=[3]), "rules.modes.1.walls")
        self.refuse(lambda d: d["stages"][0].update(hold=30), "빠진 칸", "theme.hold")
        self.refuse(lambda d: d.update(bend={"fun": "그냥 하고 싶어서"}), "bend.fun")
        self.refuse(lambda d: d["places"]["seats"][1].update(at=[46, 39.5]), "places.seats.2.at", "띄우세요")

    def test_crowd(self):
        for bad in ([.5, 1], [.3, .5, .4, .8, .9, 1], [.2, .3, .4, .5, .6, .7]):
            self.refuse(lambda d, bad=bad: d["rules"].update(crowd=bad), "rules.crowd")
        self.refuse(lambda d: d["rules"].update(headcount=False), "rules.crowd", "쓰이지 않습니다")
        self.refuse(lambda d: d["rules"].update(fill=True), "모르는 칸", "rules.fill")
        self.assertIn("인원 보정이 켜져", self.design().faults.told())

    def test_empty_slots(self):
        """인원을 안 적으면 앉을 수 있는 만큼 앉고, 자리를 남기려면 까닭을 적어야 한다."""
        for path in EXAMPLES:
            self.assertEqual((P.Design(path, STATS).people, "people" in P.load(path)["rules"]), (P.PEOPLE, False))
        self.assertEqual(self.design().party, 3)
        name = self.path()
        data = P.load(name)
        data["rules"]["people"] = 5
        data["rules"].pop("crowd")
        with open(name, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        with self.assertRaisesRegex(P.RecipeError, r"사람 자리를 1개 남깁니다.*bend\.people"):
            P.Design(name, STATS)
        d = self.design(lambda d: fit(d, 5, party=3))
        self.assertEqual(d.people, 5)
        self.assertIn("풀어 둔 검사 people", d.faults.told())

    def test_taste_is_told(self):
        """취향은 거절하지 않고 알리기만 한다: 앞이 고비인 진행, 상자가 없는 것, 한 종류만 오는 것, 정답에 없는 세트."""
        def change(d):
            d["stages"][1]["waves"] = [["ultra", 10, 6]]
            d["sets"] = {k: v for k, v in d["sets"].items() if "random" not in v}
            for h in d["halls"]:
                h["sets"], h["beacons"], h["shows"] = h["sets"][:4], h["beacons"][:4], h["shows"][:4]
            for st in d["stages"][2:]:
                st["waves"] = [["ling", 20, 5]]
            del d["units"]["bat"], d["units"]["hydra"]
        d = self.design(change)
        self.assertEqual(d.faults.text(), "")
        self.assertIn("2단계가 가장 큽니다", d.faults.told())
        self.assertIn("같은 종류", d.faults.told())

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
        d = P.Design(self.path(lambda d: (d["theme"].update(title="다른 이름"), d.update(bend={"copy": "먼저 만든 것과 비슷하게 해 달라고 함"}))), STATS)
        self.assertEqual(d.faults.text(), "")
        self.assertIn("풀어 둔 검사 copy", d.faults.told())

    def terrain(self, more="", change=None, source=FIRST):
        """지형 파일 끝에 붓질을 더해 지형만 검사한다."""
        path = self.path(change, source)
        with open(os.path.join(os.path.dirname(path), "terrain.py"), "a", encoding="utf-8") as f:
            f.write(more)
        d, faults = P.Design(path, STATS), P.Faults()
        cli, trims = ground.build(d, os.path.join(os.path.dirname(path), "t.scx"), recipe.install())
        ground.check(cli, d, trims, faults)
        return faults.text() + faults.told()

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

    def test_short_cut(self):
        """보낸 길보다 짧은 길이 있으면 적이 그리로 간다. via 로 돌리라고 알린다."""
        text = self.terrain("""

_draw = draw


def draw(g):
    _draw(g)
    g.paint("Dirt", g.road([[66, 40], [66, 76]], 8, .2))
""")
        self.assertIn("via", text)

    def test_sample_on_cliff(self):
        """견본 묶음의 가운데가 땅이어도 맨 가의 유닛이 벼랑에 걸치면 거절한다. 게임이 시작할 때 "유닛을 놓을 수 없다" 는 글을 띄운다."""
        snow = os.path.join(os.path.dirname(os.path.dirname(FIRST)), "snow-exit", "design.json")
        self.assertNotIn("shows", self.terrain(source=snow))
        self.assertIn("halls.1.shows", self.terrain(source=snow, change=lambda d: d["halls"][0]["shows"].__setitem__(0, [70.1, 87.7])))

    def test_flat(self):
        text = self.terrain("""

def draw(g):
    g.paint("Dirt", lambda x, y: 1)
""")
        self.assertIn("가지뿐입니다", text)
        self.assertIn("[새는 곳]", text)


class Change(Triggers):
    """유닛을 바꾸고 더 얹는다."""

    def test_every_unit(self):
        """목록에 있는 유닛은 모두 그 쪽에서 쓸 수 있다."""
        base = P.load(FIRST)
        us = next(iter(next(s["units"] for s in base["sets"].values() if "units" in s)))
        foe = max({w[0] for s in base["stages"] for w in s["waves"]}, key=lambda k: -base["units"][k]["hp"])
        used = {u["id"] for u in base["units"].values()}
        gun = lambda i: STATS[str(P.CHILD[i][0] if i in P.CHILD else i)]["ground_weapon"]
        guns = {gun(u["id"]) for k, u in base["units"].items() if k != us} - {P.NONE}
        for unit, row in P.CATALOG["units"].items():
            for side, key in (("us", us), ("foe", foe), ("picker", "picker"), ("core", "core"), ("wall", "wall")):
                if side in row["side"] and int(unit) not in used and not (side == "us" and gun(int(unit)) in guns):     # 같은 무기는 함께 못 쓴다
                    with self.subTest(unit=row["name"], side=side):
                        up = lambda d: (d["units"]["goliath"].update(hit_air=20), d["units"]["mojo"].update(hit_air=26))
                        calm = lambda d: d["rules"].update(nuke=False)                     # 고스트를 넣으면 사일로 자리나 이것이 있어야 한다
                        d = self.design(up if STATS[unit]["flyer"] else calm if int(unit) in P.GHOSTS else None, cast={key: unit})
                        bad = [r for r in d.faults.rows if r[0] == "유닛" and "같은" not in r[2]]
                        self.assertEqual(bad, [])
                        maker = recipe.Maker(d)
                        self.assertIn(d.name(key), maker.triggers())
                        maker.briefing()

    def test_never(self):
        """게임이 못 쓰는 유닛과, 그 자리에서 놀이가 안 되는 유닛은 까닭과 함께 거절한다."""
        for key, unit, word in (("marine", 87, "트리거로 만들 수 없습니다"), ("marine", 4, "포탑만"), ("marine", 162, "options.build"), ("marine", 30, "펴지 않은"), ("ling", 13, "걷지 못합니다"), ("ling", 146, "건물이라"),
                                ("picker", 11, "다른 방의 비콘"), ("picker", 89, "돌아다녀"), ("picker", 40, "저절로 죽어"), ("core", 176, "부서지지 않습니다"), ("core", 0, "벗어나면"), ("wall", 59, "공중에 떠"), ("wall", 15, "비켜"), ("wall", 214, "시작 자리")):
            with self.subTest(key=key, unit=unit), self.assertRaisesRegex(P.RecipeError, f"units.{key}.id.*{word}"):
                self.design(cast={key: str(unit)})

    def test_harmless_foes(self):
        """라이프를 못 때리는 적: 라이프가 잡을 수 있으면 섞어 쓸 수 있고, 아니면 단계가 안 끝나므로 거절한다. 그런 적뿐이면 질 수가 없다."""
        d = self.design(cast={"bat": "Protoss High Templar"})
        self.assertIn("마법으로 싸웁니다", d.faults.told())
        with self.assertRaisesRegex(P.RecipeError, r"\[못 끝남\].*\n.*leaks"):
            self.design(lambda d: d["units"]["core"].update(id=154) or d["units"]["core"].pop("hit"), cast={"bat": "Protoss High Templar"})
        with self.assertRaisesRegex(P.RecipeError, "질 수 없음"):
            self.design(cast={"ling": "Protoss High Templar"})

    def test_hidden_and_loaded_foes(self):
        """늘 숨은 적이 나오면 사람들이 적의 시야를 나눠 받고, 탄을 쓰는 적은 트리거가 탄을 채운다. 없으면 그런 트리거도 없다."""
        plain = recipe.Maker(self.design()).triggers()
        self.assertFalse(re.search(r'"\+Vi7"|Modify Unit Hanger Count\("Player 8"', plain))
        d = self.design(lambda d: (d["units"]["goliath"].update(hit_air=20), d["units"]["mojo"].update(hit_air=26)), cast={"bat": "75", "ultra": "Protoss Carrier"})
        text = recipe.Maker(d).triggers()
        self.assertIn('Modify Unit Hanger Count("Player 8", "Protoss Carrier", 8', text)
        see = [t for t in parse(text) if any(n == "Run AI Script" and a == ["+Vi7"] for n, a in t[2])]
        self.assertEqual([t[0] for t in see], [[1, 2, 3, 4, 5, 6, 7]])

    def test_spare_names(self):
        """변수로 쓰는 건물이 그 칸의 주인에게 진짜로 있으면 다른 이름을 쓴다. 주인이 다르면 그대로다."""
        for core, name in ((159, "Protoss Observatory"), (107, "Terran Comsat Station")):
            d = self.design(lambda d, core=core: d["units"]["core"].update(id=core) or d["units"]["core"].pop("hit"))
            text = recipe.Maker(d).triggers()
            self.assertNotIn(f'Deaths("Player 7", "{name}"', text)
            plain = recipe.Maker(self.design()).triggers()
            self.assertEqual(text.count("Deaths("), plain.count("Deaths("))
            used = lambda t: {(w, n) for w, n in re.findall(r'Deaths\("([^"]+)", "([^"]+)"', t)}
            self.assertEqual(len(used(text)), len(used(plain)))
        self.assertIn('Deaths("Player 8", "Terran Bunker"', recipe.Maker(self.design(add=[BUILD])).triggers())

    def test_rebuilt_with_other_units(self):
        """거절되던 유닛으로 자리를 모두 바꾼 맵이 나오고, 저장된 맵에 그 유닛이 들어 있다."""
        lava = next(p for p in EXAMPLES if "lava-bridge" in p)

        def one(d):                                      # 고르는 유닛, 라이프, 바리케이드, 표시, SCV 와 터렛
            d["units"]["picker"].update(id=67)
            d["units"]["core"].update(id=159, name="관측소")
            d["units"]["core"].pop("hit")
            d["units"]["wall"].update(id=156, name="수정탑")
            d["places"]["marker"] = 218
            d["options"] = P.load(BUILD)["options"]
            job = d["options"]["build"]
            job["work"].update(id=124, name="터렛", hit_air=30)

        def two(d):                                      # 적: 탄을 쓰는 것, 숨은 것, 막는 쪽: 저글링
            d["units"]["goon"].update(id=83, name="적 리버", hit=40)
            d["units"]["zeal"].update(id=75, name="적 제라툴", hit=20)
            d["units"]["ling"].update(id=65, name="적 질럿")
            d["units"]["hydra"].update(id=37, name="우리 저글링", hit=5)
        for change, source, want in ((one, FIRST, {159: 7, 156: 7}), (two, lava, {})):
            with self.subTest(change=change.__name__):
                d, out = self.design(change, source), os.path.join(self.dir.name, change.__name__ + ".scx")
                self.assertEqual(d.faults.text(), "")
                recipe.build(d, out, judge=False)
                chk = out + ".chk"
                subprocess.run([scmap.find_cli(), "chk", out, chk], check=True, capture_output=True)
                with open(chk, "rb") as f:
                    s = dict(recipe.read_sections(f.read()))
                there = {(int.from_bytes(s["UNIT"][o + 8:o + 10], "little"), s["UNIT"][o + 16] + 1) for o in range(0, len(s["UNIT"]), 36)}
                for unit, owner in want.items():
                    self.assertIn((unit, owner), there)
                text = scmap.Cli(out).trigger_text()
                for key in [k for k in d.units if k not in ("core", "wall") and d.units[k]["id"] != P.load(source)["units"].get(k, {}).get("id")]:       # 바꾼 것
                    self.assertRegex(text, re.escape(d.name(key)), key)
                for key, unit in d.units.items():        # 능력치와 이름도 그 유닛에 적혔다
                    self.assertEqual(int.from_bytes(s["UNIx"][228 + unit["id"] * 4:232 + unit["id"] * 4], "little"), unit["hp"] * 256, key)
                people = range(1, d.people + 1)
                g = Game(d, people)
                self.assertEqual(g.run().result, {p: "Victory" for p in people})

    def test_no_eud(self):
        for path in EXAMPLES:
            text = recipe.Maker(P.Design(path, STATS)).triggers()
            self.assertFalse(re.search(r"Memory|EUD|Player 1[3-9]|Player [2-9]\d", text))
            for name in re.findall(r"\S+\.wav", text):
                self.assertTrue(name.startswith('WAV("sound\\\\'), name)           # 스타에 원래 있는 소리만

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
            for m in d["rules"]["modes"]:
                m.update(name="◆" + m["name"], say="◆" + m["say"])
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

    def test_every_example(self):
        """예시마다 맵을 만들어, 값 미네랄의 양, 시야 공유, 가리개, 처음 보이는 넓이를 저장된 맵에서 본다."""
        for path in EXAMPLES[2:]:
            with self.subTest(path=path):
                d, out = P.Design(path, STATS), os.path.join(self.dir.name, "e.scx")
                report = recipe.build(d, out, judge=False)
                chk = os.path.join(self.dir.name, "e.chk")
                subprocess.run([scmap.find_cli(), "chk", out, chk], check=True, capture_output=True)
                with open(chk, "rb") as f:
                    s = dict(recipe.read_sections(f.read()))
                word = lambda o, at, n: int.from_bytes(s["UNIT"][o + at:o + at + n], "little")
                tags = [(word(o, 20, 4), word(o, 14, 2) & 16) for o in range(0, len(s["UNIT"]), 36) if word(o, 8, 2) == recipe.PRICE]
                self.assertEqual(tags, [(it["price"], 16) for it in d.shop.items] if d.shop else [])
                self.assertEqual(set(s["MASK"]), {255})
                self.assertEqual([s["FORC"][16 + i] & 14 for i in range(3)], [14, 0, 0])
                self.assertAlmostEqual(recipe.first_sight(s, STATS), report["seen"], delta=.02)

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
        self.assertIn("이길 확률이 100%입니다", self.judge(lambda d: (self.scale(.3)(d), [m.update(target="brutal") for m in d["rules"]["modes"]])))

    def test_too_hard(self):
        text = self.judge(self.scale(2.2))
        self.assertIn("[난이도]", text)
        self.assertIn("rules.modes.1", text)

    def test_other_units_are_judged_too(self):
        """처음 쓰는 유닛도 똑같이 잰다: 적 리버·제라툴·자폭하는 것, 쏘는 바리케이드, 못 때리는 적."""
        def change(d):
            d["units"]["bat"].update(id=83, name="적 리버", hit=40)
            d["sets"]["reaver"]["units"] = {"zealot": 3}
            del d["units"]["reaver"]
            d["units"]["ultra"].update(id=50, name="자폭병", hit=200)
            d["units"]["hydra"].update(id=75, name="적 제라툴", hit=20)
            d["units"]["core"].update(id=162, name="꺼진 캐논", hit=20)
            d["units"]["wall"].update(id=146, name="쏘는 바리케이드", hit=20)
            d["units"]["healer"] = {"id": 67, "name": "구경꾼", "hp": 40, "armor": 0}
            d["rules"].update(guard="leaks", leaks=60)
            d["theme"]["lives"] = "남은 수"
            d["stages"][0]["waves"].append(["healer", 2, 1])
        d, faults = self.design(change), P.Faults()
        self.assertEqual(d.faults.text(), "")
        self.assertIn("파일런이 없어 꺼져", d.faults.told())
        report = balance.judge(d, self.grid, faults, games=2)
        self.assertIn("| 1 |", report["table"])
        field = balance.Field(d, self.grid)
        self.assertEqual((field.kinds["core"]["gun"], field.kinds["wall"]["gun"], field.kinds["healer"]["gun"]), (False, True, False))

    def test_one_set_wins(self):
        def change(d):
            for s in d["sets"].values():
                if "units" in s:
                    s["units"] = {k: min(20, n * 3) for k, n in s["units"].items()}
        self.assertIn("[고를 까닭]", self.judge(change))


PHRASES = {}


def phrase(words):
    def keep(change):
        PHRASES[words] = change
        return change
    return keep


@phrase("양쪽에서 몰려오게 하고 건물 두 개를 지키게 해 줘")
def _(d):
    two_lanes(d)


@phrase("건물 말고, 서른 마리 넘게 놓치면 지는 걸로")
def _(d):
    d["rules"].update(guard="leaks", leaks=30)
    d["theme"]["lives"] = "놓쳐도 되는 수"


@phrase("마지막에 보스 한 마리만 나오게")
def _(d):
    d["units"]["ultra"].update(name="대왕 울트라", hp=9000)
    d["stages"][-1].update(waves=[["ultra", 1, 1]])


@phrase("다섯 단계로 짧게")
def _(d):
    d["stages"] = d["stages"][:2] + d["stages"][-3:]
    pass


@phrase("난이도 고르는 건 빼 줘")
def _(d):
    d["rules"].update(modes=[{**d["rules"]["modes"][1], "walls": [1, 2]}], usual=1)
    del d["rules"]["lobby"], d["places"]["host"]["modes"]


@phrase("아주 어려움도 넣고, 그때는 적이 두 배로")
def _(d):
    d["rules"]["modes"].append({"name": "지옥", "say": "\\x06지옥\\x02입니다.", "life": 30, "walls": [], "more": 1.25, "target": "brutal"})
    d["places"]["host"]["modes"].append([88, 11])


@phrase("랜덤 상자 없이 실력으로만")
def _(d):
    d["sets"] = {k: v for k, v in d["sets"].items() if "random" not in v}
    for h in d["halls"]:
        h["sets"], h["beacons"], h["shows"] = h["sets"][:4], h["beacons"][:4], h["shows"][:4]


@phrase("뮤탈이 섞여 오게")
def _(d):
    d["units"]["muta"] = {"id": 43, "hp": 60, "armor": 0, "hit": 6}
    d["units"]["goliath"]["hit_air"] = 20
    d["units"]["mojo"]["hit_air"] = 26
    d["stages"][2]["waves"].append(["muta", 5, 3])
    d["stages"][2]["flow"] = "mix"


@phrase("다 잡는 거 말고 시간만 버티면 되게")
def _(d):
    for st in d["stages"]:
        st["hold"] = 30
    d["theme"]["hold"] = "\\x03${seconds}\\x02만 버티세요."


@phrase("둘이서 두 자리씩 맡게")
def _(d):
    fit(d, 2, 2, 2)


@phrase("단계 깰 때마다 돈 주고, 자리도 돈 내고 다시 뽑게")
def _(d):
    with_shop(d)


@phrase("혼자 해도 적이 똑같이 많이 나오게")
def _(d):
    d["rules"]["headcount"] = False
    d["rules"].pop("crowd", None)


class Phrases(Triggers):
    def test_all(self):
        """사용자가 할 법한 말. 코드를 안 고치고 설계만 바꿔서 끝까지 돌아간다."""
        for words, change in PHRASES.items():
            with self.subTest(words=words):
                d = self.design(change)
                self.assertEqual(d.faults.text(), "")
                people = range(1, d.people + 1)
                g = Game(d, people, mode=len(d.modes), kill=1.0).run(limit=2500)
                self.assertEqual(g.result, {p: "Victory" for p in people})
                self.assertEqual(g.ignored, {})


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
        for people in ([1], [1, 2, 3, 4, 5, 6]):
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
        whole = [recipe.PHASE, recipe.STAGE, recipe.WAVE, recipe.TICK, recipe.HOST, recipe.MODE, recipe.BUSY, recipe.LOST, recipe.DONE, recipe.MOVE, recipe.ORDER, recipe.ALERT, recipe.HEADS, recipe.KIND]
        used = [*whole, *recipe.MAN, *recipe.SPOT]
        self.assertEqual(len(used), len(set(used)))
        self.assertLessEqual(set(used), {u["name"] for u in STATS.values()})
        self.assertFalse(set(used) & {STATS[i]["name"] for i, row in P.CATALOG["units"].items()})
        self.assertEqual(before.count("Wait("), after.count("Wait("))
        self.assertFalse(re.search(r"Memory|EUD|Player 1[3-9]|Player [2-9]\d|Set Doodad State", after))
        extra = set(built.d.locations()) - set(plain.d.locations())
        self.assertEqual(extra, {f"{k}{p}" for k in ("site", "pad") for p in range(1, plain.d.people + 1)})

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
        self.refuse(lambda d, b: b["work"].update(id=162), "work.id", "벙커", "파일런 힘")
        self.refuse(lambda d, b: b.update(repair=100), "options.build.repair")
        self.refuse(lambda d, b: (b["worker"].update(id=64), b["work"].update(id=156)), "수리를 못 합니다")
        self.refuse(lambda d, b: b["sets"].update(nope=b["sets"]["siege"]), "sets.nope")
        self.refuse(lambda d, b: b["sets"].update(box1=b["sets"]["siege"]), "sets.box1")
        self.refuse(lambda d, b: b["sets"]["siege"]["units"].update(nope=1), "units.nope")
        self.refuse(lambda d, b: d["units"].update(worker=d["units"]["marine"]), "units.worker")
        self.refuse(lambda d, b: b["sets"]["siege"].update(units={"tank": 3}), "들어갈 유닛이 0기")

    def test_choice(self):
        """고민이 없어지는 배치는 거절한다."""
        self.refuse(lambda d, b: (self.timer(d), b["sets"].update(gun=b["sets"]["siege"])), "첫 세트")
        self.refuse(lambda d, b: b["sets"].update({k: b["sets"]["siege"] for k in d["halls"][0]["sets"] if "units" in d["sets"][k]}), "모두 일꾼")

    def test_time(self):
        self.refuse(lambda d, b: (self.timer(d), b.update(limit=4)), "준비 시간", "options.build.work.seconds")

    def test_drone(self):
        """드론은 해처리를 짓고 그것이 성큰으로 바뀐다. 건물로 변하므로 한 채뿐이고, 쏘는 건물은 피해를 적어야 한다. 라이프와 같은 건물은 못 쓴다."""
        def drone(d, b, **more):
            b["worker"].update(id=41, name="드론")
            b["work"].update({"id": 143, "name": "콜로니", **more})
            b.pop("repair")
        self.refuse(lambda d, b: (drone(d, b), b.update(limit=2)), "options.build.limit", "한 채만")
        self.refuse(lambda d, b: drone(d, b, id=146, hit=30), "options.build.work.id", "units.core")
        self.refuse(lambda d, b: b["work"].update(id=124), "options.build.work.hit_air")
        self.refuse(lambda d, b: b["work"].update(hit=5), "options.build.work.hit", "지우세요")

        def change(d):
            d["options"] = P.load(BUILD)["options"]
            d["units"]["core"].update(id=154)
            d["units"]["core"].pop("hit")
            drone(d, d["options"]["build"], id=146, hit=30)
        d = self.design(change)
        self.assertEqual(d.faults.text(), "")
        self.assertEqual((d.name("frame"), d.name("work"), d.build.w, d.build.h), ("Zerg Hatchery", "Zerg Sunken Colony", 4, 3))
        text = recipe.Maker(d).triggers()
        self.assertIn('Create Unit("Current Player", "Zerg Sunken Colony", 1, "site1")', text)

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
        """한도는 사람마다다. 한 사람이 여러 자리에 일꾼이 있어도 한도만큼만 짓는다."""
        count = lambda who: sum(bool(u.cells) for u in balance.Fight(self.field, self.made.stages[2], [("siege", w, {}) for w in who], balance.SKILL["party"], 1, where="front").ours)
        self.assertEqual((count([0] * 4), count(range(4))), (self.made.build.limit, self.made.build.limit * 4))


if __name__ == "__main__":
    unittest.main()
