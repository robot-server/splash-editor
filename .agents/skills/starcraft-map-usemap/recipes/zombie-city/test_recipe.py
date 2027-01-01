#!/usr/bin/env python3
"""배운 맵 없이 도는 검사. SC_INSTALL 과 SPLASH_CLI 가 있어야 한다.

    python3 test_recipe.py                      모두
    python3 test_recipe.py Design Words         몇 초
    python3 test_recipe.py Flow Asks            트리거를 돌려 본다. 1분 안쪽
    python3 test_recipe.py Level                난이도 모의. 1분 안쪽
    python3 test_recipe.py Map                  맵을 만든다. 2분쯤. 묶음은 서로 기대지 않으니 나눠 돌려도 된다
"""
import copy
import math
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
SCRIPTS = os.path.join(HERE, "..", "..", "scripts")
sys.path[:0] = [HERE, SCRIPTS]
import balance  # noqa: E402
import cast  # noqa: E402
import form  # noqa: E402
import land  # noqa: E402
import quality  # noqa: E402
import recipe  # noqa: E402
import rules  # noqa: E402
import scmap  # noqa: E402
import simulate  # noqa: E402
from rules import DONE, FIGHT, HUMAN, LOST, MOVE, OUT, RISEN, WON  # noqa: E402

A, B, LAB, RIVER, FORK = (os.path.join(HERE, "examples", n) for n in ("frozen-port.json", "dust-airfield.json", "deep-lab.json", "river-convoy.json", "options-fork.json"))
ALL = (A, B, LAB, RIVER)


def load(path, fork=False):
    d = form.load(path)
    if fork:
        d.update(form.load(FORK))
    return d


def short(path=A, keep=("market", "clinic", "square"), change=None, fork=False):
    """구역을 몇 개만 남긴 설계. 흐름을 볼 때 쓴다."""
    d = load(path, fork)
    d["sections"] = [s for s in d["sections"] if s["id"] in keep]
    d["skills"] = [s for s in d["skills"] if s["by"].get("section", s["by"].get("offer", keep[0])) in keep]
    if change:
        change(d)
    return form.expand(d)


def until(w, d, test, move=simulate.scout, limit=9000):
    for _ in range(limit):
        if test(w):
            return w
        move(w, d)
        w.step()
    raise AssertionError(f"안 일어났습니다. 구역 {w.var('stage')} 단계 {w.var('phase')} 바퀴 {w.var('beat')} 까닭 {w.var('why')}")


def at(stage, phase):
    return lambda w: (w.var("stage"), w.var("phase")) == (stage, phase)


def still(w, d):
    pass


def run(w, d, n, move=still):
    for _ in range(n):
        move(w, d)
        w.step()


def hero(w, d, p=1):
    who = f"Player {p}"
    return simulate.ours(w, d, who) or next((u for u in w.units if u.owner == who and u.kind == d["units"].get("risen")), None)


def go(w, d, p, spot):
    me = hero(w, d, p)
    me.goal, (me.x, me.y) = None, w.middle(spot)


def faults(d):
    bad = form.check(d)
    if bad:
        return bad
    form.expand(d)
    bad = cast.judge(d, recipe.unit_stats())
    bad += quality.design(d, recipe.unit_stats(), not bad)
    return bad or quality.words(d)


