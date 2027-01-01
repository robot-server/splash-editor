#!/usr/bin/env python3
"""배운 맵 없이 도는 검사: python3 test_recipe.py [시험 이름]   (SPLASH_CLI, SC_INSTALL 필요)

예시로 맵을 만들어 저장된 것을 다시 읽고, 규칙은 trigger_run 으로 한 판을 따라가 본다. 일부러 망친 설계가 거절되는지도 본다.
"""
import copy
import functools
import os
import re
import struct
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


def with_charm(d):
    """부활 부적은 예시에 없는 선택 항목이라 사막 마을에 얹어서 본다."""
    d["options"] = {"charm": {"at": [21, 108], "village": "well", "price": 180, "max": 2, "name": "부활 부적", "sign": "Terran Flag Beacon", "text": {
        "shop": "부적 {price}", "cost": "{charm} {price}골드", "bought": "{have}/{max}", "full": "{max}개까지", "used": "{name|을} 살렸습니다"}}}


def with_old_units(d):
    """원본에 있던 것 가운데 예시에 안 쓴 것: 탱크 영웅, 러커, 지도에서 안 보이는 무리."""
    rider = next(c for c in d["classes"] if c["id"] == "rider")
    rider["stages"] = [{"unit": "Terran Siege Tank (Tank Mode)", "hp": 600, "armor": 0, "damage": 40, "siege": 90, "bonus": 3},
                       {"unit": "Edmund Duke (Tank Mode)", "hp": 1100, "armor": 1, "damage": 60, "bonus": 4}]
    d["foes"].update(lurk={"unit": "Zerg Lurker", "hp": 1, "armor": 0, "damage": 60}, shade={"unit": "Protoss Dark Templar", "hp": 100, "armor": 0, "damage": 10})
    d["text"]["foes"].update(lurk="숨는 가시", shade="그림자")
    zone = d["zones"][0]
    zone["packs"] = [{"mark": "lurk", "roam": 2, "group": [["lurk", 1]]}, {"mark": "shade", "roam": 2, "group": [["hound", 3]], "trap": True}]


def hero(d, cid, *units):
    """영웅 하나를 다른 유닛으로 바꾼다. 수치와 이름은 그대로 두고, 모습이 줄면 뒤의 것은 뺀다."""
    c = next(c for c in d["classes"] if c["id"] == cid)
    c["stages"] = [{**s, "unit": u} for s, u in zip(c["stages"], units)]
    for s in c["stages"]:
        if not STATS[s["unit"]]["shields"]:
            s["hp"] += s.pop("shields", 0)
    d["text"]["classes"][cid]["names"] = d["text"]["classes"][cid]["names"][:len(units)]


def with_fliers(d):
    """나는 영웅, 숨는 영웅, 러커 영웅, 캐리어 보스, 나는 적, 다른 건물로 막은 문, 메딕 주민."""
    hero(d, "guard", "Protoss Arbiter")
    hero(d, "horn", "Protoss Dark Templar")
    hero(d, "needle", "Zerg Lurker")
    d["foes"]["burner"]["unit"], d["foes"]["biker"]["unit"] = "Mojo (Scout)", "Infested Duran"
    d["villages"][1]["boss"].update(unit="Gantrithor (Carrier)", tricks=[])
    d["gate_unit"], d["folk_unit"] = "Zerg Hydralisk Den", "Terran Medic"


def with_casters(d):
    """무기 없는 영웅(메딕), 리버 영웅, 숨는 적과 숨는 보스, 몸을 던지는 적, 프로브 적."""
    hero(d, "rifle", "Terran Medic")
    hero(d, "spark", "Warbringer (Reaver)")
    d["foes"]["stalker"]["unit"], d["foes"]["soldier"]["unit"], d["foes"]["hound"]["unit"] = "Protoss Dark Templar", "Infested Terran", "Protoss Probe"
    d["villages"][1]["boss"].update(unit="Edmund Duke (Tank Mode)")
    d["villages"][2]["boss"].update(unit="Zeratul (Dark Templar)")


