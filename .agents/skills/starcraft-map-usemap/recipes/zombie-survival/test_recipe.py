#!/usr/bin/env python3
"""좀비 생존 레시피 검사. 원본 맵도, 게임 설치본도 없이 돈다.

    python3 test_recipe.py

트리거 글을 작은 해석기로 처음부터 끝까지 돌려 낮·밤·탈출이 이어지는지 본다.
SPLASH_CLI 와 SC_INSTALL 이 있으면 맵도 만들어 유닛·글 바꾸기, 더 얹기, 버튼을 본다.
"""
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import recipe  # noqa: E402

HERO = "Jim Raynor (Marine)"
EX = os.path.join(HERE, "examples")


def args(*extra):
    return recipe.configure(recipe.parser().parse_args(["x.scx", *extra]))


def script(*extra):
    """글 자리에 칸 이름을 넣어 만든다. 글을 바꿔도 검사가 그대로 돌게 하려는 것이다."""
    rules, places, theme = args(*extra)
    theme["messages"] = {k: f"#{k}# " + "".join(re.findall(r"\{[^}]*\}", v)) for k, v in theme["messages"].items()}
    more = []
    for flag, path in zip(extra, extra[1:]):
        if flag == "--extra-triggers":
            with open(path, encoding="utf-8") as f:
                more.append(f.read())
    more = recipe.SEP.join(recipe.fill_tokens(t, rules) for t in more)
    return recipe.Script(rules, places, theme, more).build(), rules, places, theme


