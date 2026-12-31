"""배운 맵 없이 도는 시험. 나눠 돌릴 수 있다: python3 test_recipe.py [Rules|Rivals|Refusals|Requests|Maps ...]

Rules, Rivals, Refusals, Requests 는 셈과 모의만 해서 빠르다. Maps 는 예시를 실제로 만들고 SPLASH_CLI 와 SC_INSTALL 이 있어야 한다."""
from __future__ import annotations

import collections
import copy
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
SCRIPTS = os.path.join(HERE, "..", "..", "scripts")
sys.path[:0] = [HERE, SCRIPTS]
import design  # noqa: E402
import play  # noqa: E402
import rules  # noqa: E402
from design import CYCLE, Design, Refused, copy_problems, plan_problems, shape_problems  # noqa: E402
from world import World, parse  # noqa: E402

EXAMPLES = {f[:-5]: json.load(open(os.path.join(HERE, "examples", f), encoding="utf-8")) for f in sorted(os.listdir(os.path.join(HERE, "examples"))) if f.endswith(".json")}
STATS = play.load_stats()


def small():
    """시험에만 쓰는 작은 판: 3x3 칸, 사람 둘과 컴퓨터 둘."""
    say = {k: f"{{노랑}}{k}{{기본}}" + "".join("{%s}" % s for s in slots) for k, (_f, slots) in design.SAYS.items()}
    ling = {"unit": "Zerg Hydralisk", "n": 6}
    return {
        "concept": "시험", "size": [64, 64], "level": "보통", "players": 1, "length": [2, 30],
        "ground": {"tileset": 4, "how": "네모", "wall": "Water", "cell": "Dirt", "room": "Dirt", "decor": 0},
        "cells": [{"id": f"{r}{c}", "rect": [2 + 14 * c, 2 + 12 * r, 14, 12]} for r in range(3) for c in range(3)],
        "seats": [{"seat": 1, "who": "사람", "team": "가", "home": ["00"], "troops": ling}, {"seat": 2, "who": "사람", "team": "나", "home": ["02"], "troops": ling},
                  {"seat": 7, "who": "컴퓨터", "team": "다", "home": ["20"], "troops": ling, "rival": "기본"}, {"seat": 8, "who": "컴퓨터", "team": "라", "home": ["22"], "troops": ling, "rival": "기본"}],
        "teams": {t: {"name": t} for t in "가나다라"},
        "kinds": [{"id": "굴", "building": "Zerg Sunken Colony", "name": "굴", "hp": 3000, "unit": "Zerg Hydralisk", "n": 1, "every": 6}],
        "units": {"Zerg Hydralisk": {"name": "히드라", "hp": 80, "damage": 10}},
        "claim": {"how": ["밀어내기"], "price": 200, "need": 3, "rule": "적 없음", "kind": "굴"},
        "money": {"start": 300, "every": 10, "ore": 15, "kill": 4, "raze": 100}, "cap": {"base": 15, "land": 8},
        "comeback": {"refund": 50}, "win": {}, "landless": 30, "left": "빈 땅",
        "rivals": {"기본": {"think": 10, "wait": 5, "troops": 6, "send": "모두", "wants": ["빈 땅", "아무 데나"], "stick": 1, "income": 0}},
        "text": {"title": "시험", "description": "시험", "goals": "{노랑}목표\n{초록}이김\n{빨강}짐", "briefing": ["시험"], "picker": "일꾼", "board": "땅", "forces": ["사람", "컴퓨터"], "tips": [], "say": {k: v for k, v in say.items()}}}


def tidy(d):
    """쓰지 않는 글 칸을 남겨도 되므로 필요한 것만 확인한다."""
    return [b for b in plan_problems(Design(d))]


def world(d, here=(1,), seed=1, log=None):
    D = Design(d)
    A = play.Arena(D, STATS)
    return World(D, A.rows, A.land, STATS, list(here), random.Random(seed), A.first, log)


def lands(W, p):
    return W.count["판", p, "Buildings"]


def var(d, name):
    return rules.Script(Design(d)).slot(name)


