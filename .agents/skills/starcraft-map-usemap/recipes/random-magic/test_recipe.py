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
import likeness                                             # noqa: E402
import quality                                              # noqa: E402
import scmap                                                # noqa: E402
from design import TEXTS, Design, RecipeError, read_json     # noqa: E402
from simulate import Game, Ground                           # noqa: E402

HERE = os.path.dirname(os.path.realpath(__file__))
EXAMPLES = {n: os.path.join(HERE, "examples", n) for n in ("dusk-camp", "oasis-crossroad", "power-plant", "island-strait")}
STATS = recipe.unit_table()
CASTER = os.path.join(HERE, "data", "test", "caster.json")     # 선택 항목인 마법사 방식의 시험용 설계. 땅은 dusk-camp 것을 쓴다
BUY_SLOW = read_json(os.path.join(HERE, "examples", "eud-slow.json"))["options"]       # 켠 예. dusk-camp 에 얹는다
SLOW = {"eud_slow": {k: v for k, v in {**BUY_SLOW["eud_slow"], "instead": "tame", "weight": 2}.items() if k != "price"}}       # 마법사 방식에 얹은 것
MARK = "※"
quiet = lambda *_a: None                                    # noqa: E731


def source(name="caster"):
    return read_json(CASTER if name == "caster" else os.path.join(EXAMPLES[name], "design.json"))


