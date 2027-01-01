#!/usr/bin/env python3
"""자체 검사. python3 test_recipe.py [묶음 ...]  (SPLASH_CLI, SC_INSTALL 이 있어야 한다)

진행은 트리거 글을 한 바퀴씩 풀어 보는 작은 해석기로 본다. 게임을 돌리는 것이 아니다.
Built 와 Balance 는 오래 걸리니 나눠 돌린다.
"""
import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import recipe  # noqa: E402
from recipe import EYE, SYSTEM, balance, land, plan  # noqa: E402

EXAMPLES = os.path.join(recipe.HERE, "examples")
FIELD, CANYON, ROOMS, LAKE = ALL = [plan.load(os.path.join(EXAMPLES, n + ".json")) for n in ("long-field", "canyon", "three-rooms", "lake")]
STATS = recipe.unit_stats()
SLOTS = {k: "slot-" + k for k in recipe.SLOTS + recipe.FREE}


def ready(d):
    """검사가 채우는 칸까지 채운 설계."""
    d["_labs"] = recipe.labs(d, STATS, recipe.resolve(d, STATS))
    return d


for _d in ALL:
    ready(_d)


def raw(d):
    """설계 파일에 적힌 꼴."""
    with open(d["_path"], encoding="utf-8") as f:
        return json.load(f)


def changed(base, change):
    """설계만 고친 새 설계."""
    d = dict(raw(base), _path=os.path.join(EXAMPLES, "x.json"))      # 예시와 닮았는지는 따로 본다
    change(d)
    return ready(plan.prepare(d))


def args_of(line):
    name, inside = re.match(r"\s*([^(]+)\((.*)\);\s*$", line).groups()
    parts = re.findall(r'"(?:[^"\\]|\\.)*"|[^,]+', inside)
    return name.strip(), [p.strip().strip('"') for p in parts if p.strip()]


def parse(text):
    out = []
    for block in re.split(r"\n*//-+//\n*", text.strip()):
        if not block.strip():
            continue
        who, rest = re.match(r"Trigger\((.*?)\)\{\n(.*)\}$", block.strip(), re.S).groups()
        cond, act = rest.split("\nActions:\n")
        out.append((re.findall(r'"([^"]+)"', who),
                    [args_of(l) for l in cond.splitlines()[1:] if l.strip()],
                    [args_of(l) for l in act.splitlines() if l.strip()]))
    return out


class Sim:
    def __init__(self, d, humans, extra=(), text=None, slots=SLOTS):
        """text 는 저장한 맵에서 꺼낸 트리거 글이다. 주지 않으면 설계에서 바로 만든다."""
        self.d, self.slots = d, slots
        self.t = parse(text or recipe.scmap.TRIGGER_SEP.join([recipe.triggers(d, SLOTS)] + [recipe.fill_extra(x, d, SLOTS) for x in extra]))
        self.inside = set()                 # (플레이어, 로케이션)
        self.humans = [f"Player {i}" for i in humans]
        self.units, self.deaths = {}, {}
        self.ignored = []                   # 게임이 무시했을 액션
        self.ore, self.log, self.end, self.cycle, self.timer = {}, [], {}, 0, 0
        self.spent, self.where, self.hit, self.hunted = set(), {}, {}, []

    def men(self, p, unit):
        return sum(n for (q, u), n in self.units.items() if q == p and (u == unit or unit in ("Any unit", "Men") and u != EYE))

    def live(self, p):
        """게임이 받아 주는 자리인가: 지금 들어와 있는 사람과 컴퓨터뿐이다.
        P9~P12, 안 쓰는 자리, 빈 사람 자리, 나갔거나 진 사람 자리에 하는 일은 무시된다."""
        return p == SYSTEM or p in self.humans and self.end.get(p) != "Defeat"

    def leave(self, p):
        """판 도중에 나간다. 트리거가 멈추고 유닛은 중립이 되며, 데스 값은 옛 값으로 남는다."""
        self.humans.remove(p)
        self.kill([p])

    def ok(self, me, c):
        name, a = c
        cmp = lambda have, how, n: {"Exactly": have == int(n), "At least": have >= int(n), "At most": have <= int(n)}[how]
        who = me if a and a[0] == "Current Player" else a[0] if a else None
        return {"Always": lambda: True, "Elapsed Time": lambda: cmp(self.cycle * 2, *a), "Countdown Timer": lambda: cmp(self.timer, *a),
                "Deaths": lambda: cmp(self.deaths.get((who, a[1]), 0), a[2], a[3]),
                "Bring": lambda: cmp(int((who, a[2]) in self.inside), a[3], a[4]),
                "Accumulate": lambda: cmp(self.ore.get(who, 0), a[1], a[2]),
                "Command": lambda: cmp(self.men(who, a[1]), a[2], a[3])}[name]()

    def act(self, me, name, a):
        who = me if a and a[0] == "Current Player" else a[0] if a else None
        if str(who).startswith("Player ") and not self.live(who):
            self.ignored.append((name, *a))
            return
        if name.startswith("Create Unit"):
            self.units[who, a[1]] = self.units.get((who, a[1]), 0) + int(a[2])
            self.log.append((self.cycle, who, f"+{a[1]} {a[3]}"))
        elif name == "Move Unit":
            self.where[who] = a[-1]
            if a[3].startswith("spot"):
                self.inside.discard((who, a[3]))
        elif name == "Remove Unit":
            self.units = {k: v for k, v in self.units.items() if k[0] != who or (k[1] == EYE) != (a[1] == EYE)}
        elif name == "Set Deaths":
            old = self.deaths.get((who, a[1]), 0)
            self.deaths[who, a[1]] = {"Set To": int(a[3]), "Add": old + int(a[3]), "Subtract": max(0, old - int(a[3]))}[a[2]]
        elif name == "Set Resources":
            self.ore[who] = {"Set To": 0}.get(a[1], self.ore.get(who, 0)) + int(a[2]) * (-1 if a[1] == "Subtract" else 1)
        elif name == "Set Countdown Timer":
            self.timer = int(a[1])
        elif name == "Modify Unit Hit Points":
            self.hit[who] = self.cycle
        elif name == "Move Location":
            self.hunted.append(who)
        elif name == "Display Text Message":
            self.log.append((self.cycle, me, a[-1]))
        elif name in ("Victory", "Defeat"):
            self.end[me] = name

    def step(self, n=1):
        for _ in range(n):
            self.cycle += 1
            self.timer = max(0, self.timer - 1)
            for p in [p for p in self.humans if self.live(p)] + [SYSTEM]:
                for i, (owners, conds, acts) in enumerate(self.t):
                    if p in owners and (i, p) not in self.spent and all(self.ok(p, c) for c in conds):
                        for name, a in acts:
                            self.act(p, name, a)
                        if acts[-1][0] != "Preserve Trigger":
                            self.spent.add((i, p))

    @property
    def stage(self):
        return self.deaths.get((SYSTEM, self.slots["stage"]), 0)

    def until_fight(self):
        for _ in range(200):
            self.step()
            if self.end or self.deaths.get((SYSTEM, self.slots["phase"])) == recipe.FIGHT:
                break
        return self.stage

    def clear(self):
        """지금 단계의 목표를 이룬다. 뒤에 오는 떼도 나오는 대로 잡는다."""
        n, goal = self.stage, self.d["stages"][self.stage - 1]["goal"]
        for _ in range(400):
            if goal["kind"] != "survive":
                self.kill([SYSTEM])
            self.step()
            if self.stage != n or self.deaths[SYSTEM, self.slots["phase"]] in (recipe.WON, recipe.LOST) or self.end:
                return

    def kill(self, who):
        self.units = {k: v for k, v in self.units.items() if k[0] not in who or k[1] == EYE}

    def finish(self):
        """끝까지 깬다. 지나온 단계 번호를 돌려준다."""
        seen = []
        while not self.end and len(seen) < 50:
            seen.append(self.until_fight())
            self.clear()
            self.step(3 if self.stage == len(self.d["stages"]) else 0)
        return seen


def amount(d, stage, line, people):
    return plan.amount(d, d["stages"][stage - 1]["foes"][line], people)


