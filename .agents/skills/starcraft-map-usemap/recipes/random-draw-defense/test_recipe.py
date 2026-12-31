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
                               re.findall(r'\s*"[^"]*"|[^,]+', args) if a.strip()]))
        return out

    @staticmethod
    def here(at, where):
        return where in ("Anywhere", at) or where.endswith("arena") and at.split()[0] == where.split()[0]

    def kind(self, u, unit):
        men = u in self.d.stats and self.d.stats[u]["id"] < 106 and u != "Map Revealer"     # 건물은 106번부터다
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
               "Preserve Trigger", "Center View", "Minimap Ping", "Play WAV", "Set Alliance Status", "Run AI Script", "Comment"}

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
                        w.cycle(d.rules["mix_wait"] + 2)               # 안 맞으면 구역으로 돌려보낸다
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
                    self.assertEqual(w.hp[b["unit"]], d.modes[-1]["hp"])      # 몇 명이 하든 같다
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

    def test_boss_health_by_people_only_when_asked(self):
        """rules.scale_by_people 을 켠 맵만, 보스가 나올 때 남아 있는 사람 수에 맞춘다."""
        for d in self.both():
            d.rules["scale_by_people"] = True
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
        for bad, word in (("a1=Fenix (Zealot)", "사거리"),
                          ("r3=Protoss Dark Templar", "숨어"), ("a2=Terran Marine", "같은 유닛"),
                          ("zz=Terran Marine", "모르는 역할"), ("a1=Protoss Reaver", "무기"),
                          ("c1=Terran Siege Tank (Siege Mode)", "움직이는 유닛이 아닙니다"), ("commander=Zerg Mutalisk", "비콘을 벗어나"),
                          ("a4=Protoss Scout", "버튼"), ("btn_house=Terran Barracks", "zone.acts 의 비콘"), ("btn_house=Zerg Hive", "버튼으로 쓸 건물"),
                          ("r3=Zerg Extractor", "변수로 쓰는|움직이는 유닛이 아닙니다"), ("core=Zerg Extractor", "변수로 쓰는")):
            with self.subTest(bad), self.assertRaisesRegex(CliError, word):
                design(FIRST, bad)

    def test_designs_that_cannot_be_played(self):
        shallow = lambda x: (x.update(merges=x["merges"][:2]), [x["roles"]["defenders"].pop(k) for k in ("b3", "b4", "b5", "c1", "c2", "c3", "d1", "d2", "e1")],
                             x["roles"].update(materials={}), x["draw"].update(slots=["commander", "a1", "a2", "a3"]),
                             x["rules"].update(kill_rewards=[]), x["common"].update(picks=[p for p in x["common"]["picks"] if p["role"][0] in "ac"]))
        cases = {
            "합치면 손해": lambda x: x["roles"]["defenders"]["e1"].update(power=300),
            "재료가 똑같은 조합": lambda x: x["merges"][1].update(needs=dict(x["merges"][0]["needs"])),
            "인구": lambda x: x["roles"]["buttons"].update(pylons=5),
            "전기": lambda x: x["zone"]["boxes"].update(pylon=[29, 28, 31, 30]),
            "방 .* 밖에 있습니다": lambda x: x["common"].update(mix=[60, 60, 68, 65]),
            "분입니다.*bend.length": lambda x: x["rules"].update(round_time=200),
            "bend.merge 에 까닭": shallow,
            "얻을 길이 없는 역할: b1": lambda x: x["merges"].pop(0),
            "boss 를 할 길이 없습니다": lambda x: x["roles"]["buttons"].pop("boss"),
            "bend.speed: 풀 수 있는 것은": lambda x: x.update(bend={"speed": "빠르게"}),
            "까닭\\(사용자가 한 말\\)": lambda x: x.update(bend={"length": " "}),
            "rules.gift: 모르는 칸": lambda x: x["rules"].update(gift=3),
            "feel 에 easy": lambda x: x["modes"][0].update(feel="쉬움"),
            "공중을 치는 방어 유닛이 하나도": lambda x: (x["rounds"][2].update(unit="Zerg Mutalisk"), [v.update(unit=u) for v, u in zip(
                x["roles"]["defenders"].values(), ("Terran Vulture", "Jim Raynor (Vulture)", "Terran Siege Tank (Tank Mode)", "Edmund Duke (Tank Mode)"))],
                [x["roles"]["defenders"].pop(k) for k in list(x["roles"]["defenders"])[4:]]),
            "글에 '을\\(를\\)'": lambda x: x["text"]["messages"].update(drawn="{name}을(를) 뽑았습니다"),
            "비었거나 빠진 글": lambda x: x["text"]["messages"].update(boss=""),
            "못 쓰는 자리표 'cost'": lambda x: x["text"]["messages"].update(drawn="{cost}"),
        }
        for word, change in cases.items():
            with self.subTest(word), self.assertRaisesRegex(CliError, word):
                changed(FIRST, change)

    def test_copy_of_an_example_is_refused(self):
        """예시를 뒤집고 글만 고쳐도 걸린다. 사용자가 비슷하게 해 달라면 풀린다. 두 예시끼리는 안 걸린다."""
        data = _design.read_json(path_of(FIRST))
        data["zone"]["path"] = [[46 - x, y] for x, y in data["zone"]["path"]][::-1]
        data["text"]["messages"] = {k: v if k == "start" else v + " !" for k, v in data["text"]["messages"].items()}
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(CliError, "space-ring.design.json 와 너무 비슷합니다: 길"):
                _design.make(data, tmp)
            data["bend"] = {"copy": "그 맵이랑 똑같이 만들어 줘"}
            _design.make(data, tmp)

    def test_same_unit_with_two_values(self):
        def twice(x):
            x["rounds"][5]["unit"] = x["rounds"][0]["unit"]
        with self.assertRaisesRegex(CliError, "r6, rounds 의 r1: 같은 유닛"):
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

    def test_taste_is_told_not_refused(self):
        """한 라운드에 몰려 지는 것, 비는 라운드, 뒤처지는 유닛은 거절하지 않고 알려 준다."""
        d = design()

        def told(empty, falls):
            log = [(9, 0, 60 if empty and i < 3 else 0, {"b1": 1, "c1": i > 5, "d1": i > 12, "e1": i > 18}) for i in range(len(d.rounds))]
            team = [argparse.Namespace(log=log[:n], alive=n == len(log), merged=collections.Counter()) for n in falls or [len(log)]]
            tips = []
            balance.pace(d, [{"team": team}], {}, tips)
            return "\n".join(tips)
        self.assertNotRegex(told(False, [5, 5, 9, 9, 12, 12]), "거기만 벽|절반 넘게")
        self.assertRegex(told(True, None), "r1, r2, r3 는 절반 넘게")
        self.assertRegex(told(False, [7] * 9), "거기만 벽")

    def spoiled_terrain(self, tmp, old, new):
        shutil.copytree(os.path.dirname(path_of(FIRST)), os.path.join(tmp, "x"))
        file = os.path.join(tmp, "x", "terrain.py")
        with open(file, encoding="utf-8") as f:
            text = f.read()
        self.assertIn(old, text)
        with open(file, "w", encoding="utf-8") as f:
            f.write(text.replace(old, new))
        data = _design.read_json(os.path.join(tmp, "x", "design.json"))
        d = _design.make({**data, "bend": {"copy": "지형만 망친 것"}}, os.path.join(tmp, "x"))
        return "\n".join(_terrain.measure(d, _terrain.paint(d, os.path.join(tmp, "t.scx")))[1])

    def test_broken_terrain(self):
        lane = '    kit.lane("Low Platform", 2)\n'
        for old, new, word in (
                (lane, lane + '    kit.zone("Platform", lambda x, y: abs(x - 23) < 4 and y < 14)\n', "길이 .* 막혔거나 좁습니다"),
                (lane, "", "단에서 길로 걸어 내려갈 수 있습니다"),
                (lane, lane + '    kit.zone("Space", lambda x, y: 12.5 < x < 33.5 and 12.5 < y < 33.5 and not (16 < x < 30 and 16 < y < 30))\n',
                 "사거리 4칸 유닛이 길에 닿는 자리가"),
                ('    kit.lane(', '    kit.map("Platform", lambda x, y: abs(y - 37) < 4 and 30 < x < 60)\n    kit.lane(',
                 "draw 방에서 .* 걸어 나갈 수 있습니다"),
                ("    kit.decorate()", '    kit.flat("Platform", lambda x, y: True)', "텅 비어 보입니다")):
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
        for times, word in ((.3, "이하여야 함"), (6, "이상이어야 함")):
            d = design()
            for x in (*d.rounds, *d.bosses, *(b["guard"] for b in d.bosses if "guard" in b)):
                x["hp"] = int(x["hp"] * times)
            with self.subTest(times):
                self.assertRegex("\n".join(balance.judge(d, spots)[0]), word)
        # 느낌을 바꿔 적으면 같은 수치도 걸린다
        d = design()
        d.modes[0]["feel"] = "brutal"
        self.assertRegex("\n".join(balance.judge(d, spots)[0]), "쉬움 난이도는 brutal 인데")
        # 유닛 하나만 유난히 세면 알려 준다
        d = design()
        d.defenders["a4"]["power"] *= 3
        self.assertRegex("\n".join(balance.judge(d, spots)[1]["알림"]), "같은 단계의 으뜸")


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


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class OpenTest(unittest.TestCase):
    """설계로 고르는 규칙이 트리거로 정말 되는가. 예시 하나를 고쳐 가며 본다."""

    def run_all(self, w, **kw):
        for i in range(w.round + 1, len(w.d.rounds) + 1):
            w.next_round(**kw)
            self.assertEqual((w.round, w.ended, w.lost), (i, {}, []))

    @staticmethod
    def made(change, quicken=True):
        def on(x):
            change(x)
            if quicken:
                x["rules"]["spawn_gap_cycles"] = 1
                for row in x["rounds"]:
                    row["count"] = 4
        return changed(FIRST, on)

    def test_no_boss_no_gifts_no_picks_no_modes(self):
        """보스, 선물, 돈 보내기, 고르기, 난이도 고르기, 팔기를 모두 빼도 시작하고 끝난다. 방과 비콘도 함께 없어진다."""
        def bare(x):
            x["bosses"] = []
            for k in ("gifts", "sends", "picks", "shops", "modes"):
                x["common"].pop(k)
            x["modes"] = x["modes"][1:2]
            x["roles"]["buttons"] = {k: v for k, v in x["roles"]["buttons"].items() if k in ("house", "mix", "pylons")}
            x["zone"]["boxes"]["needs"] = []
            x["text"]["objectives"] = ["\x03목표", "\x06탈락\x02 \x07승리"]
        d = self.made(bare)
        self.assertEqual((set(d.rooms()), d.pad_kinds(), d.actions()), ({"draw", "mix"}, ["draw", "hold"], ["mix"]))
        for seats in ((1,), (3,), (1, 2, 3, 4)):
            w = World(d, seated=seats)
            w.cycle(3)
            self.assertEqual((w.deaths["Player 8", _design.V_MODE], w.round, w.ore[f"Player {seats[0]}"]), (1, 0, d.modes[0]["ore"]))
            self.run_all(w)
            w.timer = 0; w.cycle(2)
            self.assertEqual(w.ended, {f"Player {p}": "Victory" for p in seats})

    def test_mixing_in_the_zone(self):
        """조합 방 없이: 버튼을 누르면 비콘 위에서 바로 합치고, 비콘으로 하면 올려놓기만 하면 합친다. 안 맞으면 아무것도 안 사라진다."""
        def button(x):
            x["common"].pop("mix")

        def pad(x):
            button(x)
            x["roles"]["buttons"].pop("mix")
            x["zone"]["acts"] = {"mix": [28, 24, 32, 27]}
            x["pads"].update(mix="Zerg Flag Beacon")
            x["text"]["names"].update(pad_mix="조합 자리", pad_mode="조합 자리")
            x["text"]["objectives"] = [t for t in x["text"]["objectives"] if "b_mix" not in t]
            x["text"]["messages"]["start"].pop()
        for change, at, press in ((button, "P1 hold", True), (pad, "P1 do mix", False)):
            d = self.made(change)
            self.assertNotIn("mix", d.rooms())
            for m in d.merges:
                for more in (0, 1):
                    w = World(d).start()
                    for k, n in m["needs"].items():
                        w.units["Player 1", d.owned()[k], at] = n
                    w.units["Player 1", w.boss, at] += more
                    total = w.count("Player 1", "Men", at)
                    if press:
                        w.cycle(3)
                        self.assertEqual(w.count("Player 1", "Men", at), total)       # 버튼을 누르기 전에는 그대로다
                        w.press(1, "mix")
                    else:
                        w.cycle(d.rules["mix_wait"] + 3)
                    self.assertEqual(w.count("Player 1", d.owned()[m["result"]], "P1 out"), 1 - more, m)
                    self.assertEqual(w.count("Player 1", "Men", "P1 arena"), total if more else 1)

    def test_jobs_by_pads(self):
        """버튼 건물 없이 구역의 비콘만으로 팔고, 합치러 보내고, 주러 보내고, 보스에게 보낸다."""
        def pads(x):
            x["roles"]["buttons"] = {}
            x["zone"]["acts"] = {"sell": [14, 18, 18, 20], "mix": [28, 18, 32, 20], "trade": [14, 24, 18, 26], "boss": [28, 24, 32, 26]}
            x["pads"] = {"draw": "Terran Beacon", "shop": "Terran Flag Beacon", "pick": "Zerg Beacon", "move": "Protoss Flag Beacon", "mode": "Zerg Flag Beacon",
                         **{k: "Protoss Beacon" for k in ("sell", "mix", "trade", "boss")}}
            x["text"]["names"].update({f"pad_{k}": "팔기 / 조합 / 선물 / 보스" for k in ("sell", "mix", "trade", "boss")})
            x["text"]["objectives"] = [t for t in x["text"]["objectives"] if "b_" not in t]
            x["text"]["messages"].update(start=["\x03뽑기"], boss="\x06{name}\x02 {until}")
        d = self.made(pads)
        self.assertEqual((d.presses, d.anchor), ([], "out"))
        unit = d.owned()["b1"]
        for k, to in (("mix", "mix"), ("trade", "trade"), ("boss", "arrive")):
            w = World(d).start()
            w.units["Player 1", unit, f"P1 do {k}"] = 2
            w.cycle()
            self.assertEqual(w.count("Player 1", unit, to), 2)
        w = World(d).start()
        w.ore["Player 1"] = 0
        w.units["Player 1", unit, "P1 do sell"] = 2
        w.cycle(3)
        self.assertEqual((w.count("Player 1", unit), w.ore["Player 1"]), (0, 2 * d.defenders["b1"]["refund"]))

    def test_mixed_rush_and_many_gates(self):
        """한 라운드에 여러 무리가 저마다의 간격, 한 번에 나오는 수, 나오는 자리, 늦게 나오는 때로 나온다."""
        def mixed(x):
            x["rounds"][0].update(count=6, gap=4, burst=3, **{"with": [{"unit": "Zerg Mutalisk", "count": 2, "hp": 90, "at": 4, "gap": 1},
                                                                      {"unit": "Zerg Ultralisk", "count": 1, "hp": 2200, "start": 20, "at": 2}]})
            x["modes"][2]["count"] = 200
            x["rules"]["spawn_gap_cycles"] = 4
            x["modes"][2]["pay"] = 50
            x["text"]["foe"] = "{name} {count}"
            x["text"]["unit_names"]["Zerg Mutalisk"] = "뮤탈"
            for k in ("first_round", "round", "last_round", "next"):
                x["text"]["messages"][k] = "\x03{what}"
        d = self.made(mixed, quicken=False)
        for mode, times in ((1, 1), (3, 2)):
            w = World(d, seated=(2,)).start(mode)
            w.ore["Player 2"] = 0
            w.timer = 0; w.cycle(2)
            here = lambda u, c: w.count("Player 7", u, f"P2 c{c}")
            self.assertEqual((here("Terran SCV", 0), here("Zerg Mutalisk", 4), here("Zerg Ultralisk", 2)), (3, 1, 0))
            w.cycle(4)
            self.assertEqual((here("Terran SCV", 0), here("Zerg Mutalisk", 4)), (6, 2 * times))
            w.cycle(60)
            self.assertEqual((here("Terran SCV", 0), here("Zerg Mutalisk", 4), here("Zerg Ultralisk", 2)), (6 * times, 2 * times, times))
            self.assertEqual(w.ore["Player 2"], d.rounds[0]["ore"] // times)
            self.assertIn("SCV 6, 뮤탈 2, 울트라 1", w.said["Player 2"][-2])

    def test_boss_that_walks_the_lane(self):
        """보스 방 없이 저마다의 길에 하나씩 나온다. 못 잡으면 정한 대로: 그 사람만 탈락, 그냥 사라짐, 돈을 뺏고 사라짐."""
        def walk(fail):
            def change(x):
                x["bosses"] = [{"id": "big", "unit": "Matriarch (Queen)", "hp": 9000, "from": 3, "until": 5, "ore": 70, "fail": fail}]
                x["roles"]["buttons"].pop("boss")
                x["zone"]["boxes"]["needs"] = x["zone"]["boxes"]["needs"][1:]
                x["roles"]["buttons"]["trade"] = {"unit": "Protoss Arbiter"}
                x["text"]["names"]["big"] = "여왕"
                x["text"]["unit_names"]["Matriarch (Queen)"] = "여왕"
                x["text"]["messages"].update(boss_walker="\x06{name} {until}", boss_left="\x06{name} -{ore}")
                x["text"]["objectives"] = [t for t in x["text"]["objectives"] if "b_boss" not in t]
            return change
        for fail in ("lose", "leave", {"ore": 30}):
            d = self.made(walk(fail))
            self.assertNotIn("boss", d.rooms())
            w = World(d, seated=(1, 3)).start()
            while w.round < 3:
                w.next_round()
            w = World(d, seated=(1, 3)).start()
            foes = lambda p: w.count("Player 7", "Matriarch (Queen)", f"P{p} arena")
            while w.round < 4:
                w.timer = 0; w.cycle(4)
                for p in (1, 3):
                    w.take("Player 7", d.rounds[w.round - 1]["unit"], f"P{p} arena")
            self.assertEqual((foes(1), foes(3)), (1, 1))
            ore = dict(w.ore)
            w.take("Player 7", "Matriarch (Queen)", "P3 arena"); w.cycle(2)
            self.assertEqual((w.ore["Player 3"] - ore["Player 3"], w.ore["Player 1"] - ore["Player 1"]), (70, 0))
            w.timer = 0; w.cycle(4)
            self.assertEqual((foes(1), w.ended), (0, {}))
            gone = w.count("Player 1", d.unit_of("core")) == 0
            self.assertEqual(gone, fail == "lose")
            pay = d.rounds[4]["ore"]
            if fail != "lose":
                self.assertEqual(w.ore["Player 1"] - ore["Player 1"], pay - (30 if isinstance(fail, dict) else 0))
            self.run_all(w)
            w.timer = 0; w.cycle(2)
            self.assertEqual(w.ended, {"Player 1": "Victory", "Player 3": "Victory"})

    def test_building_that_leaves_instead_of_ending_the_game(self):
        for fail, cost in (("leave", 0), ({"ore": 15}, 15)):
            def change(x):
                x["bosses"] = x["bosses"][:1] + x["bosses"][2:3]
                for b in x["bosses"]:
                    b["fail"] = fail
                x["text"]["messages"]["boss_left"] = "\x06{name} -{ore}"
            d = self.made(change)
            w, b = World(d, seated=(1, 2)).start(), d.bosses[0]
            while w.round < b["until"] - 1:
                w.next_round(bosses=False)
            before = w.ore["Player 2"]
            w.next_round(bosses=False)
            self.assertEqual((w.count("Player 7", b["unit"]), w.ended, w.ore["Player 2"]), (0, {}, before + d.rounds[w.round - 1]["ore"] - cost))
            self.run_all(w, bosses=False)                     # 둘째 보스도 나왔다가 사라진다
            w.timer = 0; w.cycle(2)
            self.assertEqual(w.ended, {"Player 1": "Victory", "Player 2": "Victory"})

    def test_other_endings(self):
        """clear 는 다 잡는 순간, boss 는 마지막 보스를 잡는 순간 이기고, 시간이 다 되면 진다. 나간 사람을 기다리지 않는다."""
        def end(how, walker=False):
            def change(x):
                x["rules"]["end"] = how
                x["text"]["messages"]["time_up"] = "\x06시간 끝"
                if walker:
                    x["bosses"].append({"id": "last", "unit": "Matriarch (Queen)", "hp": 9000, "from": 38, "until": 40, "ore": 0})
                    x["text"]["unit_names"]["Matriarch (Queen)"] = "여왕"
                    x["text"]["messages"]["boss_walker"] = "\x06{name} {until}"
            return self.made(change)
        for d, unit, start in ((end("clear"), None, 40), (end("boss"), "Xel'Naga Temple", 35), (end("boss", True), "Matriarch (Queen)", 38)):
            for left in (False, True):
                for late in (False, True):
                    with self.subTest(d.rules["end"], unit=unit, left=left, late=late):
                        w = World(d, seated=(1, 2, 3)).start()
                        while w.round < start - 1:
                            w.next_round()
                        w.timer = 0; w.cycle(3)
                        if left:
                            w.leave(3)                       # 이 사람의 길에는 적이 남고, 나올 적도 남아 있다
                        w.cycle(6)
                        rest = {f"Player {p}": "Defeat" if late else "Victory" for p in ((1, 2) if left else (1, 2, 3))}
                        self.assertEqual(w.ended, {})
                        if late and unit:
                            continue                         # 기한이 먼저 온다. 다른 시험에서 본다
                        if late:
                            w.timer = 0; w.cycle(3)
                        elif unit:
                            guard = d.bosses[-1].get("guard")
                            if guard:
                                w.take("Player 7", guard["unit"]); w.cycle(2)
                            for p in (1, 2) if left else (1, 2, 3):
                                w.take("Player 7", unit, f"P{p} arena")
                            w.take("Player 7", unit, "boss")
                            w.cycle(3)
                        else:
                            w.take("Player 7", "Men", "P1 arena"); w.cycle(2)
                            self.assertEqual(w.ended, {})    # 한 사람만 다 잡아서는 안 끝난다
                            for p in (2,) if left else (2, 3):
                                w.take("Player 7", "Men", f"P{p} arena")
                            w.cycle(3)
                        self.assertEqual((w.ended, w.lost), (rest, []))

    def test_random_merge_start_units_and_sounds(self):
        def change(x):
            x["merges"][0] = {"results": ["b1", "b1", "b2", None], "needs": {"a1": 2, "commander": 1}, "hidden": True}
            x["roles"]["defenders"]["a1"]["power"] = 15
            x["rules"]["start"] = {"a1": 2, "ore": 7}
            x["text"]["messages"]["merge_failed"] = "\x06꽝"
            x["text"]["sounds"] = {"merge_failed": "sound\\Misc\\Buzz.wav"}
        d = self.made(change)
        self.assertNotIn("마린 2", _triggers.objectives(d))
        w, got = World(d, seated=(1, 2)).start(), collections.Counter()
        self.assertEqual((w.count("Player 2", d.unit_of("a1"), "P2 out"), w.ore["Player 2"]), (2, d.modes[0]["ore"] + 7))
        self.assertIn('Play WAV("sound\\\\Misc\\\\Buzz.wav", 0)', "\n".join(_triggers.triggers(d)))
        for _ in range(240):
            w.take("Player 1", "Men", "P1 arena")
            w.units["Player 1", d.unit_of("a1"), "P1 hold"], w.units["Player 1", w.boss, "P1 hold"] = 2, 1
            w.press(1, "mix")
            left = w.take("Player 1", "Men", "P1 out")
            got[next((u for u in left if left[u]), None)] += 1
        self.assertEqual(set(got), {d.unit_of("b1"), d.unit_of("b2"), None})
        d.text["sounds"]["merged"] = "sound\\Misc\\NoSuch.wav"
        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(CliError, "sounds.merged: 설치본에"):
            _build.build(d, os.path.join(tmp, "m.scx"))
        self.assertAlmostEqual(got[d.unit_of("b1")] / 240, .5, delta=.12)

    def test_the_city_example_plays_to_the_end(self):
        """네모 타일 예시(버튼 없음, 두 문, 길 보스, 보스를 잡으면 끝)를 어느 자리에 앉아도, 한 명이 나가도 끝까지 한다."""
        for seats, gone in (((1,), None), ((3,), None), ((1, 2, 3), 2)):
            d = _design.design(path_of("back-alley"))
            w = World(d, seated=seats)
            w.cycle(3)
            self.assertEqual((w.round, w.count(f"Player {seats[0]}", d.unit_of("a1"))), (0, 1))
            while not w.ended:
                self.assertLess(w.round, len(d.rounds) + 1)
                w.timer = 0; w.cycle(400)                     # 두 문에서 다 나온다
                if gone and w.round == 7:
                    w.leave(gone); gone = None
                for p in seats:
                    if f"Player {p}" not in w.left:
                        w.kills[f"Player {p}"] += sum(w.take("Player 7", "Men", f"P{p} arena").values())
                w.cycle(3)
            self.assertEqual((w.round, w.lost), (len(d.rounds), []))
            self.assertEqual(w.ended, {f"Player {p}": "Victory" for p in seats if f"Player {p}" not in w.left})

    def test_square_terrain_and_samples_without_a_place(self):
        """타일로 깐 벽은 새지 않고, 견본 자리는 안 적으면 벽과 비콘을 피해 찾는다."""
        d = _design.design(path_of("back-alley"))
        with tempfile.TemporaryDirectory() as tmp:
            cli = _build.build(d, os.path.join(tmp, "m.scx"))
            self.assertEqual((_build.differs(d, cli), _terrain.measure(d, cli)[1], _terrain.placed(cli), cli.roundtrip()), ([], [], [], True))
            d = changed(FIRST, lambda x: [p.pop("sample") for p in x["common"]["picks"]])
            cli = _build.build(d, os.path.join(tmp, "n.scx"))
            self.assertEqual(_terrain.placed(cli), [])
            self.assertEqual(len(_terrain.samples(d, cli)), len(d.picks))

    def test_only_what_you_need_is_seen_at_first(self):
        """남의 구역과 조합·선물·보스 방은 처음에 안 보인다. 보스 방은 보스가 나올 때 열린다."""
        d = design()
        with tempfile.TemporaryDirectory() as tmp:
            cli = _build.build(d, os.path.join(tmp, "m.scx"))
            eyes = [(u["owner"], u["x"] / 32, u["y"] / 32) for u in cli.units() if u["type_name"] == "Map Revealer"]
            self.assertNotIn("시야 공유", cli.run("force", "list", cli.path).split("\n")[0])
        for who, x, y in eyes:
            mine = _terrain.in_box(d.box(who, [0, 0, *d.zone["size"]]), x, y)
            self.assertTrue(mine or any(_terrain.in_box(d.rooms()[k], x, y) for k in ("draw", "pick")), (who, x, y))
        w = World(d, seated=(1, 2)).start()
        while w.round < d.bosses[0]["from"]:
            w.next_round(bosses=False)
        self.assertEqual([w.count(f"Player {p}", "Map Revealer", "boss") for p in (1, 2)], [1, 1])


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
                self.assertEqual((_options.houses(d), _options.missions(d), _build.tops(d)), ({}, [], {}))
                self.assertFalse(any(k.startswith("up ") for k in d.zone_boxes()))
                self.assertTrue(all(_options.bonus(d, role) == 0 for role in d.defenders))
            self.assertEqual(_triggers.triggers(plain), _triggers.triggers(empty))
            # 켜면 더해질 뿐이다. 임무 목표와 시작 글만 다르다
            on = opted(name)
            same = lambda d: collections.Counter(_triggers.triggers(d))
            gone, new = same(plain) - same(on), same(on) - same(plain)
            self.assertEqual((gone.total(), new.total()), (1, 1 + (len(_options.missions(on)) + len(on.floats())) * on.players))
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
                self.fill(w, m, "P1 hold"); w.press(1, "mix"); w.cycle(d.rules["mix_wait"] + 3)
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
            w.press(1, "mix"); w.cycle(d.rules["mix_wait"] + 2)
            self.assertEqual((w.ore["Player 1"], w.count("Player 1", "Men", "P1 out")), (0, total))
            for x in d.merges:
                w = World(d).start()
                self.fill(w, x, "P1 hold"); w.press(1, "mix")
                self.assertEqual(w.count("Player 1", d.unit_of(x["result"]), "P1 out"), 1)

    def test_lifted_house_comes_back(self):
        """뜨는 강화 건물은 길에 내려앉지 못한다. 제자리에 있으면 건드리지 않는다."""
        d = opted(FIRST)
        self.assertEqual(set(d.floats()), {"Terran Engineering Bay", "Terran Science Facility"})
        for i, unit in enumerate(d.floats()):
            w = World(d).start()
            w.units["Player 1", unit, f"P1 lift{i}"] = 1
            w.cycle(2)
            self.assertEqual(w.count("Player 1", unit, f"P1 lift{i}"), 1)
            w.units["Player 1", unit, f"P1 lift{i}"], w.units["Player 1", unit, "P1 c1"] = 0, 1
            w.cycle(1)
            self.assertEqual((w.count("Player 1", unit, f"P1 lift{i}"), w.count("Player 1", unit, "P1 c1")), (1, 0))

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
            "percent 는 2~100": lambda o: up(o).update(percent=150),
            "2단계부터 Terran Science Facility 가 있어야": lambda o: o["upgrades"].pop("needs"),
            "time 은 1~72": lambda o: up(o).update(time=90),
            "이 건물에서 여는 업그레이드가 없습니다": lambda o: o["upgrades"]["lines"].pop(0),
            "upgrades.houses 에 그 건물": lambda o: o["upgrades"]["houses"].pop("Terran Armory"),
            "보스 boss4 에 이미 쓰는 건물": lambda o: (up(o).update(line="ground"), o["upgrades"]["houses"].update(
                {"Protoss Forge": {"box": [16, 26, 19, 28], "name": "드라군 강화"}})),
            "3x2 상자": lambda o: armory(o).update(box=[29, 22, 33, 24]),
            "길을 막을 수 있습니다": lambda o: o["upgrades"]["houses"]["Terran Engineering Bay"].update(box=[33, 17, 37, 20]),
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
            o["missions"]["list"] = [{"id": "far", "needs": {"e1": 3}, "give": {"ore": 900}, "take": False, "until": 8}]
            o["missions"]["text"]["by"] = ". {until}라운드까지"

        def cheap(o):
            for x in o["upgrades"]["lines"]:
                x.update(cost=1, step=0, percent=60, levels=60, time=1)
        for change, words in ((dear, ("vehicle: 올리는 사람이", "far: 노려도")), (cheap, ("만으로 어려움 난이도를",))):
            bad, note = balance.judge(opted(FIRST, change), spots)
            for word in words:
                with self.subTest(word):
                    self.assertIn(word, "\n".join([*bad, *note["알림"]]))

    def test_upgrades_in_the_saved_map(self):
        """설계가 정한 업그레이드만 사람에게 열리고, 강화하지 않은 피해는 설계 그대로다. 이름을 고친 뒤에도 본다."""
        def mark(o):
            for x in (o["upgrades"]["text"], o["missions"]["text"], *o["upgrades"]["houses"].values(), *o["upgrades"]["needs"].values()):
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
            self.assertEqual({pupx[(12 + p) * 61 + u] for u in tops}, {0} if tops else set())
        for role in d.defenders:
            w = d.weapon(role)
            base, more = (struct.unpack_from("<H", unix, 3648 + w["weapon"] * 2 + 260 * i)[0] for i in (0, 1))
            if w["line"] in _options.upgrades(d):
                self.assertAlmostEqual(more / w["damage"], .2, delta=.05)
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
            args = argparse.Namespace(design=path_of(FIRST), text=None, unit=[], options=path, against=[])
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
        puni, presses = sections["PUNI"], {d.stats[d.button(k)]["id"] for k in d.presses}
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
