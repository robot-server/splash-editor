#!/usr/bin/env python3
"""자체 검사. python3 test_recipe.py  (SPLASH_CLI, SC_INSTALL 이 있어야 한다)

진행은 트리거 글을 한 바퀴씩 풀어 보는 작은 해석기로 본다. 게임을 돌리는 것이 아니다.
"""
import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import recipe  # noqa: E402
from recipe import balance, plan  # noqa: E402

EXAMPLES = os.path.join(recipe.HERE, "examples")
FIELD, CANYON = (plan.load(os.path.join(EXAMPLES, n)) for n in ("long-field.json", "canyon.json"))
STATS = recipe.unit_stats()
SLOTS = {k: "slot-" + k for k in recipe.SLOTS + recipe.FREE}


def args_of(line):
    name, inside = re.match(r"\s*([^(]+)\((.*)\);\s*$", line).groups()
    parts = re.findall(r'"(?:[^"\\]|\\.)*"|[^,]+', inside)
    return name.strip(), [p.strip().strip('"') for p in parts if p.strip()]


def parse(text):
    out = []
    for block in text.split(recipe.scmap.TRIGGER_SEP):
        who, rest = re.match(r"Trigger\((.*?)\)\{\n(.*)\}$", block, re.S).groups()
        cond, act = rest.split("\nActions:\n")
        out.append((re.findall(r'"([^"]+)"', who),
                    [args_of(l) for l in cond.splitlines()[1:] if l.strip()],
                    [args_of(l) for l in act.splitlines() if l.strip()]))
    return out


class Sim:
    def __init__(self, d, humans, extra=()):
        self.t = parse(recipe.scmap.TRIGGER_SEP.join(
            [recipe.triggers(d, SLOTS)]
            + [recipe.fill_extra(x, d, SLOTS) for x in extra]))
        self.inside = set()                 # (플레이어, 로케이션)
        self.humans = [f"Player {i}" for i in humans]
        self.units, self.deaths = {}, {}
        self.ignored = []                   # 게임이 무시했을 액션
        self.ore, self.log, self.end, self.cycle = {}, [], {}, 0
        self.spent, self.where = set(), {}

    def count(self, p, unit):
        return sum(n for (q, u), n in self.units.items()
                   if q == p and unit in ("Any unit", u))

    def live(self, p):
        """게임이 받아 주는 자리인가: 지금 들어와 있는 사람과 8번 컴퓨터뿐이다.
        P9~P12, 안 쓰는 자리, 빈 사람 자리, 나갔거나 진 사람 자리에 하는 일은 무시된다."""
        return p == recipe.SYSTEM or p in self.humans and self.end.get(p) != "Defeat"

    def leave(self, p):
        """판 도중에 나간다. 트리거가 멈추고 유닛은 중립이 되며, 데스 값은 옛 값으로 남는다."""
        self.humans.remove(p)
        self.kill([p])

    def ok(self, me, c):
        name, a = c
        cmp = lambda have, how, n: {"Exactly": have == int(n), "At least": have >= int(n),
                                    "At most": have <= int(n)}[how]
        who = me if a and a[0] == "Current Player" else a[0] if a else None
        if name == "Always":
            return True
        if name == "Elapsed Time":
            return cmp(self.cycle * 2, *a)
        if name == "Deaths":
            return cmp(self.deaths.get((who, a[1]), 0), a[2], a[3])
        if name == "Bring":
            return cmp(int((who, a[2]) in self.inside), a[3], a[4])
        if name == "Accumulate":
            return cmp(self.ore.get(who, 0), a[1], a[2])
        if name == "Command":
            return cmp(self.count(who, a[1]), a[2], a[3])
        raise AssertionError(name)

    def act(self, me, name, a):
        who = me if a and a[0] == "Current Player" else a[0] if a else None
        if str(who).startswith("Player ") and not self.live(who):
            self.ignored.append((name, *a))
            return
        if name == "Create Unit":
            self.units[who, a[1]] = self.units.get((who, a[1]), 0) + int(a[2])
        elif name == "Move Unit":
            self.where[who] = a[-1]
        elif name == "Remove Unit":
            self.units = {k: v for k, v in self.units.items() if k[0] != who}
        elif name == "Set Deaths":
            old = self.deaths.get((who, a[1]), 0)
            self.deaths[who, a[1]] = {"Set To": int(a[3]), "Add": old + int(a[3]),
                                 "Subtract": max(0, old - int(a[3]))}[a[2]]
        elif name == "Set Resources":
            self.ore[who] = self.ore.get(who, 0) + int(a[2]) * (-1 if a[1] == "Subtract" else 1)
        elif name == "Display Text Message":
            self.log.append((self.cycle, me, a[-1]))
        elif name in ("Victory", "Defeat"):
            self.end[me] = name

    def step(self):
        self.cycle += 1
        for p in [p for p in self.humans if self.live(p)] + [recipe.SYSTEM]:
            for i, (owners, conds, acts) in enumerate(self.t):
                if p in owners and (i, p) not in self.spent and all(self.ok(p, c) for c in conds):
                    for name, a in acts:
                        self.act(p, name, a)
                    if acts[-1][0] != "Preserve Trigger":
                        self.spent.add((i, p))

    def until_fight(self):
        for _ in range(60):
            self.step()
            if self.end or self.count(recipe.SYSTEM, "Any unit"):
                break
        self.step(), self.step(), self.step()
        return self.deaths[recipe.SYSTEM, SLOTS["stage"]]

    def kill(self, who):
        self.units = {k: v for k, v in self.units.items() if k[0] not in who}


