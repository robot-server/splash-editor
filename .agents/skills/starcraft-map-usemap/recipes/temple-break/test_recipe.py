#!/usr/bin/env python3
"""배운 맵 없이 도는 시험. 나눠서 돌릴 수 있다.

    python3 test_recipe.py                 # 빠른 것 모두 (칸, 부대, 트리거, 자리)
    python3 test_recipe.py Shape Seats     # 이름을 골라서
    python3 test_recipe.py Build           # 예시로 맵을 지어 되읽는다 (SC_INSTALL 필요, 느리다)
"""
from __future__ import annotations

import concurrent.futures
import copy
import glob
import json
import os
import re
import sys
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import balance  # noqa: E402
import design as form  # noqa: E402
import land  # noqa: E402
import recipe  # noqa: E402
import rules  # noqa: E402
import world  # noqa: E402

EXAMPLES = sorted(glob.glob(os.path.join(HERE, "examples", "*.json")))


def flat(d):
    """지형을 안 그리고 온통 걸을 수 있는 땅으로 본 길. 트리거만 볼 때 쓴다."""
    w, h = d["land"]["size"]
    g = types.SimpleNamespace(w=w, h=h, walk=[[True] * w for _ in range(h)])
    g.wide = g.walk
    return world.Maze(g)


def game(d, people, *, seed=1, minutes=40, quits=None, plan=None, weak=True):
    """짧은 판. weak 면 건물을 약하게 해서 빨리 끝낸다."""
    d = copy.deepcopy(d)
    if weak:
        d["break"]["core"].update(hp=2500, shields=0)
        for f in (d["break"].get("fronts") or {}).values():
            f.update(hp=600, shields=0)
    lobby, got = land.Lobby(d), [{} for _ in d["styles"][0]["rooms"]]
    return balance.play((d, flat(d), lobby, got, None, people, seed, 1.0, plan or {"smart": 0}, minutes, quits))


def alone(job):
    return game(job[0], [job[1]], seed=job[1])


def helped(d):
    """예시에 가스와 지원 방을 붙인다."""
    d = copy.deepcopy(d)
    d["gas"] = {"start": 30, "seconds": 1, "steps": [[2, 60]]}
    d["helps"] = {"aid": [{"name": "@드랍십", "note": "@나릅니다", "units": {"Terran Dropship": 2}, "gas": 10}, {"name": "@SCV", "note": "@고칩니다", "units": {"Terran SCV": 3}, "gas": 15}]}
    d["crew"]["helper"] = "Gui Montag (Firebat)"
    for x in d["styles"]:
        x["help"] = "aid"
    d["names"].update({"Gui Montag (Firebat)": "@지원병", "Terran Dropship": "@드랍십", "Terran SCV": "@SCV"})
    d["text"].update(help="@지원")
    d["land"]["lobby"].append([0, 0, 64, 32])
    d["allow"] = {"alike": "시험"}
    return d


class Base(unittest.TestCase):
    def setUp(self):
        self.all = [(os.path.basename(p), form.load(p)) for p in EXAMPLES]
        self.d = copy.deepcopy(next(d for _, d in self.all if form.battles(d)))           # 컴퓨터가 싸우는 것
        self.only = copy.deepcopy(next(d for _, d in self.all if not form.battles(d)))    # 사람끼리 하는 것

    def refused(self, d, at):
        bad = form.check(d)
        self.assertTrue(any(at in a for a, _ in bad), f"{at} 로 거절해야 하는데: {bad.tell() or '통과'}")


