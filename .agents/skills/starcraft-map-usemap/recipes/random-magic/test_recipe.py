"""레시피 검사: python3 test_recipe.py [-k 이름]  (SPLASH_CLI, SC_INSTALL 필요)"""
import copy
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import unicodedata
import unittest

sys.dont_write_bytecode = True
import recipe                                               # noqa: E402
import quality                                              # noqa: E402
import scmap                                                # noqa: E402
from design import TEXTS, Design, RecipeError, read_json     # noqa: E402
from simulate import Game, Ground                           # noqa: E402

HERE = os.path.dirname(os.path.realpath(__file__))
EXAMPLES = {n: os.path.join(HERE, "examples", n) for n in ("dusk-camp", "oasis-crossroad")}
STATS = recipe.unit_table()
SLOW = read_json(os.path.join(HERE, "examples", "eud-slow.json"))["options"]       # 켠 예. dusk-camp 에 얹는다
MARK = "※"
quiet = lambda *_a: None                                    # noqa: E731


def source(name="dusk-camp"):
    return read_json(os.path.join(EXAMPLES[name], "design.json"))


def design(data=None, name="dusk-camp", **more):
    return Design(data or source(name), STATS, folder=EXAMPLES[name], **more)


def strings(path):
    """맵에 들어간 모든 글."""
    with tempfile.TemporaryDirectory() as tmp:
        scmap.Cli(path).run("chk", path, os.path.join(tmp, "a.chk"))
        with open(os.path.join(tmp, "a.chk"), "rb") as f:
            table = dict((k, bytes(v)) for k, v in recipe.read_sections(f.read()))
    body, code, size = (table["STRx"], "I", 4) if "STRx" in table else (table["STR "], "H", 2)
    n = struct.unpack_from("<" + code, body)[0]
    rows = [body[at:].split(b"\0")[0] for at in struct.unpack_from(f"<{n}{code}", body, size)]
    out = []
    for r in rows:
        try:
            out.append(r.decode("utf-8"))
        except UnicodeDecodeError:
            out.append(r.decode("cp949", "replace"))
    return out, table


class Fixture(unittest.TestCase):
    """땅은 한 번만 만들어 함께 쓴다."""
    lands = {}

    def ground(self, name="dusk-camp"):
        if name not in self.lands:
            with tempfile.TemporaryDirectory() as tmp:
                d = design(name=name)
                cli, grid = recipe.make_land(d, os.path.join(tmp, "a.scx"))
                self.lands[name] = grid, quality.look_at_ground(cli, d, grid)
        return Ground(self.lands[name][0], design(name=name))

    def refused(self, change, word, name="dusk-camp"):
        data = source(name)
        change(data)
        with self.assertRaises(RecipeError) as e:
            design(data, name)
        self.assertIn(word, str(e.exception))