def crowd(stage):
    return sum(f["count"] for f in stage["foes"])


class Flow(unittest.TestCase):
    def test_win_every_stage(self):
        for d in (FIELD, CANYON):
            me = d["roles"]["player"]["unit"]
            for humans in ([1], [3], [2, 4], [1, 2, 3], list(range(1, d["players"] + 1))):
                s, purse = Sim(d, humans), 0
                for n, stage in enumerate(d["stages"], 1):
                    self.assertEqual(s.until_fight(), n)
                    # 적 수는 몇 명이 하든 같다
                    self.assertEqual(s.count(recipe.SYSTEM, "Any unit"), crowd(stage))
                    for p in s.humans:
                        self.assertEqual(s.count(p, me), 1)
                        self.assertEqual(s.ore.get(p, 0), purse)
                        self.assertEqual(s.where[p], "start")
                    # 하나가 죽어도 끝나지 않고 다음 단계에서 돌아온다
                    s.kill(s.humans[1:])
                    s.step()
                    self.assertFalse(s.end)
                    s.kill([recipe.SYSTEM])
                    purse += d["reward"]
                for _ in range(5):
                    s.step()
                self.assertEqual(s.end, {p: "Victory" for p in s.humans})

    def test_next_wave_comes_at_once(self):
        """깬 뒤 다섯 바퀴(약 6초) 안에 다음 적이 나온다."""
        s = Sim(FIELD, [1])
        s.until_fight()
        s.kill([recipe.SYSTEM])
        before = s.cycle
        while not s.count(recipe.SYSTEM, "Any unit"):
            s.step()
        self.assertLessEqual(s.cycle - before, 5)

    def test_wipe_loses_at_once(self):
        for d in (FIELD, CANYON):
            for done in (0, 2):
                s = Sim(d, [1, 2])
                for _ in range(done):
                    s.until_fight()
                    s.kill([recipe.SYSTEM])
                s.until_fight()
                s.kill(s.humans)
                for _ in range(3):
                    s.step()
                self.assertEqual(s.end, {p: "Defeat" for p in s.humans})

    def test_someone_leaves(self):
        """누가 언제 나가도 남은 사람은 끝까지 깨고, 남은 사람이 다 죽으면 진다."""
        for d in (FIELD, CANYON):
            for gone in ("Player 1", "Player 3"):
                for steps in range(6):              # 깬 직후의 박자마다 나가 본다
                    s = Sim(d, [1, 3])
                    s.until_fight()
                    s.kill([recipe.SYSTEM])
                    for _ in range(steps):
                        s.step()
                    s.leave(gone)
                    for n in range(2, len(d["stages"]) + 1):
                        self.assertEqual(s.until_fight(), n)
                        self.assertEqual(s.count(recipe.SYSTEM, "Any unit"), crowd(d["stages"][n - 1]))
                        s.kill([recipe.SYSTEM])
                    for _ in range(5):
                        s.step()
                    self.assertEqual(s.end, {p: "Victory" for p in s.humans})
                s = Sim(d, [1, 3])
                s.until_fight()
                s.leave(gone)
                s.step()
                self.assertFalse(s.end)             # 한 명이 나갔다고 남은 사람이 지지 않는다
                s.kill(s.humans)
                for _ in range(3):
                    s.step()
                self.assertEqual(s.end, {p: "Defeat" for p in s.humans})

    def test_nothing_is_kept_in_dead_slots(self):
        """값을 두는 칸은 8번뿐이고, 얹는 예시도 자기 칸만 쓴다."""
        for d in (FIELD, CANYON):
            for owners, conds, acts in parse(recipe.triggers(d, SLOTS)):
                for name, a in conds + acts:
                    if name in ("Deaths", "Set Deaths"):
                        self.assertEqual(a[0], recipe.SYSTEM)
            s = Sim(d, [2], [read("bonus.txt"), read("heal.txt")])
            for _ in d["stages"]:
                s.until_fight()
                s.kill([recipe.SYSTEM])
            s.step(), s.step()
            self.assertEqual(s.end, {"Player 2": "Victory"})
            self.assertLessEqual({x[0] for x in s.ignored}, {"Set Alliance Status"})      # 빈자리와의 동맹은 없어도 된다

    def test_the_tool_ignores_what_the_game_ignores(self):
        s = Sim(FIELD, [2])
        for who in ("Player 1", "Player 7", "Player 9", "Player 12"):
            s.act(recipe.SYSTEM, "Set Deaths", [who, "x", "Set To", "3"])
            s.act(recipe.SYSTEM, "Create Unit", [who, "Terran Marine", "1", "start"])
            self.assertEqual((s.deaths.get((who, "x"), 0), s.count(who, "Any unit")), (0, 0))
        self.assertEqual(len(s.ignored), 8)
        s.act("Player 2", "Set Deaths", ["Current Player", "x", "Set To", "3"])
        s.leave("Player 2")
        s.act(recipe.SYSTEM, "Set Deaths", ["Player 2", "x", "Set To", "0"])
        self.assertEqual(s.deaths["Player 2", "x"], 3)

    def test_simultaneous_death_counts_as_clear(self):
        s = Sim(FIELD, [1])
        s.until_fight()
        s.kill(s.humans + [recipe.SYSTEM])
        self.assertEqual(s.until_fight(), 2)

    def test_messages_do_not_repeat(self):
        s = Sim(FIELD, [1])
        s.until_fight()
        for _ in range(50):
            s.step()
        self.assertEqual(len(s.log), len({t for _, _, t in s.log}))

    def test_foes_patrol_between_both_ends(self):
        text = recipe.triggers(FIELD, SLOTS)
        for a, b in (("foe", "start"), ("start", "foe")):
            self.assertIn(f'Order("Player 8", "Any unit", "{a}", "{b}", patrol)', text)

    def test_flying_facility_goes_home(self):
        s = Sim(FIELD, [2])
        s.inside = {("Player 2", "arena")}
        s.step()
        self.assertEqual(s.where["Player 2"], "shop2")


