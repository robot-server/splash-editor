#!/usr/bin/env python3
"""자체 검사. SPLASH_CLI 와 SC_INSTALL 이 있어야 한다. 전부 돌리면 3분쯤 걸린다.

    python3 test_recipe.py Form Flow Quality    # 맵을 저장하지 않는 것만. 30초쯤
"""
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

import balance
import form
import likeness
import missions
import recipe
import rules
import simulate
from recipe import scmap

HERE = os.path.dirname(os.path.abspath(__file__))
EX = os.path.join(HERE, "examples")
NAMES = ("lava-islands", "ice-islands")
DESIGNS = {n: form.load(os.path.join(EX, n + ".json")) for n in NAMES}
LAVA, ICE = (DESIGNS[n] for n in NAMES)
STATS = recipe.unit_stats()
BUILDINGS = {n for n, r in STATS.items() if r["id"] > 105}
ALL = [("보통", "혼자"), ("보통", "모두")]


def read(name):
    with open(os.path.join(EX, name), encoding="utf-8") as f:
        return f.read()


def changed(d, edit):
    d = copy.deepcopy(d)
    edit(d)
    return d


def pick(d, ident):
    return next(m for m in d["missions"] if m["id"] == ident)


def world(d, present=(1,), seed=0, extra="", boxes=None):
    text = rules.Rules(d, recipe.Say(d)).build(extra)
    return simulate.World(text, {**recipe.locations(d), **(boxes or {})}, recipe.fixed_units(d), BUILDINGS, present, seed)


def heard(w, who, text):
    return sum(p == who and s.startswith(rules.esc(text)) for _t, p, s in w.said)


def run(*args):
    return subprocess.run([sys.executable, os.path.join(HERE, "recipe.py"), *args], capture_output=True, text=True)


