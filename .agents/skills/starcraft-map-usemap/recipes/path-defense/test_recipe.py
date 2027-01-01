#!/usr/bin/env python3
"""python3 test_recipe.py            모두 (3분쯤)
python3 test_recipe.py Rules     맵을 굽지 않고 트리거만 돌리는 것 (빠르다)
python3 test_recipe.py Refuse Maps  거절하는 것 / 예시로 맵을 굽는 것"""
import copy
import glob
import json
import os
import re
import sys
import tempfile
import unittest

from common import CYCLE, ME, SYS, RecipeError, scmap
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
                    if k == 200:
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

    def test_no_lost_writes(self):
        """빈자리와 나간 사람의 칸에 쓰는 일이 없다. 게임은 그런 것을 조용히 버린다."""
        for name in EXAMPLES:
            w = table(design(name), (2,))
            self.step(w, 60)
            self.assertEqual(w.lost[:3], [], name)


if __name__ == "__main__":
    os.chdir(HERE)
    unittest.main(verbosity=1)