class Design(unittest.TestCase):
    """설계만 보고 거르는 것."""

    def refuse(self, change, say, path=A):
        d = load(path)
        change(d)
        found = faults(d)
        self.assertTrue(any(say in f for f in found), (say, found[:6]))

    def test_examples_pass(self):
        for path in ALL:
            self.assertEqual(faults(load(path)), [], path)
        self.assertEqual(faults(load(B, fork=True)), [])

    def test_form(self):
        self.refuse(lambda d: d.update(speed=3), "speed: 모르는 칸")
        self.refuse(lambda d: d.pop("level"), "level: 빠졌습니다")
        self.refuse(lambda d: d["sections"][0].update(stop="여기"), "sections[market].stop")
        self.refuse(lambda d: d["sections"][0].update(kind="dance"), "march seek hold")
        self.refuse(lambda d: d["text"].pop("won"), "text.won: 빠졌습니다")
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            f.write('{"title": "가", "title": "나"}')
        with self.assertRaises(ValueError):
            form.load(f.name)
        os.unlink(f.name)

    def test_only_what_is_used_is_asked_for(self):
        d = load(LAB)                         # 부대도 차도 연료통도 없는 맵에는 그 글과 역할이 없어도 된다
        self.assertFalse({"soldier", "commander", "vehicle", "barrel"} & set(d["units"]))
        self.assertFalse({"board_on", "lost_commander", "turned", "rescued"} & set(d["text"]))
        self.refuse(lambda d: d["units"].update(barrel=cast.TANKS[0]), "쓰이지 않습니다", LAB)

    def test_cast(self):
        self.refuse(lambda d: d["heroes"].append({"unit": "Zeratul (Dark Templar)"}), "stats.Zeratul")
        self.refuse(lambda d: d["units"].update(soldier=d["heroes"][0]["unit"]), "에서도 씁니다")
        self.refuse(lambda d: d["foes"].update(crow="Zerg Scourge"), "땅을 못 때립니다")
        self.refuse(lambda d: d["stats"].pop("Zerg Hydralisk"), "stats.Zerg Hydralisk: 빠졌습니다")
        self.refuse(lambda d: d["sections"][1].pop("finds"), "sections[clinic].finds")
        self.refuse(lambda d: d["sections"][0]["waves"].append([5, "walker", 3, "어디"]), "nests 에 없습니다")
        for unit in ("Terran Goliath", "Terran Wraith", "Protoss Dragoon"):      # 표에 없어도 조건이 맞으면 적이 된다
            self.assertEqual(cast.why_not(recipe.unit_stats(), "foes", unit), "")

    def test_any_unit_unless_it_cannot_work(self):
        """유닛은 이름으로 막지 않는다. 게임이 못 만들거나 그 일을 못 하는 것만 막는다."""
        stats = recipe.unit_stats()
        for role, names in {"hero": ("Terran Wraith", "Zeratul (Dark Templar)", "Protoss Reaver", "Protoss High Templar", "Zerg Lurker"), "foes": ("Infested Terran", "Zerg Broodling", "Zerg Lurker", "Protoss Carrier"),
                            "chooser": ("Zerg Drone", "Protoss Probe", "Terran Wraith"), "wall": ("Protoss Pylon", "Zerg Sunken Colony", "Terran Bunker", "Zerg Hatchery"), "find": ("Terran Ghost", "Terran Bunker", "Data Disc"),
                            "barrel": ("Terran Refinery", cast.TANKS[0]), "army": ("Ursadon (Ice World Critter)", "Terran Battlecruiser"), "risen": ("Protoss Dark Templar", "Zerg Hydralisk"), "target": ("Protoss Pylon",)}.items():
            self.assertEqual([(n, cast.why_not(stats, role, n)) for n in names if cast.why_not(stats, role, n)], [], role)
        for role, name, why in (("foes", "Goliath Turret", "튕기거나"), ("foes", "Arcturus Mengsk (Battlecruiser)", "만들 수 없습니다"), ("foes", "Terran Medic", "땅을 못"), ("hero", "Infested Terran", "한 번 때리면"),
                                ("hero", "Terran SCV ", "없는 유닛"), ("hero", "Terran Siege Tank (Siege Mode)", "안 움직"), ("chooser", "Ursadon (Ice World Critter)", "돌아다녀"), ("wall", "Terran Marine", "건물이어야"),
                                ("target", "Terran Marine", "건물이어야"), ("hero", "Terran Dropship", "마법도 없")):
            self.assertIn(why, cast.why_not(stats, role, name), (role, name))
        self.refuse(lambda d: (swap(d, "Zerg Hydralisk", "Terran Siege Tank (Siege Mode)")), "안 움직여 떼로")
        self.refuse(lambda d: d["pick"].update(unit="Terran Ghost"), "에서도 씁니다", LAB)

    def test_strange_units_are_looked_after(self):
        for path, change, parts in ((LAB, strange_lab, ("숨어 있는 유닛", "크립", "마법으로", "칸을 옮겼습니다")), (A, strange_port, ("탄은 맵이", "칸을 옮겼습니다"))):
            d = load(path)
            change(d)
            self.assertEqual(faults(d), [])
            for part in parts:
                self.assertIn(part, " ".join(d["notes"]))
        for path in ALL:                      # 예시에는 챙길 것도 못 재는 것도 없다
            self.assertEqual(cast.remarks(form.expand(load(path)), recipe.unit_stats()), [])

    def test_only_foes_follow_the_headcount(self):
        """사람 수에 따라 바뀌는 것은 적의 수뿐이다. 받는 것, 찾을 수, 보스의 체력은 못 바꾼다."""
        self.refuse(lambda d: d["sections"][0].update(muster=[8, 20]), "muster: 정수")
        self.refuse(lambda d: d["sections"][1].update(need=[2, 4]), "need: 정수")
        self.refuse(lambda d: d["sections"][-1]["bosses"][0].update(alone=40), "alone: 모르는 칸")
        self.refuse(lambda d: d["bend"].update(headcount="혼자 하면 더 주게") if "bend" in d else d.update(bend={"headcount": "혼자 하면 더 주게"}), "bend.headcount: 모르는 칸")
        self.refuse(lambda d: d["sections"][0]["waves"].append([5, "walker", [9, 2], "w"]), "waves")
        self.refuse(lambda d: d["headcount"].update(grow=[1, 2, 3]), "사람 자리 수(6)만큼")
        self.refuse(lambda d: d["headcount"].update(grow=[1, 2, 3, 30, 60, 90]), "20까지")
        self.refuse(lambda d: d["sections"][-1]["bosses"][0].update({"from": 2}), "혼자여도 나오는 보스")
        d = load(A)
        del d["headcount"]
        form.expand(d)
        self.assertTrue(d["headcount"]["on"] and any("인원 보정이 켜져" in n for n in d["notes"]))
        self.assertEqual([rules.count(d, form.pair(d, 10), k) for k in (1, 3, 6)], [10, 16, 25])

    def test_every_seat_is_used(self):
        """부대가 있으면 여섯, 없으면 일곱이 기본이다. 줄이려면 까닭이 있어야 한다."""
        self.assertEqual([form.expand(load(p))["players"] for p in ALL], [6, 6, 7, 6])
        self.refuse(lambda d: d.update(players=4), "bend.players")
        self.refuse(lambda d: d.update(players=7), "1~6 입니다")
        self.refuse(lambda d: d.update(players=8), "1~7 입니다", LAB)
        d = load(A)
        d.update(players=2, bend={"players": "둘이서만 할 거야"}, headcount={"grow": .8})
        self.assertEqual(faults(d), [])
        for path in ALL:
            d = form.expand(load(path))
            owners = {u[3] for u in recipe.fixed_units(d)}
            self.assertFalse(owners & set(range(1, d["players"] + 1)), path)
            self.assertLessEqual(owners, {7, 8, 12} if rules.helper(d) else {8, 12}, path)

    def test_unplayable(self):
        self.refuse(lambda d: d["stats"][d["units"]["barrel"]].update(hp=80), "160발")
        self.refuse(lambda d: d["skills"][1].update(power=9, every=10), "무적이 전체의")
        self.refuse(lambda d: d["sections"][0].update(loop=60), "다 잡을 수 없습니다")
        self.refuse(lambda d: (d["lose"].update(below=["Terran Marine", 30]), d["text"].update(lost_below="부대를 잃었습니다")), "시작하자마자 집니다")
        self.refuse(lambda d: d["foes"].update(extra="Zerg Guardian"), "안 나옵니다")
        self.refuse(lambda d: d["heroes"].pop(4), "heroes 에 적은 유닛", LAB)
        self.refuse(lambda d: d["skills"].pop(0), "둘 이상 두세요", LAB)
        self.refuse(lambda d: d["pick"]["pads"].pop(), "비콘이 3개", LAB)

    def test_barrel_takes_half_a_point(self):
        d = load(A)
        for who in (d["heroes"][0]["unit"], d["units"]["vehicle"]):      # 가스통은 무엇으로 때려도 0.5 만 깎인다
            self.assertEqual(cast.hit(d, recipe.unit_stats(), who, d["units"]["barrel"]), .5)

    def test_words(self):
        self.refuse(lambda d: d["text"].update(won="\x05끝"), "색 코드")
        self.refuse(lambda d: d["text"].update(won="좀비을(를) 잡았습니다"), "을(를)")
        self.refuse(lambda d: d["text"].update(won="{nobody} 끝"), "모르는 자리표")
        self.refuse(lambda d: d["names"].update({"Zerg Zergling": "언 좀비"}), "이름이 같습니다")
        self.refuse(lambda d: d["text"].update(turned="죽었습니다"), "text.turned")
        self.refuse(lambda d: d["text"]["briefing"].append("\x03가자\x02"), "브리핑")

    def test_taste_is_only_told(self):
        """취향은 거절하지 않고 알려 준다."""
        def plain(d):
            strip = lambda t: re.sub("[\x02-\x07]", "", t)
            d["text"]["objectives"] = strip(d["text"]["objectives"])
            d["sections"][3]["text"]["begin"] = "30초 동안 버티세요"
            for s in d["sections"][1:4]:
                s["kind"] = "march"
                for k in ("finds", "need", "loop", "seconds", "guard"):
                    s.pop(k, None)
            d["units"].pop("find"), d["names"].pop("Data Disc"), d["names"].pop("Terran Beacon"), d["stats"].pop("Terran Comsat Station"), d["names"].pop("Terran Comsat Station")
            for s in d["sections"]:
                if s["kind"] == "seek":
                    s["kind"] = "march"
                    for k in ("finds", "need", "loop"):
                        s.pop(k)
            d["sections"][3]["text"].update(goal="광장", done="끝")
            d["sections"][1]["text"].update(goal="병원", begin="온다", done="끝")
            d["sections"][5]["text"].update(goal="창고", begin="온다", done="끝")
        d = load(A)
        plain(d)
        self.assertEqual(faults(d), [])
        told = " ".join(d["notes"])
        for part in ("objectives: 색이 없습니다", "'30초'", "세 번 잇달아", "sounds 를 안 적어", "발에 잡고"):
            self.assertIn(part, told)

    def test_likeness(self):
        a, b = form.expand(load(A)), load(B)
        self.assertEqual(quality.likeness(a, b, "b"), [])
        w, h = a["map"]["size"]
        twin = load(A)
        for s in twin["sections"]:            # 좌우로 뒤집고 숫자와 글만 바꾼 것
            s["stop"] = [w - s["stop"][0], s["stop"][1]]
        twin["camp"]["army"] = [w - a["camp"]["army"][0], a["camp"]["army"][1]]
        found = " ".join(quality.likeness(form.expand(twin), load(A), "a"))
        for part in ("나아가는 길", "차례가 똑같습니다", "떼의 때와 수", "똑같은 글", "능력치", "bend.similar"):
            self.assertIn(part, found)


