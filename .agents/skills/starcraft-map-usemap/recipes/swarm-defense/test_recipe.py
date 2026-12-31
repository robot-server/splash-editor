"""개미떼 디펜스 레시피의 시험. 배운 맵 없이 돈다: python3 test_recipe.py   (SPLASH_CLI, SC_INSTALL 필요)

Flow 는 레시피가 만든 트리거 글을 그대로 읽어 한 바퀴씩 돌린다. 유닛은 점으로 보고, 길을 따라 걷는 것과 죽는 것만 흉내 낸다.
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import recipe          # noqa: E402
import balance         # noqa: E402
import kit             # noqa: E402
import land            # noqa: E402
import scmap           # noqa: E402

FOREST, STATION = (os.path.join(HERE, "examples", n) for n in ("forest-ring.json", "station-horseshoe.json"))
STATS = recipe.unit_table()
NAME = {s["name"]: s for s in STATS.values()}
SILENT = {"Set Alliance Status", "Run AI Script", "Leaderboard Computer Players", "Leader Board Kills", "Set Mission Objectives",
          "Preserve Trigger", "Set Invincibility", "Modify Unit Hanger Count", "Remove Unit"}


def design(path=FOREST, change=None):
    d = recipe.load(path)
    if change:
        change(d)
    return d


def make(path=FOREST, change=None):
    return recipe.Plan(STATS, design(path, change))


def split(args):
    return [a.strip().strip('"') for a in re.findall(r'"(?:[^"\\]|\\.)*"|[^,"]+', args) if a.strip()]


def parse(text):
    rows = []
    for block in text.split(scmap.TRIGGER_SEP):
        head, body = block.strip().split("{", 1)
        when, do = body.rsplit("}", 1)[0].split("Actions:")
        call = lambda part: [(m[1].strip(), split(m[2])) for m in re.finditer(r"^\t([A-Z][^(\n]*)\((.*)\);$", part, re.M)]
        rows.append({"owners": [int(n) for n in re.findall(r"Player (\d+)", head)], "when": call(when), "do": call(do), "done": set()})
    return rows


class Game:
    """게임이 무시하는 자리도 흉내 낸다: 빈 자리, 나간 사람, 안 쓰는 자리, P9~P12 의 Set Deaths 는 안 먹히고 옛 값이 그대로 읽힌다.

    forget: 나간 사람이 잡은 수를 세력의 합에서 뺀다(게임이 어느 쪽인지 몰라 둘 다 본다). present: 앉은 자리. skill(자리, 초): 이번 바퀴에 길 위의 적 가운데 잡는 몫. leave: {자리: 나가는 때}."""

    def __init__(self, plan, present, skill, leave=None, forget=False):
        self.plan, self.present, self.skill, self.leave, self.forget = plan, set(present), skill, leave or {}, forget
        self.rows, self.boxes = parse(plan.triggers()), plan.locations()
        self.deaths, self.kills, self.ore, self.result, self.said, self.made = {}, {}, {}, {}, [], []
        x, y = plan.ring.corners[plan.design["queen"]["from"]]
        self.queen, self.foes, self.time, self.clock, self.most, self.crushed, self.path = [x * 32, y * 32, None], [], 0.0, None, 0, 0, []
        self.lost = set()                                # 무시된 Set Deaths 의 자리

    def alive(self, p):
        """Set Deaths 가 먹히는 자리: 지금 앉아 있는 사람과 맵에 있는 컴퓨터."""
        return p in self.present or p in (7, 8)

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
        if name == "Countdown Timer":
            return cmp(max(0, self.clock or 0), *a)
        who = me if a[0] == "Current Player" else int(a[0][-1]) if a[0].startswith("Player") else a[0]
        if name == "Deaths":
            return cmp(self.deaths.get((who, a[1]), 0), a[2], a[3])
        if name == "Kill":
            return cmp(self.kills.get(who, 0) if isinstance(who, int) else sum(n for p, n in self.kills.items() if p in self.present or not self.forget), a[2], a[3])
        if name == "Command":
            return cmp(len(self.foes), a[2], a[3])
        raise AssertionError(f"모르는 조건 {name}")

    def act(self, me, name, a):
        if name == "Set Deaths":
            if not self.alive(me if a[0] == "Current Player" else int(a[0].split()[-1])):
                self.lost.add(a[0])
                return
            key = (me if a[0] == "Current Player" else int(a[0][-1]), a[1])
            old, n = self.deaths.get(key, 0), int(a[3])
            self.deaths[key] = max(0, {"Set To": n, "Add": old + n, "Subtract": old - n}[a[2]])
        elif name == "Set Resources":
            old, n = self.ore.get((me, a[3]), 0), int(a[2])
            self.ore[me, a[3]] = max(0, {"Set To": n, "Add": old + n, "Subtract": old - n}[a[1]])
        elif name == "Set Countdown Timer":
            self.clock = int(a[1])
        elif name == "Create Unit":
            self.made.append((self.time, a[1], int(a[2])))
            self.foes += [[self.queen[0], self.queen[1], None, a[1]] for _ in range(int(a[2]))]
        elif name == "Order":
            x0, y0, x1, y1 = self.boxes[a[3]]
            for u in [self.queen] if a[0] == "Player 7" else self.foes:
                if self.inside(u, a[2]):
                    u[2] = ((x0 + x1) / 2, (y0 + y1) / 2)
        elif name == "Move Location":
            w, h = (v * 16 for v in self.plan.design["queen"]["crush"])
            self.boxes["nest"] = (self.queen[0] - w, self.queen[1] - h, self.queen[0] + w, self.queen[1] + h)
            self.path.append((self.time, *self.boxes["nest"]))
        elif name == "Kill Unit At Location":
            self.crushed += 1
        elif name in ("Victory", "Defeat"):
            self.result[me] = name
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
        rng_left = dict.fromkeys(range(1, 9), 0.0)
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
            self.walk(self.queen, kit.QUEENS[self.plan.design["queen"]["unit"]])
            for p in self.present:
                rng_left[p] += len(self.foes) * self.skill(p, self.time)
                n = min(int(rng_left[p]), len(self.foes))
                rng_left[p] -= n
                self.kills[p] = self.kills.get(p, 0) + n
                self.foes = self.foes[n:]
            self.time += kit.CYCLE
            if self.clock is not None:
                self.clock -= kit.CYCLE / kit.CLOCK
        return self


class Flow(unittest.TestCase):
    def test_every_party_wins(self):
        """누가 어디 앉아도 잡으면 이긴다. 목표와 산란은 앉은 사람 수를 따른다."""
        for path in (FOREST, STATION):
            plan = make(path)
            for seats in ([1], [2], [plan.people], [1, 3], [2, 3], list(range(1, plan.people + 1))):
                with self.subTest(design=os.path.basename(path), seats=seats):
                    g = Game(plan, seats, lambda p, t: .03).run()
                    self.assertEqual(g.result, dict.fromkeys(seats, "Victory"))
                    n = len(seats)
                    self.assertEqual(g.lost, set(), "게임이 무시하는 자리에 값을 적는다")
                    self.assertGreaterEqual(sum(g.kills.values()), plan.design["goal"][n - 1])
                    self.assertLess(sum(g.kills.values()), plan.design["goal"][n - 1] + 80)
                    first = plan.stages[0]["lay"][0]
                    self.assertEqual(g.made[0][1:], (first["unit"], first["count"] * n))
                    self.assertTrue(any(str(plan.design["goal"][n - 1]) in t for _p, t in g.said))

    def test_idle_loses(self):
        for seats in ([2], [1, 2, 3]):
            plan = make(STATION)
            g = Game(plan, seats, lambda p, t: 0).run()
            self.assertEqual(g.result, dict.fromkeys(seats, "Defeat"))
            self.assertGreater(g.time, plan.design["clock"])          # 시계가 도는 동안에는 아무것도 안 해도 지지 않는다
            self.assertLessEqual(g.most, plan.design["limit"][len(seats) - 1] + 40)

    def test_stages_follow(self):
        """첫 단계는 시계가 끝날 때, 나머지는 잡은 수로 넘어가고, 단계 글이 차례로 한 번씩 나온다."""
        plan = make()
        g = Game(plan, [1, 2], lambda p, t: .03).run()
        says = [t for p, t in g.said if p == 1]
        at = [says.index(plan.line(s["say"])) for s in plan.stages]
        self.assertEqual(at, sorted(at))
        self.assertEqual([says.count(plan.line(s["say"])) for s in plan.stages], [1] * len(plan.stages))
        clock = plan.design["clock"]
        early = {u for t, u, _n in g.made if t < clock - 3}
        self.assertEqual(early, {x["unit"] for x in plan.stages[0]["lay"]})
        self.assertEqual({u for _t, u, _n in g.made}, set(plan.foes))

    def test_ring_is_walked(self):
        """산란하는 것과 떼가 모든 꺾이는 점을 지나 계속 돈다. 지나간 자리에는 빈틈이 없다."""
        for path in (FOREST, STATION):
            plan = make(path)
            g = Game(plan, [1], lambda p, t: .004)
            seen, kept, n = {}, [], len(plan.ring.corners)
            hook = g.walk

            def walk(u, speed):
                hook(u, speed)
                goal = next(i for i in range(n) if u[2] == tuple(v * 32 for v in plan.ring.corners[i]))
                kept.append(u)                       # 죽은 적의 id 가 다시 쓰이지 않게 붙들어 둔다
                seen.setdefault(id(u) if u is not g.queen else "queen", []).append(goal)
                self.assertLessEqual(plan.ring.far(u[0] / 32, u[1] / 32), plan.ring.width / 2 + .2, "길 밖으로 나갔다")
            g.walk = walk
            g.run(400)
            steps = []
            for turns in seen.values():
                order = [b for a, b in zip([None] + turns, turns) if a != b]
                steps += [(b - a) % n for a, b in zip(order, order[1:])]
            self.assertLessEqual(set(steps), {1, n - 1})
            self.assertLess(steps.count(n - 1), len(steps) * .02, "꺾는 곳에서 되돌아가는 적이 많다")
            self.assertGreaterEqual(len({*seen["queen"]}), n)
            for (_t, ax0, ay0, ax1, ay1), (_u, bx0, by0, bx1, by1) in zip(g.path, g.path[1:]):
                self.assertTrue(min(ax1, bx1) >= max(ax0, bx0) and min(ay1, by1) >= max(ay0, by0), "밟는 칸이 건너뛴다")
            self.assertGreater(g.crushed, 200)

    def test_player_leaves(self):
        """도중에 나가면 산란과 목표가 남은 사람에 맞춰 줄고, 한도는 처음 것이 그대로다. P1 이 나가도 같다."""
        plan = make()
        for stay, forget in ((1, False), (1, True), (3, False), (3, True)):
            with self.subTest(stay=stay, forget=forget):
                g = Game(plan, [1, 2, 3], lambda p, t: .03, leave={p: 200 for p in (1, 2, 3) if p != stay}, forget=forget).run()
                self.assertEqual(g.result, {stay: "Victory"})
                self.assertLess(sum(g.kills.values()), plan.design["goal"][1])
                per = {(x["unit"], x["count"]) for s in plan.stages for x in s["lay"]}
                self.assertLessEqual({(u, n) for t, u, n in g.made if t > 210}, per)
                self.assertEqual(g.lost, set())

    def test_leaver_does_not_stop_defeat(self):
        g = Game(make(), [1, 2, 4], lambda p, t: 0, leave={1: 100}).run()
        self.assertEqual(g.result, {2: "Defeat", 4: "Defeat"})

    def test_purse(self):
        """돈을 빼앗기 전에 알리고, 정한 만큼만 빼앗는다."""
        plan = make()
        g = Game(plan, [1], lambda p, t: .03).run()
        says = [t for _p, t in g.said]
        for r in plan.design["purse"]:
            facts = {k: abs(r.get(k, 0)) for k in ("ore", "gas")}
            after = says.index(plan.line(r["say"], **facts))
            if r.get("warning"):
                self.assertLess(says.index(plan.line(r["warning"], **facts)), after)
        self.assertEqual(g.ore[1, "ore"], 600)        # 처음 돈은 빼앗기고 끝에 받은 것만 남는다

    def test_alarm(self):
        plan = make()
        g = Game(plan, [1], lambda p, t: 0).run()
        for a in plan.design["text"]["alarms"]:
            n = round(plan.design["limit"][0] * a["at"])
            self.assertTrue(any(plan.line(a["say"], alive=n, limit=plan.design["limit"][0]) == t for _p, t in g.said))


class Refusal(unittest.TestCase):
    """망친 설계는 까닭과 고칠 칸을 말하며 거절한다."""

    def refuse(self, words, change, path=FOREST):
        with self.assertRaises(recipe.RecipeError) as e:
            make(path, change)
        for w in [words] if isinstance(words, str) else words:
            self.assertIn(w, str(e.exception))

    def test_all_at_once(self):
        def change(d):
            d["clock"] = 5
            d["queen"]["crush"] = [1, 1]
            d["arms"]["terran"]["Terran Marine"]["minerals"] = -3
        self.refuse(["clock", "queen.crush", "arms.terran.Terran Marine.minerals"], change)

    def test_format(self):
        self.refuse("모르는 칸", lambda d: d.update(bonus=1))
        self.refuse("빠졌습니다", lambda d: d.pop("goal"))
        self.refuse("foes 에 적은 이름", lambda d: d["stages"][1]["lay"][0].update(unit="Terran Marine"))
        self.refuse("모르는 칸입니다. 쓸 수 있는 것", lambda d: d["stages"][0].update(say="${없는칸}"))
        self.refuse("을(를)", lambda d: d["stages"][0].update(say="벌을(를) 잡으세요"))

    def test_unit_cap(self):
        """맵 전체 유닛 한도를 넘길 수 있는 한도는 받지 않는다."""
        self.refuse("게임 한도 1700", lambda d: d.update(limit=[185, 290, 365, 640], goal=[1000, 1950, 2900, 3800]))
        for path in (FOREST, STATION):
            plan = make(path)
            for _foe, _ours, _rest, total in balance.unit_sum(plan):
                self.assertLessEqual(total, kit.CAP)

    def test_road(self):
        self.refuse("겹칩니다", lambda d: d["land"]["road"].update(corners=[[38, 32], [90, 32], [90, 90], [73, 90], [73, 42], [55, 42], [55, 90], [38, 90]]), STATION)
        self.refuse("가로세로로만", lambda d: d["land"]["road"]["corners"][0].__setitem__(1, 12))
        self.refuse("맵 밖", lambda d: d["land"]["road"].update(corners=[[2, 8], [104, 8], [104, 104], [2, 104]]))
        self.refuse("land.road.ground", lambda d: d["land"]["road"].update(ground="Jungle"))

    def test_bases(self):
        self.refuse("몰려 있습니다", lambda d: d["land"]["bases"][0].update(at=[28, 80]))
        self.refuse("9~24", lambda d: d["land"]["bases"][0].update(at=[60, 60]))
        self.refuse("open", lambda d: d["land"]["bases"][0].update(open="오른쪽"))

    def test_foes(self):
        self.refuse("플레이어가 뽑는", lambda d: (d["foes"].update({"Zerg Hydralisk": {"label": "침벌", "hp": 30}}), d["stages"][2]["lay"].append({"unit": "Zerg Hydralisk", "count": 1, "every": 4})))
        self.refuse("빠르기가 거의 같아", lambda d: d["queen"].update(unit="Protoss Scout"), STATION)
        self.refuse("적으로 못 씁니다", lambda d: d["foes"].update({"Zerg Lurker": {"label": "가시", "hp": 30}}))

        def ground_only(d):
            for s in d["stages"]:
                for x in s["lay"]:
                    x["unit"] = {"Zerg Scourge": "Infested Terran", "Kukulza (Mutalisk)": "Zerg Zergling"}.get(x["unit"], x["unit"])
            d["foes"] = {k: v for k, v in d["foes"].items() if k not in ("Zerg Scourge", "Kukulza (Mutalisk)")}
        self.refuse("나는 적", ground_only)

    def test_colors(self):
        self.refuse("text.objectives: 색이 모자랍니다", lambda d: d["text"].update(objectives="벌 ${goal}마리를 잡으면 승리합니다."))
        self.refuse("색은", lambda d: d["text"].update(start="\u0008벌이 나왔습니다."))
        self.refuse("여기에는 색을", lambda d: d["text"].update(title="\u0003벌떼"))

        def plain(d):
            for s in d["stages"]:
                s["say"] = re.sub("[\x00-\x1f]", "", s["say"])
        self.refuse("색으로 띄운 낱말이 없는 글", plain)

    def test_flow_rules(self):
        self.refuse("확 늘어야", lambda d: d["stages"][1]["lay"][0].update(count=1, every=2))
        self.refuse("끝 단계가 순합니다", lambda d: d["stages"][-1].update(lay=[{"unit": "Zerg Zergling", "count": 2, "every": 4}]))
        self.refuse("원본의 핵심", lambda d: d.update(purse=[r for r in d["purse"] if r["ore"] > 0]))
        self.refuse("warning", lambda d: d["purse"][0].pop("warning"))

    def test_copy(self):
        raw = design(change=lambda d: d["land"].update(seed=99))
        same = recipe.copied(recipe.Plan(STATS, raw), raw)
        for part in ("land.road.corners", "stages", "text", "arms.zerg"):
            self.assertTrue(any(part in s for s in same), part)
        raw = design()
        self.assertEqual(recipe.copied(recipe.Plan(STATS, raw), raw), [])


class Balance(unittest.TestCase):
    """너무 쉬운 것과 못 깨는 것을 모두 거절하고, 예시는 통과한다."""

    def faults(self, path, change=None):
        return "\n".join(balance.judge(make(path, change))[0])

    def test_forest(self):
        self.assertEqual(self.faults(FOREST), "")

    def test_station(self):
        self.assertEqual(self.faults(STATION), "")

    def test_too_easy(self):
        text = self.faults(STATION, lambda d: [f.update(hp=max(1, f["hp"] // 6)) for f in d["foes"].values()])
        self.assertIn("너무 쉽습니다", text)

    def test_impossible(self):
        text = self.faults(STATION, lambda d: [f.update(hp=f["hp"] * 6) for f in d["foes"].values()])
        self.assertIn("너무 어렵습니다", text)
        self.assertIn("못 이김", text)

    def test_one_unit_is_not_enough(self):
        text = self.faults(STATION, lambda d: d["arms"]["zerg"]["Zerg Hydralisk"].update(damage=[90, 20], minerals=40, gas=0))
        self.assertIn("이것만 뽑아도", text)


class Maps(unittest.TestCase):
    """맵으로 만든 뒤에 본다."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.maps = {}
        for path in (FOREST, STATION):
            out = os.path.join(cls.folder.name, os.path.basename(path)[:-5] + ".scx")
            recipe.build(make(path), out)
            cls.maps[path] = out

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_road_is_lit(self):
        """안 가 본 곳은 검게 시작하고, 길은 처음부터 모두 보인다. 밝히는 유닛은 종족이 정해진 P7 의 것이라 사라지지 않는다."""
        import struct
        from compare_maps import load
        for path, out in self.maps.items():
            s, plan = load(out), make(path)
            self.assertEqual(set(s["MASK"]), {255})
            lamps = [struct.unpack_from("<HH", s["UNIT"], o + 4) for o in range(0, len(s["UNIT"]), 36)
                     if struct.unpack_from("<H", s["UNIT"], o + 8)[0] == 101 and s["UNIT"][o + 16] == 6]
            for y in range(plan.land.height):
                for x in range(plan.land.width):
                    if plan.ring.far(x + .5, y + .5) <= plan.ring.width / 2:
                        self.assertLess(min((a / 32 - x - .5) ** 2 + (b / 32 - y - .5) ** 2 for a, b in lamps), 9.5 ** 2)

    def test_common_checks(self):
        import check_map
        for path, out in self.maps.items():
            self.assertEqual(check_map.check(out)[0], [], path)

    def test_no_eud_no_origin(self):
        for out in self.maps.values():
            text = subprocess.run([scmap.find_cli(), "eud", "list", out], capture_output=True, text=True, stdin=subprocess.DEVNULL)
            self.assertNotIn("0x", text.stdout)

    def test_races_are_chosen_in_lobby(self):
        from compare_maps import load
        for path, out in self.maps.items():
            s, people = load(out), make(path).people
            self.assertEqual(set(s["SIDE"][:people]), {5})          # 5 는 "선택 가능"
            self.assertEqual(list(s["OWNR"][:8]), [6] * people + [0] * (6 - people) + [5, 5])

    def test_text_and_more_triggers(self):
        """글에 모두 표시를 붙이면 표시 없는 한글이 맵에 하나도 없다. 더 얹은 트리거는 맨 뒤에 들어간다."""
        from compare_maps import load, texts

        def mark(v, key=""):
            if isinstance(v, dict):
                return {k: mark(x, k) for k, x in v.items()}
            if isinstance(v, list):
                return [mark(x, key) for x in v]
            return "@" + v if isinstance(v, str) and re.search("[가-힣]", v) and key not in ("open", "kind", "shape") else v
        d = design(STATION)
        out = os.path.join(self.folder.name, "marked.scx")
        extra = 'Trigger("Player 1"){\nConditions:\n\tAlways();\n\nActions:\n\tSet Resources("Current Player", Add, 7, ore);\n}'
        recipe.build(recipe.Plan(STATS, mark(d), [extra]), out)
        self.assertIn("Add, 7, ore", scmap.Cli(out).trigger_text())
        self.assertEqual([t for t in texts(load(out)) if re.search("[가-힣]", t) and "@" not in t], [])

    def test_broken_land(self):
        """길이 끊기거나 기지가 물에 잠기면 어느 칸을 고칠지 말하고, 맵을 남기지 않는다."""
        plan, work = make(STATION), os.path.join(self.folder.name, "broken.scx")
        cli = recipe.shape_land(plan, work)
        pond = cli.terrain_types()[plan.land.palette[3]]
        for x0, y0 in ((60, 28), (14, 56)):          # 위쪽 길 한가운데와 1번 기지
            cli.isom_batch([(x, y, pond, 1) for y in range(y0, y0 + 9) for x in range(x0, x0 + 10) if x % 2 == 0 and (x // 2 + y) % 2 == 0])
        cli._tile_grid = None
        with self.assertRaises(land.LandError) as e:
            land.survey(cli, plan.land)
        self.assertIn("길 위에 못 지나가는 칸", str(e.exception))
        self.assertIn("land.bases[1]: 본건물이 설 땅", str(e.exception))
        out, old = os.path.join(self.folder.name, "none.scx"), land.survey
        land.survey = lambda *_a: (_ for _ in ()).throw(land.LandError("망가짐"))
        try:
            with self.assertRaises(recipe.RecipeError):
                recipe.build(plan, out)
        finally:
            land.survey = old
        self.assertEqual([n for n in os.listdir(self.folder.name) if n.startswith("none")], [])

    def test_same_design_same_map(self):
        out = os.path.join(self.folder.name, "again.scx")
        recipe.build(make(STATION), out)
        from compare_maps import load
        a, b = load(self.maps[STATION]), load(out)
        self.assertEqual({k: v for k, v in a.items() if k in ("MTXM", "UNIT", "UNIx", "MRGN")}, {k: v for k, v in b.items() if k in ("MTXM", "UNIT", "UNIx", "MRGN")})


if __name__ == "__main__":
    unittest.main(verbosity=1)