class Rules(unittest.TestCase):
    def test_hold_claims_and_pays(self):
        d = small()
        d["seats"][2]["rival"] = d["seats"][3]["rival"] = "잠"
        d["rivals"] = {"잠": {**d["rivals"]["기본"], "wait": 9000}}
        d["money"].update(ore=0, kill=0)
        W = world(d)
        W.send([u for u in W.units if u.own == 1 and u.speed], *Design(d).middle("01"))
        for _ in range(12):
            W.advance()
        self.assertEqual(lands(W, 1), 2)
        self.assertEqual(W.ore[1], 100)

    def test_no_money_no_land(self):
        d = small()
        d["money"].update(start=0, ore=0)
        W = world(d)
        W.send([u for u in W.units if u.own == 1 and u.speed], *Design(d).middle("01"))
        for _ in range(12):
            W.advance()
        self.assertEqual(lands(W, 1), 1)

    def test_worker_builds_and_grows(self):
        d = workers(small())
        self.assertEqual(tidy(d), [])
        W = world(d)
        D = Design(d)
        u = W.make("Terran SCV", 1, *D.middle("01"))
        W.advance()
        self.assertTrue(u.dead)
        self.assertEqual(lands(W, 1), 2)
        W.make("Terran SCV", 1, *D.middle("00"))
        for _ in range(3):
            W.advance()
        self.assertEqual(W.count["땅 00", 1, "Zerg Spawning Pool"], 1)
        self.assertEqual(sum(n for (_p, t), n in W.said.items() if "lose_land" in t), 0, "키우는 동안 잃었다고 알리면 안 된다")

    def test_old_land_grows_by_itself(self):
        d = small()
        d["kinds"][0].update(next="큰굴", after=20)
        d["kinds"].append({"id": "큰굴", "building": "Zerg Spawning Pool", "name": "큰굴", "hp": 3000, "unit": "Zerg Hydralisk", "n": 2, "every": 6})
        W = world(d)
        for _ in range(20):
            W.advance()
        self.assertEqual(W.count["땅 00", 1, "Zerg Spawning Pool"], 1)

    def test_everyone_on_the_side_wins_together(self):
        d = teams(small())
        self.assertEqual(tidy(d), [])
        W = world(d, (1, 2))
        for u in [u for u in W.units if u.own > 2]:
            W.drop(u)
        for _ in range(8):
            W.advance()
        self.assertEqual(W.result, {1: "Victory", 2: "Victory"})

    def test_landless_is_out(self):
        d = small()
        d["money"].update(start=0, ore=0, kill=0)
        W = world(d)
        for u in [u for u in W.units if u.own == 1 and u.building]:
            W.drop(u)
        for _ in range(int(30 / CYCLE) + 6):
            W.advance()
            W.ore[1] = 0
        self.assertEqual(W.result.get(1), "Defeat")

    def test_leaver_does_not_stop_the_game(self):
        for left in ("빈 땅", "컴퓨터"):
            for seat in (1, 2):
                d = small()
                d["left"] = left
                d["win"] = {"time": {"minutes": 4, "tie": "함께"}}
                W = world(d, (1, 2))
                for i in range(260):
                    W.advance()
                    if i == 20:
                        W.leave(seat)
                    if i == 22:
                        self.assertEqual(lands(W, 12), 0)
                self.assertIn(3 - seat, W.result)

    def test_clock_picks_the_widest_and_extends_a_tie(self):
        d = small()
        d["rivals"]["기본"]["wait"] = 9000
        d["win"] = {"time": {"minutes": 1, "tie": "연장"}}
        W = world(d, (1, 2))
        for _ in range(int(80 / CYCLE)):
            W.advance()
        self.assertFalse(W.result, "비기면 더 한다")
        W.make("Zerg Sunken Colony", 1, *Design(d).middle("01"))
        for _ in range(int(60 / CYCLE)):
            W.advance()
        self.assertEqual(W.result.get(1), "Victory")

    def test_crown_adds_up(self):
        d = small()
        d["rivals"]["기본"]["wait"] = 9000
        d["win"] = {"crown": {"cells": ["11"], "seconds": 20, "how": "더해서"}}
        W = world(d, (1,))
        W.make("Zerg Sunken Colony", 1, *Design(d).middle("11"))
        for _ in range(24):
            W.advance()
        self.assertEqual(W.result.get(1), "Victory")

    def test_crowd_stays_under_the_limit(self):
        d = small()
        d["rivals"]["기본"]["wait"] = 9000
        W = world(d)
        for _ in range(400):
            W.advance()
        for p in (1, 7, 8):
            self.assertLessEqual(W.total[p, "Men"], 15 + 8 * lands(W, p) + 2)

    def test_wild_refills_but_does_not_pile_up(self):
        d = wild(small())
        self.assertEqual(tidy(d), [])
        d["rivals"]["기본"]["wait"] = 9000
        W = world(d)
        for u in [u for u in W.units if u.own == 6 and not u.building][:3]:
            W.drop(u)
        for _ in range(200):
            W.advance()
        self.assertEqual(W.total[6, "Men"], 5)

    def test_triggers_keep_to_what_the_game_allows(self):
        for name, d in {"작은 판": small(), "일꾼": workers(small()), **EXAMPLES}.items():
            D = Design(d)
            for who, conds, acts, _keep in parse(rules.Script(D).build()):
                self.assertLessEqual(len(conds), 16, name)
                self.assertLess(len(acts), 64, name)
                self.assertFalse([w for w in who if w not in {f"Player {n}" for n in D.seats}], name)
                for kind, a in acts:
                    if kind == "Set Deaths":                 # P8 이나 제 칸에만 적는다. 그 밖의 칸은 비어 있을 수 있다
                        self.assertIn(a[0], ("Current Player", "Player 8"), name)
                    self.assertNotEqual(kind, "Wait", "기다림은 다른 트리거를 막는다")
                for kind, a in conds:
                    if kind == "Deaths":
                        self.assertIn(a[0], ("Current Player", "Player 8"), name)
                    if kind == "Bring" and a[3] == "At most" and a[0] != "Current Player":      # 남의 것을 종류로 '이하' 셀 때는 게임이 다르게 셀 수 있다(OpenBW)
                        self.assertIn(a[1], ("Men", "Buildings"), name)

    def test_people_count_changes_nothing_unless_asked(self):
        """인원수 보정은 기본이 꺼져 있다. 켜야만 사람 수를 센다."""
        d = small()
        S = rules.Script(Design(d))
        S.build()
        self.assertNotIn("people", S.var)
        for e in EXAMPLES.values():
            self.assertFalse(any("by_people" in r for r in e["rivals"].values()))
        d["rivals"]["기본"].update(wait=9000, by_people={"army": [50, 100]})
        self.assertEqual(tidy(d), [])
        got = []
        for here in ((1,), (1, 2)):
            W = world(d, here)
            for _ in range(200):
                W.advance()
            got.append(W.total[7, "Men"])
        self.assertLess(got[0], got[1] - 5)

    def test_placed_units_do_not_overlap(self):
        for name, d in {"작은 판": wild(small()), **EXAMPLES}.items():
            rows = [(x, y) for u, _o, x, y in play.preplaced(Design(d)) if not STATS[u]["flags"] & 1]
            for i, (x, y) in enumerate(rows):
                self.assertFalse([1 for u, v in rows[:i] if abs(x - u) < 17 and abs(y - v) < 17], name)

    def test_words_come_from_the_design(self):
        d = small()
        mark = copy.deepcopy(d)
        mark["text"] = json.loads(re.sub(r"[가-힣]+", lambda m: m[0] if m[0] in (*design.COLORS, "편", *design.Design(d).values()) else "표시", json.dumps(d["text"], ensure_ascii=False)))
        mark["text"]["forces"] = ["표시a", "표시b"]
        for _who, _c, acts, _k in parse(rules.Script(Design(mark)).build()):
            for kind, a in acts:
                if kind in ("Display Text Message", "Set Mission Objectives"):
                    self.assertFalse(set(re.findall(r"[가-힣]+", a[-1])) - {"표시", "가", "나", "다", "라"}, a)


