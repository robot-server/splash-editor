"""맵의 트리거를 그대로 돌리며 싸움을 흉내 낸다. 품질 검사(quality.py)가 쓴다.

트리거는 맵에 넣는 글을 읽어 돌린다. 유닛은 서로 밀지 않는 점이고, 사람은 정해진 규칙대로만 움직인다. 그래서
숫자는 설계끼리, 방식끼리 견주는 데만 쓴다. style 은 사람이 노는 방식이다.
  smart  오는 적에 맞는 우리를 고르고, 마법은 맞는 때와 자리를 기다려 쓴다
  spam   아무 우리나 고르고, 마법은 뽑는 대로 바로 쓴다
  none   아무 우리나 고르고, 마법을 쓰지 않는다
느리게 하는 마법(options.eud_slow)을 켰을 때만 쓰는 방식
  skip   smart 와 같지만 그 마법은 나오는 대로 써서 버리고, 효과도 없다고 친다
  only   아무 우리나 고르고, 뽑는 마법이 늘 그 마법이라고 치고 풀릴 때마다 다시 쓴다
"""
import math
import random
import re

import scmap
from design import COOLDOWN, CORE, KNOW
from triggers import ME, Triggers

DT = .25
FACTOR = {1: {1: .5, 2: .75, 3: 1}, 2: {1: 1, 2: .5, 3: .25}}     # 폭발형, 진동형이 크기마다 주는 피해
PRICE = {"small": 1, "mid": 2, "big": 7, "boss": 14}             # 사람이 적을 보는 무게


class Ground:
    """실제 맵의 걷기 격자에서 얻은 길. 한 칸은 1타일이다."""

    def __init__(self, grid, design):
        w, h = design.width, design.height
        self.open = {(x, y) for y in range(h) for x in range(w)
                     if sum(grid[y * 4 + b][x * 4 + a] for a in range(4) for b in range(4)) >= 14}
        cx, cy = (int(v) for v in design.places[design.aim][:2])          # 적이 가는 곳
        self.camp, self.far, todo = (cx, cy), {(cx, cy): 0}, [(cx, cy)]
        for x, y in todo:
            for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                near = (x + a, y + b)
                if near in self.open and near not in self.far and (x + a, y) in self.open and (x, y + b) in self.open:
                    self.far[near] = self.far[x, y] + math.hypot(a, b)
                    todo.append(near)
        self.next = {}
        self.front = tuple(design.places["camp"][:2]) if design.aim == "goal" else None
        self.posts = [self.post(gate) for gate in design.places["gates"]]

    def step(self, cell):
        """한 칸 더 진지에 가까운 칸."""
        if cell not in self.next:
            x, y = cell
            self.next[cell] = min(((x + a, y + b) for a in (-1, 0, 1) for b in (-1, 0, 1)), key=lambda c: self.far.get(c, 1e9))
        return self.next[cell]

    def snap(self, x, y):
        cell = (int(x), int(y))
        return cell if cell in self.far else min(self.far, key=lambda c: (c[0] - x) ** 2 + (c[1] - y) ** 2)

    def post(self, gate):
        """그 문에서 오는 적을 맞을 자리: 길 위에서 진지까지 7칸 남은 곳. 적이 지나가는 맵이면 길이 진지에 닿는 곳이다."""
        cell = self.snap(gate[0], gate[1])
        near = lambda c: self.far[c] <= 7 if not self.front else math.hypot(c[0] - self.front[0], c[1] - self.front[1]) <= 5 or self.far[c] <= 7
        while not near(cell):
            cell = self.step(cell)
        return cell[0] + .5, cell[1] + .5

class Unit:
    __slots__ = ("kind", "owner", "x", "y", "hp", "shield", "max_hp", "max_shield", "order", "off", "vx", "vy", "spec", "still", "energy", "gate", "safe")

    def __init__(self, kind, owner, x, y, spec, off):
        self.kind, self.owner, self.x, self.y, self.spec, self.off = kind, owner, x, y, spec, off
        self.hp, self.shield = self.max_hp, self.max_shield = spec["hp"], spec["shield"]
        self.order, self.vx, self.vy, self.still, self.energy, self.gate, self.safe = None, 0.0, 0.0, False, 50.0, 0, False


def parse(text):
    """트리거 글 → [(주인들, 조건들, 액션들, 되풀이)]"""
    out = []
    for block in text.split(scmap.TRIGGER_SEP):
        if "Wait(0)" in block:
            continue
        owners = [int(n) for n in re.findall(r"Player (\d)", block[:block.index("{")])]
        head, body = block.split("Actions:")
        rows = []
        for part in (head, body):
            calls = re.findall(r"^\t([A-Z][^(\n]*)\((.*)\);$", part, re.M)
            rows.append([(n, [int(a) if re.fullmatch(r"\d+", a) else a for a in
                              (a.strip().strip('"') for a in re.findall(r'"[^"]*"|[^,]+', args))]) for n, args in calls])
        keep = any(n == "Preserve Trigger" for n, _a in rows[1])
        out.append((owners, [c for c in rows[0] if c[0] != "Always"], [a for a in rows[1] if a[0] != "Preserve Trigger"], keep))
    return out


