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


def short(d, n=3):
    """앞의 섬 몇 개만 남긴 설계. 흐름을 빨리 돌려 볼 때 쓴다."""
    return {**d, "missions": d["missions"][:n]}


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

    # unseen 의 알은 P12 것이라 체력도 P12 를 가리켜 채운다. 배운 맵도 같다. 이것 말고는 게임이 무시하는 자리를 쓰지 않는다
    KNOWN = {("Modify Unit Hit Points", "Player 12", m["units"]["dummy"]) for d in DESIGNS.values() for m in d["missions"] if m["kind"] == "unseen"}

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
                self.assertEqual((w.var("party"), w.lost - self.KNOWN), (len(present), set()))
        w = simulate.play(world(LAVA, (3,)), LAVA)               # 섬을 모두 지나며 무시되는 줄이 더 없는지
        self.assertEqual((w.ended, w.lost), ({"Player 3": "Victory"}, {k for k in self.KNOWN if k[2] == pick(LAVA, "embers")["units"]["dummy"]}))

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


# 설치본의 arr\\weapons.dat 를 따로 읽어 옮긴 원래 값: 무기 번호 → (사거리 픽셀, 공격 간격 프레임)
WEAPONS = {0: (128, 15), 1: (160, 15), 2: (224, 22), 3: (192, 22), 4: (160, 30), 5: (160, 22), 16: (160, 30), 18: (160, 30), 19: (192, 30), 21: (192, 30),
           23: (192, 22), 29: (224, 15), 38: (128, 15), 39: (160, 15), 46: (256, 30), 47: (256, 30), 48: (96, 30), 49: (96, 30), 52: (224, 15), 66: (128, 30),
           69: (96, 22), 73: (128, 30), 75: (128, 30), 77: (160, 45), 78: (160, 45), 112: (192, 22), 113: (192, 22), 114: (128, 30), 116: (192, 22)}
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
                if t:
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
                (lambda d: d["missions"].append({**copy.deepcopy(pick(d, "spores")), "id": "again"}), ("spores", "again 섬에 미리 서 있는"))):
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

        def only(d):
            d["options"]["eud_islands"]["islands"]["shield"].update(range=6, cooldown=40)
            d["missions"] = [pick(d, "shield")]
        bad = balance.judge(on("lava-islands", only), balance.measure(on("lava-islands", only), STATS, 6, (("보통", "혼자"),)))
        self.assertTrue([b for b in bad if "missions[shield]" in b and "너무 어렵습니다" in b], bad)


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
                self.assertEqual(recipe.armed(path), [])
            cli = scmap.Cli(path)
            for may, done, words in (("1", "1", "열려 있지 않습니다"), ("1,8", "1,8", "스스로 땅에 숨을")):
                cli.edit("tech", "set", path, "11", "--available", may, "--researched", done)
                self.assertTrue([b for b in recipe.armed(path) if "P8" in b and words in b], recipe.armed(path))
            cli.edit("preset", "set", path, "0", "--clear")
            self.assertTrue([b for b in recipe.armed(path) if "UPRP 0번" in b])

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
            self.assertTrue([b for b in recipe.armed(path) if "스캐럽" in b and "P8" in b])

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
