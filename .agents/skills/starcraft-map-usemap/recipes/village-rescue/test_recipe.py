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


def example(name):
    return D.load(os.path.join(HERE, "examples", name + ".json"))


def made(name):
    """예시로 만든 맵. 여러 시험이 함께 쓴다. 난이도는 Balance 시험이 따로 잰다."""
    if name not in _made:
        path = os.path.join(FOLDER.name, name + ".scx")
        recipe.build(path, example(name), STATS, measured=True)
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
        self.slot = rules.slots(self.d, STATS)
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

    def meet(self, p, zone, k=0):
        """zone 의 k 번째 무리에 부딪친다."""
        self.wait(rules.CALM)
        mark = self.d["foes"][zone["packs"][k]["mark"]]["unit"]
        foe = self.g.find(8, mark, f"zone {zone['id']}")[0]
        t = self.token(p)
        t[2], t[3] = foe[2], foe[3]
        self.g.step(1)

    def clear(self, by, where="arena"):
        for u in self.g.find(8, "Men", where):
            self.g.kill(u, by)

    def rescue(self, p, v):
        self.wait(rules.CALM)
        self.go(p, f"lair {v['id']}", 2)
        self.clear(p)
        self.wait(2)

    def heroes(self, p, where):
        return [u for u in self.g.find(p, "Men", where) if u[1] != self.d["token"]]


def leavers(test):
    """나가는 사람(P1 과 그 뒤)과, 나간 칸의 옛 값이 남는지 사라지는지를 모두 본다."""
    @functools.wraps(test)
    def run(self):
        for gone, stay in ((2, 1), (1, 2)):
            for forget in (False, True):
                with self.subTest(gone=gone, forget=forget):
                    test(self, gone, stay, forget)
    return run


