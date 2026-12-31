"""개미떼 디펜스 레시피의 시험. 배운 맵 없이 돈다: python3 test_recipe.py [Flow Asks Refusal Balance Maps]   (SPLASH_CLI, SC_INSTALL 필요)

Flow 와 Asks 는 레시피가 만든 트리거 글을 그대로 읽어 한 바퀴씩 돌린다. 유닛은 점으로 보고, 길을 따라 걷는 것과 죽는 것만 흉내 낸다.
"""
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
import recipe          # noqa: E402
import balance         # noqa: E402
import design          # noqa: E402
import flow            # noqa: E402
import kit             # noqa: E402
import land            # noqa: E402
import scmap           # noqa: E402

FOREST, STATION, MARKET, BATS = (os.path.join(HERE, "examples", n + ".json") for n in ("forest-ring", "station-horseshoe", "market-rats", "bat-rings"))
STATS = recipe.unit_table()
SILENT = {"Set Alliance Status", "Run AI Script", "Leaderboard Computer Players", "Leader Board Kills", "Set Mission Objectives", "Preserve Trigger", "Set Invincibility",
          "Modify Unit Hanger Count", "Remove Unit", "Play WAV"}


def read(path=FOREST, change=None):
    d = design.load(path)
    if change:
        change(d)
    return d


def make(path=FOREST, change=None):
    return design.Plan(STATS, read(path, change))


def split(args):
    return [a.strip().strip('"') for a in re.findall(r'"(?:[^"\\]|\\.)*"|[^,"]+', args) if a.strip()]


def parse(text):
    rows = []
    for block in text.split(scmap.TRIGGER_SEP):
        head, body = block.strip().split("{", 1)
        when, do = body.rsplit("}", 1)[0].split("Actions:")
        call = lambda part: [(m[1].strip(), split(m[2])) for m in re.finditer(r"^\t([A-Z][^(\n]*)\((.*)\);$", part, re.M)]
        row = {"owners": [int(n) for n in re.findall(r"Player (\d+)", head)], "when": call(when), "do": call(do), "done": set()}
        assert len(row["when"]) <= 16 and len(row["do"]) <= 64, block[:200]
        rows.append(row)
    return rows