class Words(unittest.TestCase):
    """글이 코드에 박혀 있지 않은지."""

    def test_no_text_in_code(self):
        def mark(v):
            if isinstance(v, str):
                return re.sub(r"(\{[^{}]*\})|([가-힣])", lambda m: m[1] or m[2] + "§", v)
            if isinstance(v, list):
                return [mark(x) for x in v]
            return {k: mark(x) for k, x in v.items()}
        for path in ALL:
            d = load(path, path == B)
            for key in ("title", "description", "text", "names", "offers"):
                if key in d:
                    d[key] = mark(d[key])
            for row in d["skills"] + d["sections"]:
                row["text"] = mark(row["text"])
            for f in d.get("options", {}).get("forks", []):
                f["ask"] = mark(f["ask"])
                for way in f["ways"].values():
                    way["name"], way["text"] = mark(way["name"]), mark(way["text"])
            say = recipe.Say(form.expand(d))
            whole = rules.Rules(d, say).build() + recipe.briefing(d, say)
            # {boss|이} 처럼 붙인 조사는 코드가 고른다
            self.assertEqual({m for m in re.findall(r"[가-힣](?!§)", whole)} - set("은는이가을를과와으로"), set(), path)

    def test_josa(self):
        self.assertEqual([recipe.josa(w, "을") for w in ("소대장", "무전기")], ["을", "를"])
        self.assertEqual([recipe.josa(w, "으로") for w in ("통", "길", "차")], ["으로", "로", "로"])
        self.assertEqual(recipe.Say(form.expand(load(A))).fill("\x04{commander|을}\x02 {guard|을}", {"commander": "소대장", "guard": "무전기"}, ""), "\x04소대장\x02을 무전기를")

    def test_docs(self):
        with open(os.path.join(HERE, "NOTES.md"), encoding="utf-8") as f:
            notes = f.read()
        for table in (form.TOP, form.SKILL, form.SECTION, form.FORK, form.TEXTS, form.BENDS, cast.KINDS):
            for key in table:
                self.assertIn(f"`{key}`", notes)