def own(d, i):
    seat = d["crew"][i]
    return d["roles"][seat["role"]]["unit"], seat["count"]


class Flow(unittest.TestCase):
    def test_win_every_stage(self):
        """어느 자리에 몇 명이 앉아도 끝까지 가고, 돈과 유닛과 적 수가 설계대로다."""
        for d in ALL:
            for humans in ([1], [7], [1, 3], [2, 4, 6, 7], list(range(1, d["players"] + 1))):
                s, purse = Sim(d, humans), d["rules"]["start_ore"]
                for n, stage in enumerate(d["stages"], 1):
                    self.assertEqual(s.until_fight(), n)
                    first = sum(plan.amount(d, f, len(humans)) * len(f["at"]) for f in plan.waves(stage)[0][1])
                    self.assertEqual(s.men(SYSTEM, "Men"), first)      # 남아 있는 사람 수만큼 는다. 죽은 사람도 센다
                    for p in s.humans:
                        self.assertEqual(s.men(p, "Men"), own(d, int(p[-1]) - 1)[1])
                        self.assertEqual(s.ore.get(p, 0), purse)
                    if d["rules"]["revive"]:            # 하나가 죽어도 끝나지 않고 다음 단계에서 돌아온다
                        s.kill(s.humans[1:])
                        s.step()
                    self.assertFalse(s.end)
                    s.clear()
                    purse += plan.rewards(d)[n - 1]
                s.step(3)
                self.assertEqual(s.end, {p: "Victory" for p in s.humans})

    def test_someone_leaves(self):
        """누가 언제 나가도 남은 사람은 끝까지 깨고, 남은 사람이 다 죽으면 진다."""
        for d in ALL:
            for gone in ("Player 1", "Player 7"):
                for steps in range(6):              # 깬 직후의 박자마다 나가 본다
                    s = Sim(d, [1, 7])
                    s.until_fight()
                    s.clear()
                    s.step(steps)
                    s.leave(gone)
                    s.finish()
                    self.assertEqual(s.end, {p: "Victory" for p in s.humans})
                s = Sim(d, [1, 7])
                s.until_fight()
                s.leave(gone)
                s.step()
                self.assertFalse(s.end)
                for _ in range(d["rules"]["lives"] + 1):
                    s.until_fight()
                    s.kill(s.humans)
                    s.step(2)
                s.step(2)
                self.assertEqual(s.end, {p: "Defeat" for p in s.humans})

    def test_lives(self):
        """전멸하면 목숨을 쓰고 그 단계를 다시 한다. 돈은 다시 안 주고, 다 쓰면 진다."""
        s = Sim(ROOMS, [1, 2])
        s.until_fight()
        s.clear()
        self.assertEqual(s.until_fight(), 2)
        ore = dict(s.ore)
        for left in (1, 0):
            s.kill(s.humans)
            self.assertEqual((s.until_fight(), s.ore), (2, ore))
            self.assertEqual(s.men(SYSTEM, "Protoss Zealot"), 2 * amount(ROOMS, 2, 0, 2))
            self.assertEqual([s.men(p, "Men") for p in s.humans], [1, 1])
            self.assertIn(f"\\x04{left}개", " ".join(x for _, _, x in s.log))
        s.kill(s.humans)
        s.step(3)
        self.assertEqual(set(s.end.values()), {"Defeat"})

    def test_rest_and_waves(self):
        """쉬는 시간만큼 기다렸다 나오고, 뒤에 오는 떼는 정한 만큼 남았을 때 한 번만 온다."""
        s = Sim(ROOMS, [1])
        s.until_fight()
        self.assertGreaterEqual(s.cycle, ROOMS["rules"]["rest"])
        s.clear()
        s.until_fight()
        s.units[SYSTEM, "Protoss Zealot"] = 3
        s.step(5)
        self.assertEqual(s.men(SYSTEM, "Zerg Zergling"), 0)
        s.units[SYSTEM, "Protoss Zealot"] = ROOMS["stages"][1]["foes"][1]["after"]["left"]
        s.step(6)
        many = 2 * amount(ROOMS, 2, 1, 1)
        self.assertEqual(s.men(SYSTEM, "Zerg Zergling"), many)
        s.units.pop((SYSTEM, "Protoss Zealot"))
        s.step(3)
        self.assertEqual((s.stage, s.men(SYSTEM, "Zerg Zergling")), (2, many))

    def test_goals(self):
        """버티기는 시간이 차면, 표적은 그 적이 죽으면 깬다. 남은 적은 사라진다."""
        s = Sim(ROOMS, [1])
        for _ in range(4):
            s.until_fight()
            s.clear()
        self.assertEqual(s.until_fight(), 5)
        s.kill([SYSTEM])
        s.step(5)
        self.assertEqual(s.stage, 5)                # 다 잡아도 시간이 남았으면 아직이다
        s.clear()
        self.assertEqual((s.until_fight(), s.men(SYSTEM, "Zerg Drone")), (6, 0))
        s.units.pop((SYSTEM, "Torrasque (Ultralisk)"))
        s.step()
        self.assertEqual((s.stage, s.men(SYSTEM, "Men")), (7, 0))
        s = Sim(ROOMS, [1])                         # 버티다 모두 죽으면 깬 것이 아니다
        s.deaths[SYSTEM, SLOTS["stage"]] = 0
        for _ in range(4):
            s.until_fight()
            s.clear()
        s.until_fight()
        s.kill(s.humans)
        s.step()
        self.assertEqual(s.deaths[SYSTEM, SLOTS["lives"]], 1)

    def test_no_return_no_heal(self):
        s = Sim(LAKE, [1, 2])
        s.until_fight()
        s.kill(["Player 2"])
        s.clear()
        s.until_fight()
        self.assertEqual((s.men("Player 1", "Men"), s.men("Player 2", "Men")), (1, 0))
        self.assertNotIn("Player 1", s.hit)
        self.assertNotIn("Player 1", s.where)

    def test_rooms_light_up_one_by_one(self):
        s, lamps = Sim(ROOMS, [1]), {k: sum(e.startswith(f"eye{k}_") for e in recipe.eyes(ROOMS)) for k in (2, 3)}
        self.assertGreater(min(lamps.values()), 5)
        for n in range(1, 5):
            s.until_fight()
            self.assertEqual(s.units.get((SYSTEM, EYE), 0), lamps[2] if n == 4 else 0)
            self.assertEqual(s.where["Player 1"], "second" if n == 4 else "start")
            s.clear()
        s.until_fight()
        s.kill(s.humans)                            # 다시 하거나 방을 옮겨도 시야 유닛이 쌓이지 않는다
        s.step(2)
        s.until_fight()
        self.assertEqual(s.units[SYSTEM, EYE], lamps[2])
        while s.stage < 7:
            s.clear()
            s.until_fight()
        self.assertEqual(s.units[SYSTEM, EYE], lamps[3])

    def test_hunters_take_turns(self):
        s = Sim(LAKE, [1, 3])
        s.until_fight()
        s.step(12)
        self.assertEqual(set(s.hunted), {"Player 1", "Player 3"})
        self.assertIn('Order("Player 8", "Zerg Zergling", "Anywhere", "hunt", attack)', recipe.triggers(LAKE, SLOTS))

    def test_beacon_just_sells(self):
        """모자라면 그대로 서 있고, 돈이 모이는 순간 하나 사고 시작 자리로 돌아간다. 연달아 사지 않는다."""
        s = Sim(LAKE, [1])
        s.until_fight()
        said = len(s.log)
        s.ore["Player 1"], s.inside = 1, {("Player 1", "spot1")}
        s.step(5)
        self.assertEqual((s.ore["Player 1"], len(s.log), s.hit), (1, said, {}))
        self.assertIn(("Player 1", "spot1"), s.inside)
        self.assertNotIn("Player 1", s.where)
        s.ore["Player 1"] = 5
        s.step()
        self.assertEqual((s.ore["Player 1"], s.where["Player 1"]), (3, "start"))
        s.step(3)
        self.assertEqual(s.ore["Player 1"], 3)
        self.assertIn("Player 1", s.hit)
        self.assertEqual(len(s.log) - said, 1)
        s.inside.add(("Player 1", "spot1"))             # 다시 올라서면 또 산다
        s.step()
        self.assertEqual(s.ore["Player 1"], 1)

    def test_headcount(self):
        """사람이 늘면 적의 수만 는다. 나가면 다음 떼부터 줄고, 죽은 사람은 그대로 센다. 끄면 늘 가득 찬 수다."""
        for d in ALL:
            before = 0
            for n in range(1, 8):
                s = Sim(d, range(1, n + 1))
                s.until_fight()
                now = s.men(SYSTEM, "Men")
                self.assertEqual(now, sum(plan.amount(d, f, n) * len(f["at"]) for f in plan.waves(d["stages"][0])[0][1]))
                self.assertGreaterEqual(now, before)
                before = now
                self.assertEqual({s.ore.get(p, 0) for p in s.humans}, {d["rules"]["start_ore"]})
            self.assertGreater(before, 2 * d["stages"][0]["foes"][0]["count"])
        s = Sim(FIELD, range(1, 8))
        s.until_fight()
        s.kill(s.humans[1:])
        for p in s.humans[4:]:
            s.leave(p)
        s.clear()
        s.until_fight()
        self.assertEqual(s.men(SYSTEM, "Men"), sum(plan.amount(FIELD, f, 4) * len(f["at"]) for f in FIELD["stages"][1]["foes"]))
        s = Sim(ROOMS, [1, 3, 5, 7])                # 뒤에 오는 떼도 그만큼 는다
        s.until_fight()
        s.clear()
        s.until_fight()
        s.kill([SYSTEM])
        s.step()
        self.assertEqual((s.stage, s.men(SYSTEM, "Zerg Zergling")), (2, 2 * amount(ROOMS, 2, 1, 4)))
        off = changed(FIELD, lambda d: d["rules"].update(headcount=False))
        for n in (1, 7):
            s = Sim(off, range(1, n + 1))
            s.until_fight()
            self.assertEqual(s.men(SYSTEM, "Men"), sum(plan.amount(FIELD, f, 7) * len(f["at"]) for f in FIELD["stages"][0]["foes"]))
        self.assertEqual((plan.sizes(FIELD), plan.sizes(off)), ([1, 4, 7], [7]))

    def test_simultaneous_death_counts_as_clear(self):
        s = Sim(FIELD, [1])
        s.until_fight()
        s.kill(s.humans + [SYSTEM])
        self.assertEqual(s.until_fight(), 2)

    def test_next_wave_comes_at_once(self):
        s = Sim(FIELD, [1])
        s.until_fight()
        s.kill([SYSTEM])
        before = s.cycle
        s.step()
        while not s.men(SYSTEM, "Men"):
            s.step()
        self.assertLessEqual(s.cycle - before, 6)

    def test_messages_do_not_repeat(self):
        for d in ALL:
            s = Sim(d, [1])
            s.until_fight()
            s.step(40)
            said = [x for x in s.log if x[2][0] != "+"]
            self.assertEqual(len(said), len({x[2] for x in said}))

    def test_flying_facility_goes_home(self):
        s = Sim(FIELD, [2])
        s.inside = {("Player 2", "arena1")}
        s.step()
        self.assertEqual(s.where["Player 2"], "shop2")

    def test_nothing_is_kept_in_dead_slots(self):
        """모든 값은 8번에만 둔다."""
        for d in ALL:
            for owners, conds, acts in parse(recipe.triggers(d, SLOTS)):
                self.assertLessEqual(len(conds), 16)
                self.assertLessEqual(len(acts), 64)
                for name, a in conds + acts:
                    if name in ("Deaths", "Set Deaths"):
                        self.assertEqual(a[0], SYSTEM)
            s = Sim(d, [2])
            s.finish()
            self.assertEqual(s.end, {"Player 2": "Victory"})
            self.assertLessEqual({x[0] for x in s.ignored}, {"Set Alliance Status"})      # 빈자리와의 동맹은 없어도 된다