class Form(unittest.TestCase):
    """설계 파일의 형식과, 거절할 때 고칠 칸을 짚어 주는지."""

    def test_no_design_stops_and_lists_what_to_decide(self):
        r = run("x.scx")
        self.assertEqual(r.returncode, 2)
        for word in ("--design", "missions", "NOTES.md"):
            self.assertIn(word, r.stderr)
        self.assertFalse(os.path.exists("x.scx"))

    def test_same_key_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "d.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write(read("lava-islands.json").replace("{", '{"players": 3,', 1))
            with self.assertRaisesRegex(ValueError, "players 을 두 번"):
                form.load(path)

    def test_form_faults_name_the_field(self):
        first = LAVA["missions"][0]["id"]
        for edit, words in (
                (lambda d: d.update(plyers=3), ("plyers", "모르는 칸")),
                (lambda d: d["missions"][0].update(peroid=3), (f"missions[{first}].peroid", "모르는 칸")),
                (lambda d: d["missions"][0].pop("period"), (f"missions[{first}].period", "빠졌습니다")),
                (lambda d: d["missions"][0].update(limit="길게"), (f"missions[{first}].limit", "꼴이 틀립니다")),
                (lambda d: d["missions"][0].update(kind="race"), (f"missions[{first}].kind", "모르는 과제")),
                (lambda d: d["stats"].update({"Terran Goliath": {"speed": 3}}), ("stats.Terran Goliath.speed", "모르는 칸"))):
            found = [b for b in form.check(changed(LAVA, edit)) if words[0] in b and words[1] in b]
            self.assertTrue(found, words)

    def test_shape_faults_name_the_field(self):
        def unit(ident, role, name):
            return lambda d: pick(d, ident)["units"].update({role: name})
        kite, storm, tower = (next(m["id"] for m in LAVA["missions"] if m["kind"] == k) for k in ("kite", "storm", "towers"))
        for edit, words in (
                (lambda d: d["map"].update(size=[100, 100]), ("map.size", "표준 크기")),
                (unit(kite, "hero", "Terran Marine"), (f"missions[{kite}].units", "1.3배")),
                (unit(storm, "hero", "Terran Marine"), (f"missions[{storm}].units.hero", "쓸 수 없습니다")),
                (unit(tower, "boss", "Protoss Carrier"), (f"missions[{tower}].units.boss", "쓸 수 없습니다")),
                (lambda d: d.update(missions=d["missions"][:5]), ("missions:", "8~16개")),
                (lambda d: d["missions"].insert(1, {**copy.deepcopy(d["missions"][0]), "id": "again"}),
                 ("missions 의 kind", "되풀이")),
                (lambda d: d["names"].pop("Terran Goliath"), ("names.Terran Goliath", "빠졌습니다")),
                (lambda d: d["stats"].update({"Zerg Drone": {"hp": 1}}), ("stats.Zerg Drone", "안 나오는")),
                (lambda d: d["keep_closed"].clear(), (f"missions[{storm}]", "keep_closed")),
                (lambda d: d["room"]["build"].clear(), ("room.build", "자리")),
                (lambda d: pick(d, kite)["text"].update(tip=""), (f"missions[{kite}].text.tip", "비었거나")),
                (lambda d: d["sounds"].update(win="없는소리"), ("sounds.win", "스타에 없습니다")),
                (lambda d: d["map"].update(ground=[["High Dirt", 0]]), ("map.ground", "이 타일셋"))):
            bad = recipe.shape(changed(LAVA, edit), STATS)
            self.assertTrue([b for b in bad if words[0] in b and words[1] in b], (words, bad))

    def test_clock_and_text_agree(self):
        """시계는 딱 떨어지는 값에서 시작하고, 글에는 화면 시계의 숫자만 나온다."""
        first = LAVA["missions"][0]["id"]
        bad = recipe.shape(changed(LAVA, lambda d: d["missions"][0].update(limit=357)), STATS)
        self.assertTrue([b for b in bad if f"missions[{first}].limit" in b and "30 단위" in b], bad)
        bad = recipe.shape(changed(LAVA, lambda d: d["missions"][0]["text"].update(tip="4분 안에 깨세요.")), STATS)
        self.assertTrue([b for b in bad if f"missions[{first}].text.tip" in b and "{clock}" in b], bad)
        d = changed(LAVA, lambda d: (d["missions"][0].update(limit=390), d["missions"][0]["text"].update(tip="시계 {clock} 안에 깨세요.")))
        text = rules.Rules(d, recipe.Say(d)).build()
        self.assertIn("시계 6:30 안에", text)
        self.assertIn("Set Countdown Timer(Set To, 390)", text)

    def test_copied_example_is_refused(self):
        """예시를 베껴 이름과 자리만 바꾼 것, 뒤집은 것, 글만 바꾼 것을 잡는다."""
        def flip(d):
            for m in d["missions"]:
                w = m["size"][0]
                m["land"] = [self.mirror(s, w) for s in m["land"]]
        self.assertGreater(len(likeness.judge(LAVA, LAVA, "예시")), 4)
        found = likeness.compare(changed(LAVA, flip), LAVA)
        self.assertGreaterEqual(len(found["모양"]), len(LAVA["missions"]) - 1)
        self.assertEqual(likeness.judge(ICE, LAVA, "예시") + likeness.judge(LAVA, ICE, "예시"), [])

    def mirror(self, s, w):
        if s[0] == "-":
            return ["-", self.mirror(s[1], w)]
        if s[0] == "o":
            return ["o", w - s[1], *s[2:]]
        if s[0] == "b":
            return ["b", w - s[1] - s[3], *s[2:]]
        return ["r", s[1], *[w - v if i % 2 == 0 else v for i, v in enumerate(s[2:])]]

    def test_overlapping_islands(self):
        d = changed(LAVA, lambda d: d["missions"][1].update(at=d["missions"][0]["at"]))
        self.assertTrue([b for b in recipe.shape(d, STATS) if "겹칩니다" in b and d["missions"][0]["id"] in b])

    def test_unknown_placeholder(self):
        d = changed(LAVA, lambda d: d["text"].update(token="{who} 받음"))
        with self.assertRaisesRegex(ValueError, "모르는 자리표"):
            rules.Rules(d, recipe.Say(d)).build()
        with self.assertRaisesRegex(ValueError, "모르는 이름표"):
            world(LAVA, extra="{{fase}}")

    def test_josa(self):
        self.assertEqual([w + recipe.josa(w, "이") for w in ("벌처", "성큰")], ["벌처가", "성큰이"])
        self.assertEqual([w + recipe.josa(w, "으로") for w in ("셔틀", "성큰", "벌처")], ["셔틀로", "성큰으로", "벌처로"])
        for d in DESIGNS.values():
            text = rules.Rules(d, recipe.Say(d)).build() + recipe.briefing(d, recipe.Say(d))
            self.assertNotRegex(text, r"을\(를\)|이\(가\)|은\(는\)|와\(과\)")
            self.assertNotRegex(text, r"\{[a-z_]+(\|[^}]*)?\}")

    def test_notes_table_matches_the_program(self):
        with open(os.path.join(HERE, "NOTES.md"), encoding="utf-8") as f:
            notes = f.read()
        rows = [line for line in recipe.fields().splitlines() if line.startswith("| `")]
        self.assertGreater(len(rows), 60)
        self.assertEqual([r for r in rows if r not in notes], [])

    def test_cells_do_not_clash(self):
        used = [*rules.VARS.values(), *rules.SPARE]
        self.assertEqual(len(set(used)), len(used))
        for d in DESIGNS.values():
            here = recipe.cast(d) | set(recipe.PADS.values()) | {n for n, *_ in recipe.fixed_units(d)}
            self.assertFalse(here & set(used), "맵에 나오는 유닛의 죽음 수를 값으로 쓴다")


class Flow(unittest.TestCase):
    """트리거를 바퀴마다 돌려 진행과 승패를 본다."""

    def test_every_party_reaches_the_end(self):
        for d in DESIGNS.values():
            for size in range(1, d["players"] + 1):
                for present in {tuple(range(1, size + 1)), tuple(range(d["players"] - size + 1, d["players"] + 1))}:
                    w = simulate.play(world(d, present, seed=size), d)
                    self.assertEqual(w.ended, {f"Player {p}": "Victory" for p in present})
                    fought = collections.Counter(s for _t, s, phase in w.trail if phase == rules.FIGHT)
                    self.assertEqual(fought, {n: 1 for n in range(1, len(d["missions"]) + 1)})
                    self.assertEqual(w.var("party"), size)

    def test_every_line_is_shown_once(self):
        d, w = LAVA, simulate.play(world(LAVA, (1, 2)), LAVA)
        for who in w.present:
            said = [s for _t, p, s in w.said if p == who]
            self.assertEqual(len(said), len(set(said)), who)
            self.assertEqual(len(said), len(d["missions"]) + 2)        # 시작, 섬마다 하나, 탈출

    def test_doing_nothing_ends_in_defeat(self):
        w = simulate.play(world(LAVA), LAVA, lambda w, m: None)
        self.assertEqual((w.ended, w.trail[-1][1]), ({"Player 1": "Defeat"}, 1))
        self.assertLess(w.t * rules.TICK, LAVA["missions"][0]["limit"] + 40)

    def test_wiped_out_ends_the_game_on_any_island(self):
        for ident in range(len(LAVA["missions"])):
            def die(w, m, last=ident + 1):
                if w.var("stage") < last:
                    return simulate.clear(w, m)
                for form_ in missions.forms(m):
                    w.drop(rules.TEAM, form_)
            w = simulate.play(world(LAVA, (1, 2)), LAVA, die)
            self.assertEqual((set(w.ended.values()), w.trail[-1][1]), ({"Defeat"}, ident + 1))

    def test_one_survivor_brings_everyone_back(self):
        """한 명이 죽어도 팀이 깨면 다음 섬에서 모두 새 유닛을 받는다."""
        got = {}

        def move(w, m):
            if w.var("stage") == 1 and w.find("Player 2", m["units"]["hero"]):
                w.drop("Player 2", m["units"]["hero"])
            elif w.var("stage") == 2:
                got.setdefault("n", [len(w.find(p, m["units"]["hero"])) for p in w.present])
            simulate.clear(w, m)
        w = simulate.play(world(LAVA, (1, 2)), LAVA, move)
        self.assertEqual(set(w.ended.values()), {"Victory"})
        self.assertEqual(got["n"], [rules.squad(LAVA["missions"][1], LAVA["players"])[1]] * 2)

    def test_nothing_is_left_behind(self):
        """섬을 떠나면 그 섬의 유닛이 남지 않는다. 방의 유닛과 표시는 그대로다."""
        for d in DESIGNS.values():
            w = simulate.play(world(d, (1, 2)), d)
            room = set(d["room"]["units"].values()) | set(recipe.PADS.values()) | {n for n, *_ in missions.halls(d)}
            left = {u[1] for u in w.units if u[0] != "Player 12"} - room
            self.assertLessEqual(left, {n for n, *_ in recipe.fixed_units(d)})

    def token(self, pad):
        d, token = LAVA, LAVA["room"]["units"]["token"]
        seen = {"safe": []}

        def move(w, m):
            if w.var("stage") > 1:
                return simulate.clear(w, m)
            beat = w.var("beat")
            if beat <= 18:
                w.score["Player 1", "Custom"] = d["skills"]["points"]
            elif beat <= 30 and w.find("Player 1", token):
                w.put(w.find("Player 1", token)[:1], pad)
            elif beat > 90:
                simulate.clear(w, m)
            seen["safe"].append((beat, [u[4] for u in w.find(rules.TEAM, m["units"]["hero"])]))
        return simulate.play(world(d, (1, 2)), d, move), seen["safe"]

    def test_score_buys_a_token_and_a_pad_helps_everyone(self):
        w, safe = self.token("shield")
        self.assertEqual([heard(w, p, LAVA["text"]["shield"]) for p in w.present], [1, 1])
        on = [b for b, flags in safe if flags and all(flags)]
        self.assertTrue(on)
        self.assertLess(max(on) - min(on), LAVA["skills"]["shield_ticks"] + 6)
        self.assertFalse(any(safe[-1][1]))
        self.assertLess(w.score["Player 1", "Custom"], LAVA["skills"]["points"])
        w, _ = self.token("heal")
        self.assertEqual([heard(w, p, LAVA["text"]["heal"]) for p in w.present], [1, 1])

    def test_leader_can_count_down(self):
        d, signal = LAVA, LAVA["room"]["units"]["signal"]

        def move(w, m):
            if w.var("stage") == 1 and 12 < w.var("beat") <= 18:
                w.put(w.find("Player 1", signal), "signal")
            if w.var("stage") > 1 or w.var("beat") > 80:
                simulate.clear(w, m)
        w = simulate.play(world(d, (1, 2)), d, move)
        for p in w.present:
            said = [s for _t, q, s in w.said if q == p and s in [rules.esc(d["text"][k]) for k in ("three", "two", "one", "go")]]
            self.assertEqual(said, [rules.esc(d["text"][k]) for k in ("three", "two", "one", "go")])

    def test_extra_triggers_keep_the_flow(self):
        base = simulate.play(world(LAVA), LAVA)
        w = simulate.play(world(LAVA, extra=read("extra-quick.triggers")), LAVA)
        self.assertEqual(w.trail, base.trail)
        self.assertGreater(heard(w, "Player 1", "\x04시계로"), 0)
        box = json.loads(read("extra-stash.json"))["locations"][0]
        stage = [m["id"] for m in LAVA["missions"]].index("nest") + 1

        def visit(w, m):
            if w.var("stage") == stage and 12 < w.var("beat") <= 24:
                w.put(w.find("Player 1", m["units"]["hero"])[:1], "stash")
            elif w.var("stage") != stage or w.var("beat") > 40:
                simulate.clear(w, m)
        w = simulate.play(world(LAVA, extra=read("extra-stash.triggers"), boxes={"stash": (box["x"], box["y"], box["w"], box["h"])}), LAVA, visit)
        self.assertEqual((w.ended, heard(w, "Player 1", "\x04구석에서")), ({"Player 1": "Victory"}, 1))


class Quality(unittest.TestCase):
    """최소 품질에 못 미치는 설계를 거절하는지. 예시 설계를 한 군데씩 망쳐 본다."""

    def judge(self, d, who):
        return balance.judge(d, balance.measure(d, STATS, 10, who))

    def one(self, kind, edit, who=(("보통", "혼자"), ("외길", "혼자"))):
        d = copy.deepcopy(LAVA)
        d["missions"] = [m for m in d["missions"] if m["kind"] == kind]
        edit(d, d["missions"][0])
        return [b for b in self.judge(d, who) if b.startswith("missions[")]

    def test_too_hard(self):
        bad = self.one("kite", lambda d, m: m.update(count=[24, 40]))
        self.assertTrue([b for b in bad if "너무 어렵습니다" in b and "count" in b], bad)

    def test_too_easy(self):
        bad = self.one("kite", lambda d, m: (m.update(count=[1, 1]), d["stats"].setdefault(m["units"]["hero"], {}).update(hp=2000)))
        self.assertTrue([b for b in bad if "컨트롤 없이도" in b], bad)

    def test_drags_on(self):
        bad = self.one("barrage", lambda d, m: d["stats"].setdefault(m["units"]["target"], {}).update(hp=9000))
        self.assertTrue([b for b in bad if "오래 막힙니다" in b or "제한 시간" in b], bad)

    def test_unbeatable_run(self):
        d = changed(LAVA, lambda d: [d["stats"].setdefault(m["units"]["hero"], {}).update(hp=5, shields=0) for m in d["missions"]])
        self.assertTrue([b for b in self.judge(d, ALL) if b.startswith("한 판")])

    def test_no_single_trick_wins(self):
        for d in DESIGNS.values():
            table = balance.measure(d, STATS, 10, (("외길", "혼자"), ("외길", "모두")))
            for rows in table.values():
                self.assertLess(balance.chance(rows), .02)

    def ground(self, edit):
        return recipe.survey(changed(LAVA, edit))

    def test_broken_path(self):
        ident = next(m["id"] for m in LAVA["missions"] if m["kind"] == "chase")

        def cut(d):
            m = pick(d, ident)
            (x, y), (w, h) = m["start"], m["size"]
            m["land"] = [["o", x, y, 5, 4]]
        bad = self.ground(cut)
        self.assertTrue([b for b in bad if f"missions[{ident}].land" in b and "끊겼습니다" in b], bad)

    def test_joined_islands_and_broken_ring(self):
        ident = next(m["id"] for m in LAVA["missions"] if m["kind"] == "kite")

        def fill(d):
            m = pick(d, ident)
            m["land"] = [s for s in m["land"] if s[0] != "-"]
        bad = self.ground(fill)
        self.assertTrue([b for b in bad if ident in b and "고리" in b], bad)

    def test_square_islands(self):
        def box(d):
            for m in d["missions"]:
                w, h = m["size"]
                m["land"] = [["r", h / 2, h / 2, h / 2, w - h / 2, h / 2]] if w > h else [["o", w / 2, h / 2, w / 2, h / 2]]
        self.assertTrue(self.ground(box))


class Maps(unittest.TestCase):
    """실제 맵을 만든다."""

    @staticmethod
    def show(path, *cmd):
        return subprocess.run([scmap.find_cli(), *cmd[:2], path, *cmd[2:]], capture_output=True, text=True, check=True).stdout

    def test_examples_build_and_read_back(self):
        """두 예시가 처음부터 끝까지 검사를 통과한다. build 가 저장본을 다시 읽어 설계와 견준다."""
        with tempfile.TemporaryDirectory() as tmp:
            for name, d in DESIGNS.items():
                path = os.path.join(tmp, name + ".scx")
                r = run("--design", os.path.join(EX, name + ".json"), path)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("{} x {}".format(*d["map"]["size"]), self.show(path, "map", "info"))
                self.assertIn("예", subprocess.run([scmap.find_cli(), "roundtrip", path], capture_output=True, text=True).stdout)

    def test_reread_catches_a_difference(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.scx")
            recipe.build(path, ICE, STATS)
            cli = scmap.Cli(path)
            hero = ICE["missions"][0]["units"]["hero"]
            other = changed(ICE, lambda d: d["stats"].setdefault(hero, {}).update(hp=77))
            bad = recipe.reread(cli, other, STATS, recipe.locations(ICE), recipe.fixed_units(ICE))
            self.assertTrue([b for b in bad if hero in b and "77" in b], bad)

    def test_all_text_comes_from_the_design(self):
        mark = "@@"

        def brand(v):
            if isinstance(v, dict):
                return {k: brand(x) for k, x in v.items()}
            if isinstance(v, list):
                return [brand(x) for x in v]
            return "\n".join(mark + line if line else line for line in v.split("\n"))
        d = copy.deepcopy(LAVA)
        for key in ("title", "description", "names", "text"):
            d[key] = brand(d[key])
        for m in d["missions"]:
            m["text"] = brand(m["text"])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "marked.scx")
            recipe.build(path, d, STATS)
            text, info = self.show(path, "string", "list"), self.show(path, "map", "info")
        rows = [part for line in text.splitlines() if not line.strip().startswith("문자열 ")
                for part in re.split(r"\s{2,}", line) if re.search("[가-힣]", part)]
        self.assertGreater(len(rows), 60)
        self.assertEqual([r for r in rows if mark not in r], [])
        self.assertIn(mark, info.split("이름")[1].split("\n")[0])

    def test_changed_units_and_extras_build(self):
        """유닛을 바꾸고 트리거와 자리를 얹어도 만들어지고, 바꾼 유닛의 버튼과 이름이 따라온다."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "more.scx")
            r = run("--design", os.path.join(EX, "lava-islands.json"), "--unit", "embers.dummy=Lurker Egg",
                    "--extra-triggers", os.path.join(EX, "extra-stash.triggers"), "--extra-objects", os.path.join(EX, "extra-stash.json"), path)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("stash", self.show(path, "location", "list"))

    def test_draft_shows_a_refused_design(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = changed(LAVA, lambda d: d["missions"][0].update(limit=20))
            path = os.path.join(tmp, "bad.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(bad, f, ensure_ascii=False)
            r = run("--design", path, "--draft", "--games", "2", os.path.join(tmp, "m.scx"))
            self.assertEqual(r.returncode, 1)
            self.assertIn("limit", r.stderr)
            self.assertEqual(sorted(x for x in os.listdir(tmp) if x.endswith(".scx")), ["m-draft.scx"])
            self.assertIn("쓰지 마세요", self.show(os.path.join(tmp, "m-draft.scx"), "map", "info"))


if __name__ == "__main__":
    sys.exit(unittest.main())
