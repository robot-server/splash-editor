#!/usr/bin/env python3
"""배운 맵 없이 도는 검사. SC_INSTALL 과 SPLASH_CLI 가 있어야 한다.

    python3 test_recipe.py                 모두 (약 3분)
    python3 test_recipe.py Rules Words     고른 묶음만. 묶음은 서로 기대지 않으니 나눠 돌려도 된다
"""
import copy
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import balance  # noqa: E402
import cast  # noqa: E402
import form  # noqa: E402
import quality  # noqa: E402
import recipe  # noqa: E402
import rules  # noqa: E402
import simulate  # noqa: E402
from rules import DONE, FIGHT, HUMAN, LOST, MOVE, OUT, RISEN, WON  # noqa: E402

A, B = (os.path.join(HERE, "examples", n) for n in ("frozen-port.json", "dust-airfield.json"))
FORK = os.path.join(HERE, "examples", "options-fork.json")
SCRIPTS = os.path.join(HERE, "..", "..", "scripts")


def load(path, fork=False):
    d = form.load(path)
    if fork:
        d.update(form.load(FORK))
    return d


def short(path=A, keep=("market", "clinic", "square"), fork=False):
    """구역을 몇 개만 남긴 설계. 흐름을 볼 때 쓴다."""
    d = form.expand(load(path, fork))
    d["sections"] = [s for s in d["sections"] if s["id"] in keep]
    return d


def until(w, d, test, move=simulate.scout, limit=9000):
    for _ in range(limit):
        if test(w):
            return w
        move(w, d)
        w.step()
    raise AssertionError(f"안 일어났습니다. 구역 {w.var('stage')} 단계 {w.var('phase')} 바퀴 {w.var('beat')}")


def still(w, d):
    pass


def run(w, d, n, move=still):
    for _ in range(n):
        move(w, d)
        w.step()


def hero(w, d, p=1):
    return next((u for u in w.units if u.owner == f"Player {p}" and u.kind in (d["units"]["hero"], d["units"]["vehicle"], d["units"]["risen"])), None)


