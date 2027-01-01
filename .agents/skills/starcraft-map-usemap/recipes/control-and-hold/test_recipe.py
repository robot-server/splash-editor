"""레시피 자체 검사. 배운 맵은 쓰지 않는다: python3 test_recipe.py [시험이름]   (SPLASH_CLI, SC_INSTALL 필요)

나눠 돌릴 수 있다: python3 test_recipe.py Shape Rules Asks Triggers / python3 test_recipe.py Fighting More / python3 test_recipe.py FirstMap SecondMap / python3 test_recipe.py ThirdMap FourthMap
"""
import copy
import glob
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import flow            # noqa: E402
import ground          # noqa: E402
import quality         # noqa: E402
import recipe          # noqa: E402
import scmap           # noqa: E402
from fight import Battle, Land                      # noqa: E402
from plan import FIGHTERS, Plan, Refused, read      # noqa: E402

FORD, LAVA, SNOW, HUNT = ALL = [os.path.join(HERE, "examples", n + ".json") for n in ("ford-bridges", "lava-fort", "snow-station", "chief-hunt")]
STATS = recipe.unit_table()


def planned(path=FORD, change=None):
    raw = copy.deepcopy(read(path))
    if change:
        change(raw)
    return Plan(raw, STATS)


def timed(d, limit=200):
    """배운 맵에는 없는 시간 제한을 켠다."""
    d.setdefault("clock", {})["limit"] = limit
    d["text"]["timeout"] = "시간이 다 됐습니다"


def walled(d):
    """언덕 대신 벽에 낸 평지 길목."""
    hold = d["places"]["hold"]
    hold.pop("hill")
    hold.update(box=[8, 48, 56, 88], mine=[31, 55], foe=[32, 82], wall={"line": [[4, 66], [20, 66], [32, 72], [44, 66], [60, 66]], "width": 5}, gaps=[{"at": [19, 66], "width": 10}, {"at": [45, 66], "width": 10}])


STRANGERS = ("Zeratul (Dark Templar)", "Alexei Stukov (Ghost)", "Edmund Duke (Tank Mode)", "Zerg Scourge", "Zerg Overlord", "Zerg Drone", "Zerg Broodling", "Warbringer (Reaver)", "Kukulza (Guardian)")


def strangers(d):
    """막혀 있던 유닛을 우리와 적에 섞는다."""
    d["units"].update({"내 탱크": {"unit": "Edmund Duke (Tank Mode)", "name": "내 탱크", "hp": 200, "dig_damage": 99}, "제라툴": {"hp": 150}})
    for i, mine, foes in ((0, [{"제라툴": 1}], {"드론": 9, "브루들링": 9}), (1, [{"Alexei Stukov (Ghost)": 1, "오버로드": 1}], {"워브링어": 2, "영웅 가디언": 1}),
                          (3, [{"내 탱크": 1}], {"저글링": 40, "내 탱크": 1, "Bengalaas (Jungle Critter)": 2}), (6, [{"스커지": 4}, {"커세어": 1}], {"뮤탈": 3})):
        d["rounds"][i].update(mine=mine, foes=foes)
    used = {u for r in d["rounds"] for g in [*r["mine"], *[{u: 1} for u in recipe.units_of(r["foes"])]] for u in g}
    d["units"] = {u: v for u, v in d["units"].items() if u in used}
    d["faster"] = [u for u in d["faster"] if u in used]


def lands(plan):
    return recipe.survey_only(plan)


class Base(unittest.TestCase):
    def refused(self, change, *words, path=FORD, land=False):
        """설계를 망치면 거절되고, 까닭에 고칠 칸이 적혀 있어야 한다."""
        with self.assertRaises(Refused) as e:
            plan = planned(path, change)
            if land:
                lands(plan)
        for w in words:
            self.assertIn(w, str(e.exception))
        return str(e.exception)


