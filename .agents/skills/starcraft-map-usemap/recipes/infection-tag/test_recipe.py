#!/usr/bin/env python3
"""감염 술래잡기 레시피 검사. 참고한 맵 없이 돈다.

    python3 test_recipe.py            # 전부
    python3 test_recipe.py Flow       # 트리거 흐름만 (설치본도 CLI 도 필요 없다)

트리거 글을 작은 해석기로 돌려 감염·조명탄·무전기·승패가 이어지는지, 컴퓨터 술래가 서 있지 않는지 본다.
SPLASH_CLI 와 SC_INSTALL 이 있으면 맵도 만들어 글·유닛 바꾸기와 더 얹기를 본다.
"""
import json
import math
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import recipe  # noqa: E402

EX = os.path.join(HERE, "examples")
MARK = "@"
HANGUL = re.compile("[가-힣]")
P8, P7 = "Player 8", "Player 7"
READY = all(os.environ.get(k) for k in ("SPLASH_CLI", "SC_INSTALL"))


def configure(*extra):
    return recipe.configure(recipe.parser().parse_args(["x.scx", *extra]))


def marked(theme):
    """모든 글 앞에 표시를 붙인다. 테마를 거치지 않은 글이 있으면 표시가 없어 드러난다."""
    if isinstance(theme, dict):
        return {k: marked(v) for k, v in theme.items()}
    if isinstance(theme, list):
        return [marked(v) for v in theme]
    return MARK + theme


class Unit:
    def __init__(self, owner, kind, x, y):
        self.owner, self.kind, self.x, self.y, self.goal = owner, kind, x, y, None