class Flow(unittest.TestCase):
    """만들어진 트리거를 그대로 돌린다."""

    def test_wins_from_any_seat(self):
        d = short()
        for people in ((1,), (3,), (2, 4), (1, 2, 3, 4, 5)):      # 자리는 앞에서부터 차지 않는다
            w = simulate.play(simulate.world(d, people), d)
            self.assertEqual((w.ignored, w.ended), ([], {f"Player {p}": "Victory" for p in people}))
            seen = [(s, p) for _t, s, p in w.trail if s]
            self.assertEqual(seen, [(s, p) for s in (1, 2, 3) for p in (MOVE, FIGHT, DONE)] + [(3, WON)])
            for p in people:                  # 한 사람에게 한꺼번에 글이 쏟아지지 않는다
                times = [t for t, who, _x in w.said if who == f"Player {p}"]
                self.assertLess(max(sum(1 for u in times if t <= u < t + 24) for t in times), 5)

    def test_every_example_to_the_end(self):
        for path in (LAB, RIVER):
            d = form.expand(load(path))
            self.assertEqual(simulate.dead_end(d), [])
            w = simulate.play(simulate.world(d, (1, 3)), d)
            self.assertEqual((w.ignored, set(w.ended.values())), ([], {"Victory"}), path)

    def foes_made(self, d, people, change=None):
        """첫 구역에서 나온 적의 수."""
        w = simulate.world(d, people)
        if change:
            until(w, d, at(1, MOVE))
            change(w)
        until(w, d, at(1, FIGHT))
        run(w, d, rules.last_wave(d["sections"][0]) + 4)
        return sum(n for (who, _k), n in w.made.items() if who == rules.HORDE)

    def test_more_people_more_foes(self):
        d = short(keep=("market",), change=lambda d: d["sections"][0].pop("sleepers"))
        want = [sum(rules.count(d, w[2], k) for w in d["sections"][0]["waves"]) for k in range(1, 7)]
        self.assertEqual(want, sorted(set(want)))
        self.assertEqual([self.foes_made(d, tuple(range(1, k + 1))) for k in (1, 3, 6)], [want[0], want[2], want[5]])
        self.assertEqual(self.foes_made(d, (2, 4, 6)), want[2])       # 어느 자리에 앉아도 같다
        self.assertEqual(self.foes_made(d, (1, 2, 3), lambda w: w.leave(1)), want[1])      # 나가면 그만큼 준다
        self.assertEqual(self.foes_made(d, (1, 2, 3), lambda w: (w.die(hero(w, d)), run(w, d, 4))), want[2])      # 좀비가 된 사람도 센다
        just = short(keep=("market",), change=lambda d: (one_life(d), d["death"].update(out="watch"), d["sections"][0].pop("sleepers")))
        self.assertEqual(self.foes_made(just, (1, 2, 3), lambda w: (w.die(hero(w, just)), run(w, just, 60))), want[2])   # 구경하는 사람도 센다
        off = short(keep=("market",), change=lambda d: (d["headcount"].update(on=False), d["sections"][0].pop("sleepers")))
        self.assertEqual([self.foes_made(off, p) for p in ((1,), (1, 2, 3, 4, 5, 6))], [want[5], want[5]])

    def test_leaving_halfway_thins_the_next_wave(self):
        d = short(keep=("market",), change=lambda d: d["sections"][0].pop("sleepers"))
        waves = sorted(d["sections"][0]["waves"])
        w = until(simulate.world(d, (1, 2, 3)), d, at(1, FIGHT))
        run(w, d, rules.ticks(waves[0][0]) + 4)
        w.leave(3)
        run(w, d, rules.last_wave(d["sections"][0]) + 4)
        self.assertEqual(sum(n for (who, _k), n in w.made.items() if who == rules.HORDE),
                         rules.count(d, waves[0][2], 3) + sum(rules.count(d, x[2], 2) for x in waves[1:]))

    def test_second_boss_needs_people(self):
        """보스의 체력은 늘 같다. 셋이 안 되면 둘째 보스가 안 나오고, 안 나온 보스 때문에 막히지 않는다."""
        d = short(LAB, ("control",))
        chief, robot = d["foes"]["chief"], d["foes"]["robot"]
        for people, n in (((1,), 0), ((4, 7), 0), ((1, 2, 3), 1)):
            w = until(simulate.world(d, people), d, at(1, FIGHT))
            self.assertEqual((w.made.get((rules.HORDE, chief), 0), w.made[rules.HORDE, robot]), (n, 1))
            simulate.play(w, d)
            self.assertEqual(set(w.ended.values()), {"Victory"})
        off = short(LAB, ("control",), lambda d: d["headcount"].update(on=False))
        self.assertEqual(until(simulate.world(off), off, at(1, FIGHT)).made.get((rules.HORDE, chief)), 1)

    def test_commander_death_loses(self):
        d = short()
        w = until(simulate.world(d, (1, 2)), d, at(1, FIGHT))
        w.die(w.find(rules.ARMY, d["units"]["commander"])[0])
        run(w, d, rules.END_T + 10)
        self.assertEqual(set(w.ended.values()), {"Defeat"})
        self.assertIn(rules.esc(recipe.Say(d)("lost_commander")), [t for _t, _w, t in w.said])

    def test_strange_units_to_the_end(self):
        for path, change in ((LAB, strange_lab), (A, strange_port)):
            d = load(path)
            change(d)
            form.expand(d)
            self.assertEqual(simulate.dead_end(d), [])
            text = rules.Rules(d, recipe.Say(d)).build()
            self.assertEqual("Modify Unit Hanger Count" in text, path == A)
            self.assertEqual('Run AI Script("+Vi7")' in text, path == LAB)
            self.assertNotIn(f'Deaths("Player 8", "{"Protoss Pylon" if path == A else "Protoss Nexus"}"', text)      # 부수는 건물로는 셈하지 않는다
            w = until(simulate.world(d), d, at(2, MOVE))
            wall = d["units"]["wall"]
            left = [u for u in w.units if u.kind == wall and w.inside(u, "s1 gate" if "s1 gate" in w.boxes else "s2 gate")]
            run(w, d, 4)
            self.assertEqual(bool(left), "s1 gate" not in w.boxes)

    def test_army_too_small_loses(self):
        d = short(RIVER, ("road", "bridge"))
        w = until(simulate.world(d, (1, 2)), d, at(1, FIGHT))
        unit, n = d["lose"]["below"]
        for u in w.find(rules.ARMY, unit)[n:]:
            w.die(u)
        run(w, d, 4)
        self.assertNotEqual(w.var("phase"), LOST)
        w.die(w.find(rules.ARMY, unit)[0])
        run(w, d, 4)
        self.assertEqual((w.var("phase"), w.var("why")), (LOST, rules.BY_FEW))

    def test_guard_death_loses_only_while_holding(self):
        d = short()
        guard = next(s for s in d["sections"] if s["id"] == "square")["guard"]["unit"]
        w = simulate.world(d)
        run(w, d, 200)
        self.assertTrue(w.find(rules.ARMY, guard)[0].safe)       # 싸움이 시작되기 전에는 안 부서진다
        until(w, d, at(3, FIGHT))
        run(w, d, 5)
        w.die(w.find(rules.ARMY, guard)[0])
        run(w, d, 4)
        self.assertEqual((w.var("phase"), w.var("why")), (LOST, rules.BY_GUARD))

    def die(self, w, d, p=1, n=4):
        w.die(hero(w, d, p))
        run(w, d, n)

    def bite(self, w, d, n, p=1):
        for _ in range(n):
            w.die(w.find(rules.ARMY, d["units"]["soldier"])[0], f"Player {p}")
        run(w, d, 5)

    def test_dead_player_turns_and_comes_back_by_biting(self):
        """배운 맵 그대로: 다섯을 물면 한 번 돌아온다. 또 죽으면 좀비도 못 되고 그 사람만 진다."""
        d = short()
        self.assertEqual([d["death"][k] for k in ("bites", "returns", "seconds", "revive", "out")], [5, 1, 0, "chapter", "defeat"])
        w = until(simulate.world(d, (1, 2)), d, at(1, FIGHT))
        self.die(w, d)
        self.assertEqual((w.mine(1, "state"), hero(w, d).kind), (RISEN, d["units"]["risen"]))
        self.assertTrue(w.ally["Player 1", rules.HORDE] and w.ally[rules.HORDE, "Player 1"])
        self.assertFalse(w.ally["Player 1", rules.ARMY] or w.ally[rules.ARMY, "Player 1"])
        self.bite(w, d, 4)
        self.assertEqual(w.mine(1, "state"), RISEN)
        self.bite(w, d, 1)
        self.assertEqual((w.mine(1, "state"), hero(w, d).kind), (HUMAN, d["heroes"][0]["unit"]))
        self.assertFalse(w.ally["Player 1", rules.HORDE] or w.ally[rules.HORDE, "Player 1"])
        self.assertTrue(w.ally["Player 1", rules.ARMY] and w.ally[rules.ARMY, "Player 1"])
        self.die(w, d)
        self.assertEqual((w.mine(1, "state"), hero(w, d), w.ended), (OUT, None, {}))
        run(w, d, rules.GONE_T)
        self.assertEqual(w.ended, {"Player 1": "Defeat"})
        self.assertEqual(sum(recipe.Say(d)("ally_out", who=1).split("\x02")[1] in t for _t, p, t in w.said if p == "Player 2"), 1)
        simulate.play(w, d)
        self.assertEqual(w.ended["Player 2"], "Victory")

    def test_biting_a_person_counts(self):
        d = short()
        w = until(simulate.world(d, (1, 2)), d, at(1, FIGHT))
        self.die(w, d)
        w.die(hero(w, d, 2), "Player 1")
        self.bite(w, d, 3)
        self.assertEqual(w.mine(1, "state"), RISEN)
        self.bite(w, d, 1)
        self.assertEqual((w.mine(1, "state"), w.mine(2, "state")), (HUMAN, RISEN))

    def test_zombie_has_no_clock_and_dies_for_good(self):
        """좀비는 몇 분이고 버틴다. 구역이 끝나도 그대로다. 좀비로 죽으면 그 사람은 진다."""
        d = short(change=lambda d: [s.pop("revive", None) for s in d["sections"]])
        w = until(simulate.world(d, (1, 2)), d, at(1, FIGHT))
        self.die(w, d)
        until(w, d, at(3, MOVE))
        self.assertEqual((w.mine(1, "state"), hero(w, d).kind), (RISEN, d["units"]["risen"]))
        self.die(w, d, n=rules.GONE_T + 6)
        self.assertEqual(w.ended, {"Player 1": "Defeat"})

    def test_new_chapter_gives_a_new_soldier(self):
        """revive 를 켠 구역이 끝나면 아직 안 진 사람만 새 군인을 받는다. 좀비가 된 횟수는 남는다."""
        d = short(change=lambda d: [s.update(revive=s["id"] == "market") for s in d["sections"]])
        w = until(simulate.world(d, (1, 2, 3)), d, at(1, FIGHT))
        self.die(w, d)
        self.die(w, d, 2)
        self.die(w, d, 2)
        hero(w, d, 3).hp = 7
        until(w, d, at(2, MOVE))
        run(w, d, 3)
        self.assertEqual((w.mine(1, "state"), hero(w, d).kind, hero(w, d, 3).hp), (HUMAN, d["heroes"][0]["unit"], 100))
        self.assertEqual(w.ended, {"Player 2": "Defeat"})
        self.die(w, d)
        self.assertEqual(w.mine(1, "state"), OUT)

    def test_old_way_every_section(self):
        """고르는 방식: 좀비로 버티는 시간이 있고, 구역이 끝날 때마다 쓰러진 사람까지 다시 산다."""
        d = short(change=every_section)
        w = until(simulate.world(d, (1, 2)), d, at(1, FIGHT))
        self.die(w, d)
        run(w, d, rules.ticks(60) + 8)
        self.assertEqual((w.mine(1, "state"), hero(w, d), w.ended), (OUT, None, {}))
        until(w, d, at(2, MOVE))
        run(w, d, 3)
        self.assertEqual((w.mine(1, "state"), hero(w, d).kind), (HUMAN, d["heroes"][0]["unit"]))
        for _ in range(3):                    # 물어서 돌아오는 것은 세 번까지지만 그 뒤에도 좀비는 된다
            self.die(w, d)
            self.bite(w, d, 3)
            self.assertEqual(w.mine(1, "state"), HUMAN)
        self.die(w, d)
        self.bite(w, d, 3)
        self.assertEqual(w.mine(1, "state"), RISEN)

    def test_lives_and_timer(self):
        """wait 의 기본(cH4zVGBc 방식): 목숨 하나를 쓰고 정한 시간 뒤 부대 곁에서 나온다. 다 쓰면 구경하고, 목숨을 더 받으면 다시 나온다."""
        def lives(d):
            just_wait(d)
            d["death"] = {"as": "wait", "lives": 1}
            d["text"].update(waiting="\x06쓰러졌습니다.\x02 곧 다시 나옵니다.", life="\x07목숨 {n}개를 더 받았습니다.\x02")
            d["sections"][0]["life"] = 1
        d = short(change=lives)
        w = until(simulate.world(d, (1, 2)), d, at(1, FIGHT))
        self.die(w, d)
        self.assertIsNone(hero(w, d))
        run(w, d, rules.ticks(30) - 8)
        self.assertIsNone(hero(w, d))
        run(w, d, 12)
        self.assertEqual((w.mine(1, "state"), w.mine(1, "lives"), hero(w, d).kind), (HUMAN, 0, d["heroes"][0]["unit"]))
        self.die(w, d)
        run(w, d, rules.ticks(30) + 8)
        self.assertEqual((w.mine(1, "state"), hero(w, d), w.ended), (OUT, None, {}))
        until(w, d, at(2, FIGHT))
        run(w, d, rules.ticks(30))
        self.assertEqual(w.mine(1, "state"), HUMAN)

    def test_everyone_out_loses(self):
        d = short()
        w = until(simulate.world(d, (1, 2)), d, at(1, FIGHT))
        for _ in range(2):
            for p in (1, 2):
                self.die(w, d, p)
        run(w, d, rules.END_T + 10)
        self.assertEqual((w.var("why"), w.ended), (rules.BY_ALL, {"Player 1": "Defeat", "Player 2": "Defeat"}))

    def test_everyone_turned_is_not_the_end(self):
        """모두 좀비여도 판은 안 끝난다. 물면 돌아온다. 달리기 구역도 좀비만 남았다고 끝난 것으로 치지 않는다."""
        d = short(change=lambda d: (d["sections"][1].update(kind="run", seconds=60, late="die", finds=[]), [d["sections"][1].pop(k, None) for k in ("need", "gate", "trip")]))
        w = until(simulate.world(d, (1,)), d, at(2, MOVE))
        self.die(w, d)
        run(w, d, 60)
        self.assertEqual((w.var("stage"), w.var("phase")), (2, FIGHT))
        self.bite(w, d, 5)
        simulate.play(w, d)
        self.assertEqual(w.ended, {"Player 1": "Victory"})

    def test_ways_to_die(self):
        """wait 는 쓰러져 기다리고, never 는 다시 안 산다. 모두 쓰러지면 진다."""
        for revive, back in (("every", HUMAN), ("never", OUT)):
            d = short(LAB, ("power", "lab"), lambda d: d["death"].update(revive=revive))
            w = until(simulate.world(d, (1, 2)), d, at(1, FIGHT))
            w.die(hero(w, d))
            run(w, d, 6)
            self.assertEqual((w.mine(1, "state"), hero(w, d)), (OUT, None))
            until(w, d, at(2, MOVE))
            run(w, d, 4)
            self.assertEqual(w.mine(1, "state"), back)
        w.die(hero(w, d, 2))
        run(w, d, 12)
        self.assertEqual((w.var("phase"), w.var("why")), (LOST, rules.BY_ALL))

    def test_turncoat_plays_for_the_other_side(self):
        """stay: 죽은 사람은 끝까지 좀비 편이다. 다음 구역에서 떼와 함께 나오고, 사람이 이기면 지고, 지면 이긴다."""
        d = short(RIVER, ("road", "bridge"))
        for lose in (False, True):
            w = until(simulate.world(d, (1, 2)), d, at(1, FIGHT))
            w.die(hero(w, d))
            run(w, d, 4)
            self.assertEqual(hero(w, d).kind, d["units"]["risen"])
            w.die(hero(w, d))
            until(w, d, at(2, MOVE))
            run(w, d, 10)
            self.assertEqual((w.mine(1, "state"), hero(w, d).kind), (RISEN, d["units"]["risen"]))
            if lose:
                w.die(hero(w, d, 2))          # 산 사람이 하나도 없으면 진다. 돌아선 사람은 산 사람으로 안 센다
            simulate.play(w, d)
            self.assertEqual(w.ended, {"Player 1": "Victory" if lose else "Defeat", "Player 2": "Defeat" if lose else "Victory"} if not lose else {"Player 1": "Victory", "Player 2": "Victory"})

    def test_leaving_players(self):
        d = short()
        w = until(simulate.world(d, (1, 2, 3)), d, at(1, FIGHT))
        w.leave(1)
        simulate.play(w, d)
        self.assertEqual({p: w.ended[p] for p in w.people}, {"Player 2": "Victory", "Player 3": "Victory"})

    def test_leaving_while_turned_or_down(self):
        """좀비인 채로, 쓰러진 채로 나간 사람의 칸은 그 값으로 굳는다. 남은 사람은 끝까지 이기고 질 수 있어야 한다."""
        d = short()
        for state in (RISEN, OUT):
            for win in (True, False):
                w = until(simulate.world(d, (1, 3, 5)), d, at(1, FIGHT))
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
                    self.assertEqual((w.var("why"), w.ended.get("Player 3")), (rules.BY_ALL, "Defeat"))
                self.assertEqual((w.mine(1, "state"), w.ignored), (state, []))

    def test_values_live_where_the_game_keeps_them(self):
        """판 전체의 값은 컴퓨터 칸에, 사람의 값은 그 사람 스스로만 적는다. 다른 사람이나 P9~P12 칸에는 안 적는다."""
        for path in ALL:
            d = form.expand(load(path, path == B))
            for t in simulate.parse(rules.Rules(d, recipe.Say(d)).build()):
                for kind, a in t["do"]:
                    if kind in ("Set Deaths", "Create Unit", "Kill Unit", "Remove Unit", "Kill Unit At Location", "Remove Unit At Location"):
                        self.assertIn(a[0], (rules.ME, rules.ARMY, rules.HORDE))
        w = simulate.world(short(), (2,))
        for who in ("Player 1", "Player 9", "Player 12"):       # 시험 도구도 게임처럼 무시한다
            w.act(rules.HORDE, "Set Deaths", [who, "Zerg Hatchery", "Set To", "5"])
            self.assertNotIn((who, "Zerg Hatchery"), w.deaths)
        self.assertEqual(len(w.ignored), 3)

    def test_counters_do_not_collide(self):
        self.assertEqual(len(set(rules.VARS.values())), len(rules.VARS))
        self.assertEqual(len(set(rules.MINE.values())), len(rules.MINE))

    def test_seek_pings_what_is_left(self):
        d = short()
        w = until(simulate.world(d), d, at(2, FIGHT))
        self.assertIn("s2 stop", [p for _t, _w, p in w.pings])
        run(w, d, 5)
        finds = [f"s2 find{i}" for i in range(4)]
        self.assertEqual([p for _t, _w, p in w.pings if "find" in p], finds)
        go(w, d, 1, "s2 find0")
        run(w, d, rules.ticks(d["sections"][1]["loop"]) + 4)      # 찾은 것은 다시 알리지 않는다
        self.assertEqual([p for _t, _w, p in w.pings if "find" in p], finds + finds[1:])

    def test_lost_unit_is_not_a_dead_end(self):
        """만들 자리가 막혀 유닛이 안 나온 사람은 부대 곁에서 다시 나온다. 죽은 것으로 안 친다."""
        d = short()
        w = until(simulate.world(d, (1, 2)), d, at(1, FIGHT))
        w.units.remove(hero(w, d))
        run(w, d, 40)
        self.assertEqual((w.mine(1, "state"), hero(w, d).kind), (HUMAN, d["heroes"][0]["unit"]))
        w.die(hero(w, d))
        run(w, d, 4)
        w.units.remove(hero(w, d))
        run(w, d, 40)
        self.assertEqual((w.mine(1, "state"), hero(w, d).kind), (RISEN, d["units"]["risen"]))

    def test_vehicle(self):
        d = short(keep=("market", "tram", "square"))
        w = until(simulate.world(d, (1, 2)), d, at(2, MOVE))
        car = w.find(rules.NEUTRAL, d["units"]["vehicle"])[0]
        me = hero(w, d)
        me.x, me.y = car.x + .5, car.y
        run(w, d, 3)
        self.assertEqual([u.kind for u in w.find("Player 1", "Men")], [d["units"]["vehicle"]])
        w.units += [simulate.Unit(rules.HORDE, d["foes"][f], car.x, car.y) for f in ("walker", "brute")]
        run(w, d, 12)
        self.assertEqual([u.kind for u in w.find(rules.HORDE, "Men") if math.dist((u.x, u.y), (car.x, car.y)) < 1], [d["foes"]["brute"]])   # 작은 것만 밟힌다
        w.die(hero(w, d))
        run(w, d, 4)
        self.assertEqual((w.mine(1, "state"), hero(w, d).kind), (HUMAN, d["heroes"][0]["unit"]))

    def test_barrel_kit_people(self):
        d = short()
        w = until(simulate.world(d, (1, 2)), d, at(1, MOVE))
        x, y = w.middle("s1 barrel0")
        w.units += [simulate.Unit(rules.HORDE, d["foes"][f], x, y) for f in ("walker", "brute")] + [simulate.Unit(rules.ARMY, d["units"]["soldier"], x, y)]
        mates = len(w.find(rules.ARMY, d["units"]["soldier"]))
        w.die(next(u for u in w.find(rules.NEUTRAL, d["units"]["barrel"]) if w.inside(u, "s1 barrel0")))
        run(w, d, 3)
        self.assertEqual((w.find(rules.HORDE, "Men", "s1 barrel0"), len(w.find(rules.ARMY, d["units"]["soldier"]))), ([], mates))
        for p in (1, 2):                      # 구급상자는 사람마다 한 번
            go(w, d, p, "s1 kit0")
            for hp, want in ((20, 100), (20, 20)):
                hero(w, d, p).hp = hp
                run(w, d, 3)
                self.assertEqual(hero(w, d, p).hp, want)
        go(w, d, 1, "s1 people0")
        run(w, d, 3)
        self.assertEqual(len(w.find(rules.ARMY, d["units"]["soldier"])), mates + d["sections"][0]["people"][0][2])

    def test_skills_come_with_kills(self):
        d = short()
        w = until(simulate.world(d), d, at(1, MOVE))
        for k, s in enumerate(d["skills"]):
            self.assertEqual(w.mine(1, f"skill{k}"), 0)
            w.killed["Player 1", "Men"] = s["by"]["kills"]
            run(w, d, 3)
            self.assertGreater(w.mine(1, f"skill{k}"), 0)
        on = 0
        for _ in range(rules.ticks(d["skills"][1]["every"] + d["skills"][1]["power"]) + 8):
            w.step()
            on += hero(w, d).safe
        self.assertAlmostEqual(on, rules.ticks(d["skills"][1]["power"]), delta=2)

    def test_pick_and_new_weapons(self):
        """비콘에서 고른 군인이 나오고, 안 고르면 자리 순서대로 정해진다. 구역을 깨면 그 군인의 무기만 바뀐다."""
        d = short(LAB, ("power", "lab", "control"))
        w = simulate.world(d, (2, 4))
        run(w, d, 5)
        self.assertEqual(hero(w, d, 2).kind, rules.CHOOSER)
        go(w, d, 2, "pad0")
        run(w, d, 6)
        self.assertEqual(hero(w, d, 2).kind, d["heroes"][0]["unit"])
        self.assertNotEqual(w.var("phase"), MOVE)                 # 아직 고르는 사람이 있다
        until(w, d, at(1, MOVE), still)
        run(w, d, 6)
        self.assertEqual(hero(w, d, 4).kind, d["heroes"][3]["unit"])
        until(w, d, at(3, MOVE))
        run(w, d, 4)
        self.assertEqual([hero(w, d, p).kind for p in (2, 4)], [d["heroes"][4]["unit"], d["heroes"][3]["unit"]])
        self.assertEqual(sum(u.owner == "Player 2" for u in w.units), 1)

    def test_offer_gives_one_of_two(self):
        d = short(LAB, ("power", "lab"))
        w = until(simulate.world(d, (1, 2)), d, at(1, FIGHT))
        go(w, d, 1, "item0")
        run(w, d, 4)
        self.assertEqual(w.mine(1, "skill0"), 0)                  # 구역이 끝나기 전에는 못 고른다
        until(w, d, at(1, DONE))
        run(w, d, 3)
        for spot in ("item1", "item0"):
            go(w, d, 1, spot)
            run(w, d, 4)
        self.assertEqual((w.mine(1, "skill0") > 0, w.mine(1, "skill1") > 0), (False, True))
        go(w, d, 2, "item0")
        run(w, d, 4)
        self.assertGreater(w.mine(2, "skill0"), 0)                # 남이 골라도 내 것은 남는다

    def test_muster_fills_only_what_is_missing(self):
        d = short()
        want = d["sections"][0]["muster"]
        for lose in (6, 0):
            w = until(simulate.world(d, (1, 2)), d, at(1, DONE))
            for u in w.find(rules.ARMY, d["units"]["soldier"])[:lose]:
                w.die(u)
            before = len(w.find(rules.ARMY, d["units"]["soldier"]))
            until(w, d, at(2, MOVE))
            self.assertEqual(len(w.find(rules.ARMY, d["units"]["soldier"])), max(want, before))

    def test_horde_hunts_everyone_in_turn(self):
        d = short(keep=("square",))
        w = until(simulate.world(d, (1, 2, 4)), d, at(1, FIGHT))
        seen = set()
        for _ in range(rules.PULSE * 7):
            for p, x in ((1, 20), (2, 60), (4, 100)):
                hero(w, d, p).goal, hero(w, d, p).x, hero(w, d, p).y = None, x, 100
            w.step()
            seen.add(round(w.middle("feet")[0]))
        self.assertEqual(seen, {20, 60, 100})

    def test_cargo_moves_only_with_someone_near(self):
        d = short(RIVER, ("road", "bridge", "crossing"))
        cart = d["sections"][0]["cargo"]["unit"]
        w = until(simulate.world(d, (1,)), d, at(1, FIGHT))
        find = lambda: w.find(rules.ARMY, cart)[0]
        hero(w, d).x, hero(w, d).y, hero(w, d).goal = 24, 172, None
        run(w, d, 40)
        spot = find().x, find().y
        run(w, d, 60)
        self.assertLess(math.dist(spot, (find().x, find().y)), 1)
        for _ in range(60):
            hero(w, d).x, hero(w, d).y = find().x + 1, find().y
            w.step()
        self.assertGreater(math.dist(spot, (find().x, find().y)), 5)
        until(w, d, at(2, FIGHT))
        self.assertTrue(find().safe)                              # 호위하지 않는 동안에는 안 부서진다
        until(w, d, at(3, FIGHT))
        run(w, d, 4)
        w.die(find())
        run(w, d, 4)
        self.assertEqual((w.var("phase"), w.var("why")), (LOST, rules.BY_GUARD))

    def test_raze_stops_the_spawn(self):
        d = short(LAB, ("power",), lambda d: (d["sections"][0].update(loop=30, waves=[[2, "rat", 5, "#0"], [4, "staff", 5, "#1"]]), d.update(foes={k: v for k, v in d["foes"].items()})))
        w = until(simulate.world(d, (1,)), d, at(1, FIGHT))
        run(w, d, 60)
        rats, staff = (w.made.get((rules.HORDE, d["foes"][f]), 0) for f in ("rat", "staff"))
        self.assertEqual((rats, staff), (5, 5))
        w.die(next(u for u in w.units if u.kind == d["sections"][0]["targets"][0][0]))
        run(w, d, rules.ticks(30) + 40)
        self.assertEqual([w.made[rules.HORDE, d["foes"][f]] for f in ("rat", "staff")], [5, 10])
        self.assertEqual(w.var("phase"), FIGHT)
        w.die(next(u for u in w.units if u.kind == d["sections"][0]["targets"][1][0]))
        run(w, d, 4)
        self.assertEqual(w.var("phase"), DONE)

    def test_run_against_the_clock(self):
        """모두 들어오면 바로 끝난다. 늦으면 die 는 못 온 사람만, lose 는 모두 진다."""
        for late, people, end in (("die", (1, 2), DONE), ("lose", (1, 2), LOST), ("die", (1,), LOST)):
            d = short(LAB, ("power", "lift"), lambda d: next(s for s in d["sections"] if s["id"] == "lift").update(late=late))
            w = until(simulate.world(d, people), d, at(2, FIGHT))
            go(w, d, 2 if len(people) > 1 else 1, "s2 stop" if len(people) > 1 else "start")
            for _ in range(rules.ticks(d["sections"][1]["seconds"]) + 30):
                hero(w, d) and setattr(hero(w, d), "goal", None)
                w.step()
                if w.var("phase") != FIGHT:
                    break
            self.assertEqual(w.var("phase"), end, (late, people))
        d = short(LAB, ("power", "lift"))
        w = until(simulate.world(d, (1, 2)), d, at(2, FIGHT))
        for p in (1, 2):
            go(w, d, p, "s2 stop")
        run(w, d, 30)
        self.assertEqual(w.var("phase"), DONE)

    def test_followers(self):
        """clear 가 false 면 남은 적이 다음 구역까지 따라온다."""
        for clear in (True, False):
            d = short(keep=("market", "clinic"), change=lambda d: d["sections"][0].update(clear=clear))
            w = until(simulate.world(d), d, at(1, FIGHT))
            w.units.append(simulate.Unit(rules.HORDE, d["foes"]["brute"], 5, 5))       # 멀리서 못 따라온 한 마리
            until(w, d, at(2, MOVE), lambda w, d: (simulate.scout(w, d), [setattr(u, "goal", None) for u in w.find(rules.HORDE, d["foes"]["brute"])]))
            self.assertEqual(bool(w.find(rules.HORDE, d["foes"]["brute"])), not clear)

    def test_fork(self):
        d = short(B, ("motor", "lab"), fork=True)
        for walk, way in (("a", 1), ("b", 2), (None, 2)):
            w = until(simulate.world(d), d, at(2, MOVE))

            def choose(w, d):
                if hero(w, d) and walk:
                    hero(w, d).goal = w.middle(f"s2 fork {walk}")
            until(w, d, lambda w: w.var("way"), choose)
            self.assertEqual(w.var("way"), way)
            until(w, d, lambda w: w.var("past"), still)
            until(w, d, at(2, FIGHT), still)