class Shape(Base):
    def test_examples_pass(self):
        self.assertGreaterEqual(len(self.all), 2)
        for name, d in self.all:
            self.assertEqual(form.check(d), [], name)

    def test_every_must_is_asked(self):
        """꼭 있어야 하는 칸을 하나씩 빼면 그 칸을 정하라고 알려 준다."""
        for path, _, must, _ in form.FORMAT:
            if not must or "[]" in path or "*" in path:
                continue
            if must == 2:                                                        # 컴퓨터가 싸울 때만 꼭 있어야 한다
                self.assertNotIn(path.split(".")[-1], self.only.get(path.split(".")[0], {}), path)
            d, node = copy.deepcopy(self.d), None
            *ps, last = path.split(".")
            node = d
            for p in ps:
                node = node[p]
            del node[last]
            self.refused(d, path)

    def test_stray_and_wrong(self):
        def bend(at, **change):
            d = copy.deepcopy(change.get("base") or self.d)
            change["do"](d)
            self.refused(d, at)
        bend("land.hmm", do=lambda d: d["land"].update(hmm=1))
        bend("teams[0].computers", do=lambda d: [t.update(computers=0) for t in d["teams"]])
        bend("teams", do=lambda d: d["teams"][0].update(computers=0))
        bend("computer", do=lambda d: d.update(fill="none"))
        bend("helps", do=lambda d: d.update(gas={"start": 9, "seconds": 1, "steps": [[1, 50]]}))
        bend("teams", do=lambda d: [t.update(humans=7) for t in d["teams"]])
        bend("crew.token", do=lambda d: d["crew"].update(token=d["crew"]["drafter"]))
        bend("crew.drafter", do=lambda d: d["crew"].update(drafter="Kakaru (Twilight Critter)"))
        bend("computer.scout", do=lambda d: (d["computer"].pop("scout", None), next(q["any"][0][1] for q in d["squads"].values() if "any" in q).update({"Protoss Dark Templar": 2})))
        bend("start.max", do=lambda d: (d["start"].update(max=12), next(q["any"][0][1] for q in d["squads"].values() if "any" in q).update({"Zerg Zergling": 24})))
        bend("team_units[0]", do=lambda d: d.update(team_units=[{"unit": "Protoss Observer", "at": [20, 60], "invincible": True}]))
        bend("break.need", base=self.only, do=lambda d: d["break"].update(need=99))
        bend("names.", do=lambda d: d["names"].pop(d["crew"]["drafter"]))
        bend("text.goal", do=lambda d: d["text"].update(goal="{nope}"))
        bend("text.win", do=lambda d: d["text"].update(win="신전을(를) 부쉈습니다"))

    def test_upgrade_cap_needs_a_reason(self):
        """안 적으면 0~255 다. 까닭 없이 낮추거나 3에서 시작하면 거절하고, 까닭을 적으면 그대로 받는다."""
        self.assertEqual((form.ups(self.only)["start"], form.ups(self.only)["levels"]), (0, 255))
        for change, at in (({"levels": 20}, "upgrade.levels"), ({"start": 3}, "upgrade.start")):
            d = copy.deepcopy(self.only)
            d["upgrade"].update(change)
            self.refused(d, at)
            d["upgrade"]["why"] = "사용자가 바랐다"
            self.assertEqual(form.check(d), [])

    def test_any_unit_the_game_can_make(self):
        """부대, 고르는 유닛, 숨는 견본을 비추는 유닛을 마음대로 바꿔도 되고, 게임이 못 만드는 것만 거절한다."""
        def cloaked(**crew):
            d = copy.deepcopy(self.only)
            next(iter(d["squads"].values()))["units"] = {"Zeratul (Dark Templar)": 1}
            d["team_units"] = [{"unit": "Terran Missile Turret", "at": [18, 62], "invincible": False}]
            d["crew"].update(crew)
            for u in form.named_units(d):
                d["names"].setdefault(u, "이름")
            return d
        for crew in ({}, {"eye": "Yggdrasill (Overlord)"}, {"eye": "Terran Science Vessel", "drafter": "Sarah Kerrigan (Ghost)"}):
            d = cloaked(**crew)
            self.assertEqual(form.check(d), [], crew)
            lobby, want = land.Lobby(d), crew.get("eye", "Protoss Observer")
            spots, text = land.eyes(d, lobby), rules.Rules(d, lobby).text()
            self.assertTrue(spots)
            at = {(round(x), round(y)) for x, y in spots}
            self.assertTrue(any(u == want and (round(x), round(y)) in at for u, x, y, *_ in recipe.layout(d, lobby)))
            self.assertIn(f'"Current Player", "{want}", 1, "eye 1"', text)
            self.assertEqual("Protoss Observer" in text, want == "Protoss Observer")
        self.refused(cloaked(eye="Zerg Mutalisk"), "crew.eye")
        for at, change in (("squads.", lambda d, u: next(iter(d["squads"].values())).update(units={u: 2})), ("crew.drafter", lambda d, u: d["crew"].update(drafter=u))):
            for u in ("Raszagal (Corsair)", "Lurker Egg", "Goliath Turret"):
                d = copy.deepcopy(self.only)
                change(d, u)
                self.refused(d, at)

    def test_sign_that_shows_another_name_is_refused(self):
        """견본을 클릭해 무엇인지 알 수 없으면 거절한다."""
        for name, d in self.all:
            pads = next(iter(d["halls"].values()))["pads"]
            i = next(i for i, p in enumerate(pads) if "units" not in p["gives"])
            for change in ({"show": next(iter(form.used_units(d)))}, {"show": d["crew"]["token"]}, {"show": None}, {"note": ""}):
                e = copy.deepcopy(d)
                next(iter(e["halls"].values()))["pads"][i].update(change)
                self.refused(e, f"pads[{i}]")

    def test_support_only_squad_is_refused(self):
        next(iter(self.d["squads"].values()))["units"] = {"Terran Medic": 3}
        self.refused(self.d, "squads.")

    def test_same_as_example_is_refused(self):
        bad = form.Bad()
        d = copy.deepcopy(self.d)
        d["title"] = "다른 이름"
        recipe.alike(d, EXAMPLES, bad)
        self.assertTrue(any("squads" in a for a, _ in bad) and any("text" in a for a, _ in bad), bad.tell())
        d["allow"] = {"alike": "사용자가 같은 맵을 조금만 바꿔 달라고 했다"}
        bad = form.Bad()
        recipe.alike(d, EXAMPLES, bad)
        self.assertEqual(bad, [])