class World:
    """트리거를 도는 순서 그대로 돌린다. 유닛은 벽 없이 곧장 걷는다. 단위는 타일이다."""

    LINE = re.compile(r"^\t(.+?)\((.*)\);$", re.M)
    ARG = re.compile(r'\s*(?:"((?:[^"\\]|\\.)*)"|([^,"]+))')
    SPEED = {k: v * (1 / 0.042) / 32 / recipe.CYCLES for t in recipe.SPEED.values() for k, v in t.items()}

    def __init__(self, people, *extra, seed=1):
        self.rules, self.places, theme = configure(*extra)
        theme["messages"] = {k: f"#{k}#" + "".join(re.findall(r"\{[^}]*\}", v)) for k, v in theme["messages"].items()}
        self.text = recipe.Script(self.rules, self.places, theme).build()
        self.u, self.rng, self.box, self.units = self.rules["units"], random.Random(seed), {}, []
        # 로케이션 자리는 실제로 맵을 만드는 함수에게서 그대로 얻는다.
        maker = recipe.Builder.__new__(recipe.Builder)
        maker.rules, maker.places, maker.theme, maker.u = self.rules, self.places, theme, self.u
        maker.area = lambda name, at, w, h: self.box.__setitem__(name, [at[0], at[1], w / 2, h / 2])
        maker.locations()
        for flag, path in zip(extra, extra[1:]):
            with open(path if flag.startswith("--extra") else os.devnull, encoding="utf-8") as f:
                if flag == "--extra-triggers":
                    self.text += recipe.SEP + recipe.tokens(f.read().strip(), self.rules)
                elif flag == "--extra-objects":
                    more = json.load(f)
                    for v in more["locations"]:
                        maker.area(v["name"], v["at"], *v["size"])
                    self.units += [Unit(f"Player {v['owner']}", v["type"], *v["at"]) for v in more["units"]]
        self.people = [f"Player {i}" for i in range(1, people + 1)]
        self.units += [Unit(f"Player {i}", self.u["runner"], *at) for i, at in enumerate(self.places["start"], 1)]
        for t in self.places["tunnels"]:
            self.units += [Unit(P7, recipe.HOLE_PAD, *t[e]["pad"]) for e in "ab"]
        self.live = {w: [] for w in [*recipe.HUMANS, P7, P8]}
        for block in self.text.split(recipe.SEP.strip()):
            cond, act = block.split("Actions:")
            acts = self.calls(act)
            if {n for n, _ in acts} <= {"Wait", "Preserve Trigger"}:     # 하이퍼 트리거
                continue
            one = (self.calls(cond), acts, any(n == "Preserve Trigger" for n, _ in acts))
            for who in re.findall(r'"([^"]+)"', block.strip().split("\n")[0]):
                self.live[who].append(one)
        self.deaths, self.switch, self.money, self.said, self.ended = {}, {}, {}, [], {}
        self.timer = self.clock = 0.0

    def calls(self, part):
        return [(n, [a or b.strip() for a, b in self.ARG.findall(v)]) for n, v in self.LINE.findall(part)]

    # -- 유닛 ---------------------------------------------------------
    def isa(self, u, kind):
        bodies = (self.u["runner"], self.u["zombie"], self.u["fast_zombie"])
        return kind in (u.kind, "Any unit") or kind == "Men" and u.kind in bodies

    def find(self, who, kind, where="Anywhere"):
        out = [u for u in self.units if (who == "All players" or u.owner == who) and self.isa(u, kind)]
        if where == "Anywhere":
            return out
        x, y, w, h = self.box[where]
        return [u for u in out if abs(u.x - x) <= w and abs(u.y - y) <= h]

    def drop(self, gone):
        self.units = [u for u in self.units if not any(u is g for g in gone)]

    def holds(self, me, name, a):
        a = [me if x == recipe.ME else x for x in a]
        test = lambda v, how, n: {"At least": v >= int(n), "At most": v <= int(n), "Exactly": v == int(n)}[how]
        if name == "Always":
            return True
        if name == "Deaths":
            return test(self.deaths.get((a[0], a[1]), 0), a[2], a[3])
        if name == "Bring":
            return test(len(self.find(a[0], a[1], a[2])), a[3], a[4])
        if name == "Command":
            return test(len(self.find(a[0], a[1])), a[2], a[3])
        if name == "Switch":
            return self.switch.get(a[0], False) == (a[1] == "set")
        if name == "Accumulate":
            return test(self.money.get((a[0], a[3]), 0), a[1], a[2])
        if name == "Countdown Timer":
            return test(math.ceil(self.timer), a[0], a[1])
        if name == "Elapsed Time":
            return test(int(self.clock), a[0], a[1])
        raise AssertionError(f"모르는 조건 {name}")

    def act(self, me, name, a):
        a = [me if x == recipe.ME else x for x in a]
        change = lambda old, how, n: {"Set To": int(n), "Add": old + int(n), "Subtract": max(0, old - int(n))}[how]
        if name == "Set Deaths":
            self.deaths[a[0], a[1]] = change(self.deaths.get((a[0], a[1]), 0), a[2], a[3])
        elif name == "Set Switch":
            self.switch[a[0]] = self.rng.random() < .5 if a[1] == "randomize" else a[1] == "set"
        elif name == "Set Resources":
            self.money[a[0], a[3]] = change(self.money.get((a[0], a[3]), 0), a[1], a[2])
        elif name == "Set Countdown Timer":
            self.timer = change(self.timer, a[0], a[1])
        elif name == "Create Unit":
            self.units += [Unit(a[0], a[1], *self.box[a[3]][:2]) for _ in range(int(a[2]))]
        elif name == "Remove Unit":
            self.drop(self.find(a[0], a[1]))
        elif name == "Remove Unit At Location":
            got = self.find(a[0], a[1], a[3])
            self.drop(got if a[2] == "All" else got[:int(a[2])])
        elif name == "Move Unit":
            for u in self.find(a[0], a[1], a[3]):
                u.x, u.y, u.goal = *self.box[a[4]][:2], None
        elif name == "Move Location":
            got = self.find(a[0], a[1], a[2])
            if got:
                self.box[a[3]][:2] = [got[0].x, got[0].y]
        elif name == "Order":
            for u in self.find(a[0], a[1], a[2]):
                u.goal = tuple(self.box[a[3]][:2])
        elif name == "Display Text Message":
            self.said.append((me, a[1]))
        elif name in ("Victory", "Defeat"):
            self.ended[me] = name

    def cycle(self):
        for who in [*self.people, P7, P8]:
            keep = []
            for t in self.live[who]:
                conds, acts, again = t
                fire = all(self.holds(who, *c) for c in conds)
                if fire:
                    for a in acts:
                        self.act(who, *a)
                if again or not fire:
                    keep.append(t)
            self.live[who] = keep
        for u in self.units:
            if u.goal and u.kind in self.SPEED:
                dx, dy, step = u.goal[0] - u.x, u.goal[1] - u.y, self.SPEED[u.kind]
                far = math.hypot(dx, dy)
                u.x, u.y = u.goal if far <= step else (u.x + dx / far * step, u.y + dy / far * step)
        tick = 1 / recipe.CYCLES / recipe.TIMER_UNIT
        self.clock += tick
        self.timer = max(0, self.timer - tick)

    def run(self, seconds, until=None):
        for _ in range(round(seconds * recipe.CYCLES)):
            self.cycle()
            if until and until():
                return True
        return False

    # -- 검사하는 쪽에서 쓰는 것 -----------------------------------------
    def var(self, who, name):
        return self.deaths.get((who, recipe.VAR[name]), 0)

    def heard(self, who, key):
        return sum(w == who and f"#{key}#" in s for w, s in self.said)

    def me(self, who="Player 1"):
        return self.find(who, "Men")[0]

    def go(self, x, y, who="Player 1"):
        u = self.me(who)
        u.x, u.y, u.goal = x, y, None

    def begin(self):
        """감염자가 나온 직후까지 돌린다."""
        assert self.run(20, lambda: self.var(P8, "phase") == recipe.PLAY)
        self.run(0.5)
        return self

    def clear_foes(self):
        """컴퓨터 감염자를 치워 한 가지 규칙만 본다."""
        self.drop(self.find(P8, "Men"))

    def crew(self):
        return [p for p in self.people if self.var(p, "role") == 1]