class Game:
    """게임이 무시하는 자리도 흉내 낸다: 빈 자리, 나간 사람, 안 쓰는 자리, P9~P12 의 Set Deaths 는 안 먹히고 옛 값이 그대로 읽힌다.

    present: 앉은 자리. skill(자리, 초): 이번 바퀴에 길 위의 적 가운데 잡는 몫. hunt: 한 사람이 한 바퀴에 큰 것에게 주는 피해. leave: {자리: 나가는 때}."""

    def __init__(self, plan, present, skill, leave=None, hunt=0):
        self.plan, self.present, self.skill, self.leave, self.hunt = plan, set(present), skill, leave or {}, hunt
        self.rows, self.boxes = parse(flow.Flow(plan).triggers()), flow.locations(plan)
        self.deaths, self.kills, self.ore, self.result, self.said, self.made, self.switch = {}, {}, {}, {}, [], [], {}
        self.foes, self.time, self.clock, self.most, self.crushed, self.lost, self.sums = [], 0.0, None, 0, 0, set(), []
        self.rng = random.Random(1)
        self.mothers = {}
        for m in plan.mothers:
            x, y = plan.rings[m["road"]].corners[m["from"]]
            self.mothers[m["unit"]] = {"at": [x * 32, y * 32, None], "hp": m["hp"], "row": m}

    def alive(self, p):
        """Set Deaths 가 먹히는 자리: 지금 앉아 있는 사람과 맵에 있는 컴퓨터."""
        return p in self.present or p == 7 or p in [int(o[-1]) for o in flow.SWARM[:len(self.plan.rings)]]

    def inside(self, unit, box):
        x0, y0, x1, y1 = self.boxes[box]
        return x0 <= unit[0] < x1 and y0 <= unit[1] < y1

    def holds(self, me, name, a):
        def cmp(value, how, number):
            return {"At least": value >= int(number), "At most": value <= int(number), "Exactly": value == int(number)}[how]
        if name == "Always":
            return True
        if name == "Elapsed Time":
            return cmp(self.time / kit.CLOCK, *a)
        if name == "Switch":
            return self.switch.get(a[0], False) == (a[1] == "set")
        who = me if a[0] == "Current Player" else int(a[0].split()[-1]) if a[0].startswith("Player") else a[0]
        if name == "Deaths":
            return cmp(self.deaths.get((who, a[1]), 0), a[2], a[3])
        if name == "Kill":
            return cmp(self.kills.get(who, 0) if isinstance(who, int) else sum(self.kills.values()), a[2], a[3])
        if name == "Command":
            if who == 7:
                return cmp(int(self.mothers[a[1]]["hp"] is None or self.mothers[a[1]]["hp"] > 0), a[2], a[3])
            return cmp(len(self.foes), a[2], a[3])
        raise AssertionError(f"모르는 조건 {name}")

    def act(self, me, name, a):
        if name == "Set Deaths":
            who = me if a[0] == "Current Player" else int(a[0].split()[-1])
            if not self.alive(who):
                self.lost.add(a[0])
                return
            old, n = self.deaths.get((who, a[1]), 0), int(a[3])
            self.deaths[who, a[1]] = max(0, {"Set To": n, "Add": old + n, "Subtract": old - n}[a[2]])
        elif name == "Set Resources":
            old, n = self.ore.get((me, a[3]), 0), int(a[2])
            self.ore[me, a[3]] = max(0, {"Set To": n, "Add": old + n, "Subtract": old - n}[a[1]])
        elif name == "Set Countdown Timer":
            self.clock = int(a[1])
        elif name == "Set Switch":
            self.switch[a[0]] = self.rng.random() < .5
        elif name == "Create Unit":
            x0, y0, x1, y1 = self.boxes[a[3]]
            self.made.append((self.time, a[1], int(a[2]), a[3]))
            self.foes += [[(x0 + x1) / 2, (y0 + y1) / 2, None, a[1], a[0]] for _ in range(int(a[2]))]
        elif name == "Order":
            x0, y0, x1, y1 = self.boxes[a[3]]
            group = [self.mothers[a[1]]["at"]] if a[0] == "Player 7" else [f for f in self.foes if f[4] == a[0]]
            for u in group:
                if a[2] == "Anywhere" or self.inside(u, a[2]):
                    u[2] = ((x0 + x1) / 2, (y0 + y1) / 2)
        elif name == "Move Location":
            m = self.mothers[a[1]]
            w, h = (v * 16 for v in m["row"]["crush"] or [4, 4])
            self.boxes[a[3]] = (m["at"][0] - w, m["at"][1] - h, m["at"][0] + w, m["at"][1] + h)
        elif name == "Kill Unit At Location":
            self.crushed += 1
        elif name in ("Victory", "Defeat"):
            self.result[me] = name
            self.sums.append(self.time)
        elif name == "Display Text Message":
            self.said.append((me, a[1]))
        elif name not in SILENT:
            raise AssertionError(f"모르는 액션 {name}")

    def walk(self, u, speed):
        if u[2]:
            dx, dy = u[2][0] - u[0], u[2][1] - u[1]
            far = (dx * dx + dy * dy) ** .5
            step = min(1, speed * 31 / far) if far else 0
            u[0], u[1] = u[0] + dx * step, u[1] + dy * step

    def run(self, limit=2400):
        rest = dict.fromkeys(range(1, 9), 0.0)
        while self.time < limit and len(self.result) < len(self.present):
            self.present -= {p for p, when in self.leave.items() if self.time >= when}
            for me in sorted(self.present) + [7, 8]:
                for row in self.rows:
                    if me not in row["owners"] or me in row["done"] or me in self.result:
                        continue
                    if all(self.holds(me, *c) for c in row["when"]):
                        for call in row["do"]:
                            self.act(me, *call)
                        if not any(n == "Preserve Trigger" for n, _a in row["do"]):
                            row["done"].add(me)
            self.most = max(self.most, len(self.foes))
            for u in self.foes:
                self.walk(u, kit.FOES[u[3]])
            for name, m in self.mothers.items():
                if m["hp"] is None or m["hp"] > 0:
                    self.walk(m["at"], kit.QUEENS[name])
                    if m["hp"] and self.hunt:
                        m["hp"] = max(0, m["hp"] - self.hunt * len(self.present))
                        if not m["hp"]:
                            self.deaths[7, name] = 1
            for p in self.present:
                rest[p] += len(self.foes) * self.skill(p, self.time)
                n = min(int(rest[p]), len(self.foes))
                rest[p] -= n
                self.kills[p] = self.kills.get(p, 0) + n
                self.foes = self.foes[n:]
            self.time += kit.CYCLE
        return self