VARIANTS = {"charm": ("desert", with_charm), "tank": ("river", with_old_units), "fliers": ("station", with_fliers), "casters": ("river", with_casters)}


def file(name):
    return os.path.join(HERE, "examples", VARIANTS.get(name, (name,))[0] + ".json")


def example(name):
    d = D.load(file(name))
    if name in VARIANTS:
        VARIANTS[name][1](d)
    return d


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
        self.wait(self.d["final"].get("gather", 0) + 1)

    def win(self, players):
        self.finish(players)
        if self.d.get("final"):
            self.wait(4)
            self.clear(players[0], "final")
        self.wait(rules.READ + 3)


def teams(d, count):
    """사람마다 고를 영웅. 한 영웅을 여럿이 고를 수 있으면 되풀이해 나눈다."""
    ids, size = [c["id"] for c in d["classes"]] * D.copies(d), d["party"]["size"]
    return [ids[size * n:size * (n + 1)] for n in range(count)]


def many(d, v, heads):
    """heads 명일 때 보스와 함께 나오는 적의 수."""
    return sum(n for _, n in D.crew(d, v, heads))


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
        for p, team in zip(players, teams(t.d, len(players))):
            t.pick(p, *team)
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
        for p in range(2, D.copies(t.d) + 1):
            self.assertEqual(len(t.g.find(7, t.d["classes"][0]["stages"][0]["unit"], f"show {ids[0]}")), D.copies(t.d) - p + 1)
            t.g.deaths[p, t.slot["my first"]] = 0
            t.pick(p, ids[0])
            self.assertEqual(t.my(p, "first"), 1, "남은 견본만큼 고른다")
            if t.size > 1:
                t.pick(p, ids[0])
                self.assertEqual(t.my(p, "second"), 0, "같은 영웅 둘은 못 데려간다")
        if D.copies(t.d) == 1:
            t.pick(2, ids[0])
            self.assertEqual(t.my(2, "first"), 0, "이미 고른 영웅은 못 고른다")
        self.assertFalse(t.g.find(7, where=f"pad {ids[0]}"), "다 데려간 비콘은 치운다")
        self.assertEqual(t.my(1, "state"), rules.FIELD)
        self.assertEqual(len(t.heroes(1, "room 1")), t.size)
        self.assertTrue(t.g.find(1, t.d["token"], "inn home"))
        mine = {u for c in t.d["classes"][:t.size] for u in D.tools_of(t.d, STATS, c)}
        self.assertEqual({u[1] for u in t.g.find(1, "Buildings")}, mine)
        self.assertFalse(t.g.find(7, "Any unit", "room 1"), "안 쓰는 강화 건물은 치운다")
        t.pick(2, *ids[t.size:2 * t.size - (D.copies(t.d) > 1)])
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
        purse = D.purse(t.d)
        for p in (1, 2):                                     # 원본처럼 잡을 때마다면 잡은 사람 몫, 무리에 gold 를 적었으면 함께 싸운 사람 모두
            got = (2 * many * purse["kill"] if p == 1 else 0) if purse else z["packs"][0]["gold"]
            self.assertEqual((t.my(p, "state"), t.g.ore[p]), (rules.FIELD, got))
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
            self.assertEqual(len(t.g.find(8, "Men", a)), 1 + many(t.d, v, sum(x == rules.BATTLE for x in both)))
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

    # --- 원본의 나는 보스, 리버, 골드, 주민 ---

    def test_flying_boss(self):
        """나는 보스가 벽 너머로 나가도 이긴 것이 되지 않고, 모두 지면 한 마리만 제자리로 돌아간다."""
        v = self.need(next((v for v in example(self.NAME)["villages"] if D.flies(STATS, v["boss"]["unit"])), None))
        t = self.table((1,))
        t.before(v)
        t.touch(1, v)
        a, unit = t.hall[v["id"]], v["boss"]["unit"]
        self.assertIn(f"sky {a}", t.g.boxes)
        for spot in ((t.g.boxes[a][0] - 20, t.g.boxes[a][1] + 50), (40, 40)):
            boss = t.g.find(8, unit)[0]
            for u in t.g.find(8, "Men", a):
                if u is not boss:
                    t.g.kill(u, 1)
            boss[2:4] = spot
            t.wait(3)
            self.assertEqual((t.our(f"saved {v['id']}"), t.my(1, "state")), (0, rules.BATTLE))
        t.lose(1, a)
        t.wait(1)
        self.assertEqual([t.g.inside(u, f"lair {v['id']}") for u in t.g.find(8, unit)], [True])
        t.rescue(1, v)
        self.assertEqual(t.our(f"saved {v['id']}"), 1)

    def test_last_flier(self):
        """마지막 싸움의 나는 보스가 방 밖에 있으면 아직 안 끝난 것이다."""
        final = self.need(example(self.NAME).get("final"))
        unit = self.need(next((b["unit"] for b in final["bosses"] if D.flies(STATS, b["unit"])), None))
        t = self.table((1,))
        t.finish((1,))
        t.wait(5)
        boss = t.g.find(8, unit)[0]
        for u in t.g.find(8, "Men", "final"):
            if u is not boss:
                t.g.kill(u, 1)
        boss[2:4] = [40, 40]
        t.wait(2)
        self.assertEqual(t.our("phase"), rules.END)
        t.g.kill(boss, 1)
        t.wait(1)
        self.assertEqual(t.our("phase"), rules.WON)

    def test_reaver_is_fed(self):
        """리버는 싸우는 동안 스캐럽을 계속 받고, 주인에게 스캐럽 생산이 열려 있다."""
        v = self.need(next((v for v in example(self.NAME)["villages"] if v["boss"]["unit"] in D.AMMO), None))
        t = self.table((1,))
        t.before(v)
        t.touch(1, v)
        fed = t.g.fed
        t.wait(2)
        self.assertGreater(t.g.fed, fed + 10)
        chk = compare_maps.load(made(self.NAME))
        scarab = STATS[D.AMMO[v["boss"]["unit"]]]["id"]
        self.assertEqual((chk["PUNI"][7 * 228 + scarab], chk["PUNI"][2964 + 7 * 228 + scarab]), (1, 0))

    def test_gold_by_kill(self):
        """잡을 때마다 골드를 받고, 정한 마릿수까지만 받는다."""
        purse = self.need(D.purse(example(self.NAME)))
        t = self.table()
        for kills, want in ((1, 1), (5, 5), (purse["most"], purse["most"]), (purse["most"] + 50, purse["most"])):
            t.g.kills[1] = kills
            t.g.step(2)
            self.assertEqual((t.g.ore[1], t.g.ore[2]), (want * purse["kill"], 0))

    def test_folk_talk(self):
        """주민은 다가간 사람에게 한 번씩만 말한다."""
        talk = self.need(example(self.NAME)["text"].get("folk"))
        t = self.table()
        for where, words in talk.items():
            for n, line in enumerate(words, 1):
                self.assertTrue(t.g.find(7, rules.folk(t.d), f"talk {where} {n}"))
                before = len(t.g.log[1])
                t.my(1, "calm")
                t.go(1, f"talk {where} {n}", 1)
                t.go(1, "inn home", 1)
                t.go(1, f"talk {where} {n}", 1)
                said = [x for x in t.g.log[1][before:] if rules.esc(line)[:12] in x]
                self.assertEqual(len(said), 1, line)
                t.go(1, "inn home", 1)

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
                said = len(t.g.log[1])
                t.go(1, f"promote {n} {order}", 30)
                self.assertTrue(t.g.find(1, stages[min(n, len(stages)) - 1]), "골드가 모자라면 그대로다")
                self.assertTrue(t.g.find(1, t.d["token"], f"promote {n} {order}"), "밀어내지 않는다")
                self.assertFalse([x for x in t.g.log[1][said:] if str(up["gold"]) in x], "값을 글로 띄우지 않는다")
                t.g.score[1], t.g.ore[1] = up["exp"], up["gold"]
                t.g.step(2)                                   # 그대로 서 있으면 모이는 순간 된다
                if n < len(stages):
                    self.assertTrue(t.g.find(1, t.d["token"], f"off promote {n} {order}"), "하고 나면 비콘 밖으로 내려놓는다")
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
        self.assertEqual((t.g.ore[1], t.g.gas[1]), (shop["price"] + 5, gas + shop["points"]), "한 번 올리면 하나만 사진다")
        t.go(1, "forge", 200)
        self.assertEqual((t.g.ore[1], t.g.gas[1]), (5, gas + 2 * shop["points"]))
        said = len(t.g.log[1])
        t.go(1, "forge", 200)
        self.assertEqual((t.g.ore[1], len(t.g.log[1])), (5, said), "모자라면 글도 없고 그대로다")
        self.assertTrue(t.g.find(1, t.d["token"], "forge"))
        t.g.ore[1] = shop["price"]
        t.g.step(1)
        self.assertEqual(t.g.ore[1], 0, "모이는 순간 사진다")

    def test_charm(self):
        shop = self.need(example(self.NAME).get("options", {}).get("charm"))
        t = self.table((1,))
        v = t.village(lambda v: v["id"] == shop["village"])
        t.before(v)
        t.rescue(1, v)
        t.go(1, "inn home")
        t.g.ore[1] = shop["max"] * shop["price"] + 30
        for _ in range(shop["max"] + 1):
            t.go(1, "charm", 100)
        self.assertEqual((t.my(1, "charm"), t.g.ore[1]), (shop["max"], 30))
        t.go(1, "inn home")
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
        for players in [(1,), (seats,), (1, seats), (2, 4), tuple(range(1, seats + 1))]:
            with self.subTest(players=players):
                t = self.table(players)
                t.win(players)
                self.assertEqual(t.g.ended, {p: "Victory" for p in players})

    def test_final(self):
        final = self.need(example(self.NAME).get("final"))
        t = self.table()
        enter, t.enter_final = t.enter_final, lambda p: None
        t.finish((1, 2))
        for p in (1, 2):
            for u in t.heroes(p, "Anywhere"):
                u[4] = 40
        del t.enter_final
        enter(1)
        self.assertEqual(t.our("phase"), rules.END)
        for p in (1, 2):
            self.assertEqual(t.my(p, "state"), rules.LAST)
            self.assertEqual({u[4] for u in t.heroes(p, "final")}, {100 if final.get("gather") else 40}, "gather 를 안 적으면 다친 몸 그대로 간다")
        self.assertEqual(len(t.g.find(8, "Men", "final")), len(final["bosses"]) + many(t.d, final, 2))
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
        self.assertEqual(len(t.g.find(8, "Men", "final")), len(final["bosses"]) + many(t.d, final, 2))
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

    def test_headcount(self):
        """사람이 늘면 보스전에 나오는 적의 수만 는다. 체력은 그대로다. 나간 사람은 안 세고, 고르는 중인 사람은 센다. 끄면 늘 가득 찼을 때의 수다."""
        v = next(v for v in example(self.NAME)["villages"] if "gate" not in v and v["boss"].get("call", "모두") == "모두")
        seats = example(self.NAME)["players"]

        def met(players, change=None, before=lambda t: None):
            t = self.table(players, change)
            before(t)
            t.touch(players[0], v)
            a = t.hall[v["id"]]
            self.assertEqual([u[4] for u in t.g.find(8, v["boss"]["unit"], a)], [100])
            return len(t.g.find(8, "Men", a)) - 1
        want = {h: many(example(self.NAME), v, h) for h in range(1, seats + 1)}
        self.assertEqual(sorted(want.values()), list(want.values()))
        self.assertGreater(want[seats], want[1])
        for h in (1, 3, seats):
            self.assertEqual(met(tuple(range(1, h + 1))), want[h], h)
        self.assertEqual(met((1, 2, 3), before=lambda t: (t.g.leave(2), t.wait(4))), want[2], "나가면 그만큼 준다")
        off = lambda d: d.update(headcount="끔")
        self.assertEqual(met((1,), off), want[seats])
        t = Table(self.NAME, (1, 2, 3))
        t.pick(1, *teams(t.d, 1)[0])
        t.touch(1, v)
        self.assertEqual(len(t.g.find(8, "Men", t.hall[v["id"]])) - 1, want[3], "고르는 중이어도 센다")