def read(name):
    with open(os.path.join(EXAMPLES, name), encoding="utf-8") as f:
        return f.read().strip()


def longer(d):
    """마지막 앞에 단계 하나를 더한 설계."""
    raw = copy.deepcopy(d)
    raw["stages"].insert(-1, dict(raw["stages"][-2], title="한 번 더", tip="하나씩 잡으세요.",
                                  foes=raw["stages"][-2]["foes"][:1]))
    return plan.prepare(raw)


class Extra(unittest.TestCase):
    """단계를 더하거나 트리거를 얹어도 기본 진행이 그대로인지."""

    def play(self, d, extra):
        s, trace = Sim(d, [1, 2], extra), []
        for _ in d["stages"]:
            trace.append((s.until_fight(), s.count(recipe.SYSTEM, "Any unit")))
            s.kill([recipe.SYSTEM])
        for _ in range(5):
            s.step()
        return s, trace

    def test_same_flow(self):
        for d in (FIELD, longer(CANYON)):
            plain, a = self.play(d, [])
            added, b = self.play(d, [read("bonus.txt"), read("heal.txt")])
            self.assertEqual(a, b)
            self.assertEqual([n for n, _ in a], list(range(1, len(d["stages"]) + 1)))
            self.assertEqual(plain.end, added.end)
            self.assertEqual(set(plain.end.values()), {"Victory"})
            self.assertEqual(added.ore["Player 1"], plain.ore["Player 1"] + 1)   # 보너스 한 번

    def test_heal_once_per_stage(self):
        s = Sim(FIELD, [1], [read("heal.txt")])
        s.until_fight()
        s.ore["Player 1"] = 5
        s.inside = {("Player 1", "heal")}
        for want in (4, 3):
            for _ in range(5):
                s.step()
            self.assertEqual(s.ore["Player 1"], want)
            s.kill([recipe.SYSTEM])
            s.until_fight()
            s.ore["Player 1"] -= FIELD["reward"]

    def test_bad_extras(self):
        with self.assertRaises(ValueError):
            recipe.fill_extra("{{nothing}}", FIELD, SLOTS)
        for bad in (dict(locations=["arena=1,1,2,2"]), dict(locations=["shop1=1,1,2,2"]),
                    dict(locations=["x=90,1,9,2"]),
                    dict(units=["Zerg Zergling@10,10,8"]), dict(units=["없음@1,1,1"])):
            with self.subTest(bad), self.assertRaises(ValueError):
                recipe.check_extra(recipe.parse_extra(**bad), FIELD, STATS)