class Text(Base):
    def test_no_words_in_code(self):
        """글에 모두 표시를 붙여 트리거를 만들었을 때 표시 없는 한글이 없으면, 글이 코드에 박혀 있지 않은 것이다."""
        for name, d in self.all:
            d = copy.deepcopy(d)
            mark = lambda v: [mark(x) for x in v] if isinstance(v, list) else "@" + v
            d["text"] = {k: mark(v) for k, v in d["text"].items()}
            text = rules.Rules(d, land.Lobby(d)).text() + rules.briefing(d)
            for line in re.findall(r'"((?:[^"\\]|\\.)*)"', text):
                if re.search("[가-힣]", line):
                    self.assertIn("@", line, name)

    def test_choices_are_told_before_picking(self):
        """고르기 전에 이름이 모두 뜨고, 견본을 클릭해도 같은 이름이 보인다."""
        for name, d in self.all:
            lobby = land.Lobby(d)
            r, specs = rules.Rules(d, lobby), recipe.body_specs(d)
            text = r.text()
            for h, hall in d["halls"].items():
                for key in ("level", "left"):
                    said = r.choices(key, h, hall=hall["name"])
                    self.assertIn(said, text, name)
                    for p in hall["pads"]:
                        self.assertIn(p["name"], said, name)
                    self.assertLessEqual(said.count("\\r\\n"), 10, name)          # 화면에 열한 줄까지 뜬다
            if len(d["styles"]) > 1:
                said = r.menu("pick_style", lobby.styles, [(x["name"], x["note"]) for x in d["styles"]])
                self.assertIn(said, text, name)
                self.assertTrue(all(x["name"] in said for x in d["styles"]), name)
            if lobby.yard:                                                       # 공방은 방에서 멀 수 있다. 돈을 받으면 자기 공방이 보여야 한다
                where = land.spots(d, lobby)
                for n in form.Seats(d).people:
                    self.assertIn(f'Center View("yard {n}")', text, name)
                    x, y, w, h = where[f"yard {n}"]
                    mine = [(a, b) for u, a, b, own, _ in recipe.layout(d, lobby) if own == n and u in {b for b, _, _ in lobby.items}]
                    self.assertTrue(mine and all(abs(a - x) <= w / 2 and abs(b - y) <= h / 2 for a, b in mine), f"{name} {n}번")
            here = {u for u, *_ in recipe.layout(d, lobby)}
            for at, u, label in form.signs(d):
                self.assertIn(u, here, at)
                self.assertEqual(specs[u]["name"], label, at)

    def test_variables_stay_on_living_seats(self):
        """값은 뛰는 자리에만 적는다. P9 부터는 게임이 무시한다."""
        for name, d in self.all:
            text = rules.Rules(d, land.Lobby(d)).text()
            s = form.Seats(d)
            for who, _ in re.findall(r'Set Deaths\("([^"]+)", "([^"]+)"', text):
                self.assertTrue(who == "Current Player" or int(who.split()[1]) in s.bots, f"{name}: {who}")
            self.assertNotRegex(text, r'Create Unit[^(]*\("Player (9|1[0-2])"')

    def test_slots_never_appear(self):
        """값을 적는 유닛 종류가 맵에 나오면 죽을 때마다 값이 틀어진다."""
        for name, d in self.all:
            lobby = land.Lobby(d)
            r = rules.Rules(d, lobby)
            r.text()
            here = {u for u, *_ in recipe.layout(d, lobby)} | set(form.used_units(d))
            self.assertFalse(set(r.slot.values()) & here, name)