def later(d, name):
    return next(s for s in d["sections"] if s["id"] == name)


def drop(d, *ids):
    d["sections"] = [s for s in d["sections"] if s["id"] not in ids]


def swap(d, old, new, part="foes"):
    """유닛 하나를 바꾼다. 능력치와 이름도 따라간다."""
    for key in ("stats", "names"):
        if old in d[key]:
            d[key][new] = d[key].pop(old)
    d[part].update({k: new for k, v in d[part].items() if v == old})


def strange_lab(d):
    """드론으로 고르고, 하이템플러로 싸우고, 안 보이는 적이 나오고, 성큰이 길을 막고, 넥서스를 부순다."""
    d["pick"]["unit"], d["names"]["Zerg Drone"] = "Zerg Drone", d["names"].pop("Terran Civilian")
    d["units"]["wall"], d["names"]["Zerg Sunken Colony"] = "Zerg Sunken Colony", d["names"].pop("Terran Supply Depot")
    swap(d, "Samir Duran (Ghost)", "Protoss Dark Templar")
    for old, new in (("Terran Ghost", "Protoss High Templar"), ("Zerg Hydralisk Den", "Protoss Nexus")):
        d["stats"][new], d["names"][new] = d["stats"].pop(old), d["names"].pop(old)
    d["stats"]["Protoss High Templar"].pop("damage")
    d["heroes"] = [dict(h, unit="Protoss High Templar") if h["unit"] == "Terran Ghost" else h for h in d["heroes"]]
    next(s for s in d["sections"] if "targets" in s)["targets"][0][0] = "Protoss Nexus"