class Rules(unittest.TestCase):
    NAME = EXAMPLES[0]

    def table(self, players=(1, 2), change=None):
        t = Table(self.NAME, players, change)
        ids = [c["id"] for c in t.d["classes"]]
        for n, p in enumerate(players):
            t.pick(p, ids[2 * n], ids[2 * n + 1])
        return t

    def test_pick(self):
        t = Table(self.NAME)
        a, b, c = [x["id"] for x in t.d["classes"]][:3]
        t.pick(1, a)
        self.assertEqual(t.my(1, "state"), rules.CHOOSE)
        t.pick(2, a)
        self.assertEqual(t.my(2, "first"), 0, "이미 고른 영웅은 못 고른다")
        t.pick(1, b)
        self.assertEqual(t.my(1, "state"), rules.FIELD)
        self.assertEqual(len(t.heroes(1, "room 1")), 2)
        self.assertTrue(t.g.find(1, t.d["token"], "inn home"))
        labs = {u[1] for u in t.g.find(1, "Buildings")} - {"Protoss Pylon"}
        self.assertEqual(labs, {D.lab_of(STATS, x) for x in t.d["classes"][:2]})
        self.assertFalse(t.g.find(7, "Any unit", "room 1"), "안 쓰는 강화 건물은 치운다")
        t.pick(2, c, t.d["classes"][3]["id"])
        self.assertEqual(t.my(2, "state"), rules.FIELD)

    def test_points_by_kind(self):
        d = example(self.NAME)
        kinds = {}
        for c in d["classes"]:
            kinds.setdefault(D.upgrades_of(STATS, c), []).append(c["id"])
        same = next(v for v in kinds.values() if len(v) > 1)[:2]
        other = [v[0] for v in kinds.values()][:2]
        for ids, points in ((same, 1), (other, 2)):
            t = Table(self.NAME, (1,))
            t.pick(1, *ids)
            self.assertEqual(t.my(1, "points"), points)
            t.g.score[1] = d["growth"]["levels"][2]
            t.g.step(2)
            self.assertEqual(t.g.gas[1], 3 * points)
            t.g.score[1] = 0
            t.g.step(2)
            t.g.score[1] = d["growth"]["levels"][2]
            t.g.step(2)
            self.assertEqual(t.g.gas[1], 3 * points, "경험치를 잃었다 다시 벌어도 점수를 두 번 받지 않는다")

    def test_battle_and_win(self):
        t = self.table()
        z = next(z for z in t.d["zones"] if z["level"] <= 1)
        t.meet(1, z)
        self.assertEqual(t.my(1, "state"), rules.BATTLE)
        self.assertEqual(len(t.heroes(1, "arena")), 2)
        self.assertEqual(len(t.g.find(8, "Men", "arena")), sum(n for _, n in z["packs"][0]["group"]))
        self.assertFalse(t.g.find(1, t.d["token"]), "싸우는 동안 표식은 맡겨 둔다")
        at = t.g.find(7, t.d["token"])[0][2:4]
        # 싸움터는 함께 쓴다. 둘째 사람이 다른 무리에 닿으면 적도 영웅도 합쳐진다
        t.meet(2, z)
        self.assertEqual(len(t.g.find(8, "Men", "arena")), 2 * sum(n for _, n in z["packs"][0]["group"]))
        self.assertEqual(t.my(1, "state"), rules.BATTLE)
        t.clear(1)
        t.wait(2)
        for p in (1, 2):
            self.assertEqual(t.my(p, "state"), rules.FIELD)
            self.assertEqual(t.g.ore[p], z["packs"][0]["gold"])
            self.assertEqual(len(t.heroes(p, f"room {p}")), 2)
            self.assertEqual(len(t.g.find(p, t.d["token"])), 1)
        self.assertEqual(t.token(1)[2:4], at, "이기면 싸우던 자리로 돌아온다")
        self.assertGreater(t.g.score[1], 0)

    def test_fall_lose_heal(self):
        t = self.table()
        z = next(z for z in t.d["zones"] if z["level"] <= 1)
        t.g.score[1] = 1000
        t.meet(1, z)
        t.wait(1.5)
        t.g.kill(t.heroes(1, "arena")[0])
        t.g.step(2)
        self.assertEqual(t.g.score[1], 1000 - t.d["fall"]["exp"])
        self.assertEqual([u[4] for u in t.heroes(1, "room 1")], [t.d["fall"]["hp"]])
        self.assertEqual(t.my(1, "state"), rules.BATTLE, "하나가 남아 있으면 싸움은 이어진다")
        t.g.kill(t.heroes(1, "arena")[0])
        t.g.step(3)
        self.assertEqual(t.my(1, "state"), rules.FIELD)
        self.assertTrue(t.g.find(1, t.d["token"], "inn home"), "지면 마지막으로 쉰 마을로 간다")
        self.assertEqual([u[4] for u in t.heroes(1, "room 1")], [100, 100], "마을에 서면 낫는다")
        self.assertFalse(t.g.find(8, "Men", "arena"), "남은 적이 다음 싸움에 끼지 않는다")
        self.assertEqual(t.my(2, "state"), rules.FIELD)

    def test_boss(self):
        t = self.table()
        v = t.d["villages"][0]
        t.wait(rules.CALM)
        t.go(1, f"lair {v['id']}", 1)
        self.assertEqual([t.my(p, "state") for p in (1, 2)], [rules.BATTLE] * 2, "보스에 닿으면 모두 끌려간다")
        t.g.step(2)
        boss = t.g.find(8, v["boss"]["unit"], "arena")
        self.assertEqual([u[4] for u in boss], [t.d["crowd"][1]])
        guard = sum(n for _, n in D.escort(t.d, v, 2)) * 2
        self.assertEqual(len(t.g.find(8, "Men", "arena")), 1 + guard)
        # 모두 지면 보스가 제자리로 돌아간다
        t.wait(1.5)
        for p in (1, 2):
            for u in t.heroes(p, "arena"):
                t.g.kill(u)
        t.wait(1)
        self.assertEqual(len(t.g.find(8, v["boss"]["unit"], f"lair {v['id']}")), 1)
        self.assertFalse(t.g.find(8, "Men", "arena"))
        self.assertEqual(t.our("boss"), 0)
        self.assertEqual(sum("돌아" in x or "다시" in x for x in t.g.log[1][-3:]) > 0, True)
        # 다시 잡으면 마을이 살아난다
        gold, exp = t.g.ore[2], t.g.score[2]
        t.rescue(2, v)
        self.assertEqual(t.our(f"saved {v['id']}"), 1)
        self.assertEqual(t.g.ore[2] - gold, v["gold"])
        self.assertGreaterEqual(t.g.score[2] - exp, v["exp"])
        self.assertTrue(all(u[4] == 100 for u in t.g.find(7, "Buildings", f"town {v['id']}") if u[1] != t.d["gate_unit"]))
        for w in t.d["villages"]:
            if "gate" in w:
                shut = bool(t.g.find(7, t.d["gate_unit"], f"gate {w['id']}"))
                self.assertEqual(shut, w["gate"]["after"] != [v["id"]], w["id"])
        t.go(1, f"inn {v['id']}")
        self.assertEqual(t.my(1, "save"), 1)

    def test_ping_only_open(self):
        """문이 아직 닫힌 마을의 보스를 가리키지 않는다."""
        text = rules.triggers(example(self.NAME), STATS, rules.slots(example(self.NAME), STATS))
        for v in example(self.NAME)["villages"]:
            rows = [x for x in T.parse(text) if ("Minimap Ping", [f"lair {v['id']}"]) in x["do"]]
            need = len(v.get("gate", {}).get("after", []))
            self.assertEqual([len(x["if"]) for x in rows], [need + 1] if need else [])

    def full(self, players):
        return self.finish(self.table(players), players)

    def finish(self, t, players):
        up = t.d["promote"]
        for vid in D.order(t.d):
            t.rescue(players[0], next(v for v in t.d["villages"] if v["id"] == vid))
        self.assertEqual(t.our("saved"), len(t.d["villages"]))
        for p in players:
            t.g.score[p], t.g.ore[p] = up["exp"], 2 * up["gold"]
            for k, order in enumerate(("first", "second")):
                t.go(p, f"promote {order}")
                names = {c["stages"][1]["unit"] for c in t.d["classes"]}
                self.assertEqual(sum(u[1] in names for u in t.heroes(p, f"room {p}")), k + 1)
            self.assertEqual(t.g.ore[p], 0)
        t.go(players[0], "portal")
        self.assertEqual(t.our("phase"), rules.GATHER)
        t.wait(t.d["final"]["gather"] + 1)
        self.assertEqual(t.our("phase"), rules.END)
        for p in players:
            self.assertEqual(t.my(p, "state"), rules.LAST)
            self.assertEqual(len(t.heroes(p, "final")), 2)
        n = len(players)
        boss = [t.g.find(8, b["unit"], "final")[0][4] for b in t.d["final"]["bosses"]]
        self.assertEqual(boss, [t.d["crowd"][n - 1]] * len(boss))
        self.assertEqual(len(t.g.find(8, "Men", "final")), len(boss) + n * sum(m for _, m in D.escort(t.d, t.d["final"], n)))
        return t

    def test_whole_game_alone(self):
        t = self.full((1,))
        t.wait(4)
        t.clear(1, "final")
        t.wait(rules.READ + 2)
        self.assertEqual(t.g.ended[1], "Victory")

    def test_whole_game_lost(self):
        t = self.full((1, 2))
        t.wait(4)
        for u in t.heroes(1, "final"):
            t.g.kill(u)
        t.wait(1)
        self.assertEqual(t.my(1, "state"), rules.OUT)
        self.assertFalse(t.heroes(1, "Anywhere"), "마지막 싸움에서는 못 돌아온다")
        self.assertEqual(t.our("phase"), rules.END, "한 사람이 남아 있으면 이어진다")
        for u in t.heroes(2, "final"):
            t.g.kill(u)
        t.wait(rules.READ + 2)
        self.assertEqual([t.g.ended[p] for p in (1, 2)], ["Defeat"] * 2)

    @leavers
    def test_leave_small_battle(self, gone, stay, forget):
        """작은 싸움에서 나가면 남은 적이 치워지고, 맡겨 둔 표식도 사라진다."""
        t = self.table()
        t.meet(gone, next(z for z in t.d["zones"] if z["level"] <= 1))
        t.g.leave(gone, forget)
        t.wait(4)
        self.assertFalse(t.g.find(7, t.d["token"]))
        self.assertFalse(t.g.find(8, "Men", "arena"))
        t.rescue(stay, t.d["villages"][0])
        self.assertEqual(t.our("saved"), 1)

    @leavers
    def test_leave_boss(self, gone, stay, forget):
        """보스와 싸우다 한 사람이 나가도 남은 사람이 지면 보스가 돌아가고, 다음에는 남은 사람 수로 센다."""
        t = self.table()
        v = t.d["villages"][0]
        t.wait(rules.CALM)
        t.go(gone, f"lair {v['id']}", 3)
        t.g.leave(gone, forget)
        t.wait(4)
        self.assertEqual(t.my(stay, "state"), rules.BATTLE)
        for u in t.heroes(stay, "arena"):
            t.g.kill(u)
        t.wait(1)
        self.assertEqual(t.my(stay, "state"), rules.FIELD)
        self.assertEqual((t.our("boss"), len(t.g.find(8, v["boss"]["unit"], f"lair {v['id']}"))), (0, 1))
        t.wait(rules.CALM)
        t.go(stay, f"lair {v['id']}", 3)
        self.assertEqual([u[4] for u in t.g.find(8, v["boss"]["unit"], "arena")], [t.d["crowd"][0]])
        self.assertEqual(len(t.g.find(8, "Men", "arena")), 1 + sum(n for _, n in D.escort(t.d, v, 1)))
        t.clear(stay)
        t.wait(2)
        self.assertEqual(t.our("saved"), 1)

    @leavers
    def test_leave_last(self, gone, stay, forget):
        """마지막 싸움에서 나간 사람을 기다리지 않는다. 남은 사람이 쓰러지면 진다."""
        t = self.full((1, 2))
        t.g.leave(gone, forget)
        t.wait(4)
        for u in t.heroes(stay, "final"):
            t.g.kill(u)
        t.wait(rules.READ + 2)
        self.assertEqual(t.g.ended, {stay: "Defeat"})

    @leavers
    def test_leave_choosing(self, gone, stay, forget):
        """고르다 나가도 남은 사람은 혼자 하는 난이도로 끝까지 간다."""
        t = Table(self.NAME)
        ids = [c["id"] for c in t.d["classes"]]
        t.pick(gone, ids[0])
        t.g.leave(gone, forget)
        t.wait(4)
        t.pick(stay, *ids[1:3])
        self.finish(t, (stay,))
        t.wait(4)
        t.clear(stay, "final")
        t.wait(rules.READ + 2)
        self.assertEqual(t.g.ended, {stay: "Victory"})

    def test_any_seat(self):
        """P1 이 비어도, 어느 자리에 앉아도 끝까지 간다."""
        seats = example(self.NAME)["players"]
        for players in [(p,) for p in range(1, seats + 1)] + [(1, seats), tuple(range(2, seats + 1))]:
            with self.subTest(players=players):
                t = self.full(players)
                t.wait(4)
                t.clear(players[0], "final")
                t.wait(rules.READ + 2)
                self.assertEqual(t.g.ended, {p: "Victory" for p in players})

    def test_values_in_live_slots(self):
        """판 전체의 값과 접속 표시는 컴퓨터 칸에 있다. 남의 칸에 적는 것은 빈 칸이어도 괜찮은 drawn 뿐이다."""
        t = Table(self.NAME)
        for row in t.g.rows:
            for name, a in row["do"]:
                if name == "Set Deaths":
                    self.assertTrue(a[0] in (rules.ME, rules.SYS) or a[1] == t.slot["my drawn"], a)

    def test_slow_chooser(self):
        """고르지 않는 사람이 있어도 남은 사람은 끝까지 간다."""
        t = Table(self.NAME)
        ids = [c["id"] for c in t.d["classes"]]
        t.pick(1, *ids[:2])
        for vid in D.order(t.d):
            t.rescue(1, next(v for v in t.d["villages"] if v["id"] == vid))
        t.go(1, "portal")
        t.wait(t.d["final"]["gather"] + 5)
        t.clear(1, "final")
        t.wait(rules.READ + 2)
        self.assertEqual(t.g.ended, {1: "Victory", 2: "Victory"})

    def test_charm(self):
        d = example(self.NAME)
        v = d["villages"][0]
        charm = {"at": [v["at"][0], v["at"][1] - 4], "village": v["id"], "price": 50, "max": 2, "name": "부활 부적", "sign": "Terran Flag Beacon",
                 "text": {"shop": "{charm}: {price}골드", "cost": "{charm} {price}골드", "bought": "{charm} {have}/{max}", "poor": "부족", "full": "가득", "used": "{name} 부활"}}
        change = lambda d: d.setdefault("options", {}).update(charm=charm)
        t = Table(self.NAME, (1,), change)
        t.g.boxes["charm"] = [charm["at"][0] * 32, charm["at"][1] * 32, charm["at"][0] * 32 + 64, charm["at"][1] * 32 + 64]
        t.pick(1, *[c["id"] for c in d["classes"]][:2])
        t.rescue(1, v)
        t.g.ore[1] = 130
        t.go(1, "charm", 200)
        self.assertEqual((t.my(1, "charm"), t.g.ore[1]), (2, 30))
        t.wait(4)
        t.meet(1, next(z for z in d["zones"] if z["level"] <= 1))
        t.wait(1.5)
        t.g.kill(t.heroes(1, "arena")[0])
        t.g.step(2)
        self.assertEqual((len(t.heroes(1, "arena")), t.my(1, "charm")), (1, 2), "작은 싸움에서는 닳지 않는다")
        t.clear(1)
        t.wait(5)
        w = next(w for w in d["villages"] if w["id"] != v["id"] and set(w.get("gate", {}).get("after", [])) <= {v["id"]})
        t.go(1, f"lair {w['id']}", 3)
        t.g.kill(t.heroes(1, "arena")[0])
        t.g.step(2)
        self.assertEqual((len(t.heroes(1, "arena")), t.my(1, "charm")), (2, 1), "보스와 싸울 때는 그 자리에서 살아난다")


