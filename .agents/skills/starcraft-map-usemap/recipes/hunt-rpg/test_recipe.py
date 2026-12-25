"""hunt-rpg 레시피 검사. 원본 맵 없이 돈다.

    export SPLASH_CLI=... SC_INSTALL=...
    python3 test_recipe.py            # 모두
    python3 test_recipe.py Play       # 트리거를 돌려 보는 검사만 (맵을 만들지 않음)
    python3 test_recipe.py Maps       # 맵을 만들어 보는 검사만
"""
from __future__ import annotations

import copy
import json
import os
import re
import tempfile
import unittest

import balance
import recipe
import terrain
from recipe import ALIVE, HUNT, LAST, NO_PARTY, NO_SHIP, NO_TIME, OUT, SYS, WON
import scmap

GAME, THEME = recipe.data("game.json"), recipe.data("theme.json")
STATS = recipe.unit_stats()
EXAMPLES = os.path.join(recipe.HERE, "examples")


def example(name):
    with open(os.path.join(EXAMPLES, name), encoding="utf-8") as f:
        return f.read()


THINGS = json.loads(example("supply.json"))


def fifth_zone():
    """구역·적·보스·보상·물결을 목록에 하나씩 더한 판과 글."""
    game, theme = copy.deepcopy(GAME), copy.deepcopy(THEME)
    game["foes"]["firebat"] = {"unit": "Terran Firebat", "hp": 90, "armor": 2, "damage": 10, "pay": 40}
    game["bosses"]["burner"] = {"unit": "Gui Montag (Firebat)", "hp": 1500, "armor": 3, "damage": 16, "pay": 300}
    game["zones"].append({"id": "south", "at": [20, 84], "radius": 8, "floor": "Sand Dunes", "foe": "firebat",
                          "pack": 2, "camps": [[25, 82], [17, 80]], "respawn": 20, "lair": [17, 87],
                          "boss": "burner", "part": "Khalis Crystal", "reward": {"kind": "time", "value": 60}})
    game["roads"].append([[48, 76], [34, 80], [20, 84]])
    game["final"]["waves"].append({"left": 12, "gate": "north", "foe": "firebat", "count": 3})
    theme["zones"]["south"] = {"name": "남서쪽 굴", "part": "예비 전선", "wall": "", "hint": "{foe|이} 나옵니다."}
    return game, theme


def plain(game):
    game = copy.deepcopy(game)
    cast = recipe.check(game, STATS)
    recipe.adapt(game, cast)
    return game, cast


