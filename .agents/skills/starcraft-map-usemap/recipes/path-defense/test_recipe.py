#!/usr/bin/env python3
"""python3 test_recipe.py            모두 (10분쯤)
python3 test_recipe.py Rules     맵을 굽지 않고 트리거만 돌리는 것 (빠르다)
python3 test_recipe.py Refuse Maps  거절하는 것 / 예시로 맵을 굽는 것 (8분쯤)"""
import copy
import glob
import json
import os
import re
import tempfile
import unittest

from common import CYCLE, SYS, RecipeError, scmap
import checks
import form
import plan as planning
import recipe
import triggers
import world

HERE = os.path.dirname(os.path.realpath(__file__))
EXAMPLES = {os.path.basename(p)[:-5]: p for p in sorted(glob.glob(os.path.join(HERE, "examples", "*.json")))}


def design(name, **more):
    d = form.load(EXAMPLES[name])
    d.update(copy.deepcopy(more))
    for k in ("bend", "runner", "tokens", "arena", "merge", "sell"):
        d.setdefault(k, {})
    return d


def table(d, seats=(1,), seed=0, extra=()):
    """땅 없이 트리거만 돌리는 세상. 심부름꾼과 건물은 제자리에 둔다."""
    p = planning.Plan(d)
    text = scmap.TRIGGER_SEP.join(triggers.triggers(p) + list(extra))
    units = []
    for q in p.humans:
        units += [(u, x * 32, y * 32, q) for u, (x, y) in p.props(q)]
        if d.get("runner"):
            x, y = p.desk(q)
            units.append((d["runner"]["unit"], x * 32, y * 32, q))
    for k, m in enumerate(p.mothers):
        x, y = p.points(1, m["road"] - 1)[m["from"] - 1]
        units.append((m["unit"], x * 32, y * 32, 8))
    w = world.World(world.parse(text), {k: [v * 32 for v in b] for k, b in p.locations().items()}, units, seats, seed)
    w.plan = p
    return w


class Base(unittest.TestCase):
    def step(self, w, seconds):
        for _ in range(int(seconds / CYCLE) + 1):
            w.cycle()

    def have(self, w, p, role):
        row = w.plan.units.get(role) or w.plan.tokens.get(role)
        return len(w.pick(f"Player {p}", row["unit"]))

    def put(self, w, p, role, n, spot):
        """사람 p 의 유닛을 n 기 spot 으로 데려간다. 모자라면 만든다."""
        row = w.plan.units.get(role) or w.plan.tokens.get(role) or w.plan.d["runner"]
        own, b = w.pick(f"Player {p}", row["unit"]), w.places[spot]
        while len(own) < n:
            w.add(f"Player {p}", row["unit"], 1, spot)
            own = w.pick(f"Player {p}", row["unit"])
        for u in own[:n]:
            u.x, u.y, u.goal = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2, None

    def said(self, w, p, key):
        text = w.plan.text[key]
        head = max(re.split(r"\$\{[^}]+\}|[\x01-\x1f]", text if isinstance(text, str) else text[0]), key=len)
        return sum(head in s for s in w.said[f"Player {p}"])