class Rejects(unittest.TestCase):
    """일부러 망친 설계가 까닭과 함께 거절되는지."""

    def why(self, change, base=CANYON):
        d = copy.deepcopy(base)
        change(d)
        with self.assertRaises(plan.Rejected) as got:
            recipe.inspect(plan.prepare(d), STATS)
        return str(got.exception)

    def test_examples_pass(self):
        for d in (FIELD, CANYON):
            recipe.inspect(copy.deepcopy(d), STATS)

    def test_no_design_makes_nothing(self):
        with mock.patch("sys.stderr"):
            self.assertEqual(recipe.main(["nothing.scx"]), 2)
        self.assertFalse(os.path.exists("nothing.scx"))

    def test_leaving_the_original_core(self):
        """배운 맵의 규칙과 구도에서 벗어나면 안 된다."""
        self.assertIn("재도전은 없습니다", self.why(lambda d: d.update(retries=2)))
        self.assertIn("바로 다음 적이", self.why(lambda d: d.update(prep_seconds=15)))
        self.assertIn("값이 오르지 않습니다", self.why(lambda d: d.update(upgrades={"attack": {"price": 3}})))
        self.assertIn("start 와 foe 둘", self.why(lambda d: d["places"].update(west=[30, 40, 6, 6])))
        self.assertIn("한곳에서", self.why(lambda d: d["stages"][1]["foes"][0].update(at="west")))
        self.assertIn("한곳에서", self.why(lambda d: d["stages"][1]["foes"][0].update(shared=True)))
        self.assertIn("late", self.why(lambda d: d["stages"][1].update(late={"every_seconds": 9})))
        self.assertIn("reward 는", self.why(lambda d: d.update(reward=5)))
        self.assertIn("1대1", self.why(lambda d: d["stages"][-1]["foes"][0].update(count=3)))
        self.assertIn("몰려오는 단계", self.why(lambda d: [s["foes"][0].update(count=2) for s in d["stages"][:3]]))
        self.assertIn("7~12", self.why(lambda d: d.update(stages=d["stages"][-3:])))
        pillar = {"draw": "oval", "at": [48, 60], "size": [3, 3], "with": "wall"}
        self.assertIn("경기장 안에 벽", self.why(lambda d: d["terrain"].append(pillar)))

    def test_terrain(self):
        rect = lambda what, *box: (lambda d: d["terrain"].append({"draw": "rect", "box": list(box), "with": what}))
        self.assertIn("길이 없습니다", self.why(rect("wall", 20, 47, 56, 2)))        # 길을 끊었다
        self.assertIn("벽이 없는 바닥", self.why(rect("wall", 44, 14, 3, 3)))         # 나올 자리를 막았다
        self.assertIn("좁은 목", self.why(rect("wall", 20, 45, 34, 4)))
        self.assertIn("경기장과 이어집니다", self.why(rect("floor", 16, 70, 12, 3)))
        self.assertIn("못 걷는 칸이", self.why(lambda d: d.update(size=[128, 128])))
        self.assertIn("한 칸짜리 틈", self.why(rect("floor", 70, 77, 7, 1)))
        self.assertIn("칸 넘게 띄우세요", self.why(lambda d: d["places"].update(foe=[44, 50, 8, 8])))
        self.assertIn("겹치거나", self.why(lambda d: d["shops"].update(facility=[4, 3])))

        def box(d):
            d["terrain"] = [{"draw": "rect", "box": [24, 4, 48, 88], "with": "floor"}] + d["terrain"][-4:]
        found = self.why(box)
        self.assertIn("밋밋합니다", found)
        self.assertIn("빈 벌판", found)

    def test_rules(self):
        self.assertIn("고민할 것이 없으면", self.why(lambda d: d.update(dilemmas=[])))
        self.assertIn("모르는 적 역할", self.why(lambda d: d["stages"][0]["foes"][0].update(role="없음")))
        self.assertIn("되풀이", self.why(lambda d: [s.update(foes=d["stages"][0]["foes"])
                                                 for s in d["stages"][:-1]]))
        self.assertIn("한곳에 다 나오지", self.why(lambda d: d["stages"][0]["foes"][0].update(count=40)))
        with self.assertRaises(plan.Rejected):
            plan.prepare({"concept": "빈 설계"})

    def test_unknown_and_missing_cells(self):
        """적은 값이 말없이 버려지거나 덮이지 않는다."""
        role = lambda name, **kw: (lambda d: d["roles"][name].update(kw))
        self.assertIn("damage 는 모르는 칸", self.why(role("hydra", stats={"hp": 60, "damage": 30})))
        self.assertIn("roles.hydra 의 hp", self.why(role("hydra", hp=60)))
        self.assertIn("사이 정수", self.why(role("hydra", stats={"armor": 300})))
        self.assertIn("마지막에 적은 값만", self.why(
            lambda d: d["roles"].update(tough={"unit": "Zerg Hydralisk", "stats": {"hp": 900}})))
        self.assertIn("speeed 는 모르는", self.why(lambda d: d.update(speeed=1)))
        self.assertIn("shops 에 facility", self.why(lambda d: d["shops"].pop("facility")))
        self.assertIn("width 칸이 없습니다", self.why(lambda d: d["terrain"][1].pop("width")))
        self.assertIn("count 칸이 없습니다", self.why(lambda d: d["stages"][0]["foes"][0].pop("count")))

    def test_every_problem_is_told_at_once(self):
        def many(d):
            d["reward"] = 9
            d["roles"]["hydra"]["unit"] = "없는 유닛"
            d["text"]["intro"] = ""
            d["places"]["foe"] = [44, 50, 8, 8]
        found = self.why(many)
        for word in ("reward 는", "모르는 유닛", "intro 이 비었습니다", "칸 넘게 띄우세요",
                     "[roles]", "[terrain, places, shops]"):
            self.assertIn(word, found)

    def test_text(self):
        self.assertIn("비었습니다", self.why(lambda d: d["stages"][2].update(tip=" ")))
        self.assertIn("조사를 둘 다", self.why(lambda d: d["text"].update(intro="마린을(를) 잡으세요")))
        self.assertIn("모르는 자리표", self.why(lambda d: d["text"].update(failed="{lives}번 남음")))
        self.assertIn("깁니다", self.why(lambda d: d["text"].update(intro="가" * 200)))
        self.assertIn("속업이 없는 맵", self.why(lambda d: d["roles"]["player"].update(unit="Terran Marine")))

    def test_colors(self):
        """이기고 지는 것과 할 일이 색으로 갈린다."""
        for key, (hue, *_) in {"intro": "\x03", "stage_line": "\x03", "cleared": "\x07", "failed": "\x06", "victory": "\x07"}.items():
            self.assertIn(f"{key} 에 색이 모자랍니다", self.why(lambda d: d["text"].update({key: d["text"][key].replace(hue, "\x02")})))
        for hue, what in (("\x03", "제목을 노랑"), ("\x07", "이기는 조건을 초록"), ("\x06", "지는 조건을 빨강")):
            self.assertIn(what, self.why(lambda d: d["text"].update(objectives=d["text"]["objectives"].replace(hue, "\x02"))))
        self.assertIn("마지막 적을 빨강", self.why(lambda d: d["stages"][-1].update(title="대장")))
        self.assertIn("tip 이 절반 넘게", self.why(lambda d: [s.update(tip="잡으세요.") for s in d["stages"]]))
        self.assertIn("조절 문자", self.why(lambda d: d["text"].update(intro="\x03위쪽\x11을 보세요")))
        for d in (FIELD, CANYON):
            self.assertIsNone(re.search(r"\\x0", recipe.briefing(d)))        # 브리핑은 색이 다르게 나온다

    def test_terrain_from_python(self):
        """지형을 파이썬으로 그린 설계도 같은 검사를 거친다."""
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "land.py"), "w", encoding="utf-8") as f:
                f.write("def draw(grid, d):\n    for y in range(10, 60):\n"
                        "        for x in range(30, 70):\n            grid[y][x] = 'floor'\n")
            found = self.why(lambda d: d.update(terrain="land.py", _path=os.path.join(folder, "mine.json")))
        self.assertIn("자리 start 는", found)          # 그린 네모 밖이다
        self.assertNotIn("자리 foe 는", found)         # 그린 네모 안이다
        self.assertIn("canyon.json", found)

    def test_copied_example(self):
        found = self.why(lambda d: d.update(_path="/somewhere/mine.json", players=3))
        self.assertIn("canyon.json", found)
        self.assertNotIn("long-field.json", found)       # 두 예시끼리는 닮지 않았다


