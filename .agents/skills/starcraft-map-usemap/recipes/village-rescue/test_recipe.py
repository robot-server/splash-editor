#!/usr/bin/env python3
"""배운 맵 없이 도는 검사: python3 test_recipe.py [시험 이름]   (SPLASH_CLI, SC_INSTALL 필요)

예시로 맵을 만들어 저장된 것을 다시 읽고, 규칙은 trigger_run 으로 한 판을 따라가 본다. 일부러 망친 설계가 거절되는지도 본다.
"""
import copy
import functools
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import balance   # noqa: E402
import design as D   # noqa: E402
import recipe    # noqa: E402
import rules     # noqa: E402
import scmap     # noqa: E402
import terrain   # noqa: E402
import trigger_run as T   # noqa: E402
sys.path.insert(0, D.SCRIPTS)
import check_buttons   # noqa: E402
import check_map   # noqa: E402
import compare_maps   # noqa: E402

os.environ.setdefault("SPLASH_SEED", "7")
EXAMPLES = sorted(n[:-5] for n in os.listdir(os.path.join(HERE, "examples")) if n.endswith(".json"))
STATS = D.unit_stats()
FOLDER = tempfile.TemporaryDirectory()
_made = {}


def file(name):
    return os.path.join(HERE, "examples", name + ".json")


def example(name):
    return D.load(file(name))


def made(name):
    """예시로 만든 맵. 여러 시험이 함께 쓴다. 난이도는 Balance 시험이 따로 잰다."""
    if name not in _made:
        path = os.path.join(FOLDER.name, name + ".scx")
        recipe.build(path, example(name), STATS, measured=True, origin=file(name))
        _made[name] = path
    return _made[name]


def boxes_of(path):
    out = {}
    for line in scmap.Cli(path).run("location", "list", path).splitlines():
        m = re.match(r"\s*\d+\s+\((\d+),\s*(\d+)\) - \((\d+),\s*(\d+)\)\s+\S+\s+(.*)", line)
        if m:
            out[m[5].strip()] = [int(m[i]) for i in range(1, 5)]
    return out


class Table:
    """시험용 한 판. 만든 맵의 유닛과 로케이션으로 시작한다."""

    def __init__(self, name, players=(1, 2), change=None):
        self.d = example(name)
        if change:
            change(self.d)
        self.slot, self.size = rules.slots(self.d, STATS), self.d["party"]["size"]
        self.hall = {z["id"]: f"arena {z['arena']}" for z in [*self.d["zones"], *self.d["villages"]]}
        path = made(name)
        self.g = T.Game(rules.triggers(self.d, STATS, self.slot), boxes_of(path), STATS, list(players))
        for u in scmap.Cli(path).units():
            if u["owner"] in (7, 8) and u["type_name"] != "Start Location":
                self.g.add(u["owner"], u["type_name"], u["x"], u["y"], recipe.HURT)
        self.g.step(2)

    def my(self, p, key):
        return self.g.deaths[p, self.slot["my " + key]]

    def our(self, key):
        return self.g.deaths[8, self.slot["our " + key]]

    def token(self, p):
        return self.g.find(p, self.d["token"])[0]

    def go(self, p, where, steps=2):
        self.g.put(self.token(p), where)
        self.g.step(steps)

    def pick(self, p, *ids):
        for c in ids:
            self.go(p, f"pad {c}")
        self.g.step(2)

    def wait(self, seconds):
        self.g.step(round(seconds * rules.CPS) + 2)

    def zone(self, arena=None):
        """가장 쉬운 지역. arena 를 주면 그 싸움터를 쓰는 지역."""
        return min((z for z in self.d["zones"] if arena in (None, z["arena"])), key=lambda z: z["level"])

    def village(self, test=lambda v: True):
        return next((v for v in self.d["villages"] if test(v)), None)

    def meet(self, p, zone, k=0):
        """zone 의 k 번째 무리에 부딪친다."""
        self.wait(rules.CALM)
        mark = self.d["foes"][zone["packs"][k]["mark"]]["unit"]
        foe = self.g.find(8, mark, f"zone {zone['id']}")[0]
        t = self.token(p)
        t[2], t[3] = foe[2], foe[3]
        self.g.step(1)

    def clear(self, by, where):
        """싸움터의 적을 다 잡는다. 다시 일어나거나 나중에 불려 온 것까지."""
        for _ in range(3):
            for u in self.g.find(8, "Men", where):
                self.g.kill(u, by)
            self.g.step(1)

    def touch(self, p, v, steps=3):
        self.wait(rules.CALM)
        self.go(p, f"lair {v['id']}", steps)

    def rescue(self, p, v):
        self.touch(p, v)
        self.clear(p, self.hall[v["id"]])
        self.wait(2)

    def lose(self, p, where):
        for u in self.heroes(p, where):
            self.g.kill(u)
        self.wait(1)

    def heroes(self, p, where):
        return [u for u in self.g.find(p, "Men", where) if u[1] != self.d["token"]]

    def before(self, v):
        """v 를 구하기 전에 구해야 하는 마을들을 구한다."""
        chain = D.order(self.d)
        for vid in chain[:chain.index(v["id"])]:
            self.rescue(self.g.players[0], self.village(lambda w: w["id"] == vid))

    def promote(self, p):
        """승급을 모두 한다. 경험치와 골드는 딱 맞게 준다."""
        for n, up in enumerate(self.d["promote"], 1):
            for order in D.orders(self.d):
                self.g.score[p], self.g.ore[p] = up["exp"], up["gold"]
                self.go(p, f"promote {n} {order}")

    def finish(self, players):
        """마을을 모두 구하고, 마지막 싸움이 있으면 그 앞까지 간다."""
        for vid in D.order(self.d):
            self.rescue(players[0], self.village(lambda v: v["id"] == vid))
        if self.d.get("final"):
            for p in players:
                self.promote(p)
            self.enter_final(players[0])

    def enter_final(self, p):
        self.wait(rules.CALM)
        self.go(p, "portal")
        self.wait(self.d["final"]["gather"] + 1)

    def win(self, players):
        self.finish(players)
        if self.d.get("final"):
            self.wait(4)
            self.clear(players[0], "final")
        self.wait(rules.READ + 3)


def leavers(test):
    """나가는 사람(P1 과 그 뒤)과, 나간 칸의 옛 값이 남는지 사라지는지를 모두 본다."""
    @functools.wraps(test)
    def run(self):
        for gone, stay in ((2, 1), (1, 2)):
            for forget in (False, True):
                with self.subTest(gone=gone, forget=forget):
                    test(self, gone, stay, forget)
    return run