def fliers(d):
    """뮤탈로 다 같이 단계 깨기. 땅과 하늘에서 오는 적, 부딪쳐 죽는 적, 탄을 쏘는 적이 섞인다."""
    d["roles"] = {"muta": {"unit": "Zerg Mutalisk"}, "marine": {"unit": "Terran Marine"}, "wraith": {"unit": "Terran Wraith", "stats": {"damage": 10}},
                  "scourge": {"unit": "Zerg Scourge"}, "boss": {"unit": "Protoss Carrier", "stats": {"hp": 200, "damage": 7}}}
    d["crew"] = [{"role": "muta", "count": 3}]
    d["rules"].update(heal=True, revive=True)
    d["shop"]["lines"].pop()
    foe = lambda role, n, *at: {"role": role, "count": n, "at": list(at), "how": "hunt"}
    d["stages"] = [dict(d["stages"][0], title=role, tip="잡으세요", foes=rows) for role, rows in (
        ("marine", [foe("marine", 4, "north")]), ("wraith", [foe("wraith", 2, "south")]),
        ("scourge", [foe("scourge", 3, "east", "west"), foe("marine", 2, "north")]), ("boss", [foe("boss", 1, "north")]))]


def odd_ones(d):
    """늘 숨어 있는 유닛과 리버를 몰고, 시즈 모드 탱크, 인페스티드 테란, 메딕, 숨은 적과 겨룬다."""
    d["roles"] = {"dark": {"unit": "Protoss Dark Templar"}, "bug": {"unit": "Protoss Reaver", "stats": {"damage": 50}},
                  "marine": {"unit": "Terran Marine"}, "siege": {"unit": "Terran Siege Tank (Siege Mode)"}, "bomb": {"unit": "Infested Terran"},
                  "medic": {"unit": "Terran Medic"}, "queen": {"unit": "Infested Kerrigan (Infested Terran)"}, "zera": {"unit": "Zeratul (Dark Templar)"}}
    d["crew"] = [{"role": "dark", "count": 1}, {"role": "bug", "count": 1}] * 3 + [{"role": "dark", "count": 1}]
    d["rules"]["sight"] = "own"
    d["shop"]["lines"].pop()
    foe = lambda role, n, at, how="hunt": {"role": role, "count": n, "at": [at], "how": how}
    d["stages"] = [dict(d["stages"][0], title=rows[0]["role"], tip="잡으세요", foes=rows) for rows in (
        [foe("marine", 3, "north"), foe("medic", 1, "north")], [foe("siege", 1, "east", "hold"), foe("marine", 2, "west")],
        [foe("bomb", 3, "south")], [foe("queen", 1, "north"), foe("zera", 1, "south")])]


# 사용자가 할 법한 말. 코드를 안 고치고 설계만으로 되는지 본다. 표는 NOTES.md 에 있다.
def say_end_swarm(d): d["stages"][-1].update(foes=[{"role": "ling", "count": 30, "grow": 0}], title="저글링 서른")
def say_two_sides(d):
    d["places"]["east"] = [44, 34, 5, 4]
    d["stages"][3]["foes"] = [{"role": "ling", "count": 9, "at": ["foe", "east"]}]
def say_square_ring(d): d["terrain"] = [{"draw": "rect", "box": [6, 4, 84, 40], "with": "floor"}, {"draw": "frame", "box": [6, 4, 84, 40], "width": 3, "with": "path"}]
def say_no_shop(d): d.update(shop={"lines": []}, reward=0)
def say_lives_and_rest(d):
    d["rules"].update(lives=3, rest=10)
    d["text"].update(retry="다시. 남은 목숨 {left}", resting="{rest}초 쉽니다")