class Flow(unittest.TestCase):
    def test_alone_start_and_absent_players(self):
        w = World(1)
        w.run(5)
        self.assertEqual([len(w.find(h, "Any unit")) for h in recipe.HUMANS], [1, 0, 0, 0, 0, 0])
        w.begin()
        self.assertEqual(w.crew(), ["Player 1"])
        self.assertEqual(len(w.find(P8, "Men")), w.rules["horde"][0]["crowd"][0])
        self.assertEqual(w.heard("Player 1", "go"), 1)

    def test_computer_never_stands_still(self):
        """혼자일 때 멀리 도망친 대원이 가만히 있어도 컴퓨터 감염자는 계속 움직이고 마침내 잡는다."""
        w = World(1).begin()
        w.go(8, 51)
        w.deaths["Player 1", recipe.VAR["safe"]] = 10 ** 6      # 잡히지 않게 두고 움직임만 본다
        still, last, longest = {}, {}, 0
        for _ in range(80 * recipe.CYCLES):
            w.go(8 + 30 * (w.clock % 40 > 20), 51)              # 가끔 멀리 옮겨 다닌다
            w.cycle()
            now = [(round(u.x, 2), round(u.y, 2)) for u in w.find(P8, "Men")]
            for i, at in enumerate(now):
                near = math.hypot(at[0] - w.me().x, at[1] - w.me().y) < 1.5
                still[i] = still.get(i, 0) + 1 if last.get(i) == at and not near else 0
                last[i] = at
                longest = max(longest, still[i])
        self.assertLess(longest / recipe.CYCLES, recipe.ROAM_STEP + 0.5)
        w = World(1).begin()
        w.go(8, 51)
        self.assertTrue(w.run(90, lambda: not w.crew()))

    def test_touch_turns_runner_and_loses_alone(self):
        w = World(1).begin()
        w.money["Player 1", "ore"] = 0
        foe = w.find(P8, "Men")[0]
        w.go(foe.x, foe.y)
        w.run(0.5)
        self.assertEqual(w.var("Player 1", "role"), 2)
        self.assertEqual(w.me().kind, w.u["zombie"])
        w.run(5)
        self.assertEqual(w.ended["Player 1"], "Defeat")
        self.assertEqual((w.heard("Player 1", "lose_alone"), w.heard("Player 1", "new_goal")), (1, 0))

    def test_flare_saves_once(self):
        w = World(1).begin()
        foe = w.find(P8, "Men")[0]
        foe.x, foe.y = 40, 40
        w.go(40, 40)
        w.run(0.2)
        self.assertEqual((w.var("Player 1", "role"), w.money["Player 1", "ore"], w.heard("Player 1", "flare_used")), (1, 0, 1))
        self.assertLess(math.dist((foe.x, foe.y), w.places["nest"]), 3)

    def test_radio_cuts_time_and_calls_zombies(self):
        w = World(1).begin()
        for u in w.find(P8, "Men"):
            u.x, u.y = 60, 4
        spot = w.places["radios"][2]["pad"]
        w.go(*spot)
        before = w.timer
        w.run(1)
        self.assertTrue(all(u.y > 5 for u in w.find(P8, "Men")))     # 소리를 듣고 내려온다
        w.run(w.rules["radio"]["hold"])
        self.assertTrue(w.switch["radio on 2"])
        self.assertAlmostEqual(before - w.timer, (5 + w.rules["radio"]["cut"]) / recipe.TIMER_UNIT, delta=1.5)
        self.assertEqual(w.money["Player 1", "gas"], 4)

    def test_leaving_the_pad_starts_over(self):
        w = World(1).begin()
        w.clear_foes()
        spot = w.places["radios"][0]["pad"]
        for _ in range(3):
            w.go(*spot)
            w.run(w.rules["radio"]["hold"] - 1)
            w.go(30, 40)
            w.run(0.5)
        self.assertFalse(w.switch.get("radio on 0", False))

    def test_crate_gives_flares_up_to_max(self):
        w = World(1).begin()
        w.clear_foes()
        for k in range(3):
            w.go(*w.places["crates"][k]["pad"])
            w.run(3)
        self.assertEqual(w.money["Player 1", "ore"], w.rules["flares"]["max"])
        self.assertEqual(w.heard("Player 1", "crate_full"), 1)
        self.assertEqual(len(w.find(P7, recipe.CRATE_PAD)), 2)
        w.go(30, 40)
        w.run(w.rules["crate"]["refill"])
        self.assertEqual(len(w.find(P7, recipe.CRATE_PAD)), 3)

    def test_tunnel_moves_runner_only_and_reopens(self):
        w = World(1).begin()
        w.clear_foes()
        t = w.places["tunnels"][0]
        w.go(*t["a"]["pad"])
        w.run(0.2)
        self.assertEqual((w.me().x, w.me().y), tuple(t["b"]["out"]))
        self.assertEqual(len(w.find(P7, recipe.HOLE_PAD)), 4)
        w.go(*t["a"]["pad"])
        w.run(1)
        self.assertEqual((w.me().x, w.me().y), tuple(t["a"]["pad"]))
        w.go(30, 40)
        w.run(w.rules["tunnel_refill"])
        self.assertEqual(len(w.find(P7, recipe.HOLE_PAD)), 6)

    def test_first_zombies_for_every_crowd(self):
        for n in range(1, 7):
            for seed in range(4):
                w = World(n, seed=seed).begin()
                w.run(1)
                self.assertEqual(n - len(w.crew()), w.rules["first_zombies"][n - 1], (n, seed))
                self.assertEqual(w.var(P8, "phase"), recipe.PLAY)

    def test_catch_does_not_chain_and_result_depends_on_catches(self):
        w = World(4, seed=3).begin()
        w.clear_foes()
        w.live[P8] = [t for t in w.live[P8] if not any(n == "Create Unit" and a[0] == P8 for n, a in t[1])]
        host = next(p for p in w.people if w.var(p, "role") == 2)
        crew = w.crew()
        for i, p in enumerate(crew):
            w.money[p, "ore"] = 0
            w.go(20 + 20 * (i == 2), 40, p)
        w.go(20, 40, host)
        w.run(0.3)
        self.assertEqual(len(w.crew()), 2)                         # 붙어 있던 두 명이 한꺼번에 넘어가지 않는다
        w.run(5)
        self.assertEqual(len(w.crew()), 1)
        self.assertEqual(w.me(host).kind, w.u["fast_zombie"])
        self.assertEqual(sum(w.heard(p, "new_goal") for p in w.people), 2)
        w.go(*[w.me(host).x, w.me(host).y], w.crew()[0])
        w.run(6)
        self.assertEqual(w.ended[host], "Victory")
        for p in crew:
            self.assertEqual(w.ended[p], "Victory" if w.var(p, "catches") else "Defeat")

    def test_time_up_crew_wins(self):
        w = World(2).begin()
        w.clear_foes()
        w.live[P8] = [t for t in w.live[P8] if not any(n == "Create Unit" and a[0] == P8 for n, a in t[1])]
        runner = w.crew()[0]
        w.go(8, 51, runner)
        other = next(p for p in w.people if p != runner)
        self.assertFalse(w.run(100, lambda: w.ended))
        self.assertEqual(w.me(other).kind, w.u["fast_zombie"])     # 오래 굶으면 빨라진다
        w.run(w.rules["rescue"])
        self.assertEqual((w.ended[runner], w.ended[other]), ("Victory", "Defeat"))

    def test_howl_turns_every_computer_zombie_fast_and_back(self):
        w = World(1).begin()
        w.deaths["Player 1", recipe.VAR["safe"]] = 10 ** 6
        w.run(w.rules["howl"]["every"] + 1)
        self.assertEqual({u.kind for u in w.find(P8, "Men")}, {w.u["fast_zombie"]})
        self.assertEqual(w.heard("Player 1", "howl_crew"), 1)
        w.run(w.rules["howl"]["lasts"] + 1)
        self.assertEqual({u.kind for u in w.find(P8, "Men")}, {w.u["zombie"]})

    def test_messages_do_not_flood(self):
        """비콘과 구멍에 오래 서 있거나 돌아다녀도 같은 글이 바퀴마다 되풀이되지 않는다."""
        w = World(3, seed=5).begin()
        spots = [s["pad"] for k in ("radios", "crates") for s in w.places[k]]
        spots += [t[e]["pad"] for t in w.places["tunnels"] for e in "ab"]
        last = set()
        for n in range(100 * recipe.CYCLES):
            if n % (7 * recipe.CYCLES) == 0:
                for p in w.people:
                    w.go(*w.rng.choice(spots), p)
            w.said.clear()
            w.cycle()
            now = set(w.said)
            self.assertFalse(now & last)
            last = now

    def test_extras_run(self):
        w = World(1, "--extra-triggers", f"{EX}/hidden-flare.txt", "--extra-objects", f"{EX}/hidden-flare.json",
                  "--extra-triggers", f"{EX}/long-howl.txt").begin()
        w.go(57, 30)
        w.run(0.2)
        self.assertEqual(w.money["Player 1", "ore"], 2)
        w.deaths["Player 1", recipe.VAR["safe"]] = 10 ** 6
        count = len(w.find(P8, "Men"))
        w.timer = 29
        w.run(1)
        self.assertEqual(len(w.find(P8, "Men")), count + 1)
        self.assertGreater(w.var(P8, "rush"), 0)