for _name in [*EXAMPLES, *VARIANTS]:
    globals()[f"Rules{_name.capitalize()}"] = type(f"Rules{_name.capitalize()}", (Rules, unittest.TestCase), {"NAME": _name})


class OldUnits(unittest.TestCase):
    """탱크 영웅, 러커, 안 보이는 무리. 원본에 있던 것이다."""

    def table(self):
        t = Table("tank", (1,))
        t.pick(1, "rider", "rifle")
        return t

    def test_siege(self):
        """시즈 모드로 죽어도 탱크로 돌아오고, 시즈 모드로 있어도 승급한다."""
        t = self.table()
        t.meet(1, t.d["zones"][0])
        t.wait(1.5)
        tank = t.g.find(1, "Terran Siege Tank (Tank Mode)")[0]
        tank[1] = "Terran Siege Tank (Siege Mode)"
        t.g.kill(tank)
        t.g.step(2)
        self.assertEqual(len(t.g.find(1, "Terran Siege Tank (Tank Mode)", "room 1")), 1)
        t.clear(1, t.hall[t.d["zones"][0]["id"]])
        t.wait(2)
        up = t.d["promote"][0]
        for vid in D.order(t.d)[:2]:
            t.rescue(1, t.village(lambda v: v["id"] == vid))
        t.g.find(1, "Terran Siege Tank (Tank Mode)")[0][1] = "Terran Siege Tank (Siege Mode)"
        t.g.score[1], t.g.ore[1] = up["exp"], up["gold"]
        t.go(1, "promote 1 first")
        self.assertTrue(t.g.find(1, "Edmund Duke (Tank Mode)"))
        self.assertFalse(t.g.find(1, "Terran Siege Tank (Siege Mode)"))

    def test_bytes(self):
        """시즈 모드 연구와 피해, 러커 주인의 버로우가 저장돼 있다."""
        d, path = example("tank"), made("tank")
        self.assertEqual(recipe.read_back(path, d, STATS), [])
        self.assertEqual(D.skills(d), ["stim", "siege"])
        tech = compare_maps.load(path)["PTEx"]
        self.assertEqual([tech[528 + p * 44 + 5] for p in range(8)], [1] * 6 + [0] * 2)
        self.assertEqual((tech[7 * 44 + 11], tech[528 + 7 * 44 + 11], tech[1144 + 7 * 44 + 11]), (1, 0, 0))

    def test_unseen_pack(self):
        """안 보이는 무리에 닿으면 적은 것이 나온다."""
        t = self.table()
        zone = t.d["zones"][0]
        for u in t.g.find(8, "Zerg Lurker"):                # 같은 지역의 다른 무리가 겹쳐 서 있지 않게
            t.g.units.remove(u)
        t.meet(1, zone, 1)
        self.assertEqual(len(t.g.find(8, "Zerg Zergling", t.hall[zone["id"]])), 3)