def strange_port(d):
    """파일런이 길을 막고, 리버가 대장이고, 가스 공장이 터지고, 건물을 찾아다닌다."""
    for old, new in (("Terran Supply Depot", "Protoss Pylon"), ("Alan Schezar (Goliath)", "Protoss Reaver"), ("Terran Vespene Gas Tank Type 1", "Terran Refinery"), ("Data Disc", "Terran Engineering Bay")):
        swap(d, old, new, "units")
    d["stats"]["Terran Refinery"]["hp"] = 60


def no_boss(d):
    drop(d, "dock")
    d["foes"].pop("captain"), d["stats"].pop("Torrasque (Ultralisk)"), d["names"].pop("Torrasque (Ultralisk)")
    d["text"]["objectives"] = d["text"]["objectives"].replace("{captain|을}", "마지막 창고를")
    later(d, "depot").pop("gate")


def only_push(d):
    drop(d, "clinic", "square", "depot")
    for unit in ("Data Disc", "Terran Beacon", "Terran Comsat Station", "Terran Supply Depot"):
        d["names"].pop(unit), d["stats"].pop(unit, None)
    d["units"].pop("find"), d["units"].pop("wall"), d["text"].pop("found"), d["text"].pop("lost_guard")
    boss = later(d, "dock")
    d["foes"].update(second="Zerg Guardian")
    d["stats"]["Zerg Guardian"], d["names"]["Zerg Guardian"] = {"hp": 9000, "armor": 2, "damage": 60}, "큰 까마귀"
    boss["bosses"].append({"foe": "second", "at": [58, 60]})