class Rules:
    """어느 설계든 지켜야 하는 흐름. 아래에서 예시마다 한 벌씩 돌린다."""
    NAME = ""

    def table(self, players=(1, 2), change=None):
        t = Table(self.NAME, players, change)
        ids = [c["id"] for c in t.d["classes"]]
        for n, p in enumerate(players):
            t.pick(p, *ids[t.size * n:t.size * (n + 1)])
        return t

    def need(self, thing):
        """이 설계에 그 칸이 없으면 건너뛴다."""
        if not thing:
            self.skipTest("이 예시에는 없다")
        return thing

    def test_pick(self):
        t = Table(self.NAME)
        ids = [c["id"] for c in t.d["classes"]]
        t.pick(1, *ids[:t.size - 1])
        self.assertEqual(t.my(1, "state"), rules.CHOOSE)
        t.pick(1, ids[t.size - 1])
        t.pick(2, ids[0])
        self.assertEqual(t.my(2, "first"), 0, "이미 고른 영웅은 못 고른다")
        self.assertEqual(t.my(1, "state"), rules.FIELD)
        self.assertEqual(len(t.heroes(1, "room 1")), t.size)
        self.assertTrue(t.g.find(1, t.d["token"], "inn home"))
        mine = {u for c in t.d["classes"][:t.size] for u in D.tools_of(t.d, STATS, c)}
        self.assertEqual({u[1] for u in t.g.find(1, "Buildings")}, mine)
        self.assertFalse(t.g.find(7, "Any unit", "room 1"), "안 쓰는 강화 건물은 치운다")
        t.pick(2, *ids[t.size:2 * t.size])
        self.assertEqual(t.my(2, "state"), rules.FIELD)

    def test_points_by_kind(self):
        """레벨이 오르면 데리고 있는 계열 수만큼 강화 점수를 받고, 한 번 받은 레벨은 다시 안 준다."""
        d = example(self.NAME)
        for turn in range(3):
            cs = d["classes"][turn:] + d["classes"][:turn]
            team = cs[:d["party"]["size"]]
            points = len({D.upgrades_of(STATS, c) for c in team})
            t = Table(self.NAME, (1,))
            t.pick(1, *[c["id"] for c in team])
            self.assertEqual(t.my(1, "points"), points)
            for score in (d["growth"]["levels"][2], 0, d["growth"]["levels"][2]):
                t.g.score[1] = score
                t.g.step(2)
            self.assertEqual(t.g.gas[1], 3 * points)

    def test_battle_and_win(self):
        t = self.table()
        z = t.zone()
        a, many = t.hall[z["id"]], sum(n for _, n in z["packs"][0]["group"])
        t.meet(1, z)
        self.assertEqual(t.my(1, "state"), rules.BATTLE)
        self.assertEqual((len(t.heroes(1, a)), len(t.g.find(8, "Men", a))), (t.size, many))
        self.assertFalse(t.g.find(1, t.d["token"]), "싸우는 동안 표식은 맡겨 둔다")
        at = t.g.find(7, t.d["token"])[0][2:4]
        # 같은 싸움터는 함께 쓴다. 둘째 사람이 다른 무리에 닿으면 적도 영웅도 합쳐진다
        t.meet(2, z)
        self.assertEqual(len(t.g.find(8, "Men", a)), 2 * many)
        t.clear(1, a)
        t.wait(2)
        for p in (1, 2):
            self.assertEqual((t.my(p, "state"), t.g.ore[p]), (rules.FIELD, z["packs"][0]["gold"]))
            self.assertEqual((len(t.heroes(p, f"room {p}")), len(t.g.find(p, t.d["token"]))), (t.size, 1))
        self.assertEqual(t.token(1)[2:4], at, "이기면 싸우던 자리로 돌아온다")
        self.assertGreater(t.g.score[1], 0)

    def test_arenas_apart(self):
        """싸움터가 여럿이면 서로 끼어들지 않는다."""
        d = example(self.NAME)
        halls = list(dict.fromkeys(z["arena"] for z in d["zones"]))
        self.need(len(halls) > 1)
        t = self.table()
        x, y = t.zone(halls[0]), t.zone(halls[1])
        t.meet(1, x)
        t.meet(2, y)
        t.clear(1, t.hall[x["id"]])
        t.wait(2)
        self.assertEqual([t.my(p, "state") for p in (1, 2)], [rules.FIELD, rules.BATTLE])
        self.assertTrue(t.g.find(8, "Men", t.hall[y["id"]]))
        t.lose(2, t.hall[y["id"]])
        t.wait(1)
        self.assertEqual(t.my(2, "state"), rules.FIELD)
        self.assertFalse(t.g.find(8, "Men", t.hall[y["id"]]), "아무도 없는 싸움터는 비운다")

    def test_sides(self):
        """적이 설계에 적은 쪽에서 나온다."""
        t = self.table()
        z = max(t.d["zones"], key=lambda z: sum(n for _, n in z["packs"][0]["group"]))
        t.meet(1, z)
        a = t.hall[z["id"]]
        many = sum(n for _, n in z["packs"][0]["group"])
        got = [len(t.g.find(8, "Men", f"{a} foes {n}")) for n in range(1, len(D.fields(t.d)[a]["foes"]) + 1)]
        self.assertTrue(all(got[:many]), got)

    def test_fall_lose_heal(self):
        t = self.table()
        z, fall = t.zone(), t.d["fall"]
        a = t.hall[z["id"]]
        t.g.score[1] = 1000
        t.meet(1, z)
        t.wait(1.5)
        t.g.kill(t.heroes(1, a)[0])
        t.g.step(2)
        self.assertEqual(t.g.score[1], 1000 - fall["exp"])
        if t.size > 1:
            self.assertEqual([u[4] for u in t.heroes(1, "room 1")], [fall["hp"]])
            self.assertEqual(t.my(1, "state"), rules.BATTLE, "하나가 남아 있으면 싸움은 이어진다")
        t.lose(1, a)
        self.assertEqual(t.my(1, "state"), rules.FIELD)
        self.assertTrue(t.g.find(1, t.d["token"], "inn home"), "지면 마지막으로 쉰 마을로 간다")
        self.assertEqual([u[4] for u in t.heroes(1, "room 1")], [100] * t.size, "마을에 서면 낫는다")
        self.assertFalse(t.g.find(8, "Men", a), "남은 적이 다음 싸움에 끼지 않는다")
        self.assertEqual(t.my(2, "state"), rules.FIELD)

    def test_boss(self):
        for v in [v for v in example(self.NAME)["villages"] if "gate" not in v]:
            t = self.table()
            a, unit = t.hall[v["id"]], v["boss"]["unit"]
            t.before(v) if v["id"] != D.order(t.d)[0] and any("gate" in w for w in t.d["villages"]) else None
            t.touch(1, v)
            both = [rules.BATTLE] * 2 if v["boss"].get("call", "모두") == "모두" else [rules.BATTLE, rules.FIELD]
            self.assertEqual([t.my(p, "state") for p in (1, 2)], both, "boss.call 에 맞는 사람만 들어간다")
            self.assertEqual(len(t.g.find(8, unit, a)), 1)
            self.assertEqual(len(t.g.find(8, "Men", a)), 1 + sum(n for _, n in v.get("escort", [])))
            # 모두 지면 보스가 제자리로 돌아간다
            t.wait(1.5)
            for p in (1, 2):
                t.lose(p, a)
            t.wait(1)
            self.assertEqual(len(t.g.find(8, unit, f"lair {v['id']}")), 1)
            self.assertFalse(t.g.find(8, "Men", a))
            self.assertEqual((t.our("boss"), t.our(f"busy {v['arena']}")), (0, 0))
            # 다시 잡으면 마을이 살아난다
            gold, exp, saved = t.g.ore[2], t.g.score[2], t.our("saved")
            t.rescue(1, v)
            self.assertEqual((t.our(f"saved {v['id']}"), t.our("saved")), (1, saved + 1))
            self.assertEqual((t.g.ore[2] - gold, t.g.score[2] - exp), (v["gold"], v["exp"]), "싸우지 않은 사람도 받는다")
            self.assertTrue(all(u[4] == 100 for u in t.g.find(7, "Buildings", f"town {v['id']}") if u[1] != t.d.get("gate_unit")))
            t.go(1, f"inn {v['id']}")
            self.assertEqual(t.my(1, "save"), t.d["villages"].index(v) + 1 if v in t.d["villages"] else None)

    def test_gates_open(self):
        """문은 적은 마을을 다 구해야 열리고, 열리기 전에는 그 보스를 가리키지 않는다."""
        gated = self.need([v for v in example(self.NAME)["villages"] if "gate" in v])
        t = self.table()
        for v in gated:
            rows = [x for x in t.g.rows if ("Minimap Ping", [f"lair {v['id']}"]) in x["do"]]
            self.assertIn(len(v["gate"]["after"]) + 1, [len(x["if"]) for x in rows])
        for vid in D.order(t.d):
            for w in gated:
                shut = not set(w["gate"]["after"]) <= {v["id"] for v in t.d["villages"] if t.our(f"saved {v['id']}")}
                self.assertEqual(bool(t.g.find(7, t.d["gate_unit"], f"gate {w['id']}")), shut, w["id"])
            t.rescue(1, t.village(lambda v: v["id"] == vid))

    # --- 보스의 요령 ---

    def trick(self, do):
        v = self.need(next((v for v in example(self.NAME)["villages"] if D.trick(v["boss"], do)), None))
        t = self.table()
        if any("gate" in w for w in t.d["villages"]):
            t.before(v)
        t.touch(1, v)
        return t, v, t.hall[v["id"]], D.trick(v["boss"], do)

    def test_rise(self):
        t, v, a, trick = self.trick("rise")
        for u in t.g.find(8, "Men", a):
            t.g.kill(u, 1)
        t.g.step(1)
        self.assertEqual([u[4] for u in t.g.find(8, v["boss"]["unit"], a)], [trick["hp"]])
        self.assertEqual(len(t.g.find(8, "Men", a)), 1 + sum(n for _, n in trick.get("group", [])))
        self.assertEqual(t.our(f"saved {v['id']}"), 0)
        t.g.step(1)
        self.assertEqual(t.my(1, "state"), rules.BATTLE)
        for u in t.g.find(8, "Men", a):
            t.g.kill(u, 1)
        t.g.step(2)
        self.assertEqual(t.our(f"saved {v['id']}"), 1, "두 번째에는 정말 쓰러진다")

    def test_summon(self):
        t, v, a, trick = self.trick("summon")
        start, each = len(t.g.find(8, "Men", a)), sum(n for _, n in trick["group"])
        t.wait(trick["every"] * trick["times"] + 1)
        self.assertEqual(len(t.g.find(8, "Men", a)), start + each * trick["times"])
        t.wait(trick["every"] + 1)
        self.assertEqual(len(t.g.find(8, "Men", a)), start + each * trick["times"], "적은 횟수만 부른다")

    def test_guard(self):
        t, v, a, _ = self.trick("guard")
        t.g.step(1)
        boss = t.g.find(8, v["boss"]["unit"], a)[0]
        self.assertTrue(boss[5], "부하가 있으면 안 맞는다")
        for u in t.g.find(8, "Men", a):
            if u is not boss:
                t.g.kill(u, 1)
        t.g.step(1)
        self.assertFalse(boss[5])

    def test_leap(self):
        t, v, a, trick = self.trick("leap")
        boss, hero = t.g.find(8, v["boss"]["unit"], a)[0], t.heroes(1, a)[0]
        box = t.g.boxes[a]
        for spot in ((box[0] + 40, box[1] + 40), (box[2] - 40, box[3] - 40)):
            hero[2:4] = spot
            for u in t.heroes(1, a) + t.heroes(2, a):
                u[2:4] = spot
            t.wait(trick["every"] + 1)
            self.assertLess(abs(boss[2] - spot[0]) + abs(boss[3] - spot[1]), 100, "사람 옆으로 옮겨 온다")

    # --- 마을이 주는 것과 가게 ---

    def test_gives(self):
        d = example(self.NAME)
        self.need(any(v.get("gives") for v in d["villages"]))
        t = self.table((1,))
        for vid in D.order(d):
            v = t.village(lambda w: w["id"] == vid)
            men, levels, lights = len(t.heroes(1, "Anywhere")), t.g.gas[1], len(t.g.find(1, "Map Revealer"))
            t.g.score[1] = 0                                 # 레벨이 올라 받는 점수가 섞이지 않게
            t.touch(1, v)
            for u in t.g.find(8, "Men", t.hall[vid]):
                t.g.kill(u)
            t.g.step(1)
            t.clear(None, t.hall[vid])
            t.wait(2)
            up = sum(1 for r in t.g.rows if r["do"][0][0] == "Set Resources" and 1 in r["gone"] and any(c[0] == "Score" for c in r["if"])) * t.my(1, "points")
            points = sum(g["n"] for g in D.gives(v, "points"))
            self.assertEqual(len(t.heroes(1, "Anywhere")) - men, len(D.gives(v, "mate")))
            self.assertEqual(len(t.g.find(1, "Map Revealer")) - lights, (len(d["villages"]) - 1) * len(D.gives(v, "watch")))
            t.base = getattr(t, "base", 0) + points
            self.assertEqual(t.g.gas[1], up + t.base, vid)
            if D.gives(v, "salve"):
                t.meet(1, t.zone())
                t.wait(1.5)
                a = t.hall[t.zone()["id"]]
                t.g.score[1] = 0
                for u in t.heroes(1, a):
                    u[4] = 30
                t.clear(1, a)
                t.wait(1)
                self.assertEqual({u[4] for u in t.heroes(1, "room 1")}, {100}, "작은 싸움에서 이기면 낫는다")
                t.go(1, "inn home")                          # 무리 옆에 서 있으면 다시 부딪친다

    def test_mate_comes_back(self):
        """동료도 쓰러지면 대기실로 돌아온다."""
        v = self.need(next((v for v in example(self.NAME)["villages"] if D.gives(v, "mate")), None))
        t = self.table((1,))
        t.before(v)
        t.rescue(1, v)
        unit = t.d["mates"][D.gives(v, "mate")[0]["id"]]["unit"]
        t.meet(1, t.zone())
        t.wait(1.5)
        t.g.kill(t.g.find(1, unit)[0])
        t.g.step(2)
        self.assertEqual([u[4] for u in t.g.find(1, unit, "room 1")], [t.d["fall"]["hp"]])

    def test_promote(self):
        d = example(self.NAME)
        self.need(d["promote"])
        t = self.table((1,))
        for vid in D.order(d):
            t.rescue(1, t.village(lambda v: v["id"] == vid))
        for n, up in enumerate(d["promote"], 1):
            for k, order in enumerate(D.orders(d)):
                stages = [s["unit"] for s in d["classes"][k]["stages"]]
                t.g.score[1], t.g.ore[1] = up["exp"], up["gold"] - 1
                t.go(1, f"promote {n} {order}")
                self.assertTrue(t.g.find(1, stages[min(n, len(stages)) - 1]), "골드가 모자라면 그대로다")
                t.g.score[1], t.g.ore[1] = up["exp"], up["gold"]
                t.go(1, f"promote {n} {order}")
                self.assertTrue(t.g.find(1, stages[min(n, len(stages) - 1)]))
                self.assertEqual(t.g.ore[1], 0 if n < len(stages) else up["gold"], "더 올라갈 모습이 없으면 돈을 안 받는다")
        self.assertEqual(len(t.heroes(1, "Anywhere")), t.size + sum(len(D.gives(v, "mate")) for v in d["villages"]))

    def test_forge(self):
        d = example(self.NAME)
        shop = self.need(d.get("options", {}).get("forge"))
        t = self.table((1,))
        t.go(1, "forge", 5)
        self.assertEqual(t.g.gas[1], 0, "마을을 구하기 전에는 안 판다")
        t.before(t.village(lambda v: v["id"] == shop["village"]))
        t.rescue(1, t.village(lambda v: v["id"] == shop["village"]))
        t.go(1, "inn home")
        gas, t.g.ore[1] = t.g.gas[1], 2 * shop["price"] + 5
        t.go(1, "forge", 200)
        self.assertEqual((t.g.ore[1], t.g.gas[1]), (5, gas + 2 * shop["points"]))

    def test_charm(self):
        shop = self.need(example(self.NAME).get("options", {}).get("charm"))
        t = self.table((1,))
        v = t.village(lambda v: v["id"] == shop["village"])
        t.before(v)
        t.rescue(1, v)
        t.go(1, "inn home")
        t.g.ore[1] = shop["max"] * shop["price"] + 30
        t.go(1, "charm", 200)
        self.assertEqual((t.my(1, "charm"), t.g.ore[1]), (shop["max"], 30))
        a = t.hall[t.zone()["id"]]
        t.meet(1, t.zone())
        t.wait(1.5)
        t.g.kill(t.heroes(1, a)[0])
        t.g.step(2)
        self.assertEqual((len(t.heroes(1, a)), t.my(1, "charm")), (t.size - 1, shop["max"]), "작은 싸움에서는 닳지 않는다")
        t.clear(1, a)
        t.wait(5)
        w = t.village(lambda w: w["id"] != v["id"] and set(w.get("gate", {}).get("after", [])) <= {v["id"]})
        t.touch(1, w)
        t.g.kill(t.heroes(1, t.hall[w["id"]])[0])
        t.g.step(2)
        self.assertEqual((len(t.heroes(1, t.hall[w["id"]])), t.my(1, "charm")), (t.size, shop["max"] - 1), "보스와 싸울 때는 그 자리에서 살아난다")

    # --- 끝맺음 ---

    def test_any_seat(self):
        """P1 이 비어도, 어느 자리에 앉아도 끝까지 가서 함께 이긴다."""
        seats = example(self.NAME)["players"]
        for players in [(p,) for p in range(1, seats + 1)] + [(1, seats), tuple(range(2, seats + 1))]:
            with self.subTest(players=players):
                t = self.table(players)
                t.win(players)
                self.assertEqual(t.g.ended, {p: "Victory" for p in players})

    def test_final(self):
        final = self.need(example(self.NAME).get("final"))
        t = self.table()
        t.finish((1, 2))
        self.assertEqual(t.our("phase"), rules.END)
        for p in (1, 2):
            self.assertEqual(t.my(p, "state"), rules.LAST)
            self.assertEqual({u[4] for u in t.heroes(p, "final")}, {100})
        self.assertEqual(len(t.g.find(8, "Men", "final")), len(final["bosses"]) + sum(n for _, n in final.get("escort", [])))
        t.wait(4)
        t.lose(1, "final")
        t.wait(2)
        self.assertEqual((t.my(1, "state"), t.our("phase")), (rules.OUT, rules.END), "한 사람이 남아 있으면 이어진다")
        t.lose(2, "final")
        t.wait(3)
        if not final.get("retry"):
            t.wait(rules.READ + 2)
            self.assertEqual(t.g.ended, {1: "Defeat", 2: "Defeat"})
            return
        self.assertEqual((t.our("phase"), [t.my(p, "state") for p in (1, 2)]), (rules.PLAY, [rules.FIELD] * 2))
        self.assertFalse(t.g.find(8, "Men", "final"))
        for p in (1, 2):
            self.assertEqual((len(t.g.find(p, t.d["token"])), len(t.heroes(p, f"room {p}"))), (1, t.size))
        t.enter_final(2)
        self.assertEqual(len(t.g.find(8, "Men", "final")), len(final["bosses"]) + sum(n for _, n in final.get("escort", [])))
        t.wait(4)
        t.clear(1, "final")
        t.wait(rules.READ + 2)
        self.assertEqual(t.g.ended, {1: "Victory", 2: "Victory"})

    def test_clock(self):
        clock = self.need(example(self.NAME).get("lose", {}).get("clock"))
        t = self.table()
        self.assertAlmostEqual(t.g.clock, D.seconds(clock), delta=20)
        t.wait(30)
        self.assertEqual(t.our("phase"), rules.PLAY)
        t.g.clock = 1
        t.wait(rules.READ + 3)
        self.assertEqual(t.g.ended, {1: "Defeat", 2: "Defeat"})

    def test_falls(self):
        falls = self.need(example(self.NAME).get("lose", {}).get("falls"))
        t = self.table()
        t.g.deaths[8, t.slot["our falls"]] = falls - 1
        t.g.step(2)
        self.assertEqual(t.our("phase"), rules.PLAY)
        z = t.zone()
        t.meet(2, z)
        t.wait(1.5)
        t.g.kill(t.heroes(2, t.hall[z["id"]])[0])
        t.wait(rules.READ + 3)
        self.assertEqual(t.g.ended, {1: "Defeat", 2: "Defeat"})

    # --- 나간 사람, 빈자리 ---

    @leavers
    def test_leave_small_battle(self, gone, stay, forget):
        """작은 싸움에서 나가면 남은 적이 치워지고, 맡겨 둔 표식도 사라진다."""
        t = self.table()
        a = t.hall[t.zone()["id"]]
        t.meet(gone, t.zone())
        t.g.leave(gone, forget)
        t.wait(4)
        self.assertFalse(t.g.find(7, t.d["token"]))
        self.assertFalse(t.g.find(8, "Men", a))
        t.rescue(stay, t.village(lambda v: "gate" not in v))
        self.assertEqual(t.our("saved"), 1)

    @leavers
    def test_leave_boss(self, gone, stay, forget):
        """보스와 싸우다 한 사람이 나가도 남은 사람이 지면 보스가 돌아간다."""
        t = self.table()
        v = t.village(lambda v: "gate" not in v)
        a = t.hall[v["id"]]
        t.touch(gone, v)
        t.g.leave(gone, forget)
        t.wait(4)
        t.lose(stay, a)
        t.wait(1)
        self.assertEqual(t.my(stay, "state"), rules.FIELD)
        self.assertEqual((t.our("boss"), len(t.g.find(8, v["boss"]["unit"], f"lair {v['id']}"))), (0, 1))
        t.rescue(stay, v)
        self.assertEqual(t.our("saved"), 1)

    @leavers
    def test_leave_last(self, gone, stay, forget):
        """마지막 싸움에서 나간 사람을 기다리지 않는다."""
        final = self.need(example(self.NAME).get("final"))
        t = self.table()
        t.finish((1, 2))
        t.g.leave(gone, forget)
        t.wait(4)
        t.lose(stay, "final")
        t.wait(rules.READ + 4)
        if final.get("retry"):
            self.assertEqual((t.our("phase"), t.my(stay, "state")), (rules.PLAY, rules.FIELD))
        else:
            self.assertEqual(t.g.ended, {stay: "Defeat"})

    @leavers
    def test_leave_choosing(self, gone, stay, forget):
        """고르다 나가도 남은 사람은 끝까지 간다."""
        t = Table(self.NAME)
        ids = [c["id"] for c in t.d["classes"]]
        if t.size > 1:
            t.pick(gone, ids[0])
        t.g.leave(gone, forget)
        t.wait(4)
        t.pick(stay, *ids[1:t.size + 1])
        t.win((stay,))
        self.assertEqual(t.g.ended, {stay: "Victory"})

    def test_slow_chooser(self):
        """고르지 않는 사람이 있어도 남은 사람은 끝까지 가고, 함께 이긴다."""
        t = Table(self.NAME)
        t.pick(1, *[c["id"] for c in t.d["classes"]][:t.size])
        t.win((1,))
        self.assertEqual(t.g.ended, {1: "Victory", 2: "Victory"})

    def test_values_in_live_slots(self):
        """판 전체의 값과 접속 표시는 컴퓨터 칸에 있다. 남의 칸에 적는 것은 빈 칸이어도 괜찮은 drawn 뿐이다."""
        t = Table(self.NAME)
        for row in t.g.rows:
            for name, a in row["do"]:
                if name == "Set Deaths":
                    self.assertTrue(a[0] in (rules.ME, rules.SYS) or a[1] == t.slot["my drawn"], a)

    def test_no_headcount_scaling(self):
        """몇 명이 하든 적의 수와 보스의 체력이 같다. options.scale 을 켤 때만 달라진다."""
        v = next(v for v in example(self.NAME)["villages"] if "gate" not in v)
        seats = example(self.NAME)["players"]

        def met(players, change=None):
            t = self.table(players, change)
            t.touch(players[0], v)
            a = t.hall[v["id"]]
            return len(t.g.find(8, "Men", a)), [u[4] for u in t.g.find(8, v["boss"]["unit"], a)]
        everyone = tuple(range(1, seats + 1))
        self.assertEqual(met((1,)), met(everyone))
        self.assertEqual(met((1,))[1], [100])
        more = lambda d: (d["villages"][d["villages"].index(v)].update(escort=[[next(iter(d["foes"])), 2]]),
                          d.setdefault("options", {}).update(scale={"boss": [.5] + [1] * (seats - 1), "escort": [1] + [2] * (seats - 1)}))
        self.assertEqual((met((1,), more), met(everyone, more)), ((3, [50]), (5, [100])))