class Rules(Base):
    """조각마다 트리거가 적힌 대로 도는가."""

    def test_buy(self):
        w = table(design("desert-fort"))
        self.step(w, 1)
        before = w.ore["Player 1"]
        self.put(w, 1, "runner", 1, "H1 walker")
        self.step(w, .5)
        self.assertEqual((self.have(w, 1, "walker"), w.ore["Player 1"]), (1, before - 130))
        self.step(w, 3)
        self.assertEqual(self.have(w, 1, "walker"), 1, "한 번 밟으면 한 번만 산다")
        w.ore["Player 1"] = 10
        self.put(w, 1, "runner", 1, "H1 tank")
        self.step(w, .5)
        self.assertEqual((self.have(w, 1, "tank"), w.ore["Player 1"], self.said(w, 1, "poor")), (0, 10, 1))

    def test_tells_before_stepping(self):
        """밟기 전에, 가까이만 가도 무엇을 얼마에 주는지 뜬다. 같은 비콘이면 한 번만."""
        w = table(design("desert-fort"))
        self.step(w, 1)
        unit, b = w.pick("Player 1", w.plan.d["runner"]["unit"])[0], w.places["H1 tank"]
        count = lambda: sum("전차 1기" in s and "220" in s for s in w.said["Player 1"])
        for _ in range(2):
            unit.x, unit.y = b[0] - 30, (b[1] + b[3]) / 2
            self.step(w, 1)
            unit.x, unit.y = [(c[0] + c[2]) / 2 for c in [w.places["P1 desk"]]][0], 0
            self.step(w, .5)
        self.assertEqual((count(), self.have(w, 1, "tank")), (1, 0))

    def test_token_pad(self):
        w = table(design("desert-fort"))
        self.step(w, 1)
        self.put(w, 1, "medal", 1, "H1 ship")
        self.step(w, 1)
        self.assertEqual((self.have(w, 1, "ship"), self.said(w, 1, "poor")), (0, 1))
        self.put(w, 1, "medal", 2, "H1 ship")
        self.step(w, 1)
        self.assertEqual((self.have(w, 1, "ship"), self.have(w, 1, "medal")), (1, 0))

    def test_kill_income(self):
        w = table(design("desert-fort"), (1, 2))
        self.step(w, 1)
        every = w.plan.d["income"]["kills"][0]["every"]
        w.kills["Player 2"]["Zerg Zergling"] = every * 3
        self.step(w, 3)
        self.assertEqual((self.have(w, 1, "medal"), self.have(w, 2, "medal")), (0, 3))

    def test_draw_odds(self):
        """뽑기의 몫이 적은 칸 수와 맞는가."""
        w = table(design("frozen-factory"))
        self.step(w, 1)
        box, total = next(p for p in w.plan.pads if p["id"] == "box"), 1600
        got = {}
        for _ in range(total):
            w.ore["Player 1"] = 50
            self.put(w, 1, "runner", 1, "H1 box")
            w.cycle()
            for k in ("gunner", "sniper", "walker", "bolt", "turret"):
                n = self.have(w, 1, k)
                got[k] = got.get(k, 0) + (n > 0)
                w.units = [u for u in w.units if u.name != w.plan.units[k]["unit"]]
        for n, give, *_ in box["draw"]:
            k, = give
            self.assertAlmostEqual(got[k] / total, n / 16, delta=.04, msg=k)

    def test_merge(self):
        w = table(design("frozen-factory"))
        self.step(w, 1)
        self.put(w, 1, "gunner", 3, "L1 mix")
        self.step(w, .5)
        self.assertEqual((self.have(w, 1, "gunner"), self.have(w, 1, "turret")), (0, 1))
        self.put(w, 1, "gunner", 2, "L1 mix")                    # 하나 모자라면 잠시 뒤 돌려보낸다
        self.step(w, 2.5)
        self.assertEqual((self.have(w, 1, "gunner"), len(w.pick("Player 1", "Men", "L1 mix")), self.said(w, 1, "not_merged")), (2, 0, 1))
        self.put(w, 1, "gunner", 3, "L1 mix")
        self.put(w, 1, "sniper", 1, "L1 mix")                    # 남이 끼면 안 합쳐진다
        self.step(w, .5)
        self.assertEqual(self.have(w, 1, "gunner"), 3)

    def test_random_merge_and_sell(self):
        w = table(design("frozen-factory"))
        self.step(w, 1)
        got = {"blank": 0}
        for _ in range(400):
            self.put(w, 1, "bolt", 4, "L1 mix")
            before = self.said(w, 1, "blank")
            self.step(w, .2)
            got["blank"] += self.said(w, 1, "blank") - before
        self.assertAlmostEqual(got["blank"] / 400, 6 / 16, delta=.08)
        w.units = [u for u in w.units if u.name != w.plan.units["gunner"]["unit"]]
        ore = w.ore["Player 1"]
        self.put(w, 1, "gunner", 2, "L1 sell")
        self.step(w, .5)
        self.assertEqual((self.have(w, 1, "gunner"), w.ore["Player 1"]), (0, ore + 50))

    def test_lottery(self):
        w = table(design("casino-ring"), (1, 2, 3))
        self.step(w, 3)
        start = w.plan.d["income"]["start"]["rider"]
        self.assertEqual([self.have(w, p, "rider") for p in (1, 2, 3)], [start] * 3)
        pad = next(p for p in w.plan.pads if p["id"] == "top")
        blanks = 0
        for _ in range(500):
            self.put(w, 1, "rider", 6, "H1 top")
            a = self.said(w, 1, "blank")
            w.cycle()
            blanks += self.said(w, 1, "blank") - a
            w.units = [u for u in w.units if u.owner != "Player 1"]
        self.assertAlmostEqual(blanks / 500, sum(r[0] for r in pad["draw"] if not r[1]) / 64, delta=.08)
        self.step(w, 1)
        self.assertGreater(self.said(w, 3, "big"), 0, "큰 당첨은 남에게도 보인다")

    def test_pity_and_idle(self):
        d = design("casino-ring")
        d["pads"][2]["draw"] = [[2, None]]
        w = table(d)
        self.step(w, 1)
        for _ in range(3):
            w.units = [u for u in w.units if u.owner != "Player 1"]
            self.put(w, 1, "rider", 2, "H1 crowd")
            self.step(w, .2)
        self.assertEqual(self.said(w, 1, "pity"), 1)
        w.units = [u for u in w.units if u.owner != "Player 1"]
        self.step(w, d["ready"] + d["income"]["idle"]["seconds"] + 2)
        self.assertGreater(self.said(w, 1, "idle"), 0)

    def test_pile(self):
        """쌓이면 진다. 저마다면 그 사람만, 함께면 모두."""
        w = table(design("desert-fort"), (1, 3))
        self.step(w, 1)
        w.add("Player 7", "Zerg Zergling", 60, "L1 r0 c0")
        self.step(w, .5)
        self.assertEqual(w.ended.get("Player 1", [0])[0], "Defeat")
        self.assertNotIn("Player 3", w.ended)
        w = table(design("casino-ring"), (1, 2))
        self.step(w, 1)
        w.add("Player 7", "Zerg Zergling", 150, "L1 r0 c0")
        self.step(w, 3)
        self.assertFalse(w.ended, "잠깐 넘는 것은 봐준다")
        self.step(w, 5)
        self.assertEqual({k: v[0] for k, v in w.ended.items()}, {"Player 1": "Defeat", "Player 2": "Defeat"})

    def test_leak_and_lives(self):
        """출구에 닿으면 라이프가 준다. 보스는 여럿 깎고 다시 돈다. 라이프는 함께 쓴다."""
        w = table(design("sewer-spiral"), (1, 2))
        self.step(w, 1)
        end = f"L2 r0 c{w.plan.corners(0) - 1}"
        lives = lambda: w.deaths[w.plan.slot(SYS, "lives")]
        w.add("Player 7", "Zerg Zergling", 3, end)
        self.step(w, .5)
        self.assertEqual((lives(), len(w.pick("Player 7", "Men")), self.said(w, 2, "leak")), (27, 0, 1))
        w.add("Player 7", w.plan.foes["king"]["unit"], 1, end)
        self.step(w, .15)
        self.assertEqual((lives(), len(w.pick("Player 7", "Men", "L2 r0 c0"))), (22, 1))
        for _ in range(23):
            w.add("Player 7", "Zerg Zergling", 1, end)
        self.step(w, 3)
        self.assertEqual({v[0] for v in w.ended.values()}, {"Defeat"})
        self.assertEqual(len(w.ended), 2)

    def test_lives_stock_and_bomb(self):
        w = table(design("sewer-spiral"), (1, 2))
        self.step(w, 1)
        for _ in range(4):
            self.put(w, 1, "coin", 4, "H1 life")
            self.step(w, .5)
        self.assertEqual((w.deaths[w.plan.slot(SYS, "lives")], self.said(w, 1, "sold_out")), (39, 1))
        w.units = [u for u in w.units if u.owner != "Player 1"]
        w.add("Player 7", "Zerg Zergling", 9, "L1 r0 c3")
        w.add("Player 7", w.plan.foes["king"]["unit"], 1, "L1 r0 c3")
        w.add("Player 7", "Zerg Zergling", 2, "L2 r0 c3")
        self.put(w, 1, "coin", 5, "H1 bomb")
        self.step(w, .3)
        self.assertEqual(len(w.pick("Player 7", "Men")), 3, "내 길의 작은 적만 없앤다")

    def test_march(self):
        """적이 모든 점을 차례로 지난다. 길 가운데서 멈춰도 다시 움직인다."""
        for name in EXAMPLES:
            w = table(design(name))
            self.step(w, 1)
            for r in range(len(w.plan.roads)):
                w.add("Player 7", "Terran Vulture", 1, f"L1 r{r} c0")
                u, seen = w.units[-1], []
                for k in range(int(140 / CYCLE)):
                    w.cycle()
                    if k == 120:
                        u.goal = None
                    for i in range(w.plan.corners(r)):
                        b = w.places[f"L1 r{r} c{i}"]
                        if b[0] <= u.x < b[2] and b[1] <= u.y < b[3] and (not seen or seen[-1] != i):
                            seen.append(i)
                    if len(seen) >= w.plan.corners(r):
                        break
                self.assertEqual(seen[:w.plan.corners(r)], list(range(w.plan.corners(r))), f"{name} {r}번 길")

    def test_last_one(self):
        """마지막 한 사람이 이기는 판. 혼자 앉으면 시간까지 버텨 이긴다."""
        d = design("desert-fort")
        d["win"]["by"] = ["last", "time"]
        w = table(d, (1, 2, 3))
        self.step(w, 2)
        for p in (1, 2):
            w.add("Player 7", "Zerg Zergling", 60, f"L{p} r0 c0")
        self.step(w, 1)
        self.assertEqual({k: v[0] for k, v in w.ended.items()}, {"Player 1": "Defeat", "Player 2": "Defeat", "Player 3": "Victory"})

    def test_clear_waits_for_everyone(self):
        """저마다 다 잡는 판에서 먼저 비운 사람은 남을 기다렸다가 함께 이긴다."""
        d = design("desert-fort")
        d["waves"] = d["waves"][:1]
        w = table(d, (1, 2))
        for _ in range(int(75 / CYCLE)):
            w.cycle()
            w.hand("Player 1", w.pick("Player 7", "Men", "L1 zone"))
        self.assertFalse(w.ended)
        for _ in range(40):
            w.cycle()
            w.hand("Player 2", w.pick("Player 7", "Men", "L2 zone"))
        self.assertEqual({v[0] for v in w.ended.values()}, {"Victory"})

    def test_mother(self):
        """산란체가 길을 돌며 그 자리에 낳고, 지나가며 길 위의 유닛만 부순다."""
        w = table(design("jungle-hive"), (1,))
        queen = w.pick("Player 8", "Zerg Queen")[0]
        self.step(w, 1)
        b = w.places["L1 r0 c3"]
        w.add("Player 1", "Terran Marine", 1, "L1 r0 c3")
        w.add("Player 1", "Terran Marine", 1, "P1 drop")
        seen = set()
        for _ in range(int(150 / CYCLE)):
            w.cycle()
            for i in range(w.plan.corners(0)):
                c = w.places[f"L1 r0 c{i}"]
                if c[0] <= queen.x < c[2] and c[1] <= queen.y < c[3]:
                    seen.add(i)
        self.assertEqual(seen, set(range(w.plan.corners(0))))
        self.assertEqual(len(w.pick("Player 1", "Terran Marine")), 1, "길가의 것은 남는다")
        foes = w.pick("Player 7", "Men")
        self.assertGreater(len(foes), 50)
        self.assertTrue(all(u.goal for u in foes[:20]), "낳은 것이 모두 길을 걷는다")

    def test_kills_next_and_win(self):
        w = table(design("jungle-hive"), (1, 2))
        self.step(w, w.plan.d["ready"] + 2)
        w.kills["Player 1"]["Zerg Zergling"], w.kills["Player 2"]["Zerg Zergling"] = 50, 45
        self.step(w, 3)
        self.assertEqual(w.deaths[w.plan.slot(SYS, "wave")], 2, "둘이 잡은 것을 더해 다음 단계로 간다")
        w.kills["Player 2"]["Zerg Zergling"] = 1700
        self.step(w, 1)
        self.assertEqual({v[0] for v in w.ended.values()}, {"Victory"})

    def test_modes(self):
        """먼저 올라간 사람의 난이도로 간다. 아무도 안 고르면 가운데 것."""
        for seats, pick, want in (((1, 2), 3, 3), ((2,), None, 2)):
            w = table(design("magma-veins"), seats)
            self.step(w, 1)
            if pick:
                self.put(w, 2, "miner", 1, f"H1 mode{pick}")
            self.step(w, 30)
            self.assertEqual(w.deaths[w.plan.slot(SYS, "mode")], want)
            self.step(w, w.plan.d["ready"] + 5)
            self.assertGreater(len(w.pick("Player 7", "Men")), 0)

    def boss_room(self):
        """공장 맵에 함께 부수는 보스 방과 합치기·팔기·보내기 버튼을 더한 설계."""
        d = design("frozen-factory")
        d["arena"] = {"at": [2, 54], "size": [28, 30], "boss": [14, 8], "enter": [14, 22], "exit": [5, 26],
                      "bosses": [{"unit": "Zerg Sunken Colony", "name": "핵융합로", "hp": 3000, "from": 1, "until": 2, "fail": {"ore": 50}, "prize": {"ore": 500}},
                                 {"unit": "Protoss Photon Cannon", "name": "방어탑", "hp": 3000, "from": 3, "until": 4, "fail": "lose", "prize": {"gunner": 2}}]}
        d["map"]["paint"] += [{"how": "flat", "terrain": "Dirt", "on": "arena", "box": [0, 0, 28, 30]}, {"how": "wall", "on": "arena", "box": [[0, 0, 28, 1], [0, 29, 28, 30], [0, 1, 2, 29], [26, 1, 28, 29]]}]
        d["merge"]["at"] = d["sell"]["at"] = None
        d["buttons"] = {"house": {"unit": "Terran Barracks", "at": [11, 26.5], "name": "조종실"}, "hold": [11, 11.5], "food": [10.5, 31],
                        "mix": {"unit": "Terran Firebat", "name": "합치기"}, "needs": {"Terran Academy": [22.5, 11]}}
        d["sell"] = {}
        d["arena"]["send"] = [26, 11.5]
        d["text"].update(boss_gone="\x06${name}\x02 을 놓쳤습니다")
        return d

    def test_arena(self):
        w = table(self.boss_room(), (1, 2))
        self.step(w, w.plan.d["ready"] + 2)
        boss = w.pick("Player 7", "Zerg Sunken Colony")
        self.assertEqual((len(boss), self.said(w, 2, "boss")), (1, 1))
        self.put(w, 1, "gunner", 2, "L1 send")
        self.step(w, .5)
        self.assertEqual(len(w.pick("Player 1", "Terran Marine", "arena_in")), 2)
        ore = w.ore["Player 2"]
        w.hand("Player 1", boss)
        self.step(w, .5)
        self.assertEqual(w.ore["Player 2"], ore + 500, "상은 모두가 받는다")
        self.put(w, 1, "gunner", 2, "arena_out")
        self.step(w, .5)
        self.assertEqual(len(w.pick("Player 1", "Terran Marine", "P1 drop")), 2)
        for _ in range(int(130 / CYCLE)):                    # 둘째 보스는 놓치면 다 같이 진다
            w.cycle()
            w.hand("Player 1", [u for u in w.pick("Player 7", "Men")])
        self.step(w, 60)
        self.assertEqual({v[0] for v in w.ended.values()}, {"Defeat"})

    def test_arena_gone(self):
        w = table(self.boss_room(), (1,))
        for _ in range(int((w.plan.d["ready"] + 83) / CYCLE)):
            w.cycle()
            w.hand("Player 1", [u for u in w.pick("Player 7", "Men")])
        self.assertEqual((len(w.pick("Player 7", "Zerg Sunken Colony")), self.said(w, 1, "boss_gone"), w.ended), (0, 1, {}))

    def test_button(self):
        """버튼으로 나온 유닛은 바로 사라지고, 비콘에 올려 둔 것에 일을 한다."""
        w = table(self.boss_room(), (1,))
        self.step(w, 1)
        self.put(w, 1, "gunner", 3, "L1 hold")
        self.step(w, 2)
        self.assertEqual(self.have(w, 1, "gunner"), 3, "누르기 전에는 아무 일도 없다")
        w.add("Player 1", "Terran Firebat", 1, "P1 drop")
        self.step(w, .3)
        self.assertEqual((self.have(w, 1, "gunner"), self.have(w, 1, "turret"), len(w.pick("Player 1", "Terran Firebat"))), (0, 1, 0))
        w.add("Player 1", "Terran Firebat", 1, "P1 drop")
        self.step(w, .3)
        self.assertEqual(self.said(w, 1, "not_merged"), 1)
        hut = w.pick("Player 1", "Terran Barracks")[0]
        hut.x += 400
        self.step(w, .3)
        self.assertEqual(len(w.pick("Player 1", "Terran Barracks", "P1 lift0")) + len(w.pick("Player 1", "Terran Barracks", "P1 lift1")) + len(w.pick("Player 1", "Terran Barracks", "P1 lift2")), 1, "떠난 건물은 돌아온다")

    def test_send_headcount_keep(self):
        d = design("desert-fort")
        d["options"] = {"send": {"ore": 100, "at": [[4, 13], [13, 20], [9, 7], [17, 8]]}, "headcount": {"count": [50, 100, 100, 100]}}
        d["upgrade"]["keep"] = 1
        d["text"].update(sent="\x07${n}\x02 보냈습니다 ${to}", received="받음", keep="\x07${name}\x02 만 남습니다")
        w = table(d, (1, 2))
        self.step(w, 1)
        self.put(w, 1, "runner", 1, "H1 send2")
        self.step(w, .3)
        self.assertEqual((w.ore["Player 1"], w.ore["Player 2"]), (140, 340))
        self.put(w, 1, "runner", 1, "H1 send3")                  # 빈자리에는 안 보낸다
        self.step(w, .3)
        self.assertEqual(w.ore["Player 1"], 140)
        w.add("Player 1", "Terran Ghost", 1, "P1 drop")
        self.step(w, .3)
        self.assertEqual((len(w.pick("Player 1", "Terran Engineering Bay")), len(w.pick("Player 1", "Terran Armory")), len(w.pick("Player 2", "Terran Armory"))), (1, 0, 1))
        alone = table(d, (1,))
        self.step(alone, d["ready"] + 1)
        self.step(w, d["ready"] + 1)
        queue = lambda x: x.deaths["Player 1", x.plan.slot("me", "queue0")[1]]
        self.assertLess(queue(alone), queue(w) * .7, "보정을 켰을 때만 적이 준다")

    def test_no_lost_writes(self):
        """빈자리와 나간 사람의 칸에 쓰는 일이 없다. 게임은 그런 것을 조용히 버린다."""
        for name in EXAMPLES:
            w = table(design(name), (2,))
            self.step(w, 60)
            self.assertEqual(w.lost[:3], [], name)