class Seats(Base):
    """어느 자리에 혼자 앉아도, 도중에 나가도, 다 앉아도 끝이 나고 이긴 사람 모두가 한 바퀴에 이긴다."""

    def ended(self, r, note):
        self.assertIsNotNone(r["winner"], f"{note}: {r['minutes']:.0f}분이 지나도 안 끝났다")

    def test_alone_in_every_seat(self):
        jobs = [(name, d, p) for name, d in self.all for p in form.Seats(d).people]
        with concurrent.futures.ProcessPoolExecutor(balance.WORKERS) as ex:
            for (name, _, p), r in zip(jobs, ex.map(alone, [(d, p) for _, d, p in jobs])):
                self.ended(r, f"{name} {p}번 혼자")
                self.assertIn(p, r["result"], f"{name}: {p}번이 승패를 못 받았다")

    def test_someone_leaves(self):
        for name, d in self.all:
            people = form.Seats(d).people
            if len(people) < 2:
                continue
            r = game(d, people, quits=(people[0], 20))
            self.ended(r, f"{name} 도중에 나감")

    def test_winners_win_together(self):
        for name, d in self.all:
            s = form.Seats(d)
            r = game(d, s.people, seed=3)
            self.ended(r, name)
            mates = [p for p in s.people if s.team[p] == r["winner"]]
            self.assertTrue(all(r["result"].get(p) == "Victory" for p in mates), f"{name}: {r['result']}")
            self.assertEqual(len({r["when"][p] for p in mates}), 1 if mates else 0)
            self.assertTrue(all(r["result"].get(p) != "Victory" for p in s.people if s.team[p] != r["winner"]))

    def test_seats_do_not_change_the_enemy(self):
        """인원수 보정이 없다: 사람 수가 달라도 컴퓨터 한 자리 몫의 물량은 같다."""
        for name, d in self.all:
            self.assertFalse(d.get("humans_scale"), name)
            if not form.battles(d):
                continue
            text = rules.Rules(d, land.Lobby(d)).text()
            on = copy.deepcopy(d)
            on["humans_scale"] = True
            self.assertGreater(len(rules.Rules(on, land.Lobby(on)).text()), len(text), name)


