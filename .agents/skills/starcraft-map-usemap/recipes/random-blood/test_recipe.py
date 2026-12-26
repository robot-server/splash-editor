#!/usr/bin/env python3
"""랜덤 블러드 골격의 검사. 원본 맵 없이 돈다.

    SPLASH_CLI=... SC_INSTALL=... python3 test_recipe.py

맵을 짓는 검사는 장식을 건너뛰어 빠르게 돈다. 모두 2분쯤 걸린다.
"""
from __future__ import annotations

import copy
import itertools
import json
import os
import re
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import design as D  # noqa: E402
import recipe as R  # noqa: E402
import simulate as M  # noqa: E402
import trigger_run as T  # noqa: E402

LAKE, FROST = (os.path.join(HERE, "examples", n, "design.json") for n in ("lake", "frost"))
MARK = "§"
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
        for path in (LAKE, FROST):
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
            d = load()
            spot, shown = d, []
            *heads, last = path.split(".")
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
            del spot[last]
            self.assertIn(".".join([*shown, last]), [p for _, p, _ in problems(d)], path)

    def test_problems_are_gathered(self):
        def change(d):
            d["map"]["size"] = [120, 128]
            d["rules"]["goal"] = 3010
            d["text"]["ticket"] = "시민을 받았습니다"
            d["units"]["squads"]["근접"]["unit"] = "Protoss Dark Templar"
        got = [p for _, p, _ in problems(load(change=change))]
        for at in ("map.size", "rules.goal", "text.ticket", "units.squads.근접.unit"):
            self.assertIn(at, got)

    def test_notes_table_is_current(self):
        with open(os.path.join(HERE, "NOTES.md"), encoding="utf-8") as f:
            self.assertIn(D.format_table(), f.read(), "python3 design.py 의 표를 NOTES.md 에 다시 넣으세요")


class Core(unittest.TestCase):
    """원본의 핵심과 최소 품질에서 벗어난 설계를 거절하는지."""

    def refuse(self, at, change, path=LAKE):
        self.assertIn(at, [p for _, p, _ in problems(load(path, change))])

    def test_rules_of_the_original_stay(self):
        self.refuse("rules.revive", lambda d: d["rules"].update(revive=True))
        self.refuse("rules.tickets", lambda d: d["rules"].pop("tickets"))
        self.refuse("units.merges", lambda d: d["units"].update(merges=[]))
        self.refuse("players", lambda d: d["players"].update(humans=1, computers=2))
        self.refuse("units.heroes", lambda d: d["units"]["heroes"]["일꾼"].update(unit="Zerg Zergling", bonus=1))

    def test_layout(self):
        self.refuse("map.rooms[2]", lambda d: d["map"]["rooms"].__setitem__(1, [80, 40]))
        self.refuse("map.booths.shop", lambda d: d["map"]["booths"].update(shop=[72, 114]))
        self.refuse("map.ground[1]", lambda d: d["map"]["ground"][0].pop("size"))

    def test_units(self):
        for unit in ("Terran Ghost", "Zerg Lurker", "Terran Medic", "Terran Siege Tank (Siege Mode)", "Zerg Mutalisk",
                     "Zerg Broodling", "Protoss Reaver"):
            self.refuse("units.squads.근접.unit", lambda d: d["units"]["squads"]["근접"].update(unit=unit))
        self.refuse("units.squads.저격.unit", lambda d: d["units"]["squads"]["근접"].update(unit="Zerg Hydralisk"))
        for unit in ("Terran Missile Turret", "Terran Barracks", "Terran Command Center", "Zerg Hatchery"):
            self.refuse("units.core.unit", lambda d: d["units"]["core"].update(unit=unit))
        self.refuse("units.build[1].unit", lambda d: d["units"]["core"].update(unit=d["units"]["build"][0]["unit"]))
        self.refuse("units", lambda d: d["units"]["heroes"]["사수"].update(unit="Jim Raynor (Vulture)"))

    def test_text(self):
        self.refuse("text.merged", lambda d: d["text"].update(merged="{name}을(를) 얻었습니다"))
        self.refuse("text.won", lambda d: d["text"].update(won="{goals}킬 승리"))
        self.refuse("text.intro", lambda d: d["text"].update(intro=" "))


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
        self.assertIn("players.computers", self.judge(LAKE, change))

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
            for spec in [*D.named(d["units"]).values(), *d["units"]["build"]]:
                spec["name"] = MARK + spec["name"]
        limits = D.FORMAT
        D.FORMAT = [(p, k, lo, hi + 9 if k.startswith("글") else hi, u, n) for p, k, lo, hi, u, n in limits]
        try:
            path = make("mark", load(change=mark))
        finally:
            D.FORMAT = limits
        hangul = [s for s in strings(path) if re.search("[가-힣]", s)]
        self.assertGreater(len(hangul), 60)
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
            humans, seats = d["players"]["humans"], sum(d["players"].values())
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
        text, seats, goal = trigger_text(self.lake), sum(d["players"].values()), d["rules"]["goal"]
        run = lambda **k: {p: r for p, (r, _) in T.run(text, "Terran Bunker", seats, [1, 2], 6, **k).items()}
        self.assertEqual(run(falls={}, kills={2: goal}), {1: "Defeat", 2: "Victory"})
        self.assertEqual(run(falls={}, kills={7: goal}), {1: "Defeat", 2: "Defeat"})
        self.assertEqual(run(falls={1: 20}, minutes=1), {1: "Defeat"})
        self.assertEqual(run(falls={8: 20, 7: 20}, kills={1: goal - 1}, minutes=2), {})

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
        self.assertEqual(found, len(d["units"]["squads"]) * sum(d["players"].values()))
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

    def test_extras_cannot_overwrite_the_design(self):
        for extra, at in (({"looks": [{"unit": "Terran Bunker", "hp": 5}]}, "looks[1].unit"),
                          ({"looks": [{"unit": "Zerg Broodling", "hp": 5}, {"unit": "Zerg Broodling", "hp": 6}]}, "looks[2].unit"),
                          ({"locations": [{"name": "center", "at": [1, 1], "size": [2, 2]}]}, "locations[1].name"),
                          ({"unit": []}, "unit"), ({"units": [{"unit": "Terran Barracks", "at": [9, 9]}]}, "units[1].unit"), ({"units": [{"unit": "Zerg Egg", "at": [1, 1], "x": 1}]}, "units[1]")):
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