class Rivals(unittest.TestCase):
    """원본에 없던 컴퓨터 상대가 정말 땅을 넓히고 싸우는가."""

    def test_they_expand_from_every_seat(self):
        for send in ("모두", "두 칸", "옆 칸"):
            d = small()
            d["rivals"]["기본"]["send"] = send
            W = world(d)
            for _ in range(int(120 / CYCLE)):
                W.advance()
            self.assertGreaterEqual(lands(W, 7) + lands(W, 8), 5, send)

    def test_they_attack_people(self):
        d = small()
        got = 0
        for seed in range(3):
            W = world(d, seed=seed)
            for _ in range(int(900 / CYCLE)):
                W.advance()
            got += W.result.get(1) == "Defeat"
        self.assertEqual(got, 3, "가만히 있으면 진다")

    def test_strength_follows_the_design(self):
        """성격 칸만 바꿔 쉬움부터 아주 어려움까지 벌어진다."""
        rate = []
        for r in ({"think": 45, "miss": 5, "send": "옆 칸"}, {"think": 5, "send": "모두", "wait": 1, "income": 80, "guard": 4, "wants": ["사람", "빈 땅", "아무 데나"], "buys": {"unit": "Zerg Hydralisk", "n": 4, "price": 150}}):
            d = small()
            d["rivals"]["기본"].update(r)
            rows = play.measure(Design(d), STATS, [([1 + i % 2], i, "보통") for i in range(8)], workers=1)
            rate.append(sum(bool(x["won"]) for x in rows))
        self.assertGreaterEqual(rate[0], 6)
        self.assertLessEqual(rate[1], 2)

    def test_no_seat_is_picked_on(self):
        """앞 번호 칸만 자주 치면 그 자리에 앉은 사람만 진다."""
        d, n = small(), var(small(), "target")
        first = collections.Counter()
        for seed in range(60):
            W = world(d, seed=seed)
            while not W.deaths[7, n]:
                W.advance()
            first[W.deaths[7, n]] += 1
        self.assertEqual(len(first), 2)
        self.assertGreater(min(first.values()), 15, first)

    def test_target_choices(self):
        d = small()
        d["win"] = {"crown": {"cells": ["11"], "seconds": 600, "how": "더해서"}}
        d["rivals"]["기본"].update(wants=["특별한 땅", "사람", "앞선 편", "약한 땅", "아무 데나"], weak=4, guard=3)
        self.assertEqual(tidy(d), [])
        W = world(d, (1, 2))
        for _ in range(int(240 / CYCLE)):
            W.advance()
        self.assertTrue(W.count["땅 11", 7, "Buildings"] or W.count["땅 11", 8, "Buildings"] or W.result)