def say_long(d): d["stages"] = d["stages"][:-1] * 2 + d["stages"][-1:]
def say_dragoon(d): d["roles"]["player"] = {"unit": "Protoss Dragoon"}; d["roles"]["boss"]["unit"] = "Fenix (Dragoon)"; d["shop"]["lines"].pop()
def say_same_foes(d): d["rules"]["headcount"] = False
def say_cap(d): [r.update(max=20) for r in d["shop"]["lines"][:2]]; d["bend"] = {"cap": "사용자: 업글은 20까지만"}
def say_just_three(d): d.update(players=3, bend={"few": "사용자: 셋이서만 할 거야"}); d["shop"]["at"] = d["shop"]["at"][:3]
def say_ultra_speed(d): d["roles"]["player"] = {"unit": "Zerg Ultralisk"}; d["roles"]["tank"]["unit"] = "Torrasque (Ultralisk)"; d["roles"]["fast"]["unit"] = "Edmund Duke (Tank Mode)"; d["shop"]["size"] = [14, 6]
def say_sky_boss(d): d["roles"]["player"] = {"unit": "Terran Goliath"}; d["roles"]["boss"]["unit"] = "Terran Battlecruiser"; d["shop"]["lines"].pop()
def say_two_each(d): d["crew"] = [{"role": "player", "count": 2}]
def say_rising(d): [r.update(price=2, step=1) for r in d["shop"]["lines"][:2]]
def say_soft_hit(d): d["roles"]["boss"]["stats"]["damage"] = 10
def say_mines(d): d["rules"]["mines"] = True
def say_only_lings(d): d["stages"] = [{"title": f"저글링 {n}", "tip": "잡으세요", "foes": [{"role": "ling", "count": n}]} for n in range(2, 11)]
def say_score(d): d["text"]["board"] = "잡은 적"; d["sounds"] = {"cleared": "sound\\Misc\\PRescue.wav"}


class Asks(unittest.TestCase):
    def test_said_and_done(self):
        for name, change in [(k, v) for k, v in globals().items() if k.startswith("say_")]:
            with self.subTest(name):
                d = changed(FIELD, change)
                recipe.inspect(d, STATS)
                for humans in ([1], [2, d["players"]]):
                    s = Sim(d, humans)
                    self.assertEqual(s.finish()[-1], len(d["stages"]))
                    self.assertEqual(s.end, {p: "Victory" for p in s.humans})

    def test_they_really_change_the_game(self):
        self.assertEqual({r["max"] for r in recipe.open_upgrades(changed(FIELD, say_cap)).values()}, {20, 1})
        s = Sim(changed(FIELD, say_two_each), [1])
        s.until_fight()
        s.units["Player 1", "Terran Vulture"] = 1
        s.clear()
        s.until_fight()
        self.assertEqual(s.men("Player 1", "Men"), 2)       # 하나만 죽었으면 하나만 채운다
        text = recipe.triggers(changed(FIELD, say_score), SLOTS)
        self.assertIn("Leader Board Kills", text)
        self.assertIn("PRescue.wav", text)
        self.assertEqual(plan.buildings(changed(FIELD, say_no_shop), 0), [])
        self.assertEqual([b[0] for b in plan.buildings(changed(FIELD, say_dragoon), 0)], ["Protoss Pylon", "Protoss Forge", "Protoss Templar Archives"])

    def test_defaults_are_told(self):
        d = changed(FIELD, lambda d: [d.pop("rules"), d.pop("decor"), d.pop("crew"), d.pop("players")])
        self.assertEqual((d["players"], len(d["crew"])), (7, 7))                  # 인원을 안 적으면 가장 많이
        told = " ".join(d["_tell"])
        for word in ("rules.lives", "모두 죽으면 바로 끝난다", "decor", "crew", "players"):
            self.assertIn(word, told)


def read(name):
    with open(os.path.join(EXAMPLES, name), encoding="utf-8") as f:
        return f.read().strip()


class Extra(unittest.TestCase):
    """트리거를 얹어도 기본 진행이 그대로인지."""

    def test_same_flow(self):
        for d in ALL:
            plain, added = Sim(d, [1, 2]), Sim(d, [1, 2], [read("bonus.txt"), read("heal.txt")])
            self.assertEqual(plain.finish(), added.finish())
            self.assertEqual(set(added.end.values()), {"Victory"})
            self.assertEqual(added.ore["Player 1"], plain.ore["Player 1"] + 1)   # 보너스 한 번

    def test_heal_once_per_stage(self):
        s = Sim(FIELD, [1], [read("heal.txt")])
        s.until_fight()
        s.ore["Player 1"] = 5
        s.inside = {("Player 1", "heal")}
        for want in (4, 3):
            s.step(5)
            self.assertEqual(s.ore["Player 1"], want)
            s.clear()
            s.until_fight()
            s.ore["Player 1"] -= FIELD["reward"]

    def test_bad_extras(self):
        with self.assertRaises(ValueError):
            recipe.fill_extra("{{nothing}}", FIELD, SLOTS)
        for bad in (dict(locations=["arena1=1,1,2,2"]), dict(locations=["shop1=1,1,2,2"]), dict(locations=["x=90,1,9,2"]),
                    dict(units=["Zerg Zergling@10,10,8"]), dict(units=["없음@1,1,1"])):
            with self.subTest(bad), self.assertRaises(ValueError):
                recipe.check_extra(recipe.parse_extra(**bad), FIELD, STATS)