class Refuse(Base):
    """못 노는 설계는 까닭을 말하고 거절한다. 취향은 거절하지 않는다."""

    def faults(self, d):
        try:
            _p, bad, look = recipe.prepare(d)
        except RecipeError as e:
            return str(e), ""
        return "\n".join(bad), "\n".join(look)

    def spoil(self, name, change, want):
        d = design(name)
        d["bend"]["copy"] = "시험"
        self.assertEqual(self.faults(d)[0], "", f"{name} 은 고치기 전에는 멀쩡하다")
        change(d)
        self.assertRegex(self.faults(d)[0], want)

    def test_broken(self):
        cases = [
            ("desert-fort", lambda d: d.pop("lose"), "lose 이 없습니다"),
            ("desert-fort", lambda d: d.update(speed=3), "모르는 칸"),
            ("desert-fort", lambda d: d["units"]["tank"].update(unit="Terran Tank"), "모르는 유닛 이름"),
            ("desert-fort", lambda d: d["foes"]["dog"].update(unit="Terran Ghost"), "능력치와 이름은 유닛 종류마다"),
            ("desert-fort", lambda d: d["lose"].update(pile=None), "지는 길이 없습니다"),
            ("desert-fort", lambda d: d["lose"].update(lives=20), "닫힌 고리"),
            ("desert-fort", lambda d: d["win"].update(by=["boss"]) or [g.update(foe="dog") for w in d["waves"] for g in w["groups"]], "보스가 없습니다"),
            ("desert-fort", lambda d: d["win"].update(by=["last"]), "혼자일 때 끝이 안 납니다"),
            ("desert-fort", lambda d: [d["units"][k].update(power=10) for k in ("plane", "ship", "walker", "sniper")] and [d["units"].pop(k) for k in ("plane", "ship", "walker", "sniper")] and d.update(pads=[p for p in d["pads"] if p["id"] in ("tank", "cash")]), "나는 적"),
            ("desert-fort", lambda d: d["waves"][0]["groups"][0].update(gap=5), "다 나오는 데"),
            ("desert-fort", lambda d: d["runner"].update(unit="Terran SCV"), "일꾼은"),
            ("desert-fort", lambda d: d["pads"][1].update(at=[5, 5]), "겹칩니다"),
            ("desert-fort", lambda d: d["text"].pop("poor"), "text.poor: 없습니다"),
            ("desert-fort", lambda d: d["text"].update(boss="${name}이 왔다"), "받침에 맞게"),
            ("desert-fort", lambda d: d["text"].update(won="${hero} 승리"), "모르는 자리표시"),
            ("desert-fort", lambda d: d["field"]["roads"][0].update(points=[[7, 6], [20, 6], [20, 18], [7, 18]]), "60칸이 넘어야"),
            ("frozen-factory", lambda d: d["sell"]["prices"].pop("bolt") and d["merge"]["rules"].pop(), "합치는 데도 안 쓰입니다"),
            ("frozen-factory", lambda d: d["pads"][0]["draw"].append([1, None]), "칸을 모두 더하면 17"),
            ("casino-ring", lambda d: d["pads"][2].update(draw=[[1, {"rider": 2}], [1, {"rider": 3}]], pity=None), "끝없이 늘어납니다"),
            ("casino-ring", lambda d: d["lose"].update(who="me"), "다 같이 집니다"),
            ("sewer-spiral", lambda d: d["lose"].update(lives=None, pile=40), "아무 일도 안 일으킵니다"),
            ("jungle-hive", lambda d: d["mothers"][0].update(crush=0), "길을 쓸고 가는"),
            ("jungle-hive", lambda d: d["foes"]["ant"].update(unit="Protoss Shuttle") or d["win"].update(kills=99999), "잡을 수 없습니다"),
        ]
        for name, change, want in cases:
            with self.subTest(want):
                self.spoil(name, change, want)

    def test_copy(self):
        """예시에서 수치와 이름만 고친 것은 거절하고, 사용자가 바라면 푼다."""
        d = design("desert-fort", players=3)
        d["field"]["spots"] = d["field"]["spots"][:3]
        d["foes"]["dog"]["hp"] = 99
        self.assertIn("너무 비슷합니다", self.faults(d)[0])
        d["bend"]["copy"] = "지난번이랑 비슷하게 해 달라고 함"
        self.assertEqual(self.faults(d)[0], "")
        for a in EXAMPLES:
            for b in EXAMPLES:
                if a != b:
                    hit = [k for k, v in checks.alike(design(a), design(b)).items() if v > checks.ALIKE[k]]
                    self.assertLess(len(hit), 2, f"{a} 와 {b}: {hit}")

    def test_taste_is_free(self):
        """보스 없이, 한 종류씩, 강화 없이도 거절하지 않는다."""
        d = design("desert-fort", upgrade={})
        d["text"]["objectives"] = [x for x in d["text"]["objectives"] if "upgrade" not in x]
        d["bend"]["copy"] = "시험"
        d["waves"] = [{**w, "groups": [{"foe": "dog", "count": 20, "gap": 1.5}]} for w in d["waves"][:5]]
        bad, look = self.faults(d)
        self.assertEqual(bad, "")
        self.assertIn("한 종류씩", look)

    def test_format_page(self):
        """FORMAT.md 가 코드의 칸 표와 같다."""
        with open(os.path.join(HERE, "FORMAT.md"), encoding="utf-8") as f:
            page = f.read()
        self.assertEqual([r for r in form.table() if r not in page], [], "form.py 를 고쳤으면 FORMAT.md 도 다시 뽑는다")

    def test_no_words_in_code(self):
        """글에 모두 표시를 붙이면, 표시 없는 한글이 맵에 하나도 없다."""
        for name in EXAMPLES:
            d = design(name)
            mark = lambda x: f"~{x}" if isinstance(x, str) else [mark(y) for y in x] if isinstance(x, list) else {k: mark(v) for k, v in x.items()} if isinstance(x, dict) else x
            d["text"] = {k: v if k == "sounds" else [{**t, "text": mark(t["text"])} for t in v] if k == "tips" else mark(v) for k, v in d["text"].items()}
            for g in ("units", "foes", "tokens"):
                for v in d.get(g, {}).values():
                    v["name"] = mark(v["name"])
            for v in [*d.get("pads", []), *d.get("modes", []), *d.get("mothers", [])] + [d["runner"]] * bool(d.get("runner")):
                v["name"] = mark(v["name"])
            for w in d["waves"]:
                if w.get("say"):
                    w["say"] = mark(w["say"])
            p = planning.Plan(d)
            for s in re.findall(r'"([^"]*[가-힣][^"]*)"', "\n".join(triggers.triggers(p))):
                self.assertIn("~", s, name)


