#!/usr/bin/env python3
"""배운 맵 없이 도는 시험: python3 test_recipe.py [-v] [Rules|Vacant|Upgrades|Bad|Maps ...]   (SC_INSTALL, SPLASH_CLI 필요)

규칙은 recipe 가 낸 트리거 글을 world.py 의 해석기로 그대로 돌려 본다. 게임에서 해 본 것은 아니다. 묶음마다 1~2분 걸린다.
"""
import copy
import itertools
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import design as D  # noqa: E402
import likeness  # noqa: E402
import play  # noqa: E402
import recipe  # noqa: E402
import rules  # noqa: E402
import scmap  # noqa: E402
import terrain  # noqa: E402
import world as W  # noqa: E402

STATS = D.unit_stats()
NAMES = ("canyon", "frozen", "robots", "jungle")
P7, P8 = W.P7, W.P8
_cache = {}


def load(name="canyon"):
    return copy.deepcopy(D.load(os.path.join(HERE, "examples", name + ".json")))


def made(name="canyon", cycles=2, change=None):
    """밑그림 땅에 놓은 자리와 트리거. 지형 도구 없이 규칙만 본다. change 는 설계를 고치는 함수다."""
    key = (name, cycles)
    if change or key not in _cache:
        d = load(name)
        if change:
            change(d)
        D.check(d, STATS)
        script = rules.Script(d, STATS, cycles=cycles)
        row = d, play.flat_plan(d, STATS), script.build(), script.var
        if change:
            return row
        _cache[key] = row
    return _cache[key]


def world(roles, name="canyon", cycles=2, peace=True, pick=True, seconds=6, change=None):
    """roles: {1: "town", 2: "bow"}. 고르는 데까지 하고 준다. peace 면 싸우지 않는다."""
    d, plan, text, var = made(name, cycles, change)
    w = W.World(text, copy.deepcopy(d), STATS, plan, set(roles), cycles=cycles, seed=1)
    w.var, w.peace = var, peace
    w.step(1)
    if pick:
        play.seat(w, {f"Player {i}": r for i, r in roles.items() if r})
        w.step(2 * seconds)
    return w


def val(w, who, name):
    return w.dead.get((who, w.var[name]), 0)


def heard(w, who, key, group=None):
    """그 글을 몇 번 봤나. 그때그때 바뀌는 이름은 아무 글자나 맞는 것으로 본다."""
    text = (w.d["text"][key] if group is None else w.d["text"][key][group]).split("\n")[0]
    words, spare = D.names(w.d), {}
    for m in re.finditer(r"\{(\w+)(\|[^}]*)?\}", text):
        if m[1] not in rules.COLORS and m[1] not in words or m[1] in ("price", "name"):
            spare[m[1]] = "\0"
    probe = re.sub(r"\0[가-힣]?", ".*?", re.escape(rules.rich(text, **{**words, **spare})).replace("\\\0", "\0"))
    return sum(p == who and bool(re.search(probe, t)) for _, p, t in w.said)


def body(w, who, unit):
    return next((u for u in w.units if u.owner == who and u.s.name == unit and not u.safe), None)


def go(w, u, where):
    u.x, u.y = w.centre(where)
    u.goal = None


def roles_of(d):
    return [*[b["id"] for b in D.bases(d)], *[c["id"] for c in D.heroes(d)["classes"]]]


def finish(w, k):
    """k 번째 구역의 목표를 이룬다."""
    z = w.d["zones"][k - 1]
    if "boss" in z["goal"]:
        w.kill(body(w, P8, z["boss"]["unit"]))
    elif "raze" in z["goal"]:
        for u in [u for u in w.units if u.owner == P8 and u.s.name == z["goal"]["raze"] and w.inside(u, f"zone {z['id']}")]:
            w.kill(u)
    else:
        w.dead[(P8, w.var[f"hold {k}"])] = z["goal"]["hold"]
    w.step(6)


class Each(unittest.TestCase):
    def each(self, need=lambda d: True):
        for name in NAMES:
            if need(load(name)):
                with self.subTest(name):
                    yield name

    def bases(self, test):
        for name in NAMES:
            for j, b in enumerate(D.bases(load(name)), 1):
                if test(b):
                    with self.subTest(name, base=b["id"]):
                        yield name, j, b

    def quiet(self, w):
        """게임이 무시하는 자리(빈 자리, 나간 자리, P9~P12)에 아무것도 적거나 만들지 않았다."""
        self.assertEqual({k: n for k, n in w.ignored.items() if k[0] not in ("Set Resources", "Set Score")}, {})


