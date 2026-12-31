#!/usr/bin/env python3
"""레시피 시험. 배운 맵 없이 돈다.

    python3 test_recipe.py            # 모두 (SPLASH_CLI 와 SC_INSTALL 이 있어야 한다)
    python3 test_recipe.py Flow       # 트리거만. 나눠서 나란히 돌릴 때: Flow, Skill, Refuse, Built
"""
import copy
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest

import engine
import form
import kinds
import likeness
import recipe
import rules
import skill
from compare_maps import load, table

HERE = os.path.dirname(os.path.realpath(__file__))
NAMES = ("station", "desert")
STATS = recipe.unit_stats()
SCRIPTS = os.path.join(HERE, "..", "..", "scripts")


def design(name="station"):
    return recipe.load(os.path.join(HERE, "examples", name + ".json"))


def room(d, kind):
    return next(m for m in d["rooms"] if m["kind"] == kind)


def said(w, who, words):
    return [t for t, p, s in w.said if p == who and words in s]


def presets(path):
    """저장된 맵에서 Create Unit with Properties 가 게임에서 읽을 성질 → 그 성질로 나오는 유닛들. 트리거의 번호 M 은 M-1 째 자리를 읽는다."""
    chk, out = load(path), {}
    ids = {v["id"]: k for k, v in STATS.items()}
    for o in range(0, len(chk["TRIG"]) - 2399, 2400):
        for q in range(o + 320, o + 2368, 32):
            if chk["TRIG"][q + 26] == 11:
                slot, unit = struct.unpack_from("<IH", chk["TRIG"], q + 20)
                able, fields, _owner, _hp, _shield, energy, _ore, _hangar, state = struct.unpack_from("<HHBBBBIHH", chk["UPRP"], (slot - 1) * 20)
                what = "마나 100%" if fields & 8 and energy == 100 and not state else "무적" if able & state & 16 else "빈 자리"
                out.setdefault(what, set()).add(ids[unit])
    return out