class Rejects(unittest.TestCase):
    """놀 수 없는 설계가 까닭과 함께 거절되고, 취향은 알려 주기만 하는지."""

    def why(self, change, base=CANYON):
        d = raw(base)
        d["_path"] = os.path.join(EXAMPLES, "x.json")
        change(d)
        with self.assertRaises(plan.Rejected) as got:
            recipe.inspect(plan.prepare(d), STATS)
        return str(got.exception)

    def told(self, change, base=CANYON):
        d = raw(base)
        d["_path"] = os.path.join(EXAMPLES, "x.json")
        change(d)
        d = plan.prepare(d)
        recipe.inspect(d, STATS)
        return "\n".join(d["_tell"])

    def test_examples_pass(self):
        for d in ALL:
            recipe.inspect(copy.deepcopy(d), STATS)

    def test_no_design_makes_nothing(self):
        with mock.patch("sys.stderr"):
            self.assertEqual(recipe.main(["nothing.scx"]), 2)
        self.assertFalse(os.path.exists("nothing.scx"))

    def test_taste_is_only_told(self):
        """예전에 거절하던 것들. 마지막이 여럿이거나, 떼가 없거나, 짧거나 길어도 된다."""
        self.told(lambda d: d["stages"][-1]["foes"][0].update(count=3))
        self.told(lambda d: d.update(stages=d["stages"][-3:]))
        self.told(lambda d: [s["foes"][0].update(count=1) for s in d["stages"]])
        self.assertIn("벽이나 기둥", self.told(lambda d: d["terrain"].append({"draw": "oval", "at": [48, 60], "size": [4, 4], "with": "wall"})))
        self.assertIn("되풀이", self.told(lambda d: [s.update(foes=d["stages"][0]["foes"]) for s in d["stages"]]))
        self.assertIn("cleared 에 색이", self.told(lambda d: d["text"].update(cleared="막았습니다")))

    def test_terrain(self):
        rect = lambda what, *box: (lambda d: d["terrain"].append({"draw": "rect", "box": list(box), "with": what}))
        self.assertIn("길이 없습니다", self.why(rect("wall", 18, 44, 60, 8)))            # 길을 끊었다
        self.assertIn("못 걷는 칸이 없어야", self.why(rect("wall", 38, 10, 20, 16)))        # 나올 자리를 막았다
        self.assertIn("나오자마자 맞습니다", self.why(lambda d: d["places"].update(foe=[44, 66, 4, 4])))
        self.assertIn("다 안 들어갑니다", self.why(lambda d: d["shop"].update(size=[5, 4])))
        self.assertIn("경기장과 이어집니다", self.why(lambda d: d["shop"].update(at=[[30, 50], *d["shop"]["at"][1:]])))
        self.assertIn("못 걷는 칸이", self.why(lambda d: d.update(size=[192, 192]), LAKE))
        self.assertIn("palette 에 없습니다", self.why(rect("lava", 1, 1, 2, 2)))
        self.assertIn("타일셋 5(Desert) 에 없습니다", self.why(lambda d: d["palette"].update(floor="isom:Snow")))
        self.assertIn("건물 벽이 없습니다", self.why(lambda d: d["palette"].update(wall="building"), FIELD))

    def test_empty_field(self):
        def bare(d):
            d["terrain"], d["decor"] = d["terrain"][:1], []
        self.assertIn("빈 벌판", self.why(bare))
        self.assertIn("빈 벌판", self.told(lambda d: [bare(d), d.update(bend={"plain": "사용자: 깔끔하게"})]))

    def test_rules(self):
        self.assertIn("고민할 것이 없으면", self.why(lambda d: d.update(dilemmas=[])))
        self.assertIn("모르는 적 역할", self.why(lambda d: d["stages"][0]["foes"][0].update(role="없음")))
        self.assertIn("다 못 나오니", self.why(lambda d: d["stages"][0]["foes"][0].update(count=50)))
        self.assertIn("places 에 west 자리가 없습니다", self.why(lambda d: d["stages"][0]["foes"][0].update(at="west")))
        self.assertIn("처음에 나오는 적이 없습니다", self.why(lambda d: d["stages"][0]["foes"][0].update(after={"left": 2})))
        self.assertIn("이 단계에 안 나옵니다", self.why(lambda d: d["stages"][0].update(goal={"kind": "target", "role": "boss"})))
        self.assertIn("살 것이 없습니다", self.why(lambda d: d.update(shop={"lines": []})))
        self.assertIn("돈을 안 줍니다", self.why(lambda d: d.update(reward=0)))
        self.assertIn("또 사집니다", self.why(lambda d: d["shop"]["beacons"][0].update(at=[50, 46]), LAKE))
        self.assertIn("rules.lives 가 0", self.why(lambda d: d["shop"].update(beacons=[{"sell": "life", "price": 1, "at": [48, 60]}])))
        self.assertIn("까닭을 글로", self.why(lambda d: d.update(bend={"stand": True})))
        self.assertIn("사람이 모는 역할이 적으로도", self.why(lambda d: d["stages"][0]["foes"].append({"role": "player", "count": 1})))
        self.assertIn("러커는 묻혀야", self.why(lambda d: d["roles"]["hydra"].update(unit="Zerg Lurker")))
        with self.assertRaises(plan.Rejected):
            plan.prepare({"concept": "빈 설계"})

    def test_no_seat_is_left_empty(self):
        """자리를 남기려면 까닭이 있어야 한다."""
        few = lambda d: d.update(players=6)
        self.assertIn("사람 자리를 1개 남겼습니다", self.why(few))
        self.told(lambda d: [few(d), d.update(bend={"few": "사용자: 여섯이서 할 거야"})])
        self.assertIn("1~7 사이", self.why(lambda d: d.update(players=8)))
        self.assertIn("사람 수보다 적습니다", self.why(lambda d: d["shop"]["at"].pop()))
        self.assertIn("1명일 때만", self.told(lambda d: d["goal"].update(people=1)))

    def test_growing_is_not_stopped(self):
        """공업과 방업은 0~255 다. 막으려면 까닭이 있어야 한다. 인원 보정은 적의 수로만 한다."""
        for cell in ({"max": 20}, {"start": 3}):
            self.assertIn("bend.cap", self.why(lambda d: d["shop"]["lines"][0].update(cell)))
            self.told(lambda d: [d["shop"]["lines"][0].update(cell), d.update(bend={"cap": "사용자: 20까지만"})])
        self.assertIn("65535", self.why(lambda d: d["shop"]["lines"][0].update(step=300)))
        self.assertIn("rules.headcount 는", self.why(lambda d: d["rules"].update(headcount=True)))
        self.assertIn("꺼져 있습니다", self.told(lambda d: [d["rules"].update(headcount=False), [f.update(grow=0) for s in d["stages"] for f in s["foes"]]]))
        self.assertIn("sold_heal 에 모르는 자리표", self.why(lambda d: d["text"].update(sold_heal="미네랄 {price}"), LAKE))

    def test_unknown_and_missing_cells(self):
        """적은 값이 말없이 버려지거나 덮이지 않는다."""
        role = lambda name, **kw: (lambda d: d["roles"][name].update(kw))
        self.assertIn("range 는 모르는 칸", self.why(role("hydra", stats={"hp": 60, "range": 30})))
        self.assertIn("roles.hydra 의 hp", self.why(role("hydra", hp=60)))
        self.assertIn("사이 정수", self.why(role("hydra", stats={"armor": 300})))
        self.assertIn("마지막에 적은 값만", self.why(lambda d: d["roles"].update(tough={"unit": "Zerg Hydralisk", "stats": {"hp": 900}})))
        self.assertIn("speeed 는 모르는", self.why(lambda d: d.update(speeed=1)))
        self.assertIn("shop 에 size", self.why(lambda d: d["shop"].pop("size")))
        self.assertIn("width 칸이 없습니다", self.why(lambda d: d["terrain"][1].pop("width")))
        self.assertIn("count 칸이 없습니다", self.why(lambda d: d["stages"][0]["foes"][0].pop("count")))
        self.assertIn("설치본에", self.why(lambda d: d.update(sounds={"start": "sound\\Misc\\NoSuch.wav"})))

    def test_every_problem_is_told_at_once(self):
        def many(d):
            d["shop"]["lines"][0]["price"] = 1
            d["roles"]["hydra"]["unit"] = "없는 유닛"
            d["text"]["intro"] = ""
            d["places"]["foe"] = [44, 66, 4, 4]
        found = self.why(many)
        for word in ("모르는 유닛", "intro 이 비었습니다", "나오자마자", "[roles]", "[palette, terrain, places, decor, shop]"):
            self.assertIn(word, found)

    def test_text(self):
        self.assertIn("비었습니다", self.why(lambda d: d["stages"][2].update(tip=" ")))
        self.assertIn("조사를 둘 다", self.why(lambda d: d["text"].update(intro="마린을(를) 잡으세요")))
        self.assertIn("모르는 자리표", self.why(lambda d: d["text"].update(failed="{live}번 남음")))
        self.assertIn("깁니다", self.why(lambda d: d["text"].update(intro="가" * 200)))
        self.assertIn("retry 이 비었습니다", self.why(lambda d: d["rules"].update(lives=2)))
        self.assertIn("조절 문자", self.why(lambda d: d["text"].update(intro="\x03위쪽\x11을 보세요")))
        for hue, what in (("\x03", "제목을 노랑"), ("\x07", "이기는 조건을 초록"), ("\x06", "지는 조건을 빨강")):
            self.assertIn(what, self.why(lambda d: d["text"].update(objectives=d["text"]["objectives"].replace(hue, "\x02"))))
        for d in ALL:
            self.assertIsNone(re.search(r"\\x0", recipe.briefing(d)))        # 브리핑은 색이 다르게 나온다

    def test_terrain_from_python(self):
        """지형을 파이썬으로 그린 설계도 같은 검사를 거친다."""
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "land.py"), "w", encoding="utf-8") as f:
                f.write("def draw(grid, d):\n    for y in range(10, 60):\n        for x in range(30, 70):\n            grid[y][x] = 'floor'\n")
            found = self.why(lambda d: d.update(terrain="land.py", _path=os.path.join(folder, "mine.json")))
        self.assertIn("canyon.json", found)
        self.assertIn("길이 없습니다", found)

    def test_copied_design(self):
        mine = lambda d: d.update(_path="/somewhere/mine.json", seed=9)
        found = self.why(mine)
        self.assertIn("canyon.json", found)
        for other in ("long-field", "three-rooms", "lake"):
            self.assertNotIn(other, found)               # 예시끼리는 닮지 않았다
        self.assertIn("canyon.json", self.told(lambda d: [mine(d), d.update(bend={"similar": "사용자: 저번 것과 비슷하게"})]))
        d = plan.prepare(raw(CANYON))
        self.assertIn("canyon.json", " ".join(plan.check_fresh(d, os.path.join(recipe.HERE, "examples", ".."), [os.path.join(EXAMPLES, "canyon.json")])))