class RulesOther(Rules):
    NAME = EXAMPLES[-1]


class Maps(unittest.TestCase):
    def test_check_map(self):
        for name in EXAMPLES:
            bad, _ = check_map.check(made(name))
            self.assertEqual(bad, [], name)

    def test_buttons(self):
        for name in EXAMPLES:
            _, buttons, *_ = check_buttons.reach(compare_maps.load(made(name)))
            self.assertEqual([k for k in buttons if k[3]], [])

    def test_prices_are_shown(self):
        """사는 비콘마다 옆 미네랄의 남은 양과 이름이 설계의 값과 같다. 값만 바꾼 설계로 재면 안 보인다고 알린다."""
        for name in EXAMPLES:
            d, path = example(name), made(name)
            sold = rules.shops(d)
            self.assertEqual(recipe.read_back(path, d, STATS), [])
            fields = [u for u in scmap.Cli(path).units() if "Mineral" in u["type_name"]]
            self.assertEqual(sorted(u["resource"] for u in fields), sorted(p for _, p, _ in sold))
            for key, price, shown in sold:
                self.assertIn(str(price), shown)
                info = scmap.Cli(path).run("unitdef", "get", path, str(STATS[recipe.TAGS[key.split()[0]]]["id"]))
                self.assertIn(shown, info)
            d["promote"]["gold"] += 5
            self.assertEqual(sum("안 보입니다" in x for x in recipe.read_back(path, d, STATS)), 2)

    def test_texts_come_from_design(self):
        """글마다 표시를 붙이면 표시 없는 한글이 하나도 없어야 한다."""
        d = example(EXAMPLES[0])

        def mark(x):
            return {k: mark(v) if k != "folk_unit" else v for k, v in x.items()} if isinstance(x, dict) else [mark(v) for v in x] if isinstance(x, list) else "@" + x
        d["text"] = mark(d["text"])
        for charm in d.get("options", {}).values():
            charm["name"], charm["text"] = mark(charm["name"]), mark(charm["text"])
        text = rules.triggers(d, STATS, rules.slots(d, STATS)) + rules.briefing(d)
        for line in re.findall(r'(?:Text Message|Objectives|Leader Board Points)\((?:Always Display, )?"((?:[^"\\]|\\.)*)"', text):
            if re.search("[가-힣]", line):
                self.assertIn("@", line)

    def test_examples_differ(self):
        for name in EXAMPLES:
            d = example(name)
            d["concept"] += " "                      # 자기 자신과도 견주게 한다
            self.assertTrue(recipe.likeness(d))
            self.assertEqual(recipe.likeness(example(name)), [])

    def test_mirror_is_the_same(self):
        """뒤집은 배치도 같은 것으로 센다."""
        d = example(EXAMPLES[0])
        d["concept"] += " "
        for p in [d["home"], *d["villages"], *d["zones"]]:
            p["at"][0] = d["size"][0] - p["at"][0]
        d["final"]["portal"][0] = d["size"][0] - d["final"]["portal"][0]
        self.assertTrue(any("구도" in r for r in recipe.likeness(d)))

    def test_no_eud(self):
        for name in EXAMPLES:
            text = rules.triggers(example(name), STATS, rules.slots(example(name), STATS))
            self.assertNotIn("Memory(", text)