class Flow(unittest.TestCase):
    """트리거를 그대로 돌려 본다."""

    def test_everyone_wins(self):
        for name in NAMES:
            d = design(name)
            for present in ((1,), (3,), (d["players"],), (2, 5), tuple(range(1, d["players"] + 1))):
                w = engine.run(d, STATS, present, neutral=len(present) != 1)
                self.assertEqual(w.ended, {f"Player {p}": "Victory" for p in present}, (name, present))
                self.assertEqual(w.ignored, [], "게임이 무시하는 자리에 적었다")
                self.assertFalse([u for u in w.units if u[1] == d["gate"]], "문이 안 열렸다")
                rooms = [s for _, s, ph in w.trail if ph == rules.PLAY]
                self.assertEqual(rooms, list(range(1, len(d["rooms"]) + 1)), "방을 건너뛰었다")

    def test_every_room_can_fail_and_retry(self):
        """방마다 한 번씩 져도 되살아나 다시 깬다."""
        for name in NAMES:
            d = design(name)
            solo = [n for n, m in enumerate(d["rooms"], 1) if m["kind"] != "bays"]
            d["lives"] = len(solo) + 1
            w = engine.run(d, STATS, (1,), good=lambda who, n, k: k != 1)
            self.assertEqual(w.ended, {"Player 1": "Victory"}, w.trail)
            self.assertEqual(w.score["Player 1", "Custom"], 1, "방마다 목숨이 하나씩만 줄어야 한다")

    def test_lives_run_out(self):
        d = design()
        w = engine.run(d, STATS, (1, 2), good=lambda who, n, k: who == "Player 2")
        self.assertEqual(w.ended, {"Player 1": "Defeat", "Player 2": "Victory"}, "떨어진 사람만 지고 남은 사람은 계속해야 한다")

    def test_one_alive(self):
        d = design()
        self.assertEqual(engine.run(d, STATS, (1,), "one", good=lambda who, n, k: k != 1).ended, {"Player 1": "Defeat"})
        w = engine.run(d, STATS, (1, 2), "one", good=lambda who, n, k: who == "Player 2" or k > 2)
        self.assertEqual(set(w.ended.values()), {"Victory"}, "한 명이 살아 있으면 되살아나 끝까지 가야 한다")

    def test_coin(self):
        d = design()
        w = engine.run(d, STATS, (1, 2, 3), "coin", good=lambda who, n, k: not (who == "Player 3" and n == 2))
        self.assertEqual(set(w.ended.values()), {"Defeat"})
        self.assertEqual(w.trail[-1][1], 2)

    def test_time_over(self):
        d = design()
        d["clock"] = 5
        self.assertEqual(engine.run(d, STATS, (1,), good=lambda who, n, k: False if n > 1 else True).ended, {"Player 1": "Defeat"})

    def test_leaver_frees_the_booth(self):
        """칸 안에서 나가도 다음 사람이 들어갈 수 있고, 모두 깬 것으로 세는 수도 맞다. 유닛이 중립으로 남든, 사라지든, 남았는데 트리거로 못 치우든 같다."""
        for name in NAMES:
            d = design(name)
            for n, m in enumerate(d["rooms"], 1):
                if m["kind"] == "bays":
                    continue
                for stays, neutral in ((True, True), (False, True), (True, False)):
                    def each(w):
                        if w.var("stage") == n and w.var("in", "Player 1") in range(1, 8) and "Player 1" not in w.ended:
                            w.leave("Player 1", stays)
                    w = engine.run(d, STATS, (1, 2), each=each, limit=6000, neutral=neutral)
                    self.assertEqual(w.ended, {"Player 1": "Left", "Player 2": "Victory"}, (name, m["id"], stays, neutral))
                    self.assertEqual(w.ignored, [])

    def test_values_live_where_the_game_keeps_them(self):
        """죽은 수는 P8 과 그 사람 자신의 것만 바꾼다. 빈 자리, 나간 자리, P9~P12 에 적으면 게임이 무시한다."""
        for name in NAMES:
            d = design(name)
            for t in engine.parse(rules.Rules(d, recipe.Say(d)).build()):
                for kind, a in t["if"] + t["do"]:
                    if kind in ("Deaths", "Set Deaths", "Create Unit", "Create Unit with Properties"):
                        self.assertIn(a[0], (rules.SYSTEM, rules.ME), (name, kind, a))
        for who in ("Player 1", "Player 9", "Player 12"):
            with self.assertRaisesRegex(ValueError, who):
                rules.fill(f'Set Deaths("{who}", "Terran Marine", Add, 1);', design())

    def test_busy_booth_bounces(self):
        d = design()
        i = next(n for n, m in enumerate(d["rooms"], 1) if m["kind"] == "gun")
        inside = []

        def each(w):
            if w.var("stage") == i and w.var("phase") == rules.PLAY:
                b = w.var("in", "Player 1")
                if 1 <= b <= 7 and not w.var("in", "Player 2"):
                    for u in w.find("Player 2", d["runner"]):
                        u[2:] = [*w.middle(f"r{i} door{b}"), None]
                inside.append((b, w.var("in", "Player 2")))
        w = engine.run(d, STATS, (1, 2), each=each)
        self.assertTrue(said(w, "Player 2", re.split("[\2-\7]", d["text"]["busy"])[1]))
        self.assertFalse([x for x in inside if x[0] == x[1] and 1 <= x[0] <= 7], "한 칸에 둘이 들어갔다")

    def test_no_building_under_tanks(self):
        """건물과 겹친 채 시즈하면 탱크가 죽는다(OpenBW). 발판도 건물이다."""
        d = design()
        where = recipe.locations(d)
        for name, x, y, *_ in recipe.fixed_units(d):
            for key, (a, b, w, h) in where.items():
                if key.endswith(" arena") and room(d, "siege")["id"] == d["rooms"][int(key[1:key.index("b")]) - 1]["id"] and a <= x / 32 <= a + w and b <= y / 32 <= b + h:
                    self.assertEqual(name, d["mark"], key)

    def test_runner_is_safe(self):
        """말은 늘 무적이어야 한다. 사람마다 조건 없이 바퀴마다 건다."""
        for name in NAMES:
            d = design(name)
            for t in engine.parse(rules.Rules(d, recipe.Say(d)).build().replace("Set Invincibility(", "Set Safety(")):
                if ("Set Safety", ["Current Player", d["runner"], "Anywhere", "enabled"]) in t["do"]:
                    self.assertEqual((t["if"], t["keep"], len(t["who"])), ([("Always", [])], True, d["players"]))
                    break
            else:
                self.fail(name)

    def test_no_flood(self):
        for name in NAMES:
            d = design(name)
            w = engine.run(d, STATS, tuple(range(1, d["players"] + 1)))
            for p in w.present:
                self.assertLess(len([1 for _, q, _ in w.said if q == p]), 12 * len(d["rooms"]))

    def test_variables_are_free(self):
        """값을 담는 칸으로 쓰는 유닛이 맵에 나오면 죽은 수가 저절로 바뀐다."""
        self.assertEqual(len(set(rules.VARS.values()) | set(rules.SPARE)), len(rules.VARS) + len(rules.SPARE))
        for name in NAMES:
            self.assertFalse(set(recipe.cast(design(name))) & (set(rules.VARS.values()) | set(rules.SPARE)))
        self.assertFalse((set(rules.VARS.values()) | set(rules.SPARE)) - set(STATS))

    def test_words_come_from_design(self):
        """글에 모두 표시를 붙이면 표시 없는 한글이 하나도 없어야 한다."""
        d = design()
        hide = lambda v: re.sub(r"\{[^{}]*\}|[가-힣]+", lambda m: re.sub(r"\|[^}]*", "", m[0]) if m[0][0] == "{" else "@", v)      # 자리표는 그대로 둔다
        d["text"] = {k: hide(v) if isinstance(v, str) else v for k, v in d["text"].items()}
        for m in d["rooms"]:
            m["text"] = {k: hide(v) for k, v in m["text"].items()}
        d["names"] = {k: "@" for k in d["names"]}
        self.assertEqual(re.findall("[가-힣]+", rules.Rules(d, recipe.Say(d)).build()), [])

    def test_extra_triggers(self):
        d = design()
        extra = 'Trigger({{people}}){\nConditions:\n\tDeaths({{phase}}, Exactly, {{WON}});\n\nActions:\n\tVictory();\n}'
        with self.assertRaises(ValueError):
            rules.fill(extra, d)
        ok = extra.replace("{{WON}}", "{{PLAY}}")
        self.assertEqual(engine.run(d, STATS, (1,), extra=ok).ended, {"Player 1": "Victory"})

    def test_extra_in_notes(self):
        """NOTES.md 의 얹는 예. 방을 깰 때마다 목숨이 하나 는다."""
        with open(os.path.join(HERE, "NOTES.md"), encoding="utf-8") as f:
            extra = re.search(r"```\n(Trigger\(.*?)```", f.read(), re.S)[1]
        d = design()
        w = engine.run(d, STATS, (1,), extra=extra)
        self.assertEqual(w.score["Player 1", "Custom"], rules.scale(d["lives"], 7)[0] + len(d["rooms"]))


