#!/usr/bin/env python3
"""배운 맵 없이 도는 시험: python3 test_recipe.py [-v] [Rules|Vacant|Bad|Maps ...]   (SC_INSTALL, SPLASH_CLI 필요)

규칙은 recipe 가 낸 트리거 글을 world.py 의 해석기로 그대로 돌려 본다. 게임에서 해 본 것은 아니다.
"""
import copy
import itertools
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import design as D  # noqa: E402
import play  # noqa: E402
import recipe  # noqa: E402
import rules  # noqa: E402
import scmap  # noqa: E402
import terrain  # noqa: E402
import world as W  # noqa: E402

STATS = D.unit_stats()
NAMES = ("canyon", "frozen")
P7, P8 = W.P7, W.P8
_cache = {}


def load(name="canyon"):
    return copy.deepcopy(D.load(os.path.join(HERE, "examples", name + ".json")))


def made(name="canyon", cycles=2, without=()):
    """밑그림 땅에 놓은 자리와 트리거. 지형 도구 없이 규칙만 본다."""
    key = (name, cycles, without)
    if key not in _cache:
        d = load(name)
        script = rules.Script(d, STATS, cycles=cycles, without=without)
        _cache[key] = d, play.flat_plan(d, STATS), script.build(), script.var
    return _cache[key]


def world(roles, name="canyon", cycles=2, peace=True, pick=True, seconds=6):
    """roles: {1: "town", 2: "bow"}. 고르는 데까지 하고 준다. peace 면 싸우지 않는다."""
    d, plan, text, var = made(name, cycles)
    w = W.World(text, copy.deepcopy(d), STATS, plan, set(roles), cycles=cycles, seed=1)
    w.var, w.peace = var, peace
    w.step(1)
    if pick:
        play.seat(w, None, {f"Player {i}": r for i, r in roles.items() if r})
        w.step(2 * seconds)
    return w


def val(w, who, name):
    return w.dead.get((who, w.var[name]), 0)


def heard(w, who, key, group=None):
    text = w.d["text"][key] if group is None else w.d["text"][key][group]
    probe = rules.rich(text.split("\n")[0], **{**rules.words_of(w.d), "role": "", "kills": 0, "friend": "", "count": 0})
    if "{role" in text:                          # 역할 이름이 그때그때 다른 글은 이름 뒤만 본다
        probe = rules.rich(re.sub(r"^.*?\{role[^}]*\}", "", text.split("\n")[0]), **rules.words_of(w.d))
    return sum(p == who and probe in t for _, p, t in w.said)


def body(w, who, unit):
    return next((u for u in w.units if u.owner == who and u.s.name == unit), None)


def go(w, u, where):
    u.x, u.y = w.centre(where)
    u.goal = None