class Balance(unittest.TestCase):
    def test_examples_pass(self):
        for name in EXAMPLES:
            bad, lines = balance.judge(example(name), STATS)
            self.assertEqual(bad, [], name + "\n" + "\n".join(lines))

    def judge(self, change):
        d = example(EXAMPLES[0])
        change(d)
        D.check(d, STATS)
        return " ".join(balance.judge(d, STATS)[0])

    def test_too_easy(self):
        def change(d):
            for v in d["villages"]:
                v["boss"]["hp"], v["boss"]["damage"] = max(60, v["boss"]["hp"] // 12), v["boss"]["damage"]
        self.assertRegex(self.judge(change), "가도|만에 끝냅니다")

    def test_doomed_pair(self):
        """평균은 멀쩡해도 늘 지는 짝이 있으면 거절한다."""
        def change(d):
            for c in d["classes"][:2]:
                for s in c["stages"]:
                    s["damage"], s["bonus"] = max(3, s["damage"] // 2), 1
        self.assertRegex(self.judge(change), "늘 지는 짝")

    def test_too_hard(self):
        def change(d):
            for b in d["final"]["bosses"]:
                b["damage"] *= 6
        self.assertRegex(self.judge(change), "final.*만 이깁니다")


class Broken(unittest.TestCase):
    """망친 설계는 까닭을 알리고 거절한다."""

    def refuse(self, change, word):
        d = example(EXAMPLES[0])
        change(d)
        with self.assertRaises(D.Rejected) as e:
            D.check(d, STATS)
        self.assertRegex(str(e.exception), word)

    def test_shape(self):
        self.refuse(lambda d: d.pop("arena"), "arena 가 없습니다")
        self.refuse(lambda d: d.update(lives=3), "모르는 칸")
        self.refuse(lambda d: d["text"].pop("win"), "text.win")
        self.refuse(lambda d: d.update(options={"shop": {}}), "options")

    def test_core(self):
        self.refuse(lambda d: d.update(classes=d["classes"][:5]), "두 배 이상")
        self.refuse(lambda d: d.update(villages=d["villages"][:2]), "3~6곳")

        def knot(d):                                # 두 마을의 문이 서로를 기다린다
            a, b = d["villages"][-2:]
            a["gate"]["after"], b["gate"]["after"] = [b["id"]], [a["id"]]
        self.refuse(knot, "안 열립니다")
        self.refuse(lambda d: d["growth"].update(attack=5, armor=5), "고를 것")
        self.refuse(lambda d: [z.update(level=9) for z in d["zones"]], "level 1")

    def test_parts(self):
        self.refuse(lambda d: d.update(token="Terran Marine"), "token")
        self.refuse(lambda d: d.update(token="Rhynadon (Badlands Critter)"), "크리터")
        self.refuse(lambda d: next(iter(d["foes"].values())).update(unit="Zerg Mutalisk"), "쓸 수 없습니다")
        self.refuse(lambda d: d["villages"][0]["boss"].update(unit=d["villages"][1]["boss"]["unit"]), "같은 유닛")
        self.refuse(lambda d: d["zones"][0]["packs"][0].update(mark=[k for k in d["foes"] if k not in dict(d["zones"][0]["packs"][0]["group"])][0]), "보고 피할지")

    def test_words_and_horde(self):
        self.refuse(lambda d: d["text"].update(level="\x03레벨 {level}\x02은 끝"), "조사가 틀립니다")
        self.refuse(lambda d: d["villages"][-1].update(escort=[[next(iter(d["foes"])), 6]]), "마리 나옵니다")

    def test_goal_colors(self):
        plain = lambda s: re.sub(r"[\x02-\x07]", "", s)
        self.refuse(lambda d: d["text"].update(goal=plain(d["text"]["goal"])), "text.goal 에 색이 없습니다.*초록.*빨강.*노랑")
        self.refuse(lambda d: d["text"].update(goal=d["text"]["goal"].replace("\x06", "")), "text.goal 에 색이 없습니다: [^,]*빨강")
        self.refuse(lambda d: d["text"].update(goal_choose=plain(d["text"]["goal_choose"])), "text.goal_choose 에 색이 없습니다")
        self.assertNotRegex(rules.briefing(example(EXAMPLES[0])), r"\\x0[2-7]")

    def test_price_names(self):
        self.refuse(lambda d: d["text"]["names"].pop("cost"), "text.names.cost")
        self.refuse(lambda d: d["text"]["names"].update(cost="승급 {need_gold}골드"), "need_exp")

    def test_room(self):
        self.refuse(lambda d: d["zones"][0].update(at=list(d["home"]["at"])), "겹칩니다")
        self.refuse(lambda d: d["arena"].update(at=[2, 2]), "맵 밖")

    def build(self, change, word):
        d = example(EXAMPLES[0])
        change(d)
        out = os.path.join(FOLDER.name, "broken.scx")
        with self.assertRaises(D.Rejected) as e:
            recipe.build(out, d, STATS, measured=True)
        self.assertRegex(str(e.exception), word)
        self.assertFalse(os.path.exists(out))

    def test_road_cut(self):
        """길을 물로 끊은 설계."""
        d = example(EXAMPLES[0])
        a, b = d["roads"][0][:2]
        where = D.places(d)
        mid = [(p + q) // 2 for p, q in zip(where[a], where[b])]
        self.build(lambda d: d["terrain"]["layers"].append({"paint": d["terrain"]["base"], "shapes": [{"circle": [*mid, 11]}]}), "갈 수 없|걸어갈|없습니다")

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
            line = [d["arena"]["at"], d["final"]["at"]]
            d["terrain"]["layers"].append({"paint": d["terrain"]["layers"][0]["paint"], "shapes": [{"line": line, "wide": 4}]})
        self.build(change, "이어졌습니다")


class Command(unittest.TestCase):
    def test_no_design(self):
        self.assertEqual(recipe.main([]), 2)

    def test_players_and_unit(self):
        """인원과 유닛을 바꿔도 이름, 능력치, 트리거가 함께 바뀐다."""
        d = example(EXAMPLES[0])
        used = {s["unit"] for _, s in D.fighters(d)}
        key = next(iter(d["foes"]))
        free = next(u for u, row in D.known_units().items() if "적" in row[4] and u not in used
                    and not D.weapons(STATS, u) & {w for x in used for w in D.weapons(STATS, x)})
        D.swap(d, [f"{key}={free}"], STATS)
        d["players"], d["rooms"]["at"], d["crowd"], d["swarm"] = 1, d["rooms"]["at"][:1], [100], [1]
        out = os.path.join(FOLDER.name, "one.scx")
        recipe.build(out, d, STATS, measured=True)
        self.assertEqual(check_map.check(out)[0], [])
        self.assertIn(d["text"]["foes"][key], scmap.Cli(out).run("unitdef", "get", out, str(STATS[free]["id"])))

    def test_fewer_players(self):
        """--players 로 줄여도 1인의 보스 체력은 그대로다."""
        name = max(EXAMPLES, key=lambda n: example(n)["players"])
        out = os.path.join(FOLDER.name, "two.scx")
        judge, balance.judge = balance.judge, lambda *a: ([], [])
        try:
            self.assertEqual(recipe.main(["--design", os.path.join(HERE, "examples", name + ".json"), "--players", "2", out]), 0)
        finally:
            balance.judge = judge
        text, d = scmap.Cli(out).trigger_text(), example(name)
        boss = d["villages"][0]["boss"]
        full = round(boss["hp"] * d["crowd"][1] / 100)
        self.assertIn(f'"{boss["unit"]}", {round(d["crowd"][0] * 100 / d["crowd"][1])}, 0, "arena"', text.replace(", All, ", ", 0, "))
        self.assertIn(f"체력     : {full}", re.sub(r"체력\s*:", "체력     :", scmap.Cli(out).run("unitdef", "get", out, str(STATS[boss["unit"]]["id"]))))

    def test_extra(self):
        """추가 트리거와 추가 배치가 붙는다."""
        d = example(EXAMPLES[0])
        x, y = d["home"]["at"]
        things = {"units": [{"unit": "Khalis Crystal", "at": [x, y + 3], "owner": 12, "invincible": True},
                            {"unit": "Mineral Field (Type 3)", "at": [x + 3, y + 3], "owner": 12, "resource": 75}],
                  "locations": [{"name": "gift", "box": [x - 1, y + 2, x + 2, y + 5]}]}
        extra = ('Trigger("Player 1"){\nConditions:\n\tBring("Current Player", "Men", "gift", At least, 1);\n\tDeaths("Player 8", "{our phase}", Exactly, 0);\n\n'
                 'Actions:\n\tSet Resources("Current Player", Add, 50, ore);\n\tSet Deaths("Current Player", "{free 1}", Set To, 1);\n}')
        out = os.path.join(FOLDER.name, "extra.scx")
        recipe.build(out, d, STATS, extra, things, measured=True)
        self.assertIn("gift", boxes_of(out))
        self.assertIn(75, [u["resource"] for u in scmap.Cli(out).units()])
        self.assertIn('"gift"', scmap.Cli(out).trigger_text())


if __name__ == "__main__":
    unittest.main(verbosity=1)