class Balance(unittest.TestCase):
    def judge(self, change, base=FIELD):
        d = raw(base)
        d["stages"] = d["stages"][:4]
        d["_path"] = os.path.join(EXAMPLES, "x.json")
        change(d)
        d = plan.prepare(d)
        ids, ground = recipe.inspect(d, STATS)
        out, tell = balance.problems(recipe.measure(d, STATS, ids, ground, 6), d)
        return "\n".join(out), "\n".join(tell)

    def test_difficulty_is_what_the_design_says(self):
        tough = lambda d: [d["roles"]["player"].update(stats={"hp": 3000, "armor": 50}), d["goal"].update(win="보통")]
        self.assertIn("4명이 보통 솜씨로 하면", self.judge(tough)[0])              # 혼자, 절반, 가득을 저마다 본다
        self.assertIn("goal.win 보다 쉽습니다", self.judge(tough)[0])
        self.assertIn("서서 쏘기만 해도", self.judge(tough)[0])
        easy = self.judge(lambda d: [tough(d), d["goal"].update(win="아주 쉬움"), d.update(bend={"stand": "사용자: 편하게"})])
        self.assertEqual(easy[0], "")
        self.assertIn("서서 쏘기만 해도", easy[1])

    def test_impossible(self):
        weak = lambda d: d["roles"]["player"].update(stats={"hp": 5})
        self.assertRegex(self.judge(weak)[0], "깰 길이 없습니다|보다 어렵습니다")

    def test_minutes(self):
        self.assertIn("goal.minutes 와 다릅니다", self.judge(lambda d: d["goal"].update(win=[0, 1], minutes=[30, 40]))[0])

    def test_lives_help(self):
        one = [(.5, 1, 30, 0)] * 2
        self.assertAlmostEqual(balance.rate(one, 2, 0), .25)
        self.assertAlmostEqual(balance.rate(one, 2, 1), .5)
        self.assertEqual(balance.rate(one[:1], 2, 5), 0.)            # 도중에 멈췄다

    def test_spending(self):
        lines = [{"kind": "attack", "price": 1, "step": 1, "start": 0, "max": 9}, {"kind": "armor", "price": 1, "step": 1, "start": 0, "max": 9}]
        self.assertEqual({have for have, _ in balance.spend(lines, (0, 0), 3)}, {(0, 0), (2, 0), (1, 1), (0, 2)})
        self.assertEqual(balance.greedy(lines, [1, 2, 3], [0, 1]), [(1, 0), (2, 0), (3, 0)])

    def test_how_foes_come(self):
        """묻힌 적은 안 움직이고, 뒤 떼는 앞 떼가 나온 뒤에 오고, 버티기는 시간이 차면 끝난다."""
        d = copy.deepcopy(ROOMS)
        ids, ground = recipe.inspect(d, STATS)
        arena = recipe.ring(d, STATS, ids, ground)
        got = arena.play(4, (6, 6, 1), seeds=range(3))
        self.assertAlmostEqual(got[2], 40, delta=1)

    def test_same_answer_every_time(self):
        """먼저 무엇을 재었든 같은 싸움은 같은 결과가 나온다."""
        d = copy.deepcopy(ROOMS)
        ids, ground = recipe.inspect(d, STATS)
        one, two = recipe.ring(d, STATS, ids, ground), recipe.ring(d, STATS, ids, ground)
        two.play(3, (0, 0, 0), people=7, seeds=range(4))
        two.play(5, (1, 1, 1), people=1, seeds=range(4))
        self.assertEqual(one.play(5, (2, 3, 1), people=4, seeds=range(4)), two.play(5, (2, 3, 1), people=4, seeds=range(4)))


class Josa(unittest.TestCase):
    """숫자 뒤 조사가 읽는 소리에 맞는지."""
    # 수: (을/를, 이/가, 은/는, 과/와, 으로/로)
    CLOSED, RIEUL, OPEN = ("을", "이", "은", "과", "으로"), ("을", "이", "은", "과", "로"), ("를", "가", "는", "와", "로")
    WANT = {0: CLOSED, 1: RIEUL, 2: OPEN, 3: CLOSED, 4: OPEN, 5: OPEN, 6: CLOSED, 7: RIEUL, 8: RIEUL, 9: OPEN,
            10: CLOSED, 100: CLOSED, 1000: CLOSED, 10000: CLOSED,
            11: RIEUL, 12: OPEN, 20: CLOSED, 102: OPEN, 1500: CLOSED, 2008: RIEUL}

    def test_after_numbers(self):
        for n, want in self.WANT.items():
            for k, right in enumerate(want):
                for wrote in {self.CLOSED[k], self.OPEN[k]}:         # 어느 쪽으로 적어도 맞는 쪽이 나온다
                    self.assertEqual(recipe.fill("미네랄 {reward}" + wrote + " 받아", reward=n), f"미네랄 {n}{right} 받아")

    def test_what_is_left_alone(self):
        for text in ("1이나 2", "3단계를 깨면", "2이다", "벌처를 2대로", "1~4인", "적은 5마리"):
            self.assertEqual(recipe.josa(text), text)
        self.assertEqual(recipe.josa("\x042\x02을."), "\x042\x02를.")

    def test_every_line_of_the_map(self):
        """미네랄이 1이든 2든 트리거와 브리핑 어디에도 틀린 조사가 없다."""
        for base in ALL:
            for reward in (1, 2):
                d = changed(base, lambda d: d.update(reward=reward))
                for text in (recipe.triggers(d, SLOTS), recipe.briefing(d)):
                    text = re.sub(r"\\x[0-9A-F]{2}", "", text)
                    self.assertIsNone(re.search(r"2(을|이|은|과|으로)(?![가-힣])|1(를|가|는|와|으로)(?![가-힣])", text))