class Rules(Each):
    def test_every_role_can_be_picked(self):
        for name in self.each():
            d = load(name)
            for role in roles_of(d):
                w = world({1: role}, name)
                self.assertEqual(val(w, P8, "phase"), rules.PLAY)
                self.assertEqual(w.count("Player 1", d["choose"]["unit"]), 0)
                self.assertEqual(heard(w, "Player 1", "picked", role), 1)
                for b in D.bases(d):
                    first = D.works_of(b)
                    self.assertEqual((w.count("Player 1", first) > 0, w.count(P7, first) > 0), (role == b["id"], role != b["id"]))

    def test_taken_role_turns_you_back(self):
        for name in self.each():
            first = roles_of(load(name))[0]
            w = world({1: first, 2: first}, name)
            self.assertEqual(sorted(val(w, p, "role") for p in ("Player 1", "Player 2")), [0, 1])
            self.assertGreaterEqual(heard(w, "Player 2", "full"), 1)
            self.assertEqual(val(w, P8, "phase"), rules.CHOOSE)
            self.assertTrue(w.inside(body(w, "Player 2", w.d["choose"]["unit"]), "choose"))

    def test_nobody_waits_for_an_absent_mind(self):
        """안 고르는 사람이 있어도 시간이 지나면 겹치지 않는 역할을 받고 시작한다."""
        for name in self.each():
            for n in (1, load(name)["players"]):
                w = world({i: None for i in range(1, n + 1)}, name, pick=False)
                w.step(2 * (w.d["choose"]["seconds"] + 14))
                got = [val(w, f"Player {i}", "role") for i in range(1, n + 1)]
                self.assertTrue(all(got) and len(set(got)) == n, got)
                self.assertEqual(val(w, P8, "phase"), rules.PLAY)

    def test_exiled_leader_returns(self):
        for name, j, b in self.bases(lambda b: "exile" in b.get("leader", {}).get("then", {})):      # 선택 항목
            w, works = world({1: b["id"]}, name), D.works_of(b)
            before = w.count("Player 1", works)
            w.kill(body(w, "Player 1", b["leader"]["unit"]))
            w.step(4)
            self.assertEqual((w.count("Player 1", works), w.count(P7, works), val(w, P8, f"base {j}")), (0, before, 0))
            w.step(2 * (b["leader"]["then"]["exile"] + 4))
            self.assertEqual((w.count("Player 1", works), w.count(P7, works)), (before, 0))
            self.assertEqual(w.count("Player 1", b["leader"]["unit"]), 1)
            self.assertFalse(w.over)

    def test_lost_base_is_lost_for_good(self):
        """원본: 우두머리가 죽으면 거점이 통째로 컴퓨터 것이 되고, 일꾼과 돈으로 새로 시작한다. 여관도 새로 지어야 한다."""
        for name, j, b in self.bases(lambda b: "lost" in b.get("leader", {}).get("then", {})):
            w, hall, new = world({1: b["id"], 2: "camp"}, name), D.hall(b), b["leader"]["then"]["lost"]
            inn, worker, ore = next(i for i in w.d["inns"] if i.get("base") == b["id"]), D.RACES[b["race"]][1], w.ore["Player 1"]
            n = w.d["inns"].index(inn) + 1
            self.assertGreater(val(w, P8, f"inn {n}"), 0)
            w.kill(body(w, "Player 1", b["leader"]["unit"]))
            w.step(2 * 240)
            self.assertEqual((w.count("Player 1", hall), w.count(P7, hall), val(w, P8, f"base {j}")), (0, 1, 0))
            self.assertEqual((w.count("Player 1", worker), w.ore["Player 1"] - ore, w.gas["Player 1"]), (new["workers"], new["ore"], new["gas"]))
            self.assertEqual((w.over, heard(w, "Player 1", "seized"), val(w, P8, f"inn {n}")), ({}, 1, 0))
            w.make("Player 1", inn["unit"], *w.centre("rally " + w.d["zones"][0]["id"]))
            w.step(4)
            self.assertGreater(val(w, P8, f"inn {n}"), 0)
            self.assertEqual(w.centre("inn " + inn["id"]), w.centre("rally " + w.d["zones"][0]["id"]))
            w.leave("Player 1")                    # 나가면 컴퓨터의 여관이 다시 열린다
            w.step(40)
            self.assertGreater(val(w, P8, f"inn {n}"), 0)
            self.quiet(w)

    def test_inn_follows_the_building(self):
        """원본: 회복 자리가 지은 여관을 따라다닌다. 둘이면 먼저 지은 쪽, 부서지면 남은 쪽, 하나도 없으면 아무도 못 낫는다."""
        for name in self.each():
            d = load(name)
            for n, inn in [(n, i) for n, i in enumerate(d["inns"], 1) if "base" in i]:
                guest, owner = next(r for r in roles_of(d) if r in inn["for"] or "heroes" in inn["for"] and r not in [b["id"] for b in D.bases(d)]), inn["base"]
                for seats in ({1: owner, 2: guest}, {2: guest}):      # 사람이 맡았을 때와 컴퓨터가 맡았을 때
                    with self.subTest(name, inn=inn["id"], seats=seats):
                        w, who = world(seats, name), "Player 1" if 1 in seats else P7
                        unit = next((c["unit"] for c in D.heroes(d)["classes"] if c["id"] == guest), None) or next(iter(next(b for b in D.bases(d) if b["id"] == guest)["troops"]))
                        u = body(w, "Player 2", unit)

                        def heals(where):
                            u.hp = 1
                            go(w, u, "choose")
                            w.step(2 * (max(i["every"] for i in d["inns"]) + 2))
                            self.assertEqual(u.hp, 1)
                            u.x, u.y = where
                            w.step(4)
                            return u.hp > 1
                        first = body(w, who, inn["unit"])
                        here, there = (first.x, first.y + 60), (w.centre("rally " + d["zones"][0]["id"]))
                        self.assertTrue(heals(here))
                        w.make(who, inn["unit"], *there)
                        self.assertFalse(heals(there))
                        w.kill(first)
                        self.assertFalse(heals(here))
                        self.assertTrue(heals(there))
                        w.kill(body(w, who, inn["unit"]))
                        w.step(4)
                        self.assertEqual(val(w, P8, f"inn {n}"), 0)
                        self.assertFalse(heals(there))

    def test_lair_wakes_on_the_boss_and_the_count(self):
        """원본: 우두머리가 죽으면 적 쪽에 AI 가 켜지고, 많이 죽으면 적에게 큰돈이 들어간다."""
        for name in self.each(D.lairs):
            w = world({1: roles_of(load(name))[0]}, name)
            x = w.d["lairs"][0]
            first, rich = x["wakes"]
            w.step(40)
            self.assertEqual((w.awake, w.count(P8, D.RACES[x["race"]][0], "lair " + x["id"])), ([], 1))
            finish(w, [z["id"] for z in w.d["zones"]].index(first["after"]) + 1)
            self.assertEqual(w.awake, [(P8, D.LETTER[x["race"]] + D.AI[first["ai"]], "lair " + x["id"])])
            self.assertEqual(heard(w, "Player 1", "wake", x["id"]), 1)
            w.kills["Player 1"], w.kills[P7] = rich["kills"] - 1, 0
            w.step(4)
            self.assertEqual(w.ore.get(P8, 0), 0)
            w.kills[P7] = 1
            w.step(20)
            self.assertEqual((w.ore[P8], w.gas[P8], len(w.awake)), (rich["ore"], rich["gas"], 1))

    def test_heir_then_out(self):
        for name, j, b in self.bases(D.heir):
            w = world({1: b["id"], 2: next(r for r in roles_of(load(name)) if r != b["id"])}, name)
            w.kill(body(w, "Player 1", b["leader"]["unit"]))
            w.step(4)
            self.assertEqual(w.count("Player 1", D.heir(b)["unit"]), 1)
            self.assertFalse(w.over)
            w.kill(body(w, "Player 1", D.heir(b)["unit"]))
            w.step(36)
            self.assertEqual((w.over, val(w, P8, f"base {j}")), ({"Player 1": "Defeat"}, 0))
            self.assertEqual(sum(w.count("Player 1", u) for u in D.kinds(b)), 0)

    def test_hero_rises_on_base_money(self):
        """선택 항목: 거점의 돈으로 되살아난다."""
        def change(d):
            d["heroes"].update(revive={"seconds": 20, "ore": 100}, home="tavern")
            d["inns"][0] = {"id": "tavern", "name": "여관", "unit": "Power Generator", "at": [16, 108], "every": 12, "for": ["camp", "heroes"]}
            d["text"].update(fallen="쓰러졌습니다. {revive}초", back="일어났습니다", revive_sign="{name} ({price}원)")
            d["text"].pop("hero_out")
            d["text"]["goal"]["town"] = "{노랑}a{초록}b{빨강}c"
        d = made(change=change)[0]
        c, rev, payer = d["heroes"]["classes"][0], d["heroes"]["revive"], "town"
        w = world({1: c["id"], 2: payer}, change=change)
        w.ore["Player 2"] = rev["ore"] - 1
        w.kill(body(w, "Player 1", c["unit"]))
        w.step(2 * rev["seconds"] + 12)
        self.assertEqual(w.count("Player 1", c["unit"]), 0)
        told = len(w.said)                       # 모자라면 아무 말 없이 기다리고, 모이면 바로 일어난다
        w.step(2 * 20)
        self.assertEqual([x for x in w.said[told:] if "원" in str(x)], [])
        w.ore["Player 2"] = rev["ore"] + 7
        w.step(4)
        self.assertEqual((w.count("Player 1", c["unit"]), w.ore["Player 2"]), (1, 7))
        w = world({1: c["id"]}, change=change)     # 돈을 낼 거점을 컴퓨터가 맡으면 그냥 일어난다
        w.kill(body(w, "Player 1", c["unit"]))
        w.step(2 * rev["seconds"] - 6)
        self.assertEqual(w.count("Player 1", c["unit"]), 0)
        w.step(20)
        self.assertEqual(w.count("Player 1", c["unit"]), 1)

    def test_lives_run_out(self):
        """한 번 죽으면 끝이다(원본). 목숨(lives)을 적으면 그만큼이다. 죽어도 지지는 않고, 남은 사람이 이기면 함께 이긴다."""
        for name, hero, mate in (("canyon", "bow", "town"), ("frozen", "knight", "camp"), ("robots", "cop", "shelter")):
            d = load(name)
            unit, rev = next(c["unit"] for c in d["heroes"]["classes"] if c["id"] == hero), d["heroes"]["revive"]
            w = world({1: hero, 2: mate}, name)
            for n in range(rev.get("lives", 1)):
                self.assertEqual(heard(w, "Player 1", "hero_out"), 0)
                w.kill(body(w, "Player 1", unit))
                w.step(2 * rev.get("seconds", 0) + 8)
            self.assertEqual(heard(w, "Player 1", "hero_out"), 1)
            w.step(2 * 260)
            self.assertIsNone(body(w, "Player 1", unit))
            self.assertEqual((w.over, val(w, P8, "heroes")), ({}, 1))      # 죽은 영웅의 자리는 용병이 채우지 않는다
            w.dead[(P8, w.var["phase"])], w.dead[(P8, w.var["clock"])] = rules.WON, 0
            w.step(20)
            self.assertEqual(w.over, {"Player 1": "Victory", "Player 2": "Victory"})

    def test_labs_are_lent_only_while_standing(self):
        for name in self.each(lambda d: D.heroes(d)["classes"]):
            for c in load(name)["heroes"]["classes"]:
                w = world({1: c["id"]}, name)
                mine = lambda: {u.s.name for u in w.units if u.owner == "Player 1" and u.s.building}
                hero = body(w, "Player 1", c["unit"])
                for where, want in (("home", set()), (f"lab {c['id']}", set(D.lab_gifts(STATS, c["unit"]))), (f"rally {w.d['zones'][0]['id']}", set())):
                    go(w, hero, where)
                    w.step(2)
                    self.assertEqual(mine(), want)

    def test_inns_heal_guests_for_the_price(self):
        for name in self.each():
            d = load(name)
            units = {b["id"]: next(iter(b["troops"])) for b in D.bases(d)}
            units.update({c["id"]: c["unit"] for c in D.heroes(d)["classes"][:1]})
            for role, unit in units.items():
                for inn in d["inns"]:
                    good, price = (role if role in [b["id"] for b in D.bases(d)] else "heroes") in inn["for"], inn.get("price", 0)
                    for ore in {price, price - 1} if price and good else {500}:
                        w = world({1: role}, name)
                        u = body(w, "Player 1", unit) or w.make("Player 1", unit, 0, 0)
                        w.step(2 * 16)           # 여관 앞에서 시작한 영웅이 다시 나을 때까지
                        u.hp, w.ore["Player 1"] = 1, ore
                        if inn.get("base") == role:
                            continue
                        go(w, u, f"inn {inn['id']}")
                        w.step(2 * (inn["every"] - 2))
                        self.assertEqual(u.hp > 1, good and ore >= price, (role, inn["id"], ore))
                        if price and good and ore < price:       # 그대로 서 있으면 돈이 모이는 순간 낫는다
                            w.ore["Player 1"] = price
                            w.step(2)
                            self.assertGreater(u.hp, 1)
                            self.assertEqual(w.ore["Player 1"], 0)
                        elif price and good:     # 계속 서 있어도 값은 한 번만 들고, 비켰다가 다시 오면 또 낫는다
                            self.assertEqual(w.ore["Player 1"], 0)
                            w.ore["Player 1"] = 2 * price
                            w.step(2 * (inn["every"] + 4))
                            self.assertEqual(w.ore["Player 1"], 2 * price)
                            go(w, u, f"hall {D.bases(d)[0]['id']}")
                            w.step(2 * (inn["every"] + 2))
                            go(w, u, f"inn {inn['id']}")
                            w.step(4)
                            self.assertEqual(w.ore["Player 1"], price)

    def test_kills_pay_and_bring_friends(self):
        for name in self.each(lambda d: D.heroes(d)["friends"]):
            h = load(name)["heroes"]
            f, w = h["friends"][0], world({1: h["classes"][1]["id"]}, name)
            w.score["Player 1"], w.kills["Player 1"] = 3 * h["score"] + 1, f["kills"]
            w.step(18)
            self.assertEqual((w.gas["Player 1"], w.count("Player 1", f["unit"])), (3 * h["gas"], f["count"]))

    def test_zones_open_in_order_and_end_the_game(self):
        """먼저 끝낼 곳을 모두 끝내야 문이 부서지고, win.clear 를 모두 끝내면 이긴다."""
        for name in self.each(lambda d: "clear" in d["win"]):
            w = world({1: roles_of(load(name))[0]}, name)
            zones, done = w.d["zones"], set()
            yard = tuple(int(v) // 32 for v in w.centre(f"yard {w.d['bases'][0]['id']}"))
            reach = lambda z: yard in w.field(*w.centre(f"boss {z['id']}"))
            while len(done) < len(zones):
                for k, z in enumerate(zones, 1):
                    self.assertEqual(reach(z), set(z["after"]) <= done, (z["id"], done))
                k, z = next((k, z) for k, z in enumerate(zones, 1) if z["id"] not in done and set(z["after"]) <= done)
                self.assertFalse(w.over)
                finish(w, k)
                done.add(z["id"])
                self.assertEqual(val(w, P8, f"done {k}"), 1)
                if z["id"] in w.d["text"]["cleared"]:
                    self.assertEqual(heard(w, "Player 1", "cleared", z["id"]), 1)
            w.step(20)
            self.assertEqual(w.over, {"Player 1": "Victory"})

    def test_hold_counts_only_while_inside(self):
        w = world({1: "river"}, "jungle")
        u = body(w, "Player 1", "Protoss Zealot")
        w.step(20)
        self.assertEqual(val(w, P8, "hold 1"), 0)
        go(w, u, "boss marsh")
        w.step(20)
        self.assertAlmostEqual(val(w, P8, "hold 1"), 10, delta=1)
        go(w, u, "yard river")
        w.step(20)
        self.assertAlmostEqual(val(w, P8, "hold 1"), 10, delta=2)

    def test_time_ends_it(self):
        """버티는 맵은 시간이 되면 이기고, 제한 시간이 있는 맵은 진다."""
        for name, end in (("robots", "Victory"), ("jungle", "Defeat")):
            w = world({1: roles_of(load(name))[0]}, name)
            limit = w.d["win"].get("survive") or w.d["lose"][0]["minutes"]
            w.dead[(P8, w.var["clock"])] = round(limit * 60) - 62
            w.step(10)
            self.assertFalse(w.over)
            self.assertGreaterEqual(heard(w, "Player 1", "left"), 1)
            w.step(140)
            self.assertEqual(w.over, {"Player 1": end})

    def test_losing_the_hall_ends_it_for_all(self):
        """선택 항목(lose). 안 적은 설계에서는 회관이 부서져도 아무도 안 진다(원본)."""
        for name in NAMES[:3]:
            d = load(name)
            hall = D.hall(d["bases"][0])
            for roles in ({1: roles_of(d)[0], 2: roles_of(d)[1]}, {3: roles_of(d)[-1]}):
                w = world(roles, name)
                w.kill(next(u for u in w.units if u.s.name == hall))
                w.step(2 * (rules.RUIN + 10))
                self.assertEqual(w.over, {f"Player {i}": "Defeat" for i in roles} if d["lose"] else {})
            self.assertEqual("Defeat()" in made(name)[2], bool(d["lose"]) or any(D.heir(b) for b in d["bases"]))

    def test_all_heroes_down_can_lose(self):
        w = world({1: "cop", 2: "fire"}, "robots", change=lambda d: d.update(lose=[{"hall": "shelter"}, {"heroes": True}]))
        w.kill(body(w, "Player 1", "Samir Duran (Ghost)"))
        w.step(16)
        self.assertFalse(w.over)
        w.kill(body(w, "Player 2", "Gui Montag (Firebat)"))
        w.step(30)
        self.assertEqual(w.over, {"Player 1": "Defeat", "Player 2": "Defeat"})

    def test_plunder_is_an_option(self):
        """구역에 병사를 세워 두면 돈이 들어오는 것은 plunder 를 적은 거점에만 있다(원본에 없다)."""
        for more, gain in (({}, 0), ({"plunder": {"every": 5, "men": 4, "ore": 30}}, 120)):
            w = world({1: "camp"}, change=lambda d: d["bases"][1].update(more))
            for u in [u for u in w.units if u.owner == "Player 1" and u.s.name == "Protoss Zealot"][:4]:
                go(w, u, "boss dune")
            before = w.ore["Player 1"]
            w.step(2 * 21)
            self.assertEqual(w.ore["Player 1"] - before, gain)

    def test_relief_is_an_option(self):
        """relief 를 적은 거점만 병사와 일꾼이 저절로 다시 나온다. 오버로드를 병사로 세면 안 된다."""
        for name, j, b in self.bases(lambda b: True):
            w = world({1: b["id"]}, name)
            lost = list(b["troops"]) + [D.RACES[b["race"]][1]]
            for u in [u for u in w.units if u.owner == "Player 1" and u.s.name in lost]:
                w.kill(u)
            w.ore["Player 1"] = 0
            w.step(2 * 65)
            self.assertEqual(w.count("Player 1", lost[0]) >= 2, bool(b.get("relief")))

    def test_boss_tricks(self):
        w = world({1: "river"}, "jungle")
        for k in (1, 2, 3):
            finish(w, k)
        temple = w.d["zones"][3]
        king, foes = temple["boss"]["unit"], [w.make("Player 1", "Protoss Zealot", *w.centre("nest temple 3")) for _ in range(9)]
        seen, boars, hurt = set(), 0, 0
        for _ in range(2 * 60):
            w.step(1)
            u = body(w, P8, king)
            seen.add((round(u.x) // 64, round(u.y) // 64))
            boars = max(boars, w.count(P8, "Devouring One (Zergling)", "zone temple"))
            hurt = sum(not f.alive for f in foes)
        self.assertGreaterEqual(len(seen), 2, "blink")
        self.assertGreater(boars, 0, "call")
        self.assertGreaterEqual(heard(w, "Player 1", "strike", "temple"), 1)
        self.assertGreaterEqual(hurt, 6, "strike")

    def test_marching_boss_comes_and_others_go_home(self):
        w = world({1: "hunt"}, "jungle")
        finish(w, 2)
        w.orders.clear()
        w.step(2 * (w.d["zones"][2]["boss"]["tricks"][0]["after"] + 25))
        self.assertIn(("Torrasque (Ultralisk)", "hall hunt"), {(o[2], o[4]) for o in w.orders})
        w = world({1: "town"})
        boss = body(w, P8, w.d["zones"][0]["boss"]["unit"])
        go(w, boss, "yard town")
        w.orders.clear()
        w.step(60)
        self.assertTrue([o for o in w.orders if o[2] == boss.s.name and o[4] == "boss dune"])

    def test_flows(self):
        """each 는 자리마다 제 무리, turn 은 한 자리씩, burst 는 모든 자리에서 모든 무리가 나온다."""
        for kind, sizes in (("each", 3), ("turn", 1), ("burst", 3)):
            def change(d):
                d["zones"][0].update(spawns=3, flow={"kind": kind, "every": 10, "cap": 60}, packs=[{"foes": {"dog": 1}, "do": "hold"}, {"foes": {"spear": 1}, "do": "hold"}], guards={})
            w = world({1: "camp"}, change=change)
            spots, make = [], w.make
            w.make = lambda owner, unit, x, y, safe=False: (spots.append((round(w.now), unit)) if owner == P8 else None, make(owner, unit, x, y, safe))[1]
            go(w, body(w, "Player 1", "Protoss Zealot"), "boss dune")
            w.step(2 * 8)
            self.assertEqual(len(spots), {"each": 3, "turn": 1, "burst": 6}[kind], (kind, spots))

    def test_everything_made_by_triggers_appears(self):
        """트리거가 만드는 것은 모두 게임이 만들 수 있는 유닛이고, 우두머리는 거점을 맡자마자 서서 거점을 잃지 않는다."""
        for name in self.each():
            d, _, text, _ = made(name)
            for u in set(re.findall(r'Create Unit\("[^"]*", "([^"]*)"', text)):
                self.assertEqual(D.F.limits(u), [], u)
            for b in D.bases(d):
                if "leader" in b:
                    w = world({1: b["id"]}, name)
                    w.step(2 * 20)
                    self.assertEqual((w.count("Player 1", b["leader"]["unit"]), val(w, "Player 1", "exile"), w.ignored), (1, 0, {}))
        d = load()                               # 게임이 못 만드는 유닛으로 바꾸면 거절하고, 해석기에서는 거점을 바로 잃는다
        d["bases"][0]["leader"]["unit"] = "Aldaris (Templar)"
        with self.assertRaisesRegex(D.Rejected, "bases town.leader.*트리거로 만들 수 없"):
            D.check(d, STATS)
        script = rules.Script(d, STATS, cycles=2)
        w = W.World(script.build(), d, STATS, made()[1], {1}, cycles=2, seed=1)
        w.var, w.peace = script.var, True
        w.step(1)
        play.seat(w, {"Player 1": "town"})
        w.step(2 * 20)
        self.assertEqual(val(w, "Player 1", "exile"), rules.GONE)

    def test_reavers_are_loaded(self):
        """리버는 탄을 채워 줘야 쏜다. 리버가 나오는 맵에서만 채우고, 안 채우면 해석기에서도 못 쏜다."""
        for name, side, owner in (("canyon", "foes", P8), ("frozen", "ours", "Player 1"), ("robots", "foes", P8)):
            d, text = load(name), made(name)[2]
            self.assertEqual("Modify Unit Hanger Count" in text, bool(D.ammo(d, side)), name)
            if D.ammo(d, side):
                w = world({1: D.bases(d)[0]["id"]}, name)
                w.step(4)
                self.assertIn((owner, "Protoss Reaver"), w.loaded)
                for loaded in (True, False):
                    x, y = w.centre(f"yard {D.bases(d)[0]['id']}")
                    v = w.make(P8 if owner != P8 else "Player 1", "Terran Marine", x, y)
                    u = w.make(owner, "Protoss Reaver", x + 50, y)
                    w.units, w.loaded, w.peace = [u, v], {(owner, "Protoss Reaver")} if loaded else set(), False
                    v.hp, v.wait = 9999, 1e9
                    for _ in range(20):
                        w.fight()
                    self.assertEqual(v.hp < 9999, loaded, name)

    def test_headcount_changes_only_the_number_of_foes(self):
        """안 적으면 켜져 있다. 사람 수로 갈리는 것은 적을 만드는 트리거뿐이고, 사람이 늘면 줄지 않는다. "off" 면 아무것도 안 갈린다."""
        for name in self.each():
            d, _, text, var = made(name)
            heads = f'Deaths("{P8}", "{var["heads"]}"'
            asks = [a for a in re.findall(r"Conditions:(.*?)Actions:(.*?)\}", text, re.S) if heads in a[0]]
            self.assertGreater(sum("Create Unit" in acts for _, acts in asks), 10)
            for _, acts in asks:                 # 체력, 돈, 시간은 사람 수를 안 본다
                self.assertNotRegex(acts, "Modify Unit|Set Resources")
            for foe in range(1, 30):
                row = [D.crowd(d, foe, h) for h in range(1, d["players"] + 1)]
                self.assertEqual((row, row[-1]), (sorted(row), foe))
            d = load(name)
            d["scale"] = "off"
            text = rules.Script(d, STATS, cycles=2).build()
            self.assertEqual([a for a in re.findall(r"Conditions:(.*?)Actions:(.*?)\}", text, re.S) if heads in a[0] and "Create Unit" in a[1]], [])

    def test_headcount_follows_people(self):
        """나올 때마다 세므로 혼자보다 여섯이 많고, 죽은 영웅도 세고, 나가면 준다."""
        def change(d):
            d["scale"] = {"foes": [.5, .6, .7, .8, .9, 1]}
            d["zones"][0].update(spawns=1, flow={"kind": "each", "every": 10, "cap": 60}, packs=[{"foes": {"dog": 10}, "do": "hold"}], guards={"spear": 10})

        def count(who, before=lambda w: None):
            w, n, make = world(who, change=change), [], None
            first = w.count(P8, "Zerg Hydralisk", "zone dune")
            before(w)
            w.step(8)
            make = w.make
            w.make = lambda owner, unit, x, y, safe=False: (n.append(unit) if (owner, unit) == (P8, "Zerg Zergling") else None, make(owner, unit, x, y, safe))[1]
            go(w, body(w, "Player 1", "Protoss Zealot"), "boss dune")
            w.step(2 * 8)
            return first, len(n)
        six = {1: "camp", 2: "town", 3: "bow", 4: "fire", 5: "giant", 6: "rider"}
        self.assertEqual(count({1: "camp"}), (5, 5))
        self.assertEqual(count(six), (10, 10))
        self.assertEqual(count(six, lambda w: w.kill(body(w, "Player 3", "Jim Raynor (Marine)"))), (10, 10))
        self.assertEqual(count(six, lambda w: [w.leave(f"Player {i}") for i in (4, 5, 6)]), (10, 7))

    def test_extra_triggers_know_the_names(self):
        """examples/more 의 더할 글이 칸 이름을 모두 찾고, 숨은 상자를 찾으면 돈이 들어온다."""
        d, plan, *_ = made()
        with open(os.path.join(HERE, "examples", "more", "cache.txt"), encoding="utf-8") as f:
            script = rules.Script(d, STATS, f.read(), cycles=2)
        w = W.World(script.build(), copy.deepcopy(d), STATS, plan, {1}, cycles=2, seed=1)
        w.var, w.peace = script.var, True
        w.step(1)
        play.seat(w, {"Player 1": "camp"})
        w.step(12)
        finish(w, 1)
        before = w.ore["Player 1"]
        go(w, body(w, "Player 1", "Protoss Zealot"), "nest dune 1")
        w.step(3)
        self.assertGreaterEqual(w.ore["Player 1"] - before, 200)

    def test_clock_runs_in_real_seconds(self):
        """게임과 같은 속도(1초에 열두 바퀴)로 돌려도 초가 맞고, 습격이 제때 온다."""
        w = world({1: "shelter"}, "robots", cycles=rules.CYCLES)
        first = w.d["raids"]["first"]
        w.step(2 * (first - 20))
        self.assertAlmostEqual(val(w, P8, "clock"), w.now, delta=4)
        self.assertEqual(w.count(P8, "Men", "rift sewer"), 0)
        w.step(2 * 32)
        self.assertGreater(w.count(P8, "Men", "rift sewer"), 0)


class Vacant(Each):
    """빈자리. 사람이 있는 역할의 모든 조합에서 나머지를 컴퓨터가 맡는지 본다."""

    def crew(self, w, seconds=200):
        seconds = max(seconds, 15 + D.heroes(w.d)["seats"] * D.heroes(w.d).get("stand_in", {}).get("every", 0))      # 용병은 한 명씩 온다
        """그동안 컴퓨터가 낸 것: ([거점마다 병사를 냈나], 용병 수)."""
        born, make = {}, w.make

        def watch(owner, name, x, y, safe=False):
            if owner == P7:
                born[name] = born.get(name, 0) + 1
            return make(owner, name, x, y, safe)
        w.make = watch
        w.step(2 * seconds)
        return [any(born.get(u) for u in b["troops"]) for b in D.bases(w.d)], sum(w.count(P7, r["unit"]) for r in D.ranks(w.d))

    def there(self, w):
        return [int(val(w, P8, f"base {j}") > 0) for j in range(1, len(D.bases(w.d)) + 1)], val(w, P8, "heroes"), val(w, P8, "heads")

    def test_every_combination(self):
        """앞자리부터 앉아도, 뒷자리에 띄엄띄엄 앉아도 같다."""
        for name in self.each():
            d = load(name)
            ids, heroes, seats, last = [b["id"] for b in D.bases(d)], [c["id"] for c in D.heroes(d)["classes"]], D.heroes(d)["seats"], d["players"]
            for on in itertools.product((0, 1), repeat=len(ids)):
                for n in range(seats + 1):
                    who = [i for i, x in zip(ids, on) if x] + heroes[:n]
                    if not 1 <= len(who) <= last:
                        continue
                    for sit in {tuple(range(1, len(who) + 1)), tuple(range(last, last - len(who), -1))}:
                        with self.subTest(name, who=who, seats=sit):
                            w = world(dict(zip(sit, who)), name)
                            self.assertEqual(self.there(w), (list(on), n, len(who)))
                            troops, hired = self.crew(w, 145)
                            self.assertEqual((troops, hired), ([not x for x in on], seats - n))
                            self.quiet(w)

    def left_behind(self, w):
        types = {u for b in D.bases(w.d) for u in D.kinds(b)} | {c["unit"] for c in D.heroes(w.d)["classes"]}
        return [(u.owner, u.s.name) for u in w.units if (u.owner in w.gone or u.owner == "Player 12") and u.s.name in types and not u.safe]

    def test_leaving_midway(self):
        """도중에 나가면 유닛이 바로 중립(P12)이 되든, 조금 뒤에 되든, 그 자리에 남든 컴퓨터가 이어받고 남은 사람은 계속한다."""
        for name in self.each():
            d = load(name)
            for how in ({}, {"after": 3}, {"neutral": False}):
                for role in roles_of(d)[:len(D.bases(d)) + 1]:
                    other = next(r for r in reversed(roles_of(d)) if r != role)
                    with self.subTest(name, role=role, how=how):
                        w = world({2: other, 3: role}, name)
                        w.step(40)
                        w.leave("Player 3", **how)
                        w.step(24)
                        self.assertEqual(self.there(w)[2], 1)
                        self.assertEqual(self.left_behind(w), [])
                        self.assertEqual([w.count(P7, D.works_of(b)) > 0 for b in D.bases(d)], [b["id"] != other for b in D.bases(d)])
                        self.assertEqual(self.crew(w), ([b["id"] != other for b in D.bases(d)], D.heroes(d)["seats"] - (other in [c["id"] for c in D.heroes(d)["classes"]])))
                        self.assertEqual((w.over, val(w, P8, "phase")), ({}, rules.PLAY))
                        self.quiet(w)

    def test_people_leave_one_by_one(self):
        for name in self.each():
            d = load(name)
            who = roles_of(d)[:d["players"]]
            w = world(dict(enumerate(who, 1)), name)
            for i in range(1, len(who)):
                w.leave(f"Player {i}")
                w.step(30)
                self.assertEqual(self.there(w)[2], len(who) - i)
                self.assertEqual(self.left_behind(w), [])
            self.assertEqual(w.over, {})
            self.quiet(w)

    def test_leaving_before_or_between(self):
        """고르기 전에 나가도, 쓰러져 있거나 촌장을 잃은 동안 나가도 막히지 않는다."""
        for name in ("canyon", "frozen"):
            d = load(name)
            (hero, other), town = d["heroes"]["classes"][:2], d["bases"][0]
            w = world({1: None, 2: hero["id"]}, name)          # P1 은 안 고르고 나간다
            self.assertEqual(val(w, P8, "phase"), rules.CHOOSE)
            w.leave("Player 1")
            w.step(10)
            self.assertEqual(val(w, P8, "phase"), rules.PLAY)
            w = world({1: "town", 2: hero["id"], 3: other["id"]}, name)
            w.kill(body(w, "Player 2", hero["unit"]))
            w.kill(body(w, "Player 1", town["leader"]["unit"]))
            w.step(4)
            w.leave("Player 1"), w.leave("Player 2")
            w.step(2 * 90)
            self.assertEqual(self.there(w), ([0, 0], 1, 1))
            self.assertEqual((w.count(P7, D.hall(town)), w.over), (1, {}))
            self.quiet(w)

    def test_no_trigger_writes_to_a_seat_by_number(self):
        for name in self.each():
            text = made(name)[2]
            self.assertEqual(re.findall(r'Set Deaths\("Player (?!8")\d+"[^)]*\)', text), [])
            self.assertEqual(re.findall(r'(?:Create|Remove) Unit[^(]*\("Player (?!7"|8")\d+"[^)]*\)', text), [])

    def test_helpers_wait_at_the_mouth_and_follow_people_in(self):
        for name in self.each():
            d = load(name)
            role = roles_of(d)[-1]
            w = world({1: role}, name)
            w.step(2 * 120)
            z = d["zones"][0]["id"]
            self.assertEqual({o[4] for o in w.orders if o[0] == P8 and o[1] == P7}, {f"rally {z}"})
            u = body(w, "Player 1", D.heroes(d)["classes"][-1]["unit"] if d.get("heroes") else next(iter(D.bases(d)[-1]["troops"])))
            go(w, u, f"nest {z} 1")
            w.orders.clear()
            w.step(2 * 25)
            self.assertIn("lead", {o[4] for o in w.orders if o[1] == P7})

    def test_alone_it_starts_and_ends(self):
        """혼자 해도 시작되고, 지는 길을 적은 설계는 규칙이 막히지 않고 끝이 난다. 이기지 못하는 것은 괜찮다."""
        for name in self.each(lambda d: d["lose"]):
            d, plan, text, var = made(name)
            for style in ({}, {"idle": True}):
                r = play.play(d, STATS, plan, text, var, {"Player 1": roles_of(d)[0]}, style={"Player 1": style}, limit=60 * play.cap(d))
                self.assertTrue(r["ended"], style)
            self.assertEqual(r["over"], {"Player 1": "Defeat"})


# 처음부터 붙여 주는 업그레이드의 이름. 번호는 헷갈리기 쉬워 `splash-cli upgrade list` 의 이름으로 견준다
WITH = {"Terran Marine": ["U238 Shells"], "Terran Vulture": ["Ion Thrusters"], "Jim Raynor (Vulture)": ["Ion Thrusters"], "Terran Goliath": ["Charon Booster"],
        "Terran Medic": ["Caduceus Reactor"], "Protoss Zealot": ["Leg Enhancements"], "Protoss Dragoon": ["Singularity Charge"],
        "Protoss Reaver": ["Reaver Capacity"], "Zerg Zergling": ["Metabolic Boost", "Adrenal Glands"],
        "Zerg Hydralisk": ["Muscular Augments", "Grooved Spines"], "Zerg Ultralisk": ["Chitinous Plating", "Anabolic Synthesis"]}


def upgrade_names():
    out = subprocess.run([scmap.find_cli(), "upgrade", "list"], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout
    return {m[2].strip(): int(m[1]) for m in re.finditer(r"(?m)^\s*(\d+)\s+(.+)$", out)}


class Upgrades(unittest.TestCase):
    """모의가 사거리와 속도를 늘려 치는 유닛은 맵에서도 그 업그레이드가 켜져 있어야 한다."""

    def test_numbers_are_the_named_upgrades(self):
        number = upgrade_names()
        self.assertEqual({u: sorted(v) for u, v in D.WITH.items()}, {u: sorted(number[n] for n in v) for u, v in WITH.items()})

    def test_each_is_used_by_that_unit(self):
        import check_buttons
        for unit, ups in D.WITH.items():
            for up in ups:
                self.assertIn(STATS[unit]["id"], check_buttons.UUSE.get(up, []), f"{unit} 는 업그레이드 {up} 을 쓰지 않는다")

    def test_simulation_adds_nothing_unopened(self):
        born = {"Fenix (Dragoon)"}               # 연구가 없어도 늘 긴 영웅
        self.assertLessEqual((set(W.REACH) | set(W.FASTER)) - born, set(D.WITH))


class Bad(unittest.TestCase):
    """못 노는 설계만 까닭을 알리며 거절한다. 취향은 거절하지 않는다."""

    def refuse(self, change, *words, name="canyon"):
        d = load(name)
        change(d)
        with self.assertRaises(D.Rejected) as e:
            D.check(d, STATS)
            play.flat_plan(d, STATS)
        for word in words:
            self.assertIn(word, str(e.exception))

    def allow(self, change, name="canyon", say=None):
        d, notes = load(name), []
        change(d)
        D.check(d, STATS, notes)
        rules.Script(d, STATS).build()
        if say:
            self.assertIn(say, "\n".join(notes))
        return d

    def test_shape(self):
        self.refuse(lambda d: d.pop("zones"), "zones")
        self.refuse(lambda d: d["bases"][0].update(color=3), "color")
        self.refuse(lambda d: d["text"].pop("hero_out"), "text.hero_out")
        self.refuse(lambda d: d["text"]["picked"].pop("bow"), "text.picked.bow")
        self.refuse(lambda d: d["text"].update(strike={"dune": "x"}), "text.strike")

    def test_labs_need_their_own_room(self):
        def drop(d, why=None):
            d["heroes"].pop("smith")
            d["terrain"]["ways"] = [w for w in d["terrain"]["ways"] if "smith" not in w["link"]]
            if why:
                d["bend"] = {"smith": why}
        self.refuse(drop, "heroes.smith", "bend.smith")
        d = self.allow(lambda d: drop(d, "강화소를 마을 안에 두라고 했다"))
        self.assertTrue(any(k.startswith("lab") for k in play.flat_plan(d, STATS)["boxes"]))
        self.refuse(lambda d: d["terrain"]["ways"].append({"link": ["dune", "smith"]}), "smith", "구역")
        self.refuse(lambda d: d["heroes"]["smith"].update(radius=[6, 5]), "heroes.smith")

    def test_goals_need_color(self):
        self.refuse(lambda d: d["text"]["goal"].update(choose="비콘에 올라가 역할을 고르세요."), "text.goal.choose", "노랑")
        self.refuse(lambda d: d["text"]["goal"].update(town=re.sub(r"\{(초록|빨강)\}", "{기본}", d["text"]["goal"]["town"])), "text.goal.town", "초록", "빨강")

    def test_price_must_show(self):
        words = dict.fromkeys(("fallen", "back"), "글")

        def change(d, sign="{name}"):
            d["heroes"]["revive"] = {"seconds": 9, "ore": 50}
            d["text"].pop("hero_out")
            d["text"].update(words, revive_sign=sign)
        self.refuse(change, "text.revive_sign", "price")
        d = self.allow(lambda d: change(d, "{name} ({price}원)"))
        self.assertIn("50원", recipe.hall_name(d, "Terran Command Center", "마을 회관"))
        self.refuse(lambda d: d["text"].update(inn_sign="{name}"), "text.inn_sign", "price", name="robots")

    def test_values(self):
        self.refuse(lambda d: d["bases"][1].update(race="terran"), "race")
        self.refuse(lambda d: d["foes"]["dog"].update(unit="Terran Marine"), "Terran Marine")
        self.allow(lambda d: d["heroes"]["classes"][0].update(unit="Protoss Dark Templar"), say="시야를 나눠")
        self.refuse(lambda d: d["heroes"].update(seats=1), "players")
        self.refuse(lambda d: d.pop("gate"), "gate")
        self.refuse(lambda d: d["foes"]["dog"].pop("damage"), "damage")
        self.refuse(lambda d: d["zones"][0].update(after=["tower"]), "서로 물려")
        self.refuse(lambda d: d["zones"][0].update(goal={"raze": "Zerg Hive"}), "goal.raze")
        self.refuse(lambda d: d["difficulty"].update(level="적당히"), "level")
        self.refuse(lambda d: d["bases"][0]["start"].pop(0), "Terran Barracks")
        self.refuse(lambda d: d.update(lose=[{"minutes": 40}]), "survive", name="robots")
        self.refuse(lambda d: d.update(lose=[]), "가만히 있어도", name="robots")
        self.refuse(lambda d: d["inns"][0].update(unit="Terran Starport"), "inns tavern", "buildings")
        self.refuse(lambda d: d["inns"][0].update(at=[5, 5]), "inns tavern")
        self.refuse(lambda d: d["lairs"][0].update(wakes=[{"after": "dune"}]), "lairs burrow.wakes")
        self.refuse(lambda d: d["lairs"][0]["start"].pop(0), "lairs burrow", "Zerg Hatchery")
        self.refuse(lambda d: d["heroes"].update(home="tavern"), "heroes.home")

    def test_all_reasons_at_once(self):
        def change(d):
            d["heroes"]["levels"], d["scale"], d["zones"][0]["goal"] = {"attack": 300}, {"foes": [2]}, {"hold": 30, "boss": True}
        self.refuse(change, "levels", "scale", "goal")

    def test_taste_is_only_told(self):
        """감사에서 '취향을 거절한다'고 짚은 것들이 이제 통과한다."""
        self.allow(lambda d: d.update(scale={"foes": [.5, .7, .8, 1, 1, 1]}), say="켜짐")
        self.allow(lambda d: d.update(scale="off"), say="꺼짐")
        self.allow(lambda d: d.pop("scale", None), say="켜짐")
        for bad in ({"foes": [1, .9, .8, .7, .6, 1]}, {"foes": [1] * 5}, {"boss": [60] * 6}, {"foes": [.5] * 6}, "on"):
            self.refuse(lambda d: d.update(scale=bad), "scale")
        self.allow(lambda d: d["zones"][0].update(spawns=1, packs=[], guards={}))
        self.allow(lambda d: d["raids"].update(waves=d["raids"]["waves"][:1]), name="robots")
        self.allow(lambda d: None, say="지는 길이 없습니다")
        self.allow(lambda d: None, say="재지 못했습니다")
        self.allow(lambda d: d["bases"][0]["buildings"]["Terran Academy"].pop("ore") and d["bases"][0]["buildings"]["Terran Academy"].pop("seconds"), say="다시 지을 수 없습니다")
        self.refuse(lambda d: d["heroes"].update(levels={"attack": 20, "armor": 20}), "heroes.levels", "bend.levels")
        self.refuse(lambda d: d["heroes"].update(start={"attack": 3}), "heroes.levels")
        said = {"levels": "업글은 20까지만 하자고 했다"}
        d = self.allow(lambda d: (d["heroes"].update(levels={"attack": 20, "armor": 0}, start={"attack": 2}), d.update(bend=said)))
        attack, armor = D.upgrades_of(STATS, d["heroes"]["classes"][0]["unit"])
        self.assertEqual(recipe.upgrades(d, STATS)[attack], (20, 2))
        self.assertNotIn(armor, recipe.upgrades(d, STATS))
        self.assertEqual({recipe.upgrades(load(), STATS)[u] for c in load()["heroes"]["classes"] for u in D.upgrades_of(STATS, c["unit"])}, {(255, 0)})
        self.allow(lambda d: d["terrain"].pop("doodads"), say="doodads")
        self.allow(lambda d: d["bases"][0]["leader"].update(then={"nothing": True}) or [d["text"].pop("seized")]
                   and d["text"]["goal"].update(town="{노랑}마을{기본} {초록}이김{기본} {빨강}짐"))
        self.allow(lambda d: d["lose"].append({"minutes": 40}) or d["text"].update(left="{left}분", lost="졌습니다"))

    def test_units_the_game_cannot_use_are_refused(self):
        """게임이 막거나 그 설계로는 놀이가 안 되는 유닛만 거절한다."""
        foe = lambda u: lambda d: d["foes"]["dog"].update(unit=u)
        for u in ("Protoss Scarab", "Zerg Larva", "Aldaris (Templar)"):
            self.refuse(foe(u), "foes dog", "트리거로 만들 수 없")
        self.refuse(foe("Zerg Lurker"), "땅에 묻혀야")
        self.refuse(lambda d: d["bases"][0]["leader"].update(unit="Infested Terran", shields=0), "우두머리로 못")
        self.refuse(lambda d: d["heroes"]["classes"][0].update(unit="Zerg Scourge"), "영웅으로 못")
        self.refuse(lambda d: d["bases"][1]["troops"].update({"Protoss Scout": {"name": "새", "hp": 9, "shields": 9, "armor": 0, "damage": 9, "ore": 9, "seconds": 9}}), "닫힌 문을 넘어갑니다")
        self.refuse(lambda d: d["bases"][0].update(troops={"Terran Medic": d["bases"][0]["troops"]["Terran Medic"]}), "때리는 유닛이 하나는")
        for u in ("Infested Terran", "Zerg Broodling"):
            self.allow(foe(u), say="게임에서 확인하세요")

    def test_empty_slots_need_a_reason(self):
        self.refuse(lambda d: d.update(players=4), "players", "bend.players")
        self.allow(lambda d: d.pop("scale") and d.update(players=4, bend={"players": "넷이 할 맵이라고 했다"}))
        self.refuse(lambda d: d.update(players=7), "players")
        for name in NAMES:                       # 예시는 사람 여섯, 컴퓨터 둘로 여덟 자리를 다 쓴다
            self.assertEqual(load(name)["players"], D.SEATS)
        with tempfile.TemporaryDirectory() as folder:
            d, path = load(), os.path.join(folder, "a.json")
            d.pop("players")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(d, f)
            self.assertEqual(D.load(path)["players"], D.SEATS)

    def test_one_role_needs_the_users_words(self):
        def only(d):
            d.pop("heroes")
            d["terrain"]["ways"] = [w for w in d["terrain"]["ways"] if "smith" not in w["link"]]
            d["players"], d["difficulty"]["crew"], d["bases"] = 1, ["shelter"], d["bases"]
            d["inns"] = d["inns"][1:]
            d["text"]["goal"]["shelter"] = "{노랑}a{초록}b{빨강}c"
            for k in ("lab", "fallen", "back", "friend", "hero_out"):
                d["text"].pop(k)
            d["text"]["goal"].pop("hero")
            d["text"]["picked"] = {"shelter": d["text"]["picked"]["shelter"]}
        self.refuse(only, "bend.roles", name="robots")
        self.allow(lambda d: (only(d), d.update(bend={"roles": "다 같이 한 마을을 지키는 맵이면 좋겠다고 했다", "players": "혼자 할 맵이라고 했다"})), name="robots")

    def test_copies_are_refused(self):
        for name in NAMES:
            path = os.path.join(HERE, "examples", name + ".json")
            self.assertEqual(likeness.copied(load(name), path), [], name)
            d = load(name)
            self.assertTrue(likeness.copied(d))
            d["bend"] = {"similar": "앞 맵과 같은 땅에 적만 바꿔 달라고 했다"}
            self.assertEqual(likeness.copied(d), [])

    def test_land(self):
        self.refuse(lambda d: d["raids"]["rifts"][0].update(at=d["zones"][3]["at"]), "rifts", name="robots")
        self.refuse(lambda d: d["choose"].update(at=[40, 100]), "choose.at")
        self.refuse(lambda d: d["zones"][1].update(at=[62, 48]), "gate")
        self.refuse(lambda d: d["terrain"]["ways"].pop(), "이어지지 않은")
        self.refuse(lambda d: d["terrain"].update(bars=[{"line": [[41, 89], [42, 88]], "wide": 1}]), "bars")

    def judged(self, change, name="canyon"):
        d = load(name)
        change(d)
        D.check(d, STATS)
        return "\n".join(play.judge(d, STATS, play.flat_plan(d, STATS))[0])

    def test_too_easy_or_too_hard_for_its_level(self):
        def soft(d):
            for _, z in D.bosses(d):
                z["boss"].update(hp=1500, armor=0)
        self.assertIn("바랐습니다", self.judged(soft, "jungle"))

        def hard(d):
            for w in d["raids"]["waves"]:
                w["foes"] = {f: 3 * n for f, n in w["foes"].items()}
        self.assertIn("낮추거나", self.judged(hard, "robots"))


class Maps(Each):
    """예시를 실제 맵으로 만들어 다시 읽는다. 난이도는 여기서 다시 재지 않는다(recipe.py --check)."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.path, cls.plan = {}, {}
        for name in NAMES:
            cls.path[name] = os.path.join(cls.folder.name, name + ".scx")
            cls.plan[name] = recipe.build(cls.path[name], load(name), STATS, measured=True)["plan"]

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def script(self, tool, *paths):
        r = subprocess.run([sys.executable, os.path.join(HERE, "..", "..", "scripts", tool), *paths], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout + r.stderr

    def test_common_checks(self):
        for name in self.each():
            for tool in ("check_map.py", "check_buttons.py"):
                code, out = self.script(tool, self.path[name])
                self.assertEqual(code, 0, out)

    def test_upgrades_are_on_in_the_saved_map(self):
        """사거리와 속도는 사람과 P7 모두 처음부터 1단계, 영웅의 공격과 방어는 0단계다."""
        number = upgrade_names()
        for name in self.each():
            d, raw = load(name), recipe.chk_of(self.path[name])
            pos = recipe.sections(raw)[b"PUPx"]
            top = lambda p, n: raw[pos + p * 61 + n]
            now = lambda p, n: raw[pos + 732 + p * 61 + n] if not raw[pos + 1586 + p * 61 + n] else raw[pos + 1525 + n]
            for p in [*range(d["players"]), 6]:
                for unit in [*[c["unit"] for c in D.heroes(d)["classes"]], *D.troops(d)]:
                    self.assertTrue(all(now(p, number[up]) == 1 for up in WITH.get(unit, [])), (unit, p))
                for c in D.heroes(d)["classes"]:
                    self.assertTrue(all(now(p, u) == 0 for u in D.upgrades_of(STATS, c["unit"]) if u is not None), (c["id"], p))
                    if p != 6:
                        self.assertTrue(all(top(p, u) == D.TOP_LEVEL for u in D.upgrades_of(STATS, c["unit"]) if u is not None), (c["id"], p))

    def test_nothing_stands_out_of_reach(self):
        """적과 건물이 갈 수 없는 절벽 위나 물에 놓이지 않는다. rect 로 세운 벽도 새지 않는다."""
        for name in self.each():
            d, cli = load(name), scmap.Cli(self.path[name])
            grid = scmap.walk_grid(cli, d["terrain"]["tileset"], 0, 0, *d["size"])
            area = {(x // 4, y // 4) for x, y in terrain.reach_map(grid, D.bases(d)[0]["at"], (), 2)}
            for u, x, y, owner, _ in self.plan[name]["units"]:
                if owner in (7, 8) and u not in ("Start Location", "Zerg Overlord", d.get("gate", {}).get("unit")):
                    self.assertTrue(any((x // 32 + i, y // 32 + j) in area for i in (-1, 0, 1) for j in (-1, 0, 1)), (u, x // 32, y // 32))
            plan = terrain.floor(d)
            if d["terrain"]["how"] == "rect":
                self.assertEqual([c for c in area if not plan[c[1]][c[0]]], [])

    def test_other_units_make_maps_too(self):
        """예전에 거절하던 유닛으로 바꿔도 맵이 나오고, 저장본에 그 유닛이 있고, 챙길 것(탄, 마법, 시야)이 들어 있다."""
        spec = lambda name, **more: {"name": name, "hp": 120, "armor": 0, "ore": 150, "seconds": 20, **more}

        def foes(d):                             # 적: 늘 숨는 것, 탄을 쏘는 나는 것. 고르는 유닛: 마법사. 영웅: 늘 숨는 것
            d["foes"]["dog"].update(unit="Protoss Dark Templar", shields=20)
            d["foes"]["rhino"].update(unit="Protoss Carrier", shields=50, damage=6)
            d["choose"]["unit"] = "Protoss High Templar"
            d["heroes"]["classes"][2].update(unit="Zeratul (Dark Templar)")

        def caster(d):                           # 사람 병사: 마법사와 늘 숨는 것
            b = next(b for b in d["bases"] if b["race"] == "protoss")
            d["heroes"]["classes"][1].update(unit="Gui Montag (Firebat)")
            d["heroes"]["classes"][1].pop("shields")
            b["troops"].update({"Protoss High Templar": spec("주술사", shields=40, gas=50), "Protoss Dark Templar": spec("그림자", shields=40, damage=40)})
            b["mine"]["gas"] = True
            b["buildings"].update({"Protoss Templar Archives": spec("주술사의 집", shields=100), "Protoss Assimilator": spec("우물", shields=100)})

        def wings(d):                            # 사람 병사: 나는 것(문이 없는 설계)
            b, drug = d["bases"][0], d["inns"][1]
            drug["unit"] = "Protoss Stargate"
            b["troops"]["Terran Wraith"] = spec("구조 헬기", damage=12)
            b["buildings"]["Terran Starport"] = spec("헬기장")
        for name, change, units in (("canyon", foes, {P8: ["Protoss Dark Templar", "Protoss Carrier"], "Current Player": ["Protoss High Templar", "Zeratul (Dark Templar)"]}),
                                    ("jungle", caster, {}), ("robots", wings, {})):
            with self.subTest(name, change=change.__name__):
                d, path = load(name), os.path.join(self.folder.name, f"other-{name}.scx")
                change(d)
                recipe.build(path, d, STATS, measured=True)        # 저장본의 능력치까지 견준다
                text, raw = scmap.Cli(path).trigger_text(), recipe.chk_of(path)
                made_ = set(re.findall(r'Create Unit\("([^"]*)", "([^"]*)"', text))
                self.assertLessEqual({(who, u) for who, us in units.items() for u in us}, made_)
                at, open_ = recipe.sections(raw), lambda p, u: (raw[at[b"PUNI"] + p * 228 + STATS[u]["id"]], raw[at[b"PUNI"] + 2964 + p * 228 + STATS[u]["id"]]) == (1, 0)
                if name == "canyon":
                    self.assertTrue(open_(7, "Protoss Interceptor"))
                    self.assertIn(f'Modify Unit Hanger Count("{P8}", "Protoss Carrier"', text)
                    self.assertTrue({"+Vi7", "+Vi0", "+Vi6"} <= set(re.findall(r'Run AI Script\("([^"]+)"', text)))
                if name == "jungle":
                    self.assertTrue(open_(0, "Protoss High Templar") and open_(0, "Protoss Dark Templar"))
                    self.assertEqual([raw[at[b"PTEx"] + t] for t in (19, 20, 23)], [1, 1, 0])      # 스톰과 환상만
                    self.assertIn('Run AI Script("+Vi0")', text)
                if name == "robots":
                    self.assertTrue(open_(0, "Terran Wraith"))
                for tool in ("check_map.py", "check_buttons.py"):
                    code, out = self.script(tool, path)
                    self.assertEqual(code, 0, out)
                script = rules.Script(d, STATS, cycles=2)        # 해석기로도 돈다
                w = W.World(script.build(), d, STATS, play.flat_plan(d, STATS), {1}, cycles=2, seed=1)
                w.var = script.var
                w.step(1)
                play.seat(w, {"Player 1": D.bases(d)[0]["id"]})
                w.step(2 * 90)
                self.assertEqual(w.ignored, {})

    def test_paint_that_leaks_is_refused(self):
        """바탕에 칠한 땅이 방과 이어지면 구역 밖으로 걸어 나간다."""
        d = load("frozen")
        d["terrain"]["paint"].append({"paint": "Dirt", "where": ["wall"], "patches": 0.7, "edge": -2})
        terrain.max = lambda *a, **k: a[0] if len(a) == 2 and a[1] == 7 else max(*a, **k)
        try:
            with self.assertRaises(D.Rejected):
                recipe.build(os.path.join(self.folder.name, "leak.scx"), d, STATS, measured=True)
        finally:
            del terrain.max

    def test_starts_black(self):
        """안 가 본 곳은 검고, 고르는 방과 강화소 방만 처음부터 보인다."""
        for name in self.each():
            raw, d = recipe.chk_of(self.path[name]), load(name)
            pos, (wide, high) = recipe.sections(raw)[b"MASK"], d["size"]
            self.assertEqual(set(raw[pos:pos + wide * high]), {255})
            eyes = [(x // 32, y // 32) for u, x, y, *_ in self.plan[name]["units"] if u == "Map Revealer"]
            self.assertEqual(set(eyes), {tuple(r["at"]) for r in (d["choose"], D.heroes(d).get("smith")) if r})

    def test_labs_are_apart(self):
        """영웅의 강화소는 모두 제 방에 있고, 거점과 구역의 네모에 안 걸치고, 앞에 그 직업의 견본이 선다."""
        for name in self.each(lambda d: D.heroes(d)["classes"]):
            d, (units, boxes) = load(name), (self.plan[name]["units"], self.plan[name]["boxes"])
            x0, y0, x1, y1 = terrain.bounds(d["heroes"]["smith"])
            kinds = {u for c in d["heroes"]["classes"] for u in D.labs_of(STATS, c["unit"])}
            mine = [(u, x, y) for u, x, y, owner, _ in units if u in kinds and owner == 7]
            self.assertEqual(len(mine), sum(len(D.labs_of(STATS, c["unit"])) for c in d["heroes"]["classes"]))
            for u, x, y in mine:
                self.assertTrue(x0 <= x / 32 <= x1 + 1 and y0 <= y / 32 <= y1 + 1, (u, x // 32, y // 32))
            for c in d["heroes"]["classes"]:
                a = boxes[f"lab {c['id']}"]
                inside = [u for u, x, y, *_ in units if a[0] <= x <= a[2] and a[1] <= y <= a[3]]
                self.assertEqual(sorted(u for u in inside if u in kinds), sorted(D.labs_of(STATS, c["unit"])))
                self.assertIn(c["unit"], inside)
                for key, b in boxes.items():
                    if key.startswith(("base", "zone", "lair", "inn", "lab")) and key != f"lab {c['id']}":
                        self.assertFalse(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3], (c["id"], key))

    def test_tech_is_apart_from_production(self):
        """자리를 안 적은 기술 건물은 저희끼리 모이고, 뽑는 건물은 기술 건물보다 저희 쪽에 가깝다."""
        for name in self.each():
            d = load(name)
            for b in D.bases(d):
                free = {row[0] for row in b["start"] if len(row) == 2}
                makes = {D.maker(u) for u in b["troops"]}
                at = self.plan[name]["boxes"][f"base {b['id']}"]
                here = [(u, x / 32, y / 32) for u, x, y, owner, _ in self.plan[name]["units"] if owner == 7 and u in free and at[0] <= x <= at[2] and at[1] <= y <= at[3]]
                tech = [p for u, *p in here if u not in makes | {*D.RACES[b["race"]][:5]}]
                for p in tech:
                    self.assertLess(max(math.dist(p, q) for q in tech), 9, (b["id"], tech))
                    for u, *q in here:
                        if u in makes and u != D.hall(b):
                            self.assertGreater(math.dist(p, q), 6, (b["id"], u, p, q))

    def test_prices_are_on_the_inns(self):
        """값을 바꾸면 여관 이름의 숫자도 따라 바뀐다."""
        for name in self.each():
            d = load(name)
            for inn in d["inns"]:
                fee = [inn.get("price", 0), D.heroes(d).get("revive", {}).get("ore", 0) if D.heroes(d).get("home") == inn["id"] else 0]
                shown = scmap.Cli(self.path[name]).run("unitdef", "get", self.path[name], str(STATS[inn["unit"]]["id"]))
                for n in filter(None, fee):
                    self.assertIn(f"{n}원", shown)

    def test_enemy_ai_may_build_and_must_pay(self):
        """적 본진의 AI 는 제 종족의 것을 모두 뽑고 연구할 수 있고, 적 유닛도 제값을 낸다. 공짜면 끝없이 쏟아진다."""
        for name in self.each(D.lairs):
            d, raw = load(name), recipe.chk_of(self.path[name])
            at, race = recipe.sections(raw), d["lairs"][0]["race"]
            row = lambda u, off: struct.unpack_from("<H", raw, at[b"UNIx"] + off + 2 * STATS[u]["id"])[0]
            for u in D.natives(STATS, race):
                self.assertEqual((raw[at[b"PUNI"] + 7 * 228 + STATS[u]["id"]], raw[at[b"PUNI"] + 2964 + 7 * 228 + STATS[u]["id"]]), (1, 0), u)
                if not raw[at[b"UNIx"] + STATS[u]["id"]]:
                    self.assertEqual((row(u, 228 * 10), row(u, 228 * 12)), (STATS[u]["minerals"], STATS[u]["gas"]), u)
                    self.assertAlmostEqual(row(u, 228 * 8), STATS[u]["build_time"], delta=1)
            self.assertEqual(sum(raw[at[b"PTEx"] + 7 * 44:at[b"PTEx"] + 8 * 44]), 44)
            self.assertGreater(sum(raw[at[b"PUPx"] + 7 * 61:at[b"PUPx"] + 8 * 61]), 40)
            text = scmap.Cli(self.path[name]).trigger_text()
            self.assertEqual(re.findall(r'Run AI Script At Location\("(\w+)", "([^"]+)"\)', text), [(D.LETTER[race] + "HIf", "lair " + d["lairs"][0]["id"])])

    def test_endings_in_the_saved_map(self):
        """저장한 맵의 승패 트리거: 이기는 것은 사람 모두에게, 모두가 지는 것은 lose 를 적은 맵에만 있다."""
        for name in self.each():
            d, ends = load(name), {"Victory": [], "Defeat": []}
            for who, conds, acts in W.parse(scmap.Cli(self.path[name]).trigger_text()):
                for act, _ in acts:
                    if act in ends:
                        ends[act].append((who, conds))
            people = [f"Player {i}" for i in range(1, d["players"] + 1)]
            self.assertEqual([who for who, _ in ends["Victory"]], [people])
            self.assertEqual(len(ends["Defeat"]), bool(d["lose"]) + any(D.heir(b) for b in D.bases(d)), ends["Defeat"])

    def test_no_eud(self):
        for path in self.path.values():
            self.assertNotRegex(scmap.Cli(path).trigger_text(), "Memory\\(")

    def test_saved_triggers_play(self):
        """저장한 맵에서 꺼낸 트리거로도 역할을 고르고 구역이 끝난다."""
        for name in self.each():
            d, first = load(name), roles_of(load(name))[0]
            w = W.World(scmap.Cli(self.path[name]).trigger_text(), d, STATS, made(name)[1], {1}, cycles=rules.CYCLES)
            w.var, w.peace = made(name, rules.CYCLES)[3], True
            w.step(1)
            play.seat(w, {"Player 1": first})
            w.step(12)
            self.assertEqual(val(w, "Player 1", "role"), 1)
            finish(w, 1)
            self.assertEqual(val(w, P8, "done 1"), 1)

    def test_all_words_come_from_the_design(self):
        """설계의 글마다 표시를 붙여 만들면, 맵에 표시 없는 한글이 없어야 한다."""
        def mark(v):
            if isinstance(v, dict):
                return {k: mark(x) for k, x in v.items()}
            if isinstance(v, list):
                return [mark(x) for x in v]
            return "@" + v if isinstance(v, str) and re.search("[가-힣]", v) else v
        for name in self.each():
            d = mark(load(name))
            for text in re.findall(r'"((?:[^"\\]|\\.)*)"', rules.Script(d, STATS).build() + rules.briefing(d)):
                if re.search("[가-힣]", text):
                    self.assertIn("@", text)

    def test_maps_differ(self):
        code, out = self.script("compare_maps.py", *self.path.values())
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
