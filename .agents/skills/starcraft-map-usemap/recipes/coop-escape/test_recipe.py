#!/usr/bin/env python3
"""자체 검사. SPLASH_CLI 와 SC_INSTALL 이 있어야 한다. 전부 돌리면 3분쯤 걸린다.

    python3 test_recipe.py Form Flow Quality Tune    # 맵을 저장하지 않는 것만. 30초쯤
"""
from __future__ import annotations

import collections
import copy
import json
import os
import re
import struct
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
import tune
from recipe import compare_maps, scmap

HERE = os.path.dirname(os.path.abspath(__file__))
EX = os.path.join(HERE, "examples")
NAMES = ("lava-islands", "ice-islands")
ALL_NAMES = (*NAMES, "lab-rooms", "crystal-draw")
EVERY = {n: form.load(os.path.join(EX, n + ".json")) for n in ALL_NAMES}
DESIGNS = {n: EVERY[n] for n in NAMES}
LAVA, ICE, LAB, DRAW = (EVERY[n] for n in ALL_NAMES)
STATS = recipe.unit_stats()
BUILDINGS = {n for n, r in STATS.items() if r["id"] > 105}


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
    return simulate.World(text, {**recipe.locations(d), **(boxes or {})}, recipe.fixed_units(d), BUILDINGS, present, seed, recipe.unmade(STATS))


def timed(d, limit=360):
    """제한 시간을 켠 설계. 선택 항목이라 적어야만 켜진다."""
    return changed(d, lambda d: ([m.update(limit=limit) for m in d["missions"]], d["text"].update(timeout="\u0006{title}에서 시간 끝\n\u0002{lost}")))


def heard(w, who, text):
    return sum(p == who and s.startswith(rules.esc(text)) for _t, p, s in w.said)


def run(*args):
    return subprocess.run([sys.executable, os.path.join(HERE, "recipe.py"), *args], capture_output=True, text=True)


def short(d, n=3):
    """앞의 섬 몇 개만 남긴 설계. 흐름을 빨리 돌려 볼 때 쓴다."""
    return {**{k: v for k, v in d.items() if k != "route"}, "missions": d["missions"][:n]}


def only(d, *idents, **more):
    """고른 섬만 남긴 설계"""
    d = {**{k: v for k, v in d.items() if k != "route"}, "missions": [copy.deepcopy(pick(d, i)) for i in idents], **more}
    return d


