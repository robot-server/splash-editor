#!/usr/bin/env python3
"""square-defense 검사. SPLASH_CLI 와 SC_INSTALL 이 있어야 돈다.

트리거 글을 그대로 읽어 돌리는 작은 해석기로 결제·보상·탈락·승리를 확인한다.
게임 엔진이 아니다. 유닛이 걷고 쏘는 것은 흉내 내지 않는다.
"""
import argparse
import collections
import concurrent.futures
import json
import os
import random
import re
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import _build  # noqa: E402
import layout  # noqa: E402
import recipe  # noqa: E402,F401  (명령줄 진입점이 불러와지는지도 본다)

READY = bool(os.environ.get("SPLASH_CLI") and os.environ.get("SC_INSTALL"))


def config(*argv):
    ap = argparse.ArgumentParser()
    _build.add_options(ap)
    return _build.load(ap.parse_args(list(argv)))


class World:
    """플레이어 차례로, 위에서 아래로 트리거를 돌린다. 앉은 사람과 컴퓨터만 돈다."""

    def __init__(self, cfg, seated=(1,), seed=0):
        self.cfg, self.rng, self.seated = cfg, random.Random(seed), seated
        self.runner = cfg.roles["runner"]["unit"]
        self.units = collections.Counter({(f"Player {p}", self.runner, f"{p}-home"): 1 for p in range(1, 5)})
        self.deaths, self.ore, self.score = collections.Counter(), collections.Counter(), collections.Counter()
        self.switch, self.timer, self.elapsed = {}, 0, 0
        self.said, self.ended, self.spent = collections.defaultdict(list), {}, set()
        self.players = [f"Player {p}" for p in (*seated, 5, 6, 7, 8)]
        self.V = _build.slots(cfg)
        self.trigs = []
        for i, t in enumerate(_build.triggers(cfg)):
            head, conds, acts = re.fullmatch(
                r"Trigger\((.*?)\)\{\nConditions:\n(.*?)\nActions:\n(.*)\}", t, re.S).groups()
            acts = self.calls(acts)
            if acts[0][0] != "Wait":
                self.trigs.append((i, re.findall(r'"([^"]+)"', head), self.calls(conds), acts))

    @staticmethod
    def calls(text):
        return [(name, [a.strip().strip('"') for a in re.findall(r'"[^"]*"|[^,]+', args) if a.strip()])
                for name, args in re.findall(r"^\t([\w ]+)\((.*?)\);$", text, re.S | re.M)]

    def count(self, who, unit, where=None):
        return sum(n for (o, u, at), n in self.units.items()
                   if o == who and unit in ("Any unit", u) and where in (None, at))

    def cond(self, me, name, a):
        a = [me if x == "Current Player" else x for x in a]
        have = {"Always": lambda: None, "Bring": lambda: self.count(*a[:3]), "Command": lambda: self.count(*a[:2]),
                "Accumulate": lambda: self.ore[a[0]], "Deaths": lambda: self.deaths[a[0], a[1]],
                "Countdown Timer": lambda: self.timer, "Elapsed Time": lambda: self.elapsed,
                "Switch": lambda: self.switch.get(a[0], False)}[name]()
        if name == "Always":
            return True
        if name == "Switch":
            return have == (a[1] == "set")
        how, n = (a[1], a[2]) if name == "Accumulate" else a[-2:]
        return {"At least": have >= int(n), "At most": have <= int(n), "Exactly": have == int(n)}[how]

    def take(self, who, unit, where=None, limit=None):
        got = 0
        for key in list(self.units):
            if key[0] == who and unit in ("Any unit", key[1]) and where in (None, key[2]):
                n = self.units[key] if limit is None else min(self.units[key], limit - got)
                self.units[key] -= n; got += n
        return got

    def act(self, me, name, a):
        a = [me if x == "Current Player" else x for x in a]
        put = lambda old, how, n: {"Set To": int(n), "Add": old + int(n), "Subtract": max(0, old - int(n))}[how]
        if name == "Create Unit":
            self.units[a[0], a[1], a[3]] += int(a[2])
        elif name == "Move Unit":
            self.units[a[0], a[1], a[4]] += self.take(a[0], a[1], a[3])
        elif name == "Remove Unit":
            self.take(a[0], a[1])
        elif name == "Remove Unit At Location":
            self.take(a[0], a[1], a[3], int(a[2]))
        elif name == "Set Resources":
            self.ore[a[0]] = put(self.ore[a[0]], a[1], a[2])
        elif name == "Set Deaths":
            self.deaths[a[0], a[1]] = put(self.deaths[a[0], a[1]], a[2], a[3])
        elif name == "Set Score":
            self.score[a[0]] = put(self.score[a[0]], a[1], a[2])
        elif name == "Set Countdown Timer":
            self.timer = int(a[1])
        elif name == "Set Switch":
            self.switch[a[0]] = self.rng.random() < .5
        elif name == "Display Text Message":
            self.said[me].append(a[1])
        elif name in ("Victory", "Defeat"):
            self.ended[me] = name

    def cycle(self, n=1):
        for _ in range(n):
            for me in self.players:
                for i, owners, conds, acts in self.trigs:
                    if me in self.ended or me not in owners or (i, me) in self.spent:
                        continue
                    if all(self.cond(me, *c) for c in conds):
                        for c in acts:
                            self.act(me, *c)
                        if acts[-1][0] != "Preserve Trigger":
                            self.spent.add((i, me))

    def start(self):
        self.cycle(); self.elapsed = 5; self.cycle()
        return self

    def var(self, who, key):
        return self.deaths[who, self.V[key]]

    def kill(self, p, keep=()):
        """사람 p 의 길에 있는 적을 죽인다. 죽음 수가 오르고 유닛은 사라진다."""
        foe = f"Player {p + 4}"
        for key in list(self.units):
            if key[0] == foe and self.units[key] and key[1] not in keep:
                self.deaths[foe, key[1]] += self.units[key]; self.units[key] = 0

    def round(self, kill=(), keep=()):
        """시계를 0 으로 두고 라운드 하나를 연다. 다 나올 때까지 돌린다."""
        self.timer = 0
        for _ in range(500):
            self.cycle()
            for p in kill:
                self.kill(p, keep)
            if self.ended.keys() >= {f"Player {p}" for p in self.seated}:
                return
            if not self.var("Player 8", "left") and not self.var("Player 8", "gap"):
                break
        self.cycle(20)

    def step(self, p, pad, unit=None):
        who, unit = f"Player {p}", unit or self.runner
        at = next(k for k, n in self.units.items() if n and k[:2] == (who, unit))
        self.units[at] -= 1; self.units[who, unit, f"{p}-{pad}"] += 1
        self.cycle(2)


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class Rules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = config()

    def world(self, *seated, **kw):
        return World(self.cfg, seated or (1,), **kw).start()

    def test_shop_charges_once_and_respects_money_and_cap(self):
        w = self.world(2)
        for i, d in enumerate(self.cfg.shop.values(), 1):
            w.ore["Player 2"] = d["price"]
            w.step(2, f"shop{i}")
            self.assertEqual((w.ore["Player 2"], w.count("Player 2", d["unit"], "2-enlist")), (0, 1))
            self.assertEqual(w.count("Player 2", w.runner, "2-home"), 1)
            w.step(2, f"shop{i}")                           # 돈이 없으면 아무 일도 없다
            self.assertEqual(w.count("Player 2", d["unit"]), 1)
        w.ore["Player 2"] = 99999
        for _ in range(self.cfg.rules["unit_cap"]):
            w.step(2, "shop1")
        self.assertEqual(w.var("Player 2", "owned"), self.cfg.rules["unit_cap"])
        self.assertEqual(sum(w.count("Player 2", d["unit"]) for d in self.cfg.shop.values()), self.cfg.rules["unit_cap"])

    def test_retire_refunds_and_frees_a_slot(self):
        w = self.world()
        role, d = next(iter(self.cfg.shop.items()))
        w.ore["Player 1"] = d["price"]
        w.step(1, "shop1"); w.step(1, "retire", d["unit"])
        self.assertEqual((w.ore["Player 1"], w.count("Player 1", d["unit"]), w.var("Player 1", "owned")),
                         (self.cfg.refund(role), 0, 0))
        self.assertLess(self.cfg.refund(role), d["price"])

    def test_luck_once_per_round_and_every_outcome(self):
        luck, seen = self.cfg.rules["luck"], collections.Counter()
        w = self.world()
        for _ in range(400):
            w.deaths["Player 1", w.V["luck"]] = 0
            w.ore["Player 1"], before = luck["price"], w.count("Player 1", self.cfg.roles["elite"]["unit"])
            w.step(1, "luck")
            got = "elite" if w.count("Player 1", self.cfg.roles["elite"]["unit"]) > before else w.ore["Player 1"]
            seen[got] += 1
            held = w.ore["Player 1"] = luck["price"]
            w.step(1, "luck")                               # 같은 라운드의 두 번째는 막힌다
            self.assertEqual(w.ore["Player 1"], held)
        self.assertEqual(set(seen), set(luck["outcomes"]))
        for gift, n in collections.Counter(luck["outcomes"]).items():
            self.assertAlmostEqual(seen[gift] / 400, n / 8, delta=.09)

    def test_interest_and_round_pay(self):
        it, pay = self.cfg.rules["interest"], self.cfg.rules["round_ore"]
        for have in (0, 99, 100, 250, 5000):
            w = self.world()
            w.ore["Player 1"] = have
            w.timer = 0; w.cycle(3)
            self.assertEqual(w.ore["Player 1"], have + pay + min(it["max"], have // it["per"] * it["ore"]))

    def test_kill_pays_owner_only(self):
        w = self.world(1, 3)
        w.round(kill=(3,))
        foe, n = self.cfg.rules["rounds"][0][0]
        gain = w.ore["Player 3"] - w.ore["Player 1"]
        w.cycle(20)
        self.assertEqual(w.ore["Player 3"] - w.ore["Player 1"], n * self.cfg.rules["foes"][foe]["ore"])
        self.assertGreater(gain, 0)
        self.assertEqual((w.score["Player 3"], w.score["Player 1"]), (0, n))

    def test_empty_seats_get_no_foes(self):
        w = self.world(3)
        w.round()
        self.assertGreater(w.count("Player 7", "Any unit"), 0)
        for p in (1, 2, 4):
            self.assertEqual(w.count(f"Player {p + 4}", "Any unit") + w.count(f"Player {p}", "Any unit"), 0)

    def test_every_round_spawns_what_the_table_says(self):
        for seated in ((1,), (1, 2, 3, 4)):
            w, last = self.world(*seated), len(self.cfg.rules["rounds"])
            for n, wave in enumerate(self.cfg.rules["rounds"], 1):
                got = collections.Counter()
                w.timer = 0
                for _ in range(500):
                    before = {p: w.units.copy() for p in seated}
                    w.cycle()
                    for p in seated:
                        for foe, _c in wave:
                            u = self.cfg.rules["foes"][foe]["unit"]
                            got[p, foe] += w.count(f"Player {p + 4}", u) - sum(
                                k for (o, x, _a), k in before[p].items() if o == f"Player {p + 4}" and x == u)
                    for p in seated:
                        w.kill(p)
                    if not w.var("Player 8", "left") and not w.var("Player 8", "gap"):
                        break
                self.assertEqual(got, {(p, f): c for p in seated for f, c in wave}, n)
            w.cycle(5)
            self.assertEqual(w.ended, {f"Player {p}": "Victory" for p in seated}, last)

    def test_stack_limit_knocks_out_only_that_player(self):
        w = self.world(1, 2)
        w.round(kill=(2,)); w.round(kill=(2,))
        self.assertEqual(w.ended, {"Player 1": "Defeat"})
        self.assertEqual(w.count("Player 5", "Any unit"), 0)
        for _ in self.cfg.rules["rounds"][2:]:
            w.round(kill=(2,))
        w.cycle(5)
        self.assertEqual(w.ended["Player 2"], "Victory")

    def test_boss_left_alive_loses_even_in_the_last_round(self):
        rounds, foes = self.cfg.rules["rounds"], self.cfg.rules["foes"]
        for n in range(1, len(rounds) + 1):
            if not (boss := self.cfg.boss_of(n)):
                continue
            w = self.world(1, 2)
            for _ in rounds[:n - 1]:
                w.round(kill=(1, 2))
            w.round(kill=(1,)); w.kill(2, keep=(foes[boss]["unit"],)); w.cycle(3)
            self.assertNotIn("Player 2", w.ended)
            w.timer = 0; w.cycle(3)
            self.assertEqual(w.ended["Player 2"], "Defeat")
            self.assertEqual(w.ended.get("Player 1"), "Victory" if n == len(rounds) else None)

    def test_no_eud_and_owner_of_waits(self):
        for t in _build.triggers(self.cfg):
            self.assertNotRegex(t, r"Memory|EUD|0x")
            if "Wait(" in t:
                self.assertTrue(t.startswith('Trigger("Player 8")'))

    def test_bad_swaps_are_refused(self):
        for item in ("rifle=Terran Firebat", "rifle=Terran Medic", "cannon=Protoss Carrier", "cannon=Terran Ghost",
                     "small1=Protoss Dark Templar", "runner=Zerg Overlord", "small1=Terran Bunker", "nobody=Terran Marine"):
            with self.assertRaises(_build.CliError, msg=item):
                config("--unit", item)


def read_chk(cli, path):
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "m.chk")
        cli.run("chk", path, out)
        with open(out, "rb") as f:
            raw = f.read()
    sec, pos = {}, 0
    while pos + 8 <= len(raw):
        tag, n = struct.unpack_from("<4si", raw, pos)
        sec[tag.decode("latin1")] = raw[pos + 8:pos + 8 + n]; pos += 8 + n
    return sec


def strings_of(cli, path):
    sec = read_chk(cli, path)
    return b"\n".join(v for k, v in sec.items() if k.startswith("STR")).decode("utf-8", "replace")


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class Map(unittest.TestCase):
    """맵을 두 장 만든다: 기본, 그리고 글과 유닛을 바꾼 것."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.cfg = config()
        with open(os.path.join(_build.DATA, "theme.json"), encoding="utf-8") as f:
            theme = json.load(f)
        theme["title"], theme["forces"] = "바뀐 제목", ["가팀", "나팀"]
        theme["names"] = {k: f"새이름{i}" for i, k in enumerate(theme["names"])}
        cls.theme = os.path.join(cls.dir.name, "t.json")
        with open(cls.theme, "w", encoding="utf-8") as f:
            json.dump(theme, f, ensure_ascii=False)
        cls.other = config("--theme", cls.theme, "--unit", "cannon=Protoss Dragoon", "--unit", "walker=Terran Vulture",
                           "--unit", "large1=Protoss Reaver", "--unit", "rifle=Zerg Hydralisk", "--unit", "medium1=Zerg Lurker")
        with concurrent.futures.ThreadPoolExecutor(2) as pool:      # CLI 를 부르는 시간이 거의 다라 나란히 만든다
            cls.a, cls.b = pool.map(lambda x: _build.build(x[0], os.path.join(cls.dir.name, x[1])),
                                    [(cls.cfg, "a.scx"), (cls.other, "b.scx")])

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def test_roundtrip(self):
        self.assertTrue(self.a.roundtrip() and self.b.roundtrip())

    def test_hill_is_flat_and_cut_off_from_the_road(self):
        cli, sc = self.a, layout.scmap
        props, tiles = sc.tileset_tiles(cli, layout.TILESET), cli.tiles(0, 0, layout.WIDTH, layout.HEIGHT)
        grid = sc.walk_grid(cli, layout.TILESET, 0, 0, layout.WIDTH, layout.HEIGHT)
        near = lambda p, xy: sc.nearest_walkable(grid, *(int(v * 4) for v in layout.spot(p, *xy)), 3)
        road = [near(1, layout.WAY[0])]
        for p in range(1, 5):
            for l, t, r, b in layout.HILL:
                for x in range(l, r):
                    for y in range(t, b):
                        X, Y = layout.spot(p, x + .5, y + .5)
                        tile = props[tiles[int(Y)][int(X)]]
                        self.assertTrue(tile[4] == 0xFFFF and tile[0] >= 1, (p, x, y))
            way = [near(p, q) for q in layout.WAY]
            self.assertTrue(all(sc.walk_reachable(grid, way[0], q) for q in way))
            self.assertTrue(sc.walk_reachable(grid, near(p, (18, 13)), near(p, (14, 28))))
            self.assertTrue(sc.walk_reachable(grid, near(p, (18, 13)), near(p, (40, 15))))
            for spot in ((18, 13), (59, 13)):               # 언덕과 가게는 길로 이어지지 않는다
                self.assertFalse(sc.walk_reachable(grid, way[0], near(p, spot)))
            self.assertFalse(sc.walk_reachable(grid, near(p, (18, 13)), near(p, (59, 13))))
            if p > 1:
                self.assertFalse(sc.walk_reachable(grid, road[0], way[0]))

    def test_weapons_and_health(self):
        for cfg, cli in ((self.cfg, self.a), (self.other, self.b)):
            u = read_chk(cli, cli.path)["UNIx"]
            hp = lambda unit: struct.unpack_from("<I", u, 228 + cfg.stats[unit]["id"] * 4)[0] / 256
            for f in cfg.rules["foes"].values():
                self.assertEqual(hp(f["unit"]), f["hp"])
            for w, pair in _build.weapon_table(cfg).items():
                base = 228 * 16
                self.assertEqual((struct.unpack_from("<H", u, base + w * 2)[0],
                                  struct.unpack_from("<H", u, base + 260 + w * 2)[0]), pair)

    def test_swap_leaves_nothing_behind(self):
        text, trig = strings_of(self.b, self.b.path), self.b.trigger_text()
        for name in self.cfg.theme["names"].values():
            self.assertEqual(text.count(name), 0, name)
        units = lambda c: {d["unit"] for d in (*c.guns.values(), *c.rules["foes"].values())}
        gone = units(self.cfg) - units(self.other)
        self.assertGreaterEqual(len(gone), 3)
        for unit in gone:
            self.assertEqual(trig.count(f'"{unit}"'), 0, unit)
            self.assertEqual(sum(u.get("type") == unit or u.get("name") == unit for u in self.b.units()), 0, unit)
        for d in self.other.shop.values():
            self.assertGreater(trig.count(f'"{d["unit"]}"'), 0)


if __name__ == "__main__":
    unittest.main()