class Design(unittest.TestCase):
    """설계만 보고 거르는 것."""

    def faults(self, d):
        bad = form.check(d)
        if bad:
            return bad
        form.expand(d)
        return cast.judge(d, recipe.unit_stats()) + quality.design(d, recipe.unit_stats()) + quality.words(d)

    def refuse(self, change, say, path=A):
        d = load(path)
        change(d)
        found = self.faults(d)
        self.assertTrue(any(say in f for f in found), (say, found[:6]))

    def test_examples_pass(self):
        for path in (A, B):
            self.assertEqual(self.faults(load(path)), [], path)
        self.assertEqual(self.faults(load(B, fork=True)), [])

    def test_form(self):
        self.refuse(lambda d: d.update(speed=3), "speed: 모르는 칸")
        self.refuse(lambda d: d.pop("army"), "army: 빠졌습니다")
        self.refuse(lambda d: d["sections"][0].update(stop="여기"), "sections[market].stop")
        self.refuse(lambda d: d["text"].pop("won"), "text.won: 빠졌습니다")
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            f.write('{"title": "가", "title": "나"}')
        with self.assertRaises(ValueError):
            form.load(f.name)
        os.unlink(f.name)

    def test_cast(self):
        self.refuse(lambda d: d["units"].update(hero="Sarah Kerrigan (Ghost)"), "units.hero")
        self.refuse(lambda d: d["units"].update(soldier=d["units"]["hero"]), "에서도 씁니다")
        self.refuse(lambda d: d["foes"].update(crow="Zerg Scourge"), "못 때린다")
        self.refuse(lambda d: d["stats"].pop("Zerg Hydralisk"), "stats.Zerg Hydralisk: 빠졌습니다")
        self.refuse(lambda d: d["sections"][1].pop("gate"), "sections[clinic].gate")
        self.refuse(lambda d: d["sections"][-1]["boss"].update(foe="spitter"), "떼로도 나옵니다")
        self.refuse(lambda d: d["sections"][1].update(finds=[[24, 100], [28, 106], [20, 110], [24, 112]]), "12타일도 안 됩니다")

    def test_barrel_breaks_in_a_few_shots(self):
        stats = recipe.unit_stats()
        for path in (A, B):
            d = load(path)
            barrel = d["units"]["barrel"]
            for who in (d["units"]["hero"], d["units"]["vehicle"]):    # 가스통은 무엇으로 때려도 0.5 만 깎인다
                self.assertEqual(cast.hit(d, stats, who, barrel), .5)
            self.assertLessEqual(d["stats"][barrel]["hp"] / .5, 4)
            self.refuse(lambda d: d["stats"][barrel].update(hp=80), "160발", path)

    def test_shape_of_a_run(self):
        self.refuse(lambda d: d.update(sections=d["sections"][:3]), "sections 의 수")
        self.refuse(lambda d: d["sections"].pop(), "hold 나 boss 로 끝내세요")

        def bare(d):
            for s in d["sections"]:
                s.pop("vehicles", None)
        self.refuse(bare, "sections.vehicles")
        self.refuse(lambda d: d.update(dilemmas=["하나"]), "dilemmas")
        self.refuse(lambda d: d["stats"][d["units"]["hero"]].update(hp=200), "대 맞으면 죽습니다")
        self.refuse(lambda d: d["stats"][d["units"]["commander"]].update(hp=600), "대장이 병사 체력의 3배")
        self.refuse(lambda d: d["skills"][1].update(power=5, every=9), "무적이 전체의")

    def test_words(self):
        self.refuse(lambda d: d["text"].update(won="\x05끝"), "색 코드")
        self.refuse(lambda d: d["text"].update(won="좀비을(를) 잡았습니다"), "을(를)")
        self.refuse(lambda d: d["sections"][3]["text"].update(begin="30초 동안 버티세요"), "실제 시간과 어긋납니다")
        self.refuse(lambda d: d["text"].update(won="{nobody} 끝"), "모르는 자리표")
        self.refuse(lambda d: d["names"].update({"Zerg Zergling": "언 좀비"}), "이름이 같습니다")
        self.refuse(lambda d: d["text"].update(turned="죽었습니다"), "죽으면 좀비가 되는 것")

    def test_colors(self):
        plain = lambda t: re.sub("[\x02-\x07]", "", t)
        self.refuse(lambda d: d["text"].update(objectives=plain(d["text"]["objectives"])), "text.objectives: 이기는 법에 초록")
        self.refuse(lambda d: d["sections"][0]["text"].update(goal=plain(d["sections"][0]["text"]["goal"])), "sections[market].text.goal: 색이 없습니다")
        self.refuse(lambda d: d["text"].update(won="\x03가\x04나\x06다\x07라\x02"), "색이 네 가지")
        self.refuse(lambda d: d["text"]["briefing"].append("\x03가자\x02"), "브리핑")
        self.assertEqual(recipe.Say(load(A)).fill("\x04{commander|을}\x02 {guard|을}", {"commander": "소대장", "guard": "무전기"}, ""),
                         "\x04소대장\x02을 무전기를")      # 조사는 기본색

    def test_likeness(self):
        a, b = load(A), load(B)
        self.assertEqual(quality.likeness(a, b, "b"), [])
        w, h = a["map"]["size"]
        twin = copy.deepcopy(a)
        for s in twin["sections"]:            # 좌우로 뒤집고 숫자와 글만 바꾼 것
            s["stop"] = [w - s["stop"][0], s["stop"][1]]
        twin["camp"]["army"] = [w - a["camp"]["army"][0], a["camp"]["army"][1]]
        found = " ".join(quality.likeness(twin, a, "a"))
        for part in ("나아가는 길", "차례가 똑같습니다", "떼의 때와 수", "똑같은 글", "능력치"):
            self.assertIn(part, found)


