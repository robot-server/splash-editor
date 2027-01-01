#!/usr/bin/env python3
"""랜덤 블러드 골격의 검사. 원본 맵 없이 돈다.

    SPLASH_CLI=... SC_INSTALL=... python3 test_recipe.py

맵을 짓는 검사는 장식을 건너뛰어 빠르게 돈다. 모두 5분쯤 걸린다. 클래스 이름을 주면 나눠 돌릴 수 있다
(python3 test_recipe.py Map).
"""
from __future__ import annotations

import copy
import itertools
import json
import os
import re
import shutil
import struct
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import design as D  # noqa: E402
import grades as E  # noqa: E402
import recipe as R  # noqa: E402
import simulate as M  # noqa: E402
import teams as G  # noqa: E402
import trigger_run as T  # noqa: E402

LAKE, FROST, SKY, EVOLVE, CLOCK = (os.path.join(HERE, "examples", n, "design.json") for n in ("lake", "frost", "sky", "evolve", "clock"))
ALL = LAKE, FROST, SKY, EVOLVE, CLOCK
MARK = "§"
VESSEL = os.path.join(HERE, "examples", "evolve", "vessel.json")     # 같은 진화 블러드를 베슬로 모는 판
PEOPLE = os.path.join(HERE, "examples", "lake", "people.json")       # 같은 호수를 컴퓨터 없이 여덟 사람이 하는 판
TEAMS = os.path.join(HERE, "examples", "options", "teams-lake.json")
GRADES = os.path.join(HERE, "examples", "options", "eud-grades-lake.json")
BOSS = os.path.join(HERE, "examples", "extra")


def setUpModule():
    global STATS, TMP, DECORATE
    STATS = R.unit_stats()
    TMP = tempfile.TemporaryDirectory()
    DECORATE, R.decorate = R.decorate, lambda *a: 0


def tearDownModule():
    R.decorate = DECORATE
    TMP.cleanup()


def load(path=LAKE, change=None) -> dict:
    d = D.load_json(path)
    if change:
        change(d)
    return d


def team_play(change=None, path=LAKE) -> dict:
    """팀전을 켠 설계. change 는 options.teams 를 고친다."""
    d = D.with_options(load(path), TEAMS)
    if change:
        change(d["options"]["teams"])
    return d


def three_teams(t: dict) -> None:
    """frost 를 세 팀으로. 한 사람이 목표를 채워야 이긴다."""
    t.update(sides=[{"name": f"{n}팀", "seats": s} for n, s in enumerate(([1, 2, 6], [3, 4, 7], [5, 8]), 1)], kills="one", goal=600)
    t["text"].pop("board_team")
    t["text"]["how"] = "한 사람이 혼자 채워야 합니다"


def grade_play(change=None, path=LAKE, team=False) -> dict:
    """eud_grades 를 켠 설계. change 는 options.eud_grades 를 고친다. team 이면 팀전도 켠다."""
    d = D.with_options(load(path), GRADES)
    if team:                                # 영웅이 세지므로 팀전의 벙커도 튼튼하게 한다
        d["options"] = {**D.load_json(TEAMS)["options"], **d["options"]}
        d["options"]["teams"]["hp"] = 95000
    if change:
        change(d["options"]["eud_grades"])
    return d


def problems(d: dict) -> list:
    try:
        return D.check(d, STATS)[1]
    except D.Refused as e:
        return e.problems


def make(name: str, d: dict, **kw) -> str:
    out = os.path.join(TMP.name, name + ".scx")
    R.build(out, d, STATS, **{"games": 0, **kw})
    return out


def read(path: str) -> tuple[bytes, dict]:
    return R.read_chk(R.scmap.Cli(path))


def strings(path: str) -> list[str]:
    raw, body = read(path)
    at = body["STRx"] if "STRx" in body else body["STR "]
    size, code = (4, "<I") if "STRx" in body else (2, "<H")
    count = struct.unpack_from(code, raw, at)[0]
    out = set()
    for n in range(count):
        start = at + struct.unpack_from(code, raw, at + size * (n + 1))[0]
        out.add(bytes(raw[start:raw.index(0, start)]).decode("utf-8", "replace"))
    return sorted(out)


def trigger_text(path: str) -> str:
    cli = R.scmap.Cli(path)
    cli.run("trigger", "show", path, path + ".txt", "--install", cli.install)
    with open(path + ".txt", encoding="utf-8") as f:
        return f.read()