class Rules(unittest.TestCase):
    def each(self):
        for name in NAMES:
            with self.subTest(name):
                yield name

    def test_every_role_can_be_picked(self):
        for name in self.each():
            d = load(name)
            for role in ["town", "camp", *[c["id"] for c in d["heroes"]["classes"]]]:
                w = world({1: role}, name)
                self.assertEqual(val(w, P8, "phase"), rules.PLAY)
                self.assertEqual(w.count("Player 1", d["choose"]["unit"]), 0)
                self.assertEqual(heard(w, "Player 1", "picked", role), 1)
                hall = D.TOWNS[d["town"]["kit"]]["hall"]
                self.assertEqual(w.count("Player 1", hall), int(role == "town"))
                self.assertEqual(w.count(P7, hall), int(role != "town"))
                self.assertEqual(w.count("Player 1", d["camp"]["chief"]["unit"]), int(role == "camp"))

    def test_taken_role_turns_you_back(self):
        w = world({1: "town", 2: "town"})
        roles = sorted(val(w, p, "role") for p in ("Player 1", "Player 2"))
        self.assertEqual(roles, [0, rules.TOWN])
        self.assertGreaterEqual(heard(w, "Player 2", "full"), 1)
        self.assertEqual(val(w, P8, "phase"), rules.CHOOSE)
        self.assertTrue(w.inside(body(w, "Player 2", w.d["choose"]["unit"]), "choose"))

    def test_nobody_waits_for_an_absent_mind(self):
        """안 고르는 사람이 있어도 시간이 지나면 겹치지 않는 역할을 받고 시작한다."""
        for name in self.each():
            for n in (1, 3, 6):
                w = world({i: None for i in range(1, n + 1)}, name, pick=False)
                w.step(2 * (w.d["choose"]["seconds"] + 12))
                got = [val(w, f"Player {i}", "role") for i in range(1, n + 1)]
                self.assertTrue(all(got) and len(set(got)) == n, got)
                self.assertEqual(val(w, P8, "phase"), rules.PLAY)

    def test_town_leader_dies_and_returns(self):
        for name in self.each():
            w = world({1: "town"}, name)
            t = w.d["town"]
            hall, worker = D.TOWNS[t["kit"]]["hall"], D.TOWNS[t["kit"]]["worker"]
            before = w.count("Player 1", worker)
            w.kill(body(w, "Player 1", t["leader"]["unit"]))
            w.step(4)
            self.assertEqual((w.count("Player 1", hall), w.count(P7, hall), w.count("Player 1", worker)), (0, 1, 0))
            self.assertEqual(val(w, P8, "town"), 0)
            w.step(2 * (t["exile"] + 4))
            self.assertEqual((w.count("Player 1", hall), w.count(P7, hall)), (1, 0))
            self.assertGreaterEqual(w.count("Player 1", worker), before)
            self.assertFalse(w.over)

    def test_chief_then_heir_then_out(self):
        for name in self.each():
            w = world({1: "camp", 2: "town"}, name)
            c = w.d["camp"]
            w.kill(body(w, "Player 1", c["chief"]["unit"]))
            w.step(4)
            self.assertEqual(w.count("Player 1", c["heir"]["unit"]), 1)
            self.assertFalse(w.over)
            w.kill(body(w, "Player 1", c["heir"]["unit"]))
            w.step(20)
            self.assertEqual(w.over, {"Player 1": "Defeat"})
            w.step(16)
            self.assertEqual(val(w, P8, "camp"), 0)
            self.assertEqual(sum(w.count("Player 1", u) for u in D.camp_types(w.d)), 0)
            self.assertNotIn("Player 2", w.over)

    def test_hero_rises_on_town_money(self):
        for name in self.each():
            d = load(name)
            c, rev = d["heroes"]["classes"][0], d["heroes"]["revive"]
            w = world({1: c["id"], 2: "town"}, name)
            w.ore["Player 2"] = rev["ore"] - 1
            w.kill(body(w, "Player 1", c["unit"]))
            w.step(2 * rev["seconds"] + 12)
            self.assertEqual(w.count("Player 1", c["unit"]), 0)
            self.assertGreaterEqual(heard(w, "Player 1", "poor"), 1)
            self.assertGreaterEqual(heard(w, "Player 2", "owed"), 1)
            w.ore["Player 2"] = rev["ore"] + 7
            w.step(4)
            self.assertEqual((w.count("Player 1", c["unit"]), w.ore["Player 2"]), (1, 7))
            # 마을을 컴퓨터가 맡으면 돈 없이 일어난다
            w = world({1: c["id"]}, name)
            w.kill(body(w, "Player 1", c["unit"]))
            w.step(2 * rev["seconds"] - 6)
            self.assertEqual(w.count("Player 1", c["unit"]), 0)
            w.step(20)
            self.assertEqual(w.count("Player 1", c["unit"]), 1)

    def test_labs_are_lent_only_while_standing(self):
        for name in self.each():
            d = load(name)
            for c in d["heroes"]["classes"]:
                w = world({1: c["id"]}, name)
                gifts = D.lab_gifts(STATS, c)
                mine = lambda: {u.s.name for u in w.units if u.owner == "Player 1" and u.s.building}
                self.assertEqual(mine(), set())
                hero = body(w, "Player 1", c["unit"])
                go(w, hero, f"lab {c['id']}")
                w.step(2)
                self.assertEqual(mine(), set(gifts))
                go(w, hero, "rally 1")
                w.step(2)
                self.assertEqual(mine(), set())

    def test_inns_heal_only_guests(self):
        for name in self.each():
            d = load(name)
            hero = d["heroes"]["classes"][0]
            for role, unit, heals in (("town", next(iter(d["town"]["guards"])), {"town": False, "camp": True}),
                                      ("camp", next(iter(d["camp"]["guards"])), {"town": True, "camp": False}),
                                      (hero["id"], hero["unit"], {"town": True, "camp": True})):
                for inn, good in heals.items():
                    w = world({1: role}, name)
                    u = body(w, "Player 1", unit)
                    u.hp = 1
                    go(w, u, f"inn {inn}")
                    w.step(2 * d["inns"]["every"] + 4)
                    self.assertEqual(u.hp > 1, good, (role, inn))

    def test_kills_pay_and_bring_friends(self):
        for name in self.each():
            d = load(name)
            h = d["heroes"]
            w = world({1: h["classes"][1]["id"]}, name)
            w.score["Player 1"] = 3 * h["score"] + 1
            w.kills["Player 1"] = h["friends"][0]["kills"]
            w.step(8)
            self.assertEqual(w.gas["Player 1"], 3 * h["gas"])
            f = h["friends"][0]
            self.assertEqual(w.count("Player 1", f["unit"]), f["count"])
            w.step(10)
            self.assertEqual(w.count("Player 1", f["unit"]), f["count"])

    def test_boss_opens_the_next_gate_once(self):
        for name in self.each():
            w = world({1: "town"}, name)
            for k, z in enumerate(w.d["zones"][:-1], 1):
                gate = z["gate"]["unit"]
                self.assertGreater(w.count(P8, gate, f"gate {k}"), 0)
                x, y = w.centre(f"boss {k + 1}")
                here = tuple(int(v) // 32 for v in w.centre("yard"))
                self.assertNotIn(here, w.field(x, y), "문이 닫혔는데 길이 이어진다")
                w.kill(body(w, P8, z["boss"]["unit"]))
                w.step(4)
                self.assertEqual(w.count(P8, gate, f"gate {k}"), 0)
                self.assertEqual(val(w, P8, "stage"), k + 1)
                self.assertIn(here, w.field(x, y))
                self.assertEqual(heard(w, "Player 1", "opened", z["id"]), 1)
            w.kill(body(w, P8, w.d["zones"][-1]["boss"]["unit"]))
            w.step(20)
            self.assertEqual(w.over, {"Player 1": "Victory"})

    def test_losing_the_hall_ends_it_for_all(self):
        for name in self.each():
            for roles in ({1: "town", 2: "camp"}, {1: "camp"}, {3: load(name)["heroes"]["classes"][0]["id"]}):
                w = world(roles, name)
                hall = D.TOWNS[w.d["town"]["kit"]]["hall"]
                w.kill(next(u for u in w.units if u.s.name == hall))
                w.step(2 * (rules.RUIN + 10))
                self.assertEqual(w.over, {f"Player {i}": "Defeat" for i in roles})

    def test_wiped_out_is_not_stuck(self):
        """전사와 일꾼이 모두 죽어도 다시 일어날 길이 있다. 오버로드를 전사로 세면 안 된다."""
        for name in self.each():
            for role in ("camp", "town"):
                w = world({1: role}, name)
                lost = w.d["camp"]["warriors"] if role == "camp" else [D.TOWNS[w.d["town"]["kit"]]["worker"]]
                for u in [u for u in w.units if u.owner == "Player 1" and u.s.name in lost]:
                    w.kill(u)
                w.ore["Player 1"] = 0
                w.step(2 * 65)
                self.assertGreaterEqual(w.count("Player 1", next(iter(lost))), 2, role)

    def test_boss_that_strays_goes_home(self):
        w = world({1: "town"})
        boss = body(w, P8, w.d["zones"][0]["boss"]["unit"])
        go(w, boss, "yard")
        w.orders.clear()
        w.step(60)
        self.assertTrue([o for o in w.orders if o[2] == boss.s.name and o[4] == "boss 1"])

    def test_clock_runs_in_real_seconds(self):
        """게임과 같은 속도(1초에 열두 바퀴)로 돌려도 초가 맞고, 습격이 제때 온다."""
        w = world({1: "town"}, cycles=rules.CYCLES)
        first = w.d["raids"]["first"]
        w.step(2 * (first - 20))
        self.assertAlmostEqual(val(w, P8, "clock"), w.now, delta=3)
        self.assertEqual(w.count(P8, "Men", "rift"), 0)
        w.step(2 * 32)
        self.assertGreater(w.count(P8, "Men", "rift"), 0)


class Vacant(unittest.TestCase):
    """빈자리. 사람이 있는 역할의 모든 조합에서 나머지를 컴퓨터가 맡는지 본다."""

    def crew(self, w, seconds=200):
        """그동안 P7 이 낸 병력: (마을 지원군, 야만족 지원군, 용병 수)."""
        born, make = {}, w.make

        def watch(owner, name, x, y, safe=False):
            if owner == P7:
                born[name] = born.get(name, 0) + 1
            return make(owner, name, x, y, safe)
        w.make = watch
        w.step(2 * seconds)
        ranks = [r["unit"] for r in w.d["stand_in"]["hero"]["ranks"]]
        return (sum(born.get(u, 0) for u in w.d["town"]["troops"]), sum(born.get(u, 0) for u in w.d["camp"]["warriors"]), sum(w.count(P7, r) for r in ranks))

    def quiet(self, w):
        """게임이 무시하는 자리(빈 자리, 나간 자리, P9~P12)에 아무것도 적거나 만들지 않았다."""
        self.assertEqual({k: n for k, n in w.ignored.items() if k[0] not in ("Set Resources", "Set Score")}, {})

    def there(self, w):
        return tuple(int(val(w, P8, k) > 0) for k in ("town", "camp")) + (val(w, P8, "heroes"), val(w, P8, "heads"))

    def test_every_combination(self):
        """앞자리부터 앉아도, 뒷자리에 띄엄띄엄 앉아도 같다."""
        for name in NAMES:
            d = load(name)
            heroes, seats, last = [c["id"] for c in d["heroes"]["classes"]], d["heroes"]["seats"], d["players"]
            for town, camp, n in itertools.product((0, 1), (0, 1), range(seats + 1)):
                who = ["town"] * town + ["camp"] * camp + heroes[:n]
                if not 1 <= len(who) <= last:
                    continue
                for sit in {tuple(range(1, len(who) + 1)), tuple(range(last, last - len(who), -1))}:
                    with self.subTest(name, town=town, camp=camp, heroes=n, seats=sit):
                        w = world(dict(zip(sit, who)), name)
                        self.assertEqual(self.there(w), (town, camp, n, len(who)))
                        a, b, c = self.crew(w, 145)
                        self.assertEqual((a > 0, b > 0, c), (not town, not camp, seats - n))
                        self.quiet(w)

    def left_behind(self, w):
        d = w.d
        types = {*D.town_types(d), *D.camp_types(d), *[c["unit"] for c in d["heroes"]["classes"]]}
        return [(u.owner, u.s.name) for u in w.units if (u.owner in w.gone or u.owner == "Player 12") and u.s.name in types and not u.safe]

    def test_leaving_midway(self):
        """도중에 나가면 유닛이 바로 중립(P12)이 되든, 조금 뒤에 되든, 그 자리에 남든 컴퓨터가 이어받고 남은 사람은 계속한다."""
        for name in NAMES:
            d = load(name)
            hero, hall = d["heroes"]["classes"][0], D.TOWNS[d["town"]["kit"]]["hall"]
            for how in ({}, {"after": 3}, {"neutral": False}):
                for role in ("town", "camp", hero["id"]):
                    with self.subTest(name, role=role, how=how):
                        w = world({3: role, 5: d["heroes"]["classes"][1]["id"]}, name)
                        w.step(40)
                        w.leave("Player 3", **how)
                        w.step(24)
                        self.assertEqual(self.there(w), (0, 0, 1, 1))
                        self.assertEqual(self.left_behind(w), [])
                        self.assertEqual(w.count(P7, hall), 1)
                        a, b, c = self.crew(w)
                        self.assertTrue(a and b)
                        self.assertEqual(c, d["heroes"]["seats"] - 1)
                        self.assertEqual((w.over, val(w, P8, "phase"), val(w, P8, "class 1")), ({}, rules.PLAY, 0))
                        self.quiet(w)

    def test_people_leave_one_by_one(self):
        """여섯이 하나씩 나가도 마지막 사람까지 이어진다."""
        for name in NAMES:
            d = load(name)
            who = ["town", "camp", *[c["id"] for c in d["heroes"]["classes"]]][:d["players"]]
            w = world(dict(enumerate(who, 1)), name)
            for i in range(1, len(who)):
                w.leave(f"Player {i}")
                w.step(30)
                self.assertEqual(self.there(w), (int(i < 1), int(i < 2), len(who) - max(i, 2), len(who) - i))
                self.assertEqual(self.left_behind(w), [])
            a, b, c = self.crew(w)
            self.assertTrue(a and b)
            self.assertEqual((c, w.over), (d["heroes"]["seats"] - 1, {}))
            self.quiet(w)

    def test_leaving_before_or_between(self):
        """고르기 전에 나가도, 쓰러져 있거나 촌장을 잃은 동안 나가도 막히지 않는다."""
        for name in NAMES:
            d = load(name)
            hero, other = d["heroes"]["classes"][:2]
            w = world({1: None, 2: hero["id"]}, name)          # P1 은 안 고르고 나간다
            self.assertEqual(val(w, P8, "phase"), rules.CHOOSE)
            w.leave("Player 1")
            w.step(10)
            self.assertEqual(val(w, P8, "phase"), rules.PLAY)
            w = world({1: "town", 2: hero["id"], 3: other["id"]}, name)
            w.kill(body(w, "Player 2", hero["unit"]))
            w.kill(body(w, "Player 1", d["town"]["leader"]["unit"]))
            w.step(4)
            w.leave("Player 1"), w.leave("Player 2")
            w.step(2 * (d["town"]["exile"] + d["heroes"]["revive"]["seconds"]))
            self.assertEqual(self.there(w), (0, 0, 1, 1))
            self.assertEqual((w.count(P7, D.TOWNS[d["town"]["kit"]]["hall"]), w.over), (1, {}))
            w.kill(body(w, "Player 3", other["unit"]))         # 마을이 컴퓨터에게 갔으니 돈 없이 일어난다
            w.step(2 * d["heroes"]["revive"]["seconds"] + 10)
            self.assertEqual(w.count("Player 3", other["unit"]), 1)
            self.quiet(w)

    def test_fallen_leaver_does_not_nag_the_town(self):
        d = load()
        w = world({1: "town", 2: "bow"})
        w.ore["Player 1"] = 0
        w.kill(body(w, "Player 2", d["heroes"]["classes"][0]["unit"]))
        w.step(2 * d["heroes"]["revive"]["seconds"] + 10)
        w.leave("Player 2")
        w.step(10)
        before = heard(w, "Player 1", "owed")
        self.assertGreaterEqual(before, 1)
        w.step(120)
        self.assertEqual(heard(w, "Player 1", "owed"), before)

    def test_no_trigger_writes_to_a_seat_by_number(self):
        for name in NAMES:
            text = made(name)[2]
            self.assertEqual(re.findall(r'Set Deaths\("Player (?!8")\d+"[^)]*\)', text), [])
            self.assertEqual(re.findall(r'(?:Create|Remove|Kill) Unit[^(]*\("Player (?!7"|8")\d+"[^)]*\)', text), [])

    def test_helpers_wait_at_the_mouth_and_follow_people_in(self):
        for name in NAMES:
            w = world({1: load(name)["heroes"]["classes"][0]["id"]}, name)
            w.step(2 * 120)
            goals = {o[4] for o in w.orders if o[0] == P8 and o[1] == P7}
            self.assertEqual(goals, {"rally 1"})
            hero = body(w, "Player 1", w.d["heroes"]["classes"][0]["unit"])
            go(w, hero, "nest 1 2")
            w.orders.clear()
            w.step(2 * 25)
            self.assertIn("lead", {o[4] for o in w.orders if o[1] == P7})
            x, y = w.centre("lead")
            self.assertLess(abs(x - hero.x) + abs(y - hero.y), 40)

    def test_each_role_alone_reaches_the_end(self):
        """가장 중요한 것: 어느 역할을 혼자 맡아도 이기는 판이 있다. 아무것도 안 하면 진다."""
        for name in NAMES:
            d, plan, text, var = made(name)
            for role in ("town", "camp", d["heroes"]["classes"][0]["id"]):
                with self.subTest(name, role=role):
                    self.assertTrue(any(play.play(d, STATS, plan, text, var, {"Player 1": role}, seed=s)["won"] for s in range(3)))
            r = play.play(d, STATS, plan, text, var, {"Player 1": "town"}, style={"Player 1": {"idle": True}})
            self.assertEqual(r["over"], {"Player 1": "Defeat"})


# 처음부터 붙여 주는 업그레이드의 이름. 번호는 헷갈리기 쉬워 `splash-cli upgrade list` 의 이름으로 견준다
WITH = {"Terran Marine": ["U238 Shells"], "Terran Vulture": ["Ion Thrusters"], "Jim Raynor (Vulture)": ["Ion Thrusters"],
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
    """일부러 망친 설계는 까닭을 알리며 거절한다."""

    def refuse(self, change, *words, name="canyon"):
        d = load(name)
        change(d)
        with self.assertRaises(D.Rejected) as e:
            D.check(d, STATS)
            play.flat_plan(d, STATS)
        for word in words:
            self.assertIn(word, str(e.exception))

    def test_shape(self):
        self.refuse(lambda d: d.pop("raids"), "raids")
        self.refuse(lambda d: d["town"].update(color=3), "town.color")
        self.refuse(lambda d: d["text"].pop("owed"), "text.owed")
        self.refuse(lambda d: d["text"]["picked"].pop("bow"), "text.picked.bow")

    def test_goals_need_color(self):
        self.refuse(lambda d: d["text"]["goal"].update(choose="비콘에 올라가 역할을 고르세요."), "text.goal.choose", "노랑")
        def dull(d):
            d["text"]["goal"]["town"] = re.sub(r"\{(초록|빨강)\}", "{기본}", d["text"]["goal"]["town"])
        self.refuse(dull, "text.goal.town", "초록", "빨강")

    def test_price_must_show(self):
        self.refuse(lambda d: d["text"].update(inn_sign="{inn_town}"), "text.inn_sign", "{price}")

    def test_values(self):
        self.refuse(lambda d: d["camp"].update(kit="terran", warriors={"Terran Firebat": d["camp"]["warriors"]["Protoss Zealot"]}), "town.kit 와 camp.kit")
        self.refuse(lambda d: d["foes"]["dog"].update(unit="Terran Marine"), "Terran Marine")
        self.refuse(lambda d: d["heroes"]["classes"][0].update(unit="Protoss Dark Templar"), "쓸 수 있는 것")
        self.refuse(lambda d: d["zones"][0]["gate"].update(unit="Zerg Creep Colony"), "gate.unit")
        self.refuse(lambda d: d["heroes"].update(seats=2), "heroes.seats")
        self.refuse(lambda d: d["zones"][0].pop("gate"), "gate")
        self.refuse(lambda d: d["foes"]["dog"].pop("damage"), "damage")
        self.refuse(lambda d: d.update(boss_share=[100] * 5 + [90]), "boss_share")
        self.refuse(lambda d: d["raids"].update(waves=d["raids"]["waves"][:2]), "waves")

    def test_all_reasons_at_once(self):
        def change(d):
            d["heroes"]["seats"] = 2
            d["crowd"] = [2]
            d["raids"]["first"] = 5
        self.refuse(change, "heroes.seats", "crowd", "raids")

    def test_land(self):
        self.refuse(lambda d: d["raids"].update({"from": d["zones"][0]["at"]}), "raids.from")
        self.refuse(lambda d: d["choose"].update(at=[40, 100]), "choose.at")
        self.refuse(lambda d: d["zones"][1].update(at=[62, 48]), "gate")
        self.refuse(lambda d: d["terrain"].update(bars=[{"line": [[0, 70], [40, 70]], "wide": 6}], road=0.2, rough=0), "")

    def judged(self, change, name="canyon"):
        d = load(name)
        change(d)
        D.check(d, STATS)
        bad, _ = play.judge(d, STATS, play.flat_plan(d, STATS), 1)
        return "\n".join(bad)

    def test_too_easy(self):
        def soft(d):
            for z in d["zones"]:
                z["boss"].update(hp=1500, armor=0)
                z["boss"].pop("shields", None)
        self.assertRegex(self.judged(soft), "초 만에 죽습니다|분 걸립니다|보통")

    def test_too_hard(self):
        def hard(d):
            for w in d["raids"]["waves"]:
                w["foes"] = {f: 3 * n for f, n in w["foes"].items()}
            d["raids"]["every"] = 90
        self.assertRegex(self.judged(hard), "혼자 할 때 이기는 판이")


class Maps(unittest.TestCase):
    """예시 둘을 실제 맵으로 만들어 다시 읽는다. 난이도는 여기서 다시 재지 않는다(recipe.py --check)."""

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
        for name, path in self.path.items():
            with self.subTest(name):
                code, out = self.script("check_map.py", path)
                self.assertEqual(code, 0, out)
                code, out = self.script("check_buttons.py", path)
                self.assertEqual(code, 0, out)

    def test_upgrades_are_on_in_the_saved_map(self):
        """저장한 맵에서 사람 여섯과 빈자리를 맡는 P7 모두 처음부터 1단계다."""
        number = upgrade_names()
        for name, path in self.path.items():
            d, raw = load(name), recipe.chk_of(path)
            pos = recipe.sections(raw)[b"PUPx"]
            units = [*[c["unit"] for c in d["heroes"]["classes"]], *d["town"]["troops"], *d["camp"]["warriors"]]
            for unit in units:
                for up in WITH.get(unit, []):
                    for p in [*range(d["players"]), 6]:
                        n = number[up]
                        own = not raw[pos + 1586 + p * 61 + n]
                        now = raw[pos + 732 + p * 61 + n] if own else raw[pos + 1525 + n]
                        with self.subTest(name, unit=unit, upgrade=up, player=p + 1):
                            self.assertEqual(now, 1)

    def test_nothing_stands_out_of_reach(self):
        """적과 건물이 갈 수 없는 절벽 위나 물에 놓이지 않는다."""
        for name, path in self.path.items():
            d, cli = load(name), scmap.Cli(path)
            grid = scmap.walk_grid(cli, d["terrain"]["tileset"], 0, 0, *d["size"])
            area = {(x // 4, y // 4) for x, y in terrain.reach_map(grid, d["town"]["at"], (), 2)}
            for u, x, y, owner, _ in self.plan[name]["units"]:
                if owner in (7, 8) and u not in ("Start Location", "Zerg Nydus Canal", "Zerg Overlord"):
                    self.assertTrue(any((x // 32 + i, y // 32 + j) in area for i in (-1, 0, 1) for j in (-1, 0, 1)), (name, u, x // 32, y // 32))

    def test_paint_that_leaks_is_refused(self):
        """바탕에 칠한 땅이 방과 이어지면 구역 밖으로 걸어 나간다."""
        d = load("frozen")
        d["terrain"]["paint"].append({"paint": "Dirt", "where": ["wall"], "patches": 0.7, "edge": -2})
        d["terrain"]["base"] = "Water"
        terrain.max = lambda *a, **k: a[0] if len(a) == 2 and a[1] == 7 else max(*a, **k)
        try:
            with self.assertRaises(D.Rejected):
                recipe.build(os.path.join(self.folder.name, "leak.scx"), d, STATS, measured=True)
        finally:
            del terrain.max

    def test_revive_price_is_on_the_inn(self):
        """값을 바꾸면 여관 이름의 숫자도 따라 바뀐다."""
        for name, path in self.path.items():
            d = load(name)
            shown = scmap.Cli(path).run("unitdef", "get", path, str(STATS[d["inns"]["town"]["unit"]]["id"]))
            self.assertIn(f"{d['heroes']['revive']['ore']}원", shown)
            d["heroes"]["revive"]["ore"] = 777
            self.assertIn("777원", recipe.inn_sign(d))

    def test_no_eud(self):
        for path in self.path.values():
            self.assertNotRegex(chk_text(path), "Memory\\(")

    def test_saved_triggers_play(self):
        """저장한 맵에서 꺼낸 트리거로도 역할을 고르고 구역이 열린다."""
        for name, path in self.path.items():
            with self.subTest(name):
                d = load(name)
                text = chk_text(path)
                w = W.World(text, d, STATS, made(name)[1], {1}, cycles=rules.CYCLES)
                w.var, w.peace = made(name, rules.CYCLES)[3], True
                w.step(1)
                play.seat(w, None, {"Player 1": "town"})
                w.step(12)
                self.assertEqual(val(w, "Player 1", "role"), rules.TOWN)
                w.kill(body(w, P8, d["zones"][0]["boss"]["unit"]))
                w.step(4)
                self.assertEqual(val(w, P8, "stage"), 2)

    def test_all_words_come_from_the_design(self):
        """설계의 글마다 표시를 붙여 만들면, 맵에 표시 없는 한글이 없어야 한다."""
        def mark(v, key=""):
            if isinstance(v, dict):
                return {k: mark(x, k) for k, x in v.items()}
            if isinstance(v, list):
                return [mark(x, key) for x in v]
            return "@" + v if isinstance(v, str) and re.search("[가-힣]", v) else v
        d = mark(load())
        script = rules.Script(d, STATS)
        for text in re.findall(r'"((?:[^"\\]|\\.)*)"', script.build() + rules.briefing(d)):
            if re.search("[가-힣]", text):
                self.assertIn("@", text)

    def test_two_maps_differ(self):
        code, out = self.script("compare_maps.py", self.path["canyon"], self.path["frozen"])
        self.assertEqual(code, 0, out)


def chk_text(path):
    cli = scmap.Cli(path)
    return cli.trigger_text()


if __name__ == "__main__":
    unittest.main()