def workers(d):
    d["claim"].update(how=["일꾼"], grow="일꾼", carriers=[{"id": "일꾼", "unit": "Terran SCV", "name": "일꾼", "hp": 60, "price": 100, "gives": {"굴": 100}}])
    d["kinds"][0]["next"] = "큰굴"
    d["kinds"].append({"id": "큰굴", "building": "Zerg Spawning Pool", "name": "큰굴", "hp": 3000, "unit": "Zerg Hydralisk", "n": 2, "every": 6})
    d["shop"] = {"rect": [2, 46, 14, 9], "goods": [{"kind": "일꾼", "carrier": "일꾼", "name": "일꾼", "price": 100, "say": "{초록}일꾼"}]}
    return d


def teams(d):
    for s, t in zip(d["seats"], "가가다다"):
        s["team"] = t
    d["teams"] = {"가": {"name": "가"}, "다": {"name": "다"}}
    return d


def wild(d):
    d["seats"].insert(0, {"seat": 6, "who": "야생", "team": "괴물", "home": ["11"]})
    d["cells"][4]["guard"] = {"unit": "Zerg Hydralisk", "n": 5}
    d["text"]["forces"] = ["사람", "컴퓨터", "괴물"]
    return d


class Refusals(unittest.TestCase):
    def refused(self, change, word):
        d = small()
        change(d)
        bad = shape_problems(d) or tidy(d)
        self.assertTrue(any(word in f"{w} {m}" for _k, w, m in bad), f"'{word}' 이 없습니다: {bad}")

    def test_small_is_fine(self):
        self.assertEqual(shape_problems(small()), [])
        self.assertEqual(tidy(small()), [])

    def test_nothing_is_assumed(self):
        for key in design.SHAPE:
            if not key.endswith("?"):
                d = small()
                del d[key]
                self.assertTrue(any(w == key for _k, w, _m in shape_problems(d)), key)

    def test_broken_designs(self):
        def human_at_8(d):
            d["seats"][3].update(who="사람")
            d["seats"][3].pop("rival")
        cases = [
            (human_at_8, "P8"),
            (lambda d: d["seats"].__delitem__(slice(2, 4)), "P8"),
            (lambda d: [s.update(who="야생") for s in d["seats"][2:]], "상대가 없습니다"),
            (lambda d: d["cells"][4].update(rect=[16, 14, 20, 12]), "겹칩니다"),
            (lambda d: d["cells"][8].update(rect=[50, 50, 14, 12]), "비워 둡니다"),
            (lambda d: d.update(roads=[["00", "01"]]), "이웃한 칸이 없습니다"),
            (lambda d: d["cap"].update(land=200), "1700"),
            (lambda d: d["rivals"]["기본"].update(troops=40), "영영 가만히"),
            (lambda d: d["rivals"]["기본"].update(wants=["빈 땅"]), "아무 데나"),
            (lambda d: d["rivals"]["기본"].update(by_people={"income": [1]}), "by_people"),
            (lambda d: d["kinds"][0].update(building="Terran Barracks"), "세울 수 있는 건물"),
            (lambda d: d["kinds"][0].update(unit="Zerg Queen"), "병력으로 쓰지 않습니다"),
            (lambda d: d["claim"].update(how=["일꾼"]), "일꾼이 없습니다"),
            (lambda d: d["claim"].pop("kind"), "claim.kind"),
            (lambda d: d["comeback"].update(reborn={"every": 10, "unit": "Zerg Hydralisk", "n": 3}), "같은 편"),
            (lambda d: d["win"].update(lands={"count": 50, "hold": 10}), "칸입니다"),
            (lambda d: d["text"]["say"].pop("take"), "text.say.take"),
            (lambda d: d["text"].update(goals="목표"), "text.goals"),
            (lambda d: d["text"]["say"].update(take="땅을(를) 얻었습니다 {없는것}"), "없는 이름표"),
            (lambda d: workers(d)["shop"]["goods"][0].update(name="일꾼 100원"), "값을 적지 마세요"),
            (lambda d: workers(d)["claim"]["carriers"][0].update(gives={"굴": 60}), "100"),
            (lambda d: d["kinds"][0].update(building="Protoss Gateway"), "동력"),
            (lambda d: d["kinds"].append({"id": "둘", "building": "Terran Armory", "name": "둘", "hp": 900, "unit": "Zerg Hydralisk", "n": 1, "every": 6}), "크립"),
            (lambda d: d["money"].update(ores=3), "모르는 칸"),
        ]
        for change, word in cases:
            with self.subTest(word):
                self.refused(change, word)

    def test_copies_are_refused(self):
        first = next(iter(EXAMPLES.values()))
        same = copy.deepcopy(first)
        self.assertTrue(copy_problems(Design(same), None))
        for c in same["cells"]:                                  # 뒤집어도 같은 배치다
            c["rect"][0] = same["size"][0] - c["rect"][0] - c["rect"][2]
        self.assertTrue(copy_problems(Design(same), None))
        same["bend"] = {"닮음": "사용자가 그대로 해 달라고 했다"}
        self.assertFalse(copy_problems(Design(same), None))
        for a in EXAMPLES:
            self.assertFalse(copy_problems(Design(EXAMPLES[a]), os.path.join(HERE, "examples", a + ".json")), "예시끼리도 닮지 않는다")

    def test_a_bad_balance_is_refused(self):
        import recipe
        d = small()
        d.update(level="아주 어려움")
        d["rivals"]["기본"].update(think=60, wait=600)
        _text, bad = recipe.judge(Design(d), STATS, None, None, 1, 6)
        self.assertTrue(any(k == "난이도" for k, _w, _m in bad), bad)


