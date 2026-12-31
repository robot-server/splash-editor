"""레시피 검사: python3 test_recipe.py [-k 이름]  (SPLASH_CLI, SC_INSTALL 필요)

규칙(Rules), 고르는 규칙(Pieces), 사용자의 말(Wishes), 설계 거절(Refusals), 난이도(Balancing), 만든 맵(Maps) 여섯 묶음이다. 따로 돌리려면 python3 test_recipe.py Rules 처럼 적는다.
"""
import itertools
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
import recipe                                               # noqa: E402
import quality                                              # noqa: E402
from balance import Balance                                 # noqa: E402
from design import LEVELS, ORE, Design, RecipeError, plain, read_json    # noqa: E402
from play import World                                      # noqa: E402
from triggers import AFTER, CYCLE, FIGHT, PREP                      # noqa: E402

HERE = os.path.dirname(os.path.realpath(__file__))
EXAMPLES = {n: os.path.join(HERE, "examples", n) for n in sorted(os.listdir(os.path.join(HERE, "examples")))}
SCRIPTS = os.path.join(HERE, "..", "..", "scripts")
STATS = recipe.unit_table()
MARK = "※"


def source(name="desert-pit"):
    return read_json(os.path.join(EXAMPLES[name], "design.json"))


def design(data=None, name="desert-pit", **more):
    return Design(data or source(name), STATS, folder=EXAMPLES[name], **more)


class Hands(unittest.TestCase):
    """트리거를 돌려 보는 시험이 함께 쓰는 손."""

    def world(self, heads=(1,), name="desert-pit", data=None, cycle=.2, **more):
        w = World(design(data, name), heads, cycle, **more)
        w.run(4)
        return w

    def mine(self, w, seat=1):
        """준비실이나 투기장에 있는 그 사람의 병사(시민은 빼고)."""
        return [u for u in w.find(seat, "Men") if u.kind != w.d.picker["unit"]]

    def leader(self, w):
        return [s for s in range(1, 7) if w.find(s, w.d.picker["unit"])]

    def pick(self, w, place):
        (seat,) = self.leader(w)
        w.put(w.find(seat, w.d.picker["unit"])[0], place)
        w.run(.3)

    def win(self, w, n, kills=True):
        """n 번째 상대를 골라 시간까지 버틴다. 나오는 상대는 1번 자리에 있는 사람이 다 잡는다."""
        self.pick(w, f"foe{n}")
        killer, end = min(w.seats), w.time + w.d.clock(n - 1) * .672 + 9
        while w.time < end and not w.over and (w.var(8, "phase") != PREP or not self.leader(w)):
            w.run(.3, each=(lambda x: x.kill(killer, x.find(8))) if kills else None)
        w.run(.5)

    def said(self, w, key, seat=1):
        """그 사람에게 나온 글 가운데 그 칸의 글이 몇 번인지."""
        shape = re.sub(r"\\\{\w+\\\}", ".*", re.escape(w.d.texts[key].replace("\n", "\\r\\n")))
        return sum(s == seat and re.fullmatch(shape, t, re.S) is not None for _at, s, t in w.said)


