#!/usr/bin/env python3
"""random-draw-defense 검사. SPLASH_CLI 와 SC_INSTALL 이 있어야 돈다.

    python3 test_recipe.py                    # 전부
    python3 test_recipe.py RuleTest           # 규칙만 (맵을 만들지 않는다)

트리거 글을 그대로 읽어 돌리는 작은 해석기로 뽑기·버튼·조합·보스·승패를 확인한다.
게임 엔진이 아니다. 유닛이 걷고 부딪치고 쏘는 것은 흉내 내지 않는다.
"""
import argparse
import collections
import json
import math
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import _design  # noqa: E402
import _build  # noqa: E402
import _options  # noqa: E402
import _terrain  # noqa: E402
import _triggers  # noqa: E402
import balance  # noqa: E402
from _design import CliError  # noqa: E402

READY = bool(os.environ.get("SPLASH_CLI") and os.environ.get("SC_INSTALL"))
EXAMPLES = ("space-ring", "ruins-bend")
FIRST = EXAMPLES[0]


def path_of(name):
    return os.path.join(HERE, "examples", name, "design.json")


NEW_NAMES = {"Terran Wraith": "레이스", "Tom Kazansky (Wraith)": "영웅 레이스",
             "Ursadon (Ice World Critter)": "우르사돈", "Terran Civilian": "민간인",
             "Bengalaas (Jungle Critter)": "벵갈라스", "Infested Duran": "감염된 듀란", "Zerg Mutalisk": "뮤탈리스크"}


def changed(name, change, *swaps):
    """예시 설계를 고친 것. change 는 설계 데이터를 받아 고친다."""
    data = _design.read_json(path_of(name))
    change(data)
    return _design.make(data, os.path.dirname(path_of(name)), swaps)


def design(name=FIRST, *swaps):
    """예시 설계에서 유닛을 바꾼 것. 새 유닛을 부르는 이름은 글에 적어 둔다."""
    return changed(name, lambda x: x["text"]["unit_names"].update(NEW_NAMES if swaps else {}), *swaps)


def quick(name=FIRST, *swaps):
    """규칙만 볼 때 쓰는 판. 라운드마다 넷씩만, 간격 없이 나온다."""
    d = design(name, *swaps)
    d.rules["spawn_gap_cycles"] = 1
    for r in d.rounds:
        r["count"] = 4
    return d


def example(d, name):
    p = os.path.join(HERE, "examples", "extras", name)
    return _build.load_extra(d, p + ".txt", p + ".json")