class World:
    """트리거를 도는 순서 그대로 흉내 낸다. 유닛은 싸우지도 걷지도 않는다."""

    CALL = re.compile(r"^\t(.+?)\((.*)\);$")
    ARG = re.compile(r'\s*(?:"((?:[^"\\]|\\.)*)"|([^,"]+))')

    def __init__(self, text, places, people=1, luck=lambda: False):
        self.luck, self.places = luck, places
        self.triggers = []
        for block in text.split(recipe.SEP.strip()):
            who = re.findall(r'"([^"]+)"', block.strip().split("\n")[0])
            cond, act = block.split("Actions:")
            acts = self.calls(act)
            if any(name != "Wait" and name != "Preserve Trigger" for name, _a in acts):    # 하이퍼 트리거는 뺀다
                self.triggers.append((who, self.calls(cond), acts))
        self.live = {who: [t for t in self.triggers if who in t[0]] for who in {w for t in self.triggers for w in t[0]}}
        names = ["radio", "rally", "clinic", *(x["name"] for x in places.get("locations", []))]
        names += [f"{k} {i}" for i in range(len(places["search"])) for k in ("pad", "nap", "pickup", "road")]
        self.where = {n: n for n in names}  # 로케이션 → 이름 붙은 자리
        self.units = [["Player 7", "Terran Engineering Bay", "radio"]]
        self.people = [f"Player {i + 1}" for i in range(people)]
        for i in range(4):
            self.units.append([f"Player {i + 1}", HERO, "rally"])
        self.units += [["Player 7", recipe.BEACON, f"pad {i}"] for i in range(len(places["search"]))]
        self.units.append(["Player 7", recipe.BEACON, "clinic"])
        self.deaths, self.switch, self.money = {}, {}, {}
        self.timer, self.clock, self.ended = 0.0, 0.0, {}
        self.said = []

    def calls(self, part):
        out = []
        for line in part.split("\n"):
            m = self.CALL.match(line)
            if m:
                got = [a if a or not b else b.strip() for a, b in self.ARG.findall(m.group(2))]
                out.append((m.group(1), got))
        return out

    @staticmethod
    def test(value, how, n):
        return {"At least": value >= n, "At most": value <= n, "Exactly": value == n}[how]

    def count(self, who, unit, loc=None):
        at = None if loc in (None, "Anywhere") else self.where.get(loc)
        return sum(1 for o, u, p in self.units
                   if o == who and unit in (u, "Any unit") and (at is None or p == at))

    def holds(self, me, name, a):
        a = [me if x == "Current Player" else x for x in a]
        if name == "Always":
            return True
        if name == "Deaths":
            return self.test(self.deaths.get((a[0], a[1]), 0), a[2], int(a[3]))
        if name == "Bring":
            return self.test(self.count(a[0], a[1], a[2]), a[3], int(a[4]))
        if name == "Command":
            return self.test(self.count(a[0], a[1]), a[2], int(a[3]))
        if name == "Switch":
            return self.switch.get(a[0], False) == (a[1] == "set")
        if name == "Accumulate":
            return self.test(self.money.get((a[0], a[3]), 0), a[1], int(a[2]))
        if name == "Countdown Timer":
            return self.test(math.ceil(self.timer), a[0], int(a[1]))
        if name == "Elapsed Time":
            return self.test(int(self.clock), a[0], int(a[1]))
        raise AssertionError(f"모르는 조건 {name}")

    def act(self, me, name, a):
        a = [me if x == "Current Player" else x for x in a]
        change = lambda old, how, n: {"Set To": n, "Add": old + n, "Subtract": max(0, old - n)}[how]
        if name == "Set Deaths":
            key = (a[0], a[1])
            self.deaths[key] = change(self.deaths.get(key, 0), a[2], int(a[3]))
        elif name == "Set Switch":
            self.switch[a[0]] = {"set": True, "clear": False}.get(a[1], self.luck() if a[1] == "randomize" else None)
        elif name == "Set Resources":
            key = (a[0], a[3])
            self.money[key] = change(self.money.get(key, 0), a[1], int(a[2]))
        elif name == "Set Countdown Timer":
            self.timer = change(self.timer, a[0], int(a[1]))
        elif name == "Create Unit":
            self.units += [[a[0], a[1], self.where[a[3]]] for _ in range(int(a[2]))]
        elif name in ("Remove Unit", "Kill Unit"):
            self.units = [u for u in self.units if not (u[0] == a[0] and a[1] in (u[1], "Any unit"))]
        elif name == "Remove Unit At Location":
            self.units = [u for u in self.units
                          if not (u[0] == a[0] and u[1] == a[1] and u[2] == self.where[a[3]])]
        elif name == "Move Location":
            found = [u[2] for u in self.units if u[0] == a[0] and u[1] == a[1]
                     and (a[2] == "Anywhere" or u[2] == self.where[a[2]])]
            self.where[a[3]] = found[0] if found else self.where.get(a[2])
        elif name == "Display Text Message":
            self.said.append((me, a[1]))
        elif name in ("Victory", "Defeat"):
            self.ended[me] = name

    def cycle(self):
        for who in self.people + ["Player 7", "Player 8"]:
            spent = []
            for t in self.live[who]:
                _owners, conds, acts = t
                if all(self.holds(who, *c) for c in conds):
                    if ("Preserve Trigger", []) not in acts:
                        spent.append(t)
                    for a in acts:
                        self.act(who, *a)
            if spent:
                self.live[who] = [t for t in self.live[who] if t not in spent]
        step = 1 / recipe.CYCLES / recipe.TIMER_UNIT
        self.clock += step
        self.timer = max(0, self.timer - step)

    def run(self, seconds, until=None):
        for _ in range(round(seconds * recipe.CYCLES)):
            self.cycle()
            if until and until():
                return True
        return False

    def phase(self):
        return self.deaths.get(("Player 8", recipe.VAR["phase"]), 0)

    def heard(self, key):
        return sum(f"#{key}#" in s for _w, s in self.said)

    def go(self, spot, who="Player 1"):
        for u in self.units:
            if u[0] == who and u[1] == HERO:
                u[2] = spot

    def foes(self):
        return self.count("Player 8", "Any unit")