def told(w, who, text):
    """화면에 뜬 글 가운데 이 말이 든 것의 수"""
    return sum(p == who and text in s for _t, p, s in w.said)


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
                f.write(read("lava-islands.json").replace("{", '{"difficulty": "hard",', 1))
            with self.assertRaisesRegex(ValueError, "difficulty 을 두 번"):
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
                (unit(storm, "hero", "Terran Marine"), (f"missions[{storm}].units.hero", "쓸 수 없습니다")),
                (unit(tower, "boss", "Protoss Carrier"), (f"missions[{tower}].units.boss", "쓸 수 없습니다")),
                (lambda d: d.update(missions=d["missions"][:1]), ("missions:", "2~20개")),
                (lambda d: d["missions"].insert(1, {**copy.deepcopy(d["missions"][0]), "id": "again"}),
                 ("missions[again]", "모두 같습니다")),
                (lambda d: d["names"].pop("Terran Goliath"), ("names.Terran Goliath", "빠졌습니다")),
                (lambda d: d["stats"].update({"Zerg Drone": {"hp": 1}}), ("stats.Zerg Drone", "안 나오는")),
                (lambda d: d["keep_closed"].clear(), (f"missions[{storm}]", "keep_closed")),
                (lambda d: d["room"]["build"].clear(), ("room.build", "자리")),
                (lambda d: pick(d, kite)["text"].update(tip=""), (f"missions[{kite}].text.tip", "비었거나")),
                (lambda d: d["sounds"].update(win="없는소리"), ("sounds.win", "스타에 없습니다")),
                (lambda d: d["map"].update(ground=[["High Dirt", 0]]), ("map.ground", "이 타일셋"))):
            bad = recipe.shape(changed(LAVA, edit), STATS)
            self.assertTrue([b for b in bad if words[0] in b and words[1] in b], (words, bad))

    def test_clock_without_its_text_is_explained(self):
        """시계만 켜고 글을 빠뜨리면, 초안을 바라더라도 무엇이 빠졌는지 말한다."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "d.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(changed(only(LAVA, "nest", "biker"), lambda d: d["missions"][0].update(limit=360)), f)
            for more in ([], [os.path.join(tmp, "o.scx"), "--draft"]):
                r = run("--design", path, "--games", "1", *more)
                self.assertEqual(r.returncode, 1)
                self.assertIn("text.timeout", r.stderr)

    def test_clock_and_text_agree(self):
        """시계는 딱 떨어지는 값에서 시작하고, 글에는 화면 시계의 숫자만 나온다."""
        first = LAVA["missions"][0]["id"]
        bad = recipe.shape(changed(timed(LAVA), lambda d: d["missions"][0].update(limit=357)), STATS)
        self.assertTrue([b for b in bad if f"missions[{first}].limit" in b and "30 단위" in b], bad)
        tips = recipe.taste(changed(LAVA, lambda d: d["missions"][0]["text"].update(tip="4분 안에 깨세요.")))
        self.assertTrue([b for b in tips if f"missions[{first}].text.tip" in b and "{clock}" in b], tips)
        d = changed(timed(LAVA), lambda d: (d["missions"][0].update(limit=390), d["missions"][0]["text"].update(tip="시계 {clock} 안에 깨세요.")))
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
        for a in EVERY.values():
            self.assertEqual([b for o in EVERY.values() if o is not a for b in likeness.judge(a, o, "예시")], [])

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

    def test_objectives_need_color(self):
        """임무 목표에 이기는 색과 지는 색이 없으면 거절한다. 같은 글을 쓰는 대기실에는 색이 안 들어간다."""
        for d in DESIGNS.values():
            self.assertEqual([b for b in recipe.shape(d, STATS) if "objectives" in b], [])
            bad = recipe.shape(changed(d, lambda d: d["text"].update(objectives=re.sub(r"[\x01-\x08]", "", d["text"]["objectives"]))), STATS)
            self.assertTrue([b for b in bad if b.startswith("text.objectives") and "초록" in b and "빨강" in b], bad)
            goal = re.search(r"Mission Objectives\((.*)\);", recipe.briefing(d, recipe.Say(d)))[1]
            self.assertNotRegex(goal, r"\\x0[1-8]")
            used = {c for t in re.findall(r"(?:Display Text Message|Set Mission Objectives)\((.*)\);", rules.Rules(d, recipe.Say(d)).build()) for c in re.findall(r"\\x(..)", t)}
            self.assertLessEqual(used, {"02", "03", "04", "06", "07"})

    def test_cells_do_not_clash(self):
        used = [*rules.VARS.values(), *rules.SPARE]
        self.assertEqual(len(set(used)), len(used))
        own = {rules.GUARD, rules.RANK, rules.FALL, rules.SWAP}
        self.assertFalse(own & set(used))
        for d in EVERY.values():
            here = recipe.cast(d) | set(recipe.BEACONS) | {n for n, *_ in recipe.fixed_units(d)}
            self.assertFalse(here & (own | set(used)), "맵에 나오는 유닛의 죽음 수를 값으로 쓴다")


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

    def test_world_ignores_what_the_game_ignores(self):
        text = "\n".join(rules.trig([rules.SYSTEM], [], [f'Set Deaths("Player {p}", "Terran Barracks", Set To, 5)', f'Create Unit("Player {p}", "Zerg Egg", 1, "a")'])
                         for p in (1, 2, 3, 8, 9, 12))
        w = simulate.World(text, {"a": (0, 0, 1, 1)}, [], BUILDINGS, (1, 3))
        w.leave("Player 3")
        w.step()
        self.assertEqual({p for (p, _), n in w.deaths.items() if n}, {"Player 1", "Player 8"})
        self.assertEqual({u[0] for u in w.units}, {"Player 1", "Player 8"})
        self.assertEqual({p for _k, p, _u in w.lost}, {f"Player {p}" for p in (2, 3, 9, 12)})

    def test_empty_seats_change_nothing(self):
        """혼자 어느 자리에 앉아도, 사이가 비어도 끝까지 간다."""
        for d in DESIGNS.values():
            n = d["players"]
            for present in [(p,) for p in range(1, n + 1)] + [(2, n), (1, 3, n)]:
                w = simulate.play(world(short(d), present), short(d))
                self.assertEqual(w.ended, {f"Player {p}": "Victory" for p in present})
                self.assertEqual((w.var("party"), w.lost), (len(present), set()))
        w = simulate.play(world(LAVA, (3,)), LAVA)               # 섬을 모두 지나며 무시되는 줄이 더 없는지
        self.assertEqual((w.ended, w.lost), ({"Player 3": "Victory"}, set()))

    def test_leaving_in_the_middle(self):
        """누가 언제 나가도 남은 사람이 이어 가고, 다음 섬부터 사람 수에 맞춘다. 남은 사람이 죽으면 바로 진다."""
        d = short(LAVA)
        for who in (1, 2, 5):
            for phase in (rules.COUNT, rules.SPAWN, rules.HOLD, rules.FIGHT, rules.DEAD):
                w, party = world(d, (1, 2, 5)), {}
                while len(w.ended) < len(w.present) and w.t < 20000:
                    now = w.var("stage"), w.var("phase")
                    if now == (2, phase) and not w.gone:
                        w.leave(f"Player {who}")
                    if now[1] == rules.FIGHT and w.var("beat") > 12:
                        if phase == rules.DEAD and now[0] == 2:          # 나간 사람 말고 모두 죽는다
                            for form_ in missions.forms(d["missions"][1]):
                                w.drop(rules.TEAM, form_)
                        elif w.t % 6 == 0:
                            simulate.clear(w, d["missions"][now[0] - 1])
                    party[now[0]] = w.var("party")
                    w.step()
                self.assertEqual(set(w.ended.values()), {"Defeat" if phase == rules.DEAD else "Victory"}, (who, phase))
                self.assertEqual((len(w.gone), w.lost), (1, set()), (who, phase))
                if phase != rules.DEAD:
                    self.assertEqual((party[1], party[3]), (3, 2))

    def test_last_one_alive_leaves(self):
        """살아 있던 한 사람이 나가면 남은 사람은 시간이 다 되길 기다리지 않고 진다."""
        def move(w, m):
            if len(w.present) == 2:
                w.drop("Player 2", m["units"]["hero"])
                w.leave("Player 1")
        w = simulate.play(world(LAVA, (1, 2)), LAVA, move)
        self.assertEqual((w.ended, w.var("why")), ({"Player 2": "Defeat"}, 1))

    def test_every_line_is_shown_once(self):
        d, w = LAVA, simulate.play(world(LAVA, (1, 2)), LAVA)
        for who in w.present:
            said = [s for _t, p, s in w.said if p == who]
            self.assertEqual(len(said), len(set(said)), who)
            said = [s for s in said if s != rules.esc(d["text"]["room"])]
            self.assertEqual(len(said), len(d["missions"]) + 2)        # 시작, 섬마다 하나, 탈출

    def test_no_clock_unless_asked(self):
        """원본에는 시계가 없다. 버티는 동안은 아무리 오래 걸려도 지지 않고, 늦게 깨도 다음 섬으로 간다."""
        for d in (LAVA, ICE, DRAW):
            text = rules.Rules(d, recipe.Say(d)).build()
            self.assertEqual(set(re.findall(r"Countdown Timer\((.*?)\)", text)), {"Set To, 0"})
        w = simulate.play(world(LAVA), LAVA, lambda w, m: None, limit=20000)
        self.assertEqual((w.ended, w.trail[-1][1:]), ({}, (1, rules.FIGHT)))
        w = simulate.play(w, LAVA, limit=60000)
        self.assertEqual(w.ended, {"Player 1": "Victory"})

    def test_clock_can_be_turned_on(self):
        d = timed(LAVA)
        w = simulate.play(world(d), d, lambda w, m: None)
        self.assertEqual((w.ended, w.trail[-1][1], w.var("why")), ({"Player 1": "Defeat"}, 1, 2))
        self.assertLess(w.t * rules.TICK, 360 + 40)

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
        self.assertEqual(got["n"], [LAVA["missions"][1].get("squad", 1)] * 2)

    def test_nothing_is_left_behind(self):
        """섬을 떠나면 그 섬의 유닛이 남지 않는다. 방의 유닛과 표시는 그대로다."""
        for d in DESIGNS.values():
            w = simulate.play(world(d, (1, 2)), d)
            room = set(d["room"]["units"].values()) | {"Map Revealer"} | set(recipe.BEACONS) | {n for n, *_ in missions.halls(d)}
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
        w, safe = self.token("pad1")
        self.assertEqual([heard(w, p, LAVA["skills"]["pads"][0]["text"]) for p in w.present], [1, 1])
        on = [b for b, flags in safe if flags and all(flags)]
        self.assertTrue(on)
        self.assertLess(max(on) - min(on), LAVA["skills"]["pads"][0]["ticks"] + 6)
        self.assertFalse(any(safe[-1][1]))
        self.assertLess(w.score["Player 1", "Custom"], LAVA["skills"]["points"])
        w, _ = self.token("pad2")
        self.assertEqual([heard(w, p, LAVA["skills"]["pads"][1]["text"]) for p in w.present], [1, 1])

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

    def test_signal_goes_to_the_first_seat(self):
        """신호 유닛은 늘 하나다. 1번 자리가 비면 다음 사람이 받고, 가진 사람이 나가면 남은 사람이 받는다."""
        d, signal = LAVA, LAVA["room"]["units"]["signal"]
        w = world(d, (2, 4, 6))
        for left in ((2, 4, 6), (4, 6), (6,)):
            for _ in range(20):
                w.step()
            self.assertEqual([u[0] for u in w.units if u[1] == signal and u[0] != "Player 12"], [f"Player {left[0]}"])
            self.assertTrue(all(u[4] for u in w.find(rules.TEAM, signal)))
            w.said.clear()
            w.put(w.find(rules.TEAM, signal), "signal")
            for _ in range(50):
                w.step()
            self.assertEqual({p for _t, p, s in w.said if s == rules.esc(d["text"]["go"])}, {f"Player {p}" for p in left})
            w.leave(f"Player {left[0]}")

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


class Open(unittest.TestCase):
    """설계가 고르는 것마다 트리거가 정말 그렇게 도는지."""

    def fight(self, d, step, present=(1, 2), seed=0, limit=9000):
        """싸우는 동안 바퀴마다 step(w, 섬) 을 부르며 끝까지 돌린다."""
        w = world(d, present, seed)
        while len(w.ended) < len(w.present) and w.t < limit:
            if w.var("phase") == rules.FIGHT and w.var("beat") > 12:
                step(w, d["missions"][w.var("stage") - 1])
            w.step()
        return w

    def test_failing_an_island_starts_it_over(self):
        d, fails = only(ICE, "harbor", "hatchery", retry={"times": 2}, text={**ICE["text"], "again": "남은 기회 \u0004{left}번"}), []

        def step(w, m):
            if m["id"] == "hatchery" and len(fails) < 2:
                fails.append(len(w.find(rules.PROPS, m["units"]["target"])))
                w.drop(rules.TEAM, m["units"]["hero"])
            else:
                simulate.clear(w, m)
        w = self.fight(d, step)
        self.assertEqual(set(w.ended.values()), {"Victory"})
        self.assertEqual(collections.Counter(s for _t, s, p in w.trail if p == rules.FIGHT), {1: 1, 2: 3})
        self.assertEqual(fails, [sum(len(p) < 3 or p[2] <= 2 for p in pick(ICE, "hatchery")["eggs"])] * 2)         # 다시 하면 알도 처음 수대로 선다
        self.assertEqual((told(w, "Player 1", "남은 기회 \\x041번"), told(w, "Player 1", "남은 기회 \\x040번")), (1, 1))
        w = self.fight(d, lambda w, m: w.drop(rules.TEAM, m["units"]["hero"]))
        self.assertEqual((set(w.ended.values()), sum(p == rules.FIGHT for _t, _s, p in w.trail)), ({"Defeat"}, d["retry"]["times"] + 1))
        w = self.fight({**d, "retry": {"times": 99}}, lambda w, m: w.drop(rules.TEAM, m["units"]["hero"]), limit=4000)
        self.assertEqual(w.ended, {})

    def test_the_dead_come_back_while_lives_last(self):
        d, hero = only(DRAW, "duel", "pass", revive={"ticks": 36, "lives": 2}), pick(DRAW, "duel")["units"]["hero"]
        got = []

        def step(w, m):
            men = w.find("Player 2", hero)
            if m["id"] == "duel" and men and len(got) < 3:
                w.drop("Player 2", hero)
                got.append(w.t)
            if m["id"] != "duel" or len(got) == 3 and w.t > got[-1] + 80:
                simulate.clear(w, m)
        w = self.fight(d, step)
        self.assertEqual((set(w.ended.values()), told(w, "Player 2", "되살아났습니다"), w.var("lives")), ({"Victory"}, 2, 0))
        self.assertTrue(all(36 <= b - a < 60 for a, b in zip(got, got[1:])), got)
        w = self.fight(d, lambda w, m: w.drop(rules.TEAM, m["units"]["hero"]))     # 모두 죽어도 목숨이 남으면 기다린다
        self.assertEqual((set(w.ended.values()), told(w, "Player 1", "되살아났습니다") + told(w, "Player 2", "되살아났습니다")), ({"Defeat"}, 2))

    def test_islands_are_drawn_without_repeats(self):
        ids, seen = [m["id"] for m in DRAW["missions"]], set()
        for seed in range(4):
            w = simulate.play(world(DRAW, (1, 2), seed), DRAW)
            went = [ids[s - 1] for _t, s, p in w.trail if p == rules.FIGHT]
            self.assertEqual((set(w.ended.values()), len(went), len(set(went))), ({"Victory"}, 7, 7))
            self.assertEqual((went[0], went[-1]), ("landing", "thief"))
            self.assertEqual([told(w, "Player 1", f"가운데 {k}번째") for k in range(1, 8)], [1] * 7)
            seen.add(tuple(went))
        self.assertGreater(len(seen), 2)

    def buy(self, effect, step, present=(1, 2), **more):
        """발판을 하나만 두고, 첫 사람이 기술병을 얻어 발판에 올린다."""
        d = only(DRAW, "duel", "pass", revive=None)
        d.pop("revive")
        d["skills"] = {"points": 400, "pads": [{"effect": effect, "at": [8, 7], "name": "{cost}", "text": "샀다", "sound": "Button", "cost": 2, **more}]}
        token, log, got = d["room"]["units"]["token"], [], []

        def go(w, m):
            if m["id"] == "duel" and w.var("beat") < 20:
                w.score["Player 1", "Custom"] = 400
            elif m["id"] == "duel" and w.var("beat") == 40:
                have = w.find("Player 1", token)
                w.put(have[:1], "pad1")      # 하나로는 모자라다
                got.append(len(have))
            elif m["id"] == "duel" and w.var("beat") == 60:
                self.assertEqual(told(w, "Player 1", "샀다"), 0)
                w.put(w.find("Player 1", token)[:2], "pad1")
            step(w, m, log)
        w = self.fight(d, go, present)
        self.assertGreater(got[0], 2)
        return w, log

    def test_pads_do_what_they_say(self):
        def dead(w, m, log):
            if w.var("beat") == 30:
                w.drop("Player 2", m["units"]["hero"])
            if w.var("beat") in (58, 66):
                log.append(len(w.find("Player 2", m["units"]["hero"])))
            if w.var("beat") > 90:
                simulate.clear(w, m)
        w, log = self.buy("revive", dead)
        self.assertEqual((log[:2], told(w, "Player 2", "샀다")), ([0, 1], 1))

        def strike(w, m, log):
            if w.var("beat") == 50:
                w.units += [[rules.SYSTEM, m["units"]["foe"], *w.boxes["s1 zone"][:2], False] for _ in range(6)]
            if w.var("beat") in (59, 62):
                log.append(len(w.find(rules.SYSTEM, m["units"]["foe"])))
            if w.var("beat") > 90:
                simulate.clear(w, m)
        w, log = self.buy("strike", strike, kills=3)
        self.assertLessEqual(log[1], log[0] - 2)          # 그 사이 새로 하나 나올 수 있다

        def calm(w, m, log):
            log.append((w.var("beat"), w.var("calm")))
            if w.var("beat") > 120:
                simulate.clear(w, m)
        w, log = self.buy("calm", calm, ticks=30)
        on = [b for b, v in log if v]
        self.assertTrue(28 <= max(on) - min(on) <= 32, on)

        def mine(w, m, log):
            log.append([bool(u[4]) for p in ("Player 1", "Player 2") for u in w.find(p, m["units"]["hero"])] if 62 < w.var("beat") < 70 else None)
            if w.var("beat") > 120:
                simulate.clear(w, m)
        w, log = self.buy("shield", mine, ticks=20, who="me")
        self.assertIn([True, False], log)
        self.assertEqual((told(w, "Player 1", "샀다"), told(w, "Player 2", "샀다")), (1, 0))

    def test_mine_field(self):
        """마인은 적의 것으로 적은 자리마다 하나씩 선다. 쏴서 없애든 밟아서 터지든 모두 없어지면 깨진다. 다시 하면 새로 깔린다."""
        d, seen = only(LAVA, "mines", "dropship", retry={"times": 1}, text={**LAVA["text"], "again": "{left}"}), []
        mines_ = [p[:2] for p in pick(d, "mines")["mines"] if len(p) < 3 or p[2] <= 2]      # 둘이 한다
        want = len(mines_)

        def step(w, m):
            mines = w.find(rules.SYSTEM, "Spider Mine", "s1 zone")
            if m["id"] != "mines":
                return simulate.clear(w, m)
            if len(mines) == want:
                seen.append({(round(u[2], 2), round(u[3], 2)) for u in mines})
            if len(seen) == 1:
                w.drop(rules.TEAM, m["units"]["hero"])
            elif mines:
                w.units.remove(mines[0])
        w = self.fight(d, step)
        self.assertEqual((set(w.ended.values()), w.find(rules.SYSTEM, "Spider Mine")), ({"Victory"}, []))
        self.assertEqual([len(s) for s in seen], [want] * 2)
        ox, oy = pick(d, "mines")["at"]
        self.assertEqual(seen[0], {(ox + x + .5, oy + y + .5) for x, y in mines_})
        w = self.fight({k: v for k, v in d.items() if k != "retry"}, lambda w, m: w.drop(rules.TEAM, m["units"]["hero"]))
        self.assertEqual((set(w.ended.values()), w.var("why")), ({"Defeat"}, 1))

    def test_enemies_follow_the_people_still_here(self):
        """나올 때마다 남아 있는 사람을 센다. 죽어서 구경하는 사람은 세고, 나간 사람은 안 센다."""
        d = only(LAVA, "stampede")
        want, foe = missions.heads(d, d["missions"][0], "count"), d["missions"][0]["units"]["foe"]
        hero = d["missions"][0]["units"]["hero"]
        for present in ((1,), (2, 5, 6), (1, 2, 3, 4, 5, 6)):
            for who in ("산 채로", "하나만 남고 죽음", "둘이 나감"):
                if len(present) < 3 and who != "산 채로":
                    continue
                w, sizes = world(d, present), []

                def step(w, m):
                    now = len(w.find(rules.SYSTEM, foe))
                    if now > 1:
                        sizes.append(now)
                        w.drop(rules.SYSTEM, foe)
                        if len(sizes) == 1 and who == "하나만 남고 죽음":
                            for p in list(w.present)[1:]:
                                w.drop(p, hero)
                        if len(sizes) == 1 and who == "둘이 나감":
                            for p in list(w.present)[1:3]:
                                w.leave(p)
                while len(w.ended) < len(w.present) and w.t < 3000:
                    if w.var("phase") == rules.FIGHT and w.var("beat") > 8:
                        step(w, d["missions"][0])
                    w.step()
                n = len(present)
                self.assertEqual(sizes, [want[n - 1], want[n - 1 - 2 * (who == "둘이 나감")]], (present, who))
                self.assertEqual(w.lost, set())

    def test_more_places_and_bosses_for_more_people(self):
        for ident, role, key in (("mines", "foe", "mines"), ("spores", "gun", "guns"), ("dropship", "target", None)):
            d = only(LAVA, ident)
            m = d["missions"][0]
            want = [sum(least <= n for _p, least in missions.stands(d, m[key])) for n in range(1, 7)] if key else missions.heads(d, m, "bosses")
            self.assertGreater(want[-1], want[0])
            for n in (1, 3, 6):
                w = world(d, range(1, n + 1))
                while w.var("phase") != rules.FIGHT:
                    w.step()
                self.assertEqual(len(w.find(rules.SYSTEM, m["units"][role])), want[n - 1], (ident, n))

    def test_eggs_are_laid_on_the_map(self):
        """알과 건물은 트리거로 만들면 게임에 안 나온다. 미리 놓고, 모자란 인원이면 남는 알만 치운다. 깨진 알은 다시 해도 깨진 채다."""
        for d in EVERY.values():
            ghosts, text = recipe.unmade(STATS), rules.Rules(d, recipe.Say(d)).build()
            self.assertEqual({u for u in re.findall(r'Create Unit[^(]*\("[^"]+", "([^"]+)"', text)} & ghosts, set())
            fixed = collections.Counter((n, f"Player {o}", s) for n, _x, _y, o, s in recipe.fixed_units(d))
            for m in d["missions"]:
                if missions.laid(m):
                    _role, key, owner = missions.LAID[m["kind"]]
                    self.assertEqual(fixed[missions.laid(m), owner, owner == rules.SYSTEM], sum(len(o[key]) for o in d["missions"] if missions.laid(o) == missions.laid(m) and key in o))
        d, seen = only(LAVA, "nest", "biker", retry={"times": 1}, text={**LAVA["text"], "again": "{left}"}), []

        def step(w, m):
            if m["id"] != "nest":
                return simulate.clear(w, m)
            eggs = w.find(rules.PROPS, "Zerg Egg", "s1 zone")
            if w.var("beat") == 13:
                seen.append(len(eggs))
            if len(seen) == 1 and len(eggs) > 2:
                w.units.remove(eggs[0])
            elif len(seen) == 1:
                w.drop(rules.TEAM, m["units"]["hero"])
            else:
                simulate.clear(w, m)
        w = self.fight(d, step)
        self.assertEqual((set(w.ended.values()), seen, w.lost), ({"Victory"}, [5, 2], set()))
        w = world(d)
        w.act(rules.SYSTEM, "Create Unit", [rules.SYSTEM, "Zerg Egg", "1", "s1 zone"])
        self.assertTrue(w.lost)

    def test_people_get_different_units(self):
        d, seen = only(LAB, "kennel", "corridor"), {}

        def step(w, m):
            seen.setdefault(m["id"], [sorted({u[1] for u in w.find(p, "Men")}) for p in w.present])
            simulate.clear(w, m)
        self.fight(d, step, (2, 3, 4))
        self.assertEqual(seen["kennel"], [["Terran Marine"], ["Terran Ghost"], ["Terran Medic"]])
        seen.clear()
        self.fight(d, step, (4,))                         # 혼자면 어느 자리에서도 첫째 것을 받는다
        self.assertEqual(seen["kennel"], [["Terran Marine"]])

        def last(w, m):                                   # 메딕만 남으면 진 것이다
            w.drop(rules.TEAM, "Terran Marine")
            w.drop(rules.TEAM, "Terran Ghost")
        self.assertEqual(self.fight({**d, "retry": {"times": 1}}, last, (1, 2, 3)).var("why"), 1)

    def test_swap_pad_changes_the_unit_once(self):
        d, log = only(DRAW, "landing", "duel"), []

        def step(w, m):
            if m["id"] != "landing" or w.var("beat") > 60:
                return simulate.clear(w, m)
            if w.var("beat") in (20, 40):
                w.put(w.find("Player 1", "Men"), f"s1 swap{2 if w.var('beat') == 20 else 1}")
            if w.var("beat") in (30, 50):
                log.append([u[1] for u in w.find("Player 1", "Men") if u[1] != d["room"]["units"]["token"]])
        self.fight(d, step)
        self.assertEqual(log, [["Alan Schezar (Goliath)"]] * 2)

    def test_bombs_kill_only_the_marked_cells(self):
        d, log = only(LAB, "press", "corridor", retry={"times": 1}), {}

        def step(w, m):
            if m["id"] != "press":
                return simulate.clear(w, m)
            zone = w.boxes["s1 zone"]
            for p, spot in (("Player 1", "s1 cell1"), ("Player 2", None)):
                for u in w.find(p, "Men"):
                    x, y, a, b = w.boxes[spot] if spot else (zone[0], zone[1], .2, .2)
                    u[2:4] = x + a / 2, y + b / 2
            log.setdefault("mark", len(w.find(rules.SYSTEM, m["units"]["mark"])) or None) if w.find(rules.SYSTEM, m["units"]["mark"]) else None
            log[w.var("beat")] = [len(w.find(p, "Men")) for p in ("Player 1", "Player 2")]
        w = self.fight(d, step)
        self.assertEqual((set(w.ended.values()), log["mark"]), ({"Victory"}, len(pick(LAB, "press")["drops"][0])))
        first = min(b for b, v in log.items() if b != "mark" and v[0] == 0)
        self.assertAlmostEqual(first, pick(LAB, "press")["rest"] + pick(LAB, "press")["warn"], delta=4)
        self.assertTrue(all(v[1] == 1 for b, v in log.items() if b != "mark"))
        self.assertAlmostEqual(max(b for b in log if b != "mark"), pick(LAB, "press")["limit"] * rules.CLOCK, delta=12)       # 시계가 0 이 되면 깬다

    def test_running_into_a_patrol_kills(self):
        d = only(LAB, "corridor", "press")

        def step(w, m):
            if m["id"] != "corridor":
                return simulate.clear(w, m)
            if w.var("beat") == 20:
                w.put(w.find("Player 1", "Men"), "s1 post2")
            if w.var("beat") == 30:
                self.assertEqual([len(w.find(p, "Men")) for p in ("Player 1", "Player 2")], [0, 1])
                w.put(w.find("Player 2", "Men"), "s1 exit")
        self.assertEqual(set(self.fight(d, step).ended.values()), {"Victory"})

    def test_only_the_current_island_is_lit(self):
        for mode, left in (("now", 1), ("been", 2)):
            lit = []

            def step(w, m):
                lit.append({n for n in (1, 2) if w.find(rules.PROPS, "Map Revealer", f"s{n} zone")})
                simulate.clear(w, m)
            self.fight(only(LAB, "corridor", "press", sight={"mode": mode}), step)
            self.assertEqual((lit[0], len(lit[-1])), ({1}, left))
        for d in EVERY.values():                          # 섬마다 어느 칸도 리빌러 시야(10타일) 안이다
            for m in d["missions"]:
                (w, h), eyes = m["size"], missions.eyes(m)
                self.assertLessEqual(max(min(((x - a) ** 2 + (y - b) ** 2) ** .5 for a, b in eyes) for x in range(w + 1) for y in range(h + 1)), 11.4, m["id"])

    def test_ways_the_swarm_arrives(self):
        gates = len(pick(LAB, "kennel")["gates"])
        for flow, more in (("burst", {}), ("turns", {}), ("drip", {"gap": 6})):
            d = only(LAB, "kennel", "corridor")
            d["missions"][0].update(flow=flow, count=6, waves=2, mix_count=2, **more)
            seen, total = [], collections.Counter()
            old = simulate.World.put

            def put(w, units, where, old=old):
                if where.startswith("s1 gate"):
                    seen.append((where, len(units)))
                    total.update(u[1] for u in units)
                old(w, units, where)
            simulate.World.put = put
            try:
                w = simulate.play(world(d, (1,)), d)
            finally:
                simulate.World.put = old
            self.assertEqual(set(w.ended.values()), {"Victory"})
            self.assertEqual(dict(total), {"Zerg Zergling": 12, "Zerg Hydralisk": 2 if flow == "drip" else 4}, flow)
            self.assertEqual(len({g for g, _n in seen}), min(gates, 2) if flow == "turns" else gates, flow)
            if flow == "drip":
                self.assertEqual({n for _g, n in seen}, {1})

    def test_what_a_user_may_ask_for(self):
        """코드를 안 고치고 설계만 바꿔서 된다. 말 → 바꾼 칸. NOTES 의 표와 같다."""
        def drop(*keys):
            return lambda d: [d.pop(k, None) for k in keys]

        def plain(d):                                     # 상점도 방도 없이
            d["missions"] = [m for m in d["missions"] if m["kind"] not in missions.BUILDINGS]
            [d.pop(k) for k in ("skills", "room")]
            [d["text"].pop(k) for k in ("token", "board", "three", "two", "one", "go")]
            d["text"]["marks"].pop("signal")
            [d["sounds"].pop(k) for k in ("token", "count")]
            d["text"].update({k: "\u0007이기고 \u0006진다" for k in ("objectives", "intro")}, briefing=["가자"])

        def same(d):
            d["missions"] = [{**copy.deepcopy(pick(LAVA, "stampede")), "id": f"wave{i}", "at": [2 + 34 * i, 2], "count": 5 + i, "flow": f, **g} for i, (f, g) in enumerate((("burst", {}), ("turns", {}), ("drip", {"gap": 10})))]
            d["bend"] = {"kinds": "치고 빠지기 섬만 계속하고 싶어"}
        asks = {
            "섬 다섯 개짜리로 짧게": (LAVA, lambda d: d.update(missions=d["missions"][:5])),
            "치고 빠지기 섬만 계속": (LAVA, same),
            "마지막에 도망자 잡기": (LAVA, lambda d: d["missions"].append(d["missions"].pop(2))),
            "전멸해도 세 번까지 그 섬부터 다시": (LAVA, lambda d: (d.update(retry={"times": 3}), d["text"].update(again="{left}"), d["sounds"].update(bad="Buzz"))),
            "죽으면 30초 뒤에 살아나게, 팀 목숨 다섯 개": (LAVA, lambda d: (d.update(revive={"ticks": 357, "lives": 5}), d["text"].update(back="왔다"))),
            "할 때마다 섬 순서가 섞이게": (LAVA, lambda d: (d.update(route={"first": [], "last": ["sky"]}), d["text"].update(step="{number}", stage="{title}")),),
            "기술 방 없이 순수 컨트롤로": (LAVA, plain),
            "점수로 죽은 사람을 살리게": (LAVA, lambda d: d["skills"]["pads"][1].update(effect="revive")),
            "신호 기능은 빼 줘": (LAVA, lambda d: ([d["room"].pop(k) for k in ("signal", "caller")], d["room"]["units"].pop("signal"), d["names"].pop("Jim Raynor (Marine)"), d["text"]["marks"].pop("signal"),
                                                 [d["text"].pop(k) for k in ("three", "two", "one", "go")], d["sounds"].pop("count"), d["text"].update(objectives="\u0007이기고 \u0006진다"))),
            "섬마다 시간 제한을 걸어 줘": (timed(LAVA), lambda d: None),
            "마인 없애는 섬만 두 번": (LAVA, lambda d: d.update(missions=[pick(d, "mines"), {**copy.deepcopy(pick(d, "mines")), "id": "again", "at": [60, 26], "units": {"hero": "Terran Ghost", "foe": "Spider Mine"}}], names={**d["names"], "Terran Ghost": "고스트"}, bend={"kinds": "마인 섬만"})),
            "우주 기지 말고 네모난 방으로": (LAB, lambda d: d["map"].update(tileset=6, ground=[["Dirt", 0.3]])),
            "처음부터 다 보이게": (LAVA, lambda d: d.update(sight={"mode": "all", "why": "처음 하는 사람이 길을 미리 보고 싶어 한다"})),
            "인원 보정은 꺼 줘": (LAVA, lambda d: d.update(scaling=False)),
            "넷이서만 할 거야": (LAVA, lambda d: (d.update(players=4, bend={"players": "친구 넷이 한다"}), [m.update({k: [m[k][0], m[k][-1]]}) for m in d["missions"] for k in missions.PARTY.get(m["kind"], {}) if isinstance(m.get(k), list) and k != "relief"],
                                            [m.update({k: [p for p in m[k] if len(p) < 3 or p[2] < 5]}) for m in d["missions"] for k in ("eggs", "guns", "mines") if isinstance(m.get(k), list) and isinstance(m[k][0], list)])),
        }
        for ask, (base, edit) in asks.items():
            d = changed(base, edit)
            team = recipe.cast(d)
            d["names"], d["stats"] = ({k: v for k, v in d[part].items() if k in team} for part in ("names", "stats"))
            self.assertEqual(form.check(d) + recipe.shape(d, STATS), [], ask)
            for present in ((1,), (1, 2)):
                w = simulate.play(world(d, present), d)
                self.assertEqual((set(w.ended.values()), w.lost), ({"Victory"}, set()), ask)

    def test_wrong_choices_are_refused(self):
        for base, edit, words in (
                (LAVA, lambda d: pick(d, "stampede").update(count=[12, 3]), ("missions[stampede].count", "줄면 안 됩니다")),
                (LAVA, lambda d: pick(d, "stampede").update(count=[3, 4, 5]), ("missions[stampede].count", "1명부터 6명까지")),
                (LAVA, lambda d: pick(d, "stampede").update(count=3, mix_count=1), ("missions[stampede].mix_count", "units.mix")),
                (LAVA, lambda d: pick(d, "embers")["eggs"][0].append(2), ("missions[embers].eggs", "없애야 하는 것")),
                (LAVA, lambda d: d.update(players=4), ("players", "bend.players")),
                (LAVA, lambda d: d.update(players=7), ("players", "리빌러")),
                (LAVA, lambda d: d.update(sight={"mode": "all"}), ("sight.mode", "sight.why")),
                (LAVA, lambda d: d.update(difficulty="쉬움"), ("difficulty", "easy")),
                (LAVA, lambda d: d["skills"]["pads"][0].update(name="모두 무적"), ("skills.pads[1].name", "{cost}")),
                (LAVA, lambda d: d["skills"]["pads"][0].pop("ticks"), ("skills.pads[1]", "ticks")),
                (LAVA, lambda d: d.pop("room"), ("room", "skills")),
                (LAVA, lambda d: d.update(bend={"boss": "없이"}), ("bend", "풀 수 있는 것은")),
                (LAVA, lambda d: d["missions"].__setitem__(slice(None), [{**copy.deepcopy(pick(d, "stampede")), "id": f"w{i}", "count": 3 + i} for i in range(4)]), ("missions 의 kind", "bend.kinds")),
                (DRAW, lambda d: d["route"].update(draw=30), ("route", "draw")),
                (DRAW, lambda d: d["text"].update(stage="{number}"), ("text.stage", "text.step")),
                (DRAW, lambda d: pick(d, "landing").pop("swaps"), ("missions[landing].share", "swaps")),
                (LAB, lambda d: pick(d, "press")["drops"].append(list(range(1, 10))), ("missions[press].drops", "피할 데")),
                (LAB, lambda d: pick(d, "grid")["units"].update(mark="Protoss Observer"), ("missions[grid].units.mark", "안 보입니다")),
                (LAB, lambda d: pick(d, "corridor")["lanes"].extend([[10, 5], [18, 5]]), ("missions[corridor].lanes", "겹칩니다")),
                (LAB, lambda d: pick(d, "kennel").update(support=["Terran Marine"]), ("missions[kennel].support", "첫째")),
                (LAB, lambda d: pick(d, "kennel").update(flow="drip"), ("missions[kennel].flow", "gap")),
                (LAVA, lambda d: pick(d, "mines")["units"].update(hero="Terran Vulture"), ("missions[mines].units.hero", "못 알아챈다")),
                (LAVA, lambda d: pick(d, "mines")["mines"].append([12, 8]), ("missions[mines].mines", "7타일 넘게")),
                (LAVA, lambda d: pick(d, "nest")["units"].update(target="Zerg Larva"), ("missions[nest].units.target", "쓸 수 없습니다")),
                (LAVA, lambda d: pick(d, "stampede")["units"].update(hero="Aldaris (Templar)"), ("missions[stampede].units.hero", "게임에 안 나온다")),
                (LAVA, lambda d: pick(d, "stampede")["units"].update(foe="Spider Mine"), ("missions[stampede].units.foe", "sweep")),
                (LAVA, lambda d: pick(d, "stampede")["units"].update(hero="Terran Siege Tank (Siege Mode)"), ("missions[stampede].units.hero", "걷지 못한다")),
                (LAB, lambda d: d["map"].update(tileset=3), ("map.paint", "rect"))):
            bad = recipe.shape(changed(base, edit), STATS)
            self.assertTrue([b for b in bad if words[0] in b and words[1] in b], (words, bad))


class Quality(unittest.TestCase):
    """고른 난이도에 안 맞거나 못 노는 설계를 거절하는지. 예시 설계를 한 군데씩 망쳐 본다."""

    def judge(self, d, who=None):
        return balance.judge(d, balance.measure(d, STATS, 10, who))

    def one(self, ident, edit, base=LAVA):
        d = copy.deepcopy(only(base, ident))
        edit(d, d["missions"][0])
        return self.judge(d, (("보통", 3), ("외길", 3)))

    def test_too_hard(self):
        bad, _ = self.one("stampede", lambda d, m: m.update(count=40))
        self.assertTrue([b for b in bad if "missions[stampede]" in b and "50% 이상" in b and "count" in b], bad)

    def test_too_easy(self):
        bad, tips = self.one("stampede", lambda d, m: (m.update(count=4), d["stats"].setdefault(m["units"]["hero"], {}).update(hp=2000)))
        self.assertTrue([b for b in bad if b.startswith("한 판") and "서서 쏘기만" in b], bad)
        self.assertTrue([t for t in tips if "missions[stampede]" in t and "서서 쏘거나" in t], tips)
        bad, _ = self.one("stampede", lambda d, m: (d.update(difficulty="easy"), m.update(count=4), d["stats"].setdefault(m["units"]["hero"], {}).update(hp=2000)))
        self.assertEqual(bad, [])                         # 쉬운 맵을 바라면 그대로 만든다

    def test_drags_on(self):
        """시계를 켠 섬에서 시간이 모자라면 거절하고, 시계가 없으면 오래 걸린다고 알려 주기만 한다."""
        bad, tips = self.one("dropship", lambda d, m: (m.update(limit=360), d["stats"].setdefault(m["units"]["target"], {}).update(hp=9000)))
        self.assertTrue([b for b in bad if "제한 시간" in b], bad)
        bad, tips = self.one("dropship", lambda d, m: None)
        self.assertFalse([b for b in bad + tips if "limit" in b], (bad, tips))

    def test_mines_are_not_measured_but_allowed(self):
        """모의로 못 재는 섬은 막지 않는다. 못 쟀다고 알려 준다."""
        d = only(LAVA, "mines", "dropship")
        table = balance.measure(d, STATS, 2)
        self.assertTrue(table["보통", 3][0]["blind"])
        self.assertIn("못 잼", balance.report(d, table))
        self.assertFalse([x for x in sum(balance.judge(d, table), []) if "missions[mines]" in x])
        self.assertTrue([t for t in recipe.unsure(d, STATS) if "missions[mines]" in t and "못 쟀습니다" in t])
        weak = changed(d, lambda d: pick(d, "mines")["units"].update(hero="Protoss Dragoon"))
        self.assertTrue([t for t in recipe.unsure(weak, STATS) if "한 발에 못 잡습니다" in t])
        self.assertEqual([b for b in recipe.one_mission(weak, pick(weak, "mines"), STATS)], [])
        slow = changed(LAVA, lambda d: pick(d, "stampede")["units"].update(hero="Terran Siege Tank (Tank Mode)"))
        self.assertEqual(recipe.one_mission(slow, pick(slow, "stampede"), STATS), [])
        self.assertEqual(recipe.pace("Terran Siege Tank (Tank Mode)", STATS["Terran Siege Tank (Tank Mode)"]), 4)

    def test_choices_unlike_the_original_are_told(self):
        """원본과 같은 것은 말이 없고, 다르게 고른 것만 알려 준다."""
        for d, words in ((LAVA, ()), (ICE, ()), (LAB, ("limit", "retry", "units.hero", "skills 없음")), (DRAW, ("revive", "route", "units.hero", "skills.pads"))):
            self.assertEqual([next((w for w in words if w in t), t) for t in recipe.strays(d)], list(words))

    def test_unbeatable_run(self):
        d = changed(LAVA, lambda d: [d["stats"].setdefault(missions.heroes(m)[0], {}).update(hp=5, shields=0) for m in d["missions"]])
        self.assertTrue([b for b in self.judge(d, (("보통", 4),))[0] if b.startswith("한 판")])

    def test_retry_and_level_change_the_verdict(self):
        """같은 섬이라도 다시 할 횟수가 많으면 끝까지 갈 확률이 오르고, 난이도를 바꾸면 기준이 바뀐다."""
        rows = [{"rate": .6}] * 5
        p = [balance.chance({**short(LAVA, 5), "retry": {"times": n}}, rows) for n in (0, 2, 6)]
        self.assertAlmostEqual(p[0], .6 ** 5)
        self.assertTrue(p[0] < p[1] < p[2] < 1)
        d = {**DRAW, "retry": {"times": 0}}
        self.assertAlmostEqual(balance.chance(d, [{"rate": .5}] + [{"rate": 1}] * 8 + [{"rate": .5}]), .25)

    def test_only_the_number_of_enemies_changes_with_heads(self):
        """사람 수를 보는 트리거끼리 견주면 다른 것은 적을 만드는 수뿐이다. 받는 것, 체력, 시간은 사람 수를 안 본다."""
        party = re.compile(rf'Deaths\("{rules.SYSTEM}", "{rules.VARS["party"]}", (At least|At most|Exactly), \d+\);')
        for d in EVERY.values():
            groups = collections.defaultdict(set)
            for t in rules.Rules(d, recipe.Say(d)).build().split("Trigger(")[1:]:
                if not party.search(t):
                    continue
                self.assertTrue(t.startswith(f'"{rules.SYSTEM}"'), t[:60])
                enemy = re.sub(rf'(Create Unit(?: with Properties)?\("(?:{rules.SYSTEM}|{rules.PROPS})", "[^"]+"), \d+', r"\1, N", party.sub("", t))
                groups[enemy].add(t)
            self.assertGreater(len(groups), 2)
            solo = [g for g, ts in groups.items() if len(ts) < 2 and "egg" not in g and "gun" not in g and "mine" not in g and "gate" not in g and "Shuttle" not in g]
            self.assertEqual([g[:400] for g in solo if "Deaths" not in g], [])
            self.assertNotIn("Create Unit(\"Current Player\"", "".join(groups))

    def test_scaling_can_be_turned_off(self):
        """끄면 몇 명이 하든 가득 찼을 때의 수가 나오고, 사람 수를 보는 적이 없다."""
        for d in EVERY.values():
            off = {**d, "scaling": False}
            for m in d["missions"]:
                for key in missions.PARTY.get(m["kind"], {}):
                    for value in [r["count"] for r in m["relief"]] if key == "relief" else [None]:
                        self.assertEqual(missions.heads(off, m, key, value), [missions.heads(d, m, key, value)[-1]] * 6)
            text = rules.Rules(off, recipe.Say(off)).build()
            self.assertEqual(text.count(f'Deaths("{rules.SYSTEM}", "{rules.VARS["party"]}"'), text.count(f'Set Deaths("{rules.SYSTEM}", "{rules.VARS["party"]}"'))
            self.assertIn("꺼짐", recipe.tally(off))
            self.assertIn("켜짐", recipe.tally(d))

    def test_plain_number_grows_by_itself(self):
        d = only(LAVA, "stampede")
        m = d["missions"][0]
        m["count"] = 5
        rows = missions.heads(d, m, "count")
        self.assertEqual((rows[0], rows[-1], rows), (5, 15, sorted(rows)))
        m["count"] = [5, 5]
        self.assertEqual(missions.heads(d, m, "count"), [5] * 6)

    def test_solo_must_not_be_easier(self):
        d = only(LAVA, "stampede", "nest")
        rows = lambda p: [{"rate": p, "sec": 30, "slow": 0, "wait": 0}] * 2
        bad, _ = balance.judge(d, {("보통", 1): rows(.9), ("보통", 3): rows(.75), ("보통", 6): rows(.9)})
        self.assertTrue([b for b in bad if "혼자가 여럿보다 쉽습니다" in b], bad)

    def test_no_single_trick_wins(self):
        for d in DESIGNS.values():
            for n in (1, 3, 6):
                rows = balance.measure(d, STATS, 6, (("외길", n),))
                self.assertLess(balance.chance(d, rows["외길", n]), .02)

    def ground(self, edit, base=LAVA):
        return recipe.survey(changed(base, edit))

    def test_broken_path(self):
        def cut(d):
            m = pick(d, "biker")
            (x, y), _size = m["start"], m["size"]
            m["land"] = [["o", x, y, 5, 4]]
        bad, _tips = self.ground(cut)
        self.assertTrue([b for b in bad if "missions[biker].land" in b and "끊겼습니다" in b], bad)

    def test_square_and_plain_islands_are_allowed(self):
        """네모난 섬, 고리가 아닌 kite, 한 가지 바닥은 취향이다. 알려 줄 수는 있어도 거절하지 않는다."""
        def box(d):
            m = pick(d, "stampede")
            m.update(land=[["b", 1, 1, m["size"][0] - 2, m["size"][1] - 2]], ground=[], start=[8, 14])
        bad, _tips = self.ground(box)
        self.assertFalse([b for b in bad if "네모" in b or "고리" in b or "ground" in b], bad)

    def test_rect_rooms_do_not_leak(self):
        """rect 방은 이어질 곳은 이어지고 방끼리는 막힌다. 벽을 뚫으면 잡는다."""
        self.assertEqual(self.ground(lambda d: None, LAB)[0], [])
        bad, _ = self.ground(lambda d: pick(d, "vats").update(land=[["b", 3, 2, 22, 5], ["b", 11, 10, 14, 8]]), LAB)
        self.assertTrue([b for b in bad if "missions[vats].land" in b and "끊겼습니다" in b], bad)


# 설치본의 arr\\weapons.dat 를 따로 읽어 옮긴 원래 값: 무기 번호 → (사거리 픽셀, 공격 간격 프레임)
WEAPONS = {0: (128, 15), 1: (160, 15), 2: (224, 22), 3: (192, 22), 4: (160, 30), 5: (160, 22), 16: (160, 30), 18: (160, 30), 19: (192, 30), 21: (192, 30),
           23: (192, 22), 29: (224, 15), 38: (128, 15), 39: (160, 15), 46: (256, 30), 47: (256, 30), 48: (96, 30), 49: (96, 30), 52: (224, 15), 66: (128, 30),
           69: (96, 22), 70: (64, 20), 71: (64, 20), 73: (128, 30), 75: (128, 30), 77: (160, 45), 78: (160, 45), 81: (224, 22), 112: (192, 22), 113: (192, 22), 114: (128, 30), 116: (192, 22)}
PIECES = {n: json.loads(read(f"options/eud-islands-{n.split('-')[0]}.json")) for n in NAMES}


def on(name, edit=lambda d: None):
    """예시에 선택 항목 조각을 얹은 설계"""
    d = copy.deepcopy({**DESIGNS[name], **PIECES[name]})
    edit(d)
    return d


class Tune(unittest.TestCase):
    """선택 항목 eud_islands: 섬마다 적의 사거리와 공격 간격을 EUD 로 바꾼다."""

    def logic(self, d):
        return rules.Rules(d, recipe.Say(d), [tune.write(rows) for rows in tune.memory(d, STATS)]).build()

    def test_off_has_no_eud(self):
        for d in DESIGNS.values():
            self.assertEqual(self.logic(d), rules.Rules(d, recipe.Say(d)).build())
            self.assertNotIn("Memory", self.logic(d))
            self.assertEqual(tune.judge(d, STATS), [])

    def test_original_values_match_weapons_dat(self):
        """되돌릴 값이 스타의 원래 값과 같다. 이 항목으로 바꿀 수 있는 유닛을 모두 본다."""
        seen = set()
        for kind, (role, side) in tune.ROLE.items():
            m = next(m for m in LAVA["missions"] if m["kind"] == kind)
            for unit, row in STATS.items():
                if recipe.fits(row, missions.SPEC[kind]["roles"][role][0]) or unit in recipe.UNITS["never"] or row["subunit1"] != 228 or unit in tune.HIDDEN or not row["hp"]:
                    continue
                if row["id"] > 105 and kind != "raid":
                    continue                 # 건물이나 특수 유닛
                d = {"missions": [{**m, "units": {**m["units"], role: unit}}], "options": {"eud_islands": {"islands": {m["id"]: {"range": 5, "cooldown": 20}}}}}
                t = tune.target(d, d["missions"][0], STATS)
                if t and t["range"][0] >= tune.SHORT:
                    self.assertEqual((t["range"][0], t["cooldown"][0]), WEAPONS[t["weapon"]], unit)
                    self.assertEqual(t["seek"][0], max([row["target_range"], *(row[k + "_range"] // 32 for k in tune.arms(unit, STATS))]), unit)
                    seen.add(t["weapon"])
        self.assertGreater(len(seen), 20)

    def test_every_island_sees_its_own_values(self):
        """섬마다 싸우는 내내 그 섬의 값이고, 떠나면 원래 값이다. 옆 칸은 안 건드린다. 적이 이미 서 있어도 싸움 전에 적힌다."""
        for name in NAMES:
            d = on(name)
            tuned = [tune.target(d, m, STATS) for m in d["missions"]]
            watch = [t for t in tuned if t]
            for present in ((1,), tuple(range(1, d["players"] + 1))):
                w = simulate.World(self.logic(d), recipe.locations(d), recipe.fixed_units(d), BUILDINGS, present)
                spots = {epd for t in watch for epd, _v, _m in tune.cells(t, 0)}
                w.memory = dict.fromkeys(spots, 0xA5A5A5A5)       # 지난 판의 값이 남아 있어도 첫 섬에서 지운다
                mine = {epd: 0 for epd in spots}
                for t in watch:
                    for epd, _v, mask in tune.cells(t, 0):
                        mine[epd] |= mask
                seen = set()

                def look(w, m):
                    n = w.var("stage") - 1
                    here = tuned[n]
                    for t in watch:
                        same = here and here["unit"] == t["unit"]
                        for (epd, v, mask) in tune.cells(here if same else t, 1 if same else 0):
                            self.assertEqual(w.memory[epd] & mask, v, (m["id"], t["unit"], hex(epd)))
                    for epd, mask in mine.items():
                        self.assertEqual(w.memory[epd] & ~mask, 0xA5A5A5A5 & ~mask)
                    seen.add(n)
                    simulate.clear(w, m)
                simulate.play(w, d, look)
                self.assertEqual((set(w.ended.values()), len(seen)), ({"Victory"}, len(d["missions"])))

    def test_seek_range_follows_the_weapon(self):
        """적이 스스로 찾는 거리도 사거리를 따라간다. 제자리에서 쏘는 건물은 꼭 같아야 한다."""
        for name in NAMES:
            d = on(name)
            for m in d["missions"]:
                t = tune.target(d, m, STATS)
                if t:
                    self.assertGreaterEqual(t["seek"][1], t["range"][1] // 32)
                    if m["kind"] == "raid":
                        self.assertEqual(t["seek"][1], t["range"][1] // 32)
                    self.assertEqual(len([c for c in tune.cells(t, 1) if c[0] == (tune.SEEK + t["id"] - tune.EPD) // 4]), 1)

    def test_bad_values_and_shared_weapons_are_refused(self):
        def put(**k):
            return lambda d: d["options"]["eud_islands"].update(**k)

        def isle(ident, **k):
            return lambda d: d["options"]["eud_islands"]["islands"].setdefault(ident, {"tip": "글"}).update(**k)

        def unit(ident, **k):
            return lambda d: pick(d, ident)["units"].update(**k)
        far = {"range": 6, "cooldown": 45, "tip": "글"}
        for edit, words in (
                (isle("convoy", range=9), ("convoy.range", "2~7 타일")),
                (isle("convoy", range=1), ("convoy.range", "2~7 타일")),
                (isle("convoy", cooldown=20), ("convoy", "요령은 그대로")),          # 멀리, 빨리: 세지기만 한다
                (isle("convoy", range=4), ("convoy", "요령은 그대로")),              # 간격만 바꿨다
                (isle("convoy", tip="가" * 91), ("convoy.tip", "90자")),
                (isle("stampede", range=2, cooldown=40), ("stampede", "근접 무기")),
                (isle("biker", range=7, cooldown=45), ("biker", "요령이 그대로")),
                (isle("nowhere", range=6, cooldown=45), ("nowhere", "없는 섬")),
                (put(islands={"convoy": far}), ("islands", "두 곳 이상")),
                (put(islands={"convoy": far, "flagship": far}), ("islands", "늘린 섬과 줄인 섬")),
                (put(description="빠른 맵입니다."), ("description", "EUD")),
                (unit("convoy", foe="Terran Goliath"), ("convoy", "포탑")),
                (unit("convoy", foe="Fenix (Dragoon)"), ("convoy", "게임이 따로 더해서")),
                (lambda d: (unit("shield", foe="Norad II (Battlecruiser)", boss="Arcturus Mengsk (Battlecruiser)")(d), isle("shield", range=4, cooldown=20)(d)),
                 ("shield", "같이 나오는 Arcturus")),                              # 이름은 달라도 무기 번호가 같다
                (lambda d: (unit("convoy", foe="Jim Raynor (Marine)")(d), isle("convoy", range=7, cooldown=25)(d)), ("convoy", "사람도 Jim Raynor")),
                (unit("convoy", foe="Protoss Zealot"), ("convoy", "근접 무기"))):
            bad = tune.judge(on("lava-islands", edit), STATS)
            self.assertTrue([b for b in bad if words[0] in b and words[1] in b], (words, bad))
        for name in NAMES:
            self.assertEqual(form.check(on(name)) + tune.judge(on(name), STATS), [])
        d = on("lava-islands", lambda d: (unit("shield", foe="Norad II (Battlecruiser)")(d), isle("shield", range=4, cooldown=20)(d)))
        self.assertEqual(tune.judge(d, STATS), [])
        bad = tune.judge(d, STATS, 'Create Unit("Player 1", "Arcturus Mengsk (Battlecruiser)", 1, "room")')
        self.assertTrue([b for b in bad if "얹은 Arcturus" in b], bad)

    def test_form_of_the_option(self):
        for edit, words in ((lambda d: d["options"].update(eud_speed={}), ("options.eud_speed", "모르는 칸")),
                            (lambda d: d["options"]["eud_islands"].pop("description"), ("eud_islands.description", "빠졌습니다")),
                            (lambda d: d["options"]["eud_islands"]["islands"]["convoy"].pop("tip"), ("islands.convoy.tip", "빠졌습니다")),
                            (lambda d: d["options"]["eud_islands"]["islands"]["convoy"].update(speed=3), ("islands.convoy.speed", "모르는 칸")),
                            (lambda d: d["options"]["eud_islands"]["islands"].update(convoy=6), ("islands.convoy", "표로 적으세요"))):
            bad = form.check(on("lava-islands", edit))
            self.assertTrue([b for b in bad if words[0] in b and words[1] in b], (words, bad))

    def test_tips_replace_the_old_ones(self):
        d = on("lava-islands")
        text = self.logic(d)
        self.assertIn("맞쏘지 말고 마인을", text)
        self.assertNotIn(rules.esc(recipe.Say(LAVA)("stage", mission=pick(LAVA, "convoy"), number=7)), text)
        self.assertIn(rules.esc(recipe.Say(LAVA)("stage", mission=LAVA["missions"][0], number=1)), text)
        self.assertIn(rules.esc(d["options"]["eud_islands"]["objectives"]), text)
        self.assertNotRegex(text, r"\{[a-z_]+(\|[^}]*)?\}")

    def test_simulated_fight_uses_the_new_values(self):
        """모의의 적이 새 사거리와 간격으로 싸우고, 지나치게 세면 난이도 검사가 막는다."""
        d = on("lava-islands")
        w = balance.World(d, STATS, pick(d, "convoy"), 1, "보통", [0], balance.random.Random(1))
        self.assertEqual(w.body("foe", 5, 5).gun["ground"][2:4], (6, 22.5))
        self.assertEqual(w.body("hero", 5, 5).gun["ground"][2], 5)

        def hard(d):
            d["options"]["eud_islands"]["islands"]["shield"].update(range=6, cooldown=40)
            d["missions"] = [pick(d, "shield")]
        d = on("lava-islands", hard)
        bad, _ = balance.judge(d, balance.measure(d, STATS, 6, (("보통", 1),)))
        self.assertTrue([b for b in bad if "missions[shield]" in b and "이상입니다" in b], bad)

    def test_shuffled_islands_write_every_cell(self):
        """차례를 섞으면 앞 섬을 모르니 섬마다 모든 칸을 적는다."""
        d = on("lava-islands", lambda d: d.update(route={"first": [], "last": []}))
        rows = tune.memory(d, STATS)
        self.assertEqual({len(r) for r in rows}, {len(rows[0])})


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

    def test_spikes_come_out_burrowed(self):
        """가시는 버로우한 채 나와야 쏜다. 저장한 맵의 바이트로 프리셋 자리, 유효 표시, 만드는 주인의 기술을 본다."""
        with tempfile.TemporaryDirectory() as tmp:
            for name, d in DESIGNS.items():
                path, people = os.path.join(tmp, name + ".scx"), range(d["players"])
                recipe.build(path, d, STATS)
                chk = compare_maps.load(path)
                trig, uprp, tech = chk["TRIG"], chk["UPRP"], chk["PTEx"]
                made = {struct.unpack_from("<IIH", trig, a + 16) for t in range(0, len(trig), 2400)
                        for a in range(t + 320, t + 2368, 32) if trig[a + 26] == 11}      # (주인, M, 유닛)
                self.assertEqual({unit for _p, _m, unit in made}, {103})
                for owner, m, _unit in made:
                    row = struct.unpack_from("<HHBBBBIHHI", uprp, 20 * (m - 1))           # M 은 1부터, 자리는 0부터
                    self.assertEqual((row[8] & 2, row[0] & 2), (2, 2), f"{name}: M {m} 의 자리 {m - 1} 에 버로우 값과 유효 표시")
                    # 사용 가능, 연구됨, 기본값을 쓰는지
                    self.assertEqual([tech[(k + owner) * 44 + 11] for k in (0, 12, 26)], [1, 0, 0], f"{name}: P{owner + 1} 의 버로우")
                for p in range(8):       # 사람에게는 유닛이 원래 쓰는 것만. 만드는 주인에게는 버로우만, 연구 없이 열린다
                    may, done = ({t for t in range(44) if tech[(k + p) * 44 + t]} for k in (0, 12))
                    want = recipe.techs(d, STATS) if p in people else set()
                    self.assertEqual((may, done), (want | {11 for owner, _m, _u in made if owner == p}, want), f"{name}: P{p + 1}")
                self.assertEqual(recipe.armed(path, STATS), [])
            cli = scmap.Cli(path)
            for may, done, words in (("1", "1", "열려 있지 않습니다"), ("1,8", "1,8", "스스로 땅에 숨을")):
                cli.edit("tech", "set", path, "11", "--available", may, "--researched", done)
                self.assertTrue([b for b in recipe.armed(path, STATS) if "P8" in b and words in b], recipe.armed(path, STATS))
            cli.edit("preset", "set", path, "0", "--clear")
            self.assertTrue([b for b in recipe.armed(path, STATS) if "UPRP 0번" in b])

    def test_guns_can_be_loaded(self):
        """리버를 채우는 주인에게 스캐럽이 열려 있어야 트리거가 채운다. 사람의 생산 버튼은 늘지 않는다."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.scx")
            recipe.build(path, LAVA, STATS)
            chk = compare_maps.load(path)
            trig, puni = chk["TRIG"], chk["PUNI"]
            fed = {struct.unpack_from("<I", trig, a + 16)[0] for t in range(0, len(trig), 2400) for a in range(t + 320, t + 2368, 32)
                   if trig[a + 26] == 53 and trig[a + 24] in (81, 83)}
            self.assertEqual(fed, {7})
            can = {STATS[u]["id"] for m in LAVA["missions"] for u in missions.makes(m)}
            for p in range(8):
                self.assertEqual({u for u in range(228) if puni[p * 228 + u]}, can if p < LAVA["players"] else {85} if p in fed else set(), p + 1)
                self.assertFalse(any(puni[(13 + p) * 228:(14 + p) * 228]))
            scmap.Cli(path).edit("unitdef", "set", path, "85", "--buildable", "none")
            self.assertTrue([b for b in recipe.armed(path, STATS) if "스캐럽" in b and "P8" in b])

    def test_eud_islands_map(self):
        """켠 맵에 EUD 가 적기로 한 만큼만 들어가고, 맵 설명에서 알린다. 끈 맵에는 한 줄도 없다."""
        d = on("ice-islands")
        with tempfile.TemporaryDirectory() as tmp:
            path, off = os.path.join(tmp, "on.scx"), os.path.join(tmp, "off.scx")
            recipe.build(path, d, STATS)
            recipe.build(off, ICE, STATS)
            self.assertIn(f"EUD {sum(map(len, tune.memory(d, STATS)))}군데", self.show(path, "eud", "list"))
            self.assertIn("EUD 로 쓰이는 조건·동작이 없습니다", self.show(off, "eud", "list"))
            checked = self.show(path, "eud", "check")
            for line in ("안 되는 자리 : 0", "쓰기가 막힌 자리          : 0", "경계가 아닌 자리: 0", "모르는 자리     : 0"):
                self.assertIn(line, checked)
            self.assertIn("EUD", self.show(path, "map", "info") + subprocess.run([scmap.find_cli(), "info", path], capture_output=True, text=True).stdout)
            other = on("ice-islands", lambda d: d["options"]["eud_islands"]["islands"]["convoy"].update(cooldown=50))
            cli = scmap.Cli(path)
            self.assertEqual(recipe.reread(cli, d, STATS, recipe.locations(d), recipe.fixed_units(d)), [])
            self.assertTrue([b for b in recipe.reread(cli, other, STATS, recipe.locations(d), recipe.fixed_units(d)) if b.startswith("options")])

    def test_options_file(self):
        """조각 파일을 얹는다. 두 번 적거나 다른 칸이 섞이면 거절한다."""
        piece = os.path.join(EX, "options", "eud-islands-ice.json")
        r = run("--design", os.path.join(EX, "ice-islands.json"), "--options", os.path.join(EX, "extra-stash.json"))
        self.assertEqual((r.returncode, "options 만" in r.stderr), (1, True))
        r = run("--design", os.path.join(EX, "lava-islands.json"), "--options", piece, "--games", "1")
        self.assertEqual((r.returncode, "islands.ravine: 없는 섬" in r.stderr), (1, True), r.stderr)

    def test_all_text_comes_from_the_design(self):
        mark = "@@"

        def brand(v):
            if isinstance(v, dict):
                return {k: brand(x) for k, x in v.items()}
            if isinstance(v, list):
                return [brand(x) for x in v]
            return "\n".join(mark + line if line else line for line in v.split("\n"))
        for d in (copy.deepcopy(LAVA), copy.deepcopy(DRAW)):
            for key in ("title", "description", "names", "text"):
                d[key] = brand(d[key])
            for m in d["missions"]:
                m["text"] = brand(m["text"])
            for pad in d["skills"]["pads"]:
                pad.update(name=brand(pad["name"]), text=brand(pad["text"]))
            self.marked(d, mark)

    def marked(self, d, mark):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "marked.scx")
            recipe.build(path, d, STATS)
            text, info = self.show(path, "string", "list"), self.show(path, "map", "info")
        rows = [part for line in text.splitlines() if not line.strip().startswith("문자열 ")
                for part in re.split(r"\s{2,}", line) if re.search("[가-힣]", part)]
        self.assertGreater(len(rows), 60)
        self.assertEqual([r for r in rows if mark not in r], [])
        self.assertIn(mark, info.split("이름")[1].split("\n")[0])

    def test_units_that_used_to_be_refused(self):
        """전에는 목록에 없어 거절하던 유닛. 맵이 나오고, 저장본에 그 유닛이 그대로 있고, 탄이 채워진다."""
        def swap(d):
            pick(d, "embers")["units"].update(hero="Protoss Reaver")
            pick(d, "embers")["units"].pop("helper")
            pick(d, "caverns")["units"].update(target="Zerg Hatchery", omen="Zerg Queen")
            pick(d, "caverns")["nests"] = [[6, 7], [31, 8], [6, 29], [32, 28]]
            m = pick(d, "spores")
            m["units"].update(hero="Protoss Carrier", gun="Protoss Photon Cannon")
            m.pop("morph")
            m.update(guns=[[10, 13], [13, 20], [13, 31], [9, 24, 2], [10, 30, 3]], power=[[12, 16], [11, 22], [13, 28]])
            pick(d, "ghosts")["units"].update(hero="Infested Kerrigan (Infested Terran)")
        d = changed(only(LAVA, "embers", "caverns", "spores", "ghosts"), swap)
        new = {"Protoss Reaver": "리버", "Zerg Hatchery": "해처리", "Zerg Queen": "퀸", "Protoss Carrier": "캐리어", "Protoss Photon Cannon": "캐논", "Protoss Pylon": "파일런", "Infested Kerrigan (Infested Terran)": "케리건"}
        team = recipe.cast(d)
        d["names"] = {k: v for k, v in {**d["names"], **new}.items() if k in team}
        d["stats"] = {k: v for k, v in {**d["stats"], "Zerg Hatchery": {"hp": 1000}}.items() if k in team}
        self.assertEqual(form.check(d) + recipe.shape(d, STATS), [])
        self.assertTrue([t for t in recipe.unsure(d, STATS) if "Protoss Carrier" in t and "게임에서 확인" in t])
        for present in ((1,), (1, 2, 3, 4, 5, 6)):
            w = simulate.play(world(d, present), d)
            self.assertEqual((set(w.ended.values()), w.lost), ({"Victory"}, set()))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "swap.scx")
            self.assertEqual(recipe.build(path, d, STATS), [])
            there = collections.Counter((u["type_name"], u["owner"]) for u in scmap.Cli(path).units())
            self.assertEqual([there[k] for k in (("Zerg Hatchery", 8), ("Protoss Photon Cannon", 8), ("Protoss Pylon", 8))], [4, 5, 3])
            text = scmap.Cli(path).trigger_text()
            self.assertIn('Kill Unit("Player 7", "Zerg Queen")', text)
            self.assertRegex(text, r'Modify Unit Hanger Count\("[^"]+", "Protoss Carrier", 8')
            self.assertEqual(recipe.armed(path, STATS), [])
            subprocess.run([scmap.find_cli(), "unitdef", "set", path, "Protoss Interceptor", "--buildable", "none", "--in-place"], check=True, capture_output=True)
            self.assertTrue([b for b in recipe.armed(path, STATS) if "인터셉터" in b])

    def test_units_the_game_cannot_use_are_still_refused(self):
        for ident, units, word in (("caverns", {"target": "Terran Comsat Station"}, "붙어야"), ("caverns", {"target": "Terran Academy"}, "수를 세는"), ("embers", {"hero": "Terran Marine"}, "둘레"),
                                   ("spores", {"gun": "Protoss Photon Cannon"}, "파일런"), ("stampede", {"foe": "Protoss Dark Templar"}, "unseen"), ("stampede", {"foe": "Raszagal (Corsair)"}, "쓸 수 없습니다"),
                                   ("dropship", {"target": "Protoss Interceptor"}, "쓸 수 없습니다")):
            bad = recipe.shape(changed(LAVA, lambda d: pick(d, ident)["units"].update(units)), STATS)
            self.assertTrue([b for b in bad if f"missions[{ident}]" in b and word in b], (ident, units, bad))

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
            bad = changed(timed(LAVA), lambda d: d["missions"][0].update(limit=20))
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