class Skill(unittest.TestCase):
    def test_examples_are_fair(self):
        for name in NAMES:
            d = design(name)
            self.assertEqual(recipe.shape(d, STATS), [])
            self.assertEqual(skill.judge(d, skill.measure(d, STATS, 160, 160)), [], name)

    def test_unknown_siege_time(self):
        """시즈에 걸리는 시간은 재지 못했다. 40~90프레임 어디여도 깰 수 있어야 한다."""
        import random
        d = design()
        m = room(d, "siege")
        for frames in (40, 60, 75, 90):
            h = skill.Hand("보통", random.Random(1))
            wins = sum(skill.do_siege(m, d, STATS, h, frames)[0] for _ in range(80)) / 80
            self.assertGreater(wins, .3, frames)

    def test_better_hands_do_better(self):
        for name in NAMES:
            t = skill.measure(design(name), STATS, 160, 40)
            for n in t["sizes"]:
                self.assertLess(t["runs"]["서툰", n, "lives"]["win"], t["runs"]["잘하는", n, "lives"]["win"])


class Refuse(unittest.TestCase):
    """일부러 망친 설계."""

    def judged(self, d):
        return "\n".join(skill.judge(d, skill.measure(d, STATS, 80, 60)))

    def shaped(self, change, words, name="station"):
        d = design(name)
        change(d)
        self.assertIn(words, "\n".join(form.check(d) or recipe.shape(d, STATS)))

    def test_shape(self):
        def put(kind, key, value):
            return lambda d: room(d, kind).__setitem__(key, value)
        self.shaped(lambda d: d.__setitem__("titel", "x"), "모르는 칸")
        self.shaped(lambda d: d.pop("runner"), "빠졌습니다")
        self.shaped(lambda d: d["rooms"].pop(), "마지막 방은 sync")
        self.shaped(lambda d: d.pop("store"), "store.build")
        self.shaped(lambda d: d.__setitem__("runner", "Rhynadon (Badlands Critter)"), "runner")
        self.shaped(lambda d: d.__setitem__("runner", "Protoss Probe"), "일꾼")
        self.shaped(lambda d: d.__setitem__("gate", "Terran Marine"), "gate")
        self.shaped(lambda d: room(d, "kite")["units"].__setitem__("foe", "Zerg Zergling") or room(d, "kite")["units"].__setitem__("hero", "Terran Marine"), "1.15배")
        self.shaped(lambda d: d["stats"].__setitem__("Protoss Zealot", {"hp": 200}), "2대 안에")
        self.shaped(lambda d: room(d, "bays")["bays"].pop(), "사람 수(7)")
        self.shaped(lambda d: room(d, "gun").pop("energy"), "energy")
        self.shaped(put("sync", "gaps", [30, 32, 40, 50]), "gaps")
        self.shaped(put("siege", "period", 30), "period")
        self.shaped(lambda d: d["names"].pop("Terran Vulture"), "names.Terran Vulture")
        self.shaped(lambda d: d["text"].__setitem__("stage", "{모름}"), "모르는 자리표")
        self.shaped(lambda d: room(d, "order")["units"].__setitem__("types", ["Terran Marine", "Protoss Zealot"]), "만드는")
        self.shaped(lambda d: d["text"].__setitem__("objectives", re.sub("[\2-\7]", "", d["text"]["objectives"])), "색이 빠졌습니다")
        self.shaped(lambda d: room(d, "pick").__setitem__("units", {**room(d, "pick")["units"], "decoy": "Terran Civilian"}), "겹칩니다")

    def test_too_easy(self):
        d = design()
        room(d, "pick").update(rounds=3, limit=600)
        self.assertIn("rooms[range](pick): 너무 쉽습니다", self.judged(d))
        d = design()
        d["lives"] = 20
        self.assertIn("한 사람이 끝까지 나갈 확률 100%", self.judged(d))

    def test_impossible(self):
        d = design()
        room(d, "sync")["grace"] = 10
        self.assertIn("rooms[airlock](sync)", self.judged(d))
        d = design("desert")
        room(d, "gun")["arena"]["path"] = [[13, 1], [13, 12]]
        d["stats"]["Protoss Scout"]["hp"] = 30
        room(d, "gun")["gap"] = 8
        self.assertIn("rooms[sky](gun): 너무 어렵습니다", self.judged(d))

    def test_copy(self):
        d = design()
        d["title"] = "다른 이름"
        self.assertGreaterEqual(len(likeness.judge(d, design(), "station")), 4)
        self.assertEqual(likeness.judge(design("desert"), design(), "station"), [])
        self.assertEqual(likeness.judge(design(), design("desert"), "desert"), [])
        flipped = copy.deepcopy(room(design(), "bays"))
        w = flipped["size"][0]
        flipped["land"] = [["o", w - s[1], *s[2:]] for s in flipped["land"]]
        self.assertTrue(likeness.alike(flipped, room(design(), "bays")), "뒤집은 것도 같은 모양이다")

    def test_cut_road(self):
        """문까지 가는 길을 끊거나, 방을 시험장에 붙이면 맵을 안 만든다."""
        d = design("desert")
        room(d, "gun")["land"] = [s for s in room(d, "gun")["land"] if s[0] != "r"]
        e = design()
        e["rooms"][2]["at"][0] -= 10
        with tempfile.TemporaryDirectory() as t:
            self.assertIn("끊겼습니다", "\n".join(recipe.ground(os.path.join(t, "cut.scx"), d)[1]))
            self.assertIn("이어졌습니다", "\n".join(recipe.ground(os.path.join(t, "join.scx"), e)[1]))

    def test_draft_is_left(self):
        """지형만 틀려도 눈으로 볼 맵이 남는다."""
        d = design("desert")
        room(d, "gun")["land"] = [s for s in room(d, "gun")["land"] if s[0] != "r"]
        with tempfile.TemporaryDirectory() as t:
            path, out = os.path.join(t, "cut.json"), os.path.join(t, "cut.scx")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(d, f)
            r = subprocess.run([sys.executable, os.path.join(HERE, "recipe.py"), "--design", path, out, "--draft", "--tries", "20", "--games", "10"], capture_output=True, text=True)
            self.assertEqual((r.returncode, os.path.exists(out), os.path.exists(out[:-4] + "-draft.scx")), (1, False, True), r.stderr)
            self.assertIn("[지형]", r.stderr)

    def test_no_design_no_map(self):
        with tempfile.TemporaryDirectory() as t:
            out = os.path.join(t, "x.scx")
            r = subprocess.run([sys.executable, os.path.join(HERE, "recipe.py"), out], capture_output=True, text=True)
            self.assertEqual((r.returncode, os.path.exists(out)), (2, False))


