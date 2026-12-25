#!/usr/bin/env python3
"""자체 검사. SPLASH_CLI 와 SC_INSTALL 이 있어야 한다. 기계가 한가하면 1분 남짓 걸린다."""
from __future__ import annotations

import collections
import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

import recipe
import rules
import simulate
import terrain
from recipe import scmap

def read(name: str) -> str:
    with open(os.path.join(recipe.HERE, "examples", name), encoding="utf-8") as f:
        return f.read()


GAME = recipe.load(os.path.join(recipe.DATA, "map.json"))
recipe.check_game(GAME)
THEME = recipe.load(os.path.join(recipe.DATA, "theme.json"))
STATS = recipe.unit_stats()
C = rules.COUNTERS


def game(**change) -> dict:
    out = copy.deepcopy(GAME)
    out.update(change)
    recipe.check_game(out)
    return out


def logic(g: dict, extra="") -> str:
    theme = recipe.merge(THEME, recipe.load(os.path.join(recipe.HERE, "examples", "heal-theme.json")))
    return rules.build(g, recipe.Theme(theme, g), extra)


def run(g: dict, extra="", present=(1,), **kw):
    unit = {r: s["unit"] for r, s in g["roles"].items()}
    placed = [("Player 7", unit["needle"], "pad 1")] + [(f"Player {p}", unit["anchor"], "rest") for p in present]
    return simulate.play(logic(g, extra), unit["wing"], C, rules.FIGHT, present, placed=placed, **kw)


def val(w, name):
    return w.deaths.get((rules.SYSTEM, C[name]), 0)