class Refuse(Fixture):
    """맞지 않는 설계는 까닭과 함께 거절한다."""

    def test_no_design(self):
        r = subprocess.run([sys.executable, os.path.join(HERE, "recipe.py"), "x.scx"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("정할 것", r.stderr)
        self.assertFalse(os.path.exists("x.scx"))

    def test_missing_parts(self):
        self.refused(lambda d: d.pop("squads"), "squads")
        self.refused(lambda d: d["places"].pop("gates"), "gates")

    def test_empty_text(self):
        for key in TEXTS:
            if not key.startswith("_"):
                self.refused(lambda d, k=key: d["texts"].update({k: " "}), key)

    def test_colors(self):
        """임무 목표에 색이 없거나, 정하지 않은 색을 쓰거나, 강조한 글이 모자란 설계는 거절한다."""
        self.refused(lambda d: d["texts"].update(objectives=re.sub(r"\\x..", "", d["texts"]["objectives"])), "texts.objectives 에 색이")
        self.refused(lambda d: d["texts"].update(objectives=d["texts"]["objectives"].replace("\\x06", "\\x04")), "지는 조건은 빨강")
        self.refused(lambda d: d["texts"].update(clear="\\x11막았습니다!"), "x11")

    def test_both_particles(self):
        self.refused(lambda d: d["texts"].update(clear="{mage}을(를) 지켰습니다."), "조사")

    def test_far_from_the_original(self):
        def few_rooms(d):
            d["places"]["rooms"] = d["places"]["rooms"][:1]
        self.refused(few_rooms, "랜덤 방")
        self.refused(lambda d: d.update(spells=d["spells"][:3]), "4가지")
        self.refused(lambda d: d.update(rounds=d["rounds"][:3]), "라운드")

    def test_same_kind_of_spells(self):
        def change(d):
            for s in d["spells"]:
                for k in ("tick_kill", "hold", "send", "mend", "summon", "charm"):
                    s.pop(k, None)
                s["kill"] = {"small": 5}
        self.refused(change, "쓰임이 비슷")

    def test_units(self):
        self.refused(lambda d: d["foes"]["biter"].update(unit="Zerg Mutalisk"), "하늘")
        self.refused(lambda d: d["foes"]["biter"].update(unit="Terran Marine"), "함께 나옵니다")
        self.refused(lambda d: d["foes"]["biter"].update(unit="Terran Medic"), "공격을 못")
        self.refused(lambda d: d["squads"]["rifles"]["units"].update({"Protoss Zealot": 1}), "마법 버튼")

    def test_places(self):
        self.refused(lambda d: d["places"].update(hall=[48, 60]), "싸움터")
        self.refused(lambda d: d["places"]["towers"].pop(), "4개")

    def test_two_values_for_one_unit(self):
        """능력치는 종류마다 하나뿐이다. 다르게 적은 것은 조용히 하나가 되지 않고 거절된다."""
        self.refused(lambda d: d["units"].update({"Devouring One (Zergling)": {"hp": 999}}), "두 곳에서 다르게")
        self.refused(lambda d: d["units"].update({"Terran Vulture": {"hp": 95}, "Jim Raynor (Vulture)": {"hp": 1}}), "나오지 않는")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"units": {"Terran Marine": {"hp": 50}, "Terran Marine": {"hp": 500}}}')
            with self.assertRaises(RecipeError) as e:
                read_json(path)
        self.assertIn("두 번", str(e.exception))

    def test_clock(self):
        """화면 시계가 있는 시간은 글도 시계 숫자로 적는다."""
        self.refused(lambda d: d["rules"].update(draw_time=52), "draw_time")
        self.refused(lambda d: d["texts"].update(room=d["texts"]["room"] + "\\x0240초 안에 고르세요"), "texts.room")

    def test_every_group_is_told(self):
        def change(d):
            d["foes"]["biter"]["class"], d["texts"]["clear"] = "tiny", ""
            d["foes"]["shade"]["unit"] = "Zerg Mutalisk"
            d["places"]["towers"].pop()
        for word in ("foes.shade.unit", "texts.clear", "towers", "class"):
            self.refused(change, word)

    def test_size(self):
        self.refused(lambda d: d["map"].update(height=112), "표준")

    def test_blocked_way(self):
        """길을 막은 땅과 밋밋한 땅은 땅을 만든 뒤에 거절한다."""
        d = design()
        whole = d.terrain()
        d.terrain = lambda: [(n, {c for c in cells if not 72 <= c[1] <= 88}) for n, cells in whole if n != "Water"]
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(RecipeError) as e:
            recipe.build(d, os.path.join(tmp, "a.scx"), check=False, tell=quiet)
        self.assertIn("길이 이어지지", str(e.exception))
        with tempfile.TemporaryDirectory() as tmp:
            cli, _grid = recipe.make_land(design(), os.path.join(tmp, "a.scx"))
            flat = [[True] * (96 * 4) for _ in range(128 * 4)]
            bad = "\n".join(quality.look_at_ground(cli, design(), flat))
        self.assertIn("방과 방이", bad)
        self.assertIn("걸어 나갈 수", bad)

    def test_too_easy_and_too_hard(self):
        for scale, word in ((.05, "너무 자주 이깁니다"), (6, "이기기 어렵습니다")):
            data = source()
            for f in data["foes"].values():
                f.update(hp=max(1, round(f["hp"] * scale)), damage=max(1, round(f["damage"] * scale)))
            bad = "\n".join(quality.look_at_games(design(data), self.ground(), quiet, {1: 4}))
            self.assertIn(word, bad)

    def test_useless_spell(self):
        data = source()
        data["spells"][0].update(kill={"small": 1}, size=[1, 1], delay=6)
        bad = "\n".join(quality.look_at_games(design(data), self.ground(), quiet, {1: 6}))
        self.assertIn("별똥별", bad)

    def test_uneven_squads(self):
        data = source()
        data["squads"]["torch"]["units"] = {"Terran Firebat": 40}
        self.assertIn("파이어뱃 돌격대", "\n".join(quality.look_at_path(design(data), self.ground())))


class Play(Fixture):
    """트리거를 돌려 진행을 본다."""

    def game(self, heads=1, name="dusk-camp", data=None, **more):
        return Game(design(data, name), self.ground(name), heads, **more)

    def fight(self, g):
        """첫 싸움이 시작될 때까지 돌린다."""
        while not g.units[8]:
            g.step()
        return g

    def cast(self, g, me, spell):
        g.deaths[me, g.trig.slot("now")] = [s["id"] for s in g.d.spells].index(spell) + 1
        g.deaths[me, g.trig.slot("cast")] = 1

    def test_every_head_count_ends(self):
        for name in EXAMPLES:
            for heads in range(1, len(design(name=name).seats) + 1):
                g = self.game(heads, name, style="spam").run()
                self.assertEqual(len(g.result), heads, (name, heads))
                self.assertLess(g.longest, quality.IDLE)

    def test_someone_leaves(self):
        g = self.game(3, leave={2: 20, 3: 60}).run()
        self.assertIn(1, g.result)
        self.assertFalse(g.units[2] or g.units[3])

    def play_out(self, limit=2400, **more):
        """그 자리들만 앉아서 끝까지 논 판. 뽑는 때가 시계보다 길어지면 안 된다."""
        g = self.game(style="spam", **more)
        while g.time < limit and g.seats and len(g.result) < len(g.seats):
            g.step()
            drawing = g.time - g.log[-1][0] if g.log and g.value(8, "phase") == 1 else 0
            self.assertLess(drawing, g.d.rules["draw_time"] * scmap.GAME_TIME_UNIT + 8, (more, g.time))
        self.assertTrue(g.seats <= set(g.result), more)
        return g

    def test_any_seat(self):
        """사람이 P1 부터 차례로 앉지 않아도, 가운데가 비어도 같은 규칙으로 끝까지 간다."""
        for name, rows in (("dusk-camp", ({3}, {4}, {2, 4}, {1, 3, 4})), ("oasis-crossroad", ({2}, {1, 3}))):
            for seats in rows:
                g = self.play_out(name=name, seats=seats)
                self.assertEqual(set(g.result), seats)
                self.assertFalse([u for p in range(1, 7) if p not in seats for u in g.units[p]])

    def test_empty_seats_do_not_count(self):
        """빈자리 몫의 적은 나오지 않고, 혼자면 어느 자리에 앉아도 혼자로 친다."""
        first = []
        for seats in ({1}, {4}, {2, 3}):
            g = self.fight(self.game(seats=seats, style="none"))
            self.assertEqual(g.value(8, "heads"), len(seats))
            first.append(len(g.units[8]) / len(seats))
        self.assertEqual(first[0], first[1])
        self.assertLess(first[2], first[0])

    def test_leaving_any_time(self):
        """뽑는 중, 싸우는 중, 라운드 사이 언제 누가 나가도(첫 자리여도) 남은 사람끼리 이어지고 나간 사람 몫의 적은 그친다."""
        for ghosts in (False, True):              # 나간 사람의 유닛이 지워지든 남든
            for phase in (1, 2, 3):
                g = self.game(3, style="none", ghosts=ghosts)
                g.walk_rooms, walk = (lambda me, mage: me == 1 or walk(me, mage)), g.walk_rooms      # 1번은 우리를 고르지 않고 있다가 나간다
                while g.value(8, "phase") != phase:
                    g.step()
                for _ in range(8):
                    g.step()
                g.leave, was, left = {1: g.time}, g.value(8, "round"), g.time
                for _ in range(16):
                    g.step()
                self.assertEqual(g.value(8, "heads"), 2, (ghosts, phase))
                while g.value(8, "round") < was + 2 and not g.result and g.time < left + 300:
                    g.step()
                self.assertTrue(g.value(8, "round") == was + 2 or g.result, (ghosts, phase))
                self.assertTrue(set(g.run(limit=2400).result) >= {2, 3}, (ghosts, phase))

    def test_share_of_the_gone(self):
        """나간 사람 몫의 적은 다음 라운드부터 나오지 않는다."""
        def born(**more):
            g = self.game(3, style="none", **more)
            while g.value(8, "round") < 3:
                g.remove(list(g.units[8]))
                g.step()
            while not g.units[8]:
                g.step()
            return len(g.units[8])
        self.assertEqual(born(leave={1: 5}) * 3, born() * 2)

    def test_nobody_chooses(self):
        """아무도 안 움직여도 시간이 되면 부대가 정해지고 싸움이 시작된다."""
        g = self.game(2)
        g.walk_rooms = lambda *_a: None
        while not g.units[8] and g.time < 90:
            g.step()
        self.assertTrue(g.units[8])
        for me in (1, 2):
            self.assertGreater(len(g.units[me]), 4)

    def test_every_spell_together(self):
        """모든 마법을 한꺼번에, 이어지는 것 위에 또 써도 끝나고 판도 끝까지 간다."""
        for name in EXAMPLES:
            g = self.fight(self.game(2, name, style="none"))
            for _again in range(2):
                for s in g.d.spells:
                    for me in (1, 2):
                        self.cast(g, me, s["id"])
                    for _ in range(4):
                        g.step()
                    self.assertFalse(g.value(1, "cast") and not s.get("delay"), s["id"])
            began = g.time
            while g.time < began + 40 and not g.result:
                g.step()
            signs = [u.kind for u in g.units[7] if g.box["field"][0] <= u.x <= g.box["field"][2] and g.box["field"][1] <= u.y <= g.box["field"][3]
                     and u.kind in [s.get("sign") for s in g.d.spells]]
            self.assertEqual(signs, [])
            self.assertTrue(all(g.value(me, "t_" + s["id"]) == 0 for me in (1, 2) for s in g.d.spells) or g.result)
            self.assertEqual(len(g.run().result), 2)

    def test_mage_must_live(self):
        g = self.fight(self.game(style="none"))
        g.remove([u for u in g.units[1] if u.kind == g.d.mage["unit"]])
        self.cast(g, 1, "meteor")
        for _ in range(4):
            g.step()
        self.assertEqual(g.value(1, "now"), 1)
        self.assertTrue(any("마법사가 죽어서" in x for _t, _me, x in g.said))

    def left_with(self, g, me, **units):
        """me 의 부대를 모두 치우고 마법사와 적은 유닛만 남긴다."""
        g.remove([u for u in g.units[me] if u.spec["speed"] and u.kind != g.d.mage["unit"]])
        for kind, n in units.items():
            for _ in range(n):
                g.spawn({"medic": "Terran Medic", "marine": "Terran Marine"}[kind], me, *g.ground.camp)

    def last_foe(self, g):
        """마지막 물결까지 나오고 적이 하나만 남은 때."""
        g.remove(list(g.units[8]))
        g.deaths[8, g.trig.slot("left")] = 0
        g.spawn(next(r["unit"] for r in g.d.foes.values() if r["class"] == "mid"), 8, *g.ground.posts[0])
        return g

    def tough(self, g):
        for u in [u for p in (*g.seats, 8) for u in g.units[p]]:
            u.hp = u.max_hp = 1e6

    def steps(self, g, seconds):
        until = g.time + seconds
        while g.time < until and not g.result:
            g.step()

    def test_only_medics_left(self):
        """메딕만 여럿 남으면 서로 치료하며 끝없이 버틴다. 잠시 뒤 메딕을 치워 판이 끝난다."""
        for name in EXAMPLES:
            g = self.last_foe(self.fight(self.game(1, name, style="none")))
            self.left_with(g, 1, medic=6)
            self.steps(g, 8)
            self.assertEqual(g.count(1, "Terran Medic"), 6)
            self.steps(g, 120)
            self.assertEqual(g.result, {1: "Defeat"}, name)
            self.assertEqual(sum(x == g.d.fill(g.d.texts["helpless"]).replace("\n", "\\r\\n") for _t, _m, x in g.said), 1)

    def test_only_a_hiding_mage_left(self):
        """마법사는 공격을 못 한다. 혼자 구석에 숨어 있어도 판이 끝난다."""
        for name in EXAMPLES:
            g = self.last_foe(self.fight(self.game(2, name, style="none")))
            for me in (1, 2):
                self.left_with(g, me)
            for u in [u for me in (1, 2) for u in g.units[me] if u.kind == g.d.mage["unit"]]:
                u.x, u.y = g.d.places["gates"][-1][:2]
                self.assertNotIn(g.d.mage["unit"], g.d.shooters())
            g.think = lambda _me: None
            g.units[8][0].x, g.units[8][0].y = g.ground.camp
            self.steps(g, 25)
            self.assertFalse(g.result)
            self.steps(g, 120)
            self.assertEqual(g.result, {1: "Defeat", 2: "Defeat"}, name)

    def test_one_shooter_is_enough(self):
        """한 사람에게만 때릴 유닛이 있어도 팀은 지지 않고 다른 사람의 메딕과 마법사도 그대로다."""
        g = self.fight(self.game(2, style="none"))
        self.left_with(g, 1, medic=2)
        self.left_with(g, 2, marine=1)
        self.tough(g)
        self.steps(g, 60)
        self.assertEqual((g.count(1, "Terran Medic"), g.count(1, g.d.mage["unit"]), g.result), (2, 1, {}))

    def test_magic_is_hope(self):
        """때릴 유닛이 없어도 마법을 쓰는 동안은 지지 않는다. 마법으로 마지막 적을 없애면 막은 것이다."""
        g = self.last_foe(self.fight(self.game(1, style="none")))
        self.left_with(g, 1, medic=1)
        self.tough(g)
        for _ in range(8):                       # 8초마다 한 번씩 64초 동안
            self.cast(g, 1, "mend")
            self.steps(g, 8)
        self.assertEqual((g.count(1, "Terran Medic"), g.result), (1, {}))
        self.steps(g, 15)                        # 멈추면 메딕부터 사라지고 마법사는 아직 남는다
        self.assertEqual((g.count(1, "Terran Medic"), g.count(1, g.d.mage["unit"]), g.result), (0, 1, {}))
        self.cast(g, 1, "golem")                 # 소환한 유닛도 때릴 수 있다
        self.steps(g, 12)
        self.assertEqual((g.count(1, g.d.mage["unit"]), g.result), (1, {}))
        was = g.value(8, "round")
        g.remove(list(g.units[8]))
        self.steps(g, 10)
        self.assertEqual((g.value(8, "round"), g.result), (was + 1, {}))

    def test_nothing_vanishes_while_drawing(self):
        g = self.game(1, style="none")
        g.walk_rooms = lambda *_a: None
        while g.value(8, "phase") != 1:
            g.step()
        g.spawn("Terran Medic", 1, *g.ground.camp)
        self.steps(g, 35)
        self.assertEqual((g.value(8, "phase"), g.count(1, "Terran Medic"), g.count(1, g.d.mage["unit"])), (1, 1, 1))

    def test_full_hand_pays_back(self):
        g = self.fight(self.game(style="none"))
        g.deaths[1, g.trig.slot("now")] = g.deaths[1, g.trig.slot("next")] = 2
        g.deaths[1, g.trig.slot("buy")], before = 1, g.ore[1]
        g.step()
        self.assertGreaterEqual(g.ore[1], before + g.d.rules["price"])
        self.assertEqual(g.value(1, "next"), 2)

    def test_swap(self):
        g = self.fight(self.game(style="none"))
        g.deaths[1, g.trig.slot("now")], g.deaths[1, g.trig.slot("next")], g.deaths[1, g.trig.slot("swap")] = 3, 5, 1
        for _ in range(3):
            g.step()
        self.assertEqual((g.value(1, "now"), g.value(1, "next")), (5, 3))

    def test_extra_triggers_run(self):
        with open(os.path.join(HERE, "examples", "extra-bonus.txt"), encoding="utf-8") as f:
            more = f.read()
        g = Game(design(extra_triggers=more), self.ground(), 1).run()
        self.assertEqual(sum("보너스" in x for _t, _me, x in g.said), 1)
        self.assertTrue(g.result)
        with self.assertRaises(RecipeError):
            Game(design(extra_triggers=more.replace("@round@", "@rond@")), self.ground(), 1)


class Files(Fixture):
    """맵 파일까지 만들어 본다."""

    def build(self, d, tmp):
        out = os.path.join(tmp, "a.scx")
        recipe.build(d, out, check=False, tell=quiet)
        self.assertEqual(os.listdir(tmp), ["a.scx"])
        return out

    def test_every_text_comes_from_the_design(self):
        """설계의 모든 글에 표시를 붙여 만들면 표시 없는 한글이 맵에 남지 않는다."""
        data = source()

        def mark(o, key=""):
            if isinstance(o, dict):
                return {k: mark(v, k) for k, v in o.items()}
            if isinstance(o, list):
                return [mark(v, key) for v in o]
            return MARK + o if isinstance(o, str) and re.search("[가-힣]", o) else o
        d = design(mark(data))
        with tempfile.TemporaryDirectory() as tmp:
            texts, table = strings(self.build(d, tmp))
        korean = [t for t in texts if re.search("[가-힣]", t)]
        self.assertGreater(len(korean), 60)
        self.assertEqual([t for t in korean if MARK not in t], [])
        self.assertFalse([t for t in texts if re.search(r"\{\w+\}|@\w+@", t)])
        self.assertEqual(sum(table["PUNI"][228 * 12:228 * 13]), 3)

    def test_more_things(self):
        """유닛을 바꾸고, 부대·마법·적·라운드를 하나씩 더하고, 트리거와 로케이션을 얹어도 만들어지고 끝까지 돈다."""
        data = source()
        extra = copy.deepcopy(data["spells"][0])
        extra.update(id="hail", name="우박", tip="넓게 떨어집니다.", size=[14, 14], kill={"small": 4}, sign="Protoss Observer")
        data["spells"].append(extra)
        data["squads"]["bigger"] = {"name": "큰 히드라 부대", "weight": 1, "units": {"Zerg Hydralisk": 6, "Terran Medic": 1}}
        data["places"]["rooms"][0]["pens"][0]["squads"].append("bigger")
        data["foes"]["spear"] = {"name": "큰 창잡이", "unit": "Kukulza (Guardian)", "class": "mid", "hp": 60, "armor": 0, "damage": 7}
        with self.assertRaises(RecipeError):
            design(data)
        data["foes"]["spear"]["unit"] = "Protoss Dragoon"
        with self.assertRaises(RecipeError):            # 드라군은 마법 버튼이다
            design(data)
        data["foes"]["spear"]["unit"] = "Tassadar/Zeratul (Archon)"
        data["rounds"].insert(2, {"foes": {"spear": 2, "biter": 2}, "waves": 1})
        folder = os.path.join(HERE, "examples")
        with open(os.path.join(folder, "extra-well.txt"), encoding="utf-8") as f:
            more = f.read()
        d = design(data, roles={"mage": "케리건"}, extra=read_json(os.path.join(folder, "extra-well.json")), extra_triggers=more)
        with tempfile.TemporaryDirectory() as tmp:
            out = self.build(d, tmp)
            texts, _table = strings(out)
            again = os.path.join(tmp, "b.scx")
            said = scmap.Cli(out).run("roundtrip", out, again)
        for word in ("우박", "큰 히드라 부대", "큰 창잡이", "우물에서"):
            self.assertTrue(any(word in t for t in texts), word)
        self.assertIn("통과", said)
        g = Game(d, self.ground(), 1, "spam").run()
        self.assertTrue(g.result)

    def test_read_back(self):
        """맵에 든 수치가 설계와 다르면 잡아낸다."""
        d = design()
        with tempfile.TemporaryDirectory() as tmp:
            out, chk = self.build(d, tmp), os.path.join(tmp, "a.chk")
            scmap.Cli(out).run("chk", out, chk)
            recipe.read_back(d, chk)
            said = scmap.Cli(out).trigger_text()
            recipe.read_clock(d, said)
            self.assertTrue(any(f"\x04{d.rules['draw_time']}초\x02" in t for t in strings(out)[0]))      # 색 코드 바로 뒤의 숫자가 코드에 먹히지 않는다
            clock = d.rules["draw_time"]
            for old, new in ((f"Timer(Set To, {clock})", "Timer(Set To, 41)"), (f"{clock}초", "41초")):
                self.assertIn(old, said)
                with self.assertRaises(RecipeError) as e:
                    recipe.read_clock(d, said.replace(old, new))
                self.assertIn("41", str(e.exception))
            d.foes["biter"]["hp"] += 1
            d.foes["brute"]["damage"] += 1
            d.rules["price"] += 1
            with self.assertRaises(RecipeError) as e:
                recipe.read_back(d, chk)
        self.assertIn("Devouring One (Zergling) 의 hp", str(e.exception))
        self.assertIn("Infested Duran 의 damage", str(e.exception))
        self.assertIn("buy 버튼", str(e.exception))

    def test_draft(self):
        """거절된 설계도 눈으로 볼 맵은 남길 수 있고, 이름에 거절됨이 적힌다."""
        data = source()
        data["squads"]["torch"]["units"] = {"Terran Firebat": 60}
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(RecipeError):
                recipe.build(design(data), os.path.join(tmp, "a.scx"), check=False, tell=quiet, draft=True)
            self.assertEqual(len(os.listdir(tmp)), 1)
            self.assertIn("거절됨", unicodedata.normalize("NFC", os.listdir(tmp)[0]))

    def test_same_design_same_map(self):
        with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two:
            a, b = strings(self.build(design(name="oasis-crossroad"), one))[1], strings(self.build(design(name="oasis-crossroad"), two))[1]
        self.assertEqual([k for k in a if a[k] != b.get(k)], [])

    def test_two_examples_differ(self):
        a, b = source(), source("oasis-crossroad")
        words = [{v for v in re.findall(r'"([^"]*[가-힣][^"]*)"', json.dumps(x["texts"], ensure_ascii=False))} for x in (a, b)]
        self.assertFalse(words[0] & words[1])
        self.assertNotEqual(a["map"], b["map"])
        self.assertFalse(set(map(tuple, a["places"]["gates"])) & set(map(tuple, b["places"]["gates"])))


class Slow(Fixture):
    """선택 항목 eud_slow: 적의 공격을 느리게 하는 마법."""

    def on(self, change=None, data=None, **more):
        options = copy.deepcopy(SLOW)
        (change or (lambda o: None))(options["eud_slow"])
        return design(data, options=options, **more)

    def fight(self, heads=2, **more):
        """켠 설계로 첫 싸움이 시작된 판. 저절로 끝나지 않게 양쪽을 튼튼하게 한다."""
        g = Game(self.on(), self.ground(), heads, "none", **more)
        while not g.units[8]:
            g.step()
        for u in [u for p in (*g.seats, 8) for u in g.units[p]]:
            u.hp = u.max_hp = 1e6
        return g

    def cast(self, g, me):
        g.deaths[me, g.trig.slot("now")] = g.d.spells.index(g.d.slow) + 1
        g.deaths[me, g.trig.slot("cast")] = 1
        g.step()

    def normal(self, g):
        return g.memory == {gun: now for gun, (now, _late) in g.d.slow_guns().items()} and not g.pace

    def slowed(self, g):
        return g.memory == {gun: late for gun, (_now, late) in g.d.slow_guns().items()}

    def test_off(self):
        """켜지 않으면 트리거도 방 설명도 그대로고 EUD 가 없다."""
        data = source()
        data["options"] = {}
        for name in EXAMPLES:
            self.assertNotIn("Memory", recipe.Triggers(design(name=name)).text())
        self.assertEqual(recipe.Triggers(design(data)).text(), recipe.Triggers(design()).text())
        self.assertEqual(design(data).description(), design().fill(source()["texts"]["description"]))
        self.assertEqual(design().slow_guns(), {})

    def test_bad_values(self):
        for change, word in ((dict(times=9), "times"), (dict(times=1), "times"), (dict(last=0), "last"), (dict(last="6"), "last"), (dict(weight=1.5), "weight"),
                             (dict(sign="Terran Marine"), "sign"), (dict(sign="없는 유닛"), "sign"), (dict(notice="재미있는 맵"), "notice"),
                             (dict(on=" "), "on"), (dict(off="6초가 지났습니다"), "off"), (dict(instead="nothing"), "instead"), (dict(speed=3), "speed"),
                             (dict(sign="Zerg Queen", instead="gust"), "tame"), (dict(id="meteor"), "겹치지 않는")):
            with self.assertRaises(RecipeError, msg=change) as e:
                self.on(lambda o, c=change: o.update(c))
            self.assertIn(word, str(e.exception))
        with self.assertRaises(RecipeError) as e:
            self.on(lambda o: o.pop("off"))
        self.assertIn("off", str(e.exception))
        with self.assertRaises(RecipeError) as e:
            design(options={"eud_fast": {}})
        self.assertIn("eud_fast", str(e.exception))
        self.refused(lambda d: d["spells"][0].update(slow=2), "options.eud_slow")

    def test_shared_weapon(self):
        """적과 우리 편이 같은 무기를 쓰면 함께 느려지므로 거절한다. 데려온 적도 마찬가지다."""
        with self.assertRaises(RecipeError) as e:
            self.on(lambda o: o.pop("instead"))
        self.assertIn("tame", str(e.exception))
        foe = next(r["unit"] for r in source()["foes"].values() if r["class"] == "small")
        stats = copy.deepcopy(STATS)
        marine = next(s for s in stats.values() if s["name"] == "Terran Marine")
        marine["ground_weapon"] = next(s for s in stats.values() if s["name"] == foe)["ground_weapon"]
        with self.assertRaises(RecipeError) as e:
            Design(source(), stats, folder=EXAMPLES["dusk-camp"], options=SLOW)
        self.assertIn("Terran Marine", str(e.exception))
        self.assertIn("무기가 같아서 함께", str(e.exception))
        next(s for s in stats.values() if s["name"] == foe)["ground_cooldown"] = 200
        with self.assertRaises(RecipeError) as e:
            Design(source(), stats, folder=EXAMPLES["dusk-camp"], options=SLOW)
        self.assertIn("5~250", str(e.exception))

    def test_only_its_own_byte(self):
        """네 바이트에 든 무기 넷 가운데 제 칸만 바뀐다."""
        for gun in range(36, 40):
            word, value, mask = re.fullmatch(r"Set Memory Masked\((\d+), Set To, (\d+), 0x([0-9A-F]+)\)", recipe.Triggers.cooldown(gun, 250)).groups()
            table = bytearray(range(100, 230))
            old = struct.unpack_from("<I", table, (int(word) - 209685) * 4)[0]
            struct.pack_into("<I", table, (int(word) - 209685) * 4, old & ~int(mask, 16) | int(value) & int(mask, 16))
            self.assertEqual({i: v for i, v in enumerate(table) if v != 100 + i}, {gun: 250})

    def test_overlap(self):
        """둘이 겹쳐 쓰면 더 느려지지 않고 이어지며, 나중 것이 끝나면 원래 값이다."""
        g, last = self.fight(), SLOW["eud_slow"]["last"]
        self.assertTrue(self.normal(g))
        self.cast(g, 1)
        self.assertTrue(self.slowed(g))
        began = g.time
        while g.time < began + last / 2:
            g.step()
        self.cast(g, 2)
        second = g.time
        self.cast(g, 1)                          # 도는 중에 같은 사람이 또 쓴다
        while g.time < second + last - .5:
            self.assertTrue(self.slowed(g))
            g.step()
        while g.time < second + last + 1.5:
            g.step()
        self.assertTrue(self.normal(g))
        for me in (1, 2):                        # 느려짐과 풀림이 한 번씩만 나온다
            for key in ("on", "off"):
                self.assertEqual(sum(g.d.slow_says(key) == x for _t, m, x in g.said if m == me), 1)
        self.assertFalse([u for u in g.units[7] if u.kind == g.d.slow["sign"] and g.box["field"][1] <= u.y])

    def test_caster_leaves(self):
        """쓴 사람이 바로 나가 시계가 멈춰도 원래 값으로 돌아온다."""
        g = self.fight()
        self.cast(g, 2)
        self.assertTrue(self.slowed(g))
        g.leave = {2: g.time}
        for _ in range(14):
            g.step()
        self.assertGreater(g.value(2, "t_fog"), 1)
        self.assertTrue(self.normal(g))

    def test_round_changes(self):
        """느려진 채로 라운드가 끝나면 다음 라운드를 뽑을 때는 원래 값이다. 풀렸다는 글은 나오지 않는다."""
        g = self.fight()
        g.deaths[8, g.trig.slot("left")] = 0
        self.cast(g, 1)
        g.remove(list(g.units[8]))
        was = g.value(8, "round")
        while g.value(8, "round") == was:
            g.step()
        self.assertTrue(self.normal(g))
        for _ in range(8):
            g.step()
        self.assertFalse([x for _t, _me, x in g.said if x == g.d.slow_says("off")])

    def test_game_ends(self):
        """이기거나 질 때 느린 값이 남지 않는다. 다음 판이나 다른 맵까지 따라가면 안 된다."""
        for word in ("Victory", "Defeat"):
            g = self.fight()
            self.cast(g, 1)
            self.assertTrue(self.slowed(g))
            if word == "Victory":
                g.deaths[8, g.trig.slot("round")], g.deaths[8, g.trig.slot("left")] = len(g.d.rounds), 0
                g.remove(list(g.units[8]))
            else:
                g.remove([u for p in (1, 2) for u in g.units[p] if u.spec["men"]])
            while not g.result:
                g.step()
            self.assertEqual(set(g.result.values()), {word})
            self.assertTrue(self.normal(g))

    def test_it_helps(self):
        """같은 싸움에서 쓰면 덜 맞는다. 겹치지 않는 우리 편의 공격은 그대로다."""
        lost, dealt = [], []
        for use in (False, True):
            g = self.fight(1)
            while not any(u.hp < u.max_hp for u in g.units[1]):
                g.step()
            if use:
                self.cast(g, 1)
            else:
                g.step()
            before = [sum(u.hp for u in g.units[p]) for p in (1, 8)]
            for _ in range(20):
                g.step()
            lost.append(before[0] - sum(u.hp for u in g.units[1]))
            dealt.append(before[1] - sum(u.hp for u in g.units[8]))
        self.assertLess(lost[1], lost[0] * .75)
        self.assertGreater(lost[1], 0)
        self.assertAlmostEqual(dealt[0], dealt[1], delta=dealt[0] * .2)

    def test_map(self):
        """켠 맵: 적 무기마다 두 줄(느린 값, 원래 값)만 들어가고 eud check 를 통과한다. 방 설명에 EUD 를 쓴다고 나온다."""
        d, said = self.on(), []
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "a.scx")
            recipe.build(d, out, check=False, tell=said.append)
            cli = scmap.Cli(out)
            triggers, listed, checked = cli.trigger_text(), cli.run("eud", "list", out), cli.run("eud", "check", out)
            texts, _table = strings(out)
            plain = os.path.join(tmp, "b.scx")
            recipe.build(design(), plain, check=False, tell=quiet)
            self.assertIn("없습니다", cli.run("eud", "list", plain))
        self.assertTrue(any("EUD" in s for s in said))
        self.assertEqual(listed.count("SetMemoryMasked("), 2 * len(d.slow_guns()))
        self.assertEqual(listed.count("weapons.dat · cooldown"), 2 * len(d.slow_guns()))
        self.assertRegex(checked, r"안 되는 자리\s*: 0")
        self.assertRegex(checked, r"표에 없어 모르는 자리\s*: 0")
        self.assertTrue(any(t.endswith(SLOW["eud_slow"]["notice"]) and len(t) > 30 for t in texts))
        for t in ("on", "off"):
            self.assertTrue(any(re.sub(r"\\x..", "", d.slow_says(t)) == re.sub(r"[\x00-\x1f]", "", x) for x in texts))
        recipe.read_slow(d, triggers)
        for wrong in (triggers.replace("Set Memory Masked(", "Always(", 1), re.sub(r"(Memory Masked\(\d+, Set To, )\d+", r"\g<1>1", triggers, count=1)):
            with self.assertRaises(RecipeError):
                recipe.read_slow(d, wrong)
        with self.assertRaises(RecipeError):
            recipe.read_slow(design(), triggers)


if __name__ == "__main__":
    unittest.main()