class Built(unittest.TestCase):
    """맵을 정말 만들어 공통 검사를 돌린다."""

    def make(self, name):
        with tempfile.TemporaryDirectory() as t:
            out = os.path.join(t, name + ".scx")
            d = design(name)
            recipe.build(out, d, STATS)
            for script in ("check_map.py", "check_buttons.py"):
                r = subprocess.run([sys.executable, os.path.join(SCRIPTS, script), out], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertNotIn("색", r.stdout)
            goal = recipe.Say(d)("objectives").replace("\n", "\r\n")
            texts = [t.decode("utf-8", "replace") for t in table(load(out))]
            self.assertIn(goal, texts)
            self.assertIn(re.sub("[\2-\7]", "", goal), texts, "브리핑에는 색을 안 넣는다")
            self.assertTrue(any("\3A\2" in t for t in texts), "색 코드 뒤의 A 가 코드로 읽혔다")
            self.assertEqual(presets(out), {"마나 100%": {m["units"]["hero"] for m in d["rooms"] if m["kind"] == "gun"}})
            cli = recipe.scmap.Cli(out)
            self.assertIn("없습니다", cli.run("eud", "list", out), "EUD 를 안 쓴다")
            seen = [f"{k}\n" for k in recipe.locations(d) if k.endswith(" air")]
            rows = cli.run("location", "list", out)
            self.assertTrue(all("저공,중공,고공" in l for l in rows.splitlines() if l.endswith(" air")), seen)

    def test_station(self):
        self.make("station")

    def test_desert(self):
        self.make("desert")


class Notes(unittest.TestCase):
    def test_every_field_is_explained(self):
        with open(os.path.join(HERE, "NOTES.md"), encoding="utf-8") as f:
            text = f.read()
        for line in form.table().splitlines():
            self.assertIn(line, text, "python3 recipe.py --fields 로 표를 다시 뽑아 붙인다")
        for k in kinds.KINDS:
            self.assertIn(f"`{k}`", text)


if __name__ == "__main__":
    unittest.main()