class Rules(Hands):
    """맵에 넣는 트리거 글을 돌려 규칙을 본다."""

    def test_start_gives_each_present_player_a_soldier_and_one_leader(self):
        for heads in ((1,), (3,), (2, 5), (1, 2, 3, 4, 5, 6)):
            w = self.world(heads, cycle=CYCLE)      # 맵에 넣는 글 그대로 돌려 본다
            self.assertEqual(self.leader(w), [min(heads)])
            for s in range(1, 7):
                self.assertEqual(len(self.mine(w, s)), w.d.rules["start_soldiers"] if s in heads else 0, (heads, s))
                self.assertEqual(w.ore[s], w.d.rules["start_minerals"] if s in heads else 0)
            self.assertEqual(w.var(8, "phase"), PREP)

    def test_recruit_pays_moves_off_and_stops_at_cap(self):
        w = self.world()
        price, cap = w.d.soldier["price"], w.d.rules["cap"]
        w.ore[1] = price * 20
        for n in range(2, cap + 1):
            w.put(self.mine(w)[0], "recruit")
            w.run(1.5)
            self.assertEqual(len(self.mine(w)), n)
            self.assertFalse(w.find(1, "Men", "recruit"))      # 비콘에 서 있기만 해도 계속 사지는 일이 없다
        left = w.ore[1]
        w.put(self.mine(w)[0], "recruit")
        w.run(2)
        self.assertEqual((len(self.mine(w)), w.ore[1], self.said(w, "recruit_full")), (cap, left, 1))

    def test_recruit_without_money(self):
        w = self.world()
        w.ore[1] = w.d.soldier["price"] - 1
        w.put(self.mine(w)[0], "recruit")
        w.run(2)
        self.assertEqual((len(self.mine(w)), w.ore[1], self.said(w, "poor")), (1, w.d.soldier["price"] - 1, 1))

    def test_every_class_climbs_and_fuses(self):
        for name in EXAMPLES:
            for i, c in enumerate(source(name)["classes"], 1):
                w = self.world(name=name)
                w.ore[1] = 10 ** 6
                w.put(self.mine(w)[0], "recruit")
                w.run(1.5)
                spent = w.d.soldier["price"]
                for t in c["tiers"]:
                    for u in self.mine(w):
                        w.put(u, f"up{i}")
                        w.run(1.5)
                        spent += t["price"]
                    self.assertEqual({u.kind for u in self.mine(w)}, {t["unit"]})
                w.put(self.mine(w)[0], f"up{i}")
                w.run(1.5)
                self.assertEqual(self.said(w, "class_top" if "fuse" in c else "class_end"), 1)
                if "fuse" not in c:
                    self.assertEqual(w.ore[1], 10 ** 6 - spent)
                    continue
                a, b = self.mine(w)
                w.put(a, "fuse1")
                w.put(b, "fuse2")
                w.run(1.5)
                self.assertEqual([u.kind for u in self.mine(w)], [c["fuse"]["unit"]])
                self.assertEqual(w.ore[1], 10 ** 6 - spent - c["fuse"].get("price", 0))

    def test_wrong_soldier_or_two_soldiers_are_sent_back_untouched(self):
        w = self.world()
        w.ore[1] = 10 ** 6
        w.put(self.mine(w)[0], "up1")
        w.run(1.5)
        kind, money = self.mine(w)[0].kind, w.ore[1]
        w.put(self.mine(w)[0], "up2")
        w.run(1.5)
        self.assertEqual((self.mine(w)[0].kind, w.ore[1], self.said(w, "class_other")), (kind, money, 1))
        w.put(self.mine(w)[0], "recruit")
        w.run(1.5)
        for u in self.mine(w):
            w.put(u, "up1")
        money = w.ore[1]
        w.run(1.5)
        self.assertEqual((len(self.mine(w)), w.ore[1], self.said(w, "one_only")), (2, money, 1))
        for u, place in zip(self.mine(w), ("fuse1", "fuse2")):
            w.put(u, place)
        w.run(1.5)
        self.assertEqual((len(self.mine(w)), self.said(w, "fuse_bad")), (2, 1))

    def test_extra_triggers_from_the_notes_work(self):
        with open(os.path.join(HERE, "NOTES.md"), encoding="utf-8") as f:
            more = re.search(r"```text\n(.*?)```", f.read(), re.S)[1]
        w = World(design(extra={"locations": {"tent": [9, 48, 3, 3]}, "units": []}, extra_triggers=more), (1,), .2)
        w.run(4)
        w.ore[1] = 500
        w.put(self.mine(w)[0], "tent")
        w.run(3)
        self.assertEqual((w.ore[1], w.var(8, "again")), (100, w.d.rules["repeats"] + 1))

    def test_heal_mends_all_my_soldiers_only(self):
        w = self.world((1, 2))
        w.ore[1] = 10 ** 4
        w.put(self.mine(w)[0], "recruit")
        w.run(1.5)
        for u in self.mine(w) + self.mine(w, 2):
            u.hp = 10
        w.put(self.mine(w)[0], "heal")
        w.run(.5)
        self.assertEqual(({u.hp for u in self.mine(w)}, {u.hp for u in self.mine(w, 2)}), ({100}, {10}))

    def test_talk_does_not_repeat_while_standing(self):
        w = self.world()
        w.ore[1] = 10 ** 4
        for _ in range(2):
            w.put(self.mine(w)[0], "recruit")
            w.run(1.5)
        w.put(self.mine(w)[0], "up1")
        w.run(1.5)
        places = ["talk1", "talk1", "recruit_talk"]                 # 단계가 다른 병사가 한 가게에, 다른 병사는 다른 가게에 서 있다
        for u, place in zip(self.mine(w), places):
            x0, y0, x1, y1 = w.box[place]
            u.x, u.y = x0 + 5, y1 - 5
        w.run(1)
        n = len(w.said)
        w.run(20)
        self.assertEqual(len(w.said), n)

    def test_round_moves_everyone_spawns_pays_and_returns(self):
        w = self.world((1, 2))
        f, r = w.d.foes[2], w.d.rules
        flags = len(w.find(12, "Flag", "look3"))
        self.pick(w, "foe3")
        self.assertEqual(w.var(8, "phase"), FIGHT)
        self.assertFalse(self.leader(w))
        self.assertTrue(all(w.find(s, "Men", "ring") for s in (1, 2)))
        self.assertEqual(len(w.find(12, "Flag", "look3")), flags)
        w.run(r["ready"] - .6)
        self.assertFalse(w.find(8))
        w.run(1)
        self.assertEqual(len(w.find(8, f["unit"])), f["count"])      # 몇 명이 하든 같은 수가 나온다
        self.assertTrue(all(u.order == "ring" for u in w.find(8)))
        w.kill(2, w.find(8))
        w.run(1)
        self.assertEqual(w.ore[2], r["start_minerals"] + f["count"] * f["reward"])
        self.assertEqual(w.ore[1], r["start_minerals"])
        w.run(r["time"])
        self.assertFalse(w.find(8))
        self.assertEqual((w.var(8, "phase"), w.var(8, "won"), len(w.find(12, "Flag", "look3"))), (PREP, 1, flags - 1))
        self.assertEqual(w.ore[1], r["start_minerals"] + f["bonus"])
        self.assertTrue(all(len(w.find(s, "Men", "prep")) == 1 for s in (1, 2)))
        self.assertEqual(self.leader(w), [1])

    def test_big_kill_counts_are_all_paid(self):
        w = self.world()
        self.pick(w, "foe1")
        w.score[1], before = w.d.score(w.d.foes[0]["unit"]) * 333, w.ore[1]
        w.run(2)
        self.assertEqual(w.ore[1] - before, 333 * w.d.foes[0]["reward"])

    def test_repeats_are_limited(self):
        w = self.world()
        again = w.d.rules["repeats"]
        self.win(w, 1, kills=False)
        self.win(w, 1, kills=False)
        self.assertEqual((w.var(8, "seen1"), w.var(8, "again"), w.var(8, "won")), (2, again - 1, 1))
        self.pick(w, "foe1")                                        # 한 상대에게 재도전은 한 번뿐이다
        self.assertEqual((w.var(8, "phase"), self.said(w, "foe_closed")), (PREP, 1))
        self.assertTrue(w.find(1, w.d.picker["unit"], "pick"))
        for n in range(2, again + 2):
            self.win(w, n, kills=False)
        for n in range(2, again + 1):
            self.win(w, n, kills=False)
        self.assertEqual(w.var(8, "again"), 0)
        self.pick(w, f"foe{again + 1}")                             # 한 번만 이겼어도 재도전을 다 썼으면 못 고른다
        self.assertEqual(w.var(8, "phase"), PREP)

    def test_whole_game_solo_and_full_to_victory(self):
        for name, heads in (("desert-pit", (1,)), ("ice-hall", (4,)), ("desert-pit", tuple(range(1, 7))), ("ice-hall", (1, 2, 3))):
            w = self.world(heads, name)
            seat = min(heads)
            self.pick(w, "boss")
            self.assertEqual((w.var(8, "phase"), self.said(w, "boss_locked", seat)), (PREP, 1))
            for n in range(1, len(w.d.foes) + 1):
                self.win(w, n)
            money = w.d.rules["start_minerals"] + sum(f["bonus"] for f in w.d.foes) + w.d.rules["boss_bonus"]
            self.assertGreater(w.ore[seat], money)
            for s in heads[1:]:
                self.assertEqual(w.ore[s], money)                   # 못 잡은 사람도 보너스는 똑같이 받는다
            self.assertEqual(self.said(w, "boss_open", seat), 1)
            self.pick(w, "boss")
            w.run(w.d.rules["ready"] + 1)
            for b in w.d.bosses:                 # 몇 명이 하든 같은 보스가 하나씩
                self.assertEqual([u.hp for u in w.find(8, b["unit"])], [100])
            self.assertFalse(w.over)
            w.kill(seat, w.find(8)[:-1])
            w.run(2)
            self.assertFalse(w.over)
            w.kill(seat, w.find(8))
            w.run(1)
            self.assertEqual(w.over, dict.fromkeys(heads, "Victory"))

    def test_boss_timeout_is_defeat(self):
        w = self.world()
        for n in range(1, len(w.d.foes) + 1):
            self.win(w, n, kills=False)
        self.pick(w, "boss")
        w.run(w.d.rules["boss_time"] * .672 - 2)
        self.assertFalse(w.over)
        w.run(4)
        self.assertEqual((w.over, self.said(w, "timeout")), ({1: "Defeat"}, 1))

    def test_everyone_dead_is_defeat_but_one_alive_is_not(self):
        w = self.world((1, 2))
        self.pick(w, "foe1")
        w.run(2)
        w.kill(8, self.mine(w, 1))
        w.run(2)
        self.assertFalse(w.over)
        w.kill(8, self.mine(w, 2))
        w.run(1)
        self.assertEqual(w.over, {1: "Defeat", 2: "Defeat"})

    def test_revive_is_limited_and_then_out(self):
        w = self.world((1, 2))
        lives = w.d.rules["revives"]
        for n in range(1, lives + 2):
            self.pick(w, f"foe{n}")
            w.kill(8, self.mine(w, 2))
            w.run(w.d.rules["time"] * .672 + 3)
            self.assertEqual(len(self.mine(w, 2)), int(n <= lives))
        self.assertEqual((self.said(w, "revive", 2), self.said(w, "out", 2)), (lives, 1))
        self.assertFalse(w.over)

    def test_leader_leaving_passes_the_pick_on(self):
        w = self.world((1, 2, 3))
        w.leave(1)
        w.run(4)
        self.assertEqual(self.leader(w), [2])
        self.win(w, 1)
        self.assertEqual((w.var(8, "won"), self.leader(w)), (1, [2]))

    def test_leaving_in_a_fight_does_not_stop_the_game(self):
        w = self.world((1, 2))
        self.pick(w, "foe2")
        w.run(w.d.rules["ready"] + 1)
        w.leave(1)
        w.run(3)
        self.assertFalse(w.find(12, "Men", "arena"))                # 중립으로 남은 병사는 치운다
        w.kill(2, w.find(8))
        self.assertEqual(w.var(8, "heads"), 1)
        w.kill(8, self.mine(w, 2))
        w.run(1)
        self.assertEqual(w.over, {2: "Defeat"})                     # 나간 사람의 병사 때문에 판이 안 끝나는 일이 없다

    def test_values_for_the_whole_game_live_on_the_computer(self):
        """없는 자리에는 Set Deaths 가 안 먹히므로 P8 은 사람 칸을 조건으로 읽지 않는다. 다시 받는 횟수만 그 사람이 있을 때 읽는다."""
        for name in EXAMPLES:
            w = self.world(name=name)
            for owners, when, _do, _keep in w.rows:
                if 8 not in owners:
                    continue
                read = [a for n, a in when if n == "Deaths" and a[0] != "Player 8"]
                self.assertLessEqual({a[1] for a in read}, {w.t.slot("life")})
                for a in read:
                    here = w.t.slot(w.t.seat(a[0]))
                    self.assertIn(["Player 8", here, "At least", 1], [b for n, b in when if n == "Deaths"])

    def test_leaving_at_any_moment_never_stops_the_game(self):
        """고르는 사람이 준비 중, 옮기는 중, 싸우는 중, 이긴 직후, 보스전에 나간다. 남은 사람(앞자리는 빈자리)이 끝까지 간다."""
        def go(name, heads, when, **more):
            w = self.world(heads, name, **more)
            first, rest = min(heads), [h for h in heads if h != min(heads)]
            seat, r = min(rest), w.d.rules
            if when != "prep":
                self.pick(w, "foe1")
                w.run({"go": 0, "fight": r["ready"] + 1, "after": r["time"] * .672 - r["ready"] - 2}.get(when, 0),
                      each=lambda x: x.kill(seat, x.find(8)))
            if when == "after":
                w.run(3, each=lambda x: first in x.seats and x.var(8, "phase") == AFTER and x.leave(first))
            if when != "boss":
                w.leave(first)
            w.run(r["time"] * .672 + 4, each=lambda x: x.kill(seat, x.find(8)))
            for n in range(1, len(w.d.foes) + 1):
                if not w.var(8, f"seen{n}"):
                    self.assertEqual(self.leader(w), [min(w.seats)], (name, when, n))
                    self.win(w, n)
            self.assertEqual(w.var(8, "won"), len(w.d.foes), (name, when))
            self.pick(w, "boss")
            w.run(r["ready"] + 1)
            if when == "boss":
                w.leave(first)
                w.run(3)
            self.assertEqual(w.var(8, "heads"), len(rest))
            self.assertFalse(w.over)
            w.kill(seat, w.find(8))
            w.run(1)
            self.assertEqual(w.over, dict.fromkeys(rest, "Victory"), (name, when))

        for when in ("prep", "go", "fight", "after", "boss"):
            go("ice-hall", (2, 5), when, cycle=.3)
        go("desert-pit", (3, 4, 6), "fight", cycle=.3)
        go("ice-hall", (2, 5), "fight", cycle=.3, neutral_stays=True)       # 중립 유닛이 안 지워져도 판은 끝까지 간다

    def test_everyone_left_in_a_fight_falls_and_the_game_ends(self):
        w = self.world((2, 3, 5))
        self.pick(w, "foe1")
        w.run(3)
        w.leave(3)
        w.run(3)
        for s in (2, 5):
            w.kill(8, self.mine(w, s))
        w.run(1)
        self.assertEqual(w.over, {2: "Defeat", 5: "Defeat"})

    def test_idle_leader_is_overruled_by_the_clock(self):
        w = self.world()
        w.run(w.d.rules["prep_time"] * .672 + 1)
        self.assertEqual((w.var(8, "phase"), w.var(8, "opp"), self.said(w, "auto")), (FIGHT, 1, 1))
        data = source()
        data["rules"]["prep_time"] = 0
        w = self.world(data=data)
        w.run(400)
        self.assertEqual(w.var(8, "phase"), PREP)

    def test_soldiers_left_behind_are_fetched(self):
        """한 번에 다 못 옮긴 병사는 자리가 날 때마다 마저 옮긴다."""
        w = self.world()
        self.pick(w, "foe1")
        w.put(self.mine(w)[0], "yard")
        w.run(.3)
        self.assertTrue(w.find(1, "Men", "ring"))
        w.run(w.d.rules["time"] * .672 + 3)
        w.put(self.mine(w)[0], "ring")
        w.run(.3)
        self.assertTrue(w.find(1, "Men", "prep"))

    def test_no_text_is_baked_into_the_code(self):
        data = source()

        def mark(v):
            return MARK + v if isinstance(v, str) else [mark(x) for x in v] if isinstance(v, list) else v
        data["texts"] = {k: mark(v) for k, v in data["texts"].items()}
        for row in [data["soldier"], data["picker"], *data["foes"], *data["bosses"], *data["classes"], *(t for c in data["classes"] for t in [*c["tiers"], c["fuse"]])]:
            for k in ("name", "tip"):
                if k in row:
                    row[k] = MARK + row[k]
        data["texts"]["description"] = data["texts"]["description"][:80]
        t = recipe.Triggers(design(data))
        for text in re.findall(r'"([^"]*)"', t.text() + t.briefing()):
            if re.search("[가-힣]", text):
                self.assertIn(MARK, text)