class Format(unittest.TestCase):
    def test_examples_pass(self):
        for path in ALL:
            self.assertEqual(problems(load(path)), [], path)

    def test_same_key_twice(self):
        path = os.path.join(TMP.name, "twice.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write('{"rules": {"goal": 1, "goal": 2}}')
        with self.assertRaisesRegex(D.Refused, "goal.*두 번"):
            D.load_json(path)

    def test_unknown_key_is_named(self):
        got = problems(load(change=lambda d: d["units"]["heroes"]["사수"].update(dmage=3)))
        self.assertIn("units.heroes.사수.dmage", [p for _, p, _ in got])
        self.assertIn("damage", got[0][2])

    def test_every_missing_key_is_named(self):
        """꼭 있어야 하는 칸은 어느 것을 빼도 그 칸의 이름으로 거절된다."""
        for path, kind, *_ in D.FORMAT:
            if kind.endswith("?") or path.endswith("[]") or path.endswith("*"):
                continue
            *heads, last = path.split(".")
            for where in ALL:                   # 켜야 생기는 칸은 그것을 켠 예시에서 뺀다
                d = load(where)
                spot, shown = d, []
                try:
                    for part in heads:
                        if part == "*":
                            key = next(iter(spot))
                            spot = spot[key]
                            shown.append(key)
                        elif part.endswith("[]"):
                            spot = spot[part[:-2]][0]
                            shown.append(part[:-2] + "[1]")
                        else:
                            spot = spot[part]
                            shown.append(part)
                    if last in spot:
                        break
                except (KeyError, IndexError, StopIteration):
                    continue
            else:
                self.assertIn(path.split(".")[0], ("rules", "units", "effects"), path)
                continue
            del spot[last]
            self.assertIn(".".join([*shown, last]), [p for _, p, _ in problems(d)], path)

    def test_problems_are_gathered(self):
        def change(d):
            d["map"]["size"] = [120, 128]
            d["rules"]["goal"] = 3010
            d["text"]["ticket"] = "시민을 받았습니다"
            d["units"]["squads"]["근접"]["unit"] = "Zerg Egg"
        got = [p for _, p, _ in problems(load(change=change))]
        for at in ("map.size", "rules.goal", "text.ticket", "units.squads.근접.unit"):
            self.assertIn(at, got)

    def test_notes_table_is_current(self):
        with open(os.path.join(HERE, "NOTES.md"), encoding="utf-8") as f:
            notes = f.read()
        for table in (D.format_table(), D.format_table(G.FORMAT), D.format_table(E.FORMAT)):
            self.assertIn(table, notes, "python3 design.py 의 표를 NOTES.md 에 다시 넣으세요")


class Core(unittest.TestCase):
    """원본의 핵심과 최소 품질에서 벗어난 설계를 거절하는지."""

    def refuse(self, at, change, path=LAKE):
        self.assertIn(at, [p for _, p, _ in problems(load(path, change))])

    def test_no_seat_is_left_empty(self):
        """여덟 자리를 다 쓰는 것이 기본이다. 덜 쓰려면 까닭을 적는다."""
        for path in ALL:
            self.assertEqual(sum(load(path)["players"].values()), 8, path)
        def less(d):
            d["players"]["humans"] -= 1
            d["map"]["rooms"].pop()
        self.refuse("players.why", less)
        self.assertEqual(problems(load(change=lambda d: (less(d), d["players"].update(why="넷이서 하자고 했다")))), [])

    def test_rules_that_need_each_other(self):
        self.refuse("rules.revive", lambda d: d["rules"].update(revive=True))
        self.refuse("rules.tickets", lambda d: d["rules"].pop("tickets"))
        self.refuse("rules.merge", lambda d: d["rules"].pop("merge"))
        self.refuse("players", lambda d: d["players"].update(humans=1, computers=1))
        self.refuse("units.depot", lambda d: d["units"].pop("depot"))
        self.refuse("rules.goal", lambda d: (d["rules"].pop("goal"), d["units"].pop("core")))              # 이기는 길이 없다
        self.refuse("rules.spawn.phases", lambda d: d["rules"]["spawn"].update(phases=[{"after": 5, "times": 1}, {"after": 3, "times": 1}]))
        self.refuse("map.sight_why", lambda d: d["map"].update(sight="all"))
        self.assertEqual(problems(load(change=lambda d: d["map"].pop("sight"))), [])                        # 안 적으면 가운데가 보인다
        self.refuse("map.yard", lambda d: d["map"].pop("yard"), CLOCK)                                       # 업그레이드 건물은 싸우는 땅 밖이 기본이다
        self.refuse("map.yard_why", lambda d: d["map"].update(yard_why="챔버를 지키는 놀이라서"), CLOCK)
        self.refuse("text.new_squad", lambda d: d["text"].pop("new_squad"))
        self.refuse("rules.income", lambda d: d["rules"].pop("income"), CLOCK)                              # 쓸 곳은 있는데 들어올 길이 없다
        self.refuse("rules.spawn.lines", lambda d: d["rules"]["spawn"].pop("lines"), EVOLVE)
        self.refuse("units.lines.저그.steps", lambda d: d["units"]["lines"]["저그"]["steps"][1].update(kills=500), EVOLVE)
        self.refuse("units.squads.뿔", lambda d: d["units"]["lines"]["저그"]["steps"].pop(), EVOLVE)
        self.refuse("units.heroes.왕", lambda d: d["units"]["heroes"]["왕"].pop("price"), SKY)
        self.refuse("rules.shop", lambda d: d["rules"].update(shop=d["rules"]["shop"] * 2, draw={"weights": [16]}, tickets={"every": 50}), EVOLVE)

    def test_the_sky_needs_flak(self):
        """공중 기본 유닛은 모두가 때릴 수 있을 때만 쓴다."""
        self.refuse("units.squads.근접.unit", lambda d: d["units"]["squads"]["근접"].update(unit="Zerg Mutalisk"))
        self.refuse("units.lines.저그.steps", lambda d: (d["units"]["squads"]["뿔"].update(unit="Zerg Mutalisk"),
                    d["units"]["squads"]["가시"].update(unit="Devouring One (Zergling)")), EVOLVE)          # 저그 계열은 마지막 단계까지 맞기만 한다
        self.assertEqual(problems(load(SKY)), [])

    def test_a_copy_is_refused(self):
        others = R.examples()
        for path in ALL:
            d = load(path)
            rest = {n: o for n, o in others.items() if o != d}
            self.assertEqual(D.alike(d, rest), [], path)
            self.assertTrue(D.alike(d, others))
        near = load(change=lambda d: (d["map"].update(rooms=[[128 - x, y] for x, y in d["map"]["rooms"]], tileset=6), d["text"].update(title="다른 이름")))
        near["map"]["center"][0] = 128 - near["map"]["center"][0]
        self.assertIn("map.rooms", [p for _, p, _ in D.alike(near, others)])         # 뒤집고 제목만 바꾼 것

    def test_layout(self):
        self.refuse("map.rooms[2]", lambda d: d["map"]["rooms"].__setitem__(1, [80, 40]))
        self.refuse("map.booths.shop", lambda d: d["map"]["booths"].update(shop=[72, 114]))
        self.refuse("map.ground[1]", lambda d: d["map"]["ground"][0].pop("size"))

    def test_units(self):
        for unit in ("Zerg Lurker", "Terran Medic", "Terran Siege Tank (Siege Mode)", "Zerg Broodling", "Protoss Interceptor"):
            self.refuse("units.squads.근접.unit", lambda d: d["units"]["squads"]["근접"].update(unit=unit))
        self.refuse("units.squads.저격.unit", lambda d: d["units"]["squads"]["근접"].update(unit="Zerg Hydralisk"))
        for unit in ("Terran Machine Shop", "Terran Barracks", "Terran Command Center", "Zerg Extractor"):
            self.refuse("units.core.unit", lambda d: d["units"]["core"].update(unit=unit))
        self.refuse("units.build[1].unit", lambda d: d["units"]["core"].update(unit=d["units"]["build"][0]["unit"]))
        self.refuse("units", lambda d: d["units"]["heroes"]["사수"].update(unit="Jim Raynor (Vulture)"))

    def test_colors(self):
        """임무 목표에 색이 없거나 안 쓰는 색이 있으면 거절한다."""
        plain = lambda s: re.sub("[\x02-\x07]", "", s)
        at = lambda d: [p for _, p, _ in problems(d)]
        self.assertIn("text.objectives", at(load(change=lambda d: d["text"].update(objectives=plain(d["text"]["objectives"])))))
        self.assertIn("text.won", at(load(change=lambda d: d["text"].update(won="\x11{goal}킬! 승리!"))))
        self.assertIn("options.teams.text.objectives", at(team_play(lambda t: t["text"].update(objectives=plain(t["text"]["objectives"])))))

    def test_text(self):
        self.refuse("text.merged", lambda d: d["text"].update(merged="{name}을(를) 얻었습니다"))
        self.refuse("text.won", lambda d: d["text"].update(won="{goals}킬 승리"))
        self.refuse("text.intro", lambda d: d["text"].update(intro=" "))


class Asked(unittest.TestCase):
    """사용자가 할 법한 말이 코드를 안 고치고 설계만으로 되는지."""

    def fits(self, path, change):
        d = load(path, change)
        self.assertEqual(problems(d), [])
        R.triggers(D.dress(d))
        return d

    @staticmethod
    def words(d, **swap):
        def walk(node):
            if isinstance(node, str):
                for a, b in swap.items():
                    node = node.replace("{" + a + "}", b)
                return node
            return {k: walk(v) for k, v in node.items()} if isinstance(node, dict) else [walk(v) for v in node] if isinstance(node, list) else node
        d["text"] = walk(d["text"])

    def test_no_bosses(self):
        self.fits(LAKE, lambda d: d["units"].update(specials=[]))

    def test_ten_minutes(self):
        self.fits(LAKE, lambda d: (d["play"].update(minutes=[6, 12]), d["rules"].update(goal=1000), d["rules"]["tickets"].update(every=25), d["units"].update(specials=[])))

    def test_very_hard(self):
        self.fits(LAKE, lambda d: (d["play"].update(level="아주 어려움"), d["rules"]["computer"].update(rush=16, think=15)))

    def test_only_marines(self):
        def change(d):
            one = d["units"]["squads"]["연사"]
            d["units"]["squads"] = {"연사": one}
            d["rules"]["spawn"].update(kind="one")
            for k in ("fair", "reset"):
                d["rules"].pop(k)
        self.fits(LAKE, change)

    def test_paid_reset_keeps_units(self):
        d = self.fits(LAKE, lambda d: (d["rules"].update(reset={"price": 100, "keep": True}),
                                         d["text"].update(pad_reset="유닛 바꾸기 (미네랄 {price})")))
        self.assertNotIn('Kill Unit("Current Player", "Protoss Zealot")', R.triggers(D.dress(d)))

    def test_nobody_falls(self):
        self.fits(LAKE, lambda d: (d["units"].pop("core"), self.words(d, core="방")))

    def test_money_from_kills(self):
        def change(d):
            d["units"]["heroes"].pop("일꾼")
            d["units"].update(build=[], merges=[m for m in d["units"]["merges"] if "일꾼" not in m["from"]])
            d["units"].pop("depot")
            d["rules"].update(income={"kills": {"every": 25, "ore": 30}})
        self.fits(LAKE, change)

    def test_more_units_late(self):
        d = self.fits(LAKE, lambda d: d["rules"]["spawn"].update(phases=[{"after": 8, "times": .7}, {"after": 14, "times": .5}]))
        self.assertIn("Zerg Greater Spire", R.triggers(d))

    def test_i_choose_when_to_merge(self):
        self.fits(FROST, lambda d: (d["rules"].update(merge="beacon"), d["text"].update(pad_merge="합치기")))

    def test_no_heroes_at_all(self):
        def change(d):
            for k in ("tickets", "draw", "merge", "shop", "upgrade"):
                d["rules"].pop(k)
            d["units"].update(heroes={}, merges=[], specials=[], build=[], portrait="근접")
            d["units"].pop("depot")
            self.words(d, every="0", bonus="0", recipes="", price="0")
        self.fits(LAKE, change)

    def test_wraiths_instead(self):
        self.fits(SKY, lambda d: (d["units"]["squads"]["뮤탈"].update(unit="Terran Wraith", name="레이스"),
                                  d["units"]["heroes"]["정찰"].update(unit="Zerg Mutalisk", name="뮤탈")))

    def test_everything_mixed(self):
        """진화하면서 영웅도 뽑고 사고, 시간이 되면 끝나고, 건물도 지킨다."""
        def change(d):
            d["rules"].update(minutes=20, tickets={"every": 50}, draw={"weights": [16]})
            d["rules"]["shop"].pop()
            heroes = load(CLOCK)["units"]["heroes"]
            d["units"]["heroes"] = {"이빨": heroes["이빨"], "사냥꾼": {**heroes["사냥꾼"], "price": 3, "draw": False}, "거물": {**heroes["거물"], "price": 5},
                                    "해병": {**heroes["이빨"], "unit": "Jim Raynor (Marine)", "name": "레이너", "tier": 1}, }
            d["units"]["heroes"]["거물"].update(draw=True, tier=1)
            d["units"]["specials"] = [{"kills": 300, "hero": "이빨", "at": "home"}]
            d["map"]["booths"]["hero"] = [100, 114]
            d["text"].update(ticket="{kills}킬", drawn="{rank} {name} {note}", special="{name}", hired="{name}", few="{price}", price="{price} {names}",
                             ranks=["영웅"], pad_draw="뽑기", pad_hero="사기", won_time="승리", lost_time="패배",
                             description="{goal}킬이나 {minutes}분에 1등이면 이기는 맵입니다", objectives=d["text"]["objectives"] + "{minutes}{every}{prices}")
        self.fits(EVOLVE, change)


class Mixed(unittest.TestCase):
    """새로 짠 판의 저장한 트리거를 돌려 본다: 한 유닛과 영웅 사기(sky), 진화(evolve), 시간과 돈(clock)."""

    @classmethod
    def setUpClass(cls):
        cls.sky, cls.evolve, cls.clock = (trigger_text(make(n, load(p))) for n, p in (("sky", SKY), ("evolve", EVOLVE), ("clock", CLOCK)))

    def test_units_evolve_with_kills_for_people_and_computers(self):
        d, seen = load(EVOLVE), {}
        unit = {r: s["unit"] for r, s in d["units"]["squads"].items()}
        T.run(self.evolve, "Protoss Gateway", 8, [1], 6, {}, minutes=4, seen=seen, chooser="Terran Civilian",
              kills={p: [(60, 90), (120, 230), (180, 500)] for p in (1, 7)})
        lines = [[(unit[s["squad"]], s["count"], s["kills"]) for s in line["steps"]] for line in d["units"]["lines"].values()]
        for p in (1, 7):
            rows = [(u, n, at) for who, u, n, where, at in seen["made"] if who == p and where.startswith("base")]
            line = next(x for x in lines if x[0][0] == rows[0][0])
            for lo, hi, kills in ((10, 60, 0), (62, 120, 90), (122, 180, 230), (183, 240, 500)):
                want = [(u, n) for u, n, k in line if k <= kills][-1]
                self.assertEqual({(u, n) for u, n, at in rows if lo < at < hi}, {want}, (p, kills))
        idle = {}
        T.run(self.evolve, "Protoss Gateway", 8, [1], 6, {}, minutes=4, seen=idle)
        self.assertEqual({len({u for who, u, *_ in idle["made"] if who == p}) for p in (1, 6, 7, 8)}, {1})      # 킬이 없으면 시간이 가도 안 바뀐다

    def test_interval_of_each_step(self):
        seen = {}
        T.run(self.evolve, "Protoss Gateway", 8, [1], 6, {}, minutes=3, seen=seen)
        for p in (1, 6, 7, 8):
            when = [at for who, *_, where, at in seen["made"] if who == p and where.startswith("base")]
            gaps = [b - a for a, b in zip(when, when[1:])]
            self.assertAlmostEqual(sum(gaps) / len(gaps), 2.4 if [u for who, u, *_ in seen["made"] if who == p][0] == "Zerg Zergling" else 1.8, delta=.15)

    def test_more_often_late(self):
        seen = {}
        T.run(self.clock, "Protoss Pylon", 8, [1], 7, {}, minutes=9, seen=seen)
        when = [at / 60 for who, _, n, where, at in seen["made"] if who == 1 and n == 4]
        early, late = (sum(a < x < a + 1 for x in when) for a in (2, 8))
        self.assertAlmostEqual(late / early, 1 / .6, delta=.2)

    def test_time_is_up(self):
        d = load(CLOCK)["rules"]["minutes"] * 60 * .672 / 60
        run = lambda **k: {p: r for p, (r, _) in T.run(self.clock, "Protoss Pylon", 8, [1, 2], 7, k.pop("falls", {}), minutes=d + .5, **k).items()}
        self.assertEqual(run(kills={1: 50, 2: 80, 7: 60}), {1: "Defeat", 2: "Victory"})
        self.assertEqual(run(kills={1: 50, 2: 80, 7: 90}), {1: "Defeat", 2: "Defeat"})
        self.assertEqual(run(kills={1: 700, 2: 80, 7: 900, 8: 40}, falls={7: 100}), {1: "Victory", 2: "Defeat"})       # 1등이 떨어졌으면 남은 1등
        self.assertEqual(run(kills={1: 700, 2: 900, 8: 40}, leave={2: 200}), {1: "Victory", 2: "Left"})
        self.assertEqual(run(falls={2: 60, 7: 70, 8: 80}, kills={2: 500}), {1: "Victory", 2: "Defeat"})               # 혼자 남으면 바로
        got = T.run(self.clock, "Protoss Pylon", 8, [1], 7, {}, minutes=d + 1)
        self.assertEqual(len(got), 1)                                                                                  # 아무도 킬이 없어도 끝난다

    def test_nobody_falls_without_a_core(self):
        run = lambda **k: {p: r for p, (r, _) in T.run(self.sky, "", 8, [1, 2], 6, {}, **k).items()}
        goal = load(SKY)["rules"]["goal"]
        self.assertEqual(run(kills={1: goal - 1}, minutes=2), {})
        self.assertEqual(run(kills={1: goal}, minutes=2), {1: "Victory", 2: "Defeat"})
        self.assertEqual(run(kills={6: goal}, minutes=2), {1: "Defeat", 2: "Defeat"})
        self.assertEqual(run(kills={1: [(90, goal)]}, leave={2: 40}, minutes=2), {1: "Victory", 2: "Left"})

    def test_heroes_for_the_right_price(self):
        d = load(SKY)
        for n, role in enumerate(D.priced(d), 1):
            spec = d["units"]["heroes"][role]
            for put, bought in ((spec["price"], 1), (spec["price"] - 1, 0)):
                seen = {}
                if put:
                    T.run(self.sky, "", 8, [1], 6, {}, minutes=1, chooser="Terran Civilian", stand={(1, f"buy {n}"): put}, seen=seen)
                    self.assertEqual([u for p, u, *_ in seen["made"] if p == 1].count(spec["unit"]), bought, role)
                    self.assertEqual(seen["stand"][1, f"buy {n}"], 0 if bought else put)
                    self.assertTrue([s for p, s, _ in seen["says"] if p == 1 and ("도착" if bought else "모자랍니다") in s])

    def test_computers_buy_heroes_too(self):
        d, seen = load(SKY), {}
        T.run(self.sky, "", 8, [1], 6, {}, minutes=4, kills={6: [(60, 400), (120, 900), (150, 1400)]}, seen=seen)
        heroes = {h["unit"]: h.get("price", 0) for h in d["units"]["heroes"].values()}
        spent = [heroes[u] for p, u, *_ in seen["made"] if p == 6 and u in heroes]
        self.assertGreater(len(spent), 3)
        self.assertLessEqual(sum(spent), 28 * (1 + d["rules"]["computer"]["tickets"]))

    def test_computers_get_the_extra_tickets_of_the_level(self):
        """난이도로 고른 덤은 컴퓨터만 받고, 몇 명이 하든 같다."""
        text = lambda n: R.triggers(D.dress(load(SKY, lambda d: d["rules"]["computer"].update(tickets=n))))
        heroes = {h["unit"]: h.get("price", 0) for h in load(SKY)["units"]["heroes"].values()}
        for humans in ([1], [1, 2, 3, 4, 5]):
            spent = []
            for n in (0, 2):
                seen = {}
                T.run(text(n), "", 8, humans, 6, {}, minutes=3, kills={p: [(60, 500), (90, 1000)] for p in (1, 6)}, seen=seen)
                spent.append(sum(heroes.get(u, 0) for p, u, *_ in seen["made"] if p == 6))
                self.assertEqual(sum(u == "Terran Civilian" for p, u, *_ in seen["made"] if p == 1), 20)
            self.assertLessEqual(spent[0], 20)
            self.assertGreater(spent[1], 50)

    def test_shop_takes_the_price_once(self):
        seen, item = {}, load(CLOCK)["rules"]["shop"]
        T.run(self.clock, "Protoss Pylon", 8, [1], 7, {}, minutes=.6, chooser="Terran Civilian", stand={(1, "shop 1"): 1}, ore={1: 1000}, seen=seen)
        self.assertEqual([n for p, _, n, *_ in seen["made"] if p == 1].count(item[0]["count"]), 1)
        paid = {}
        for ore_ in (item[1]["price"] - 60, item[1]["price"] + 60):
            seen = {}
            T.run(self.clock, "Protoss Pylon", 8, [1], 7, {}, minutes=.55, chooser="Terran Civilian", stand={(1, "shop 2"): 1}, ore={1: ore_}, seen=seen)
            paid[ore_] = ore_ - seen["ore"][1]
            self.assertEqual((1, "shop 2") in seen["stand"], paid[ore_] <= 0)     # 사면 돌아가고, 모자라면 그대로 서 있는다
        self.assertEqual([v > 0 for v in paid.values()], [False, True])

    def test_short_of_money_just_waits(self):
        """모자라면 말없이 서 있다가 돈이 모이는 순간 하나만 사고 돌아간다."""
        item = load(CLOCK)["rules"]["shop"][0]
        seen = {}
        T.run(self.clock, "Protoss Pylon", 8, [1], 7, {}, minutes=.55, chooser="Terran Civilian", stand={(1, "shop 1"): 1}, ore={1: 20}, seen=seen)
        before = [s for p, s, at in seen["says"] if p == 1 and at > 30]
        self.assertEqual((seen["stand"].get((1, "shop 1")), before), (1, []))
        T.run(self.clock, "Protoss Pylon", 8, [1], 7, {}, minutes=4, chooser="Terran Civilian", stand={(1, "shop 1"): 1}, ore={1: 20}, seen=seen)
        bought = [at for p, _, n, _, at in seen["made"] if p == 1 and n == item["count"]]
        self.assertEqual(len(bought), 1)
        self.assertGreater(bought[0], 31)
        self.assertNotIn((1, "shop 1"), seen["stand"])
        self.assertIn("text.pad_reset", [p for _, p, _ in problems(load(EVOLVE, lambda d: d["text"].update(pad_reset="계열 바꾸기")))])   # 값은 비콘 이름에만 있다

    def test_merge_waits_for_the_beacon(self):
        own = {(1, "Zerg Hydralisk"): 2, (7, "Zerg Hydralisk"): 2}
        for stand, people in (({}, 0), ({(1, "pad merge"): 1}, 1)):
            seen = {}
            T.run(self.clock, "Protoss Pylon", 8, [1], 7, {}, minutes=.7, chooser="Terran Civilian", stand=stand, own=own, seen=seen)
            made = [p for p, u, *_ in seen["made"] if u == "Hunter Killer (Hydralisk)"]
            self.assertEqual((made.count(1), made.count(7)), (people, 1))       # 컴퓨터는 저절로

    def test_no_counter_on_a_seat_that_may_be_empty(self):
        for text, humans, seats in ((self.sky, 5, 8), (self.evolve, 5, 8), (self.clock, 6, 8)):
            for who, unit in re.findall(r'Deaths\("Player (\d+)", "([^"]+)"', text):
                self.assertTrue(unit in {D.SLOTS[n] for n in ("on", "bye")} or humans < int(who) <= seats, (who, unit))

    def test_upgrade_buildings_stay_out_of_the_fight(self):
        """업그레이드 건물은 떨어진 마당에 있다. 까닭을 적은 설계만 제 방에 놓는다."""
        why = lambda d: (d["map"].pop("yard"), d["map"].update(yard_why="집을 지키는 챔버라서"))
        make("yard-why", load(CLOCK, why))
        for name, home in (("clock", False), ("yard-why", True)):
            labs = [r for r in R.scmap.Cli(os.path.join(TMP.name, name + ".scx")).units() if r["type_name"] == "Zerg Evolution Chamber"]
            self.assertEqual(sorted(r["owner"] for r in labs), [1, 2, 3, 4, 5, 6])
            fx, fy, fw, fh = load(CLOCK)["map"]["field"]
            for r in labs:
                self.assertEqual(fx <= r["x"] / 32 < fx + fw and fy <= r["y"] / 32 < fy + fh, home, name)

    def test_unseen_ground_starts_black(self):
        """밝혀 둔 곳은 비콘 자리와 업그레이드 마당, 설계가 고른 가운데뿐이다."""
        for name, path in (("sky", SKY), ("evolve", EVOLVE), ("clock", CLOCK)):
            d = load(path)
            boxes = [*D.booth_boxes(d).values(), *([d["map"]["yard"]] if "yard" in d["map"] else [])]
            if D.sight(d) == "center":
                x, y, s = d["map"]["center"]
                boxes.append([x - s / 2, y - s / 2, s, s])
            eyes = [r for r in R.scmap.Cli(os.path.join(TMP.name, name + ".scx")).units() if r["type_name"] == "Map Revealer"]
            self.assertTrue(eyes)
            self.assertEqual(D.sight(d), "center")
            for who in range(1, d["players"]["humans"] + 1):        # 가운데는 모두에게 늘 보인다. 리빌러는 열 칸을 밝힌다
                self.assertTrue(any(r["owner"] == who and abs(r["x"] / 32 - d["map"]["center"][0]) <= 3 and abs(r["y"] / 32 - d["map"]["center"][1]) <= 3 for r in eyes), (name, who))
            for r in eyes:
                self.assertTrue(any(x - 1 <= r["x"] / 32 <= x + w + 1 and y - 1 <= r["y"] / 32 <= y + h + 1 for x, y, w, h in boxes), (name, r["x"] / 32, r["y"] / 32))


class Drive(unittest.TestCase):
    """부대를 모는 법(rules.drive): 베슬, 공격 비콘, 손으로만."""

    @classmethod
    def setUpClass(cls):
        cls.path = make("vessel", load(VESSEL))
        cls.text = trigger_text(cls.path)
        cls.troops = {s["unit"] for s in load(VESSEL)["units"]["squads"].values()}

    def drive(self, humans=(1, 2, 3), falls=None, **kw):
        seen = {}
        got = T.run(self.text, "Protoss Gateway", 8, list(humans), 6, falls or {}, seen=seen, vessel="Terran Science Vessel", **{"minutes": 1.5, **kw})
        return got, seen

    def test_examples_and_choices(self):
        self.assertEqual(problems(load(VESSEL)), [])
        at = lambda change, path=VESSEL: [p for _, p, _ in problems(load(path, change))]
        self.assertIn("rules.drive", at(lambda d: d["rules"].update(drive="베슬")))
        self.assertIn("units.leader", at(lambda d: d["units"].pop("leader")))
        self.assertIn("units.leader", at(lambda d: d["rules"].update(drive="hand")))
        self.assertIn("units.leader.unit", at(lambda d: d["units"]["leader"].update(unit="Zerg Egg")))
        self.assertIn("units.leader.spell", at(lambda d: d["units"]["leader"].update(spell="emp")))
        self.assertIn("map.booths.attack", at(lambda d: (d["rules"].pop("drive"), d["units"].pop("leader"))))     # 안 적으면 공격 비콘이다
        self.assertIn("rules.computer.guard", at(lambda d: d["rules"]["computer"].update(guard=5)))             # 베슬 다섯만으로 컴퓨터가 묶인다
        self.assertIn("text.intro", at(lambda d: d["text"].update(intro="싸우세요. {core} 파괴 = 탈락")))
        d = team_play()
        d["rules"]["drive"] = "hand"
        self.assertIn("options.teams", [p for _, p, _ in problems(d)])

    def test_other_bloods_are_told_and_not_refused(self):
        def put(d):
            d["rules"]["drive"] = "leader"
            d["units"]["leader"] = {"unit": "Magellan (Science Vessel)", "name": "베슬"}
            d["text"]["intro"] = "{leader}을 끌면 부대가 따라옵니다"
            d["text"]["objectives"] += " {leader}"
        d = load(SKY, put)
        self.assertEqual(problems(d), [])
        self.assertTrue([n for n in D.notes(d) if "진화 블러드에서 쓰는" in n])
        self.assertFalse([n for n in D.notes(load(VESSEL)) if "진화 블러드에서 쓰는" in n])
        self.assertIn('"Magellan (Science Vessel)"', R.triggers(D.dress(d)))

    def test_troops_follow_the_vessel_of_their_owner(self):
        """배운 맵과 같이 51프레임마다 모든 기본 유닛이 제 베슬이 있는 곳으로 어택땅 한다."""
        got, seen = self.drive()
        for p in (1, 2, 3):
            mine = [o for o in seen["orders"] if o[0] == p]
            self.assertEqual({(a, to, where) for _, _, a, to, where, _ in mine}, {("Anywhere", f"drive {p}", f"베슬 {p}")})
            when = sorted({at for *_, at in mine})
            self.assertEqual({o[1] for o in mine}, self.troops)
            gaps = [b - a for a, b in zip(when, when[1:])]
            self.assertAlmostEqual(sum(gaps) / len(gaps), 51 / 23.81, delta=.1)
            self.assertEqual(len(mine), len(when) * len(self.troops))
        self.assertIn(", attack)", next(r for r in self.text.split("\n") if '"drive 1", ' in r and "Order(" in r))

    def test_no_orders_after_a_player_is_out(self):
        """탈락하거나 나간 뒤에는 명령이 없다. 로케이션이 맵 한가운데로 튀어 부대가 그리로 가는 일도 없다."""
        for how in ({"falls": {2: 30}}, {"leave": {2: 30}}):
            got, seen = self.drive(**how)
            late = [o for o in seen["orders"] if o[0] == 2 and o[-1] > 30.1]
            self.assertEqual(late, [], how)
            self.assertNotIn("맵 한가운데", {where for *_, where, _ in seen["orders"]})
            self.assertTrue([o for o in seen["orders"] if o[0] == 1 and o[-1] > 60])
        got, seen = self.drive(humans=(1,))                       # 빈자리의 부대는 없다
        self.assertEqual({o[0] for o in seen["orders"] if o[3].startswith("drive")}, {1})

    def test_one_unhurt_vessel_each_and_no_attack_beacons(self):
        d, rows = load(VESSEL), R.scmap.Cli(self.path).units()
        mine = [r for r in rows if r["type_name"] == "Terran Science Vessel"]
        self.assertEqual(sorted(r["owner"] for r in mine), [1, 2, 3, 4, 5])
        raw, body = read(self.path)
        state = {raw[at + 16] + 1: struct.unpack_from("<H", raw, at + 26)[0] for at in range(body["UNIT"], body["UNIT"] + 36 * len(rows), 36)
                 if struct.unpack_from("<H", raw, at + 8)[0] == 9}
        self.assertTrue(all(v & 16 for v in state.values()), state)     # 무적
        self.assertFalse([r for r in rows if r["type_name"] in ("Terran Beacon", "Terran Flag Beacon")])
        self.assertNotIn('"aim ', self.text)
        self.assertNotIn('"pen ', self.text)
        for p, row in zip((1, 2, 3, 4, 5), sorted(mine, key=lambda r: r["owner"])):
            x, y = d["map"]["rooms"][p - 1]
            self.assertAlmostEqual(((row["x"] / 32 - x) ** 2 + (row["y"] / 32 - y) ** 2) ** .5, 6, delta=.1)     # 집 앞
        for offset in (24, 25):                                          # 베슬의 기술 하나만 열린다
            self.assertEqual([n for n in range(44) if raw[body["PTEx"] + offset * 44 + n]], [6])

    def test_by_hand(self):
        d = load(VESSEL, lambda d: (d["rules"].update(drive="hand"), d["units"].pop("leader"),
                                    d["text"].update({k: d["text"][k].replace("{leader}", "유닛") for k in ("intro", "objectives")},
                                                     briefing=[b.replace("{leader}", "유닛") for b in d["text"]["briefing"]])))
        self.assertEqual(problems(d), [])
        text = R.triggers(D.dress(d))
        self.assertNotIn("Move Location", text)
        self.assertEqual({h for h in re.findall(r'Trigger\("Player (\d)"\)\{(?:(?!Trigger\().)*?Order\(', text, re.S)}, {"6", "7", "8"})     # 컴퓨터만


class Units(unittest.TestCase):
    """유닛은 이름으로 막지 않는다. 게임이 막는 것과 놀이가 안 되는 것만 막고, 챙길 것은 레시피가 챙긴다."""

    def mixed(self, d):
        """숨는 유닛, 탄을 쏘는 유닛, 자폭, 마법, 드론이 짓는 건물을 한꺼번에."""
        u, names = d["units"], d["text"]["building_names"]
        u["squads"]["근접"].update(unit="Protoss Dark Templar", name="다크")
        u["squads"]["화염"].update(unit="Protoss Reaver", name="리버", damage=60)
        u["squads"]["기동"].update(unit="Infested Terran", name="자폭병", damage=200)
        u["heroes"]["일꾼"].update(unit="Zerg Drone", name="드론")
        u["heroes"]["대포"].update(unit="Gantrithor (Carrier)", name="캐리어")
        u["heroes"]["가시"].update(unit="Zerg Lurker", name="러커")
        u["heroes"]["이빨"].update(unit="Terran Medic", name="메딕", energy=True)
        u["heroes"]["이빨"].pop("damage"), u["heroes"]["이빨"].pop("bonus")
        u["core"].update(unit="Terran Supply Depot", name="서플라이")
        u["chooser"].update(unit="Terran Ghost", name="고스트")
        u["depot"]["unit"] = "Zerg Hatchery"
        u["build"] = [{"unit": "Zerg Sunken Colony", "name": "성큰", "ore": 175, "hp": 900, "armor": 4, "damage": 50},
                      {"unit": "Zerg Spore Colony", "name": "스포어", "ore": 125, "hp": 700, "armor": 3, "damage": 20}]
        names.update({"Zerg Hatchery": "해처리", "Zerg Spawning Pool": "스포닝 풀", "Zerg Creep Colony": "크립 콜로니"})
        d["rules"]["computer"]["guard"] = 8
        d["map"].update(yard=[1, 1, 20, 96])
        d["map"]["booths"]["attack"] = [17, 114]

    def test_every_role_takes_other_units(self):
        d = load(LAKE, self.mixed)
        path = make("mixed-units", d)
        cli = R.scmap.Cli(path)
        rows, text = cli.units(), trigger_text(path)
        own = lambda name: sorted(r["owner"] for r in rows if r["type_name"] == name)
        self.assertEqual(own("Terran Supply Depot"), list(range(1, 9)))
        self.assertEqual(own("Zerg Hatchery"), [1, 2, 3, 4, 5])
        self.assertEqual(own("Protoss Observer"), list(range(1, 9)))            # 숨는 유닛이 있으면 모두 탐지 유닛을 받는다
        self.assertEqual(own("Zerg Spawning Pool"), [1, 2, 3, 4, 5])
        self.assertEqual(own("Protoss Nexus"), [])
        for unit in ("Protoss Dark Templar", "Protoss Reaver", "Infested Terran"):
            self.assertRegex(text, rf'Create Unit\("Current Player", "{unit}"')
        for unit in ("Protoss Reaver", "Gantrithor (Carrier)"):
            self.assertIn(f'Modify Unit Hanger Count("Current Player", "{unit}"', text)
        self.assertIn('Order("Current Player", "Protoss Observer", "field"', text)
        raw, at = read(path)
        ids = {row["name"]: int(n) for n, row in STATS.items()}
        can = {n for n in range(228) if raw[at["PUNI"] + 12 * 228 + n]}
        self.assertEqual(can, {ids[n] for n in ("Zerg Creep Colony", "Zerg Sunken Colony", "Zerg Spore Colony", "Protoss Scarab", "Protoss Interceptor")})
        ore = lambda n: struct.unpack_from("<H", raw, at["UNIx"] + R.ORE + 2 * ids[n])[0]
        self.assertEqual([ore("Zerg Creep Colony") + ore(n) for n in ("Zerg Sunken Colony", "Zerg Spore Colony")], [175, 125])       # 둘을 더하면 설계의 값
        self.assertEqual([n for n in range(44) if raw[at["PTEx"] + 24 * 44 + n] and n in (11, 24, 30, 34)], [11, 24, 30, 34])
        for name in {u for _, u in re.findall(r'(Set )?Deaths\("[^"]+", "([^"]+)"', text)}:
            self.assertNotIn(name, {r["type_name"] for r in rows} | {"Zerg Sunken Colony", "Zerg Spore Colony", "Zerg Creep Colony"})
        got = {p: r for p, (r, _) in T.run(text, "Terran Supply Depot", 8, [1, 2], 6, {p: 20 + 5 * p for p in range(2, 9)}, minutes=3).items()}
        self.assertEqual(got, {1: "Victory", 2: "Defeat"})
        self.assertTrue([n for n in D.notes(D.dress(d)) if "게임에서 확인하세요" in n])
        world = M.World(d, STATS, R.sketch(d).walks())
        kills = M.Game(world, 3, range(1, 9), {t: {"go": "center"} for t in range(1, 9)}, {t: r for t, r in enumerate(list(d["units"]["squads"]) * 1, 1)})
        while kills.now < 240:
            kills.step()
        self.assertTrue(all(kills.kills.values()), kills.kills)                 # 어느 유닛을 받아도 킬을 한다

    def test_a_walking_leader(self):
        def change(d):
            d["units"]["leader"].update(unit="Fenix (Zealot)", name="피닉스")
            d["units"]["leader"].pop("spell", None)
            d["units"]["core"].update(unit="Zerg Spawning Pool", name="스포닝 풀")
        path = make("walker", load(VESSEL, change))
        raw, at = read(path)
        self.assertEqual(sorted(r["owner"] for r in R.scmap.Cli(path).units() if r["type_name"] == "Fenix (Zealot)"), [1, 2, 3, 4, 5])
        gun = D.guns_of(STATS, 77)[0]
        self.assertEqual(struct.unpack_from("<H", raw, at["UNIx"] + R.GUN + 2 * gun)[0], 0)      # 다치지 않는 유닛은 때려도 안 아프다
        seen = {}
        T.run(trigger_text(path), "Zerg Spawning Pool", 8, [1, 2], 6, {}, minutes=1, seen=seen, vessel="Fenix (Zealot)")
        self.assertEqual({where for p, *_, where, _ in seen["orders"] if p == 2}, {"베슬 2"})

    def test_old_names_still_work(self):
        """units.vessel, rules.drive 의 vessel, {vessel} 로 적은 설계도 같은 맵이 된다."""
        def back(node):
            if isinstance(node, dict):
                return {("vessel" if k == "leader" else k): back(v) for k, v in node.items()}
            return [back(v) for v in node] if isinstance(node, list) else "vessel" if node == "leader" else node.replace("{leader}", "{vessel}") if isinstance(node, str) else node
        new, old = load(VESSEL), back(load(VESSEL))
        self.assertIn("vessel", old["units"])
        self.assertEqual(problems(old), [])
        self.assertEqual(R.triggers(D.dress(old)), R.triggers(D.dress(new)))
        self.assertEqual(R.briefing(D.dress(old)), R.briefing(D.dress(new)))

    def test_still_refused(self):
        at = lambda change, path=LAKE: [p for _, p, _ in problems(load(path, change))]
        put = lambda part, role, unit, **more: lambda d: (d["units"][part][role] if role else d["units"][part]).update(unit=unit, **more)
        for unit in ("Terran Barracks", "Terran Comsat Station", "Terran Refinery", "Terran Beacon", "Terran Marine"):
            self.assertIn("units.core.unit", at(put("core", None, unit)), unit)
        for unit in ("Terran Civilian", "Zerg Lurker", "Zerg Broodling", "Protoss Photon Cannon", "Terran Medic"):
            self.assertIn("units.squads.근접.unit", at(put("squads", "근접", unit)), unit)
        for unit in ("Kakaru (Twilight Critter)", "Terran Wraith", "Zerg Hatchery"):
            self.assertIn("units.chooser.unit", at(put("chooser", None, unit)), unit)
        self.assertIn("units.depot.unit", at(put("depot", None, "Protoss Gateway")))
        self.assertIn("units.leader.unit", at(put("leader", None, "Zerg Zergling"), VESSEL))                   # 나오는 유닛과 같다
        self.assertIn("units.leader.spell", at(put("leader", None, "Zerg Overlord", spell="matrix"), VESSEL))
        self.assertIn("units.detector.unit", at(lambda d: d["units"].update(detector={"unit": "Terran Dropship"})))
        self.assertIn("units.heroes.이빨.damage", at(lambda d: d["units"]["heroes"]["이빨"].pop("damage")))
        build = lambda *units: lambda d: d["units"].update(build=[{"unit": u, "name": u[:20], "ore": 100, "hp": 500, "armor": 1, **({"damage": 20} if u in ("Zerg Sunken Colony", "Protoss Photon Cannon") else {})} for u in units])
        self.assertIn("units.build[1].unit", at(build("Terran Refinery")))
        self.assertIn("units.build[1].unit", at(build("Terran Bunker")))                                     # SCV 를 얻을 길이 없고 지키는 건물이다
        self.assertIn("units.build", at(build("Protoss Photon Cannon")))                                     # 파일런이 없다
        drone = lambda d: (d["units"]["heroes"]["일꾼"].update(unit="Zerg Drone"), build("Zerg Sunken Colony")(d))
        self.assertIn("units.depot.unit", at(drone))                                                          # 크립이 없다
        self.assertIn("rules.computer.guard", at(put("squads", "근접", "Protoss Dark Templar")))

    def test_a_cell_saved_under_another_number_stops_the_map(self):
        """CLI 는 Unused Zerg Building 2(153번)를 145번으로 저장한다. 그런 칸이 있으면 맵을 만들지 않는다."""
        self.assertEqual(len({*D.SLOTS.values()}), len(D.SLOTS))
        wrong = {**D.SLOTS, "steps": "Unused Zerg Building 2"}
        with unittest.mock.patch.object(R, "SLOTS", wrong), self.assertRaises(D.Refused) as e:
            make("bad-cell", load(CLOCK))
        self.assertIn("Unused Zerg Building 2", [at for _, at, _ in e.exception.problems])
        self.assertFalse(os.path.exists(os.path.join(TMP.name, "bad-cell.scx")))

    def test_every_spare_cell_is_real(self):
        """쓰는 칸과 대신 쓰는 칸이 저장한 맵에서도 그 번호여야 한다."""
        path, cells = make("spares", load(CLOCK)), [*D.SPARES, *G.SLOT.values()]
        cli = R.scmap.Cli(path)
        cli.apply_triggers(R.scmap.TRIGGER_SEP.join(R.trig(["Player 1"], ["Always()"], [f'Set Deaths("Player 1", "{n}", Set To, 1)']) for n in cells))
        raw, at = read(path)
        ids = {row["name"]: int(n) for n, row in STATS.items()}
        self.assertEqual([struct.unpack_from("<H", raw, at["TRIG"] + 2400 * i + 320 + 24)[0] for i in range(len(cells))], [ids[n] for n in cells])
        self.assertFalse({*D.SPARES} & {*G.SLOT.values()})


class Rivals(unittest.TestCase):
    """컴퓨터가 없는 판(players.computers 0). 어느 자리가 비거나 나가도 돌아야 한다."""

    @classmethod
    def setUpClass(cls):
        cls.text = trigger_text(make("people", load(PEOPLE)))
        cls.goal = load(PEOPLE)["rules"]["goal"]

    def go(self, humans, falls=None, seen=None, text=None, core="Terran Bunker", minutes=4, **k):
        got = T.run(text or self.text, core, 8, humans, 9, falls or {}, minutes=minutes, seen=seen, **k)
        return {p: r for p, (r, _) in got.items()}

    def test_format(self):
        at = lambda change, path=PEOPLE: [p for _, p, _ in problems(load(path, change))]
        self.assertEqual(at(None), [])
        self.assertIn("rules.computer", at(lambda d: d["rules"].update(computer={"think": 30, "rush": 8, "guard": 3})))
        self.assertIn("play.level", at(lambda d: d["play"].update(level="보통")))
        self.assertIn("play.people", at(lambda d: d["play"].update(people=1)))
        self.assertIn("text.alone", at(lambda d: d["text"].pop("alone")))
        self.assertIn("text.description", at(lambda d: d["text"].update(description="먼저 {goal}킬")))
        self.assertIn("rules.computer", at(lambda d: d["rules"].pop("computer"), LAKE))
        self.assertIn("play.level", at(lambda d: d["play"].update(level="사람끼리"), LAKE))
        self.assertIn("text.computers", at(lambda d: d["text"].pop("computers"), LAKE))
        self.assertIn("options.teams", [p for _, p, _ in problems(team_play(path=PEOPLE))])

    def test_nothing_rests_on_one_seat(self):
        """판 전체의 값이 어느 한 자리에 있으면 그 자리가 비었을 때 멈춘다. 남의 칸에 적는 것은 살아 있는지와 탈락뿐이다."""
        wrote = {u for _, u in re.findall(r'Set Deaths\("Player (\d+)", "([^"]+)"', self.text)}
        self.assertLessEqual(wrote, {D.SLOTS[n] for n in ("on", "bye")})
        self.assertNotIn(D.SLOTS["over"], self.text)
        for n in range(1, 9):
            self.assertRegex(self.text, rf'Trigger\("Player {n}"\){{\nConditions:\n\tAlways\(\);\n\nActions:\n\tWait\(0\)')   # 저마다 하이퍼 트리거를 돈다

    def test_first_to_the_goal(self):
        for humans in ([1, 2], [3, 8], [2, 5, 7], [1, 2, 3, 4, 5, 6, 7, 8]):
            for best in humans:
                want = {p: "Victory" if p == best else "Defeat" for p in humans}
                self.assertEqual(self.go(humans, kills={p: self.goal if p == best else 300 for p in humans}, minutes=2), want, humans)

    def test_last_one_standing(self):
        for humans in ([1, 2], [7, 8], [1, 4, 8], [1, 2, 3, 4, 5, 6, 7, 8]):
            for last in humans:
                falls = {p: 40 + 10 * i for i, p in enumerate(q for q in humans if q != last)}
                self.assertEqual(self.go(humans, falls), {p: "Victory" if p == last else "Defeat" for p in humans}, (humans, last))

    def test_anyone_may_leave(self):
        for first in (1, 4, 8):
            rest = [p for p in (1, 4, 8) if p != first]
            got = self.go([1, 4, 8], leave={first: 30}, kills={rest[0]: [(60, self.goal)]})                     # 나간 뒤에 목표를 채운다
            self.assertEqual(got, {first: "Left", rest[0]: "Victory", rest[1]: "Defeat"})
            got = self.go([1, 4, 8], leave={first: 30, rest[1]: 50})                                            # 모두 나가고 혼자 남는다
            self.assertEqual(got, {first: "Left", rest[1]: "Left", rest[0]: "Victory"})
        self.assertEqual(self.go([2, 3], {2: 40, 3: 40}), {2: "Defeat", 3: "Defeat"})                            # 한꺼번에 부서져도 끝난다

    def test_alone_nothing_ends(self):
        seen = {}
        self.assertEqual(self.go([5], seen=seen, minutes=1), {})
        self.assertEqual(sum("혼자 들어왔습니다" in s for _, s, _ in seen["says"]), 1)
        self.assertTrue([u for p, u, *_ in seen["made"] if p == 5])
        self.go([5, 6], seen=seen, minutes=1)
        self.assertFalse([s for _, s, _ in seen["says"] if "혼자 들어왔습니다" in s])

    def test_same_pace_whoever_is_here(self):
        count = []
        for humans in ([1, 2], [6, 8], [1, 2, 3, 4, 5, 6, 7, 8]):
            seen = {}
            self.go(humans, seen=seen, minutes=1.5)
            count.append(sum(w.startswith("base") for p, _, _, w, _ in seen["made"] if p == humans[-1]))
        self.assertLessEqual(max(count) - min(count), 1)

    def test_last_one_knocked_out_is_not_told_of_kills(self):
        seen = {}
        self.go([1, 2], {2: 40}, seen=seen)
        says = [s for p, s, _ in seen["says"] if p == 2]
        self.assertTrue([s for s in says if "탈락!" in s])
        self.assertFalse([s for s in says if "먼저" in s and "킬 했습니다" in s])

    def test_the_same_with_computers(self):
        """컴퓨터가 있는 판도 마지막에 떨어진 사람에게 킬이나 시간으로 졌다는 글을 띄우지 않는다. 킬로 졌을 때는 띄운다."""
        for path in (LAKE, FROST, EVOLVE, VESSEL, CLOCK):
            d = load(path)
            humans, seats = d["players"]["humans"], (d["players"]["humans"] + d["players"]["computers"])
            text, lost = R.triggers(D.dress(d)), [d["text"][k].format(**D.values(d)) for k in ("lost", "lost_time") if k in d["text"]]
            go = lambda **k: {p: r for p, (r, _) in T.run(text, d["units"]["core"]["unit"], seats, [1, 2], humans + 1, minutes=3, vessel=d["units"].get("leader", {}).get("unit", ""), **k).items()}
            told = lambda seen: [s for p, s, _ in seen["says"] if p == 2 and any(R.esc(x) in s for x in lost)]
            seen = {}
            self.assertEqual(go(falls={p: 30 + 5 * p for p in range(2, seats + 1) if p != 2} | {2: 90}, seen=seen), {1: "Victory", 2: "Defeat"}, path)
            self.assertFalse(told(seen), path)
            if "goal" in d["rules"]:
                seen = {}
                self.assertEqual(go(falls={}, kills={1: d["rules"]["goal"]}, seen=seen), {1: "Victory", 2: "Defeat"}, path)
                self.assertEqual(len(told(seen)), 1, path)

    def test_other_bloods_without_computers(self):
        """시간으로 끝나는 판과 지킬 건물이 없는 판도 컴퓨터 없이 돈다."""
        def no_bots(d):
            d["players"].update(humans=8, computers=0)
            d["play"].update(level="사람끼리", people=2)
            d["rules"].pop("computer")
            d["text"].update(alone="혼자입니다.", won_last="끝까지 남았습니다.", description=d["text"]["description"] + " 2~{humans}명")
            d["map"].pop("yard", None)
            d["map"].update(yard_why="시험이라서")
        clock, sky = load(CLOCK, lambda d: no_bots(d)), load(SKY, lambda d: no_bots(d))
        for d in (clock, sky):
            self.assertEqual([x for x in problems(d) if x[1] != "map.yard_why"], [])
        text, d = R.triggers(D.dress(clock)), clock["rules"]["minutes"] * .672
        go = lambda humans, **k: {p: r for p, (r, _) in T.run(text, "Protoss Pylon", 8, humans, 9, k.pop("falls", {}), minutes=d + .5, **k).items()}
        self.assertEqual(go([1, 4], kills={1: 50, 4: 80}), {1: "Defeat", 4: "Victory"})
        self.assertEqual(go([1, 2, 4], kills={1: 50, 2: 700, 4: 900}, leave={4: 200}), {1: "Defeat", 2: "Victory", 4: "Left"})
        self.assertEqual(go([1, 2, 3], kills={1: 5, 2: 70}, falls={3: 90}), {1: "Defeat", 2: "Victory", 3: "Defeat"})
        text = R.triggers(D.dress(sky))
        go = lambda humans, **k: {p: r for p, (r, _) in T.run(text, "", 8, humans, 9, {}, minutes=2, **k).items()}
        self.assertEqual(go([2, 7], kills={7: sky["rules"]["goal"]}), {2: "Defeat", 7: "Victory"})
        self.assertEqual(go([2, 7], leave={7: 40}), {2: "Victory", 7: "Left"})
        self.assertEqual(go([2, 7]), {})


class Upgrades(unittest.TestCase):
    """업그레이드는 설계가 고른다. 넣을지, 무엇을, 몇 단계에서 몇 단계까지, 얼마에, 얼마 동안."""

    def rows(self, up, path=CLOCK, **more):
        d = load(path, lambda d: d["rules"].update(upgrade=up, **more) if up else d["rules"].pop("upgrade"))
        ids, wrong = D.check(d, STATS)
        return d, ids, [p for _, p, _ in wrong]

    def saved(self, name, d, n):
        """저장한 맵에 적힌 (시작, 최대, 첫 값, 오르는 값, 프레임)."""
        make(name, d)
        raw, at = R.read_chk(R.scmap.Cli(os.path.join(TMP.name, name + ".scx")))
        word = lambda k: int.from_bytes(raw[at["UPGx"] + 62 + k * 122 + 2 * n:][:2], "little")
        return raw[at["PUPx"] + 25 * 61 + n], raw[at["PUPx"] + 24 * 61 + n], word(0), word(1), word(4)

    def test_default_is_zero_to_255(self):
        d, ids, wrong = self.rows({"ore": 100, "step": 25})
        d["text"]["building_names"]["Zerg Hive"] = "2단계부터 필요한 건물"
        self.assertEqual(problems(d), [])
        self.assertEqual(D.yard_items(d, STATS, ids), ["Zerg Evolution Chamber", "Zerg Hive"])                    # 2, 3단계의 요구 건물을 함께 놓는다
        self.assertEqual(self.saved("up0", d, 10), (0, 255, 100, 25, 24))

    def test_other_levels_need_a_reason(self):
        up = {"ore": 100, "step": 10, "start": 5, "max": 20, "seconds": 30}
        self.assertIn("rules.upgrade.why", self.rows(up)[2])
        d, ids, wrong = self.rows({**up, "why": "사용자가 20까지만이라고 했다"})
        self.assertEqual((wrong, D.yard_items(d, STATS, ids)), ([], ["Zerg Evolution Chamber"]))
        self.assertEqual(self.saved("up5", d, 10), (5, 20, 50, 10, 714))
        for bad, at in (({"start": 20}, "rules.upgrade"), ({"step": 30}, "rules.upgrade.ore"), ({"ore": 20000, "step": 500, "start": 0, "max": 255}, "rules.upgrade.step")):
            self.assertIn(at, self.rows({**up, "why": "시험이라서 적는다", **bad})[2])

    def test_pick_which(self):
        d, ids, _ = self.rows({"ore": 100, "step": 5, "kinds": ["attack"]})
        self.assertEqual(sorted(D.upgrade_rows(d, STATS, ids)), [10, 11])
        d, ids, _ = self.rows({"ore": 100, "step": 5, "each": {"Zerg Missile Attacks": {"off": True}, "Zerg Carapace": {"ore": 300, "step": 0}}})
        got = D.upgrade_rows(d, STATS, ids)
        self.assertEqual((sorted(got), got[3]["ore"], got[10]["ore"]), ([3, 10], 300, 100))
        self.assertIn("rules.upgrade.each.Zerg Flyer Attacks", self.rows({"ore": 100, "step": 5, "each": {"Zerg Flyer Attacks": {"ore": 50}}})[2])
        self.assertIn("rules.upgrade.each.공업", self.rows({"ore": 100, "step": 5, "each": {"공업": {"ore": 50}}})[2])

    def test_without_upgrades(self):
        d, ids, wrong = self.rows(None)
        self.assertEqual((wrong, D.yard_items(d, STATS, ids)), ([], []))
        d["map"].pop("yard")
        self.assertEqual(problems(d), [])
        d, ids, wrong = self.rows(None, LAKE)                                                                      # 캐논을 지으려면 포지는 있어야 한다
        self.assertEqual((wrong, D.yard_items(d, STATS, ids)), ([], ["Protoss Forge", "Protoss Pylon"]))

    def test_speed_and_range(self):
        for value, want in (("done", 1), ("off", 0)):
            d, _, wrong = self.rows(load(CLOCK)["rules"]["upgrade"], boosts=value)
            self.assertEqual(wrong, [])
            make("boost" + value, d)
            raw, at = R.read_chk(R.scmap.Cli(os.path.join(TMP.name, f"boost{value}.scx")))
            self.assertEqual((raw[at["PUPx"] + 24 * 61 + 27], raw[at["PUPx"] + 25 * 61 + 27]), (want, want))      # 저글링 속업
        self.assertIn("rules.boosts", self.rows(load(CLOCK)["rules"]["upgrade"], boosts="half")[2])


class Terrain(unittest.TestCase):
    def refuse(self, at, change, path=LAKE, keep=False):
        name = "bad" + at
        with self.assertRaises(D.Refused) as e:
            make(name, load(path, change), keep=keep)
        self.assertIn(at, [p for _, p, _ in e.exception.problems], str(e.exception))
        self.assertFalse(os.path.exists(os.path.join(TMP.name, name + ".scx")))
        return os.path.join(TMP.name, name + "-거절됨-쓰지마세요.scx")

    def test_cut_path(self):
        kept = self.refuse("map.rooms[2]", lambda d: d["map"]["ground"].append(
            {"shape": "box", "at": [82, 28], "size": [40, 9], "terrain": None}), keep=True)
        self.assertTrue(os.path.exists(kept), "--keep 이면 볼 맵을 남긴다")

    def test_unequal_distance(self):
        self.refuse("map.rooms", lambda d: d["map"]["rooms"].__setitem__(0, [62, 28]))

    def test_floor_that_cannot_hold_buildings(self):
        self.refuse("map.floor", lambda d: d["map"].update(floor="Ruins"))

    def test_cliff_terrain_shuts_the_room(self):
        def change(d):
            d["map"]["layers"].append("Raised Jungle")
            d["map"]["ground"].append({"each": "room", "shape": "ellipse", "at": [0, 0], "size": [6, 6],
                                       "terrain": "Raised Jungle"})
        self.refuse("map.rooms[1]", change)

    def test_unknown_terrain(self):
        self.refuse("map.layers[2]", lambda d: d["map"].update(layers=["Dirt", "Snow", "Mud", "Jungle", "Ruins"]))


class TeamsFormat(unittest.TestCase):
    """선택 항목 팀전. 안 적으면 없는 것과 같고, 틀린 값은 그 칸의 이름으로 거절한다."""

    def refuse(self, at, change, path=LAKE):
        self.assertIn(at, [p for _, p, _ in problems(team_play(change, path))])

    def test_off_is_the_same_map(self):
        for path in (LAKE, FROST):
            plain, empty = load(path), load(path, lambda d: d.update(options={}))
            self.assertEqual(problems(empty), [])
            self.assertEqual(R.triggers(plain), R.triggers(empty))
            self.assertEqual(R.briefing(plain), R.briefing(empty))
            for name in G.MORE.values():
                self.assertNotIn(f'"{name}"', R.triggers(plain))

    def test_examples_pass(self):
        self.assertEqual(problems(team_play()), [])
        self.assertEqual(problems(team_play(three_teams, FROST)), [])

    def test_wrong_seats(self):
        at, seats = "options.teams.sides", lambda *rows: lambda t: [s.update(seats=r) for s, r in zip(t["sides"], rows)]
        self.refuse(at + "[2].seats", seats([1, 2, 5, 6], [3, 4, 6, 8]))          # 두 팀에 든 자리
        self.refuse(at, seats([1, 2, 5, 6], [3, 4, 7]))                           # 빠진 자리
        self.refuse(at + "[1].seats", seats([1, 2, 3, 4], [5, 6, 7, 8]))          # 컴퓨터가 없는 팀
        self.refuse(at, seats([1, 7, 8], [2, 3, 4, 5, 6]))                        # 인원 차이
        self.refuse(at, lambda t: t["sides"][1].update(name=t["sides"][0]["name"]))
        self.refuse(at, lambda t: t["sides"].pop())

    def test_wrong_values(self):
        self.refuse("options.teams.kills", lambda t: t.update(kills="all"))
        self.refuse("options.teams.goal", lambda t: t.update(goal=1930))
        self.refuse("options.teams.goal", lambda t: t.update(goal=600))
        self.refuse("options.teams.rush", lambda t: t.update(rush=17))
        self.refuse("options.teams.cap", lambda t: t.update(cap=200))
        self.refuse("options.teams.seconds", lambda t: t.update(seconds="2"))
        self.refuse("options.teams.text.board_team", lambda t: t["text"].pop("board_team"))
        self.refuse("options.teams.text.lost_all", lambda t: t["text"].pop("lost_all"))
        self.refuse("options.teams.text.help", lambda t: t["text"].update(help="팀원이 공격받습니다"))
        self.refuse("options.teams.text.objectives", lambda t: t["text"].update(objectives="{goal} {core} {every} {recipes}"))
        d = load()
        d["options"] = {"team": {}}
        self.assertIn("options.team", [p for _, p, _ in problems(d)])

    def test_one_computer_cannot_hold_more_rooms_than_kinds(self):
        d = team_play()
        d["units"]["squads"] = dict(list(d["units"]["squads"].items())[:3])
        self.assertIn("units.squads", [p for _, p, _ in problems(d)])

    def test_counters_step_aside_for_extras(self):
        """더 놓는 유닛이 숫자를 적는 칸이면 그 칸만 옮긴다. 그 유닛의 죽음을 세는 더 얹은 트리거는 그대로 둔다."""
        for d, unit in ((load(), D.SLOTS["think"]), (team_play(), D.SLOTS["think"]), (team_play(), G.MORE["home"])):
            d = D.dress(d)
            plain, moved = R.triggers(d), R.triggers(d, [unit])
            new = D.dodge(d, [unit])[unit]
            self.assertIn(f'", "{unit}"', plain)
            self.assertNotIn(f'", "{unit}"', moved)
            self.assertEqual(moved.replace(new, unit), plain)


class TeamsMap(unittest.TestCase):
    """켠 맵에서 읽은 트리거를 돌려 본다. 1, 2, 5, 6번과 3, 4, 7, 8번이 한 팀씩이고 컴퓨터는 6, 7, 8번이다."""

    @classmethod
    def setUpClass(cls):
        cls.path = make("teams", team_play())
        cls.text = trigger_text(cls.path)
        cls.three = trigger_text(make("three", team_play(three_teams, FROST)))

    def run_map(self, humans, **k):
        got, seen = T.run_teams(self.text, "Terran Bunker", 8, humans, 6, **k)
        return {p: r for p, (r, _) in got.items()}, got, seen

    def test_allied_from_the_start(self):
        raw, body = read(self.path)
        self.assertEqual(list(raw[body["FORC"]:body["FORC"] + 8]), [0, 0, 1, 1] * 2)
        self.assertEqual([raw[body["FORC"] + 16 + s] & 15 for s in (0, 1)], [0b1110] * 2)

    def test_all_text_comes_from_the_design(self):
        """뼈대의 글과 팀전의 글에 모두 표시를 붙이면 표시 없는 한글이 맵에 하나도 없어야 한다."""
        d = team_play()
        marked = lambda v: [MARK + x for x in v] if isinstance(v, list) else \
            {k: MARK + x for k, x in v.items()} if isinstance(v, dict) else MARK + v
        for table in (d["text"], d["options"]["teams"]["text"]):
            table.update({slot: marked(v) for slot, v in table.items()})
        for spec in [*D.named(d["units"]).values(), *d["units"]["build"], *d["options"]["teams"]["sides"]]:
            spec["name"] = MARK + spec["name"]
        for item in d["rules"]["shop"]:
            item.update(pad=MARK + item["pad"], done=MARK + item["done"])
        limits = D.FORMAT, G.FORMAT
        D.FORMAT, G.FORMAT = ([(p, k, lo, hi + 9 if k.startswith("글") else hi, u, n) for p, k, lo, hi, u, n in f] for f in limits)
        try:
            shown = [s for s in strings(make("teams-mark", d)) if re.search("[가-힣]", s)]
        finally:
            D.FORMAT, G.FORMAT = limits
        self.assertGreater(len(shown), 60)
        self.assertEqual([s for s in shown if MARK not in s], [])

    def test_computers_know_the_ground_they_build_on(self):
        """게임은 주인이 안 가 본 땅에 건물을 안 세운다. 컴퓨터의 가리개는 걷고 사람의 것은 그대로 둔다."""
        for name, d in (("teams", team_play()), ("three", team_play(three_teams, FROST))):
            raw, at = read(os.path.join(TMP.name, name + ".scx"))
            w, h = d["map"]["size"]
            mask, humans = raw[at["MASK"]:at["MASK"] + w * h], d["players"]["humans"]
            for p in range(1, 9):
                self.assertEqual({v >> (p - 1) & 1 for v in mask}, {int(p <= humans)}, (name, p))
        for text in (self.text, self.three):        # 사람이 트리거로 세우는 건물은 없다
            core = {load()["units"]["core"]["unit"], load(FROST)["units"]["core"]["unit"]}
            for block in text.split("Trigger(")[1:]:
                if any(f'Create Unit("Current Player", "{c}"' in block for c in core):
                    self.assertTrue({int(n) for n in re.findall(r"Player (\d)", block.split("{")[0])} <= {6, 7, 8})

    def test_shared_values_sit_on_computers(self):
        """빈자리나 나간 사람의 칸에는 적히지 않는다. 남이 읽거나 쓰는 값은 컴퓨터 칸에만 둔다."""
        mine = {G.SLOT[n] for n in ("on", "bye")}       # 뛰는 사람만 켜는 값이라 0 으로 읽히면 "없음" 이 맞다
        for text, humans, seats in ((self.text, 5, 8), (self.three, 5, 8)):
            for who, unit in re.findall(r'Deaths\("Player (\d+)", "([^"]+)"', text):
                self.assertTrue(unit in mine or humans < int(who) <= seats, (who, unit))

    def test_empty_seats_are_held_by_their_team(self):
        _, _, seen = self.run_map([1, 4], minutes=.5)
        self.assertEqual({r: p for r, p in seen["rooms"].items()}, {1: 1, 2: 6, 3: 7, 4: 4, 5: 6, 6: 6, 7: 7, 8: 8})
        kinds = {s["unit"] for s in load()["units"]["squads"].values()}
        out = {}
        for p, unit, where, _ in seen["made"]:
            if where.startswith("base") and unit in kinds:
                out.setdefault(int(where[5:]), set()).add((p, unit))
        self.assertEqual({r: {p for p, _ in v} for r, v in out.items()}, {r: {p} for r, p in seen["rooms"].items()})
        self.assertTrue(all(len(v) == 1 for v in out.values()))
        self.assertEqual(len(set.union(*(out[r] for r in (2, 5, 6)))), 3)       # 맡은 방마다 다른 유닛

    def test_team_wins_together_when_the_other_side_falls(self):
        for humans in ([1], [3], [1, 2, 3, 4, 5], [1, 2, 5], [3, 4]):
            for loser in ((1, 2, 5, 6), (3, 4, 7, 8)):
                ends, got, _ = self.run_map(humans, falls={r: 15 + 3 * r for r in loser}, minutes=2)
                self.assertEqual(ends, {h: "Defeat" if h in loser else "Victory" for h in humans}, (humans, loser))
                self.assertEqual(len({when for _, when in got.values()}), 1)    # 모두 같은 바퀴

    def test_fallen_or_gone_teammates_do_not_stop_the_game(self):
        ends, *_ = self.run_map([1, 2, 3], falls={1: 15, 3: 20, 4: 25, 7: 30, 8: 35}, minutes=2)
        self.assertEqual(ends, {1: "Victory", 2: "Victory", 3: "Defeat"})       # 먼저 탈락해도 같이 이긴다
        ends, *_ = self.run_map([1, 2], falls={1: 12, 2: 13, 8: 18, 3: 21, 7: 24, 4: 27}, minutes=1)
        self.assertEqual(ends, {1: "Victory", 2: "Victory"})                    # 사람이 다 떨어지고 컴퓨터 팀원만 남아도
        ends, *_ = self.run_map([1, 2, 4], leave={1: 15}, falls={3: 20, 4: 25, 7: 30, 8: 35}, minutes=2)
        self.assertEqual(ends, {1: "Left", 2: "Victory", 4: "Defeat"})
        ends, *_ = self.run_map([1, 3], leave={3: 15}, falls={r: 20 for r in (4, 7, 8)}, minutes=2)
        self.assertEqual(ends, {1: "Victory", 3: "Left"})                       # 상대가 나가도 끝난다
        ends, *_ = self.run_map([1, 3], falls={2: 20, 5: 25, 6: 30, 4: 30, 7: 30, 8: 30}, minutes=1)
        self.assertEqual(ends, {})                                              # 하나라도 남으면 계속된다

    def test_team_kills_add_up(self):
        goal = team_play()["options"]["teams"]["goal"]
        self.assertEqual(self.run_map([1, 3], kills={1: goal // 2, 6: goal // 2})[0], {1: "Victory", 3: "Defeat"})
        self.assertEqual(self.run_map([1, 3], kills={1: goal // 2, 6: goal // 2 - 1, 3: goal - 1}, minutes=2)[0], {})
        self.assertEqual(self.run_map([1, 2, 3], kills={7: goal})[0], {1: "Defeat", 2: "Defeat", 3: "Victory"})
        # 나간 팀원의 킬도 남는다
        ends, *_ = self.run_map([1, 2, 3], kills={1: goal // 2, 2: (90, goal // 2)}, leave={1: 75}, minutes=3)
        self.assertEqual(ends, {1: "Left", 2: "Victory", 3: "Defeat"})

    def test_computers_follow_help_and_rush(self):
        def places(seen, bot):                  # 싸움터 전체에 내린 명령이 어디로 갔는지
            return [to for p, _, a, to, _ in seen["orders"] if p == bot and a == "field"]
        _, _, seen = self.run_map([1], stand={1: 4}, minutes=4)
        there = places(seen, 6)
        self.assertGreater(there.count("room 4"), .7 * len(there))              # 사람이 고른 곳으로 같이 간다
        self.assertEqual({"room 3", "room 4", "room 7", "room 8"} & set(places(seen, 7)), set())        # 제 팀은 안 친다
        _, _, seen = self.run_map([1], minutes=5)
        self.assertGreater(len(set(places(seen, 6))), 2)                        # 비콘에 아무도 없으면 스스로 고른다
        _, _, seen = self.run_map([1], raid=(2, 6), minutes=1)
        self.assertLessEqual({"room 2", "room 6"}, set(places(seen, 6)))        # 맡은 방마다 돌아와 막는다
        self.assertTrue([v for p, v, _ in seen["says"] if p == 1 and "2번 방" in v])

    def test_units_never_stop_coming(self):
        d, found = team_play(), 0
        for block in re.split(r"(?m)^(?=Trigger\()", self.text):
            for spec in d["units"]["squads"].values():
                if re.search(rf'Create Unit\("Current Player", "{re.escape(spec["unit"])}", 1, "base \d"\)', block):
                    found += 1
                    self.assertNotIn("Bring(", block)
                    self.assertNotIn("Command(", block)
                    self.assertIn("Preserve Trigger", block)
        self.assertEqual(found, len(d["units"]["squads"]) * (8 + 5))            # 방 여덟과 컴퓨터가 맡을 수 있는 빈자리 다섯

    def test_three_teams_and_one_killer(self):
        core = load(FROST)["units"]["core"]["unit"]
        run = lambda humans, **k: {p: r for p, (r, _) in T.run_teams(self.three, core, 8, humans, 6, **k)[0].items()}
        self.assertEqual(run([1, 3, 5], kills={1: 599, 6: 599}, minutes=2), {})             # 합쳐서는 안 된다
        self.assertEqual(run([1, 3, 5], kills={7: 600}), {1: "Defeat", 3: "Victory", 5: "Defeat"})
        self.assertEqual(run([1, 3], kills={8: 600}), {1: "Defeat", 3: "Defeat"})           # 사람이 적어도 목표는 같다
        # 인원수 보정(cover_goal)은 적었을 때만 켜진다. 빈방까지 맡은 컴퓨터는 그만큼 더 잡아야 한다
        text = R.triggers(D.dress(team_play(lambda t: (three_teams(t), t.update(cover_goal=True)), FROST)))
        run = lambda humans, **k: {p: r for p, (r, _) in T.run_teams(text, core, 8, humans, 6, **k)[0].items()}
        self.assertEqual(run([1, 3], kills={8: 600}, minutes=2), {})
        self.assertEqual(run([1, 3], kills={8: 1200}), {1: "Defeat", 3: "Defeat"})
        first = {1: 15, 2: 15, 6: 20}
        self.assertEqual(run([1, 3, 5], falls=first, minutes=2), {1: "Defeat"})             # 다 부서진 팀만 나간다
        self.assertEqual(run([3, 5], falls={**first, 3: 25, 4: 25, 7: 30}, minutes=2), {3: "Defeat", 5: "Victory"})


class TeamsBalance(unittest.TestCase):
    def judge(self, change, games=20):
        d = team_play(change)
        self.assertEqual(problems(d), [])
        return [p for _, p, _ in M.judge(d, STATS, R.sketch(d).walks(), games)["why"]]

    def test_bad_numbers_are_refused(self):
        self.assertIn("options.teams.goal", self.judge(lambda t: t.update(hp=5000, armor=5)))
        # 컴퓨터가 사람을 안 따르고 스스로 끝내 주면 한 가지만 되풀이해도 이긴다. 판이 적으면 우연히 지나가므로 맵을 지을 때만큼 돌린다
        self.assertIn("options.teams.sides", self.judge(lambda t: t.update(follow=0, rush=16), 100))


class GradesFormat(unittest.TestCase):
    """선택 항목 eud_grades. 안 적으면 없는 것과 같고, 게임에서 그대로 안 먹을 값은 거절한다."""

    def refuse(self, at, change, path=LAKE):
        self.assertIn("options.eud_grades." + at, [p for _, p, _ in problems(grade_play(change, path))])

    def test_off_changes_nothing(self):
        for d in (load(), load(FROST), team_play()):
            ids, _ = D.check(d, STATS)
            self.assertEqual((E.memory(d, STATS, ids), E.triggers(d, STATS, ids), E.report(d, STATS, ids)), ([], [], []))
            self.assertIs(E.tell_heroes(d, STATS, ids), d)
            self.assertNotIn("Memory", R.triggers(D.dress(d)))
        self.assertIs(D.dress(d := load()), d)

    def test_examples_pass(self):
        for d in (grade_play(), grade_play(team=True)):
            self.assertEqual(problems(d), [])
            self.assertEqual(D.dress(D.dress(d)), D.dress(d))

    def test_wrong_values(self):
        row = lambda n, **k: lambda e: e["grades"][n - 1].update(**k)
        self.refuse("grades", lambda e: e["grades"].pop())
        self.refuse("grades[1].interval", row(1, interval=50))                  # 저글링은 8프레임이라 절반이면 5 로 잘린다
        self.refuse("grades[3].interval", row(3, interval=400))
        self.refuse("grades[2]", row(2, interval=70, range=0))                  # 1등급과 거의 같다
        self.refuse("grades[2].range", row(2, range=5))                         # 드라군은 게임이 두 칸을 더해 준다
        self.refuse("grades[2].range", row(2, range=-3))
        self.refuse("grades[1].note_close", row(1, range=1))                    # 근접 영웅에게도 멀리 쏜다고 하게 된다
        self.refuse("grades[2].note_close", lambda e: (e["grades"][1].update(range=0, interval=130, note_close="그대로입니다")))
        self.refuse("text.description", lambda e: e["text"].update(description="재미있는 맵입니다."))
        self.refuse("text.objectives", lambda e: e["text"].update(objectives="등급마다 다릅니다"))
        self.refuse("text.hero", lambda e: e["text"].update(hero="{note} 입니다"))
        self.refuse("grades[1].speed", row(1, speed=120))

    def test_flames_and_blades_keep_their_reach(self):
        """화염은 제 앞만 태우고 근접은 허공을 치므로 늘리지 않는다. 뽑을 때의 글도 그렇게 나온다."""
        d = grade_play(lambda e: e["grades"][0].update(range=1, note="빨리 쏘고 한 칸 멀리 쏩니다", note_close="빨리 때립니다"))
        self.assertEqual(problems(d), [])
        ids, _ = D.check(d, STATS)
        _, far, seek = E.changes(D.dress(d), STATS, ids)
        self.assertEqual(far[1], 160 + 32)
        self.assertFalse({26, 36, 62, 65} & {*far})
        self.assertEqual(seek[ids["사수"]], 6)
        notes = {r: h["note"] for r, h in E.tell_heroes(D.dress(d), STATS, ids)["units"]["heroes"].items()}
        self.assertIn("한 칸 멀리", notes["사수"])
        self.assertNotIn("멀리", notes["불꽃"])

    def test_shared_weapon_is_refused(self):
        """타사다르와 알다리스는 무기가 같다. 끄면 함께 있어도 된다."""
        row = {"units": [{"unit": "Aldaris (Templar)", "at": [5, 5]}]}
        for d, wrong in ((load(FROST), False), (grade_play(path=FROST), True)):
            got = R.check_extra(row, D.dress(d), STATS, D.check(d, STATS)[0])
            self.assertEqual(any("같은 무기" in why for *_, why in got), wrong)


class GradesMap(unittest.TestCase):
    """켠 맵을 저장하고 다시 읽는다. 팀전과 함께 켠 맵도 본다."""

    @classmethod
    def setUpClass(cls):
        cls.maps = [(d, make(f"grades{i}", d)) for i, d in enumerate((grade_play(), grade_play(team=True)))]

    def test_only_the_listed_places_change(self):
        """무기와 유닛마다 제 칸만 바뀌는지, 저장한 맵의 EUD 를 주소에서 되짚어 본다."""
        for d, path in self.maps:
            cli = R.scmap.Cli(path)
            found = re.findall(r"SetMemoryMasked\(0x(\w+), SetTo, (\d+), 0x(\w+)\)", cli.run("eud", "list", path))
            self.assertEqual(trigger_text(path).count("Memory"), len(found))
            cool, far, seek = {}, {}, {}
            for at, value, mask in ((int(a, 16), int(v), int(m, 16)) for a, v, m in found):
                low = next(b for b in range(4) if mask >> 8 * b & 255)
                self.assertEqual(value & ~mask, 0)
                for first, wide, row, last in ((0x656FB8, 1, cool, 130), (0x657470, 4, far, 130), (0x662DB8, 1, seek, 228)):
                    if first <= at + low < first + wide * last:
                        self.assertEqual(mask >> 8 * low, (1 << 8 * wide) - 1)
                        row[(at + low - first) // wide] = value >> 8 * low
            # 저글링 8, 마린 15, 질럿 22 의 65%, 탱크 37 과 시즈 75, 아콘 20 의 160%
            self.assertEqual({g: cool.get(g) for g in (36, 1, 65, 12, 28, 70, 39)}, {36: 5, 1: 10, 65: 14, 12: 59, 28: 120, 70: 32, 39: None})
            self.assertEqual(far, {39: 256, 67: 224, 9: 256, 10: 256, 75: 224, 76: 224})
            self.assertEqual({n: seek[n] for n in (53, 78, 17, 18, 80)}, {53: 8, 78: 7, 17: 8, 18: 8, 80: 7})
            self.assertFalse({*cool, *far} & {64, 35, 0, 38, 25, 7, 8, 66, 4, 80, 81})      # 기본 유닛과 캐논은 그대로

    def test_everyone_writes_it_once_before_any_hero(self):
        """어느 자리가 비어도 적히고, 유닛이 나오기 전 첫 바퀴에 끝난다."""
        for d, path in self.maps:
            rows = [r for r in T.parse(trigger_text(path)) if any("Memory" in n for n, _ in r[2])]
            self.assertTrue(rows)
            for who, when, then in rows:
                self.assertEqual((who, [n for n, _ in when]), ([*range(1, 9)], ["Always"]))
                self.assertLessEqual(len(then), 64)
                self.assertNotIn("Preserve Trigger", [n for n, _ in then])

    def test_damage_and_words(self):
        for d, path in self.maps:
            raw, body = read(path)
            hit = lambda g: struct.unpack_from("<H", raw, body["UNIx"] + R.GUN + 2 * g)[0]
            self.assertEqual([hit(g) for g in (36, 39, 70, 64)], [18, 54, 158, 10])      # 22 의 80%, 49 의 110%, 75 의 210%, 기본 질럿
            text = "\n".join(strings(path))
            for part in ("EUD를 쓰는 맵입니다", "A급 : 사거리가 세 칸 깁니다", "미네랄을 캡니다. 파일런과 캐논도 짓습니다. 빨리 때립니다"):
                self.assertIn(part, re.sub("[\x02-\x07\r]", "", text))      # 색은 빼고 본다

    def test_off_map_has_no_eud(self):
        path = make("plain", load())
        self.assertIn("EUD 로 쓰이는 조건·동작이 없습니다", R.scmap.Cli(path).run("eud", "list", path))


class GradesBalance(unittest.TestCase):
    def judge(self, change):
        d = grade_play(change)
        self.assertEqual(problems(d), [])
        return " ".join(why for _, _, why in M.judge(d, STATS, R.sketch(d).walks(), 20)["why"])

    def test_bad_grades_are_refused(self):
        """S급이 A급보다 유닛에게도 벙커에도 약하면 뽑은 보람이 없다."""
        self.assertIn("벙커에도 약합니다", self.judge(lambda e: e["grades"][2].update(interval=300, damage=60)))

    def test_one_grade_for_everything_is_refused(self):
        world = M.World(d := grade_play(), STATS, R.sketch(d).walks())
        won, wrong = lambda n: [True] * n + [False] * (20 - n), []
        ways = {name: won(8) for name in M.grade_ways(world, d, "judge")}
        say = lambda at, why: wrong.append(why)
        M.judge_grades(world, d, ways, won(8), say, [])
        self.assertEqual(wrong, [])
        M.judge_grades(world, d, {**ways, "A급만 보냄": won(12)}, won(8), say, [])
        self.assertIn("그 등급 하나로 다 됩니다", wrong[-1])
        M.judge_grades(world, d, ways, won(12), say, [])
        self.assertIn("늘 다 같이 보내면 됩니다", wrong[-1])


class Balance(unittest.TestCase):
    def judge(self, path, change):
        d = load(path, change)
        self.assertEqual(problems(d), [])
        return [p for _, p, _ in M.judge(d, STATS, R.sketch(d).walks(), 30)["why"]]

    def test_too_easy(self):
        """벙커가 종이 같으면 몇 분 만에 다 부수고 이긴다."""
        self.assertIn("rules.goal", self.judge(LAKE, lambda d: d["units"]["core"].update(hp=6000, armor=5)))

    def test_core_never_falls(self):
        """벙커가 부서지지 않으면 지킬 까닭이 없다."""
        self.assertIn("units.core", self.judge(LAKE, lambda d: d["units"]["core"].update(hp=200000, armor=60)))

    def test_impossible(self):
        """킬 목표가 너무 멀고 영웅이 드물면 잘해도 못 이긴다."""
        def change(d):
            d["rules"].update(goal=20000)
            d["rules"]["tickets"].update(every=250, bonus_every=2500)
        self.assertIn("rules.goal", self.judge(LAKE, change))

    def test_level_is_measured(self):
        """고른 난이도와 다르면 거절한다."""
        self.assertIn("rules.computer", self.judge(LAKE, lambda d: d["play"].update(level="아주 어려움")))
        self.assertIn("rules.goal", self.judge(LAKE, lambda d: d["play"].update(minutes=[60, 80])))

    def test_lopsided_squad(self):
        self.assertIn("units.squads.연사", self.judge(LAKE, lambda d: d["units"]["squads"]["연사"].update(hp=400)))


class Map(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lake = make("lake", load())
        cls.frost = make("frost", load(FROST))

    def test_all_text_comes_from_the_design(self):
        """설계의 글마다 표시를 붙이면 표시 없는 한글이 맵에 하나도 없어야 한다."""
        def mark(d):
            t = d["text"]
            for slot, v in t.items():
                t[slot] = ({k: MARK + x for k, x in v.items()} if isinstance(v, dict) else
                           [MARK + x for x in v] if isinstance(v, list) else MARK + v)
            for spec in [*D.named(d["units"]).values(), *d["units"]["build"], *d["units"].get("lines", {}).values()]:
                spec["name"] = MARK + spec["name"]
            for item in d["rules"].get("shop", ()):
                item.update(pad=MARK + item["pad"], done=MARK + item["done"])
        limits = D.FORMAT
        D.FORMAT = [(p, k, lo, hi + 9 if k.startswith("글") else hi, u, n) for p, k, lo, hi, u, n in limits]
        try:
            paths = [make(f"mark{i}", load(path, mark)) for i, path in enumerate((LAKE, SKY, EVOLVE, CLOCK))]
        finally:
            D.FORMAT = limits
        for path in paths:
            hangul = [s for s in strings(path) if re.search("[가-힣]", s)]
            self.assertGreater(len(hangul), 30)
            self.assertEqual([s for s in hangul if MARK not in s], [])

    def test_tank_keeps_its_numbers_in_siege_mode(self):
        raw, body = read(self.frost)
        spec = load(FROST)["units"]["heroes"]["공성"]
        at = body["UNIx"]
        for uid, gun, times in ((23, 12, 1), (25, 28, D.SIEGE_TIMES)):
            self.assertEqual(raw[at + uid], 0)
            self.assertEqual(struct.unpack_from("<I", raw, at + R.HP + 4 * uid)[0] // 256, spec["hp"])
            self.assertEqual(struct.unpack_from("<H", raw, at + R.GUN + 2 * gun)[0], spec["damage"] * times)

    def test_saved_map_is_compared_with_the_design(self):
        d = load()
        cli = R.scmap.Cli(self.lake)
        ids, _ = D.check(d, STATS)
        self.assertEqual(R.check_saved(cli, d, STATS, ids, []), [])
        d["units"]["core"]["hp"] += 1
        self.assertEqual([p for _, p, _ in R.check_saved(cli, d, STATS, ids, [])], ["Terran Bunker"])

    def test_every_name_shows_in_the_game(self):
        """기본값을 쓰는 유닛은 이름을 적어도 게임에 안 나온다. 비콘과 건물도 그렇다."""
        for path, d in ((self.lake, load()), (self.frost, load(FROST))):
            raw, body = read(path)
            placed = {row["type"] for row in R.scmap.Cli(path).units()}
            plain = {"Map Revealer", "Start Location", "Mineral Field (Type 1)"}
            self.assertEqual([STATS[str(u)]["name"] for u in placed if raw[body["UNIx"] + u]
                              and STATS[str(u)]["name"] not in plain], [])
        self.assertIn("text.building_names.Protoss Nexus", [p for _, p, _ in problems(load(
            change=lambda d: d["text"]["building_names"].pop("Protoss Nexus")))])

    def test_own_techs_are_open_and_researched(self):
        for path, d in ((self.lake, load()), (self.frost, load(FROST))):
            raw, body = read(path)
            ids, _ = D.check(d, STATS)
            want = {t for u in ids.values() for t in D.OWN_TECH.get(u, [])}
            for offset in (24, 25):
                got = {n for n in range(44) if raw[body["PTEx"] + offset * 44 + n]}
                self.assertEqual(got, want)

    def test_seats_are_the_same(self):
        """플레이어 이름이 붙은 트리거는 자리마다 수가 같다."""
        d = load()
        text = trigger_text(self.lake)
        heads = re.findall(r'Trigger\(([^)]*)\)\{', text)
        people = [sum(f'"Player {i}"' in h for h in heads) for i in range(1, d["players"]["humans"] + 1)]
        self.assertEqual(len(set(people)), 1, people)

    def test_last_one_standing_wins(self):
        """상대 벙커가 어떤 차례로 부서지든, 킬이 모자라도 혼자 남으면 이긴다."""
        for path, d in ((self.lake, load()), (self.frost, load(FROST))):
            text, core = trigger_text(path), d["units"]["core"]["unit"]
            humans, seats = d["players"]["humans"], (d["players"]["humans"] + d["players"]["computers"])
            bots = list(range(humans + 1, seats + 1))
            for stops in (False, True):         # 떨어진 컴퓨터의 트리거가 멈춘다고 쳐도
                for order in itertools.permutations(bots):
                    for me in (1, humans):
                        falls = {p: 15 + 5 * i for i, p in enumerate(order)}
                        got = T.run(text, core, seats, [me], humans + 1, falls, minutes=2, stops=stops)
                        self.assertEqual(got.get(me, ("안 끝남", 0))[0], "Victory", (order, me, stops))
                        self.assertLess(got[me][1], 25 + (120 if stops else 5))
                got = T.run(text, core, seats, [1, 2], humans + 1, {**{p: 15 for p in bots}, 2: 20}, stops=stops)
                self.assertEqual({p: r for p, (r, _) in got.items()}, {1: "Victory", 2: "Defeat"})

    def test_first_to_the_goal_wins_and_the_fallen_lose(self):
        d = load()
        text, seats, goal = trigger_text(self.lake), (d["players"]["humans"] + d["players"]["computers"]), d["rules"]["goal"]
        run = lambda **k: {p: r for p, (r, _) in T.run(text, "Terran Bunker", seats, [1, 2], 6, **k).items()}
        self.assertEqual(run(falls={}, kills={2: goal}), {1: "Defeat", 2: "Victory"})
        self.assertEqual(run(falls={}, kills={7: goal}), {1: "Defeat", 2: "Defeat"})
        self.assertEqual(run(falls={1: 20}, minutes=1), {1: "Defeat"})
        self.assertEqual(run(falls={8: 20, 7: 20}, kills={1: goal - 1}, minutes=2), {})

    def test_values_stay_where_the_game_keeps_them(self):
        """게임은 P9~P12 의 Set Deaths 를 무시한다. 판 전체의 값은 마지막 컴퓨터의 칸 하나에만 있고 다른 값과 겹치지 않는다."""
        for path in (self.lake, self.frost):
            text = trigger_text(path)
            self.assertEqual(re.findall(r'Set Deaths\("Player (?:9|1[0-2])"', text), [])
        self.assertEqual({*re.findall(rf'Deaths\("([^"]+)", "{D.SLOTS["over"]}"', trigger_text(self.lake))}, {"Player 8"})
        self.assertEqual({*re.findall(rf'Deaths\("([^"]+)", "{D.SLOTS["over"]}"', trigger_text(self.frost))}, {"Player 8"})
        self.assertTrue(R.check_cells('Set Deaths("Player 11", "Terran Marine", Set To, 1);'))
        self.assertFalse(R.check_cells('Set Deaths("Player 1", "Terran Marine", Set To, 1);\nDeaths("Player 11", "Terran Marine", Exactly, 0);'))

    def test_a_player_who_left_does_not_stop_the_end(self):
        d = load()
        text, seats, goal = trigger_text(self.lake), (d["players"]["humans"] + d["players"]["computers"]), d["rules"]["goal"]
        run = lambda **k: {p: r for p, (r, _) in T.run(text, "Terran Bunker", seats, [1, 2], 6, **k).items()}
        # 2번이 먼저 떨어져 나간 뒤에도 1번이 혼자 남거나 목표를 채우면 이긴다
        self.assertEqual(run(falls={2: 12, 8: 60, 7: 62, 6: 64}, minutes=2), {1: "Victory", 2: "Defeat"})
        self.assertEqual(run(falls={2: 12}, kills={1: goal}, minutes=2), {1: "Victory", 2: "Defeat"})

    def test_only_computers_wait(self):
        d = load()["players"]
        bots = range(d["humans"] + 1, sum(d.values()) + 1)
        for block in re.split(r"(?m)^(?=Trigger\()", trigger_text(self.lake)):
            if "Wait(" in block:
                self.assertIn(block.split("{")[0], [f'Trigger("Player {p}")' for p in bots])

    def test_units_never_stop_coming(self):
        """기본 유닛이 나오는 트리거에 유닛 수 조건이 없다. 블러드는 쌓이는 맛이다."""
        d, found = load(), 0
        for block in re.split(r"(?m)^(?=Trigger\()", trigger_text(self.lake)):
            for spec in d["units"]["squads"].values():
                if re.search(rf'Create Unit\("Current Player", "{re.escape(spec["unit"])}", 1, "base \d"\)', block):
                    found += 1
                    self.assertNotIn("Bring(", block)
                    self.assertNotIn("Command(", block)
                    self.assertIn("Preserve Trigger", block)
        self.assertEqual(found, len(d["units"]["squads"]) * (d["players"]["humans"] + d["players"]["computers"]))
        got = problems(load(change=lambda d: d["rules"]["spawn"].update(cap=30)))
        self.assertIn("rules.spawn.cap", [p for _, p, _ in got])

    def test_switched_unit(self):
        d = D.apply_units(load(), ["근접=Zerg Ultralisk"])
        self.assertEqual(problems(d), [])
        path = make("swap", d)
        text = trigger_text(path)
        self.assertNotIn('"Protoss Zealot"', text)
        self.assertIn('"Zerg Ultralisk"', text)
        self.assertIn("울트라", "\n".join(strings(path)))

    def test_extras_leave_the_base_alone(self):
        with open(os.path.join(BOSS, "boss.txt"), encoding="utf-8") as f:
            more = f.read()
        path = make("extra", load(), extra=D.load_json(os.path.join(BOSS, "boss.json")), extra_triggers=more)
        base, now = trigger_text(self.lake), trigger_text(path)
        split = lambda t: [b.strip() for b in t.split(R.scmap.TRIGGER_SEP.strip()) if b.strip()]
        self.assertEqual(split(now)[:len(split(base))], split(base))
        self.assertGreater(len(split(now)), len(split(base)))

    def test_a_body_in_the_wall_is_refused(self):
        """미리 놓은 땅 유닛의 몸이 벽에 닿으면 게임이 놓지 못한다. 서로 겹친 것과 건물, 비콘은 괜찮다."""
        path = os.path.join(TMP.name, "wall.scx")
        shutil.copy(self.lake, path)
        cli = R.scmap.Cli(path)
        self.assertEqual(R.check_bodies(cli, load(), STATS), [])
        middle = tuple(load()["map"]["center"][:2])                             # 물가는 지을 때마다 타일이 달라져 설 수 있다 없다 한다
        for spot in ((1, 1), middle, middle):                                   # 물 위에 하나, 가운데에 둘을 겹쳐서
            cli.place("Terran Marine", *spot, owner=1, check=False)
        got = [at for _, at, _ in R.check_bodies(cli, load(), STATS)]
        self.assertEqual(len(got), 1, got)
        self.assertRegex(got[0], r"Terran Marine \([12], [12]\)")

    def test_extras_cannot_overwrite_the_design(self):
        for extra, at in (({"looks": [{"unit": "Terran Bunker", "hp": 5}]}, "looks[1].unit"),
                          ({"looks": [{"unit": "Zerg Broodling", "hp": 5}, {"unit": "Zerg Broodling", "hp": 6}]}, "looks[2].unit"),
                          ({"locations": [{"name": "center", "at": [1, 1], "size": [2, 2]}]}, "locations[1].name"),
                          ({"unit": []}, "unit"), ({"units": [{"unit": "Zerg Egg", "at": [1, 1], "x": 1}]}, "units[1]")):
            d = load()
            got = R.check_extra(extra, d, STATS, D.check(d, STATS)[0])
            self.assertIn(at, [p for _, p, _ in got])

    def test_one_more_row_adds_one_more_thing(self):
        def change(d):
            d["units"]["heroes"]["덤"] = {"tier": 2, "unit": "Zerg Guardian", "name": "가디언", "note": "멀리서 때립니다",
                                          "hp": 1000, "armor": 3, "damage": 40}
            d["units"]["merges"].append({"from": {"덤": 2}, "to": "거수"})
        path = make("more", load(change=change))
        self.assertIn('Command("Current Player", "Zerg Guardian", At least, 2)', trigger_text(path))


if __name__ == "__main__":
    unittest.main()