class World:
    """트리거 글을 읽어 그대로 돌리는 작은 해석기. 위치는 이름의 모음으로만 다룬다."""

    def __init__(self, game, theme, players, extra=""):
        self.game, self.cast = plain(game)
        self.slot = recipe.slots(self.game)
        text = recipe.triggers(self.game, theme, self.cast, self.slot, extra)
        self.men = {s["unit"] for s in recipe.roles(game).values()}
        self.now, self.clock, self.elapsed = 0, 0, 0.0
        self.deaths, self.score, self.ore = {}, {}, {}
        self.units = [[7, self.game["ship"]["unit"], {"home"}]]
        for z in game["zones"]:
            if "wall" in z:
                self.units.append([8, z["wall"]["unit"], {f"wall {z['id']}"}])
        self.seen, self.ended, self.gone, self.board, self.hurt = {p: [] for p in players}, {}, set(), "", True
        self.rules = {p: [] for p in range(1, 9)}
        for block in text.split(scmap.TRIGGER_SEP):
            head, rest = block.strip().split("){\nConditions:\n", 1)
            cond, act = rest.split("\nActions:\n")
            rule = [self.calls(cond), self.calls(act.rstrip("}")), set()]
            for who in re.findall(r"Player (\d)", head):
                self.rules[int(who)].append(rule)
        self.players = players

    @staticmethod
    def calls(text):
        out = []
        for line in text.splitlines():
            if line.strip():
                m = re.match(r"\s*([\w ]+)\((.*)\);$", line)
                args = [a[1:-1] if a.startswith('"') else a
                        for a in re.findall(r'"(?:\\.|[^"\\])*"|[^,\s][^,]*', m[2])]
                out.append((m[1], args))
        return out

    def who(self, name, me):
        return me if name == "Current Player" else int(name.split()[-1])

    def find(self, owner, unit, where="Anywhere"):
        return [u for u in self.units if u[0] == owner and (where == "Anywhere" or where in u[2])
                and (unit == "Any unit" or u[1] == unit or unit == "Men" and u[1] in self.men)]

    def holds(self, me, name, a):
        if name == "Always":
            return True
        if name in ("Countdown Timer", "Elapsed Time"):
            how, want, have = a[0], a[1], self.clock if name[0] == "C" else self.elapsed
        elif name == "Deaths":
            how, want, have = a[2], a[3], self.deaths.get((self.who(a[0], me), a[1]), 0)
        elif name == "Command":
            how, want, have = a[2], a[3], len(self.find(self.who(a[0], me), a[1]))
        elif name == "Bring":
            how, want, have = a[3], a[4], len(self.find(self.who(a[0], me), a[1], a[2]))
        elif name == "Accumulate":
            how, want, have = a[1], a[2], self.ore.get(self.who(a[0], me), 0)
        elif name == "Score":
            how, want, have = a[2], a[3], self.score.get(self.who(a[0], me), 0)
        else:
            raise AssertionError(f"모르는 조건 {name}")
        want = int(want)
        return {"At least": have >= want, "At most": have <= want, "Exactly": have == want}[how]

    @staticmethod
    def shift(table, key, how, n):
        old = table.get(key, 0)
        table[key] = n if how == "Set To" else old + n if how == "Add" else max(0, old - n)

    def act(self, me, name, a):
        if name == "Set Deaths":
            self.shift(self.deaths, (self.who(a[0], me), a[1]), a[2], int(a[3]))
        elif name == "Set Resources":
            self.shift(self.ore, self.who(a[0], me), a[1], int(a[2]))
        elif name == "Set Score":
            self.shift(self.score, self.who(a[0], me), a[1], int(a[2]))
        elif name == "Create Unit":
            for _ in range(int(a[2])):
                self.units.append([self.who(a[0], me), a[1], {a[3]}])
        elif name in ("Remove Unit", "Remove Unit At Location"):
            for u in self.find(self.who(a[0], me), a[1]):
                self.units.remove(u)
        elif name == "Set Countdown Timer":
            self.clock = int(a[1]) if a[0] == "Set To" else self.clock + int(a[1])
        elif name == "Display Text Message":
            self.seen[me].append(a[1])
        elif name == "Leader Board Kills":
            self.board = a[0]
        elif name == "Set Invincibility":
            self.hurt = a[3] == "disable"
        elif name in ("Victory", "Defeat"):
            self.ended.setdefault(me, name)
        elif name not in ("Preserve Trigger", "Run AI Script", "Set Alliance Status", "Center View", "Minimap Ping",
                          "Set Mission Objectives", "Leaderboard Computer Players", "Order", "Wait",
                          "Modify Unit Hit Points", "Modify Unit Shield Points"):
            raise AssertionError(f"모르는 동작 {name}")

    def step(self, seconds=0.0):
        for _ in range(max(1, round(seconds * recipe.CPS))):
            for p in [q for q in self.players if q not in self.gone] + [7, 8]:
                for rule in self.rules[p]:
                    if p in rule[2] or not all(self.holds(p, *c) for c in rule[0]):
                        continue
                    if ("Preserve Trigger", []) not in rule[1]:
                        rule[2].add(p)
                    for a in rule[1]:
                        self.act(p, *a)
            self.now += 1
            if self.now % 8 == 0:              # 0.67초마다 한 칸
                self.elapsed += 1
                self.clock = max(0, self.clock - 1)
        return self

    # 놀이하는 손
    def our(self, key):
        return self.deaths.get((8, self.slot[key]), 0)

    def my(self, p, key):
        return self.deaths.get((p, self.slot[key]), 0)

    def move(self, p, *where):
        for u in self.find(p, "Men"):
            u[2] = set(where)

    def kill(self, p, unit, where="Anywhere"):
        victim = self.find(8, unit, where)[0]
        self.units.remove(victim)
        self.deaths[8, unit] = self.deaths.get((8, unit), 0) + 1
        self.score[p] = self.score.get(p, 0) + recipe.by_name(STATS)[unit]["destroy_score"]

    def die(self, p):
        for u in self.find(p, "Men"):
            self.units.remove(u)

    def take(self, p, z):
        self.kill(p, self.game["bosses"][z["boss"]]["unit"])
        self.step().move(p, f"lair {z['id']}", f"zone {z['id']}")
        self.step(.2)

    def give(self, p):
        self.move(p, "home")
        self.step(.2)

    def said(self, p, key, theme=THEME):
        """그 글의 고정된 부분이 화면에 나왔는가."""
        bits = [recipe.esc(b) for b in re.split(r"\{[^}]*\}", theme[key]) if len(b.strip()) > 3]
        return any(all(b in line for b in bits) for line in self.seen[p])