class Words(unittest.TestCase):
    """글이 코드에 박혀 있지 않은지."""

    def test_no_text_in_code(self):
        for path, fork in ((A, False), (B, True)):
            d = load(path, fork)

            def mark(v):
                if isinstance(v, str):
                    return re.sub(r"(\{[^{}]*\})|([가-힣])", lambda m: m[1] or m[2] + "§", v)
                if isinstance(v, list):
                    return [mark(x) for x in v]
                return {k: mark(x) for k, x in v.items()}
            for key in ("title", "description", "text", "names"):
                d[key] = mark(d[key])
            for row in d["skills"] + d["sections"]:
                row["text"] = mark(row["text"])
            for s in d["skills"]:
                s["name"] = mark(s["name"])
            if fork:
                f = d["options"]["fork"]
                f["ask"], f["sign"] = mark(f["ask"]), mark(f["sign"])
                for way in f["ways"].values():
                    way["name"], way["text"] = mark(way["name"]), mark(way["text"])
            say = recipe.Say(form.expand(d))
            whole = rules.Rules(d, say).build() + recipe.briefing(d, say)
            # {boss|이} 처럼 붙인 조사는 코드가 고른다
            bare = {m for m in re.findall(r"[가-힣](?!§)", whole)} - set("은는이가을를과와으로")
            self.assertEqual(bare, set())

    def test_josa(self):
        self.assertEqual([recipe.josa(w, "을") for w in ("소대장", "무전기")], ["을", "를"])
        self.assertEqual([recipe.josa(w, "으로") for w in ("통", "길", "차")], ["으로", "로", "로"])

    def test_docs(self):
        with open(os.path.join(HERE, "NOTES.md"), encoding="utf-8") as f:
            notes = f.read()
        for table in (form.TOP, form.SKILL, form.SECTION, form.TEXTS):
            for key in table:
                self.assertIn(f"`{key}`", notes)