class Shape(Base):
    def test_no_design(self):
        out = subprocess.run([sys.executable, os.path.join(HERE, "recipe.py")], capture_output=True, text=True)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("새 맵을 설계하는 순서", out.stderr)

    def test_unknown_and_missing(self):
        text = self.refused(lambda d: (d.pop("goal"), d.update(speed=3)), "goal: 빠졌습니다", "speed: 모르는 칸")
        self.assertGreaterEqual(text.count("\n  - "), 2)              # 하나씩이 아니라 한꺼번에 알려 준다

    def test_twice(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as f:
            f.write('{"people": 1, "people": 2}')
            f.flush()
            with self.assertRaises(Refused):
                read(f.name)

    def test_values(self):
        self.refused(lambda d: d["rounds"].clear(), "1~40개")
        self.refused(lambda d: d["rounds"][0].update(foes={"고질라": 3}), "rounds 1번째.foes", "모르는 유닛")
        self.refused(lambda d: d["rounds"][0].update(where="moon"), "rounds 1번째.where", "field, hold")
        self.refused(lambda d: d["rounds"][0].update(tip=""), "rounds 1번째.tip")
        self.refused(lambda d: timed(d, 5), "clock.limit")
        self.refused(lambda d: d["clock"].update(limit=200), "text.timeout")
        self.refused(lambda d: d["goal"].update(win="적당히"), "goal.win", "아주 어려움")
        self.refused(lambda d: d["text"].update(round="{n}"), "text.round", "{foes}")
        self.refused(lambda d: d["text"].update(start="적을(를) 잡으세요"), "을(를)")
        self.refused(lambda d: d["units"]["벌처"].update(range=9), "units.벌처.range")
        self.refused(lambda d: d["map"].update(size=[100, 100]), "map.size")
        self.refused(lambda d: d["rules"].update(shut=["핵"]), "rules.shut", "락다운", path=SNOW)
        self.refused(lambda d: d.update(bend={"length": "짧게"}), "bend.length", "amove")

    def test_what_the_game_refuses(self):
        """게임이 막거나 판이 안 끝나는 유닛은 어느 쪽에 적든 까닭과 함께 거절한다."""
        for unit, why in (("Aldaris (Templar)", "트리거로 만들 수 없습니다"), ("Zerg Larva", "트리거로 만들 수 없습니다"), ("Goliath Turret", "더미"),
                          ("Protoss Photon Cannon", "buildings"), ("Data Disc", "Men"), ("Terran Goliat", "모르는 유닛")):
            self.refused(lambda d: d["rounds"][0].update(foes={unit: 3}), "rounds 1번째.foes", why)
            self.refused(lambda d: d["rounds"][0].update(mine=[{unit: 1}]), "rounds 1번째.mine[1]", why)
            self.refused(lambda d: (d["units"].update({"그것": {"unit": unit}}), d["rounds"][0].update(foes={"그것": 3})), "그것", why)

    def test_waves_and_goals(self):
        """떼와 목표를 잘못 적으면 어느 칸인지 알려 준다."""
        bad = lambda change, *words: self.refused(change, *words, path=SNOW)
        bad(lambda d: d["rounds"][1]["foes"][0].update({"from": ["moon"]}), "rounds 2번째.foes[1].from", "north, south")
        bad(lambda d: d["rounds"][1]["foes"][0].update(after=5), "첫 떼는 바로")
        bad(lambda d: d["rounds"][3]["foes"][1].update(after=99), "차례대로만")
        bad(lambda d: d["rounds"][3]["foes"][2].update(after=500), "시간이 다 된 뒤")
        bad(lambda d: d["rounds"][4]["goal"].pop("seconds"), "goal.seconds")
        bad(lambda d: d["rounds"][5]["goal"].update(units=["토라스크"]), "goal.units")
        bad(lambda d: d["rounds"][0].update(goal={"kind": "kill", "guard": "발전기"}), "places.hangar.guard")
        bad(lambda d: d["rounds"][7].update(how="stay"), "안 다가옵니다")
        bad(lambda d: d["text"].pop("retry"), "text.retry")
        bad(lambda d: d["text"]["goals"].pop("survive"), "text.goals.survive")
        bad(lambda d: d["text"].update(round="{n} {mine} {foes} {tip}"), "{goal}")
        bad(lambda d: d["places"].update(spare=copy.deepcopy(d["places"]["dock"])), "places.spare", "쓰지 않습니다")


class Rules(Base):
    def test_matchups(self):
        self.refused(lambda d: d["rounds"][0].update(foes={"뮤탈": 6}), "rounds 1번째", "못 때립니다")
        self.refused(lambda d: d["rounds"][6].update(foes={"울트라": 2}), "rounds 7번째.foes", "질 수가 없습니다")

    def test_learned_way_is_the_default(self):
        """아무 말이 없으면 배운 맵대로다: 시간 제한 없음, 쉬는 틈 없음, 곧장 오는 적, 모든 마법이 열림, 목숨 없음."""
        for path in (FORD, LAVA):
            plan = planned(path)
            self.assertEqual((plan.clock, plan.lives, plan.scale), ({"first": 20, "gap": 0, "ready": 0}, 0, True))
            self.assertEqual({plan.limit(r) for r in plan.rounds}, {None})
            self.assertEqual({r["how"] for r in plan.rounds if set(r["waves"][0]["units"]) != {"마인"}}, {"push"})
            self.assertTrue(any("hill" in p for p in plan.places.values()))
            self.assertGreaterEqual(sum(bool(plan.blind(r)) for r in plan.rounds), 5)
            text = flow.Flow(plan).text()
            self.assertIn('Modify Unit Energy("Player 8", "Any unit", 100, 0', text)
            self.assertNotIn(", attack)", text)
            self.assertEqual(len(re.findall("Set Countdown Timer", text)), 3)     # 시작, 쉬는 틈, 준비뿐이다
        self.assertLessEqual({1, 2, 6, 7, 27, 29, 31, 19, 20}, recipe.known(planned())[0])
        self.assertNotIn(8, recipe.known(planned(LAVA))[0])                # rules.shut 으로 닫은 야마토

    def test_no_dead_end(self):
        """시간 제한이 없으니, 서로 못 때리는 땅 유닛과 적만 남는 대진은 막는다. 제한을 적으면 된다."""
        def stuck(d):
            d["rounds"][6].update(mine=[{"골리앗": 1, "저글링": 1}], foes={"커세어": 2, "벌처": 1})
        self.refused(stuck, "rounds 7번째", "게임이 멈춥니다")
        planned(FORD, lambda d: (stuck(d), timed(d)))
        self.assertIn("라인 밖으로", "\n".join(planned().notes))             # 셔틀만 남는 판

    def test_magic_is_told_not_refused(self):
        plan = planned()
        self.assertIn("난이도를 못 잰 판", "\n".join(plan.notes))
        found = {(i, h, s): (1., .5, 20., 0) for i, r in enumerate(plan.rounds) if not plan.blind(r) for h in plan.crews for s in ("good", "plain")}
        self.assertNotIn(13, {k[0] + 1 for k in found})
        self.assertIn("난이도를 잰 판", quality.report(plan, found)[0])
        for r in plan.rounds:
            r["magic"] = True
        self.assertEqual(quality.judge(plan, {})[0], [])

    def test_taste_is_only_told(self):
        """취향은 거절하지 않는다: 같은 대진, 같은 유닛만, 보스 없음, 하늘 없음, 떼 없음."""
        def same(d):
            d.update(units={"벌처": {"hp": 90}}, faster=["벌처"])
            d["rounds"] = [dict(d["rounds"][0], tip=f"{n}번째도 벌처입니다") for n in range(20)] + [dict(d["rounds"][3], mine=[{"벌처": 1}])]
        self.assertIn("같은 대진", "\n".join(planned(FORD, same).notes))

    def test_quiet_defaults_are_told(self):
        said = "\n".join(planned(HUNT).notes + planned(FORD).notes)
        for word in ("map.dress", "sounds.round", "text.kills", "how 를 안 적은"):
            self.assertIn(word, said)

    def test_goal_needs_color(self):
        for t in ("적을 다 잡으면 이깁니다. 다 죽으면 집니다.", r"\x04적을 다 잡으면 이깁니다.\r\n\x02다 죽으면 집니다.", r"\x07적을 다 잡으면\x02 이깁니다. 다 죽으면 집니다."):
            self.refused(lambda d: d["text"].update(objectives=t), "text.objectives", "\\x07", "\\x06")

    def test_same_weapon(self):
        self.refused(lambda d: d["units"].update({"아칸": {"name": "헌터 킬러"}}), "이름이 둘")
        self.refused(lambda d: d["units"].update({"배틀크루저": {"hp": 9}}), "라운드에 안 나오는")

    def test_more_people_more_foes(self):
        """사람이 늘면 적의 수만 는다. 적의 체력, 우리 몫, 목숨은 그대로다."""
        for path in ALL:
            plan = planned(path)
            self.assertTrue(plan.scale)
            for r in plan.rounds:
                many = [plan.total(r, h) for h in range(1, plan.people + 1)]
                self.assertEqual(many, sorted(many))
                self.assertGreaterEqual(many[0], 1)
                self.assertLess(many[0], many[-1])
                kinds = lambda h: {(w, u, hp) for w, row in enumerate(plan.crowd(r, h)) for u, _n, hp in row}
                self.assertTrue(all(kinds(h) <= kinds(plan.people) for h in range(1, plan.people)))
                for h in range(1, plan.people + 1):
                    self.assertEqual(plan.kits(r, h), [(i, r["mine"][i % len(r["mine"])]) for i in range(h)])
        off = planned(FORD, lambda d: d.update(rules={"scale": False}))
        for r in off.rounds:
            self.assertEqual(off.crowd(r, 1), off.crowd(r, 7))
            self.assertEqual(off.crowd(r, 1), planned().crowd(r, 7))
        self.assertIn("보정이 켜져", "\n".join(planned().notes))
        self.assertIn("보정을 껐", "\n".join(off.notes))
        self.refused(lambda d: d.setdefault("rules", {}).update(least=2), "rules.least")          # 사람이 적다고 더 주지 않는다
        self.refused(lambda d: d["rounds"][0].update(foes={"질럿": [1, 2, 3]}), "적의 수 7개")
        self.refused(lambda d: d["rounds"][0].update(foes={"질럿": [5, 4, 5, 6, 7, 8, 9]}), "줄지 않게")
        self.refused(lambda d: d["rounds"][0].update(foes={"질럿": [0, 1, 2, 3, 4, 5, 6]}), "첫 떼에는")
        plain = planned(FORD, lambda d: d["rounds"][0].update(foes={"질럿": 40}))                  # 수 하나만 적으면 사람 수에 맞춰 준다
        self.assertEqual([plain.total(plain.rounds[0], h) for h in (1, 7)], [4, 40])

    def test_no_empty_seats(self):
        """적이 한 자리, 지킬 건물이 있으면 그 주인이 한 자리. 나머지는 모두 사람이 앉는다."""
        self.assertEqual([planned(p).people for p in ALL], [7, 7, 6, 7])
        self.assertEqual([planned(p).crews for p in ALL], [[1, 4, 7], [1, 4, 7], [1, 3, 6], [1, 4, 7]])
        self.refused(lambda d: d.update(people=8), "people: 1~7")
        self.refused(lambda d: d.update(people=7), "people: 1~6", path=SNOW)
        self.refused(lambda d: d.update(people=4, rounds=[dict(r, foes={"질럿": 9}, mine=[{"벌처": 1}]) for r in d["rounds"]], units={}, faster=[]), "7명까지 되는데", "bend.people")

    def test_lives(self):
        plan = planned(HUNT)
        plan.lives = 0
        self.assertAlmostEqual(quality.whole(plan, [.5, .5]), .25)
        plan.lives, plan.retry = 1, True
        self.assertAlmostEqual(quality.whole(plan, [.5, .5]), .5)
        plan.retry = False
        self.assertAlmostEqual(quality.whole(plan, [.5, .5]), .75)

    def test_copy(self):
        plan = planned(FORD, lambda d: d.update(concept=d["concept"] + " 조금 고침"))
        bad = "\n".join(recipe.copies(plan, "new.json"))
        for word in ("같은 대진", "똑같은 글", "모양이"):
            self.assertIn(word, bad)
        for path in ALL:
            self.assertEqual(recipe.copies(planned(path), path), [])
        plan = planned(FORD, lambda d: d.update(concept=d["concept"] + " 조금 고침", bend={"similar": "저번 것과 비슷하게"}))
        self.assertEqual(recipe.copies(plan, "new.json"), [])            # 사용자가 바라면 풀린다
        self.assertIn("같은 대진", "\n".join(plan.notes))

    def test_bad_land(self):
        hold = lambda d: d["places"]["hold"]
        self.refused(lambda d: (walled(d), hold(d)["wall"].update(line=[[20, 66], [32, 66]])), "box 밖까지 안 닿아 새거나", land=True)
        self.refused(lambda d: d["map"].update(base="Lava"), "map.base", "없는 지형", land=True)
        self.refused(lambda d: d["places"]["field"].update(mine=[30, 22]), "9타일")
        self.refused(lambda d: hold(d).update(box=[8, 40, 56, 88]), "사이가", land=True)
        self.refused(lambda d: hold(d)["hill"].update(floor="Jungle"), "hill.floor", "High Dirt / Dirt", land=True)
        self.refused(lambda d: hold(d)["hill"]["ramps"].append({"at": [30, 75], "down": "left"}), "벼랑 아래에", land=True)
        self.refused(lambda d: hold(d).update(foe=[48, 56]), "9타일")
        self.refused(lambda d: hold(d).update(foe=[27, 54]), "낮은 땅이 아닙니다", land=True)
        self.refused(lambda d: d["places"]["hall"]["holes"].append([40, 53, 43, 86]), "이어지지 않습니다", path=SNOW, land=True)
        self.refused(lambda d: d["places"]["dock"].update(edge="Snow"), "places.dock", "box 밖으로", path=SNOW, land=True)     # 벽 대신 눈을 두르면 샌다
        self.refused(lambda d: d["map"].update(tileset="space", base="void"), "건물 벽이 없습니다", path=SNOW, land=True)

    def test_building_needs_ground(self):
        self.refused(lambda d: d["places"]["reactor"].update(inner="Outpost"), "places.reactor.guard", "High Grass", path=SNOW, land=True)
        self.refused(lambda d: d["buildings"]["발전기"].update(unit="Protoss Photon Cannon"), "buildings.발전기.unit", path=SNOW)
        self.refused(lambda d: d["buildings"]["발전기"].update(unit="Terran Marine"), "건물이 아닙니다", path=SNOW)

    def test_rect_is_fine(self):
        """네모난 방과 곧은 벽은 거절하지 않는다."""
        plan = planned(SNOW)
        self.assertEqual(set(lands(plan)), set(plan.places))

    def test_hill(self):
        """우리는 위, 적은 아래. 오르는 길은 램프뿐이고 아래에서 쏘면 절반쯤 빗나간다."""
        for path in (FORD, LAVA):
            plan = planned(path)
            land = lands(plan)["hold"]
            high = land.level[land.cell(land.mine)]
            self.assertTrue(all(land.level[land.cell(g)] < high for g in land.gates.values()))
            self.assertEqual(len(plan.stairs["hold"]), 4)
        up = planned().spec("마린")
        hits = []
        for a, b in ((land.gates["west"], land.mine), (land.mine, land.gates["west"])):
            battle = Battle(land, [(0, up, 1)], [(0, [(up, 1, 1., ["west"])])], 100, "good", 3)
            u, foe = battle.mine[0], battle.foes[0]
            (u.x, u.y), (foe.x, foe.y), n = a, b, 0
            for _ in range(400):
                foe.hp, foe.gone = 99, False
                battle.fire(u, foe, u.s["ground"])
                n += foe.hp < 99
            hits.append(n / 400)
        self.assertAlmostEqual(hits[0], .53, delta=.08)
        self.assertEqual(hits[1], 1)


class Asks(Base):
    """사용자가 할 법한 말. 코드를 안 고치고 설계만 바꿔 끝까지 가는지 본다."""

    def go(self, path, change, land=False, crew=None):
        plan = planned(path, change)
        if land:
            lands(plan)
        for seats in (crew or ({1}, set(range(1, plan.people + 1)))):
            m = Machine(plan, seats).run()
            self.assertEqual(m.result, dict.fromkeys(seats, "Victory"))
            self.assertEqual([row[0] for row in m.log], list(range(1, len(plan.rounds) + 1)))
        return plan

    def test_no_boss(self):
        self.go(FORD, lambda d: (d["rounds"][-1].update(foes={"저글링": 40}), d["units"].pop("영웅 아칸")))

    def test_two_sides(self):
        self.go(FORD, lambda d: (d["places"]["field"].update(foe={**d["places"]["field"]["foe"], "west": [30, 30]}), d["rounds"][0].update(foes=[{"units": {"질럿": 10}, "from": ["east", "west"]}])), land=True)

    def test_three_waves(self):
        self.go(FORD, lambda d: d["rounds"][3].update(foes=[{"units": {"저글링": 15}}, {"units": {"저글링": 15}, "after": 10}, {"units": {"히드라": 6}, "after": {"left": 3}}]))

    def only(self, d, *which):
        d["rounds"] = [d["rounds"][i] for i in which]
        used = {u for r in d["rounds"] for g in [*r["mine"], *[{u: 1} for u in recipe.units_of(r["foes"])]] for u in g}
        d["units"] = {u: v for u, v in d["units"].items() if u in used}
        d["faster"] = [u for u in d["faster"] if u in used]
        d["places"] = {n: p for n, p in d["places"].items() if n in {r["where"] for r in d["rounds"]}}

    def test_flat_choke_and_clock(self):
        self.go(FORD, lambda d: (walled(d), timed(d)), land=True)

    def test_time_to_breathe(self):
        self.go(FORD, lambda d: d.update(clock={"first": 30, "gap": 10, "ready": 5}))

    def test_no_magic(self):
        self.go(FORD, lambda d: self.only(d, 0, 1, 2, 3, 4, 5, 6, 8, 9))

    def test_casters_and_carriers(self):
        """마법 쓰는 적, 캐리어, 러커, 리버도 적으로 나온다."""
        plan = self.go(FORD, lambda d: d["rounds"][4].update(mine=[{"골리앗": 2}], foes={"캐리어": 1, "하이 템플러": 2, "러커": 1, "리버": 1, "다크 아칸": 1}))
        text = flow.Flow(plan).text()
        for unit, n in (("Protoss Carrier", 4), ("Protoss Reaver", 5)):
            self.assertIn(f'Modify Unit Hanger Count("Player 8", "{unit}", {n}, 0', text)

    def test_any_unit_by_name(self):
        """표에 없는 유닛도 한글 이름, 영어 이름, 설계에서 지은 이름으로 쓴다. 영웅은 본디 유닛의 마법과 장치를 물려받는다."""
        plan = self.go(FORD, strangers)
        text = flow.Flow(plan).text()
        for unit in STRANGERS:
            self.assertRegex(text, rf'Create Unit( with Properties)?\("[^"]+", "{re.escape(unit)}", ')
        self.assertIn('Modify Unit Hanger Count("Player 8", "Warbringer (Reaver)", 5, 0', text)
        self.assertTrue({1, 5} <= recipe.known(plan)[0])                    # 스투코프의 락다운, 듀크의 시즈
        self.assertEqual((plan.specs["내 탱크"]["dig"]["ground"][0], plan.specs["드론"]["ground"][0] > 0, plan.specs["제라툴"]["speed"] > 4), (99, True, True))
        said = "\n".join(plan.notes)
        for word in ("워브링어", "오버로드", "스커지", "저절로 죽습니다"):
            self.assertIn(word, said)
        self.refused(lambda d: (d["units"].update({"해병": {"unit": "Terran Marine"}}), d["rounds"][0].update(mine=[{"해병": 1}])), "같은 유닛", "마린")
        self.refused(lambda d: d["rounds"][0].update(mine=[{"오버로드": 1}]), "못 때립니다")          # 싸울 수 없는 몫은 여전히 막는다
        self.refused(lambda d: d["rounds"][0].update(foes={"시민": 9}), "질 수가 없습니다")
        self.refused(lambda d: d["rounds"][0].update(mine=[{"마인": 3}]), "첫째 몫이 마인뿐")
        raw = recipe.swap(copy.deepcopy(read(FORD)), ["벌처=제라툴"])
        self.assertEqual((raw["rounds"][0]["mine"], "제라툴" in Plan(raw, STATS).specs), ([{"제라툴": 1}], True))

    def test_mines_beside_others(self):
        text = flow.Flow(planned(FORD, lambda d: d["rounds"][0].update(mine=[{"벌처": 1, "마인": 2}]))).text()
        self.assertNotIn('Command("Current Player", "Vulture Spider Mine"', text)      # 마인만 남은 사람은 산 것이 아니다

    def test_defense_only_and_short(self):
        self.assertEqual(set(self.go(FORD, lambda d: self.only(d, 3, 4, 5, 9)).places), {"hold"})

    def test_take_turns(self):
        self.go(FORD, lambda d: self.only(d, 0, 3, 1, 4, 2, 5, 6, 9))

    def test_guard_a_building(self):
        def change(d):
            d["places"]["hold"]["guard"] = [35, 54]
            d["buildings"] = {"보급고": {"unit": "Terran Supply Depot", "hp": 600}}
            d["rounds"][3]["goal"] = {"kind": "kill", "guard": "보급고"}
            d["text"]["forces"].insert(1, "보급고")
            d["text"].update(lost="보급고가 부서졌습니다", goals={"guard": "{guard}를 지키세요"}, round="{goal}" + d["text"]["round"], final="{goal}" + d["text"]["final"])
        self.go(FORD, change)

    def test_survive_a_minute(self):
        def change(d):
            d["rounds"][-1]["goal"] = {"kind": "survive", "seconds": 90}
            d["text"].update(goals={"survive": "{seconds}초 버티기"}, round="{goal}" + d["text"]["round"], final="{goal}" + d["text"]["final"])
        self.go(FORD, change)

    def test_three_lives(self):
        self.go(FORD, lambda d: (d.update(rules={"lives": 3}), d["text"].update(retry="남은 목숨 {left}")))

    def test_square_space_base(self):
        def change(d):
            d["map"].update(tileset="space", base="void", draw="rect")
            walled(d)
            for p in d["places"].values():
                p.update(edge="void", floor="Platform", patch="Dark Platform", shape="box")
                p.pop("inner", None)
        self.go(FORD, change, land=True)

    def test_hidden_foes_and_locks(self):
        plan = self.go(FORD, lambda d: d["rounds"][0].update(foes={"다크 템플러": 6}))
        text = flow.Flow(plan).text()
        self.assertIn('"+Vi7"', text)                                 # 적의 시야를 받아야 숨은 적이 보인다
        self.assertIn('Command("Current Player", "Terran Vulture", At least, 1)', text)      # 마인만 남은 사람은 산 것이 아니다
        self.assertIn('Command("Current Player", "Terran Wraith", At least, 1)', text)       # 빼앗은 유닛만 남은 사람은 산 것이다
        self.assertNotIn('Order("Player 8", "Vulture Spider Mine"', text)
        plan = planned(FORD, lambda d: d.update(rules={"shut": ["마인 심기"]}))
        self.assertIn('Command("Current Player", "Men", At least, 1)', flow.Flow(plan).text())

    def test_same_foes_for_everyone(self):
        self.go(FORD, lambda d: d.update(rules={"scale": False}))

    def test_just_the_four_of_us(self):
        def four(d):
            d.update(people=4, bend={"people": "우리 넷이서만 할 거야"})
            for r in d["rounds"]:
                for g in r["foes"] if isinstance(r["foes"], list) else [{"units": r["foes"]}]:
                    g["units"].update({u: n[3] if isinstance(n, list) else n for u, n in g["units"].items()})
        self.assertEqual(self.go(FORD, four).people, 4)

    def test_very_hard_and_easy(self):
        for name in ("아주 어려움", "아주 쉬움"):
            planned(FORD, lambda d: d["goal"].update(win=name))


class Fighting(Base):
    def setUp(self):
        tiles = {(x, y) for x in range(8, 56) for y in range(8, 36)}
        self.land = Land(tiles, [8, 8, 56, 36], [14, 22], {"foe": [49, 22]}, [20, 22])

    def score(self, mine, foes, style, games=6):
        plan = planned()
        s = lambda u: plan.specs.get(u) or plan.spec(u)
        return sum(Battle(self.land, [(0, s(u), n) for u, n in mine.items()], [(0, [(s(u), n, 1., ["foe"]) for u, n in foes.items()])], 200, style, g).run()[0] for g in range(games)) / games

    def test_control_matters(self):
        self.assertGreater(self.score({"벌처": 2}, {"질럿": 6}, "good"), .5)
        self.assertLess(self.score({"벌처": 2}, {"질럿": 6}, "plain"), 0)

    def test_more_foes_is_harder(self):
        got = [self.score({"드라군": 2}, {"파이어뱃": n}, "good") for n in (2, 8, 24)]
        self.assertGreater(got[0], got[1])
        self.assertGreater(got[1], got[2])

    def test_same_every_time(self):
        self.assertEqual(self.score({"마린": 3}, {"저글링": 6}, "good", 3), self.score({"마린": 3}, {"저글링": 6}, "good", 3))

    def test_order_does_not_matter(self):
        """먼저 다른 판을 재고 와도 같은 판은 같은 결과가 나온다."""
        def one(warm):
            self.setUp()
            if warm:
                self.score({"히드라": 3}, {"울트라": 2}, "good", 2)
            return self.score({"벌처": 2}, {"질럿": 6}, "good", 3)
        self.assertEqual(one(False), one(True))

    def test_goals(self):
        """목표마다 끝나는 때가 다르다."""
        s = planned().spec
        def end(mine, waves, limit=60, **more):
            waves = [(when, [(s(u), n, 1., ["foe"]) for u, n in row.items()]) for when, row in waves]
            score, frames, why = Battle(self.land, [(0, s(u), n) for u, n in mine.items()], waves, limit, "good", 1, **more).run()
            return why, frames
        self.assertEqual(end({"탱크": 6}, [(0, {"저글링": 1}), (30, {"저글링": 1})])[0], "승리")
        self.assertGreater(end({"탱크": 6}, [(0, {"저글링": 1}), (30, {"저글링": 1})])[1], 30 * 16)          # 뒤 떼까지 잡아야 끝난다
        self.assertEqual(end({"벌처": 1}, [(0, {"울트라": 3})], goal={"kind": "survive", "seconds": 20}, limit=20), ("승리", 320))
        self.assertEqual(end({"벌처": 1}, [(0, {"울트라": 3})], limit=20), ("시간", 320))
        self.assertEqual(end({"탱크": 6}, [(0, {"저글링": 1, "마린": 9})], goal={"kind": "target", "units": ["저글링"]})[0], "승리")
        self.assertEqual(end({"메딕": 1}, [(0, {"울트라": 4})], guard={"hp": 100, "shields": 0, "armor": 0}, goal={"kind": "kill"})[0] in ("건물", "전멸"), True)
        self.assertEqual(end({"스카웃": 1}, [(0, {"질럿": 4})], guard={"hp": 100, "shields": 0, "armor": 0})[0], "건물")
        self.assertEqual(end({"메딕": 1}, [(0, {"저글링": 3})], how="stay", limit=20)[0], "시간")           # stay 는 안 다가온다

    def test_off_target(self):
        """고른 난이도와 어긋나면 양쪽 다 거절한다."""
        for change, word in ((.3, "고른 것보다 쉽습니다"), (3., "컨트롤을 잘해도")):
            plan = planned(HUNT)
            for r in plan.rounds:
                for g in r["waves"]:
                    g["units"] = {u: [max(1, round(v * change)) for v in n] if isinstance(n, list) else n for u, n in g["units"].items()}
                    g["hp"] = {u: 100 * min(1, change) for u in g["units"]}
            self.assertIn(word, "\n".join(quality.judge(plan, quality.measure(plan, lands(plan), games=6))[0]))


class Machine:
    """트리거 글을 그대로 읽어 돌린다. 싸움은 하지 않고 시키는 대로 한쪽을 없앤다.

    게임처럼 P9~P12, 빈자리, 나간 사람, 진 사람 자리에 하는 일은 무시하고, 그 자리의 유닛은 0 으로 센다. 무시한 Set Deaths 는 lost 에 모은다.
    leave 는 {라운드 또는 (라운드, 단계): [나갈 사람]}. 라운드만 적으면 싸우다 나간다. ending(판, 몇 번째 도전) 은 win, lose, draw, late, lost."""

    def __init__(self, plan, seats, ending=lambda n, k: "win", leave=None):
        self.plan, self.seats, self.ending, self.leave = plan, set(seats), ending, leave or {}
        self.deaths, self.units, self.count, self.result, self.done = {}, {}, 0, {}, set()
        self.said, self.waited, self.log, self.lost, self.came, self.tries = {}, 0, [], [], {}, {}
        self.houses = {"Map Revealer"} | {b["unit"] for b in plan.raw.get("buildings", {}).values()}
        self.rows = []
        for block in flow.Flow(plan).text().split(scmap.TRIGGER_SEP):
            if "Wait(0)" in block:
                continue
            who = [int(n) for n in re.findall(r"Player (\d)", block[:block.index("{")])]
            head, body = block.split("Actions:")
            calls = lambda part: [(n, [a.strip('"') for a in re.findall(r'\s*("[^"]*"|[^,]+)', args)]) for n, args in re.findall(r"^\t([A-Z][^(\n]*)\((.*)\);$", part, re.M)]
            self.rows.append((who, calls(head), calls(body)))
        self.mine = {p: [(n, when, do) for n, (who, when, do) in enumerate(self.rows) if p in who] for p in range(1, 9)}

    def active(self, p):
        return p == 8 or p == 7 and self.plan.guarded or p in self.seats and p not in self.result

    def quit(self, players):
        for p in players:                                              # 나간 사람의 유닛은 중립(P12)이 된다
            self.seats.discard(p)
            for u, n in self.units.pop(p, {}).items():
                self.units.setdefault(12, {})[u] = self.units.get(12, {}).get(u, 0) + n

    def who(self, word, me):
        return me if word == "Current Player" else int(word[-2:])

    def test(self, me, name, a):
        fit = {"At least": lambda v, n: v >= n, "At most": lambda v, n: v <= n, "Exactly": lambda v, n: v == n}
        if name == "Always":
            return True
        if name == "Deaths":
            return fit[a[2]](self.deaths.get((self.who(a[0], me), a[1]), 0), int(a[3]))
        if name == "Command":
            who = self.who(a[0], me)
            have = [n for u, n in self.units.get(who, {}).items() if u == a[1] or a[1] == "Men" and u not in self.houses]
            return fit[a[2]](sum(have) if self.active(who) else 0, int(a[3]))
        if name == "Countdown Timer":
            return fit[a[0]](self.count, int(a[1]))
        if name == "Bring":
            return False                                               # 라인 밖으로는 안 나간다고 친다
        raise AssertionError(name)

    def act(self, me, name, a):
        if name == "Set Deaths":
            key, n = (self.who(a[0], me), a[1]), int(a[3])
            if not self.active(key[0]):
                self.lost.append((me, *key))
                return
            self.deaths[key] = n if a[2] == "Set To" else max(0, self.deaths.get(key, 0) + (n if a[2] == "Add" else -n))
        elif name.startswith("Create Unit"):
            if not self.active(self.who(a[0], me)):
                return
            mine = self.units.setdefault(self.who(a[0], me), {})
            mine[a[1]] = mine.get(a[1], 0) + int(a[2])
            if self.who(a[0], me) == 8 and a[1] not in self.houses:
                self.came[a[1], a[3]] = self.came.get((a[1], a[3]), 0) + int(a[2])
        elif name == "Remove Unit":
            who = self.who(a[0], me)
            if self.active(who):
                self.units[who] = {u: n for u, n in self.units.get(who, {}).items() if u != a[1] and (a[1] != "Men" or u in self.houses) and (a[1] != "Buildings" or u not in self.houses - {"Map Revealer"})}
        elif name == "Set Countdown Timer":
            self.count = int(a[1])
        elif name in ("Victory", "Defeat"):
            self.result[me] = name
        elif name == "Display Text Message":
            self.said.setdefault(me, []).append(a[1])

    def cycle(self):
        for me in [*sorted(self.seats), *[7] * self.plan.guarded, 8]:
            for n, when, do in self.mine[me]:
                if me not in self.result and (n, me) not in self.done and all(self.test(me, *c) for c in when):
                    for a in do:
                        self.act(me, *a)
                    if ("Preserve Trigger", [""]) not in do and not any(d[0] == "Preserve Trigger" for d in do):
                        self.done.add((n, me))

    def run(self, most=60000):
        var = lambda name: self.deaths.get((8, flow.VARS[name]), 0)
        before = 0
        for t in range(most):
            self.cycle()
            self.count = max(0, self.count - (.125 if before == flow.FIGHT else 2))      # 시계의 1 은 여덟 바퀴. 싸우지 않을 때는 빨리 돌린다
            n, phase = var("round"), var("phase")
            self.quit(self.leave.pop((n, phase), []))
            if phase == flow.FIGHT:
                if before != flow.FIGHT:
                    self.waited, self.tries[n] = 0, self.tries.get(n, 0) + 1
                    self.log.append((n, len(self.seats), {p: dict(self.units.get(p, {})) for p in self.seats}, self.came))
                self.waited += 1
                if self.waited == 5 and n in self.leave:                 # 싸우다 나간 사람의 유닛은 중립이 된다
                    self.quit(self.leave.pop(n))
                if self.waited % 10 == 0:
                    self.fight(n, self.ending(n, self.tries[n]))
            elif before == flow.FIGHT:
                self.came = {}
            before = phase
            if self.seats and all(p in self.result for p in self.seats):
                return self
        return self

    def fight(self, n, end):
        goal, lit = self.plan.rounds[n - 1]["goal"], self.units.get(7 if self.plan.guarded else 8, {}).get("Map Revealer", 0)
        if end in ("win", "draw") and goal["kind"] == "target":
            boss = {self.plan.specs[u]["unit"] for u in goal["units"]}
            self.units[8] = {u: n for u, n in self.units[8].items() if u not in boss} if boss & set(self.units[8]) else {}      # 대장이 아직 안 왔으면 졸개를 잡는다
        elif end in ("win", "draw") and goal["kind"] == "kill":          # 버티는 판에서는 적을 그대로 두어 시계로 끝나는지 본다
            self.units[8] = {}
        if not self.plan.guarded:
            self.units[8]["Map Revealer"] = lit                        # 시야 유닛은 적이 아니다
        if end in ("lose", "draw"):
            for p in self.seats:
                self.units[p] = {}
        if end == "lost":
            self.units[7] = {}


class Triggers(Base):
    def check_log(self, plan, m):
        for n, heads, mine, came in m.log:
            r = plan.rounds[n - 1]
            want = {}
            for g, row in zip(r["waves"], plan.crowd(r, heads)):
                for u, c, _hp in row:
                    for gate, k in flow.share_out(c, g["from"]):
                        key = plan.specs[u]["unit"], f"{r['where']} foe {gate}"
                        want[key] = want.get(key, 0) + k
            if r["goal"]["kind"] == "target":                            # 대장이 먼저 죽으면 뒤 떼는 안 나온다
                self.assertLessEqual(came.items() - want.items(), {k: v for k, v in came.items() if v < want.get(k, 0)}.items(), n)
            else:
                self.assertEqual(came, want, f"{n}번째 판 {heads}명")
            seats, given = sorted(mine), {}
            for who, kit in plan.kits(r, heads):
                for u, c in kit.items():
                    row = given.setdefault(seats[who], {})
                    row[plan.specs[u]["unit"]] = row.get(plan.specs[u]["unit"], 0) + c
            if plan.prize and n > 1:                                     # 앞 판에서 산 사람은 더 받는다
                for row in given.values():
                    for u, c in plan.prize.items():
                        row[plan.specs[u]["unit"]] = row.get(plan.specs[u]["unit"], 0) + c
            self.assertEqual(mine, given, f"{n}번째 판 {heads}명")

    def test_every_crew_wins(self):
        for path in ALL:
            plan = planned(path)
            for seats in (*({p} for p in range(1, plan.people + 1)), {1, 3}, {2, 3}, set(range(2, plan.people + 1)), set(range(1, plan.people + 1))):
                m = Machine(plan, seats).run()
                self.assertEqual(m.result, dict.fromkeys(seats, "Victory"), (path, seats))
                self.assertEqual([row[0] for row in m.log], list(range(1, len(plan.rounds) + 1)))
                self.check_log(plan, m)
                self.assertEqual(m.lost, [], (path, seats))
                self.assertFalse(set(m.units.get(7, {})) - {"Map Revealer"} if plan.guarded else set(m.units[8]) - {"Map Revealer"})       # 지킨 건물은 판마다 치운다

    def test_lives_and_failing(self):
        """지면 그 판을 다시 하거나(SNOW) 다음 판으로 가고(HUNT), 목숨을 다 쓰고 지면 까닭에 맞는 글이 나온다."""
        plan = planned(SNOW)
        m = Machine(plan, {1, 3}, ending=lambda n, k: "lose" if n in (2, 7) and k == 1 else "late" if n == 3 and k == 1 else "win").run()
        self.assertEqual((m.result, [row[0] for row in m.log]), ({1: "Victory", 3: "Victory"}, [1, 2, 2, 3, 3, 4, 5, 6, 7, 7, 8, 9, 10, 11, 12]))
        self.assertEqual(sum("남은 목숨" in x for x in m.said[1]), 3)
        for end, key in (("lose", "defeat"), ("late", "timeout"), ("lost", "lost"), ("draw", "defeat")):
            m = Machine(plan, {2}, ending=lambda n, k: end if n == 4 else "win").run()
            self.assertEqual((m.result, [row[0] for row in m.log], m.said[2][-1]), ({2: "Defeat"}, [1, 2, 3, 4, 4, 4, 4], plan.text[key]), end)
        plan = planned(HUNT)
        m = Machine(plan, {1, 2}, ending=lambda n, k: "lose" if n in (3, 8) else "win").run()
        self.assertEqual((m.result, [row[0] for row in m.log]), ({1: "Victory", 2: "Victory"}, list(range(1, 9))))
        m = Machine(plan, {3}, ending=lambda n, k: "lose" if n in (1, 2, 3) else "win").run()
        self.assertEqual((m.result, len(m.log)), ({3: "Defeat"}, 3))

    def test_only_the_fighting_place_is_lit(self):
        for path in ALL:
            plan, seen = planned(path), []
            m = Machine(plan, {1})
            spots, old = ground.places(plan), m.fight
            m.fight = lambda n, end: (seen.append((n, m.units[7 if plan.guarded else 8]["Map Revealer"])), old(n, end))
            m.run()
            self.assertEqual({(n, len(spots[plan.rounds[n - 1]["where"]].eyes())) for n, _k in seen}, set(seen))

    def test_leaver(self):
        plan = planned()
        m = Machine(plan, {1, 2, 3, 5}, leave={3: [1], 8: [3, 5]}).run()
        self.assertEqual(m.result, {2: "Victory"})
        self.assertEqual([row[1] for row in m.log[:9]], [4, 4, 4, 3, 3, 3, 3, 3, 1])
        self.check_log(plan, m)
        self.assertEqual(m.lost, [])

    def test_later_waves_follow_the_room(self):
        """싸우다 나가면 그 뒤에 나오는 떼는 남은 사람 수에 맞춰 준다. 죽어서 기다리는 사람은 센다."""
        plan = planned(SNOW)
        n = next(i for i, r in enumerate(plan.rounds, 1) if len(r["waves"]) == 3 and r["waves"][1]["after"] == 14 and r["goal"]["kind"] == "kill")
        r = plan.rounds[n - 1]
        for gone, heads in (([], 4), ([2, 3], 2)):
            m = Machine(plan, {1, 2, 3, 4}, leave={n: gone}, ending=lambda k, t: "wait" if k == n and m.waited < 400 else "win")
            m.run()
            self.assertEqual(m.log[n - 1][0], n)
            first, later = m.log[n - 1][3], [(plan.specs[u]["unit"], c) for row in plan.crowd(r, heads)[1:] for u, c, _hp in row]
            total = lambda unit: sum(v for (u, _at), v in first.items() if u == unit)
            for unit in {u for u, _c in later}:
                want = sum(c for u, c in later if u == unit) + sum(c for u, c, _hp in plan.crowd(r, 4)[0] if plan.specs[u]["unit"] == unit)
                self.assertEqual(total(unit), want)

    def test_leaving_at_any_time(self):
        """어느 단계에서 나가도, 남은 사람은 끝까지 가고 다음 라운드부터 남은 사람 수에 맞는 적이 나온다."""
        for path in (LAVA, SNOW):
            plan = planned(path)
            for phase in range(flow.COUNT, flow.CLEAR + 1):
                for gone in ([1], [1, 3], [4]):
                    m = Machine(plan, {1, 3, 4, 2}, leave={(4, phase): gone}).run()
                    self.assertEqual(m.result, {p: "Victory" for p in {1, 2, 3, 4} - set(gone)}, (path, phase, gone))
                    self.assertEqual([row[0] for row in m.log], list(range(1, len(plan.rounds) + 1)))
                    m.log = [row for row in m.log if row[0] != 4]
                    self.check_log(plan, m)
                    self.assertEqual(m.lost, [])

    def test_machine_ignores_dead_slots(self):
        """시험 도구가 정말 게임처럼 무시하는지. 이것이 틀리면 위 시험이 모두 헛것이다."""
        m = Machine(planned(), {2})
        for p in (1, 3, 9, 12, 2, 8):
            m.act(8, "Set Deaths", [f"Player {p}", "Data Disc", "Set To", "1"])
            m.act(8, "Create Unit", [f"Player {p}", "Terran Marine", "1", "field mine"])
        self.assertEqual((m.deaths, set(m.units)), ({(2, "Data Disc"): 1, (8, "Data Disc"): 1}, {2, 8}))
        self.assertEqual([k[1] for k in m.lost], [1, 3, 9, 12])
        m.quit([2])
        self.assertFalse(m.test(8, "Command", ["Player 2", "Men", "At least", "1"]))
        self.assertEqual(m.units[12], {"Terran Marine": 1})

    def test_losing(self):
        plan = planned(FORD, timed)
        for end, key in (("lose", "defeat"), ("draw", "defeat"), ("late", "timeout")):
            m = Machine(plan, {1, 2}, ending=lambda n, k: end if n == 4 else "win").run()
            self.assertEqual(m.result, {1: "Defeat", 2: "Defeat"}, end)
            self.assertEqual(m.said[1][-1], plan.text[key])
            self.assertEqual(m.log[-1][0], 4)

    def test_no_time_limit(self):
        """아무리 오래 끌어도 살아 있으면 안 진다. 그 뒤에 잡으면 이긴다."""
        m = Machine(planned(), {1}, ending=lambda n, k: "late" if m.waited < 30000 and n == 4 else "win")
        m.run(most=90000)
        self.assertEqual(m.result, {1: "Victory"})

    def test_says_the_right_numbers(self):
        plan = planned()
        m = Machine(plan, {2, 3, 6}).run()
        for i in range(len(plan.rounds)):
            self.assertIn(plan.line(i, 3), m.said[2])


class MapTest(Base):
    """예시 하나를 정말 만들어 공통 검사까지 돌린다."""
    path = None

    @classmethod
    def setUpClass(cls):
        if cls.path is None:
            raise unittest.SkipTest("")
        cls.dir = tempfile.TemporaryDirectory()
        cls.map = os.path.join(cls.dir.name, "out.scx")
        cls.plan = planned(cls.path)
        cls.found = recipe.build(cls.plan, cls.map, cls.path, tell=lambda *_a: None)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def test_common_checks(self):
        for script in ("check_map.py", "check_buttons.py"):
            out = subprocess.run([sys.executable, os.path.join(HERE, "..", "..", "scripts", script), self.map], capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_quality(self):
        """설계가 고른 난이도와 시간에 맞고, 어택땅으로는 안 된다."""
        chance, minutes = quality.tally(self.plan, self.found)
        low, high = self.plan.win
        want = self.plan.raw["goal"]["minutes"]
        for h in self.plan.crews:
            self.assertTrue(low <= chance[h, "good"] <= high, chance)
            self.assertLessEqual(chance[h, "plain"], quality.PLAIN)
            self.assertTrue(want[0] <= minutes[h] <= want[1], minutes)
        self.assertLessEqual(chance[1, "good"], max(chance[h, "good"] for h in self.plan.crews[1:]) + quality.SLACK)

    def test_presets(self):
        """트리거의 프리셋 번호 M(1부터)마다 저장된 맵의 M-1 자리(0부터)에 뜻한 체력·방패·마나가 들어 있어야 한다."""
        with tempfile.TemporaryDirectory() as t:
            scmap.Cli(self.map).run("chk", self.map, os.path.join(t, "a.chk"))
            with open(os.path.join(t, "a.chk"), "rb") as f:
                rows = {n: bytes(b) for n, b in recipe.sections(f.read())}["UPRP"]
        plan, wanted, found = self.plan, set(), set()
        real = lambda u: plan.specs[u]["unit"]
        for r in plan.rounds:
            for heads in range(1, plan.people + 1):
                wanted |= {("Player 8", real(u), k, (hp, hp, None)) for g, row in zip(r["waves"], plan.crowd(r, heads)) for u, n, hp in row if hp < 100 for _gate, k in flow.share_out(n, g["from"])}
            wanted |= {("Current Player", real(u), n, (100, 100, 100)) for kit in r["mine"] for u, n in kit.items() if flow.energized(plan, u)}
        for who, unit, n, m in re.findall(r'Create Unit with Properties\("([^"]+)", "([^"]+)", (\d+), "[^"]+", (\d+)\)', scmap.Cli(self.map).trigger_text()):
            row = rows[(int(m) - 1) * 20:int(m) * 20]
            valid = int.from_bytes(row[2:4], "little")           # 2 체력, 4 방패, 8 마나
            found.add((who, unit, int(n), tuple(row[at] if valid & bit else None for at, bit in ((5, 2), (6, 4), (7, 8)))))
        self.assertEqual(found, wanted)

    def test_sight(self):
        """안 가 본 곳은 검게 시작하고, 싸우는 자리만 귀퉁이까지 보인다. 시야는 P7 의 리빌러에게서 받는다."""
        with tempfile.TemporaryDirectory() as t:
            scmap.Cli(self.map).run("chk", self.map, os.path.join(t, "a.chk"))
            with open(os.path.join(t, "a.chk"), "rb") as f:
                table = {n: bytes(b) for n, b in recipe.sections(f.read())}
        self.assertEqual(set(table["MASK"]), {0b00111111 if self.plan.guarded else 0b01111111})      # 사람에게는 검고 컴퓨터에게만 걷혀 있다
        units = {struct.unpack_from("<H", table["UNIT"], at + 8)[0] for at in range(0, len(table["UNIT"]), 36)}
        self.assertEqual(units, {214})                       # 미리 놓인 시야 유닛은 없다
        text = scmap.Cli(self.map).trigger_text()
        sight = STATS["101"]["sight"] - .5
        for name, p in ground.places(self.plan).items():
            l, t, r, b = p.box
            dark = [(x, y) for x in range(l, r) for y in range(t, b) if all(math.dist((x + .5, y + .5), e) > sight for e in p.eyes())]
            self.assertEqual(dark, [], name)
            self.assertEqual({int(i) for i in re.findall(rf'"Map Revealer", 1, "{name} eye (\d+)"', text)}, set(range(1, len(p.eyes()) + 1)))
        eye = '"+Vi6"' if self.plan.guarded else '"+Vi7"'
        for i in range(1, self.plan.people + 1):             # 켜는 쪽이 시야를 받는다
            self.assertTrue(any(f'"Player {i}"' in b.split("{")[0] and eye in b for b in text.split("Trigger(")), i)
        self.assertEqual({u[1] for u in re.findall(r'Create Unit\("(Player \d)", "(Map Revealer)"', text)}, {"Map Revealer"})
        self.assertEqual({u[0] for u in re.findall(r'Create Unit\("(Player \d)", "(Map Revealer)"', text)}, {"Player 7" if self.plan.guarded else "Player 8"})
        with tempfile.TemporaryDirectory() as t:             # 빈자리가 없다
            scmap.Cli(self.map).run("chk", self.map, os.path.join(t, "a.chk"))
            with open(os.path.join(t, "a.chk"), "rb") as f:
                slots = {n: bytes(b) for n, b in recipe.sections(f.read())}["OWNR"]
        self.assertEqual(list(slots[:8]), [6] * self.plan.people + [5] * (8 - self.plan.people))

    def test_no_eud(self):
        out = scmap.Cli(self.map).run("eud", "list", self.map)
        self.assertNotIn("Memory(", scmap.Cli(self.map).trigger_text(), out)

    def test_nothing_left(self):
        self.assertEqual(os.listdir(self.dir.name), ["out.scx"])


class FirstMap(MapTest):
    path = FORD


class SecondMap(MapTest):
    path = LAVA


class ThirdMap(MapTest):
    path = SNOW


class FourthMap(MapTest):
    path = HUNT


class More(Base):
    def test_words_are_not_in_code(self):
        """글에 모두 표시를 붙이면 표시 없는 한글이 맵에 하나도 없어야 한다."""
        def mark(d):
            for k, v in d["text"].items():
                d["text"][k] = "ZQ" + v if isinstance(v, str) and k != "kills" else v
            d["text"].update(kills="ZQ", briefing=["ZQ1", "ZQ2"], forces=["ZQ1", "ZQ2", "ZQ3"])
            d["text"]["goals"] = {k: "ZQ{seconds}{target}{guard}" for k in d["text"]["goals"]}
            for r in d["rounds"]:
                r["tip"] = "ZQtip"
                if "guard" in r.get("goal", {}):
                    r["goal"]["guard"] = "ZQ발전기"
            for n, p in enumerate(d["places"].values()):
                p["name"] = f"ZQ{n}"
            d["buildings"] = {"ZQ발전기": d["buildings"]["발전기"]}
            d["units"] = {u: {**d["units"].get(u, {}), "name": f"ZQ{i}"} for i, u in enumerate(dict.fromkeys(
                u for r in d["rounds"] for g in (*r["mine"], recipe.units_of(r["foes"])) for u in g))}
        with tempfile.TemporaryDirectory() as t:
            out = os.path.join(t, "o.scx")
            recipe.build(planned(SNOW, mark), out, SNOW, measure=False)
            said = scmap.Cli(out).trigger_text() + scmap.Cli(out).run("string", "list", out)
        for line in said.splitlines():
            if re.search("[가-힣]", re.sub(r"\(체력 \d+%\)", "", line)):
                self.assertTrue("ZQ" in line or "문자열" in line or "트리거" in line, line)

    def test_swap_and_extra(self):
        raw = recipe.swap(copy.deepcopy(read(FORD)), ["벌처=골리앗", "골리앗=벌처"])
        self.assertEqual(recipe.swap(copy.deepcopy(read(HUNT)), ["몬탁=감염된 케리건"])["rounds"][1]["goal"]["units"], ["감염된 케리건"])
        self.assertEqual(raw["rounds"][0]["mine"], [{"골리앗": 1}])
        plan = Plan(raw, STATS)
        with open(os.path.join(HERE, "examples", "extra-cheer.txt"), encoding="utf-8") as f:
            extra = f.read()
        with tempfile.TemporaryDirectory() as t:
            out = os.path.join(t, "o.scx")
            recipe.build(plan, out, FORD, extra, read(os.path.join(HERE, "examples", "extra-cheer.json")), measure=False)
            said = scmap.Cli(out).trigger_text()
        self.assertIn("Mining Platform", said)
        self.assertNotIn("@", re.sub(r'"[^"]*"', "", said))
        with self.assertRaises(Refused):
            flow.Flow(plan, "@nope@").text()

    def test_strangers_in_a_real_map(self):
        """막혀 있던 유닛으로 맵을 만들고 저장본을 다시 읽는다."""
        with tempfile.TemporaryDirectory() as t:
            out = os.path.join(t, "o.scx")
            plan = planned(FORD, strangers)
            recipe.build(plan, out, FORD, measure=False)
            said, names = scmap.Cli(out).trigger_text(), scmap.Cli(out).run("string", "list", out)
            scmap.Cli(out).run("chk", out, out + ".chk")
            with open(out + ".chk", "rb") as f:
                table = {n: bytes(b) for n, b in recipe.sections(f.read())}
            for script in ("check_map.py", "check_buttons.py"):
                got = subprocess.run([sys.executable, os.path.join(HERE, "..", "..", "scripts", script), out], capture_output=True, text=True)
                self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        made = {struct.unpack_from("<H", table["TRIG"], t * 2400 + 320 + a * 32 + 24)[0] for t in range(len(table["TRIG"]) // 2400) for a in range(64) if table["TRIG"][t * 2400 + 320 + a * 32 + 26] in (11, 44)}
        self.assertLessEqual({plan.ids[u] for u in STRANGERS}, made)
        said = said.replace("Edmund Duke (Siege Tank)", "Edmund Duke (Tank Mode)")       # 다시 읽으면 이렇게 적혀 나온다
        for unit in STRANGERS:
            self.assertIn(f'"{unit}"', said)
        duke, unix = plan.ids["Edmund Duke (Tank Mode)"], table["UNIx"]
        self.assertEqual(struct.unpack_from("<I", unix, 228 + duke * 4)[0] / 256, 200)
        self.assertEqual(struct.unpack_from("<H", unix, 228 * 16 + plan.body("Edmund Duke (Siege Mode)")["ground_weapon"] * 2)[0], 99)
        self.assertIn("내 탱크", names)

    def test_strangers_are_measured_too(self):
        """새 유닛의 판도 똑같이 재고, 쉬우면 거절한다."""
        plan = planned(FORD, lambda d: (strangers(d), d.update(rounds=[d["rounds"][0]] * 2, places={"field": d["places"]["field"]}, units={"제라툴": {"hp": 900}}, faster=[])))
        bad = "\n".join(quality.judge(plan, quality.measure(plan, lands(plan), games=4))[0])
        self.assertIn("고른 것보다 쉽습니다", bad)

    def test_refused_leaves_nothing(self):
        plan = planned(FORD, lambda d: d.update(concept="베낀 설계입니다. 거절돼야 합니다"))
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(Refused):
                recipe.build(plan, os.path.join(t, "o.scx"), "other.json", measure=False)
            self.assertEqual(os.listdir(t), [])

    def test_every_unit_builds(self):
        """자료표의 유닛이 모두 설치본에 있고 능력치를 읽을 수 있다."""
        plan = planned()
        for u, fact in FIGHTERS.items():
            s = plan.spec(u)
            self.assertIn(fact["unit"], plan.ids)
            self.assertTrue(s["ground"] or s["air"] or s["dig"] or fact.get("energy") or u in ("셔틀", "드랍십"), u)

    def test_no_names(self):
        """배운 맵의 제목이나 제작자가 폴더에 남지 않았는지. 표시만 확인한다."""
        for path in glob.glob(os.path.join(HERE, "**", "*.*"), recursive=True):
            with open(path, encoding="utf-8") as f:
                self.assertNotRegex(f.read(), "E" + r"\.x\.c")


if __name__ == "__main__":
    unittest.main()