class Flow(Base):
    def world(self, d, people, minutes, hands=True):
        lobby, got = land.Lobby(d), [{} for _ in d["styles"][0]["rooms"]]
        r, w = balance.setup(d, flat(d), lobby, got, None, people, 5)
        crew = [balance.Hand(w, r, n, got, {"smart": 0}, 5) for n in people] if hands else []
        while w.time < minutes * 60:
            w.turn()
            for h in crew:
                h.act()
        return r, w

    def test_support_left_alone_is_cleared(self):
        d = self.d
        r, w = self.world(d, [1], .3)
        x0, y0, x1, y1 = w.box["field"]
        for u in list(w.pick("Men", 1)):
            u.alive = False
        w.count_cache.clear()
        w.make("Terran Medic", 1, (x0 + x1) / 2, (y0 + y1) / 2)
        for _ in range(6):
            w.turn()
        self.assertFalse([u for u in w.pick("Terran Medic", 1) if u.alive], "메딕만 남았는데 안 치워졌다")

    def test_draft_waits_until_all_dead(self):
        d = self.d
        r, w = self.world(d, [1], .5)
        if not w.pick("Men", 1, w.box["field"]):
            self.skipTest("아직 부대가 없다")
        drafter = d["crew"]["drafter"]
        for u in w.pick(drafter, 1):
            u.alive = False
        w.count_cache.clear()
        for u in w.pick("Men", 1, w.box["field"]):
            u.safe = True
        for _ in range(30):
            w.turn()
        self.assertFalse(w.pick(drafter, 1), "부대가 살아 있는데 시민이 나왔다")

    def alive(self, w, unit, n, place):
        return [u for u in w.pick(unit, n, w.box[place]) if u.alive]

    def test_redraft_at_once(self):
        """원본처럼 부대가 전멸하면 기다리지 않고 바로 시민이 나온다."""
        for d in (self.only, self.d):
            r, w = self.world(d, [1], .3)
            drafter = d["crew"]["drafter"]
            for u in w.pick("Men", 1):
                u.alive = False
            w.count_cache.clear()
            w.turn()
            w.turn()
            self.assertTrue([u for u in w.pick(drafter, 1) if u.alive], "1초가 지나도 시민이 안 나왔다")

    def test_help_comes_while_fighting(self):
        """싸우는 중에 지원병을 올리면 유닛이 나오고, 부대가 전멸하면 지원 유닛은 치워져 다시 짤 수 있다."""
        d = helped(self.d)
        self.assertEqual(form.check(d), [])
        r, w = self.world(d, [1], .3)
        hero, drafter = d["crew"]["helper"], d["crew"]["drafter"]
        for u in w.pick(drafter, 1):
            u.alive = False
        w.count_cache.clear()
        for u in w.pick("Men", 1, w.box["field"]):
            u.safe = True
        self.assertEqual(len(self.alive(w, hero, 1, "help aid")), 1)
        box = w.box["help aid 2"]
        put = lambda: [setattr(u, "x", (box[0] + box[2]) / 2) or setattr(u, "y", (box[1] + box[3]) / 2) for u in w.pick(hero, 1)]
        w.gas[1] = 15
        put()
        w.turn()
        self.assertEqual(len(self.alive(w, "Terran SCV", 1, "field")), 3)
        self.assertEqual((len(w.pick(hero, 1)), len(self.alive(w, hero, 1, "help aid 2"))), (1, 0), "지원병이 제자리로 안 돌아왔다")
        w.gas[1] = -60                                                           # 모자라면 선 채로 기다린다
        put()
        w.turn()
        self.assertEqual(len(self.alive(w, hero, 1, "help aid 2")), 1)
        w.gas[1] = 15
        w.turn()
        self.assertEqual(len(self.alive(w, "Terran SCV", 1, "field")), 6)
        for u in w.pick("Men", 1):
            u.alive = u.name in ("Terran SCV", hero)
        w.count_cache.clear()
        w.turn()
        w.turn()
        self.assertFalse(self.alive(w, "Terran SCV", 1, "field"), "일꾼만 남았는데 안 치워졌다")
        self.assertTrue(w.pick(drafter, 1), "지원 유닛 때문에 다시 못 짠다")
        self.assertEqual(len(w.pick(hero, 1)), 1, "지원병이 죽었다")

    def test_buildings_pass_to_teammates(self):
        """컴퓨터가 없는 맵: 중립 건물을 팀원이 받고, 주인이 나가면 다음 사람이 받는다."""
        d = self.only
        r, w = self.world(d, [1, 2, 5], .3, hands=False)
        core = d["break"]["core"]["unit"]
        self.assertEqual((len(w.pick(core, 1)), len(w.pick(core, 5))), (1, 1))
        w.leave(1)
        for _ in range(20):
            w.turn()
        self.assertEqual(len(w.pick(core, 2)), 1)
        self.assertFalse(w.result, "주인 한 사람이 나갔다고 판이 끝났다")
        w.leave(2)
        for _ in range(30):
            w.turn()
        self.assertEqual(w.result.get(5, ("",))[0], "Victory", "상대 팀이 모두 나가면 이겨야 한다")

    def test_computers_draft_grow_and_break(self):
        for name, d in self.all:
            if not form.battles(d):
                continue
            soft = copy.deepcopy(d)
            r, w = self.world(soft, [1], 6)
            bots = [b for b in r.s.bots]
            self.assertTrue(any(w.custom[b] >= 2 for b in bots), f"{name}: 컴퓨터가 안 큰다 {[w.custom[b] for b in bots]}")
            hurt = [u for u in w.f.units if u.building and u.own in bots and u.hp < u.maxhp]
            gone = sum(not w.standing(r, k) for k in range(1, len(r.goals) + 1))
            self.assertTrue(hurt or gone, f"{name}: 6분 동안 아무 건물도 안 다쳤다")