class Pieces(Hands):
    """설계로 고르는 규칙마다 트리거가 정말 그렇게 도는지 본다."""

    def made(self, change, heads=(1,), name="ice-hall", **more):
        data = source(name)
        change(data)
        return self.world(heads, name, data, **more)

    @staticmethod
    def no_boss(d):
        for k in ("boss_time", "boss_bonus", "boss_order"):
            d["rules"].pop(k)
        d["bosses"] = []
        for k in ("boss", "boss_gates"):
            d["places"].pop(k)

    @staticmethod
    def no_fuse(d):
        for c in d["classes"]:
            c.pop("fuse")
        d["places"].pop("fuse")
        d["texts"]["class_end"] = "\\x04{from}\\x02 는 끝까지 키웠습니다."

    @staticmethod
    def mixed(d, n, waves, **more):
        for k in ("count", "gap"):
            d["foes"][n].pop(k)
        d["foes"][n].update(waves=waves, **more)

    def test_no_boss_ends_after_enough_wins(self):
        def change(d):
            self.no_boss(d)
            d["rules"]["needs"] = 2
        w = self.made(change, (2, 4))
        self.win(w, 5)
        self.assertFalse(w.over)
        self.win(w, 3)
        self.assertEqual(w.over, {2: "Victory", 4: "Victory"})

    def test_boss_opens_early_and_comes_one_by_one(self):
        def change(d):
            d["rules"].update(needs=2, boss_order="in_turn")
            d["texts"]["boss_next"] = "\\x06{boss}\\x02 등장!"
            d["boss_waves"] = [{"who": d["foes"][0]["name"], "count": 2, "gap": 5}]
        w = self.made(change)
        self.win(w, 1)
        self.pick(w, "boss")
        self.assertEqual(w.var(8, "phase"), PREP)
        self.win(w, 2)
        self.pick(w, "boss")
        for i, b in enumerate(w.d.bosses):
            w.run(w.d.rules["ready"] + 1)
            self.assertEqual([len(w.find(8, x["unit"])) for x in w.d.bosses], [int(k == i) for k in range(3)])
            self.assertTrue(w.find(8, w.d.foes[0]["unit"]))
            self.assertFalse(w.over)
            w.kill(1, w.find(8, b["unit"]))
        w.run(1)
        self.assertEqual((w.over, self.said(w, "boss_next")), ({1: "Victory"}, 2))

    def test_waves_come_when_and_where_they_are_told(self):
        def change(d):
            self.mixed(d, 0, [{"count": 4, "gap": 4, "gates": "turns"}, {"who": d["foes"][4]["name"], "count": 3, "from": 20, "gates": [2]}])
        w, seen = self.made(change), []
        f, other = w.d.foes[0]["unit"], w.d.foes[4]["unit"]
        self.pick(w, "foe1")
        def watch(x):
            for u in x.find(8):
                if not hasattr(u, "seen"):
                    u.seen = True
                    seen.append((round(x.time - began), u.kind, next(g for g in (1, 2, 3) if u in x.find(8, "Any unit", f"gate{g}"))))
        began = w.time
        w.run(30, each=watch)
        first = [(t, g) for t, k, g in seen if k == f][::4]
        self.assertEqual([g for _t, g in first[:4]], [1, 2, 3, 1])
        self.assertTrue(all(3 <= b[0] - a[0] <= 5 for a, b in zip(first, first[1:])))
        big = [(t, g) for t, k, g in seen if k == other]
        self.assertEqual([g for _t, g in big], [2, 2, 2])            # 한 번만, 둘째 문에서
        self.assertAlmostEqual(big[0][0], w.d.rules["ready"] + 20, delta=1)

    def test_clear_goal_ends_when_all_are_dead_and_loses_on_time(self):
        def change(d):
            self.mixed(d, 0, [{"count": 5, "gap": 3, "times": 2}], goal="clear", time=60)
            d["texts"].update(fight_clear="\\x06{foe}\\x02: \\x04{time}초\\x02 안에 다 잡으세요.", late="\\x06시간 안에 다 못 잡았습니다.")
        w = self.made(change)
        self.pick(w, "foe1")
        w.run(6)
        w.kill(1, w.find(8))
        self.assertEqual(w.var(8, "phase"), FIGHT)
        w.run(4)
        self.assertEqual(len(w.find(8)), 5)
        w.kill(1, w.find(8))
        w.run(3)
        self.assertEqual((w.var(8, "phase"), w.var(8, "won"), self.said(w, "fight_clear")), (PREP, 1, 1))
        w = self.made(change)
        self.pick(w, "foe1")
        w.run(60 * .672 + 2)
        self.assertEqual((w.over, self.said(w, "late")), ({1: "Defeat"}, 1))

    def test_hold_ends_early_when_nothing_more_comes(self):
        w = self.made(lambda d: self.mixed(d, 0, [{"count": 5, "gap": 3, "times": 2}]))
        self.pick(w, "foe1")
        w.run(12, each=lambda x: x.kill(1, x.find(8)))
        self.assertEqual((w.var(8, "phase"), w.var(8, "won")), (PREP, 1))

    def test_retries_bring_everyone_back(self):
        def change(d):
            d["rules"].update(retries=2)
            d["texts"]["retry"] = "\\x06졌습니다. \\x02남은 기회 \\x04{left}번"
        w = self.made(change, (1, 3))
        money = w.ore[1]
        for left in (1, 0):
            self.pick(w, "foe2")
            w.run(1)
            w.kill(8, self.mine(w, 1) + self.mine(w, 3))
            w.run(4)
            self.assertFalse(w.over)
            self.assertEqual((w.var(8, "retry"), w.var(8, "won"), w.var(8, "phase"), len(self.mine(w, 1)), len(self.mine(w, 3))), (left, 0, PREP, 1, 1))
        self.assertEqual((w.ore[1], w.var(1, "life"), self.said(w, "retry")), (money, w.d.rules["revives"], 2))
        self.pick(w, "foe2")
        w.run(1)
        w.kill(8, self.mine(w, 1) + self.mine(w, 3))
        w.run(1)
        self.assertEqual(w.over, {1: "Defeat", 3: "Defeat"})

    def test_players_take_turns_choosing(self):
        w = self.made(lambda d: d["rules"].update(chooser="turns"), (2, 3, 5))
        for n, who in enumerate((2, 3, 5, 2), 1):
            self.assertEqual(self.leader(w), [who])
            self.win(w, n)
        self.assertEqual(self.leader(w), [3])
        w.leave(3)                                                  # 고르던 사람이 나가면 다음 사람에게 간다
        w.run(4)
        self.assertEqual(self.leader(w), [5])
        w.leave(2)
        self.win(w, 5)
        self.assertEqual(self.leader(w), [5])                       # 혼자 남으면 계속 혼자 고른다

    def test_even_share_pays_everyone_even_when_mixed(self):
        def change(d):
            d["rules"]["share"] = "even"
            self.mixed(d, 0, [{"count": 6, "gap": 50}, {"who": d["foes"][1]["name"], "count": 2, "gap": 50}])
        w = self.made(change, (1, 2))
        b, before = w.d.foes[1], w.ore[1]
        self.pick(w, "foe1")
        w.run(w.d.rules["ready"] + 1)
        w.kill(2, w.find(8))
        w.run(1)
        self.assertEqual(w.ore[1] - before - w.d.foes[0]["bonus"], 6 * w.d.pay(0) + 2 * w.d.pay(0, 1, b))      # 다 잡아 바로 이겼다
        self.assertEqual(w.ore[1], w.ore[2])
        self.assertGreater(w.d.pay(0, 1, b), w.d.pay(0))
        w = self.made(lambda d: (change(d), d["rules"].update(share="last_hit")), (1, 2))       # 막타면 때린 사람만, 같은 값을 받는다
        self.pick(w, "foe1")
        w.run(w.d.rules["ready"] + 1)
        w.kill(2, w.find(8))
        w.run(1)
        self.assertEqual((w.ore[1] - before - w.d.foes[0]["bonus"], w.ore[2] - w.ore[1]), (0, 6 * w.d.pay(0) + 2 * w.d.pay(0, 1, b)))

    def test_paid_heal_and_hired_soldiers(self):
        def change(d):
            d["rules"]["heal_price"] = 70
            d["hire"], d["places"]["hire"] = [{"who": d["classes"][1]["tiers"][0]["name"], "price": 900}], [[10, 88]]
        w = self.made(change)
        w.ore[1] = 1000
        self.mine(w)[0].hp = 5
        w.put(self.mine(w)[0], "heal")
        w.run(1.5)
        self.assertEqual((w.ore[1], self.mine(w)[0].hp), (930, 100))
        w.put(self.mine(w)[0], "hire1")
        w.run(1.5)
        self.assertEqual((w.ore[1], sorted(u.kind for u in self.mine(w))), (30, sorted([w.d.soldier["unit"], w.d.classes[1]["tiers"][0]["unit"]])))
        w.put(self.mine(w)[0], "heal")
        w.run(1.5)
        self.assertEqual((w.ore[1], self.said(w, "poor")), (30, 1))
        self.assertEqual(w.d.shops()["heal"], {70})

    def test_repeating_again_and_again_pays_less(self):
        def change(d):
            d["rules"].update(repeats=6, repeat_each=3, repeat_pay=[50, 20])
            d["bend"] = {"repeats": "계속 돈벌이하게 해 줘"}
        w = self.made(change)
        full, got = w.d.foes[0]["reward"], []
        self.assertEqual(len(w.find(12, "Flag", "look1")), 4)
        for _ in range(4):
            self.pick(w, "foe1")
            w.run(w.d.rules["ready"] + 1)
            before, n = w.ore[1], len(w.find(8))
            w.kill(1, w.find(8))
            w.run(.6)
            got.append((w.ore[1] - before) / n)
            w.run(w.d.rules["time"] * .672 + 3, each=lambda x: [x.units.remove(u) for u in x.find(8)])
        self.assertEqual(got, [full, full * .5, full * .2, full * .2])
        self.assertFalse(w.find(12, "Flag", "look1"))
        self.pick(w, "foe1")
        self.assertEqual(w.var(8, "phase"), PREP)

    def test_one_long_ladder_without_fusing(self):
        def change(d):
            self.no_fuse(d)
            d["classes"], d["places"]["classes"] = d["classes"][:1], [[40, 68]]
            d["classes"][0]["tiers"] += [{"unit": u, "name": f"{i}단계", "price": 3000 + 100 * i, "hp": 9000, "armor": 9, "damage": 90}
                                         for i, u in enumerate(("Torrasque (Ultralisk)", "Alan Schezar (Goliath)", "Fenix (Dragoon)"), 4)]
        w = self.made(change)
        w.ore[1] = 10 ** 6
        for t in w.d.classes[0]["tiers"]:
            w.put(self.mine(w)[0], "up1")
            w.run(1.5)
            self.assertEqual([u.kind for u in self.mine(w)], [t["unit"]])
        w.put(self.mine(w)[0], "up1")
        w.run(1.5)
        self.assertEqual(self.said(w, "class_end"), 1)

    def test_headcount_scaling_only_when_asked(self):
        def change(d):
            d["rules"]["scale"] = {"count": True, "boss_sets": [1, 1, 2, 2, 2]}
        counts = []
        for how in (lambda d: None, change):
            w = self.made(how, (1, 2, 3))
            self.pick(w, "foe1")
            w.run(w.d.rules["ready"] + 1)
            counts.append(len(w.find(8)))
        self.assertEqual(counts, [w.d.foes[0]["count"], 3 * w.d.foes[0]["count"]])
        self.assertIn("rules.scale", " ".join(w.d.notes))