class World:
    """트리거를 플레이어 차례로, 위에서 아래로 돌린다. 앉은 사람만 돈다.

    게임처럼 P9~P12, 빈 자리, 끝난 사람과 나간 사람의 데스 값, 돈, 점수를 바꾸는 일은 버리고 lost 에 적어 둔다.
    P9~P12 로 유닛을 만드는 것, P12 유닛을 Remove/Kill 로 지우는 것도 버린다.
    """

    def __init__(self, d, seated=(1,), seed=0, extra=()):
        self.d, self.rng, self.seated = d, random.Random(seed), seated
        self.units = collections.Counter()      # (주인, 유닛, 자리) → 수
        self.deaths, self.ore, self.score = collections.Counter(), collections.Counter(), {}
        self.kills, self.hp, self.shield = collections.Counter(), {}, {}
        self.switch, self.timer = {}, 0
        self.said, self.ended = collections.defaultdict(list), {}
        self.players = [f"Player {p}" for p in (*seated, 7, 8)]
        self.boss, self.left, self.lost, self.opened = d.commander, set(), [], 0
        trigs = []
        for t in [*_triggers.triggers(d), *extra]:
            head, conds, acts = re.fullmatch(
                r"Trigger\((.*?)\)\{\nConditions:\n(.*?)\nActions:\n(.*)\}", t, re.S).groups()
            trigs.append((re.findall(r'"([^"]+)"', head), self._calls(conds), self._calls(acts)))
        self.mine = {me: [t[1:] for t in trigs if me in t[0]] for me in self.players}
        for p in seated:
            self.units[f"Player {p}", self.boss, "desk"] = 1
            self.units[f"Player {p}", d.unit_of("core"), f"P{p} core"] = 1

    @staticmethod
    def _calls(text):
        out = []
        for name, args in re.findall(r"^\t([\w ]+)\((.*?)\);$", text, re.S | re.M):
            out.append((name, [a.strip().strip('"') for a in
                               re.findall(r'"[^"]*"|[^,]+', args) if a.strip()]))
        return out

    @staticmethod
    def here(at, where):
        return where in ("Anywhere", at) or where.endswith("arena") and at.split()[0] == where.split()[0]

    def kind(self, u, unit):
        men = u == _design.MINE or u in self.d.stats and self.d.stats[u]["id"] < 106     # 건물은 106번부터다
        return u == unit or unit == "Any unit" or unit == "Men" and men

    def count(self, who, unit, where="Anywhere"):
        return sum(k for (o, u, at), k in self.units.items()
                   if k and o == who and self.kind(u, unit) and self.here(at, where))

    @staticmethod
    def cmp(have, how, n):
        return {"At least": have >= int(n), "At most": have <= int(n), "Exactly": have == int(n)}[how]

    def cond(self, me, name, a):
        a = [me if x == "Current Player" else x for x in a]
        if name == "Always":
            return True
        if name == "Bring":
            return self.cmp(self.count(*a[:3]), *a[3:])
        if name == "Accumulate":
            return self.cmp(self.ore[a[0]], a[1], a[2])
        if name == "Deaths":
            return self.cmp(self.deaths[a[0], a[1]], a[2], a[3])
        if name == "Kill":
            return self.cmp(self.kills[a[0]], a[2], a[3])
        if name == "Countdown Timer":
            return self.cmp(self.timer, *a)
        if name == "Switch":
            return self.switch.get(a[0], False) == (a[1] == "set")
        raise AssertionError(f"모르는 조건 {name}")

    def take(self, who, unit, where="Anywhere", limit=None):
        """유닛을 집어 (유닛, 수) 로 돌려준다."""
        got = collections.Counter()
        for key in list(self.units):
            o, u, at = key
            if self.units[key] and o == who and self.kind(u, unit) and self.here(at, where):
                n = self.units[key] if limit is None else min(self.units[key], limit - sum(got.values()))
                self.units[key] -= n; got[u] += n
        return got

    def put(self, who, got, where):
        for u, n in got.items():
            self.units[who, u, where] += n

    IGNORED = {"Order", "Set Mission Objectives", "Leaderboard Computer Players", "Leader Board Points", "Wait",
               "Preserve Trigger", "Center View", "Minimap Ping", "Set Alliance Status", "Run AI Script", "Comment"}

    def playing(self, who):
        """값을 적을 수 있는 자리인가. 컴퓨터 둘과, 앉아서 아직 안 끝난 사람뿐이다."""
        return who in self.players and who not in self.left and who not in self.ended

    def ignored(self, name, a):
        """게임이 조용히 버리는 일인가."""
        if name in ("Set Deaths", "Set Resources", "Set Score"):
            return not self.playing(a[0])
        late = {f"Player {p}" for p in range(9, 13)}
        return (name in ("Create Unit", "Create Unit with Properties") and a[0] in late
                or name in ("Remove Unit", "Kill Unit", "Remove Unit At Location") and a[0] == "Player 12")

    def leave(self, p):
        """사람이 도중에 나간다. 트리거가 멈추고, 칸의 값은 그대로 굳고, 유닛은 주인을 잃는다."""
        self.left.add(f"Player {p}")
        for (who, unit, at), n in list(self.units.items()):
            if who == f"Player {p}":
                self.units["Player 12", unit, at] += n
                self.units[who, unit, at] = 0

    def act(self, me, name, a):
        a = [me if x == "Current Player" else x for x in a]
        if self.ignored(name, a):
            self.lost.append((me, name, *a))
            return
        calc = lambda old, how, n: {"Set To": int(n), "Add": old + int(n), "Subtract": max(0, old - int(n))}[how]
        some = lambda n: None if n == "All" else int(n)
        if name in ("Create Unit", "Create Unit with Properties"):
            self.units[a[0], a[1], a[3]] += int(a[2])
        elif name == "Move Unit":
            self.put(a[0], self.take(a[0], a[1], a[3], some(a[2])), a[4])
        elif name == "Remove Unit At Location":
            self.take(a[0], a[1], a[3], some(a[2]))
        elif name in ("Remove Unit", "Kill Unit"):
            self.take(a[0], a[1])
        elif name == "Give Units to Player":
            self.put(a[1], self.take(a[0], a[2], a[4], some(a[3])), a[4])
        elif name == "Modify Unit Hit Points":
            assert self.count(a[0], a[1], a[4]), f"체력을 고칠 {a[1]} 이 아직 없다"
            self.hp[a[1]] = int(a[2])
        elif name == "Set Invincibility":
            self.shield[a[0], a[1]] = a[3] == "enabled"
        elif name == "Set Resources":
            self.ore[a[0]] = calc(self.ore[a[0]], a[1], a[2])
        elif name == "Set Deaths":
            self.deaths[a[0], a[1]] = calc(self.deaths[a[0], a[1]], a[2], a[3])
        elif name == "Set Countdown Timer":
            self.timer = int(a[1])
        elif name == "Set Score":
            self.score[a[0]] = int(a[2])
        elif name == "Set Switch":
            self.switch[a[0]] = self.rng.random() < .5
        elif name == "Display Text Message":
            self.said[me].append(a[1])
        elif name in ("Victory", "Defeat"):
            self.ended[me] = name
        elif name not in self.IGNORED:
            raise AssertionError(f"모르는 동작 {name}")

    def cycle(self, n=1):
        for _ in range(n):
            for me in self.players:
                done = set()
                for i, (conds, acts) in enumerate(self.mine[me]):
                    if me in self.ended or me in self.left:
                        break
                    if all(self.cond(me, *c) for c in conds):
                        for c in acts:
                            self.act(me, *c)
                        if not any(c[0] == "Preserve Trigger" for c in acts):
                            done.add(i)
                if done:
                    self.mine[me] = [t for i, t in enumerate(self.mine[me]) if i not in done]

    # -- 사람이 하는 일 --
    def start(self, mode=1, by=0):
        """by 번째로 앉은 사람이 난이도를 고른다."""
        p = self.seated[by]
        self.cycle()
        self.step(p, f"mode{mode}"); self.cycle(2)
        self.put(f"Player {p}", self.take(f"Player {p}", self.boss, f"mode{mode}"), "desk")
        return self

    @property
    def round(self):
        return self.deaths["Player 8", _design.V_ROUND] - 1

    def next_round(self, kill=None, bosses=True):
        """카운트다운을 0 으로 두고 라운드 하나를 연다. kill 에 적은 사람의 길만 비운다."""
        self.opened += 1
        assert self.opened < 100, "라운드가 안 넘어간다"
        self.timer = 0
        for _ in range(8):
            self.cycle()
            for p in self.seated if kill is None else kill:
                self.kills[f"Player {p}"] += sum(self.take("Player 7", "Men", f"P{p} arena").values())
            if bosses:
                for b in self.d.bosses:
                    for x in (b.get("guard"), b):
                        if x and not self.shield.get(("Player 7", x["unit"])) and self.hp.get(x["unit"]):
                            self.take("Player 7", x["unit"])

    def step(self, p, pad, unit=None, at="desk"):
        """유닛 하나를 자리로 걸어 보낸다."""
        who, unit = f"Player {p}", unit or self.boss
        assert self.units[who, unit, at], f"{at} 에 {unit} 이 없다"
        self.units[who, unit, at] -= 1
        self.units[who, unit, pad] += 1

    def press(self, p, button):
        """버튼 건물에서 유닛 하나가 나왔다."""
        self.units[f"Player {p}", self.d.button(button), f"P{p} house"] += 1
        self.cycle(3)


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class RuleTest(unittest.TestCase):
    """원본의 핵심 규칙이 트리거에 그대로 있는가. 예시 설계 둘에서 모두 본다."""

    @staticmethod
    def both():
        return map(quick, EXAMPLES)

    def test_draw_pays_once_and_hits_every_slot(self):
        for d in self.both():
            w, seen, cost = World(d, seated=(1, 2)).start(), collections.Counter(), d.draw["cost"]
            role = {u: r for r, u in d.owned().items()}
            for _ in range(320):
                w.ore["Player 1"] = cost * 2 + 5
                w.step(1, "draw"); w.cycle(3)
                self.assertEqual(w.ore["Player 1"], cost + 5)
                got = w.take("Player 1", "Men", "P1 out")
                self.assertEqual(sum(got.values()), 1)
                seen[role[next(u for u in got if got[u])]] += 1
                self.assertEqual(w.count("Player 1", w.boss, "desk"), 1)      # 뽑는 손은 늘 남는다
            for r, n in collections.Counter(d.draw["slots"]).items():
                self.assertAlmostEqual(seen[r] / 320, n / len(d.draw["slots"]), delta=.08)
            self.assertEqual(set(seen), set(d.draw["slots"]))
            self.assertEqual(w.count("Player 2", "Men"), 1)

    def test_draw_without_money_only_bounces(self):
        for d in self.both():
            w = World(d).start()
            w.ore["Player 1"] = d.draw["cost"] - 1
            w.step(1, "draw"); w.cycle(3)
            self.assertEqual((w.ore["Player 1"], w.count("Player 1", w.boss, "desk"), w.count("Player 1", "Men")),
                             (d.draw["cost"] - 1, 1, 1))

    def test_shop_then_pick(self):
        """사 온 조종 유닛은 고르기 방으로 가고, 거기서 원하는 유닛이 되어 구역에 나온다."""
        for d in self.both():
            for i, s in enumerate(d.common["shops"]):
                w = World(d).start()
                w.ore["Player 1"] = s["cost"]
                w.step(1, f"shop{i}"); w.cycle(3)
                self.assertEqual((w.ore["Player 1"], w.count("Player 1", w.boss, "spare")), (0, s["give"]["commander"]))
            for i, x in enumerate(d.common["picks"]):
                w = World(d).start()
                w.units["Player 1", w.boss, "spare"] = 2
                w.step(1, f"pick{i}", at="spare"); w.cycle(3)
                self.assertEqual(w.count("Player 1", d.owned()[x["role"]], "P1 out"), 1, x)
                self.assertEqual(w.count("Player 1", w.boss, "spare"), 1)

    def test_sell_button_takes_one_and_the_weakest(self):
        for d in self.both():
            w, o = World(d).start(), d.owned()
            for r in ("a1", "e1"):
                w.units["Player 1", o[r], "P1 hold"] = 1
            w.ore["Player 1"] = 0
            w.press(1, "sell")
            self.assertEqual((w.count("Player 1", o["a1"]), w.count("Player 1", o["e1"])), (0, 1))
            self.assertEqual(w.ore["Player 1"], d.defenders["a1"]["refund"])
            w.take("Player 1", o["e1"]); w.press(1, "sell")       # 빈 비콘에 눌러도 아무 일이 없다
            self.assertEqual(w.ore["Player 1"], d.defenders["a1"]["refund"])
            self.assertEqual(w.count("Player 1", d.button("sell")), 0)

    def test_every_merge_exact_only(self):
        for d in self.both():
            o = d.owned()
            for m in d.merges:
                for more in (0, 1):
                    w = World(d, seated=(1, 2)).start()
                    for k, n in m["needs"].items():
                        w.units["Player 1", o[k], "P1 hold"] = n
                        w.units["Player 2", o[k], "mix"] = 1          # 남의 재료가 섞여 있어도 상관없다
                    w.units["Player 1", w.boss, "P1 hold"] += more
                    total = w.count("Player 1", "Men", "P1 hold")
                    w.press(1, "mix")
                    done = w.count("Player 1", o[m["result"]], "P1 out")
                    self.assertEqual(done, 1 - more, m)
                    if more:
                        self.assertEqual(w.count("Player 1", "Men", "mix"), total)
                        w.cycle(_triggers.MIX_WAIT + 2)               # 안 맞으면 구역으로 돌려보낸다
                        self.assertEqual(w.count("Player 1", "Men", "P1 out"), total)

    def test_gifts(self):
        for d in self.both():
            w, o, n = World(d, seated=(1, 2)).start(), d.owned(), d.rules["gift_ore"]
            w.ore["Player 1"], w.ore["Player 2"] = n, 0
            w.step(1, "send2"); w.cycle(2)
            self.assertEqual((w.ore["Player 1"], w.ore["Player 2"], w.count("Player 1", w.boss, "desk")), (0, n, 1))
            w.units["Player 1", o["b1"], "P1 hold"] = 1
            w.press(1, "trade")
            self.assertEqual(w.count("Player 1", o["b1"], "trade"), 1)
            w.step(1, "gift2", o["b1"], "trade"); w.cycle(3)
            self.assertEqual((w.count("Player 1", o["b1"]), w.count("Player 2", o["b1"], "P2 out")), (0, 1))
            w.units["Player 1", o["b1"], "trade"] = 1                 # 빈 자리에는 못 준다
            w.step(1, "gift3", o["b1"], "trade"); w.cycle(3)
            self.assertEqual(w.count("Player 1", o["b1"], "gift3"), 1)
            w.step(1, "gift1", o["b1"], "gift3"); w.cycle(3)
            self.assertEqual(w.count("Player 1", o["b1"], "P1 out"), 1)

    def test_mine_takes_enemies(self):
        for d in self.both():
            w = World(d).start()
            w.timer = 0; w.cycle(8)
            before = w.count("Player 7", "Men", "P1 arena")
            w.units["Player 1", _design.MINE, "P1 hold"] = 1
            w.cycle()
            self.assertEqual(w.count("Player 7", "Men", "P1 arena"), before - d.rules["mine_kills"])
            self.assertEqual(w.count("Player 1", _design.MINE), 0)

    def test_win_when_the_last_clock_runs_out(self):
        for d in self.both():
            seats = (1, d.players)
            w = World(d, seated=seats).start()
            n = len(d.rounds)
            for i in range(1, n + 1):
                w.next_round()
                self.assertEqual((w.round, w.ended), (i, {}))
            self.assertEqual(w.kills["Player 1"], 4 * n)
            want = (d.modes[0]["ore"] + sum(r["ore"] for r in d.rounds) + sum(b["ore"] for b in d.bosses)
                    + sum(k["give"].get("ore", 0) for k in d.rules["kill_rewards"] if k["kills"] <= 4 * n))
            self.assertEqual(w.ore["Player 1"], want)
            self.assertEqual(w.count("Player 7", "Men", "P2 arena"), 0)          # 빈 자리에는 적이 안 나온다
            w.timer = 0; w.cycle(2)
            self.assertEqual(w.ended, {f"Player {p}": "Victory" for p in seats})

    def test_mode_is_the_middle_one_if_nobody_chooses(self):
        for d in self.both():
            w = World(d)
            w.cycle(); w.timer = 0; w.cycle(2)
            middle = (len(d.modes) + 1) // 2
            self.assertEqual(w.deaths["Player 8", _design.V_MODE], middle)
            self.assertEqual(w.ore["Player 1"], d.modes[middle - 1]["ore"])

    def test_pileup_drops_one_and_the_rest_go_on(self):
        for d in self.both():
            w = World(d, seated=(1, 2)).start()
            for _ in range(2):
                w.next_round()
            w.units["Player 7", d.rounds[0]["unit"], "P1 c0"] += d.rules["lane_limit"]
            w.cycle(3)
            self.assertEqual(w.count("Player 1", "Any unit"), 0)
            self.assertEqual(w.count("Player 7", "Men", "P1 arena"), 0)
            self.assertEqual(w.ended, {})
            w.next_round()
            self.assertEqual(w.count("Player 7", "Men", "P1 arena"), 0)          # 탈락한 길에는 더 안 나온다
            w.units["Player 7", d.rounds[0]["unit"], "P2 c0"] += d.rules["lane_limit"]
            w.cycle(3)
            self.assertEqual(w.ended, {"Player 1": "Defeat", "Player 2": "Defeat"})

    def test_boss_deadline_and_guard(self):
        for d in self.both():
            for seats in ((1,), tuple(d.humans)):
                w = World(d, seated=seats).start(mode=len(d.modes))
                for b in d.bosses:
                    while w.round < b["from"]:
                        w.next_round(bosses=False)
                    self.assertEqual(w.count("Player 7", b["unit"], "boss"), 1)
                    self.assertEqual(w.hp[b["unit"]], round(100 * len(seats) / d.players))   # 사람 수에 맞춘 체력
                    if "guard" in b:
                        self.assertTrue(w.shield["Player 7", b["unit"]])
                        w.take("Player 7", b["guard"]["unit"]); w.cycle(2)
                        self.assertFalse(w.shield["Player 7", b["unit"]])
                    ore = w.ore["Player 1"]
                    w.take("Player 7", b["unit"]); w.cycle(2)
                    self.assertEqual(w.ore["Player 1"], ore + b["ore"])
                    self.assertEqual(w.ended, {})
            w = World(d).start()
            while w.round < d.bosses[0]["until"] - 1:
                w.next_round(bosses=False)
            self.assertEqual(w.ended, {})
            w.next_round(bosses=False)
            self.assertEqual(w.ended, {"Player 1": "Defeat"})

    def everyone(self):
        """예시 둘을 선택 항목까지 켜고 끈 것."""
        return [*self.both(), *(opted(n, quicken=True) for n in EXAMPLES)]

    def test_any_seats_play_to_the_end(self):
        """P1 이 비어도, 가운데가 비어도 끝까지 가고 이긴다. 받는 돈은 어디에 앉든 같고, 버려지는 값이 없다."""
        for d in self.everyone():
            top = d.players
            for seats in {(1,), (2,), (top,), (1, top), (2, top) if top > 2 else (2,), tuple(d.humans)}:
                with self.subTest(d.text["title"], seats=seats):
                    w = World(d, seated=seats).start(by=-1)
                    self.assertEqual(w.deaths["Player 8", _design.V_MODE], 1)
                    for i in range(1, len(d.rounds) + 1):
                        w.next_round()
                        self.assertEqual((w.round, w.ended, w.lost), (i, {}, []))
                        for p in d.humans:                            # 앉은 사람의 길에만 나온다
                            self.assertEqual(w.kills[f"Player {p}"], 4 * i if p in seats else 0)
                    self.assertEqual(len({w.ore[f"Player {p}"] for p in seats}), 1)
                    w.timer = 0; w.cycle(2)
                    self.assertEqual((w.ended, w.lost), ({f"Player {p}": "Victory" for p in seats}, []))

    def test_leaving_does_not_stop_the_rest(self):
        """난이도를 고르기 전, 적이 나오는 도중, 보스가 있을 때 나가도 남은 사람은 끝까지 간다."""
        for d in self.everyone():
            boss = d.bosses[0]
            for when in ("choose", "spawning", "boss"):
                for gone in ((1,), tuple(range(2, d.players + 1)), tuple(range(1, d.players))):
                    with self.subTest(d.text["title"], when=when, gone=gone):
                        rest = [p for p in d.humans if p not in gone]
                        w = World(d, seated=tuple(d.humans))
                        if when == "choose":
                            w.cycle(); [w.leave(p) for p in gone]
                            w.timer = 0; w.cycle(3)                   # 아무도 안 골라도 가운데로 간다
                        else:
                            w.start()
                            while w.round < (boss["from"] if when == "boss" else 2):
                                w.next_round(bosses=False)
                            if when == "spawning":
                                w.timer = 0; w.cycle(3)               # 넷 가운데 둘이 나왔다
                            [w.leave(p) for p in gone]
                        came = {p: w.count("Player 7", "Men", f"P{p} arena") for p in gone}
                        if when == "spawning":
                            self.assertEqual(set(came.values()), {2})
                        w.cycle(8)
                        while w.round < len(d.rounds):
                            w.next_round(kill=rest)
                            self.assertEqual((w.ended, w.lost), ({}, []))
                        for p in gone:                                # 나간 사람의 길에는 더 안 나온다
                            self.assertEqual(w.count("Player 7", "Men", f"P{p} arena"), came[p])
                        w.timer = 0; w.cycle(2)
                        self.assertEqual((w.ended, w.lost), ({f"Player {p}": "Victory" for p in rest}, []))

    def test_boss_health_counts_only_who_is_left(self):
        for d in self.both():
            w = World(d, seated=tuple(d.humans)).start(mode=len(d.modes))
            w.next_round(); w.leave(1)
            while w.round < d.bosses[0]["from"]:
                w.next_round(kill=range(2, d.players + 1), bosses=False)
            self.assertEqual(w.hp[d.bosses[0]["unit"]], round(100 * (d.players - 1) / d.players))

    def test_last_one_falling_after_others_left_ends_it(self):
        """나간 사람을 기다리지 않고 바로 끝난다."""
        for d in self.both():
            w = World(d, seated=tuple(d.humans)).start()
            w.next_round()
            [w.leave(p) for p in range(1, d.players)]
            w.units["Player 7", d.rounds[0]["unit"], f"P{d.players} c0"] += d.rules["lane_limit"]
            w.cycle(3)
            self.assertEqual((w.ended, w.lost), ({f"Player {d.players}": "Defeat"}, []))

    def test_nothing_is_sent_to_an_empty_seat(self):
        """빈 자리와 나간 사람에게는 돈도 유닛도 안 간다. 내 것이 줄지도 않는다."""
        for d in self.both():
            for left in (False, True):
                w, n = World(d, seated=(1, 2) if left else (1,)).start(), d.rules["gift_ore"]
                if left:
                    w.leave(2)
                w.ore["Player 1"] = n
                w.step(1, "send2"); w.cycle(3)
                w.units["Player 1", d.unit_of("b1"), "gift2"] = 1; w.cycle(3)
                self.assertEqual((w.ore["Player 1"], w.count("Player 1", d.unit_of("b1"), "gift2"), w.lost), (n, 1, []))

    def test_boss_button_and_exit(self):
        for d in self.both():
            w, unit = World(d).start(), d.owned()["b1"]
            w.units["Player 1", unit, "P1 hold"] = 2
            w.press(1, "boss")
            self.assertEqual(w.count("Player 1", unit, "arrive"), 2)
            w.step(1, "exit", unit, "arrive"); w.cycle(2)
            self.assertEqual(w.count("Player 1", unit, "P1 out"), 1)


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class RefuseTest(unittest.TestCase):
    """망친 설계를 거절하는가. 까닭도 함께 나와야 한다."""

    def test_no_design_stops_and_tells_what_to_decide(self):
        r = subprocess.run([sys.executable, os.path.join(HERE, "recipe.py"), "x.scx"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        for key in _design.NEEDED:
            self.assertIn(key, r.stderr)
        self.assertFalse(os.path.exists("x.scx"))

    def test_bad_units(self):
        for bad, word in (("a1=Fenix (Zealot)", "사거리"), ("r3=Zerg Mutalisk", "나는"),
                          ("r3=Protoss Dark Templar", "숨어"), ("a2=Terran Marine", "같은 유닛"),
                          ("zz=Terran Marine", "모르는 역할"), ("a1=Protoss Reaver", "무기"),
                          ("c1=Terran Siege Tank (Siege Mode)", "걸어"), ("commander=Zerg Mutalisk", "비콘을 벗어나"),
                          ("a4=Protoss Scout", "버튼"), ("btn_house=Terran Barracks", "버튼으로 쓸 건물")):
            with self.subTest(bad), self.assertRaisesRegex(CliError, word):
                design(FIRST, bad)

    def test_designs_that_lose_the_core(self):
        def drop(x, *keys):
            for k in keys[:-1]:
                x = x[k]
            x[keys[-1]] = []
        cases = {
            "보스가 없습니다": lambda x: drop(x, "bosses"),
            "조종 유닛을 파는 비콘이 없습니다": lambda x: drop(x, "common", "shops"),
            "조종 유닛이나 재료가 하나도 없습니다": lambda x: x["draw"].update(slots=["a1", "a2", "a3", "a4"] * 2),
            "합치면 손해": lambda x: x["roles"]["defenders"]["e1"].update(power=300),
            "재료가 똑같은 조합": lambda x: x["merges"][1].update(needs=dict(x["merges"][0]["needs"])),
            "인구": lambda x: x["roles"]["buttons"].update(pylons=5),
            "전기": lambda x: x["zone"]["boxes"].update(pylon=[29, 28, 31, 30]),
            "방 .* 밖에 있습니다": lambda x: x["common"].update(mix=[60, 60, 68, 65]),
            "분입니다": lambda x: x["rules"].update(round_time=200),
            "글에 '을\\(를\\)'": lambda x: x["text"]["messages"].update(drawn="{name}을(를) 뽑았습니다"),
            "비었거나 빠진 글": lambda x: x["text"]["messages"].update(boss=""),
        }
        for word, change in cases.items():
            with self.subTest(word), self.assertRaisesRegex(CliError, word):
                changed(FIRST, change)

    def test_same_unit_with_two_values(self):
        def twice(x):
            x["rounds"][5]["unit"] = x["rounds"][0]["unit"]
        with self.assertRaisesRegex(CliError, "r6, r1: 같은 유닛"):
            changed(FIRST, twice)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"a1": {"power": 1}, "a1": {"power": 2}}')
            with self.assertRaisesRegex(CliError, "두 번 적었습니다: a1"):
                _design.read_json(path)

    def test_every_kind_of_fault_is_told_at_once(self):
        """종류가 다른 잘못을 한 번에 알리고, 원하면 지형을 볼 맵을 남긴다."""
        def spoil(x):
            x["roles"]["defenders"]["a1"]["unit"] = "Fenix (Zealot)"
            x["common"]["mix"] = [60, 60, 68, 65]
            x["rules"]["round_time"] = 200
            x["text"]["messages"]["boss"] = ""
        with tempfile.TemporaryDirectory() as tmp:
            data = _design.read_json(path_of(FIRST)); spoil(data)
            path = os.path.join(tmp, "design.json")
            shutil.copy(os.path.join(os.path.dirname(path_of(FIRST)), "terrain.py"), tmp)
            with open(path, "w", encoding="utf-8") as f:
                f.write(_design.dump(data))
            r = subprocess.run([sys.executable, os.path.join(HERE, "recipe.py"), "--design", path, "--keep-rejected",
                                os.path.join(tmp, "x.scx")], capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            for title in ("[유닛]", "[배치]", "[규칙과 수치]", "[글]"):
                self.assertIn(title, r.stderr)
            self.assertEqual([f for f in os.listdir(tmp) if f.endswith(".scx")], ["x-쓰면안됨.scx"])

    def test_colors(self):
        """이기고 지는 말이 색으로 갈리지 않거나, 다른 색 코드를 쓰거나, 절반 넘게 색이 없으면 거절한다."""
        def goals(f):
            return lambda x: x["text"].update(objectives=[f(s) for s in x["text"]["objectives"]])

        def dull(x):
            x["text"]["messages"] = {k: v if k == "start" else _design.plain(v) for k, v in x["text"]["messages"].items()}
        for word, change in (("제목 노랑.*이기는 조건 초록.*지는 조건 빨강", goals(_design.plain)),
                             (r"색을 넣으세요: 지는 조건 빨강\(.{6}\)\.", goals(lambda s: s.replace("\x06", "\x02"))),
                             ("0x11", lambda x: x["text"]["messages"].update(won="\x11이겼습니다")),
                             ("색으로 강조하지 않은 것이 .*drawn", dull)):
            with self.subTest(word), self.assertRaisesRegex(CliError, word):
                changed(FIRST, change)

    def test_every_text_in_the_game_has_a_color_and_the_briefing_none(self):
        for name in EXAMPLES:
            d = opted(name)
            extra = [t for x in ("bonus-enemy", "hero-shop") for t in example(d, x)[0]]
            for s in re.findall(r'Display Text Message\(Always Display, "(.*?)"\);', "\n".join([*_triggers.triggers(d), *extra]), re.S):
                s = re.sub(r"\\x(\d\d)", lambda m: chr(int(m[1], 16)), s)
                self.assertTrue(_design.lit(s), s)
                self.assertLessEqual(len(set(s) & set("\x03\x04\x06\x07")), 3, s)
            self.assertEqual([s for s in d.text["briefing"] if _design.plain(s) != s], [])

    def test_one_wall_and_empty_rounds(self):
        d = design()
        log = lambda empty: [(9, 0, 60 if empty and i < 3 else 0, {"b1": 1, "c1": i > 5, "d1": i > 12, "e1": i > 18})
                             for i in range(len(d.rounds))]
        rows = lambda empty: [{"team": [argparse.Namespace(log=log(empty))]}]
        self.assertEqual(balance.pace(d, rows(False), collections.Counter({(5, "pile"): 3, (9, "pile"): 3}), {}), [])
        self.assertRegex("\n".join(balance.pace(d, rows(True), collections.Counter(), {})), "r1, r2, r3 는 절반 넘게")
        self.assertRegex("\n".join(balance.pace(d, rows(False), collections.Counter({(7, "pile"): 9}), {})), "거기만 벽")

    def spoiled_terrain(self, tmp, old, new):
        shutil.copytree(os.path.dirname(path_of(FIRST)), os.path.join(tmp, "x"))
        file = os.path.join(tmp, "x", "terrain.py")
        with open(file, encoding="utf-8") as f:
            text = f.read()
        self.assertIn(old, text)
        with open(file, "w", encoding="utf-8") as f:
            f.write(text.replace(old, new))
        d = _design.design(os.path.join(tmp, "x", "design.json"))
        return "\n".join(_terrain.measure(d, _terrain.paint(d, os.path.join(tmp, "t.scx")))[1])

    def test_broken_terrain(self):
        lane = '    kit.lane("Low Platform", 2)\n'
        for old, new, word in (
                (lane, lane + '    kit.zone("Platform", lambda x, y: abs(x - 23) < 4 and y < 14)\n', "길이 .* 막혔거나 좁습니다"),
                (lane, "", "단에서 길로 걸어 내려갈 수 있습니다"),
                ('    kit.lane(', '    kit.map("Platform", lambda x, y: abs(y - 37) < 4 and 30 < x < 60)\n    kit.lane(',
                 "draw 방에서 .* 걸어 나갈 수 있습니다"),
                ("    kit.decorate()", "", "휑합니다")):
            with self.subTest(word), tempfile.TemporaryDirectory() as tmp:
                self.assertRegex(self.spoiled_terrain(tmp, old, new), word)

    def test_building_on_the_cliff(self):
        """단 끝에 걸친 건물. 걸을 수는 있어도 지을 수 없는 칸이다."""
        d = changed(FIRST, lambda x: x["zone"]["boxes"].update(needs=[[13, 24, 16, 26], [13, 21, 16, 23]]))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertRegex("\n".join(_terrain.placed(_build.build(d, os.path.join(tmp, "m.scx")))), "걸칩니다")

    def test_sample_against_the_wall(self):
        """고르기 견본의 가운데는 땅 위여도 몸이 벽에 닿으면 게임이 못 놓는다. 예시의 견본은 모두 놓인다."""
        for name, i, near in (("space-ring", 4, [57.0, 60.9]), ("ruins-bend", 0, [60.3, 26])):
            for move in (True, False):
                d = changed(name, lambda x: x["common"]["picks"][i].update(sample=near) if move else None)
                with self.subTest(name, move=move), tempfile.TemporaryDirectory() as tmp:
                    bad = _terrain.placed(_build.build(d, os.path.join(tmp, "m.scx")))
                    self.assertEqual(len(bad), move, bad)
                    if move:
                        self.assertRegex(bad[0], "몸이 벽에 닿아.*sample")

    def test_too_easy_and_impossible(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = design()
            spots = _terrain.measure(d, _terrain.paint(d, os.path.join(tmp, "t.scx")))[0]
        for times, word in ((.5, "질 일이 없습니다"), (6, "밖에 못 깹니다")):
            d = design()
            for x in (*d.rounds, *d.bosses, *(b["guard"] for b in d.bosses if "guard" in b)):
                x["hp"] = int(x["hp"] * times)
            with self.subTest(times):
                self.assertRegex("\n".join(balance.judge(d, spots)[0]), word)
        # 유닛 하나만 유난히 세면 고를 까닭이 없다
        d = design()
        d.defenders["a4"]["power"] *= 3
        self.assertRegex("\n".join(balance.judge(d, spots)[0]), "같은 단계의 으뜸")


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class ExtraTest(unittest.TestCase):
    """골격 위에 얹어도 기본 진행이 그대로인가."""

    def finish(self, d, extra=()):
        w = World(d, extra=extra).start()
        for i in range(1, len(d.rounds) + 1):
            self.assertEqual(w.ended, {}, i)
            w.next_round()
        w.timer = 0; w.cycle(2)
        self.assertEqual(w.ended, {"Player 1": "Victory"})
        return w

    def test_one_more_round_and_boss(self):
        d = quick()
        base = self.finish(quick())
        d.rounds.append({"id": "r41", "unit": "Ursadon (Ice World Critter)", "count": 4, "hp": 7000, "ore": 80})
        d.text["unit_names"]["Ursadon (Ice World Critter)"] = "우르사돈"
        _design.check(d)
        more = self.finish(d)
        self.assertEqual(more.kills["Player 1"], base.kills["Player 1"] + 4)
        self.assertEqual(more.ore["Player 1"], base.ore["Player 1"] + 80)

    def test_bonus_enemy_pays_once(self):
        for name in EXAMPLES:
            d = quick(name)
            base, more = self.finish(d), self.finish(d, example(d, "bonus-enemy")[0])
            self.assertEqual(more.ore["Player 1"], base.ore["Player 1"] + 40)
            self.assertEqual(more.kills["Player 1"], base.kills["Player 1"] + 1)

    def test_hero_shop(self):
        d = quick()
        extra = example(d, "hero-shop")[0]
        w = World(d, extra=extra).start()
        for ore, left, got in ((45, 5, 1), (39, 39, 1)):
            w.ore["Player 1"] = ore
            w.units["Player 1", w.boss, "spare"] = 1
            w.step(1, "hero", at="spare"); w.cycle(3)
            self.assertEqual((w.ore["Player 1"], w.count("Player 1", d.unit_of("b1"), "P1 out")), (left, got))
        self.finish(d, extra)

    def test_clashing_extras_are_refused(self):
        d = design()
        with tempfile.TemporaryDirectory() as tmp:
            for body, word in (({"locations": [{"name": "P1 out", "box": [0, 0, 1, 1]}]}, "이미 있는"),
                               ({"unit_settings": [{"unit": d.unit_of("r1"), "hp": 5}]}, "이미 씁니다"),
                               ({"sprites": []}, "모르는 항목")):
                path = os.path.join(tmp, "x.json")
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(body, f)
                with self.assertRaisesRegex(CliError, word):
                    _build.load_extra(d, None, path)


def opted(name, change=lambda x: None, quicken=False):
    """예시 설계에 그 예시의 선택 항목을 켠 것. change 는 options 를 받아 고친다."""
    def on(x):
        x["options"] = _design.read_json(os.path.join(os.path.dirname(path_of(name)), "options.json"))["options"]
        if quicken:
            x["rules"]["spawn_gap_cycles"] = 1
            for r in x["rounds"]:
                r["count"] = 4
        change(x["options"])
    return changed(name, on)


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class OptionTest(unittest.TestCase):
    """선택 항목. 끄면 그대로이고, 켜면 적은 것만 달라진다."""

    def test_off_is_untouched(self):
        for name in EXAMPLES:
            plain, empty = design(name), changed(name, lambda x: x.update(options={}))
            for d in (plain, empty):
                text = "\n".join(_triggers.triggers(d))
                self.assertEqual((d.v_queue, _options.houses(d), _options.missions(d), _build.tops(d)), (_design.V_QUEUE, {}, [], {}))
                self.assertNotIn(_design.V_QUEUE_2, text)
                self.assertFalse(any(k.startswith("up ") for k in d.zone_boxes()))
                for role in d.defenders:
                    self.assertEqual(_build.saved_damage(d, role), (d.weapon(role)["damage"], None))
            self.assertEqual(_triggers.triggers(plain), _triggers.triggers(empty))
            # 켜면 더해질 뿐이다. 임무 목표와 시작 글, Armory 를 놓아 바뀐 변수 이름만 다르다
            on = opted(name)
            same = lambda d: collections.Counter(t.replace(_design.V_QUEUE_2, _design.V_QUEUE) for t in _triggers.triggers(d))
            gone, new = same(plain) - same(on), same(on) - same(plain)
            self.assertEqual((gone.total(), new.total()),
                             (1, 1 + (len(_options.missions(on)) + len(_options.lifts(on))) * on.players))
            self.assertIn("Set Mission Objectives", next(iter(gone)))

    def fill(self, w, m, where, p=1, more=0):
        for i, (k, n) in enumerate(m["needs"].items()):
            w.units[f"Player {p}", w.d.owned()[k], where] += n + (more if i == 0 else 0)

    def got(self, w, m, p=1):
        """미션 보상으로 받은 (미네랄, 유닛)."""
        o, who = w.d.owned(), f"Player {p}"
        return w.ore[who], {k: w.count(who, o[k], "spare" if k == "commander" else f"P{p} out") for k in m["give"] if k != "ore"}

    def test_missions_pay_once_each(self):
        for name in EXAMPLES:
            d = opted(name, quicken=True)
            for m in _options.missions(d):
                want = m["give"].get("ore", 0), {k: n for k, n in m["give"].items() if k != "ore"}
                w = World(d, seated=(1, 2)).start()
                w.ore["Player 1"] = w.ore["Player 2"] = 0
                self.fill(w, m, "P1 hold", more=-1)                       # 하나 모자라면 안 준다
                w.cycle(3)
                self.assertEqual(w.ore["Player 1"], 0)
                self.fill(w, {"needs": {next(iter(m["needs"])): 1}}, "P1 hold")
                total = w.count("Player 1", "Men", "P1 hold")
                self.assertEqual(total, sum(m["needs"].values()))
                w.cycle(3)
                if m["take"]:
                    self.assertEqual(w.ore["Player 1"], 0)                # 버튼을 눌러야 사라진다
                    w.press(1, "mix")
                self.assertEqual(self.got(w, m), want, m)
                self.assertEqual(w.count("Player 1", "Men", "P1 hold"), 0 if m["take"] else total)
                self.assertEqual(w.count("Player 1", "Men", "mix"), 0)
                self.assertEqual(w.ore["Player 2"], 0)                    # 남의 것으로는 안 된다
                w.take("Player 1", "Men", "P1 arena"); w.take("Player 1", "Men", "spare")
                w.ore["Player 1"] = 0
                self.fill(w, m, "P1 hold"); w.press(1, "mix"); w.cycle(_triggers.MIX_WAIT + 3)
                self.assertEqual(w.ore["Player 1"], 0)                    # 한 번뿐이다
                self.fill(w, m, "P2 hold", p=2); w.press(2, "mix") if m["take"] else w.cycle(3)
                self.assertEqual(self.got(w, m, 2), want)                 # 사람마다 한 번이다

    def test_taking_mission_needs_exactly_the_units(self):
        """더 올리면 아무것도 사라지지 않고 돌아온다. 조합식도 예전대로 된다."""
        for name in EXAMPLES:
            d = opted(name)
            m = next(m for m in _options.missions(d) if m["take"])
            w = World(d).start()
            w.ore["Player 1"] = 0
            self.fill(w, m, "P1 hold", more=1)
            total = w.count("Player 1", "Men", "P1 hold")
            w.press(1, "mix"); w.cycle(_triggers.MIX_WAIT + 2)
            self.assertEqual((w.ore["Player 1"], w.count("Player 1", "Men", "P1 out")), (0, total))
            for x in d.merges:
                w = World(d).start()
                self.fill(w, x, "P1 hold"); w.press(1, "mix")
                self.assertEqual(w.count("Player 1", d.unit_of(x["result"]), "P1 out"), 1)

    def test_lifted_house_comes_back(self):
        """뜨는 강화 건물은 길에 내려앉지 못한다. 제자리에 있으면 건드리지 않는다."""
        d = opted(FIRST)
        unit, = _options.lifts(d)
        w = World(d).start()
        w.units["Player 1", unit, "P1 lift"] = 1
        w.cycle(2)
        self.assertEqual(w.count("Player 1", unit, "P1 lift"), 1)
        w.units["Player 1", unit, "P1 lift"], w.units["Player 1", unit, "P1 c1"] = 0, 1
        w.cycle(1)
        self.assertEqual((w.count("Player 1", unit, "P1 lift"), w.count("Player 1", unit, "P1 c1")), (1, 0))

    def test_damage_left_after_three_levels(self):
        """3단계만큼 미리 빼고도 처음 피해가 남아야 한다. 안 그러면 저장할 수 없는 음수가 된다."""
        d = opted(FIRST)
        role = next(r for r in d.defenders if d.weapon(r)["line"] == 7)
        plain = d.weapon
        for damage, ok in ((5, False), (6, False), (10, True)):
            d.weapon = lambda r: {**plain(r), "damage": damage} if r == role else plain(r)
            d.options["upgrades"]["lines"][0]["percent"] = 30
            self.assertEqual(not any(f"{role} 의 한 발 피해가 {damage} 뿐이라 3번치" in b for b in _options.check(d)), ok)

    def test_mission_deadline(self):
        d = opted("ruins-bend", quicken=True)
        m = next(m for m in _options.missions(d) if "until" in m)
        for late in (0, 1):
            w = World(d).start()
            while w.round < m["until"] + late:
                w.next_round()
            w.ore["Player 1"] = 0
            self.fill(w, m, "P1 hold"); w.cycle(2)
            self.assertEqual(w.ore["Player 1"], 0 if late else m["give"]["ore"])

    def test_whole_game_still_ends(self):
        """미션을 하나도 안 해도 끝까지 가고, 이기고, 처음 돈은 그대로다."""
        for name in EXAMPLES:
            on, off = World(opted(name, quicken=True)).start(), World(quick(name)).start()
            for _ in on.d.rounds:
                on.next_round(); off.next_round()
            for w in (on, off):
                w.timer = 0; w.cycle(2)
                self.assertEqual(w.ended, {"Player 1": "Victory"})
            self.assertEqual((on.ore["Player 1"], on.kills["Player 1"]), (off.ore["Player 1"], off.kills["Player 1"]))

    def test_bad_options_are_refused(self):
        up = lambda o, i=0: o["upgrades"]["lines"][i]
        mi = lambda o, i=0: o["missions"]["list"][i]
        armory = lambda o: o["upgrades"]["houses"]["Terran Armory"]
        for word, change in {
            "options.boost: 모르는 선택 항목": lambda o: o.update(boost={}),
            "lines\\[0\\].price: 모르는 칸": lambda o: up(o).update(price=3),
            "lines\\[0\\].cost 가 없습니다": lambda o: up(o).pop("cost"),
            "take: 값의 꼴이 틀렸습니다": lambda o: mi(o).update(take="no"),
            "needs: 역할마다 1 이상": lambda o: mi(o).update(needs={"b2": 0}),
            "모르는 업그레이드": lambda o: up(o).update(line="laser"),
            "쓰는 유닛이 없어": lambda o: up(o).update(line="flyer"),
            "두 번 적었습니다": lambda o: up(o).update(line="vehicle"),
            "3분의 1 이하": lambda o: up(o).update(cost=5, step=2),
            "percent 는 2~30": lambda o: up(o).update(percent=50),
            "time 은 1~72": lambda o: up(o).update(time=90),
            "이 건물에서 여는 업그레이드가 없습니다": lambda o: o["upgrades"]["lines"].pop(0),
            "upgrades.houses 에 그 건물": lambda o: o["upgrades"]["houses"].pop("Terran Armory"),
            "보스 boss4 에 이미 쓰는 건물": lambda o: (up(o).update(line="ground"), o["upgrades"]["houses"].update(
                {"Protoss Forge": {"box": [16, 26, 19, 28], "name": "드라군 강화"}})),
            "3x2 상자": lambda o: armory(o).update(box=[29, 22, 33, 24]),
            "길을 막을 수 있습니다": lambda o: o["upgrades"]["houses"]["Terran Engineering Bay"].update(box=[32, 17, 36, 20]),
            "겹칩니다": lambda o: armory(o).update(box=[24, 22, 27, 24]),
            "없는 역할 z9": lambda o: mi(o).update(needs={"z9": 2}),
            "모두 2~8기": lambda o: mi(o).update(needs={"a1": 9}),
            "그냥 팔면 20원": lambda o: mi(o, 1).update(give={"ore": 20}),
            "조합식과 재료가 똑같아": lambda o: mi(o, 1).update(needs={"a1": 2, "commander": 1}),
            "until 은 1~40": lambda o: mi(o).update(until=41),
            "언제까지인지": lambda o: mi(o).update(until=9),
            "missions.text.take 가 없습니다": lambda o: o["missions"]["text"].pop("take"),
            "글에 '을\\(를\\)'": lambda o: o["missions"]["text"].update(done="{needs}을(를) 모았습니다"),
        }.items():
            with self.subTest(word), self.assertRaisesRegex(CliError, word):
                opted(FIRST, change)

    def test_quality_check_sees_the_options(self):
        """터무니없는 값은 모의가 거른다: 너무 비싼 강화, 공짜나 다름없는 강화, 저절로 되는 미션, 못 모으는 미션."""
        with tempfile.TemporaryDirectory() as tmp:
            d = opted(FIRST)
            spots = _terrain.measure(d, _terrain.paint(d, os.path.join(tmp, "t.scx")))[0]
        def dear(o):
            for x in o["upgrades"]["lines"]:
                x.update(cost=900)
            o["missions"]["list"] = [{"id": "free", "needs": {"a4": 1, "a2": 1}, "give": {"ore": 5}, "take": False},
                                     {"id": "far", "needs": {"e1": 3}, "give": {"ore": 900}, "take": False, "until": 8}]
            o["missions"]["text"]["by"] = ". {until}라운드까지"

        def cheap(o):
            for x in o["upgrades"]["lines"]:
                x.update(cost=1, step=0, percent=30, levels=60, time=1)
        for change, words in ((dear, ("강화를 써도 나아지는 것이 없습니다", "vehicle: 잘하는 사람도", "free: 노리면", "far: 노려도")),
                              (cheap, ("만으로 쉬움 난이도를",))):
            d = opted(FIRST, change)
            f, singles = balance.Field(d, spots), [x["role"] for x in d.common["picks"] if x["role"] in d.defenders]

            def rate(label, runs=balance.RUNS, **kw):
                rows = [balance.simulate(f, s, **kw) for s in range(min(runs, 6))]
                return sum(r["won"] for r in rows) / len(rows), rows, None
            told = "\n".join(balance.judge_options(f, rate, 1.0, {}, lambda s: None, [m["name"] for m in d.modes], singles))
            for word in words:
                with self.subTest(word):
                    self.assertIn(word, told)

    def test_upgrades_in_the_saved_map(self):
        """설계가 정한 업그레이드만 사람에게 열리고, 강화하지 않은 피해는 설계 그대로다. 이름을 고친 뒤에도 본다."""
        def mark(o):
            for x in (o["upgrades"]["text"], o["missions"]["text"], *o["upgrades"]["houses"].values()):
                x.update({k: "§" + v for k, v in x.items() if isinstance(v, str)})
        d = opted(FIRST, mark)
        with tempfile.TemporaryDirectory() as tmp:
            cli = _build.build(d, os.path.join(tmp, "m.scx"))
            self.assertEqual(_build.differs(d, cli), [])
            import fix_names
            fix_names.apply(cli.path)
            self.assertEqual((_build.differs(d, cli), _terrain.placed(cli), cli.roundtrip()), ([], [], True))
            sections, placed = _build.sections(cli), [(u["type_name"], u["owner"]) for u in cli.units()]
        pupx, unix = sections["PUPx"], sections["UNIx"]
        for p in range(12):
            tops = {u: pupx[p * 61 + u] for u in range(61) if pupx[p * 61 + u]}
            self.assertEqual(tops, _build.tops(d) if p < d.players else {})
            self.assertEqual({pupx[(12 + p) * 61 + u] for u in tops}, {3} if tops else set())
        for role in d.defenders:
            w = d.weapon(role)
            base, more = (struct.unpack_from("<H", unix, 3648 + w["weapon"] * 2 + 260 * i)[0] for i in (0, 1))
            if w["line"] in _options.upgrades(d):
                self.assertEqual(base + 3 * more, w["damage"], role)
                self.assertAlmostEqual(more / w["damage"], .2, delta=.05)
            else:
                self.assertEqual(base, w["damage"], role)
        for unit in _options.houses(d):
            self.assertEqual(sum(name == unit for name, _ in placed), d.players)
            self.assertEqual(unix[d.stats[unit]["id"]], 0)                # 기본값을 꺼야 지은 이름이 나온다
        lines = [ln for s in MapTest.strings(sections) for ln in s.splitlines()]
        for word in ("공격력", "모으기", "미션", "강화"):
            self.assertTrue(any(word in ln for ln in lines))
            self.assertEqual([ln for ln in lines if word in ln and "§" not in ln], [])
        self.assertEqual([ln for ln in lines if "{" in ln], [])

    def test_options_file_only_holds_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"options": {}, "rounds": []}, f)
            args = argparse.Namespace(design=path_of(FIRST), text=None, unit=[], options=path)
            with self.assertRaisesRegex(CliError, "options 칸 하나만"):
                _design.load(args)


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class MapTest(unittest.TestCase):
    """맵을 실제로 만들어 다시 읽는다."""

    def make(self, tmp, d, extra=((), None)):
        out = os.path.join(tmp, "m.scx")
        cli = _build.build(d, out, extra)
        self.assertTrue(cli.roundtrip())
        self.assertEqual(_build.differs(d, cli, extra[0]), [])       # 저장된 값이 설계와 같다
        sections = _build.sections(cli)
        text = cli.trigger_text()
        self.assertEqual(len(re.findall(r"^Trigger\(", text, re.M)), len(_triggers.triggers(d)) + len(extra[0]))
        self.assertLessEqual({"PUNI", "PUPx", "PTEx"}, set(sections))
        # 사람 칸에서 버튼 넷만 뽑을 수 있고, 업그레이드는 모두 막혀 있다
        self.assertFalse(any(sections["PUPx"][:61 * 26]))
        puni, presses = sections["PUNI"], {d.stats[d.button(k)]["id"] for k in _design.BUTTONS}
        for p in range(d.players):
            self.assertEqual({u for u in range(228) if puni[p * 228 + u]}, presses)
            self.assertEqual({u for u in range(228) if not puni[13 * 228 + p * 228 + u]}, presses)
            tech = {t for t in range(44) if sections["PTEx"][p * 44 + t]}
            self.assertEqual(tech, d.open_techs())
        return cli, sections, text

    @staticmethod
    def strings(sections):
        t = sections.get("STRx") or sections["STR "]
        f, w = ("I", 4) if "STRx" in sections else ("H", 2)
        n = struct.unpack_from("<" + f, t)[0]
        return {t[o:].split(b"\0")[0].decode("utf-8") for o in struct.unpack_from(f"<{n}{f}", t, w)}

    def test_every_korean_word_comes_from_the_design(self):
        """설계의 모든 글에 표시를 붙이면, 표시 없는 한글이 맵에 하나도 없어야 한다."""
        def mark(x):
            if isinstance(x, str):
                return "§" + x if x else x
            return {k: mark(v) for k, v in x.items()} if isinstance(x, dict) else [mark(v) for v in x]
        d = design("ruins-bend")
        d.text = mark(d.text)
        for m in d.modes:
            m["name"] = "§" + m["name"]
        with tempfile.TemporaryDirectory() as tmp:
            _, sections, _ = self.make(tmp, d)
        lines = [ln for s in self.strings(sections) for ln in s.splitlines() if re.search("[가-힣]", ln)]
        self.assertGreater(len(lines), 80)
        self.assertEqual([ln for ln in lines if "§" not in ln], [])
        self.assertEqual([ln for ln in lines if "{" in ln], [])

    def test_swapped_map_with_extras_leaves_nothing_behind(self):
        old = design()
        d = design(FIRST, "a3=Terran Wraith", "b3=Tom Kazansky (Wraith)", "r14=Protoss Dark Archon",
                   "r25=Ursadon (Ice World Critter)", "r31=Terran Marine", "r1=Bengalaas (Jungle Critter)", "a1=Jim Raynor (Marine)",
                   "r4=Infested Duran", "commander=Terran Civilian")
        d.text["title"] = "바꾼 제목"
        a, b = example(d, "bonus-enemy"), example(d, "hero-shop")
        with tempfile.TemporaryDirectory() as tmp:
            cli, sections, text = self.make(tmp, d, (a[0] + b[0], {k: a[1][k] + b[1][k] for k in a[1]}))
            placed = cli.run("unit", "list", cli.path)
            self.assertIn("hero", cli.run("location", "list", cli.path))
        everything = "\n".join(self.strings(sections))
        for unit in ("Terran Vulture", "Jim Raynor (Vulture)", "Terran SCV"):
            self.assertNotIn(f'"{unit}"', text)
            self.assertNotIn(unit, placed)
        self.assertNotIn(_design.MINE, text)                 # 벌처가 없으면 마인도 없다
        for word in (old.name("a3"), old.text["title"], "마인"):
            self.assertNotIn(word, everything)
        for word in ("바꾼 제목", "영웅 레이스", "우르사돈"):
            self.assertIn(word, everything)
        unix = sections["UNIx"]
        for r in d.defenders:
            w = d.weapon(r)
            self.assertEqual(struct.unpack_from("<H", unix, 3648 + w["weapon"] * 2)[0], w["damage"], r)
        stim = d.stats[d.unit_of("a1")]["id"]                # 체력이 곧 스팀팩 횟수다
        self.assertEqual(struct.unpack_from("<I", unix, 228 + stim * 4)[0] / 256, 10 * (d.stims("a1") + 1))

    def test_enemies_come_out_with_the_chosen_health(self):
        """난이도마다 게임이 읽을 프리셋에 그 난이도의 체력이 있다.

        트리거의 프리셋 번호 M 은 1부터라, 게임은 UPRP 의 M-1 번째 자리(하나에 20바이트)를 읽는다.
        """
        for d in (*map(design, EXAMPLES), *map(opted, EXAMPLES)):
            with self.subTest(d.text["title"], options=bool(d.options)), tempfile.TemporaryDirectory() as tmp:
                cli = _build.build(d, os.path.join(tmp, "m.scx"))
                sections, seen = _build.sections(cli), collections.defaultdict(set)
                for t in re.split(r"^//-+//\s*$", cli.trigger_text(), flags=re.M):
                    slots = re.findall(r"Create Unit with Properties\([^;]*,\s*(\d+)\s*\);", t)
                    if slots:
                        mode, = re.findall(rf'Deaths\("{_design.SYSTEM}", "{_design.V_MODE}", Exactly, (\d+)\)', t)
                        seen[int(mode)] |= {int(m) for m in slots}
                got = {}
                for mode, slots in seen.items():
                    m, = slots                                  # 난이도 하나는 프리셋 하나만 쓴다
                    valid, = struct.unpack_from("<H", sections["UPRP"], (m - 1) * 20 + 2)
                    got[mode] = sections["UPRP"][(m - 1) * 20 + 5] if valid & 2 else None      # 2: 체력을 정한다
                self.assertEqual(got, {i: m["hp"] for i, m in enumerate(d.modes, 1)})
                self.assertEqual({i for i in range(64) if sections["UPUS"][i]}, {m - 1 for slots in seen.values() for m in slots})

    def test_every_price_is_shown_by_its_pad(self):
        """돈을 쓰는 비콘마다 남은 양이 값과 같은 미네랄이 있다. 값은 설계를 따라가고, 캘 수 없고, 처음부터 보인다."""
        import check_map
        import compare_maps
        for name in EXAMPLES:
            d = changed(name, lambda x: (x["common"]["shops"][1].update(cost=77), x["rules"].update(gift_ore=13)))
            extra = example(d, "hero-shop") if name == FIRST else ((), None)
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                cli = _build.build(d, os.path.join(tmp, "m.scx"), extra)
                self.assertEqual(_terrain.placed(cli), [])
                self.assertEqual(check_map.hidden_prices(compare_maps.load(cli.path)), ([], []))
                g, units, common = _terrain.Ground(d, cli), cli.units(), d.common_boxes()
                minerals = [(u["x"] / 32, u["y"] / 32, u["resource"]) for u in units if u["type_name"].startswith("Mineral")]
                eyes = [(u["x"] / 32, u["y"] / 32) for u in units if u["type_name"] == "Map Revealer"]
                want = {**{f"shop{i}": s["cost"] for i, s in enumerate(d.common["shops"])}, **{f"send{p}": 13 for p in d.humans}}
                for key, cost in want.items():
                    x, y, amount = min(minerals, key=lambda m: math.dist(m[:2], _terrain.center(common[key])))
                    self.assertEqual(amount, cost, key)
                    self.assertFalse(any(g.walk(x - 1.95 + i / 4, y - 1.45 + j / 4) for i in range(16) for j in range(12)), key)
                    self.assertLess(min(math.dist((x, y), e) for e in eyes), 9.5, key)
                self.assertEqual(len(minerals), len(want) + (name == FIRST))

    def test_shop_without_a_price_is_refused(self):
        d = design()
        trigs, objects = example(d, "hero-shop")
        objects["units"] = [x for x in objects["units"] if "resource" not in x]
        with tempfile.TemporaryDirectory() as tmp:
            bad = _terrain.placed(_build.build(d, os.path.join(tmp, "m.scx"), (trigs, objects)))
        self.assertEqual(len(bad), 1, bad)
        self.assertRegex(bad[0], "'hero': 미네랄 40 .*안 보입니다")
        for word, change in (("names.sign_send", lambda x: x["text"]["names"].pop("sign_send")),
                             ("pad_draw 에 {draw_cost}", lambda x: x["text"]["names"].update(pad_draw="뽑기")),
                             ("pad_pick 에 {commander}", lambda x: x["text"]["names"].update(pad_pick="고르기"))):
            with self.subTest(word), self.assertRaisesRegex(CliError, word):
                changed(FIRST, change)

    def test_saved_value_that_differs_is_caught(self):
        """같은 유닛에 체력을 다르게 적으면 마지막 값만 남는다. 앞에서 못 거르더라도 다시 읽을 때 걸려야 한다."""
        d = design()
        d.rounds[1]["unit"] = d.rounds[0]["unit"]
        with tempfile.TemporaryDirectory() as tmp:
            bad = _build.differs(d, _build.build(d, os.path.join(tmp, "m.scx")))
        self.assertEqual(len(bad), 1)
        self.assertRegex(bad[0], "rounds 의 r1 .* hp")

    def test_same_design_same_map(self):
        d, rows = design("ruins-bend"), []
        with tempfile.TemporaryDirectory() as tmp:
            for i in range(2):
                cli = _terrain.paint(d, os.path.join(tmp, f"{i}.scx"))
                rows.append(cli.tiles(0, 0, *d.map["size"]))
        self.assertEqual(rows[0], rows[1])


if __name__ == "__main__":
    unittest.main()