class Flow(unittest.TestCase):
    """만들어진 트리거를 그대로 돌린다."""

    def test_wins_with_any_number(self):
        d = short()
        for people in ((1,), (3,), (2, 4), (1, 2, 3, 4, 5)):      # 자리는 앞에서부터 차지 않는다
            w = simulate.play(simulate.world(d, people), d)
            self.assertEqual(w.ignored, [])
            self.assertEqual(w.ended, {f"Player {p}": "Victory" for p in people})
            seen = [(s, p) for _t, s, p in w.trail if s]
            self.assertEqual(seen, [(s, p) for s in (1, 2, 3) for p in (MOVE, FIGHT, DONE)] + [(3, WON)])
            for p in people:                  # 한 사람에게 한꺼번에 글이 쏟아지지 않는다
                times = [t for t, who, _x in w.said if who == f"Player {p}"]
                self.assertLess(max(sum(1 for u in times if t <= u < t + 24) for t in times), 5)

    def test_absent_players_get_nothing(self):
        d = short()
        w = simulate.world(d, (3,))
        run(w, d, 40)
        self.assertEqual([u.owner for u in w.units if u.kind == d["units"]["hero"]], ["Player 3"])

    def test_waves_grow_with_people(self):
        d, made = short(keep=("market",)), {}
        for people in ((1,), (1, 2, 3, 4, 5)):
            w = until(simulate.world(d, people), d, lambda w: w.var("phase") == FIGHT)
            run(w, d, rules.last_wave(d["sections"][0]) + 4)
            made[len(people)] = sum(n for (who, _k), n in w.made.items() if who == rules.HORDE)
        want = {n: sum(b + p * n for _t, _f, (b, p), _n in d["sections"][0]["waves"]) + sum(b + p * n for _f, (b, p), _at in d["sections"][0]["sleepers"]) for n in made}
        self.assertEqual(made, want)

    def test_horde_hunts_everyone_in_turn(self):
        d = short(keep=("square", "clinic"))
        d["sections"].reverse()               # hold 하나로 오래 본다
        w = until(simulate.world(d, (1, 2, 4)), d, lambda w: w.var("phase") == FIGHT)
        seen = set()
        for _ in range(rules.PULSE * 7):
            for p, x in ((1, 20), (2, 60), (4, 100)):
                me = hero(w, d, p)
                me.goal, me.x, me.y = None, x, 100
            w.deaths.pop((rules.ARMY, d["units"]["commander"]), None)
            w.step()
            if w.var("pulse") == rules.PULSE // 2 + 2 and w.var("phase") == FIGHT:
                seen.add(round(w.middle("hunt")[0]))
        self.assertEqual(seen, {20, 60, 100})

    def test_commander_death_loses(self):
        d = short()
        w = until(simulate.world(d, (1, 2)), d, lambda w: w.var("phase") == FIGHT)
        w.die(w.find(rules.ARMY, d["units"]["commander"])[0])
        run(w, d, rules.END_T + 10)
        self.assertEqual(set(w.ended.values()), {"Defeat"})
        self.assertIn(rules.esc(recipe.Say(d)("lost_commander")), [t for _t, _w, t in w.said])

    def test_guard_death_loses_only_while_holding(self):
        d = short()
        guard = next(s for s in d["sections"] if s["id"] == "square")["guard"]["unit"]
        w = simulate.world(d)
        run(w, d, 200)
        self.assertTrue(w.find(rules.ARMY, guard)[0].safe)       # 싸움이 시작되기 전에는 안 부서진다
        until(w, d, lambda w: w.var("stage") == 3 and w.var("phase") == FIGHT)
        run(w, d, 5)
        self.assertFalse(w.find(rules.ARMY, guard)[0].safe)
        w.die(w.find(rules.ARMY, guard)[0])
        run(w, d, 4)
        self.assertEqual((w.var("phase"), w.var("why")), (LOST, 2))

    def test_dead_player_turns_and_comes_back_by_biting(self):
        d = short()
        w = until(simulate.world(d, (1, 2)), d, lambda w: w.var("phase") == FIGHT)
        w.die(hero(w, d))
        run(w, d, 4)
        self.assertEqual((w.mine(1, "state"), hero(w, d).kind), (RISEN, d["units"]["risen"]))
        self.assertTrue(w.ally["Player 1", rules.HORDE] and w.ally[rules.HORDE, "Player 1"])
        self.assertFalse(w.ally["Player 1", rules.ARMY] or w.ally[rules.ARMY, "Player 1"])
        for _ in range(d["infection"]["bites"]):
            w.die(w.find(rules.ARMY, d["units"]["soldier"])[0], "Player 1")
        run(w, d, 4)
        self.assertEqual((w.mine(1, "state"), hero(w, d).kind, w.mine(1, "turns")), (HUMAN, d["units"]["hero"], 1))
        self.assertFalse(w.ally["Player 1", rules.HORDE] or w.ally[rules.HORDE, "Player 1"])
        self.assertTrue(w.ally["Player 1", rules.ARMY] and w.ally[rules.ARMY, "Player 1"])

    def test_bite_returns_run_out(self):
        d = short()
        w = until(simulate.world(d, (1, 2)), d, lambda w: w.var("phase") == FIGHT)
        w.deaths["Player 1", rules.MINE["turns"]] = d["infection"]["returns"]
        w.killed["Player 1", d["units"]["soldier"]] = 99
        w.die(hero(w, d))
        run(w, d, 20)
        self.assertEqual(w.mine(1, "state"), RISEN)

    def test_rotten_player_waits_for_the_next_section(self):
        d = short()
        w = until(simulate.world(d, (1, 2)), d, lambda w: w.var("phase") == FIGHT)
        w.die(hero(w, d))
        run(w, d, rules.ticks(d["infection"]["seconds"]) + 8)
        self.assertEqual((w.mine(1, "state"), hero(w, d)), (OUT, None))
        until(w, d, lambda w: w.var("stage") == 2)
        self.assertEqual((w.mine(1, "state"), hero(w, d).kind), (HUMAN, d["units"]["hero"]))

    def test_alone_and_rotten_loses(self):
        d = short()
        w = until(simulate.world(d), d, lambda w: w.var("phase") == FIGHT)
        w.die(hero(w, d))
        run(w, d, 40)
        self.assertNotEqual(w.var("phase"), LOST)                 # 좀비로 움직이는 동안은 끝나지 않는다
        w.die(hero(w, d))
        run(w, d, 12)
        self.assertEqual((w.var("phase"), w.var("why")), (LOST, 3))

    def test_leaving_players(self):
        d = short()
        w = until(simulate.world(d, (1, 2, 3)), d, lambda w: w.var("phase") == FIGHT)
        w.leave(1)
        simulate.play(w, d)
        self.assertEqual({p: w.ended[p] for p in w.people}, {"Player 2": "Victory", "Player 3": "Victory"})
        w = until(simulate.world(d, (1, 2)), d, lambda w: w.var("phase") == FIGHT)
        w.leave(1)
        w.die(hero(w, d, 2))
        run(w, d, 4)
        w.die(hero(w, d, 2))
        run(w, d, 12)
        self.assertEqual(w.var("phase"), LOST)                    # 나간 사람을 산 사람으로 세지 않는다

    def test_leaving_while_turned_or_down(self):
        """좀비인 채로, 쓰러진 채로 나간 사람의 칸은 그 값으로 굳는다. 남은 사람은 끝까지 이기고 질 수 있어야 한다."""
        d = short()
        for state in (RISEN, OUT):
            for win in (True, False):
                w = until(simulate.world(d, (1, 3, 5)), d, lambda w: w.var("phase") == FIGHT)
                w.die(hero(w, d))
                run(w, d, 4)
                if state == OUT:
                    w.die(hero(w, d))
                    run(w, d, 4)
                self.assertEqual(w.mine(1, "state"), state)
                w.leave(1)
                w.leave(5)
                if win:
                    simulate.play(w, d)
                    self.assertEqual(w.ended.get("Player 3"), "Victory")
                else:
                    for _ in range(2):
                        w.die(hero(w, d, 3))
                        run(w, d, 6)
                    run(w, d, rules.END_T + 10)
                    self.assertEqual((w.var("why"), w.ended.get("Player 3")), (3, "Defeat"))
                self.assertEqual((w.mine(1, "state"), w.ignored), (state, []))

    def test_values_live_where_the_game_keeps_them(self):
        """판 전체의 값은 컴퓨터 칸에, 사람의 값은 그 사람 스스로만 적는다. 다른 사람이나 P9~P12 칸에는 안 적는다."""
        for path, fork in ((A, False), (B, True)):
            d = form.expand(load(path, fork))
            for t in simulate.parse(rules.Rules(d, recipe.Say(d)).build()):
                for kind, a in t["do"]:
                    if kind in ("Set Deaths", "Create Unit", "Kill Unit", "Remove Unit", "Kill Unit At Location", "Remove Unit At Location"):
                        self.assertIn(a[0], (rules.ME, rules.PROPS, rules.ARMY, rules.HORDE))
        w = simulate.world(short(), (2,))
        for who in ("Player 1", "Player 9", "Player 12"):       # 시험 도구도 게임처럼 무시한다
            w.act(rules.HORDE, "Set Deaths", [who, "Protoss Pylon", "Set To", "5"])
            self.assertNotIn((who, "Protoss Pylon"), w.deaths)
        w.leave(2)
        w.act(rules.HORDE, "Set Deaths", ["Player 2", "Protoss Pylon", "Set To", "5"])
        self.assertEqual(len(w.ignored), 4)

    def test_hidden_places_are_pinged(self):
        """안 가 본 곳은 검다. 구역마다 갈 곳을, seek 에서는 남은 물건을 미니맵에 알린다."""
        d = short()
        w = until(simulate.world(d), d, lambda w: w.var("stage") == 2 and w.var("phase") == FIGHT)
        self.assertIn("s1 stop", [p for _t, _w, p in w.pings])
        self.assertIn("s2 stop", [p for _t, _w, p in w.pings])
        run(w, d, 5)
        finds = [f"s2 find{i}" for i in range(4)]
        self.assertEqual([p for _t, _w, p in w.pings if "find" in p], finds)
        me = hero(w, d)
        me.x, me.y = w.middle("s2 find0")
        run(w, d, rules.ticks(d["sections"][1]["loop"]) + 4)      # 찾은 것은 다시 알리지 않는다
        self.assertEqual([p for _t, _w, p in w.pings if "find" in p], finds + finds[1:])

    def test_lost_unit_is_not_a_dead_end(self):
        """만들 자리가 막혀 유닛이 안 나온 사람도 다음 구역에서 돌아온다."""
        d = short()
        w = until(simulate.world(d, (1, 2)), d, lambda w: w.var("phase") == FIGHT)
        w.units.remove(hero(w, d))
        run(w, d, 40)
        self.assertEqual(w.mine(1, "state"), OUT)
        until(w, d, lambda w: w.var("stage") == 2)
        self.assertIsNotNone(hero(w, d))

    def test_vehicle(self):
        d = short(keep=("market", "tram", "square"))
        w = until(simulate.world(d, (1, 2)), d, lambda w: w.var("stage") == 2)
        car = w.find(rules.PROPS, d["units"]["vehicle"])[0]
        me = hero(w, d)
        me.x, me.y = car.x + .5, car.y
        run(w, d, 3)
        self.assertEqual([u.kind for u in w.find("Player 1", "Men")], [d["units"]["vehicle"]])
        w.units += [simulate.Unit(rules.HORDE, d["foes"][f], car.x, car.y) for f in ("walker", "brute")]
        run(w, d, 12)
        self.assertEqual([u.kind for u in w.find(rules.HORDE, "Men") if math.dist((u.x, u.y), (car.x, car.y)) < 1], [d["foes"]["brute"]])   # 작은 것만 밟힌다
        w.die(hero(w, d))
        run(w, d, 3)
        self.assertEqual((w.mine(1, "state"), hero(w, d).kind), (HUMAN, d["units"]["hero"]))

    def test_barrel_kit_people(self):
        d = short()
        w = until(simulate.world(d, (1, 2)), d, lambda w: w.var("phase") == MOVE)
        x, y = w.middle("s1 barrel0")
        w.units += [simulate.Unit(rules.HORDE, d["foes"][f], x, y) for f in ("walker", "brute")] + [simulate.Unit(rules.ARMY, d["units"]["soldier"], x, y)]
        mates = len(w.find(rules.ARMY, d["units"]["soldier"]))
        w.die(next(u for u in w.find(rules.PROPS, d["units"]["barrel"]) if w.inside(u, "s1 barrel0")))
        run(w, d, 3)
        self.assertEqual((w.find(rules.HORDE, "Men", "s1 barrel0"), len(w.find(rules.ARMY, d["units"]["soldier"]))), ([], mates))
        for p in (1, 2):                      # 구급상자는 사람마다 한 번
            me = hero(w, d, p)
            me.x, me.y = w.middle("s1 kit0")
            for hp, want in ((20, 100), (20, 20)):
                me.hp = hp
                run(w, d, 3)
                self.assertEqual(me.hp, want)
        me = hero(w, d)
        me.x, me.y = w.middle("s1 people0")
        run(w, d, 3)
        self.assertEqual(len(w.find(rules.ARMY, d["units"]["soldier"])), mates + d["sections"][0]["people"][0][2])

    def test_skills_come_with_kills(self):
        d = short()
        w = until(simulate.world(d), d, lambda w: w.var("phase") == MOVE)
        for k, s in enumerate(d["skills"]):
            self.assertEqual(w.mine(1, f"skill{k}"), 0)
            w.killed["Player 1", "Men"] = s["kills"]
            run(w, d, 3)
            self.assertGreater(w.mine(1, f"skill{k}"), 0)
        on = 0
        for _ in range(rules.ticks(d["skills"][1]["every"] + d["skills"][1]["power"]) + 8):
            w.step()
            on += hero(w, d).safe
        self.assertAlmostEqual(on, rules.ticks(d["skills"][1]["power"]), delta=2)

    def test_muster_fills_only_what_is_missing(self):
        d = short()
        want = d["sections"][0]["muster"][0] + d["sections"][0]["muster"][1] * 2
        for lose in (6, 0):
            w = until(simulate.world(d, (1, 2)), d, lambda w: w.var("phase") == DONE)
            for u in w.find(rules.ARMY, d["units"]["soldier"])[:lose]:
                w.die(u)
            before = len(w.find(rules.ARMY, d["units"]["soldier"]))
            until(w, d, lambda w: w.var("stage") == 2)
            self.assertEqual(len(w.find(rules.ARMY, d["units"]["soldier"])), max(want, before))

    def test_fork(self):
        d = short(B, ("motor", "lab"), fork=True)
        for walk, way in (("a", 1), ("b", 2), (None, 2)):
            w = until(simulate.world(d), d, lambda w: w.var("stage") == 2)

            def go(w, d):
                me = hero(w, d)
                if me and walk:
                    me.goal = w.middle(f"fork {walk}")
            until(w, d, lambda w: w.var("way"), go)
            self.assertEqual(w.var("way"), way)
            until(w, d, lambda w: w.var("past"), still)
            until(w, d, lambda w: w.var("phase") == FIGHT, still)

    def test_fork_leaves_the_rest_alone(self):
        off = load(B)
        plain = rules.Rules(off, recipe.Say(off)).build()
        self.assertNotIn("fork", plain)
        self.assertNotIn(rules.MARKS["fork"], cast.seen(off))
        self.assertEqual(plain, rules.Rules(form.expand(load(B)), recipe.Say(off)).build())