class Wishes(Hands):
    """사용자가 할 법한 말. 코드를 안 고치고 설계만으로 되는지, 그렇게 만든 규칙으로 끝까지 가는지 본다."""

    def through(self, change, name="ice-hall", heads=(1, 3)):
        """그 설계로 처음부터 이길 때까지 간다."""
        data = source(name)
        change(data)
        w = self.world(heads, name, data)
        for n in range(1, w.d.needs() + 1):
            self.win(w, n)
            self.assertEqual(w.var(8, "won"), n)
        if w.d.bosses:
            self.pick(w, "boss")
            w.run(60, each=lambda x: x.kill(heads[0], x.find(8)))
        self.assertEqual(w.over, dict.fromkeys(heads, "Victory"))
        return w

    def test_examples_can_be_finished(self):
        for name in EXAMPLES:
            self.through(lambda d: None, name, (2, 4))

    def test_no_boss_and_short(self):
        def change(d):
            Pieces.no_boss(d)
            d["rules"].update(needs=4, minutes=[8, 12])
        self.assertLess(self.through(change).time, 60 * 7)

    def test_from_two_sides(self):
        def change(d):
            for f in d["foes"]:
                f["gates"] = [1, 2]
        w = self.world((1,), "ice-hall", (lambda d: (change(d), d)[1])(source("ice-hall")))
        self.pick(w, "foe4")
        w.run(w.d.rules["ready"] + 1)
        self.assertEqual([bool(w.find(8, "Men", f"gate{g}")) for g in (1, 2, 3)], [True, True, False])
        self.through(change)

    def test_mixed_crowd_with_a_chief_at_the_end(self):
        def change(d):
            Pieces.mixed(d, 2, [{"who": d["foes"][0]["name"], "count": 6, "gap": 2}, {"count": 3, "gap": 4}, {"who": "대장", "from": 40}])
            d["minions"] = [{"unit": "Tassadar (Templar)", "name": "대장", "hp": 900, "armor": 5, "damage": 30}]
        self.through(change)

    def test_one_huge_boss(self):
        def change(d):
            d["bosses"], d["places"]["boss_gates"] = d["bosses"][:1], d["places"]["boss_gates"][:1]
        self.through(change)

    def test_a_flock_of_mutalisks(self):
        def change(d):
            d["foes"][5]["unit"] = "Zerg Mutalisk"
        self.assertIn("돌격대", " ".join(self.through(change).d.notes))           # 못 때리는 갈래를 알려 준다

    def test_keep_farming_like_the_original(self):
        def change(d):
            d["rules"].update(repeats=30, repeat_each=5)
            d["bend"] = {"repeats": "원본처럼 계속 돈벌이하게 해 줘", "mindless": "쉽게 벌어도 돼"}
        self.through(change)

    def test_every_difficulty_and_party_is_taken(self):
        for level in LEVELS:
            for party in (1, 5):
                data = source("ice-hall")
                data["rules"].update(difficulty=level, party=party)
                self.assertEqual(Balance(design(data, "ice-hall")).party, party)

    def test_whole_map_lit_only_with_a_reason(self):
        def change(d):
            d["places"]["reveal"], d["bend"] = "all", {"reveal": "다 보이게 해 줘"}
        few, many = (sum(u == d.ids["Map Revealer"] for u, *_ in d.units()) for d in (design(name="ice-hall"), self.through(change).d))
        self.assertLess(few, many)