def on_foot(d):
    for s in d["sections"]:
        s.pop("vehicles", None), s.pop("barrels", None)
    for role in ("vehicle", "barrel"):
        unit = d["units"].pop(role)
        d["stats"].pop(unit), d["names"].pop(unit), d.pop(role)
    d["text"]["objectives"] = "\x03걸어서\x02 갑니다. \x07부두\x02까지. \x06{commander|이}\x02 죽으면 집니다."
    d["sections"][0]["text"]["goal"], later(d, "tram")["text"]["goal"], later(d, "arcade")["text"]["goal"] = "서쪽으로 갑니다.", "북쪽으로 갑니다.", "동쪽으로 갑니다."


def both_sides(d):
    s = d["sections"][0]
    s["waves"] = [{"at": 2, "foes": {"walker": 8, "runner": 5}, "from": ["w", "n"], "every": 18, "times": 5}, [40, "spitter", 3, "@lead"]]


def split_roles(d):
    d["heroes"] = [{"unit": "Jim Raynor (Marine)"}, {"unit": "Terran Medic"}, {"unit": "Terran Firebat"}]
    d["crew"] = "seat"
    d["stats"].update({"Terran Medic": {"hp": 800, "armor": 1}, "Terran Firebat": {"hp": 1300, "armor": 2, "damage": 24}})
    d["names"].update({"Terran Medic": "위생병", "Terran Firebat": "화염병"})


def crowd(d):
    d["army"] = {"Terran Marine": 44, "Terran Ghost": 6}


def just_wait(d):
    d["text"]["objectives"] = "\x03얼어붙은 항구\x02. \x07{captain|을}\x02 잡으면 이깁니다. \x06{commander|이}\x02 죽으면 집니다. 통은 A 로 때립니다."
    d["death"] = {"as": "wait", "revive": "every"}
    unit = d["units"].pop("risen")
    d["stats"].pop(unit), d["names"].pop(unit)


def one_life(d):
    just_wait(d)
    d["death"].update(revive="never", out="defeat")
    d["text"].pop("revived")


def every_section(d):
    d["death"] = {"as": "turn", "revive": "every", "seconds": 60, "bites": 3, "returns": 3}
    for s in d["sections"]:
        s.pop("revive", None)


def three_lives(d):
    just_wait(d)
    d["death"] = {"as": "wait", "lives": 3}
    d["text"].update(waiting="\x06쓰러졌습니다.\x02 목숨 하나를 쓰고 곧 다시 나옵니다.")


def human_foes(d):
    swap(d, "Zerg Hydralisk", "Terran Vulture")
    swap(d, "Zerg Ultralisk", "Terran Goliath")


def bombs(d):
    s = later(d, "clinic")
    s.update(need=4), s.pop("gate")
    s["text"].update(goal="폭탄 네 개를 \x03비콘\x02마다 심으세요.", done="\x06곧 터집니다!\x02 뛰세요!")
    tram = later(d, "tram")
    tram.update(kind="run", seconds=60, late="die"), tram.pop("trip")
    tram["waves"] = [w for w in tram["waves"] if w[0] < 60]
    drop(d, "square")
    d["names"].pop("Terran Comsat Station"), d["stats"].pop("Terran Comsat Station"), d["text"].pop("lost_guard")


def one_kind(d):
    for s in d["sections"]:
        s["waves"] = [[w[0], "walker", w[2] if isinstance(w[2], list) else max(1, w[2]), w[3]] for w in s["waves"]]
        s["sleepers"] = [["walker", *x[1:]] for x in s.get("sleepers", [])]
    for f in ("runner", "spitter", "crow", "brute"):
        unit = d["foes"].pop(f)
        d["stats"].pop(unit), d["names"].pop(unit)
    d["small"] = ["walker"]
    for t in (d["text"], *(s["text"] for s in d["sections"])):
        for k, v in t.items():
            if isinstance(v, str):
                t[k] = re.sub(r"\{(?:runner|brute|crow)(\|.)?\}", "좀비", v)