good, idle = lambda p, t: .06, lambda p, t: 0


class Flow(unittest.TestCase):
    def test_every_party_ends(self):
        """누가 어디 앉아도 시작하고 끝난다. 적과 목표는 사람 수와 상관없이 같다."""
        for path in (FOREST, STATION, MARKET, BATS):
            plan, first = make(path), set()
            for seats in ([1], [2], [plan.seats], [1, 3], list(range(1, plan.seats + 1))):
                with self.subTest(design=os.path.basename(path), seats=seats):
                    g = Game(plan, seats, lambda p, t: .12 / len(seats), hunt=40).run()
                    self.assertEqual(g.result, dict.fromkeys(seats, "Victory"))
                    self.assertEqual(len(set(g.sums)), 1, "함께 이겨야 한다. 한 사람이 먼저 이기면 나머지는 진다")
                    self.assertEqual(g.lost, set(), "게임이 무시하는 자리에 값을 적는다")
                    first.add(tuple(m[1:] for m in g.made[:12]))
            self.assertEqual(len(first), 1, "사람 수에 따라 나오는 것이 다르다")

    def test_idle_loses(self):
        for path in (FOREST, STATION, MARKET, BATS):
            plan = make(path)
            g = Game(plan, [1, 2], idle).run()
            self.assertEqual(g.result, {1: "Defeat", 2: "Defeat"}, path)
            self.assertLessEqual(g.most, plan.design["lose"]["limit"] + 60)

    def test_stages_follow(self):
        """단계 글이 차례로 한 번씩 나오고, 단계마다 적은 것만 나온다."""
        for path in (FOREST, MARKET, BATS):
            plan = make(path)
            g = Game(plan, [1, 2], good, hunt=6 if path == MARKET else 0).run()
            says = [t for p, t in g.said if p == 1]
            at = [says.index(plan.line(s["say"])) for s in plan.stages]
            self.assertEqual(at, sorted(at))
            self.assertEqual([says.count(plan.line(s["say"])) for s in plan.stages], [1] * len(plan.stages))
            self.assertEqual({m[1] for m in g.made}, set(plan.foes))

    def test_rings_are_walked(self):
        """떼와 산란하는 것이 모든 꺾이는 점을 차례로 지나 계속 돈다. 비스듬한 길, 거꾸로 도는 것, 엇갈린 두 고리도 같다."""
        for path in (FOREST, STATION, MARKET, BATS):
            plan = make(path, lambda d: [m.pop("stops", None) for m in d["mothers"]] and [x.pop("only", None) for s in d["stages"] for x in s["lay"]])
            g, seen, kept = Game(plan, [1], lambda p, t: .01), {}, []
            hook, rings = g.walk, plan.rings
            owner = {id(m["at"]): (rings[m["row"]["road"]], -1 if m["row"].get("way") == "뒤" else 1) for m in g.mothers.values()}

            def walk(u, speed):
                hook(u, speed)
                kept.append(u)                       # 죽은 적의 id 가 다시 쓰이지 않게 붙들어 둔다
                ring, way = owner.get(id(u)) or (rings[flow.SWARM.index(u[4])], 1)
                goal = next(i for i in range(ring.n) if u[2] == tuple(round(v * 32) for v in ring.corners[i]))
                seen.setdefault(id(u), (ring, way, []))[2].append(goal)
                self.assertLessEqual(ring.far(u[0] / 32, u[1] / 32), ring.width / 2 + 1, "길 밖으로 나갔다")
            g.walk = walk
            g.run(300)
            steps = []
            for ring, way, turns in seen.values():
                order = [b for a, b in zip([None] + turns, turns) if a != b]
                steps += [(b - a) * way % ring.n for a, b in zip(order, order[1:])]
            self.assertGreater(steps.count(1), len(steps) * .97, os.path.basename(path))
            self.assertGreater(g.crushed, 100)

    def test_player_leaves(self):
        """도중에 나가도 남은 사람이 이어서 끝낸다. 나오는 수는 그대로다."""
        for stay in (1, 3):
            g = Game(make(), [1, 2, 3], lambda p, t: .04, leave={p: 200 for p in (1, 2, 3) if p != stay}).run()
            self.assertEqual((g.result, g.lost), ({stay: "Victory"}, set()))

    def test_money(self):
        """빼앗기기 전에 얼마인지 알리고, 정한 만큼만 빼앗는다. 임무 목표에도 때와 값이 있다."""
        plan = make()
        g = Game(plan, [1], good).run()
        says = [t for _p, t in g.said]
        for r in plan.design["income"]["purse"]:
            facts = {k: abs(r[k]) for k in ("ore", "gas")}
            if r["warning"]:
                self.assertLess(says.index(plan.line(r["warning"], **facts)), says.index(plan.line(r["say"], **facts)))
                self.assertIn(str(facts["ore"]), plan.line(r["warning"], **facts))
        goals = plan.line(plan.design["text"]["objectives"], goal=1, limit=1)
        self.assertTrue(all(str(n) in goals for n in (120, 300, 150, 350, 600)))
        g = Game(make(BATS), [1], good).run()
        self.assertEqual(g.ore[1, "ore"], 350 + 150 * 12)          # 1분마다 150

    def test_alarm(self):
        plan = make()
        g = Game(plan, [1], idle).run()
        for a in plan.design["text"]["alarms"]:
            n = round(plan.design["lose"]["limit"] * a["at"])
            self.assertTrue(any(plan.line(a["say"], alive=n, limit=plan.design["lose"]["limit"]) == t for _p, t in g.said))