class Maps(Base):
    """실제로 굽는다. 난이도는 재지 않는다."""

    def bake(self, d, **how):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "m.scx")
            p, cli, ground = recipe.build(d, out, say=lambda *a: None, quick=True, **how)
            import check_map
            bad, _look = check_map.check(out)
            self.assertEqual(bad, [])
            return p, cli, ground, world.load(p, cli, __import__("bake").layout(p, ground))

    def test_examples(self):
        for name in EXAMPLES:
            with self.subTest(name):
                d = design(name)
                d["bend"]["copy"] = "시험"
                p, _cli, _g, make = self.bake(d)
                self.assertEqual(world.verify(p, make, full=True), [])

    def test_boss_room(self):
        d = Rules.boss_room(self)
        d["bend"]["copy"] = "시험"
        self.bake(d)

    def test_eud(self):
        d = design("sewer-spiral")
        d["bend"]["copy"] = "시험"
        d["units"]["guard"]["eud"] = {"range": 7, "cooldown": 10}
        d["text"]["description"] += " EUD 를 씁니다."
        p, cli, *_ = self.bake(d)
        self.assertEqual(len(p.memory()), 3)
        self.assertEqual(planning.Plan(design("sewer-spiral")).memory(), [])

    def test_land_faults(self):
        def faults(name, change):
            import land
            d = design(name)
            change(d)
            with tempfile.TemporaryDirectory() as tmp:
                return "\n".join(land.draw(planning.Plan(d), os.path.join(tmp, "m.scx"))[1].faults)
        cases = [("frozen-factory", lambda d: d["map"]["paint"].append({"how": "flat", "terrain": "없음", "on": "field", "box": [20, 0, 22, 8]}), "막혔거나 좁습니다"),
                 ("frozen-factory", lambda d: d["map"]["paint"].append({"how": "flat", "terrain": "Snow", "on": "field", "box": [6, 20, 8, 22]}), "길로 걸어 나갈 수 있습니다"),
                 ("frozen-factory", lambda d: d["field"].update(drop=[20, 20]), "길로 걸어 나갈 수|좁거나 막혔"),
                 ("casino-ring", lambda d: d["field"].update(yard=[[42, 16, 54, 21]] * 4), "못 걷는 땅에 걸칩니다"),
                 ("jungle-hive", lambda d: d["map"]["paint"].append({"how": "isom", "terrain": "Dirt", "road": 8}), "길에 건물을 지을 수")]
        for name, change, want in cases:
            with self.subTest(want):
                self.assertRegex(faults(name, change), want)


if __name__ == "__main__":
    os.chdir(HERE)
    unittest.main(verbosity=1)