class Play(unittest.TestCase):
    def play(self, players=(1,), game=GAME, theme=THEME, extra=""):
        return World(game, theme, list(players), extra).step(3)

    def finish(self, w, p=1):
        for z in w.game["zones"]:
            w.take(p, z)
            w.give(p)
        w.step(.3)

    def test_alone_from_start_to_escape(self):
        w = self.play()
        self.assertEqual((w.our("phase"), w.our("lives"), w.my(1, "state")), (HUNT, GAME["lives"][0], ALIVE))
        for n, z in enumerate(GAME["zones"], 1):
            w.take(1, z)
            self.assertEqual(w.our(f"part {z['id']}"), 2)
            w.give(1)
            self.assertEqual((w.our(f"part {z['id']}"), w.our("done")), (3, n))
        w.step(.3)
        self.assertEqual((w.our("phase"), w.hurt), (LAST, True))
        w.step(GAME["final"]["seconds"] + 4)
        self.assertEqual(w.our("phase"), WON)
        w.step(recipe.READ + 1)
        self.assertEqual(w.ended, {1: "Victory"})
        self.assertTrue(w.said(1, "won"))

    def test_rewards(self):
        w = self.play()
        lives, ore = w.our("lives"), None
        for z in GAME["zones"]:
            w.take(1, z)
            ore = w.ore[1]
            w.give(1)
            w.step(.2)
            kind, value = z["reward"]["kind"], z["reward"]["value"]
            if kind == "lives":
                self.assertEqual(w.our("lives"), lives + value)
            elif kind == "cash":
                self.assertEqual(w.ore[1], ore + value)
            elif kind == "pay":
                self.assertEqual(w.our("boost"), value)

    def test_pay_goes_mostly_to_the_hunter(self):
        w = self.play((1, 2))
        w.step(GAME["zones"][0]["respawn"] + 3)
        spec = GAME["foes"][GAME["zones"][0]["foe"]]
        w.kill(1, spec["unit"])
        w.step()
        part = round(spec["pay"] * GAME["share"] / 100)
        self.assertEqual((w.ore[1], w.ore[2], w.score[1]), (spec["pay"], part, 0))

    def test_camps_fill_to_the_head_count_and_stop(self):
        for players in ((1,), (1, 2, 3)):
            w = self.play(players)
            w.step(max(z["respawn"] for z in GAME["zones"]) + 40)
            for z in GAME["zones"]:
                have = len(w.find(8, GAME["foes"][z["foe"]]["unit"]))
                self.assertEqual(have, z["pack"] * len(players) * len(z["camps"]), z["id"])

    def test_no_respawn_next_to_a_player(self):
        w = self.play()
        z = GAME["zones"][0]
        foe = GAME["foes"][z["foe"]]["unit"]
        w.step(5).move(1, *[f"camp {z['id']} {i} near" for i in range(1, len(z["camps"]) + 1)])
        while w.find(8, foe):
            w.kill(1, foe)
        w.step(z["respawn"] + 20)
        self.assertEqual(w.find(8, foe), [])                  # 옆에 있으면 안 나온다
        w.move(1, "home")
        w.step(2)
        self.assertTrue(w.find(8, foe))                       # 비켜 주면 나온다

    def test_bodies_in_order_and_with_money(self):
        w = self.play()
        for body in GAME["bodies"][1:]:
            w.move(1, f"pad {body['id']}")
            w.step(.3)
        self.assertEqual(w.my(1, "body"), 1)                  # 돈이 없으면 그대로
        self.assertTrue(w.said(1, "poor"))
        w.ore[1] = 9000
        w.step(6)
        last = GAME["bodies"][-1]
        w.move(1, f"pad {last['id']}")
        w.step(.3)
        self.assertEqual(w.my(1, "body"), 1)                  # 첫 몸에서 마지막 몸으로 못 건너뛴다
        self.assertTrue(w.said(1, "too_early"))
        for k in (2, len(GAME["bodies"])):
            body = GAME["bodies"][k - 1]
            before = w.ore[1]
            w.move(1, f"pad {body['id']}")
            w.step(2)
            self.assertEqual((w.my(1, "body"), before - w.ore[1]), (k, body["price"]))
            self.assertEqual([u[1] for u in w.find(1, "Men")], [body["unit"]])
        self.assertEqual(w.my(1, "state"), ALIVE)

    def test_death_drops_part_and_uses_shared_lives(self):
        w, z = self.play((1, 2)), GAME["zones"][0]
        lives = w.our("lives")
        w.take(1, z)
        w.die(1)
        w.step(.2)
        self.assertEqual((w.our(f"part {z['id']}"), w.our("lives")), (1, lives - 1))
        w.step(GAME["respawn"] + 2)
        self.assertEqual((w.my(1, "state"), len(w.find(1, "Men"))), (ALIVE, 1))
        w.move(2, f"lair {z['id']}")
        w.step(.2)
        w.give(2)
        self.assertEqual(w.our(f"part {z['id']}"), 3)

    def test_blocked_spawn_does_not_cost_a_life(self):
        w = self.play()
        w.die(1)
        w.step(GAME["respawn"] + .2)
        lives = w.our("lives")
        w.die(1)                                              # 만들자마자 자리가 막힌 것과 같다
        w.step(3)
        self.assertEqual((w.our("lives"), len(w.find(1, "Men"))), (lives, 1))

    def test_everyone_dead_loses(self):
        w = self.play((1, 2))
        w.deaths[8, w.slot["lives"]] = 0
        w.die(1)
        w.step(.3)
        self.assertEqual((w.my(1, "state"), w.our("phase")), (OUT, HUNT))
        w.die(2)
        w.step(.3)
        self.assertEqual(w.our("phase"), NO_PARTY)
        w.step(recipe.READ + 1)
        self.assertEqual(w.ended, {1: "Defeat", 2: "Defeat"})

    def test_time_and_ship_lose_with_their_own_words(self):
        w = self.play()
        w.clock = 0
        w.step(.3)
        self.assertEqual(w.our("phase"), NO_TIME)
        self.assertTrue(w.said(1, "lost_time"))
        w = self.play()
        self.finish(w)
        w.units.remove(w.find(7, GAME["ship"]["unit"])[0])
        w.step(.3)
        self.assertEqual(w.our("phase"), NO_SHIP)
        self.assertTrue(w.said(1, "lost_ship"))

    def test_leaver_returns_the_part_and_frees_the_seat(self):
        w, z = self.play((1, 2)), GAME["zones"][1]
        w.take(2, z)
        w.gone.add(2)
        w.step(5)
        self.assertEqual((w.our(f"part {z['id']}"), w.my(2, "state"), w.our("alive")), (1, 0, 1))
        w.gone.add(1)
        w.step(5)
        self.assertEqual(w.our("phase"), NO_PARTY)

    def test_waves_scale_with_people(self):
        for players in ((1,), (1, 2, 3, 4)):
            w = self.play(players)
            self.finish(w)
            w.step(GAME["final"]["seconds"] - 3)
            want = sum(max(1, round(x["count"] * GAME["final"]["crowd"][len(players) - 1])) for x in GAME["final"]["waves"])
            self.assertEqual(len(w.find(8, "Men")), want)

    def test_board_and_wall_text(self):
        w = self.play()
        want = recipe.fill(THEME["board"], parts=len(GAME["zones"]), done=0, lives=GAME["lives"][0])
        self.assertEqual(w.board, want)
        wall = next(z for z in GAME["zones"] if "wall" in z)
        w.units = [u for u in w.units if u[1] != wall["wall"]["unit"]]
        w.step(.2)
        self.assertTrue(w.said(1, "wall_open"))

    def test_one_more_of_everything(self):
        game, theme = fifth_zone()
        w = self.play((1,), game, theme)
        self.finish(w)
        self.assertEqual((w.our("done"), w.our("phase")), (5, LAST))
        w.step(game["final"]["seconds"] + 3)
        self.assertEqual(w.our("phase"), WON)

    def test_extra_triggers_keep_the_game(self):
        w = self.play(extra=example("supply.txt"))
        w.move(1, "supply")
        w.step(1)
        self.assertEqual(w.ore[1], 200)                       # 한 번만 준다
        self.finish(w)
        w.step(GAME["final"]["seconds"] + 3)
        self.assertEqual(w.our("phase"), WON)