class Balance(unittest.TestCase):
    def judge(self, change):
        d = copy.deepcopy(FIELD)
        d["players"] = 1
        change(d)
        d = plan.prepare(d)
        ids, grid = recipe.inspect(d, STATS)
        return "\n".join(balance.problems(recipe.measure(d, STATS, ids, grid, 6), d))

    def test_too_easy(self):
        found = self.judge(lambda d: d["roles"]["player"].update(
            stats={"hp": 3000, "shields": 0, "armor": 50}))
        for word in ("너무 쉽습니다", "서서 쏘기만", "고르는 재미가", "속업이 쓸모없습니다"):
            self.assertIn(word, found)

    def test_too_hard(self):
        self.assertIn("너무 어렵습니다", self.judge(lambda d: d["roles"]["player"].update(
            stats={"hp": 12, "shields": 0, "armor": 0})))

    def test_foes_that_cannot_be_killed(self):
        self.assertIn("너무 어렵습니다", self.judge(lambda d: d["roles"]["boss"].update(
            stats={"hp": 5000, "shields": 0, "armor": 200})))

    def test_one_stage_out_of_step(self):
        """한 단계에서만 막히거나, 한 단계만 너무 길거나 짧은 것."""
        good = [(1., 1., 30., 0.)] * len(FIELD["stages"])

        def told(n, row):
            rows = good[:n] + [row] + good[n + 1:]
            clear = {"잘 고름": .5, "공업만": 0., "방업만": 0.}
            return "\n".join(balance.problems({"clear": clear, "stages": {"잘 고름": rows}}, FIELD))

        self.assertEqual(told(4, good[0]), "")
        self.assertIn("5단계", told(4, (.5, 1., 30., 0.)))
        self.assertIn("에서만 막힙니다", told(4, (.5, 1., 30., 0.)))
        self.assertIn("훨씬 깁니다", told(4, (1., 1., 140., 0.)))
        self.assertIn("만에 끝납니다", told(4, (1., 1., 5., 0.)))

    def test_spending(self):
        shop = {"speed": 1, "attack": 3, "armor": 3}
        self.assertEqual(balance.greedy(shop, 1, 5, ("speed", "attack", "armor")),
                         [(0, 0, 0), (1, 0, 0), (1, 1, 0), (1, 2, 0), (1, 3, 0)])
        self.assertEqual(balance.spend(shop, (0, 0, 0), 2),
                         {(1, 1, 0), (1, 0, 1), (0, 1, 1), (0, 2, 0), (0, 0, 2)})
        self.assertEqual(balance.spend({"attack": 1}, (0, 1, 0), 2), {(0, 1, 0)})     # 다 올렸다
        self.assertAlmostEqual(balance.rate([(.5,), (.5,)], 2), .25)
        self.assertEqual(balance.rate([(1.,)], 2), 0.)                               # 도중에 멈췄다