class AnyUnit(unittest.TestCase):
    """어떤 유닛을 말해도 나오고, 게임이 막거나 놀이가 안 되는 것만 까닭과 함께 거절된다."""

    def why(self, change, base=LAKE):
        d = raw(base)
        d["_path"] = os.path.join(EXAMPLES, "x.json")
        change(d)
        with self.assertRaises(plan.Rejected) as got:
            recipe.inspect(plan.prepare(d), STATS)
        return str(got.exception)

    def test_play_through(self):
        for change in (fliers, odd_ones):
            d = changed(LAKE, change)
            recipe.inspect(d, STATS)
            for humans in ([1], [2, 5], range(1, 8)):
                s = Sim(d, humans)
                self.assertEqual(s.finish(), list(range(1, 5)))
                self.assertEqual(s.end, {p: "Victory" for p in s.humans})

    def test_what_the_map_takes_care_of(self):
        """탄을 채우고, 숨은 유닛은 서로 보이게 한다. 챙긴 것은 알려 준다."""
        d = changed(LAKE, odd_ones)
        recipe.inspect(d, STATS)
        text, told = recipe.triggers(d, SLOTS), " ".join(d["_tell"])
        self.assertIn('Modify Unit Hanger Count("Current Player", "Protoss Reaver", 8, 0, "Anywhere")', text)
        self.assertIn('Run AI Script("+Vi7")', text)
        sight = [t for t in parse(text) if t[0] == [SYSTEM] and t[2][0][0] == "Run AI Script"]
        self.assertEqual([a[0] for _, a in sight[0][2]], [f"+Vi{i}" for i in range(7)])
        for word in ("모의가 힘을 잘 못 재니", "마법으로", "적의 시야를 함께", "사람들의 시야를 받아"):
            self.assertIn(word, told)
        self.assertNotIn("+Vi0", recipe.triggers(LAKE, SLOTS))
        d = changed(LAKE, fliers)
        self.assertIn('Modify Unit Hanger Count("Current Player", "Protoss Carrier"', recipe.triggers(d, SLOTS))
        self.assertEqual([b[0] for b in plan.buildings(d, 0)], ["Zerg Spire", "Zerg Hive"])
        self.assertEqual({k for k in plan.upgrades(d, 0)}, {12, 4})

    def test_pairs_that_cannot_fight(self):
        unit = lambda role, name: (lambda d: d["roles"][role].update(unit=name))
        self.assertIn("하늘을 못 쏴서 boss(Protoss Scout)", self.why(unit("boss", "Protoss Scout"), FIELD))
        self.assertIn("가만히 있어도 안 집니다", self.why(lambda d: [fliers(d), d["roles"]["marine"].update(unit="Zerg Zergling")]))
        self.assertIn("가만히 있어도 안 집니다", self.why(unit("hydra", "Terran Medic"), FIELD))
        self.assertIn("땅을 못 쏴서", self.why(lambda d: [fliers(d), d["roles"]["muta"].update(unit="Zerg Devourer")]))
        d = raw(LAKE)                                       # 표적만 잡으면 되는 단계는 나머지를 못 때려도 된다
        d["stages"][0].update(goal={"kind": "target", "role": "ling"})
        d["stages"][0]["foes"].append({"role": "sky", "count": 1, "at": ["north"]})
        d["roles"]["sky"] = {"unit": "Terran Wraith"}
        d["roles"]["goon"]["unit"] = "Terran Siege Tank (Tank Mode)"
        d["shop"]["lines"] = d["shop"]["lines"][:2]
        d["_path"] = os.path.join(EXAMPLES, "x.json")
        recipe.resolve(plan.prepare(d), STATS)

    def test_sky_needs_no_road(self):
        """하늘에서 오는 적은 물 위에서 나와도 되고, 걷는 적의 자리는 지금처럼 땅이어야 한다."""
        pond = lambda *names: (lambda d: [fliers(d), *[d["places"].update({n: [25, 24, 4, 4]}) for n in names]])
        recipe.inspect(changed(LAKE, pond("south")), STATS)
        self.assertIn("못 걷는 칸이 없어야", self.why(pond("north")))
        self.assertIn("못 걷는 칸이 없어야", self.why(lambda d: d["places"].update(south=[25, 24, 4, 4])))
        self.assertIn("경기장과 겹칩니다", self.why(lambda d: [fliers(d), d["shop"]["at"].__setitem__(0, [44, 30])]))

    def test_fights(self):
        """나는 유닛은 물 위로 다니고, 못 때리는 것은 안 때리고, 부딪치는 적은 죽는다."""
        d = changed(LAKE, fliers)
        ids, ground = recipe.inspect(d, STATS)
        arena = recipe.ring(d, STATS, ids, ground)
        self.assertGreater(arena.play(0, (5, 5), people=4, seeds=range(2))[0], 0)
        self.assertEqual(arena.play(0, (0, 0), people=1, stand=True, seeds=range(2))[0], 0)
        muta, marine, ling = (balance.fighter(STATS, ids[k]) for k in ("muta", "marine", "marine"))
        ling = balance.fighter(STATS, 37)
        self.assertIsNone(balance.reach(ling, muta))
        self.assertEqual((balance.reach(muta, ling)["dmg"], balance.reach(marine, muta)["dmg"]), (9, 6))
        self.assertEqual(balance.reach(balance.fighter(STATS, 3), muta)["dmg"], 10)          # 골리앗은 하늘 무기가 따로다
        self.assertAlmostEqual(balance.fighter(STATS, 39, faster=1.5)["speed"] / balance.fighter(STATS, 39)["speed"], 1.5)


class Units(unittest.TestCase):
    def swap(self, base=FIELD, **units):
        def change(d):
            for role, name in units.items():
                d["roles"][role]["unit"] = name
        return changed(base, change)

    def test_blocked(self):
        for role, name in (("hydra", "Zerg Mutalisk"), ("hydra", "Terran Bunker"), ("hydra", "Terran Medic"), ("hydra", "Spider Mine"),
                           ("hydra", "Mining Platform (Unused)"), ("hydra", "Protoss Interceptor"), ("hydra", "Zerg Zergling"),
                           ("hydra", "Terran Siege Tank (Siege Mode)"), ("player", "Zerg Lurker"), ("player", "Infested Terran"),
                           ("player", "Terran Medic"), ("hydra", "없는 유닛")):
            with self.subTest(name), self.assertRaises(ValueError):
                self.swap(**{role: name})
        own = recipe.triggers(changed(FIELD, lambda d: d["rules"].update(sight="own")), SLOTS)
        self.assertIn('Run AI Script("+Vi7")', own)         # 늘 숨은 적이 있으면 시야를 나눠 보이게 한다

    def test_every_button_is_useful(self):
        """고를 수 있는 유닛마다: 여는 강화는 올릴 건물이 있고 그 유닛에 듣는다."""
        seen = set()
        for uid, row in STATS.items():
            try:
                d = self.swap(player=row["name"])
            except ValueError:
                continue
            seen.add(row["name"])
            up = plan.upgrades(d, 0)
            gun = balance.gun_of(STATS, int(uid))
            for at, line in up.items():
                if line["kind"] == "attack":
                    self.assertGreater(gun["bonus"], 0, row["name"])
                    self.assertEqual(at, gun["upgrade"])
                elif line["kind"] == "speed":
                    self.assertIn((row["name"], "speed"), plan.EXTRA)
            placed = {name for name, _, _ in plan.buildings(d, 0)}
            self.assertLessEqual({plan.LABS[u][0] for u in up if u in plan.LABS}, placed, row["name"])
        self.assertLess({"Terran Vulture", "Terran Goliath"}, seen)
        self.assertIn("Zerg Hive", {n for n, _, _ in plan.buildings(self.swap(player="Zerg Hydralisk", hydra="Tassadar (Templar)"), 0)})

    def test_levels_go_all_the_way(self):
        self.assertEqual([r["max"] for r in FIELD["shop"]["lines"]], [255, 255, 1])
        self.assertEqual([r["max"] for r in CANYON["shop"]["lines"]], [255, 255, 1])

    def test_each_seat_gets_its_own_buildings(self):
        names = [{n for n, _, _ in plan.buildings(ROOMS, i)} for i in range(7)]
        self.assertIn("Terran Machine Shop", names[0])
        self.assertNotIn("Terran Machine Shop", names[1])         # 골리앗에는 속업이 안 듣는다

    def test_hidden_foes_can_be_seen(self):
        self.assertIn("Protoss Dark Templar", {r["unit"] for r in FIELD["roles"].values()})
        self.assertIn('Run AI Script("+Vi7")', recipe.triggers(FIELD, SLOTS))