class Game:
    def __init__(self, design, ground, heads=1, style="smart", seed=0, leave=None, seats=None, ghosts=False):
        self.d, self.ground, self.style, self.leave = design, ground, style, leave or {}
        self.seats = set(seats or list(design.seats)[:heads])      # 앉은 자리. 차례로 차지 않아도 된다
        self.gone, self.ghosts, heads = set(), ghosts, len(self.seats)       # ghosts 면 나간 사람의 유닛을 지울 수 없다고 본다
        self.rng = random.Random(seed * 1000 + heads * 10)
        self.trig = Triggers(design, cycle=DT)
        rows = parse(self.trig.text())
        self.box = {k: [v / 32 for v in b] for k, b in design.locations().items()}
        self.box["Anywhere"] = [0, 0, design.width, design.height]
        self.deaths, self.switch, self.ore, self.score = {}, {}, dict.fromkeys(range(1, 9), 0), dict.fromkeys(range(1, 9), 0)
        self.countdown, self.time, self.result, self.said = 0, 0.0, {}, []
        self.props = []                                  # 적의 것이지만 싸우지 않는 것: 마법 표시와 비콘
        self.kinds = {r["unit"]: r["class"] for r in design.foes.values()}
        self.spec, self.units, self.gate = {}, {p: [] for p in range(1, 9)}, 0
        self.core = self.trig.core
        self.rows = {p: self.group(p, rows) for p in [*self.seats, *([CORE] if self.core else []), 8]}
        names = {int(i): s["name"] for i, s in design.stats.items()}
        for unit, x, y, owner, _safe in design.units():
            if unit not in (101, 214) and owner < 9 and self.present(owner):
                self.spawn(names[unit], owner, x / 32, y / 32)
        self.stuck, self.skilled = None, set(KNOW["casters"]) | {u for u in design.fighters() if design.caster(u)}
        self.queue, self.held = dict.fromkeys(self.seats), dict.fromkeys(self.seats, 0.0)
        self.goal = dict.fromkeys(self.seats)            # 포탈이나 우리로 걸어가 닿는 때
        self.cast, self.effect, self.pens, self.log, self.idle, self.longest = {}, {}, {}, [], 0.0, 0.0
        self.post, self.seen = ground.posts[0], (-1, {})
        self.called = {s["summon"]["unit"]: s["id"] for s in design.spells if "summon" in s}
        self.guns, self.pace = design.slow_guns(), {}      # pace 는 느려진 유닛 → 원래 빠르기에 견준 비율
        self.memory = {gun: now for gun, (now, _late) in self.guns.items()}
        self.users = {gun: [n for i, n in names.items() if design.ground_gun(n) == gun] for gun in self.guns}
        self.timers = {self.trig.slots["t_" + s["id"]]: s["id"] for s in design.spells if "t_" + s["id"] in self.trig.slots}
        self.prize = {r["unit"] for r in design.foes.values() if r.get("reward")}
        self.spells = {s["id"]: s for s in design.spells}

    def group(self, me, rows):
        """잇달아 있는 트리거 가운데 같은 변수 조건을 함께 가진 것을 묶는다. 그 조건이 거짓이면 묶음째 건너뛰므로 결과는 같고 빠르다."""
        out = []
        for owners, when, do, keep in rows:
            if me not in owners:
                continue
            row = [[self.test(me, *c) for c in when], do, keep, False]
            marks = {(name, *a) for name, a in when if name in ("Deaths", "Switch")}
            if out and out[-1][0] & marks:
                out[-1][0] &= marks
                out[-1][1].append(row)
            else:
                out.append([marks, [row]])
        return [([self.test(me, c[0], list(c[1:])) for c in marks], members) for marks, members in out]

    # --- 유닛 ---

    def spawn(self, kind, owner, x, y, spread=0.0):
        if kind not in self.spec:
            self.spec[kind] = self.d.details(kind)
        r = self.rng.uniform
        (self.props if owner == 8 and kind not in self.kinds else self.units[owner]).append(Unit(kind, owner, x + r(-spread, spread), y + r(-spread, spread), self.spec[kind], (r(-1.6, 1.6), r(-1.6, 1.6))))

    def find(self, owner, kind, place, limit=None):
        x0, y0, x1, y1 = self.box[place]
        out = []
        for u in self.units[owner] + (self.props if owner == 8 else []):
            if (kind == u.kind or kind == "Any unit" or kind == "Men" and u.spec["men"]) and x0 <= u.x <= x1 and y0 <= u.y <= y1:
                out.append(u)
                if limit and len(out) == limit:
                    break
        return out

    def count(self, owner, kind):
        if kind == "Men":
            return sum(1 for u in self.units[owner] + (self.props if owner == 8 else []) if u.spec["men"])
        return sum(1 for u in self.units[owner] if u.kind == kind)

    def remove(self, units, dead=False):
        for u in units:
            if u.owner == 8 and u in self.props:
                self.props.remove(u)
            elif u in self.units[u.owner]:
                self.units[u.owner].remove(u)
                u.hp = 0
                if dead and u.owner == 8 and u.kind in self.prize:
                    self.deaths[8, u.kind] = self.deaths.get((8, u.kind), 0) + 1

    # --- 트리거 ---

    @staticmethod
    def who(word, me):
        return me if word == ME else int(word[-1])

    def test(self, me, name, a):
        """조건 하나를 미리 함수로 바꿔 둔다."""
        op = {"At least": lambda v, n: v >= n, "At most": lambda v, n: v <= n, "Exactly": lambda v, n: v == n}
        if name == "Deaths":
            key, f, n, table = (self.who(a[0], me), a[1]), op[a[2]], a[3], self.deaths
            return lambda: f(table.get(key, 0), n)
        if name == "Switch":
            table, on, key = self.switch, a[1] == "set", a[0]
            return lambda: table.get(key, False) == on
        if name == "Command":
            p, f = self.who(a[0], me), op[a[2]]
            return lambda: f(self.count(p, a[1]), a[3])
        if name == "Bring":
            p, f = self.who(a[0], me), op[a[3]]
            return lambda: f(len(self.find(p, a[1], a[2])), a[4])
        if name == "Accumulate":
            f = op[a[1]]
            return lambda: f(self.ore[self.who(a[0], me)], a[2])
        if name == "Score":
            return lambda: self.score[me] >= 1
        if name == "Countdown Timer":
            return lambda: op[a[0]](math.ceil(self.countdown), a[1])
        if name == "Elapsed Time":
            return lambda: op[a[0]](self.time / scmap.GAME_TIME_UNIT, a[1])
        raise ValueError(f"모의가 모르는 조건입니다: {name}")

    @staticmethod
    def change(table, key, how, number):
        old = table.get(key, 0)
        table[key] = max(0, {"Set To": number, "Add": old + number, "Subtract": old - number}[how])

    def middle(self, place):
        x0, y0, x1, y1 = self.box[place]
        return (x0 + x1) / 2, (y0 + y1) / 2

    def spell_of(self, place):
        return self.d.spell_of(place)

    def price(self, units):
        cls = self.classes()
        return sum(PRICE.get(cls.get(u.kind), 0) for u in units)

    def note(self, place, n):
        """마법이 실제로 해낸 일의 크기를 쌓는다."""
        if self.spell_of(place) and n:
            self.effect[self.spell_of(place)] = self.effect.get(self.spell_of(place), 0) + n

    def present(self, player):
        """맵에 있는 컴퓨터이거나 지금 앉아 있는 사람. 빈자리와 나간 사람 자리에 하는 일은 게임이 무시한다."""
        return player == 8 or player in self.seats or self.core is not None and player == CORE

    def act(self, me, name, a):
        if name in ("Set Deaths", "Set Resources", "Create Unit") and not self.present(self.who(a[0], me)):
            return
        if name == "Give Units to Player" and not self.present(self.who(a[1], me)):
            return
        if self.ghosts and name in ("Kill Unit", "Remove Unit", "Kill Unit At Location", "Remove Unit At Location") and not self.present(self.who(a[0], me)):
            return
        if name == "Set Deaths":
            self.change(self.deaths, (self.who(a[0], me), a[1]), a[2], a[3])
            if self.d.buy and me < 8 and a[2] == "Set To" and a[3] > 1 and a[1] in self.timers:
                self.cast[self.timers[a[1]]] = self.cast.get(self.timers[a[1]], 0) + 1
        elif name == "Set Switch":
            self.switch[a[0]] = self.rng.random() < .5
        elif name == "Set Resources":
            self.change(self.ore, self.who(a[0], me), a[1], a[2])
        elif name == "Set Score":
            self.score[me] -= 1          # 게임은 1초에 12바퀴, 모의는 4바퀴라 잃지 않게 하나씩 뺀다
        elif name == "Set Countdown Timer":
            self.countdown = a[1]
        elif name == "Create Unit":
            x, y = self.middle(a[3])
            for _ in range(a[2]):
                self.spawn(a[1], self.who(a[0], me), x, y, 1.6 if a[2] > 1 else .3)
                if a[3] == "spawn" and self.units[8]:
                    self.units[8][-1].gate = self.gate
        elif name in ("Kill Unit At Location", "Remove Unit At Location"):
            hit = self.find(self.who(a[0], me), a[1], a[3], None if a[2] == "All" else a[2])
            self.note(a[3], self.price(hit) if a[0] == "Player 8" else 0)
            self.remove(hit, dead=name.startswith("Kill"))
        elif name in ("Kill Unit", "Remove Unit"):
            self.remove(self.find(self.who(a[0], me), a[1], "Anywhere"))
        elif name == "Move Location":
            hit = self.find(self.who(a[0], me), a[1], a[2], 1)
            x, y = (hit[0].x, hit[0].y) if hit else self.middle(a[2])
            if self.spell_of(a[3]) and not self.d.buy:
                self.cast[a[3][:-1]] = self.cast.get(a[3][:-1], 0) + 1
            x0, y0, x1, y1 = self.box[a[3]]
            w, h = (x1 - x0) / 2, (y1 - y0) / 2
            self.box[a[3]] = [x - w, y - h, x + w, y + h]
            if a[3] == "spawn":
                self.gate = int(a[2][4:]) - 1
        elif name == "Move Unit":
            x, y = self.middle(a[4])
            hit = self.find(self.who(a[0], me), a[1], a[3])
            self.note(a[3], len(hit))
            for u in hit:
                u.x, u.y, u.order = x + (u.off[0] if a[1] == "Men" else 0), y + (u.off[1] if a[1] == "Men" else 0), None
        elif name == "Order":
            hit = self.find(self.who(a[0], me), a[1], a[2])
            if a[4] == "move":
                self.note(a[3], len(hit) * DT)
            for u in hit:
                u.order = ("go",) if a[4] == "attack" else ("pull", *self.middle(a[3]))
        elif name == "Give Units to Player":
            hit = self.find(self.who(a[0], me), a[2], a[4], a[3])
            self.note(a[4], self.price(hit))
            for u in hit:
                self.units[u.owner].remove(u)
                u.owner, u.order = self.who(a[1], me), None
                self.units[u.owner].append(u)
        elif name.startswith("Modify Unit"):
            for u in self.find(self.who(a[0], me), a[1], a[4]):
                if "Hit" in name:
                    self.note(a[4], (u.max_hp - u.hp if u.owner < 8 else max(0, u.hp - u.max_hp * a[2] / 100)) / 40)
                    u.hp = u.max_hp * a[2] / 100
                else:
                    u.shield = u.max_shield * a[2] / 100
        elif name == "Set Memory Masked":            # 마스크가 가리키는 무기 한 칸만 바뀐다
            shift = next(s for s in (0, 8, 16, 24) if int(a[3], 16) == 0xFF << s)
            gun, frames = (a[0] - COOLDOWN) * 4 + shift // 8, a[2] >> shift
            if self.memory[gun] != frames and self.style != "skip":
                self.memory[gun], share = frames, self.guns[gun][0] / frames
                for kind in self.users[gun]:
                    self.pace[kind] = share
                    if share == 1:
                        del self.pace[kind]
        elif name == "Set Invincibility":
            for u in self.find(self.who(a[0], me), a[1], a[2]):
                u.safe = a[3] == "enabled"
        elif name in ("Victory", "Defeat"):
            self.result[me] = name
        elif name == "Display Text Message":
            self.said.append((round(self.time), me, a[1]))
        elif name not in ("Set Alliance Status", "Run AI Script", "Center View", "Set Mission Objectives", "Minimap Ping", "Play WAV", "Modify Unit Hanger Count", "Leader Board Kills",
                          "Leaderboard Computer Players"):
            raise ValueError(f"모의가 모르는 액션입니다: {name}")

    def run_triggers(self):
        for me in [p for p in sorted(self.rows) if self.present(p)]:
            for guards, members in self.rows[me]:
                if me in self.result:
                    break
                if not all(test() for test in guards):
                    continue
                for row in members:
                    if row[3] or me in self.result:
                        continue
                    for test in row[0]:
                        if not test():
                            break
                    else:
                        for a in row[1]:
                            self.act(me, *a)
                        row[3] = not row[2]

    # --- 싸움 ---

    def hit(self, a, t):
        s, d = a.spec, t.spec
        shot, kind = (s["up_shot"], s["up_type"]) if d["fly"] else (s["shot"], s["type"])
        harm = max(.5, shot - d["armor"]) * FACTOR.get(kind, {}).get(d["size"], 1) * s["rate"] * DT
        if t.safe:                       # 무적인 동안 안 맞은 양이 효과다
            for one in self.d.spells:
                if one.get("guard"):
                    self.effect[one["id"]] = self.effect.get(one["id"], 0) + harm / 40
            return
        if a.kind in self.pace:          # 같은 무기를 쓰면 주인이 누구든 느려진다. 덜 맞은 양이 효과다
            if a.owner == 8:
                slow = self.d.slow["id"]
                self.effect[slow] = self.effect.get(slow, 0) + harm * (1 - self.pace[a.kind]) / 40
            harm *= self.pace[a.kind]
        t.shield -= harm
        for u in (a, t):                 # 소환한 유닛은 때린 양과 대신 맞은 양이 효과다
            if u.kind in self.called and u.owner < 8:
                self.effect[self.called[u.kind]] = self.effect.get(self.called[u.kind], 0) + harm / 40
        if t.shield < 0:
            t.hp, t.shield = t.hp + t.shield, 0
        if t.hp <= 0:
            self.remove([t], dead=True)
            if a.owner < 8:
                self.score[a.owner] += 1

    @staticmethod
    def cells(units, reach):
        """가까운 것만 견주려고 reach 크기의 칸에 나눠 담는다."""
        out = {}
        for u in units:
            out.setdefault((int(u.x // reach), int(u.y // reach)), []).append(u)
        return out

    @staticmethod
    def nearest(u, cells, reach):
        """reach 안에서 가장 가까운 것과 거리. cells 는 같은 reach 로 나눈 것이어야 한다."""
        best, far, x, y = None, reach * reach, u.x, u.y
        cx, cy = int(x // reach), int(y // reach)
        for key in ((cx, cy), (cx, cy + 1), (cx, cy - 1), (cx + 1, cy), (cx - 1, cy), (cx + 1, cy + 1), (cx + 1, cy - 1),
                    (cx - 1, cy + 1), (cx - 1, cy - 1)):
            for t in cells.get(key, ()):
                d = (t.x - x) ** 2 + (t.y - y) ** 2
                if d < far and t.hp > 0:
                    best, far = t, d
        return best, math.sqrt(far)

    @staticmethod
    def step_to(u, x, y):
        d = math.hypot(x - u.x, y - u.y)
        k = min(1, u.spec["speed"] * DT / d) if d else 0
        u.x, u.y = u.x + (x - u.x) * k, u.y + (y - u.y) * k

    def walk(self, u):
        """길을 따라 적이 가는 곳으로 간다. 나는 것은 곧장 간다."""
        if u.spec["fly"]:
            return self.step_to(u, *self.middle(self.d.aim))
        left = u.spec["speed"] * DT
        while left > .01:
            x, y = self.ground.step(self.ground.snap(u.x - u.off[0] * .5, u.y - u.off[1] * .5))
            x, y = x + .5 + u.off[0] * .5, y + .5 + u.off[1] * .5
            d = math.hypot(x - u.x, y - u.y)
            if d < .01:                  # 진지 한가운데
                return
            step = min(left, d)
            u.x, u.y, left = u.x + (x - u.x) / d * step, u.y + (y - u.y) / d * step, left - step

    def battle(self):
        mage = self.d.mage["unit"]
        fx0, fy0, fx1, fy1 = self.box["field"]
        ours = [u for p in self.seats | self.gone for u in self.units[p] if u.spec["speed"] and fx0 <= u.x <= fx1 and fy0 <= u.y <= fy1]
        foes = list(self.units[8])
        if not foes:
            return
        was = {u: (u.x, u.y) for u in foes}
        left = self.value(8, "left")
        stuck = next((u for u in foes if u.still), None) if not left and all(u.still for u in foes) else None
        if self.core:                    # 지킬 건물도 적이 때린다
            ours = ours + self.units[CORE]
        near_us, near_foes = self.cells(ours, 6), self.cells(foes, 9)
        low = self.cells([u for u in ours if not u.spec["fly"]], 6) if any(u.spec["fly"] for u in ours) else near_us
        near_ground = self.cells([u for u in foes if not u.spec["fly"]], 9) if any(u.spec["fly"] for u in foes) else near_foes
        lead = min(foes, key=lambda u: self.ground.far.get(self.ground.snap(u.x, u.y), 0)) if len(self.ground.posts) > 1 else foes[0]
        self.post = self.ground.posts[lead.gate]           # 가장 가까이 온 무리를 맞으러 간다
        for u in foes:
            u.still = True
            if u.order and u.order[0] == "pull":
                self.step_to(u, u.order[1], u.order[2])
                continue
            t, d = self.nearest(u, near_us if u.spec["up_reach"] else low, 6)
            if t and d <= (u.spec["up_reach"] if t.spec["fly"] else u.spec["reach"]):
                self.hit(u, t)
            elif t:
                u.still = d < u.spec["reach"] + 1
                self.step_to(u, t.x, t.y)
            else:
                u.still = False
                self.walk(u)
        for u in ours:
            if u.hp <= 0 or u.kind == mage or not u.spec["speed"]:
                continue
            if u.kind == "Terran Medic":
                t, d = self.nearest(u, self.cells([t for t in ours if t.hp < t.max_hp and t.hp > 0 and t is not u], 6), 6)
                u.energy = min(200, u.energy + .75 * DT)                     # 에너지 1로 체력 2를 채운다. 다 쓰면 멈춘다
                if t and d < 2 and u.energy >= 4.5 * DT:
                    t.hp, u.energy = min(t.max_hp, t.hp + 9 * DT), u.energy - 4.5 * DT
                elif t:
                    self.step_to(u, t.x, t.y)
                continue
            t, d = self.nearest(u, near_foes if u.spec["up_reach"] else near_ground, 9)
            if t and d <= (u.spec["up_reach"] if t.spec["fly"] else u.spec["reach"]):
                self.hit(u, t)
            elif t and math.hypot(t.x - self.post[0], t.y - self.post[1]) < 12:
                self.step_to(u, t.x, t.y)
            elif stuck:                  # 오다가 멈춰 싸우는 적이 있으면 가서 잡는다
                self.step_to(u, stuck.x, stuck.y)
            else:
                self.step_to(u, self.post[0] + u.off[0] * 2, self.post[1] + u.off[1] * 2)
        for u, (x, y) in was.items():
            u.vx, u.vy = (u.x - x) / DT, (u.y - y) / DT

    # --- 사람 ---

    def value(self, me, name):
        return self.deaths.get((me, self.trig.slots.get(name)), 0)

    def classes(self):
        return self.kinds

    def fit(self, squad, row):
        """이번에 오는 적을 상대로 한 부대의 힘. 상성과 부대 힘을 함께 본다."""
        foes = [(self.d.foes[f]["unit"], n) for f, n in self.d.roster(row).items()]
        total = 0
        for unit, count in squad["units"].items():
            s = self.d.details(unit)
            for foe, n in foes:
                t = self.d.details(foe)
                shot, kind = (s["up_shot"], s["up_type"]) if t["fly"] else (s["shot"], s["type"])
                deal = max(.5, shot - t["armor"]) * FACTOR.get(kind, {}).get(t["size"], 1) * s["rate"] if shot else 0
                total += count * deal * n * t["hp"] ** .5 * (1 + s["reach"] / 12)
        return total * sum(self.d.details(u)["hp"] * n for u, n in squad["units"].items()) ** .5

    def choose_pen(self, me, room):
        pens = [(k, pen) for r, k, pen in self.d.pens if r == room]
        if self.style not in ("smart", "skip"):
            return self.rng.choice(pens)[0]
        row = self.d.rounds[self.value(8, "round") - 1]
        return max(pens, key=lambda p: sum(self.fit(self.d.squads[s], row) for s in p[1]["squads"]) / len(p[1]["squads"]))[0]

    def worth(self, me, spell, spot):
        """마법사가 spot 에서 지금 쓰면 얼마나 이득인지. 1 이면 제값이다."""
        w, h = spell["size"]
        lead = spell.get("delay", 0) + .8 + min(spell.get("last", 0), 1)
        cls = self.classes()

        stop = self.stops()

        def there(u, wide=0):            # lead 초 뒤에 범위 안에 있을까
            t = min(lead, stop[u])
            return abs(u.x + u.vx * t - spot[0]) < w / 2 + wide and abs(u.y + u.vy * t - spot[1]) < h / 2 + wide

        def cover(prices, units, wide=0):
            return sum(prices.get(cls.get(u.kind), 0) for u in units if there(u, wide))
        foes, best = self.units[8], 0
        if spell.get("mend"):
            hurt = sum((u.max_hp - u.hp + u.max_shield - u.shield) for p in self.seats for u in self.units[p]
                       if abs(u.x - spot[0]) < w / 2 and abs(u.y - spot[1]) < h / 2)
            best = hurt / 260
        for key in ("kill", "tick_kill", "charm"):
            if spell.get(key):
                most = sum(PRICE[c] * n for c, n in spell[key].items()) * (spell.get("last", 1) if key == "tick_kill" else 1)
                got = {c: 0 for c in PRICE}
                for u in foes:
                    if u.kind in cls and there(u):
                        got[cls[u.kind]] += 1
                gain = sum(PRICE[c] * min(got[c], n * (spell.get("last", 1) if key == "tick_kill" else 1)) for c, n in spell[key].items())
                best = max(best, gain / min(most, 9))
        if spell.get("slow") and self.style != "skip" and not self.pace:      # 이미 느리면 겹쳐 써도 늘지 않는다
            save = sum(u.spec["shot"] * u.spec["rate"] * max(0, spell["last"] - stop[u]) for u in foes) * (1 - 1 / spell["slow"])
            best = max(best, save / 260)
        if spell.get("hold") or spell.get("send"):
            best = max(best, cover(PRICE, foes) / 11)
        if spell.get("weaken"):
            gone = sum(max(0, u.hp - u.max_hp * spell["weaken"][cls[u.kind]] / 100) for u in foes if spell["weaken"].get(cls.get(u.kind)) and there(u))
            best = max(best, gone / 260)
        if spell.get("guard"):
            close = sum(u.spec["shot"] * u.spec["rate"] * max(0, spell["last"] - stop[u]) for u in foes if there(u, 4))
            best = max(best, close / 260)
        if spell.get("mint") and foes:
            best = max(best, 1)
        if spell.get("summon"):
            best = max(best, cover(PRICE, foes, 4) / 12)
        return best

    def stops(self):
        """적마다 우리 앞줄에 닿아 멈출 때까지 남은 시간."""
        if self.seen[0] != self.time:
            mage = self.d.mage["unit"]
            ours = [u for p in self.seats for u in self.units[p] if u.spec["speed"] and u.kind != mage] or [Unit(mage, 1, *self.post, self.d.details(mage), (0, 0))]
            self.seen = (self.time, {f: max(0, min(math.hypot(u.x - f.x, u.y - f.y) for u in ours) - f.spec["reach"]) / f.spec["speed"]
                                     for f in self.units[8]})
        return self.seen[1]

    def spots(self, me, mage):
        """마법사가 갈 만한 자리. 앞줄 바로 뒤까지만 나간다."""
        back = (self.post[0] * .6 + (self.ground.camp[0] + .5) * .4, self.post[1] * .6 + (self.ground.camp[1] + .5) * .4)
        foes = [u for u in self.units[8] if math.hypot(u.x - self.post[0], u.y - self.post[1]) < 16]
        if not foes:
            return back, [back]
        cx, cy = sum(u.x for u in foes) / len(foes), sum(u.y for u in foes) / len(foes)
        d = math.hypot(cx - back[0], cy - back[1]) or 1
        out = [(back[0] + (cx - back[0]) * k / d, back[1] + (cy - back[1]) * k / d) for k in (0, 2, 4, 6, 8) if k <= d]
        return back, [s for s in out if sum(1 for u in foes if math.hypot(u.x - s[0], u.y - s[1]) < 2.2) < 3] or [back]

    def think(self, me):
        mage = next((u for u in self.units[me] if u.kind == self.d.mage["unit"]), None)
        if self.queue[me]:
            name, when = self.queue[me]
            if self.time >= when:
                at = self.d.places["towers"][me - 1]
                self.spawn(self.d.buttons[name][0], me, at[0] + 2, at[1] + 5.5)
                self.queue[me] = None
            return
        if self.value(me, "drawing"):
            return self.walk_rooms(me, mage)
        self.goal[me] = None
        if self.d.buy:
            return self.shop_magic(me)
        if self.style == "only":
            slow = self.d.spells.index(self.d.slow) + 1
            for hand in ("now", "next"):
                if self.value(me, hand):
                    self.deaths[me, self.trig.slots[hand]] = slow
        now, later, foes = self.value(me, "now"), self.value(me, "next"), self.units[8]
        self.held[me] = self.held[me] + DT if now and later and foes else 0
        if self.value(me, "wait") or any(self.value(me, b) for b in ("cast", *self.d.buttons)) or self.style == "none" or not mage:
            return
        if self.style == "skip" and now and self.d.spells[now - 1] is self.d.slow:
            return self.use(me, now)
        price = self.d.rules.get("price", 0)
        if not self.trig.stack:
            return self.fire(me, mage, foes)
        if not (now and later) and self.ore[me] >= price:
            self.ore[me] -= price
            return self.press(me, "buy")
        back, spots = self.spots(me, mage)
        if self.style in ("spam", "only"):
            self.step_to(mage, *back)
            if now and foes and self.time > 1 and not (self.style == "only" and self.pace):
                self.use(me, now)
            return
        if not foes or not now:
            return self.step_to(mage, *back)
        few = .65 if len(self.seats) == 1 else 1             # 혼자면 적도 적다
        low = sum(u.hp for p in self.seats for u in self.units[p]) < .45 * sum(u.max_hp for p in self.seats for u in self.units[p])
        bar = (max(.35, .9 - self.held[me] / 20) if later else .9) * few * (.5 if low else 1)
        good, at = max(((self.worth(me, self.d.spells[now - 1], s), s) for s in spots), key=lambda g: g[0])
        if later:
            other = max(self.worth(me, self.d.spells[later - 1], s) for s in spots)
            if other >= bar and other > good * 1.3:
                return self.press(me, "swap")
        if good >= bar * .7:
            self.step_to(mage, *at)
            if good >= bar and self.worth(me, self.d.spells[now - 1], (mage.x, mage.y)) >= bar * .8:
                self.use(me, now)
        else:
            self.step_to(mage, *back)

    def shop_magic(self, me):
        """버튼마다 정해진 마법을 산다. 생각하는 사람은 떨어질 때 그 자리에 적이 얼마나 있을지 보고, 아끼다가 급하면 쓴다."""
        foes, d = self.units[8], self.d
        if self.style == "none" or not foes or self.value(me, "wait") or any(self.value(me, b) for b in d.buttons):
            return
        can = [(f"pick{i}", s) for i, s in enumerate(d.spells, 1) if self.ore[me] >= s["price"] and not self.value(me, "t_" + s["id"]) and (self.style != "skip" or s is not d.slow)]
        if self.style == "only":
            can = [c for c in can if c[1] is d.slow and not self.pace]
        if not can:
            return
        if self.style in ("spam", "only"):
            name, spell = self.rng.choice(can)
        else:
            mine = [u for p in self.seats for u in self.units[p] if u.spec["men"]]
            low = sum(u.hp for u in mine) < .5 * sum(u.max_hp for u in mine) or sum(PRICE.get(self.kinds.get(u.kind), 1) for u in foes) > 2.5 * len(mine)
            good, name, spell = max(((self.hits(s) / s["price"], n, s) for n, s in can), key=lambda g: g[0])
            whole = sum(PRICE.get(self.kinds.get(u.kind), 1) for u in foes)
            if self.hits(spell) < (.25 if low else .6) * min(whole, 24) or not low and self.ore[me] < max(s["price"] for s in d.spells) * .8:
                return
        self.ore[me] -= spell["price"]
        self.press(me, name)

    def hits(self, spell):
        """지금 사면 몇 마리(무게로)나 걸릴지. 적은 우리 앞줄에 닿으면 멈춘다고 본다."""
        foes, stop, total = self.units[8], self.stops(), 0
        weight = lambda u: PRICE.get(self.kinds.get(u.kind), 1)
        if "slow" in spell:
            return sum(u.spec["shot"] * u.spec["rate"] * max(0, spell["last"] - stop[u]) for u in foes) * (1 - 1 / spell["slow"]) / 30
        if spell.get("at") == "foes":
            u, (w, h) = foes[0], spell["size"]
            return sum(weight(f) for f in foes if abs(f.x - u.x) < w / 2 and abs(f.y - u.y) < h / 2) * (1.5 if spell.get("last", 0) > 1 else 1)
        caught = set()
        for k, (x, y, w, h) in enumerate(spell["at"]):
            first = spell.get("delay", 0) + .8 + k * spell.get("sweep", 0)
            for t in [first + i for i in range(int(spell.get("last", 0)) + 1)]:
                caught |= {u for u in foes if abs(u.x + u.vx * min(t, stop[u]) - x) < w / 2 and abs(u.y + u.vy * min(t, stop[u]) - y) < h / 2}
        return sum(weight(u) for u in caught)

    def fire(self, me, mage, foes):
        """누르는 대로 나가는 마법. 생각하는 사람은 값이 될 때를 기다리고, 막 쓰는 사람은 돈이 되면 바로 누른다."""
        d, r = self.d, self.d.rules
        back, spots = self.spots(me, mage)
        kinds = [(f"pick{i}", s["price"], [s]) for i, s in enumerate(d.spells, 1)] if d.choose else [("buy", r["price"], d.spells)]
        can = [k for k in kinds if self.ore[me] >= k[1]]
        self.step_to(mage, *back)
        if not foes or not can:
            return
        if self.style == "spam":
            name, price, some = self.rng.choice(can)
        else:
            value = lambda some, at: sum(self.worth(me, s, at) * s.get("weight", 1) for s in some) / sum(s.get("weight", 1) for s in some)
            good, at, (name, price, some) = max(((value(k[2], s), s, k) for k in can for s in spots), key=lambda g: g[0])
            rich = min(1, self.ore[me] / (price * 3))
            if good < (.8 if len(some) == 1 else .6) - .3 * rich:
                return
            mage.x, mage.y = mage.x + (at[0] - mage.x) * .6, mage.y + (at[1] - mage.y) * .6
        self.ore[me] -= price
        self.press(me, name)

    def walk_rooms(self, me, mage):
        """모이는 곳 → (상점) → 포탈 → 랜덤 방 → 고른 우리. 걷는 시간만 흉내 낸다."""
        if not mage or self.value(me, "pen"):
            return
        rooms, shop = self.d.rules["draw"] == "rooms", self.d.rules.get("shop", [])
        if self.goal[me] is None:
            want = next((n for n, item in enumerate(shop, 1) if self.style in ("smart", "skip") and item["gives"] != "spell" and self.ore[me] >= item["price"]), None)
            self.goal[me] = (self.time + 2, f"shop{want}") if want else (self.time + 3, "portal" if rooms else "room")
        when, place = self.goal[me]
        if self.time < when:
            return
        if place == "portal":
            mage.x, mage.y = self.middle("portal")
            self.goal[me] = (self.time + .5, "room")
        elif place == "room":
            room = next((r for r in range(1, len(self.d.places["rooms"]) + 1) if self.find(me, mage.kind, f"room{r}")), None) if rooms else 1
            if room:
                k = self.choose_pen(me, room)
                self.goal[me] = (self.time + 3, f"pen{room}{k}")
        else:
            mage.x, mage.y = self.middle(place)
            if place.startswith("shop"):
                self.goal[me] = (self.time + 2, "portal" if rooms else "room")
                return
            self.pens[place] = self.pens.get(place, 0) + 1
            self.goal[me] = (self.time + 5, "portal" if rooms else "room")

    def use(self, me, number):
        self.press(me, "cast")

    def press(self, me, name):
        self.queue[me] = (name, self.time + self.d.rules["press_time"] + (.3 if self.style in ("smart", "skip") else 0))

    def step(self):
        for seat, when in self.leave.items():
            if seat in self.seats and self.time >= when:
                self.seats.discard(seat)
                self.gone.add(seat)
        before = self.value(8, "round")
        self.run_triggers()
        for me in sorted(self.seats):
            self.think(me)
        self.battle()
        self.time += DT
        self.countdown = max(0, self.countdown - DT / scmap.GAME_TIME_UNIT)
        if self.value(8, "round") != before:
            self.log.append((round(self.time), self.value(8, "round")))
        busy = self.value(8, "phase") == 1 or self.units[8]
        self.idle = 0 if busy else self.idle + DT
        self.longest = max(self.longest, self.idle)

    def run(self, limit=5400):
        since = self.time
        while self.time < limit and self.seats and len(self.result) < len(self.seats):
            self.step()
            left = {u.kind for p in self.seats for u in self.units[p] if u.spec["men"] and u in self.find(p, "Men", "field")} if int(self.time * 4) % 20 == 0 else None
            if left is not None and (not left or not left & self.skilled or left - self.skilled - set(self.d.helpers()) or self.value(8, "phase") != 2):
                since = self.time
            if self.time - since > 240:          # 기술로 싸우는 유닛만 남았다. 모의는 그 기술을 흉내 내지 못하니 여기서 그만둔다
                self.stuck = sorted(left or self.skilled & {u.kind for p in self.seats for u in self.units[p]})
                break
        return self

    @property
    def won(self):
        return "Victory" in self.result.values()
