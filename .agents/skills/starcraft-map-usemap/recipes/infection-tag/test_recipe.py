#!/usr/bin/env python3
"""감염 술래잡기 레시피 검사. 참고한 맵 없이 돈다.

    python3 test_recipe.py            # 전부
    python3 test_recipe.py Flow       # 트리거 흐름만 (설치본도 CLI 도 필요 없다)
    python3 test_recipe.py Refuse     # 망친 설계를 거절하는지 (설치본도 CLI 도 필요 없다)

두 예시 설계의 트리거 글을 작은 해석기로 돌려 감염·진화·문·빌리기·승패·컴퓨터 술래가 이어지는지 본다.
SPLASH_CLI 와 SC_INSTALL 이 있으면 맵도 만들어 글·유닛 바꾸기, 더 얹기, 거절된 맵 남기기를 본다.
"""
import collections
import contextlib
import copy
import io
import json
import math
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import recipe  # noqa: E402
import simulate  # noqa: E402

EX = os.path.join(HERE, "examples")
EXTRAS = os.path.join(HERE, "extras")
ALL = [os.path.join(EX, n) for n in sorted(os.listdir(EX)) if n.endswith(".json")]     # options/ 는 설계가 아니라 조각이다
DECKS = os.path.join(EX, "orbital-decks.json")
HALLS = os.path.join(EX, "night-hospital.json")            # 걷는 복도, 고치고 나가기
BOAT = os.path.join(EX, "jungle-boat.json")                 # 다 함께 컴퓨터를 피한다. 인원 보정
HUNTERS = os.path.join(EX, "options", "player-hunters-jungle-boat.json")      # 같은 맵에서 술래를 플레이어가 맡는다
VACCINE = os.path.join(EX, "options", "vaccine-orbital-decks.json")
LAB = os.path.join(EX, "underground-lab.json")
DESIGNS = [DECKS, LAB]                                     # 뼈대만 쓰는 두 예시. 고르는 규칙은 Modes 가 본다
RUSH = os.path.join(EX, "options", "eud-rush-orbital-decks.json")
MARK = "@"
HANGUL = re.compile("[가-힣]")
P7, P8 = recipe.PROPS, recipe.FOE
READY = all(os.environ.get(k) for k in ("SPLASH_CLI", "SC_INSTALL"))


def marked(data):
    """플레이어가 보는 글 앞에 모두 표시를 붙인다. 설계를 거치지 않은 글이 있으면 표시가 없어 드러난다."""
    mark = lambda v: {k: mark(x) for k, x in v.items()} if isinstance(v, dict) else [mark(x) for x in v] if isinstance(v, list) else None if v is None else MARK + v
    data = copy.deepcopy(data)
    data["text"] = mark(data["text"])
    for v in data.get("options", {}).values():
        v["text"] = mark(v["text"])
        for row in (v, v["exit"]) if "exit" in v else ():
            row["name"] = MARK + row["name"]
    data["goal"]["text"] = mark(data["goal"].get("text", {}))
    for row in [data["runner"], *data["events"], *[v for v in data["goal"].values() if isinstance(v, dict)], *data["forms"], *data["blockers"], *data.get("scenery", []), *(d[e] for d in data["doors"] for e in "ab")]:
        for key in ("name", "say"):
            if row.get(key):
                row[key] = MARK + row[key]
    return data


class Unit:
    def __init__(self, owner, kind, x, y):
        self.owner, self.kind, self.x, self.y, self.goal = owner, kind, x, y, None


class World:
    """트리거를 도는 순서 그대로 돌린다. 유닛은 벽 없이 곧장 걷는다. 단위는 타일이다.
    people 은 사람 수(P1 부터 앉는다)나 앉은 자리 번호들이다. 게임처럼 빈자리와 나간 사람 칸에 하는 일은 무시한다(live_slot)."""

    LINE = re.compile(r"^\t(.+?)\((.*)\);$", re.M)
    ARG = re.compile(r'\s*(?:"((?:[^"\\]|\\.)*)"|([^,"]+))')
    SPEED = {k: v * recipe.FPS / 32 / recipe.CYCLES for k, v in {**{u: r[0] for u, r in recipe.RUNNERS.items()}, **recipe.ZOMBIES}.items()}

    def __init__(self, people, design=LAB, seed=1, extras=(), options=None):
        data = copy.deepcopy(design) if isinstance(design, dict) else recipe.read(design)
        if options:                                                      # 조각 파일이나 그 내용
            recipe.overlay(data, copy.deepcopy(options) if isinstance(options, dict) else recipe.read(options), "조각")
            for v in data["options"].values():
                v["text"] = {k: [f"#{k}{i}#" for i in range(len(x))] if isinstance(x, list) else f"#{k}#" + "".join(re.findall(r"\{번호\}", x)) for k, x in v["text"].items()}
        keyed = lambda k, v: None if v is None else f"#{k}#" + "".join(re.findall(r"\{[^}]*\}", v))
        data["text"]["messages"] = {k: keyed(k, v) for k, v in data["text"]["messages"].items()}
        data["goal"]["text"] = {k: keyed(f"goal_{k}", v) for k, v in data["goal"].get("text", {}).items()}
        for n, e in enumerate(data["events"]):
            if "say" in e:
                e["say"] = f"#event{n}#"
        self.D = D = recipe.Design(data)
        self.text = recipe.Script(D).build()
        self.forms = [f["unit"] for f in D.forms]
        self.runner, self.blocks = D.runner["unit"], [b["unit"] for b in D.blockers]
        self.rng, self.box, self.units, self.orders = random.Random(seed), {}, [], []
        # 로케이션 자리는 실제로 맵을 만드는 함수에게서 그대로 얻는다.
        maker = recipe.Builder.__new__(recipe.Builder)
        maker.D = D
        maker.area = lambda name, x, y, w, h: self.box.__setitem__(name, [x + w / 2, y + h / 2, w / 2, h / 2])
        maker.locations()
        for name in extras:
            path = os.path.join(EXTRAS, name)
            with open(path, encoding="utf-8") as f:
                if name.endswith(".txt"):
                    self.text += recipe.SEP + recipe.tokens(f.read().strip(), D)
                else:
                    for loc in json.load(f)["locations"]:
                        maker.area(loc["name"], *loc["rect"])
        self.people = [f"Player {i}" for i in (range(1, people + 1) if isinstance(people, int) else people)]
        self.hug = False                                                 # 모두 벽에 붙어 있다고 본다. "body" 자리에 유닛이 없으면 못 만든다
        self.p12 = True                                                  # 게임이 P12 의 유닛을 트리거로 만질 수 있는가. 확인되지 않았다
        self.units += [Unit(f"Player {i}", self.runner, *self.mid(at)) for i, at in enumerate(data["starts"], 1)
                       if f"Player {i}" in self.people]                  # 게임은 빈자리의 유닛을 놓지 않는다
        self.units += [Unit(P7, p["unit"], *self.mid(p["at"])) for p in data["props"]]
        self.live = {w: [] for w in [*recipe.HUMANS, P7, P8]}
        for block in self.text.split(recipe.SEP.strip()):
            cond, act = block.split("Actions:")
            acts = self.calls(act)
            if {n for n, _ in acts} <= {"Wait", "Preserve Trigger"}:     # 하이퍼 트리거
                continue
            one = (self.calls(cond), acts, any(n == "Preserve Trigger" for n, _ in acts))
            for who in re.findall(r'"([^"]+)"', block.strip().split("\n")[0]):
                self.live[who].append(one)
        self.deaths, self.switch, self.money, self.said, self.ended = {}, {}, {}, [], {}
        self.ally, self.centers, self.memory = {}, [], {}
        self.filled = set()                          # 탄을 채워 준 (주인, 유닛)
        self.vision, self.pings = {}, []             # (보는 사람, 누구의 시야) -> 나누는가, 미니맵에 찍힌 것
        self.timer = self.clock = 0.0

    @staticmethod
    def mid(at):
        return at[0] + .5, at[1] + .5

    def calls(self, part):
        return [(n, [a or b.strip() for a, b in self.ARG.findall(v)]) for n, v in self.LINE.findall(part)]

    # -- 유닛 ---------------------------------------------------------
    def isa(self, u, kind):
        return kind in (u.kind, "Any unit") or kind == "Men" and u.kind not in (*recipe.ITEMS, *recipe.EXITS)   # 줍는 물건과 비콘은 Men 이 아니다

    def live_slot(self, who):
        """트리거가 만질 수 있는 칸인가. 빈자리와 나간 사람 칸에는 죽음 수도 자원도 유닛도 안 먹히고, 유닛을 세면 0 이다."""
        return who in self.people or who in (P7, P8) or who == "Player 12" and self.p12

    def leave(self, who):
        """게임에서 나간다. 그 사람의 트리거는 멎고 유닛은 P12 것이 되고 죽음 수는 옛 값으로 남는다."""
        self.people.remove(who)
        for u in self.units:
            if u.owner == who:
                u.owner = "Player 12"

    def reach(self, who, kind, where="Anywhere"):
        """트리거가 찾는 유닛."""
        return [u for u in self.find(who, kind, where) if self.live_slot(u.owner)]

    def find(self, who, kind, where="Anywhere"):
        out = [u for u in self.units if (u.owner == who or who == "Force 1" and u.owner not in (P8, "Player 12")) and self.isa(u, kind)]
        if where == "Anywhere":
            return out
        x, y, w, h = self.box[where]
        return [u for u in out if abs(u.x - x) <= w and abs(u.y - y) <= h]

    def drop(self, gone):
        self.units = [u for u in self.units if not any(u is g for g in gone)]

    def holds(self, me, name, a):
        a = [me if x == recipe.ME else x for x in a]
        test = lambda v, how, n: {"At least": v >= int(n), "At most": v <= int(n), "Exactly": v == int(n)}[how]
        if name == "Always":
            return True
        if name == "Deaths":
            return test(self.deaths.get((a[0], a[1]), 0), a[2], a[3])
        if name == "Bring":
            return test(len(self.reach(a[0], a[1], a[2])), a[3], a[4])
        if name == "Command":
            return test(len(self.reach(a[0], a[1])), a[2], a[3])
        if name == "Switch":
            return self.switch.get(a[0], False) == (a[1] == "set")
        if name == "Accumulate":
            return test(self.money.get((a[0], a[3]), 0), a[1], a[2])
        if name == "Countdown Timer":
            return test(math.ceil(self.timer), a[0], a[1])
        if name == "Elapsed Time":
            return test(int(self.clock), a[0], a[1])
        raise AssertionError(f"모르는 조건 {name}")

    def act(self, me, name, a):
        a = [me if x == recipe.ME else x for x in a]
        change = lambda old, how, n: {"Set To": int(n), "Add": old + int(n), "Subtract": max(0, old - int(n))}[how]
        if name in ("Set Deaths", "Set Resources", "Create Unit") and (not self.live_slot(a[0]) or a[0] == "Player 12"):
            return
        if name == "Set Deaths":
            self.deaths[a[0], a[1]] = change(self.deaths.get((a[0], a[1]), 0), a[2], a[3])
        elif name == "Set Switch":
            self.switch[a[0]] = self.rng.random() < .5 if a[1] == "randomize" else a[1] == "set"
        elif name == "Set Resources":
            self.money[a[0], a[3]] = change(self.money.get((a[0], a[3]), 0), a[1], a[2])
        elif name == "Set Countdown Timer":
            self.timer = change(self.timer, a[0], a[1])
        elif name == "Create Unit" and self.hug and a[3].startswith("body"):
            # 게임은 자리에 유닛이 있으면 옆의 빈자리를 찾고, 비어 있는데 벽에 닿으면 안 만든다
            x, y = self.box[a[3]][:2]
            if any(math.dist((u.x, u.y), (x, y)) < .6 for u in self.units):
                self.units.append(Unit(a[0], a[1], x + .7, y))
        elif name == "Create Unit":
            self.units += [Unit(a[0], a[1], *self.box[a[3]][:2]) for _ in range(int(a[2]))]
        elif name == "Remove Unit":
            self.drop(self.reach(a[0], a[1]))
        elif name == "Give Units to Player":
            for u in self.reach(a[0], a[2], a[4]):
                u.owner = a[1]
        elif name == "Set Alliance Status":
            self.ally[me, a[0]] = a[1]
        elif name == "Run AI Script":
            self.vision[me, f"Player {int(a[0][3]) + 1}"] = a[0][0] == "+"
        elif name == "Minimap Ping":
            self.pings.append((me, a[0]))
        elif name == "Remove Unit At Location":
            self.drop(self.reach(a[0], a[1], a[3]))
        elif name == "Center View":
            self.centers.append((me, a[0]))
        elif name == "Move Unit":
            for u in self.reach(a[0], a[1], a[3]):
                u.x, u.y, u.goal = *self.box[a[4]][:2], None
        elif name == "Move Location":
            got = self.reach(a[0], a[1], a[2])
            if got:
                self.box[a[3]][:2] = [got[0].x, got[0].y]
        elif name == "Order":
            for u in self.reach(a[0], a[1], a[2]):
                u.goal = tuple(self.box[a[3]][:2])
                self.orders.append((a[2], a[3], a[4]))
        elif name == "Display Text Message":
            self.said.append((me, a[1]))
        elif name in ("Victory", "Defeat"):
            self.ended[me] = name
        elif name == "Modify Unit Hanger Count":
            self.filled.add((a[0], a[1]))
        elif name == "Set Memory Masked":
            for k in range(4):
                if int(a[3]) >> 8 * k & 255:
                    self.memory[0x0058A364 + 4 * int(a[0]) + k] = int(a[2]) >> 8 * k & 255

    def cycle(self):
        for who in [*self.people, P7, P8]:
            keep = []
            for t in self.live[who]:
                conds, acts, again = t
                fire = all(self.holds(who, *c) for c in conds)
                if fire:
                    for a in acts:
                        self.act(who, *a)
                if again or not fire:
                    keep.append(t)
            self.live[who] = keep
        for u in self.units:
            if u.goal and u.kind in self.SPEED:
                dx, dy, step = u.goal[0] - u.x, u.goal[1] - u.y, self.SPEED[u.kind]
                far = math.hypot(dx, dy)
                u.x, u.y = u.goal if far <= step else (u.x + dx / far * step, u.y + dy / far * step)
        tick = 1 / recipe.CYCLES / recipe.TIMER_UNIT
        self.clock += tick
        self.timer = max(0, self.timer - tick)

    def run(self, seconds, until=None):
        for _ in range(round(seconds * recipe.CYCLES)):
            self.cycle()
            if until and until():
                return True
        return False

    # -- 검사하는 쪽에서 쓰는 것 -----------------------------------------
    def var(self, who, name):
        return self.deaths.get((who, recipe.VAR[name]), 0)

    def heard(self, who, key):
        return sum(w == who and f"#{key}#" in s for w, s in self.said)

    def go(self, at, who="Player 1"):
        u = self.me(who)
        u.x, u.y, u.goal = *at, None

    def me(self, who="Player 1"):
        return next(u for u in self.units if u.owner == who and u.kind in (self.runner, *self.forms))

    def drop_foes(self):
        """컴퓨터 술래를 치워 한 가지 규칙만 본다."""
        self.drop(self.find(P8, "Men"))
        self.live[P8] = [t for t in self.live[P8] if not any(n == "Create Unit" and a[0] == P8 for n, a in t[1])
                         and not any(n == "Set Deaths" and a[1] == recipe.VAR["phase"] and a[3] == str(recipe.NO_ZOMBIE) for n, a in t[1])]

    def begin(self):
        """첫 술래가 나온 직후까지 돌린다."""
        assert self.run(60, lambda: self.var(P8, "phase") == recipe.PLAY)
        self.run(0.3)
        assert self.run(1, lambda: self.var(P8, "draw") == 0 and all(self.body(p) for p in self.people))
        return self

    def body(self, who):
        return [u for u in self.units if u.owner == who and u.kind in (self.runner, *self.forms)]

    def roles(self, n):
        return [p for p in self.people if self.var(p, "role") == n]

    def side(self, i, key):
        return self.mid(self.D.sides[i][key])

    def empty(self, room):
        """그 방에서 막을 유닛과 문에서 떨어진 자리."""
        c = self.D.room_of.index(room)
        x, y, w, h = self.D.cells[c]
        busy = [(u.x, u.y) for u in self.units if u.owner == P7] + [self.side(i, "mouth") for i in range(len(self.D.sides))]
        return max(((x + i + .5, y + j + .5) for i in range(w) for j in range(h)), key=lambda t: min(math.dist(t, b) for b in busy))