class Built(unittest.TestCase):
    """경기장이 여럿인 맵, 트리거를 얹은 맵, 유닛과 글을 모두 바꾼 맵을 만들어 들여다본다."""
    SWAP = {"player": "Terran Goliath", "ling": "Zerg Broodling", "zealot": "Terran Firebat", "marine": "Terran Ghost",
            "hydra": "Tassadar (Templar)", "tank": "Protoss Archon", "fast": "Zerg Drone", "dark": "Fenix (Zealot)", "boss": "Edmund Duke (Tank Mode)"}

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.rooms, cls.lake, cls.alt, cls.sky, cls.odd = (os.path.join(cls.dir.name, n + ".scx") for n in ("rooms", "lake", "alt", "sky", "odd"))

        def mark(v):
            if isinstance(v, str):
                return "ALT" + "".join(re.findall(r"\{\w+\}", v))
            return {k: mark(x) for k, x in v.items()} if isinstance(v, dict) else [mark(x) for x in v]

        def change(d):
            for role, name in cls.SWAP.items():
                d["roles"][role]["unit"] = name
            d["shop"]["lines"].pop()
            d["text"] = dict(mark(d["text"]), names={"boss": "ALTboss"})
            d["roles"]["boss"].pop("stats")
            for s in d["stages"]:
                s.update(title="ALT", tip="ALT")
        cls.designs = {cls.rooms: ROOMS, cls.lake: LAKE, cls.alt: changed(FIELD, change), cls.sky: changed(LAKE, fliers), cls.odd: changed(LAKE, odd_ones)}
        recipe.build(cls.rooms, copy.deepcopy(ROOMS), STATS)
        recipe.build(cls.lake, copy.deepcopy(LAKE), STATS, recipe.parse_extra(
            [os.path.join(EXAMPLES, n) for n in ("bonus.txt", "heal.txt")], ["heal=46,60,4,4"], ["Terran Beacon@48,62,12"]))
        recipe.build(cls.sky, cls.designs[cls.sky], STATS)
        recipe.build(cls.odd, cls.designs[cls.odd], STATS)
        with mock.patch.object(plan, "check_text", return_value=([], [])):
            recipe.build(cls.alt, cls.designs[cls.alt], STATS)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def cli(self, *args):
        return subprocess.run([recipe.scmap.find_cli(), *args], capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL).stdout

    def text(self, path):
        """트리거·브리핑을 풀어 쓴 글과 문자열 표 전체."""
        out = ""
        for kind in ("trigger", "briefing"):
            self.cli(kind, "show", path, path + ".txt", "--install", recipe.scmap.find_install())
            with open(path + ".txt", encoding="utf-8") as f:
                out += f.read()
        # 번호가 붙은 줄만 맵의 문자열이다. 마지막 줄은 CLI 가 찍는 합계다.
        return out + "\n".join(l for l in self.cli("string", "list", path).splitlines() if re.match(r"\s*\d+\s", l))

    def test_common_checks(self):
        """스킬의 공통 검사(버튼, 이름, 값, 자리, roundtrip)를 통과한다."""
        import check_map
        for path in self.designs:
            with self.subTest(path):
                self.assertEqual(check_map.check(path)[0], [])

    def test_buildings_and_eyes(self):
        for path, d in self.designs.items():
            units = recipe.scmap.Cli(path).units()
            houses = sorted((n, i + 1) for i in range(d["players"]) for n, _, _ in plan.buildings(d, i))
            self.assertEqual(sorted((u["type_name"], u["owner"]) for u in units if u["type_name"] in plan.FEET), houses)
            people = set(range(1, d["players"] + 1))
            self.assertEqual({u["owner"] for u in units if u["type_name"] == EYE}, set() if d["rules"]["sight"] == "own" else people)      # 뒤의 방은 그 단계가 열릴 때 켠다
            self.assertEqual({u["owner"] for u in units if u["type_name"] == "Start Location"}, people | {8})
            self.assertEqual(people, set(range(1, 8)))
            self.assertEqual(recipe.chunks(path)[b"OWNR"][:8], bytes([6] * 7 + [5]))             # 일곱은 사람, 하나는 컴퓨터, 빈자리 없음
            lit = [u for u in units if u["type_name"] == EYE and u["owner"] == 1]
            self.assertLess(max((u["x"] for u in lit), default=0), 46 * 32 if path == self.rooms else 1 << 20)

    def test_saved_triggers_play(self):
        """저장한 맵에서 꺼낸 트리거로 혼자, 절반, 가득, 도중에 나감을 끝까지 돌린다. 적의 수는 그때 남은 사람 수를 따른다."""
        for path, d in self.designs.items():
            self.cli("trigger", "show", path, path + ".trg", "--install", recipe.scmap.find_install())
            with open(path + ".trg", encoding="utf-8") as f:
                text = f.read().strip()
            slots = dict(zip(recipe.SLOTS, recipe.SHELVES))
            for humans in ([1], [7], [2, 3, 5, 7], range(1, 8)):
                with self.subTest(os.path.basename(path), humans=list(humans)):
                    s = Sim(d, humans, text=text, slots=slots)
                    for n, stage in enumerate(d["stages"], 1):
                        self.assertEqual(s.until_fight(), n)
                        many = sum(plan.amount(d, f, len(s.humans)) * len(f["at"]) for f in plan.waves(stage)[0][1])
                        self.assertEqual(s.men(SYSTEM, "Men"), many)
                        if len(s.humans) > 2:
                            s.leave(s.humans[-1])           # 단계마다 한 사람씩 나간다
                        s.clear()
                    s.step(3)
                    self.assertEqual(s.end, {p: "Victory" for p in s.humans})
                    self.assertLessEqual({x[0] for x in s.ignored}, {"Set Alliance Status"})

    def test_only_used_buttons_are_open(self):
        for path, d in self.designs.items():
            c, want = recipe.chunks(path), {k: v["max"] for k, v in recipe.open_upgrades(d).items()}
            up = c[b"PUPx"]
            self.assertEqual({i: n for i, n in enumerate(up[24 * 61:25 * 61]) if n}, want)
            tech, units = c[b"PTEx"], c[b"PUNI"]
            self.assertEqual(set(i % 44 for i, v in enumerate(tech[:24 * 44]) if v), {recipe.BURROW} if path == self.lake else set())
            self.assertFalse(any(tech[26 * 44:]) or any(units[:12 * 228]) or any(units[13 * 228:]))

    def test_new_units_are_in_the_map(self):
        """전에는 거절되던 유닛이 저장본의 트리거와 능력치에 그대로 있다."""
        for path in (self.sky, self.odd):
            d, text, unix = self.designs[path], self.text(path), recipe.chunks(path)[b"UNIx"]
            for role, spec in d["roles"].items():
                self.assertIn(f'Create Unit("{"Current Player" if role in {c["role"] for c in d["crew"]} else SYSTEM}", "{spec["unit"]}"', text)
            number = 79 if path == self.sky else 82             # 인터셉터와 스캐럽의 무기
            self.assertEqual(unix[3648 + number * 2], 7 if path == self.sky else 50)
            self.assertEqual(unix[73 if path == self.sky else 85], 0)       # 탄의 기본값을 꺼야 피해가 먹는다

    def test_map_holds_the_design(self):
        """저장한 맵을 다시 읽으면 설계의 값이 그대로 있고, 어긋나면 찾아낸다."""
        for path, d in self.designs.items():
            self.assertEqual(recipe.differences(path, d, STATS, recipe.resolve(d, STATS)), [])
        d, ids = copy.deepcopy(LAKE), recipe.resolve(LAKE, STATS)
        self.assertEqual(LAKE["roles"]["hunter"]["stats"]["damage"], 16)      # 피해도 맵에 들어갔다
        d["roles"]["hydra"]["stats"] = {"hp": 1500, "shields": 1, "armor": 99}
        d["roles"]["hunter"]["stats"]["damage"] = 17
        d["stages"][0]["foes"][0]["count"] = 29
        d["shop"]["lines"][0].update(max=1, price=7)
        found = "\n".join(recipe.differences(self.lake, d, STATS, ids))
        for word in ("의 hp: 설계는 1500", "의 shields", "의 armor", "끝 단계", "값과 시간", "무기 피해", f"{plan.steps(d, d['stages'][0]['foes'][0])[1][1]}마리", "29마리"):
            self.assertIn(word, found)

    def test_wrong_value_stops_the_map(self):
        """설계와 다른 값이 들어가면 맵을 내보내지 않는다."""
        d, edit, bad = copy.deepcopy(LAKE), recipe.scmap.Cli.edit, os.path.join(self.dir.name, "bad.scx")

        def twice(cli, *a, **kw):               # 같은 유닛에 나중 값이 덮어쓴 것처럼 만든다
            got = edit(cli, *a, **kw)
            if a[1:2] == ("sync-weapons",):
                edit(cli, "unitdef", "set", cli.path, str(recipe.resolve(d, STATS)["fast"]), "--hp", "12000")
            return got

        with mock.patch.object(recipe.scmap.Cli, "edit", twice), self.assertRaises(plan.Rejected) as got:
            recipe.build(bad, copy.deepcopy(d), STATS)
        self.assertIn("맵은 12000", str(got.exception))
        self.assertFalse(os.path.exists(bad))

    def test_rejected_land_can_be_kept(self):
        d, name = raw(LAKE), os.path.join(self.dir.name, "cut")
        d["terrain"].append({"draw": "rect", "box": [0, 34, 96, 6], "with": "water"})
        with open(name + ".json", "w", encoding="utf-8") as f:
            json.dump(d, f)
        with mock.patch("sys.stderr"):
            self.assertEqual(recipe.main(["--design", name + ".json", name + ".scx", "--keep-rejected"]), 1)
        self.assertFalse(os.path.exists(name + ".scx"))
        self.assertTrue(os.path.exists(name + "-REJECTED.scx"))

    def test_nothing_old_left(self):
        alt = self.text(self.alt)
        for role in self.SWAP:
            self.assertEqual(alt.count(FIELD["roles"][role]["unit"]), 0, role)
        self.assertIsNone(re.search("[가-힣]", alt))
        self.assertIn("ALTboss", alt)


if __name__ == "__main__":
    unittest.main()