class Refusals(unittest.TestCase):
    """망친 설계는 까닭과 함께 거절한다."""

    def refuse(self, change, *words, name="desert-pit"):
        data = source(name)
        change(data)
        with self.assertRaises(RecipeError) as e:
            design(data, name)
        for w in words:
            self.assertIn(w, str(e.exception))

    def test_lists_and_rules(self):
        def many(d):
            d["foes"], d["places"]["foes"] = d["foes"][:2], d["places"]["foes"][:2]
            d["rules"].update(repeats=9, time=10, prep_time=20, scale={"foe_hp": [100]}, party=9, difficulty="매움", minutes=20)
        self.refuse(many, "2개", "rules.repeats", "rules.time", "prep_time", "foe_hp", "rules.party", "difficulty", "minutes")
        self.refuse(lambda d: d.pop("bosses"), "bosses")
        self.refuse(lambda d: d.update(options={"x": 1}), "모르는 칸", "options")
        self.refuse(lambda d: d["foes"][0].update(tiem=30), "모르는 칸", "tiem")
        self.refuse(lambda d: d["map"].update(width=100), "표준")
        self.refuse(lambda d: d.update(bend={"easy": "쉽게"}), "bend.easy")
        self.refuse(lambda d: d.update(bend={"repeats": ""}), "bend.repeats")
        self.refuse(lambda d: d["places"].update(reveal="all"), "bend.reveal")
        self.refuse(lambda d: d["places"].pop("reveal"), "places.reveal")

    def test_copies_are_refused(self):
        """글과 유닛 이름만 바꾸거나 뒤집은 것도 베낀 것이다. 예시끼리는 안 닮았다."""
        for name in EXAMPLES:
            self.assertEqual(quality.copied(Design(os.path.join(EXAMPLES[name], "design.json"), STATS)), [], name)
        said = " ".join(quality.copied(design()))
        for word in ("자리 100%", "유닛 100%", "글 100%"):
            self.assertIn(word, said)
        data = source()
        for k, v in data["places"].items():      # 좌우로 뒤집는다
            for at in v if v and isinstance(v[0], list) else [v]:
                if isinstance(at[0], (int, float)):
                    at[0] = 128 - at[0]
        self.assertRegex(" ".join(quality.copied(design(data))), "자리 (9|10)")
        data["bend"] = {"similar": "저번 거랑 똑같이 해 줘"}
        self.assertEqual(quality.copied(design(data)), [])

    def test_bend_lifts_what_the_user_asked_for(self):
        data = source()
        data["rules"]["repeats"] = 9
        data["places"]["reveal"] = "all"
        data["soldier"]["hp"] = 60
        data["bend"] = {"repeats": "계속 돈벌이하게 해 줘", "reveal": "다 보이게 해 줘", "frail": "마린은 약하게 해 줘"}
        self.assertEqual(design(data).rules["repeats"], 9)

    def test_waves(self):
        def foe(**change):
            return lambda d: d["foes"][3].update(change)
        self.refuse(foe(waves=[{"who": "없는 놈"}]), "count, gap, gates 는 waves 안에만")
        def mixed(d, waves, **more):
            for k in ("count", "gap"):
                d["foes"][3].pop(k)
            d["foes"][3].update(waves=waves, **more)
        self.refuse(lambda d: mixed(d, [{"who": "없는 놈"}]), "who 는", "없는 놈")
        self.refuse(lambda d: mixed(d, [{"count": 3, "gap": 2, "gates": [9]}]), "문은 4개")
        self.refuse(lambda d: mixed(d, [{"count": 3, "gap": 2, "from": 90}]), "끝납니다")
        self.refuse(lambda d: mixed(d, [{"count": 3, "gap": 2}], goal="clear"), "다 잡기(clear)")

    def test_units(self):
        self.refuse(lambda d: d["soldier"].update(unit="Zerg Mutalisk"), "하늘")
        def ground(d):
            d["foes"][0].update(unit="Zerg Mutalisk")
            d["classes"], d["places"]["classes"] = d["classes"][:1], d["places"]["classes"][:1]
            d["soldier"]["unit"] = "Terran Vulture"
            d["foes"][2]["unit"] = "Terran Marine"
        self.refuse(ground, "때릴 수 있는 병사가 하나도")
        self.refuse(lambda d: d["foes"][0].update(unit="Infested Terran"), "킬 점수")
        self.refuse(lambda d: d["foes"][0].update(unit="Zerg Zergling"), "두 곳에")
        self.refuse(lambda d: d["bosses"][0].update(unit="Protoss Dark Templar"), "안 보이는")
        self.refuse(lambda d: d["soldier"].update(hp=60), "첫 병사가 약합니다")
        self.refuse(lambda d: d["picker"].update(unit="Ragnasaur (Ashworld Critter)"), "picker")
        self.refuse(lambda d: d["foes"][0].update(hp=1.5), "정수")

    def test_places(self):
        self.refuse(lambda d: d["places"].update(arena=[40, 48, 90, 86]), "겹칩니다")
        self.refuse(lambda d: d["places"].update(heal=[12, 25]), "비콘 사이")
        self.refuse(lambda d: d["places"].update(yard=[10, 41, 8, 8]), "yard")
        self.refuse(lambda d: d["places"].update(boss=[127, 95]), "맵 밖")
        self.refuse(lambda d: d["places"]["gates"].append([110, 48, 4, 4]), "상자 밖")
        self.refuse(lambda d: d["places"]["gates"].append([69, 20]), "places.gates 는 [x, y, 가로, 세로]")

    def test_prices_are_shown_at_every_shop(self):
        """값마다 견본 바로 뒤에 남은 양이 같은 미네랄이 있다. 설계의 값을 바꾸면 따라 바뀐다."""
        def ores(d):
            return [(x, y, n) for u, x, y, _o, _s, n in d.units() if u == d.ids[ORE]]
        for name in EXAMPLES:
            data = source(name)
            fused = [c["fuse"] for c in data["classes"] if "fuse" in c]
            want = [data["soldier"]["price"], *(t["price"] for c in data["classes"] for t in c["tiers"]), *(h["price"] for h in data.get("hire", [])),
                    *(f["price"] for f in fused if f.get("price")), *([data["rules"]["heal_price"]] if data["rules"].get("heal_price") else [])]
            self.assertEqual(sorted(n for *_, n in ores(design(name=name))), sorted(want))
            data["soldier"]["price"] = 123
            data["classes"][0]["tiers"][0]["price"] = 234
            for i, f in enumerate(fused):
                f["price"] = 5000 + i
            d = design(data, name)
            shown = ores(d)
            self.assertEqual(d.unseen(shown), [])
            self.assertLessEqual({123, 234, *(5000 + i for i in range(len(fused)))}, {n for *_, n in shown})
            for t in [t for c in d.classes for t in d.ladder(c)]:       # 그 값의 견본이 바로 앞에 서 있다
                spots = [(x, y) for u, x, y, *_ in d.units() if u == d.ids[t["unit"]]]
                self.assertTrue(any(n == t["price"] and abs(x - a) <= 24 and 0 < b - y <= 80 for x, y, n in shown for a, b in spots), t["name"])
            for gone in {n for *_, n in shown}:
                self.assertTrue(d.unseen([o for o in shown if o[2] != gone]), gone)

    def test_ore_in_the_way_is_refused(self):
        self.refuse(lambda d: d["places"].update(yard=[21, 48, 8, 8], fresh=[11, 20, 4, 3]), "미네랄", "fresh")

    def test_texts(self):
        self.refuse(lambda d: d["texts"].update(poor=""), "poor")
        self.refuse(lambda d: d["texts"].update(poor="돈이 없습니다"), "{price}")
        self.refuse(lambda d: d["texts"].update(prep="60초 뒤 시작"), "시간을 숫자로")
        self.refuse(lambda d: d["texts"].update(victory="{foe} 끝"), "자리표시")
        self.refuse(lambda d: d["foes"][0].update(tip=""), "tip")
        self.refuse(lambda d: d["texts"].update(heal="\x03회복"), "색 코드")
        self.refuse(lambda d: d["texts"].update(heal="병사을(를) 회복"), "조사")
        self.refuse(lambda d: d["texts"].update(objectives=plain(d["texts"]["objectives"])), "임무 목표", "노랑", "초록", "빨강")
        data = source()
        data["texts"].update({k: plain(v) for k, v in data["texts"].items() if k not in ("objectives", "briefing", "forces")})
        self.assertIn("강조한 글", " ".join(design(data).notes))        # 취향이라 알려 주기만 한다
        self.refuse(lambda d: d["texts"].update(heal="\\x05회복"), "쓰지 않는 색")

    def test_briefing_has_no_colour(self):
        for name in EXAMPLES:
            self.assertNotRegex(recipe.Triggers(design(name=name)).briefing(), r"\\x0|[\x01-\x08]")

    def test_bad_ground(self):
        def look(terrain):
            with tempfile.TemporaryDirectory() as tmp:
                with open(os.path.join(EXAMPLES["desert-pit"], "terrain.py"), encoding="utf-8") as f:
                    text = f.read()
                for a, b in terrain:
                    self.assertIn(a, text)
                    text = text.replace(a, b)
                with open(os.path.join(tmp, "terrain.py"), "w", encoding="utf-8") as f:
                    f.write(text)
                d = Design(source(), STATS, folder=tmp)
                cli, grid = recipe.make_land(d, os.path.join(tmp, "a.scx"))
                return " ".join(quality.look_at_ground(cli, d, grid)[0])
        joined = look([("walk = join(pit, prep, picks)", "from land import block\n    walk = join(pit, prep, picks, block(44, 48, 30, 10))")])
        self.assertIn("걸어서 이어집니다", joined)
        self.assertIn("걸어갈 수 없거나 좁습니다", look([("eight(112, 48, 25, 64, 8)", "eight(112, 40, 25, 40, 8)")]))
        blocked = look([("disc(69.5, 48, 21, 39)", "cut(disc(69.5, 48, 21, 39), disc(69.5, 24, 22, 4))"), ("from land import ", "from land import cut, ")])
        self.assertIn("문에서 병사들이 서는 곳(ring)까지의 길", blocked)