class Asks(unittest.TestCase):
    """사용자가 할 법한 말이 코드를 고치지 않고 설계만으로 되는가. 말마다 트리거를 돌려 정말 그렇게 되는지 본다."""

    def play(self, change, path=FOREST, seats=(1, 2), **more):
        plan = make(path, change)
        return plan, Game(plan, seats, more.pop("skill", good), **more).run()

    def test_no_big_one(self):
        """"큰 쥐 없이 하수구에서만 나오게" """
        def change(d):
            d.update(mothers=[], win={"kills": 800}, bend={"still": "큰 쥐 없이"})
        _plan, g = self.play(change, MARKET)
        self.assertEqual((g.result[1], g.crushed), ("Victory", 0))

    def test_two_places(self):
        """"두 군데서 오게" """
        def change(d):
            d["mouths"] = [{"id": "벌집", "at": [64, 119]}]
            for s in d["stages"]:
                s["lay"] = [{**x, "at": "여왕"} for x in s["lay"]] + [{**s["lay"][0], "at": "벌집"}]
        _plan, g = self.play(change)
        self.assertEqual({m[3] for m in g.made}, {"nest0", "mouth0"})

    def test_ten_minutes(self):
        """"10분만 버티면 이기게" """
        def change(d):
            d["win"], d["text"]["progress"] = {"survive": 600}, None
            for i, s in enumerate(d["stages"][1:]):
                s["start"] = {"seconds": 90}
        _plan, g = self.play(change)
        self.assertEqual(g.result[1], "Victory")
        self.assertAlmostEqual(g.sums[0], 600, delta=4)

    def test_no_stealing(self):
        """"돈 뺏는 건 빼 줘. 보너스만 줘" """
        plan, g = self.play(lambda d: (d["income"].update(purse=[r for r in d["income"]["purse"] if r["ore"] > 0]), d["text"].update(objectives="\u0007승리: ${goal}\u0002 \u0006패배: ${limit}")))
        self.assertEqual(g.ore[1, "ore"], plan.design["start"]["ore"] + 600)

    def test_one_race(self):
        """"저그만 쓰는 맵으로" """
        plan, _g = self.play(lambda d: d.update(arms={"zerg": d["arms"]["zerg"]}))
        self.assertTrue(plan.fixed())
        self.assertEqual(sum(u[0] == plan.ids["Zerg Hatchery"] for u in plan.units()), 4)
        self.assertNotIn("Terran Barracks", plan.open_units())

    def test_two_queens_to_kill(self):
        """"여왕을 둘로, 둘 다 잡으면 이기게" """
        def change(d):
            d["mothers"][0].update(hp=3000, gone="\u0007잡았습니다")
            d["mothers"].append({**d["mothers"][0], "id": "둘째", "unit": "Zerg Queen", "label": "둘째 여왕벌", "from": 6})
            for s in d["stages"]:
                s["lay"] = [{**x, "at": ("여왕", "둘째")[i % 2]} for i, x in enumerate(s["lay"])]
            d["win"] = {"mothers": True}
        _plan, g = self.play(change, hunt=10)
        self.assertEqual(g.result[1], "Victory")
        after = max(t for t, *_x in g.made)
        self.assertLessEqual(after, g.sums[0])

    def test_stop_and_pour(self):
        """"가끔 멈춰서 쏟아내게" """
        def change(d):
            d["mothers"][0]["stops"] = {"go": 30, "rest": 10}
            for s in d["stages"]:
                for x in s["lay"]:
                    x["only"] = "stopped"
        _plan, g = self.play(change)
        self.assertTrue(all(29 <= t % 40.36 or t % 40.36 < 2.7 for t, *_x in g.made[:60]), [round(t % 40.4) for t, *_x in g.made[:60]])

    def test_rest_and_clear(self):
        """"중간에 쉬는 단계를 넣고, 다 잡아야 다음으로" """
        def change(d):
            d["stages"][3:3] = [{"start": {"seconds": 60}, "lay": [], "say": "\u0007쉬는 시간"}]
            d["stages"][4]["start"] = {"left": 0}
            d["stages"][5]["start"]["kills"] = 1400
        _plan, g = self.play(change, skill=lambda p, t: .1)
        self.assertEqual(g.result[1], "Victory")
        gaps = [b[0] - a[0] for a, b in zip(g.made, g.made[1:])]
        self.assertGreater(max(gaps), 9)

    def test_only_flying(self):
        """"처음부터 날아다니는 것만" 은 예시 넷째가 그렇다. 땅만 때리는 유닛은 필요 없다"""
        plan = make(BATS)
        self.assertTrue(plan.flying)
        self.assertEqual(balance.worth(plan)["zerg"]["Zerg Hydralisk"][0], 0)

    def test_bounty_without_mining(self):
        """"캐지 말고 잡으면 돈이 들어오게" """
        plan, g = self.play(lambda d: (d["land"].update(mines=None), d["income"].update(purse=[], bounty={"every": 30, "ore": 100}), d["text"].update(objectives="\u0007승리: ${goal}\u0002 \u0006패배: ${limit}")))
        self.assertFalse(any(u[0] in (176, 177, 178, 188) for u in plan.units()))
        self.assertAlmostEqual(g.ore[1, "ore"], 300 + 100 * (g.kills[1] // 30), delta=100)      # 이긴 바퀴에 잡은 것은 못 받는다

    def test_headcount_only_when_asked(self):
        """"사람이 적으면 적도 적게" 는 말했을 때만. 켜면 나간 사람도 셈에서 빠진다"""
        def change(d):
            d["headcount"] = {"lay": [.4, .7, 1, 1.3], "goal": [.4, .7, 1, 1.3], "limit": [.6, .8, 1, 1.1]}
        plan, g = self.play(change, seats=(3,))
        self.assertEqual(g.made[0][2], round(plan.stages[0]["lay"][0]["count"] * .4))
        self.assertLess(sum(g.kills.values()), plan.design["win"]["kills"] * .4 + 40)
        g = Game(plan, [1, 2, 3], good, leave={1: 100, 2: 100}).run()
        self.assertEqual((g.result, g.lost), ({3: "Victory"}, set()))
        self.assertLessEqual(max(n for t, _u, n, _w in g.made if t > 110), round(12 * .4))

    def test_deadline_and_sound(self):
        """"12분 안에 못 끝내면 지게, 단계 바뀔 때 사이렌" """
        def change(d):
            d["lose"]["seconds"] = 720
            d["stages"][1]["sound"] = "sound\\Misc\\Buzz.wav"
        plan, g = self.play(change, skill=lambda p, t: .02)
        self.assertIn("Defeat", g.result.values())
        self.assertIn('Play WAV("sound\\\\Misc\\\\Buzz.wav", 0)', flow.Flow(plan).triggers())


class Refusal(unittest.TestCase):
    """못 노는 설계는 까닭과 고칠 칸을 말하며 거절하고, 취향은 알려 주기만 한다."""

    def refuse(self, words, change, path=FOREST):
        with self.assertRaises(design.RecipeError) as e:
            make(path, change)
        for w in [words] if isinstance(words, str) else words:
            self.assertIn(w, str(e.exception))

    def test_all_at_once(self):
        def change(d):
            d["lose"]["limit"] = 5
            d["difficulty"]["skill"] = "적당히"
            d["arms"]["terran"]["Terran Marine"]["minerals"] = -3
        self.refuse(["lose.limit", "arms.terran.Terran Marine.minerals"], change)
        self.refuse("difficulty.skill", lambda d: d["difficulty"].update(skill="적당히"))

    def test_format(self):
        self.refuse("모르는 칸", lambda d: d.update(bonus=1))
        self.refuse("빠졌습니다", lambda d: d.pop("win"))
        self.refuse("foes 에 적은 이름", lambda d: d["stages"][1]["lay"][0].update(unit="Terran Marine"))
        self.refuse("모르는 칸입니다", lambda d: d["stages"][0].update(say="${없는칸}"))
        self.refuse("을(를)", lambda d: d["stages"][0].update(say="벌을(를) 잡으세요"))
        self.refuse("꼭 하나만", lambda d: d["stages"][1].update(start={"kills": 5, "seconds": 20}))
        self.refuse("풀 수 있는 것은", lambda d: d.update(bend={"difficulty": "그냥 만들어"}))

    def test_engine_limits(self):
        self.refuse("게임 한도 1700", lambda d: d["lose"].update(limit=640))
        self.refuse("플레이어 칸이 모자랍니다", lambda d: d["land"]["bases"].extend(d["land"]["bases"][:2]), BATS)
        for path in (FOREST, STATION, MARKET, BATS):
            self.assertLessEqual(make(path).unit_sum()[-1], kit.CAP)

    def test_roads(self):
        close = [[38, 32], [90, 32], [90, 90], [73, 90], [73, 36], [55, 36], [55, 90], [38, 90]]
        self.refuse("land.roads[0].corners", lambda d: d["land"]["roads"][0].update(corners=close), STATION)
        self.refuse("맵 밖", lambda d: d["land"]["roads"][0].update(corners=[[2, 8], [104, 8], [104, 104], [2, 104]]))
        self.refuse("90도보다 뾰족하게", lambda d: d["land"]["roads"][0].update(corners=[[20, 20], [100, 20], [60, 90]]))
        for corners in ([[64, 10], [110, 60], [64, 112], [14, 60]], [[40, 10], [90, 10], [118, 50], [90, 100], [40, 100], [12, 50]]):
            self.assertEqual(land.Ring({"corners": corners, "width": 8}).faults(128, 128), [])

    def test_endings(self):
        self.refuse("win:", lambda d: d.update(win={}))
        self.refuse("win.mothers", lambda d: d.update(win={"mothers": True}))
        self.refuse("win.need", lambda d: d["win"].update(survive=600))
        self.refuse("적이 더 안 나와", lambda d: d["mothers"][0].update(hp=500, gone="\u0007잡음"))
        self.refuse("먼저 집니다", lambda d: (d.update(win={"survive": 900}), d["lose"].update(seconds=600)))
        self.refuse("부수는 것이 하나도 없으면", lambda d: d["mothers"][0].pop("crush"))

    def test_foes_and_arms(self):
        self.refuse("플레이어가 뽑는", lambda d: (d["foes"].update({"Zerg Hydralisk": {"label": "침벌", "hp": 30}}), d["stages"][2]["lay"].append({"unit": "Zerg Hydralisk", "count": 1, "every": 4})))
        self.refuse("적으로 못 씁니다", lambda d: (d["foes"].update({"Zerg Lurker": {"label": "가시", "hp": 30}}), d["stages"][2]["lay"].append({"unit": "Zerg Lurker", "count": 1, "every": 4})))
        self.refuse("하늘을 때리는 유닛이 하나도", lambda d: d["arms"].update(terran={"Terran Firebat": d["arms"]["terran"]["Terran Firebat"]}))
        self.refuse("모든 자리에", lambda d: d["arms"].pop("zerg"))

    def test_stealing_is_shown(self):
        self.refuse("얼마인지 알려야", lambda d: d["income"]["purse"][0].update(warning="곧 뺏깁니다"))
        self.refuse("임무 목표에 없습니다", lambda d: d["text"].update(objectives="\u0007승리: ${goal}\u0002 \u0006패배: ${limit}"))

    def test_taste_is_only_told(self):
        """취향은 거절하지 않고 알려 준다."""
        def change(d):
            d["stages"] = [dict(d["stages"][0], lay=[{"unit": "Zerg Zergling", "count": 5, "every": 2}])]
            d["foes"] = {"Zerg Zergling": d["foes"]["Zerg Zergling"]}
        plan = make(FOREST, change)
        self.assertTrue(any("나는 적이 없습니다" in x for x in plan.look))
        self.assertTrue(any("세 가지가 안 됩니다" in x for x in plan.look))

    def test_colors(self):
        self.refuse("text.objectives", lambda d: d["text"].update(objectives="벌 ${goal}마리 ${p1.kills} ${p2.kills}"))
        self.refuse("색은", lambda d: d["text"].update(start="\u0008벌이 나왔습니다."))
        self.refuse("여기에는 색을", lambda d: d["text"].update(title="\u0003벌떼"))

    def test_notes_know_every_field(self):
        """안내문에 칸과 유닛이 빠짐없이 적혀 있다."""
        with open(os.path.join(HERE, "NOTES.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertEqual([k for k in sorted({k for form in design.FORM.values() for k in form}) if not re.search(rf"\b{k}\b", text)], [])
        self.assertEqual([n for n in [*kit.ARMS, *kit.QUEENS] if n not in text], [])
        self.assertEqual([n for n in kit.FOES if n not in text and n.split(" ", 1)[1] not in text], [])
        self.assertEqual([k for k in design.BENDS if f"`{k}`" not in text], [])

    def test_copy(self):
        raw = read(change=lambda d: d["land"].update(seed=99))
        same, _look = design.alike(design.Plan(STATS, raw), raw, recipe.EXAMPLES)
        self.assertTrue(any("길" in s and "단계" in s for s in same), same)
        raw = read(change=lambda d: (d["land"].update(seed=99), d.update(bend={"similar": "저번 거랑 비슷하게"})))
        self.assertEqual(design.alike(design.Plan(STATS, raw), raw, recipe.EXAMPLES)[0], [])
        for path in (FOREST, STATION, MARKET, BATS):
            self.assertEqual(design.alike(make(path), read(path), recipe.EXAMPLES), ([], []))


class Balance(unittest.TestCase):
    """설계가 고른 난이도에 맞는지만 본다. 예시는 저마다 다른 난이도로 통과한다."""

    def faults(self, path, change=None):
        return "\n".join(balance.judge(make(path, change))[0])

    def test_examples(self):
        for path in (FOREST, STATION, MARKET, BATS):
            self.assertEqual(self.faults(path), "", path)

    def test_too_easy_and_too_hard(self):
        weak, tough = (lambda d, k=k: [f.update(hp=max(1, round(f["hp"] * k))) for f in d["foes"].values()] for k in (.15, 7))
        self.assertIn("난이도보다 쉽습니다", self.faults(STATION, weak))
        self.assertIn("못 이김", self.faults(STATION, tough))

    def test_skill_is_chosen(self):
        """같은 맵이라도 고른 난이도에 따라 통과가 갈린다."""
        self.assertIn("난이도보다 쉽습니다", self.faults(STATION, lambda d: d["difficulty"].update(skill="아주 어려움")))
        self.assertIn("난이도보다 어렵습니다", self.faults(STATION, lambda d: d["difficulty"].update(skill="아주 쉬움")))

    def test_one_unit_that_does_it_all(self):
        """한 가지만 뽑는 것이 섞는 것보다 쉬우면 그것을 이 맵의 난이도로 보고, 어느 유닛인지 알려 준다."""
        bad, look, _text = balance.judge(make(STATION, lambda d: d["arms"]["zerg"]["Zerg Hydralisk"].update(damage=[90, 20], minerals=40, gas=0)))
        self.assertTrue(any("저그: 설계가 고른 난이도보다 쉽습니다" in x for x in bad))
        self.assertTrue(any("Hydralisk: 이것만 뽑아도" in x for x in look))


class Maps(unittest.TestCase):
    """맵으로 만든 뒤에 본다."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.maps = {}
        for path in (FOREST, STATION, MARKET, BATS):
            out = os.path.join(cls.folder.name, os.path.basename(path)[:-5] + ".scx")
            recipe.build(make(path), out)
            cls.maps[path] = out

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_common_checks(self):
        import check_map
        for path, out in self.maps.items():
            self.assertEqual(check_map.check(out)[0], [], path)

    def test_no_eud(self):
        for out in self.maps.values():
            text = subprocess.run([scmap.find_cli(), "eud", "list", out], capture_output=True, text=True, stdin=subprocess.DEVNULL)
            self.assertNotIn("0x", text.stdout)

    def test_races(self):
        """세 종족을 다 열면 대기실에서 고르고(5), 정한 자리는 그 종족으로 못 박는다. 길마다 컴퓨터 하나와 산란하는 것의 컴퓨터 하나가 있다."""
        from compare_maps import load
        for path, out in self.maps.items():
            s, plan = load(out), make(path)
            want = [{"zerg": 0, "terran": 1, "protoss": 2, None: 5}[b["race"]] for b in plan.design["land"]["bases"]]
            self.assertEqual(list(s["SIDE"][:plan.seats]), want)
            computers = {6} | {int(o[-1]) - 1 for o in flow.SWARM[:len(plan.rings)]}
            self.assertEqual({i for i in range(8) if s["OWNR"][i] == 5}, computers)

    def test_road_is_lit(self):
        """안 가 본 곳은 검게 시작하고, 길은 처음부터 모두 보인다."""
        from compare_maps import load
        for path, out in self.maps.items():
            s, plan = load(out), make(path)
            self.assertEqual(set(s["MASK"]), {255})
            lamps = [struct.unpack_from("<HH", s["UNIT"], o + 4) for o in range(0, len(s["UNIT"]), 36)
                     if struct.unpack_from("<H", s["UNIT"], o + 8)[0] == 101 and s["UNIT"][o + 16] == 6]
            for y in range(0, plan.land.height, 2):
                for x in range(0, plan.land.width, 2):
                    if plan.land.road(x + .5, y + .5) <= 0:
                        self.assertLess(min((a / 32 - x - .5) ** 2 + (b / 32 - y - .5) ** 2 for a, b in lamps), 9.6 ** 2)

    def test_text_and_more_triggers(self):
        """글에 모두 표시를 붙이면 표시 없는 한글이 맵에 하나도 없다. 더 얹은 트리거는 맨 뒤에 들어간다."""
        from compare_maps import load, texts

        def mark(v, key=""):
            if isinstance(v, dict):
                return {k: mark(x, k) for k, x in v.items()}
            if isinstance(v, list):
                return [mark(x, key) for x in v]
            return "@" + v if isinstance(v, str) and re.search("[가-힣]", v) and key not in ("open", "kind", "shape", "way", "id", "at", "skill") else v
        out = os.path.join(self.folder.name, "marked.scx")
        extra = 'Trigger("Player 1"){\nConditions:\n\tAlways();\n\nActions:\n\tSet Resources("Current Player", Add, 7, ore);\n}'
        recipe.build(design.Plan(STATS, mark(read(MARKET)), [extra]), out)
        self.assertIn("Add, 7, ore", scmap.Cli(out).trigger_text())
        self.assertEqual([t for t in texts(load(out)) if re.search("[가-힣]", t) and "@" not in t], [])

    def test_broken_land(self):
        """길이 끊기거나 기지가 물에 잠기거나 벽이 길을 막으면 어느 칸을 고칠지 말하고, 맵을 남기지 않는다."""
        out = os.path.join(self.folder.name, "none.scx")
        for change, words in ((lambda d: d["land"]["features"].append({"kind": "벽", "box": [60, 10, 4, 10]}), "벽이 길을 막습니다"),
                              (lambda d: d["land"]["palette"].update(yard="Water"), "본건물이 설 땅"),
                              (lambda d: d["land"]["palette"].update(road="Asphalt"), "건물로 길을 막아"),
                              (lambda d: d["land"]["palette"].update(floor="Snow"), "이 타일셋에서 rect 로 못 그립니다")):
            with self.assertRaises(design.RecipeError) as e:
                recipe.build(make(MARKET, change), out)
            self.assertIn(words, str(e.exception))
        self.assertEqual([n for n in os.listdir(self.folder.name) if n.startswith("none")], [])

    def test_ways_to_draw(self):
        """같은 설계를 붓, 네모, 섞기로 그릴 수 있고, 다른 타일셋도 지형만 적으면 된다."""
        out = os.path.join(self.folder.name, "drawn.scx")
        ice = {"floor": "Snow", "road": "Ice", "field": "Dirt", "yard": "Grass", "block": "Water", "hill": "High Snow"}
        ash = {"floor": "Dirt", "road": "Shale", "field": "Broken Rock", "yard": "Dirt", "block": "Magma"}
        spots = [{"kind": "못", "box": [56, 40, 14, 12]}, {"kind": "못", "box": [56, 76, 14, 12]}, {"kind": "풀밭", "box": [44, 16, 40, 96]}, {"kind": "못", "box": [14, 58, 24, 10]}, {"kind": "못", "box": [90, 58, 24, 10]}]
        for how, tileset, palette in (("mix", "ice", ice), ("rect", "ashworld", ash)):
            plan = make(FOREST, lambda d: (d["land"].update(how=how, tileset=tileset, palette=palette), d["land"].update(features=spots)))
            recipe.build(plan, out)
            self.assertLess(plan.measured["empty"], 25)


if __name__ == "__main__":
    unittest.main(verbosity=1)