class Flow(unittest.TestCase):
    def test_absent_players_and_first_computer_zombie(self):
        for path in DESIGNS:
            w = World(1, path)
            w.run(5)
            self.assertEqual([len(w.find(h, "Any unit")) for h in recipe.HUMANS], [1, 0, 0, 0, 0, 0])
            w.begin()
            self.assertEqual(w.roles(1), ["Player 1"])
            self.assertEqual([u.kind for u in w.find(P8, "Men")], [w.forms[w.D.computer["waves"][0]["form"]]])
            self.assertEqual(w.heard("Player 1", "go"), 1)

    def test_computer_never_stands_still(self):
        """대원이 방을 옮겨 다녀도, 네모가 겹친 자리에서도 컴퓨터 술래는 서 있지 않고 마침내 잡는다."""
        for path in DESIGNS:
            w = World(1, path, seed=3).begin()
            w.deaths["Player 1", recipe.VAR["safe"]] = 10 ** 6      # 잡히지 않게 두고 움직임만 본다
            rooms, still, last, longest = len(w.D.d["rooms"]), collections.Counter(), {}, 0
            for n in range(200 * recipe.CYCLES):
                if n % (15 * recipe.CYCLES) == 0:
                    w.go(w.empty(n // (15 * recipe.CYCLES) % rooms))
                w.cycle()
                for u in w.find(P8, "Men"):
                    at = (round(u.x, 2), round(u.y, 2))
                    near = math.dist(at, (w.me().x, w.me().y)) < 1.5
                    still[u.kind] = still[u.kind] + 1 if last.get(u.kind) == at and not near else 0
                    last[u.kind] = at
                    longest = max(longest, still[u.kind])
            self.assertLess(longest / recipe.CYCLES, w.D.d["hunter"]["wander"] / 4 + 1.5, path)
            w = World(1, path).begin()
            w.go(w.empty(0))
            self.assertTrue(w.run(240, lambda: not w.roles(1)), path)

    def test_computer_breaks_a_blocked_door(self):
        w = World(1).begin()
        i = next(i for i, s in enumerate(w.D.sides) if s["door"] == 0)
        block, foe = w.find(P7, w.blocks[0])[0], w.find(P8, "Men")[0]
        block.x, block.y = w.side(i, "mouth")
        foe.x, foe.y, foe.goal = block.x, block.y, None
        w.orders.clear()
        w.run(0.5)
        self.assertIn((f"front {i}", f"mouth {i}", "attack"), w.orders)
        self.assertEqual(w.orders[-1][2], "attack")                    # 걸어가라는 명령에 밀리지 않는다

    def test_touch_turns_runner_and_loses_alone(self):
        w = World(1).begin()
        foe = w.find(P8, "Men")[0]
        at = foe.x, foe.y
        w.go(at)
        w.run(0.3)
        self.assertEqual((w.var("Player 1", "role"), w.me().kind), (2, w.forms[0]))
        self.assertLess(math.dist((w.me().x, w.me().y), at), 1.5)          # 그 자리에서 바뀐다
        w.run(4)
        self.assertEqual((w.ended["Player 1"], w.heard("Player 1", "lose_alone")), ("Defeat", 1))

    def test_killing_the_first_one_brings_the_next_at_once(self):
        w = World(1, remade(computer={"when": "alone", "waves": [{"at": 0, "form": 0}, {"at": 165, "form": 1, "people": 1}]},
                            change=lambda d: d["text"]["messages"].update(more="더 나왔습니다."))).begin()
        w.run(5)
        w.drop(w.find(P8, "Men"))
        w.run(1)
        self.assertFalse(w.ended)
        self.assertEqual([u.kind for u in w.find(P8, "Men")], [w.forms[w.D.computer["waves"][1]["form"]]])
        self.assertEqual(w.heard("Player 1", "more"), 1)
        w.drop(w.find(P8, "Men"))
        w.run(1)
        self.assertEqual((w.ended["Player 1"], w.heard("Player 1", "win_kill")), ("Victory", 1))

    def test_three_to_one(self):
        """대원 셋에 술래 하나꼴로 사람이 뽑힌다. 여섯이면 둘이다."""
        for path in DESIGNS:
            for n in range(2, 7):
                for seed in range(3):
                    w = World(n, path, seed)
                    here = {p: (w.me(p).x, w.me(p).y) for p in w.people}
                    w.begin()
                    first = w.roles(2)
                    self.assertEqual(len(first), 2 if n == 6 else 1, (n, seed))
                    self.assertEqual(len(first), w.D.picked(n))
                    for p in first:
                        self.assertLess(math.dist((w.me(p).x, w.me(p).y), here[p]), 0.1)
                        self.assertEqual((w.heard(p, "picked"), w.heard(p, "go")), (1, 0))
                    self.assertFalse(w.find(P8, "Men"))

    def test_a_crowd_is_caught_at_once(self):
        """원본처럼 겹쳐 있던 사람은 한꺼번에 다 넘어간다. 잡은 수는 그렇게 만든 사람마다 센다. 누가 먼저 앉았는지와 상관없다."""
        for path in DESIGNS:
            for seed in range(4):
                w = World(6, path, seed=seed).begin()
                w.drop_foes()
                host, crew = w.roles(2)[0], w.roles(1)
                for i, p in enumerate(crew):
                    w.go(w.empty(0) if i < 4 else w.empty(3), p)
                w.run(0.2)
                w.go(w.empty(0), host)
                w.run(0.3)
                self.assertEqual(w.roles(1), crew[4:])
                self.assertEqual(sum(w.money.get((p, "gas"), 0) for p in w.people), 4)
                w.run(0.3)
                self.assertTrue(all(len(w.body(p)) == 1 for p in w.people))

    def test_first_one_can_turn_the_crowd_too(self):
        """첫 감염자가 뽑히는 순간 겹쳐 있던 사람도 바로 넘어간다."""
        w = World(6, DECKS, seed=1)
        for p in w.people:
            w.go(w.empty(0), p)
        w.begin()
        w.run(0.3)
        self.assertEqual(w.roles(1), [])
        w.run(8)                                                       # 둘째를 뽑기 전에 다 넘어가도 판이 끝난다
        self.assertEqual(w.ended, dict.fromkeys(w.people, "Victory"))

    def test_gap_keeps_catches_from_chaining_and_evolve(self):
        """rules.gap 을 적으면 한 명 잡힌 뒤 그만큼은 아무도 안 옮는다."""
        for path in DESIGNS:
            data = recipe.read(path)
            data["rules"].update(gap=1, first=1)
            w = World(6, data, seed=3).begin()
            w.drop_foes()
            host, crew = w.roles(2)[0], w.roles(1)
            for i, p in enumerate(crew):
                w.go(w.empty(0) if i < 2 else w.empty(i), p)
            w.run(2.1)
            w.go(w.empty(0), host)
            w.run(0.3)
            self.assertEqual(len(w.roles(1)), 4)                       # 붙어 있던 두 명이 한꺼번에 넘어가지 않는다
            w.run(1.5)
            self.assertEqual(len(w.roles(1)), 3)
            for r in w.roles(2):                                       # 방금 잡힌 사람은 치워 두고 한 명만 잡게 한다
                if r != host:
                    w.go(w.empty(1), r)
            for want in (1, 2):
                need = w.D.forms[want]["catches"]
                while w.money.get((host, "gas"), 0) < need:
                    p = w.roles(1)[0]
                    w.go((w.me(p).x, w.me(p).y), host)
                    self.assertTrue(w.run(3, lambda: w.var(p, "role") == 2 and w.body(p)))
                    w.go(w.empty(1), p)
                w.run(0.3)
                self.assertEqual(w.me(host).kind, w.forms[want], path)

    def test_who_wins(self):
        w = World(3, seed=2).begin()                                   # 모두 감염되면 술래가 이긴다
        host = w.roles(2)[0]
        for p in w.roles(1):
            w.go((w.me(host).x, w.me(host).y), p)
        w.run(8)
        self.assertEqual(set(w.ended.values()), {"Victory"})
        w = World(3, seed=2).begin()                                   # 시간이 다 되면 대원이 이긴다
        w.drop_foes()
        for k, p in enumerate(w.people):
            w.go(w.empty(k), p)
        self.assertFalse(w.run(w.D.n["survive"] - 5, lambda: w.ended))
        w.run(8)
        for p in w.people:
            self.assertEqual(w.ended[p], "Victory" if w.var(p, "role") == 1 else "Defeat")
        w = World(3, seed=2).begin()                                   # 술래가 모두 죽으면 대원이 이긴다
        host = w.roles(2)[0]
        w.drop(w.find(host, "Men"))
        w.run(4)
        self.assertEqual((w.ended[host], w.heard(host, "zombie_dead"), w.heard(host, "lose_dead")), ("Defeat", 1, 1))
        self.assertEqual([w.ended[p] for p in w.roles(1)], ["Victory"] * 2)

    def test_every_door_goes_to_its_partner(self):
        for path in DESIGNS:
            w = World(2, path).begin()
            w.drop_foes()
            p = w.roles(1)[0]
            for i, s in enumerate(w.D.sides):
                w.deaths[p, recipe.VAR["safe"]] = 10 ** 6
                w.go(w.side(i, "in"), p)
                w.run(0.5)                                             # 나온 뒤에 도로 빨려 들어가지 않는다
                self.assertEqual((w.me(p).x, w.me(p).y), w.side(i ^ 1, "out"), (path, i))
            far = [i for i, s in enumerate(w.D.sides) if s["say"]]
            self.assertEqual(sorted({b for q, b in w.centers if q == p}), sorted(f"exit {i}" for i in far))

    def test_borrow_only_while_beside(self):
        """원본처럼 대원을 따라다니는 두 칸 네모 안에 있을 때만 내 유닛이다. 떨어지면 같은 방이어도 그 자리에서 풀린다."""
        for path in ALL:
            w = World(2, path).begin()
            w.drop_foes()
            p = w.roles(1)[0]
            for x in w.people:
                if x != p:
                    w.go((-9, -9), x)
                w.deaths[x, recipe.VAR["safe"]] = 10 ** 6
            self.assertEqual(w.box["reach 1"][2:], [1, 1])
            blocks = w.find(P7, "Men")
            for block in blocks:
                w.units = [u for u in w.units if not any(u is b for b in blocks)] + [block]      # 하나씩만 놓고 본다
                at = block.x, block.y
                w.go((at[0] + 2.5, at[1]), p)
                w.run(0.3)
                self.assertEqual(block.owner, P7)
                w.go((at[0] + .9, at[1]), p)
                w.run(0.3)
                self.assertEqual(block.owner, p)
                block.x, w.me(p).x = at[0] + 1, at[0] + 1.9            # 함께 움직이면 계속 내 것이다
                w.run(0.3)
                self.assertEqual(block.owner, p)
                w.go((at[0] + 4, at[1]), p)
                w.run(0.3)
                self.assertEqual((block.owner, block.x, block.y), (P7, at[0] + 1, at[1]))
            self.assertEqual(w.heard(p, "borrow"), 1)

    def test_one_beside_keeps_the_others_of_its_kind(self):
        """원본 트리거가 종류마다 본다. 같은 종류가 하나라도 곁에 있으면 먼저 빌린 것도 내 것으로 남고, 다 떨어지면 함께 풀린다."""
        w = World(2).begin()
        w.drop_foes()
        p = w.roles(1)[0]
        w.go((-9, -9), w.roles(2)[0])
        a, b = w.find(P7, w.blocks[0])[:2]
        other = w.find(P7, w.blocks[1])[0]
        for u, want in ((a, [p, P7, P7]), (b, [p, p, P7]), (other, [P7, P7, p])):
            w.go((u.x, u.y), p)
            w.run(0.3)
            self.assertEqual([a.owner, b.owner, other.owner], want)

    def test_borrow_until_leaving_the_room(self):
        """rules.borrow 가 room 이면 같은 방에서는 멀리 떨어져도 내 것이다. 방을 나가면 그 자리에 남는다."""
        for path in DESIGNS:
            data = recipe.read(path)
            data["rules"]["borrow"] = "room"
            w = World(2, data).begin()
            w.drop_foes()
            p, host = w.roles(1)[0], w.roles(2)[0]
            w.go((-9, -9), host)
            for block in w.find(P7, "Men"):
                cell = w.D.cell_at((int(block.x), int(block.y)))
                room, at = w.D.room_of[cell], (block.x, block.y)
                w.go(at, p)
                w.run(0.3)
                self.assertEqual(block.owner, p)
                for c in [c for c, r in enumerate(w.D.room_of) if r == room]:      # 방 안 어디로 가든, ㄴ자 방의 다른 네모여도
                    x, y, a, b = w.D.cells[c]
                    for spot in ((x, y), (x + a - 1, y), (x, y + b - 1), (x + a - 1, y + b - 1), w.D.middle(c)):
                        w.go(w.mid(spot), p)
                        w.run(0.2)
                        self.assertEqual(block.owner, p, (path, room, spot))
                w.go(w.empty((room + 1) % len(w.D.d["rooms"])), p)
                w.run(0.3)
                self.assertEqual((block.owner, block.x, block.y), (P7, *at))
            self.assertEqual(w.heard(p, "borrow"), 1)

    def test_borrowed_unit_returns_when_caught(self):
        w = World(2).begin()
        w.drop_foes()
        p, host = w.roles(1)[0], w.roles(2)[0]
        block = w.find(P7, w.blocks[0])[0]
        w.go((block.x + 1, block.y), host)                             # 술래는 못 빌리고, 막힌 것은 부술 수 있다
        w.run(0.3)
        self.assertEqual((block.owner, w.ally[host, P7]), (P7, "Enemy"))
        w.go((block.x + 1, block.y), p)                                # 빌린 채 잡혀도 돌려놓는다
        w.run(3)
        self.assertEqual((w.var(p, "role"), block.owner), (2, P7))

    def test_alliances_follow_roles(self):
        w = World(4, seed=1).begin()
        w.drop_foes()
        w.run(1)
        for a in w.people:
            for b in w.people:
                if a != b:
                    same = w.var(a, "role") == w.var(b, "role")
                    self.assertEqual(w.ally[a, b], "Ally" if same else "Enemy", (a, b))

    def test_infected_are_allies_before_they_appear(self):
        """감염자가 생기는 순간에 이미 다른 감염자, 컴퓨터 술래와 서로 동맹이다. 적인 채로 생기면 곁의 감염자와 때리기 시작하고,
        때리던 유닛은 나중에 동맹이 되어도 멈추지 않는다."""
        for path in DESIGNS:
            for people, seed in ((2, 0), (2, 1), (3, 0), (4, 1), (6, 2)):
                w, seen = World(people, path, seed), set()
                for c in range(recipe.CYCLES * 60):
                    w.cycle()
                    infected = [p for p in w.people if w.var(p, "role") == 2]
                    for p in infected:
                        if p in seen or not any(u.kind in w.forms for u in w.body(p)):
                            continue
                        seen.add(p)
                        for q in [x for x in infected if x != p] + [P8]:
                            self.assertEqual((w.ally.get((p, q)), w.ally.get((q, p))), ("Ally", "Ally"), (path, people, p, q))
                    if c % 24 == 0 and seen and w.roles(1):             # 감염자 하나를 남은 대원 곁에 붙인다
                        p = w.me(w.roles(1)[0])
                        w.go((p.x + 1, p.y), sorted(seen)[0])
                self.assertEqual(seen, set(w.people))                  # 한 명도 빠짐없이 감염자로 나왔다

    def test_computer_zombie_is_on_the_infected_side(self):
        """여럿일 때 컴퓨터 술래는 설계가 바랄 때만 나온다. 나오면 감염된 사람과 동맹이고 남은 대원과는 적이다."""
        waves = [{"at": 0, "form": 0}, {"at": 60, "form": 1}]
        for path in DESIGNS:
            for computer, come in (({"when": "alone"}, False), ({"when": "always"}, True)):
                w = World(2, remade(path=path, computer={**computer, "waves": waves}), seed=1).begin()
                host, p = w.roles(2)[0], w.roles(1)[0]
                w.go((-9, -9), host)
                w.go((-20, -9), p)
                self.assertEqual(w.run(90, lambda: w.find(P8, "Men")), come, computer)
                if come:
                    self.assertEqual([w.ally[pair] for pair in ((P8, host), (host, P8), (P8, p), (p, P8))], ["Ally", "Ally", "Enemy", "Enemy"])

    def test_clock_matches_text(self):
        """글이 나온 순간의 화면 시계가 글에 적힌 시간이다."""
        for path in DESIGNS:
            w, D = World(1, path), recipe.Design(recipe.read(path))
            w.cycle()
            self.assertAlmostEqual(w.timer, D.clock["scatter"], delta=0.5)
            w.begin()
            self.assertAlmostEqual(w.timer, D.clock["survive"], delta=1.5)
            w.deaths["Player 1", recipe.VAR["safe"]] = 10 ** 6
            self.assertTrue(w.run(D.n["survive"], lambda: w.heard("Player 1", "minute")))
            self.assertAlmostEqual(w.timer, 60, delta=0.5)
            told = {k: recipe.told_times(recipe.plain(D.d["text"]["messages"][k], **D.values())) for k in ("start", "go", "minute")}
            self.assertEqual(told, {"start": [D.clock["scatter"]], "go": [D.clock["survive"]], "minute": [60]})

    def test_left_count_and_dropped_player(self):
        w = World(4, seed=1).begin()
        for k, p in enumerate(w.people):
            w.go(w.empty(k), p)
        w.run(4)
        self.assertEqual([w.heard(p, "left") for p in w.people], [1] * 4)
        gone = w.roles(1)[0]
        block = w.find(P7, w.blocks[0])[0]
        block.owner = gone                                             # 유닛을 빌린 채 나갔다
        w.leave(gone)
        w.run(1)
        self.assertEqual((len(w.find("Player 12", "Any unit")), block.owner, w.var(P8, "crew")), (0, P7, 2))
        self.assertEqual([w.heard(p, "left") for p in w.people], [2] * 3)

    def test_infected_and_evolved_appear_against_a_wall(self):
        """벽에 붙은 채 뽑히거나 잡히거나 진화해도 새 유닛이 나오고, 옛 유닛은 남지 않는다."""
        for path in DESIGNS:
            w = World(6, path, seed=3)
            w.hug = True
            w.begin()
            host = w.roles(2)[0]
            for want in (0, 1, 2):
                while w.money.get((host, "gas"), 0) < (w.D.forms[want]["catches"] if want else 0):
                    p = w.roles(1)[0]
                    w.go((w.me(p).x, w.me(p).y), host)
                    self.assertTrue(w.run(3, lambda: w.var(p, "role") == 2))
                    w.go((-20 - 9 * len(w.roles(2)), -9), host)
                    w.run(0.4)
                    self.assertEqual([u.kind for u in w.body(p)], [w.forms[0]], (path, p))
                w.run(0.4)
                self.assertEqual([u.kind for u in w.body(host)], [w.forms[want]], (path, want))
                self.assertEqual((w.var(host, "role"), w.heard(host, "zombie_dead")), (2, 0))

    def test_dies_while_turning(self):
        """감염자로 바뀌는 사이에 대원이 죽어 벽 곁의 자리가 비어도 시작 자리에서 나온다."""
        w = World(3, seed=1).begin()
        w.hug = True
        w.run(3)
        host, p = w.roles(2)[0], w.roles(1)[0]
        w.go((w.me(p).x, w.me(p).y), host)
        self.assertTrue(w.run(3, lambda: w.var(p, "role") == 2))
        w.drop(w.body(p))
        w.go((-9, -9), host)
        w.run(0.5)
        self.assertEqual([(u.kind, u.x, u.y) for u in w.body(p)], [(w.forms[0], *w.box["start"][:2])])

    def test_any_seats_play_the_same(self):
        """사람이 P1 부터 차례로 앉지 않아도 감염자가 한 명 나오고, 모두 감염되거나 시간이 다 되면 끝난다."""
        for path in DESIGNS:
            for seats in ((3,), (6,), (2, 5), (3, 4, 6)):
                w = World(seats, path, seed=sum(seats)).begin()
                self.assertEqual(w.var(P8, "people"), len(seats))
                self.assertEqual((len(w.roles(2)), bool(w.find(P8, "Men"))), (0, True) if len(seats) == 1 else (1, False), (path, seats))
                for p in w.people:                                     # 시간이 다 된다
                    w.deaths[p, recipe.VAR["safe"]] = 10 ** 6
                w.run(4)
                w.timer = 1
                self.assertTrue(w.run(4, lambda: len(w.ended) == len(seats)))
                self.assertEqual({p for p, how in w.ended.items() if how == "Victory"}, set(w.roles(1)))
                if len(seats) > 1:                                     # 모두 감염시킨다
                    w = World(seats, path, seed=sum(seats)).begin()
                    host = w.roles(2)[0]
                    for _ in seats[1:]:
                        w.go((w.me(w.roles(1)[0]).x, w.me(w.roles(1)[0]).y), host)
                        w.run(3)
                    w.run(3)
                    self.assertEqual(w.ended, {p: "Victory" for p in w.people}, (path, seats))

    def test_leaving_before_the_draw(self):
        """준비 시간에 나간 사람은 뽑히지 않고 인원에도 안 들어간다. 혼자 남으면 컴퓨터 술래가 맡는다."""
        for path in DESIGNS:
            for seats, gone in ((3, 1), (6, 4), (2, 1), ((2, 5, 6), 2)):
                for seed in range(4):
                    for p12 in (bool(seed % 2),):
                        w = World(seats, path, seed)
                        w.p12 = p12
                        w.run(6)
                        for p in w.people[:gone]:
                            w.leave(p)
                        w.begin()
                        left, at = len(w.people), (path, seats, gone, seed, p12)
                        self.assertEqual(w.var(P8, "people"), left, at)
                        self.assertEqual((len(w.roles(2)), bool(w.find(P8, "Men"))), (0, True) if left == 1 else (1, False), at)
                        for p in w.people:
                            w.deaths[p, recipe.VAR["safe"]] = 10 ** 6
                        w.run(8)
                        self.assertEqual((w.var(P8, "phase"), w.ended), (recipe.PLAY, {}), at)

    def test_leaving_while_playing(self):
        """놀다가 나가도 남은 사람이 끝까지 간다. 감염되는 바로 그 순간에 나가도 그렇다."""
        for p12 in (True, False):
            for wait in range(4):                                      # 닿은 뒤 몇 바퀴 만에 나가는가
                w = World((2, 3, 5, 6), seed=1).begin()
                w.p12 = p12
                w.run(3)
                host, p = w.roles(2)[0], w.roles(1)[0]
                w.go((w.me(p).x, w.me(p).y), host)
                self.assertTrue(w.run(3, lambda: w.var(p, "role") == 2))
                for _ in range(wait):
                    w.cycle()
                w.leave(p)
                for q in w.people:
                    w.deaths[q, recipe.VAR["safe"]] = 10 ** 6
                w.run(2)
                self.assertEqual((w.var(P8, "crew"), w.var(P8, "foes"), w.var(P8, "phase")), (2, 1, recipe.PLAY))
                w.leave(host)                                          # 감염자가 아무도 안 남으면 대원이 이긴다
                w.run(2)
                self.assertEqual(w.ended, {q: "Victory" for q in w.people}, (p12, wait))
            w = World((2, 4, 5), seed=1).begin()                       # 대원이 모두 나가면 감염자가 이긴다
            w.p12 = p12
            w.run(3)
            for q in w.roles(1):
                w.leave(q)
            w.run(4)
            self.assertEqual(w.ended, {q: "Victory" for q in w.people})

    def test_objectives_without_color_are_refused(self):
        for change in (lambda d: d["text"].update(objectives="{기본}대원은 끝까지 버티세요.|감염자는 모두 잡으세요."),
                       lambda d: d["options"]["eud_rush"]["text"].update(objectives="숙주가 빨라집니다.")):
            got = [m for _k, _w, m in recipe.plan_problems(recipe.Design(with_rush(change)))]
            self.assertEqual(len([m for m in got if "색이 없습니다" in m]), 1, got)

    def test_messages_do_not_flood(self):
        """문을 드나들고 유닛을 빌리며 돌아다녀도 같은 글이 바퀴마다 되풀이되지 않는다."""
        for path in DESIGNS:
            w, last = World(3, path, seed=5).begin(), set()
            spots = [w.side(i, "in") for i in range(len(w.D.sides))] + [w.mid(p["at"]) for p in w.D.d["props"]]
            for n in range(60 * recipe.CYCLES):
                if n % (5 * recipe.CYCLES) == 0:
                    for p in w.people:
                        w.go(w.rng.choice(spots), p)
                w.said.clear()
                w.cycle()
                now = set(w.said)
                self.assertFalse(now & last)
                last = now

    def test_extras_run(self):
        w = World(2, extras=("late-blocker.json", "late-blocker.txt", "last-minute-ping.txt")).begin()
        w.drop_foes()
        for k, p in enumerate(w.people):
            w.go(w.empty(k), p)
        count = len(w.find(P7, w.blocks[0]))
        w.timer = 214
        w.run(1)
        self.assertEqual(len(w.find(P7, w.blocks[0])), count)
        w.run(6)
        self.assertEqual(len(w.find(P7, w.blocks[0])), count + 1)
        w.timer = 59
        w.run(0.5)
        self.assertEqual([sum("미니맵" in s for q, s in w.said if q == p) for p in w.people], [int(w.var(p, "role") == 2) for p in w.people])


def late():
    """백신의 고를 수 있는 다른 방식을 모두 켠 조각: 나중에 놓이고, 잃으면 아무 데나 다시 놓이고, 감염자도 가는 출구가 둘이고, 버텨도 이긴다."""
    v = copy.deepcopy(recipe.read(VACCINE)["options"]["vaccine"])
    v.update(spots=[[74, 14], [15, 28], [80, 29], [25, 55], [48, 32]], appear="5:00", lost="spots", time="win",
             exit={"unit": "Terran Beacon", "name": "탈출선 타는 곳", "at": [[27, 8], [76, 56]], "open": True})
    v["text"].pop("inside")
    v["text"]["appear"] = "{노랑}{등장시간} 남았습니다. 백신이 나왔습니다!"
    return {"options": {"vaccine": v}}


def with_vaccine(change=None, design=DECKS, more=None):
    """예시에 vaccine 조각을 얹은 설계. change 로 조각을 망칠 수 있다."""
    data = recipe.read(design)
    recipe.overlay(data, more or late(), "조각")
    if change:
        change(data["options"]["vaccine"])
    return data


class Carry(unittest.TestCase):
    """선택 항목 vaccine 을 원본처럼 켰을 때(예시 조각). 처음부터 놓여 있고, 잃으면 그 자리에 떨어지고, 감염자는 출구 방에 못 들어가고, 시계가 없다."""

    def items(self, w):
        return w.find(P7, w.v["unit"])

    def start(self, people, seed=1):
        w = World(people, DECKS, seed, options=VACCINE).begin()
        w.v = w.D.vaccine
        w.drop_foes()
        for k, p in enumerate(w.people):
            w.go((-20 - 4 * k, -9) if w.var(p, "role") == 1 else (-9, -9), p)
        self.assertTrue(w.run(2, lambda: self.items(w)))      # 감염자가 나오자마자 놓여 있다
        w.run(0.3)
        return w

    def test_out_with_it_wins_and_time_does_not(self):
        for seed in range(3):
            w = self.start(4, seed)
            crew, p = w.roles(1), w.roles(1)[-1]
            at = w.mid(w.v["exit"]["at"][0])
            self.assertEqual([w.heard(q, "appear") + w.heard(q, "hunt") for q in w.people], [1] * 4)
            w.go(at, crew[0])                                          # 빈손으로 바깥에 서 있으면 안 잡히지만 이기지도 못한다
            w.run(60)
            self.assertEqual((w.ended, w.timer, w.var(crew[0], "role")), ({}, 0, 1))
            Vaccine.take(self, w, p)
            w.run(1)
            self.assertFalse(w.ended)
            w.go(at, p)
            w.run(1)
            self.assertEqual(w.ended, {q: "Victory" if q in crew else "Defeat" for q in w.people})

    def test_it_falls_where_the_holder_falls(self):
        for how in ("감염", "죽음", "나감"):
            w = self.start(4, 2)
            host, (p, q, _r) = w.roles(2)[0], w.roles(1)
            Vaccine.take(self, w, p)
            at = w.empty(8)
            w.go(at, p)
            w.run(0.5)
            if how == "감염":
                w.go(at, host)
            elif how == "죽음":
                w.drop([w.me(p)])
            else:
                w.leave(p)
            self.assertTrue(w.run(3, lambda: self.items(w)), how)
            w.run(0.5)
            self.assertEqual([(u.x, u.y) for u in self.items(w)], [at], how)
            self.assertEqual((w.var(P8, "holder"), [w.heard(x, "lost") for x in w.people]), (0, [1] * len(w.people)))
            for x in w.roles(2):
                w.go((-9, -9), x)
            w.run(0.3)
            Vaccine.take(self, w, q)                                   # 다른 사람이 그 자리에서 주워 이긴다
            w.go(w.mid(w.v["exit"]["at"][0]), q)
            w.run(1)
            self.assertEqual(w.ended[q], "Victory")

    def test_infected_are_sent_back(self):
        """감염자는 출구 방에 못 들어간다. 첫 감염자가 거기서 뽑혀도 돌려보낸다. 컴퓨터도 그 방을 안 찾아간다."""
        w = self.start(3)
        host, out = w.roles(2)[0], w.D.outside
        for c, r in enumerate(w.D.room_of):
            if r == out:
                n = w.heard(host, "inside")
                w.go(w.mid(w.D.middle(c)), host)
                w.run(0.2)
                self.assertEqual(((w.me(host).x, w.me(host).y), w.heard(host, "inside")), (tuple(w.box["back"][:2]), n + 1))
        w = World(6, DECKS, 3, options=VACCINE)                        # 모두 출구 방에서 시작해 안 움직였다
        w.begin()
        w.run(1)
        for p in w.roles(2):
            self.assertNotEqual(w.D.room_of[w.D.cell_at((int(w.me(p).x), int(w.me(p).y)))], out)
        w = World(1, DECKS, options=VACCINE).begin()
        w.deaths["Player 1", recipe.VAR["safe"]] = 10 ** 6
        w.go(w.mid(w.D.vaccine["exit"]["at"][0]))
        been = set()
        for _ in range(240):
            w.run(1)
            z = w.find(P8, "Men")[0]
            been.add(w.D.cell_at((int(z.x), int(z.y))))
        rooms = {w.D.room_of[c] for c in been if c is not None}
        self.assertNotIn(out, rooms)
        self.assertGreater(len(rooms), 5)

    def test_example_and_bad_values(self):
        def told(change=None, **more):
            data = {**with_vaccine(change, more=recipe.read(VACCINE)), **more}
            return recipe.shape_problems(data) or recipe.plan_problems(recipe.Design(data))
        self.assertEqual(told(), [])
        for where, change in {
                "exit.back": lambda v: v["exit"].pop("back"), "exit.back ": lambda v: v["exit"].update(back=[76, 55]), "exit.back  ": lambda v: v["text"].pop("inside"),
                "exit.at": lambda v: v["exit"].update(at=[[76, 56], [28, 8]]), "appear": lambda v: v.update(appear="5:00"),
                "unit": lambda v: v.update(unit="Terran Vespene Gas Tank Type 2"), "lost": lambda v: v.update(lost="there")}.items():
            self.assertIn("options.vaccine." + where.strip(), [w for _k, w, _m in told(change)], where)
        self.assertIn("options.vaccine.time", [w for _k, w, _m in told(events=[{"at": "3:00", "do": "say", "say": "3분 남았습니다."}])])
        data = with_vaccine(more={"options": recipe.read(VACCINE)["options"]})          # 글을 안 바꾸면 없는 시간을 말한다
        self.assertIn("text.messages.go", [w for _k, w, _m in recipe.plan_problems(recipe.Design(data))])

    def test_all_korean_comes_from_the_design(self):
        text = recipe.Script(recipe.Design(marked(with_vaccine(more=recipe.read(VACCINE))))).build()
        for s in re.findall(r'"((?:[^"\\]|\\.)*)"', text):
            if HANGUL.search(s):
                self.assertIn(MARK, s)


class Vaccine(unittest.TestCase):
    """선택 항목 vaccine 의 다른 방식(late). 나중에 놓이고 버텨도 이긴다."""

    def start(self, people, seed=1, computer=False):
        """감염자와 대원을 맵 밖에 따로 세워 두고, 물건이 막 놓인 때까지 돌린다."""
        w = World(people, DECKS, seed, options=late()).begin()
        w.v = w.D.vaccine
        if not computer:
            w.drop_foes()
        for k, p in enumerate(w.people):
            w.go((-20 - 4 * k, -9) if w.var(p, "role") == 1 else (-9, -9), p)
        w.run(2)
        self.assertFalse(self.items(w))                                # 아직 안 놓였다
        w.timer = w.D.appear + 1
        w.run(0.5)
        self.assertFalse(self.items(w))
        self.assertTrue(w.run(3, lambda: self.items(w)))
        w.run(0.3)
        self.assertEqual(len(self.items(w)), 1)
        return w

    def items(self, w):
        return w.find(P7, w.v["unit"])

    def take(self, w, p):
        u = self.items(w)[0]
        w.go((u.x, u.y), p)
        w.run(0.3)
        self.assertEqual((self.items(w), w.var(P8, "holder")), ([], int(p[-1])))

    def test_off_is_untouched(self):
        """안 적으면 물건도 자리도 없다. 켜면 뼈대의 트리거는 그대로 있고 새 트리거가 끼어들 뿐이다."""
        off = recipe.read(DECKS)
        text = recipe.Script(recipe.Design(off)).build()
        self.assertEqual(text, recipe.Script(recipe.Design({**off, "options": {}})).build())
        self.assertNotRegex(text, "vaccine|escape|" + "|".join([*recipe.ITEMS, *recipe.EXITS, recipe.VAR["holder"]]))
        old, new = text.split(recipe.SEP), iter(recipe.Script(recipe.Design(with_vaccine())).build().split(recipe.SEP))
        missing = [b for b in old if "Set Mission Objectives" not in b and b not in new]
        self.assertEqual(missing, [])

    def test_carry_to_either_exit_wins(self):
        for m in range(2):
            for people in (1, 4):
                w = self.start(people, seed=m + 1)
                crew = w.roles(1)
                p = crew[-1]
                self.assertEqual([w.heard(q, "appear") for q in w.people], [int(q in crew) for q in w.people])
                self.assertEqual([w.heard(q, "hunt") for q in w.people], [int(q not in crew) for q in w.people])
                at = w.mid(w.v["exit"]["at"][m])
                w.go(at, p)                                            # 빈손으로 출구에 가도 아무 일 없다
                w.run(1)
                self.assertFalse(w.ended)
                self.take(w, p)
                w.go(w.empty(0), p)
                w.run(2)                                               # 들고만 있어서는 안 끝난다
                self.assertFalse(w.ended)
                self.assertEqual([(w.heard(q, "mine"), w.heard(q, "taken")) for q in w.people], [(int(q == p), int(q != p)) for q in w.people])
                w.go(at, p)
                w.run(1)
                self.assertEqual(w.ended, {q: "Victory" if q in crew else "Defeat" for q in w.people})
                self.assertEqual([w.heard(q, "win_escape") + w.heard(q, "lose_escape") for q in w.people], [1] * people)
                self.assertFalse(sum(w.heard(q, k) for q in w.people for k in ("win_time", "win_kill", "lose_time", "lost")))

    def test_caught_dead_or_gone_holder_gives_it_back(self):
        """든 사람이 감염되거나 죽거나 나가면 물건이 다시 하나 놓이고, 다른 사람이 주워 이길 수 있다."""
        seen = set()
        for how in ("감염", "죽음", "나감"):
            for seed in range(8):
                w = self.start(4, seed)
                host, (p, q, _r) = w.roles(2)[0], w.roles(1)
                self.take(w, p)
                if how == "감염":
                    w.go(w.empty(0), p)
                    w.go((w.me(p).x, w.me(p).y), host)
                elif how == "죽음":
                    w.drop([w.me(p)])
                else:
                    w.leave(p)
                self.assertTrue(w.run(3, lambda: self.items(w)), how)
                w.run(0.5)
                self.assertEqual((len(self.items(w)), w.var(P8, "holder")), (1, 0), how)
                self.assertEqual([w.heard(x, "lost") for x in w.people], [1] * len(w.people))
                u = self.items(w)[0]
                seen.add((int(u.x), int(u.y)))
                for x in w.roles(2):                                   # 감염자는 밟아도 못 줍는다
                    w.go((u.x, u.y), x)
                w.run(0.5)
                self.assertEqual((len(self.items(w)), w.var(P8, "holder")), (1, 0))
                for x in w.roles(2):
                    w.go((-9, -9), x)
                w.run(1.2)
                self.take(w, q)
                w.go(w.mid(w.v["exit"]["at"][seed % 2]), q)
                w.run(1)
                self.assertEqual((w.ended[q], w.ended[host]), ("Victory", "Defeat"))
        self.assertEqual(seen, {tuple(x) for x in w.v["spots"]})       # 모든 자리에 놓인다

    def test_old_ways_to_win_still_work(self):
        for held in (False, True):
            w = self.start(3, seed=2)                                  # 시간이 다 되면
            crew = w.roles(1)
            if held:
                self.take(w, crew[0])
                w.go(w.empty(0), crew[0])
            w.timer = 1
            w.run(3)
            self.assertEqual({q: w.ended[q] for q in crew}, dict.fromkeys(crew, "Victory"))
            self.assertEqual(w.heard(crew[0], "win_time"), 1)
            w = self.start(3, seed=2, computer=True)                   # 감염자가 다 죽으면
            crew = w.roles(1)
            if held:
                self.take(w, crew[0])
                w.go(w.empty(0), crew[0])
            w.drop(w.find(w.roles(2)[0], "Men"))
            w.run(3)
            self.assertEqual((w.ended[crew[0]], w.heard(crew[0], "win_kill")), ("Victory", 1))
        w = self.start(2, seed=2)                                      # 다 잡히면 물건이 있어도 진다
        w.go(w.empty(0), w.roles(1)[0])
        w.go(w.empty(0), w.roles(2)[0])
        w.run(4)
        self.assertEqual(set(w.ended.values()), {"Victory"})
        self.assertEqual(sum(w.heard(q, "win_infected") for q in w.people), 2)

    def test_nothing_after_the_escape_changes_the_result(self):
        """탈출한 뒤 끝나기를 기다리는 동안 닿거나 유닛이 사라져도 감염으로 보지 않고, 감염자가 이긴 것으로 바뀌지 않는다."""
        for how in ("닿음", "사라짐"):
            w = self.start(2, seed=2, computer=True)
            p, host = w.roles(1)[0], w.roles(2)[0]
            self.take(w, p)
            w.go(w.mid(w.v["exit"]["at"][0]), p)
            self.assertTrue(w.run(2, lambda: w.var(P8, "phase") == recipe.ESCAPED))
            self.assertEqual(w.me(p).kind, w.runner)                   # 탈출해도 유닛은 그대로 있다
            if how == "닿음":
                w.go((w.me(p).x, w.me(p).y), host)
            else:
                w.drop([w.me(p)])
            w.run(6)
            self.assertEqual((w.var(p, "role"), w.var(P8, "phase"), w.ended), (1, recipe.ESCAPED, {p: "Victory", host: "Defeat"}), how)

    def test_computer_zombie_still_hunts(self):
        """혼자일 때도 물건이 놓이고, 컴퓨터 술래는 물건을 든 사람을 똑같이 쫓는다."""
        w = World(1, DECKS, options=late()).begin()
        w.v = w.D.vaccine
        w.deaths["Player 1", recipe.VAR["safe"]] = 10 ** 6
        w.timer = w.D.appear
        w.run(1)
        self.take(w, "Player 1")
        w.go(w.empty(0))
        w.deaths["Player 1", recipe.VAR["safe"]] = 0
        self.assertTrue(w.run(240, lambda: not w.roles(1)))
        w.run(1)
        self.assertEqual((w.ended["Player 1"], w.heard("Player 1", "lose_alone")), ("Defeat", 1))

    def test_no_wait_no_eud_and_new_names_only(self):
        """새 트리거는 끝날 때 말고는 기다리지 않고, 뼈대의 스위치·죽음 수·로케이션과 겹치지 않는다."""
        off = recipe.Script(recipe.Design(recipe.read(DECKS))).build().split(recipe.SEP)
        new = [b for b in recipe.Script(recipe.Design(with_vaccine())).build().split(recipe.SEP) if b not in off]
        for b in new:
            if "Victory()" not in b and "Defeat()" not in b:
                self.assertNotRegex(b, r"Wait\(|EUD|Memory")
            self.assertNotRegex(b.split("\n")[0], P7)                   # 중립 자리에는 트리거를 맡기지 않는다
            if P8 in b.split("\n")[0]:
                self.assertNotIn("Wait(", b)
            if "Set Mission Objectives" not in b:                      # 처음에 0 으로 맞추는 것 말고는
                self.assertNotIn("Set Resources(", b)                  # 가스는 잡은 수라 건드리지 않는다
        names = lambda blocks, pattern: set(re.findall(pattern, "".join(blocks)))
        switch = r'Set Switch\("([^"]+)"'
        self.assertFalse(names(new, switch) & names(off, switch))
        mine = {recipe.VAR["news"], recipe.VAR["holder"]}
        self.assertFalse(mine & {u for k, u in recipe.VAR.items() if k not in ("news", "holder")})
        w = World(1, DECKS, options=VACCINE)
        self.assertEqual(len(w.box), w.D.places())
        w = World(1, DECKS, options=late())
        self.assertEqual(len(w.box), w.D.places())
        self.assertFalse({k for k in World(1, DECKS).box} & {k for k in w.box if re.match("vaccine|escape", k)})
        for m in range(2):                                             # 비콘이 덮는 칸과 출구 로케이션이 같다
            x, y, a, b = w.box[f"escape {m}"]
            cells = set(recipe.scmap.footprint_cells(*w.D.vaccine["exit"]["at"][m], *recipe.PAD))
            self.assertEqual({(i, j) for i in range(int(x - a), int(x + a)) for j in range(int(y - b), int(y + b))}, cells)

    def test_all_korean_comes_from_the_fragment(self):
        text = recipe.Script(recipe.Design(marked(with_vaccine()))).build()
        for s in re.findall(r'"((?:[^"\\]|\\.)*)"', text):
            if HANGUL.search(s):
                self.assertIn(MARK, s)

    def test_example_passes_and_broken_ones_are_told(self):
        def told(change=None):
            data = with_vaccine(change)
            return recipe.shape_problems(data) or recipe.plan_problems(recipe.Design(data))
        self.assertEqual(told(), [])
        for key, v in with_vaccine()["options"]["vaccine"]["text"].items():
            if key not in ("objectives", "briefing"):
                self.assertLessEqual(len(recipe.plain(v or "")), 50, key)
        for where, change in {
                "unit": lambda v: v.update(unit="Terran Civilian"), "exit.unit": lambda v: v["exit"].update(unit="Terran Barracks"),
                "spots": lambda v: v.update(spots=v["spots"][:3]), "exit.at": lambda v: v["exit"].update(at=v["exit"]["at"][:1]),
                "spots[1]": lambda v: v["spots"].__setitem__(1, v["spots"][0]), "spots[2]": lambda v: v["spots"].__setitem__(2, [2, 2]),
                "spots[0]": lambda v: v["spots"].__setitem__(0, [30, 8]), "exit.at[1]": lambda v: v["exit"]["at"].__setitem__(1, [95, 63]),
                "appear": lambda v: v.update(appear="8:00"), "appear ": lambda v: v.update(appear="4:57"), "appear  ": lambda v: v.update(appear=300),
                "appea": lambda v: v.update(appea="5:00"), "text.lost": lambda v: v["text"].pop("lost"), "text.mine": lambda v: v["text"].update(mine=" "),
                "text.taken": lambda v: v["text"].update(taken="누가 백신을 들었습니다."), "text.lost ": lambda v: v["text"].update(lost="{번호}번이 잡혔습니다."),
                "text.appear": lambda v: v["text"].update(appear="4분 남았습니다. 백신이 나왔습니다."), "name": lambda v: v.update(name="")}.items():
            got = told(change)
            self.assertIn("options.vaccine." + where.strip(), [w for _k, w, _m in got], recipe.grouped(got))
        near = told(lambda v: v["spots"].__setitem__(4, [51, 21]))
        self.assertIn("문 앞에 붙은", recipe.grouped(near))
        self.assertIn("'vaccine' 을 잘못", recipe.grouped(recipe.shape_problems({**recipe.read(DECKS), "options": {"vacine": {}}})))

    def test_fragment_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "o.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"runner": {}}, f)
            ask = lambda file: recipe.configure(recipe.parser().parse_args(["--design", DECKS, "--options", file, "--check"]))
            with self.assertRaisesRegex(recipe.Refused, "를 담은 파일"):
                ask(path)
        D = ask(VACCINE)                                               # 함께 적은 칸만 바뀌고 나머지는 그대로다
        self.assertEqual((D.vaccine["name"], D.size, D.runner), ("기생체 백신", [96, 128], recipe.read(DECKS)["runner"]))
        self.assertEqual(D.d["text"]["messages"]["got"], recipe.read(DECKS)["text"]["messages"]["got"])

    def judged(self, change=None, games=60, people=6):
        """people 을 줄이면 여럿인 판을 그만큼만 돌린다. 혼자인 판만 보는 검사를 빨리 끝내려는 것이다."""
        data = with_vaccine(change)
        data["starts"] = data["starts"][:people]
        D = recipe.Design(data)
        W = simulate.World(D, Refuse.grid(self, D))
        data["players"] = min(data["players"], people)
        return simulate.judge_vaccine(D, W, games, simulate.rate(simulate.measure(W, ["보통", "잘함", "서투름"], data["players"], games)))

    def test_judge(self):
        """예시는 정한 난이도 안이고, 너무 이른 것은 알려 준다."""
        lines, bad = self.judged()
        self.assertEqual([x for x in bad if x[0] != "알림"], [], "\n".join(lines))
        self.assertIn("만에 끝납니다", recipe.grouped(self.judged(lambda v: v.update(appear="7:30"), 10, 2)[1]))


def remade(change=None, path=LAB, **parts):
    """첫 예시의 방과 문에 다른 규칙을 얹은 설계. 칸은 통째로 바꾸고, change 로 더 고친다."""
    data = recipe.read(path)
    data.update(copy.deepcopy(parts))
    if change:
        change(data)
    return data


SITES = {"unit": "Terran Beacon", "name": "꺼진 발전기", "at": [[31, 9], [50, 28], [33, 50], [10, 41]]}
GATES = {"unit": "Protoss Beacon", "name": "승강기", "at": [[53, 50], [12, 56]]}
WORDS = {"fixing": "여기 서 있으면 고쳐집니다.", "fixed": "{초록}하나 고쳤습니다. {기본}{수}곳 남았습니다.", "open": "{초록}승강기가 열렸습니다! {기본}{탈출시간} 안에 타세요.",
         "hunt": "{빨강}승강기를 막으세요!", "out": "{초록}빠져나왔습니다!", "win": "{초록}연구소에서 나왔습니다!", "late": "{빨강}못 빠져나왔습니다.", "lose": "{빨강}대원이 빠져나갔습니다."}
said = lambda *keys: {k: WORDS[k] for k in keys}
FIX = {"kind": "fix", "sites": SITES, "need": 3, "hold": 5, "exits": GATES, "last": "1:00", "enough": 1, "text": WORDS}
ESCAPE = {"kind": "escape", "exits": GATES, "last": "1:00", "enough": 1, "text": said("open", "hunt", "out", "win", "late", "lose")}
REPAIR = {"kind": "fix", "sites": SITES, "need": 2, "hold": 5, "text": said("fixing", "fixed", "win", "late", "lose")}
rules = lambda **k: {"first": 1, "caught": "infected", "respawn": 0, "vision": "none", "board": "crew", **k}
COOP = {"rules": rules(first=0, caught="out"), "computer": {"when": "always", "waves": [{"at": 0, "form": 0}, {"at": 120, "form": 1}]}}


class Modes(unittest.TestCase):
    """설계가 고르는 목표, 규칙, 사건, 길."""

    def far(self, w):
        """감염자를 맵 밖으로 치우고, 닿아도 안 잡히게 해 한 가지만 본다."""
        for k, p in enumerate(w.people):
            w.deaths[p, recipe.VAR["safe"]] = 10 ** 6
            if w.var(p, "role") == 2:
                w.go((-9 - 5 * k, -9), p)
        return w

    def test_fix_then_leave(self):
        """세 곳을 고치면 나가는 곳이 열린다. 나간 사람은 이기고 못 나간 사람과 감염자는 진다. 고치다 떠나도 고친 만큼은 남는다."""
        for late in (False, True):
            w = self.far(World(4, remade(goal=FIX), seed=1).begin())
            (p, q, r), host = w.roles(1), w.roles(2)[0]
            w.go(w.mid(GATES["at"][0]), r)                             # 열리기 전에는 닿아도 못 나간다
            w.go(w.mid(SITES["at"][0]), p)
            w.run(3)
            self.assertEqual((w.var(P8, "fixed"), w.var(r, "role"), w.heard(p, "goal_fixing")), (0, 1, 1))
            w.go(w.empty(0), p)
            w.run(1)
            w.go(w.mid(SITES["at"][0]), p)
            w.run(2.5)
            self.assertEqual((w.var(P8, "fixed"), [w.heard(x, "goal_fixed") for x in w.people]), (1, [1] * 4))
            self.assertEqual(len(w.find(P7, SITES["unit"])), 0)        # 비콘은 맵이 놓는다. 해석기에는 없으니 지우라는 말만 있었는지 아래에서 본다
            for k in (1, 2):
                w.go(w.mid(SITES["at"][k]), q)
                w.run(6)
            self.assertEqual((w.var(P8, "gate"), w.var(r, "role"), w.heard(host, "goal_hunt"), w.heard(p, "goal_open")), (1, 4, 1, 1))
            self.assertAlmostEqual(w.timer, 60 - 0.5 / recipe.TIMER_UNIT, delta=9)
            self.assertFalse(w.body(r))
            self.assertIn((p, "gate 1"), w.pings)
            w.go(w.mid(GATES["at"][1]), p)
            if late:
                w.go(w.empty(0), q)
                w.run(45)
            else:
                w.go(w.mid(GATES["at"][1]), q)
                w.run(1)
            self.assertEqual(w.ended, {p: "Victory", r: "Victory", q: "Defeat" if late else "Victory", host: "Defeat"})
            self.assertEqual(w.heard(q, "goal_late"), int(late))

    def test_fix_in_time_or_lose(self):
        w = self.far(World(3, remade(goal=REPAIR), seed=1).begin())    # 나가는 곳이 없으면 다 고치는 순간 이긴다
        p = w.roles(1)[0]
        for k in (0, 1):
            w.go(w.mid(SITES["at"][k]), p)
            w.run(6)
        self.assertEqual(w.ended, {x: "Victory" if w.var(x, "role") == 1 else "Defeat" for x in w.people})
        for goal in (REPAIR, FIX):                                     # 시간이 다 되면 감염자가 이긴다
            w = self.far(World(3, remade(goal=goal), seed=1).begin())
            w.run(5)
            w.timer = 1
            w.run(2)
            self.assertEqual(w.ended, {x: "Defeat" if w.var(x, "role") == 1 else "Victory" for x in w.people})

    def test_escape_opens_when_the_clock_ends(self):
        for enough in (1, 2):
            w = self.far(World(4, remade(goal={**ESCAPE, "enough": enough}), seed=1).begin())
            w.run(5)
            self.assertEqual(w.var(P8, "gate"), 0)
            w.timer = 1
            w.run(1.5)
            self.assertEqual((w.var(P8, "gate"), w.ended), (1, {}))
            p, *rest = w.roles(1)
            w.go(w.mid(GATES["at"][0]), p)
            w.run(1)
            self.assertFalse(w.ended)                                  # 남은 사람이 있으니 아직 안 끝난다
            for x in rest:                                             # 나머지는 모두 잡힌다
                w.deaths[x, recipe.VAR["safe"]] = 0
                w.go((w.me(w.roles(2)[0]).x, -9), x)
                w.run(2)
            w.run(2)
            self.assertEqual(w.ended[p], "Victory")                    # 나간 사람은 어떻게 끝나든 이긴다
            self.assertEqual({w.ended[x] for x in w.people if x != p}, {"Defeat"} if enough == 1 else {"Victory"})

    def test_first_infected_count(self):
        for people, first, want in ((6, 2, 2), (6, 3, 3), (3, 3, 2), (2, 2, 1)):
            for seed in range(3):
                w = World(people, remade(rules=rules(first=first)), seed).begin()
                w.run(0.5)
                self.assertEqual(len(w.roles(2)), want, (people, first, seed))
                self.assertEqual([w.heard(p, "picked") for p in w.roles(2)], [1] * want)

    def test_together_against_the_computer(self):
        """아무도 안 뽑히고 컴퓨터만 쫓는다. 잡히면 빠지지만, 남은 사람이 버티면 함께 이긴다."""
        for people in (1, 4, (2, 5)):
            w = World(people, remade(**COOP)).begin()
            self.assertEqual((w.roles(2), len(w.find(P8, "Men"))), ([], 1))
            foe, n = w.find(P8, "Men")[0], len(w.people)
            if n > 1:
                p, *rest = w.people
                w.go((foe.x, foe.y), p)
                w.run(0.3)
                self.assertEqual((w.var(p, "role"), w.body(p), w.heard(p, "caught")), (3, [], 1))
                for x in rest:
                    w.deaths[x, recipe.VAR["safe"]] = 10 ** 6
                w.run(4)
                w.timer = 1
                w.run(2)
                self.assertEqual(w.ended, {x: "Victory" for x in w.people})
            w = World(people, remade(**COOP)).begin()                  # 모두 잡히면 모두 진다
            foe = w.find(P8, "Men")[0]
            for p in w.people:
                w.go((foe.x, foe.y), p)
                w.run(0.3)
            w.run(4)
            self.assertEqual(w.ended, {p: "Defeat" for p in w.people})

    def test_more_people_bring_more_hunters(self):
        """인원 보정: 대원 셋에 하나꼴로 컴퓨터 술래가 더 나온다. 마지막에 하나가 큰 것으로 바뀌어도 수는 그대로다. 나올 때마다 남아 있는 사람을 센다. 잡혀서 구경하는 사람은 세고 나간 사람은 뺀다."""
        def play(people, leave=(), catch=(), **computer):
            """컴퓨터 술래가 끝까지 몇 가지 나왔고, 큰 적이 나왔다는 글을 몇 명이 들었나."""
            data = recipe.read(BOAT)
            data["computer"].update(computer)
            for row in (*data["computer"]["waves"], *data["events"]) if computer.get("scale") is False else ():
                row.pop("people", None)
            w = World(people, data).begin()
            for p in w.people:
                if p in catch:
                    foe = w.find(P8, "Men")[0]
                    w.go((foe.x, foe.y), p)
                    w.run(0.3)
                    self.assertEqual(w.var(p, "role"), 3)
                elif w.body(p):
                    w.go((-9, -9), p)
                w.deaths[p, recipe.VAR["safe"]] = 10 ** 6
            for p in leave:
                w.leave(p)
            w.run(75)
            kinds = {u.kind for u in w.find(P8, "Men")}
            w.timer = 61
            w.run(5)
            last = [u.kind for u in w.find(P8, "Men")]
            self.assertEqual((len(last), last.count(w.forms[2])), (len(kinds), 1))                        # 신전 지기가 큰 것으로 바뀌었다
            self.assertNotIn(w.forms[0], last)
            return len(kinds), sum(w.heard(p, "more") for p in w.people), sum(w.heard(p, "event1") for p in w.people)
        self.assertEqual(play(1), (1, 0, 1))
        self.assertEqual(play(3), (1, 0, 3))
        self.assertEqual(play(4), (2, 4, 4))
        self.assertEqual(play((1, 2, 4, 6)), (2, 4, 4))                # 띄엄띄엄 앉아도 같다
        self.assertEqual(play(6), (2, 6, 6))
        self.assertEqual(play(4, leave=["Player 3"]), (1, 0, 3))
        self.assertEqual(play(4, catch=["Player 1", "Player 2"]), (2, 4, 4))
        self.assertEqual(play(1, scale=False), (2, 1, 1))              # 끄면 혼자서도 다 나온다

    def test_players_can_be_the_hunters(self):
        """같은 맵에서 술래를 플레이어로 바꾼다. 셋에 하나꼴로 뽑히고, 잡힌 사람은 빠질 뿐 술래가 되지 않는다. 혼자면 컴퓨터가 맡는다."""
        for n, want in ((2, 1), (4, 1), (6, 2), ((2, 3, 5), 1)):
            w = World(n, BOAT, seed=2, options=HUNTERS).begin()
            hosts, crew = w.roles(2), w.roles(1)
            self.assertEqual((len(hosts), w.find(P8, "Men")), (want, []))
            p = crew[0]
            w.go((w.me(p).x, w.me(p).y), hosts[0])
            w.run(0.3)
            self.assertEqual((w.var(p, "role"), w.body(p), w.heard(p, "caught"), w.heard(hosts[0], "got")), (3, [], 1, 1))
            for x in w.roles(1):                                       # 다 잡으면 술래가 이긴다
                w.go((w.me(x).x, w.me(x).y), hosts[0])
                w.run(0.3)
            w.run(6)
            self.assertEqual(w.ended, {x: "Victory" if x in hosts else "Defeat" for x in w.people})
        w = World(6, BOAT, seed=3, options=HUNTERS).begin()            # 술래 하나가 총에 맞아 죽고, 대원 하나가 잡히고, 나머지가 배를 탄다
        (a, b), crew = w.roles(2), w.roles(1)
        w.drop(w.body(a))
        w.run(0.5)
        self.assertEqual((w.var(a, "role"), w.heard(a, "zombie_dead")), (recipe.DOWN, 1))
        w.go((w.me(crew[0]).x, w.me(crew[0]).y), b)
        w.run(0.3)
        w.go((-9, -9), b)
        w.timer = 1
        w.run(2)
        for x in w.roles(1):
            w.go(w.mid(w.D.gates["at"][0]), x)
        w.run(8)
        self.assertEqual(w.ended, {x: "Victory" if x in crew else "Defeat" for x in w.people})
        w = World(1, BOAT, options=HUNTERS).begin()
        self.assertEqual(([u.kind for u in w.find(P8, "Men")], w.roles(2)), ([w.forms[0]], []))

    def test_computer_chases_the_one_it_sees(self):
        """대원이 여럿이면 저마다 제 방에 있는 대원을 쫓는다."""
        w = World(4, remade(**COOP), seed=2).begin()
        foe = w.find(P8, "Men")[0]
        for p in w.people:
            w.deaths[p, recipe.VAR["safe"]] = 10 ** 6
            w.go(w.empty(0), p)
        room = w.D.room_of[w.D.cell_at((int(foe.x), int(foe.y)))]
        w.go(w.empty(room), "Player 3")
        w.run(4)
        self.assertLess(math.dist((foe.x, foe.y), (w.me("Player 3").x, w.me("Player 3").y)), 1.5)

    def test_respawn(self):
        for gone in (False, True):
            w = self.far(World(3, remade(rules=rules(respawn=10)), seed=1).begin())
            host = w.roles(2)[0]
            w.money[host, "gas"] = w.D.forms[1]["catches"]
            w.run(4)
            self.assertEqual(w.me(host).kind, w.forms[1])
            w.drop(w.body(host))
            w.run(5)
            self.assertEqual((w.var(host, "role"), w.ended, w.heard(host, "zombie_dead")), (3, {}, 1))      # 다 죽었다고 끝나지 않는다
            if gone:                                                   # 기다리다 나가면 돌아올 감염자가 없으니 끝난다
                w.leave(host)
                w.run(2)
                self.assertEqual(w.ended, {p: "Victory" for p in w.people})
                continue
            w.run(5.7)
            self.assertEqual([u.kind for u in w.body(host)], [w.forms[1]])                                  # 진화한 단계 그대로 둥지에서
            self.assertLess(math.dist((w.me(host).x, w.me(host).y), w.box["nest"][:2]), 2)
            self.assertEqual((w.var(host, "role"), w.ended), (2, {}))

    def test_shared_sight(self):
        w = World(4, remade(rules=rules(vision="both"), events=[{"at": "5:00", "do": "vision", "vision": "infected", "say": "불이 꺼졌습니다."}]), seed=1).begin()
        self.far(w)
        w.run(1)
        sees = lambda a, b: w.vision.get((a, b), False)
        host, crew = w.roles(2)[0], w.roles(1)
        self.assertTrue(all(sees(a, b) for a in crew for b in crew if a != b))
        self.assertFalse(any(sees(host, b) for b in crew))
        p = crew[0]
        w.deaths[p, recipe.VAR["safe"]] = 0
        w.go((w.me(host).x, w.me(host).y), p)
        w.run(1)
        self.assertEqual((sees(p, host), sees(host, p), [sees(p, x) for x in crew[1:]]), (True, True, [False] * 2))
        w.timer = 300
        w.run(1)
        self.assertFalse(sees(crew[1], crew[2]) or sees(crew[2], crew[1]))      # 정전 뒤에는 대원끼리 못 본다
        self.assertTrue(sees(p, host))
        self.assertNotIn('"-Vi', World(2).text)                        # 안 쓰면 시야를 끊는 트리거도 없다

    def test_things_happen_on_the_clock(self):
        tank = "Terran Siege Tank (Tank Mode)"
        events = [{"at": "3:00", "do": "open", "doors": [0], "say": "문이 열렸습니다."}, {"at": "6:00", "do": "props", "props": [{"unit": tank, "at": [31, 9]}], "to": "crew", "say": "전차가 왔습니다."},
                  {"at": "5:00", "do": "close", "doors": [0, 3], "say": "문이 닫혔습니다."}, {"at": "2:00", "do": "reveal", "every": "0:30", "to": "infected", "say": "대원이 보입니다."},
                  {"at": "1:20", "do": "hunter", "form": 2, "people": 1, "say": "하나 더 나왔습니다."}]
        w = self.far(World(3, remade(events=events), seed=1).begin())
        self.assertEqual([e["at"] for e in w.D.events], ["6:00", "5:00", "3:00", "2:00", "1:20"])
        p, host, count = w.roles(1)[0], w.roles(2)[0], lambda: sum(u.kind == tank for u in w.units)
        tanks = count()
        at = lambda clock: (setattr(w, "timer", recipe.ticks(clock) + .5), w.run(1.5))
        door = lambda: (w.go(w.side(0, "in"), p), w.run(.3), (w.me(p).x, w.me(p).y) == w.side(1, "out"))[-1]
        self.assertTrue(door())
        at("6:00")
        self.assertEqual((count(), w.heard(p, "event1"), w.heard(host, "event1")), (tanks + 1, 1, 0))
        at("5:00")
        self.assertFalse(door())
        self.assertEqual((w.var(P8, "stage"), (p, "exit 0") in w.pings), (1, True))
        at("3:00")
        self.assertTrue(door())
        w.pings.clear()
        for clock in ("2:00", "1:30"):
            at(clock)
        self.assertEqual((w.heard(host, "event3"), w.heard(p, "event3")), (2, 0))
        self.assertEqual(sorted(x for x in w.pings if x[0] == host), sorted((host, f"body {q[-1]}") for q in w.roles(1) for _ in range(2)))
        self.assertFalse([x for x in w.pings if x[0] == p])
        at("1:20")
        self.assertEqual([u.kind for u in w.find(P8, "Men")], [w.forms[2]])

    def test_computer_goes_around_a_closed_door(self):
        """문이 닫히면 컴퓨터 술래가 다른 길로 돌아온다. 닫힌 문 앞에 서 있지 않는다."""
        for shut in ([1], [2, 5]):
            w = World(1, remade(events=[{"at": "5:00", "do": "close", "doors": shut, "say": "닫혔습니다."}])).begin()
            w.deaths["Player 1", recipe.VAR["safe"]] = 10 ** 6
            w.run(24)
            self.assertEqual(w.var(P8, "stage"), 1)
            w.orders.clear()
            for n in range(6):
                w.go(w.empty(n))
                w.run(20)
            used = {int(to.split()[1]) // 2 for _w, to, _h in w.orders if to.startswith("door")}
            self.assertTrue(used)
            self.assertFalse(used & set(shut), (shut, used))

    def test_walking_ways(self):
        """걷는 길에는 옮기는 트리거가 없고, 길 가운데 숨은 대원도 찾아가며, 길을 막은 유닛도 부순다."""
        w = World(1, HALLS).begin()
        walks = [k for k, d in enumerate(w.D.d["doors"]) if d.get("walk")]
        self.assertTrue(walks)
        for k in walks:
            self.assertNotIn(f'"door {2 * k}", "exit', w.text)
        k = walks[0]
        x, y, a, b = w.D.necks[k]
        w.deaths["Player 1", recipe.VAR["safe"]] = 10 ** 6
        w.go((x + a / 2, y + b / 2))
        foe = w.find(P8, "Men")[0]
        c = w.D.sides[2 * k]["cell"]
        foe.x, foe.y, foe.goal = *w.mid(w.D.middle(c)), None
        w.run(6)
        self.assertLess(math.dist((foe.x, foe.y), (w.me().x, w.me().y)), 1.5)

    def test_computer_breaks_a_block_that_is_still_mine(self):
        """대원이 방에 남아 막은 유닛이 아직 대원 것일 때도 부순다."""
        w = World(1, remade(rules=rules(borrow="room"))).begin()
        i = next(i for i, s in enumerate(w.D.sides) if s["door"] == 0)
        block, foe = w.find(P7, w.blocks[0])[0], w.find(P8, "Men")[0]
        block.owner, (block.x, block.y) = "Player 1", w.side(i, "mouth")
        w.go(w.mid(w.D.middle(w.D.sides[i]["cell"])))
        w.deaths["Player 1", recipe.VAR["safe"]] = 10 ** 6
        foe.x, foe.y, foe.goal = *w.side(i, "out"), None
        w.orders.clear()
        w.run(0.5)
        self.assertEqual(block.owner, "Player 1")
        self.assertIn((f"front {i}", f"mouth {i}", "attack"), w.orders)

    def test_doors_for_one_side_and_one_way(self):
        def change(d):
            d["doors"][0]["for"], d["doors"][3]["for"], d["doors"][6]["oneway"] = "crew", "infected", True
        w = self.far(World(3, remade(change), seed=1).begin())
        p, host = w.roles(1)[0], w.roles(2)[0]

        def through(i, who):
            w.go(w.side(i, "in"), who)
            w.run(.3)
            return (w.me(who).x, w.me(who).y) == w.side(i ^ 1, "out")
        self.assertEqual([through(i, p) for i in (0, 1, 6, 7, 12, 13)], [True, True, False, False, True, False])
        self.assertEqual([through(i, host) for i in (0, 1, 6, 7, 12, 13)], [False, False, True, True, True, False])

    def test_fewer_seats_and_board(self):
        w = World(3, remade(lambda d: (d.update(starts=d["starts"][:3], players=3), d["rules"].update(board="caught"), d["forms"].pop(), d["text"].update(objectives="{노랑}대원{기본}: 버티세요.")))).begin()
        self.assertEqual((w.D.humans, len(w.forms), len(w.roles(2))), (recipe.HUMANS[:3], 2, 1))
        self.assertNotIn("Player 4", w.text)
        self.assertIn('Leader Board Resources("', w.text)

    def test_notices_can_be_turned_off(self):
        quiet = {"hide": None, "left": None, "minute": None, "borrow": None, "got": None}
        w = World(4, remade(lambda d: d["text"]["messages"].update(quiet)), seed=1).begin()
        w.run(3)
        w.timer = 61
        w.run(2)
        self.assertFalse(any(w.heard(p, k) for p in w.people for k in quiet))
        got = recipe.plan_problems(recipe.Design(remade(lambda d: d["text"]["messages"].update(caught=None))))
        self.assertEqual([x for _k, x, _m in got], ["text.messages.caught"])

    def test_every_mode_ends(self):
        """어떤 규칙이든 혼자서도 여럿이서도, 아무것도 안 해도 끝이 난다."""
        for goal in ({"kind": "survive"}, ESCAPE, FIX, REPAIR):
            for more in ({}, COOP, {"rules": rules(respawn=8, first=2)}):
                for seats in (1, (3, 6)):
                    w = World(seats, remade(goal=goal, **more), seed=3).begin()
                    for _ in range(3):
                        w.run(4)
                        w.timer = min(w.timer, 1)
                    self.assertTrue(w.run(8, lambda: len(w.ended) == len(w.people)), (goal["kind"], more, seats))


class Wishes(unittest.TestCase):
    """사용자가 할 법한 말을 코드는 그대로 두고 설계만 고쳐 들어준다. NOTES.md '이런 말이 나오면' 표와 같다."""

    def test_wishes(self):
        text = lambda d, **k: d["text"]["messages"].update(**k)
        goals = lambda d: d["text"].update(objectives="{노랑}대원{기본}: {초록}시간이 0이 될 때까지{기본} 버티세요.|{빨강}닿으면 끝입니다.")
        wishes = {
            "넷이서 컴퓨터만 피하게": lambda d: (d.update(copy.deepcopy(COOP)), d.update(starts=d["starts"][:4], players=4, bend={"seats": "넷이 한다고 했다"}), d["forms"].pop(), goals(d)),
            "발전기 고치고 탈출하는 걸로": lambda d: d.update(goal=copy.deepcopy(FIX)),
            "헬기 오면 타고 나가야 이기게": lambda d: d.update(goal=copy.deepcopy(ESCAPE)),
            "총 없이 도망만": lambda d: (d["runner"].update(unit="Terran Civilian", damage=0), text(d, win_kill=None)),
            "감염자는 울트라로, 문 말고 걸어서": lambda d: (d["forms"][2].update(unit="Zerg Ultralisk"), [x.update(walk=2) for x in d["doors"]]),
            "15분짜리로 길게": lambda d: d["numbers"].update(survive="22:00"),
            "아주 어렵게, 감염자는 되살아나게": lambda d: (d.update(difficulty="아주 어려움"), d["rules"].update(respawn=15, first=2)),
            "중간에 정전되고 문도 닫히게": lambda d: (d["rules"].update(vision="crew"), d.update(events=[{"at": "4:00", "do": "vision", "vision": "none", "say": "{빨강}불이 나갔습니다!"},
                                            {"at": "3:00", "do": "close", "doors": [3], "say": "{빨강}문이 하나 닫혔습니다."}])),
            "막는 유닛 없이, 진화도 없이": lambda d: (d.update(blockers=[], props=[], forms=d["forms"][:1], computer={"when": "alone", "waves": [{"at": 0, "form": 0}]}), text(d, borrow=None, more=None), goals(d)),
            "네모난 건물로, 2분마다 위치 뜨게": lambda d: (d["ground"].update(how="rect"), [r.pop("cut", None) for r in d["rooms"]],
                                            d.update(events=[{"at": "5:00", "do": "reveal", "every": "2:00", "to": "infected", "say": "{노랑}대원 위치가 보입니다."}])),
        }
        self.assertEqual(len(wishes), 10)
        for said_, change in wishes.items():
            data = remade(change)
            bad = recipe.shape_problems(data)
            self.assertEqual(bad, [], (said_, recipe.grouped(bad)))
            bad = [x for x in recipe.plan_problems(recipe.Design(data)) if not (said_.startswith("감염자는 울트라") and x[1].startswith("doors"))]
            self.assertEqual(bad, [], (said_, recipe.grouped(bad)))      # 걷는 길은 두 끝이 마주 봐야 하니 문 자리는 새로 짜야 한다


class Data(unittest.TestCase):
    def test_no_eud_and_variables_do_not_collide(self):
        for path in ALL:
            w = World(1, path)
            self.assertNotRegex(w.text, "EUD|Memory")
            self.assertLess(max(int(n) for n in re.findall(r'Deaths\([^)]*, (\d+)\)', w.text)), 100000)
            used = {*w.forms, w.runner, *w.blocks, *(s["unit"] for s in w.D.d["scenery"])}
            self.assertFalse(used & set(recipe.VAR.values()))
        names = list(recipe.VAR)
        people, foe = names[:names.index("phase")], names[names.index("phase"):]
        for part in (people, foe):
            self.assertEqual(len({recipe.VAR[k] for k in part}), len(part))

    def test_all_korean_comes_from_the_design(self):
        for path in ALL:
            text = recipe.Script(recipe.Design(marked(recipe.read(path)))).build()
            for s in re.findall(r'"((?:[^"\\]|\\.)*)"', text):
                if HANGUL.search(s):
                    self.assertIn(MARK, s)

    def test_examples_pass_and_differ(self):
        for path in ALL:
            data = recipe.read(path)
            self.assertEqual(recipe.shape_problems(data), [])
            D = recipe.Design(data)
            self.assertEqual([x for x in recipe.plan_talk(D) + recipe.copy_problems(D, path) if x[0] != "알림"], [])
            for key, v in data["text"]["messages"].items():
                self.assertLessEqual(len(recipe.plain(v or "")), 50, key)

    def test_location_count(self):
        for path in ALL:
            w = World(1, path)
            self.assertEqual(len(w.box), w.D.places())

    def test_notes_describe_every_field(self):
        """설계 파일의 칸과 글 칸이 모두 NOTES.md 에 있다."""
        with open(os.path.join(HERE, "NOTES.md"), encoding="utf-8") as f:
            notes = f.read()

        def fields(shape, path=""):
            if isinstance(shape, list):
                yield from fields(shape[0], path + "[]")
            elif isinstance(shape, dict):
                for k, v in shape.items():
                    if shape is recipe.DOOR:
                        yield "doors[].a." + k.rstrip("?")
                    else:
                        yield from fields(v, f"{path}.{k.rstrip('?')}".lstrip("."))
            else:
                yield path[:-2] if path.endswith("[]") else path
        missing = [f for f in dict.fromkeys(fields(recipe.SHAPE)) if f"`{f}`" not in notes]
        self.assertEqual(missing, [])
        for unit in [*recipe.RUNNERS, *recipe.ZOMBIES, *recipe.BLOCKERS]:
            self.assertIn(f"`{unit}`", notes)
        for title in ("새 맵을 설계하는 순서", "설계 파일 형식", "최소 품질", "핵심 트리거", "글 칸", "타일셋별 바닥"):
            self.assertRegex(notes, rf"(?m)^#+ .*{title}")


class Refuse(unittest.TestCase):
    """망친 설계를 거절하고, 고칠 칸을 가리키는지 본다."""

    def told(self, change, path=LAB):
        data = recipe.read(path)
        change(data)
        bad = recipe.shape_problems(data)
        return bad or recipe.plan_problems(recipe.Design(data))

    def assertTold(self, where, change):
        got = self.told(change)
        self.assertIn(where, [w for _k, w, _m in got], recipe.grouped(got))

    def assertHint(self, where, change):
        """거절하지 않고 알려만 준다."""
        data = recipe.read(LAB)
        change(data)
        got = recipe.plan_talk(recipe.Design(data))
        self.assertIn(("알림", where), [(k, w) for k, w, _m in got], recipe.grouped(got))
        self.assertEqual([x for x in got if x[0] != "알림"], [], recipe.grouped(got))

    def test_hidden_names(self):
        """이름을 적고 "기본값 사용" 을 켜 둔 유닛을 찾아낸다. 이름이 없는 유닛은 켜져 있어도 된다."""
        x = bytearray(4168)
        x[:228] = b"\1" * 228
        for unit in (0, 109, 227):
            struct.pack_into("<H", x, 228 * 14 + 2 * unit, 5)
        x[0] = 0
        self.assertEqual(recipe.named_units(x), ({0, 109, 227}, {109, 227}))

    def test_shape(self):
        self.assertTold("numbers.survive", lambda d: d["numbers"].pop("survive"))
        self.assertTold("numbers.surviv", lambda d: d["numbers"].update(surviv="7:30"))
        self.assertTold("rooms[2].rects[0]", lambda d: d["rooms"][2].update(rects=[[1, 2, 3]]))
        self.assertTold("runner.hp", lambda d: d["runner"].update(hp="800"))
        self.assertTold("text.messages.go", lambda d: d["text"]["messages"].pop("go"))
        self.assertIn("'survive'", recipe.grouped(self.told(lambda d: d["numbers"].update(surviv="7:30"))))

    def test_same_key_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "d.json")
            with open(LAB, encoding="utf-8") as f, open(path, "w", encoding="utf-8") as out:
                out.write(f.read().replace('"scatter": "0:40",', '"scatter": "0:40", "scatter": "0:50",'))
            with self.assertRaisesRegex(recipe.Refused, "scatter: 같은 칸을 두 번"):
                recipe.read(path)

    def test_no_design(self):
        with self.assertRaisesRegex(recipe.Refused, "새 맵을 설계하는 순서"):
            recipe.main(["x.scx"])

    def test_plan(self):
        zealot = {"unit": "Protoss Zealot"}
        self.assertTold("size", lambda d: d.update(size=[80, 64]))
        self.assertTold("forms[1].unit", lambda d: d["forms"][1].update(zealot))                 # 같은 유닛에 다른 능력치
        self.assertTold("runner.damage", lambda d: d["runner"].update(unit="Terran Medic"))       # 쓸 수는 있지만 총이 없다
        self.assertTold("runner.unit", lambda d: d["runner"].update(unit="Terran Wraith"))
        self.assertTold("forms[].unit", lambda d: d["forms"][2].update(unit="Zerg Ultralisk"))      # 한 칸 문을 못 지난다
        self.assertHint("forms[2].unit", lambda d: d["forms"][2].update(unit="Zerg Hydralisk"))    # 멀리서 쏜다고 알려만 준다
        self.assertTold("forms[2].unit", lambda d: d["forms"][2].update(unit="Zerg Mutalisk"))
        self.assertTold("numbers.survive", lambda d: d["numbers"].update(survive="1:20"))
        self.assertTold("computer.waves[].form", lambda d: d["computer"]["waves"].append({"at": 60, "form": 0, "people": 1}))
        self.assertTold("goal.exits", lambda d: d.update(goal={"kind": "escape", "last": "1:00", "enough": 1}))
        self.assertTold("goal.need", lambda d: d.update(goal={**copy.deepcopy(REPAIR), "need": 9}))
        self.assertTold("goal.text.open", lambda d: d.update(goal={**ESCAPE, "text": {k: v for k, v in ESCAPE["text"].items() if k != "open"}}))
        self.assertTold("rules.first", lambda d: d["rules"].update(first=0))
        self.assertTold("players", lambda d: d.update(players=9))
        self.assertTold("events[0].doors", lambda d: d.update(events=[{"at": "3:00", "do": "close", "say": "닫힙니다."}]))
        self.assertTold("events[0].say", lambda d: d.update(events=[{"at": "3:00", "do": "say", "say": "2분 남았습니다."}]))
        self.assertTold("events[0].form", lambda d: d.update(events=[{"at": "3:00", "do": "hunter", "form": 0, "say": "나왔습니다."}]))
        self.assertTold("doors", lambda d: d.update(events=[{"at": "3:00", "do": "close", "doors": [0, 1, 12], "say": "닫힙니다."}]))      # 창고가 끊긴다
        self.assertTold("doors[0].walk", lambda d: d["doors"][1].update(walk=1) or d["doors"][0].update(walk=9))
        self.assertHint("forms[0].hp", lambda d: d["forms"][0].update(hp=60000))
        self.assertHint("numbers.survive", lambda d: d["numbers"].update(survive="4:20"))
        self.assertHint("rooms[0]", lambda d: d.update(doors=[x for i, x in enumerate(d["doors"]) if i not in (1, 12)]))
        self.assertHint("events", lambda d: None)
        always = lambda d, **more: d["computer"].update({"when": "always", "waves": [{"at": 0, "form": 0}, {"at": 90, "form": 1}], **more})
        self.assertHint("rules.first", always)
        self.assertTold("rules.first", lambda d: d["rules"].update(first=6))
        self.assertTold("rules.per", lambda d: d["rules"].update(per=9))
        self.assertTold("computer.waves[].people", lambda d: always(d, when="alone"))                     # 혼자일 때만 나오는데 4명부터라 끝내 안 나온다
        self.assertTold("computer.waves[].people", lambda d: always(d, waves=[{"at": 0, "form": 0}, {"at": 60, "form": 1}, {"at": 90, "form": 2}]))
        self.assertTold("computer.scale", lambda d: always(d, scale=False) or d["computer"]["waves"][1].update(people=3))
        self.assertTold("computer.waves[].people", lambda d: always(d) or d["computer"]["waves"][0].update(people=2))
        self.assertTold("computer.waves[].people", lambda d: always(d) or d["computer"]["waves"][1].update(people=7))
        self.assertTold("computer.upto", lambda d: d["computer"].update(upto=2))                          # 없어진 칸
        self.assertTold("starts", lambda d: d.update(starts=d["starts"][:4], players=4))                  # 자리를 남기려면 까닭을 적는다
        self.assertHint("starts", lambda d: d.update(starts=d["starts"][:4], players=4, bend={"seats": "넷이 하고 싶다고 했다"}) or d["forms"][2].update(catches=3))
        self.assertTold("doors", lambda d: d.update(doors=[x for i, x in enumerate(d["doors"]) if i not in (0, 1, 12)]))   # 길이 끊긴다
        self.assertTold("doors[0].a", lambda d: d["doors"][0]["a"].update(at=[12, 40]))
        self.assertHint("props", lambda d: d.update(props=d["props"][:2]))
        self.assertHint("rooms", lambda d: [r.pop("cut", None) for r in d["rooms"]])
        self.assertHint("ground.patches", lambda d: (d["ground"].update(patches=[]), d.update(scenery=[])))
        self.assertTold("text.messages.go", lambda d: d["text"]["messages"].update(go="{빨강} "))
        self.assertTold("text.messages.go", lambda d: d["text"]["messages"].update(go="{없는자리}초"))
        self.assertTold("text.messages.got", lambda d: d["text"]["messages"].update(got="대원을(를) 잡았습니다"))

    def test_clock_and_text_disagree(self):
        """글의 시간이 화면 시계와 다르거나 시계가 어중간한 값에서 시작하면 거절한다."""
        say = lambda key, text: lambda d: d["text"]["messages"].update({key: text})
        for where, change in (("text.messages.go", say("go", "300초 동안 버티세요.")), ("text.messages.go", say("go", "5분 버티세요.")),
                              ("text.messages.start", say("start", "25초 뒤 시작합니다.")), ("text.messages.minute", say("minute", "2분 남았습니다.")),
                              ("text.messages.hide", say("hide", "5:00 까지 숨으세요.")), ("text.messages.go", say("go", "{버틸시간}가 남았습니다.")),
                              ("text.briefing[0]", lambda d: d["text"]["briefing"].__setitem__(0, "{준비시간} 뒤, 그리고 7분을 버티세요.")),
                              ("numbers.survive", lambda d: d["numbers"].update(survive="7:26")), ("numbers.scatter", lambda d: d["numbers"].update(scatter="0:37")),
                              ("numbers.survive", lambda d: d["numbers"].update(survive=450))):
            self.assertTold(where, change)
        for text in ("5분 30초 버티세요.", "5:30 버티세요.", "330초 버티세요."):    # 시계와 같은 시간이면 된다
            self.assertEqual(self.told(say("go", text)), [])

    def test_copied_examples(self):
        """예시를 뒤집거나 옮기거나 숫자만 조금 고친 설계는 거절한다."""
        for path in DESIGNS:
            data = recipe.read(path)
            w = data["size"][0]
            for room in data["rooms"]:
                room["rects"] = [[w - x - p, y, p, q] for x, y, p, q in room["rects"]]
            for door in data["doors"]:
                for e in "ab":
                    door[e].update(at=[w - 1 - door[e]["at"][0], door[e]["at"][1]], wall={"W": "E", "E": "W"}.get(door[e]["wall"], door[e]["wall"]))
            self.assertEqual({w for _k, w, _m in recipe.copy_problems(recipe.Design(data), "new.json")}, {"rooms", "text", "forms, blockers", ""})
            data["bend"] = {"copy": "사용자가 앞의 맵을 뒤집어 달라고 했다"}
            self.assertEqual({k for k, _w, _m in recipe.copy_problems(recipe.Design(data), "new.json")}, {"알림"})

    def grid(self, D):
        """방과 문만 있는 걷기 표. 지형을 만들지 않고 난이도만 잰다."""
        out = [[0] * (D.size[0] * 4) for _ in range(D.size[1] * 4)]
        for x, y, w, h in [*D.cells, *((*s[k], 1, 1) for s in D.sides for k in ("in", "out", "mouth"))]:
            for my in range(y * 4, (y + h) * 4):
                out[my][x * 4:(x + w) * 4] = [1] * (w * 4)
        return out

    def test_too_easy_and_too_hard(self):
        def judge(change):
            data = recipe.read(LAB)
            change(data)
            D = recipe.Design(data)
            return recipe.grouped(simulate.judge(D, self.grid(D), 40)[1])
        self.assertRegex(judge(lambda d: d.update(difficulty="아주 어려움")), "보다 쉽습니다")       # 같은 맵도 고른 난이도에 따라 갈린다
        self.assertRegex(judge(lambda d: (d["forms"][0].update(unit="Fenix (Zealot)"), d.update(props=d["props"][:1]))), "보다 어렵습니다")


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 없어 맵을 만들지 않는다")
def with_rush(change=None):
    """둘째 예시에 eud_rush 조각을 얹은 설계. 질럿과 속도 자리가 같은 페닉스 대신 저글링을 쓴다."""
    data = recipe.read(DECKS)
    data["forms"][2]["unit"] = "Zerg Zergling"
    data["options"] = recipe.read(RUSH)["options"]
    if change:
        change(data)
    return data


class Rush(unittest.TestCase):
    """선택 항목 eud_rush: 단계마다 감염자의 속도를 EUD 로 바꾼다."""

    def script(self, data):
        return recipe.Script(recipe.Design(data)).build()

    def test_off_has_no_memory_and_on_adds_one_trigger(self):
        for path in DESIGNS:
            self.assertNotIn("Memory", self.script(recipe.read(path)))
        off = with_rush(lambda d: (d.pop("options"), d["hunter"].update(clue=recipe.read(RUSH)["options"]["eud_rush"]["clue"])))
        off, on = self.script(off).split(recipe.SEP), self.script(with_rush()).split(recipe.SEP)
        self.assertEqual(len(on), len(off) + 1)
        changed = [b for a, b in zip(off, on[1:]) if a != b]
        self.assertIn("Memory", on[0])
        self.assertNotIn("Preserve", on[0])                                        # 한 번만 적는다
        for a, b in zip(off, on[1:]):                                              # 나머지는 진화 글과 임무 글만 다르다
            for x, y in zip(a.splitlines(), b.splitlines(), strict=True):
                self.assertTrue(x == y or "Display Text Message" in y or "Mission Objectives" in y, (x, y))
        self.assertEqual(len([b for b in changed if "Mission Objectives" in b]), 1)

    def test_speed_is_set_before_any_infected_appears(self):
        self.addCleanup(setattr, recipe, "read", recipe.read)
        plain_read, data = recipe.read, with_rush()
        recipe.read = lambda p: copy.deepcopy(data) if p == DECKS else plain_read(p)
        w = World(4, DECKS, options=RUSH)
        w.cycle()
        self.assertFalse([u for u in w.units if u.kind in w.forms])
        read = lambda key, n: int.from_bytes(bytes(w.memory[recipe.FLINGY_DAT[key][0] + recipe.FLINGY_DAT[key][1] * n + k]
                                                   for k in range(recipe.FLINGY_DAT[key][1])), "little")
        for k, unit in enumerate(w.forms[1:], 1):
            n, factor = recipe.FLINGY[unit]
            top = read("topSpeed", n)
            self.assertAlmostEqual(top * factor / 256, 4.0 * w.D.rush["speeds"][k - 1] / 100, delta=0.01)
            self.assertEqual((read("movementControl", n), read("acceleration", n), read("haltDistance", n)), (0, top, top // 2))
        self.assertEqual(len(w.memory), 2 * (4 + 4 + 2 + 1))                       # 옆 유닛의 값은 건드리지 않는다
        w.begin()
        self.assertEqual({u.kind for u in w.units if u.kind in w.forms}, {w.forms[0]})
        host = w.roles(2)[0]
        w.money[host, "gas"] = w.D.forms[1]["catches"]
        w.run(0.3)
        self.assertEqual((w.me(host).kind, w.heard(host, "evolve0")), (w.forms[1], 1))

    def test_born_fast_unit(self):
        """페닉스는 타고난 업그레이드로 1.5배가 되니 그만큼 덜 적는다."""
        def two(d):
            d["forms"] = [d["forms"][0], {**d["forms"][2], "unit": "Fenix (Zealot)"}]
            d["options"]["eud_rush"].update(speeds=[120])
        D = recipe.Design(with_rush(two))
        self.assertEqual(recipe.rush_memory(D)[0][1], round(4.0 * 1.2 / 1.5 * 256))

    def test_bad_values(self):
        def told(change):
            data = with_rush(change)
            return recipe.shape_problems(data) or recipe.plan_problems(recipe.Design(data))
        self.assertEqual(told(None), [])
        rush = lambda **k: lambda d: d["options"]["eud_rush"].update(**k)
        text = lambda **k: lambda d: d["options"]["eud_rush"]["text"].update(**k)
        for where, change in (("options.eud_rush.speeds", rush(speeds=[110])), ("options.eud_rush.speeds", rush(speeds=[104, 125])),
                              ("options.eud_rush.speeds", rush(speeds=[125, 110])), ("options.eud_rush.speeds", rush(speeds=[110, 160])),
                              ("options.eud_rush.speeds", lambda d: d["forms"][2].update(unit="Fenix (Zealot)")),      # 질럿과 자리가 같다
                              ("hunter.clue", rush(clue=31)), ("options.eud_rush.text.evolve", text(evolve=["하나"])),
                              ("options.eud_rush.text.description", text(description="빠른 맵입니다."))):
            got = told(change)
            self.assertIn(where, [w for _k, w, _m in got], recipe.grouped(got))
        self.assertTrue(told(rush(sped=[1])))

    def test_text_is_all_from_the_design(self):
        text = self.script(marked(with_rush()))
        for line in re.findall(r'Display Text Message\(Always Display, "(.*)"\)', text):
            self.assertTrue(MARK in line or not HANGUL.search(line), line)

    def test_simulation_uses_the_speed(self):
        D, off = recipe.Design(with_rush()), recipe.Design(recipe.read(DECKS))
        self.assertEqual([D.speed(k) for k in range(3)], [4.0, 4.4, 5.0])
        self.assertEqual([off.speed(k) for k in range(3)], [recipe.ZOMBIES[f["unit"]] for f in off.forms])


class Maps(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.out = os.path.join(self.dir.name, "m.scx")

    def make(self, data, *extra):
        path = os.path.join(self.dir.name, "d.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        args = recipe.parser().parse_args([self.out, "--design", path, *extra])
        keep, recipe.copy_problems = recipe.copy_problems, lambda D, p: []       # 예시를 고쳐 쓰는 검사라 베낌은 보지 않는다
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                recipe.make(args)
        finally:
            recipe.copy_problems = keep

    def cli(self, *args):
        return subprocess.run([os.environ["SPLASH_CLI"], *args], capture_output=True, text=True, check=True).stdout

    def test_other_text_units_and_extras(self):
        data = marked(recipe.read(LAB))
        self.make(data, "--unit", "blocker1=Terran Vulture", "--extra-objects", f"{EXTRAS}/late-blocker.json",
                  "--extra-triggers", f"{EXTRAS}/late-blocker.txt", "--extra-triggers", f"{EXTRAS}/last-minute-ping.txt")
        strings = [s for s in self.cli("string", "list", self.out).splitlines() if re.match(r"\s*\d+\s", s)]
        korean = [s for s in strings if HANGUL.search(s)]
        self.assertGreater(len(korean), 40)
        plain = [s for s in korean if MARK not in s]
        self.assertEqual(len(plain), 2, plain)                          # 더 얹은 트리거의 글 둘뿐이다
        shown = os.path.join(self.dir.name, "m.trg")                    # 화면 출력은 중간이 잘린다
        self.cli("trigger", "show", self.out, shown, "--install", os.environ["SC_INSTALL"])
        with open(shown, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("late blocker", text)
        self.assertIn("Terran Vulture", text)
        self.assertNotIn("Terran Goliath", text)
        # 트리거가 돌기 전 첫 순간에 곁의 유닛이 대원을 때리지 않는다. 주인은 중립이고 같은 세력은 동맹으로 시작한다.
        slots, forces = self.cli("player", "list", self.out), self.cli("force", "list", self.out)
        self.assertRegex(slots, r"P 7 .*중립 +세력 1")
        self.assertRegex(forces, r"세력 1 .*무작위 동맹")
        # 지은 이름이 게임에 나온다. "기본값 사용" 이 켜져 있으면 에디터에만 보인다
        for row in [data["runner"], *data["forms"], *data["scenery"]]:
            self.assertRegex(self.cli("unitdef", "get", self.out, row["unit"]), r"기본값 *: 아니오", row["unit"])
        self.assertRegex(self.cli("unitdef", "get", self.out, "Terran Supply Depot"), r"체력 *: 500 ")   # 원래 능력치 그대로
        self.assertIn("EUD 로 쓰이는 조건·동작이 없습니다", self.cli("eud", "list", self.out))

    def test_units_touching_a_wall_are_refused(self):
        """칸은 비었어도 몸이 벽에 닿는 자리를 저장하기 전과 저장한 뒤에 모두 찾아 옮길 곳과 함께 거절한다."""
        def told(name, fake):
            real = getattr(recipe.Builder, name)
            setattr(recipe.Builder, name, fake)
            try:
                with self.assertRaises(recipe.Refused) as e:
                    self.make(recipe.read(DECKS))
            finally:
                setattr(recipe.Builder, name, real)
            return str(e.exception)

        def shove(b, grid):
            """검사를 건너뛰고, 다 고친 드라군 하나를 벽에 닿는 빈칸으로 되돌린다."""
            p = next(p for p in b.D.d["props"] if p["unit"] == "Protoss Dragoon")
            used = {tuple(q["at"]) for q in b.D.d["props"]}
            x, y, w, h = b.D.cells[b.D.cell_at(p["at"])]
            p["at"] = next([i, j] for j in range(y, y + h) for i in range(x, x + w)
                           if (i, j) not in used and b.open(grid, (i, j)) and not b.fits(grid, p["unit"], (i, j)))
            return []
        judge, simulate.judge = simulate.judge, lambda *_a, **_k: ("", [])
        self.addCleanup(setattr, simulate, "judge", judge)
        early = told("settle", lambda *_a: 0)
        self.assertRegex(early, r"props\[\d+\]\.at: Protoss Dragoon .*벽에 닿아.*가까운 빈 자리는 \[\d+, \d+\]")
        late = told("ground_problems", shove)
        self.assertRegex(late, r"Protoss Dragoon .*벽에 닿아.*가까운 빈 자리는 \[\d+, \d+\]")

    def test_unit_table_matches_the_installation(self):
        """유닛 표의 무기 간격, 사거리, 몸 크기가 설치본과 같다. 속도는 설치본에 없어 못 견준다."""
        table = {row["name"]: row for row in json.loads(self.cli("unit-stats", os.environ["SC_INSTALL"], "--json")).values()}
        for unit, (_speed, swing, reach, small) in recipe.FACTS.items():
            row = table[unit]
            quick = 2 if unit == "Devouring One (Zergling)" else 1      # 타고난 업그레이드로 두 배 빨리 때린다
            want = row["ground_cooldown"] // max(1, row["ground_hits"]) // quick
            self.assertEqual((swing, reach, small), (want, row["ground_range"], row["body"][0] + row["body"][2] < 32), unit)
            self.assertFalse(row["flyer"] or row["permanent_cloak"], unit)
        self.assertFalse(set(recipe.FACTS) & set(recipe.VAR.values()))
        self.assertFalse(set(recipe.SPARE) & set(recipe.VAR.values()))

    @staticmethod
    def other_units(path, runner, forms, blockers):
        """예시에서 유닛만 바꾼 설계."""
        data = recipe.read(path)
        for spec, unit in zip((data["runner"], *data["forms"], *data["blockers"]), (runner, *forms, *blockers)):
            for p in data["props"]:
                p["unit"] = unit if p["unit"] == spec["unit"] else p["unit"]
            spec["unit"] = unit
            if spec in data["blockers"]:
                spec["hp"] = 900
        data["bend"] = {"copy": "유닛만 바꿔 본다"}
        return data

    MEDICS = (os.path.join(EX, "jungle-boat.json"), "Terran Medic", ["Protoss Dark Templar", "Protoss Archon", "Tassadar/Zeratul (Archon)"], ["Zerg Defiler"])
    GOLIATHS = (LAB, "Terran Goliath", ["Alan Schezar (Goliath)", "Protoss Dragoon", "Warbringer (Reaver)"], ["Terran SCV", "Zerg Drone"])

    def test_units_outside_the_first_list(self):
        """권하는 표에 없는 유닛으로도 맵이 나오고, 저장한 맵에 그 유닛과 피해가 들어 있다. 난이도는 여기서 재지 않는다."""
        judge, simulate.judge = simulate.judge, lambda *_a, **_k: ("", [])
        self.addCleanup(setattr, simulate, "judge", judge)
        for plan in (self.MEDICS, self.GOLIATHS):
            data = self.other_units(*plan)
            if plan is self.MEDICS:
                data["runner"]["damage"] = 0
            self.make(data)
            kinds = collections.Counter(u["type_name"] for u in recipe.Cli(self.out).units())
            self.assertEqual((kinds[data["runner"]["unit"]], sum(kinds[b["unit"]] for b in data["blockers"])), (len(data["starts"]), len(data["props"])))
            shown = os.path.join(self.dir.name, "u.trg")
            self.cli("trigger", "show", self.out, shown, "--install", os.environ["SC_INSTALL"])
            with open(shown, encoding="utf-8") as f:
                text = f.read()
            for form in data["forms"]:
                self.assertIn('"%s"' % form["unit"], "".join(re.findall(r"Create Unit\(.*", text)))
            D = recipe.Design(data)
            counted = set(re.findall(r'Deaths\("[^"]+", "([^"]+)"', text))
            self.assertFalse(counted & {row["unit"] for _w, _r, row in D.roles()})
            self.assertEqual("Protoss Scarab" in counted, plan is self.MEDICS)          # 리버의 탄이 죽는 수에 섞이면 안 된다

    def test_other_units_play_by_the_same_rules(self):
        """변수 칸과 겹치면 다른 칸으로 옮기고, 탄을 채우고, 늘 숨은 술래는 대원이 보게 한다. 놀이는 그대로다."""
        data = self.other_units(*self.MEDICS)
        data["runner"]["damage"] = 0
        self.assertEqual(set(recipe.Design(data).swap()), {"Zerg Defiler"})
        w = World(4, data).begin()
        self.assertTrue(all(w.vision.get((p, P8)) for p in w.roles(1)))
        data = self.other_units(*self.GOLIATHS)
        self.assertEqual(set(recipe.Design(data).swap()), {"Protoss Scarab"})
        w = World(3, data, seed=1)
        w.D.swap()
        for name in ("phase", "role", "draw"):                           # 안 겹치는 칸은 그대로라 begin 이 그대로 돈다
            self.assertNotIn(recipe.VAR[name], w.D.swap())
        w.begin()
        host, p = w.roles(2)[0], w.roles(1)[0]
        w.money[host, "gas"] = 9
        w.run(0.5)
        self.assertEqual(w.me(host).kind, "Warbringer (Reaver)")
        self.assertIn((host, "Warbringer (Reaver)"), w.filled)
        w.go((w.me(host).x, w.me(host).y), p)
        w.run(0.5)
        self.assertEqual((w.var(p, "role"), [u.kind for u in w.body(p)]), (2, ["Alan Schezar (Goliath)"]))

    def test_units_that_cannot_play_the_part(self):
        """게임이 막거나 놀이가 안 되는 유닛은 까닭과 함께 거절한다."""
        def told(path=LAB, **units):
            data = recipe.read(path)
            plan = {"runner": data["runner"]["unit"], "forms": [f["unit"] for f in data["forms"]], "blockers": [b["unit"] for b in data["blockers"]], **units}
            return recipe.grouped([x for x in recipe.unit_problems(recipe.Design(self.other_units(path, **plan))) if x[0] == "유닛"])
        keep = [f["unit"] for f in recipe.read(LAB)["forms"]]
        tank = recipe.read(LAB)["blockers"][1]["unit"]
        for units, why in (({"runner": "Terran Wraith"}, "벽을 넘습니다"), ({"runner": "Terran Barracks"}, "못 움직입니다"), ({"runner": "Goliath Turret"}, "튕기거나"),
                           ({"runner": "없는 유닛"}, "모르는 유닛"), ({"runner": "Zerg Ultralisk"}, "못 지납니다"), ({"runner": "Zerg Broodling"}, "저절로 죽"),
                           ({"forms": ["Zerg Mutalisk", *keep[1:]]}, "막을 수도"), ({"forms": ["Terran Medic", *keep[1:]]}, "못 뚫습니다"), ({"forms": ["Aldaris (Templar)", *keep[1:]]}, "만들 수 없습니다"),
                           ({"blockers": ["Zerg Zergling", tank]}, "샙니다"), ({"blockers": ["Zeratul (Dark Templar)", tank]}, "못 부숩니다"), ({"blockers": ["Ursadon (Ice World Critter)", tank]}, "돌아다녀"),
                           ({"blockers": ["Terran Bunker", tank]}, "끌고 갈 수 없습니다")):
            self.assertIn(why, told(**units), units)
        self.assertEqual(told(blockers=["Terran SCV", tank]), "")
        self.assertEqual(told(os.path.join(EX, "jungle-boat.json"), blockers=["Terran Marine"]), "")      # 파이어뱃 같은 큰 술래만 있으면 마린도 막는다

    def test_new_kinds_of_maps(self):
        """타일로 깐 건물과 걷는 길, 고치기와 빠져나가기, 사건이 든 맵이 저장까지 된다. 난이도는 여기서 재지 않는다."""
        judge, simulate.judge = simulate.judge, lambda *_a, **_k: ("", [])
        self.addCleanup(setattr, simulate, "judge", judge)
        for path in (HALLS, os.path.join(EX, "jungle-boat.json")):
            data = recipe.read(path)
            self.make(data)
            units = self.cli("unit", "list", self.out, "--limit", "999")
            for part in ("sites", "exits"):
                if part in data["goal"]:
                    self.assertEqual(units.count(data["goal"][part]["unit"]), len(data["goal"][part]["at"]))
            slots = self.cli("player", "list", self.out)
            self.assertEqual(len(re.findall(r"P [1-6] .*사람|P [1-6] .*열림", slots)), len(data["starts"]), slots)

    def test_vaccine_map(self):
        """켠 맵이 만들어지고 비콘·이름·트리거가 들어간다. 난이도는 Vaccine.test_judge 에서 재므로 여기서는 건너뛴다."""
        judge, simulate.judge = simulate.judge, lambda *_a, **_k: ("", [])
        self.addCleanup(setattr, simulate, "judge", judge)
        self.make(recipe.read(DECKS), "--options", VACCINE)
        v = recipe.read(VACCINE)["options"]["vaccine"]
        for row in (v, v["exit"]):
            got = self.cli("unitdef", "get", self.out, row["unit"])
            self.assertRegex(got, r"기본값 *: 아니오")
            self.assertIn(row["name"], got)
        # Men(8) 이면 빌리기에 끌려가고 닿은 것으로 친다. 설치본의 유닛 표에서 확인한다
        table = {row["name"]: row["staredit_group"] for row in json.loads(self.cli("unit-stats", os.environ["SC_INSTALL"], "--json")).values()}
        self.assertEqual([u for u in (*recipe.ITEMS, *recipe.EXITS) if table[u] & 8], [])
        self.assertTrue(table["Terran Marine"] & 8)
        kinds = collections.Counter(u["type_name"] for u in recipe.Cli(self.out).units())
        self.assertEqual((kinds[v["exit"]["unit"]], kinds[v["unit"]]), (1, 0))     # 물건은 트리거가 놓는다
        shown = os.path.join(self.dir.name, "m.trg")
        self.cli("trigger", "show", self.out, shown, "--install", os.environ["SC_INSTALL"])
        with open(shown, encoding="utf-8") as f:
            text = f.read()
        made = re.findall(r"Create Unit\(\"Player 7\", \"%s\", 1, \"(\w+) \d\"" % v["unit"], text)
        self.assertEqual(collections.Counter(made), {"vaccine": len(v["spots"]), "body": 2 * 6})      # 처음 놓는 자리와, 든 사람이 쓰러진 자리
        self.assertEqual(re.findall(r"Set Countdown Timer\(Set To, (\d+)\)", text), ["30"])          # 흩어지는 시간뿐이다

    def test_rush_map(self):
        """켠 맵에 EUD 가 적은 만큼만 들어가고, 그것을 만들 때와 맵 설명에서 알린다. 난이도는 여기서 재지 않는다."""
        judge, simulate.judge = simulate.judge, lambda *_a, **_k: ("", [])
        self.addCleanup(setattr, simulate, "judge", judge)
        self.make(recipe.read(DECKS), "--options", RUSH, "--unit", "form2=Zerg Zergling")
        got = self.cli("eud", "list", self.out)
        for key in recipe.FLINGY_DAT:
            self.assertEqual(got.count("flingy.dat · " + key), 2, got)
        self.cli("eud", "check", self.out)
        self.assertIn("EUD", self.cli("info", self.out))

    def test_added_trigger_with_wrong_clock_is_refused(self):
        with open(os.path.join(EXTRAS, "last-minute-ping.txt"), encoding="utf-8") as f:
            text = f.read().replace("{clock:1:00}", "{clock:1:30}")
        path = os.path.join(self.dir.name, "x.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        with self.assertRaisesRegex(recipe.Refused, "글에는 1분 인데 시계는 1분 30초"):
            self.make(recipe.read(LAB), "--extra-triggers", path)
        self.assertFalse(os.path.exists(self.out))

    def test_broken_ground_is_refused_and_kept_to_look_at(self):
        data = recipe.read(LAB)
        data["ground"].update(wall=3)                                   # 벽이 바닥과 같은 지형이라 방이 모두 이어진다
        data["sounds"]["door"] = ["sound\\Misc\\NoSuch.wav", 300]
        with self.assertRaises(recipe.Refused) as got:
            self.make(data, "--keep-refused")
        said = str(got.exception)
        self.assertRegex(said, "ground.wall: 벽이 뚫려")
        self.assertRegex(said, "sounds.door: 설치본에")
        self.assertFalse(os.path.exists(self.out))
        self.assertTrue(os.path.exists(os.path.join(self.dir.name, "m-거절됨.scx")))


if __name__ == "__main__":
    unittest.main()