class AnyUnit(unittest.TestCase):
    """목록에 없던 유닛으로 바꾼 설계가 맵이 되고, 저장본에 그 유닛이 맞게 들어 있다."""

    def test_saved(self):
        for name in ("fliers", "casters"):
            d, path = example(name), made(name)
            self.assertEqual(recipe.read_back(path, d, STATS), [])
            self.assertEqual(check_map.check(path)[0], [])
            self.assertEqual([k for k in check_buttons.reach(compare_maps.load(path))[1] if k[3]], [])
            trig = compare_maps.load(path)["TRIG"]           # 만드는 액션(44)의 유닛 번호. 글로 읽으면 이름이 다르게 나오는 유닛이 있다
            made_by = {struct.unpack_from("<H", trig, a + 24)[0] for o in range(0, len(trig) - 2399, 2400) for a in range(o + 320, o + 2368, 32) if trig[a + 26] == 44}
            placed = {u["type_name"] for u in scmap.Cli(path).units()}
            for where, s in D.fighters(d):
                self.assertIn(STATS[s["unit"]]["id"], made_by, where)
            self.assertLessEqual({s["unit"] for c in d["classes"] for s in c["stages"][:1]} | {v["boss"]["unit"] for v in d["villages"]} | {d["gate_unit"]}, placed)
            self.assertIn(D.EYE if name == "casters" else D.folk_unit(d), placed)
            self.assertTrue(any("제대로 못 쟀습니다" in x and "영웅" in x for x in D.remarks(d, STATS)))

    def test_flying_hero_stays(self):
        """나는 영웅이 벽을 넘어가면 제자리로 불려 온다. 숨는 영웅이 있으면 적이 사람의 시야를 나눠 받는다."""
        t = Table("fliers", (1,))
        t.pick(1, "guard")
        ship = t.g.find(1, "Protoss Arbiter")[0]
        ship[2:4] = [30, 30]
        t.g.step(1)
        self.assertTrue(t.g.find(1, "Protoss Arbiter", "room 1"))
        z = t.zone()
        t.meet(1, z)
        ship[2:4] = [30, 30]
        t.g.step(1)
        self.assertTrue(t.g.find(1, "Protoss Arbiter", t.hall[z["id"]]))
        self.assertEqual(t.my(1, "state"), rules.BATTLE)
        self.assertTrue([r for r in t.g.rows if r["who"] == ["Player 8"] and ("Run AI Script", ["+Vi0"]) in r["do"]])

    def test_ammo(self):
        """리버 영웅과 캐리어 보스는 싸우는 동안 탄을 받는다. 주인에게 탄의 생산이 열려 있다."""
        t = Table("casters", (1,))
        t.pick(1, "spark", "cannon")
        fed = t.g.fed
        t.meet(1, t.zone())
        t.wait(1)
        self.assertGreater(t.g.fed, fed + 5)
        chk, other = compare_maps.load(made("casters"))["PUNI"], compare_maps.load(made("fliers"))["PUNI"]
        self.assertEqual([chk[p * 228 + 85] for p in range(8)], [1] * 6 + [0, 0])
        self.assertEqual(other[7 * 228 + 73], 1)

    def test_balance_runs(self):
        """목록에 없던 유닛도 모의가 멎지 않고 돈다."""
        for name in ("fliers", "casters"):
            d = example(name)
            for h in balance.counts(d):
                balance.trial(d, STATS, d["villages"][1], 5, h, 2)
            self.assertTrue(all(set(c["id"] for c in team) - set(D.helpers(d, STATS)) for team in balance.picks(d, 6, 1)))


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
            chk = compare_maps.load(path)["PUPx"]
            for up in {u for c in d["classes"] for u in D.upgrades_of(STATS, c)}:
                self.assertEqual([(chk[p * 61 + up], chk[732 + p * 61 + up]) for p in range(d["players"])], [(255, 0)] * d["players"], "0단계에서 255단계까지")
            want = {u for c in d["classes"] for u in D.tools_of(d, STATS, c)}
            boxes, units = boxes_of(path), scmap.Cli(path).units()
            for i in range(1, d["players"] + 1):
                l, t, r, b = boxes[f"room {i}"]
                self.assertLessEqual(want, {u["type_name"] for u in units if l <= u["x"] <= r and t <= u["y"] <= b})

    def test_buildings_are_powered(self):
        """프로토스 건물은 같은 방 파일런의 힘 안에 있고, 그 파일런도 고른 사람에게 함께 넘어간다. 멀면 거절한다."""
        for name in EXAMPLES:
            d, path = example(name), made(name)
            boxes = {k: v for k, v in boxes_of(path).items() if k.startswith("room ")}
            units = [(u["type_name"], u["x"], u["y"], u["owner"]) for u in scmap.Cli(path).units()]
            self.assertEqual(recipe.unlit(units, boxes), [])
            protoss = [c for c in d["classes"] if "Protoss Forge" in D.tools_of(d, STATS, c)]
            if not protoss:
                continue
            self.assertFalse(recipe.lit((3104, 3168), (2800, 3200)), "꺼져 있던 자리")
            self.assertTrue(recipe.lit((3488, 3136), (3584, 3120)))
            other = [(u, x, y, 1 if u == "Protoss Pylon" else p) for u, x, y, p in units]
            self.assertEqual(len(recipe.unlit(other, boxes)), 2 * d["players"], "주인이 다르면 꺼진다")
            for i in range(1, d["players"] + 1):
                t = Table(name, (i,))
                t.pick(i, protoss[0]["id"], *[c["id"] for c in d["classes"] if c is not protoss[0]][:t.size - 1])
                mine = [(u[1], u[2], u[3], u[0]) for u in t.g.find(i, "Buildings", f"room {i}")]
                self.assertLessEqual({"Protoss Forge", "Protoss Templar Archives", "Protoss Pylon"}, {u[0] for u in mine})
                self.assertEqual(recipe.unlit(mine, boxes), [])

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

    def test_rough_bosses_are_not_refused(self):
        """나는 보스와 리버는 모의로 못 재니 세게 적어도 거절하지 않고 알려 주기만 한다."""
        def strong(d):
            for v in d["villages"]:
                if D.hunted(STATS, v):
                    v["boss"].update(hp=9999, damage=900)
        bad, lines = self.judge("desert", strong)
        self.assertEqual(bad, [])
        self.assertRegex("\n".join(lines), "알림: .*(Battlecruiser|Reaver).*어림")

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
        self.refuse(lambda d: d["text"].pop("rise"), "text.rise", "volcano")
        self.refuse(lambda d: d.update(options={"shop": {}}), "options")
        self.refuse(lambda d: d["terrain"].pop("style"), "terrain.style")
        self.refuse(lambda d: d.update(bend={"wish": "그냥"}), "bend 에 모르는")
        self.refuse(lambda d: d.update(bend={"similar": ""}), "사용자가 한 말")

    def test_core(self):
        self.refuse(lambda d: d.update(classes=d["classes"][:3]), "4명 이상")
        self.refuse(lambda d: (d.update(players=4), d["rooms"].update(at=d["rooms"]["at"][:4])), "bend.players")
        self.refuse(lambda d: d["growth"].update(attack=20), "growth.why")
        self.refuse(lambda d: d["growth"].update(start=3), "growth.why")
        self.refuse(lambda d: d.update(headcount="조금"), "headcount")
        self.refuse(lambda d: d["villages"][0].update(crowd=[["blade", 9, 3]]), "줄지 않아야")

        def knot(d):                                # 두 마을의 문이 서로를 기다린다
            a, b = d["villages"][-2:]
            a["gate"]["after"], b["gate"]["after"] = [b["id"]], [a["id"]]
        self.refuse(knot, "안 열립니다")
        self.refuse(lambda d: [z.update(level=9) for z in d["zones"]], "level 1")
        self.refuse(lambda d: d["zones"][0].update(arena="cave"), "arenas 에 없습니다")
        self.refuse(lambda d: d["arenas"]["field"].update(foes=["center"]), "ours 는")
        self.refuse(lambda d: d.update(options={"scale": {"boss": [1]}}), "headcount")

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
        self.refuse(lambda d: next(iter(d["foes"].values())).update(unit="Aldaris (Templar)"), "트리거로 만들 수 없습니다")
        self.refuse(lambda d: d["villages"][0]["boss"].update(unit="Arcturus Mengsk (Battlecruiser)"), "트리거로 만들 수 없습니다")
        self.refuse(lambda d: d["villages"][0]["boss"].update(unit="Zerg Sunken Colony"), "건물이라")
        self.refuse(lambda d: d["villages"][0]["boss"].update(unit="Terran Siege Tank (Siege Mode)"), "Tank Mode")
        self.refuse(lambda d: d["villages"][0]["boss"].update(unit="Infested Terran"), "가만히 있어도")
        self.refuse(lambda d: d["villages"][0]["boss"].update(unit="Zerg Broodling"), "저절로 사라")
        self.refuse(lambda d: d["villages"][0]["boss"].update(unit="Protoss High Templar"), "질 수가 없습니다")
        self.refuse(lambda d: d["foes"]["blade"].update(unit="Protoss Corsair"), "질 수가 없습니다")
        self.refuse(lambda d: hero(d, "wolf", "Zerg Mutalisk"), "하늘을 쏘는 적이 없어")
        self.refuse(lambda d: (hero(d, "scout", "Terran Medic"), hero(d, "torch", "Protoss High Templar")), "때릴 무기가 없습니다")
        self.refuse(lambda d: d["villages"][2].update(boss={**d["villages"][2]["boss"], "unit": "Protoss Carrier", "tricks": [{"do": "guard"}]}), "인터셉터가 부하로")
        self.refuse(lambda d: d.update(gate_unit="Zerg Beacon"), "gate_unit")
        self.refuse(lambda d: d.update(folk_unit="Nuclear Missile"), "folk_unit")
        self.refuse(lambda d: d["text"].update(win="골드 {gold}"), "packs 에 gold 가 없습니다")
        self.refuse(lambda d: d["text"].update(folk={"nowhere": ["안녕"]}), "text.folk")
        self.refuse(lambda d: d["villages"][0]["boss"].update(unit=d["villages"][1]["boss"]["unit"]), "같은 유닛")
        self.refuse(lambda d: d["zones"][0]["packs"][0].update(mark="walker"), "trap: true")
        self.refuse(lambda d: d["villages"][0]["boss"].update(tricks=[{"do": "fly"}]), "tricks")
        self.refuse(lambda d: d["villages"][0].update(gives=[{"do": "mate", "id": "dog"}]), "mates 에 없습니다")
        self.refuse(lambda d: d["villages"][0]["boss"].update(tricks=[{"do": "guard"}]), "guard 는 부하가")
        self.refuse(lambda d: d.update(signs={"pad": "Zerg Beacon"}), "비콘은 쓰임마다")
        self.refuse(lambda d: d.update(sounds={"boss": "bang"}), "sounds")

    def test_words_and_horde(self):
        self.refuse(lambda d: d["text"].update(level="\x03레벨 {level}\x02은 끝"), "조사가 틀립니다")
        self.refuse(lambda d: d["villages"][-1].update(escort=[[next(iter(d["foes"])), 30]]), "마리까지입니다")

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
            d["players"], d["rooms"]["at"], d["bend"] = 3, d["rooms"]["at"][:3], {"players": "셋이 할 맵"}      # 뒤의 세 방은 메운 땅에 걸린다
            d["terrain"].update(layers=[{"paint": "Dirt", "shapes": [{"places": 2}, {"roads": 4}, {"circle": [43, 62, 36]}]}, *rooms], doodads=0)
        self.build(bare, "빈 벌판", "volcano")
        d = example("volcano")
        bare(d)
        d["bend"]["terrain"] = "온통 모래뿐인 황량한 사막으로"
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
        for p, team in zip(players, teams(d, len(players))):
            t.pick(p, *team)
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
            d["text"]["folk"] = {k: v for k, v in d["text"]["folk"].items() if k in keep}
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
            d["text"].update(again="\x03다시 준비하세요.", few="{left}번 남음", goal=d["text"]["goal"] + "\n{falls}번 쓰러지면 집니다.")
            d["lose"] = {"falls": 60}
        self.ask("desert", change, "again")

    def test_headcount_off(self):
        """인원 보정은 꺼 줘"""
        self.ask("station", lambda d: d.update(headcount="끔"), "off")

    def test_level_cap(self):
        """업글은 20까지만"""
        def change(d):
            d["growth"].update(attack=20, armor=20, why="업글은 20까지만")
        self.ask("desert", change, "cap")
        chk = compare_maps.load(_made["cap"])["PUPx"]
        self.assertEqual({chk[u] for c in example("desert")["classes"] for u in D.upgrades_of(STATS, c)}, {20})

    def test_four_seats(self):
        """4인용으로"""
        def change(d):
            d["players"], d["rooms"]["at"], d["bend"] = 4, d["rooms"]["at"][:4], {"players": "4인용으로"}
        self.ask("station", change, "four", players=(1, 4))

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
        d["players"], d["rooms"]["at"], d["bend"] = 1, d["rooms"]["at"][:1], {"players": "혼자 할 맵"}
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