class Level(unittest.TestCase):
    """난이도 모의가 쉬운 것과 못 깨는 것을 모두 거르는지."""

    def judge(self, change, path=A, games=16):
        d = load(path)
        change(d)
        stats = recipe.unit_stats()
        return " ".join(balance.judge(d, balance.measure(d, stats, None, games, styles=("제대로", "대충", "숨기만", "구경만"))))

    def test_boss_the_army_cannot_hurt(self):
        d = load(B)
        d["foes"]["chief"], d["foes"]["mutant"] = "Protoss Archon", "Zerg Ultralisk"
        d["units"]["hero"] = "Terran Firebat"
        d["foes"]["bomber"] = "Protoss Dragoon"      # 나는 적이 있으면 그것부터 걸린다
        for was, now in (("Infested Duran", "Zerg Ultralisk"), ("Terran Marine", "Terran Firebat"), ("Zerg Guardian", "Protoss Dragoon")):
            for part in ("stats", "names"):
                d[part][now] = d[part].pop(was)
        found = " ".join(quality.design(form.expand(d), recipe.unit_stats()))
        self.assertIn("만 들어갑니다", found)

    def test_too_easy(self):
        def easy(d):
            for s in d["sections"]:
                s["waves"] = [[t, f, [max(1, b // 3), 1], n] for t, f, (b, _p), n in s["waves"]]
        found = self.judge(easy)
        self.assertRegex(found, "거의 늘 이깁니다|만 해도|서기만 해도")

    def test_impossible(self):
        def hard(d):
            for f in d["foes"].values():
                d["stats"][f]["damage"] *= 3
        self.assertIn("만 이깁니다", self.judge(hard))

    def test_army_must_not_win_alone(self):
        def strong(d):
            d["stats"][d["units"]["soldier"]].update(hp=4000, damage=200)
            d["stats"][d["units"]["commander"]].update(hp=60000, damage=400)
        self.assertRegex(self.judge(strong), "아무것도 안 해도|숨기만 해도|서기만 해도")

    def test_boss_does_not_melt(self):
        for path in (A, B):
            d = load(path)
            table = balance.measure(d, recipe.unit_stats(), None, 12, styles=("제대로",))
            i = next(k for k, s in enumerate(d["sections"]) if s["kind"] == "boss")
            for n in balance.crowds(d):
                took = [r["took"][i] for r in table["제대로", n] if len(r["took"]) > i + 1 or r["win"]]
                self.assertGreater(sum(took) / len(took), 40, (path, n))


class Map(unittest.TestCase):
    """땅을 그리고 저장한 맵을 다시 읽는다."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def make(self, d, name, build=True):
        form.expand(d)
        path, where = os.path.join(self.tmp.name, name + ".scx"), recipe.locations(d)
        cli, ruins, _far, faults = recipe.ground(path, d, where)
        if build and not faults:
            recipe.build(cli, d, recipe.unit_stats(), where, ruins)
        return path, faults

    def test_examples_build(self):
        for path, fork, name in ((A, False, "a"), (B, True, "b")):
            made, faults = self.make(load(path, fork), name)
            self.assertEqual(faults, [])
            for tool in ("check_map.py", "check_buttons.py"):
                r = subprocess.run([sys.executable, os.path.join(SCRIPTS, tool), made], capture_output=True, text=True, stdin=subprocess.DEVNULL)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_other_cast(self):
        d = load(A)
        old = d["units"]["vehicle"], d["foes"]["brute"]
        d["units"]["vehicle"], d["foes"]["brute"] = "Terran Goliath", "Protoss Archon"
        for was, now in zip(old, ("Terran Goliath", "Protoss Archon")):
            for part in ("stats", "names"):
                d[part][now] = d[part].pop(was)
        self.assertEqual(cast.judge(d, recipe.unit_stats()), [])
        made, faults = self.make(d, "cast")
        self.assertEqual(faults, [])
        text = recipe.scmap.Cli(made).trigger_text()
        self.assertTrue("Terran Goliath" in text and not any(u in text for u in old))

    def test_cut_road(self):
        d = load(A)
        d["land"]["streets"] = [s for s in d["land"]["streets"] if s != ["r", 4.5, 70, 18, 86, 14, 108, 16]]
        faults = self.make(d, "cut", False)[1]
        self.assertTrue(any("sections[depot].stop" in f and "걸어서 갈 수 없습니다" in f for f in faults), faults)

    def test_way_around_the_gate(self):
        d = load(A)
        d["land"]["streets"].append(["r", 4, 64, 86, 74, 96])     # 부두 뒷골목이 시장과 이어진다
        faults = self.make(d, "around", False)[1]
        self.assertTrue(any("gate: 바리케이드를 돌아가는 길" in f for f in faults), faults)

    def test_things_behind_the_gate(self):
        d = load(B)
        next(s for s in d["sections"] if s["id"] == "hangar")["nests"]["e"] = [150, 67]
        faults = self.make(d, "behind", False)[1]
        self.assertTrue(any("바리케이드 너머" in f for f in faults), faults)

    def test_no_jump_over_a_corner(self):
        grid = [[1, 0], [0, 1]]               # 모서리만 닿은 두 칸은 이어지지 않는다
        self.assertNotIn((1, 1), recipe.land.spread(grid, (0, 0)))
        mini = [[int((x < 8) == (y < 8)) for x in range(16)] for y in range(16)]
        self.assertIsNone(recipe.land.leak(mini, 4, 4, [], (0, 0), (3, 3)))
        self.assertIsNotNone(recipe.land.leak([[1] * 16 for _ in range(16)], 4, 4, [], (0, 0), (3, 3)))

    def test_spot_in_the_wall(self):
        d = load(B)
        d["sections"][0]["nests"]["n"] = [60, 60]
        faults = self.make(d, "wall", False)[1]
        self.assertTrue(any("nests[n]" in f for f in faults), faults)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0], *sys.argv[1:]])