class Josa(unittest.TestCase):
    """숫자 뒤 조사가 읽는 소리에 맞는지."""
    # 수: (을/를, 이/가, 은/는, 과/와, 으로/로)
    CLOSED, RIEUL, OPEN = ("을", "이", "은", "과", "으로"), ("을", "이", "은", "과", "로"), ("를", "가", "는", "와", "로")
    WANT = {0: CLOSED, 1: RIEUL, 2: OPEN, 3: CLOSED, 4: OPEN, 5: OPEN, 6: CLOSED, 7: RIEUL, 8: RIEUL, 9: OPEN,
            10: CLOSED, 100: CLOSED, 1000: CLOSED, 10000: CLOSED,
            11: RIEUL, 12: OPEN, 20: CLOSED, 102: OPEN, 1500: CLOSED, 2008: RIEUL}

    def test_after_numbers(self):
        for n, want in self.WANT.items():
            for k, right in enumerate(want):
                for wrote in {self.CLOSED[k], self.OPEN[k]}:         # 어느 쪽으로 적어도 맞는 쪽이 나온다
                    self.assertEqual(recipe.fill("미네랄 {reward}" + wrote + " 받아", reward=n), f"미네랄 {n}{right} 받아")

    def test_what_is_left_alone(self):
        for text in ("1이나 2", "3단계를 깨면", "2이다", "벌처를 2대로", "1~4인", "적은 5마리"):
            self.assertEqual(recipe.josa(text), text)
        self.assertEqual(recipe.josa("\x042\x02을."), "\x042\x02를.")

    def test_every_line_of_the_map(self):
        """미네랄이 1이든 2든 트리거와 브리핑 어디에도 틀린 조사가 없다."""
        for d in (FIELD, CANYON):
            for reward in (1, 2):
                d = dict(copy.deepcopy(d), reward=reward)
                for text in (recipe.triggers(d, SLOTS), recipe.briefing(d)):
                    text = re.sub(r"\\x[0-9A-F]{2}", "", text)
                    self.assertIsNone(re.search(r"2(을|이|은|과|으로)(?![가-힣])|1(를|가|는|와|으로)(?![가-힣])", text))


class Units(unittest.TestCase):
    def swap(self, **units):
        d = copy.deepcopy(FIELD)
        for role, name in units.items():
            d["roles"][role]["unit"] = name
        return d, recipe.resolve(d, STATS)

    def test_blocked(self):
        for role, name in (("hydra", "Zerg Mutalisk"), ("hydra", "Terran Bunker"), ("hydra", "Zerg Lurker"),
                           ("hydra", "Terran Medic"), ("hydra", "Spider Mine"),
                           ("hydra", "Mining Platform (Unused)"), ("hydra", "Infested Terran"),
                           ("hydra", "Zerg Zergling"), ("hydra", "Terran Siege Tank (Siege Mode)"),
                           ("player", "Protoss Dragoon"), ("player", "Infested Duran"), ("hydra", "없는 유닛")):
            with self.subTest(name), self.assertRaises(ValueError):
                self.swap(**{role: name})

    def test_every_button_is_useful(self):
        """고를 수 있는 조종 유닛마다: 여는 강화는 올릴 건물이 있고 그 유닛에 듣는다."""
        built_in = {0: "Terran Engineering Bay", 7: "Terran Engineering Bay",
                    1: "Terran Armory", 8: "Terran Armory", recipe.THRUSTERS: plan.SHOP}
        seen = 0
        for uid, row in STATS.items():
            try:
                d, ids = self.swap(player=row["name"])
            except ValueError:
                continue
            seen += 1
            gun = balance.weapon(STATS, int(uid))
            d["lab"] = plan.LABS[gun["ground_dmg_upgrade"]]
            d = dict(plan.prepare(d), lab=d["lab"])
            self.assertEqual("speed" in d["shop"], row["name"] in balance.SPEED_UNITS)
            self.assertGreater(gun["ground_bonus"], 0, row["name"])
            placed = {name for name, _, _ in plan.buildings(d, 0)} - {plan.FACILITY}
            self.assertEqual({built_in[u] for u in recipe.open_upgrades(d, ids, STATS)}, placed, row["name"])
        self.assertGreater(seen, 10)

    def test_only_affordable_levels(self):
        self.assertEqual(FIELD["shop"], {"attack": 9, "armor": 9, "speed": 1})
        self.assertEqual(CANYON["shop"], {"attack": 14, "armor": 14, "speed": 1})

    def test_hidden_foes_can_be_seen(self):
        """숨은 적을 쓰는 설계는 배운 맵처럼 컴퓨터와 시야를 나눈다."""
        self.assertIn("Protoss Dark Templar", {r["unit"] for r in FIELD["roles"].values()})
        self.assertIn('Run AI Script("+Vi7")', recipe.triggers(FIELD, SLOTS))