# ------------------------------------------------------------------ 사용자가 할 법한 말. 코드를 안 고치고 설계만으로 되는가

def ask_ten_minutes(d):
    d.update(length=[2, 14])
    d["win"] = {"time": {"minutes": 10, "tie": "함께"}}


def ask_space(d):
    d["ground"].update(tileset=1, wall="Space", cell="Platform", line="Plating", room="Dark Platform")


def ask_very_hard(d):
    d["level"] = "아주 어려움"
    d["rivals"]["기본"].update(think=6, wait=1, income=70, guard=4)


def ask_mutal(d):
    """뮤탈 땅따먹기: 떨어진 섬. 벽 대신 하늘이다."""
    d["kinds"] = [{"id": "둥지", "building": "Zerg Spire", "name": "둥지", "hp": 2500, "unit": "Zerg Mutalisk", "n": 1, "every": 8}]
    d["units"] = {"Zerg Mutalisk": {"name": "뮤탈리스크", "hp": 120, "damage": 9}}
    d["claim"]["kind"] = "둥지"
    for s in d["seats"]:
        s["troops"] = {"unit": "Zerg Mutalisk", "n": 6}
    d["cells"] = [{**c, "rect": [c["rect"][0] + 2, c["rect"][1] + 1, 10, 9]} for c in d["cells"]]
    d["roads"] = [[f"{r}{c}", f"{r}{c + 1}"] for r in range(3) for c in range(2)] + [[f"{r}{c}", f"{r + 1}{c}"] for r in range(2) for c in range(3)]