class Flow(unittest.TestCase):
    """진행: 추첨, 보상, 기회, 이기고 지는 것."""

    def watch(self, g, present):
        """바퀴마다 살피며 어긋난 것을 모은다."""
        seen = {"tiers": collections.Counter(), "bad": [], "fights": 0}
        unit = {r: s["unit"] for r, s in g["roles"].items()}

        def look(w):
            phase = val(w, "phase")
            if phase == rules.REVEAL:
                at = w.units[("Player 7", unit["needle"])][0]
                seen["tiers"][val(w, "tier")] += 1
                if at != f"pad {val(w, 'tier')}":
                    seen["bad"].append(f"바늘 {at} / 등급 {val(w, 'tier')}")
            if phase == rules.FIGHT and seen.get("last") != phase:
                seen["fights"] += 1
                stage, tier = g["stages"][val(w, "stage") - 1], g["tiers"][val(w, "tier") - 1]
                want = sum(rules.scaled(n, tier["scale"]) for _r, n, _s in stage["foes"]) * len(present)
                if w.count("Player 8", "Any unit", "Anywhere") != want:
                    seen["bad"].append(f"적 {w.count('Player 8', 'Any unit', 'Anywhere')} / {want}")
                for p in present:
                    if w.count(f"Player {p}", unit["wing"], stage["field"] + " enter") != val(w, "squad"):
                        seen["bad"].append(f"편대 {w.count(f'Player {p}', unit['wing'])} / {val(w, 'squad')}")
                if w.stock[("Player %d" % present[0], "ore")] != val(w, "stage"):
                    seen["bad"].append("단계 표시")
            seen["last"] = phase
        return seen, look

    def test_every_party_size_finishes(self):
        for present in ((1,), (3,), (1, 2), (2, 4), (1, 2, 3, 4)):
            for late in (False, True):
                ends = collections.Counter()
                for seed in range(6):
                    seen, look = self.watch(GAME, present)
                    w = run(GAME, present=present, seed=seed, late=late, watch=look)
                    self.assertEqual(seen["bad"], [])
                    self.assertEqual(len(set(w.ended.values())), 1, w.ended)
                    self.assertEqual(len(w.ended), len(present))
                    ends[w.ended[f"Player {present[0]}"]] += 1
                self.assertEqual(sum(ends.values()), 6)

    def test_win_and_lose(self):
        w = run(GAME, win=1)
        self.assertEqual((w.ended["Player 1"], val(w, "stage")), ("Victory", len(GAME["stages"])))
        seen, look = self.watch(GAME, (1,))
        w = run(GAME, win=0, watch=look)
        self.assertEqual((w.ended["Player 1"], val(w, "stage"), seen["fights"]), ("Defeat", 1, GAME["chances"]))

    def test_rewards_and_caps(self):
        g = game()
        for tier in g["tiers"]:
            only = game(tiers=[dict(tier, weight=1)])
            w = run(only, win=1)
            n = len(g["stages"])
            for k in rules.GAINS:
                self.assertEqual(val(w, k), min(g[k] + n * tier.get(k, 0), g[k + "_max"]))

    def test_draw_follows_weights(self):
        seen = collections.Counter()
        for seed in range(60):
            s, look = self.watch(GAME, (1,))
            run(GAME, win=1, seed=seed, watch=look)
            seen += s["tiers"]
        total = sum(seen.values())
        for i, part in enumerate(rules.shares([t["weight"] for t in GAME["tiers"]]), 1):
            self.assertAlmostEqual(seen[i] / total, part / 32, delta=.08)

    def test_spin_again(self):
        """쉬움이 나오면 비콘에 올린다. 한 번 올릴 때 꼭 하나만 쓰고, 없으면 못 쓴다."""
        for present in ((1,), (1, 3)):
            g = game(tiers=[dict(GAME["tiers"][0], spins=0)] + GAME["tiers"][1:])
            wing, total = g["roles"]["wing"]["unit"], 0
            for seed in range(6):
                log = []

                def look(w):
                    phase = val(w, "phase")
                    if rules.DRAW < phase < rules.REVEAL:       # 바늘이 도는 동안 올려 둔 것은 안 친다
                        w.units[("Player 1", wing)] = ["spin"] * len(w.units[("Player 1", wing)])
                    if phase == rules.REVEAL:
                        log.append(("reveal", val(w, "tier"), val(w, "spins")))
                    if phase == rules.REVEAL + 20 and val(w, "tier") == 1:
                        for p in present:
                            w.units[(f"Player {p}", wing)] = ["spin"] * len(w.units[(f"Player {p}", wing)])
                    if phase == rules.GO:
                        log.append(("go", val(w, "tier"), val(w, "spins")))
                w = run(g, present=present, seed=seed, win=1, watch=look)
                self.assertEqual(w.ended["Player 1"], "Victory")
                for a, b in zip(log, log[1:]):
                    if a[0] == "reveal" and a[1] == 1 and a[2]:
                        self.assertEqual((b[0], b[2]), ("reveal", a[2] - 1))
                        total += 1
                    elif a[0] == "reveal":
                        self.assertEqual(b, ("go",) + a[1:])
            self.assertGreater(total, 3)

    def test_late_foes_come(self):
        late, seen = GAME["late"], collections.Counter()
        diver = GAME["roles"][late["foe"][0]]["unit"]

        def look(w):
            if val(w, "phase") == rules.FIGHT and val(w, "stage") == 1:
                seen[w.count("Player 8", diver)] += 1
        run(GAME, present=(1, 2), win=1, watch=look,
            hold=rules.turns(late["after"]) + 2 * rules.turns(late["every"]) + 9)
        self.assertEqual(sorted(seen), [0, 4, 8, 12])

    def test_shares(self):
        for weights in ([1], [3, 3, 2], [1, 1000], [5, 4, 3, 2, 1], [1] * 6):
            got = rules.shares(weights)
            self.assertEqual((sum(got), min(got) >= 1), (32, True))