class Balancing(unittest.TestCase):
    """난이도 검사가 너무 쉬운 것과 못 깨는 것을 모두 거르는지 본다. 예시들이 통과하는지는 Maps 가 맵을 만들며 본다."""

    def look(self, change, name="ice-hall"):
        data = source(name)
        change(data)
        d = design(data, name)
        return " ".join(quality.look_at_games(d, tell=lambda *_a: None)), " ".join(d.notes)

    def test_too_easy_is_refused_unless_it_is_wanted(self):
        def soft(d):
            for b in d["bosses"]:
                b.update(hp=2000, damage=10, armor=0, shields=0)
        said, notes = self.look(soft)
        self.assertIn("난이도를 '보통'으로", said)
        self.assertIn("싱겁지", said)
        said, notes = self.look(lambda d: (soft(d), d["rules"].update(difficulty="쉬움"), d.update(bend={"quick": "금방 끝나게"})))
        self.assertNotIn("난이도를", said)
        self.assertNotIn("싱겁지", said)

    def test_impossible_is_refused(self):
        def hard(d):
            for b in d["bosses"]:
                b.update(damage=5000, hp=80000)
        self.assertRegex(self.look(hard)[0], "모두 집니다|판을 이깁니다")

    def test_farming_the_easy_half_is_refused(self):
        self.assertEqual(quality.look_at_farm(Balance(design()))[0], [])
        data = source()
        for f in data["foes"][:5]:
            f.update(reward=f["reward"] * 40)
        self.assertTrue(quality.look_at_farm(Balance(design(data)))[0])

    def test_taste_is_only_told(self):
        data = source()
        data["classes"][0]["fuse"].update(hp=500, damage=1)
        self.assertIn("합쳐도", " ".join(quality.look_at_pairs(Balance(design(data)))[0]))
        for i, f in enumerate(data["foes"]):
            f.update(hp=20 * 4 ** (i // 2) * (1 + 6 * (i % 2)), damage=3 * 2 ** i, count=9, gap=2)
        self.assertIn("가장 가까운 짝", quality.look_at_order(Balance(design(data)))[0][0])

    def test_damage_uses_type_and_size_after_armor(self):
        b = Balance(design())
        sniper, gunner, blade = b.line[1][0], b.line[2][0], b.line[0][0]              # 진동형, 폭발형, 칼
        small, big = b.lead[1], b.lead[9]
        self.assertAlmostEqual(b.shot(sniper, small), sniper.damage - small.armor)
        self.assertAlmostEqual(b.shot(sniper, big), (sniper.damage - big.armor) * .25)
        self.assertAlmostEqual(b.shot(gunner, small), (gunner.damage - small.armor) * .5)
        self.assertAlmostEqual(b.shot(gunner, big), gunner.damage - big.armor)
        big.fly = True
        b.shots.clear()
        self.assertEqual(b.shot(blade, big), 0)           # 칼은 하늘을 못 때린다
        self.assertGreater(b.shot(gunner, big), 0)

    def test_tune_follows_the_wanted_curve(self):
        """튀게 적은 상대(left)만 그만큼 세지고, fixed 는 그대로다."""
        import tune
        data = source("ice-hall")
        data["foes"][2]["left"], data["foes"][4]["fixed"] = .15, True
        before = data["foes"][4]["hp"]
        new = tune.fit(data, STATS, parts=("foes",), curve=[.8, .7])
        b = Balance(design(new, "ice-hall"))
        left = [tune.level(b, tune.ready_armies(b, n), n)[0] for n in (1, 2, 3)]
        self.assertEqual(new["foes"][4]["hp"], before)
        self.assertLess(left[1], .4)
        self.assertGreater(min(left[0], left[2]), .5)


class Maps(unittest.TestCase):
    """예시 두 개로 맵을 만들어 공통 검사를 돌린다."""
    made = {}

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def built(self, name, check=False, **more):
        key = (name, check, *sorted(more))
        if key not in self.made:
            path = os.path.join(self.tmp.name, "-".join(map(str, key)) + ".scx")
            recipe.build(design(None, name, **more), path, check=check, tell=lambda *_a: None)
            self.made[key] = path
        return self.made[key]

    def script(self, name, *args):
        return subprocess.run([sys.executable, os.path.join(SCRIPTS, name), *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)

    def quality(self, name):
        d = Design(os.path.join(EXAMPLES[name], "design.json"), STATS)
        self.assertEqual(quality.look_at_games(d, tell=lambda *_a: None), [])

    def test_quality_desert_pit(self):
        self.quality("desert-pit")

    def test_quality_ice_hall(self):
        self.quality("ice-hall")

    def test_quality_cargo_dock(self):
        self.quality("cargo-dock")

    def test_quality_lake_temple(self):
        self.quality("lake-temple")

    def test_common_checks(self):
        for name in EXAMPLES:
            for script in ("check_map.py", "check_buttons.py"):
                out = self.script(script, self.built(name))
                self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_examples_do_not_overlap(self):
        for a, b in itertools.combinations(EXAMPLES, 2):
            out = self.script("compare_maps.py", self.built(a), self.built(b)).stdout
            for what in ("유닛 배치", "로케이션 상자"):
                self.assertLessEqual(int(re.search(what + r".*똑같은 것 (\d+)개", out)[1]), 2, out)
            same = [line for line in out.splitlines() if line.startswith("    ")]
            self.assertFalse([line for line in same if re.search("[가-힣]", line)], out)        # 겹치는 것은 화면에 안 나오는 영문 로케이션 이름뿐이다

    def test_same_design_gives_the_same_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            other = os.path.join(tmp, "b.scx")
            recipe.build(design(None, "ice-hall"), other, check=False, tell=lambda *_a: None)
            chk = []
            for i, path in enumerate((self.built("ice-hall"), other)):
                out = os.path.join(tmp, f"{i}.chk")
                recipe.scmap.Cli(path).run("chk", path, out)
                with open(out, "rb") as f:
                    chk.append({k: bytes(v) for k, v in recipe.read_sections(f.read())})
            self.assertEqual(chk[0]["MTXM"], chk[1]["MTXM"])
            self.assertEqual(chk[0]["TRIG"], chk[1]["TRIG"])

    def test_swapped_unit_and_extras(self):
        with open(os.path.join(HERE, "NOTES.md"), encoding="utf-8") as f:       # 설명서에 적은 예가 그대로 도는지 본다
            notes = f.read()
        more = re.search(r"```text\n(.*?)```", notes, re.S)[1]
        extra = json.loads(re.search(r"```json\n(\{\"locations.*?)```", notes, re.S)[1])
        path = self.built("desert-pit", swaps={"파이어뱃": "Alexei Stukov (Ghost)"}, extra=extra, extra_triggers=more)
        text = recipe.scmap.Cli(path).trigger_text()
        self.assertIn('"Alexei Stukov (Ghost)"', text)
        self.assertNotIn('"Terran Firebat"', text)
        self.assertIn('"tent"', text)
        self.assertEqual(self.script("check_map.py", path).returncode, 0)

    def test_refused_design_leaves_nothing_but_the_draft(self):
        data = source()
        data["places"]["gates"][0] = [90, 12, 4, 3]
        for draft, left in ((False, []), (True, ["x-거절됨-쓰지마세요.scx"])):
            with tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(RecipeError):
                    recipe.build(design(data), os.path.join(tmp, "x.scx"), check=False, tell=lambda *_a: None, draft=draft)
                self.assertEqual(os.listdir(tmp), left)

    def test_without_a_design_it_tells_what_to_decide(self):
        out = subprocess.run([sys.executable, os.path.join(HERE, "recipe.py"), "x.scx"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(out.returncode, 1)
        self.assertIn("정할 것", out.stderr)


if __name__ == "__main__":
    unittest.main()
