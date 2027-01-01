"""떼 막기 레시피 검사: python3 test_recipe.py [Flow Choices BadDesigns AnyUnit Built Rebuilt]   (SPLASH_CLI 와 SC_INSTALL 이 있어야 한다)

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

import design     # 도구 폴더를 불러올 수 있게 해 주므로 맨 앞에 둔다
import balance
import recipe
import roster
import rules
import scmap

STATS = design.unit_table()
STATS_NAME = {s["name"]: s for s in STATS.values()}
PONDS, RIDGES, STATION, RAIDERS = ALL = [os.path.join(design.EXAMPLES, f"design-{n}.json") for n in ("ponds", "ridges", "station", "raiders")]
ADD, EVENT = os.path.join(design.EXAMPLES, "add.json"), os.path.join(design.EXAMPLES, "event.txt")
CYCLE = rules.CYCLE
SILENT = ("Set Alliance Status", "Run AI Script", "Center View", "Set Mission Objectives", "Leaderboard Computer Players", "Leader Board Points",
          "Leader Board Kills", "Remove Unit", "Minimap Ping", "Preserve Trigger", "Play WAV", "Modify Unit Hanger Count")


def make(path=PONDS, change=None, **how):
    d = design.load(path)
    if change:
        change(d)
    return design.Plan(STATS, d, **how)


def parse(text):
    out = []
    for block in text.split(scmap.TRIGGER_SEP):
        owners = [int(n) for n in re.findall(r"Player (\d+)", block[:block.index("{")])]
        head, body = block.split("Actions:")
        calls = [re.findall(r"^\t([A-Z][^(\n]*)\((.*)\);$", part, re.M) for part in (head, body)]
        rows = [[(name, [a.strip().strip('"') for a in re.findall(r'"[^"]*"|[^,]+', args)])
                 for name, args in part] for part in calls]
        out.append({"owners": owners, "when": rows[0], "do": rows[1], "done": set()})
    return out


class Game:
    """트리거 해석기. kill(자리, 시각) 은 기지 앞까지 온 적을 한 주기에 잡는 비율(0~1)."""

    def __init__(self, plan, seats, kill, leave=None):
        self.rows, self.plan, self.kill, self.leave = parse(rules.triggers(plan)), plan, kill, leave or {}
        self.present, self.deaths, self.result = set(seats), {}, {}
        self.score, self.custom = {}, {}
        self.walls = {p: 100.0 for p in seats}
        self.ore, self.made = dict.fromkeys(plan.seats, 0), dict.fromkeys(plan.lanes, 0)
        self.time, self.hunt, self.foes, self.said, self.most, self.calls, self.kinds, self.back, self.earned = 0.0, 1, [], [], 0, [], {}, 0, 0
        self.help, self.hunted = True, 0

    def who(self, word, me):
        return me if word == "Current Player" else int(word.split()[-1])

    def count(self, seat):
        return 8 if self.walls.get(seat, 0) > 0 and seat in self.present else 0

    def near(self, place, unit="Men"):
        """foes 는 [유닛, 자리, 있는 곳, 남은 주기]. nest 는 쪽과 자리가 함께 붙는다."""
        spot, seat = place[:-1], int(place[-1])
        return [f for f in self.foes if f[1] == seat and (f[2] == spot or spot == "lane") and unit in ("Men", "Any unit", f[0])]

    def holds(self, me, name, a):
        def cmp(value, how, number):
            return {"At least": value >= int(number), "At most": value <= int(number), "Exactly": value == int(number)}[how]
        if name == "Always":
            return True
        if name == "Elapsed Time":
            return cmp(self.time / scmap.GAME_TIME_UNIT, *a)
        who = self.who(a[0], me)
        if name == "Deaths":
            return cmp(self.deaths.get((who, a[1]), 0), a[2], a[3])
        if name == "Score":
            return cmp(self.score.get(who, 0), a[2], a[3])
        if name == "Command":
            return cmp(sum(a[1] in ("Men", f[0]) for f in self.foes) if who == 8 else self.count(who), a[2], a[3])
        if name == "Bring":
            return cmp(len(self.near(a[2], a[1])) if who == 8 else self.count(who), a[3], a[4])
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
            if a[1] == rules.WAVE and a[2] == "Set To" and int(a[3]) > (self.calls[-1][0] if self.calls else 0) - 60:
                self.calls.append((int(a[3]), len(self.foes), self.time))
        elif name == "Set Score":
            change(self.score if a[3] == "Kills" else self.custom, self.who(a[0], me), a[1], a[2])
        elif name == "Set Resources":
            change(self.ore, self.who(a[0], me), a[1], a[2])
        elif name == "Create Unit" and self.who(a[0], me) == 8:
            seat, spot = int(a[3][-1]), a[3][:-1]
            self.made[seat] += int(a[2])
            self.kinds[a[1]] = self.kinds.get(a[1], 0) + int(a[2])
            self.foes += [[a[1], seat, spot, 0] for _ in range(int(a[2]))]
        elif name == "Create Unit":
            self.walls[self.who(a[0], me)] = 30.0
            self.back += 1
        elif name == "Order":
            for f in list(self.foes) if a[2] == "Anywhere" else self.near(a[2], a[1]):
                if a[3] == "hunt":
                    if f[2] == "end" and self.count(f[1]) == 0:
                        self.hunted += 1
                        f[1:] = [self.hunt, "way", 4]
                elif f[2].startswith("nest"):
                    f[2:] = ["way", 8]
        elif name == "Move Location":
            if a[0] != "Player 8":
                self.hunt = self.who(a[0], me)
        elif name == "Kill Unit":
            self.walls[self.who(a[0], me)] = 0
        elif name == "Remove Unit At Location":
            gone = self.near(a[3], a[1])[:None if a[2] == "All" else int(a[2])]
            if a[2] == "All":                 # 빈 줄에 나온 것은 같은 바퀴에 치워진다
                self.made[int(a[3][-1])] -= len(gone)
            self.foes = [f for f in self.foes if not any(f is g for g in gone)]
        elif name in ("Victory", "Defeat"):
            self.result[me] = name
        elif name == "Display Text Message":
            self.said.append((me, re.sub(r"\\x\d\d", "", a[1])))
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
        alive = [p for p in sorted(self.present) if self.count(p)]
        for seat in self.present:
            # 모든 줄에서 나오는 맵이면 빈 줄은 살아 있는 첫 사람이 대신 막는다
            mine = {seat} | ({p for p in self.plan.lanes if not self.count(p)} if self.help and self.plan.shared and alive[:1] == [seat] else set())
            field = [f for f in self.foes if f[1] in mine and (f[2] == "end" or f[2] == "way" and f[3] <= 0)]
            gone = field[:round(len(field) * self.kill(seat, self.time) + .49)] if self.count(seat) else []
            self.foes = [f for f in self.foes if not any(f is g for g in gone)]
            points = sum(STATS_NAME[f[0]]["destroy_score"] for f in gone)
            self.score[seat], self.earned = self.score.get(seat, 0) + points, self.earned + points

    def run(self, limit=3000):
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


def lane_total(plan):
    """한 자리에 오는 적의 수(모두에게 하나뿐인 것은 뺀다)."""
    return sum(w["size"] * sum(plan.stages[w["stage"]]["horde"].values()) + sum(w["extra"].values()) for w in plan.waves)


def smaller(d):
    """시험이 빨리 끝나게 부대 수만 줄인 설계."""
    d["hordes"] = max(sum(s["waves"] for s in d["stages"]) + 5, d["hordes"] // 3)


def original(d):
    """사람 없는 줄에도 보내고 늘 주인 없는 줄을 하나 두는 배운 맵의 방식(선택 항목). 땅은 그리지 않는 시험에만 쓴다."""
    smaller(d)
    d["empty_lanes"] = "나옴"
    d["land"]["spare"] = [[96, 32]]
    d["land"]["gates"]["앞"].append([107, 87])


class Flow(unittest.TestCase):
    def test_every_party_wins(self):
        """누가 어디 앉든, 혼자든 여럿이든 시작이 되고 끝까지 간다."""
        for path in ALL:
            plan = make(path, smaller)
            n = len(plan.seats)
            for seats in ([1], [n], [1, n], list(plan.seats)):
                with self.subTest(design=os.path.basename(path), seats=seats):
                    g = Game(plan, seats, lambda s, t: .7).run()
                    self.assertEqual(g.result, dict.fromkeys(sorted(set(seats)), "Victory"))
                    self.assertLess(g.most, design.UNIT_LIMIT + 60)
                    if plan.design["win"]["how"] == "다 막기":
                        for p in plan.lanes:          # 있는 사람의 줄에서만, 줄마다 같은 수가 나온다
                            self.assertEqual(g.made[p], lane_total(plan) if p in seats else 0)

    def test_only_lanes_with_players(self):
        """인원 보정: 혼자, 절반, 가득 어느 쪽이든 있는 사람의 줄에서만 나온다. 줄마다 나오는 수와 받는 돈은 같다."""
        for path in ALL:
            plan = make(path, smaller)
            for seats in ([4], [1, 3, 5, 7], list(plan.seats)):
                with self.subTest(design=os.path.basename(path), seats=seats):
                    g = Game(plan, seats, lambda s, t: .7).run(600)
                    each = {p: n for p, n in g.made.items() if n}
                    self.assertEqual(sorted(each), seats)
                    if not plan.lone:
                        self.assertEqual(len(set(each.values())), 1)
            text = rules.triggers(plan)
            self.assertEqual(text.count(f'Set Resources("Current Player", Set To, {plan.design["money"]["start"]}, ore)'), 7)
        with self.assertRaisesRegex(design.RecipeError, "headcount"):       # 돈을 더 주던 칸은 없앴다
            make(PONDS, lambda d: d.update(headcount={"start": [2] + [1] * 6}))

    def test_original_lanes_are_an_option(self):
        """적으면 배운 맵처럼 빈 줄에서도 나온다. 주인 없는 줄이 새면 떼가 사람들의 기지로 몰린다."""
        plan = make(PONDS, original)
        self.assertEqual(len(plan.lanes), 8)
        g = Game(plan, [1, 2], lambda s, t: .7).run()
        self.assertEqual(g.result, {1: "Victory", 2: "Victory"})
        self.assertEqual(g.made, dict.fromkeys(plan.lanes, lane_total(plan)))
        g = Game(plan, list(plan.seats), lambda s, t: .9)
        g.help = False                # 아무도 빈 줄을 안 본다
        g.run(700)
        self.assertTrue(g.hunted)
        with self.assertRaisesRegex(design.RecipeError, "spare"):
            make(PONDS, lambda d: (original(d), d.pop("empty_lanes")))

    def test_players_see_the_horde(self):
        self.assertEqual(rules.triggers(make()).count('Run AI Script("+Vi7")'), 7)
        self.assertNotIn('"+Vi7"', rules.triggers(make(PONDS, lambda d: d.update(see_foes=False))))

    def test_what_counts_as_lost(self):
        """일꾼, 벙커, 배럭, 팩토리, 아카데미, 아머리를 다 잃으면 탈락한다. 커맨드 센터는 안 친다."""
        row = next(b for b in rules.triggers(make()).split(scmap.TRIGGER_SEP) if 'Kill Unit("Player 1", "Buildings")' in b)
        self.assertEqual(set(re.findall(r'Command\("Player 1", "Terran ([^"]+)"', row)), {"SCV", "Bunker", "Barracks", "Factory", "Academy", "Armory"})

    def test_stages_send_what_they_say(self):
        """단계마다 적은 적이 적은 쪽에서 나온다."""
        plan = make(RAIDERS, smaller)
        g = Game(plan, [1, 2, 3], lambda s, t: .8)
        seen, act = {}, g.act

        def watch(me, name, a):
            if name == "Create Unit" and a[0] == "Player 8":
                wave = g.deaths.get((8, rules.WAVE), 0)
                seen.setdefault(plan.waves[wave - 1]["stage"], set()).add((a[1], list(plan.land.gates)[int(a[3][4])]))
            act(me, name, a)
        g.act = watch
        g.run()
        for s, stage in enumerate(plan.stages):
            names = {plan.name(plan.foes[k]["id"]) for k in stage["horde"]}
            self.assertEqual({u for u, _g in seen[s]} - names, {plan.name(plan.foes[k]["id"]) for k in {**stage.get("with", {}), **stage.get("end_with", {})}})
            self.assertEqual({gate for u, gate in seen[s] if u in names}, set(stage["from"]))

    def test_next_wave(self):
        """남은 적이 기준 아래로 줄어야 다음 무리가 온다. every 를 적은 단계는 안 잡아도 때가 되면 온다. rest 만큼 쉰다."""
        plan = make()
        for seats in ([2], [1, 4, 5]):
            g = Game(plan, seats, lambda s, t: .3).run()
            for number, left, _t in g.calls:
                self.assertLessEqual(left, plan.caps[plan.waves[max(0, number - 2)]["stage"]] * len(seats))
            self.assertEqual([n for n, _left, _t in g.calls], list(range(1, len(plan.waves) + 1)))
        self.assertLessEqual(len(Game(plan, [1, 2], lambda s, t: 0).run().calls), 2)
        g = Game(make(RAIDERS), [1], lambda s, t: 0).run(200)
        self.assertGreaterEqual(len(g.calls), 3)

        def slow(d):
            d["stages"][0]["rest"] = 40
        a, b = (Game(make(PONDS, c), [1], lambda s, t: .9).run() for c in (None, slow))
        gap = [g.calls[1][2] - g.calls[0][2] for g in (a, b)]
        self.assertTrue(35 <= gap[1] - gap[0] <= 42, gap)

    def test_holding_out_repeats_the_last_stage(self):
        def short(d):
            smaller(d)
            d["win"]["minutes"] = 20
        plan = make(RAIDERS, short)
        g = Game(plan, [1, 2], lambda s, t: .9).run()
        self.assertEqual(g.result, {1: "Victory", 2: "Victory"})
        self.assertAlmostEqual(g.time, 20 * 60, delta=5)
        self.assertGreater(len(g.calls), len(plan.waves) + 5)

    def test_killing_the_boss_wins(self):
        """대장은 셋마다 하나다. 사람이 늘면 체력이 아니라 수가 는다. 다 잡으면 다른 적이 남아도 이긴다."""
        plan = make(STATION, smaller)
        queen = plan.name(plan.foes["여왕벌"]["id"])
        for seats, count in (([3], 1), ([1, 2, 5, 6], 2), ([1, 2, 3, 4, 5, 6, 7], 3)):
            g = Game(plan, seats, lambda s, t: .7).run()
            self.assertEqual(g.kinds[queen], count)
            self.assertEqual(g.result, dict.fromkeys(seats, "Victory"))

    def test_boss_does_not_vanish(self):
        """대장을 기지로 들여보내거나 대장이 온 줄의 사람이 나가도 대장은 안 사라진다. 남은 기지로 가고, 잡아야 이긴다."""
        plan = make(STATION, lambda d: (smaller(d), d["breach"].update(lives=2000)))
        queen = plan.name(plan.foes["여왕벌"]["id"])
        for leaves in (False, True):
            g = Game(plan, [1, 2, 5], None)
            act, born = g.act, []

            def watch(me, name, a):
                left = sum(f[0] == queen for f in g.foes)
                act(me, name, a)
                if name == "Create Unit" and a[1] == queen:
                    born.append(g.time)
                    g.walls[1] = 2.0          # 첫 줄 기지는 대장을 못 막고 곧 무너진다
                    if leaves:
                        g.leave = {1: g.time + 1}
                if name == "Remove Unit At Location":
                    self.assertEqual(sum(f[0] == queen for f in g.foes), left)
            g.act, g.kill = watch, lambda s, t: 0 if born and s == 1 else .7
            g.run()
            self.assertEqual({s: g.result.get(s) for s in (2, 5)}, {2: "Victory", 5: "Victory"})
            self.assertGreater(g.hunted, 0)
            self.assertGreater(g.time, born[0] + 20)

    def test_leaks_cost_lives(self):
        g = Game(make(STATION), [1, 2, 3, 4], lambda s, t: 0).run()
        self.assertEqual(g.result, dict.fromkeys([1, 2, 3, 4], "Defeat"))
        self.assertGreaterEqual(g.deaths[8, rules.LEAK], 60)
        self.assertEqual(g.custom[1], 0)

    def test_undefended_loses(self):
        for path, seats in ((PONDS, [3]), (PONDS, [1, 2, 3, 4, 5, 6, 7]), (RIDGES, [2, 4])):
            g = Game(make(path), seats, lambda s, t: 0).run()
            self.assertEqual(g.result, dict.fromkeys(seats, "Defeat"))

    def test_one_base_falls(self):
        """한 기지가 무너져도 남은 사람이 이어 간다. 뚫은 적은 남은 기지로 간다. 몰림과 그대로 모두 그렇다."""
        for how in ("몰림", "그대로"):
            g = Game(make(PONDS, lambda d, how=how: (smaller(d), d.update(breach={"how": how}))), [1, 2, 5], lambda s, t: 0 if s == 2 else .7).run()
            self.assertEqual(g.walls[2], 0)
            self.assertEqual(g.result, {1: "Victory", 2: "Victory", 5: "Victory"})
            self.assertTrue(any("뚫렸" in text for _me, text in g.said))
            self.assertEqual(sum("기지를 잃었" in text for _me, text in g.said), 1)

    def test_fallen_base_comes_back(self):
        g = Game(make(RAIDERS), [1, 2, 3], lambda s, t: 0 if s == 2 and t < 200 else .9).run()
        self.assertGreater(g.back, 0)
        self.assertGreater(g.walls[2], 0)

    def test_player_leaves_any_time(self):
        """무리가 막 나오는 순간에 나가도 그 줄에서 적이 끝없이 나오지 않고 남은 사람은 이긴다."""
        for path, seats, gone in ((PONDS, [1, 7], 7), (RIDGES, [1, 2, 6], 6), (STATION, [1, 2, 3, 4, 5, 6, 7], 7), (RAIDERS, [1, 5, 7], 1)):
            plan = make(path, smaller)
            start = [t for _n, _left, t in Game(plan, seats, lambda s, t: .7).run().calls]
            for when in start[2::12]:
                with self.subTest(design=os.path.basename(path), when=when):
                    g = Game(plan, seats, lambda s, t: .7, leave={gone: when + .01}).run()
                    self.assertEqual(g.result, {s: "Victory" for s in seats if s != gone})

    def test_values_live_in_the_computer_slot(self):
        """게임은 빈 자리, 나간 자리, P9~P12 의 값을 바꾸지 않는다. 변수는 모두 컴퓨터 칸에 있고 서로 겹치지 않는다."""
        for path in ALL:
            for row in parse(rules.triggers(make(path))):
                for name, a in row["do"]:
                    if name == "Set Deaths":
                        self.assertEqual(a[0], "Player 8")
        cells = [*rules.HERE_NOW, *rules.OUT, *sum(rules.QUEUE, []), rules.WAVE, rules.GO, rules.HEADS, rules.ALERT, rules.SHAKE, rules.BUSY,
                 rules.CALM, rules.TIMER, rules.LEAK, rules.TEAM, rules.INCOME, rules.WARN]
        self.assertEqual(len(set(cells)), len(cells))
        foes = design.load("units.json")
        self.assertFalse({STATS_NAME[c]["name"] for c in cells} & {STATS[str(i)]["name"] for i in [r["id"] for r in foes["enemies"]] + list(foes["twins"].values())})

    def test_money(self):
        """잡은 만큼, 무리마다, 때마다. 큰 적은 파괴 점수에 비례해 더 준다."""
        plan = make(PONDS, lambda d: (smaller(d), d["money"].update(per_wave=7, every={"seconds": 20, "minerals": 3})))
        g = Game(plan, [2], lambda s, t: .7).run()
        kills = (g.earned - g.score[2]) // plan.base_score * 2          # 이기는 순간 아직 안 바꾼 점수는 뺀다
        got = g.ore[2] - plan.design["money"]["start"] - kills - 7 * (len(plan.waves) - 1)
        self.assertLess(abs(got - 3 * g.time / 20), 12)

    def test_added(self):
        """단계와 트리거를 더 얹어도 기본 진행은 그대로다."""
        plan = make(add=[ADD], extra=[EVENT])
        self.assertEqual(len(plan.stages), len(make().stages) + 1)
        g = Game(plan, [1, 2], lambda s, t: .7).run()
        self.assertEqual(g.result, {1: "Victory", 2: "Victory"})
        said = [text for me, text in g.said if me == 2]
        self.assertEqual(sum("다른 적은 적으니" in text for text in said), 1)
        self.assertEqual(sum("미네랄 100" in text for text in said), 1)


class Choices(unittest.TestCase):
    def test_every_enemy(self):
        """고를 수 있는 적은 모두 떼로 쓸 수 있고, 우리 편의 능력치나 무기를 건드리지 않는다."""
        for row in design.load("units.json")["enemies"]:
            with self.subTest(unit=row["label"]):
                def change(d, row=row):
                    d["foes"] = {"졸병": {**d["foes"]["졸병"], "unit": row["label"]}}
                    for s in d["stages"]:
                        s.pop("with", None)
                        s["say"], s["horde"] = "\x03다음 무리입니다.", {"졸병": 12}
                    if row.get("hidden"):
                        d["sides"]["테란 기지"]["builds"].append("Terran Missile Turret")
                        d["kit"]["Terran Missile Turret"] = {"hp": 200, "minerals": 9, "seconds": 9}
                plan = make(PONDS, change)
                ours = {plan.ids[n] for n in plan.kit} | {30, 4, 6, 31}
                self.assertFalse({f["id"] for f in plan.foes.values()} & ours)
                parse(rules.triggers(plan))

    def test_refused_words(self):
        """게임이 막는 것만 거절하고 까닭을 알린다."""
        for word, why in (("없는유닛", "모르겠습니다"), ("Terran Barracks", "건물"), ("시즈모드 탱크", "Tank Mode"), ("Zerg Larva", "움직이지"), ("Goliath Turret", "움직이지"),
                          ("멩스크", "트리거로 만들 수 없"), ("Protoss Interceptor", "혼자")):
            with self.assertRaisesRegex(design.RecipeError, why):
                make(swap={"졸병": word})
        self.assertEqual(make(swap={"졸병": "드라군"}).foes["졸병"]["label"], "드라군")

    def test_no_eud(self):
        for path in ALL:
            self.assertNotRegex(rules.triggers(make(path)), r"Memory|Masked|Player \d{2}")

    def test_buttons_follow_the_side(self):
        """여는 버튼은 자리마다 다르다. 쓰는 유닛을 빼면 그 유닛에만 필요한 업그레이드도 함께 닫혀야 한다."""
        plan = make(STATION)
        self.assertIn("Protoss Zealot", plan.opened(3))
        self.assertNotIn("Protoss Zealot", plan.opened(1))
        self.assertEqual(set(plan.loadout["테란 부두"]["upgrades"]), {"7", "8"})
        self.assertEqual(set(plan.loadout["프로토스 부두"]["upgrades"]), {"13", "14", "33"})

        def no_vulture(d):
            d["sides"]["테란 기지"]["trains"].remove("Terran Vulture")
            del d["kit"]["Terran Vulture"]
        with self.assertRaisesRegex(design.RecipeError, "벌처 속업"):
            make(RIDGES, no_vulture)


class BadDesigns(unittest.TestCase):
    """못 노는 설계는 까닭을 알려 주고 거절한다. 취향은 거절하지 않는다."""

    def refuse(self, words, change, path=PONDS, build=False):
        with self.assertRaisesRegex((design.RecipeError, balance.TooWeak), words):
            plan = make(path, change)
            if build:
                with tempfile.TemporaryDirectory() as folder:
                    recipe.build(plan, os.path.join(folder, "x.scx"))
            else:
                balance.judge(plan)

    def test_no_design(self):
        r = subprocess.run([sys.executable, os.path.join(design.HERE, "recipe.py"), "x.scx"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("컨셉과 고민", r.stderr)

    def test_examples_are_not_defaults(self):
        """예시와 닮으면 알아본다. 뒤집은 구도도 알아본다."""
        same = dict(make(PONDS, lambda d: d.update(concept="다른 맵")).likeness())["design-ponds.json"]
        self.assertTrue(any(s.startswith("글") for s in same))
        for part in ("구도", "적의 구성", "단계", "유닛의 값", "기지 배치"):
            self.assertIn(part, same)

        def flip(d):
            d["concept"] = "뒤집은 맵"
            w = d["land"]["size"][0]
            d["land"]["bases"] = [{"at": [w - b["at"][0], b["at"][1]], "front": b["front"]} for b in d["land"]["bases"]][::-1]
            d["land"]["gates"] = {k: [[w - x, y] for x, y in v][::-1] for k, v in d["land"]["gates"].items()}
        self.assertIn("구도", dict(make(PONDS, flip).likeness())["design-ponds.json"])
        for path in ALL:
            self.assertEqual([s for _n, s in make(path).likeness() if len(s) > 1 or s[0].startswith("글")], [])

    def test_too_easy_or_too_hard(self):
        self.refuse("40배", lambda d: [k.update(hp=k["hp"] * 40, damage=k.get("damage", 0) * 40) for k in d["kit"].values() if "damage" in k])
        self.refuse("버티지 못합니다", lambda d: (d["money"].update(per_kill=0, start=0), [k.update(minerals=k["minerals"] * 40) for k in d["kit"].values() if "minerals" in k]))
        self.refuse("못 이깁니다", lambda d: [f.update(fixed=True, hp=f["hp"] * 20) for f in d["foes"].values()])

    def test_taste_is_free(self):
        """대장 없이, 늘지 않는 물량, 한 가지 유닛, 단계 하나. 못 노는 것이 아니면 받는다."""
        def plain(d):
            d["stages"] = [{"waves": 20, "size": [1, 1], "horde": {"졸병": 12}, "next_when": .3, "say": "\x03옵니다."}]
            d["foes"] = {"졸병": d["foes"]["졸병"]}
            d["text"]["tips"] = []
        plan = make(PONDS, plain)
        self.assertTrue(any("안 늘어납니다" in n for n in plan.notes))

        def marines(d):
            side = d["sides"]["테란 기지"]
            side["trains"], d["upgrades"], d["techs"] = ["Terran Marine", "Terran SCV"], {}, {}
            side["builds"] = ["Terran Bunker"]
            for n in ("Terran Firebat", "Terran Medic", "Terran Goliath", "Terran Siege Tank (Tank Mode)", "Terran Machine Shop"):
                del d["kit"][n]
            d["bend"] = {"length": "짧아도 된다고 했다"}
        plan = make(PONDS, marines)
        balance.judge(plan)
        self.assertTrue(any("하나뿐" in n for n in plan.notes))

    def test_one_unit_wins_unless_asked(self):
        def cheap(d):
            d["kit"]["Terran Goliath"].update(minerals=12, bonus=12)
        self.refuse("골리앗만 뽑아도", cheap)
        plan = make(PONDS, lambda d: (cheap(d), d.update(bend={"balance": "골리앗이 압도적으로 센 맵으로"})))
        balance.judge(plan)
        self.assertTrue(any("골리앗만 뽑아도" in n for n in plan.notes))
        self.refuse("못 풉니다", lambda d: d.update(bend={"strength": "그냥 만들어 달라"}))

    def test_upgrades_finish_at_once(self):
        """안 적으면 바로 끝나고, 1초를 넘기려면 까닭이 있어야 한다."""
        for path in ALL:
            plan = make(path)
            for row in [*plan.upgrades.values(), *(t for t in plan.design["techs"].values() if t != "처음부터")]:
                self.assertLessEqual(row["seconds"], 1)

        def slow(d):
            d["upgrades"]["8"]["seconds"], d["techs"]["5"] = 30, {"minerals": 50, "seconds": 20}
        self.refuse(r"(?s)upgrades\.8\.seconds.*techs\.5\.seconds", slow)
        make(PONDS, lambda d: (slow(d), d.update(bend={"research": "연구를 기다리는 동안 버티는 맵으로"})))

    def test_no_seat_is_left_over(self):
        """적이 쓰는 한 자리를 뺀 일곱이 기본이다. 적게 하려면 까닭이 있어야 한다. 늘어난 자리도 이기고 지고 탈락한다."""
        def six(d):
            d["land"]["bases"].pop()
            d["seats"].pop()
            d["land"]["gates"] = {k: v[:6] + v[7:] for k, v in d["land"]["gates"].items()}
        self.refuse("7개까지", six)
        make(PONDS, lambda d: (six(d), d.update(bend={"seats": "여섯이서만 할 거라고 했다"})))
        for path in ALL:
            plan = make(path, lambda d: d.pop("party"))
            self.assertEqual((len(plan.seats), plan.party), (7, 4))
            text = rules.triggers(plan)
            for p in plan.seats:
                self.assertIn(f'Command("Player {p}", "Buildings", At most, 0)', text)
                self.assertIn(f'Kill Unit("Player {p}", "Buildings")', text)
                self.assertIn(f'Center View("view{p}")', text)

    def test_original_is_the_default(self):
        """아무 말이 없으면 배운 맵의 방식이 나온다. 떼가 오는 줄만 사용자가 정한 대로 있는 사람의 줄이다."""
        for path in (PONDS, RIDGES):
            d, plan = design.load(path), make(path)
            self.assertFalse(set(design.USUAL) & set(d))
            self.assertTrue(not plan.shared and plan.design["win"]["how"] == "다 막기" and plan.design["breach"]["how"] == "몰림")
            self.assertEqual({k: u["levels"] for k, u in plan.upgrades.items() if k in "78"}, {"7": 255, "8": 255})
            self.assertIn("Terran Ghost", plan.opened(1))
            self.assertTrue(all(plan.design["techs"][k] != "처음부터" for k in ("0", "5", "10")))

    def test_upgrades_are_endless(self):
        """공격·방어·실드는 안 적으면 255단계다. 막으려면 까닭이 있어야 한다. 마지막 값과 피해가 넘치지 않는다."""
        for path in ALL:
            plan = make(path)
            for key, row in plan.upgrades.items():
                rule = plan.rules["upgrades"][key]
                self.assertEqual(row["levels"], rule["most"])
                if rule["kind"] in ("공격", "방어") and rule["most"] > 1:
                    self.assertEqual(row["levels"], 255)
                    self.assertGreater(row["more"], 0)
                    for name in set(rule["for"]) & set(plan.kit):
                        self.assertLess(plan.kit[name]["damage"] + 255 * plan.kit[name]["bonus"], 65536)

        def three(d):
            d["upgrades"]["7"]["levels"] = 3
        self.refuse(r"upgrades\.7\.levels", three)
        make(PONDS, lambda d: (three(d), d.update(bend={"levels": "공업은 3단계까지만 하자고 했다"})))
        self.refuse("65535", lambda d: d["upgrades"]["7"].update(minerals=3000, more=250))
        self.refuse("가장 싼 병력", lambda d: d["upgrades"]["7"].update(more=40))       # 값을 가파르게 올려 성장을 막지 않는다
        self.refuse(r"upgrades\.7\.start", lambda d: d["upgrades"]["7"].update(start=3))

    def test_growth_matters(self):
        """업그레이드를 안 한 사람은 막히고, 방어만 올려도 그냥 이기지는 않는다. 뒤쪽 적이 약하면 거절한다."""
        for path in ALL:
            plan = make(path)
            strong = [max(f["spec"]["hp"] for k, f in plan.foes.items() if k in plan.stages[i]["horde"]) for i in (0, -1)]
            self.assertGreater(strong[1], strong[0] * 1.5)
        plan = make(PONDS)
        for _base, _rows, plain in balance.ways(plan).values():
            self.assertLess(plain, balance.GROWN)

        def weak(d):          # 올려도 세지지 않는 업그레이드
            for row in d["kit"].values():
                if "bonus" in row:
                    row["bonus"] = 0
                if "siege" in row:
                    row["siege"][1] = 0
        self.refuse("업그레이드를 안 해도", weak)

    def test_length(self):
        def short(d):
            d["hordes"], d["stages"] = 20, d["stages"][:2]
            d["foes"] = {"졸병": d["foes"]["졸병"]}
        self.refuse("한 판이", short)

    def test_land(self):
        def wall(d):
            d["land"]["features"].append({"kind": "언덕", "line": [[0, 44], [192, 44]], "width": 12})
        self.refuse("걸어갈 수 없습니다|막혔습니다", wall, build=True)
        self.refuse("빈 벌판", lambda d: d["land"].update(features=[], dress=0), build=True)
        self.refuse("겹칩니다", lambda d: d["land"]["bases"][1].update(at=[30, 8]))
        self.refuse("25타일보다", lambda d: d["land"]["gates"]["앞"].__setitem__(0, [27, 20]))
        self.refuse("지을 수 있는 바닥이 하나도", lambda d: d["land"].update(tileset="installation"))
        self.refuse("벼랑", lambda d: d["land"].update(how="rect"))
        with tempfile.TemporaryDirectory() as folder:
            path, fault = recipe.sketch(make(PONDS, wall), os.path.join(folder, "x.scx"))
            self.assertTrue(path.endswith("x-NOT-PLAYABLE.scx") and os.path.exists(path))
            self.assertRegex(fault, "걸어갈 수 없습니다|막혔습니다")
            self.assertEqual(len(os.listdir(folder)), 1)

    def test_dead_buttons_and_dead_ends(self):
        self.refuse("쓰는 유닛이나", lambda d: d["upgrades"].update({"17": {"levels": 1, "minerals": 9, "more": 0}}))
        def no_lab(d):
            side = d["sides"]["테란 기지"]
            side["lab"] = [b for b in side["lab"] if b[0] not in ("Terran Science Facility", "Terran Covert Ops")]
        self.refuse("(?s)고스트.*Covert Ops.*Science Facility", no_lab)
        self.refuse("하늘", lambda d: (d["foes"]["호위"].update(unit="뮤탈"), d["sides"]["테란 기지"].update(trains=["Terran Firebat", "Terran SCV"], start={"Terran SCV": 3}, builds=["Terran Bunker"]),
                                     d.update(upgrades={}, techs={}), [d["kit"].pop(k) for k in ("Terran Marine", "Terran Medic", "Terran Goliath", "Terran Siege Tank (Tank Mode)", "Terran Machine Shop")]))
        self.refuse("숨는 적", lambda d: d["foes"]["호위"].update(unit="다크 템플러"))
        self.refuse("한꺼번에", lambda d: d.update(hordes=900))
        self.refuse("전력", lambda d: d["sides"]["프로토스 부두"]["buildings"].__delitem__(slice(0, 11)), STATION, build=True)
        self.refuse("마지막 단계", lambda d: d["win"].update(foe="큰벌레"), STATION)

    def test_labs_are_kept_apart(self):
        """연구만 하는 건물은 기지나 떼가 지나는 길에 섞지 않는다. 그래도 적이 걸어서 닿아 부술 수 있어야 게임이 끝난다."""
        def mixed(d):
            side = d["sides"]["테란 기지"]
            side["buildings"].append(side["lab"].pop(0))
        self.refuse("Academy.*lab", mixed)
        self.refuse("3타일 안", lambda d: [b.__setitem__(2, -3) for b in d["sides"]["테란 기지"]["lab"]], build=True)
        self.refuse("떼가 걸어오는 길", lambda d: [b.__setitem__(2, 30) for b in d["sides"]["테란 기지"]["lab"]], build=True)
        self.refuse("기지에 두는", lambda d: d["sides"]["테란 기지"]["lab"].append(d["sides"]["테란 기지"]["buildings"].pop()))
        make(PONDS, lambda d: (mixed(d), d.update(bend={"lab": "기지가 통째로 섞여 있는 옛날 느낌으로"})))

    def test_words(self):
        self.refuse("victory", lambda d: d["text"].update(victory=""))
        self.refuse("조사는", lambda d: d["text"].update(start="\x03${졸병}이(가) 옵니다"))
        self.refuse("조사는", lambda d: d["text"].update(start="\x03${졸병}이 옵니다"))
        self.refuse("모르는 자리표시", lambda d: d["text"].update(start="\x03${unit} 옵니다"))
        self.refuse("start: .*u0011", lambda d: d["text"].update(start="\x11곧 옵니다"))
        self.refuse("title: ", lambda d: d["text"].update(title="\x03막기"))
        self.refuse("objectives: ", lambda d: d["text"].update(objectives="막으세요"))
        self.assertIn(r"\x03", rules.triggers(make(PONDS)))

    def test_every_wrong_cell_is_told(self):
        """어느 칸이 틀렸는지 모두 한꺼번에 알린다."""
        def change(d):
            d["kit"]["Terran Marine"].update(hp=0, armour=1)
            del d["foes"]["대장"]["dps"]
            d["stages"][2]["size"] = 3
            d["stages"][3]["from"] = ["옆"]
        with self.assertRaises(design.RecipeError) as e:
            make(PONDS, change)
        for cell in ("kit.Terran Marine.hp", "kit.Terran Marine.armour", "foes.대장.dps", "3번째.size", "4번째.from"):
            self.assertIn(cell, str(e.exception))

    def test_written_twice(self):
        """같은 건물에 체력을 두 번 적으면 마지막 값만 남으므로 거절한다."""
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "twice.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"kit": {"Terran Barracks": {"hp": 1500}, "Terran Barracks": {"hp": 12000}}}')
            with self.assertRaisesRegex(design.RecipeError, "Terran Barracks"):
                design.load(path)

    def test_shared_unit_or_weapon(self):
        """적끼리나 우리 편과 같은 유닛이나 무기를 쓰면 값이 덮이므로 거절한다."""
        self.refuse("같은 유닛", lambda d: d["foes"]["대장"].update(unit=d["foes"]["졸병"]["unit"]))
        plan, real = make(), design.Plan.guns
        gun = STATS[str(plan.ids["Terran Marine"])]["ground_weapon"]
        try:            # 하늘 무기만 우리 마린과 겹치는 적이 있다고 치자
            design.Plan.guns = lambda self, n: (real(self, n)[0], real(self, n)[1] | ({gun} if n == self.foes["호위"]["id"] else set()))
            with self.assertRaisesRegex(design.RecipeError, "같은 무기"):
                make()
        finally:
            design.Plan.guns = real


def fleet(d):
    """배틀크루저와 베슬을 뽑고 케리건과 카잔스키로 시작하며, 감염된 케리건과 럴커가 온다."""
    s = d["sides"]["테란 기지"]
    s["buildings"] = [b for b in s["buildings"] if b[0] != "Terran Factory"] + [["Terran Starport", 3, 12], ["Terran Factory", -4, 12]]
    s["lab"] += [["Terran Science Facility", 10.5, -10], ["Terran Physics Lab", 13, -10]]
    s["trains"] += ["Terran Battlecruiser", "Terran Science Vessel"]
    s["builds"].append("Terran Control Tower")
    s["start"].update({"Sarah Kerrigan (Ghost)": 1, "Tom Kazansky (Wraith)": 1})
    d["kit"].update({"Terran Battlecruiser": {"hp": 700, "armor": 3, "minerals": 190, "seconds": 16, "damage": 110, "bonus": 14}, "Terran Science Vessel": {"hp": 250, "minerals": 60, "seconds": 10},
                     "Sarah Kerrigan (Ghost)": {"hp": 400, "armor": 2, "damage": 60, "bonus": 6}, "Tom Kazansky (Wraith)": {"hp": 500, "armor": 2, "damage": 50, "bonus": 6},
                     "Terran Starport": {"hp": 1600, "armor": 1}, "Terran Control Tower": {"hp": 700, "minerals": 60, "seconds": 10}, "Terran Physics Lab": {"hp": 700, "armor": 1}})
    d["upgrades"].update({"9": {"minerals": 30}, "2": {"minerals": 30}})
    d["techs"]["7"] = {"minerals": 50}
    d["foes"]["대장"].update(unit="감염된 케리건", label="감염된 케리건")
    d["foes"]["호위"].update(unit="러커", label="럴커")


def deep(d):
    """저그는 럴커와 가디언, 프로토스는 리버와 캐리어와 다크 템플러. 모조와 하이페리온이 오고 베슬이 섞인다."""
    z, p = d["sides"]["저그 둥지"], d["sides"]["프로토스 신전"]
    z["lab"] = [["Zerg Greater Spire" if b[0] == "Zerg Spire" else b[0], *b[1:]] for b in z["lab"]]
    z["trains"] += ["Zerg Lurker", "Zerg Guardian"]
    p["buildings"] += [["Protoss Robotics Facility", -3, 11], ["Protoss Stargate", 3.5, 11]]
    p["lab"] += [["Protoss Fleet Beacon", -15, 13], ["Protoss Robotics Support Bay", -18, 9], ["Protoss Pylon", -18, 12]]
    p["trains"] += ["Protoss Reaver", "Protoss Carrier", "Protoss Dark Templar"]
    d["kit"].update({"Zerg Greater Spire": d["kit"].pop("Zerg Spire"), "Zerg Lurker": {"hp": 220, "armor": 1, "minerals": 40, "seconds": 8, "damage": 34, "bonus": 8},
                     "Zerg Guardian": {"hp": 260, "armor": 1, "minerals": 50, "seconds": 10, "damage": 70, "bonus": 14},
                     "Protoss Reaver": {"hp": 150, "shields": 150, "minerals": 110, "seconds": 12, "damage": 120, "bonus": 25},
                     "Protoss Carrier": {"hp": 400, "shields": 300, "armor": 3, "minerals": 200, "seconds": 18, "damage": 14, "bonus": 3},
                     "Protoss Dark Templar": {"hp": 100, "shields": 60, "minerals": 120, "seconds": 9, "damage": 70, "bonus": 10},
                     **{n: {"hp": 600, "shields": 600, "armor": 1} for n in ("Protoss Robotics Facility", "Protoss Stargate", "Protoss Fleet Beacon", "Protoss Robotics Support Bay")}})
    d["upgrades"]["35"] = {"minerals": 30}
    d["foes"]["쇳덩이"].update(unit="모조", label="모조")
    d["foes"]["두목 전함"].update(unit="하이페리온", label="하이페리온")
    d["foes"]["약탈 비행기"] = {"unit": "베슬", "label": "베슬", "hp": 260}


class AnyUnit(unittest.TestCase):
    """예시에 없는 유닛도 우리 편으로 뽑고, 처음에 놓고, 적으로 쓸 수 있다."""

    def test_every_unit_as_a_foe(self):
        """게임이 막지 않는 유닛은 모두 적으로 쓸 수 있다. 목숨을 깎는 맵이면 못 때리는 유닛도 떼가 된다."""
        seen = 0
        for word in design.load("units.json")["names"]:
            name = STATS[word]["name"]
            if roster.cannot(name, "create"):
                continue

            def change(d, word=word):
                d["breach"] = {"how": "목숨", "lives": 30}
                d["foes"] = {"졸병": {**d["foes"]["졸병"], "unit": word, "hp": 90}}
                for s in d["stages"]:
                    s.pop("with", None)
                    s["say"], s["horde"] = "\x03다음 무리입니다.", {"졸병": 1}
                d["sides"]["테란 기지"]["builds"].append("Terran Missile Turret")
                d["kit"]["Terran Missile Turret"] = {"hp": 200, "minerals": 9, "seconds": 9}
            with self.subTest(unit=name):
                if name in ("Terran SCV", "Terran Medic"):       # 우리 편이 쓰는데 같은 모습의 영웅도 없다
                    with self.assertRaisesRegex(design.RecipeError, "같은 유닛"):
                        make(PONDS, change)
                    continue
                plan = make(PONDS, change)
                self.assertNotIn(plan.name(plan.foes["졸병"]["id"]), plan.kit)
                parse(rules.triggers(plan))
                balance.Sim(plan, 1, ["보통"]).run()
                seen += 1
        self.assertGreater(seen, 39)

    def test_harmless_horde(self):
        """때리지 않는 적만 오는 단계는 가만히 있어도 안 지므로 거절하고, 때리는 적과 섞으면 받는다."""
        with self.assertRaisesRegex(design.RecipeError, "기지를 부수지 못합니다"):
            make(swap={"졸병": "메딕"})
        plan = make(RAIDERS, deep)
        self.assertTrue(any("때리지 않습니다" in t for t in plan.notes))

    def test_heroes_only_start(self):
        """영웅은 처음에 놓아 줄 수 있지만 건물에서 뽑지는 못한다."""
        def train(d):
            fleet(d)
            d["sides"]["테란 기지"]["trains"].append("Tom Kazansky (Wraith)")
        with self.assertRaisesRegex(design.RecipeError, "카잔스키.*건물에서 못 뽑습니다.*start"):
            make(RIDGES, train)

    def test_what_a_unit_needs(self):
        """모자란 건물은 이름을 알려 주고, 탄과 기술은 스스로 챙긴다."""
        def no_lab(d):
            fleet(d)
            d["sides"]["테란 기지"]["lab"].pop()
        with self.assertRaisesRegex(design.RecipeError, "배틀크루저.*Terran Physics Lab"):
            make(RIDGES, no_lab)

        def no_hydra(d):
            deep(d)
            d["sides"]["저그 둥지"]["trains"].remove("Zerg Hydralisk")
        with self.assertRaisesRegex(design.RecipeError, "럴커.*Zerg Hydralisk"):
            make(RAIDERS, no_hydra)
        plan = make(RAIDERS, deep)
        self.assertEqual(plan.loadout["저그 둥지"]["techs"]["32"], "처음부터")
        self.assertIn("11", plan.loadout["저그 둥지"]["born"])
        seat = plan.design["seats"].index("프로토스 신전") + 1
        self.assertLessEqual({"Protoss Scarab", "Protoss Interceptor"}, plan.opened(seat))
        self.assertIn(f'Modify Unit Hanger Count("Player {seat}", "Protoss Reaver"', rules.triggers(plan))

    def test_every_unit_we_train(self):
        """표에 있는 유닛은 종족마다 한꺼번에 다 뽑을 수 있고, 표에 없는 유닛은 처음에 놓아 줄 수 있다."""
        kit = design.load("kit.json")
        units, buildings = {**kit["fighters"], **kit["support"]}, kit["buildings"]
        body, gun, price = {"hp": 200}, {"damage": 20, "bonus": 2}, {"minerals": 50, "seconds": 5}

        def everything(race, home, path):
            def change(d):
                s = d["sides"][home]
                s["trains"] = [n for n, r in units.items() if r["race"] == race]
                have, todo = {b[0] for b in design.owned(s)} | set(s["builds"]), [b for n in s["trains"] for b in [units[n]["at"][-1], *units[n]["needs"]]]
                while todo:
                    b = todo.pop()
                    if b not in have:
                        have.add(b)
                        todo += buildings[b]["needs"]
                        row = d["kit"].setdefault(b, dict(body))
                        if buildings[b]["job"] == "부속":
                            s["builds"].append(b)
                            row.update(price)
                        else:
                            s["lab" if buildings[b]["job"] == "기술" else "buildings"].append([b, 0, 0])
                for n in s["trains"]:
                    d["kit"].setdefault(n, {**body, **(gun if n in kit["fighters"] else {}), **({} if units[n].get("merge") else price)})
            return change
        for race, home, path in (("테란", "테란 기지", RIDGES), ("저그", "저그 둥지", RAIDERS), ("프로토스", "프로토스 신전", RAIDERS)):
            with self.subTest(race=race):
                plan = make(path, everything(race, home, path))
                self.assertEqual(set(plan.loadout[home]["trains"]), {n for n, r in units.items() if r["race"] == race})
                balance.Sim(plan, 1, ["보통"], {"skip": ()}, as_side=home).run()
        for number, called in design.load("units.json")["names"].items():
            name = STATS[number]["name"]
            if name in units or roster.cannot(name):
                continue

            def start(d, name=name, number=number):
                d["sides"]["테란 기지"]["start"][name] = 1
                d["kit"][name] = {**body, **(gun if any(design.waves.weapon_of(STATS, int(number), air)[0] != 130 for air in (False, True)) else {})}
            with self.subTest(start=name):
                plan = make(PONDS, start)
                self.assertEqual(plan.label(name), called[0])
                parse(rules.triggers(plan))

    def test_seen_or_not(self):
        """숨은 우리 유닛은 탐지하는 적이 있을 때만 맞는다."""
        plan = make(RAIDERS, deep)
        for air in (False, True):
            self.assertTrue(balance.Fighter(plan, "Protoss Carrier", plan.design["sides"]["프로토스 신전"]).guns[air])
        side, lost = plan.design["seats"][1], {}
        for seen in (False, True):
            sim = balance.Sim(plan, 1, ["보통"], as_side="프로토스 신전")
            lane = sim.lanes[0]
            lane.army = {n: 20.0 * (n == "Protoss Dark Templar") for n in lane.army}
            lane.foes = [["정예 총잡이", 30.0, 0]] + [["약탈 비행기", 1.0, 0]] * seen
            lane.fight()
            lost[seen] = 20 - lane.army["Protoss Dark Templar"]
        self.assertEqual(lost[False], 0, side)
        self.assertGreater(lost[True], 0)

    def test_cells_move_away(self):
        """설계에 나온 유닛은 변수 칸으로 쓰지 않는다."""
        for plan in (make(RIDGES, fleet), make(PONDS, lambda d: d["foes"].update(졸병={**d["foes"]["졸병"]}), swap={"호위": "시민"})):
            used = set(re.findall(r'Set Deaths\("[^"]+", "([^"]+)"', rules.triggers(plan)))
            self.assertFalse(used & {*plan.kit, *(plan.name(f["id"]) for f in plan.foes.values())})

    def test_plays_to_the_end(self):
        for path, change in ((RIDGES, fleet), (RAIDERS, deep)):
            plan = make(path, lambda d, change=change: (smaller(d), change(d)))
            g = Game(plan, [1, 2], lambda s, t: .7).run()
            self.assertEqual(g.result, {1: "Victory", 2: "Victory"})

    def test_map_has_the_units(self):
        """맵까지 만들어 저장본에서 그 유닛을 찾는다. 능력치와 열린 버튼은 build 가 저장본과 견준다."""
        with tempfile.TemporaryDirectory() as folder:
            for path, change, start, foes in ((RIDGES, fleet, "Sarah Kerrigan (Ghost)", (51, 103)), (RAIDERS, deep, None, (80, 28, 9))):
                plan, out = make(path, change), os.path.join(folder, "m.scx")
                recipe.build(plan, out)
                chk = os.path.join(folder, "m.chk")
                subprocess.run([scmap.find_cli(), "chk", out, chk], check=True, capture_output=True)
                with open(chk, "rb") as f:
                    table = dict((n, bytes(b)) for n, b in recipe.read_sections(f.read()))
                word = lambda body, at: int.from_bytes(body[at:at + 2], "little")
                trig = table["TRIG"]
                made = {word(trig, a + 24) for at in range(0, len(trig) - 2399, 2400) for a in range(at + 320, at + 2368, 32) if trig[a + 26] == 44}
                self.assertLessEqual(set(foes), made)
                if start:
                    units = table["UNIT"]
                    got = [units[at + 16] + 1 for at in range(0, len(units), 36) if word(units, at + 8) == plan.ids[start]]
                    self.assertEqual(sorted(got), list(plan.seats))


class Built(unittest.TestCase):
    paths = ALL

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.made = {}
        for path in cls.paths:
            plan, out = make(path), os.path.join(cls.dir.name, os.path.basename(path)[7:-5] + ".scx")
            recipe.build(plan, out)
            cls.made[path] = plan, out

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def cli(self, *args):
        return subprocess.run([scmap.find_cli(), *args], capture_output=True, text=True, check=True).stdout

    def test_roundtrip(self):
        for _plan, path in self.made.values():
            self.assertIn("CHK 바이트 일치 : 예", self.cli("roundtrip", path))

    def test_map_is_read_back(self):
        """저장된 맵의 수치가 설계와 다르면 거절한다."""
        for plan, path in self.made.values():
            recipe.compare(plan, path)
            for seat, m in plan.sites.items():          # 연구 건물은 생산 건물과 3타일 넘게 떨어져 있다
                names = [b[0] for b in m["buildings"][:m["base"]]]
                self.assertFalse([n for n in names if plan.rules["buildings"][n]["job"] == "기술"])
                self.assertTrue(m["buildings"][m["base"]:])
            if plan.links:          # 코버트 옵스는 사이언스 퍼실리티에 붙어 있어야 연구할 수 있다
                self.assertEqual(len(plan.links), len(plan.seats))
                units = plan.units()
                for a, b in plan.links:
                    self.assertEqual((units[b][1] - units[a][1], units[b][2] - units[a][2]), (96, 16))
            name = next(iter(plan.kit))
            old = plan.design["kit"][name]["hp"]
            try:
                plan.design["kit"][name]["hp"] = old + 1
                with self.assertRaisesRegex(design.RecipeError, re.escape(name) + ".hp"):
                    recipe.compare(plan, path)
            finally:
                plan.design["kit"][name]["hp"] = old


class Rebuilt(unittest.TestCase):
    cli = Built.cli

    def test_levels_follow_the_design(self):
        """사용자가 "업글은 20까지만, 2단계에서 시작" 이라고 하면 그대로 나온다. 글의 단계도 따라간다."""
        def twenty(d):
            for key in ("7", "8"):
                d["upgrades"][key].update(levels=20, start=2)
            d["bend"] = {"levels": "업글은 20까지만"}
        plan = make(PONDS, twenty)
        self.assertIn("20단계", rules.triggers(plan))
        self.assertNotIn("255단계", rules.triggers(plan))
        with tempfile.TemporaryDirectory() as folder:
            out = os.path.join(folder, "m.scx")
            recipe.build(plan, out)          # 저장한 맵을 다시 읽어 최대와 시작 단계를 견준다
            plan.loadout["테란 기지"]["upgrades"]["7"]["start"] = 0
            with self.assertRaisesRegex(design.RecipeError, "업그레이드"):
                recipe.compare(plan, out)

    def test_same_design_same_map(self):
        with tempfile.TemporaryDirectory() as folder:
            seen = []
            for i, seed in enumerate((21, 21, 22)):
                plan, out = make(STATION, lambda d, seed=seed: d["land"].update(seed=seed)), os.path.join(folder, f"{i}.scx")
                recipe.build(plan, out)
                seen.append(scmap.Cli(out, design.install()).tiles(0, 0, plan.land.width, plan.land.height))
            self.assertEqual(seen[0], seen[1])
            self.assertNotEqual(seen[0], seen[2])

    def test_all_words_come_from_design(self):
        """설계의 모든 글에 표시를 붙여 만들면, 표시 없는 한글이 맵에 하나도 없다."""
        def mark(v):
            return ("@@" + v if isinstance(v, str) else [mark(x) for x in v] if isinstance(v, list)
                    else {k: mark(x) for k, x in v.items()} if isinstance(v, dict) else v)

        def change(d):
            d["text"] = mark(d["text"])
            for s in d["stages"]:
                s["say"] = "@@" + s["say"]
            for i, foe in enumerate(d["foes"].values()):
                foe["label"] = f"@@눈사람{i}"
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "m.scx")
            recipe.build(make(PONDS, change), path)
            rows = [r for r in self.cli("string", "list", path).splitlines()[:-1] if re.search("[가-힣]", r)]
        self.assertGreater(len(rows), 30)
        self.assertEqual([r for r in rows if "@@" not in r], [])


if __name__ == "__main__":
    unittest.main()