class Data(unittest.TestCase):
    def test_no_eud(self):
        text = World(1).text
        self.assertNotRegex(text, "EUD|Memory")
        self.assertLess(max(int(n) for n in re.findall(r'Deaths\([^)]*, (\d+)\)', text)), 100000)

    def test_variables_do_not_collide(self):
        names = list(recipe.VAR)
        people, foe = names[:names.index("phase")], names[names.index("phase"):]
        self.assertEqual(len({recipe.VAR[k] for k in people}), len(people))
        slots = [recipe.VAR[k] for k in foe] + recipe.COOLDOWN
        self.assertEqual(len(set(slots)), len(slots))
        used = {v for t in recipe.SPEED.values() for v in t} | set(configure()[0]["units"].values())
        self.assertFalse(used & {*recipe.VAR.values(), *recipe.COOLDOWN})

    def test_all_korean_comes_from_theme(self):
        rules, places, theme = configure()
        text = recipe.Script(rules, places, marked(theme)).build()
        for s in re.findall(r'"((?:[^"\\]|\\.)*)"', text):
            if HANGUL.search(s):
                self.assertIn(MARK, s)

    def test_text_style(self):
        text = json.dumps(recipe.load("theme.json"), ensure_ascii=False)
        self.assertNotRegex(text, r"을\(를\)|이\(가\)|은\(는\)|와\(과\)")
        for v in recipe.load("theme.json")["messages"].values():
            self.assertLessEqual(len(recipe.plain(v)), 50, v)

    def test_bad_values_are_refused(self):
        for bad in (["--howl-lasts", "40"], ["--rescue", "10"], ["--unit", "nobody=Terran Marine"]):
            with self.assertRaises(SystemExit):
                configure(*bad)
        for role, unit in (("runner", "Terran Marine"), ("zombie", "Terran Firebat")):
            with self.assertRaises(SystemExit):
                recipe.check_units({**configure()[0]["units"], role: unit}, {unit: {}, **{u: {} for u in configure()[0]["units"].values()}})


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 없어 맵을 만들지 않는다")
class Maps(unittest.TestCase):
    def make(self, *extra):
        path = os.path.join(self.dir.name, "m.scx")
        recipe.main([path, *extra])
        return path

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def cli(self, *args):
        return subprocess.run([os.environ["SPLASH_CLI"], *args], capture_output=True, text=True, check=True).stdout

    def write(self, name, value):
        path = os.path.join(self.dir.name, name)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False)
        return path

    def test_marked_theme_leaves_no_other_korean(self):
        path = self.make("--theme", self.write("t.json", marked(recipe.load("theme.json"))))
        strings = [s for s in self.cli("string", "list", path).splitlines() if re.match(r"\s*\d+\s", s)]
        korean = [s for s in strings if HANGUL.search(s)]
        self.assertGreater(len(korean), 40)
        self.assertFalse([s for s in korean if MARK not in s])

    def test_longer_lists_other_units_and_extras(self):
        rules, places = recipe.load("rules.json"), recipe.load("places.json")
        rules["horde"].append({"at": 90, "crowd": [1] * 6})
        rows = len(places["crates"])
        places["crates"].append({"name": "더한 상자", "building": [30, 26], "pad": [33, 26]})
        path = self.make("--rules", self.write("r.json", rules), "--places", self.write("p.json", places),
                         "--unit", "runner=Terran Medic", "--unit", "fast_zombie=Zerg Ultralisk", "--unit", "crate=Terran Academy",
                         "--extra-triggers", f"{EX}/hidden-flare.txt", "--extra-objects", f"{EX}/hidden-flare.json",
                         "--extra-triggers", f"{EX}/long-howl.txt")
        out = os.path.join(self.dir.name, "m.trg")         # 화면 출력은 중간이 잘린다
        self.cli("trigger", "show", path, out, "--install", os.environ["SC_INSTALL"])
        with open(out, encoding="utf-8") as f:
            text = f.read()
        self.assertIn(f"crate {rows}", text)
        self.assertIn("Terran Medic", text)
        self.assertNotIn("Terran Civilian", text)


if __name__ == "__main__":
    unittest.main()