ASKS = {
    "보스 없이": no_boss, "계속 밀기만 하다가 보스를 둘 잡게": only_push, "차나 연료통 없이 걸어서만": on_foot, "두 군데서 섞여서 몰려오게, 부대 한가운데서도 튀어나오게": both_sides,
    "한 명은 의무병, 한 명은 화염방사병으로": split_roles, "군인 오십 명이 우르르": crowd, "좀비가 되지 말고 그냥 기다리게": just_wait, "한 번 죽으면 끝": one_life, "죽어도 구역이 끝날 때마다 다시 살아나게, 좀비로는 오래 못 버티게": every_section, "목숨 세 개씩": three_lives,
    "적으로 벌처와 골리앗이 나오게": human_foes, "폭탄 네 개를 심고 터지기 전에 빠져나오게": bombs, "똑같은 좀비 한 종류로 물량만": one_kind,
    "아주 어렵게": lambda d: d.update(level="brutal"), "처음 하는 사람도 깨게, 이십 분짜리로": lambda d: d.update(level="easy", minutes=[18, 24]),
    "좀비가 사람만 쫓아오게, 못 잡은 것은 따라오게": lambda d: [s.update(hunt="people", clear=False) for s in d["sections"]],
}


class Asks(unittest.TestCase):
    """사용자가 할 법한 말이 코드를 안 고치고 설계만으로 되는지. 짜임과 글이 통과하고, 트리거가 끝까지 이어져야 한다."""

    def test_asks(self):
        for say, change in ASKS.items():
            with self.subTest(say):
                d = load(A)
                change(d)
                self.assertEqual(faults(d), [])
                self.assertEqual(simulate.dead_end(d), [])

    def test_hidden_defaults_are_told(self):
        d = form.expand(load(A))
        self.assertTrue(any("hunt" in n for n in d["notes"]) and any("sounds" in n for n in d["notes"]))


class Level(unittest.TestCase):
    """난이도 모의가 바란 난이도와 어긋난 것을 거르는지."""

    def judge(self, change, path=A, games=12):
        d = load(path)
        change(d)
        form.expand(d)
        bad, note = balance.judge(d, balance.measure(d, recipe.unit_stats(), None, games, styles=balance.MAIN))
        return " ".join(bad), " ".join(note)

    def scale(self, d, times):
        for s in d["sections"]:
            s["waves"] = [[t, f, max(1, round((n[0] if isinstance(n, list) else n) * times)), spot] for t, f, n, spot in s["waves"]]

    def test_too_easy_and_impossible(self):
        self.assertIn("level 이 보통", self.judge(lambda d: self.scale(d, .4))[0])

        def hard(d):
            for f in d["foes"].values():
                d["stats"][f]["damage"] *= 4
        self.assertIn("한 판도 못 이겼습니다", self.judge(hard)[0])

    def test_level_is_the_designers_choice(self):
        easy = self.judge(lambda d: (self.scale(d, .6), d.update(level="easy")))
        self.assertNotIn("level", easy[0])
        self.assertIn("level 이 아주 어려움", self.judge(lambda d: d.update(level="brutal"))[0])

    def test_every_headcount_is_judged(self):
        """혼자, 절반, 가득을 저마다 잰다. 혼자만 어렵거나, 혼자가 여럿보다 쉬워도 거절한다."""
        bad, _note = self.judge(lambda d: None, games=40)
        self.assertEqual(bad, "")
        self.assertIn("6명이 제대로 해도", self.judge(lambda d: d["headcount"].update(grow=2))[0])
        self.assertIn("이면 55%~95%", self.judge(lambda d: d["headcount"].update(grow=0))[0])

    def test_army_must_not_win_alone(self):
        def strong(d):
            d["stats"][d["units"]["soldier"]].update(hp=4000, damage=200)
            d["stats"][d["units"]["commander"]].update(hp=60000, damage=400)
        self.assertIn("아무것도 안 해도", self.judge(strong)[0])

    def test_minutes(self):
        self.assertIn("명이 끝까지", self.judge(lambda d: d.update(minutes=[30, 40]))[0])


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
        cli, ruins, _far, bad, _notes = recipe.ground(path, d, where)
        if build and not bad:
            recipe.build(cli, d, recipe.unit_stats(), where, ruins)
        return path, bad

    def whole(self, path, fork=False):
        made, bad = self.make(load(path, fork), os.path.basename(path)[:-5])
        self.assertEqual(bad, [])
        for tool in ("check_map.py", "check_buttons.py"):
            r = subprocess.run([sys.executable, os.path.join(SCRIPTS, tool), made], capture_output=True, text=True, stdin=subprocess.DEVNULL)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_tiled_map(self):
        self.whole(LAB)

    def test_river_map(self):
        self.whole(RIVER)

    def test_fork_map(self):
        self.whole(B, True)

    def test_strange_units_map(self):
        """다른 유닛으로 만든 맵을 저장하고 다시 읽어, 그 유닛이 놓이고 트리거에도 그 이름이 있는지 본다."""
        for path, change, placed, named in ((LAB, strange_lab, {"Zerg Sunken Colony": 12, "Protoss Nexus": 8, "Protoss High Templar": 12}, ("Zerg Drone", "Protoss Dark Templar", "Protoss High Templar")),
                                            (A, strange_port, {"Protoss Pylon": 7, "Protoss Reaver": 7, "Terran Refinery": 12, "Terran Engineering Bay": 7}, ("Protoss Reaver", "Protoss Pylon"))):
            d = load(path)
            change(d)
            made, bad = self.make(d, change.__name__)
            self.assertEqual(bad, [])
            cli = scmap.Cli(made)
            owner = {u["type_name"]: u["owner"] for u in cli.units()}
            self.assertEqual({k: owner.get(k) for k in placed}, placed)
            out = made + ".txt"
            cli.run("trigger", "show", made, out, "--install", cli.install)
            with open(out, encoding="utf-8") as f:
                text = f.read()
            for name in named:
                self.assertIn(f'"{name}"', text)
            for tool in ("check_map.py", "check_buttons.py"):
                r = subprocess.run([sys.executable, os.path.join(SCRIPTS, tool), made], capture_output=True, text=True, stdin=subprocess.DEVNULL)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_mixed_ground(self):
        """붓으로 그린 도시에 타일로 깐 방을 붙인다."""
        d = load(A)
        d["land"]["halls"], d["land"]["corridors"] = {"annex": ["b", 40, 44, 14, 12]}, [["r", 3, 46, 54, 46, 62, 56, 62]]
        d["land"]["floors"] = {"annex": "Moguls"}
        d["sections"][-1]["kits"].append([47, 50])
        made, bad = self.make(d, "mixed", False)
        self.assertEqual(bad, [])

    def test_ground_faults(self):
        def cut(d):
            d["land"]["streets"] = [s for s in d["land"]["streets"] if s != ["r", 4.5, 70, 18, 86, 14, 108, 16]]
        def around(d):
            d["land"]["streets"].append(["r", 4, 64, 86, 74, 96])     # 부두 뒷골목이 시장과 이어진다
        def behind(d):
            later(d, "hangar")["nests"]["e"] = [150, 67]
        for change, path, say in ((cut, A, "걸어서 갈 수 없습니다"), (around, A, "바리케이드를 돌아가는 길"), (behind, B, "바리케이드 너머"),
                                  (lambda d: d["land"]["corridors"].pop(3), LAB, "이어지지 않습니다"), (lambda d: d["camp"].update(start=[28, 66]), LAB, "벽이나 건물입니다")):
            d = load(path)
            change(d)
            bad = self.make(d, "bad", False)[1]
            self.assertTrue(any(say in f for f in bad), (say, bad[:3]))

    def test_no_jump_over_a_corner(self):
        grid = [[1, 0], [0, 1]]               # 모서리만 닿은 두 칸은 이어지지 않는다
        self.assertNotIn((1, 1), land.spread(grid, (0, 0)))
        mini = [[int((x < 8) == (y < 8)) for x in range(16)] for y in range(16)]
        self.assertIsNone(land.leak(mini, 4, 4, [], (0, 0), (3, 3)))
        self.assertIsNotNone(land.leak([[1] * 16 for _ in range(16)], 4, 4, [], (0, 0), (3, 3)))


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0], *sys.argv[1:]])