def ask_mixed_units(d):
    d["kinds"] = [{"id": "관문", "building": "Protoss Pylon", "name": "수정탑", "hp": 2500, "unit": "Protoss Zealot", "n": 1, "every": 6}, {"id": "기계", "building": "Warp Gate", "name": "기계실", "hp": 2500, "unit": "Protoss Dragoon", "n": 1, "every": 8}]
    d["units"] = {"Protoss Zealot": {"name": "질럿", "hp": 160, "damage": 8}, "Protoss Dragoon": {"name": "드라군", "hp": 180, "damage": 20}}
    d["claim"]["kind"] = "관문"
    for i in (1, 3, 5, 7):
        d["cells"][i]["kind"] = "기계"
    for s in d["seats"]:
        s["troops"] = {"unit": "Protoss Zealot", "n": 5}


def ask_one_on_one(d):
    d["seats"] = [d["seats"][0], d["seats"][3]]
    d["teams"] = {"가": {"name": "나"}, "라": {"name": "컴퓨터"}}


def ask_two_friends(d):
    teams(d)
    d["comeback"]["reborn"] = {"every": 20, "unit": "Zerg Hydralisk", "n": 4}


def ask_random_buildings(d):
    workers(d)
    d["claim"]["carriers"][0]["gives"] = {"굴": 70, "큰굴": 30}


def ask_no_special_land(d):
    for c in d["cells"]:
        c.pop("perk", None)
    d["win"] = {"lands": {"count": 9, "hold": 5}}


def ask_hatcheries(d):
    d["kinds"] = [{"id": "해처리", "building": "Zerg Hatchery", "name": "해처리", "hp": 3000, "unit": "Zerg Zergling", "n": 2, "every": 7, "next": "레어", "after": 60},
                  {"id": "레어", "building": "Zerg Lair", "name": "레어", "hp": 4000, "unit": "Zerg Zergling", "n": 3, "every": 7, "next": "하이브", "after": 90},
                  {"id": "하이브", "building": "Zerg Hive", "name": "하이브", "hp": 5000, "unit": "Zerg Zergling", "n": 4, "every": 7}]
    d["units"] = {"Zerg Zergling": {"name": "저글링", "hp": 45, "damage": 6}}
    d["claim"]["kind"] = "해처리"
    for s in d["seats"]:
        s["troops"] = {"unit": "Zerg Zergling", "n": 8}