class Extend(unittest.TestCase):
    """골격 위에 더 얹기."""

    def test_one_more_stage(self):
        g = game(stages=GAME["stages"] + [{"id": "extra", "title": "덤", "tip": "하나 더", "field": "lake",
                                           "foes": [["diver", 6, "near"]]}])
        w = run(g, win=1)
        self.assertEqual((w.ended["Player 1"], val(w, "stage")), ("Victory", len(GAME["stages"]) + 1))
        self.assertTrue(any("덤" in t for _n, _p, t in w.texts))

    def test_one_more_tier(self):
        g = game(tiers=GAME["tiers"] + [{"id": "eye", "name": "태풍", "weight": 1, "scale": 1.6,
                                         "squad": 3, "chances": 1}])
        seen = collections.Counter()
        for seed in range(30):
            s, look = Flow.watch(self, g, (1,))
            run(g, win=1, seed=seed, watch=look)
            self.assertEqual(s["bad"], [])
            seen += s["tiers"]
        self.assertGreater(seen[4], 0)

    def test_extra_triggers_see_every_moment(self):
        """얹은 트리거가 순간마다 꼭 한 번씩 돌고, 얹어도 본래 진행이 그대로다."""
        extra = "".join(f'Trigger({who}){{\nConditions:\n\tDeaths({{{{phase}}}}, Exactly, {{{{{name}}}}});\n\nActions:\n'
                        f'\tSet Deaths("Player 8", "Cave{i}{j}", Add, 1);\n\tPreserve Trigger();\n}}\n\n'
                        for i, name in enumerate(("READY", "REVEAL", "GO", "CLEARED", "FAILED"))
                        for j, who in enumerate(('"Player 1"', "{{SYSTEM}}")))
        for seed in range(8):
            plain, more = run(GAME, seed=seed), run(GAME, extra, seed=seed)
            self.assertEqual((plain.now, plain.texts, plain.ended), (more.now, more.texts, more.ended))
            got = [more.deaths.get(("Player 8", f"Cave{i}{j}"), 0) for i in range(5) for j in range(2)]
            self.assertEqual(got[0::2], got[1::2])
            self.assertEqual(got[0], got[2])
            self.assertEqual(got[2], got[6] + got[8])

    def test_unknown_label(self):
        with self.assertRaisesRegex(ValueError, "모르는 이름표"):
            logic(GAME, "{{phaze}}")

    def test_heal_example(self):
        """회복 자리에 내내 서 있어도 한 싸움에 한 번만 낫고, 본래 진행은 그대로다."""
        extra, g = read("heal.txt"), game()

        def park(w):
            if val(w, "phase") == rules.FIGHT:
                key = ("Player 1", g["roles"]["wing"]["unit"])
                w.units[key] = ["heal"] * len(w.units[key])
        for seed in range(4):
            plain, w = run(g, seed=seed), run(g, extra, seed=seed, watch=park)
            self.assertEqual((plain.now, plain.ended), (w.now, w.ended))
            fights = sum("단계 시작" in t for _n, _p, t in w.texts)
            self.assertEqual(sum("체력을 모두" in t for _n, _p, t in w.texts), fights)


class Refuse(unittest.TestCase):
    """잘못된 입력은 까닭을 말하고 멈춘다."""

    def resolve(self, **units):
        g = game()
        for role, unit in units.items():
            g["roles"][role]["unit"] = unit
        return recipe.resolve(g, STATS)

    def test_units(self):
        for role, unit, why in (("wing", "Terran Marine", "날지"), ("wing", "Zerg Scourge", "사라집니다"),
                                ("wing", "Protoss Corsair", "땅을 못"), ("wing", "Zerg Guardian", "공중을 못"),
                                ("rifle", "Terran Firebat", "공중을 못"), ("rifle", "Zerg Hydralisk", "같은 유닛"),
                                ("rifle", "Terran Missile Turret", ""), ("anchor", "Zerg Overlord", "따라가"), ("anchor", "Terran SCV", "짓기"),
                                ("needle", "Terran SCV", "날지"), ("rifle", "없는 유닛", "모르는")):
            with self.assertRaisesRegex(ValueError, why, msg=unit):
                self.resolve(**{role: unit})

    def test_good_units(self):
        for unit in ("Terran Battlecruiser",):
            with self.assertRaisesRegex(ValueError, "같은 유닛"):
                self.resolve(wing=unit)
        self.resolve(wing="Protoss Scout")
        self.resolve(rifle="Terran Ghost")

    def test_game(self):
        for change in ({"players": 5}, {"squad": 12}, {"stages": []}, {"tiers": GAME["tiers"] * 2},
                       {"stages": [dict(GAME["stages"][0], field="없음")]},
                       {"stages": [dict(GAME["stages"][0], foes=[["rifle", 40, "near"]])]},
                       {"stages": [dict(GAME["stages"][0], foes=[["wing", 4, "near"]])]}):
            with self.assertRaises(ValueError, msg=str(change)):
                game(**change)

    def test_theme(self):
        with self.assertRaisesRegex(ValueError, "모르는 칸"):
            recipe.merge(THEME, {"titel": "x"})
        with self.assertRaisesRegex(ValueError, "모르는 자리표"):
            rules.build(GAME, recipe.Theme(recipe.merge(THEME, {"failed": "{lefft}"}), GAME))

    def test_particles(self):
        for word, spec, want in (("뮤탈", "을/를", "뮤탈을"), ("스커지", "이/가", "스커지가"), ("뮤탈", "으로/로", "뮤탈로"),
                                 ("마린", "으로/로", "마린으로"), ("3", "과/와", "3과"), ("Scout", "을/를", "Scout를")):
            self.assertEqual(format(recipe.Word(word), spec), want)

    def test_extra_objects(self):
        with self.assertRaisesRegex(ValueError, "이미 있는"):
            recipe.check_extra_objects({"locations": [{"name": "hub", "x": 0, "y": 0, "w": 1, "h": 1}]}, {"hub"})
        with self.assertRaisesRegex(ValueError, "Player 8"):
            recipe.check_extra_objects({"units": [{"unit": "Terran Marine", "owner": 8}]}, {})


