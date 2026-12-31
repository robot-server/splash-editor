"""한 줄 막기 레시피 검사: python3 test_recipe.py   (SPLASH_CLI 와 SC_INSTALL 이 있어야 한다)

트리거는 이 파일의 작은 해석기로 돌린다. 싸움은 정해진 비율로 잡는 것으로 대신하므로
진행이 멈추지 않는지, 승패와 돈이 맞게 나는지만 본다. 난이도는 balance.py 가 본다.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

import recipe     # 도구 폴더를 불러올 수 있게 해 주므로 맨 앞에 둔다
import balance
import scmap
import waves

STATS = recipe.unit_table()
STATS_NAME = {s["name"]: s for s in STATS.values()}
EXAMPLES = os.path.join(recipe.HERE, "examples")
PONDS, RIDGES, ADD = (os.path.join(EXAMPLES, n) for n in ("design-ponds.json", "design-ridges.json", "add.json"))
EVENT = os.path.join(EXAMPLES, "event.txt")
CYCLE = 1.26      # 하이퍼 트리거 없이 트리거가 한 바퀴 도는 초
SILENT = ("Set Alliance Status", "Run AI Script", "Center View", "Set Mission Objectives", "Leaderboard Computer Players",
          "Leader Board Kills", "Remove Unit", "Minimap Ping", "Preserve Trigger")


def make(path=PONDS, change=None, **how):
    design = recipe.load(path)
    if change:
        change(design)
    return recipe.Plan(STATS, design, **how)


def parse(text):
    out = []
    for block in text.split(scmap.TRIGGER_SEP):
        owners = [int(n) for n in re.findall(r"Player (\d)", block[:block.index("{")])]
        head, body = block.split("Actions:")
        calls = [re.findall(r"^\t([A-Z][^(\n]*)\((.*)\);$", part, re.M) for part in (head, body)]
        rows = [[(name, [a.strip().strip('"') for a in re.findall(r'"[^"]*"|[^,]+', args)])
                 for name, args in part] for part in calls]
        out.append({"owners": owners, "when": rows[0], "do": rows[1], "done": set()})
    return out


class Game:
    """트리거 해석기. kill(자리, 시각) 은 기지 앞까지 온 적을 한 주기에 잡는 비율(0~1)."""

    def __init__(self, plan, seats, kill, leave=None):
        self.rows, self.plan, self.kill, self.leave = parse(plan.triggers()), plan, kill, leave or {}
        self.present, self.deaths, self.score, self.result = set(seats), {}, {}, {}
        self.walls = {p: 100.0 for p in seats}
        self.ore, self.made = dict.fromkeys(plan.seats, 0), dict.fromkeys(plan.seats, 0)
        self.time, self.hunt, self.foes, self.said, self.most, self.calls = 0.0, 1, [], [], 0, []

    def who(self, word, me):
        return me if word == "Current Player" else int(word.split()[-1])

    def count(self, seat):
        return 8 if self.walls.get(seat, 0) > 0 and seat in self.present else 0

    def near(self, place):
        """foes 는 [유닛, 자리, 있는 곳, 남은 주기]."""
        spot, seat = place[:-1], int(place[-1])
        return [f for f in self.foes if f[1] == seat and (f[2] == spot or spot == "lane")]

    def holds(self, me, name, a):
        def cmp(value, how, number):
            return {"At least": value >= int(number), "At most": value <= int(number), "Exactly": value == int(number)}[how]
        if name == "Always":
            return True
        if name == "Elapsed Time":
            return cmp(self.time / .672, *a)
        who = self.who(a[0], me)
        if name == "Deaths":
            return cmp(self.deaths.get((who, a[1]), 0), a[2], a[3])
        if name == "Score":
            return cmp(self.score.get(who, 0), a[2], a[3])
        if name == "Command":
            return cmp(len(self.foes) if who == 8 else self.count(who), a[2], a[3])
        if name == "Bring":
            return cmp(len(self.near(a[2])) if who == 8 else self.count(who), a[3], a[4])
        raise AssertionError(f"모르는 조건 {name}")

    def act(self, me, name, a):
        def change(table, key, how, number):
            old, n = table.get(key, 0), int(number)
            table[key] = max(0, {"Set To": n, "Add": old + n, "Subtract": old - n}[how])
        if name == "Set Deaths":
            # 게임은 비어 있거나 나간 사람 자리와 P9~P12 의 칸을 바꾸지 않는다. 읽으면 옛 값이 나온다
            if self.who(a[0], me) not in self.present | {8}:
                return
            change(self.deaths, (self.who(a[0], me), a[1]), a[2], a[3])
            if a[:2] == ["Player 8", recipe.WAVE]:
                self.calls.append((int(a[3]), len(self.foes)))
        elif name == "Set Score":
            change(self.score, self.who(a[0], me), a[1], a[2])
        elif name == "Set Resources":
            change(self.ore, self.who(a[0], me), a[1], a[2])
        elif name == "Create Unit":
            seat = int(a[3][-1])
            if a[1] == self.plan.name(self.plan.roles["main"]["id"]):
                self.made[seat] += int(a[2])
            self.foes += [[a[1], seat, "nest", 0] for _ in range(int(a[2]))]
        elif name == "Order":
            for f in self.foes if a[2] == "Anywhere" else self.near(a[2]):
                if a[3] == "hunt":
                    if f[2] == "end" and self.count(f[1]) == 0:
                        f[1:] = [self.hunt, "way", 4]
                elif f[2] == "nest":
                    f[2:] = ["way", 8]
        elif name == "Move Location":
            self.hunt = self.who(a[0], me)
        elif name == "Kill Unit":
            self.walls[self.who(a[0], me)] = 0
        elif name == "Remove Unit At Location":
            gone = self.near(a[3])
            self.foes = [f for f in self.foes if not any(f is g for g in gone)]
        elif name in ("Victory", "Defeat"):
            self.result[me] = name
        elif name == "Display Text Message":
            self.said.append((me, a[1]))
        elif name not in SILENT:
            raise AssertionError(f"모르는 액션 {name}")

    def move(self):
        for f in self.foes:
            if f[2] == "way":
                f[3] -= 1
                if f[3] <= -6:
                    f[2] = "end"
            elif f[2] == "end" and self.walls.get(f[1], 0) > 0:
                self.walls[f[1]] -= .05
        for seat in self.present:
            field = [f for f in self.foes if f[1] == seat and (f[2] == "end" or f[2] == "way" and f[3] <= 0)]
            for f in field[:round(len(field) * self.kill(seat, self.time) + .49)] if self.count(seat) else []:
                self.foes = [g for g in self.foes if g is not f]
                self.score[seat] = self.score.get(seat, 0) + STATS_NAME[f[0]]["destroy_score"]

    def run(self, limit=4000):
        while self.time < limit and len(self.result) < len(self.present):
            for seat, when in self.leave.items():
                if self.time >= when:
                    self.present.discard(seat)
            for me in sorted(self.present) + [8]:
                for row in self.rows:
                    if me not in row["owners"] or me in row["done"] or me in self.result:
                        continue
                    if all(self.holds(me, *c) for c in row["when"]):
                        for call in row["do"]:
                            self.act(me, *call)
                        if not any(n == "Preserve Trigger" for n, _a in row["do"]):
                            row["done"].add(me)
            self.most = max(self.most, len(self.foes))
            self.move()
            self.time += CYCLE
        return self


class Flow(unittest.TestCase):
    def test_every_party_wins(self):
        """누가 어디 앉든 지지 않고 시작해, 앉은 줄로만 정해진 부대가 와서 이긴다."""
        for path in (PONDS, RIDGES):
            plan = make(path)
            n = len(plan.seats)
            for seats in [[p] for p in plan.seats] + [[1, n], [2, 3], list(plan.seats)]:
                with self.subTest(design=os.path.basename(path), seats=seats):
                    g = Game(plan, seats, lambda s, t: .6).run()
                    self.assertEqual(g.result, dict.fromkeys(seats, "Victory"))
                    for p in plan.seats:
                        self.assertEqual(g.made[p], plan.hordes * waves.HORDE_SIZE if p in seats else 0)
                    self.assertLess(g.most, recipe.UNIT_LIMIT)

    def test_next_wave_waits(self):
        """앞 무리가 정해진 수 아래로 줄어야 다음 무리가 온다. 안 잡으면 다음 무리도 안 온다."""
        plan = make()
        for seats in ([2], [1, 4, 5]):
            g = Game(plan, seats, lambda s, t: .3).run()
            for number, left in g.calls:
                self.assertLessEqual(left, plan.caps[plan.waves[max(0, number - 2)]["stage"]] * len(seats))
            self.assertEqual([n for n, _left in g.calls], list(range(1, len(plan.waves) + 1)))
        g = Game(plan, [1, 2], lambda s, t: 0).run()
        self.assertLessEqual(len(g.calls), 2)

    def test_undefended_loses(self):
        for seats in ([3], [1, 2, 3, 4, 5, 6]):
            g = Game(make(), seats, lambda s, t: 0).run()
            self.assertEqual(g.result, dict.fromkeys(seats, "Defeat"))

    def test_one_base_falls(self):
        """한 기지가 무너져도 남은 사람이 이어 간다. 뚫은 적은 남은 기지로 간다."""
        g = Game(make(), [1, 2, 5], lambda s, t: 0 if s == 2 else .7).run()
        self.assertEqual(g.walls[2], 0)
        self.assertEqual(g.result, {1: "Victory", 2: "Victory", 5: "Victory"})
        self.assertTrue(any("뚫렸" in text for _me, text in g.said))
        self.assertEqual(sum("기지를 잃었" in text for me, text in g.said), 1)

    def test_player_leaves(self):
        plan = make(RIDGES)
        g = Game(plan, [1, 3], lambda s, t: .6, leave={3: 120}).run()
        self.assertEqual(g.result, {1: "Victory"})
        self.assertLess(g.made[3], plan.hordes * waves.HORDE_SIZE)

    def test_player_leaves_any_time(self):
        """무리가 막 나오는 순간에 나가도 그 줄에서 적이 끝없이 나오지 않고 남은 사람은 이긴다."""
        for path, seats, gone in ((PONDS, [1, 4], 4), (RIDGES, [1, 2, 3, 4, 5], 3)):
            plan, start = make(path), []
            g = Game(plan, seats, lambda s, t: .6)
            act = g.act

            def watch(me, name, a):
                if name == "Set Deaths" and a[:2] == ["Player 8", recipe.WAVE]:
                    start.append(g.time)
                act(me, name, a)
            g.act = watch
            g.run()
            for when in start[2::9]:
                with self.subTest(design=os.path.basename(path), when=when):
                    g = Game(plan, seats, lambda s, t: .6, leave={gone: when + .01}).run()
                    self.assertEqual(g.result, {s: "Victory" for s in seats if s != gone})
                    self.assertLess(g.made[gone], plan.hordes * waves.HORDE_SIZE)

    def test_values_live_in_the_computer_slot(self):
        """게임은 빈 자리, 나간 자리, P9~P12 의 값을 바꾸지 않는다. 변수는 모두 컴퓨터 칸에 있고 서로 겹치지 않는다."""
        for path in (PONDS, RIDGES):
            for row in parse(make(path).triggers()):
                for name, a in row["do"]:
                    if name == "Set Deaths":
                        self.assertEqual(a[0], "Player 8")
        cells = [*recipe.HERE_NOW, *recipe.QUEUE, recipe.WAVE, recipe.GO, recipe.HEADS, recipe.ALERT, recipe.SHAKE]
        self.assertEqual(len(set(cells)), len(cells))
        self.assertFalse({STATS_NAME[c]["name"] for c in cells} & {STATS[str(r["id"])]["name"] for r in recipe.load("units.json")["enemies"]})

    def test_money_comes_only_from_kills(self):
        plan = make()
        g = Game(plan, [2], lambda s, t: .6).run()
        main = STATS[str(plan.roles["main"]["id"])]["destroy_score"]
        points = sum(plan.hordes * waves.HORDE_SIZE * main if r == "main" else
                     sum(w[r] for w in plan.waves) * STATS[str(plan.roles[r]["id"])]["destroy_score"] for r in plan.roles)
        money = plan.design["money"]
        self.assertLessEqual(abs(g.ore[2] - money["start"] - points // main * money["per_kill"]), money["per_kill"])

    def test_added(self):
        """단계와 트리거를 더 얹어도 기본 진행은 그대로다."""
        plan = make(add=[ADD], extra=[EVENT])
        self.assertEqual(len(plan.stages), len(make().stages) + 1)
        g = Game(plan, [1, 2], lambda s, t: .6).run()
        self.assertEqual(g.result, {1: "Victory", 2: "Victory"})
        self.assertEqual(g.made[1], plan.hordes * waves.HORDE_SIZE)
        said = [text for me, text in g.said if me == 2]
        self.assertEqual(sum("다른 적은 적으니" in text for text in said), 1)
        self.assertEqual(sum("미네랄 100" in text for text in said), 1)


class Choices(unittest.TestCase):
    def test_every_enemy(self):
        """걸어 다니는 적은 모두 떼로 고를 수 있고, 우리 편의 능력치나 무기를 건드리지 않는다."""
        for row in recipe.load("units.json")["enemies"]:
            with self.subTest(unit=row["label"]):
                others = [n for n in ("울트라", "드라군", "히드라", "아콘") if not row["label"].startswith(n)
                          and row["label"] not in ("큰 아콘", "토라스크", "헌터 킬러", "피닉스(드라군)", "쿠쿨자")][:2]
                how = dict(zip(("boss", "escort"), others or ("골리앗", "질럿")))
                if STATS[str(row["id"])]["flyer"]:
                    with self.assertRaises(recipe.RecipeError):
                        make(unit=row["label"], **how)
                    continue
                plan = make(unit=row["label"], **how)
                ours = {plan.ids[n] for n in plan.kit} | {30, 4, 6, 31}
                self.assertFalse({r["id"] for r in plan.roles.values()} & ours)
                guns = {}
                for number, d in plan.definitions().items():
                    for gun in d["weapons"]:
                        self.assertEqual(guns.setdefault(gun, number in ours), number in ours, f"무기 {gun}")
                parse(plan.triggers())

    def test_refused_words(self):
        for word in ("다크 템플러", "럴커", "없는유닛"):
            with self.assertRaises(recipe.RecipeError):
                make(unit=word)
        for bad in ({"hordes": 5}, {"level": "지옥"}):
            with self.assertRaises(recipe.RecipeError):
                make(**bad)

    def test_waves(self):
        for n in (60, 100, 170):
            self.assertEqual(sum(w["size"] for w in make(hordes=n).waves), n)

    def test_no_eud(self):
        self.assertNotRegex(make().triggers(), r"Memory|Masked|Player \d{2}")

    def test_buttons_follow_the_kit(self):
        """쓰는 유닛을 빼면 그 유닛에만 필요한 업그레이드와 기술도 함께 닫힌다."""
        self.assertEqual(make().techs, {0, 5, 34})
        self.assertEqual(make(RIDGES).techs, {3, 5})

        def no_vulture(d):
            del d["kit"]["Terran Vulture"]
        with self.assertRaisesRegex(recipe.RecipeError, "벌처 속업"):
            make(RIDGES, no_vulture)


class BadDesigns(unittest.TestCase):
    """일부러 망친 설계는 까닭을 알려 주고 거절한다."""

    def refuse(self, words, change, path=PONDS, build=False):
        with self.assertRaisesRegex((recipe.RecipeError, balance.TooWeak), words):
            plan = make(path, change)
            if build:
                with tempfile.TemporaryDirectory() as folder:
                    recipe.build(plan, os.path.join(folder, "x.scx"))
            else:
                balance.judge(plan)

    def test_no_design(self):
        r = subprocess.run([sys.executable, os.path.join(recipe.HERE, "recipe.py"), "x.scx"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("컨셉과 고민", r.stderr)

    def test_example_words_are_not_defaults(self):
        def rename(d):
            d["concept"] = "다른 맵"
        same = make(PONDS, rename).copied()
        self.assertIn("land", same)
        self.assertIn("briefing", same)
        self.assertEqual(make(PONDS).copied(), [])

    def test_too_easy_or_too_hard(self):
        self.refuse("40배|이깁니다", lambda d: [k.update(hp=k["hp"] * 40, damage=k.get("damage", 0) * 40) for k in d["kit"].values()
                                          if "damage" in k])
        self.refuse("버티지 못합니다|집니다", lambda d: (d["money"].update(per_kill=0, start=0), d["base"]["start"].update({"Terran Marine": 0}),
                                               [k.update(minerals=k["minerals"] * 40) for k in d["kit"].values() if "minerals" in k]))

    def test_one_unit_wins(self):
        self.refuse("골리앗만 뽑아도", lambda d: d["kit"]["Terran Goliath"].update(minerals=12))

    def test_road_blocked(self):
        def wall(d):
            d["land"]["features"].append({"kind": "언덕", "line": [[0, 44], [128, 44]], "width": 12})
        self.refuse("걸어갈 수 없습니다|막혔습니다", wall, build=True)

    def test_empty_field(self):
        self.refuse("빈 벌판|못 지나가는 땅", lambda d: d["land"].update(features=[], dress=0), build=True)

    def test_core_rules(self):
        """기지 한 줄, 맞은편의 적, 갈수록 느는 물량, 후반 대장은 이 놀이의 뼈대다."""
        self.refuse("한 줄", lambda d: d["land"]["bases"].__setitem__(2, [54, 30]))
        self.refuse("45~95", lambda d: d["land"]["nests"].__setitem__(0, [14, 40]))
        self.refuse("4배", lambda d: [s.update(size=[2, 2]) for s in d["stages"]])
        self.refuse("boss", lambda d: [s.pop("boss", None) for s in d["stages"]])
        self.refuse("뼈대", lambda d: d["base"]["buildings"].pop())

    def test_dead_buttons_and_words(self):
        self.refuse("쓰는 유닛이 없습니다", lambda d: d["upgrades"].update({"17": {"levels": 1, "minerals": 9, "more": 0, "seconds": 9}}))
        self.refuse("Science Facility", lambda d: d["upgrades"]["7"].update(levels=3))
        self.refuse("글이 비었", lambda d: d["text"].update(victory=""))
        self.refuse("조사는", lambda d: d["text"].update(start="${unit}이(가) 옵니다"))
        self.refuse("조사는", lambda d: d["text"].update(start="${unit}이 옵니다"))
        self.refuse("한꺼번에", lambda d: d.update(hordes=600))


    def test_colors(self):
        """목표와 승패에 정한 색이 없거나, 다른 색이거나, 색을 못 쓰는 화면에 넣으면 거절한다."""
        def plain(d):
            d["text"] = json.loads(re.sub(r"\\u000[2-7]", "", json.dumps(d["text"])))
        with self.assertRaises(recipe.RecipeError) as e:
            make(PONDS, plain)
        for where in ("objectives", "victory", "breach", "out", "defeat"):
            self.assertIn(where + ":", str(e.exception))
        self.refuse("start: .*u0011", lambda d: d["text"].update(start="\x11곧 옵니다"))
        self.refuse("title: ", lambda d: d["text"].update(title="\x03막기"))
        self.refuse("3번째.say: 대장", lambda d: d["stages"][2].update(say="\x03${boss가} 옵니다"))
        self.refuse("절반", lambda d: ([s.update(say="옵니다") for s in d["stages"] if "${boss" not in s["say"]],
                                     d["text"].update(start="시작", progress="막는 중", tips=[{"at": 9, "say": "안내"}] * 4)))
        self.assertNotRegex(make(PONDS).briefing(), r"\\x0")
        self.assertIn(r"\x03", make(PONDS).triggers())

    def test_every_wrong_cell_is_told(self):
        """어느 칸이 틀렸는지 모두 한꺼번에 알린다."""
        def change(d):
            d["kit"]["Terran Marine"].update(hp=0, armour=1)
            del d["foe"]["boss"]["dps"]
            d["stages"][2]["size"] = 3
        with self.assertRaises(recipe.RecipeError) as e:
            make(PONDS, change)
        for cell in ("kit.Terran Marine.hp", "kit.Terran Marine.armour", "foe.boss.dps", "3번째.size"):
            self.assertIn(cell, str(e.exception))

        def two(d):
            d["text"]["victory"] = ""
            d["land"]["bases"][2] = [53, 30]
        with self.assertRaises(recipe.RecipeError) as e:
            make(PONDS, two)
        self.assertRegex(str(e.exception), r"(?s)victory.*land")

    def test_written_twice(self):
        """같은 건물에 체력을 두 번 적으면 마지막 값만 남으므로 거절한다."""
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "twice.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"kit": {"Terran Barracks": {"hp": 1500}, "Terran Barracks": {"hp": 12000}}}')
            with self.assertRaisesRegex(recipe.RecipeError, "Terran Barracks"):
                recipe.load(path)

    def test_shared_unit_or_weapon(self):
        """떼·대장·호위·우리 편이 같은 유닛이나 무기를 쓰면 값이 덮이므로 거절한다."""
        self.refuse("같은 유닛", lambda d: d["foe"]["boss"].update(unit=d["foe"]["main"]["unit"]))
        self.refuse("같은 유닛", lambda d: d["foe"]["escort"].update(unit=d["foe"]["boss"]["unit"]))
        plan, real = make(), recipe.Plan.guns
        marine = plan.ids["Terran Marine"]
        gun = STATS[str(marine)]["ground_weapon"]
        try:            # 하늘 무기만 우리 마린과 겹치는 적이 있다고 치자
            recipe.Plan.guns = lambda self, n: (real(self, n)[0], real(self, n)[1] | ({gun} if n == self.roles["escort"]["id"] else set()))
            with self.assertRaisesRegex(recipe.RecipeError, "같은 무기"):
                make()
        finally:
            recipe.Plan.guns = real

    def test_pace(self):
        """무리가 겹쳐 쏟아지거나 한 단계에 오래 머물면 알린다."""
        plan = make()
        n = len(plan.waves)
        even = [20 * i for i in range(n)]
        self.assertEqual(balance.pace(plan, {"calls": even, "clock": 20 * n}), [])
        self.assertIn("next_when 을 줄이세요", balance.pace(plan, {"calls": [0, 1] + even[2:], "clock": 20 * n})[0])
        late = even[:-3] + [t + 200 for t in even[-3:]]
        self.assertTrue(any("막힙니다" in f for f in balance.pace(plan, {"calls": late, "clock": 20 * n + 200})))

    def test_draft_of_refused_land(self):
        def wall(d):
            d["land"]["features"].append({"kind": "언덕", "line": [[0, 44], [128, 44]], "width": 12})
        with tempfile.TemporaryDirectory() as folder:
            path, fault = recipe.sketch(make(PONDS, wall), os.path.join(folder, "x.scx"))
            self.assertTrue(path.endswith("x-NOT-PLAYABLE.scx") and os.path.exists(path))
            self.assertRegex(fault, "걸어갈 수 없습니다|막혔습니다")
            self.assertEqual(len(os.listdir(folder)), 1)


class Built(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.made = {}
        for name, path in (("a", PONDS), ("b", RIDGES)):
            plan, out = make(path), os.path.join(cls.dir.name, name + ".scx")
            recipe.build(plan, out)
            cls.made[name] = plan, out

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def cli(self, *args):
        return subprocess.run([scmap.find_cli(), *args], capture_output=True, text=True, check=True).stdout

    def tiles(self, plan, path):
        return scmap.Cli(path, recipe.install()).tiles(0, 0, plan.land.width, plan.land.height)

    def test_roundtrip(self):
        for _plan, path in self.made.values():
            self.assertIn("CHK 바이트 일치 : 예", self.cli("roundtrip", path))

    def test_map_is_read_back(self):
        """저장된 맵의 수치가 설계와 다르면 거절하고 맵을 남기지 않는다."""
        for plan, path in self.made.values():
            recipe.compare(plan, path)

        def wrong(name, offset, size):
            def fill(sections, plan):
                real(sections, plan)
                body = dict((n, b) for n, b in sections)["UNIx"]
                body[offset + plan.ids[name] * size] ^= 1
            return fill
        real, out = recipe.fill_tables, os.path.join(self.dir.name, "wrong.scx")
        try:
            for name, offset, size, cell in (("Terran Barracks", 229, 4, "kit.Terran Barracks.hp"),
                                             ("Terran Goliath", 228 * 7, 1, "kit.Terran Goliath.armor")):
                recipe.fill_tables = wrong(name, offset, size)
                with self.assertRaisesRegex(recipe.RecipeError, re.escape(cell)):
                    recipe.build(make(PONDS), out)
                self.assertFalse(os.path.exists(out))
        finally:
            recipe.fill_tables = real

    def test_same_design_same_map_other_seed_other_land(self):
        def seed(d):
            d["land"]["seed"] = 6
        plan, path = self.made["a"]
        again, other = make(PONDS), make(PONDS, seed)
        paths = [os.path.join(self.dir.name, n) for n in ("a2.scx", "a3.scx")]
        recipe.build(again, paths[0])
        recipe.build(other, paths[1])
        first = self.tiles(plan, path)
        self.assertEqual(first, self.tiles(again, paths[0]))
        self.assertEqual(plan.units(), again.units())
        self.assertNotEqual(first, self.tiles(other, paths[1]))

    def test_all_words_come_from_design(self):
        """설계의 모든 글에 표시를 붙여 만들면, 표시 없는 한글이 맵에 하나도 없다."""
        def mark(v):
            return ("@@" + v if isinstance(v, str) else [mark(x) for x in v] if isinstance(v, list)
                    else {k: mark(x) for k, x in v.items()} if isinstance(v, dict) else v)

        def change(d):
            d["text"] = mark(d["text"])
            for s in d["stages"]:
                s["say"] = "@@" + s["say"]
            for i, role in enumerate(d["foe"].values()):
                role["label"] = f"@@눈사람{i}"
        path = os.path.join(self.dir.name, "m.scx")
        recipe.build(make(PONDS, change), path)
        rows = [r for r in self.cli("string", "list", path).splitlines()[:-1] if re.search("[가-힣]", r)]
        self.assertGreater(len(rows), 30)
        self.assertEqual([r for r in rows if "@@" not in r], [])
        self.assertFalse([r for r in rows if re.search("저글링|히드라|울트라", r)])


if __name__ == "__main__":
    unittest.main()