class Rules(unittest.TestCase):
    def bad(self, change, word):
        game = copy.deepcopy(GAME)
        change(game)
        with self.assertRaises(ValueError) as e:
            recipe.check(game, STATS)
        self.assertIn(word, str(e.exception))

    def test_units_that_break_the_game_are_refused(self):
        swap = lambda pair: (lambda g: g.update(recipe.swap_units(g, [pair])))
        self.bad(swap("ling=Protoss Dark Templar"), "쓸 수 없습니다")
        self.bad(swap("ling=히드라"), "같은 유닛")
        self.bad(swap("novice=마린"), "업그레이드가 다릅니다")

    def test_same_kill_score_is_refused(self):
        rows = recipe.by_name(STATS)
        a, b = "Terran Marine", "Devouring One (Zergling)"
        self.assertEqual(rows[a]["destroy_score"], rows[b]["destroy_score"])
        self.bad(lambda g: g.update(recipe.swap_units(g, [f"ling={a}"])), "점수")

    def test_first_upgrade_price_is_what_is_written(self):
        def cheap(g):
            g["upgrades"][0]["price"] = 50
        self.bad(cheap, "세 배")

    def test_particles(self):
        self.assertEqual(recipe.fill("{a|이} {b|이} {a|으로} {c|으로}", a="질럿", b="히드라", c="저글링들"),
                         "질럿이 히드라가 질럿으로 저글링들로")

    def test_theme_lines_are_short_and_complete(self):
        def walk(v):
            if isinstance(v, dict):
                for x in v.values():
                    yield from walk(x)
            elif isinstance(v, list):
                for x in v:
                    yield from walk(x)
            else:
                yield v
        for text in walk(THEME):
            self.assertNotRegex(text, r"[을를이가은는]\([을를이가은는]\)")
            for line in text.split("\n"):
                self.assertLessEqual(len(line), 50, line)

    def test_one_habit_does_not_win(self):
        """공격만·방어만·쉬운 구역만으로는 시간이 모자라고, 섞어 키우면 이긴다."""
        for heads in (1, 4):
            won = {row["plan"]: row["won"] for row in balance.table(GAME, recipe.by_name(STATS), 1, (heads,))}
            for habit in ("공격만", "방어만", "몸 안 바꿈", "서쪽에서만 벌기"):
                self.assertEqual(won[habit], 0, (habit, heads))
            self.assertGreaterEqual(won["서쪽 먼저"] + won["동쪽 먼저"], 1, heads)