def ask_help_the_weak(d):
    d["comeback"] = {"aid": {"every": 5, "ore": 60}, "under": {"lands": 2, "every": 10, "ore": 30}, "upkeep": {"lands": 6, "every": 10, "ore": 40}, "mend": {"every": 6, "n": 4}}


def ask_neutral_monsters(d):
    wild(d)
    d["win"] = {"crown": {"cells": ["11"], "seconds": 60, "how": "이어서"}}


REQUESTS = {"10분짜리로": ask_ten_minutes, "우주 기지로": ask_space, "아주 어렵게": ask_very_hard, "뮤탈로 해 줘": ask_mutal, "질럿이랑 드라군 섞어서": ask_mixed_units, "컴퓨터랑 1대1": ask_one_on_one,
            "친구랑 한편으로": ask_two_friends, "땅 사면 랜덤 건물": ask_random_buildings, "특별한 땅 없이 전부 차지하면 끝": ask_no_special_land, "해처리 키우는 식으로": ask_hatcheries,
            "지는 사람도 뒤집을 수 있게": ask_help_the_weak, "가운데에 괴물이 지키게": ask_neutral_monsters}


class Requests(unittest.TestCase):
    def test_each_is_only_a_design_change(self):
        for words, change in REQUESTS.items():
            with self.subTest(words):
                d = small()
                change(d)
                self.assertEqual(shape_problems(d), [])
                self.assertEqual(tidy(d), [])
                A = play.Arena(Design(d), STATS)
                rows = [play.game(A, [1], seed, minutes=30) for seed in (1, 2, 3)]
                self.assertTrue(all(r["over"] for r in rows), "끝나지 않는다")
                self.assertTrue(any(sum(c.values()) > sum(r["curve"][0].values()) for r in rows for c in r["curve"]), "땅이 늘지 않는다")


@unittest.skipUnless(os.environ.get("SC_INSTALL"), "SC_INSTALL 이 있어야 한다")
class Maps(unittest.TestCase):
    def made(self, d, tmp, *more):
        path, out = os.path.join(tmp, "d.json"), os.path.join(tmp, "o.scx")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({**d, "bend": {"닮음": "시험"}}, f, ensure_ascii=False)
        r = subprocess.run([sys.executable, os.path.join(HERE, "recipe.py"), "--design", path, out, *more], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        return r, out

    def checked(self, d):
        with tempfile.TemporaryDirectory() as tmp:
            r, out = self.made(d, tmp, "--keep-refused")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            for tool in ("check_map.py", "check_buttons.py"):
                c = subprocess.run([sys.executable, os.path.join(SCRIPTS, tool), out], capture_output=True, text=True, stdin=subprocess.DEVNULL)
                self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
            return r.stdout

    def test_examples(self):
        for name, d in EXAMPLES.items():
            with self.subTest(name):
                self.checked(d)

    def test_requests_become_maps(self):
        for words in ("우주 기지로", "뮤탈로 해 줘", "땅 사면 랜덤 건물", "해처리 키우는 식으로", "가운데에 괴물이 지키게"):
            with self.subTest(words):
                d = small()
                REQUESTS[words](d)
                self.checked(d)

    def test_broken_ground_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = small()
            d["ground"]["patches"] = [{"rect": [2, 13, 42, 3], "terrain": "Water"}]
            r, _out = self.made(d, tmp, "--check")
            self.assertIn("걸어갈 수 없습니다", r.stderr)
            d = small()
            d["ground"]["cell"] = "Temple"
            r, _out = self.made(d, tmp, "--check")
            self.assertIn("지을 수 없는 바닥", r.stderr)
            d = small()
            d["ground"]["patches"] = [{"rect": [10, 6, 2, 3], "terrain": "Water"}]
            r, _out = self.made(d, tmp, "--check")
            self.assertIn("몸이 벽에 닿습니다", r.stderr)
            r = subprocess.run([sys.executable, os.path.join(HERE, "recipe.py"), os.path.join(tmp, "x.scx")], capture_output=True, text=True, stdin=subprocess.DEVNULL)
            self.assertIn("설계 파일이 없습니다", r.stderr)


if __name__ == "__main__":
    unittest.main()