class Built(unittest.TestCase):
    """예시 맵, 단계와 트리거를 더 얹은 맵, 유닛과 글을 모두 바꾼 맵을 만들어 들여다본다."""
    SWAP = {"player": "Terran Goliath", "ling": "Zerg Broodling", "zealot": "Terran Firebat",
            "marine": "Terran Ghost", "hydra": "Tassadar (Templar)", "tank": "Protoss Archon",
            "fast": "Zerg Drone", "dark": "Fenix (Zealot)", "boss": "Edmund Duke (Tank Mode)"}

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.base, cls.more, cls.alt = (os.path.join(cls.dir.name, n + ".scx")
                                       for n in ("base", "more", "alt"))

        def mark(v):
            if isinstance(v, str):
                return "ALT" + "".join(re.findall(r"\{\w+\}", v))
            if isinstance(v, dict):
                return {k: mark(x) for k, x in v.items()}
            return [mark(x) for x in v]

        alt = copy.deepcopy(FIELD)
        for role, name in cls.SWAP.items():
            alt["roles"][role]["unit"] = name
        alt["text"] = mark(alt["text"])
        for s in alt["stages"]:
            s.update(title="ALT", tip="ALT")
        cls.designs = {cls.base: FIELD, cls.more: longer(CANYON), cls.alt: plan.prepare(alt)}
        recipe.build(cls.base, FIELD, STATS)
        recipe.build(cls.more, cls.designs[cls.more], STATS, recipe.parse_extra(
            [os.path.join(EXAMPLES, n) for n in ("bonus.txt", "heal.txt")],
            ["heal=46,30,4,4"], ["Terran Beacon@48,32,12"]))
        with mock.patch.object(plan, "check_text", return_value=[]):
            recipe.build(cls.alt, cls.designs[cls.alt], STATS)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def text(self, path):
        """트리거·브리핑을 풀어 쓴 글과 문자열 표 전체."""
        inst, out = recipe.scmap.find_install(), ""
        for kind in ("trigger", "briefing"):
            txt = path + f".{kind}.txt"
            subprocess.run([recipe.scmap.find_cli(), kind, "show", path, txt, "--install", inst],
                           capture_output=True, check=True)
            with open(txt, encoding="utf-8") as f:
                out += f.read()
        table = subprocess.run([recipe.scmap.find_cli(), "string", "list", path],
                               capture_output=True, text=True, check=True).stdout
        # 번호가 붙은 줄만 맵의 문자열이다. 마지막 줄은 CLI 가 찍는 합계다.
        return out + "\n".join(l for l in table.splitlines() if re.match(r"\s*\d+\s", l))

    def test_roundtrip(self):
        for path in (self.base, self.alt, self.more):
            r = subprocess.run([recipe.scmap.find_cli(), "roundtrip", path], capture_output=True)
            self.assertEqual(r.returncode, 0)

    def test_buildings_stand_apart(self):
        for path, each in ((self.base, 3), (self.more, 3), (self.alt, 2)):
            people = self.designs[path]["players"]
            out = subprocess.run([recipe.scmap.find_cli(), "unit", "list", path,
                                  "--limit", "9999"], capture_output=True, text=True).stdout
            spots = re.findall(r"^\s*\d+\s+(\d+),\s*(\d+)\s+P.*\[무적\]", out, re.M)
            self.assertEqual(len(spots), each * people)
            # 속도 강화를 받는 유닛일 때만 머신샵이 있다
            self.assertEqual(out.count(plan.SHOP), people if each == 3 else 0)
            self.assertEqual(len(set(spots)), len(spots))

    def test_map_holds_the_design(self):
        """저장한 맵을 다시 읽으면 설계의 값이 그대로 있고, 어긋나면 찾아낸다."""
        for path, d in self.designs.items():
            ids = recipe.resolve(d, STATS)
            self.assertEqual(recipe.differences(path, d, STATS, ids), [])
        d, ids = copy.deepcopy(FIELD), recipe.resolve(FIELD, STATS)
        d["roles"]["hydra"]["stats"] = {"hp": 1500, "shields": 1, "armor": 99}
        d["stages"][0]["foes"][0]["count"] = 29
        d["shop"]["attack"] = 1
        found = "\n".join(recipe.differences(self.base, d, STATS, ids))
        for word in ("의 hp: 설계는 1500", "의 shields", "의 armor", "끝 단계", "29마리"):
            self.assertIn(word, found)

    def test_wrong_value_stops_the_map(self):
        """설계와 다른 값이 들어가면 맵을 내보내지 않는다. 이름만 바꾼 유닛의 능력치도 본다."""
        d, edit = copy.deepcopy(FIELD), recipe.scmap.Cli.edit
        d["text"]["unit_names"] = {r: "이름" for r in d["roles"]}
        for spec in d["roles"].values():
            spec.pop("stats", None)
        out = os.path.join(self.dir.name, "named.scx")
        recipe.build(out, copy.deepcopy(d), STATS)

        def twice(cli, *a, **kw):               # 같은 유닛에 나중 값이 덮어쓴 것처럼 만든다
            got = edit(cli, *a, **kw)
            if a[1:2] == ("sync-weapons",):
                edit(cli, "unitdef", "set", cli.path, str(recipe.resolve(d, STATS)["hydra"]), "--hp", "12000")
            return got

        bad = os.path.join(self.dir.name, "bad.scx")
        with mock.patch.object(recipe.scmap.Cli, "edit", twice), self.assertRaises(plan.Rejected) as got:
            recipe.build(bad, copy.deepcopy(d), STATS)
        self.assertIn("맵은 12000", str(got.exception))
        self.assertFalse(os.path.exists(bad))

    def test_rejected_land_can_be_kept(self):
        d = copy.deepcopy(CANYON)
        d["terrain"].append({"draw": "rect", "box": [20, 47, 56, 2], "with": "wall"})
        name = os.path.join(self.dir.name, "cut")
        with open(name + ".json", "w", encoding="utf-8") as f:
            json.dump({k: v for k, v in d.items() if k not in ("shop", "lab", "_path")}, f)
        with mock.patch("sys.stderr"):
            self.assertEqual(recipe.main(["--design", name + ".json", name + ".scx", "--keep-rejected"]), 1)
        self.assertFalse(os.path.exists(name + ".scx"))
        self.assertTrue(os.path.exists(name + "-REJECTED.scx"))

    def test_only_used_buttons_are_open(self):
        """막은 뒤 쓰는 것만 열렸는지. 모든 플레이어가 기본값을 따르는 것까지 본다."""
        for path, count in ((self.base, 3), (self.more, 3), (self.alt, 2)):
            c, d = recipe.chunks(path), self.designs[path]
            want = recipe.open_upgrades(d, recipe.resolve(d, STATS), STATS)
            self.assertEqual(len(want), count)
            up = c[b"PUPx"]
            self.assertEqual({i: n for i, n in enumerate(up[24 * 61:25 * 61]) if n}, want)
            self.assertEqual(set(up[26 * 61:]), {1})
            for i in want:                      # 강화값은 단계마다 받는 미네랄로 살 수 있어야 한다
                self.assertEqual(c[b"UPGx"][i], 0)
                out = subprocess.run([recipe.scmap.find_cli(), "upgrade", "get", path, str(i)],
                                     capture_output=True, text=True).stdout
                self.assertRegex(out, r"미네랄\s*: 1 \(\+0/")
                self.assertRegex(out, r"연구 시간\s*: 0 ")
            tech, units = c[b"PTEx"], c[b"PUNI"]
            self.assertFalse(any(tech[:24 * 44]) or any(tech[26 * 44:]))
            self.assertFalse(any(units[:12 * 228]) or any(units[13 * 228:]))

    def test_terrain_is_as_drawn(self):
        """모의가 본 지형과 맵에 깔린 지형이 같은지. 건물 자리만 다를 수 있다."""
        for path in (self.base, self.more):
            d = self.designs[path]
            want = [[r != "wall" for r in row] for row in plan.paint(d)]
            cli = recipe.scmap.Cli(path, recipe.scmap.find_install())
            grid = recipe.scmap.walk_grid(cli, d["tileset"], 0, 0, *d["size"])
            shops = {(x + a, y + b) for x, y in d["shops"]["at"] for a in range(d["shops"]["size"][0])
                     for b in range(d["shops"]["size"][1])}
            wrong = [(x, y) for y, row in enumerate(want) for x, v in enumerate(row)
                     if (x, y) not in shops and bool(grid[y * 4 + 1][x * 4 + 1]) != v]
            self.assertEqual(wrong, [])

    def test_nothing_old_left(self):
        base, alt = self.text(self.base), self.text(self.alt)
        old = {r: FIELD["roles"][r]["unit"] for r in self.SWAP}
        for role, name in old.items():
            self.assertGreater(base.count(name), 0, role)
            self.assertEqual(alt.count(name), 0, role)
        self.assertRegex(base, "[가-힣]")
        self.assertIsNone(re.search("[가-힣]", alt))


if __name__ == "__main__":
    unittest.main()