class Maps(unittest.TestCase):
    """실제 맵을 만들어 본다. SC_INSTALL 이 있어야 한다."""

    def make(self, game, theme, extra="", things=None):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = os.path.join(folder.name, "x.scx")
        info = recipe.build(path, game, theme, STATS, extra, things)
        cli = scmap.Cli(path)
        self.assertIn("통과", cli.run("roundtrip", path))
        return path, cli, info

    def test_every_word_comes_from_the_theme(self):
        mark = lambda v: ({k: mark(x) for k, x in v.items()} if isinstance(v, dict)
                          else [mark(x) for x in v] if isinstance(v, list)
                          else "\n".join("@" + ln if ln else ln for ln in v.split("\n")))
        theme = mark(THEME)
        theme["names"].update({role: "@" + recipe.data("units.json")[s["unit"]][0]
                               for role, s in recipe.roles(GAME).items()})
        _, cli, info = self.make(GAME, theme)
        lines = re.findall(r"^\s*\d+\s+(.*)$", cli.run("string", "list", cli.path), re.M)
        self.assertGreater(sum(bool(re.search("[가-힣]", ln)) for ln in lines), 60)
        for line in lines:
            for part in re.split(r"\\r\\n|\\n|<[0-9A-F]{2}>", line):
                if re.search("[가-힣]", part):
                    self.assertIn("@", part, f"테마 밖의 글: {line}")
        self.assertFalse([u for u in info["slots"].values() if u in {x["type_name"] for x in cli.units()}])

    def test_list_grows_with_extra_triggers(self):
        game, theme = fifth_zone()
        _, cli, info = self.make(game, theme, example("supply.txt"), THINGS)
        self.assertIn("camp south 2", info["plan"]["boxes"])
        self.assertIn("supply", cli.run("location", "list", cli.path))
        placed = {u["type_name"] for u in cli.units()}
        self.assertNotIn(recipe.spare(game, info["slots"], [u["unit"] for u in THINGS["units"]])[0], placed)

    def test_terran_party(self):
        game = recipe.swap_units(GAME, ["novice=마린", "guard=파이어뱃", "gunner=고스트", "storm=구이 몬태그", "cannon=짐 레이너"])
        _, cli, _ = self.make(game, THEME)
        have = {u["type_name"] for u in cli.units()}
        self.assertIn("Terran Engineering Bay", have)
        self.assertNotIn("Protoss Pylon", have)


if __name__ == "__main__":
    unittest.main()