class Data(unittest.TestCase):
    def test_city_and_places(self):
        rows = recipe.load_city()
        places = recipe.load("places.json")
        self.assertEqual(len(places["search"]), 14)
        for s in places["search"]:
            for key in ("building", "pad", "nap"):
                x, y = s[key]
                self.assertNotIn(rows[y // 2][x // 2], "#~", (s["name"], key))

    def test_no_eud_and_limits(self):
        text, *_ = script()
        self.assertNotIn("EUD", text)
        self.assertNotIn("Memory", text)
        for n in re.findall(r'Deaths\("[^"]+", "[^"]+", [A-Z][a-z]+ ?[a-z]*, (\d+)\)', text):
            self.assertLess(int(n), 100000)

    def test_colors_are_safe(self):
        text, *_ = script()
        self.assertLessEqual(set(re.findall(r"\\x([0-9A-F]{2})", text)), {"02", "03", "04", "05", "06", "07", "11"})

    def test_bad_options(self):
        for bad in (["--nights", "4"], ["--night-seconds", "20"], ["--reserve", "10"], ["--unit", "nobody=Terran Marine"],
                    ["--add", os.path.join(EX, "alpha.txt")]):
            with self.assertRaises(SystemExit):
                args(*bad)

    def test_horde_and_nights(self):
        _t, rules, *_ = script("--nights", "1", "--horde", "2")
        self.assertEqual(len(rules["nights"]), 1)
        self.assertEqual(rules["nights"][0]["waves"][0]["walker"], 6)


class Flow(unittest.TestCase):
    def world(self, *extra, people=1, luck=lambda: False):
        text, self.rules, places, _theme = script(*extra)
        w = World(text, places, people, luck)
        w.run(40, lambda: w.phase() == 1)
        return w

    def night_foes(self, night, people=1, dark=0):
        kinds = self.rules["foes"]
        got = sum(x.get(k, 0) + (people - 1) * x.get("more", {}).get(k, 0) for x in night["waves"] for k in kinds)
        return got + dark * sum(night["blackout"].values())

    def whole_game(self, *extra):
        """혼자 끝까지. 미네랄을 하나도 안 줍고 가진 것으로 발전기를 돌린다."""
        w = self.world(*extra)
        self.assertEqual(w.count("Player 2", HERO), 0, "빈 자리의 유닛은 치워야 한다")
        self.assertEqual(w.count("Player 1", "Map Revealer"), 0)
        sec, ore = self.rules["seconds"], self.rules["start"]["scrap"]
        nights, dark, before = self.rules["nights"], 0, 0
        for n, night in enumerate(nights, 1):
            self.assertTrue(w.run(20, lambda: w.phase() == 2 * n - 1), f"낮 {n}")
            self.assertEqual(w.foes() - before, sum(s[2] for s in night["sleepers"]), f"낮 {n} 의 좀비")
            self.assertTrue(w.run(sec["day"] + 5, lambda: w.phase() == 2 * n), f"밤 {n}")
            before = w.foes()
            w.run(sec["night"] - 3)
            short = ore < night["fuel"]
            ore -= 0 if short else night["fuel"]
            dark += short
            self.assertEqual(w.money[("Player 1", "ore")], ore, f"밤 {n} 의 발전기 값")
            self.assertEqual(w.foes() - before, self.night_foes(night, 1, short), f"밤 {n} 의 떼")
            before = w.foes()
        self.assertEqual(w.heard("fuel_short"), dark)
        self.assertEqual(w.heard("wave"), sum(len(n["waves"]) for n in nights), "떼마다 한 번씩 알린다")
        self.assertTrue(w.run(10, lambda: w.phase() == 2 * len(nights) + 1))
        w.run(1)
        self.assertEqual(w.count("Player 7", "Terran Dropship"), 1)
        w.go(w.where["ship"])
        w.run(8)
        self.assertEqual(w.ended, {"Player 1": "Victory"})
        return dark

    def test_whole_game_alone(self):
        self.assertEqual(self.whole_game(), 1, "안 뒤지면 셋째 밤에는 불이 꺼진다")

    def test_add_a_night(self):
        self.whole_game("--add", os.path.join(EX, "fourth-night.json"))
        self.assertEqual(len(self.rules["nights"]), 4)

    def test_add_a_building(self):
        w = self.world("--add", os.path.join(EX, "toolshop.json"))
        spot = len(w.places["search"]) - 1
        self.assertEqual(w.places["search"][spot]["kind"], "toolshop")
        ore = w.money[("Player 1", "ore")]
        w.go(f"pad {spot}")
        w.run(self.rules["seconds"]["search"] + 1)
        self.assertEqual(w.money[("Player 1", "ore")] - ore, self.rules["loot"]["toolshop"][3]["scrap"])

    def test_extra_triggers(self):
        w = self.world("--extra-triggers", os.path.join(EX, "alpha.txt"), "--add", os.path.join(EX, "alpha.json"))
        boss = ("Player 8", "Hunter Killer (Hydralisk)")
        w.run(400, lambda: w.phase() == 3)
        self.assertEqual(w.count(*boss), 0)
        w.run(400, lambda: w.phase() == 4)
        w.run(5)
        self.assertEqual(w.count(*boss), 1, "둘째 밤에 한 마리만")
        ore = w.money[("Player 1", "ore")]
        w.deaths[boss] = 1
        w.run(5)
        self.assertEqual(w.money[("Player 1", "ore")], ore + 60)
        self.assertTrue(w.run(100, lambda: w.phase() == 5), "진행은 그대로여야 한다")

    def test_more_people_more_foes(self):
        for people in (1, 4):
            w = self.world(people=people)
            w.run(self.rules["seconds"]["day"] + 5, lambda: w.phase() == 2)
            before = w.foes()
            w.run(self.rules["seconds"]["night"] - 3)
            self.assertEqual(w.foes() - before, self.night_foes(self.rules["nights"][0], people))

    def test_every_loot(self):
        for bits in (1, 2, 4, 0):
            flips = iter([])
            w = self.world("--day-seconds", "200", luck=lambda: next(flips, False))
            w.run(1)
            for k, spot in enumerate(w.places["search"]):
                flips = iter([bool(bits & 1), bool(bits & 2), bool(bits & 4)])
                scrap, cure = (w.money.get(("Player 1", r), 0) for r in ("ore", "gas"))
                foes = w.foes()
                w.go(f"pad {k}")
                w.run(self.rules["seconds"]["search"] + 1)
                want = self.rules["loot"][spot["kind"]][0 if bits & 1 else 1 if bits & 2 else 2 if bits & 4 else 3]
                self.assertEqual(w.money[("Player 1", "ore")] - scrap, want.get("scrap", 0), spot["name"])
                self.assertEqual(w.money[("Player 1", "gas")] - cure, want.get("medicine", 0), spot["name"])
                self.assertEqual(w.foes() - foes, want.get("walker", 0), spot["name"])
                w.units = [u for u in w.units if u[0] != "Player 8"]      # 물리기 전에 치운다
                self.assertEqual(w.count("Player 7", recipe.BEACON, f"pad {k}"), 0, "뒤진 곳은 비콘이 사라진다")
                w.run(5)            # 계속 서 있어도 또 나오지 않는다
                self.assertEqual(w.money[("Player 1", "ore")] - scrap, want.get("scrap", 0))

    def test_each_person_searches_once(self):
        w = self.world(people=2)
        for who in w.people:
            self.assertEqual(w.count("Player 7", recipe.BEACON, "pad 0"), 1, "둘 다 뒤질 때까지 남는다")
            ore = w.money[(who, "ore")]
            w.go("pad 0", who)
            w.run(4)
            self.assertGreater(w.money[(who, "ore")], ore)
            w.go("rally", who)
        w.run(1)
        self.assertEqual(w.count("Player 7", recipe.BEACON, "pad 0"), 0)
        w.run(400, lambda: w.phase() == 3)
        self.assertEqual(w.count("Player 7", recipe.BEACON, "pad 0"), 0, "다음 날에도 다시 차지 않는다")

    def bite(self, w):
        w.units.append(["Player 8", "Zerg Zergling", w.where["pad 1"]])
        w.go("pad 1")
        w.run(self.rules["seconds"]["bite"] + 1)
        self.assertEqual(w.heard("bitten"), 1)

    def test_infection_cured(self):
        w = self.world()
        self.bite(w)
        w.go("clinic")
        gas = w.money[("Player 1", "gas")]
        w.run(1)
        self.assertEqual(w.heard("cured"), 1)
        self.assertEqual(w.money[("Player 1", "gas")], gas - 1)

    def test_infection_turns_then_reserve_then_defeat(self):
        w = self.world("--medicine", "0", "--reserve", "1")
        self.bite(w)
        w.run(self.rules["seconds"]["infection"] + 1)
        self.assertEqual(w.heard("turned"), 1)
        self.assertEqual(w.count("Player 1", HERO), 0)
        w.run(self.rules["seconds"]["revive"] + 1)
        self.assertEqual(w.count("Player 1", HERO), 1)
        self.assertEqual(w.heard("revive"), 1)
        w.units = [u for u in w.units if u[1] != HERO]
        w.run(6)
        self.assertEqual(w.ended, {"Player 1": "Defeat"})
        self.assertEqual(w.heard("lose_all"), 1)

    def test_radio_lost(self):
        w = self.world()
        w.units = [u for u in w.units if u[1] != "Terran Engineering Bay"]
        w.run(2)
        self.assertEqual(w.ended, {"Player 1": "Defeat"})
        self.assertEqual(w.heard("lose_radio"), 1)

    def test_left_behind_and_every_pickup(self):
        for pick in range(4):
            a, b = recipe.dist_switches(pick)
            flips = iter([])
            w = self.world("--nights", "1", "--day-seconds", "20", people=2, luck=lambda: next(flips, False))
            w.run(60, lambda: w.phase() == 2)
            w.run(self.rules["seconds"]["night"] - 2)
            flips = iter([a, b])
            w.run(5)
            self.assertEqual(w.where["ship"], f"pickup {pick}")
            w.go(f"pickup {pick}")
            w.run(self.rules["seconds"]["escape"] + 5)
            self.assertEqual(w.ended, {"Player 1": "Victory", "Player 2": "Defeat"})

    def test_revive_at_dawn(self):
        w = self.world("--reserve", "0", people=2)
        w.units = [u for u in w.units if not (u[0] == "Player 2" and u[1] == HERO)]
        w.run(400, lambda: w.phase() == 3)
        w.run(1)
        self.assertEqual(w.count("Player 2", HERO), 1)


@unittest.skipUnless(os.environ.get("SPLASH_CLI") and os.environ.get("SC_INSTALL"),
                     "SPLASH_CLI 와 SC_INSTALL 이 있어야 맵을 만든다")
class Build(unittest.TestCase):
    def make(self, out, *extra):
        return subprocess.run([sys.executable, os.path.join(HERE, "recipe.py"), out, *extra],
                              capture_output=True, text=True, stdin=subprocess.DEVNULL)

    def test_swap_units_and_theme(self):
        swap = {"survivor": "Fenix (Zealot)", "officer": "Terran Ghost", "walker": "Protoss Zealot",
                "spitter": "Protoss Dragoon", "giant": "Torrasque (Ultralisk)", "rescue": "Terran Science Vessel",
                "store": "Terran Machine Shop", "radio": "Protoss Forge"}
        theme = recipe.load("theme.json")

        def mark(node):
            if isinstance(node, dict):
                return {k: v if k == "_설명" else mark(v) for k, v in node.items()}
            if isinstance(node, list):
                return [mark(v) for v in node]
            return "새글 " + "".join(re.findall(r"\{[^}]*\}", node))
        new = mark(theme)
        for k in new["units"]:
            new["units"][k] = f"새 {k}"
        with tempfile.TemporaryDirectory() as tmp:
            path, out, log = (os.path.join(tmp, f) for f in ("t.json", "m.scx", "m.txt"))
            with open(path, "w", encoding="utf-8") as f:
                json.dump(new, f, ensure_ascii=False)
            got = self.make(out, "--theme", path, "--triggers", log, *sum((["--unit", f"{k}={v}"] for k, v in swap.items()), []))
            self.assertEqual(got.returncode, 0, got.stderr)
            with open(log, encoding="utf-8") as f:
                text = f.read()
            cli = recipe.Cli(out)
            strings = cli.run("string", "list", out)
            base = recipe.load("rules.json")["units"]
            placed = {u["type_name"] for u in cli.units()}
            for role, unit in swap.items():
                self.assertNotIn(f'"{base[role]}"', text, role)
                self.assertNotIn(base[role], placed, role)
            left = [x for x in strings.split("\n") if not x.startswith("  문자열") and re.search("[가-힣]", x) and "새" not in x]
            self.assertEqual(left, [], "테마에서 오지 않은 글이 남아 있다")

    def test_build_with_everything_added(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, log = os.path.join(tmp, "m.scx"), os.path.join(tmp, "m.txt")
            got = self.make(out, "--triggers", log, "--extra-triggers", os.path.join(EX, "alpha.txt"),
                            *sum((["--add", os.path.join(EX, f)] for f in ("fourth-night.json", "toolshop.json", "alpha.json")), []))
            self.assertEqual(got.returncode, 0, got.stderr)
            cli = recipe.Cli(out)
            self.assertIn("철물점", cli.run("string", "list", out))
            self.assertIn("Terran Machine Shop", {u["type_name"] for u in cli.units()})
            with open(log, encoding="utf-8") as f:
                self.assertIn("Hunter Killer (Hydralisk)", f.read())

    def test_only_used_buttons_are_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, chk = os.path.join(tmp, "m.scx"), os.path.join(tmp, "m.chk")
            self.assertEqual(self.make(out).returncode, 0)
            recipe.Cli(out).run("chk", out, chk)
            with open(chk, "rb") as f:
                raw = f.read()
        found, at = {}, 0
        while at + 8 <= len(raw):
            size = int.from_bytes(raw[at + 4:at + 8], "little")
            found[raw[at:at + 4]] = raw[at + 8:at + 8 + size]
            at += 8 + size
        units, up, tech = found[b"PUNI"], found[b"PUPx"], found[b"PTEx"]
        for p in range(4):
            can = {i for i in range(228) if (units[2736 + i] if units[2964 + p * 228 + i] else units[p * 228 + i])}
            self.assertEqual(can, {0, 109, 125}, "마린, 서플라이, 벙커만 열려 있어야 한다")
            for i in range(61):
                self.assertEqual(up[1464 + i] if up[1586 + p * 61 + i] else up[p * 61 + i], 0, f"업그레이드 {i}")
            for i in range(44):
                self.assertEqual(tech[1056 + i] if tech[1144 + p * 44 + i] else tech[p * 44 + i], 0, f"기술 {i}")

    def test_refuses_units_that_break_the_game(self):
        with tempfile.TemporaryDirectory() as tmp:
            for pair in ("ally=Terran Ghost", "walker=Zerg Hydralisk", "survivor=Terran Wraith",
                         "rescue=Terran Marine", "walker=Protoss Dark Templar", "radio=Terran Bunker"):
                got = self.make(os.path.join(tmp, "m.scx"), "--unit", pair)
                self.assertNotEqual(got.returncode, 0, pair)
                self.assertNotIn("Traceback", got.stderr, pair)


if __name__ == "__main__":
    unittest.main()