class Squads(unittest.TestCase):
    def test_duels_make_sense(self):
        z, m = {"Zerg Zergling": 8}, {"Zerg Mutalisk": 3}
        self.assertGreater(world.duel(m, z), .5, "저글링은 뮤탈을 못 친다")
        self.assertLess(world.duel({"Terran Vulture": 3}, {"Protoss Dragoon": 3}), .5)
        self.assertGreater(world.duel({"Protoss Zealot": 5}, {"Protoss Zealot": 3}), .5)

    def test_dominant_squad_is_refused(self):
        d = form.load(EXAMPLES[0])
        q = d["rooms"][d["styles"][0]["rooms"][0]][0]
        d["squads"][q]["units"] = {"Protoss Archon": 6}
        d["styles"] = [{**d["styles"][0], "rooms": d["styles"][0]["rooms"][:1]}]
        bad = form.Bad()
        balance.squads(d, bad, [])
        self.assertTrue(any(q in a for a, _ in bad), bad.tell())


class Land(Base):
    def test_places_turn(self):
        for name, d in self.all:
            x0, y0, w, h = d["land"]["field"]
            for p in land.places(d):
                for x, y in [p["core"], p["home"], p["scrap"], *[s for rows in p["fronts"].values() for s in rows]]:
                    self.assertTrue(x0 <= x < x0 + w and y0 <= y < y0 + h, name)

    def test_lobby_does_not_overlap(self):
        for name, d in self.all:
            lobby = land.Lobby(d)
            self.assertEqual(lobby.lost, [], name)
            boxes = lobby.boxes()
            for i, (a, b, c, e) in enumerate(boxes):
                for x, y, w, h in boxes[:i]:
                    self.assertTrue(a >= x + w or x >= a + c or b >= y + h or y >= b + e, name)


class Build(Base):
    """예시로 맵을 짓는다. 모의는 빼고 지형, 배치, 능력치, 되읽기만 본다."""

    def test_upgrades_in_saved_map(self):
        """저장한 맵의 시작·최대 단계가 설계와 같고, 2단계부터 있어야 하는 건물이 사람마다 있다."""
        for want in ({}, {"levels": 20, "why": "시험"}):
            d = copy.deepcopy(self.only)
            d["land"]["doodads"] = 0
            d["upgrade"].update(want)
            d["allow"] = {"alike": "시험"}
            with tempfile.TemporaryDirectory() as tmp:
                out = os.path.join(tmp, "a.scx")
                recipe.build(out, d, only_sketch=True)
                raw, body = recipe.read_chk(form.scmap.Cli(out))
            at, s = body["PUPx"][0], form.stats()
            for n in form.upgrades(d):
                self.assertEqual((raw[at + 25 * 61 + n], raw[at + 24 * 61 + n]), (0, want.get("levels", 255)), n)
            units = [(int.from_bytes(raw[o + 8:o + 10], "little"), raw[o + 16] + 1) for o in range(body["UNIT"][0], sum(body["UNIT"]), 36)]
            for p in form.Seats(d).people:
                for n in form.upgrades(d):
                    for b in (form.LABS[n], form.NEEDS[n]):
                        self.assertIn((s[b]["id"], p), units, f"{p}번 자리에 {b} 가 없다")

    def test_sketch_and_cut_road(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, d in self.all:
                d = copy.deepcopy(d)
                d["land"]["doodads"] = 0
                d["allow"] = {"alike": "시험"}
                out = os.path.join(tmp, "a.scx")
                recipe.build(out, d, only_sketch=True)
                self.assertTrue(os.path.getsize(out) > 20000, name)
            d["land"]["paint"].append({"shape": "ellipse", "terrain": "없음", "tile": True, "each": True, "at": d["land"]["place"]["home"], "size": [14, 14]})
            with self.assertRaises(form.Refused):
                recipe.build(out, d, only_sketch=True)


if __name__ == "__main__":
    names = [a for a in sys.argv[1:] if not a.startswith("-")]
    pick = names or ["Shape", "Text", "Seats", "Flow", "Squads", "Land"]
    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(globals()[n]) for n in pick)
    sys.exit(not unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful())