class Maps(unittest.TestCase):
    """실제로 만들어 다시 읽는다."""

    def make(self, *args) -> tuple[scmap.Cli, str]:
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: subprocess.run(["rm", "-r", d]))
        out = os.path.join(d, "m.scx")
        self.assertEqual(recipe.main([out, *args]), 0)
        cli = scmap.Cli(out)
        self.assertTrue(cli.roundtrip())
        return cli, cli.trigger_text()

    def test_default(self):
        cli, text = self.make()
        w = scmap.walk_grid(cli, terrain.TILESET, 0, 0, terrain.SIZE, terrain.SIZE)
        mid = lambda p: (p[0] * 4 + 2, p[1] * 4 + 2)
        rest = mid((terrain.REST[0] + 1, terrain.REST[1] + 3))
        for field in terrain.FIELDS.values():
            for spot in field["spots"].values():
                x, y, sw, sh = terrain.spot_box(spot)
                open_ = sum(w[b][a] for b in range(y * 4, (y + sh) * 4) for a in range(x * 4, (x + sw) * 4))
                self.assertGreater(open_, 16 * sw * sh * .7, spot)
                # 추첨 섬의 집결병은 어느 싸움터로도 걸어 나갈 수 없다
                self.assertFalse(scmap.walk_reachable(w, rest, mid(spot)))
        for unit in rules.COUNTERS.values():
            self.assertNotIn(unit, {u["type_name"] for u in cli.units()})
        self.assertNotIn("Player 9", text)

    def test_all_text_from_theme(self):
        """테마의 한글을 모두 다른 글자로 바꾸면 맵에 한글이 하나도 없어야 한다."""
        def plain(v):
            if isinstance(v, dict):
                return {k: plain(x) for k, x in v.items()}
            if isinstance(v, list):
                return [plain(x) for x in v]
            return re.sub("[가-힣]", "x", v)
        cli, _text = self.make_with({"theme": plain(THEME)})
        shown = cli.run("string", "list", cli.path, "--limit", "99999")
        self.assertIn("xx xxx", shown)
        # 한글이 있는 줄 가운데 CLI 가 덧붙인 안내(마지막 요약)는 맵의 글이 아니다
        left = [line for line in shown.splitlines() if re.match(r"\s*\d+\s", line) and re.search("[가-힣]", line)]
        self.assertEqual(left, [])

    def make_with(self, files: dict, *args):
        with tempfile.TemporaryDirectory() as d:
            for name, data in files.items():
                path = os.path.join(d, name + ".json")
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(data, f)
                args += ("--" + name, path)
            return self.make(*args)

    def test_everything_changed(self):
        """유닛·테마·단계·등급·얹은 트리거를 한꺼번에 바꾼 맵."""
        g = copy.deepcopy(GAME)
        g["stages"].append({"id": "extra", "title": "덤", "tip": "하나 더", "field": "isles",
                            "foes": [["diver", 4, "front"]]})
        g["tiers"].append({"id": "hell", "name": "지옥", "weight": 1, "scale": 1.8, "squad": 4, "chances": 1})
        mine = {"title": "별빛 순찰", "tiers": {"hard": "매운맛"}, "extra": {"heal": "나았다"}}
        here = os.path.join(recipe.HERE, "examples")
        cli, text = self.make_with({"map": g, "theme": mine}, "--unit", "wing=Protoss Scout", "--players", "2",
                                   "--extra-triggers", os.path.join(here, "heal.txt"),
                                   "--extra-objects", os.path.join(here, "heal.json"))
        for old in (GAME["roles"]["wing"]["unit"], "뮤탈", "어려움"):
            self.assertEqual(text.count(old), 0, old)
        for new in ("스카웃", "매운맛", "지옥", "나았다"):
            self.assertIn(new, text)
        w = simulate.play(re.sub("\r", "", text), "Protoss Scout", C, rules.FIGHT, (1, 2), win=1,
                          placed=[("Player 7", g["roles"]["needle"]["unit"], "pad 1")])
        self.assertEqual((set(w.ended.values()), val(w, "stage")), ({"Victory"}, len(g["stages"])))


if __name__ == "__main__":
    sys.exit(unittest.main())