for _name in EXAMPLES:
    globals()[f"Rules{_name.capitalize()}"] = type(f"Rules{_name.capitalize()}", (Rules, unittest.TestCase), {"NAME": _name})


class Maps(unittest.TestCase):
    def test_check_map(self):
        for name in EXAMPLES:
            bad, _ = check_map.check(made(name))
            self.assertEqual(bad, [], name)

    def test_buttons(self):
        for name in EXAMPLES:
            _, buttons, *_ = check_buttons.reach(compare_maps.load(made(name)))
            self.assertEqual([k for k in buttons if k[3]], [])

    def test_starts_black(self):
        """안 가 본 곳은 가려져 있고, 고르는 방만 리빌러로 밝힌다."""
        for name in EXAMPLES:
            d, path = example(name), made(name)
            self.assertEqual(set(compare_maps.load(path)["MASK"]), {255})
            lights = [(u["owner"], u["x"] // 32, u["y"] // 32) for u in scmap.Cli(path).units() if u["type_name"] == "Map Revealer"]
            self.assertEqual(sorted(lights), [(p, *map(int, d["hall"]["at"])) for p in range(1, d["players"] + 1)])

    def test_upgrades_need_buildings(self):
        """0단계에서 시작하고, 2단계부터 요구하는 건물이 대기실마다 있다."""
        for name in EXAMPLES:
            d, path = example(name), made(name)
            self.assertEqual(d["growth"]["start"], 0)
            want = {u for c in d["classes"] for u in D.tools_of(d, STATS, c)}
            boxes, units = boxes_of(path), scmap.Cli(path).units()
            for i in range(1, d["players"] + 1):
                l, t, r, b = boxes[f"room {i}"]
                self.assertLessEqual(want, {u["type_name"] for u in units if l <= u["x"] <= r and t <= u["y"] <= b})

    def test_prices_are_shown(self):
        """사는 비콘마다 옆 미네랄의 남은 양과 이름이 설계의 값과 같다. 값만 바꾼 설계로 재면 안 보인다고 알린다."""
        for name in EXAMPLES:
            d, path = example(name), made(name)
            sold, tags = rules.shops(d), recipe.tags(d)
            self.assertEqual(recipe.read_back(path, d, STATS), [])
            fields = [u for u in scmap.Cli(path).units() if "Mineral" in u["type_name"]]
            self.assertEqual(sorted(u["resource"] for u in fields), sorted(p for _, p, _ in sold))
            for key, price, shown in sold:
                self.assertIn(str(price), shown)
                self.assertIn(shown, scmap.Cli(path).run("unitdef", "get", path, str(STATS[tags[key]]["id"])))
            for up in [*d["promote"], *[d["options"][k] for k in rules.stores(d)]]:
                up["gold" if "gold" in up else "price"] += 5
            self.assertEqual(sum("안 보입니다" in x for x in recipe.read_back(path, d, STATS)), len(sold))

    def test_texts_come_from_design(self):
        """글마다 표시를 붙이면 표시 없는 한글이 하나도 없어야 한다."""
        def mark(x):
            return {k: mark(v) if k != "folk_unit" else v for k, v in x.items()} if isinstance(x, dict) else [mark(v) for v in x] if isinstance(x, list) else "@" + x
        for name in EXAMPLES:
            d = example(name)
            d["text"] = mark(d["text"])
            for k in rules.stores(d):
                d["options"][k]["name"], d["options"][k]["text"] = mark(d["options"][k]["name"]), mark(d["options"][k]["text"])
            text = rules.triggers(d, STATS, rules.slots(d, STATS)) + rules.briefing(d)
            for line in re.findall(r'(?:Text Message|Objectives|Leader Board Points)\((?:Always Display, )?"((?:[^"\\]|\\.)*)"', text):
                for part in line.split("\\r\\n"):
                    if re.search("[가-힣]", part) and part.count("@") == 0:
                        self.assertIn("@", line)

    def test_likeness(self):
        """예시끼리는 다르고, 예시를 베끼거나 뒤집으면 거절한다. 사용자가 바라면 푼다."""
        for name in EXAMPLES:
            d = example(name)
            self.assertEqual(recipe.likeness(d, file(name)), [])
            self.assertTrue(recipe.likeness(d), "베낀 파일은 저 자신이 아니다")
            for p in [d["home"], *d["villages"], *d["zones"]]:
                p["at"][0] = d["size"][0] - p["at"][0]
            if d.get("final"):
                d["final"]["portal"][0] = d["size"][0] - d["final"]["portal"][0]
            self.assertTrue(any("구도" in r for r in recipe.likeness(d)))
            d["bend"] = {"similar": "지난번 맵처럼 해 줘"}
            self.assertEqual(recipe.likeness(d), [])

    def test_no_eud(self):
        for name in EXAMPLES:
            text = rules.triggers(example(name), STATS, rules.slots(example(name), STATS))
            self.assertNotIn("Memory(", text)


class Balance(unittest.TestCase):
    """모의는 설계가 aim 에 적은 것에 맞는지만 본다."""

    def judge(self, name, change=lambda d: None):
        d = example(name)
        change(d)
        D.check(d, STATS)
        return balance.judge(d, STATS, 5)

    def test_examples_pass(self):
        for name in EXAMPLES:
            bad, lines = balance.judge(example(name), STATS)
            self.assertEqual(bad, [], name + "\n" + "\n".join(lines))

    def weaken(self, by):
        def change(d):
            for _, b in D.chiefs(d):
                b["hp"], b["damage"] = max(20, min(9999, round(b["hp"] * by))), max(1, round(b["damage"] * by))
        return change

    def test_wrong_difficulty(self):
        """너무 약하거나 센 보스는 고른 난이도에 안 맞는다."""
        self.assertRegex(" ".join(self.judge("desert", self.weaken(.2))[0]), "보스전을 평균 .*어려움")
        self.assertRegex(" ".join(self.judge("desert", self.weaken(3))[0]), "훨씬 셉니다")

    def test_difficulty_is_chosen(self):
        """같은 약한 보스도 쉬운 맵으로 적으면 난이도로는 안 걸린다."""
        def change(d):
            self.weaken(.5)(d)
            d["aim"]["hard"] = "쉬움"
        self.assertNotRegex(" ".join(self.judge("desert", change)[0]), "보스전을 평균|훨씬")

    def test_length_is_chosen(self):
        self.assertRegex(" ".join(self.judge("station", lambda d: d["aim"].update(minutes=90))[0]), "aim.minutes")


class Broken(unittest.TestCase):
    """놀 수 없는 설계는 까닭을 알리고 거절한다."""

    def refuse(self, change, word, name="desert"):
        d = example(name)
        change(d)
        with self.assertRaises(D.Rejected) as e:
            D.check(d, STATS)
        self.assertRegex(str(e.exception), word)

    def test_shape(self):
        self.refuse(lambda d: d.pop("arenas"), "arenas 가 없습니다")
        self.refuse(lambda d: d.update(lives=3), "모르는 칸")
        self.refuse(lambda d: d["text"].pop("win"), "text.win")
        self.refuse(lambda d: d["text"].pop("rise"), "text.rise")
        self.refuse(lambda d: d.update(options={"shop": {}}), "options")
        self.refuse(lambda d: d["terrain"].pop("style"), "terrain.style")
        self.refuse(lambda d: d.update(bend={"wish": "그냥"}), "bend 에 모르는")
        self.refuse(lambda d: d.update(bend={"solo": ""}), "사용자가 한 말")

    def test_core(self):
        self.refuse(lambda d: d.update(classes=d["classes"][:5]), "6명 이상")

        def knot(d):                                # 두 마을의 문이 서로를 기다린다
            a, b = d["villages"][-2:]
            a["gate"]["after"], b["gate"]["after"] = [b["id"]], [a["id"]]
        self.refuse(knot, "안 열립니다")
        self.refuse(lambda d: [z.update(level=9) for z in d["zones"]], "level 1")
        self.refuse(lambda d: d["zones"][0].update(arena="cave"), "arenas 에 없습니다")
        self.refuse(lambda d: d["arenas"]["field"].update(foes=["center"]), "ours 는")
        self.refuse(lambda d: d.update(options={**d["options"], "scale": {"boss": [1]}}), "인원수 보정")

    def test_endings(self):
        """이기고 지는 길이 있어야 한다."""
        self.refuse(lambda d: d.pop("lose"), "지는 길이 없습니다", "station")
        self.refuse(lambda d: d.pop("lose"), "다시 할 수 있으면", "volcano")
        self.refuse(lambda d: d["lose"].update(clock="서른 분"), "화면 시계", "station")
        self.refuse(lambda d: d["text"].update(goal=d["text"]["goal"].replace("{clock}", "")), "{clock}", "station")
        d = example("station")
        d.pop("lose")
        d["bend"] = {"no_lose": "지는 거 없이 편하게 하고 싶어"}
        d["text"]["goal"] = d["text"]["goal"].replace("{clock}", "")
        D.check(d, STATS)

    def test_parts(self):
        self.refuse(lambda d: d.update(token="Terran Marine"), "token")
        self.refuse(lambda d: d.update(token="Rhynadon (Badlands Critter)"), "크리터")
        self.refuse(lambda d: next(iter(d["foes"].values())).update(unit="Zerg Mutalisk"), "쓸 수 없습니다")
        self.refuse(lambda d: d["villages"][0]["boss"].update(unit=d["villages"][1]["boss"]["unit"]), "같은 유닛")
        self.refuse(lambda d: d["classes"][0]["stages"][0].update(unit="Terran SCV"), "적으로만")
        self.refuse(lambda d: d["zones"][0]["packs"][0].update(mark="walker"), "trap: true")
        self.refuse(lambda d: d["villages"][0]["boss"].update(tricks=[{"do": "fly"}]), "tricks")
        self.refuse(lambda d: d["villages"][0].update(gives=[{"do": "mate", "id": "dog"}]), "mates 에 없습니다")
        self.refuse(lambda d: d["villages"][0]["boss"].update(tricks=[{"do": "guard"}]), "guard 는 부하가")
        self.refuse(lambda d: d.update(signs={"pad": "Zerg Beacon"}), "비콘은 쓰임마다")
        self.refuse(lambda d: d.update(sounds={"boss": "bang"}), "sounds")

    def test_words_and_horde(self):
        self.refuse(lambda d: d["text"].update(level="\x03레벨 {level}\x02은 끝"), "조사가 틀립니다")
        self.refuse(lambda d: d["villages"][-1].update(escort=[[next(iter(d["foes"])), 30]]), "마리 넘게")

    def test_goal_colors(self):
        plain = lambda s: re.sub(r"[\x02-\x07]", "", s)
        self.refuse(lambda d: d["text"].update(goal=plain(d["text"]["goal"])), "text.goal 에 색이 없습니다.*초록.*노랑.*빨강")
        self.refuse(lambda d: d["text"].update(goal=d["text"]["goal"].replace("\x06", "")), "text.goal 에 색이 없습니다: [^,]*빨강")
        self.refuse(lambda d: d["text"].update(goal_choose=plain(d["text"]["goal_choose"])), "text.goal_choose 에 색이 없습니다")
        self.assertNotRegex(rules.briefing(example(EXAMPLES[0])), r"\\x0[2-7]")

    def test_price_names(self):
        self.refuse(lambda d: d["text"]["names"].pop("cost"), "text.names.cost")
        self.refuse(lambda d: d["text"]["names"].update(cost="승급 {need_gold}골드"), "need_exp")

    def test_room(self):
        self.refuse(lambda d: d["zones"][0].update(at=list(d["home"]["at"])), "겹칩니다")
        self.refuse(lambda d: d["arenas"]["field"].update(at=[2, 2]), "맵 밖")

    def build(self, change, word, name="desert"):
        d = example(name)
        change(d)
        out = os.path.join(FOLDER.name, "broken.scx")
        with self.assertRaises(D.Rejected) as e:
            recipe.build(out, d, STATS, measured=True, origin=file(name))
        self.assertRegex(str(e.exception), word)
        self.assertFalse(os.path.exists(out))

    def test_road_cut(self):
        """길을 물로 끊은 설계."""
        def cut(d):
            a, b = d["roads"][0][:2]
            mid = [(p + q) // 2 for p, q in zip(D.places(d)[a], D.places(d)[b])]
            d["terrain"]["layers"].append({"paint": d["terrain"]["base"], "shapes": [{"circle": [*mid, 11]}]})
        self.build(cut, "갈 수 없|걸어갈|없습니다")
        self.build(cut, "갈 수 없|걸어갈|없습니다", "station")

    def test_way_around_gate(self):
        """문을 돌아가는 길이 있는 설계."""
        def change(d):
            v = next(v for v in d["villages"] if "gate" in v)
            d["roads"].append([d["zones"][0]["id"], v["id"]])
            d["terrain"]["layers"].append({"paint": d["terrain"]["layers"][0]["paint"],
                                           "shapes": [{"line": [d["zones"][0]["at"], v["at"]], "wide": 4}]})
        self.build(change, "돌아서 갈 수 있|좁은 목")

    def test_joined_halls(self):
        def change(d):
            line = [d["arenas"]["field"]["at"], d["final"]["at"]]
            d["terrain"]["layers"].append({"paint": d["terrain"]["layers"][0]["paint"], "shapes": [{"line": line, "wide": 4}]})
        self.build(change, "이어졌습니다")

    def test_empty_field(self):
        """텅 빈 벌판은 거절하고, 사용자가 바라면 푼다."""
        def bare(d):
            rooms = [lay for lay in d["terrain"]["layers"] if lay.get("rect")]
            d["terrain"].update(layers=[{"paint": "Dirt", "shapes": [{"places": 2}, {"roads": 4}, {"circle": [43, 62, 36]}]}, *rooms], doodads=0)
        self.build(bare, "빈 벌판", "volcano")
        d = example("volcano")
        bare(d)
        d["bend"] = {"terrain": "온통 모래뿐인 황량한 사막으로"}
        recipe.build(os.path.join(FOLDER.name, "bare.scx"), d, STATS, measured=True, origin=file("volcano"))


class Asked(unittest.TestCase):
    """사용자가 할 법한 말이 코드를 안 고치고 설계만으로 되는가. 저마다 맵까지 만들고 이길 때까지 흉내 낸다."""

    def ask(self, name, change, slug, check=lambda t: None, players=(1,)):
        d = example(name)
        change(d)
        path = os.path.join(FOLDER.name, slug + ".scx")
        recipe.build(path, d, STATS, measured=True, origin=file(name))
        self.assertEqual(check_map.check(path)[0], [])
        _made[slug] = path
        t = Table.__new__(Table)
        real = globals()["example"]
        globals()["example"] = lambda _: copy.deepcopy(d)
        try:
            t.__init__(slug, players)
        finally:
            globals()["example"] = real
        for n, p in enumerate(players):
            t.pick(p, *[c["id"] for c in d["classes"]][t.size * n:t.size * (n + 1)])
        check(t)
        t.win(players)
        self.assertEqual(t.g.ended, {p: "Victory" for p in players})

    def test_one_hero(self):
        """영웅 하나만 데리고 다니게 해 줘"""
        def change(d):
            d["party"]["size"] = 1
            d["promote"][0]["at"] = d["promote"][0]["at"][:1]
        self.ask("desert", change, "one_hero")

    def test_no_final(self):
        """마지막 싸움 없이 마을을 다 구하면 끝나게, 대신 시간 안에"""
        def change(d):
            d.pop("final")
            d["lose"] = {"clock": "60:00"}
            d["roads"] = [r for r in d["roads"] if "portal" not in r]
            d["text"]["goal"] = "\x07승리\x02: 마을 모두 되찾기\n\x06패배\x02: \x03시계\x02 {clock}"
            d["text"]["briefing"] = d["text"]["briefing"][:3]
        self.ask("river", change, "no_final")

    def test_bosses_plain(self):
        """보스는 요령 없이 그냥 세게만"""
        self.ask("volcano", lambda d: [b.pop("tricks", None) for _, b in D.chiefs(d)], "plain")

    def test_all_sides(self):
        """적이 사방에서 몰려나오게"""
        self.ask("river", lambda d: d["arenas"]["field"].update(ours="center", foes=["left", "right", "top", "bottom"]), "sides")

    def test_open_map(self):
        """처음부터 어디든 갈 수 있게"""
        self.ask("river", lambda d: [v.pop("gate", None) for v in d["villages"]] and d.pop("gate_unit"), "open")

    def test_two_villages(self):
        """마을 두 곳짜리 짧은 맵으로"""
        def change(d):
            d["villages"] = d["villages"][:2]
            d["zones"] = [z for z in d["zones"] if z["id"] in ("lobby", "dock_e", "store")]
            keep = {"home"} | {p["id"] for p in d["villages"] + d["zones"]}
            d["roads"] = [r for r in d["roads"] if set(r[:2]) <= keep]
            d["foes"].pop("sniper")
        self.ask("station", change, "two")

    def test_no_gates_no_promote(self):
        """승급은 빼 줘"""
        def change(d):
            d["promote"] = []
            for c in d["classes"]:
                c["stages"] = c["stages"][:1]
                d["text"]["classes"][c["id"]]["names"] = d["text"]["classes"][c["id"]]["names"][:1]
            d["text"]["goal"] = re.sub(r"\n[^\n]*{need_exp}[^\n]*", "", d["text"]["goal"])
        self.ask("river", change, "plain_heroes")

    def test_retry(self):
        """마지막 싸움에서 져도 다시 하게"""
        def change(d):
            d["final"]["retry"] = True
            d["text"]["again"] = "\x03다시 준비하세요."
        self.ask("desert", change, "again")

    def test_scale(self):
        """혼자 하면 보스가 약해지게 인원수 보정을 켜 줘"""
        self.ask("station", lambda d: d["options"].update(scale={"boss": [.5, .8, 1, 1], "escort": [1, 1, 1.5, 2]}), "scale")

    def test_squares(self):
        """사막 맵을 네모난 방과 곧은 길로"""
        def change(d):
            d["terrain"].update(style="rect", base="Tar", layers=[
                {"paint": "없음", "shapes": [{"box": [64, 64, 64, 64]}]}, {"paint": "Compound", "shapes": [{"roads": 3}]},
                {"paint": "Dirt", "shapes": [{"places": 1}, {"halls": 1}]}, {"paint": "Sand Dunes", "shapes": [{"zones": -2}]},
                {"paint": "Rocky Ground", "shapes": [{"zones": -5}, {"halls": -3, "only": ["arena", "final"]}]}])
        self.ask("desert", change, "squares")


class Command(unittest.TestCase):
    def test_no_design(self):
        self.assertEqual(recipe.main([]), 2)

    def test_players_and_unit(self):
        """인원과 유닛을 바꿔도 이름, 능력치, 트리거가 함께 바뀐다."""
        d = example("desert")
        used = {s["unit"] for _, s in D.fighters(d)}
        key = next(iter(d["foes"]))
        free = next(u for u in D.known_units() if u not in used | {"Terran SCV"} and not D.weapons(STATS, u) & {w for x in used for w in D.weapons(STATS, x)})
        D.swap(d, [f"{key}={free}"], STATS)
        d["players"], d["rooms"]["at"], d["aim"]["players"] = 1, d["rooms"]["at"][:1], 1
        out = os.path.join(FOLDER.name, "one.scx")
        recipe.build(out, d, STATS, measured=True, origin=file("desert"))
        self.assertEqual(check_map.check(out)[0], [])
        self.assertIn(d["text"]["foes"][key], scmap.Cli(out).run("unitdef", "get", out, str(STATS[free]["id"])))

    def test_fewer_players(self):
        """--players 로 줄여도 보스 체력과 적의 수는 그대로다."""
        out = os.path.join(FOLDER.name, "two.scx")
        judge, balance.judge = balance.judge, lambda *a: ([], [])
        try:
            self.assertEqual(recipe.main(["--design", file("river"), "--players", "2", out]), 0)
            self.assertEqual(recipe.main(["--design", file("river"), "--against", file("river"), "--players", "2", out]), 0, "저 자신과는 안 견준다")
        finally:
            balance.judge = judge
        boss = example("river")["villages"][0]["boss"]
        self.assertRegex(scmap.Cli(out).run("unitdef", "get", out, str(STATS[boss["unit"]]["id"])), rf"체력\s*: {boss['hp']}")

    def test_extra(self):
        """추가 트리거와 추가 배치가 붙는다."""
        d = example("desert")
        x, y = d["home"]["at"]
        things = {"units": [{"unit": "Khalis Crystal", "at": [x, y + 3], "owner": 12, "invincible": True},
                            {"unit": "Mineral Field (Type 3)", "at": [x + 3, y + 3], "owner": 12, "resource": 75}],
                  "locations": [{"name": "gift", "box": [x - 1, y + 2, x + 2, y + 5]}]}
        extra = ('Trigger("Player 1"){\nConditions:\n\tBring("Current Player", "Men", "gift", At least, 1);\n\tDeaths("Player 8", "{our phase}", Exactly, 0);\n\n'
                 'Actions:\n\tSet Resources("Current Player", Add, 50, ore);\n\tSet Deaths("Current Player", "{free 1}", Set To, 1);\n}')
        out = os.path.join(FOLDER.name, "extra.scx")
        recipe.build(out, d, STATS, extra, things, measured=True, origin=file("desert"))
        self.assertIn("gift", boxes_of(out))
        self.assertIn(75, [u["resource"] for u in scmap.Cli(out).units()])
        self.assertIn('"gift"', scmap.Cli(out).trigger_text())


if __name__ == "__main__":
    unittest.main(verbosity=1)