def design(data=None, name="caster", **more):
    return Design(data or source(name), STATS, folder=EXAMPLES["dusk-camp" if name == "caster" else name], **more)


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

    def sweep(self, g):
        """나온 적과 아직 나오는 중인 몫을 모두 치운다."""
        for n in range(1, len(g.d.places["gates"]) + 1):
            g.deaths[8, g.trig.slot(f"q{n}")] = 0
        g.remove(list(g.units[8]))

    def ground(self, name="caster"):
        if name not in self.lands:
            with tempfile.TemporaryDirectory() as tmp:
                d = design(name=name)
                cli, grid = recipe.make_land(d, os.path.join(tmp, "a.scx"))
                self.lands[name] = grid, quality.look_at_ground(cli, d, grid)
        return Ground(self.lands[name][0], design(name=name))

    def refused(self, change, word, name="caster"):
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
            if not key.startswith("_") and design().flags & set(TEXTS[key].get("if", design().flags)):
                self.refused(lambda d, k=key: d["texts"].update({k: " "}), key)

    def test_colors(self):
        """임무 목표에 색이 없거나, 정하지 않은 색을 쓰거나, 강조한 글이 모자란 설계는 거절한다."""
        self.refused(lambda d: d["texts"].update(objectives=re.sub(r"\\x..", "", d["texts"]["objectives"])), "texts.objectives 에 색이")
        self.refused(lambda d: d["texts"].update(objectives=d["texts"]["objectives"].replace("\\x06", "\\x04")), "지는 조건은 빨강")
        self.refused(lambda d: d["texts"].update(clear="\\x11막았습니다!"), "x11")

    def test_both_particles(self):
        self.refused(lambda d: d["texts"].update(clear="{mage}을(를) 지켰습니다."), "조사")

    def test_cannot_be_played(self):
        """취향은 알려 주기만 하고, 놀 수 없는 것만 거절한다."""
        self.refused(lambda d: d["places"].update(rooms=d["places"]["rooms"][:1]), "랜덤 방이 둘은")
        self.refused(lambda d: d.update(spells=[]), "하나는")
        self.refused(lambda d: d.update(rounds=d["rounds"][:2]), "3개는")
        self.refused(lambda d: d["rounds"][0].update(foes={}), "적이 없는")
        self.refused(lambda d: d["rules"].update(lose="time"), "rules.lose")
        self.refused(lambda d: d["rules"].update(lose="lives"), "rules.lives")
        self.refused(lambda d: d["difficulty"].update(level="보통"), "difficulty")
        self.refused(lambda d: d.update(bend={"sword": "그냥"}), "bend.sword")
        for change, word in ((lambda d: d.update(rounds=d["rounds"][:5]), None), (lambda d: d.update(spells=d["spells"][:2]), "마법 2가지")):
            data = source()
            change(data)
            self.assertTrue(word is None or any(word in n for n in design(data).notes()))

    def test_filled_blanks_are_told(self):
        """안 적어서 채운 칸은 조용히 넘어가지 않는다."""
        data = source()
        del data["rules"]["keep"], data["rules"]["lose"]
        self.assertTrue(any("rules.keep=False" in n and "rules.lose=wipe" in n for n in design(data).notes()))
        self.assertFalse(any("rules.keep" in n for n in design().notes()))

    def test_units(self):
        self.refused(lambda d: d["foes"]["biter"].update(unit="Terran Marine"), "함께 나오는데")
        self.refused(lambda d: d["squads"]["rifles"]["units"].update({"없는 유닛": 1}), "모르는 유닛")
        self.refused(lambda d: d["squads"]["rifles"]["units"].update({"Terran Civilian": 1}), "헷갈립니다")
        data = source()                 # 배운 맵처럼 메딕이 낀 적, 나는 적과 나는 우리 편, 마법 유닛, 양쪽에 다 나오는 유닛도 된다
        data["foes"]["nurse"] = {"name": "적 메딕", "unit": "Terran Medic", "class": "small"}
        data["foes"]["bat"] = {"name": "뮤탈", "unit": "Zerg Mutalisk", "class": "mid"}
        data["squads"]["rifles"]["units"].update({"Protoss Zealot": 1, "Protoss Scout": 1, "Protoss Dark Archon": 1, "Zerg Mutalisk": 1})
        data["rounds"][0] = {"foes": {"nurse": 2, "bat": 2, "biter": 4}}
        self.assertTrue(any("하늘을 나는 적" in n for n in design(data).notes()))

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
            d["foes"]["shade"]["unit"] = "Terran Siege Tank (Siege Mode)"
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

    def test_level(self):
        """고른 난이도와 다르면 거절한다. 같은 설계도 난이도를 바꿔 적으면 통과한다."""
        def look(scale, level):
            data = source()
            data["difficulty"].update(level=level, minutes=[1, 60])
            for f in data["foes"].values():
                f.update(hp=max(1, round(f["hp"] * scale)), damage=max(1, round(f["damage"] * scale)))
            return "\n".join(b for b in quality.look_at_games(design(data), self.ground(), quiet, {3: 3}) if "difficulty.level" in b)
        self.assertIn("난이도를 낮추세요", look(.4, "hard"))
        self.assertEqual(look(.4, "easy"), "")
        self.assertIn("난이도를 올리세요", look(3, "normal"))

    def test_useless_spell(self):
        data = source()
        data["spells"][0].update(kill={"big": 1}, size=[1, 1], delay=6)
        said = []
        said += quality.look_at_games(design(data), self.ground(), said.append, {3: 2})
        self.assertTrue(any("별똥별" in x and ("쓸모가" in x or "작습니다" in x) for x in said))

    def test_uneven_squads_are_told(self):
        data, said = source(), []
        data["squads"]["torch"]["units"] = {"Terran Firebat": 40}
        self.assertEqual(quality.look_at_path(design(data), self.ground(), said.append), [])
        self.assertIn("파이어뱃 돌격대", "\n".join(said))

    def test_likeness(self):
        """예시를 그대로 옮기거나 글과 이름만 바꾼 설계는 거절한다. 사용자가 바라면 풀리고, 예시 자신과 서로 다른 맵은 지나간다."""
        def judge(data, name="dusk-camp", path="/tmp/새맵/design.json", against=()):
            likeness.refuse(design(data, name), path, against, quiet)
        for name in EXAMPLES:
            likeness.refuse(design(name=name), os.path.join(EXAMPLES[name], "design.json"), (), quiet)
            with self.assertRaises(RecipeError):
                judge(source(name), name)
        data = source("dusk-camp")
        for f in data["foes"].values():
            f["name"], f["hp"] = "다른 적", f["hp"] + 5
        data["texts"].update({k: v + " 새로" for k, v in data["texts"].items() if isinstance(v, str)})
        with self.assertRaises(RecipeError) as e:
            judge(data)
        self.assertIn("부대 100%", str(e.exception))
        data["bend"] = {"similar": "저번 맵이랑 비슷하게 해 줘"}
        judge(data)
        with tempfile.TemporaryDirectory() as tmp:            # 먼저 만든 맵과도 견준다
            path = os.path.join(tmp, "old.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({**source("island-strait"), "squads": {}}, f, ensure_ascii=False)
            self.assertLess(max(likeness.compare(source("dusk-camp"), read_json(path)).values()), .5)

    def test_sight(self):
        """처음부터 밝히는 곳은 고르는 곳과 지킬 곳뿐이다. 다 밝히려면 까닭이 있어야 한다."""
        for name in EXAMPLES:
            d = design(name=name)
            seen = {(x, y) for u, px, py, owner, _s in d.units() if u == 101 and owner == 1 for x in range(0, d.width, 4) for y in range(0, d.height, 4)
                    if (px / 32 - x) ** 2 + (py / 32 - y) ** 2 <= 100}
            self.assertLess(len(seen) * 16, .75 * d.width * d.height, name)
            self.assertTrue(any((x - d.places["camp"][0]) ** 2 + (y - d.places["camp"][1]) ** 2 < 16 for x, y in seen), name)
        self.refused(lambda d: d["map"].update(sight="all"), "bend.sight")
        data = source()
        data["map"]["sight"], data["bend"]["sight"] = "all", "구경하는 맵이라 다 보이게"
        design(data)

class Play(Fixture):
    """트리거를 돌려 진행을 본다."""

    def game(self, heads=1, name="caster", data=None, **more):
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
            data = source(name)
            if data["rules"]["end"] == "rounds":
                data["rounds"] = data["rounds"][:6]
            for heads in range(1, len(design(name=name).seats) + 1):
                g = self.game(heads, name, data, style="spam").run()
                self.assertTrue(len(g.result) == heads or g.stuck, (name, heads))          # 기술로 싸우는 유닛만 남으면 모의는 그만둔다
                self.assertLess(g.longest, quality.IDLE[1])

    def test_someone_leaves(self):
        g = self.game(3, leave={2: 20, 3: 60}).run()
        self.assertIn(1, g.result)
        self.assertFalse(g.units[2] or g.units[3])

    def play_out(self, limit=1000, **more):
        """그 자리들만 앉아서 끝까지 논 판. 뽑는 때가 시계보다 길어지면 안 된다."""
        data = source(more["name"])
        data["rounds"] = data["rounds"][:8]
        g = self.game(style="spam", data=data, **more)
        while g.time < limit and g.seats and len(g.result) < len(g.seats):
            g.step()
            drawing = g.time - g.log[-1][0] if g.log and g.value(8, "phase") == 1 else 0
            self.assertLess(drawing, g.d.rules["draw_time"] * scmap.GAME_TIME_UNIT + 8, (more, g.time))
        self.assertTrue(g.seats <= set(g.result) or g.skilled & {u.kind for p in g.seats for u in g.units[p]}, (more, g.time, g.value(8, "round")))
        return g

    def test_any_seat(self):
        """사람이 P1 부터 차례로 앉지 않아도, 가운데가 비어도 같은 규칙으로 끝까지 간다."""
        for name, rows in (("dusk-camp", ({3}, {4}, {2, 4}, {1, 3, 4})), ("oasis-crossroad", ({2}, {1, 3}))):
            for seats in rows:
                g = self.play_out(name=name, seats=seats)
                self.assertEqual(set(g.result), seats)
                self.assertFalse([u for p in range(1, 8) if p not in seats for u in g.units[p]])

    def born(self, more=None, **who):
        """첫 무리가 다 나왔을 때의 적 {유닛: 수}."""
        data = source()
        data["rules"].update(more or {})
        data["rounds"][0], data["difficulty"]["players"] = {"foes": {"biter": 4, "chief": 1}}, 3
        g = self.fight(self.game(data=data, style="none", **who))
        for u in [u for p in range(1, 9) for u in g.units[p]]:
            u.hp = u.max_hp = 1e6
        top = {}
        for _ in range(20):
            g.step()
            for u in g.units[8]:
                u.hp = u.max_hp = 1e6
            top = {k: max(top.get(k, 0), g.count(8, k)) for k in {u.kind for u in g.units[8]} | set(top)}
        return top

    def test_headcount(self):
        """지금 있는 사람마다 한 몫씩 온다. 어느 자리에 앉든 같고, 혼자일 때가 설계에 적은 수다. 보스의 비율은 따로다."""
        biter, chief = design().foes["biter"]["unit"], design().foes["chief"]["unit"]
        for seats in ({1}, {4}, {2, 3}, {1, 3, 4}, {1, 2, 3, 4}):
            self.assertEqual(self.born(seats=seats), {biter: 4 * len(seats), chief: len(seats)}, seats)
        rate = {"headcount": {"foes": .5, "boss": 0}}
        self.assertEqual([self.born(rate, seats=set(range(1, n + 1))) for n in (1, 2, 4)], [{biter: 4, chief: 1}, {biter: 6, chief: 1}, {biter: 10, chief: 1}])
        off = {"headcount": {"on": False}}
        self.assertEqual(self.born(off, seats={2}), {biter: 16, chief: 4})
        self.assertEqual(self.born(off, seats={1, 2, 3, 4}), {biter: 16, chief: 4})
        self.refused(lambda d: d["rules"].update(headcount={"hp": 2}), "rules.headcount")
        self.refused(lambda d: (d["rules"].update(headcount=False), d["difficulty"].pop("players", None)), "difficulty.players")

    def test_only_the_number_changes(self):
        """몇 명이 하든 적의 능력치와 사람이 받는 것은 같다. 사람 수를 보는 트리거는 적의 수만 바꾼다."""
        for name in EXAMPLES:
            d = design(name=name)
            trig = recipe.Triggers(d)
            for block in trig.text().split(scmap.TRIGGER_SEP):
                when, do = block.split("Actions:")
                if f'Deaths("Player 8", "{trig.slot("heads")}", Exactly' in when:
                    self.assertFalse(re.search("Set Resources|Modify Unit|Set Memory|Create Unit|Countdown", do), do)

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

    def test_gone_player_takes_his_share(self):
        """한 명이 나가면 다음 무리부터 그 사람 몫의 적이 안 온다."""
        def count(**more):
            g = self.game(3, style="none", **more)
            while g.value(8, "round") < 3 or not g.units[8]:
                if g.value(8, "round") < 3:
                    self.sweep(g)
                g.step()
            most = 0
            for _ in range(14):
                most = max(most, len(g.units[8]))
                g.step()
            return most
        whole = count()
        self.assertEqual(count(leave={1: 5}) * 3, whole * 2)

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
            signs = [u.kind for u in g.props if g.box["field"][0] <= u.x <= g.box["field"][2] and g.box["field"][1] <= u.y <= g.box["field"][3]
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
        self.sweep(g)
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
        for name in ("dusk-camp", "oasis-crossroad"):
            g = self.last_foe(self.fight(self.game(1, name, style="none")))
            self.left_with(g, 1, medic=6)
            self.steps(g, 8)
            self.assertEqual(g.count(1, "Terran Medic"), 6)
            self.steps(g, 120)
            self.assertEqual(g.result, {1: "Defeat"}, name)
            self.assertEqual(sum(x == g.d.fill(g.d.texts["helpless"]).replace("\n", "\\r\\n") for _t, _m, x in g.said), 1)

    def test_helpless_elsewhere(self):
        """건물이나 목숨으로 지는 맵은 메딕만 남아도 전멸로 지지 않고, 적이 지나가며 판이 이어진다."""
        for name, moved in (("power-plant", lambda g: g.result == {1: "Defeat"}), ("island-strait", lambda g: g.value(8, "round") == 2)):
            g = self.last_foe(self.fight(self.game(1, name, style="none")))
            g.think = lambda _me: None
            self.left_with(g, 1, medic=6)
            g.remove([u for u in g.units[1] if u.kind == g.d.mage["unit"]])
            until = g.time + 240
            while g.time < until and not moved(g):
                g.step()
            self.assertTrue(moved(g), (name, g.time, g.value(8, "round"), g.result))

    def test_only_a_hiding_mage_left(self):
        """마법사는 공격을 못 한다. 혼자 구석에 숨어 있어도 판이 끝난다."""
        for name in ("caster",):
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
        self.sweep(g)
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
        g = Game(design(extra_triggers=more), self.ground(), 3).run()
        self.assertEqual([m for _t, m, x in g.said if "보너스" in x], [1, 2, 3])
        self.assertTrue(g.result)
        with self.assertRaises(RecipeError):
            Game(design(extra_triggers=more.replace("@round@", "@rond@")), self.ground(), 1)


class Choices(Fixture):
    """rules 와 rounds 에서 고르는 것이 트리거로 정말 되는지."""

    def play(self, change, name="caster", heads=2, style="none", **more):
        data = source(name)
        change(data)
        d = design(data, name)
        self.ground(name)
        return Game(d, Ground(self.lands[name][0], d), heads, style, **more)          # 적이 가는 곳이 달라지면 길도 다시 구한다

    def to_fight(self, g):
        while not g.units[8]:
            g.step()
        return g

    def steps(self, g, seconds):
        until = g.time + seconds
        while g.time < until and not g.result:
            g.step()
        return g

    def test_every_mix_ends(self):
        """뽑는 법, 마법, 지는 길, 끝나는 때를 섞어도 어느 자리에서든 시작해서 끝난다. 도중에 한 명이 나가도 그렇다."""
        def goal(d):
            d["rules"].update(lose="lives", lives=6)
            d["places"]["goal"] = [48, 112, 5, 4]
        def core(d):
            d["rules"].update(lose="core", core={"unit": "Protoss Nexus", "name": "제단", "hp": 700})
            d["texts"]["forces"].insert(1, "제단")
            d["places"]["core"] = [48, 112]
        def auto(d):
            d["rules"].update(draw="auto", hand=1, free_spell=False)
        def choose(d):
            d["rules"].update(pick="choose", free_spell=False)
            d["spells"] = [{**s, "price": 6} for s in d["spells"][:3]]
        def keep(d):
            d["rules"].update(keep=True)
            d["rounds"][1]["picks"], d["rounds"][2]["picks"] = 0, 2
        def timed(d):
            d["rules"].update(end="time", minutes=3, loop=2)
        fits = {"lives": {"lives": "남은 목숨 {left}"}}
        for picks in ((goal, auto), (core, choose), (keep, timed, auto), (goal, keep, choose), (core, timed)):
            def change(d, picks=picks):
                d["rounds"] = d["rounds"][:5]
                d["texts"].update(fits["lives"])
                d["texts"]["objectives"] += " {rounds}{seats}" + ("{lives}" if goal in picks else "") + ("{core}" if core in picks else "") + ("{minutes}" if timed in picks else "") \
                    + ("{spells}" if choose in picks else "")
                for f in picks:
                    f(d)
                if choose in picks or auto in picks:
                    d["texts"]["objectives"] = re.sub(r"\{(cast_key|swap_key)\}|" + (r"\{(buy_key|price)\}" if choose in picks else "$^"), "", d["texts"]["objectives"])
            for more in ({"seats": {3}}, {"seats": {1, 2, 4}, "leave": {1: 30}}):
                g = self.play(change, style="spam", **more)
                g.run(limit=1500)
                self.assertTrue(g.seats <= set(g.result), ([f.__name__ for f in picks], more, g.time, g.value(8, "round")))

    def test_two_places_at_once(self):
        """after 0 인 무리는 앞 무리와 같은 때에 다른 문에서 나오고, 보스는 적은 무리에 나온다."""
        def change(d):
            d["rounds"][0] = {"waves": [{"foes": {"biter": 5}, "gate": 1}, {"foes": {"shade": 3}, "gate": 2, "after": 0}, {"foes": {"chief": 1}, "gate": 1, "after": 6}]}
        g = self.to_fight(self.play(change, heads=1))
        self.assertEqual({(u.kind, u.gate) for u in g.units[8]}, {("Devouring One (Zergling)", 0), ("Hunter Killer (Hydralisk)", 1)})
        self.steps(g, 5)
        self.assertEqual(g.count(8, "Fenix (Dragoon)"), 0)
        self.steps(g, 2)
        self.assertEqual(g.count(8, "Fenix (Dragoon)"), 1)

    def test_keep(self):
        """부대를 남기는 맵이면 살아남은 유닛이 다음 라운드에도 있고 마법사는 한 명이다."""
        for keep in (False, True):
            g = self.to_fight(self.play(lambda d: d["rules"].update(keep=keep), heads=1))
            mine = {u for u in g.units[1] if u.spec["men"] and u.kind != g.d.mage["unit"]}
            g.deaths[8, g.trig.slot("left")] = 0
            self.sweep(g)
            while g.value(8, "round") == 1:
                g.step()
            self.steps(g, 1)
            self.assertEqual(bool(mine & set(g.units[1])), keep)
            self.assertEqual(g.count(1, g.d.mage["unit"]), 1)

    def at_shop(self, number, ore):
        """마법사가 상점 비콘에 서 있는 판. 스스로 움직이지 않는다."""
        g = Game(design(name="island-strait"), self.ground("island-strait"), 1, "none")
        g.walk_rooms = lambda *_a: None
        while g.value(8, "phase") != 1 or not g.count(1, g.d.mage["unit"]):
            g.step()
        self.steps(g, 1)
        mage = next(u for u in g.units[1] if u.kind == g.d.mage["unit"])
        g.ore[1], (mage.x, mage.y) = ore, g.middle(f"shop{number}")
        g.said = []
        return g, mage

    def test_shop(self):
        """모자라면 글도 없이 그대로 두고, 서 있는 동안 돈이 모이면 바로 사진다. 사면 모이는 곳으로 돌아가 한 번 올릴 때 하나만 사진다."""
        g, mage = self.at_shop(1, 10)
        where = mage.x, mage.y
        self.steps(g, 3)
        self.assertEqual((g.value(1, "picks"), g.ore[1], g.said, (mage.x, mage.y)), (1, 10, [], where))
        g.ore[1] += 90
        self.steps(g, 3)
        self.assertEqual((g.value(1, "picks"), g.ore[1]), (2, 76))
        self.assertIn(mage, g.find(1, mage.kind, "hall"))
        mage.x, mage.y = where                    # 다시 올리면 하나 더
        self.steps(g, 3)
        self.assertEqual((g.value(1, "picks"), g.ore[1]), (3, 52))
        self.assertEqual(sum("샀습니다" in x for _t, _m, x in g.said), 2)
        g, _mage = self.at_shop(2, 30)
        was = g.value(8, "lives")
        self.steps(g, 2)
        self.assertEqual((g.value(8, "lives"), g.ore[1]), (was + 1, 18))
        self.assertFalse([x for _t, _m, x in g.said if "남은 목숨" in x])
        self.assertIn("부대 하나 더 24원", recipe.shown_names(design(name="island-strait")).values())

    def test_lives_and_reward(self):
        """새면 적은 만큼 목숨이 깎이고 다 없어지면 진다. 상금은 잡은 적마다 모두가 받는다."""
        data = source("island-strait")
        data["foes"]["mate"]["reward"] = 4
        g = self.to_fight(Game(design(data, "island-strait"), self.ground("island-strait"), 2, "none"))
        boss = g.d.foes["mate"]
        was = g.value(8, "lives")
        g.spawn(boss["unit"], 8, *g.middle("goal"))
        self.steps(g, .5)
        self.assertEqual(g.value(8, "lives"), was - boss["lives"])
        self.assertTrue(any("남은 목숨" in x for _t, _m, x in g.said))
        g.ore[1] = g.ore[2] = 0
        g.spawn(boss["unit"], 8, *g.ground.posts[0])
        g.remove([g.units[8][-1]], dead=True)
        self.steps(g, .5)
        self.assertEqual((g.ore[1], g.ore[2]), (boss["reward"],) * 2)
        g.deaths[8, g.trig.slot("lives")] = 1
        g.spawn(boss["unit"], 8, *g.middle("goal"))
        self.steps(g, 1)
        self.assertEqual(set(g.result.values()), {"Defeat"})

    def test_core_and_time(self):
        """발전기가 부서지면 부대가 있어도 지고, 시간까지 버티면 싸우는 중이어도 이긴다. 라운드는 loop 로 돌아간다."""
        g = self.to_fight(Game(design(name="power-plant"), self.ground("power-plant"), 2, "none"))
        g.remove(list(g.units[7]))
        self.steps(g, 1)
        self.assertEqual(set(g.result.values()), {"Defeat"})
        g, rounds = Game(design(name="power-plant"), self.ground("power-plant"), 1, "none"), []
        while not g.result:
            for u in g.units[7]:
                u.hp = u.max_hp
            for u in g.units[8]:
                u.hp = 1
            g.step()
            rounds.append(g.value(8, "round"))
        self.assertEqual(g.result, {1: "Victory"})
        self.assertAlmostEqual(g.time, g.d.rules["minutes"] * 60, delta=5)
        self.assertEqual(max(rounds), 12)
        self.assertIn(8, rounds[rounds.index(12):])

    def test_new_effects(self):
        """무적은 쓴 사람이 나가도 풀리고, 체력 깎기는 적은 만큼만 남기고, 고철은 돈이 된다."""
        g = self.to_fight(Game(design(name="power-plant"), self.ground("power-plant"), 2, "none"))
        for u in [u for p in (1, 2, 8) for u in g.units[p]]:
            u.hp = u.max_hp = 1e6
        def cast(me, spell):
            g.deaths[me, g.trig.slot("now")] = [s["id"] for s in g.d.spells].index(spell) + 1
            g.deaths[me, g.trig.slot("cast")] = 1
            g.step()
            g.step()
        cast(2, "steel")
        self.assertTrue(any(u.safe for p in (1, 2) for u in g.units[p]))
        g.leave = {2: g.time}
        self.steps(g, 4)
        self.assertFalse(any(u.safe for u in g.units[1]))
        mage = next(u for u in g.units[1] if u.kind == g.d.mage["unit"])
        g.spawn("Zerg Ultralisk", 8, mage.x, mage.y)
        cast(1, "acid")
        self.assertAlmostEqual(g.units[8][-1].hp / g.units[8][-1].max_hp, .4, delta=.1)
        g.ore[1] = 0
        cast(1, "dud")
        self.assertGreaterEqual(g.ore[1], 7)

    def test_flyers(self):
        """하늘을 나는 적은 물을 건너 곧장 오고, 하늘을 못 때리는 부대는 못 잡는다."""
        g = self.to_fight(Game(design(name="island-strait"), self.ground("island-strait"), 1, "none"))
        self.sweep(g)
        g.remove([u for u in g.units[1] if u.spec["speed"]])
        g.deaths[8, g.trig.slot("left")] = 0
        x, y = g.ground.posts[0]
        for kind, dies in (("Terran Firebat", False), ("Terran Goliath", True)):
            g.spawn("Zerg Mutalisk", 8, x, y)
            bat = g.units[8][-1]
            for _ in range(5):
                g.spawn(kind, 1, x, y)
            for _ in range(16):
                g.battle()
            self.assertEqual(bat.hp <= 0, dies, kind)
            g.remove(list(g.units[1]) + list(g.units[8]))

    def test_what_people_ask(self):
        """사용자가 할 법한 말 열 가지. 코드를 고치지 않고 설계만으로 된다."""
        def no_boss(d):
            for r in d["rounds"]:
                r.pop("boss", None)
        def both_sides(d):
            d["rounds"] = [{"waves": [{"foes": r["foes"], "gate": 1}, {"foes": r["foes"], "gate": 2, "after": 0}]} for r in d["rounds"]]
        def short(d):
            d["rounds"], d["difficulty"]["minutes"] = d["rounds"][:12], [6, 10]
        def boss_only(d):
            d["rounds"] = [{"waves": [{"foes": {"chief": 1 + i // 3}, "gate": 1 + i % 2}]} for i in range(9)] + [{"waves": [{"foes": {"queen": 2}}]}]
        def big_first(d):
            d["rounds"] = [{"foes": {"giant": 2}, "waves": 2}, *d["rounds"][:9]]
        def brutal(d):
            d["difficulty"]["level"] = "brutal"
            for f in d["foes"].values():
                f["hp"] = round(f["hp"] * 1.4)
        def no_rooms(d):
            d["rules"].update(draw="auto")
            d["rules"].pop("draw_time")
            d["texts"]["round"] = "\x03{round}라운드\x02: \x06{foes}\x02"
        def at_once(d):
            d["rules"].update(hand=1, free_spell=False)
            d["texts"]["objectives"] = re.sub(r"\{(cast|swap)_key\}", "", d["texts"]["objectives"])
        def endure(d):
            d["rules"].update(end="time", minutes=10, loop=20)
            d["texts"]["objectives"] += " \x07{minutes}분을 버티면\x02 이깁니다."
        def jackpot(d):
            d["squads"]["beasts"] = {"name": "대박! 토라스크", "weight": 1, "units": {"Zerg Ultralisk": 6}}
            d["places"]["rooms"][1]["pens"][0]["squads"].append("beasts")
        for ask in (no_boss, both_sides, short, boss_only, big_first, brutal, no_rooms, at_once, endure, jackpot):
            g = self.play(ask, heads=2, style="spam")
            self.steps(g, 150)
            self.assertTrue(g.value(8, "round") >= 1 and (g.units[8] or g.said), ask.__name__)

    def test_tiles(self):
        """타일로 깐 벽은 새지 않고, 틀린 지형 이름과 벽이 없는 타일셋은 거절한다."""
        d = design(name="power-plant")
        with tempfile.TemporaryDirectory() as tmp:
            cli, grid = recipe.make_land(d, os.path.join(tmp, "a.scx"))
            self.assertEqual(quality.look_at_ground(cli, d, grid, quiet), [])
            field = quality.flood(grid, (48 * 4, 62 * 4))
            towers = [quality.flood(grid, ((x + 5) * 4, (y + 6) * 4)) for x, y in d.places["towers"]]
        self.assertFalse(any(field & area for area in towers))
        for spec, word in (({"floor": [("없는 땅", {(0, 0)})]}, "없는 지형"), ({"floor": [("Asphalt", {(0, 0)})], "wall": True}, "벽으로 쓸")):
            e = design(name="power-plant")
            e.tiles = lambda s=spec: s
            if "wall" in spec:
                e.map = {**e.map, "tileset": 1, "base": "Platform"}
                spec["floor"] = [("Platform", {(0, 0)})]
            with tempfile.TemporaryDirectory() as tmp, self.assertRaises(RecipeError) as err:
                recipe.make_land(e, os.path.join(tmp, "a.scx"))
            self.assertIn(word, str(err.exception))


class Original(Fixture):
    """배운 맵의 방식이 기본값인지, 그 규칙이 트리거로 되는지."""

    def game(self, name="dusk-camp", seats=(1, 2), change=None, style="none"):
        data = source(name)
        (change or (lambda d: None))(data)
        d = design(data, name)
        self.ground(name)
        return Game(d, Ground(self.lands[name][0], d), style=style, seats=set(seats))

    def until(self, g, test, limit=300):
        end = g.time + limit
        while not test() and g.time < end and not g.result:
            g.step()
        self.assertTrue(test(), (g.time, g.value(8, "phase"), g.result))
        return g

    def fight(self, g):
        return self.until(g, lambda: bool(g.units[8]))

    def test_defaults(self):
        """아무것도 안 적으면 배운 맵의 방식이 나온다."""
        data = source("dusk-camp")
        for key in ("draw", "magic", "late", "start", "see_foes", "keep", "picks", "lose", "end", "per_kill", "round_minerals"):
            data["rules"].pop(key, None)
        d = design(data, "dusk-camp")
        self.assertTrue(d.buy)
        self.assertEqual({k: d.rules[k] for k in ("draw", "late", "start", "see_foes", "keep", "lose", "per_kill", "round_minerals")},
                         {"draw": "rooms", "late": "none", "start": "timer", "see_foes": True, "keep": False, "lose": "wipe", "per_kill": 1, "round_minerals": 0})
        self.assertEqual(recipe.Triggers(d).text(), recipe.Triggers(design(name="dusk-camp")).text())
        for name in ("dusk-camp", "oasis-crossroad"):
            self.assertTrue(design(name=name).buy, name)

    def test_picker_vanishes(self):
        """우리에 들어가면 고른 유닛은 사라지고 부대만 진지에 나온다."""
        g = self.fight(self.game())
        for me in (1, 2):
            self.assertEqual(g.count(me, g.d.mage["unit"]), 0)
            self.assertGreater(g.count(me, "Men"), 0)
        self.assertEqual(len(g.d.places["rooms"]), 4)

    def test_waits_for_the_clock(self):
        """다 골라도 시간까지 기다린다. ready 를 고르면 바로 시작한다."""
        for start, low, high in (("timer", 32, 50), ("ready", 5, 30)):
            g = self.fight(self.game(change=lambda d, s=start: d["rules"].update(start=s)))
            self.assertTrue(low < g.time < high, (start, g.time))

    def test_every_seat_is_used(self):
        """사람 자리는 가능한 만큼 다 쓴다. 안 적으면 가장 많은 인원이고, 줄이려면 까닭을 적어야 한다."""
        for name in EXAMPLES:
            d, most = design(name=name), 6 if name == "power-plant" else 7
            self.assertEqual(len(d.seats), most, name)
            data = source(name)
            del data["seats"]
            self.assertEqual(len(design(data, name).seats), most, name)
            self.assertLessEqual({owner for _u, _x, _y, owner, _s in d.units()}, {*d.seats, 7, 8, 12}, name)
            data["seats"] = most + 1
            with self.assertRaises(RecipeError):
                design(data, name)
        def four(d):
            d["seats"], d["places"]["towers"] = 4, d["places"]["towers"][:4]
        self.refused(four, "bend.seats", "dusk-camp")
        data = source("dusk-camp")
        four(data)
        data["bend"] = {"seats": "넷이서만 할 맵이라고 했다"}
        self.assertEqual(len(design(data, "dusk-camp").seats), 4)

    def test_slots_in_the_map(self):
        """저장한 맵에서 사람 자리가 다 열려 있고, 남는 자리가 없고, 사람마다 시작 자리와 마법 건물이 있다."""
        for name, humans in (("dusk-camp", 7), ("power-plant", 6)):
            with tempfile.TemporaryDirectory() as tmp:
                out = os.path.join(tmp, "a.scx")
                recipe.build(design(name=name), out, check=False, tell=quiet)
                _texts, table = strings(out)
                triggers = scmap.Cli(out).trigger_text()
            self.assertEqual(list(table["OWNR"][:8]), [6] * humans + [5] * (8 - humans), name)
            self.assertEqual(len(set(table["FORC"][:humans])), 1)
            placed = [struct.unpack_from("<H", table["UNIT"], o + 8)[0:1] + (table["UNIT"][o + 16] + 1,) for o in range(0, len(table["UNIT"]), 36)]
            for p in range(1, 9):
                self.assertEqual(placed.count((214, p)), 1, (name, p))
            tower = design(name=name).ids[design(name=name).tower["unit"]]
            self.assertEqual([placed.count((tower, p)) for p in range(1, humans + 1)], [1] * humans)
            for word in ("Player 9", "Player 10", "Player 11", "Player 12"):
                self.assertNotIn(f'"{word}"', triggers)

    def test_full_room(self):
        """가득 찬 방에서 아무 자리의 사람이 나가도 끝까지 간다. 유닛 수는 게임 한도(1700)에 한참 못 미친다."""
        for name in EXAMPLES:
            g = self.game(name, design(name=name).seats, style="spam")
            still = len(g.d.units())
            most, g.leave = 0, {1: 40, len(g.d.seats): 90}
            while g.time < 240 and not (g.seats and g.seats <= set(g.result)):
                g.step()
                most = max(most, sum(len(u) for u in g.units.values()) + len(g.props))
            self.assertTrue(g.result or g.value(8, "round") > 1, name)
            self.assertEqual(g.value(8, "heads") if not g.result else len(g.d.seats) - 2, len(g.d.seats) - 2, name)
            self.assertLess(most + still, 1000, name)

    def test_doors_say_what_comes(self):
        """고르기 전에 우리마다 나올 수 있는 부대가 글로 나온다. 방 없이 고르는 맵도 그렇다."""
        for name in ("dusk-camp", "island-strait"):
            g = self.game(name)
            self.until(g, lambda: g.value(1, "pen") > 0)
            n = g.value(1, "pen") - 1
            squads = [g.d.squads[s]["name"] for s in g.d.pens[n][2]["squads"]]
            self.assertTrue(any(all(s in x for s in squads) and g.d.pens[n][2]["name"] in x for _t, m, x in g.said if m == 1), name)

    def test_late_means_no_squad(self):
        """못 고르면 그 라운드는 부대가 없다. 모두 그러면 진다. 한 명이라도 골랐으면 이어진다."""
        for lazy, ends in (({1}, False), ({1, 2}, True)):
            g = self.game()
            walk = g.walk_rooms
            g.walk_rooms = lambda me, mage, lazy=lazy: me in lazy or walk(me, mage)
            self.until(g, lambda: g.value(8, "phase") == 2)
            g.step()
            self.assertEqual([g.count(me, "Men") > 0 for me in (1, 2)], [me not in lazy for me in (1, 2)])
            for _ in range(8):
                g.step()
            self.assertEqual(set(g.result.values()) == {"Defeat"}, ends)

    def test_bought_magic_hits_fixed_places(self):
        """사면 산 유닛은 사라지고, 정해진 자리의 적은 보스까지 다 죽고, 자리 밖은 그대로다. 우리 편은 안 다친다. 모두에게 알린다."""
        g = self.fight(self.game())
        self.sweep(g)
        spell = g.d.spells[0]
        x, y = spell["at"][1][:2]
        for kind in ("biter", "chief"):
            g.spawn(g.d.foes[kind]["unit"], 8, x, y)
        g.spawn(g.d.foes["biter"]["unit"], 8, x + 15, y)
        for u in [u for p in (1, 2, 8) for u in g.units[p]]:
            u.hp = u.max_hp = 1e6
            u.spec = {**u.spec, "speed": 0} if u.owner == 8 else u.spec
        mine = len(g.units[1])
        g.think = lambda _me: None
        unit = g.d.buttons["pick1"][0]
        g.spawn(unit, 1, *[v + 3 for v in g.d.places["towers"][0]])
        for _ in range(12):
            g.step()
        self.assertEqual([round(u.x - x) for u in g.units[8]], [15])
        self.assertEqual(len(g.units[1]), mine)
        said = {m for _t, m, s in g.said if spell["name"] in s and "빨강" in s}
        self.assertEqual(said, {1, 2})

    def test_button_unit_in_a_squad_is_not_a_button(self):
        """질럿이 부대로 나와도 마법으로 세지 않는다. 마법 건물 둘레에서 나온 것만 마법이다."""
        g = self.fight(self.game())
        before = dict(g.cast)
        for _ in range(3):
            g.spawn("Protoss Zealot", 1, *g.ground.camp)
        for _ in range(8):
            g.step()
        self.assertEqual(g.cast, before)
        self.assertEqual(g.count(1, "Protoss Zealot") >= 3, True)

    def test_sweep_and_follow(self):
        """차례로 떨어지는 마법은 앞자리부터, 따라다니는 마법은 적이 있는 곳에 떨어진다."""
        g = self.fight(self.game())
        self.sweep(g)
        g.think = lambda _me: None
        foe, spells = g.d.foes["biter"]["unit"], g.d.spells
        def cast(n):
            g.spawn(g.d.buttons[f"pick{n}"][0], 1, *[v + 3 for v in g.d.places["towers"][0]])
        def dummy(x, y):
            g.spawn(foe, 8, x, y)
            u = g.units[8][-1]
            u.spec, u.hp = {**u.spec, "speed": 0, "shot": 0}, 1e6
            return u
        first, last = dummy(*spells[2]["at"][0][:2]), dummy(*spells[2]["at"][-1][:2])
        cast(3)
        self.until(g, lambda: first not in g.units[8], 15)
        self.assertIn(last, g.units[8])
        self.until(g, lambda: last not in g.units[8], 15)
        far = dummy(20, 62)
        cast(2)
        self.until(g, lambda: far not in g.units[8], 15)

    def test_same_magic_waits_its_turn(self):
        """돌고 있는 마법을 또 사면 끝난 다음에 나간다. 돈만 날리지 않는다."""
        g = self.fight(self.game())
        g.think = lambda _me: None
        for u in [u for p in (1, 2, 8) for u in g.units[p]]:
            u.hp = u.max_hp = 1e6
            u.spec = {**u.spec, "speed": 0}
        for _ in range(3):
            g.spawn(g.d.buttons["pick1"][0], 1, *[v + 3 for v in g.d.places["towers"][0]])
            for _ in range(4):
                g.step()
        until = g.time + 40
        while g.time < until:
            g.step()
        self.assertEqual(g.cast[g.d.spells[0]["id"]], 3)

    def test_things_to_build(self):
        """일꾼이 나오는 맵이면 벙커, 파일런, 캐논, 핵만 만들 수 있고 값이 맞다. 건물은 라운드가 바뀌어도 남는다."""
        d = design(name="dusk-camp")
        with tempfile.TemporaryDirectory() as tmp:
            out, chk = os.path.join(tmp, "a.scx"), os.path.join(tmp, "a.chk")
            recipe.build(d, out, check=False, tell=quiet)
            _texts, table = strings(out)
            triggers = scmap.Cli(out).trigger_text()
        able = {STATS[str(i)]["name"] for i in range(228) if table["PUNI"][228 * 12 + i]}
        self.assertEqual(able, {"Terran Bunker", "Protoss Photon Cannon", "Protoss Pylon", "Nuclear Missile"} | {b[0] for b in d.buttons.values()})
        cost = {STATS[str(i)]["name"]: struct.unpack_from("<H", table["UNIx"], 228 * 10 + i * 2)[0] for i in range(228)}
        self.assertEqual([cost[u] for u in ("Terran Bunker", "Protoss Photon Cannon", "Protoss Pylon", "Nuclear Missile")], [d.rules["build"]["bunker"], d.rules["build"]["cannon"], d.rules["build"]["pylon"], 0])
        self.assertEqual([cost[b[0]] for b in d.buttons.values()], [s["price"] for s in d.spells])
        placed = [STATS[str(u)]["name"] for u, _x, _y, owner, _s in d.units() if owner == 1]
        for name in ("Terran Nuclear Silo", "Terran Barracks", "Protoss Forge"):
            self.assertIn(name, placed)
        self.assertFalse(re.search(r'Remove Unit(?: At Location)?\("Player [1-4]", "(?:Buildings|Any unit)", All', triggers))
        g = self.fight(self.game())
        g.spawn("Terran Bunker", 1, *g.ground.camp)
        g.deaths[8, g.trig.slot("left")] = 0
        self.sweep(g)
        self.until(g, lambda: g.value(8, "round") == 2)
        g.step()
        self.assertEqual(g.count(1, "Terran Bunker"), 1)

    def test_enough_supply(self):
        """가장 많이 먹는 부대가 나와도 마법 유닛과 핵을 살 인구가 남는다."""
        for name in EXAMPLES:
            d = design(name=name)
            placed = [STATS[str(u)]["name"] for u, _x, _y, owner, _s in d.units() if owner == 1]
            have = placed.count("Protoss Pylon") * 16
            eat = max(sum(STATS[str(d.ids[u])]["supply"] * n for u, n in s["units"].items() if 60 <= d.ids[u] <= 88) for s in d.squads.values())
            self.assertGreaterEqual(have, eat + max(STATS[str(d.ids[b[0]])]["supply"] for b in d.buttons.values()), name)

    def last_stand(self, *kinds):
        """첫 라운드의 마지막 적 하나와 이 유닛들만 남은 판."""
        g = self.fight(self.game(seats=(1,)))
        self.sweep(g)
        g.remove([u for u in g.units[1] if u.spec["speed"]])
        g.deaths[8, g.trig.slot("left")] = 0
        g.think = lambda _me: None
        for kind in kinds:
            g.spawn(kind, 1, *g.ground.camp)
            g.units[1][-1].hp = g.units[1][-1].max_hp = 1e6
        g.spawn(g.d.foes["brute"]["unit"], 8, *g.ground.posts[0])
        return g

    def wait(self, g, seconds):
        until = g.time + seconds
        while g.time < until and not g.result:
            g.step()
        return g

    def test_casters_are_never_removed(self):
        """하이 템플러와 베슬은 마나가 차면 이길 수 있으니 치우지 않는다. 함께 있는 메딕도 남는다. 배운 맵에도 그런 규칙이 없다."""
        for kind in ("Protoss High Templar", "Terran Science Vessel"):
            g = self.wait(self.last_stand(kind, "Terran Medic"), 200)
            self.assertEqual((g.count(1, kind), g.count(1, "Terran Medic"), g.result), (1, 1, {}), kind)
        text = recipe.Triggers(design(name="dusk-camp")).text()
        self.assertNotIn('Kill Unit("Current Player", "Protoss High Templar")', text)
        self.assertNotIn('Kill Unit("Current Player", "Terran Science Vessel")', text)
        g = self.last_stand("Protoss High Templar").run()          # 모의는 스톰을 못 쏘니 그만두고 무엇 때문인지 남긴다
        self.assertEqual((g.stuck, g.value(8, "round"), g.result), (["Protoss High Templar"], 1, {}))

    def test_cannon_keeps_medics(self):
        """캐논이 있으면 아직 싸우는 것이라 메딕을 치우지 않는다. 캐논이 부서지면 센다. 빈 벙커는 싸우지 못하니 세지 않는다."""
        g = self.wait(self.last_stand("Terran Medic", "Protoss Photon Cannon"), 90)
        self.assertEqual((g.count(1, "Terran Medic"), g.result), (1, {}))
        g.remove([u for u in g.units[1] if u.kind == "Protoss Photon Cannon"])
        self.assertEqual(self.wait(g, 60).result, {1: "Defeat"})
        self.assertEqual(self.wait(self.last_stand("Terran Medic", "Terran Bunker"), 60).result, {1: "Defeat"})

    def test_bad_designs(self):
        for change, word in ((lambda d: d["spells"][0].pop("at"), "at 에"), (lambda d: d["spells"][0].pop("price"), "price"), (lambda d: d["rules"].pop("build"), "rules.build"),
                             (lambda d: d["rules"].update(hand=2), "caster"), (lambda d: d["spells"][1].pop("size"), "size"), (lambda d: d["rules"].update(magic="free"), "rules.magic"),
                             (lambda d: d["texts"].update(cast="마법!"), "who"), (lambda d: d["squads"]["rifles"]["units"].update({"Ursadon (Ice World Critter)": 1}), "크리터")):
            self.refused(change, word, "dusk-camp")


class FreeUnits(Fixture):
    """유닛과 건물을 이름 목록으로 막지 않는다. 게임이 못 쓰는 것과 놀이가 안 되는 것만 거절한다."""

    def hive(self):
        """마법은 해처리에서 사고 진지는 드론이 짓는 설계. 공용 표에만 있는 유닛이 적과 부대로 나온다."""
        d = source("dusk-camp")
        d["tower"] = {"unit": "해처리", "sells": ["저글링", "히드라", "뮤탈", "울트라"]}
        d["rules"]["build"] = {"크립 콜로니": 3, "성큰": 2, "스포어": 2, "seconds": 8}
        d["squads"]["builders"]["units"] = {"Zerg Drone": 4, "Zerg Hydralisk": 3}
        d["squads"]["probes"]["units"] = {"Hyperion (Battlecruiser)": 1, "Terran Marine": 4}
        d["foes"]["brute"]["unit"] = "Alexei Stukov (Ghost)"
        d["texts"]["objectives"] = d["texts"]["objectives"].split("\\x03[진지]")[0] + "\\x03[진지]\\x02 드론은 {builds}에 짓습니다."
        return d

    def make(self, data, name):
        """맵을 만들고 저장본을 다시 읽는다: 미리 놓은 것, 만들 수 있는 것, 값, 트리거."""
        d = design(data, name)
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "a.scx")
            recipe.build(d, out, check=False, tell=quiet)
            texts, table = strings(out)
            triggers = scmap.Cli(out).trigger_text()
        rows = [struct.unpack_from("<IHHHHHHBB", table["UNIT"], at) for at in range(0, len(table["UNIT"]), 36)]
        placed = [(STATS[str(r[3])]["name"], r[7] + 1) for r in rows]
        able = {STATS[str(i)]["name"] for i in range(228) if table["PUNI"][228 * 12 + i]}
        cost = {STATS[str(i)]["name"]: struct.unpack_from("<H", table["UNIx"], 228 * 10 + i * 2)[0] for i in range(228)}
        return d, placed, able, cost, triggers, texts

    def test_zerg_tower_and_drones(self):
        d, placed, able, cost, triggers, texts = self.make(self.hive(), "dusk-camp")
        builds = {"Zerg Creep Colony": 3, "Zerg Sunken Colony": 2, "Zerg Spore Colony": 2}
        sells = ["Zerg Zergling", "Zerg Hydralisk", "Zerg Mutalisk", "Zerg Ultralisk"]
        self.assertEqual(able, {*builds, *sells, "Nuclear Missile"})
        self.assertEqual({u: cost[u] for u in builds}, builds)
        self.assertEqual([cost[u] for u in sells], [s["price"] for s in d.spells])
        for seat in d.seats:
            mine = [u for u, owner in placed if owner == seat]
            for house in ("Zerg Hatchery", "Zerg Spawning Pool", "Zerg Hydralisk Den", "Zerg Spire", "Zerg Ultralisk Cavern", "Zerg Evolution Chamber"):
                self.assertEqual(mine.count(house), 1, house)
            self.assertFalse({"Protoss Pylon", "Protoss Gateway", "Protoss Forge", "Terran Barracks"} & set(mine))
            need = max(sum(STATS[str(d.ids[u])]["supply"] * n for u, n in s["units"].items() if u.startswith("Zerg")) for s in d.squads.values())
            self.assertGreaterEqual(mine.count("Zerg Overlord") * 16, need + STATS[str(d.ids["Zerg Ultralisk"])]["supply"])
        self.assertEqual(placed.count(("Zerg Creep Colony", 12)), 1)          # 드론이 지을 크립
        for unit in ("Alexei Stukov (Ghost)", "Hyperion (Battlecruiser)", "Zerg Drone"):
            self.assertRegex(triggers, rf'Create Unit\("[^"]+", "{re.escape(unit)}"')
        self.assertNotIn('Create Unit("Player 8", "Infested Duran"', triggers)
        self.assertIn('Move Unit("Player 1", "Zerg Overlord", All, "field", "lot1")', triggers.replace("Current Player", "Player 1"))
        self.assertTrue(any("성큰 2원" in t for t in texts))

    def test_zerg_spells_work(self):
        """해처리에서 산 것도 마법이 되고, 성큰은 메딕을 지키고, 오버로드는 싸움터에 숨지 못한다."""
        d = design(self.hive(), "dusk-camp")
        g = Game(d, self.ground("dusk-camp"), seats=(1,))
        self.assertIn("Zerg Sunken Colony", d.guards())
        self.assertEqual(d.guards(air=True), ["Zerg Spore Colony"])
        x, y = g.ground.camp
        g.spawn("Zerg Overlord", 1, x, y)
        g.step()
        self.assertEqual(len([u for u in g.find(1, "Zerg Overlord", "field")]), 0)
        for n, (name, (unit, _key, _need)) in enumerate(d.buttons.items()):
            left, top = d.places["towers"][0]
            g.spawn(unit, 1, left + 2, top + 5)
            for _ in range(8):
                g.step()
            self.assertEqual(g.cast[d.spells[n]["id"]], 1, name)

    def test_terran_tower(self):
        data = source("oasis-crossroad")
        data["tower"] = "배럭"
        data["squads"]["forge"]["units"] = {"Terran SCV": 2, "Magellan (Science Vessel)": 1, "Terran Firebat": 3}
        data["rules"]["build"] = {"bunker": 10, "터렛": 5}
        data["texts"]["objectives"] = data["texts"]["objectives"].split("SCV는")[0] + "SCV는 {builds}에 짓습니다."
        d, placed, able, _cost, _triggers, _texts = self.make(data, "oasis-crossroad")
        mine = [u for u, owner in placed if owner == 1]
        self.assertEqual([mine.count(u) for u in ("Terran Barracks", "Terran Academy", "Terran Engineering Bay", "Terran Nuclear Silo", "Protoss Pylon")], [1, 1, 1, 1, 0])
        self.assertGreater(mine.count("Terran Supply Depot"), 0)
        self.assertEqual(able, {"Terran Marine", "Terran Firebat", "Terran Medic", "Terran Bunker", "Terran Missile Turret", "Nuclear Missile"})

    def test_picker_and_boss(self):
        """고르는 유닛, 보스, 소환도 공용 표의 유닛으로 바꿀 수 있다. 무장은 캐리어처럼 인터셉터에 있어도 읽는다."""
        data = source()
        data["tower"] = "스타게이트"
        data["mage"]["unit"] = "Magellan (Science Vessel)"
        boss = next(f for f, r in data["foes"].items() if r["class"] == "boss")
        data["foes"][boss]["unit"] = "Gantrithor (Carrier)"
        d, placed, _able, _cost, triggers, _texts = self.make(data, "caster")
        self.assertIn(("Protoss Stargate", 1), placed)
        self.assertRegex(triggers, r'Create Unit\("[^"]+", "Magellan \(Science Vessel\)"')
        self.assertRegex(triggers, r'Modify Unit Hanger Count\("Player 8", "Gantrithor \(Carrier\)"')
        spec = d.details("Gantrithor (Carrier)")
        self.assertTrue(spec["shot"] > 0 and spec["up_shot"] > 0 and spec["speed"] > 0 and spec["reach"] > 5, spec)
        self.assertTrue(any("Gantrithor" in n and "탄" in n for n in d.notes()))

    def test_old_names_mean_the_same(self):
        """예전 이름과 뜻으로 적은 이름이 같은 맵이 된다."""
        old, new = source("dusk-camp"), source("dusk-camp")
        new["tower"] = "Protoss Gateway"
        new["rules"]["build"] = {"벙커": 12, "Protoss Photon Cannon": 4, "파일런": 10, "seconds": 8}
        a, b = design(old, "dusk-camp"), design(new, "dusk-camp")
        self.assertEqual((a.units(), recipe.definitions(a), recipe.Triggers(a).text(), a.values()), (b.units(), recipe.definitions(b), recipe.Triggers(b).text(), b.values()))

    def test_game_says_no(self):
        """게임이 못 만들거나 놀이가 안 되는 것만 까닭과 함께 거절한다."""
        def foe(unit):
            return lambda d: d["foes"]["brute"].update(unit=unit)

        def squad(unit, n=1, alone=False):
            return lambda d: d["squads"]["rifles"].update(units={unit: n} if alone else {"Terran Marine": 3, unit: n})
        for change, word in ((foe("Raszagal (Corsair)"), "트리거로 만들 수 없"), (foe("Goliath Turret"), "튕기"), (foe("Zerg Larva"), "트리거로"), (foe("Zerg Sunken Colony"), "걸어오지 못"),
                             (squad("Spider Mine"), "마인"), (squad("Young Chrysalis"), "싸우는 유닛도 건물도"), (squad("Terran Missile Turret", 2, True), "건물만"),
                             (squad("Kakaru (Twilight Critter)"), "크리터"), (squad("없는 유닛"), "모르는 유닛"),
                             (lambda d: d.update(tower="Terran Engineering Bay"), "tower"), (lambda d: d.update(tower={"unit": "팩토리", "sells": ["Terran Siege Tank (Tank Mode)"]}), "부속 건물"),
                             (lambda d: d.update(tower="스타포트"), "1개까지"), (lambda d: d["rules"]["build"].update({"Zerg Hatchery": 3}), "지을 수 있는 건물"),
                             (lambda d: d["rules"]["build"].update({"성큰": 3}), "크립 콜로니")):
            self.refused(change, word, "dusk-camp")
        fine = source("dusk-camp")
        fine["squads"]["rifles"]["units"]["Terran Missile Turret"] = 1          # 건물도 유닛과 함께면 된다
        design(fine, "dusk-camp")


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
        data["foes"]["spear"] = {"name": "큰 창잡이", "unit": "Terran Siege Tank (Siege Mode)", "class": "mid", "hp": 60, "armor": 0, "damage": 7}
        with self.assertRaises(RecipeError):
            design(data)
        data["foes"]["spear"]["unit"] = "Protoss Dragoon"      # 마법 버튼과 같은 유닛도 적으로 쓸 수 있다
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
        d = design()
        whole = d.terrain()
        d.terrain = lambda: [(n, {c for c in cells if not 72 <= c[1] <= 88}) for n, cells in whole if n != "Water"]
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(RecipeError):
                recipe.build(d, os.path.join(tmp, "a.scx"), check=False, tell=quiet, draft=True)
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
        self.assertFalse([u for u in g.props if u.kind == g.d.slow["sign"] and g.box["field"][1] <= u.y])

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
        self.sweep(g)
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
                self.sweep(g)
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
