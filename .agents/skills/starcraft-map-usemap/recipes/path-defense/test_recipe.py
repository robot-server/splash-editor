#!/usr/bin/env python3
"""python3 test_recipe.py            모두 (10분쯤)
python3 test_recipe.py Rules     맵을 굽지 않고 트리거만 돌리는 것 (빠르다)
python3 test_recipe.py Refuse Maps  거절하는 것 / 예시로 맵을 굽는 것 (8분쯤)
python3 test_recipe.py Maps.test_example_jungle_hive   예시 하나만 굽는 것. 이름은 예시 파일의 이름이다"""
import collections
import copy
import glob
import json
import os
import re
import tempfile
import unittest

from common import CYCLE, MINE, SPELLS, SYS, RecipeError, scmap
import checks
import form
from bake import OTHER
import plan as planning
import recipe
import triggers
import world

FOES = "Player 8"                                        # 적과 골격이 함께 쓰는 자리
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
    w = world.World(world.parse(text), {k: [v * 32 for v in b] for k, b in p.locations().items()}, units, seats, seed, computers=[f"Player {c}" for c in p.computers], names={MINE: "Spider Mine"})
    w.plan = p
    return w


def army(d):
    """jungle-hive 에 전에 못 뽑던 유닛과 못 쓰던 기술을 더한다."""
    d["bend"]["copy"] = "시험"
    d["units"]["judge"] = {"unit": "Protoss Arbiter", "name": "심판선", "power": 30}
    d["units"]["moth"] = {"unit": "Zerg Scourge", "name": "갈귀", "power": 30}
    d["build"]["arms"].update(judge={"ore": 200, "gas": 100}, moth={"ore": 50, "gas": 50})
    d["build"]["extra"].update({n: {"ore": 100} for n in ("Protoss Dark Templar", "Protoss Dark Archon", "Protoss Observer", "Terran Dropship", "Terran Comsat Station", "Zerg Queen")})
    d["build"]["techs"].update({**{n: {"ore": 100} for n in ("Stasis Field", "Mind Control", "Spawn Broodlings")}, "Defensive Matrix": {"mana": 80}, "Scanner Sweep": {}})
    return d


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
        """한 번 올리면 하나만 사고 제자리로 돌아온다. 모자라면 글도 없이 그대로 두고, 돈이 모이는 순간 사진다."""
        w = table(design("desert-fort"))
        self.step(w, 1)
        unit, price = w.plan.d["runner"]["unit"], next(p for p in w.plan.pads if p["id"] == "walker")["pay"]["ore"]
        there = lambda at: len(w.pick("Player 1", unit, at))
        w.ore["Player 1"] = price * 3
        self.put(w, 1, "runner", 1, "H1 walker")
        self.step(w, 2)
        self.assertEqual((self.have(w, 1, "walker"), w.ore["Player 1"], there("H1 walker"), there("P1 desk")), (1, price * 2, 0, 1))
        w.ore["Player 1"], said = price - 1, len(w.said["Player 1"])
        self.put(w, 1, "runner", 1, "H1 walker")
        self.step(w, 5)
        self.assertEqual((self.have(w, 1, "walker"), there("H1 walker"), len(w.said["Player 1"])), (1, 1, said))
        w.ore["Player 1"] += 1
        self.step(w, .3)
        self.assertEqual((self.have(w, 1, "walker"), w.ore["Player 1"], there("P1 desk")), (2, 0, 1))

    def test_token_pad(self):
        w = table(design("sewer-spiral"))
        self.step(w, 1)
        w.units = [u for u in w.units if u.owner != "Player 1"]
        self.put(w, 1, "coin", 1, "H1 tank")
        said = len(w.said["Player 1"])
        self.step(w, 2)
        self.assertEqual((self.have(w, 1, "tank"), len(w.pick("Player 1", "Men", "H1 tank")), len(w.said["Player 1"])), (0, 1, said), "모자라면 그대로 서 있다")
        self.put(w, 1, "coin", 2, "H1 tank")
        self.step(w, 1)
        self.assertEqual((self.have(w, 1, "tank"), self.have(w, 1, "coin")), (1, 0))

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
        got, kinds = {}, [next(iter(g)) for _n, g in box["draw"]]
        for _ in range(total):
            w.ore["Player 1"] = box["pay"]["ore"]
            self.put(w, 1, "runner", 1, "H1 box")
            w.cycle()
            for k in kinds:
                got[k] = got.get(k, 0) + (self.have(w, 1, k) > 0)
            w.units = [u for u in w.units if u.name not in {w.plan.units[k]["unit"] for k in kinds}]
        for n, give in box["draw"]:
            self.assertAlmostEqual(got[next(iter(give))] / total, n / len(kinds), delta=.04, msg=give)

    def test_merge(self):
        w = table(design("magma-veins"))
        self.step(w, 1)
        self.put(w, 1, "guard", 3, "L1 mix")
        self.step(w, .5)
        self.assertEqual((self.have(w, 1, "guard"), self.have(w, 1, "captain")), (0, 1))
        self.put(w, 1, "guard", 2, "L1 mix")                    # 하나 모자라면 잠시 뒤 돌려보낸다
        self.step(w, 2.5)
        self.assertEqual((self.have(w, 1, "guard"), len(w.pick("Player 1", "Men", "L1 mix")), self.said(w, 1, "not_merged")), (2, 0, 1))
        self.put(w, 1, "guard", 3, "L1 mix")
        self.put(w, 1, "lamp", 1, "L1 mix")                    # 남이 끼면 안 합쳐진다
        self.step(w, .5)
        self.assertEqual(self.have(w, 1, "guard"), 3)

    def test_random_merge_and_sell(self):
        d = design("magma-veins")
        d["modes"] = []                                        # 비콘의 종류가 여섯뿐이라 파는 비콘에 자리를 내준다
        d["sell"] = {"at": [20, 10.5], "prices": {"guard": {"ore": 25}}}
        d["text"].update(sell_pad="팔기", sold="${name} ${what}")
        w = table(d)
        self.step(w, 1)
        ore = w.ore["Player 1"]
        self.put(w, 1, "guard", 2, "L1 sell")
        self.step(w, .5)
        self.assertEqual((self.have(w, 1, "guard"), w.ore["Player 1"]), (0, ore + 50))
        blank = 0
        for _ in range(400):
            for k in ("captain", "oracle", "golem"):
                self.put(w, 1, k, 1, "L1 mix")
            before = self.said(w, 1, "blank")
            self.step(w, .2)
            blank += self.said(w, 1, "blank") - before
            w.units = [u for u in w.units if u.name not in {w.plan.units[k]["unit"] for k in ("dragon", "titan")}]
        self.assertAlmostEqual(blank / 400, 1 / 8, delta=.06)

    def test_lottery(self):
        w = table(design("casino-ring"), (1, 2, 3))
        self.step(w, 3)
        start = w.plan.d["income"]["start"]["rider"]
        self.assertEqual([self.have(w, p, "rider") for p in (1, 2, 3)], [start] * 3)
        pad = next(p for p in w.plan.pads if p["id"] == "sky")
        blanks = 0
        for _ in range(500):
            self.put(w, 1, "rider", 3, "H1 sky")
            a = self.said(w, 1, "blank")
            w.cycle()
            blanks += self.said(w, 1, "blank") - a
            w.units = [u for u in w.units if u.owner != "Player 1"]
        self.assertAlmostEqual(blanks / 500, sum(r[0] for r in pad["draw"] if not r[1]) / 16, delta=.08)
        self.step(w, 1)
        self.assertGreater(self.said(w, 3, "big"), 0, "큰 당첨은 남에게도 보인다")

    def test_pity_and_idle(self):
        """바랄 때만 켜는 것: 꽝이 이어지면 돌려주기, 토큰이 없으면 하나 주기. 예시에는 없다."""
        self.assertFalse([n for n in EXAMPLES if design(n)["income"].get("idle") or any(p.get("pity") for p in design(n).get("pads", []))])
        d = design("casino-ring")
        pad = next(p for p in d["pads"] if p["id"] == "crowd")
        pad.update(draw=[[2, None]], pity={"blanks": 3, "give": {"rider": 2}})
        d["income"]["idle"] = {"seconds": 25, "token": "rider"}
        d["text"].update(pity="꽝이 이어져 ${what}", idle="한 명이 왔습니다")
        w = table(d)
        self.step(w, 1)
        for _ in range(3):
            w.units = [u for u in w.units if u.owner != "Player 1"]
            self.put(w, 1, "rider", 4, "H1 crowd")
            self.step(w, .2)
        self.assertEqual(self.said(w, 1, "pity"), 1)
        w.units = [u for u in w.units if u.owner != "Player 1"]
        self.step(w, d["ready"] + 27)
        self.assertGreater(self.said(w, 1, "idle"), 0)

    def test_pile(self):
        """쌓이면 진다. 저마다면 그 사람만, 함께면 모두."""
        w = table(design("desert-fort"), (1, 3))
        self.step(w, 1)
        w.add(FOES, "Zerg Zergling", w.plan.lose["pile"], "L1 r0 c0")
        self.step(w, .5)
        self.assertEqual(w.ended.get("Player 1", [0])[0], "Defeat")
        self.assertNotIn("Player 3", w.ended)
        d = design("casino-ring")
        d["lose"]["grace"] = 6
        d["text"]["grace"] = "넘었습니다"
        w = table(d, (1, 2))
        self.step(w, 1)
        w.add(FOES, "Zerg Zergling", w.plan.scaled(d["lose"]["pile"], 2), "L1 r0 c0")
        self.step(w, 3)
        self.assertFalse(w.ended, "잠깐 넘는 것은 봐준다")
        self.step(w, 5)
        self.assertEqual({k: v[0] for k, v in w.ended.items()}, {"Player 1": "Defeat", "Player 2": "Defeat"})

    def test_leak_and_lives(self):
        """출구에 닿으면 라이프가 준다. 다시 도는 것은 여럿 깎고 입구로 간다. 라이프는 함께 쓴다."""
        d = design("sewer-spiral")
        d["foes"]["king"].update(again=1, leak=5)
        w = table(d, (1, 2))
        self.step(w, 1)
        end, full = f"L2 r0 c{w.plan.corners(0) - 1}", d["lose"]["lives"]
        lives = lambda: w.deaths[w.plan.slot(SYS, "lives")]
        w.add(FOES, "Zerg Zergling", 3, end)
        self.step(w, .5)
        self.assertEqual((lives(), len(w.pick(FOES, "Men")), self.said(w, 2, "leak")), (full - 3, 0, 1))
        w.add(FOES, w.plan.foes["king"]["unit"], 1, end)
        self.step(w, .15)
        self.assertEqual((lives(), len(w.pick(FOES, "Men", "L2 r0 c0"))), (full - 8, 1))
        for _ in range(full):
            w.add(FOES, "Zerg Zergling", 1, end)
        self.step(w, 5)
        self.assertEqual({v[0] for v in w.ended.values()}, {"Defeat"})
        self.assertEqual(len(w.ended), 2)

    def test_lives_stock_and_bomb(self):
        d = design("sewer-spiral")
        d["pads"].append({"id": "bomb", "at": [19, 33], "name": "폭약", "pay": {"coin": 5}, "give": {"bomb": 1}})
        d["foes"]["king"]["boss"] = 1
        d["text"].update(boss="보스", boss_dead="잡음")
        w = table(d, (1, 2))
        self.step(w, 1)
        for _ in range(6):
            self.put(w, 1, "coin", 3, "H1 life")
            self.step(w, .5)
        self.assertEqual((w.deaths[w.plan.slot(SYS, "lives")], self.said(w, 1, "sold_out")), (d["lose"]["lives"] + 10, 1))
        w.units = [u for u in w.units if u.owner != "Player 1"]
        w.add(FOES, "Zerg Zergling", 9, "L1 r0 c3")
        w.add(FOES, w.plan.foes["king"]["unit"], 1, "L1 r0 c3")
        w.add(FOES, "Zerg Zergling", 2, "L2 r0 c3")
        self.put(w, 1, "coin", 5, "H1 bomb")
        self.step(w, .3)
        self.assertEqual(len(w.pick(FOES, "Men")), 3, "내 길의 작은 적만 없앤다")

    def test_march(self):
        """적이 모든 점을 차례로 지난다. 길 가운데서 멈춰도 다시 움직인다."""
        for name in EXAMPLES:
            w = table(design(name))
            self.step(w, 1)
            for r in range(len(w.plan.roads)):
                w.add(FOES, "Terran Vulture", 1, f"L1 r{r} c0")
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
            w.add(FOES, "Zerg Zergling", d["lose"]["pile"], f"L{p} r0 c0")
        self.step(w, 1)
        self.assertEqual({k: v[0] for k, v in w.ended.items()}, {"Player 1": "Defeat", "Player 2": "Defeat", "Player 3": "Victory"})

    def test_clear_waits_for_everyone(self):
        """저마다 다 잡는 판에서 먼저 비운 사람은 남을 기다렸다가 함께 이긴다."""
        d = design("desert-fort")
        d["waves"] = d["waves"][:1]
        w = table(d, (1, 2))
        for _ in range(int(75 / CYCLE)):
            w.cycle()
            w.hand("Player 1", w.pick(FOES, "Men", "L1 zone"))
        self.assertFalse(w.ended)
        for _ in range(40):
            w.cycle()
            w.hand("Player 2", w.pick(FOES, "Men", "L2 zone"))
        self.assertEqual({v[0] for v in w.ended.values()}, {"Victory"})

    def test_mother(self):
        """산란체가 길을 돌며 그 자리에 낳고, 지나가며 길 위의 유닛만 부순다."""
        w = table(design("jungle-hive"), (1,))
        queen = w.pick("Player 8", "Matriarch (Queen)")[0]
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
        foes = w.pick(FOES, "Men")
        self.assertGreater(len(foes), 20)
        self.assertTrue(all(u.goal for u in foes[:20]), "낳은 것이 모두 길을 걷는다")

    def test_kills_next_and_win(self):
        w = table(design("jungle-hive"), (1, 2))
        self.step(w, w.plan.d["ready"] + 2)
        need = w.plan.scaled(w.plan.waves[0]["next"]["kills"], 2)
        w.kills["Player 1"]["Zerg Zergling"], w.kills["Player 2"]["Zerg Zergling"] = need // 2, need - need // 2 - 1
        self.step(w, 3)
        self.assertEqual(w.deaths[w.plan.slot(SYS, "wave")], 1)
        w.kills["Player 2"]["Zerg Zergling"] += 1
        self.step(w, 3)
        self.assertEqual(w.deaths[w.plan.slot(SYS, "wave")], 2, "둘이 잡은 것을 더해 다음 단계로 간다")
        w.kills["Player 2"]["Zerg Zergling"] = w.plan.scaled(w.plan.win["kills"], 2)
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
            self.assertGreater(len(w.pick(FOES, "Men")), 0)

    def hold(self, w, until):
        """until 라운드가 열릴 때까지 길의 적만 바로바로 치운다."""
        while w.deaths[w.plan.slot(SYS, "wave")] < until:
            w.cycle()
            w.hand("Player 1", w.pick(FOES, "Men"))

    def test_arena(self):
        d = design("frozen-factory")
        w, (one, two, last) = table(d, (1, 2)), d["arena"]["bosses"]
        self.hold(w, one["from"])
        self.step(w, .5)
        boss = w.pick(FOES, one["unit"])
        self.assertEqual((len(boss), self.said(w, 2, "boss")), (1, 1))
        self.put(w, 1, "gunner", 2, "L1 hold")
        w.add("Player 1", "Protoss Arbiter", 1, "P1 drop")
        self.step(w, .3)
        self.assertEqual(len(w.pick("Player 1", "Terran Marine", "arena_in")), 2, "버튼을 누르면 올려 둔 유닛이 보스에게 간다")
        ore = w.ore["Player 2"]
        w.hand("Player 1", boss)
        self.step(w, .5)
        self.assertEqual(w.ore["Player 2"], ore + one["prize"]["ore"], "상은 모두가 받는다")
        self.put(w, 1, "gunner", 2, "arena_out")
        self.step(w, .5)
        self.assertEqual(len(w.pick("Player 1", "Terran Marine", "P1 drop")), 2)
        self.hold(w, two["until"])
        self.assertFalse(w.ended)
        for _ in range(int(70 / CYCLE)):                    # 둘째 보스는 놓치면 다 같이 진다
            w.cycle()
            w.hand("Player 1", w.pick(FOES, "Men"))
        self.assertEqual({v[0] for v in w.ended.values()}, {"Defeat"})

    def test_boss_stands(self):
        """게임처럼 검은 땅에는 건물이 안 선다. 포토는 파일런이 먼저 서야 하고, 못 섰다가도 막던 것이 풀리면 선다."""
        d = design("frozen-factory")
        one, two = d["arena"]["bosses"][:2]
        w = table(d, range(1, 8))
        wide = d["map"]["size"][0]
        w.fog = wide, b"\xff" * wide * d["map"]["size"][1]
        self.hold(w, one["from"])
        self.step(w, 1)
        self.assertEqual(w.pick(FOES, one["unit"]), [], "컴퓨터의 가리개를 안 걷으면 안 선다")
        w.fog = wide, b"\x7f" * wide * d["map"]["size"][1]
        self.step(w, .5)
        self.assertEqual(len(w.pick(FOES, one["unit"])), 3)
        w.hand("Player 1", w.pick(FOES, one["unit"]))
        self.hold(w, two["from"])
        self.step(w, .5)
        self.assertEqual((len(w.pick(FOES, two["unit"])), len(w.pick(FOES, "Protoss Pylon"))), (3, 2))
        w.hand("Player 1", w.pick(FOES, two["unit"]))
        self.step(w, .5)
        self.assertEqual((w.pick(FOES, "Protoss Pylon"), w.pick(FOES, two["unit"])), ([], []), "보스가 부서지면 파일런도 사라지고 다시 안 나온다")

    def test_tricks(self):
        """보스의 방해: 흩뜨리기, 끌어당기기, 잠시 무적. 보스가 죽으면 멈춘다."""
        d = design("frozen-factory")
        for b in d["arena"]["bosses"]:
            b.pop("tricks", None)
        d["arena"]["bosses"][0]["tricks"] = [{"do": "scatter", "every": 4}, {"do": "pull", "every": 6}, {"do": "shield", "every": 9, "for": 3}]
        w = table(d, (1, 2))
        self.hold(w, 5)
        self.put(w, 2, "gunner", 3, "arena_in")
        self.step(w, 5)
        self.assertEqual((self.said(w, 2, "scatter"), self.said(w, 1, "scatter")), (1, 0), "방에 유닛이 있는 사람에게만 알린다")
        self.assertEqual(sum(len(w.pick("Player 2", "Terran Marine", f"arena_far{i}")) for i in range(4)), 3)
        self.step(w, 1.5)
        self.assertEqual({u.goal for u in w.pick("Player 2", "Terran Marine")}, {"arena_boss"})
        self.step(w, 3.5)
        self.assertEqual((self.said(w, 2, "pull"), self.said(w, 2, "shield")), (1, 1))
        w.hand("Player 2", w.pick(FOES, "Zerg Sunken Colony"))
        self.step(w, 1)
        before = self.said(w, 2, "scatter")
        self.step(w, 12)
        self.assertEqual(self.said(w, 2, "scatter"), before)

    def test_arena_gone(self):
        d = design("frozen-factory")
        d["arena"]["bosses"][0]["fail"] = {"ore": 50}
        d["text"]["boss_gone"] = "\x06${name}\x02 을 놓쳤습니다"
        w = table(d, (1,))
        self.hold(w, d["arena"]["bosses"][0]["until"] + 1)
        self.step(w, .3)
        self.assertEqual((len(w.pick(FOES, "Zerg Sunken Colony")), self.said(w, 1, "boss_gone"), w.ended), (0, 1, {}))

    def test_button(self):
        """버튼으로 나온 유닛은 바로 사라지고, 비콘에 올려 둔 것에 일을 한다."""
        w = table(design("frozen-factory"), (1,))
        self.step(w, 1)
        self.put(w, 1, "gunner", 2, "L1 hold")
        self.put(w, 1, "bolt", 1, "L1 hold")
        self.step(w, 2)
        self.assertEqual(self.have(w, 1, "gunner"), 2, "누르기 전에는 아무 일도 없다")
        press = lambda unit: (w.add("Player 1", unit, 1, "P1 drop"), self.step(w, .3))
        press("Protoss Scout")
        self.assertEqual((self.have(w, 1, "gunner"), self.have(w, 1, "turret"), len(w.pick("Player 1", "Protoss Scout"))), (0, 1, 0))
        press("Protoss Scout")
        self.assertEqual(self.said(w, 1, "not_merged"), 1)
        self.put(w, 1, "gunner", 2, "L1 hold")
        ore = w.ore["Player 1"]
        press("Protoss Corsair")
        self.assertEqual((self.have(w, 1, "gunner"), w.ore["Player 1"]), (1, ore + 5), "한 번 누르면 하나씩 판다")

    def test_gift(self):
        """유닛 선물: 남의 비콘이면 그 사람 것이 되어 그 사람 터로 가고, 내 비콘이면 돌아오고, 빈자리에는 못 준다."""
        w = table(design("frozen-factory"), (1, 2))
        self.step(w, 1)
        self.put(w, 1, "gunner", 2, "L1 hold")
        w.add("Player 1", "Protoss Carrier", 1, "P1 drop")
        self.step(w, .3)
        self.assertEqual(len(w.pick("Player 1", "Terran Marine", "gift_in")), 2)
        self.put(w, 1, "gunner", 1, "gift2")
        self.step(w, .5)
        self.assertEqual((self.have(w, 1, "gunner"), len(w.pick("Player 2", "Terran Marine", "P2 drop")), self.said(w, 1, "gift")), (1, 1, 1))
        self.put(w, 1, "gunner", 1, "gift3")
        self.step(w, .5)
        self.assertEqual(len(w.pick("Player 1", "Terran Marine", "gift_in")), 1)
        self.put(w, 1, "gunner", 1, "gift1")
        self.step(w, .5)
        self.assertEqual(len(w.pick("Player 1", "Terran Marine", "P1 drop")), 1)

    def test_host_and_skip(self):
        """난이도와 다음 라운드는 방장만. 나올 적이 다 나와야 부를 수 있고, 쓰면 잠시 못 쓴다. 기한인 보스가 있으면 안 된다."""
        d = design("frozen-factory")
        w = table(d, (1, 2))
        now = lambda: w.deaths[w.plan.slot(SYS, "wave")]
        self.step(w, 1)
        self.put(w, 2, "runner", 1, "H1 mode3")
        self.step(w, .5)
        self.assertEqual(w.deaths[w.plan.slot(SYS, "mode")], 0)
        self.put(w, 1, "runner", 1, "H1 mode3")
        self.step(w, d["ready"] + 3)
        self.assertEqual((w.deaths[w.plan.slot(SYS, "mode")], now()), (3, 1))
        call = lambda p: (self.put(w, p, "runner", 1, "H1 skip"), self.step(w, 3))
        call(1)
        self.assertEqual((now(), self.said(w, 1, "skip_wait")), (1, 1), "적이 나오는 중")
        self.step(w, 26)
        call(2)
        self.assertEqual(now(), 1, "방장이 아니다")
        call(1)
        self.assertEqual((now(), self.said(w, 1, "skip")), (2, 1))
        self.hold(w, d["arena"]["bosses"][0]["until"])
        self.step(w, 36)
        before = now()
        call(1)
        self.assertEqual(now(), before, "지금 시계가 0 이 되면 보스 때문에 진다")

    def test_mine_and_swarm(self):
        """마인을 심으면 적 2마리, 다크스웜을 뿌리면 3마리가 사라진다. 남의 길과 보스는 그대로다."""
        w = table(design("frozen-factory"), (1, 2))
        self.step(w, 1)
        w.add(FOES, w.plan.foes["rat"]["unit"], 4, "L1 r0 c1")
        w.add(FOES, w.plan.foes["bear"]["unit"], 4, "L1 r0 c1")
        w.add(FOES, w.plan.foes["rat"]["unit"], 4, "L2 r0 c1")
        w.add("Player 1", "Spider Mine", 1, "P1 drop")
        self.step(w, .5)
        self.assertEqual((len(w.pick(FOES, "Men", "L1 zone")), len(w.pick(FOES, "Men", "L2 zone"))), (6, 4))
        w.add("Player 12", "Dark Swarm", 1, "L1 r0 c1")
        self.step(w, .5)
        self.assertEqual((len(w.pick(FOES, "Men", "L1 zone")), len(w.pick(FOES, "Men", "L2 zone")), len(w.pick("Player 12", "Dark Swarm"))), (3, 4, 0))

    def test_fence(self):
        """길로 나간 유닛은 터로 걸어 돌아온다."""
        w = table(design("frozen-factory"))
        self.step(w, 1)
        self.put(w, 1, "gunner", 2, "L1 r0 c1")
        self.step(w, .2)
        self.assertEqual({u.goal for u in w.pick("Player 1", "Terran Marine")}, {"P1 drop"})

    def test_early_sale(self):
        """초반에만 싸게 판다. 값이 오르고, 끝난 비콘은 견본까지 사라지고, 늦게 여는 비콘은 그 전에 돌려보낸다."""
        d = design("desert-fort")
        w = table(d, (1,))
        pads = {p["id"]: p for p in d["pads"]}
        w.add("Player 12", "Terran Goliath", 1, "H1 ~walker")
        w.add("Player 12", "Terran Beacon", 1, "H1 walker")
        self.step(w, 1)
        w.add("Player 1", "Terran Medic", 1, "P1 desk")
        self.put(w, 1, "medal", 1, "H1 trap")
        self.step(w, .3)
        self.assertEqual((self.said(w, 1, "early"), self.have(w, 1, "trap"), self.have(w, 1, "medal")), (1, 0, 1))
        self.assertIn(f"{pads['trap']['waves'][0]}라운드부터", w.plan.tag(next(p for p in w.plan.pads if p["id"] == "trap")))
        late = pads["walker"]["waves"][1] + 1
        self.hold(w, late)
        self.step(w, .3)
        self.assertEqual((len(w.pick("Player 12", "Terran Goliath")), len(w.pick("Player 12", "Terran Beacon")), self.said(w, 1, "closing") > 0), (0, 0, True))
        w.ore["Player 1"] = 1000
        self.put(w, 1, "runner", 1, "H1 walker")
        self.step(w, .3)
        self.assertEqual((w.ore["Player 1"], self.said(w, 1, "sold_out")), (1000, 1))
        w.ore["Player 1"] = pads["tank"]["later"]["pay"]["ore"] - 1
        self.put(w, 1, "runner", 1, "H1 tank")
        self.step(w, .3)
        self.assertEqual(self.have(w, 1, "tank"), 0)
        w.ore["Player 1"] += 1
        self.step(w, .3)
        self.assertEqual((self.have(w, 1, "tank"), w.ore["Player 1"]), (1, 0))

    def test_trap_and_swap(self):
        """훈장으로 길가 포탑을 하나씩 켠다. 내 터의 것만, 있는 만큼만. 기관포 대장은 새것으로 바꾼다."""
        d = design("desert-fort")
        next(p for p in d["pads"] if p["id"] == "trap")["waves"] = next(p for p in d["pads"] if p["id"] == "swap")["waves"] = None
        w = table(d, (1, 2))
        for p in (1, 2):
            for x, y in w.plan.posts(p, "trap"):
                w.units.append(world.Unit("Player 12", "Floor Gun Trap", x * 32, y * 32, w.table))
        self.step(w, 1)
        many = len(w.plan.posts(1, "trap"))
        for k in range(many + 1):
            self.put(w, 1, "medal", 1, "H1 trap")
            self.step(w, .3)
            self.assertEqual(self.have(w, 1, "trap"), min(k + 1, many))
        self.assertEqual((self.said(w, 1, "sold_out"), len(w.pick("Player 12", "Floor Gun Trap"))), (1, many))
        self.put(w, 1, "runner", 1, "H1 swap")
        self.step(w, .3)
        self.assertEqual((self.said(w, 1, "need_trade"), self.have(w, 1, "boss_w")), (1, 0))
        self.put(w, 1, "boss_w", 1, "L1 r0 c3")
        self.put(w, 1, "runner", 1, "H1 swap")
        self.step(w, .3)
        self.assertEqual((self.have(w, 1, "boss_w"), len(w.pick("Player 1", "Alan Schezar (Goliath)", "P1 drop"))), (1, 1))

    def test_packs_and_tolls(self):
        """정한 적을 모두 잡아야 상이 나온다. 잡은 수가 차면 돈을 빼앗긴다."""
        d = design("desert-fort")
        w, pack = table(d, (1, 2)), d["income"]["packs"][0]
        self.step(w, 1)
        ore, (a, b) = w.ore["Player 1"], [d["foes"][f]["unit"] for f in pack["foes"]]
        w.kills["Player 1"][a] = pack["foes"]["king"]
        self.step(w, .3)
        self.assertEqual(w.ore["Player 1"], ore)
        w.kills["Player 1"][b] = pack["foes"]["ogre"]
        self.step(w, .5)
        self.assertEqual((w.ore["Player 1"], w.ore["Player 2"]), (ore + pack["give"]["ore"], ore))
        d = design("jungle-hive")
        w, toll = table(d, (1,)), d["income"]["tolls"][0]
        self.step(w, 1)
        ore = w.ore["Player 1"]
        w.kills["Player 1"]["Zerg Zergling"] = toll["kills"]
        self.step(w, .5)
        self.assertEqual((w.ore["Player 1"], self.said(w, 1, "toll")), (max(0, ore - toll["ore"]), 1))

    def test_pattern_and_collection(self):
        """시민을 그림대로 나눠 세우면 특별 유닛. 여덟을 다 모으고 시민을 올리면 마지막 유닛이 한 번만."""
        d = design("casino-ring")
        w, put = table(d, (1,)), d["patterns"][0]["put"]
        kinds = [next(iter(r[1])) for r in d["patterns"][0]["draw"]]
        self.step(w, 2)
        def lay(short=0):
            w.units = [u for u in w.units if u.name != "Terran Civilian"]
            for i, (k, n) in enumerate(put.items()):
                w.add("Player 1", "Terran Civilian", n - (i == 1 and short), f"H1 {k}")
            self.step(w, .2)
        lay(1)
        self.assertEqual(sum(self.have(w, 1, k) for k in kinds), 0, "하나 모자라면 안 나온다")
        lay()
        self.assertEqual((sum(self.have(w, 1, k) for k in kinds), self.have(w, 1, "rider")), (1, 0))
        self.put(w, 1, "rider", 1, "H1 last")
        self.step(w, .3)
        self.assertEqual((self.have(w, 1, "queen"), self.said(w, 1, "need_own") > 0, self.have(w, 1, "rider")), (0, True, 1))
        for k in kinds:
            self.put(w, 1, k, 1, "P1 drop")
        self.put(w, 1, "rider", 2, "P1 desk")
        for k in range(2):
            self.put(w, 1, "rider", 1, "H1 last")
            self.step(w, .3)
        self.assertEqual((self.have(w, 1, "queen"), all(self.have(w, 1, k) for k in kinds)), (1, True))
        before = len(w.said["Player 1"])
        self.put(w, 1, "rider", 1, "H1 guide1")
        self.step(w, .2)
        self.assertEqual((len(w.said["Player 1"]), len(w.pick("Player 1", "Men", "H1 guide1"))), (before + 1, 0))

    def test_endless_line(self):
        """앞 적이 문을 비켜야 다음 적이 나온다. 처음에 도와주던 포탑은 정한 라운드에 사라진다."""
        d = design("sewer-spiral")
        w = table(d, (1,))
        x, y = w.plan.posts(1, "helper")[0]
        w.units.append(world.Unit("Player 12", "Zerg Sunken Colony", x * 32, y * 32, w.table))
        self.step(w, 1)
        self.assertEqual(self.have(w, 1, "helper"), 1)
        most = 0
        for _ in range(int((d["ready"] + 30) / CYCLE)):
            w.cycle()
            most = max(most, len(w.pick(FOES, "Men", "L1 r0 c0")))
        self.assertLessEqual(most, 2)
        self.assertGreater(len(w.pick(FOES, "Men")), 30)
        for _ in range(int(60 / CYCLE)):
            w.cycle()
            w.hand("Player 1", w.pick(FOES, "Men"))
        self.hold(w, d["units"]["helper"]["until"])
        self.step(w, .3)
        self.assertEqual((self.have(w, 1, "helper"), self.said(w, 1, "fade")), (0, 1))

    def test_send_and_keep(self):
        d = design("desert-fort")
        d["options"] = {"send": {"ore": 100, "at": [[11, 13], [18, 13], [47, 13], [54, 13], [18, 9], [47, 9], [32, 9]]}}
        d["upgrade"]["keep"] = 1
        d["text"].update(sent="\x07${n}\x02 보냈습니다 ${to}", received="받음", keep="\x07${name}\x02 만 남습니다")
        w = table(d, (1, 2))
        self.step(w, 1)
        self.put(w, 1, "runner", 1, "H1 send2")
        self.step(w, 1)
        start = d["income"]["start"]["ore"]
        self.assertEqual((w.ore["Player 1"], w.ore["Player 2"]), (start - 100, start + 100))
        self.put(w, 1, "runner", 1, "H1 send3")                  # 빈자리에는 안 보낸다
        self.step(w, .3)
        self.assertEqual((w.ore["Player 1"], len(w.pick("Player 1", w.plan.d["runner"]["unit"], "P1 desk"))), (start - 100, 1))
        w.ore["Player 1"] = 50
        self.put(w, 1, "runner", 1, "H1 send2")                  # 모자라면 모일 때까지 그대로
        self.step(w, .5)
        self.assertEqual(len(w.pick("Player 1", "Men", "H1 send2")), 1)
        w.ore["Player 1"] = 100
        self.step(w, .5)
        self.assertEqual((w.ore["Player 1"], len(w.pick("Player 1", "Men", "H1 send2"))), (0, 0))
        w.add("Player 1", "Terran Marine", 1, "P1 drop")
        self.step(w, .3)
        self.assertEqual((len(w.pick("Player 1", "Terran Engineering Bay")), len(w.pick("Player 1", "Terran Armory")), len(w.pick("Player 2", "Terran Armory"))), (1, 0, 1))

    def births(self, d, seats, seconds, leave=()):
        """seconds 동안 나온 적의 수. leave 의 사람은 시작하자마자 나간다."""
        w, born = table(d, seats), collections.Counter()
        add = w.add
        def count(owner, name, n, where):
            born[where.split()[0]] += n * (owner == FOES and name in {f["unit"] for f in d["foes"].values()})
            add(owner, name, n, where)
        w.add = count
        self.step(w, 1)
        for p in leave:
            w.leave(p)
        for _ in range(int(seconds / CYCLE)):
            w.cycle()
            w.hand(next(x for x in w.crew if w.alive(x)), w.pick(FOES, "Men", "L1 r0 c2"))
        return born, w

    def test_headcount(self):
        """함께 막는 길: 적의 수만 사람을 따라 는다. 나간 사람은 빼고, 죽은 사람이 아니라 남은 사람을 센다. 끄면 늘 가득 찬 수다."""
        d = design("casino-ring")
        long = d["ready"] + d["waves"][0]["seconds"]
        heads = planning.Plan(d).heads
        alone = sum(self.births(d, (1,), long)[0].values())
        for n in (4, 7):
            got, w = self.births(d, range(1, n + 1), long)
            self.assertAlmostEqual(sum(got.values()) / alone, heads[n - 1] / 100, delta=heads[n - 1] / 100 * .1)
            self.assertEqual({w.ore[x] for x in w.crew}, {w.ore["Player 1"]})
        got, w = self.births(d, range(1, 8), long, leave=(5, 6, 7))
        self.assertAlmostEqual(sum(got.values()) / alone, heads[3] / 100, delta=heads[3] / 100 * .1)
        self.assertEqual(self.said(w, 1, "fewer"), 1)
        foe = d["foes"]["larvae"]["hp"]
        self.assertEqual(planning.Plan(d).foes["larvae"]["hp"], foe)
        d["options"]["headcount"] = {"count": heads, "off": 1}
        d["text"].pop("fewer")
        self.assertEqual(set(planning.Plan(d).heads), {heads[-1]}, "끄면 몇 명이든 가득 찬 수다")

    def test_only_my_lane(self):
        """저마다 자기 길이면 있는 사람의 길에만, 몇 명이든 같은 수가 나온다. 나가면 그 길을 비운다."""
        d = design("desert-fort")
        long = d["ready"] + d["waves"][0]["seconds"]
        one, _w = self.births(d, (2,), long)
        many, _w = self.births(d, (2, 3, 6), long)
        self.assertEqual(set(one), {"L2"})
        self.assertEqual((set(many), many["L2"]), ({"L2", "L3", "L6"}, one["L2"]))
        w = table(d, (2, 3))
        self.step(w, d["ready"] + 10)
        w.leave(3)
        self.step(w, 4)
        self.assertEqual(len(w.pick(FOES, "Men", "L3 zone")), 0)
        self.assertGreater(len(w.pick(FOES, "Men", "L2 zone")), 0)

    def test_more_bosses(self):
        """보스의 체력은 그대로이고 수가 는다. 보스 건물은 한 번에 여러 채, 길을 도는 산란체는 떨어진 자리에 또 나온다."""
        d = design("frozen-factory")
        for seats, n in (((1,), 1), ((1, 2, 3, 4), 2), (range(1, 8), 3)):
            w = table(d, seats)
            self.hold(w, d["arena"]["bosses"][0]["from"])
            self.step(w, .5)
            self.assertEqual(len(w.pick(FOES, d["arena"]["bosses"][0]["unit"])), n)
        d = design("twin-shrine")
        w = table(d, range(1, 8))
        self.step(w, 1)
        need = w.plan.downs(7)
        self.assertGreater(need, 1)
        for k in range(need):
            self.assertFalse(w.ended)
            for m in d["mothers"]:
                ships = w.pick(FOES, m["unit"])
                self.assertEqual(len(ships), 1, k)
                w.hand("Player 1", ships)
            self.step(w, 1)
        self.assertEqual({v[0] for v in w.ended.values()}, {"Victory"})

    def test_kill_income_never_dries(self):
        """나올 수 있는 적을 다 잡아도 잡은 수로 받는 것이 도중에 끊기지 않는다. 앞 적이 비키면 나오는 무리도 그만큼 센다."""
        for name in EXAMPLES:
            p = planning.Plan(design(name))
            most = sum(p.pulses(i, g, max(m["count"] for m in p.levels)) * g["burst"] * max(1, len(p.doors_of(g))) for i, w in enumerate(p.waves) for g in w["groups"])
            for x in p.d["income"]["kills"]:
                if not x.get("upto"):
                    self.assertGreater(max(p.income_marks()), most - x["every"], name)
        d = design("sewer-spiral")
        w = table(d, (1, 3))
        self.step(w, 1)
        owe = lambda: w.deaths["Player 3", w.plan.slot("me", "owe coin")[1]]
        last = max(w.plan.income_marks())
        for kills in (last // 3, last // 2, last):
            before, done = owe() + self.have(w, 3, "coin"), w.kills["Player 3"]["Zerg Zergling"]
            w.kills["Player 3"]["Zerg Zergling"] = kills
            self.step(w, .2)
            self.assertEqual(owe() + self.have(w, 3, "coin") - before, kills // 15 - done // 15)
        born = collections.Counter()
        w = table(d, (1,))
        add = w.add
        def count(owner, name, n, where):
            born["foe"] += n * (owner == FOES)
            add(owner, name, n, where)
        w.add = count
        self.step(w, d["ready"] + d["waves"][0]["seconds"])
        self.assertAlmostEqual(born["foe"] / sum(w.plan.born(0, g) for g in w.plan.waves[0]["groups"]), 1, delta=.1)

    def test_every_seat(self):
        """안 적으면 일곱 자리를 모두 쓴다. 적과 골격은 8번 한 자리를 함께 쓰고, 일곱째 자리도 다른 자리와 똑같이 된다."""
        for name in EXAMPLES:
            p = planning.Plan(design(name))
            self.assertEqual((p.people, p.computers, p.foe), (7, [8], FOES), name)
            self.assertNotIn("<적>", "".join(triggers.triggers(p)), name)
        w = table(design("desert-fort"), (7,))
        self.step(w, w.plan.d["ready"] + 20)
        self.assertGreater(len(w.pick(FOES, "Men", "L7 zone")), 5)
        self.assertEqual(len(w.pick(FOES, "Men")), len(w.pick(FOES, "Men", "L7 zone")), "빈자리의 길에는 안 나온다")
        w.ore["Player 7"] = 50
        self.put(w, 7, "runner", 1, "H1 walker")
        self.step(w, .3)
        self.assertEqual((self.have(w, 7, "walker"), len(w.pick("Player 7", "Men", "P7 drop"))), (1, 1))
        w.add(FOES, "Zerg Zergling", w.plan.lose["pile"], "L7 r0 c0")
        self.step(w, .5)
        self.assertEqual(w.ended["Player 7"][0], "Defeat")

    def test_mothers_share_the_seat(self):
        """산란체가 적과 같은 자리를 써도 길을 거꾸로 돌고, 쌓인 적에는 안 낀다. 다 잡기를 세는 맵은 적을 7번으로 가른다."""
        d = design("twin-shrine")
        w = table(d, (1,))
        m = next(x for x in d["mothers"] if x.get("back"))
        ship, seen = w.pick(FOES, m["unit"])[0], []
        for _ in range(int(60 / CYCLE)):
            w.cycle()
            for i in range(w.plan.corners(m["road"] - 1)):
                b = w.places[f"L1 r{m['road'] - 1} c{i}"]
                if b[0] <= ship.x < b[2] and b[1] <= ship.y < b[3] and (not seen or seen[-1] != i):
                    seen.append(i)
        n = w.plan.corners(m["road"] - 1)
        self.assertGreater(len(seen), 4)
        self.assertTrue(all((a - b) % n == 1 for a, b in zip(seen, seen[1:])), seen)
        w = table(d, (1,))
        w.add(FOES, "Terran Marine", d["lose"]["pile"] - 1, "L1 r0 c0")
        self.step(w, 1)
        full = lambda: w.deaths[w.plan.slot(SYS, "full")]
        self.assertEqual(full(), 0)
        w.add(FOES, "Terran Marine", 1, "L1 r0 c0")
        self.step(w, 1)
        self.assertGreater(full(), 0)
        d["win"]["by"] = ["mothers", "clear"]
        p = planning.Plan({**d, "players": 6})
        self.assertEqual((p.most, p.foe), (6, "Player 7"))

    def test_upgrade_levels(self):
        """안 적으면 0~255단계. 사용자가 바란 값은 까닭을 적으면 그대로 나오고, 글도 그 값을 따른다."""
        import bake
        p = planning.Plan(design("desert-fort"))
        self.assertEqual({(x["start"], x["levels"]) for x in p.lines.values()}, {(0, 255)})
        d = design("desert-fort")
        d["upgrade"].update(levels=20, start=2)
        d["bend"].update(levels="업글은 20까지만", copy="시험")
        p, bad, _look = recipe.prepare(d)
        self.assertEqual((bad, p.common["levels"]), ([], 20))
        self.assertEqual({bake.opened(p)[1][n] for x in p.lines.values() for n in x["numbers"]}, {20})
        self.assertEqual({x["start"] for x in p.lines.values()}, {2})

    def test_annex(self):
        """강화와 버튼 건물은 터 밖의 떨어진 땅에 겹치지 않게 모이고, 프로토스 건물은 모두 파일런 곁에 있다."""
        for name in EXAMPLES:
            p = planning.Plan(design(name))
            for q in p.humans if p.lines and not p.build else ():
                rows, b = p.props(q), p.d["annex"][q - 1]
                self.assertEqual(p.dark(q), [], name)
                self.assertTrue(set(p.houses()) <= {u for u, _at in rows}, name)
                cells = [(round(x - p.stats[u]["place_w"] / 2) + i, round(y - p.stats[u]["place_h"] / 2) + j) for u, (x, y) in dict.fromkeys(rows) for i in range(p.stats[u]["place_w"]) for j in range(p.stats[u]["place_h"])]
                self.assertEqual(len(cells), len(set(cells)), name)
                self.assertTrue(all(b[0] <= x < b[2] and b[1] <= y < b[3] for x, y in cells), name)

    def test_home(self):
        """모의의 살림이 새로 풀린 유닛까지 짓고 뽑는다."""
        import base
        p = planning.Plan(army(design("jungle-hive")))

        class Hand:
            """돈이 넉넉하고 한 가지만 좋아하는 사람."""
            seat, s, ups, ore, gas = 1, .9, False, 9e5, 9e5

            def __init__(self, want):
                self.p, self.want, self.own = p, want, collections.Counter()

            def have(self):
                return self.own

            def values(self, i):
                return {"fight": {k: 9 if k == self.want else .01 for k in p.fighters}}

            def place(self, k, n):
                self.own[k] += n
        for want, race in (("judge", "protoss"), ("moth", "zerg"), ("tank", "terran")):
            c = Hand(want)
            home = base.Home(c, race)
            for _ in range(1500):
                home.step(.5, 1, .2)
            self.assertGreater(c.own[want], 0, want)                  # 아무도 안 죽어 인구가 먼저 찬다. 나오는지만 본다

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
            ("desert-fort", lambda d: d["foes"]["dog"].update(unit="Terran Marine"), "능력치와 이름은 유닛 종류마다"),
            ("desert-fort", lambda d: d["lose"].update(pile=None), "지는 길이 없습니다"),
            ("desert-fort", lambda d: d["lose"].update(lives=20), "닫힌 고리"),
            ("desert-fort", lambda d: d["win"].update(by=["boss"]) or [g.update(foe="dog") for w in d["waves"] for g in w["groups"]], "보스가 없습니다"),
            ("desert-fort", lambda d: d["win"].update(by=["last"]), "혼자일 때 끝이 안 납니다"),
            ("desert-fort", lambda d: d.update(units={k: v for k, v in d["units"].items() if k in ("tank", "spine", "trap")}, pads=[p for p in d["pads"] if p["id"] in ("tank", "spine", "trap", "medal")]), "나는 적"),
            ("desert-fort", lambda d: d["upgrade"].update(seconds=8), "바로 끝나게"),
            ("desert-fort", lambda d: d.update(annex=[]), "떨어진 땅에 사람마다"),
            ("desert-fort", lambda d: d.update(players=4), "자리를 남기지 마세요"),
            ("desert-fort", lambda d: d.update(players=8), "1~7명입니다"),
            ("casino-ring", lambda d: d["options"].update(headcount={"count": [100, 90, 80, 70, 60, 50, 40]}), "사람이 늘수록 커져야"),
            ("casino-ring", lambda d: d["text"].update(description="${limit}마리면 집니다"), "몇 명인지 몰라"),
            ("desert-fort", lambda d: d.update(annex=[]) or d["bend"].update(yard="시험") or d["field"].update(yard=[17, 27, 33, 34]), "파일런에서 멀어"),
            ("frozen-factory", lambda d: d["annex"].pop(), "annex: 사람 수"),
            ("desert-fort", lambda d: d["units"]["trap"].pop("posts"), "못 움직입니다"),
            ("desert-fort", lambda d: d["pads"][4]["later"].update(pay={"medal": 1}), "종류는 pay 와 같아야"),
            ("desert-fort", lambda d: d["income"]["packs"][0]["foes"].update(king=9), "9마리를 잡으라고"),
            ("frozen-factory", lambda d: d["units"]["digger"].update(spells={"Psionic Storm": 50}), "을 못 씁니다"),
            ("frozen-factory", lambda d: d["gift"]["pads"].pop(), "gift.pads: 사람 수"),
            ("frozen-factory", lambda d: d["arena"]["bosses"][1]["tricks"].append({"do": "dance", "every": 5}), "tricks"),
            ("casino-ring", lambda d: d["patterns"][0]["put"].update(mid=2), "값보다 적게"),
            ("jungle-hive", lambda d: d["build"]["extra"].pop("Protoss High Templar"), "쓸 유닛이 없습니다"),
            ("jungle-hive", lambda d: d["build"]["techs"]["Lockdown"].update(seconds=30), "연구는 누르면 바로"),
            ("jungle-hive", lambda d: d["units"][next(iter(d["build"]["arms"]))].update(unit="Hyperion (Battlecruiser)"), "버튼이 없습니다"),
            ("jungle-hive", lambda d: d["build"]["extra"].update({"Infested Duran": {"ore": 100}}), "버튼이 없습니다"),
            ("jungle-hive", lambda d: d["build"]["extra"].update({"Protoss Dark Archon": {"ore": 100}}), "에서 바뀝니다"),
            ("desert-fort", lambda d: d["units"]["tank"].update(unit="Gerard DuGalle (BattleCruiser)"), "게임이 막습니다"),
            ("desert-fort", lambda d: d["foes"]["dog"].update(unit="Zerg Broodling"), "저절로 죽어"),
            ("desert-fort", lambda d: d["foes"]["dog"].update(unit="Terran Siege Tank (Siege Mode)"), "못 걸어"),
            ("desert-fort", lambda d: d["foes"]["dog"].update(unit="Protoss Scarab"), "게임이 막습니다"),
            ("desert-fort", lambda d: d["waves"][0]["groups"][0].update(gap=5), "다 나오는 데"),
            ("desert-fort", lambda d: d["runner"].update(unit="Terran SCV"), "일꾼은"),
            ("desert-fort", lambda d: d["pads"][1].update(at=[12, 5]), "겹칩니다"),
            ("desert-fort", lambda d: d["text"].pop("warn"), "text.warn: 없습니다"),
            ("desert-fort", lambda d: d["text"].update(poor="모자랍니다"), "text.poor: 모르는 글"),
            ("desert-fort", lambda d: d["upgrade"].update(levels=40), "255단계까지"),
            ("desert-fort", lambda d: d["upgrade"].update(start=3), "0단계에서 시작"),
            ("desert-fort", lambda d: d["text"].update(boss="${name}이 왔다"), "받침에 맞게"),
            ("desert-fort", lambda d: d["text"].update(won="${hero} 승리"), "모르는 자리표시"),
            ("desert-fort", lambda d: d["field"]["roads"][0].update(points=[[7, 6], [20, 6], [20, 18], [7, 18]]), "60칸이 넘어야"),
            ("frozen-factory", lambda d: d["merge"].update(rules=[r for r in d["merge"]["rules"] if "bolt" not in r["needs"]]) or d["sell"]["prices"].pop("bolt"), "합치는 데도 안 쓰입니다"),
            ("frozen-factory", lambda d: d["pads"][0]["draw"].append([1, None]), "칸을 모두 더하면 9"),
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
        d["bend"]["players"] = "셋이 한다고 함"
        d["field"]["spots"], d["annex"] = d["field"]["spots"][:3], d["annex"][:3]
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
        d["income"]["packs"] = []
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
            for v in d.get("guides", []):
                v["text"] = mark(v["text"])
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
            self.text, self.rows = cli.trigger_text(), dict(__import__("bake").sections(out, cli))      # 저장본을 다시 읽은 것
            return p, cli, ground, world.load(p, cli, __import__("bake").layout(p, ground))

    def example(self, name):
        d = design(name)
        d["bend"]["copy"] = "시험"
        p, _cli, _g, make = self.bake(d)
        self.assertEqual(world.verify(p, make, full=True), [])

    def test_free_foes(self):
        """숨는 적, 크리터, 스커지로도 길을 도는 맵이 나온다."""
        d = design("desert-fort")
        d["bend"]["copy"] = "시험"
        for role, unit in (("raider", "Protoss Dark Templar"), ("bike", "Ragnasaur (Ashworld Critter)"), ("crow", "Zerg Scourge")):
            d["foes"][role]["unit"] = unit
        p, _cli, _g, make = self.bake(d)
        text = self.text
        for f in p.foes.values():
            self.assertRegex(text, rf'Create Unit[^\n]*"{re.escape(OTHER.get(f["unit"], f["unit"]))}"')
        self.assertEqual(text.count('"+Vi7"'), 1)
        self.assertEqual(world.verify(p, make), [])

    def test_free_army(self):
        """전에 못 뽑던 유닛과 못 쓰던 기술이 저장본에서 열려 있다."""
        d = army(design("jungle-hive"))
        p, _cli, _g, make = self.bake(d)
        makes, techs = self.rows["PUNI"], self.rows["PTEx"]
        for unit in ("Protoss Arbiter", "Protoss Dark Archon", "Protoss Observer", "Zerg Scourge", "Terran Dropship", "Terran Comsat Station", "Protoss Arbiter Tribunal"):
            self.assertEqual(makes[p.stats[unit]["id"]], 1, unit)
        for n, known in (("Stasis Field", 0), ("Mind Control", 0), ("Spawn Broodlings", 0), ("Defensive Matrix", 1), ("Scanner Sweep", 1)):
            i = SPELLS[n][0]
            self.assertEqual((techs[i], techs[44 * 12 + i]), (1, known), n)
        self.assertEqual(world.verify(p, make), [])

    def test_free_boss(self):
        """변수로 쓰던 유닛을 보스로 세우면 변수가 다른 칸으로 비킨다."""
        d = design("frozen-factory")
        d["bend"]["copy"] = "시험"
        d["arena"]["bosses"][0]["unit"] = "Ion Cannon"
        d["units"]["digger"].update(unit="Zerg Queen", power=None, spells={"Spawn Broodlings": 100, "Parasite": 20})
        d["units"]["digger"].pop("zap", None)
        p, _cli, _g, make = self.bake(d)
        self.assertIn('"Ion Cannon", 1, "arena_boss"', self.text)
        self.assertNotIn("Ion Cannon", {u for book in p.slots.values() for u in book.values()})
        self.assertEqual(world.verify(p, make), [])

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
                 ("desert-fort", lambda d: d["map"]["paint"].pop(3), "길로 걸어 나갈 수 있습니다"),
                 ("desert-fort", lambda d: d["field"].update(drop=[9.5, 20]), "좁거나 막혔"),
                 ("casino-ring", lambda d: d["annex"].__setitem__(0, [0, 50, 38, 55]), "못 걷는 땅에 걸칩니다|걸어서 이어집니다"),
                 ("desert-fort", lambda d: d["annex"].__setitem__(0, [1, 1, 29, 6]), "건물 땅이 터나 길"),
                 ("jungle-hive", lambda d: d["map"]["paint"].append({"how": "isom", "terrain": "Dirt", "road": 8}), "길에 건물을 지을 수")]
        for name, change, want in cases:
            with self.subTest(want):
                self.assertRegex(faults(name, change), want)


for _name in EXAMPLES:
    setattr(Maps, "test_example_" + _name.replace("-", "_"), lambda self, name=_name: self.example(name))


if __name__ == "__main__":
    os.chdir(HERE)
    unittest.main(verbosity=1)
